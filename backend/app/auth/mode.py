"""Which authentication mode a running app is in, as the resolver and the
routes read it (upstream §5.4; upstream #191).

The mode is the operator's `AUTH_MODE`, env-only; `create_app` turns it into
one thing on `app.state` — the configured `OidcProvider` in OIDC mode, nothing
in local mode — and that presence *is* the mode everywhere the app decides by
it: the family-3 routes answer 404 in the other mode, the lifespan warms and
announces by it, and the resolver refuses a browser session minted in the other
mode (a session is authority only in the mode that minted it; Codex upstream #209 round
1, f1), and in OIDC mode one whose principal is bound at another issuer (#101). One
source, so a test can build an OIDC-mode app beside the shipped local one in the same
process.
"""

from __future__ import annotations

from starlette.applications import Starlette

from app.models.enums import AuthMode

#: The `app.state` attribute holding the configured `OidcProvider` — set by
#: `create_app` in OIDC mode, absent in local mode.
OIDC_PROVIDER_ATTR = "oidc_provider"


def auth_mode_of(app: Starlette) -> AuthMode:
    """The mode this app runs in, read from the provider's presence."""
    if getattr(app.state, OIDC_PROVIDER_ATTR, None) is not None:
        return AuthMode.OIDC
    return AuthMode.LOCAL


def configured_issuer(app: Starlette) -> str | None:
    """The issuer this app's sign-in is bound to: the configured provider's, in OIDC
    mode; None in local mode. A browser session or an MCP grant of OIDC mode is
    authority only while its principal's stored issuer is this one (#101)."""
    provider = getattr(app.state, OIDC_PROVIDER_ATTR, None)
    return provider.issuer if provider is not None else None
