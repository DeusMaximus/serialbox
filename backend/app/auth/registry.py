"""The route policy registry (upstream §5.5, "default deny, explicit allow, declared once,
enumerated by test").

Nothing in the route table can supply an authorization policy: upstream §5.1 counts
fifteen top-level entries, eight of them FastAPI's lazy `_IncludedRouter`
wrappers, expanding to the effective routes plus the MCP mount, and `/docs` and
`/openapi.json` are the same route type with the same flags yet want different
exposure. So the policy is *declared* here, once, and three things read it:

- the app-level default-deny dependency (`app/auth/dependency.py`, upstream #187 phase C),
  matched on the **resolved endpoint** — never the URL string, so no encoding or
  doubled slash can select a different policy than the handler it reaches;
- the ingress template's rejection list (generated from the declared external
  spellings, replacing item 1's typed list — the phase that lands with the nginx
  generation);
- the T1/T2 authorization matrix, generated from the registry so a new route
  without a declaration fails the enumeration test rather than waiting for a
  reviewer.

The enumeration test (`tests/test_route_policy.py`) walks every effective route,
every route under a mount and every registered MCP tool and fails naming
anything the registry does not declare — which is what makes the M8 `/public/*`
handlers, or a new router, a deliberate act rather than an accident. The index
build itself refuses a route graph a declaration cannot describe: two routes on
one dispatch entry, one endpoint on two routes, a route type the walk does not
know (Codex upstream #198 round 2, f2).

**What M6-2 populated.** Every route that existed then, plus the MCP tool scope
map. The family-2/3 auth routes arrived with upstream #188 and the family-6 token routes
with upstream #189 (their declarations are below, beside the routers that add them); the
family-8 OAuth routes and their protocol roles with upstream #192 (`DISCOVERY_ROUTES`
for the three root documents, `MCP_OAUTH_ROUTES` for the six routes under the
mount — declared by path, because the same paths exist in both authentication
modes: FastMCP's handlers in OIDC mode, a 404 of their own in local mode).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field

from fastapi import FastAPI
from fastapi.routing import APIRoute
from starlette.routing import BaseRoute, Mount, Route

from app.auth.principal import Principal, Scope
from app.config import AUTH_MODES

# --- the policy value ------------------------------------------------------------


class CredentialPolicy:
    """What the app-level dependency requires of a route's principal. A small
    closed set, because the dependency is a switch over exactly these:

    - `ANONYMOUS` — allowed with no credential (SPA, `/auth/session`, the auth
      actions, liveness). A presented-and-failed credential is still 401 (the
      resolver decides that before the dependency sees a principal).
    - `READ` / `WRITE` / `ADMIN` — the named scope is required; `anon` is 401 and
      an authenticated principal without the scope is 403.
    - `INTERNAL` — the raw TCP peer must be loopback; any other peer gets the
      same 404 an unrouted path earns (readiness is not something to hand to
      whoever can reach the port, upstream §5.5 family 10).
    - `MCP_TRANSPORT` — bearer only, with the per-tool scope check inside the
      tool wrapper (the REST dependency does not wrap the mount); a cookie never
      authenticates here (upstream §5.5 family 7).
    - `PROTOCOL` — family 8: FastMCP owns the route in OIDC mode, and in local
      mode the same path answers its own 404 (upstream #192); anonymous by protocol, so
      the resource-bearer dependency never wraps it and the pre-routing gate
      resolves no principal under its namespace.

    Values are the identifiers used in the matrix and audit; stable.
    """

    ANONYMOUS = "anonymous"
    READ = "read"
    WRITE = "write"
    ADMIN = "admin"
    INTERNAL = "internal"
    MCP_TRANSPORT = "mcp_transport"
    PROTOCOL = "protocol"


class ProtocolRole:
    """What a route under the MCP mount does in the OAuth protocol (upstream §5.5 family
    7/8; upstream #192) — declared so the matrix drives each role with its own state (a
    registered client, a transaction, a binding cookie) rather than one
    injected `anon`, and so a reader of the registry knows which handler owns
    which secret:

    - `TRANSPORT` — the streamable-HTTP endpoint, bearer only (family 7).
    - `DISCOVERY` — the RFC 8414 / RFC 9728 documents at the root; anonymous by
      protocol, publicly cacheable.
    - `REGISTRATION` — dynamic client registration (RFC 7591).
    - `AUTHORIZATION` — the authorization endpoint: client and PKCE validation,
      the redirect-URI binding per client kind, then the consent page.
    - `CONSENT` — the consent transaction: its own state cookie and form token.
    - `CALLBACK` — the provider's return: the binding cookie, the upstream code
      exchange, the client's code.
    - `TOKEN` — the token endpoint: codes and refresh tokens for the proxy's own
      pair; the identity binding is checked here before anything is minted.
    - `REVOCATION` — RFC 7009, forwarded upstream when the provider offers it.
    """

    TRANSPORT = "transport"
    DISCOVERY = "discovery"
    REGISTRATION = "registration"
    AUTHORIZATION = "authorization"
    CONSENT = "consent"
    CALLBACK = "callback"
    TOKEN = "token"
    REVOCATION = "revocation"


#: The scope a `READ`/`WRITE`/`ADMIN` credential policy requires. `ANONYMOUS`,
#: `INTERNAL`, `MCP_TRANSPORT` and `PROTOCOL` are not scope decisions and map to
#: nothing here.
_POLICY_SCOPE: dict[str, Scope] = {
    CredentialPolicy.READ: Scope.READ,
    CredentialPolicy.WRITE: Scope.WRITE,
    CredentialPolicy.ADMIN: Scope.ADMIN,
}


@dataclass(frozen=True)
class ResponseProfile:
    """The non-authorization attributes of a route's response the registry pins,
    so the matrix asserts them and a library change that alters one is noticed
    (upstream §5.5). M6-2 uses `no_store`; the cookie/challenge/caching fields are here
    for upstream #188/#192 to fill without reshaping the type.

    `no_store` — `Cache-Control: no-store`. Every collection and auth response
    carries it (upstream §5.6, credential leakage; T10): a read that a `no-store` header
    keeps out of a shared cache cannot leak the collection to the next user of a
    proxy. The SPA shell, liveness and readiness do not (static assets cache;
    `/healthz` and `/readyz` carry nothing worth withholding).

    The profile is **enforced** on the final response, not defaulted: whatever
    `Cache-Control` a handler or a library set is replaced with the declaration —
    `no-transform` alone survives beside `no-store` — so nothing downstream can
    weaken it (Codex upstream #198 round 2, f1). It is applied **adjacent to the router
    that selects the route** (round 3, f1): for the app's own routes by
    `ResponseProfileMiddleware`, the innermost middleware, which reads the
    endpoint FastAPI's router recorded in the very dict it holds; for every
    route under a mount by a `RouteBinding` on the route itself, below whatever
    middleware the child stacks above its routes — so a middleware that copies
    the scope, which the ASGI contract permits, can lose neither. A profile that
    makes no demand leaves the handler's header as it is.
    """

    no_store: bool = False
    #: `public, max-age=…` for discovery documents (upstream #192). None → no explicit
    #: caching directive from the app.
    cache: str | None = None

    def __post_init__(self) -> None:
        if self.no_store and self.cache is not None:
            raise ValueError(
                "a response profile is no-store or declares a cache directive, not both"
            )

    @property
    def cache_control(self) -> str | None:
        """The `Cache-Control` value this profile requires on the final response,
        or None when it makes no demand and the response keeps whatever the
        handler set."""
        if self.no_store:
            return "no-store"
        return self.cache


@dataclass(frozen=True)
class RoutePolicy:
    """The declared policy for one effective route (or the MCP mount).

    `family` is upstream §5.5's route-family number. `credential` is the `CredentialPolicy`
    the dependency enforces. `methods` is the route's declared effective method
    set, pinned so a library release that adds `OPTIONS` or `HEAD` fails the
    enumeration test instead of being accepted silently. `spellings` is the set
    of external spellings the ingress forwards to this route — everything else is
    404 before the generic `/api/` location (upstream §5.5, "one spelling per family").
    """

    family: int
    credential: str
    methods: frozenset[str] = field(default_factory=frozenset)
    response: ResponseProfile = field(default_factory=ResponseProfile)
    #: A bearer-borne principal is refused (403) even though the credential
    #: policy would admit it — the family-3 auth actions (upstream §5.5): a token cannot
    #: log in, log out or claim the instance; those are a browser's, and a
    #: `pat:*` column in the matrix reads 403 there while family 2 admits it.
    bearer_refused: bool = False
    #: The authentication modes the route exists in (upstream §5.4; upstream #191). A route
    #: outside its mode is registered and answers 404 itself — the local
    #: password actions in OIDC mode, the OIDC start/callback in local mode —
    #: so the anonymous fallback never turns a mode into a challenge (upstream §5.5).
    #: Declared so the matrix can drive the mode axis (T1) rather than infer it.
    modes: frozenset[str] = field(default_factory=lambda: frozenset(AUTH_MODES))
    #: The external spellings nginx forwards here. For a family-4/5/6 route this
    #: is `/api/<path>`; for the root-canonical routes (`/openapi.json`, the MCP
    #: mount, `/.well-known/*`) it is the root spelling; `internal` marks a route
    #: reachable only from inside (readiness). Used by the ingress generation and
    #: T2; declared here so the rejection list is not hand-maintained.
    spellings: frozenset[str] = field(default_factory=frozenset)
    #: The `ProtocolRole` for a route under the MCP mount or a discovery
    #: document (upstream #192); None for a REST route.
    role: str | None = None
    #: The most bytes a request body to this route may carry (upstream #221 item 1):
    #: declared for every anonymous route that takes one, enforced before any
    #: parser by the pre-routing gate (the app's routes) and the protocol guards
    #: (the mount's), and rendered into the bundled nginx as
    #: `client_max_body_size` on the same route. None: the ingress's general cap.
    max_body_bytes: int | None = None

    @property
    def required_scope(self) -> Scope | None:
        return _POLICY_SCOPE.get(self.credential)

    def permits(self, principal: Principal) -> bool:
        """Whether the app-level dependency lets this principal reach the route.
        The scope decision only; the resolver has already turned a
        presented-and-failed credential into a 401 before this runs, and the
        `INTERNAL`/`MCP_TRANSPORT`/`PROTOCOL` policies are decided outside the
        scope switch (peer for readiness, the tool wrapper for MCP)."""
        scope = self.required_scope
        if scope is None:
            # ANONYMOUS permits everyone; INTERNAL/MCP_TRANSPORT/PROTOCOL are not
            # this switch's decision and are handled by their own guards.
            return self.credential == CredentialPolicy.ANONYMOUS
        return principal.has_scope(scope)


# --- effective-route enumeration -------------------------------------------------


class UndeclaredRouteError(RuntimeError):
    """An effective route no rule in this module classifies — or a route type the
    walk cannot enumerate. Raised at index build so a route lands with a policy
    or not at all: the enumeration test's failure, surfaced the moment the app
    is built rather than at first request."""


class DuplicateRouteError(RuntimeError):
    """Two effective routes that cannot both carry their declared policy: the same
    dispatch entry (path pattern and method) twice, where Starlette serves the
    first and the second's policy describes nothing a request can reach; or one
    endpoint callable on two routes, where the endpoint-keyed lookup could hold
    only one policy. Refused at build (Codex upstream #198 round 2, f2A)."""


@dataclass(frozen=True)
class EffectiveRoute:
    """One resolved leaf route of the FastAPI app itself: the path a client sees
    at the app, the methods, the endpoint callable (the runtime match key), and
    the router tags used to classify it. The REST dependency runs for these."""

    path: str
    methods: frozenset[str]
    endpoint: object
    tags: tuple[str, ...]
    name: str


@dataclass(frozen=True)
class MountedRoute:
    """One leaf route under a `Mount` (the `/mcp` child): the full external path,
    its declared methods — empty for a raw ASGI endpoint, Starlette's
    `methods=None`, whose accepted verbs only its implementation knows, which is
    why `tests/test_route_policy.py` pins those behaviourally — the endpoint
    callable, and Starlette's name. The REST dependency does not wrap these (they
    are FastMCP's), but the enumeration must *see* and *declare* them, or a route
    added under the mount lands unlisted (Codex upstream #198 f2), and the response
    middleware needs the endpoint to stamp the mount's declared profile."""

    path: str
    methods: frozenset[str]
    endpoint: object
    name: str
    #: The route (or bare-callable `Mount`) object whose `.app` Starlette invokes;
    #: `bind_route_policies` wraps it, so the child's own send carries the profile
    #: and the declared verbs are enforced before the child's implementation runs.
    route: object = field(default=None, compare=False, repr=False)


def _walk(
    routes: Sequence[BaseRoute], prefix: str, *, mounted: bool
) -> Iterator[EffectiveRoute | MountedRoute]:
    """Every leaf under `routes`: included routers expanded, mounts descended
    (nested ones too). A route type the walk does not know is refused, not
    skipped — a `WebSocketRoute` or a `Host` passed over silently would be the
    same hole as an undeclared route."""
    for route in routes:
        if type(route).__name__ == "_IncludedRouter":
            # FastAPI's lazy include wrapper: the real routes live on the wrapped
            # APIRouter, offset by the include's prefix. Recurse so a nested
            # include is expanded too (there are none today; cheap insurance).
            context = route.include_context  # type: ignore[attr-defined]
            yield from _walk(
                route.original_router.routes,  # type: ignore[attr-defined]
                prefix + context.prefix,
                mounted=mounted,
            )
        elif isinstance(route, Mount):
            # `Mount.routes` is the mounted app's route table — empty when the
            # mounted app is a bare ASGI callable, in which case the mount itself
            # is the leaf and its app is what Starlette puts in `scope["endpoint"]`.
            sub_routes = route.routes
            if sub_routes:
                yield from _walk(sub_routes, prefix + route.path, mounted=True)
            else:
                yield MountedRoute(
                    path=prefix + route.path,
                    methods=frozenset(),
                    endpoint=route.app,
                    name=route.name or type(route.app).__name__,
                    route=route,
                )
        elif isinstance(route, Route):
            path = prefix + route.path
            methods = frozenset(route.methods or ())
            if mounted:
                yield MountedRoute(
                    path=path,
                    methods=methods,
                    endpoint=route.endpoint,
                    name=route.name,
                    route=route,
                )
            else:
                # An APIRoute carries its router's tags; the auto Starlette routes
                # (/openapi.json, /docs, /redoc, /docs/oauth2-redirect) carry none
                # and classify by name, as do /healthz and /readyz.
                tags = tuple(str(t) for t in route.tags) if isinstance(route, APIRoute) else ()
                yield EffectiveRoute(
                    path=path, methods=methods, endpoint=route.endpoint, tags=tags, name=route.name
                )
        else:
            raise UndeclaredRouteError(
                "route policy registry cannot enumerate a "
                f"{type(route).__name__} at {prefix}{getattr(route, 'path', '?')}"
            )


def iter_effective_routes(app: FastAPI) -> Iterator[EffectiveRoute]:
    """Every effective leaf route of the FastAPI app itself, included routers
    expanded — the routes the endpoint-keyed REST dependency runs for. Routes
    under a `Mount` are family 7/8, guarded by FastMCP and the tool wrappers;
    `iter_mounted_routes` enumerates those."""
    for leaf in _walk(app.routes, "", mounted=False):
        if isinstance(leaf, EffectiveRoute):
            yield leaf


def iter_dispatch_order(app: FastAPI) -> Iterator[EffectiveRoute | Mount]:
    """The app's own dispatch order, one entry per thing Starlette's router
    tries in turn: an included router expanded to its effective leaves in
    place, a plain route as a leaf, a `Mount` as itself — the child owns
    everything beneath it, so for dispatch the mount is the unit, not its
    routes. Read by the pre-routing gate (`app/auth/prerouting.py`, upstream #204) to
    decide what a request *would* reach before the router runs; the same walk
    the registry enumerates, so the gate cannot describe a route the registry
    does not."""
    for route in app.routes:
        if isinstance(route, Mount):
            yield route
        else:
            for leaf in _walk([route], "", mounted=False):
                if isinstance(leaf, EffectiveRoute):
                    yield leaf


def iter_route_templates(app: FastAPI) -> Iterator[tuple[str, frozenset[str]]]:
    """Every leaf route's path template and methods, the app's own and those under
    its mounts, in the order Starlette tries them: what `security_event.target`
    names a request by (`app.services.audit.route_target`; rule 20)."""
    for leaf in _walk(app.routes, "", mounted=False):
        yield leaf.path, leaf.methods


def iter_mounted_routes(app: FastAPI) -> Iterator[MountedRoute]:
    """Every leaf route under every `Mount`, nested mounts descended, so the
    enumeration covers the child HTTP surface as well as the REST leaves. The
    child owns its own auth (family 7/8); this enumerates it, it does not wrap
    it in the resource-bearer dependency."""
    for leaf in _walk(app.routes, "", mounted=False):
        if isinstance(leaf, MountedRoute):
            yield leaf


# --- the declarations ------------------------------------------------------------
#
# Classification is by router tag and method, with the handful of per-route
# exceptions stated explicitly. Each effective route resolves to exactly one
# policy; `build_route_index` proves the totality and the enumeration test guards
# it. A new router picks up a family here or fails the test — it cannot land
# unclassified.

#: Routers whose GETs are inventory reads (family 4) and whose other verbs are
#: inventory writes (family 5).
_COLLECTION_TAGS: frozenset[str] = frozenset({"references", "items", "containment", "acquisitions"})

_SAFE = frozenset({"GET", "HEAD"})

_NO_STORE = ResponseProfile(no_store=True)

#: Family 13 (upstream §5.5): everything else under `/api/` — an unrouted path, a wrong
#: verb, a scoped route reached with no credential. Not a route, so not a
#: `RoutePolicy`: the pre-routing gate (`app/auth/prerouting.py`, upstream #204) refuses
#: an anonymous caller there with the dependency's own 401, and this is the
#: profile that refusal carries — the router never ran, so the innermost
#: middleware has no endpoint to stamp from.
UNROUTED_PROFILE = _NO_STORE


def _classify(route: EffectiveRoute) -> RoutePolicy | None:
    """The policy for one effective route, or None if nothing declares it (which
    the enumeration test turns into a failure naming the route)."""
    is_safe = route.methods <= _SAFE
    api_spelling = frozenset({f"/api{route.path}"})
    tags = set(route.tags)

    # The root discovery documents (family 8; upstream #192): declared by path, in both
    # modes. The declaration pins the verbs Starlette's metadata serves, so an
    # SDK release that adds or drops one fails the build, not the matrix.
    if route.path in DISCOVERY_ROUTES:
        declared = DISCOVERY_ROUTES[route.path]
        if route.methods != declared.methods:
            raise UndeclaredRouteError(
                f"{route.path} serves {_method_label(route.methods)} but the registry "
                f"declares {_method_label(declared.methods)}"
            )
        return declared

    # Liveness and readiness — declared by endpoint name; they carry no tag.
    if route.name == "healthz":
        return RoutePolicy(9, CredentialPolicy.ANONYMOUS, route.methods, spellings=api_spelling)
    if route.name == "readyz":
        # Reachable only from inside; the ingress rejects /api/readyz (family 10).
        return RoutePolicy(
            10, CredentialPolicy.INTERNAL, route.methods, spellings=frozenset({"internal"})
        )

    # Schema and docs (family 11): FastAPI's generated handlers, root-canonical.
    # `collection:read` after the flip; upstream #188 disables the generated handlers and
    # re-registers them guarded, and drops `/docs/oauth2-redirect` (declared here
    # for coverage until it does).
    if route.name in {"openapi", "swagger_ui_html", "redoc_html", "swagger_ui_redirect"}:
        root = {
            "openapi": "/openapi.json",
            "swagger_ui_html": "/api/docs",
            "redoc_html": "/api/redoc",
            "swagger_ui_redirect": "/api/docs/oauth2-redirect",
        }[route.name]
        return RoutePolicy(
            11, CredentialPolicy.READ, route.methods, _NO_STORE, spellings=frozenset({root})
        )

    if "meta" in tags:
        return RoutePolicy(
            4, CredentialPolicy.READ, route.methods, _NO_STORE, spellings=api_spelling
        )

    if "auth" in tags:
        # Local authentication (upstream §5.5 families 2–3; upstream #188). Anonymous at the
        # dependency: `GET /auth/session` bootstraps the SPA and each action does
        # its own check (the setup token, the password, the presented session).
        # `no-store` — the session response carries the CSRF token. Family 2 is
        # the read, family 3 the actions; both are anonymous, so the split is
        # documentation the matrix asserts, not a scope difference.
        family = 2 if route.path == "/auth/session" else 3
        if route.path in LOCAL_MODE_ROUTES:
            modes = frozenset({"local"})
        elif route.path in OIDC_MODE_ROUTES:
            modes = frozenset({"oidc"})
        else:
            modes = frozenset(AUTH_MODES)
        return RoutePolicy(
            family,
            CredentialPolicy.ANONYMOUS,
            route.methods,
            _NO_STORE,
            spellings=api_spelling,
            # A token is not a browser: the actions refuse a bearer (403), the
            # session read admits one and reports `anonymous` (upstream §5.5, upstream #189).
            bearer_refused=(family == 3),
            modes=modes,
            max_body_bytes=AUTH_BODY_LIMIT if route.path in AUTH_BODY_ROUTES else None,
        )

    if "auth-tokens" in tags:
        # Personal access token management (upstream §5.5 family 6; upstream #189): mint, list,
        # revoke — `admin`, and a bearer is refused outright, so only a signed-in
        # administrator's session reaches it and a token cannot mint a token even
        # if one ever held `admin`. `no-store`: a mint response carries the
        # secret, once.
        return RoutePolicy(
            6,
            CredentialPolicy.ADMIN,
            route.methods,
            _NO_STORE,
            spellings=api_spelling,
            bearer_refused=True,
        )

    if "settings" in tags:
        # GET is a read (family 4); PATCH reconfigures the instance and is admin
        # (family 6). No token holds admin, so a token cannot change settings.
        credential = CredentialPolicy.READ if is_safe else CredentialPolicy.ADMIN
        family = 4 if is_safe else 6
        return RoutePolicy(family, credential, route.methods, _NO_STORE, spellings=api_spelling)

    if tags & _COLLECTION_TAGS:
        credential = CredentialPolicy.READ if is_safe else CredentialPolicy.WRITE
        family = 4 if is_safe else 5
        return RoutePolicy(family, credential, route.methods, _NO_STORE, spellings=api_spelling)

    return None


#: Family-3 actions that exist in one authentication mode only (upstream §5.4; upstream #191):
#: the password claim and login are local mode's, the provider round trip is
#: OIDC mode's. Everything else in families 2–3 exists in both.
LOCAL_MODE_ROUTES: frozenset[str] = frozenset({"/auth/setup", "/auth/login"})
OIDC_MODE_ROUTES: frozenset[str] = frozenset({"/auth/oidc/start", "/auth/oidc/callback"})

#: Body budgets (upstream #221 item 1). The family-3 actions carry a JSON body of a
#: token and a password — a few hundred bytes; the schema admits a 4096-char
#: password, which JSON-escaped is under 32 KiB. A protocol route's form or
#: registration document — a PKCE verifier, a `private_key_jwt` assertion, an
#: inline `jwks` — is a few KiB. Whole multiples of 1 KiB, so nginx spells them.
AUTH_BODY_LIMIT = 32 * 1024
PROTOCOL_BODY_LIMIT = 16 * 1024
#: The family-3 routes that take a body, by path — declared statically so the
#: ingress render needs no live app; `tests/test_body_limits.py` holds it equal
#: to the live route table (every unsafe family-3 route is here, nothing else).
AUTH_BODY_ROUTES: tuple[str, ...] = (
    "/auth/setup",
    "/auth/login",
    "/auth/logout",
    "/auth/oidc/start",
)


#: Where the FastMCP child is mounted (upstream §2). The registry's paths under it are
#: the external spellings — `/mcp/authorize`, not the child's `/authorize`.
MCP_MOUNT = "/mcp"

#: The MCP mount (family 7). Declared separately because it is not an
#: endpoint-keyed FastAPI route: bearer only, the per-tool scope check lives in
#: the tool wrapper, and a cookie never authenticates here. `/mcp/` is the
#: canonical spelling; bare `/mcp` is an ingress-only rewrite (upstream §5.5/upstream §8).
MCP_TRANSPORT_POLICY = RoutePolicy(
    7,
    CredentialPolicy.MCP_TRANSPORT,
    frozenset({"GET", "POST", "DELETE"}),
    _NO_STORE,
    spellings=frozenset({"/mcp/", "/mcp"}),
    role=ProtocolRole.TRANSPORT,
)

#: Discovery documents are public by protocol and cacheable (RFC 8414 §3): the
#: SDK sets exactly this, and the profile pins it (T10 asserts it instead of
#: `no-store`).
_PUBLIC_DISCOVERY = ResponseProfile(cache="public, max-age=3600")


def _protocol(
    path: str,
    methods: Iterable[str],
    role: str,
    response: ResponseProfile = _NO_STORE,
    *,
    max_body_bytes: int | None = None,
) -> RoutePolicy:
    """A family-8 declaration: anonymous by protocol (FastMCP's handlers decide
    everything; the REST dependency never runs), `no-store` unless said
    otherwise, one external spelling — the path itself — and, for a route that
    takes a body, its budget."""
    return RoutePolicy(
        8,
        CredentialPolicy.PROTOCOL,
        frozenset(methods),
        response,
        spellings=frozenset({path}),
        role=role,
        max_body_bytes=max_body_bytes,
    )


#: The three root discovery documents (upstream §5.5 family 8; upstream #192), installed on the
#: **parent** app by `main.py` from FastMCP's `get_well_known_routes(...)` for
#: `base_url=…/mcp` — the authorization-server document (RFC 8414, path-aware),
#: its OpenID alias (which ChatGPT web reads), and the protected-resource
#: document (RFC 9728; the resource is `…/mcp/`, trailing slash included). The
#: bare `/.well-known/openid-configuration` FastMCP also emits is **pruned**:
#: its document names `…/mcp` as the issuer, which a bare-root lookup cannot
#: match, and no client asked for it (the spike). `HEAD` is Starlette's, added
#: beside `GET`. In local mode the same paths are registered and answer 404
#: themselves (`mcp_oauth.NotInThisMode`). Anonymous by protocol: the
#: pre-routing gate resolves no principal under `PROTOCOL_NAMESPACES`.
DISCOVERY_ROUTES: dict[str, RoutePolicy] = {
    path: _protocol(path, ("GET", "HEAD", "OPTIONS"), ProtocolRole.DISCOVERY, _PUBLIC_DISCOVERY)
    for path in (
        "/.well-known/oauth-authorization-server/mcp",
        "/.well-known/openid-configuration/mcp",
        "/.well-known/oauth-protected-resource/mcp/",
    )
}

#: The protocol routes under the mount (upstream §5.5 family 8; upstream #192), by external
#: spelling: FastMCP's handlers in OIDC mode, a 404 of their own in local mode.
#: The verbs are the declaration — `mcp_oauth.declare_child_verbs` clears the
#: SDK routes' own metadata so the `RouteBinding` is the one boundary, as for
#: the transport — and every response is `no-store` (upstream §5.6 credential leakage;
#: T10): the consent page and its form result, the callback's redirect, the
#: token and revocation responses, and each one's failures. `HEAD` is declared
#: nowhere here: none of these is a document. The child's `/mcp/.well-known/*`
#: aliases are pruned before mounting and so declared nowhere.
MCP_OAUTH_ROUTES: dict[str, RoutePolicy] = {
    f"{MCP_MOUNT}/register": _protocol(
        f"{MCP_MOUNT}/register",
        ("POST", "OPTIONS"),
        ProtocolRole.REGISTRATION,
        max_body_bytes=PROTOCOL_BODY_LIMIT,
    ),
    f"{MCP_MOUNT}/authorize": _protocol(
        f"{MCP_MOUNT}/authorize",
        ("GET", "POST"),
        ProtocolRole.AUTHORIZATION,
        max_body_bytes=PROTOCOL_BODY_LIMIT,
    ),
    f"{MCP_MOUNT}/consent": _protocol(
        f"{MCP_MOUNT}/consent",
        ("GET", "POST"),
        ProtocolRole.CONSENT,
        max_body_bytes=PROTOCOL_BODY_LIMIT,
    ),
    f"{MCP_MOUNT}/auth/callback": _protocol(
        f"{MCP_MOUNT}/auth/callback", ("GET",), ProtocolRole.CALLBACK
    ),
    f"{MCP_MOUNT}/token": _protocol(
        f"{MCP_MOUNT}/token",
        ("POST", "OPTIONS"),
        ProtocolRole.TOKEN,
        max_body_bytes=PROTOCOL_BODY_LIMIT,
    ),
    f"{MCP_MOUNT}/revoke": _protocol(
        f"{MCP_MOUNT}/revoke",
        ("POST", "OPTIONS"),
        ProtocolRole.REVOCATION,
        max_body_bytes=PROTOCOL_BODY_LIMIT,
    ),
}


def _classify_mounted(route: MountedRoute) -> RoutePolicy | None:
    """The policy for one route under a mount, or None if nothing declares it:
    the streamable-HTTP transport at `/mcp/` (family 7) and the six protocol
    routes of `MCP_OAUTH_ROUTES` (family 8; upstream #192). Anything else under a mount
    is undeclared and fails the build — the round-1 probe route
    (`/mcp/review-undeclared`) is refused here, not only by the test's
    snapshot."""
    if route.path == "/mcp/":
        return MCP_TRANSPORT_POLICY
    return MCP_OAUTH_ROUTES.get(route.path)


# --- MCP tool scopes -------------------------------------------------------------
#
# The scope each MCP tool requires, read by the scope middleware every
# `tools/call` passes through. Read tools hold `read`; every mutating tool holds
# `write`, so a read grant cannot mutate through a tool (upstream §5.6, scope
# escalation); a tool that returns a sensitive field holds `sensitive`. The
# enumeration test pairs this map against the live tool registry and fails
# on a tool that is registered but unlisted, or listed but gone.

MCP_TOOL_SCOPES: dict[str, Scope] = {
    # reads
    "get_meta": Scope.READ,
    "get_item": Scope.READ,
    "search": Scope.READ,
    "get_system": Scope.READ,
    "get_acquisition": Scope.READ,
}


# --- request methods (#65) -------------------------------------------------------
#
# A request's method is text the caller chooses, and what the server keeps (a
# `security_event` row, uvicorn's access record, nginx's access line) holds only text
# the server owns (rule 20). So a kept record names a method only when it is one of
# these, spelled as the server spells it, and says `UNDECLARED_METHOD` for anything
# else. Methods are case-sensitive (RFC 9110 §9.1): `get` is not `GET`, and no route
# answers it.

#: Every verb the server declares anywhere: the app's routes, the MCP transport, the
#: protocol routes under the mount and the discovery documents (whose `HEAD` and
#: `OPTIONS` the server answers). Declared statically so the ingress render needs no
#: live app; `tests/test_request_methods.py` holds it equal to the live route table
#: and the declarations above, in both directions. In render order.
DECLARED_METHODS: tuple[str, ...] = ("GET", "HEAD", "POST", "PATCH", "DELETE", "OPTIONS")

#: What a kept record says in place of a method outside `DECLARED_METHODS`, the empty
#: one included. Lower-case, so it is never one of them.
UNDECLARED_METHOD = "undeclared"

_KEPT_METHODS: dict[str, str] = {method: method for method in DECLARED_METHODS}


def kept_method(method: object) -> str:
    """The method as a kept record may name it: the server's own spelling of a declared
    verb, or `UNDECLARED_METHOD`. Never the caller's text, whatever it holds or however
    long it is, so a record that names it always fits where it is kept."""
    if not isinstance(method, str):
        return UNDECLARED_METHOD
    return _KEPT_METHODS.get(method, UNDECLARED_METHOD)


# --- the index -------------------------------------------------------------------


_PATH_PARAMETER = re.compile(r"\{[^}]*\}")


def dispatch_pattern(path: str) -> str:
    """A route path with its parameter names (and convertors) erased:
    `/items/{item_id}` and `/items/{id}` compile to the same matcher, so they are
    one dispatch entry and the second registered is unreachable."""
    return _PATH_PARAMETER.sub("{}", path)


def _method_label(methods: Iterable[str]) -> str:
    return ",".join(sorted(methods)) or "*"


class _DispatchTable:
    """The (path pattern, methods) entries and the endpoints claimed so far, so a
    second route on an entry — or a raw `*` route beside a method-specific one on
    the same pattern, either of which leaves the other partly or wholly
    unreachable — and a shared endpoint are named rather than absorbed."""

    def __init__(self) -> None:
        self._by_pattern: dict[str, list[tuple[frozenset[str], str]]] = {}
        self._by_endpoint: dict[object, str] = {}
        self.conflicts: list[str] = []

    def claim(self, path: str, methods: frozenset[str], endpoint: object, label: str) -> None:
        pattern = dispatch_pattern(path)
        for other_methods, other in self._by_pattern.get(pattern, ()):
            if not methods or not other_methods or methods & other_methods:
                self.conflicts.append(f"{label} shares dispatch entry {pattern} with {other}")
        self._by_pattern.setdefault(pattern, []).append((methods, label))
        if endpoint in self._by_endpoint:
            self.conflicts.append(f"{label} shares its endpoint with {self._by_endpoint[endpoint]}")
        else:
            self._by_endpoint[endpoint] = label


@dataclass(frozen=True)
class RouteIndex:
    """The resolved registry: every effective REST route's endpoint mapped to its
    policy (`by_endpoint` — what the dependency and the innermost middleware
    read), every mounted route's endpoint mapped to its policy
    (`mounted_by_endpoint` — what `bind_route_policies` binds onto the child's
    routes; the dependency never runs there), and the enumerated routes both
    were built from. The enumeration test walks
    these against the live routes and `MCP_TOOL_SCOPES` against the live tool
    registry."""

    by_endpoint: dict[object, RoutePolicy]
    routes: tuple[EffectiveRoute, ...]
    mounted_by_endpoint: dict[object, RoutePolicy] = field(default_factory=dict)
    mounted_routes: tuple[MountedRoute, ...] = ()
    mcp: RoutePolicy = MCP_TRANSPORT_POLICY

    def policy_for(self, endpoint: object) -> RoutePolicy | None:
        """The policy for one of the app's own routes — what the REST dependency
        enforces and the innermost middleware stamps. A mounted endpoint answers
        None here: the dependency does not wrap the child (its credential policy
        is FastMCP's to enforce) and its response profile is bound onto the
        route itself from `mounted_by_endpoint`."""
        return self.by_endpoint.get(endpoint)


def build_route_index(app: FastAPI) -> RouteIndex:
    """Resolve every effective route — REST leaves and the routes under every
    mount — to its declared policy, or raise. Called once at app build (the
    dependency and the response middleware read the result), so an undeclared
    route fails startup — and the test — rather than a request.

    Refused as well as an undeclared route, because each makes a declared policy
    a lie about what a request reaches (Codex upstream #198 round 2, f2A): two routes on
    one dispatch entry, where Starlette serves the first and the second's policy
    describes nothing; and one endpoint callable on two routes, where the
    endpoint-keyed lookup could hold only one of their policies.
    """
    by_endpoint: dict[object, RoutePolicy] = {}
    routes: list[EffectiveRoute] = []
    mounted_by_endpoint: dict[object, RoutePolicy] = {}
    mounted: list[MountedRoute] = []
    undeclared: list[str] = []
    table = _DispatchTable()
    for leaf in _walk(app.routes, "", mounted=False):
        label = f"{_method_label(leaf.methods)} {leaf.path} (name={leaf.name})"
        table.claim(leaf.path, leaf.methods, leaf.endpoint, label)
        if isinstance(leaf, EffectiveRoute):
            routes.append(leaf)
            policy = _classify(leaf)
            target = by_endpoint
        else:
            mounted.append(leaf)
            policy = _classify_mounted(leaf)
            target = mounted_by_endpoint
        if policy is None:
            undeclared.append(label)
        else:
            target[leaf.endpoint] = policy
    # A route under a protocol namespace is anonymous by protocol and the
    # pre-routing gate resolves no principal there (upstream #204, upstream #192) — so nothing
    # but a `PROTOCOL` route may live under one, or the gate's pass-through
    # would let an anonymous caller past a scoped route's 401 to its own
    # answer (the dependency would still refuse; the route's shape would show).
    for leaf in routes:
        policy = by_endpoint.get(leaf.endpoint)
        if (
            policy is not None
            and policy.credential != CredentialPolicy.PROTOCOL
            and any(leaf.path.startswith(prefix) for prefix in PROTOCOL_NAMESPACES)
        ):
            table.conflicts.append(
                f"{_method_label(leaf.methods)} {leaf.path} is not a protocol route "
                "under a protocol namespace"
            )
    if table.conflicts:
        raise DuplicateRouteError(
            "route policy registry refuses an ambiguous route graph: " + "; ".join(table.conflicts)
        )
    if undeclared:
        raise UndeclaredRouteError(
            "route policy registry declares no policy for: " + "; ".join(undeclared)
        )
    return RouteIndex(
        by_endpoint=by_endpoint,
        routes=tuple(routes),
        mounted_by_endpoint=mounted_by_endpoint,
        mounted_routes=tuple(mounted),
    )


# --- ingress: the /api/ alias rejection list (upstream §5.5, rule 12) ----------------------
#
# The generic `/api/` rewrite in the nginx template makes every root path of the
# API process reachable under `/api/`, so a root-canonical family (its canonical
# spelling is not under `/api/`) has to be refused there before the generic
# location — otherwise the alias reaches the same handler under the same app
# policy while shedding that family's per-location settings (upstream §5.5, "one spelling
# per family"). This is the source of that rejection list: `render_api_alias_
# rejections()` emits the nginx blocks, `scripts/render_ingress.py` writes them
# into the template between its markers, and `tests/test_ingress_generation.py`
# fails if the template drifts from this declaration or a new root-canonical
# route is added without a rejection here. Replaces item 1's hand-typed list.


@dataclass(frozen=True)
class ApiAliasRejection:
    """One root namespace whose `/api/<namespace>` alias nginx answers 404.

    `exact` chooses the nginx location operator: `=` for a single path
    (`/api/openapi.json`, `/api/readyz`), `^~` for a prefix that must also catch
    the namespace's children and encoded spellings (`/api/mcp`, `/api/mcp/…`,
    `/api//mcp/`, `/api/%6dcp/`). `note`, if given, is an explanatory comment
    emitted above the block."""

    namespace: str
    exact: bool
    family: int
    note: str | None = None


#: The root API namespaces rejected under `/api/`. `/.well-known` (family 8) is
#: declared ahead of its routes (upstream #192): the root discovery documents do not exist
#: yet, but their `/api/` alias must be dark from the start, and a registry that
#: only listed live routes could not say so (upstream §5.1 — the route table cannot supply
#: this). `test_ingress_generation.py` proves every root-canonical *live* route is
#: covered here, so a new one cannot slip in unlisted.
API_ALIAS_REJECTIONS: tuple[ApiAliasRejection, ...] = (
    ApiAliasRejection("/mcp", exact=False, family=7),
    ApiAliasRejection("/.well-known", exact=False, family=8),
    ApiAliasRejection("/openapi.json", exact=True, family=11),
    ApiAliasRejection(
        "/readyz",
        exact=True,
        family=10,
        note=(
            "Readiness is for the container healthcheck, which reaches the API from\n"
            "inside its own container (upstream §5.5, family 10). The app answers 404 to any\n"
            "other peer; this is the same decision, duplicated, so a stranger cannot\n"
            "probe whether the database is up. Liveness (/api/healthz) stays open."
        ),
    ),
)

#: Root namespaces that are anonymous **by protocol** (upstream §5.5 family 8): OAuth
#: discovery lives under `/.well-known/` — FastMCP's documents in OIDC mode, the
#: same three paths answering 404 themselves in local mode (upstream #192). Derived from
#: the family-8 entry above so the ingress alias rejection and the pre-routing
#: gate (upstream #204) read one declaration. The gate passes a request under one of
#: these through **unresolved**, route or no route: family 8's anonymous column
#: says "allow, by protocol", and a 401 with a `Bearer` challenge on a discovery
#: URL would tell an OAuth client the resource speaks bearer *there* (the CI
#: Integration run on upstream PR #205's first head found exactly that). The index build
#: refuses any non-protocol route under one of these.
PROTOCOL_NAMESPACES: tuple[str, ...] = tuple(
    rejection.namespace + "/" for rejection in API_ALIAS_REJECTIONS if rejection.family == 8
)

#: The nginx template lines between these markers are generated. Do not edit them
#: by hand — change `API_ALIAS_REJECTIONS` and run `scripts/render_ingress.py`.
NGINX_REJECTIONS_BEGIN = (
    "# >>> generated: /api alias rejections (app/auth/registry.py) — do not edit"
)
NGINX_REJECTIONS_END = "# <<< end generated"

#: The second generated region: the body budgets as exact `location` blocks
#: (upstream #221 item 1), each carrying its family's proxy settings and the budget as
#: `client_max_body_size`. Rendered by `scripts/render_ingress.py` from the
#: declarations above; `tests/test_ingress_generation.py` holds each block
#: equal to its family's canonical block plus the one directive.
NGINX_BODY_LIMITS_BEGIN = (
    "# >>> generated: body budgets (app/auth/registry.py, max_body_bytes) — do not edit"
)
NGINX_BODY_LIMITS_END = "# <<< end generated body budgets"

#: The third generated region: the request methods the access line may name, as the
#: entries of the `map` that turns `$request_method` into `$serialbox_log_method` (#65).
#: Each declared verb maps to itself, matched case-sensitively; anything else, nginx's
#: own `-` for a request line it could not parse included, maps to `UNDECLARED_METHOD`.
NGINX_METHODS_BEGIN = (
    "# >>> generated: request methods (app/auth/registry.py, DECLARED_METHODS) — do not edit"
)
NGINX_METHODS_END = "# <<< end generated request methods"

_BODY_LIMITS_PREAMBLE = (
    "Body budgets (upstream §5.6, resource exhaustion; upstream #221 item 1).\n"
    "Each anonymous route\n"
    "that takes a body has one in the route policy registry, enforced by the app\n"
    "before any parser; these exact locations duplicate the cheap half here, so\n"
    "an oversized body is refused before nginx spools it. Every block carries its\n"
    "family's settings from the canonical location above it — an exact location\n"
    "inherits none — plus the budget. Generated from the registry; see the\n"
    "markers above."
)

#: nginx's per-family proxy directives, as the canonical `/api/` and `/mcp/`
#: blocks carry them; the generated blocks repeat them verbatim.
_API_FAMILY_DIRECTIVES = (
    "set $upstream http://api:8000;",
    "rewrite ^/api/(.*)$ /$1 break;",
    "proxy_pass $upstream;",
    "proxy_http_version 1.1;",
    "proxy_set_header Host $http_host;",
    "proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;",
    "proxy_set_header X-Forwarded-Proto $scheme;",
    "proxy_set_header X-Serialbox-Client-Address $remote_addr;",
)
_MCP_FAMILY_DIRECTIVES = (
    "set $upstream http://api:8000;",
    "proxy_pass $upstream;",
    "proxy_http_version 1.1;",
    "proxy_buffering off;",
    "proxy_cache off;",
    "proxy_read_timeout 1h;",
    "proxy_send_timeout 1h;",
    'proxy_set_header Connection "";',
    "proxy_set_header Host $http_host;",
    "proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;",
    "proxy_set_header X-Forwarded-Proto $scheme;",
    "proxy_set_header X-Serialbox-Client-Address $remote_addr;",
)


def body_limits() -> tuple[tuple[str, int, tuple[str, ...]], ...]:
    """Every declared body budget as (external spelling, bytes, the family's
    nginx directives), in render order: the family-3 actions, then the
    protocol routes."""
    limits: list[tuple[str, int, tuple[str, ...]]] = [
        (f"/api{path}", AUTH_BODY_LIMIT, _API_FAMILY_DIRECTIVES) for path in AUTH_BODY_ROUTES
    ]
    for path, policy in MCP_OAUTH_ROUTES.items():
        if policy.max_body_bytes is not None:
            limits.append((path, policy.max_body_bytes, _MCP_FAMILY_DIRECTIVES))
    return tuple(limits)


def nginx_size(limit: int) -> str:
    """A budget as nginx spells a size: whole KiB, which every budget is."""
    if limit % 1024:
        raise ValueError(f"a body budget must be a whole number of KiB: {limit}")
    return f"{limit // 1024}k"


def render_body_limits(indent: str = "    ") -> str:
    """The exact `location` blocks for `body_limits()`, as they appear between
    the body-budget markers in `frontend/nginx/default.conf.template`."""
    lines = list(_as_comment(_BODY_LIMITS_PREAMBLE, indent))
    for spelling, limit, directives in body_limits():
        lines.append(f"{indent}location = {spelling} {{")
        lines.append(f"{indent}    client_max_body_size {nginx_size(limit)};")
        lines.extend(f"{indent}    {directive}" for directive in directives)
        lines.append(f"{indent}}}")
    return "\n".join(lines)


def render_log_methods(indent: str = "    ") -> str:
    """The `map` entries for `DECLARED_METHODS`, as they appear between the
    request-method markers in `frontend/nginx/default.conf.template`. A regex entry,
    because nginx matches a map's plain strings ignoring case and `get` is not `GET`.
    The value is the server's literal, never `$request_method`."""
    lines = [f"{indent}default {UNDECLARED_METHOD};"]
    lines.extend(f"{indent}~^{method}$ {method};" for method in DECLARED_METHODS)
    return "\n".join(lines)


_REJECTION_PREAMBLE = (
    "One spelling per family (upstream §5.5). The generic /api/ rewrite below makes every\n"
    "root path of the API process reachable under /api/, so the families whose\n"
    "canonical spelling is elsewhere are refused here first — after nginx has\n"
    "merged slashes and percent-decoded, so /api//mcp/, /api/%6dcp/ and\n"
    "/api/mcp%2f land on these too. An alias would reach the same handler under\n"
    "the same app policy; what it would shed is this file's per-family settings\n"
    "(buffering, timeouts, the readiness block). Generated from the route policy\n"
    "registry — see the markers above."
)


def _as_comment(text: str, indent: str) -> list[str]:
    return [f"{indent}# {line}" if line else f"{indent}#" for line in text.split("\n")]


def render_api_alias_rejections(indent: str = "    ") -> str:
    """The nginx `location` blocks for `API_ALIAS_REJECTIONS`, as they appear
    between the markers in `frontend/nginx/default.conf.template`. Deterministic:
    the same declaration always renders the same text, byte for byte."""
    lines = list(_as_comment(_REJECTION_PREAMBLE, indent))
    for rejection in API_ALIAS_REJECTIONS:
        if rejection.note:
            lines.extend(_as_comment(rejection.note, indent))
        operator = "=" if rejection.exact else "^~"
        lines.append(f"{indent}location {operator} /api{rejection.namespace} {{")
        lines.append(f"{indent}    return 404;")
        lines.append(f"{indent}}}")
    return "\n".join(lines)
