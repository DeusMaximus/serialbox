"""The resolved caller — one `Principal` per request (upstream §5.5).

Every request resolves to exactly one principal, and the app-level dependency
decides allow/deny from the principal's scopes against the route's declared
credential policy. This module is the shape every credential mechanism resolves
to, so the dependency and the scope helper are written once against it.

**A resolved caller carries its principal and its tenant** (rule 15; brief →
*Tenancy readiness*). A browser session, a personal access token and an MCP
grant each belong to one principal record (`app.models.PrincipalRecord`, an
instance record); that principal's membership names its tenant and its role. The
resolver stamps all three here, so everything downstream — today the audit log,
from M1 the visibility rule (rule 11) — reads the tenant from the caller, never
from a fixed id.

The kinds:

| kind       | how it arrives                            | scopes                                  |
|------------|-------------------------------------------|-----------------------------------------|
| `anon`     | no credential                             | none                                    |
| `session`  | session cookie (+ CSRF on unsafe methods) | the role's                              |
| `pat`      | `Authorization: Bearer` access token      | the token's, narrowed by the role's     |
| `mcp`      | bearer from the MCP OAuth path (OIDC)     | read + write, narrowed by the role's    |
| `internal` | raw TCP peer is loopback in the namespace | none — readiness only                   |

**A scope narrows a principal and never widens it** (brief → *Users and
permissions*): what a bearer holds is the intersection of what it was granted
and what its principal's role holds (`effective_scopes`). A user role holds
nothing until M3 defines it, so a user's token or session fails closed.

Only an *absent* credential is `anon`; a credential that is presented and fails
— expired, revoked, malformed, wrong audience — is 401, never a silent
downgrade to `anon`. That distinction lives in the resolver, not here; this
module only names the results.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import StrEnum

from app.models.enums import Role


class Scope(StrEnum):
    """The four scopes (brief → *Users and permissions*). Canonical identifiers —
    they reach token records on the wire, so renaming one is a breaking change.

    `write` implies `read` (`Principal.has_scope`). `admin` and `sensitive` imply
    nothing: an administrator simply holds all four.
    """

    READ = "read"
    WRITE = "write"
    ADMIN = "admin"
    SENSITIVE = "sensitive"


#: What each role holds. The administrator holds everything; a user holds nothing
#: until M3 gives the role its behaviour and the visibility rule exists to filter
#: what it reads — until then a user membership fails closed.
ROLE_SCOPES: dict[Role, frozenset[Scope]] = {
    Role.ADMINISTRATOR: frozenset(Scope),
    Role.USER: frozenset(),
}

#: What an MCP OAuth grant asks for: read and write, never admin or sensitive.
#: The OAuth scope vocabulary on that path is the provider's (`openid`), not
#: ours, so this fixed set stands in for a grant's own scopes.
MCP_GRANT_SCOPES: frozenset[Scope] = frozenset({Scope.READ, Scope.WRITE})


def effective_scopes(role: Role | None, granted: Iterable[Scope]) -> frozenset[Scope]:
    """What a credential granted `granted` holds for a principal in `role`: the
    intersection, so a scope narrows and never widens. No role — a principal
    with no membership — holds nothing."""
    if role is None:
        return frozenset()
    return frozenset(granted) & ROLE_SCOPES[role]


#: `Principal.via` values.
VIA_SESSION = "session"
VIA_BEARER = "bearer"


class PrincipalKind(StrEnum):
    ANON = "anon"
    SESSION = "session"
    PAT = "pat"
    MCP = "mcp"
    INTERNAL = "internal"


@dataclass(frozen=True)
class Principal:
    """A resolved caller. Immutable: a request resolves it once and the
    dependency reads it; nothing mutates a principal in place.

    `subject` is the stable id of the credential behind the caller — the session
    id, the token id, the OAuth subject — carried for audit and left `None` for
    `anon` and `internal`, which have no credential. `principal_id` and
    `tenant_id` are the principal record behind the credential and the tenant its
    membership names; `role` is that membership's role. All three are `None` for
    `anon` and `internal`, and may be `None` on a principal the pytest seam
    injects without a database behind it.
    """

    kind: PrincipalKind
    scopes: frozenset[Scope] = field(default_factory=frozenset)
    subject: str | None = None
    #: How the credential arrived — `"session"` for a cookie, `"bearer"` for a
    #: token in `Authorization`, None for `anon`, `internal` and the pytest
    #: injection seam. The dependency reads it to decide whether the CSRF
    #: controls apply: a cookie-borne unsafe request owes the session-bound token
    #: and an Origin; a bearer-borne one owes neither.
    via: str | None = None
    principal_id: uuid.UUID | None = None
    tenant_id: uuid.UUID | None = None
    role: Role | None = None

    @property
    def cookie_borne(self) -> bool:
        return self.via == VIA_SESSION

    @property
    def bearer_borne(self) -> bool:
        return self.via == VIA_BEARER

    @property
    def signed_in(self) -> bool:
        """A browser session — the kind `GET /auth/session` reports as signed in."""
        return self.kind is PrincipalKind.SESSION

    def has_scope(self, scope: Scope) -> bool:
        """Whether this principal satisfies a required scope. The one implication
        is `write` ⇒ `read`: a write token can read. Admin is not an implication —
        an administrator holds `read` and `write` explicitly, so an admin-only
        route is not silently readable by something that only happens to hold
        admin."""
        if scope in self.scopes:
            return True
        if scope is Scope.READ and Scope.WRITE in self.scopes:
            return True
        return False

    @property
    def label(self) -> str:
        """The name the authorization matrix uses for this principal — `pat:read`,
        `pat:write`, `mcp`, `session`, `anon`, `internal`. The bearer kinds split
        by whether they carry write, which is what the matrix rows vary."""
        if self.kind in (PrincipalKind.PAT, PrincipalKind.MCP):
            tier = "write" if Scope.WRITE in self.scopes else "read"
            return f"{self.kind.value}:{tier}"
        return self.kind.value


# --- factories -----------------------------------------------------------------
# Named constructors so callers (the resolver, the tests' injection seam) build a
# principal by intent rather than by assembling a scope set correctly each time.


def anonymous() -> Principal:
    """No credential. Allowed only on the anonymous families (SPA, `/auth/session`,
    the auth actions, liveness); 401 on every scoped route."""
    return Principal(kind=PrincipalKind.ANON)


def internal() -> Principal:
    """A request whose raw TCP peer is loopback in the API's own namespace: the
    container healthcheck, source-run development. Grants readiness and nothing
    else."""
    return Principal(kind=PrincipalKind.INTERNAL)


def session(
    *,
    role: Role = Role.ADMINISTRATOR,
    principal_id: uuid.UUID | None = None,
    tenant_id: uuid.UUID | None = None,
    subject: str | None = None,
    via: str | None = None,
) -> Principal:
    """A browser session of a principal in `role`. An administrator's holds every
    scope, `admin` included. `via` is `VIA_SESSION` when a real cookie produced
    it (the resolver's call); the test seam leaves it None."""
    return Principal(
        kind=PrincipalKind.SESSION,
        scopes=ROLE_SCOPES[role],
        subject=subject,
        via=via,
        principal_id=principal_id,
        tenant_id=tenant_id,
        role=role,
    )


def administrator(**kwargs) -> Principal:
    """`session(role=Role.ADMINISTRATOR, …)` — the test seam's usual caller."""
    return session(role=Role.ADMINISTRATOR, **kwargs)


def pat(
    *,
    write: bool,
    sensitive: bool = False,
    role: Role = Role.ADMINISTRATOR,
    granted: Iterable[Scope] | None = None,
    principal_id: uuid.UUID | None = None,
    tenant_id: uuid.UUID | None = None,
    subject: str | None = None,
    via: str | None = None,
) -> Principal:
    """A personal access token — a principal's own credential for scripts and
    local MCP clients. `granted` is the token's recorded scope set; without it,
    `write` and `sensitive` describe one (read is always granted). Never admin:
    the token service refuses to mint it. The result holds the intersection with
    the role's scopes. `via` is `VIA_BEARER` when a real `Authorization` header
    produced it; the test seam leaves it None."""
    if granted is None:
        granted = {Scope.READ}
        if write:
            granted.add(Scope.WRITE)
        if sensitive:
            granted.add(Scope.SENSITIVE)
    return Principal(
        kind=PrincipalKind.PAT,
        scopes=effective_scopes(role, granted),
        subject=subject,
        via=via,
        principal_id=principal_id,
        tenant_id=tenant_id,
        role=role,
    )


def mcp(
    *,
    write: bool = True,
    role: Role = Role.ADMINISTRATOR,
    principal_id: uuid.UUID | None = None,
    tenant_id: uuid.UUID | None = None,
    subject: str | None = None,
) -> Principal:
    """An MCP OAuth grant, audience-bound to `/mcp` (OIDC mode only): the
    principal's delegated grant, `MCP_GRANT_SCOPES` narrowed by the role, never
    admin or sensitive. `subject` is the principal's provider subject."""
    granted = MCP_GRANT_SCOPES if write else frozenset({Scope.READ})
    return Principal(
        kind=PrincipalKind.MCP,
        scopes=effective_scopes(role, granted),
        subject=subject,
        principal_id=principal_id,
        tenant_id=tenant_id,
        role=role,
    )
