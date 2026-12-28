# The record factory and the process hooks go in before this module imports anything
# else (rule 20, #84): an import below that fails, whether a library's settings refusing
# the operator's environment or one of the app's own modules, then keeps its frames and
# type, never its message. The one exception is the refusal of this app's own `Settings`,
# built below before the app (#149). `app.log_hygiene` imports no other module of the
# app's, and `migrate` and the recovery CLI never import this one. The imports that
# follow are exempt from E402 for that reason (pyproject.toml).
from app.log_hygiene import install_log_hygiene

install_log_hygiene()

import asyncio
import contextlib
import json
from collections.abc import Iterable, Iterator, Mapping
from contextlib import asynccontextmanager
from types import MappingProxyType
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.docs import get_redoc_html, get_swagger_ui_html
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.routing import APIRoute
from fastmcp import settings as fastmcp_settings
from fastmcp.server.http import create_streamable_http_app
from pydantic import ValidationError
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import Response

from app import __version__, error_codes
from app.auth import sessions, setup_token
from app.auth.budget import RefusalBudget
from app.auth.dependency import (
    ROUTE_INDEX_ATTR,
    ResponseProfileMiddleware,
    bind_route_policies,
    enforce_route_policy,
)
from app.auth.mcp_auth import PersonalAccessTokenVerifier
from app.auth.mcp_oauth import (
    MCP_OAUTH_ATTR,
    McpOAuth,
    build_mcp_oauth,
    declare_child_verbs,
    guard_protocol_requests,
    guard_registration_body,
    local_mode_child_routes,
    prune_child_well_known,
    root_discovery_routes,
)
from app.auth.mode import OIDC_PROVIDER_ATTR, auth_mode_of, configured_issuer
from app.auth.prerouting import DispatchTable, PreRoutingAuthMiddleware
from app.auth.registry import build_route_index
from app.config import Settings, get_settings
from app.db import SessionDep, get_sessionmaker
from app.exceptions import (
    ConflictError,
    CredentialRejectedError,
    DomainError,
    ForbiddenError,
    GoneError,
    InvalidInputError,
    NotFoundError,
    PayloadTooLargeError,
    RateLimitedError,
    UnauthenticatedError,
    UnavailableError,
)
from app.ingress import (
    ForwardedClientMiddleware,
    HostOriginGuardMiddleware,
    IngressPolicy,
    is_internal_peer,
)
from app.log_hygiene import hold_settings_refusal
from app.mcp import freeze_declarations, mcp
from app.mcp_transport import JsonRpcRefusals
from app.refusals import NOTHING, Declared, declared
from app.refusals import findings as refusal_findings
from app.routers import acquisitions, auth, containment, items, meta, records, settings, tokens
from app.schemas.errors import ERROR_RESPONSES
from app.services.audit import retention_loop
from app.services.oidc import OidcProvider

#: The attribute on `app.state` holding the refusal budget (`app.auth.budget`).
REFUSAL_BUDGET_ATTR = "refusal_budget"

ROUTERS = (
    meta.router,
    settings.router,
    auth.router,
    tokens.router,
    records.router,
    items.router,
    containment.router,
    acquisitions.router,
    acquisitions.reference_router,
)

_DOMAIN_STATUS: dict[type[DomainError], int] = {
    NotFoundError: 404,
    ConflictError: 409,
    InvalidInputError: 422,
    UnauthenticatedError: 401,
    ForbiddenError: 403,
    CredentialRejectedError: 403,
    GoneError: 410,
    PayloadTooLargeError: 413,
    RateLimitedError: 429,
    UnavailableError: 503,
}


