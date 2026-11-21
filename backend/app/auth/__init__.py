"""Authentication and authorization (copied from the source's M6, upstream §5.5–upstream §5.6,
and made tenant-aware by #2).

Kept in one package so the principal model, the scopes, and the route policy
registry are declared once and read everywhere:

- `principal` — the resolved caller: `anon`, `session`, `pat`, `mcp`,
  `internal`, each carrying its principal record, tenant and role; the four
  scopes with `write` implying `read`.
- `registry` — the route policy registry (upstream §5.5, "declared once, enumerated by
  test"): for every effective REST route and every MCP tool, the family, the
  credential policy the dependency enforces, the declared methods, the permitted
  external spellings, and the response profile. The dependency, the ingress
  template's rejection list and the T1/T2 matrix all read it; the enumeration
  test fails on anything undeclared.

The credential *mechanisms* that turn a request into a non-anonymous principal
are local sign-in and browser OIDC (`app/services/auth.py`, `app/services/
oidc.py`), personal access tokens (`app/services/tokens.py`) and MCP OAuth
(`app/auth/mcp_oauth.py`).
"""

from app.auth.principal import (
    Principal,
    PrincipalKind,
    Scope,
    administrator,
    anonymous,
    internal,
    mcp,
    pat,
    session,
)

__all__ = [
    "Principal",
    "PrincipalKind",
    "Scope",
    "administrator",
    "anonymous",
    "internal",
    "mcp",
    "pat",
    "session",
]
