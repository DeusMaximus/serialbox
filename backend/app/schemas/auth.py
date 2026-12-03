"""Request and response shapes for the auth routes (upstream §5.5 families 2–3; M6-3, upstream
#188)."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.auth.principal import Scope
from app.schemas.base import RequestModel


class SessionRead(BaseModel):
    """`GET /auth/session` — what a browser needs before it can show anything:
    whether the instance is claimed, whether this browser is signed in and as
    whom, and the instance's interface language so the setup and login screens
    render in the right language. No version, no inventory data (upstream §5.5, family
    2), and never a tenant key (rule 15). `csrf_token` is present only for a
    signed-in browser and travels back in `X-CSRF-Token` on every unsafe
    request."""

    state: Literal["unclaimed", "anonymous", "signed_in"]
    interface_language: str
    csrf_token: str | None = None
    #: Which way in this instance offers (upstream §5.4; upstream #191): a password, or a sign-in
    #: at the configured provider. In OIDC mode `unclaimed` also covers an
    #: administrator with no binding yet (a switch from local mode, or after
    #: `recovery rebind-oidc`) — the setup screen with the provider button.
    auth_mode: Literal["local", "oidc"] = "local"
    #: The provider's issuer URL, so the login screen can name it. OIDC mode only.
    oidc_issuer: str | None = None
    #: The signed-in principal's display name — the email or name the provider
    #: supplied at the binding (OIDC mode) — for the identity line. On a signed-in
    #: read only: the anonymous families learn nothing about who runs the
    #: instance. Null in local mode, which stores none.
    display_name: str | None = None
    #: The signed-in principal's sign-in name (local mode), null otherwise.
    login_name: str | None = None
    #: The signed-in principal's role in its tenant, null when not signed in.
    role: Literal["administrator", "user"] | None = None
    #: True on an `unclaimed` read when the instance has no administrator at all:
    #: the claim that follows is a first claim, which chooses the reference
    #: currency (#58), so the setup screen asks for it. False for the other
    #: `unclaimed` (OIDC mode, an administrator with no binding yet), which never
    #: asks, and on every other state.
    first_claim: bool = False


class SetupRequest(BaseModel):
    """`POST /auth/setup`: the token from the API log, the first administrator's
    sign-in name and password, and the reference currency they chose (#58:
    required, never defaulted). The name's shape and the currency's are the
    service's to judge (`tenancy.canonical_login_name`,
    `tenant_settings.canonical_reference_currency`), so the 422 names the rule
    rather than a length.

    `reference_currency` is declared optional so that one predicate, the
    service's, speaks for every way of naming none (left out, null, empty,
    blank), here as at `POST /auth/oidc/start` and in the recovery command: the
    claim is refused all the same."""

    token: str = Field(min_length=1, max_length=256)
    login_name: str = Field(min_length=1, max_length=256)
    password: str = Field(min_length=1, max_length=4096)
    reference_currency: str | None = Field(default=None, max_length=64)


class LoginRequest(BaseModel):
    login_name: str = Field(min_length=1, max_length=256)
    password: str = Field(min_length=1, max_length=4096)


class OidcStartRequest(BaseModel):
    """`POST /auth/oidc/start`: begin a login at the provider. `setup_token` is
    required only while the instance needs a binding (it reports `unclaimed`):
    it is what lets the identity that completes this login be bound to an
    administrator — a new one on an unclaimed instance. `reference_currency` is
    required by the service exactly when the login is a first claim (no
    administrator exists yet; `first_claim` on the session read), and is stored
    nowhere at any other start (#58)."""

    model_config = ConfigDict(extra="forbid")

    setup_token: str | None = Field(default=None, min_length=1, max_length=256)
    reference_currency: str | None = Field(default=None, max_length=64)


class OidcStartRead(BaseModel):
    """Where the browser goes next: the provider's authorization endpoint with
    this login's `state`, `nonce` and PKCE challenge. The transaction is bound to
    the browser by the cookie the same response sets."""

    authorization_url: str


# --- personal access tokens (upstream §5.5 family 6; M6-4, upstream #189) ------------------------


class TokenCreate(RequestModel):
    """`POST /auth/tokens`: a name for the holder's own reference, the scopes —
    `read`, optionally with `write` and `sensitive`; never `admin` — and an
    optional expiry (offset-bearing ISO 8601)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    scopes: list[Scope] = Field(min_length=1, max_length=4)
    expires_at: datetime | None = None


class TokenRead(BaseModel):
    """One token as the list and the mint response show it: everything but the
    secret. `token_prefix` is the public id (`ptk_<prefix>_…`) so the holder can
    match a token in a client's configuration to a row here; `scopes` is the
    granted set as canonical identifiers."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    token_prefix: str
    scopes: list[str]
    created_at: datetime
    expires_at: datetime | None
    revoked_at: datetime | None
    last_used_at: datetime | None

    @field_validator("scopes", mode="before")
    @classmethod
    def _split_scopes(cls, value: object) -> object:
        if isinstance(value, str):
            return [part for part in value.split(",") if part]
        return value


class TokenMinted(TokenRead):
    """The mint response: the row plus the raw token — shown once, stored as a
    digest, never returned again (`no-store` on the route)."""

    token: str