async def domain_error_handler(request: Request, exc: DomainError) -> JSONResponse:
    """The envelope (upstream #25): `detail` unchanged from pre-#25, `code`/`params` additive.

    Dispatch is exact-type first; the isinstance walk over the ordered dict only
    catches a future subclass, resolving it to its nearest ancestor by insertion
    order — the three leaves themselves have no subclasses today.
    """
    status_code = _DOMAIN_STATUS.get(type(exc))
    if status_code is None:
        status_code = next(
            (status for cls, status in _DOMAIN_STATUS.items() if isinstance(exc, cls)),
            400,
        )
    headers: dict[str, str] = {}
    # A throttle refusal names when the caller may retry (upstream §5.6, brute force).
    if isinstance(exc, RateLimitedError):
        headers["Retry-After"] = str(exc.retry_after)
    # Every 401 names the scheme it takes (RFC 9110 §15.5.2): `Bearer`, or the
    # RFC 6750 `invalid_token` form when a bearer was presented and failed
    # (upstream #189). The family-3 form failures are `CredentialRejectedError` — 403, so
    # they owe no challenge and advertise none (Codex upstream #202 rounds 1–2, f2/f4).
    if isinstance(exc, UnauthenticatedError) and exc.challenge:
        headers["WWW-Authenticate"] = exc.challenge
    return JSONResponse(
        status_code=status_code,
        content={"detail": exc.detail, "code": exc.code, "params": jsonable_encoder(exc.params)},
        headers=headers or None,
    )


async def http_exception_envelope(request: Request, exc: StarletteHTTPException) -> Response:
    """Parser-stage 400s enter the envelope (upstream #169 review, P2): the framework
    raises `HTTPException(400)` for a body it cannot read — multipart with no
    boundary, a malformed multipart payload — before any schema or service
    runs, so they escaped both handlers above. Every other HTTPException —
    Starlette's own 404/405 for unrouted paths and bad verbs — keeps the stock
    `{"detail": ...}` body by delegating to FastAPI's default handler: unrouted
    paths are deliberately outside the API's machine contract. An anonymous
    caller never sees those: the pre-routing gate answers 401 first (upstream §5.5
    family 13, upstream #204), so the 404/405 here is an authenticated principal's."""
    if exc.status_code == 400:
        return JSONResponse(
            status_code=400,
            content={
                "detail": str(exc.detail),
                "code": error_codes.REQUEST_BODY_INVALID,
                "params": {},
            },
            headers=getattr(exc, "headers", None),
        )
    return await http_exception_handler(request, exc)


async def unhandled_error_envelope(request: Request, exc: Exception) -> JSONResponse:
    """An exception no handler caught, as the parent's `ServerErrorMiddleware`
    renders it — which sits *above* the response-profile layer, so the stock
    plain-text 500 carried no `Cache-Control` (the REST sibling of the mounted
    routes' failure, Codex upstream #212 round 1, f4). Every 500 the app produces is
    `no-store`: nothing in one is worth a cache, and the app's own routes all
    declare that profile. The exception still propagates, so the server logs
    it as before."""
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal Server Error"},
        headers={"Cache-Control": "no-store"},
    )


class _EchoResponse(JSONResponse):
    """A 422 names the field, and a key in `loc` is the caller's own spelling when the
    key is what was refused: JSON can spell an unpaired surrogate, which has no UTF-8
    form (upstream #346, upstream #353). Such a body goes out as ASCII. Every other
    body keeps the default's bytes, which clients have been promised. No value the
    caller sent is in a finding to fail here (`app.refusals`)."""

    def render(self, content: Any) -> bytes:
        try:
            return super().render(content)
        except ValueError:  # `UnicodeEncodeError` is one, and so is `allow_nan=False`'s
            return json.dumps(content, allow_nan=False, separators=(",", ":")).encode("ascii")


