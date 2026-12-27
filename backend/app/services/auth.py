"""Local password authentication — the service layer (upstream §5.5 families 2–3,
upstream §5.6; upstream #188, made tenant-aware by #2).

The first administrator claims the instance once with the setup token: that
writes the reference currency they chose to the default tenant's settings, and
creates a principal (an instance record), its administrator membership in the
default tenant, its credential and its first session, in one transaction. After
that a principal signs in with its sign-in name and password; a browser session
is an opaque id whose digest sits in `session`, belonging to that principal.
Everything here that decides from state takes the write gate first (rule 18) —
two concurrent claims must serialize rather than both succeed.

Nothing here reads a principal or a tenant by a fixed id
(`app/services/tenancy.py`). The recovery commands name the principal they act
on, or act on the only candidate there is and refuse when there are several.

What this module deliberately does **not** know: cookies, headers, the request.
Those are the router's and the resolver's (`app/auth/*`); the functions here
take and return raw tokens and rows so the recovery command (`app/auth/
recovery.py`) can drive the same paths from a shell with no HTTP in the way.

Failure audit rows are committed **before** the refusal is raised — a raise
rolls the transaction back, and an attempt that leaves no trace is exactly what
the audit row is there to prevent.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app import error_codes
from app.auth import credentials
from app.auth.budget import FailureBudget, FailureBudgets
from app.auth.principal import VIA_SESSION, Principal, anonymous, internal
from app.auth.principal import session as session_principal
from app.auth.sessions import (
    LAST_USED_WRITE_INTERVAL,
    SESSION_ABSOLUTE,
    SESSION_IDLE,
    cookie_is_secure,
    cookie_name,
)
from app.config import get_settings
from app.exceptions import (
    CredentialRejectedError,
    GoneError,
    InvalidInputError,
    RateLimitedError,
)
from app.models import Credential, PrincipalRecord, Role
from app.models import Session as SessionRow
from app.models.enums import AuthMode
from app.services import audit, audit_log, tenancy, tenant_settings
from app.services.write_gate import acquire_write_gate

log = logging.getLogger("serialbox.auth")


class InstanceState(StrEnum):
    """What `GET /auth/session` reports (upstream §5.5, family 2)."""

    UNCLAIMED = "unclaimed"
    ANONYMOUS = "anonymous"
    SIGNED_IN = "signed_in"


_LOGIN_FAILED = "That sign-in name or password isn't right."
_SETUP_TOKEN_INVALID = "That setup token isn't right. The current one is in the API log."
_SETUP_CLAIMED = "This instance already has an administrator. Sign in instead."
_THROTTLED = "Too many failed attempts. Try again in {seconds} seconds."


def _now() -> datetime:
    return datetime.now(UTC)


# --- the claim state ---------------------------------------------------------------


async def is_claimed(session: AsyncSession) -> bool:
    """Whether any administrator exists (`tenancy.is_claimed`)."""
    return await tenancy.is_claimed(session)


async def principal_for_session(session: AsyncSession, row: SessionRow) -> Principal | None:
    """The request principal a live session row stands for: its principal, the
    tenant and role of that principal's membership. None when the principal
    has no membership — such a session holds nothing and resolves as `anon`."""
    caller = await tenancy.caller_for(session, row.principal_id)
    if caller is None:
        return None
    return session_principal(
        role=caller.role,
        principal_id=caller.principal_id,
        tenant_id=caller.tenant_id,
        subject=str(row.id),
        via=VIA_SESSION,
    )


# --- passwords ------------------------------------------------------------------


def validate_password(password: str) -> None:
    """Length is the one rule (see `credentials`). Raised as the 422 envelope so
    the form can point at the field."""
    if len(password) < credentials.MIN_PASSWORD_LENGTH:
        raise InvalidInputError(
            f"The password needs at least {credentials.MIN_PASSWORD_LENGTH} characters.",
            code=error_codes.AUTH_PASSWORD_TOO_SHORT,
            params={"min": credentials.MIN_PASSWORD_LENGTH},
        )
    if len(password) > credentials.MAX_PASSWORD_LENGTH:
        raise InvalidInputError(
            f"The password can't be longer than {credentials.MAX_PASSWORD_LENGTH} characters.",
            code=error_codes.AUTH_PASSWORD_TOO_LONG,
            params={"max": credentials.MAX_PASSWORD_LENGTH},
        )


async def _replace_credential(
    session: AsyncSession, principal: PrincipalRecord, password: str
) -> None:
    """A principal's local credential is one row; setting it replaces whatever
    was there. Caller holds the gate and has validated the password."""
    await session.execute(delete(Credential).where(Credential.principal_id == principal.id))
    session.add(
        Credential(
            principal_id=principal.id,
            secret_hash=credentials.hash_password(password),
            algorithm=credentials.ALGORITHM,
        )
    )


async def _credential_of(session: AsyncSession, principal_id) -> Credential | None:
    return (
        await session.execute(select(Credential).where(Credential.principal_id == principal_id))
    ).scalar_one_or_none()


# --- sessions -------------------------------------------------------------------


def new_session_row(now: datetime, *, principal_id, auth_mode: AuthMode) -> tuple[str, SessionRow]:
    """A fresh session for `principal_id`: the raw token for the cookie and the
    row holding its digest, stamped with the mode that mints it. Shared with the
    OIDC flow (`services/oidc.py`), which mints sessions the same way after its
    own credential check."""
    raw = credentials.new_token()
    row = SessionRow(
        principal_id=principal_id,
        token_hash=credentials.digest(raw),
        auth_mode=auth_mode,
        last_used_at=now,
        expires_at=now + SESSION_ABSOLUTE,
    )
    return raw, row


async def resolve_session(
    session: AsyncSession, raw_token: str, *, auth_mode: AuthMode, oidc_issuer: str | None
) -> SessionRow | None:
    """The live session row a presented cookie names, or None when it names no
    session, a revoked one, an expired one (idle or absolute), one minted in
    an authentication mode other than `auth_mode` — the one the app is running
    in — or, in OIDC mode, one whose principal is not bound at `oidc_issuer`, the
    configured issuer (`mode.configured_issuer`). A session is authority only in
    the binding that opened it: a password-flow cookie kept across a switch to
    OIDC mode is not authority there, nor a provider-minted one after the switch
    back (Codex upstream #209 round 1, f1), nor one a provider opened after
    `OIDC_ISSUER` names another (#101). The start-up sweeps
    (`revoke_sessions_of_other_modes`, `oidc.end_what_another_binding_opened`)
    revoke them; this is the per-request refusal that does not depend on either
    having run. Touches `last_used_at` at most every `LAST_USED_WRITE_INTERVAL`;
    the caller's transaction commits that."""
    row = (
        await session.execute(
            select(SessionRow).where(SessionRow.token_hash == credentials.digest(raw_token))
        )
    ).scalar_one_or_none()
    if row is None or row.revoked_at is not None or row.auth_mode != auth_mode:
        return None
    if auth_mode == AuthMode.OIDC and await _bound_issuer(session, row.principal_id) != oidc_issuer:
        return None
    now = _now()
    if row.expires_at is not None and now >= row.expires_at:
        return None
    last_used = row.last_used_at or row.created_at
    if last_used is not None and now - last_used >= SESSION_IDLE:
        return None
    if last_used is None or now - last_used >= LAST_USED_WRITE_INTERVAL:
        row.last_used_at = now
    return row


async def revoke_all_sessions(
    session: AsyncSession,
    *,
    target: str,
    of_principal=None,
    principal: Principal | None = None,
    request: Request | None = None,
    client_address: str | None = None,
    tenant_id=None,
) -> int:
    """Every live session revoked — of `of_principal` (a principal id) when
    given, of every principal otherwise. Logout-everywhere, the credential change
    and the recovery command all end here (upstream §5.6), and each records the bulk
    revocation as its own audit event, with the count, in the caller's
    transaction. Returns how many were live."""
    query = update(SessionRow).where(SessionRow.revoked_at.is_(None))
    if of_principal is not None:
        query = query.where(SessionRow.principal_id == of_principal)
    result = await session.execute(query.values(revoked_at=_now()))
    revoked = result.rowcount or 0
    await audit.record_event(
        session,
        audit.SESSIONS_REVOKED,
        principal=principal,
        request=request,
        target=target,
        detail=f"count={revoked}",
        client_address=client_address,
        tenant_id=tenant_id,
    )
    return revoked


async def revoke_sessions_of_other_modes(session: AsyncSession, *, auth_mode: AuthMode) -> int:
    """The API's start in `auth_mode` (the lifespan; upstream #191): every live session
    minted in any other mode is revoked, with the bulk-revocation audit row and
    an `auth.mode_changed` row naming the mode and the count. The resolver
    already refuses the other mode's cookie on every request; this makes the
    refusal durable, so switching back does not find those sessions live again
    (Codex upstream #209 round 1, f1). A restart in the same mode revokes nothing and
    records nothing. Returns how many were live."""
    await acquire_write_gate(session)
    result = await session.execute(
        update(SessionRow)
        .where(SessionRow.revoked_at.is_(None), SessionRow.auth_mode != auth_mode)
        .values(revoked_at=_now())
    )
    revoked = result.rowcount or 0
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
            audit.AUTH_MODE_CHANGED,
            principal=internal(),
            target="startup",
            detail=f"auth_mode={auth_mode} sessions_revoked={revoked}",
            client_address="host",
        )
        log.warning(
            "Auth mode is now %s: %d browser session(s) from the previous mode signed out.",
            auth_mode,
            revoked,
        )
    await session.commit()
    return revoked


async def _bound_issuer(session: AsyncSession, principal_id) -> str | None:
    """The issuer a principal is bound at, as stored: None for one bound nowhere."""
    return (
        await session.execute(
            select(PrincipalRecord.oidc_issuer).where(PrincipalRecord.id == principal_id)
        )
    ).scalar_one_or_none()


async def revoke_sessions_of_another_issuer(session: AsyncSession, *, oidc_issuer: str) -> int:
    """Every live OIDC-mode session whose principal is not bound at `oidc_issuer`,
    revoked: `resolve_session`'s refusal made durable, in the caller's transaction,
    which holds the write gate and writes the audit rows
    (`oidc.end_what_another_binding_opened`, #101). A principal bound nowhere is not
    bound at it. Returns how many were live."""
    elsewhere = select(PrincipalRecord.id).where(
        PrincipalRecord.oidc_issuer.is_distinct_from(oidc_issuer)
    )
    result = await session.execute(
        update(SessionRow)
        .where(
            SessionRow.revoked_at.is_(None),
            SessionRow.auth_mode == AuthMode.OIDC,
            SessionRow.principal_id.in_(elsewhere),
        )
        .values(revoked_at=_now())
    )
    return result.rowcount or 0


# --- the flows ------------------------------------------------------------------


async def claim_instance(
    session: AsyncSession,
    *,
    login_name: str,
    password: str,
    reference_currency: str | None,
    request: Request | None = None,
) -> str:
    """`POST /auth/setup` after the token matched: write the reference currency
    the claimer chose to the default tenant's settings, create the first
    principal, its administrator membership in the default tenant and its
    credential, and open its first session. Returns the raw session token. 410
    when the instance is already claimed — the token check happens before this
    and is the router's, because the token lives in the process, not the
    database. The audit rows of the currency, the membership and its person name the
    new principal and the session this claim opens, as one operation (rule 17)."""
    await acquire_write_gate(session)
    if await tenancy.is_claimed(session):
        raise GoneError(_SETUP_CLAIMED, code=error_codes.AUTH_SETUP_CLAIMED)
    name = tenancy.canonical_login_name(login_name)
    validate_password(password)
    currency = tenant_settings.canonical_reference_currency(reference_currency)
    tenant = await tenancy.default_tenant(session)
    chosen = await tenant_settings.choose_reference_currency(
        session, tenant_id=tenant.id, code=currency
    )
    created = await tenancy.create_principal(
        session, tenant=tenant, role=Role.ADMINISTRATOR, login_name=name
    )
    principal = created.principal
    await _replace_credential(session, principal, password)
    raw, row = new_session_row(_now(), principal_id=principal.id, auth_mode=AuthMode.LOCAL)
    session.add(row)
    await session.flush()
    claim_actor = audit_log.browser_session(principal.id, row.id)
    await audit_log.record(session, claim_actor, chosen, created.membership, created.person)
    await audit.record_event(
        session,
        audit.SETUP_CLAIMED,
        principal=await principal_for_session(session, row),
        request=request,
        target="/auth/setup",
    )
    await session.commit()
    return raw


async def refuse_throttled(
    session: AsyncSession,
    budgets: FailureBudgets,
    *,
    request: Request | None,
    target: str,
    verification: bool = True,
    known_browser: bool = False,
) -> FailureBudget:
    """Raise the 429 when this caller's ladder at `target` is shut, or — for an
    attempt that is about to cost Argon2 work (`verification`) — when the
    budget it draws from is spent; with the audit row committed first, since
    the raise rolls back. Returns the caller's ladder, for the failure or the
    reset that follows. The ladder is judged first and spends nothing. A
    `known_browser` draws from the reserved bucket and only then from the
    general one (upstream §5.6, brute force; upstream #221 item 4; Codex upstream #222 round 1,
    f1). The
    setup token and the OIDC start pass `verification=False`: their comparison
    is cheap, and charging the expensive budget for it let a stream of wrong
    tokens drain the bucket without doing any expensive work."""
    ladder = budgets.ladder(target, audit.client_address_of(request))
    retry_after = ladder.retry_after()
    budget = "address"
    if retry_after is None and verification:
        admitted_reserved = known_browser and budgets.known.take() is None
        if not admitted_reserved:
            retry_after = budgets.verification.take()
            budget = "instance"
    if retry_after is None:
        return ladder
    await audit.record_event(
        session,
        audit.LOGIN_THROTTLED,
        principal=anonymous(),
        request=request,
        target=target,
        detail=f"retry_after={retry_after} budget={budget}",
    )
    await session.commit()
    raise RateLimitedError(
        _THROTTLED.format(seconds=retry_after),
        code=error_codes.AUTH_TOO_MANY_ATTEMPTS,
        params={"retry_after": retry_after},
        retry_after=retry_after,
    )


async def record_setup_failure(
    session: AsyncSession,
    budgets: FailureBudgets,
    *,
    request: Request | None,
    target: str = "/auth/setup",
) -> None:
    """A wrong setup token: counts against this caller's ladder at `target`,
    audited, refused as a rejected form credential (403 — see
    `CredentialRejectedError`). The OIDC start presents the same token (upstream #191)
    and names its own route as `target`."""
    budgets.ladder(target, audit.client_address_of(request)).record_failure()
    await audit.record_event(
        session,
        audit.SETUP_FAILED,
        principal=anonymous(),
        request=request,
        target=target,
    )
    await session.commit()
    raise CredentialRejectedError(_SETUP_TOKEN_INVALID, code=error_codes.AUTH_SETUP_TOKEN_INVALID)


async def presented_session_is_known(session: AsyncSession, request: Request | None) -> bool:
    """Whether the request carries a session cookie whose digest the instance
    has ever stored — live, expired or revoked (session rows are never deleted,
    only revoked). An unforgeable proof that this browser was signed in at
    some point, which is what admits a login to the reserved verification
    bucket under a flood (upstream #221 item 4; Codex upstream #222 round 1, f1). Nothing here
    authenticates: the password is still verified, the cookie is not resolved."""
    if request is None:
        return False
    raw = request.cookies.get(cookie_name(cookie_is_secure(get_settings())))
    if not raw:
        return False
    row = await session.execute(
        select(SessionRow.id).where(SessionRow.token_hash == credentials.digest(raw))
    )
    return row.scalar_one_or_none() is not None


async def login(
    session: AsyncSession,
    *,
    login_name: str,
    password: str,
    budgets: FailureBudgets,
    request: Request | None = None,
) -> str:
    """`POST /auth/login`. Returns the raw session token for the cookie.

    One failure path for every failure kind (T11): the password is verified
    against the named principal's verifier or, when there is none — an unknown
    name, a principal with no local credential, an unclaimed instance — against
    `DUMMY_HASH`, so the work done and the status, code and body returned are
    identical. A malformed name is the same failure, not a 422 that would tell
    a guesser which names are well-formed. The refusal is 403
    (`CredentialRejectedError`), not a 401 that could carry no honest challenge.
    Every failure counts against the caller's ladder and is audited; a success
    resets it and re-hashes a verifier made with older parameters."""
    known = await presented_session_is_known(session, request)
    ladder = await refuse_throttled(
        session, budgets, request=request, target="/auth/login", known_browser=known
    )
    await acquire_write_gate(session)
    try:
        name = tenancy.canonical_login_name(login_name)
    except InvalidInputError:
        name = None
    principal = await tenancy.principal_by_login_name(session, name) if name else None
    credential = await _credential_of(session, principal.id) if principal is not None else None
    caller = await tenancy.caller_for(session, principal.id) if principal is not None else None
    verified = credentials.verify_password(
        credential.secret_hash if credential is not None else None, password
    )
    if not (verified and credential is not None and principal is not None and caller is not None):
        ladder.record_failure()
        await audit.record_event(
            session,
            audit.LOGIN_FAILED,
            principal=anonymous(),
            request=request,
            target="/auth/login",
        )
        await session.commit()
        raise CredentialRejectedError(_LOGIN_FAILED, code=error_codes.AUTH_LOGIN_FAILED)
    ladder.reset()
    if credentials.password_needs_rehash(credential.secret_hash):
        credential.secret_hash = credentials.hash_password(password)
    raw, row = new_session_row(_now(), principal_id=principal.id, auth_mode=AuthMode.LOCAL)
    session.add(row)
    await session.flush()
    await audit.record_event(
        session,
        audit.LOGIN_SUCCEEDED,
        principal=await principal_for_session(session, row),
        request=request,
        target="/auth/login",
    )
    await session.commit()
    return raw


async def logout(
    session: AsyncSession,
    row: SessionRow,
    *,
    principal: Principal | None = None,
    request: Request | None = None,
) -> None:
    """Revoke the presented session. Idempotent on an already-revoked row."""
    await acquire_write_gate(session)
    if row.revoked_at is None:
        row.revoked_at = _now()
    await audit.record_event(
        session, audit.LOGGED_OUT, principal=principal, request=request, target="/auth/logout"
    )
    await session.commit()


class RecoveryError(Exception):
    """A recovery command that cannot pick its target, or a target it cannot act
    on: the message tells the operator what to name. Never an HTTP error —
    recovery has no HTTP surface. Its words are the server's alone, and quote
    nothing the operator typed (rule 20)."""


#: The recovery commands' refusals, in the server's words (rule 20): each names the
#: flag and the rule, never the id, the name or the password that was typed.
NO_SUCH_PRINCIPAL = "no principal has the id --principal gives (`list-principals` shows them)"
NO_SUCH_LOGIN_NAME = (
    "no principal signs in with the name --login-name gives; to give a principal "
    "with no sign-in name one, name it with --principal as well (`list-principals` "
    "shows them)"
)
NO_SIGN_IN_NAME = (
    "this principal has no sign-in name, so a password would not let it sign in; "
    "give it one with --login-name, naming the principal with --principal "
    "(`list-principals` shows its id)"
)
LOGIN_NAME_HELD = (
    "another principal already signs in with the name --login-name gives; choose "
    "another (`list-principals` shows the names in use)"
)
LOGIN_NAME_DIFFERS = (
    "this principal already signs in with a name other than the one --login-name "
    "gives, and this command does not rename a principal (`list-principals` shows "
    "its name)"
)
NO_MEMBERSHIP = (
    "this principal holds no membership, so it has no role in any tenant and no "
    "password would let it sign in; this command never gives it one "
    "(`list-principals` shows its role as -)"
)


async def recovery_principal(
    session: AsyncSession, *, principal_id=None, login_name: str | None = None
) -> PrincipalRecord | None:
    """The principal a recovery command acts on: the one named by id or by
    sign-in name, or — named by neither — the only administrator there is.
    None on an unclaimed instance. Several administrators and no name is a
    `RecoveryError`, never a guess: nothing here assumes there is one. A principal
    named that holds no membership is a `RecoveryError` too: no credential lets it
    sign in, since sign-in reads its role from its membership, and recovery never
    creates one (#121). The caller holds the write gate."""
    if principal_id is not None:
        row = await session.get(PrincipalRecord, principal_id, with_for_update=True)
        if row is None:
            raise RecoveryError(NO_SUCH_PRINCIPAL)
        return await _with_a_membership(session, row)
    if login_name is not None:
        row = await tenancy.principal_by_login_name(
            session, tenancy.canonical_login_name(login_name)
        )
        if row is not None:
            return await _with_a_membership(session, row)
    admins = await tenancy.administrators(session)
    if not admins:
        return None
    if login_name is not None:
        raise RecoveryError(NO_SUCH_LOGIN_NAME)
    if len(admins) > 1:
        raise RecoveryError(
            "this instance has more than one administrator; name the one to act on "
            "with --login-name or --principal (`list-principals` shows them)"
        )
    return admins[0]


async def _with_a_membership(session: AsyncSession, principal: PrincipalRecord) -> PrincipalRecord:
    """`principal`, or the refusal of one that holds no membership (#121)."""
    if await tenancy.membership_of(session, principal.id) is None:
        raise RecoveryError(NO_MEMBERSHIP)
    return principal


async def _name_for_its_password(
    session: AsyncSession, principal: PrincipalRecord, login_name: str
) -> None:
    """The sign-in name `reset-password --login-name` gives the principal it acts
    on: given when the principal has none and no other principal holds it, the
    same name accepted, and any other refused. A refusal is the server's sentence,
    never the database's unique-key error, which would quote the name (rule 20).
    Caller holds the gate, so nothing takes the name between this read and the
    write (rule 18)."""
    name = tenancy.canonical_login_name(login_name)
    if principal.login_name is not None:
        if principal.login_name != name:
            raise RecoveryError(LOGIN_NAME_DIFFERS)
        return
    if await tenancy.principal_by_login_name(session, name) is not None:
        raise RecoveryError(LOGIN_NAME_HELD)
    principal.login_name = name


async def recovery_reset_password(
    session: AsyncSession,
    *,
    password: str,
    login_name: str | None = None,
    principal_id=None,
    reference_currency: str | None = None,
) -> int:
    """The host-side break-glass (upstream §5.6, credentials lost): set a principal's
    password and revoke every one of its sessions. On an unclaimed instance this
    claims it — the first administrator, in the default tenant, signing in as
    `login_name` (required then), with the `reference_currency` whoever runs it
    chose (required then, by the one predicate every claim uses, and refused at
    any other time: this command never changes a claimed instance's currency).
    On a claimed one it acts on the principal `recovery_principal` picks, giving
    it `login_name` when one is named and the principal has none (a principal
    first bound in OIDC mode). It never reports success for a principal that a
    password still would not let sign in: a principal with no sign-in name and no
    `login_name` named (#102), and one that holds no membership (#121), is refused
    before anything is written. Never an
    HTTP endpoint. Returns the number of sessions revoked. The audit rows of a
    claim's currency, membership and person are the host's, with no principal, as one
    operation (rule 17)."""
    validate_password(password)
    await acquire_write_gate(session)
    principal = await recovery_principal(session, principal_id=principal_id, login_name=login_name)
    claimed: tuple[audit_log.Write, ...] = ()
    if principal is None:
        if login_name is None:
            raise RecoveryError(
                "the instance is unclaimed: name its first administrator with --login-name"
            )
        name = tenancy.canonical_login_name(login_name)
        currency = tenant_settings.canonical_reference_currency(reference_currency)
        tenant = await tenancy.default_tenant(session)
        chosen = await tenant_settings.choose_reference_currency(
            session, tenant_id=tenant.id, code=currency
        )
        created = await tenancy.create_principal(
            session, tenant=tenant, role=Role.ADMINISTRATOR, login_name=name
        )
        principal = created.principal
        claimed = (chosen, created.membership, created.person)
    elif reference_currency is not None:
        raise RecoveryError(
            "this instance is already claimed: --reference-currency is chosen once, at "
            "the claim, and this command does not change it"
        )
    elif login_name is not None:
        await _name_for_its_password(session, principal, login_name)
    elif principal.login_name is None:
        raise RecoveryError(NO_SIGN_IN_NAME)
    if claimed:
        await audit_log.record(session, audit_log.HOST, *claimed)
    caller = await tenancy.caller_for(session, principal.id)
    tenant_id = caller.tenant_id if caller is not None else None
    await _replace_credential(session, principal, password)
    revoked = await revoke_all_sessions(
        session,
        target="recovery reset-password",
        of_principal=principal.id,
        principal=internal(),
        client_address="host",
        tenant_id=tenant_id,
    )
    await audit.record_event(
        session,
        audit.RECOVERY_RUN,
        principal=internal(),
        target="recovery reset-password",
        detail=f"principal={principal.id} sessions_revoked={revoked}",
        client_address="host",
        tenant_id=tenant_id,
    )
    await session.commit()
    return revoked


async def recovery_revoke_sessions(session: AsyncSession) -> int:
    """Every browser session of every principal revoked."""
    await acquire_write_gate(session)
    revoked = await revoke_all_sessions(
        session,
        target="recovery revoke-sessions",
        principal=internal(),
        client_address="host",
    )
    await audit.record_event(
        session,
        audit.RECOVERY_RUN,
        principal=internal(),
        target="recovery revoke-sessions",
        detail=f"sessions_revoked={revoked}",
        client_address="host",
    )
    await session.commit()
    return revoked


async def recovery_list_principals(session: AsyncSession) -> list[dict]:
    """What `recovery list-principals` prints: every principal with its sign-in
    name, display name, whether it holds an OIDC binding, and its role. A read:
    no gate, no audit row."""
    rows = (
        await session.execute(select(PrincipalRecord).order_by(PrincipalRecord.created_at))
    ).scalars()
    listed = []
    for row in rows:
        caller = await tenancy.caller_for(session, row.id)
        listed.append(
            {
                "id": str(row.id),
                "login_name": row.login_name,
                "display_name": row.display_name,
                "oidc_bound": row.oidc_subject is not None,
                "role": caller.role.value if caller is not None else None,
            }
        )
    return listed
