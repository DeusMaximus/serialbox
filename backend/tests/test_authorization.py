"""The authorization matrix, app layer (upstream §5.5, upstream §5.8 T1; upstream #187).

Drives the **real route graph** — `create_app(authorization=True)`, every REST
route the shipped app has — through the default-deny dependency with an injected
principal, and asserts the status, the deny code and the `no-store` profile
upstream §5.5 declares. This is T1's app-layer core, delivered with the foundation; the
shipped app keeps `authorization=False` until the credential mechanisms exist
(upstream #188/#189), which is where the suite-wide switch and the ingress (T2) rows land.

Principal axis on REST scoped routes is `{anon, session, pat:read, pat:write}`, with
a user-role row where the role must narrow a credential to nothing. The
matrix's `mcp → 401` and `internal → 401` cells on REST are the **resolver's**
audience/peer refusal (an MCP token is bound to `/mcp`; `internal` grants only
readiness), enforced in upstream #189/#186 and covered by T5 and the readiness rows — not
the scope dependency, which is why they are not injected here.

A fresh enforced app is built per test with its lifespan entered — the FastMCP
session manager uses anyio cancel scopes that a module-scoped app would try to
exit in a different task (the same reason `test_ingress` builds per test).
"""

import uuid
from contextlib import asynccontextmanager

import pytest
from httpx import ASGITransport, AsyncClient
from starlette.middleware import Middleware
from starlette.routing import Mount

from app import error_codes
from app.auth import Scope, administrator, anonymous, pat, session
from app.auth.dependency import ResponseProfileMiddleware, RouteBinding
from app.auth.prerouting import PreRoutingAuthMiddleware
from app.auth.registry import CredentialPolicy, ResponseProfile, RouteIndex, RoutePolicy
from app.auth.resolver import INJECTED_PRINCIPAL_ATTR
from app.main import create_app
from app.models import Role

LOOPBACK = ("127.0.0.1", 12345)
OUTSIDE = ("198.51.100.7", 40000)

INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test_authorization", "version": "0"},
    },
}
MCP_HEADERS = {"Accept": "application/json, text/event-stream"}

# One enforced app for the module. The lifespan is deliberately not entered:
# ASGITransport never runs it, REST needs nothing from it, and the FastMCP
# session manager it would start uses anyio cancel scopes that a per-test async
# fixture exits in the wrong task. `/mcp` is not exercised here (it is family 7,
# upstream #189); every route below is a plain REST route.
_APP = create_app(authorization=True)


async def _request(principal, method, path, *, peer=LOOPBACK, **kw):
    if principal is None:
        if hasattr(_APP.state, INJECTED_PRINCIPAL_ATTR):
            delattr(_APP.state, INJECTED_PRINCIPAL_ATTR)
    else:
        setattr(_APP.state, INJECTED_PRINCIPAL_ATTR, principal)
    transport = ASGITransport(app=_APP, client=peer, raise_app_exceptions=False)
    async with AsyncClient(
        transport=transport, base_url="http://127.0.0.1:8000", headers={"Host": "localhost"}
    ) as client:
        return await client.request(method, path, **kw)


# --- reads (family 4): anon 401, every scope holder 200 -------------------------


@pytest.mark.parametrize("path", ["/meta", "/settings"])
async def test_reads_need_a_read_scope(path):
    assert (await _request(anonymous(), "GET", path)).status_code == 401
    for holder in (administrator(), pat(write=False), pat(write=True)):
        resp = await _request(holder, "GET", path)
        assert resp.status_code == 200, (path, holder.label, resp.status_code)


@pytest.mark.parametrize("path", ["/meta", "/settings"])
async def test_a_user_role_reads_nothing_until_it_is_defined(path):
    """A user membership fails closed until M3 gives the role its behaviour and
    the visibility rule exists to filter what it reads: its session and its
    token hold no scope, so a read is 403, not 200."""
    for holder in (session(role=Role.USER), pat(write=True, role=Role.USER)):
        resp = await _request(holder, "GET", path)
        assert resp.status_code == 403, (path, holder.label, resp.status_code)
        assert resp.json()["code"] == error_codes.AUTH_FORBIDDEN