def route_schemas(route: Any) -> list[Any]:
    """The core schema of every input a route declares: its body and each path, query,
    header and cookie parameter, its dependencies' included, each as FastAPI validates
    it (the field's annotation with its metadata). Read when the app is built
    (`route_declarations`), never for a request."""
    dependant = getattr(route, "dependant", None)
    schemas: list[Any] = []
    pending = [dependant] if dependant is not None else []
    while pending:
        current = pending.pop()
        pending.extend(current.dependencies)
        for param in (
            *current.path_params,
            *current.query_params,
            *current.header_params,
            *current.cookie_params,
            *current.body_params,
        ):
            adapter = getattr(param, "_type_adapter", None)
            if adapter is not None:
                schemas.append(adapter.core_schema)
    return schemas


#: Where an app keeps what its routes declared when it was built (rule 20; #67).
ROUTE_DECLARATIONS_ATTR = "route_declarations"

#: What an app's routes declared: each route's identity, the route itself, and what its
#: inputs state. Read-only.
RouteDeclarations = Mapping[int, tuple[APIRoute, Declared]]


def _api_routes(routes: Iterable[Any]) -> Iterator[APIRoute]:
    """Every route FastAPI validates a request for: the app's own, and each included
    router's, which FastAPI runs as the router's own route objects. A mount's routes are
    its own app's (the MCP transport), refused by its own policy."""
    for route in routes:
        if type(route).__name__ == "_IncludedRouter":
            yield from _api_routes(route.original_router.routes)  # type: ignore[attr-defined]
        elif isinstance(route, APIRoute):
            yield route


def route_declarations(app_: FastAPI) -> RouteDeclarations:
    """What each of `app_`'s routes declares now, copied into a read-only snapshot.
    `create_app` keeps one per app, built before any request; a route added afterwards
    is in none, so its refusals show no parameter of pydantic's."""
    return MappingProxyType(
        {id(route): (route, declared(*route_schemas(route))) for route in _api_routes(app_.routes)}
    )


def _declared_by_route(request: Request) -> Declared:
    """What the route `request` matched declared when its app was built: the very route
    object the snapshot holds, or nothing."""
    snapshot: RouteDeclarations = getattr(request.app.state, ROUTE_DECLARATIONS_ATTR, {})
    route = request.scope.get("route")
    entry = snapshot.get(id(route))
    return entry[1] if entry is not None and entry[0] is route else NOTHING


async def request_validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """FastAPI's 422, in the envelope. `detail` stays the default list body —
    its list-vs-string shape against a service 422 is load-bearing for clients
    and tests — while `code`/`params` make it machine-readable (upstream #25).

    Each finding is what `app.refusals` lets a refusal say (rule 20): where and
    which rule, never a value the caller sent. That holds on every route and for
    every source (body, query, path, header, cookie), whatever the field is named.
    `loc` spells the caller's own keys, which go back only to this caller: nothing
    the server keeps records a 422's findings (rule 20). Its parameters are only those
    the matched route declared when the app was built (`route_declarations`); nothing of
    the request is read for them (#67)."""
    stated = _declared_by_route(request)
    findings = jsonable_encoder(refusal_findings(exc.errors(), stated=stated))
    return _EchoResponse(
        status_code=422,
        content={
            "detail": findings,
            "code": error_codes.REQUEST_VALIDATION,
            "params": {
                "errors": [
                    {
                        # loc[0] is the source ("body", "query", "path"); the rest
                        # is the field path clients can point at.
                        "field": ".".join(str(part) for part in finding.get("loc", [])[1:]),
                        "type": finding.get("type", ""),
                    }
                    for finding in findings
                ]
            },
        },
    )


async def healthz() -> dict:
    """Liveness: the process is up and serving. Deliberately touches nothing else."""
    return {"status": "ok"}


async def readyz(request: Request, session: SessionDep) -> dict:
    """Readiness: the API can actually reach Postgres — for the `internal`
    principal only (upstream §5.5, family 10).

    This is what the container healthcheck watches, from inside the container,
    so its peer is loopback. Any other peer — nginx on the compose network, a
    developer's browser, a stranger — gets the same 404 an unrouted path earns:
    readiness says whether the database is reachable, and that is not something
    to hand to whoever can reach the port. /healthz stays public and says only
    that the process is up. The raw socket peer is what decides; nothing
    forwarded is consulted.
    """
    if not is_internal_peer(request.scope):
        raise HTTPException(status_code=404)
    await session.execute(text("SELECT 1"))
    return {"status": "ok"}


