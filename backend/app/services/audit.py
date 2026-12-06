"""Audit events (upstream §5.6, log and audit hygiene; M6-3 wrote the first rows and
M6-8/#193 completed ingress recording and retention).

One row per security-relevant event, carrying who (the principal's kind and its
credential subject — an id, never the secret — and the principal record behind
it), in which tenant (wherever the event has one: rule 15), where from (the client address as
resolved behind `TRUSTED_PROXIES`, the raw peer otherwise), and what (the route
or tool, a short structured note). **Never a secret, never a request body.**
Appended inside the caller's transaction, so an event and the state change it
records commit or roll back together.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import uuid
import weakref
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request
from starlette.routing import compile_path, get_route_path
from starlette.types import Scope

from app.auth.budget import REFUSAL_WINDOW, RefusalBudget
from app.auth.principal import Principal, anonymous, internal
from app.db import get_sessionmaker, session_scope
from app.ingress import CLIENT_ADDRESS_KEY, IngressPolicy, client_address_from_scope
from app.models import SecurityEvent
from app.services.write_gate import acquire_write_gate

# --- local sign-in vocabulary --------------------------------------------------------
SETUP_CLAIMED = "auth.setup_claimed"
SETUP_FAILED = "auth.setup_failed"
LOGIN_SUCCEEDED = "auth.login_succeeded"
LOGIN_FAILED = "auth.login_failed"
LOGIN_THROTTLED = "auth.login_throttled"
LOGGED_OUT = "auth.logged_out"
SESSIONS_REVOKED = "auth.sessions_revoked"
RECOVERY_RUN = "auth.recovery_run"

# --- personal access tokens (upstream #189) -------------------------------------------------
TOKEN_MINTED = "auth.token_minted"
TOKEN_REVOKED = "auth.token_revoked"
#: A revoked token presented with its correct secret: the credential leaked or a
#: client was never updated — either way worth a row (upstream §5.6, log and audit).
TOKEN_USE_AFTER_REVOKE = "auth.token_use_after_revoke"

# --- instance settings ------------------------------------------------------------
#: A `PATCH /settings` that changed the instance settings: who, through which
#: credential, and which fields — the names, never the values (#2; rule 17).
SETTINGS_UPDATED = "settings.updated"

# --- ingress and maintenance vocabulary (upstream #193) ---------------------------------
HOST_REJECTED = "ingress.host_rejected"
ORIGIN_REJECTED = "ingress.origin_rejected"
#: Refusals the budget left unrecorded in a window (upstream #210; upstream #221 item 3): one row
#: carrying the count, written with the next recorded refusal. `detail` names
#: the count and the window; there is no address to name.
REFUSALS_SUPPRESSED = "ingress.refusals_suppressed"
AUDIT_PRUNED = "auth.audit_pruned"

# --- browser OIDC (upstream #191) -------------------------------------------------
#: A signed-in identity bound to no principal: refused, no session (T6).
OIDC_IDENTITY_REFUSED = "auth.oidc_identity_refused"
#: A login round trip that did not produce a session — the provider returned an
#: error, no live transaction matched, or the id_token failed validation.
OIDC_LOGIN_FAILED = "auth.oidc_login_failed"
#: A principal's OIDC binding cleared by the recovery command (T7); the next
#: provider login with the setup token binds afresh.
OIDC_REBIND = "auth.oidc_rebind"
#: The API started in an authentication mode other than the one that minted
#: the live browser sessions — a mode switch — and revoked them (T7's sibling;
#: Codex upstream #209 round 1, f1). `detail` names the mode now running and the count.
AUTH_MODE_CHANGED = "auth.mode_changed"
#: The API started under a sign-in binding other than the one that opened live
#: credentials — `OIDC_ISSUER` names another issuer, or local mode, which issues no MCP
#: grant — and ended them (#101). `detail` names the mode now running and each count:
#: browser sessions revoked, MCP grants, authorization codes and consent transactions
#: purged, and that the previous provider's own tokens were not revoked.
SIGN_IN_BINDING_CHANGED = "auth.binding_changed"

# --- MCP OAuth (upstream #192) -------------------------------------------------
#: The MCP OAuth proxy issued an access/refresh token pair to a client after the
#: principal bound to the identity signed in at the provider (upstream §5.5 family 8). `detail`
#: fingerprints
#: the MCP client id — never the raw DCR id/CIMD URL or a token.
MCP_GRANT_ISSUED = "auth.mcp_grant_issued"
#: A provider identity bound to no principal completed the MCP OAuth
#: round trip and was refused at issuance — nothing minted, nothing stored
#: (upstream §5.6 open redirect; T6). `detail` fingerprints the subject, as the browser
#: login's refusal does.
MCP_IDENTITY_REFUSED = "auth.mcp_identity_refused"
#: A client revoked one of its issued tokens at `/mcp/revoke` and the whole grant
#: went with it — the access token, the refresh token and, best effort, the
#: provider's own refresh token (RFC 7009 §2.1; Codex upstream #212 round 1, f1).
#: `detail` fingerprints the client and names which half was presented, never a token.
MCP_GRANT_REVOKED = "auth.mcp_grant_revoked"


def external_reference(value: str | None) -> str:
    """A bounded correlation reference, never an external identifier's raw text.

    OAuth client ids can be URLs containing credentials in any component; an
    untrusted OIDC subject is opaque too. Fingerprint the entire value rather
    than displaying part of it or guessing which substring is sensitive. This
    changes only audit metadata, never protocol identifiers or authorization.
    Missing and empty values remain distinct; surrogatepass handles every Python
    string without making an audit field change the request's outcome.
    """
    if value is None:
        return "none"
    return "sha256:" + hashlib.sha256(value.encode("utf-8", errors="surrogatepass")).hexdigest()


#: What `target` holds for a request whose path no route matched (rule 20; #34).
UNROUTED = "unrouted"
#: Where a request's route template is kept on its scope's state once resolved, so
#: a mounted child (where `scope["app"]` is the child) reads the parent's answer.
ROUTE_TARGET_KEY = "audit_target"


#: Each app's route templates in dispatch order, compiled once per app.
_TABLES: weakref.WeakKeyDictionary[object, list[tuple[re.Pattern[str], frozenset[str], str]]] = (
    weakref.WeakKeyDictionary()
)


def _table(app: object) -> list[tuple[re.Pattern[str], frozenset[str], str]]:
    table = _TABLES.get(app)
    if table is None:
        from app.auth.registry import iter_route_templates

        table = [
            (compile_path(path)[0], methods, path) for path, methods in iter_route_templates(app)
        ]
        _TABLES[app] = table
    return table


def route_target(scope: Scope) -> str:
    """What `security_event.target` holds for a request: the template of the route
    its path matched (`/auth/tokens/{token_id}`), or `UNROUTED`. Never the path as the
    caller spelled it, which a database the server keeps must not hold (rule 20, the
    owner's answer on #34)."""
    state = scope.setdefault("state", {})
    cached = state.get(ROUTE_TARGET_KEY)
    if isinstance(cached, str):
        return cached
    app = scope.get("app")
    route_path = get_route_path(scope)
    method = scope.get("method", "")
    target = None
    for regex, methods, path in _table(app) if app is not None else ():
        if regex.match(route_path) is None:
            continue
        if not methods or method in methods:
            target = path
            break
        target = target or path
    target = target or UNROUTED
    state[ROUTE_TARGET_KEY] = target
    return target


def client_address_of(request: Request | None) -> str | None:
    if request is None:
        return None
    resolved = request.scope.get("state", {}).get(CLIENT_ADDRESS_KEY)
    if resolved:
        return resolved
    client = request.scope.get("client")
    return client[0] if client else None


async def record_event(
    session: AsyncSession,
    event_type: str,
    *,
    principal: Principal | None = None,
    request: Request | None = None,
    target: str | None = None,
    detail: str | None = None,
    client_address: str | None = None,
    tenant_id: uuid.UUID | None = None,
) -> SecurityEvent:
    """Append one event to the caller's transaction. `detail` is capped at the
    column's 500 characters; nothing here ever formats a body or a secret into it.
    `target` is a literal the caller passes (a route template, an operation's name),
    or else the route template the request matched (`route_target`).

    The tenant and the principal record come from `principal` when it carries
    them — every signed-in caller does, from the resolver. `tenant_id` names the
    tenant explicitly for an event whose actor has none yet: a claim, a login,
    a refusal of a known principal."""
    event = SecurityEvent(
        event_type=event_type,
        tenant_id=tenant_id
        if tenant_id is not None
        else (principal.tenant_id if principal is not None else None),
        principal_id=principal.principal_id if principal is not None else None,
        principal_kind=principal.label if principal is not None else None,
        principal_subject=principal.subject if principal is not None else None,
        client_address=client_address or client_address_of(request),
        target=target if target is not None else (route_target(request.scope) if request else None),
        detail=detail[:500] if detail else None,
    )
    session.add(event)
    return event


async def record_ingress_rejection(
    event_type: str,
    scope: Scope,
    *,
    policy: IngressPolicy,
    setting: str,
    budget: RefusalBudget | None = None,
) -> None:
    """Persist a Host/Origin refusal before routing — within the budget.

    The guard deliberately runs before credential resolution, so the caller is
    recorded as anonymous and no credential-bearing header is inspected. The
    target is the route template the path matches, or `UNROUTED`: never the path, the
    query string or the request body (rule 20). The method is named only when the
    server declares it, and is `UNDECLARED_METHOD` otherwise (#65).
    This owns its transaction because a rejected request never reaches FastAPI's
    request-scoped database session.

    `budget` bounds the rows (upstream #210; upstream #221 item 3): a refusal past the caller's
    or the instance's per-window bound is counted, not written, and the count
    a rolled-over window left is written as one `REFUSALS_SUPPRESSED` row in the
    same transaction as the next recorded refusal — so an anonymous flood costs
    the database the bound plus one row per window, never a row per request,
    while the first refusals of it keep their address and path. The refusal
    itself is answered whatever the budget says; only the row is in question.
    """
    from app.auth.registry import kept_method

    address = client_address_from_scope(scope, policy)
    summary = 0
    if budget is not None:
        admitted, summary = budget.admit(address)
        if not admitted:
            return
    async with session_scope() as session:
        if summary:
            await record_event(
                session,
                REFUSALS_SUPPRESSED,
                principal=anonymous(),
                detail=f"suppressed={summary} window_s={int(REFUSAL_WINDOW)}",
            )
        await record_event(
            session,
            event_type,
            principal=anonymous(),
            target=route_target(scope),
            # The method as the server spells it, or one fixed word: never the caller's
            # text, so the row always fits `detail` and is always written (rule 20; #65).
            detail=f"method={kept_method(scope.get('method'))} setting={setting}",
            client_address=address,
        )


async def prune_events(
    session: AsyncSession,
    *,
    before: datetime,
) -> int:
    """Delete audit rows older than ``before`` and record the maintenance act.

    This is host-side maintenance, not an HTTP route. The strict ``<`` boundary
    makes a row exactly at the requested cutoff a keeper, and the prune event is
    appended after the delete so it cannot remove itself.
    """
    await acquire_write_gate(session)
    result = await session.execute(delete(SecurityEvent).where(SecurityEvent.occurred_at < before))
    deleted = result.rowcount or 0
    await record_event(
        session,
        AUDIT_PRUNED,
        principal=internal(),
        target="maintenance prune-audit",
        detail=f"deleted={deleted} before={before.isoformat()}",
        client_address="host",
    )
    await session.commit()
    return deleted


# --- automatic retention (upstream #221 item 3) -------------------------------------------

log = logging.getLogger("serialbox.audit")

#: How often the retention task runs while the API is up.
RETENTION_INTERVAL_SECONDS = 24 * 60 * 60


async def prune_retained(days: int) -> int:
    """One retention pass: `prune_events` with a cutoff `days` ago, on a session
    of its own. The host-side `prune-audit` command and this are the same
    delete with the same audit row; this one is what `AUDIT_RETENTION_DAYS`
    schedules."""
    async with get_sessionmaker()() as session:
        return await prune_events(session, before=datetime.now(UTC) - timedelta(days=days))


async def retention_loop(days: int, *, interval: float = RETENTION_INTERVAL_SECONDS) -> None:
    """Prune at start and every `interval` while the process lives. A failed
    pass is logged and the next is still scheduled: retention must not take the
    API down with it, and must not stop because one pass could not run."""
    while True:
        try:
            deleted = await prune_retained(days)
            log.info("audit retention: pruned %d rows older than %d days", deleted, days)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("audit retention pass failed; next in %ss", interval)
        await asyncio.sleep(interval)