async def test_an_anonymous_read_is_the_unauthenticated_envelope():
    resp = await _request(anonymous(), "GET", "/kits")
    assert resp.status_code == 401
    assert resp.json()["code"] == error_codes.AUTH_UNAUTHENTICATED


async def test_the_dependency_alone_refuses_anonymous_reads():
    """The pre-routing gate never replaces the dependency's own default deny."""
    live = create_app(authorization=True)
    live.user_middleware = [
        middleware
        for middleware in live.user_middleware
        if middleware.cls is not PreRoutingAuthMiddleware
    ]
    transport = ASGITransport(app=live, client=OUTSIDE, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://localhost") as client:
        response = await client.get("/meta")
    assert response.status_code == 401
    assert response.json()["code"] == error_codes.AUTH_UNAUTHENTICATED
    assert response.headers["www-authenticate"] == "Bearer"


# --- admin (family 6): PATCH /settings needs admin ---------------------


async def test_settings_patch_is_admin_only():
    body = {"date_style": "short"}
    assert (await _request(anonymous(), "PATCH", "/settings", json=body)).status_code == 401
    for holder in (pat(write=False), pat(write=True)):
        denied = await _request(holder, "PATCH", "/settings", json=body)
        assert denied.status_code == 403, holder.label
        assert denied.json()["code"] == error_codes.AUTH_FORBIDDEN
    # An administrator holds admin, so the request is authorized — it reaches the service
    # (a 2xx), not a 401/403.
    allowed = await _request(administrator(), "PATCH", "/settings", json=body)
    assert allowed.status_code not in (401, 403)


# --- anonymous family (9): liveness open to everyone ----------------------------


@pytest.mark.parametrize("principal", [anonymous(), administrator(), pat(write=False)])
async def test_liveness_is_anonymous(principal):
    assert (await _request(principal, "GET", "/healthz")).status_code == 200


# --- readiness (family 10): raw loopback peer only ------------------------------


async def test_readiness_answers_the_loopback_peer_and_404s_any_other():
    # The peer decides, not the principal — an administrator injected both times.
    assert (await _request(administrator(), "GET", "/readyz", peer=LOOPBACK)).status_code == 200
    outside = await _request(administrator(), "GET", "/readyz", peer=OUTSIDE)
    assert outside.status_code == 404


# --- the response profile: no-store on collection reads, not on liveness --------


async def test_no_store_on_a_read_not_on_liveness():
    read = await _request(administrator(), "GET", "/meta")
    assert read.headers.get("cache-control") == "no-store"
    live = await _request(administrator(), "GET", "/healthz")
    assert live.headers.get("cache-control") != "no-store"


async def test_no_store_on_the_deny_envelope_too():
    """A 401/403 on a no-store family carries the header as well — the middleware
    stamps the final response whatever produced it, so the deny path is not the
    gap it was when the dependency owned the header."""
    denied_401 = await _request(anonymous(), "GET", "/meta")
    assert denied_401.status_code == 401
    assert denied_401.headers.get("cache-control") == "no-store"
    denied_403 = await _request(
        pat(write=False), "PATCH", "/settings", json={"date_style": "short"}
    )
    assert denied_403.status_code == 403
    assert denied_403.headers.get("cache-control") == "no-store"


async def test_no_store_on_an_unhandled_500_too(http_client, monkeypatch):
    """An exception no handler caught is rendered by `ServerErrorMiddleware`,
    *above* the profile layer — so the stock plain-text 500 carried nothing
    (the REST sibling of a mounted route's failure, Codex upstream #212 round 1, f4).
    The app's own `Exception` handler stamps it. `http_client`, because the
    default transport re-raises the exception into the test."""
    from app.routers import meta as meta_router

    async def boom(*args, **kwargs):
        raise RuntimeError("a service failed")

    monkeypatch.setattr(meta_router, "instance_meta", boom)
    resp = await http_client.get("/meta")
    assert resp.status_code == 500
    assert resp.headers.get("cache-control") == "no-store"
    assert resp.json() == {"detail": "Internal Server Error"}


# --- the profile is enforced, not defaulted (Codex upstream #198 round 2, f1) ------------
# The real stampers around a synthetic downstream, so the handler's own
# `Cache-Control` is the axis: whatever it set — nothing, an empty value, a
# directive that permits storing, one that only revalidates, `no-store` already,
# the SDK's SSE value, mixed-case directives, two header lines, a capitalised raw
# key — the final header is the declaration. Two stampers, one table (round 3,
# f1): the middleware, reading the endpoint the adjacent router recorded, and a
# `RouteBinding`, stamping on a mounted route's own send. The unscoped negative
# controls sit beside them: a profile with no demand leaves the handler's header
# alone, and a declared cache directive is set verbatim.

_NO_STORE = ResponseProfile(no_store=True)
_PUBLIC = ResponseProfile(cache="public, max-age=3600")
_NO_DEMAND = ResponseProfile()


def _downstream(headers):
    async def downstream(scope, receive, send):
        start = {"type": "http.response.start", "status": 200}
        if headers is not None:
            start["headers"] = list(headers)
        await send(start)
        await send({"type": "http.response.body", "body": b"{}"})

    return downstream


async def _through_middleware(profile, headers, *, endpoint_resolved=True):
    """The middleware around a downstream that records its endpoint the way a
    router does — into the dict it was handed."""

    async def endpoint(scope, receive, send):  # pragma: no cover - the match key only
        pass

    policy = RoutePolicy(family=4, credential=CredentialPolicy.READ, response=profile)
    index = RouteIndex(by_endpoint={endpoint: policy}, routes=())
    send_response = _downstream(headers)

    async def downstream(scope, receive, send):
        if endpoint_resolved:
            scope["endpoint"] = endpoint
        await send_response(scope, receive, send)

    transport = ASGITransport(app=ResponseProfileMiddleware(downstream, index))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get("/probe")


async def _through_binding(profile, headers):
    """A `RouteBinding` around the downstream: the route's own send."""
    policy = RoutePolicy(family=7, credential=CredentialPolicy.MCP_TRANSPORT, response=profile)
    transport = ASGITransport(app=RouteBinding(_downstream(headers), policy))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get("/probe")


_STAMPERS = {"middleware": _through_middleware, "binding": _through_binding}


@pytest.mark.parametrize(
    "existing,final",
    [
        ([], ["no-store"]),  # absent — the only state setdefault ever handled
        ([b""], ["no-store"]),  # empty value
        ([b"public, max-age=3600"], ["no-store"]),  # permits shared storing
        ([b"private, no-cache"], ["no-store"]),  # revalidates, still stores
        ([b"no-store"], ["no-store"]),  # already right
        ([b"no-cache, no-transform"], ["no-store, no-transform"]),  # the MCP SSE stream's
        ([b"Public, No-Transform, max-age=60"], ["no-store, no-transform"]),  # mixed case
        ([b"public", b"max-age=3600"], ["no-store"]),  # two header lines become one
        ([b"no-transform", b"no-transform"], ["no-store, no-transform"]),  # kept once
    ],
)
@pytest.mark.parametrize("stamper", sorted(_STAMPERS))
async def test_no_store_replaces_every_handler_cache_control_state(stamper, existing, final):
    headers = [(b"content-type", b"application/json")]
    headers += [(b"cache-control", value) for value in existing]
    resp = await _STAMPERS[stamper](_NO_STORE, headers)
    assert resp.status_code == 200
    assert resp.headers.get_list("cache-control") == final
    assert resp.headers["content-type"] == "application/json"  # the rest is untouched


@pytest.mark.parametrize("stamper", sorted(_STAMPERS))
async def test_a_capitalised_raw_cache_control_key_is_replaced_too(stamper):
    """A raw ASGI endpoint may spell the key `Cache-Control`; header names are
    case-insensitive, so it is the same header and must not survive beside the
    stamped one (Starlette's `MutableHeaders` would have left it standing)."""
    resp = await _STAMPERS[stamper](_NO_STORE, [(b"Cache-Control", b"public, max-age=3600")])
    assert resp.headers.get_list("cache-control") == ["no-store"]


@pytest.mark.parametrize("stamper", sorted(_STAMPERS))
async def test_a_start_message_without_headers_gets_the_profile(stamper):
    resp = await _STAMPERS[stamper](_NO_STORE, None)
    assert resp.headers.get_list("cache-control") == ["no-store"]


@pytest.mark.parametrize("stamper", sorted(_STAMPERS))
@pytest.mark.parametrize("existing", [[], [b"public, max-age=3600"], [b"no-store"]])
async def test_a_profile_with_no_demand_leaves_the_handler_header_alone(stamper, existing):
    resp = await _STAMPERS[stamper](_NO_DEMAND, [(b"cache-control", v) for v in existing])
    assert resp.headers.get_list("cache-control") == [v.decode() for v in existing]


@pytest.mark.parametrize("stamper", sorted(_STAMPERS))
@pytest.mark.parametrize("existing", [[], [b"no-store"], [b"private, no-transform"]])
async def test_a_declared_cache_directive_is_set_verbatim(stamper, existing):
    """The other declared state (upstream #192's discovery documents): the profile's
    `cache` replaces the handler's value exactly, no retention."""
    resp = await _STAMPERS[stamper](_PUBLIC, [(b"cache-control", v) for v in existing])
    assert resp.headers.get_list("cache-control") == ["public, max-age=3600"]


async def test_an_unresolved_endpoint_is_left_alone():
    """No route was matched — an unrouted path — so there is no endpoint to look
    up and the middleware applies nothing."""
    resp = await _through_middleware(
        _NO_STORE, [(b"cache-control", b"public")], endpoint_resolved=False
    )
    assert resp.headers.get_list("cache-control") == ["public"]


def test_a_profile_cannot_be_no_store_and_cacheable():
    with pytest.raises(ValueError):
        ResponseProfile(no_store=True, cache="public, max-age=3600")


# --- the profile on the real graph: the status axis, and the mount ---------------


async def test_no_store_across_the_status_axis():
    """The stamp is on the final response whatever its status: a 405 for a wrong
    verb on a no-store path (raised by Starlette before the route's app, after
    the router recorded the endpoint), a 422 the parser produced before any
    dependency ran, a 404 for a row that does not exist — while an unrouted 404
    (no endpoint) and readiness for an outside peer (a declared no-demand
    profile) carry nothing."""
    wrong_verb = await _request(administrator(), "PUT", "/meta")
    assert wrong_verb.status_code == 405
    assert wrong_verb.headers.get_list("cache-control") == ["no-store"]
    unparsable = await _request(
        administrator(),
        "PATCH",
        "/settings",
        content=b"{",
        headers={"Content-Type": "application/json"},
    )
    assert unparsable.status_code == 422
    assert unparsable.headers.get_list("cache-control") == ["no-store"]
    missing = await _request(administrator(), "DELETE", f"/auth/tokens/{uuid.uuid4()}")
    assert missing.status_code == 404
    assert missing.headers.get_list("cache-control") == ["no-store"]
    unrouted = await _request(administrator(), "GET", "/no-such-route")
    assert unrouted.status_code == 404
    assert "cache-control" not in unrouted.headers
    outside = await _request(administrator(), "GET", "/readyz", peer=OUTSIDE)
    assert outside.status_code == 404
    assert "cache-control" not in outside.headers


@asynccontextmanager
async def _enforced_client(principal):
    """A fresh enforced app with its lifespan entered — the FastMCP session manager
    lives there — for the mount's rows; per test, for the cancel-scope reason in
    the module docstring."""
    live = create_app(authorization=True)
    setattr(live.state, INJECTED_PRINCIPAL_ATTR, principal)
    async with live.router.lifespan_context(live):
        transport = ASGITransport(app=live, client=LOOPBACK, raise_app_exceptions=False)
        async with AsyncClient(
            transport=transport, base_url="http://127.0.0.1:8000", headers={"Host": "localhost"}
        ) as client:
            yield client


class _CopyScope:
    """A transparent middleware that hands a *copy* of the scope downstream —
    what the ASGI contract recommends a middleware do before modifying it. A
    router below it then records its selected endpoint in the copy, invisible to
    any layer above reading its own dict (Codex upstream #198 round 3, f1)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        await self.app(dict(scope), receive, send)


def test_the_profile_middleware_is_innermost():
    """The positional guarantee the REST-side read rests on: the middleware is
    the last user middleware — Starlette builds the stack outermost-first, so
    the first one added wraps the router most closely — and between it and
    FastAPI's router sit only the framework's own `ExceptionMiddleware` and
    `AsyncExitStackMiddleware`, which pass the dict they are handed straight on.
    A middleware added later lands above it and cannot interpose."""
    live = create_app(authorization=True)
    assert live.user_middleware[-1].cls is ResponseProfileMiddleware
    live.add_middleware(_CopyScope)
    assert live.user_middleware[0].cls is _CopyScope
    assert live.user_middleware[-1].cls is ResponseProfileMiddleware


async def test_a_scope_copy_above_the_middleware_changes_nothing():
    """A scope-copying middleware anywhere above the stamping layer hands it a
    copy — which is then simply the dict FastAPI's router writes the selection
    into. Reads, the deny envelope, the parser 422 and the 405 all keep their
    profile; liveness keeps none."""
    live = create_app(authorization=True)
    live.add_middleware(_CopyScope)  # outermost
    setattr(live.state, INJECTED_PRINCIPAL_ATTR, administrator())
    transport = ASGITransport(app=live, client=LOOPBACK, raise_app_exceptions=False)
    async with AsyncClient(
        transport=transport, base_url="http://127.0.0.1:8000", headers={"Host": "localhost"}
    ) as client:
        assert (await client.get("/meta")).headers.get_list("cache-control") == ["no-store"]
        assert (await client.put("/meta")).headers.get_list("cache-control") == ["no-store"]
        bad = await client.patch(
            "/settings", content=b"{", headers={"Content-Type": "application/json"}
        )
        assert bad.status_code == 422
        assert bad.headers.get_list("cache-control") == ["no-store"]
        assert "cache-control" not in (await client.get("/healthz")).headers
        delattr(live.state, INJECTED_PRINCIPAL_ATTR)
        denied = await client.get("/meta")
        assert denied.status_code == 401
        assert denied.headers.get_list("cache-control") == ["no-store"]


async def _bearer() -> dict[str, str]:
    """A real personal access token (upstream #189) — the transport is bearer-only, so
    the mount's positives carry one; the injected principal never reaches it."""
    from tests.conftest import mint_bearer

    raw, _row = await mint_bearer({Scope.WRITE}, name="mount profile")
    return {"Authorization": f"Bearer {raw}"}


async def _assert_mount_profile(client):
    bearer = await _bearer()
    stream = await client.post("/mcp/", json=INITIALIZE, headers={**MCP_HEADERS, **bearer})
    assert stream.status_code == 200
    assert stream.headers["content-type"].startswith("text/event-stream")
    assert stream.headers.get_list("cache-control") == ["no-store, no-transform"]
    # The standalone GET of an initialised legacy session, JSON-only: SDK 2
    # reads an implicit `Accept: */*` as admitting SSE and decides the era
    # before it checks `Accept`, so a bare GET is no longer this probe.
    not_acceptable = await client.get(
        "/mcp/",
        headers={
            **bearer,
            "Accept": "application/json",  # no text/event-stream
            "MCP-Protocol-Version": "2025-06-18",
            "mcp-session-id": stream.headers["mcp-session-id"],
        },
    )
    assert not_acceptable.status_code == 406
    assert not_acceptable.headers.get_list("cache-control") == ["no-store"]
    wrong_verb = await client.put("/mcp/", headers=bearer)
    assert wrong_verb.status_code == 405
    assert wrong_verb.headers.get_list("cache-control") == ["no-store"]
    # The SDK's own 401 — no bearer at all — carries the profile too (T10).
    challenge = await client.post("/mcp/", json=INITIALIZE, headers=MCP_HEADERS)
    assert challenge.status_code == 401
    assert challenge.headers["www-authenticate"].startswith("Bearer")
    assert challenge.headers.get_list("cache-control") == ["no-store"]


@pytest.mark.parametrize("copies_scope", [False, True])
async def test_the_mcp_transport_carries_no_store_over_the_sdk_header(copies_scope):
    """The mount is declared no-store (tool results are collection data) and the
    dependency never runs there, so the route's own binding is what says so —
    on the route's send, inside whatever the child stacks above its routes. The
    SDK's own SSE header, `no-cache, no-transform`, is exactly the handler-set
    state round 2's finding 1 was about: `no-cache` still permits storing, so it
    goes; `no-transform` is kept. Its JSON error responses carry no cache header
    at all and gain one. With `copies_scope`, the mount is rebuilt around the same
    child with a scope-copying middleware in front (round 3, f1) — the binding
    sits below it and nothing changes."""
    live = create_app(authorization=True)
    if copies_scope:
        old = next(r for r in live.routes if isinstance(r, Mount) and r.path == "/mcp")
        live.router.routes[live.router.routes.index(old)] = Mount(
            "/mcp", app=old._base_app, middleware=[Middleware(_CopyScope)]
        )
    setattr(live.state, INJECTED_PRINCIPAL_ATTR, administrator())
    async with live.router.lifespan_context(live):
        transport = ASGITransport(app=live, client=LOOPBACK, raise_app_exceptions=False)
        async with AsyncClient(
            transport=transport, base_url="http://127.0.0.1:8000", headers={"Host": "localhost"}
        ) as client:
            await _assert_mount_profile(client)


@pytest.mark.parametrize("path", ["/openapi.json", "/docs", "/redoc"])
async def test_the_generated_docs_routes_carry_no_store(path):
    """Family 11 is declared no-store and the dependency does not run for the
    generated handlers (plain Starlette routes; upstream #188 re-registers them guarded);
    they are the app's own routes, so the innermost middleware covers them by
    position like every other route of the app."""
    resp = await _request(administrator(), "GET", path)
    assert resp.status_code == 200
    assert resp.headers.get_list("cache-control") == ["no-store"]


# --- the shipped app IS enforced -------------------------------------------------


async def test_the_shipped_app_enforces(anon_client):
    """The module-level `app` uvicorn and the suite import runs default-deny: an
    anonymous caller is 401 on a read. (The suite's own `client` fixture injects
    an administrator, which is why every other test still reaches its route —
    `anon_client` is the un-injected caller.)"""
    resp = await anon_client.get("/meta")
    assert resp.status_code == 401
    assert resp.json()["code"] == error_codes.AUTH_UNAUTHENTICATED


async def test_the_shipped_app_still_serves_an_administrator(client):
    assert (await client.get("/meta")).status_code == 200