def build_mcp_app(
    policy: IngressPolicy, *, authorization: bool = False, oauth: McpOAuth | None = None
):
    """The FastMCP ASGI child for the `/mcp` mount, guarded with the same lists
    as REST (upstream §5.6, Host spoofing): `host_origin_protection=True` is FastMCP's
    strict mode — Host validated on every request, Origin whenever present —
    and the extras are `IngressPolicy.mcp_allowed_hosts` (the configured names,
    each DNS name dotted as well) / `allowed_origins`, to which the guard adds
    the loopback names itself.

    `authorization` puts the transport behind FastMCP's bearer middleware (upstream §5.5
    family 7; upstream #189): a request with no valid `Authorization: Bearer` is the
    SDK's 401 with `WWW-Authenticate: Bearer`, a cookie is never read, and the
    verified token is what the per-tool scope middleware reads. The verifier is
    `PersonalAccessTokenVerifier` in local mode; in OIDC mode it is the MCP
    OAuth proxy (`oauth`, upstream §5.5 family 8; upstream #192), which accepts the same personal
    tokens and its own issued ones, adds the six protocol routes under the
    mount, and makes the 401 carry the `resource_metadata` pointer at the root
    protected-resource document. Built through `create_streamable_http_app`
    rather than `mcp.http_app(...)` — the latter reads the provider off the
    shared server object, and the pre-auth app (`create_app()`, the harnesses)
    must keep an open mount in the same process as the enforced one; the
    arguments are the ones `http_app` would pass, with `auth` decided per app.

    The family-8 surface is the same in both modes (upstream §5.5): with no proxy the
    six protocol paths are registered and answer 404 themselves
    (`local_mode_child_routes`); with one, the child's `/mcp/.well-known/*`
    aliases are pruned (the root documents are the parent's). Either way the
    protocol routes' own method metadata is cleared (`declare_child_verbs`), so
    the registry's `RouteBinding` is the one verb boundary, as for the
    transport below.

    Slash redirects are off (upstream §5.6, proxy trust): Starlette builds a redirect's
    `Location` from the request's scheme and Host, query string included, which
    behind TLS would bounce an OAuth code to a plain-http URL. A non-canonical
    spelling is 404, never 3xx.
    """
    if oauth is not None:
        auth = oauth.proxy
    elif authorization:
        auth = PersonalAccessTokenVerifier()
    else:
        auth = None
    mcp_app = create_streamable_http_app(
        server=mcp,
        streamable_http_path="/",
        auth=auth,
        json_response=fastmcp_settings.json_response,
        stateless_http=fastmcp_settings.stateless_http,
        debug=fastmcp_settings.debug,
        host_origin_protection=True,
        allowed_hosts=list(policy.mcp_allowed_hosts),
        allowed_origins=list(policy.allowed_origins),
    )
    mcp_app.router.redirect_slashes = False
    # Every JSON-RPC error the transport sends, rebuilt by the refusal policy (rule 20;
    # #34): the code and the envelope kept, the message the server's, `data` gone.
    for route in mcp_app.router.routes:
        if getattr(route, "path", None) == "/":
            route.app = JsonRpcRefusals(route.app)  # type: ignore[attr-defined]
    if oauth is not None:
        prune_child_well_known(mcp_app)
        guard_registration_body(mcp_app, oauth.proxy)
        guard_protocol_requests(mcp_app, oauth.proxy)
    else:
        mcp_app.router.routes.extend(local_mode_child_routes())
    declare_child_verbs(mcp_app)
    if authorization:
        # With a provider, FastMCP registers the transport with `methods=[GET,
        # POST, DELETE]` (and Starlette adds HEAD) where the open route declares
        # none. Left as is, Starlette's own 405 — plain text, `Allow` naming
        # HEAD, sent without passing through the route's binding, so without the
        # profile — would answer an undeclared verb in front of the registry's
        # `RouteBinding`, which is the declared verb boundary for this mount
        # (Codex upstream #198 round 3, f2). Declare none here too, so the binding stays
        # the one boundary and answers in the SDK's shape with `no-store`.
        for route in mcp_app.router.routes:
            if getattr(route, "path", None) == "/":
                route.methods = None  # type: ignore[attr-defined]
    return mcp_app


