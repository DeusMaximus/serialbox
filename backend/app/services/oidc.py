"""Browser OpenID Connect login — the service layer (upstream §5.4 OIDC mode; upstream §5.5 family
3;
upstream §5.6 open redirect and code interception, safe failure; M6-6, upstream #191).

A principal signs in at a configured provider and is **bound** to the stable
`(issuer, subject)` that provider asserts in a signed id_token. Nothing else
about the identity is an authorization input: `email` and `name` are display
only, and an identity whose `(issuer, subject)` is bound to no principal is
refused with an audit row and no session, however plausible its email (T6).
A signed-in identity resolves to its principal, and that principal's membership
names the tenant and role its session carries (rule 15; #2).

The round trip:

1. `begin_login` — a transaction row (`oidc_login`) holding digests of two
   fresh secrets: `state`, which goes through the provider and comes back in the
   callback URL, and a **binding** value that lives only in an `HttpOnly` cookie
   on this host. Both must return together, so a callback URL replayed in
   another browser, or forced onto a signed-in one by a hostile page, names no
   transaction. The row also carries the `nonce` the id_token must echo and the
   PKCE verifier for the code exchange. While the instance **needs a binding**
   — a fresh instance, a switch from local mode, or after `recovery
   rebind-oidc` left an administrator unbound — the setup token from the API
   log must be presented here, and the row records that (`claiming`): it is
   what lets the identity that completes the login be bound, the same
   single-use token the local claim uses.
2. The browser goes to the provider's authorization endpoint — the URL is built
   from the discovery document, never from a request — and comes back to
   `<PUBLIC_BASE_URL>/api/auth/oidc/callback`, the one redirect URI registered
   with the provider.
3. `complete_login` — the transaction is consumed **before** any network call
   (a replay in flight finds it used), the code is exchanged server-side with
   the client secret, the id_token's signature is checked against the provider's
   JWKS and its claims against the contract in `validate_id_token_claims` —
   `iss`, `sub`, exactly this client in `aud` and `azp`, `exp`/`iat`/`nbf` as
   numbers against the clock, the transaction's `nonce` as a string — and only
   then are the principals read: sign in the one the identity is bound to; or,
   when the setup token matched at start, bind the identity — to a new first
   administrator on an unclaimed instance, or to the one administrator left
   unbound — and refuse when there is no such single target; mint a session.

The provider's metadata and keys are fetched lazily and cached in the process,
so an unreachable provider fails **new logins** with a 503 and nothing else:
existing sessions, personal tokens and (later) MCP links are untouched (upstream §5.6,
safe failure), and the mode never falls back to local on its own.

What this module does not know: cookies, headers, redirects — the router's
(`routers/auth.py`). It takes and returns raw values so the recovery command
can drive the rebind from a shell.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import math
import secrets
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from urllib.parse import urlencode

import httpx
from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import KeySet
from sqlalchemy import bindparam, delete, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app import error_codes
from app.auth import credentials
from app.auth.budget import FailureBudgets
from app.auth.mcp_oauth_state import (
    ATTRIBUTION_KEY,
    CODE_COLLECTION,
    ENDED_BY_BINDING_CHANGE,
    ENDED_BY_REBIND,
    GRANT_COLLECTION,
    GRANT_COLLECTIONS,
    GRANT_LOCK_NAMESPACE,
    JTI_COLLECTION,
    TRANSACTION_COLLECTION,
    GrantAttribution,
    lock_key,
    parse_stored,
    state_value_opener,
    stored_attribution,
)
from app.auth.principal import anonymous, internal
from app.auth.setup_token import SetupCase, SetupToken
from app.config import Settings, get_settings
from app.exceptions import UnavailableError
from app.log_hygiene import name_outgoing_url
from app.models import MCP_OAUTH_STATE_TABLE, OidcLogin, PrincipalRecord, Role, Tenant
from app.models.enums import AuthMode
from app.services import audit, audit_log, tenancy, tenant_settings
from app.services import auth as auth_service
from app.services.text import is_storable_text
from app.services.write_gate import acquire_write_gate

log = logging.getLogger("serialbox.auth")

#: A login must complete within this long of starting; the row is then dead.
LOGIN_TTL = timedelta(minutes=10)
#: What the provider is asked for: identity, plus the email/name shown in the UI.
SCOPES = "openid email profile"
#: The callback as the browser reaches it — under `/api/`, which the ingress
#: strips, so the app serves it as `/auth/oidc/callback`.
CALLBACK_PATH = "/api/auth/oidc/callback"
#: One timeout for discovery, the JWKS fetch and the code exchange.
HTTP_TIMEOUT = 10.0
#: Clock skew tolerated on the id_token's `exp`, `iat` and `nbf`, in seconds.
CLOCK_LEEWAY = 60
#: The signature algorithms accepted on an id_token — asymmetric only, so the
#: client secret can never sign one.
ID_TOKEN_ALGORITHMS = ("RS256", "ES256", "PS256")
#: What an `auth.mcp_grant_revoked` row's detail says when a purge ends a grant whose
#: tenant nothing it can use names (#124): the record unread or naming no tenant, and no
#: attribution beside it that the purge can use, which is none (a grant issued before
#: #124), one outside the shape written, one Python cannot parse (#142), or one naming no
#: tenant that exists (#143). The row's tenant is then null, which here means unknown and
#: not none (rule 6), and nothing guesses one.
UNATTRIBUTED = "tenant=unknown"

_DISCOVERY = "/.well-known/openid-configuration"
_PROVIDER_UNAVAILABLE = (
    "The identity provider could not be reached. Existing sessions still work; try again shortly."
)


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class ProviderMetadata:
    """The four things the login flow needs from the discovery document, plus
    the revocation endpoint the MCP OAuth proxy forwards revocations to when
    the provider advertises one (upstream #192)."""

    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    jwks_uri: str
    revocation_endpoint: str | None = None


class CallbackError(StrEnum):
    """What the callback hands back to the SPA in `?auth_error=` when it opens
    no session — a word, never the provider's description, never a token. Not
    envelope codes: a browser navigation reads no JSON."""

    #: The person cancelled at the provider.
    DENIED = "oidc_denied"
    #: No live transaction for that state — expired, reused, or another browser.
    EXPIRED = "oidc_expired"
    #: The exchange or the id_token validation failed, or the provider was down.
    FAILED = "oidc_failed"
    #: The instance needs a binding and the setup token was not presented at start.
    SETUP_REQUIRED = "oidc_setup_required"
    #: A signed-in identity bound to no principal, or a binding with no single
    #: target — audited, no session.
    IDENTITY_REFUSED = "oidc_identity_refused"


class OidcLoginRefused(Exception):
    """A callback that must not open a session. `code` is the `CallbackError`
    the browser is sent back to the SPA with."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _numeric_date(value: object) -> bool:
    """A JWT NumericDate as its value domain, not its Python type: a JSON number
    naming an instant (RFC 7519 §2), which JSON cannot spell as NaN or Infinity
    (RFC 8259 §6) though Python's parser admits both — and every clock
    comparison against NaN is false, so a NaN `exp` never "passes" (Codex upstream #209
    round 2, f3). Integers on their own branch: an arbitrarily large one is a
    valid instant, and `math.isfinite` on it raises rather than answers. Not
    the bool that is also an `int`."""
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    return isinstance(value, float) and math.isfinite(value)


def _is_usable_endpoint(value: object) -> bool:
    """A discovery document's endpoint: an http(s) URL `httpx` will parse, holding only
    text that can leave in a response."""
    if not isinstance(value, str) or not is_storable_text(value):
        return False
    try:
        return httpx.URL(value).scheme in ("http", "https")
    except httpx.InvalidURL:
        return False


def validate_id_token_claims(
    claims: dict,
    *,
    issuer: str,
    client_id: str,
    nonce: str | None,
    now: int | None = None,
    leeway: int = CLOCK_LEEWAY,
) -> None:
    """The id_token claim contract, in one place, applied after the signature
    has verified (OpenID Connect Core 1.0 §2 and §3.1.3.7; Codex upstream #209
    round 1,
    f2). Each claim is checked for its **type** before its value, so a shape a
    generic JWT validator reads loosely — a list where a string belongs, a
    null, a bool where a number belongs, an audience list that merely
    *contains* this client — is refused rather than matched:

    - `iss` is the configured issuer, as a string (step 2);
    - `sub` is a non-empty string a column can hold — nothing else can bind an
      owner, and there is no fall-back to `email` (Keycloak 25+ keeps `sub` in a
      client scope; without it there is nothing to bind to);
    - `aud` names exactly this client: the string, or an array whose only
      member is it. An additional audience is one this client does not trust,
      whatever `azp` says, so it is refused (step 3);
    - `azp`, when present, is this client's id (step 5);
    - `exp` is a NumericDate — a finite number, `_numeric_date` — no more than
      `leeway` in the past (step 9); `iat` a NumericDate — upstream §2 requires the claim
      — no more than `leeway` in the future (step 10); `nbf`, when present,
      likewise;
    - `nonce` is the string this login sent, not a list holding it (step 11) —
      when the caller sent one. The MCP OAuth proxy's upstream authorization
      request carries no nonce (its transaction is bound by `state` and PKCE,
      and the id_token is re-verified on every MCP request), so it passes
      `nonce=None` and the claim is not consulted; the browser login always
      passes the string it sent (upstream #192).

    Raises `OidcLoginRefused(FAILED)`; the log line names the claim, never the
    value (T10)."""
    clock = int(time.time()) if now is None else now

    def refused(claim: str, why: str) -> OidcLoginRefused:
        log.warning("OIDC id_token rejected: %s %s", claim, why)
        return OidcLoginRefused(CallbackError.FAILED)

    iss = claims.get("iss")
    if not isinstance(iss, str) or iss != issuer:
        raise refused("iss", "is not the configured issuer")
    sub = claims.get("sub")
    if not isinstance(sub, str) or not sub:
        raise refused("sub", "is missing or not a string")
    if not is_storable_text(sub):
        # Identity, so never edited into something the column can hold (upstream #346).
        raise refused("sub", "holds a character a column cannot store")
    aud = claims.get("aud")
    audiences = [aud] if isinstance(aud, str) else aud
    if (
        not isinstance(audiences, list)
        or not all(isinstance(member, str) for member in audiences)
        or set(audiences) != {client_id}
    ):
        raise refused("aud", "is not exactly this client")
    if "azp" in claims and claims["azp"] != client_id:
        raise refused("azp", "is not this client")
    exp = claims.get("exp")
    if not _numeric_date(exp):
        raise refused("exp", "is missing or not a NumericDate")
    if exp < clock - leeway:
        raise refused("exp", "has passed")
    iat = claims.get("iat")
    if not _numeric_date(iat):
        raise refused("iat", "is missing or not a NumericDate")
    if iat > clock + leeway:
        raise refused("iat", "is in the future")
    if "nbf" in claims:
        nbf = claims["nbf"]
        if not _numeric_date(nbf):
            raise refused("nbf", "is not a NumericDate")
        if nbf > clock + leeway:
            raise refused("nbf", "is in the future")
    if nonce is None:
        return
    token_nonce = claims.get("nonce")
    if not isinstance(token_nonce, str) or token_nonce != nonce:
        raise refused("nonce", "is not this login's")


class OidcProvider:
    """The configured provider: discovery, keys, the code exchange and id_token
    validation. One per app (`app.state`), built from settings; its HTTP
    client is injectable so the suite can play the provider."""

    def __init__(
        self,
        *,
        issuer: str,
        client_id: str,
        client_secret: str,
        public_base_url: str,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.issuer = issuer
        self.client_id = client_id
        self._client_secret = client_secret
        self.public_base_url = public_base_url.rstrip("/")
        self._http = http_client
        self._metadata: ProviderMetadata | None = None
        self._keys: KeySet | None = None
        self._lock = asyncio.Lock()
        # The URLs this provider fetches are the server's: an HTTP client's record may
        # name them, and no other (rule 20, #69).
        name_outgoing_url(self.discovery_url)

    @property
    def discovery_url(self) -> str:
        """The discovery document's URL: the configured issuer's (OpenID Discovery §4)."""
        return self.issuer.rstrip("/") + _DISCOVERY

    @classmethod
    def from_settings(
        cls, settings: Settings, *, http_client: httpx.AsyncClient | None = None
    ) -> OidcProvider | None:
        """The provider for OIDC mode, or None in local mode. The settings
        validator has already required the four values."""
        if settings.auth_mode != "oidc":
            return None
        return cls(
            issuer=settings.oidc_issuer,
            client_id=settings.oidc_client_id,
            client_secret=settings.oidc_client_secret,
            public_base_url=settings.public_base_url,
            http_client=http_client,
        )

    @property
    def redirect_uri(self) -> str:
        """The one redirect URI registered with the provider: built from
        `PUBLIC_BASE_URL`, never from `Host` (upstream §5.6, proxy trust)."""
        return self.public_base_url + CALLBACK_PATH

    @property
    def home_url(self) -> str:
        """Where the browser lands after the callback: the SPA's root."""
        return self.public_base_url + "/"

    # --- HTTP --------------------------------------------------------------------

    async def _get_json(self, url: str) -> dict:
        try:
            if self._http is not None:
                response = await self._http.get(url)
            else:
                async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
                    response = await client.get(url)
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("OIDC provider request failed: %s %s", type(exc).__name__, url)
            raise UnavailableError(
                _PROVIDER_UNAVAILABLE, code=error_codes.AUTH_OIDC_PROVIDER_UNAVAILABLE
            ) from exc
        if not isinstance(body, dict):
            raise UnavailableError(
                _PROVIDER_UNAVAILABLE, code=error_codes.AUTH_OIDC_PROVIDER_UNAVAILABLE
            )
        return body

    @property
    def cached_metadata(self) -> ProviderMetadata | None:
        """The discovery document if this process has fetched it, else `None`.
        The MCP OAuth proxy reads its upstream endpoints through this view, so
        no copy of them can go stale (upstream #192; Codex upstream #212 round 1, f5)."""
        return self._metadata

    async def metadata(self) -> ProviderMetadata:
        """The discovery document, fetched once and cached. Its `issuer` must
        equal the configured one (OpenID Discovery §4.3) — a document that says
        otherwise is a misconfiguration, refused rather than followed."""
        if self._metadata is not None:
            return self._metadata
        async with self._lock:
            if self._metadata is not None:
                return self._metadata
            document = await self._get_json(self.discovery_url)
            issuer = document.get("issuer")
            if issuer != self.issuer:
                log.error(
                    "OIDC discovery document names issuer %r, OIDC_ISSUER is %r — refusing",
                    issuer,
                    self.issuer,
                )
                raise UnavailableError(
                    "The identity provider's discovery document does not name OIDC_ISSUER "
                    "as its issuer; check the setting.",
                    code=error_codes.AUTH_OIDC_PROVIDER_UNAVAILABLE,
                )
            # Each is believed once and then used: a token request, a redirect the browser
            # follows, a value in a response. A document naming something unusable is a
            # provider not usable for login, here, and not a 500 at a later step (upstream #353).
            for name in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
                if name not in document:
                    raise UnavailableError(
                        "The identity provider's discovery document is missing "
                        f"{name}; the provider is not usable for login.",
                        code=error_codes.AUTH_OIDC_PROVIDER_UNAVAILABLE,
                    )
                if not _is_usable_endpoint(document[name]):
                    log.error("OIDC discovery document's %s is not a usable URL", name)
                    raise UnavailableError(
                        f"The identity provider's discovery document has an unusable {name}; "
                        "the provider is not usable for login.",
                        code=error_codes.AUTH_OIDC_PROVIDER_UNAVAILABLE,
                    )
            # Optional, and revocation is best effort: an unusable one says what none does.
            revocation = document.get("revocation_endpoint")
            metadata = ProviderMetadata(
                issuer=issuer,
                authorization_endpoint=document["authorization_endpoint"],
                token_endpoint=document["token_endpoint"],
                jwks_uri=document["jwks_uri"],
                revocation_endpoint=revocation if _is_usable_endpoint(revocation) else None,
            )
            for endpoint in (
                metadata.authorization_endpoint,
                metadata.token_endpoint,
                metadata.jwks_uri,
                metadata.revocation_endpoint,
            ):
                if endpoint is not None:
                    name_outgoing_url(endpoint)
            self._metadata = metadata
            return metadata

    async def keys(self, *, refresh: bool = False) -> KeySet:
        """The provider's signing keys, cached; `refresh` re-fetches (an
        id_token signed with a key id not yet seen — rotation)."""
        if self._keys is not None and not refresh:
            return self._keys
        metadata = await self.metadata()
        async with self._lock:
            document = await self._get_json(metadata.jwks_uri)
            try:
                self._keys = KeySet.import_key_set(document)
            except (ValueError, KeyError, TypeError) as exc:
                raise UnavailableError(
                    _PROVIDER_UNAVAILABLE, code=error_codes.AUTH_OIDC_PROVIDER_UNAVAILABLE
                ) from exc
            return self._keys

    async def warm_up(self) -> bool:
        """Fetch discovery and keys at startup so the first login is not the
        first network call. Never raises — an unreachable provider fails new
        logins, not the process (upstream §5.6, safe failure)."""
        try:
            await self.metadata()
            await self.keys()
        except UnavailableError as exc:
            log.warning("OIDC provider %s not reachable at startup: %s", self.issuer, exc)
            return False
        log.info("Auth mode: oidc — issuer %s, callback %s", self.issuer, self.redirect_uri)
        return True

    async def exchange_code(self, code: str, code_verifier: str) -> dict:
        """The authorization code for the provider's tokens, server to server,
        with the client secret as HTTP Basic (`client_secret_basic`, the method
        every provider must support) and the PKCE verifier. A provider error is
        a refused login; a network failure is a 503."""
        metadata = await self.metadata()
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": self.redirect_uri,
            "code_verifier": code_verifier,
        }
        try:
            if self._http is not None:
                response = await self._http.post(
                    metadata.token_endpoint, data=form, auth=(self.client_id, self._client_secret)
                )
            else:
                async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
                    response = await client.post(
                        metadata.token_endpoint,
                        data=form,
                        auth=(self.client_id, self._client_secret),
                    )
        except httpx.HTTPError as exc:
            log.warning("OIDC code exchange failed: %s", type(exc).__name__)
            raise UnavailableError(
                _PROVIDER_UNAVAILABLE, code=error_codes.AUTH_OIDC_PROVIDER_UNAVAILABLE
            ) from exc
        try:
            body = response.json()
        except ValueError:
            body = None
        if response.status_code != 200 or not isinstance(body, dict):
            # Even an `error` field can contain arbitrary provider data.
            # The HTTP status identifies this failure without copying payloads.
            log.warning("OIDC code exchange refused: status=%s", response.status_code)
            raise OidcLoginRefused(CallbackError.FAILED)
        return body

    async def revoke_token(self, token: str, *, token_type_hint: str) -> bool:
        """RFC 7009 §2.1 at the provider's revocation endpoint, with the client
        secret as HTTP Basic like the code exchange: the token and its hint in
        the form. True when the provider answered 200 — which upstream §2.2 has it do for
        a token it does not know, too — False when it could not be reached or
        refused; the status is logged, never the body. Nothing to send to when
        the discovery document names no endpoint (upstream #214)."""
        metadata = await self.metadata()
        if metadata.revocation_endpoint is None:
            log.info("OIDC revocation: the provider advertises no revocation endpoint")
            return False
        form = {"token": token, "token_type_hint": token_type_hint}
        try:
            if self._http is not None:
                response = await self._http.post(
                    metadata.revocation_endpoint,
                    data=form,
                    auth=(self.client_id, self._client_secret),
                )
            else:
                async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
                    response = await client.post(
                        metadata.revocation_endpoint,
                        data=form,
                        auth=(self.client_id, self._client_secret),
                    )
        except httpx.HTTPError as exc:
            log.warning("OIDC revocation failed: %s", type(exc).__name__)
            return False
        if response.status_code != 200:
            log.warning("OIDC revocation refused: status=%s", response.status_code)
            return False
        return True

    async def verify_id_token(self, id_token: object, *, nonce: str | None) -> dict:
        """The id_token's claims, once its signature verifies against the
        provider's keys on an asymmetric algorithm and the claims meet the
        contract in `validate_id_token_claims` for this issuer, this client and
        — for the browser login — this login's nonce (`None` from the MCP OAuth
        proxy, which sends none; upstream #192). Anything else is a refused login, never
        a session."""
        if not isinstance(id_token, str) or not id_token:
            raise OidcLoginRefused(CallbackError.FAILED)
        keys = await self.keys()
        try:
            token = jwt.decode(id_token, keys, algorithms=list(ID_TOKEN_ALGORITHMS))
        except (JoseError, ValueError):
            # A key id the cached set does not hold: the provider may have
            # rotated. One refresh, then the answer stands.
            try:
                keys = await self.keys(refresh=True)
                token = jwt.decode(id_token, keys, algorithms=list(ID_TOKEN_ALGORITHMS))
            except (JoseError, ValueError):
                log.warning("OIDC id_token rejected: signature or format")
                raise OidcLoginRefused(CallbackError.FAILED) from None
        validate_id_token_claims(
            token.claims, issuer=self.issuer, client_id=self.client_id, nonce=nonce
        )
        return dict(token.claims)


# --- the binding state -------------------------------------------------------------


async def unbound_administrators(session: AsyncSession) -> list[PrincipalRecord]:
    """Administrators holding no `(issuer, subject)` — left by a switch from
    local mode, or by a rebind."""
    return [p for p in await tenancy.administrators(session) if p.oidc_subject is None]


async def setup_case(session: AsyncSession) -> SetupCase | None:
    """OIDC mode's setup condition, and which of its two it is: no administrator yet
    (`FIRST_CLAIM`), or an administrator with no `(issuer, subject)` (`BINDING`).
    None when neither holds. The setup token's banner says the case this returns
    (#103)."""
    if not await tenancy.is_claimed(session):
        return SetupCase.FIRST_CLAIM
    if await unbound_administrators(session):
        return SetupCase.BINDING
    return None


async def needs_binding(session: AsyncSession) -> bool:
    """OIDC mode's setup condition: either case of `setup_case`. Either way the
    next login needs the setup token and binds."""
    return await setup_case(session) is not None


# --- the flows ----------------------------------------------------------------------


def _pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


async def begin_login(
    session: AsyncSession,
    provider: OidcProvider,
    *,
    request: Request | None,
    setup_token: str | None,
    setup_state: SetupToken,
    budgets: FailureBudgets,
    reference_currency: str | None = None,
) -> tuple[str, str]:
    """`POST /auth/oidc/start`. Returns the provider authorization URL the
    browser goes to and the raw binding value for the cookie. While the instance
    needs a binding the setup token is required and counts against the failure budget
    exactly as `POST /auth/setup` does (T8); a match is remembered on the row,
    the token itself is consumed only when the callback binds.

    A **first claim** — the token matched and no administrator exists — also
    names the reference currency (#58): required then, judged by the one
    predicate, and carried on the row to the callback that creates the
    administrator. At any other start (a rebind, an ordinary sign-in) a submitted
    currency is not stored and nothing is written from it."""
    # Discovery first, outside the gate: network I/O holds no lock, and an
    # unreachable provider is a 503 before anything is written.
    metadata = await provider.metadata()
    await acquire_write_gate(session)
    claiming = False
    if await needs_binding(session):
        await auth_service.refuse_throttled(
            session, budgets, request=request, target="/auth/oidc/start", verification=False
        )
        if setup_token is None or not setup_state.matches(setup_token):
            await auth_service.record_setup_failure(
                session, budgets, request=request, target="/auth/oidc/start"
            )
        claiming = True
    currency = None
    if claiming and not await tenancy.is_claimed(session):
        currency = tenant_settings.canonical_reference_currency(reference_currency)
    now = _now()
    # Housekeeping: rows that can no longer complete.
    await session.execute(
        delete(OidcLogin).where(or_(OidcLogin.expires_at < now, OidcLogin.used_at.is_not(None)))
    )
    state = credentials.new_token()
    binding = credentials.new_token()
    nonce = secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(48)  # 64 chars: within RFC 7636's 43–128
    session.add(
        OidcLogin(
            state_hash=credentials.digest(state),
            binding_hash=credentials.digest(binding),
            nonce=nonce,
            code_verifier=verifier,
            claiming=claiming,
            reference_currency=currency,
            expires_at=now + LOGIN_TTL,
        )
    )
    await session.commit()
    query = urlencode(
        {
            "response_type": "code",
            "client_id": provider.client_id,
            "redirect_uri": provider.redirect_uri,
            "scope": SCOPES,
            "state": state,
            "nonce": nonce,
            "code_challenge": _pkce_challenge(verifier),
            "code_challenge_method": "S256",
        }
    )
    joiner = "&" if "?" in metadata.authorization_endpoint else "?"
    return metadata.authorization_endpoint + joiner + query, binding


async def _refuse(
    session: AsyncSession, request: Request | None, *, code: str, detail: str
) -> OidcLoginRefused:
    """Audit a failed round trip (committed — the caller is about to raise) and
    hand back the refusal to raise."""
    await audit.record_event(
        session,
        audit.OIDC_LOGIN_FAILED,
        principal=anonymous(),
        request=request,
        target="/auth/oidc/callback",
        detail=detail,
    )
    await session.commit()
    return OidcLoginRefused(code)


async def complete_login(
    session: AsyncSession,
    provider: OidcProvider,
    *,
    request: Request | None,
    state: str | None,
    code: str | None,
    error: str | None,
    binding: str | None,
    setup_state: SetupToken,
) -> str:
    """`GET /auth/oidc/callback`. Returns the raw session token for the cookie,
    or raises `OidcLoginRefused` with the code the browser is sent back with.

    Two transactions, deliberately: the first consumes the `oidc_login` row
    (state, binding, expiry, single use) and commits before the network calls,
    so the write gate is never held across the provider round trip and a
    concurrent replay of the same callback finds the row used; the second,
    under the gate, finds the principal the identity is bound to or binds it."""
    await acquire_write_gate(session)
    row = None
    if state:
        row = (
            await session.execute(
                select(OidcLogin).where(OidcLogin.state_hash == credentials.digest(state))
            )
        ).scalar_one_or_none()
    now = _now()
    if (
        row is None
        or row.used_at is not None
        or now >= row.expires_at
        or binding is None
        or not credentials.tokens_match(binding, row.binding_hash)
    ):
        raise await _refuse(
            session, request, code=CallbackError.EXPIRED, detail="no live transaction"
        )
    row.used_at = now
    claiming, nonce, verifier = row.claiming, row.nonce, row.code_verifier
    currency = row.reference_currency
    await session.commit()

    if error is not None or not code:
        code_out = CallbackError.DENIED if error == "access_denied" else CallbackError.FAILED
        if error is None:
            category = "missing_code"
        elif error == "access_denied":
            category = "access_denied"
        else:
            category = "other"
        raise await _refuse(session, request, code=code_out, detail=f"provider_error={category}")

    try:
        tokens = await provider.exchange_code(code, verifier)
        claims = await provider.verify_id_token(tokens.get("id_token"), nonce=nonce)
    except UnavailableError:
        raise await _refuse(
            session, request, code=CallbackError.FAILED, detail="provider_unavailable"
        ) from None
    except OidcLoginRefused as exc:
        raise await _refuse(session, request, code=exc.code, detail="id_token_rejected") from None
    # A non-empty string, or `verify_id_token` would have refused: the claim
    # contract lives in one validator, and `email` is never a fall-back.
    subject: str = claims["sub"]
    display_name = _display_name(claims)

    await acquire_write_gate(session)
    now = _now()
    bound = await tenancy.principal_by_identity(
        session, issuer=provider.issuer, subject=subject, for_update=True
    )
    if bound is not None:
        caller = await tenancy.caller_for(session, bound.id)
        if caller is None:
            raise await _refuse_identity(session, request, subject, reason="no_membership")
        if display_name and bound.display_name != display_name:
            bound.display_name = display_name
        return await _open_session(session, request, bound, now, event=audit.LOGIN_SUCCEEDED)

    if not await needs_binding(session):
        raise await _refuse_identity(session, request, subject, reason="unbound_identity")
    if not claiming:
        raise await _refuse(
            session,
            request,
            code=CallbackError.SETUP_REQUIRED,
            detail="binding needed, no setup token at start",
        )
    claimed: tuple[audit_log.Write, ...] = ()
    if not await tenancy.is_claimed(session):
        # A first claim chooses the reference currency (#58). A start that carried
        # none was not one when it began: the setup screen starts again.
        if currency is None:
            raise await _refuse(
                session,
                request,
                code=CallbackError.SETUP_REQUIRED,
                detail="first claim, no reference currency at start",
            )
        tenant = await tenancy.default_tenant(session)
        chosen = await tenant_settings.choose_reference_currency(
            session, tenant_id=tenant.id, code=currency
        )
        created = await tenancy.create_principal(
            session,
            tenant=tenant,
            role=Role.ADMINISTRATOR,
            oidc_issuer=provider.issuer,
            oidc_subject=subject,
            display_name=display_name,
        )
        target = created.principal
        claimed = (chosen, created.membership)
    else:
        candidates = await unbound_administrators(session)
        if len(candidates) != 1:
            # Several administrators left unbound: which one this identity is
            # would be a guess, and nothing here picks. Nothing shipped binds one of
            # them either: a rebind clears a binding and never makes one, and refuses
            # while another administrator is unbound (#190). #162 owns the way out.
            raise await _refuse_identity(
                session, request, subject, reason=f"unbound_administrators={len(candidates)}"
            )
        target = candidates[0]
        target.oidc_issuer = provider.issuer
        target.oidc_subject = subject
        if display_name:
            target.display_name = display_name
        await session.flush()
    raw = await _open_session(
        session, request, target, now, event=audit.SETUP_CLAIMED, commit=True, claimed=claimed
    )
    # Spent by what committed. Consumed before it, a failure in between left the
    # instance unclaimed with no token, and only a restart issues another (upstream #353).
    setup_state.consume()
    return raw


async def _open_session(
    session: AsyncSession,
    request: Request | None,
    principal: PrincipalRecord,
    now: datetime,
    *,
    event: str,
    commit: bool = True,
    claimed: tuple[audit_log.Write, ...] = (),
) -> str:
    """A fresh OIDC-mode session for `principal`, audited as `event` with the
    tenant its membership names; committed. `claimed` is what a first claim wrote,
    the reference currency and the membership: their audit rows name the principal
    and this session, as one operation (rule 17), in the same transaction."""
    raw, session_row = auth_service.new_session_row(
        now, principal_id=principal.id, auth_mode=AuthMode.OIDC
    )
    session.add(session_row)
    await session.flush()
    if claimed:
        claim_actor = audit_log.browser_session(principal.id, session_row.id)
        await audit_log.record(session, claim_actor, *claimed)
    await audit.record_event(
        session,
        event,
        principal=await auth_service.principal_for_session(session, session_row),
        request=request,
        target="/auth/oidc/callback",
        detail="via=oidc",
    )
    if commit:
        await session.commit()
    return raw


async def _refuse_identity(
    session: AsyncSession, request: Request | None, subject: str, *, reason: str
) -> OidcLoginRefused:
    """An identity this instance will not sign in: audited (the subject
    fingerprinted, never raw) and committed before the caller raises."""
    await audit.record_event(
        session,
        audit.OIDC_IDENTITY_REFUSED,
        principal=anonymous(),
        request=request,
        target="/auth/oidc/callback",
        detail=f"subject={audit.external_reference(subject)} reason={reason}",
    )
    await session.commit()
    return OidcLoginRefused(CallbackError.IDENTITY_REFUSED)


def _display_name(claims: dict) -> str | None:
    for key in ("email", "name", "preferred_username"):
        value = claims.get(key)
        # A label, and optional: one a column can't hold is passed over, unlike `sub`.
        if isinstance(value, str) and value.strip() and is_storable_text(value):
            return value.strip()[:200]
    return None


# --- recovery -------------------------------------------------------------------------


@dataclass(frozen=True)
class PurgedGrant:
    """What a purged grant record held that the provider can still be asked to
    revoke (RFC 7009): its refresh token, or its access token when the provider
    issued none — handed from the rebind to `revoke_purged_grants_upstream`
    after the commit, never printed, never audited."""

    client_id: str
    token: str
    token_type_hint: str


@dataclass
class RebindOutcome:
    """What `recovery_rebind_oidc` did: sessions revoked, MCP OAuth grants
    purged, and the upstream credentials those grants held."""

    sessions_revoked: int
    grants_purged: int
    #: Authorization codes issued and not yet exchanged — no grant, but the
    #: provider's tokens already (Cursor upstream #219 round 1, P3-1).
    codes_purged: int = 0
    upstream: list[PurgedGrant] = field(default_factory=list)


#: `rebind-oidc`'s refusals (#121), in the server's words (rule 20): each names the
#: flag and the rule, never the id that was typed.
NOT_AN_ADMINISTRATOR = (
    "this principal is not an administrator: a binding is made only by a claim, a "
    "claim binds only an administrator, and this command never gives a principal a "
    "role (`list-principals` shows each role)"
)
#: In OIDC mode, while another administrator holds no binding (#121). It names no step to
#: take (#190): with two administrators that hold none, the claim refuses as this command
#: does, and nothing shipped binds either, so it says what a claim binds and what this
#: command cannot do, never a remedy that has not been driven. #162 owns the way out.
ANOTHER_ADMINISTRATOR_UNBOUND = (
    "another administrator already holds no OIDC binding, so rebind-oidc changed "
    "nothing: a claim binds an administrator only while exactly one holds no binding, "
    "and rebind-oidc cannot choose between two that hold none (`list-principals` shows "
    "which administrators are bound)"
)
#: Named by neither flag, on an instance where no principal holds a binding (#160): there
#: is no binding to clear, so the command changes nothing. It is not a way to sign every
#: browser out or unlink every MCP client, which is what it did here before #160, and
#: reported as a success.
NOBODY_BOUND = (
    "no principal holds an OIDC binding, so rebind-oidc has none to clear and changed "
    "nothing: no session was revoked and no MCP grant purged (`list-principals` shows "
    "which principals are bound)"
)
#: Named by `--principal`, a principal that holds no binding (#187): there is none to
#: clear, so the command changes nothing, as with nobody bound at all (#160). It is not a
#: way to sign one administrator out and unlink every MCP client, which is what it did
#: here before #187, and reported as a success. The sentence names the command and the
#: condition, never the id that was typed (rule 20).
NOT_BOUND = (
    "this principal holds no OIDC binding, so rebind-oidc has none to clear and changed "
    "nothing: no session was revoked and no MCP grant purged (`list-principals` shows "
    "which principals are bound)"
)


async def recovery_rebind_oidc(
    session: AsyncSession, *, settings: Settings | None = None, principal_id=None
) -> RebindOutcome:
    """The host-side rebind (upstream §5.6, credentials lost): clear one principal's
    `(issuer, subject)` — the one named by id, or the only principal holding an
    identity, refused as ambiguous when several do — revoke its sessions and
    purge every MCP OAuth grant (upstream #214). The instance then reports
    `unclaimed` in OIDC mode, prints a setup token at the next start, and the
    next provider login that presents it binds afresh — the operator never types
    a subject. Never an HTTP endpoint.

    Every grant is purged, not only that principal's: the grant records are
    encrypted, and a rebind is a break-glass whose over-revocation costs an MCP
    client a fresh authorisation and nothing else.

    The grants: an issued MCP token is refused the moment its principal holds
    another identity, but the **provider's** refresh token behind it stayed in
    `mcp_oauth_state`, encrypted, until FastMCP's fallback TTL — a credential
    for an account this instance no longer trusts, kept for a year for no
    purpose. So the grant collections go here, in this transaction, under every
    grant's advisory lock; what they held comes back in the outcome for
    `revoke_purged_grants_upstream`, which the recovery command runs after the
    commit so that no network call happens under the write gate.

    It never reports success for a principal a claim could not bind (#121), and
    refuses before anything is written: a principal that is not an administrator,
    since a claim binds only an administrator; and, in OIDC mode, any principal while
    another administrator already holds no binding, since the claim that follows
    could not say which of the two it binds. The administrators counted are every
    tenant's, as the claim counts them (`complete_login`): the setup token is the
    instance's. With no principal named and none bound there is no binding to clear, so
    it refuses then too (#160), under the gate and before anything is written: it never
    signs every browser out and unlinks every MCP client for a binding nobody held. A
    principal named by id that holds no binding is refused for the same reason (#187),
    under the gate and before anything is written, after #121's two checks: a principal
    that is not an administrator, or another administrator left unbound in OIDC mode, is
    refused in #121's sentence whether or not it is bound."""
    settings = settings if settings is not None else get_settings()
    await acquire_write_gate(session)
    if principal_id is not None:
        target = await session.get(PrincipalRecord, principal_id, with_for_update=True)
        if target is None:
            raise auth_service.RecoveryError(auth_service.NO_SUCH_PRINCIPAL)
    else:
        bound = list(
            (
                await session.execute(
                    select(PrincipalRecord)
                    .where(PrincipalRecord.oidc_subject.is_not(None))
                    .with_for_update()
                )
            ).scalars()
        )
        if len(bound) > 1:
            raise auth_service.RecoveryError(
                "more than one principal holds an OIDC binding; name the one to rebind "
                "with --principal (`list-principals` shows them)"
            )
        if not bound:
            raise auth_service.RecoveryError(NOBODY_BOUND)
        # Never None past the refusal above: the guards below that allow for no target
        # are as #121 left them.
        target = bound[0] if bound else None
    caller = await tenancy.caller_for(session, target.id) if target is not None else None
    if target is not None:
        if caller is None or caller.role != Role.ADMINISTRATOR:
            raise auth_service.RecoveryError(NOT_AN_ADMINISTRATOR)
        if settings.auth_mode == AuthMode.OIDC and any(
            other.id != target.id for other in await unbound_administrators(session)
        ):
            raise auth_service.RecoveryError(ANOTHER_ADMINISTRATOR_UNBOUND)
        if target.oidc_subject is None:
            raise auth_service.RecoveryError(NOT_BOUND)
    tenant_id = caller.tenant_id if caller is not None else None
    if target is not None:
        target.oidc_issuer = None
        target.oidc_subject = None
    revoked = await auth_service.revoke_all_sessions(
        session,
        target="recovery rebind-oidc",
        of_principal=target.id if target is not None else None,
        principal=internal(),
        client_address="host",
        tenant_id=tenant_id,
    )
    purged = await _purge_mcp_grants(
        session, settings, target="recovery rebind-oidc", ended_by=ENDED_BY_REBIND
    )
    await audit.record_event(
        session,
        audit.OIDC_REBIND,
        principal=internal(),
        target="recovery rebind-oidc",
        detail=f"principal={target.id}" if target is not None else "principal=none",
        client_address="host",
        tenant_id=tenant_id,
    )
    await audit.record_event(
        session,
        audit.RECOVERY_RUN,
        principal=internal(),
        target="recovery rebind-oidc",
        detail=(
            f"sessions_revoked={revoked} grants_purged={purged.grants} codes_purged={purged.codes}"
        ),
        client_address="host",
    )
    await session.commit()
    return RebindOutcome(
        sessions_revoked=revoked,
        grants_purged=purged.grants,
        codes_purged=purged.codes,
        upstream=purged.upstream,
    )


@dataclass(frozen=True)
class BindingSweep:
    """What a start's sweep ended of another sign-in binding's (#101)."""

    sessions_revoked: int = 0
    grants_purged: int = 0
    codes_purged: int = 0
    transactions_purged: int = 0

    @property
    def ended_anything(self) -> bool:
        return any(
            (self.sessions_revoked, self.grants_purged, self.codes_purged, self.transactions_purged)
        )


async def end_what_another_binding_opened(
    session: AsyncSession, *, settings: Settings, oidc_issuer: str | None
) -> BindingSweep:
    """The API's start, after `revoke_sessions_of_other_modes`: whatever a sign-in
    binding other than the configured one opened is ended (#101), so that a change of
    `OIDC_ISSUER`, or of `AUTH_MODE` in either direction, leaves no credential of the
    old binding live. Each is refused on its own at every use already — a browser
    session by `auth.resolve_session`, an MCP grant by the proxy, on its use and on
    its refresh — and this makes the refusal durable and visible.

    The binding is read from what is stored, against configuration, and never from a
    recorded last-seen value (the readiness of #101): a principal's `oidc_issuer`, a
    grant record's binding, the issuer an authorization code's provider response
    names. So every start makes the same comparison, a sweep a crash interrupted
    finishes on the next, and a start with nothing of another binding's ends nothing
    and writes nothing.

    - In OIDC mode (`oidc_issuer`, the configured provider's): every live session
      of OIDC mode whose principal is not bound at it is revoked; every grant whose
      record names another issuer, and every code whose response does, is purged, and
      so is every grant record, token-id mapping and code this instance cannot read,
      which another signing key wrote (`_purge_mcp_grants`); and when any of those
      ended, the consent transactions in flight go too, since they name no issuer and
      were begun by the process the old configuration ran.
    - In local mode (None), which issues no grant: every grant, code and consent
      transaction is purged. The other mode's sessions are
      `revoke_sessions_of_other_modes`'s.

    Grants are purged and not revoked at the provider, as `rebind-oidc` does: the
    provider that issued them is no longer the configured one, or there is none, and
    the server asks nothing of a provider its configuration does not name. The
    security-event row says so; what the old provider still holds is the operator's to
    revoke there. The write gate is taken before anything is read (rule 18), and every
    grant's lock before its record is (`_purge_mcp_grants`). Returns the counts."""
    await acquire_write_gate(session)
    if oidc_issuer is None:
        revoked = 0
        purged = await _purge_mcp_grants(
            session, settings, target="startup", ended_by=ENDED_BY_BINDING_CHANGE
        )
        transactions = await _purge_transactions(session)
    else:
        revoked = await auth_service.revoke_sessions_of_another_issuer(
            session, oidc_issuer=oidc_issuer
        )
        purged = await _purge_mcp_grants(
            session,
            settings,
            target="startup",
            ended_by=ENDED_BY_BINDING_CHANGE,
            keep_issuer=oidc_issuer,
        )
        transactions = 0
        if revoked or purged.grants or purged.codes:
            transactions = await _purge_transactions(session)
    swept = BindingSweep(
        sessions_revoked=revoked,
        grants_purged=purged.grants,
        codes_purged=purged.codes,
        transactions_purged=transactions,
    )
    if swept.ended_anything:
        mode = AuthMode.OIDC if oidc_issuer is not None else AuthMode.LOCAL
        if revoked:
            await audit.record_event(
                session,
                audit.SESSIONS_REVOKED,
                principal=internal(),
                target="startup",
                detail=f"count={revoked}",
                client_address="host",
            )
        await audit.record_event(
            session,
            audit.SIGN_IN_BINDING_CHANGED,
            principal=internal(),
            target="startup",
            detail=(
                f"auth_mode={mode} sessions_revoked={revoked} grants_purged={purged.grants} "
                f"codes_purged={purged.codes} transactions_purged={transactions} "
                "provider_tokens=not_revoked"
            ),
            client_address="host",
        )
        log.warning(
            "Sign-in binding changed: %d browser session(s) signed out, %d MCP grant(s), "
            "%d authorization code(s) and %d consent transaction(s) purged. The previous "
            "provider's own tokens were not revoked; revoke them there.",
            revoked,
            purged.grants,
            purged.codes,
            transactions,
        )
    await session.commit()
    return swept


async def _purge_transactions(session: AsyncSession) -> int:
    """Every consent transaction in flight, deleted in the caller's transaction."""
    result = await session.execute(
        text(f"DELETE FROM {MCP_OAUTH_STATE_TABLE} WHERE collection = :transactions"),
        {"transactions": TRANSACTION_COLLECTION},
    )
    return result.rowcount or 0


@dataclass
class _Purged:
    """What one purge of the grant collections ended: grants, authorization codes not
    yet exchanged, and the upstream credentials they held."""

    grants: int
    codes: int
    upstream: list[PurgedGrant]


async def _purge_mcp_grants(
    session: AsyncSession,
    settings: Settings,
    *,
    target: str,
    ended_by: str,
    keep_issuer: str | None = None,
) -> _Purged:
    """The grant collections of `mcp_oauth_state`, purged in the caller's
    transaction. Every grant's advisory lock first — rule 18's shape, before
    the read: a transition in flight holds its grant's lock through its
    upstream call and its write, so the record read here is the one that write
    left (the rotated refresh token, not the one the provider just retired) and
    nothing writes it back afterwards; then the records read for what the
    provider can be asked to revoke; then the delete, and one
    `auth.mcp_grant_revoked` row per grant, on `target` and naming `ended_by`,
    recorded field by field (#8): its client from the record whenever it was read (the
    fingerprint of the client id it holds, or of none), and only when it was not from
    the client fingerprint the row stores beside it; its tenant from the record when it
    was read and names one, and otherwise from the tenant the row stores beside it
    (`_attributions`, #124: believed as written, not proof of whose grant it is, #143).
    A grant with a tenant from neither names no tenant and says so (`UNATTRIBUTED`). An
    authorization code issued and not yet
    exchanged is read the same way — it already carries the provider's
    token response, the credential a grant would hold five minutes later — for
    the provider half only: nothing was granted, so no grant row, and no lock
    (an exchange in flight moves the same tokens into a grant record, which is
    the concurrent-issuance window either way). Without a signing key — local
    mode, where the table holds nothing of this instance's — the rows go
    unread.

    `keep_issuer` None purges every grant and code, and every row of the grant
    collections, read or not (the rebind; a start in local mode). An issuer keeps
    what it can read as its own (a start in OIDC mode, #101): a grant whose record's
    binding names that issuer, with the token-id mappings that point at it, and a
    code whose provider response names it. The rest of the live rows goes: a grant
    record naming another issuer and the mappings that point at it, which is what
    makes its access and its refresh token name nothing; a code naming another; and
    every grant record, mapping and code this instance cannot read. An unreadable
    row is another signing key's, and its binding cannot be told; kept, it would
    come back to life with that key, at that key's issuer (#122 round 1). It is
    ended as a grant or a code like any other, and a grant's row names the tenant and
    client its row stores beside the record, as the rebind's does for a record it
    cannot read (#124). Every row is
    listed, and each is read in the caller's transaction, live by one clock, the
    database's `now()` there (`_read`, #125). So the read that decides a deletion has
    three answers: a record read, kept or ended by the binding it names; a live row
    this instance cannot read, ended as above; and a row that is gone, expired or
    deleted since the listing (by the proxy's cull or an exchange), which is no
    answer about any binding and is neither ended, counted nor audited, and so
    triggers nothing. An expired row is no credential, and the proxy's cull removes
    it. A refresh token's own metadata row names no grant, so it stays until its
    expiry, holding no credential and reaching none once the mapping is gone.

    Returns the grants and codes ended and the upstream material."""
    # Every row is listed: which are live is the read's to say (`_read`, #125), by one
    # clock, so that a row's expiry never falls between two decisions.
    selective = keep_issuer is not None
    grant_ids = await _keys(session, GRANT_COLLECTION)
    for grant_id in grant_ids:
        await session.execute(
            text(
                "SELECT pg_advisory_xact_lock(CAST(:namespace AS integer), CAST(:key AS integer))"
            ),
            {"namespace": GRANT_LOCK_NAMESPACE, "key": lock_key(grant_id)},
        )
    # This collection's keys are the authorization codes themselves — secrets,
    # read off the result and never bound as a parameter (T10, the log).
    code_keys = await _keys(session, CODE_COLLECTION)
    jti_keys = await _keys(session, JTI_COLLECTION) if selective else []
    # Read in this transaction, by the database's clock (#125), never through the store,
    # which reads on its own connection and judges expiry by the process's clock. Without
    # a signing key (local mode) nothing can be opened.
    open_value = state_value_opener(settings) if settings.mcp_oauth_signing_key else None
    grants_read = await _read(session, GRANT_COLLECTION, grant_ids, open_value)
    codes_read = await _read(session, CODE_COLLECTION, code_keys, open_value)
    mappings_read = await _read(session, JTI_COLLECTION, jti_keys, open_value)
    records, pending, mappings = grants_read.records, codes_read.records, mappings_read.records
    # Who each ending is recorded against (#124), field by field: the record's own client
    # when it was read, and its tenant when it was read and names one; else what the row
    # stores of them beside it, which needs no key, read here, before anything is deleted.
    # A grant with a tenant from neither names no tenant, and says so, and nothing guesses
    # one.
    attributions = await _attributions(session, grant_ids)
    if keep_issuer is None:
        ended_grants, ended_codes = grant_ids, code_keys
        await session.execute(
            text(
                f"DELETE FROM {MCP_OAUTH_STATE_TABLE} WHERE collection IN :collections"
            ).bindparams(bindparam("collections", expanding=True)),
            {"collections": sorted(GRANT_COLLECTIONS)},
        )
    else:
        # A row that is gone, expired or deleted since the listing, is no answer about any
        # binding (#125): it is not ended, counted or audited, and triggers nothing. A
        # live row this instance cannot read is ended with what names another issuer.
        grant_ids = [grant_id for grant_id in grant_ids if grant_id in grants_read.live]
        code_keys = [code for code in code_keys if code in codes_read.live]
        jti_keys = [jti for jti in jti_keys if jti in mappings_read.live]
        ended_grants = [
            grant_id
            for grant_id in grant_ids
            if grant_id not in records or _grant_issuer(records[grant_id]) != keep_issuer
        ]
        ended_codes = [
            code
            for code in code_keys
            if code not in pending or _code_issuer(pending[code]) != keep_issuer
        ]
        ending = set(ended_grants)
        ended_jtis = [
            jti
            for jti in jti_keys
            if jti not in mappings or mappings[jti].get("upstream_token_id") in ending
        ]
        await _delete_rows(session, GRANT_COLLECTION, ended_grants)
        await _delete_rows(session, JTI_COLLECTION, ended_jtis)
        await _delete_rows(session, CODE_COLLECTION, ended_codes)
    upstream: list[PurgedGrant] = []
    for grant_id in ended_grants:
        record = records.get(grant_id)
        stored = attributions.get(grant_id)
        client, tenant_id = None, None
        if record is not None:
            client_id = str(record.get("client_id") or "")
            client = audit.external_reference(client_id)
            tenant_id = _grant_tenant(record)
            token, hint = _upstream_credential(record)
            if token is not None:
                upstream.append(PurgedGrant(client_id=client_id, token=token, token_type_hint=hint))
        elif stored is not None:
            client = stored.client
        if tenant_id is None and stored is not None:
            tenant_id = stored.tenant_id
        detail = f"ended_by={ended_by}"
        if tenant_id is None:
            detail = f"{UNATTRIBUTED} {detail}"
        if client is not None:
            detail = f"client={client} {detail}"
        await audit.record_event(
            session,
            audit.MCP_GRANT_REVOKED,
            principal=internal(),
            target=target,
            detail=detail,
            client_address="host",
            tenant_id=tenant_id,
        )
    for code in ended_codes:
        record = pending.get(code)
        if record is None:
            continue
        # The code record's tokens are the provider's response, under `idp_tokens`.
        token, hint = _upstream_credential(record.get("idp_tokens") or {})
        if token is not None:
            client_id = str(record.get("client_id") or "")
            upstream.append(PurgedGrant(client_id=client_id, token=token, token_type_hint=hint))
    return _Purged(grants=len(ended_grants), codes=len(ended_codes), upstream=upstream)


async def _attributions(session: AsyncSession, keys: list[str]) -> dict[str, GrantAttribution]:
    """What each grant row under `keys` stores of its attribution beside its record
    (`ATTRIBUTION_KEY`, #124), read in the caller's transaction without opening the
    record, so whatever signing key wrote it, or with none. Every row the purge ends is
    read, live or expired: the rebind and a start in local mode end an expired row too,
    and its ending is attributed like any other. A row that stores none (a grant issued
    before #124), whose attribution is not of the shape written, whose attribution Python
    cannot parse (`parse_stored`, #142), or whose attribution names a tenant that does not
    exist (#143), is absent here, and reading one never stops the purge.

    What is found is what the row's last writer stored, believed as written: it is not
    proof that the grant beside it was issued in that tenant or to that client, and
    nothing binds the two (#143). A row whose attribution was rewritten with another
    tenant's id or another client's fingerprint, both of the shape written, is ended
    under what it says wherever the record does not supply that field: a record the
    purge reads supplies its client, and its tenant when it names one (rule 17). A key is
    matched by its digest, never bound itself (T10)."""
    if not keys:
        return {}
    rows = await session.execute(
        text(
            f"SELECT key, (value -> :attribution)::text FROM {MCP_OAUTH_STATE_TABLE} "
            "WHERE collection = :collection "
            "AND encode(sha256(convert_to(key, 'UTF8')), 'hex') IN :digests"
        ).bindparams(bindparam("digests", expanding=True)),
        {
            "attribution": ATTRIBUTION_KEY,
            "collection": GRANT_COLLECTION,
            "digests": _digests(keys),
        },
    )
    found: dict[str, GrantAttribution] = {}
    for key, stored in rows:
        attribution = stored_attribution(parse_stored(stored)) if stored is not None else None
        if attribution is not None:
            found[key] = attribution
    if not found:
        return {}
    # An attribution naming a tenant that does not exist is none (#143): it is no tenant
    # the ending can be recorded in, and believed it would fail `security_event`'s foreign
    # key and stop the purge. The tenants are read in the purge's own transaction.
    existing = set(
        (
            await session.execute(
                select(Tenant.id).where(Tenant.id.in_({a.tenant_id for a in found.values()}))
            )
        ).scalars()
    )
    return {key: a for key, a in found.items() if a.tenant_id in existing}


async def stored_attribution_of(session: AsyncSession, grant_id: str) -> GrantAttribution | None:
    """What one grant's row stores of its attribution beside its record, read by the
    purge's own reader (`_attributions`): what the proxy names the tenant of a grant by
    when it ends one whose record it cannot read (#169), as a purge would for the same
    row."""
    return (await _attributions(session, [grant_id])).get(grant_id)


async def _keys(session: AsyncSession, collection: str) -> list[str]:
    """The keys of `collection`'s rows, in order, expired or not: `_read` says which
    are live."""
    rows = await session.execute(
        text(
            f"SELECT key FROM {MCP_OAUTH_STATE_TABLE} WHERE collection = :collection ORDER BY key"
        ),
        {"collection": collection},
    )
    return [row[0] for row in rows]


@dataclass(frozen=True)
class _Read:
    """What `_read` found of the keys it was given: those still live, and the records
    among them this instance could open. A key in neither is gone."""

    live: frozenset[str]
    records: dict[str, dict]


async def _read(
    session: AsyncSession,
    collection: str,
    keys: list[str],
    open_value: Callable[[str], dict | None] | None,
) -> _Read:
    """The rows of `collection` under `keys` that are live, read in the caller's
    transaction (#125). A row is live until its expiry by one clock, the database's
    `now()`, the instant that transaction began, and never the process's, which the
    store would judge it by: a row the sweep finds live stays live for as long as the
    sweep runs, and a row it finds expired is the cull's. Each live row's value is
    opened by `open_value`; one it cannot open, or every one when there is none, is
    live and unread. A key is matched by its digest, never bound itself (T10)."""
    if not keys:
        return _Read(live=frozenset(), records={})
    rows = await session.execute(
        text(
            f"SELECT key, value::text FROM {MCP_OAUTH_STATE_TABLE} "
            "WHERE collection = :collection AND (expires_at IS NULL OR expires_at > now()) "
            "AND encode(sha256(convert_to(key, 'UTF8')), 'hex') IN :digests"
        ).bindparams(bindparam("digests", expanding=True)),
        {"collection": collection, "digests": _digests(keys)},
    )
    live: set[str] = set()
    records: dict[str, dict] = {}
    for key, stored in rows:
        live.add(key)
        record = open_value(stored) if open_value is not None else None
        if record is not None:
            records[key] = record
    return _Read(live=frozenset(live), records=records)


def _digests(keys: list[str]) -> list[str]:
    """Each key's SHA-256, in hex: what a query matches a key by, computed on both sides,
    so that a key, which can be an authorization code, is never bound (T10)."""
    return sorted(hashlib.sha256(key.encode()).hexdigest() for key in keys)


async def _delete_rows(session: AsyncSession, collection: str, keys: list[str]) -> None:
    """The rows of `collection` under `keys`, deleted in the caller's transaction. A
    key is matched by its digest, computed on both sides, and never bound itself: an
    authorization code's key is the code (T10, the engine's log)."""
    if not keys:
        return
    await session.execute(
        text(
            f"DELETE FROM {MCP_OAUTH_STATE_TABLE} WHERE collection = :collection "
            "AND encode(sha256(convert_to(key, 'UTF8')), 'hex') IN :digests"
        ).bindparams(bindparam("digests", expanding=True)),
        {"collection": collection, "digests": _digests(keys)},
    )


def _grant_issuer(record: dict) -> str | None:
    """The issuer a grant record's binding names (`GrantRecord.identity`), or None
    for a record that holds none."""
    identity = record.get("identity")
    issuer = identity.get("issuer") if isinstance(identity, dict) else None
    return issuer if isinstance(issuer, str) else None


def _code_issuer(record: dict) -> str | None:
    """The issuer an authorization code's provider response names: the `iss` of the
    id_token it holds, read and not verified. It decides only whether the code goes,
    which reduces authority; the exchange verifies the id_token in full, against the
    configured provider, before anything is minted. None for a response that names
    none, including a payload that is not base64url or that Python cannot parse
    (`parse_stored`, #142): the provider's response is stored unverified until the
    exchange, so whatever it sent is read here, and reading it never stops the sweep."""
    id_token = (record.get("idp_tokens") or {}).get("id_token")
    if not isinstance(id_token, str) or id_token.count(".") != 2:
        return None
    payload = id_token.split(".")[1]
    try:
        decoded = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
    except ValueError:
        return None
    claims = parse_stored(decoded)
    issuer = claims.get("iss") if isinstance(claims, dict) else None
    return issuer if isinstance(issuer, str) else None


def _grant_tenant(record: dict) -> uuid.UUID | None:
    """The tenant a purged grant was issued in, as its record carries it
    (`GrantRecord.tenant_id`; #8, rules 15 and 17): the host ran the purge, but
    the grant it ended was one tenant's. None for a record written before the
    field existed, or one that does not hold a UUID there."""
    value = record.get("tenant_id")
    if not isinstance(value, str):
        return None
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


def _upstream_credential(record: dict) -> tuple[str | None, str]:
    """What of a grant record the provider can revoke: the refresh token, or the
    access token when the provider issued none — the choice `/mcp/revoke` makes."""
    refresh, access = record.get("refresh_token"), record.get("access_token")
    if isinstance(refresh, str) and refresh:
        return refresh, "refresh_token"
    if isinstance(access, str) and access:
        return access, "access_token"
    return None, ""


async def revoke_purged_grants_upstream(
    settings: Settings,
    purged: list[PurgedGrant],
    *,
    http_client: httpx.AsyncClient | None = None,
) -> int:
    """Best effort, after the rebind's commit: ask the provider to revoke what
    each purged grant held, as `/mcp/revoke` does for one grant. Returns how
    many the provider accepted. A provider that cannot be reached, or that
    advertises no revocation endpoint, leaves the local purge standing — the
    token is unusable through this instance either way; this is the courtesy
    of not leaving it live at the provider. Local mode has no provider."""
    if not purged:
        return 0
    provider = OidcProvider.from_settings(settings, http_client=http_client)
    if provider is None:
        return 0
    try:
        await provider.metadata()
    except UnavailableError:
        log.warning("OIDC rebind: provider unreachable; %d upstream token(s) stay", len(purged))
        return 0
    accepted = 0
    for grant in purged:
        if await provider.revoke_token(grant.token, token_type_hint=grant.token_type_hint):
            accepted += 1
    return accepted