def _setup_url(config: Settings) -> str:
    """The URL the setup-token log line names: PUBLIC_BASE_URL when set, else the
    address the stack is published on, WEB_BIND and WEB_PORT (#75). Configuration
    only, never a request (rule 22)."""
    return f"{config.published_base_url}/setup"


def _register_docs(app: FastAPI) -> None:
    """Schema and docs as **guarded APIRoutes** (upstream §5.5, family 11): FastAPI's auto
    handlers are `add_route` endpoints the app-level dependency never runs for
    (upstream §5.1), so the constructor disables them (`openapi_url`/`docs_url`/`redoc_url`
    = None) and these re-register the same paths as APIRoutes the dependency
    covers. The Swagger OAuth2 redirect helper is not re-registered (dropped,
    upstream §5.5). Endpoint names match the registry's `_classify` (openapi /
    swagger_ui_html / redoc_html). Ungated when `authorization=False`."""

    @app.get("/openapi.json", include_in_schema=False)
    async def openapi() -> JSONResponse:
        return JSONResponse(app.openapi())

    @app.get("/docs", include_in_schema=False)
    async def swagger_ui_html() -> HTMLResponse:
        return get_swagger_ui_html(openapi_url="/openapi.json", title="Serialbox — API docs")

    @app.get("/redoc", include_in_schema=False)
    async def redoc_html() -> HTMLResponse:
        return get_redoc_html(openapi_url="/openapi.json", title="Serialbox — API docs")


def create_app(config: Settings | None = None, *, authorization: bool = False) -> FastAPI:
    """The application, built from one `Settings`. Module-level `app` below is
    the one uvicorn and the suite import; tests that need a different ingress
    policy build their own through here rather than mutating that one.

    `authorization` installs the app-level default-deny dependency (upstream §5.5), builds
    the route policy registry onto `app.state`, and enforces the response profile.
    The shipped `app` runs with it **on**: an unclaimed instance fails closed and
    prints a setup token, and the first browser session claims it, creating the
    first principal with an administrator membership in the default tenant. Tests that
    need the pre-auth app (ingress, the packaged-stack harnesses) call
    `create_app()` with the default off."""
    install_log_hygiene()
    config = config or get_settings()
    policy = IngressPolicy.from_settings(config)

    # The authentication mode as the routes see it (upstream §5.4; upstream #191): a configured
    # provider in OIDC mode, nothing in local mode. Built from this app's
    # settings so a test can run an OIDC-mode app beside the shipped one.
    oidc_provider = OidcProvider.from_settings(config)
    # Assigned below, before the lifespan can run; the closure reads them late.
    mcp_app = None
    oauth: McpOAuth | None = None

    @asynccontextmanager
    async def lifespan(app_: FastAPI):
        retention: asyncio.Task[None] | None = None
        # An unclaimed instance prints a one-time setup token at every start
        # until it is claimed (upstream §5.6 safe failure, upstream §5.7). Only when auth is on —
        # the pre-auth app has nothing to claim.
        if authorization:
            # And which cookie mode browser sessions will run in — the
            # operator's only tell when TLS sits in front of an http-configured
            # instance (upstream §5.6; Codex upstream #200 round 1, f1).
            sessions.announce_cookie_mode(config)
            # The provider as the app holds it, not the closure's — a test may
            # have replaced it with one that talks to a fake (`app.auth.mode`).
            provider = getattr(app_.state, OIDC_PROVIDER_ATTR, None)
            if provider is not None:
                # Discovery and keys now rather than on the first login; a
                # provider that is down fails logins, never the start.
                await provider.warm_up()
            async with get_sessionmaker()() as session:
                from app.services import auth as auth_service
                from app.services import oidc as oidc_service

                # A session is authority only in the mode that minted it: a
                # start in the other mode signs the previous mode's sessions
                # out for good, audited (upstream #191; Codex upstream #209 round 1, f1).
                await auth_service.revoke_sessions_of_other_modes(
                    session, auth_mode=auth_mode_of(app_)
                )
                # And only in the binding that opened it: what a provider other than
                # the configured one opened, or the MCP grants local mode never
                # issues, ends here, audited (#101).
                await oidc_service.end_what_another_binding_opened(
                    session, settings=config, oidc_issuer=configured_issuer(app_)
                )
                # In OIDC mode an administrator with no binding needs the token
                # too — the next provider login binds (a mode switch, a rebind).
                # The banner says which case the service found (#103).
                if provider is not None:
                    case = await oidc_service.setup_case(session)
                elif not await auth_service.is_claimed(session):
                    case = setup_token.SetupCase.FIRST_CLAIM
                else:
                    case = None
                if case is not None:
                    setup_token.announce(
                        app_,
                        case=case,
                        setup_url=_setup_url(config),
                        oidc_issuer=provider.issuer if provider is not None else None,
                    )
        if authorization and config.audit_retention_days is not None:
            # Automatic retention (upstream #221 item 3): a pass now and one a day.
            retention = asyncio.create_task(retention_loop(config.audit_retention_days))
        assert mcp_app is not None
        async with mcp_app.lifespan(app_):  # the MCP session manager lives here
            try:
                yield
            finally:
                if retention is not None:
                    retention.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await retention
                if oauth is not None:
                    # The state store's pool, opened on first use (upstream #192).
                    await oauth.close()

    # Default deny, one dependency for every REST route (upstream §5.5) — including the
    # re-registered docs/schema routes below, which are APIRoutes for exactly
    # this reason (the auto handlers are not, upstream §5.1).
    route_dependencies = [Depends(enforce_route_policy)] if authorization else []
    app = FastAPI(
        title="Serialbox",
        version=__version__,
        description="Self-hosted inventory for personal and household technology",
        lifespan=lifespan,
        dependencies=route_dependencies,
        # No request-derived redirects (upstream §5.6): `GET /meta/` is 404, not a 307
        # whose Location is built from the request's Host.
        redirect_slashes=False,
        # Disabled and re-registered as guarded APIRoutes (`_register_docs`).
        openapi_url=None,
        docs_url=None,
        redoc_url=None,
    )
    app.state.ingress_policy = policy
    # The refusal budget the guard's recorder reads (upstream #210; upstream #221 item 3): one
    # per process, on the state so a test can hand it a clock.
    setattr(app.state, REFUSAL_BUDGET_ATTR, RefusalBudget())
    if oidc_provider is not None:
        setattr(app.state, OIDC_PROVIDER_ATTR, oidc_provider)
        if authorization:
            # The MCP OAuth proxy (upstream §5.5 family 8; upstream #192): OIDC mode only, on the
            # enforced app only — it reads the provider off `app.state` at each
            # use, so a test that replaces the provider there is followed.
            oauth = build_mcp_oauth(app, config, pat_verifier=PersonalAccessTokenVerifier())
            setattr(app.state, MCP_OAUTH_ATTR, oauth)

    # REST and MCP share one process and one service layer (upstream §2). The MCP
    # endpoint is mounted at /mcp on the same port — a deliberate simplification
    # of upstream §8's two-port layout; split later if operating them separately matters.
    mcp_app = build_mcp_app(policy, authorization=authorization, oauth=oauth)

    for router in ROUTERS:
        # One envelope for every router's failures (upstream #25) — declared here so a new
        # router cannot forget it.
        app.include_router(router, responses=ERROR_RESPONSES)

    _register_docs(app)
    app.add_api_route("/healthz", healthz, methods=["GET"], include_in_schema=False)
    app.add_api_route("/readyz", readyz, methods=["GET"], include_in_schema=False)
    # The three root discovery documents (upstream §5.5 family 8): FastMCP's in OIDC
    # mode, the same paths answering 404 in local mode. Plain Starlette routes
    # on purpose — the REST dependency never wraps a protocol route; the
    # pre-routing gate passes the namespace through unresolved and the
    # response middleware stamps the declared profile by endpoint.
    app.router.routes.extend(root_discovery_routes(oauth))
    app.mount("/mcp", mcp_app)

    if authorization:
        # Resolve every effective route to its declared policy now (raises on
        # an undeclared route); the dependency reads this per request.
        route_index = build_route_index(app)
        setattr(app.state, ROUTE_INDEX_ATTR, route_index)
        # The response profile is applied adjacent to the router that selects
        # the route: the middleware below is added FIRST so it is the innermost
        # user middleware, reading the endpoint FastAPI's router records in the
        # very dict it holds and stamping the final response — replacing whatever
        # the handler set; the mounted MCP transport, whose child may stack its
        # own middleware, is bound at the route instead, where the binding also
        # enforces the transport's declared verbs before the SDK runs. Exports
        # returning their own Response, the deny envelope and the transport's
        # responses all carry no-store (Codex upstream #198 f1; round 2 f1; round 3 f1/f2).
        bind_route_policies(app, route_index)
        app.add_middleware(ResponseProfileMiddleware, index=route_index)
        # Directly above it, the pre-routing gate (upstream §5.5 family 13, upstream #204): the
        # principal resolved once, before Starlette routes and FastAPI parses,
        # so an anonymous caller is refused ahead of the router's 404/405 and
        # the parser's 422 — none of which the dependency can reach. It renders
        # through the same envelope handler the dependency's errors take.
        app.add_middleware(
            PreRoutingAuthMiddleware,
            index=route_index,
            table=DispatchTable.from_app(app),
            render=domain_error_handler,
        )

        async def record_ingress_rejection(event_type: str, scope, setting: str) -> None:
            # Lazy import keeps the ingress policy independent of persistence;
            # the service owns the audit transaction (rule 1).
            from app.services.audit import record_ingress_rejection as record

            await record(
                event_type,
                scope,
                policy=policy,
                setting=setting,
                budget=getattr(app.state, REFUSAL_BUDGET_ATTR),
            )

    app.add_exception_handler(DomainError, domain_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_envelope)
    app.add_exception_handler(RequestValidationError, request_validation_handler)
    app.add_exception_handler(Exception, unhandled_error_envelope)

    # Outermost last: the guard answers a hostile Host before anything else
    # runs, and the forwarded-client resolver sees only requests that passed it.
    app.add_middleware(ForwardedClientMiddleware, policy=policy)
    app.add_middleware(
        HostOriginGuardMiddleware,
        policy=policy,
        rejection_recorder=record_ingress_rejection if authorization else None,
    )
    # What a refusal may show, fixed before the first request (rule 20; #67): the
    # process's tools and request models once, and this app's routes as built.
    freeze_declarations()
    setattr(app.state, ROUTE_DECLARATIONS_ATTR, route_declarations(app))
    return app


# The settings the api starts with, built here, before the app, so that a refusal of them
# is known by where it was raised (#149): the uncaught-exception hook writes that one
# `ValidationError`'s own text, which names the setting, its rule and an entry's
# position, as `migrate` prints it. Any other exception still keeps no message (#84).
try:
    get_settings()
except ValidationError as refused:
    hold_settings_refusal(refused)
    raise

app = create_app(authorization=True)
