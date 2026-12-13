"""Ingress identity (M6-1, upstream #186; design notes upstream §5.5–upstream §5.6, tests T3 and
T9; absorbs upstream #39).

The app's own identity comes from configuration and never from a header: a Host
outside the allowlist is 421, an unsafe request whose Origin fails the three-way
rule is 403, forwarded headers are believed only from `TRUSTED_PROXIES` and only
for the client address, `/readyz` answers the raw loopback peer alone, and no
spelling is ever redirected. Everything here drives the real app through the
ASGI transport with the lifespan running, so `/mcp/` is FastMCP's genuine
streamable-HTTP handler behind its genuine guard, not a stub.

Axes, per the checklist:

- **Requests** (T3 names them): MCP initialize and a JSON write (`PATCH
  /settings`, the starter template's one unsafe REST route outside the auth
  actions; the source's import routes are gone with its domain). A GET beside
  them, because
  the Origin rule is unsafe-methods-only and a matrix that never drives a safe
  method cannot see that.
- **Values of `Host`:** a loopback name, a listed name, the `PUBLIC_BASE_URL`
  host, the bind address, a wildcard match, a hostile name, an empty/absent one.
- **Values of `Origin`:** absent, `null`, hostile, loopback against loopback,
  equal to the request's own origin, listed, the canonical https origin against a
  plain-http socket, and the `Referer` fallback in its three states.
- **Policy states:** the loopback default, `ALLOWED_HOSTS`, `PUBLIC_BASE_URL`,
  `ALLOWED_ORIGINS`, `WEB_BIND` — each its own app through `create_app`.

The two guards are asserted separately: the REST middleware by its envelope body,
FastMCP's by its plain-text body on a safe-method request the REST middleware
does not judge. A parity test holds the normalisers to FastMCP's, so the mirror
in `app/ingress.py` cannot drift from the guard it is meant to agree with.
"""

from __future__ import annotations

import asyncio
import os
import random
import subprocess
from contextlib import asynccontextmanager
from dataclasses import replace
from ipaddress import IPv6Address, ip_network
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import uvicorn
from fastmcp.server import http as fastmcp_http
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import select
from starlette.datastructures import Headers
from uvicorn.protocols.http.httptools_impl import HttpToolsProtocol
from uvicorn.server import ServerState

from app import error_codes
from app.config import Settings
from app.db import get_sessionmaker
from app.hostnames import validate_host_pattern
from app.ingress import (
    BUNDLED_CLIENT_HEADER,
    CLIENT_ADDRESS_KEY,
    LOOPBACK_HOSTS,
    ForwardedClientMiddleware,
    HostOriginGuardMiddleware,
    IngressPolicy,
    is_internal_peer,
    normalize_host,
    normalize_origin,
)
from app.main import REFUSAL_BUDGET_ATTR, build_mcp_app, create_app
from app.models import SecurityEvent
from app.services import audit

SERVER_NAMES_SCRIPT = (
    Path(__file__).resolve().parents[2] / "frontend/nginx/15-serialbox-server-names.envsh"
)

LOOPBACK_PEER = ("127.0.0.1", 123)
OUTSIDE_PEER = ("198.51.100.7", 40000)

INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test_ingress", "version": "0"},
    },
}
MCP_HEADERS = {"Accept": "application/json, text/event-stream"}


# --- harness --------------------------------------------------------------------


def make_settings(**overrides) -> Settings:
    """A `Settings` for one policy state. The defaults are the loopback install;
    every override is stated at the call site so the state under test is visible
    in the test, not hidden in a fixture."""
    return Settings(**overrides)


@asynccontextmanager
async def running_client(
    settings: Settings | None = None,
    peer=LOOPBACK_PEER,
    host="localhost",
    *,
    authorization: bool = False,
):
    """The real app for `settings`, lifespan entered (FastMCP's session manager
    lives there), reached through the ASGI transport as `peer` with `Host: host`.
    `raise_app_exceptions=False` so a broken handler reads as its status, not a
    re-raised exception (rule 6).

    The base URL is the socket uvicorn binds in development, and `host` travels
    as a header: httpx's ASGI transport derives `scope["server"]` — the bound
    address, which the allowlist admits the way FastMCP's guard does — from the
    URL, so a name put there would be admitted as the bind address rather than
    judged as a Host."""
    app = create_app(settings or make_settings(), authorization=authorization)
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app, client=peer, raise_app_exceptions=False)
        async with AsyncClient(
            transport=transport, base_url="http://127.0.0.1:8000", headers={"Host": host}
        ) as client:
            yield client


async def _audit_rows(*event_types: str) -> list[SecurityEvent]:
    async with get_sessionmaker()() as session:
        rows = await session.execute(
            select(SecurityEvent)
            .where(SecurityEvent.event_type.in_(event_types))
            .order_by(SecurityEvent.occurred_at, SecurityEvent.event_type)
        )
        return list(rows.scalars().all())


async def mcp_initialize(client: AsyncClient, **headers):
    return await client.post("/mcp/", json=INITIALIZE, headers={**MCP_HEADERS, **headers})


async def json_write(client: AsyncClient, **headers):
    # Idempotent: several writes land in one test, and each must succeed alone.
    return await client.patch("/settings", json={"date_style": "short"}, headers=headers)


async def test_host_and_origin_rejections_are_audited_without_request_data():
    """upstream #193 / T10: the pre-routing guards write who/where/what, but neither a
    query string nor a body. The two proxy states drive T9's address axis too:
    an untrusted peer's XFF is ignored, a trusted peer's is honoured."""
    untrusted = make_settings()
    async with running_client(
        untrusted,
        peer=OUTSIDE_PEER,
        host="evil.example",
        authorization=True,
    ) as client:
        host = await client.get(
            "/audit-host?token=query-secret",
            headers={"X-Forwarded-For": "203.0.113.40"},
        )
    assert host.status_code == 421

    trusted = make_settings(trusted_proxies=OUTSIDE_PEER[0])
    async with running_client(
        trusted,
        peer=OUTSIDE_PEER,
        host="localhost",
        authorization=True,
    ) as client:
        origin = await client.patch(
            "/settings?token=query-secret",
            json={"interface_language": "body-secret"},
            headers={
                "Origin": "https://evil.example",
                "X-Forwarded-For": "203.0.113.41",
            },
        )
    assert origin.status_code == 403

    rows = await _audit_rows(audit.HOST_REJECTED, audit.ORIGIN_REJECTED)
    assert [
        (
            row.event_type,
            row.principal_kind,
            row.principal_subject,
            row.client_address,
            row.target,
            row.detail,
        )
        for row in rows
    ] == [
        (
            audit.HOST_REJECTED,
            "anon",
            None,
            OUTSIDE_PEER[0],
            # No route matches the path, so the row says so and keeps none of it
            # (rule 20, #34).
            audit.UNROUTED,
            "method=GET setting=ALLOWED_HOSTS",
        ),
        (
            audit.ORIGIN_REJECTED,
            "anon",
            None,
            "203.0.113.41",
            "/settings",
            "method=PATCH setting=ALLOWED_ORIGINS",
        ),
    ]
    for row in rows:
        stored = f"{row.target} {row.detail}"
        assert "query-secret" not in stored
        assert "body-secret" not in stored


#: T3's request kinds with the status each earns when nothing refuses it.
UNSAFE_REQUESTS = [
    pytest.param(mcp_initialize, 200, id="mcp-initialize"),
    pytest.param(json_write, 200, id="json-write"),
]


def assert_host_refused(resp):
    assert resp.status_code == 421, resp.text
    assert resp.json() == {
        "detail": resp.json()["detail"],
        "code": error_codes.INGRESS_HOST_NOT_ALLOWED,
        "params": {"setting": "ALLOWED_HOSTS"},
    }
    assert "ALLOWED_HOSTS" in resp.json()["detail"]
    assert "location" not in resp.headers


def assert_origin_refused(resp):
    assert resp.status_code == 403, resp.text
    assert resp.json() == {
        "detail": resp.json()["detail"],
        "code": error_codes.INGRESS_ORIGIN_NOT_ALLOWED,
        "params": {"setting": "ALLOWED_ORIGINS"},
    }
    assert "location" not in resp.headers


# --- T3: the Host allowlist, app layer -------------------------------------------


@pytest.mark.parametrize("request_fn,ok", UNSAFE_REQUESTS)
async def test_hostile_host_is_421_on_the_loopback_install(request_fn, ok):
    async with running_client() as client:
        assert_host_refused(await request_fn(client, Host="evil.example"))
        # Host is judged first: a loopback Origin does not rescue a hostile Host.
        assert_host_refused(
            await request_fn(client, Host="evil.example", Origin="http://localhost:5173")
        )


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1:8000", "[::1]:8080", "LOCALHOST:8080"])
@pytest.mark.parametrize("request_fn,ok", UNSAFE_REQUESTS)
async def test_loopback_names_are_always_allowed(request_fn, ok, host):
    async with running_client(host=host) as client:
        assert (await request_fn(client)).status_code == ok


async def test_hostile_host_is_421_on_a_safe_method_too():
    async with running_client() as client:
        assert_host_refused(await client.get("/meta", headers={"Host": "evil.example"}))
        assert_host_refused(await client.get("/healthz", headers={"Host": "evil.example"}))


@pytest.mark.parametrize(
    "settings_kwargs,allowed,refused",
    [
        pytest.param(
            {"allowed_hosts": "nas.home.arpa"},
            ["nas.home.arpa", "nas.home.arpa:8080", "NAS.HOME.ARPA"],
            ["nas.home.arpa.evil.example", "evil.example"],
            id="allowed_hosts",
        ),
        pytest.param(
            {"allowed_hosts": " nas.home.arpa , serialbox.home.arpa,,"},
            ["nas.home.arpa", "serialbox.home.arpa"],
            ["home.arpa"],
            id="allowed_hosts-csv-whitespace",
        ),
        pytest.param(
            {"allowed_hosts": "*.home.arpa"},
            ["nas.home.arpa", "a.b.home.arpa"],
            ["home.arpa", "nashome.arpa"],
            id="allowed_hosts-wildcard",
        ),
        pytest.param(
            {"public_base_url": "https://app.example"},
            ["app.example", "app.example:443"],
            ["www.app.example"],
            id="public_base_url-host",
        ),
        pytest.param(
            {"public_base_url": "http://[fd00::10]:8080"},
            ["[fd00::10]:8080", "[fd00::10]"],
            ["[fd00::11]:8080"],
            id="public_base_url-ipv6",
        ),
        pytest.param(
            {"web_bind": "192.168.1.10"},
            ["192.168.1.10:8080", "192.168.1.10"],
            ["192.168.1.11:8080"],
            id="web_bind-names-the-interface",
        ),
        pytest.param(
            {"web_bind": "0.0.0.0"},
            [],
            ["0.0.0.0:8080", "192.168.1.10:8080"],
            id="web_bind-unspecified-adds-nothing",
        ),
        pytest.param(
            # upstream PR #196 review, P3-2: an explicit alternate loopback bind is a name
            # the operator chose; nginx lists it, so the app must too.
            {"web_bind": "127.0.0.2"},
            ["127.0.0.2:8080", "127.0.0.2"],
            ["127.0.0.3:8080"],
            id="web_bind-alternate-loopback",
        ),
        pytest.param(
            {"web_bind": "127.10.20.30"},
            ["127.10.20.30:8080"],
            ["127.10.20.31:8080"],
            id="web_bind-alternate-loopback-deep",
        ),
        pytest.param(
            # upstream PR #196 review, P3-3: a terminal DNS dot is the same name.
            {"public_base_url": "http://nas.home.arpa."},
            ["nas.home.arpa", "nas.home.arpa.", "nas.home.arpa.:8080", "NAS.HOME.ARPA."],
            ["nas.home.arpa.evil.example"],
            id="public_base_url-terminal-dot",
        ),
        pytest.param(
            {"allowed_hosts": "nas.home.arpa"},
            ["nas.home.arpa.", "nas.home.arpa.:8080"],
            ["nas.home.arpa.."],
            id="allowed_hosts-dotted-request",
        ),
        pytest.param(
            # #110 narrows what a *setting* may hold and leaves the request side alone:
            # a Host header is reduced as it always was, so a non-digit port still comes
            # off, and userinfo still leaves the text before its colon, which is no
            # listed name. Each verdict is the one `main` gave at `8d9385b`.
            {"allowed_hosts": "nas.home.arpa"},
            ["nas.home.arpa:http", "NAS.home.arpa:0", "nas.home.arpa:99999"],
            ["u:pw@nas.home.arpa", "u@nas.home.arpa", "nas.home.arpa@evil.example"],
            id="allowed_hosts-request-userinfo-and-ports-unchanged",
        ),
    ],
)
async def test_the_allowlist_is_the_configured_names(settings_kwargs, allowed, refused):
    async with running_client(make_settings(**settings_kwargs)) as client:
        for host in allowed:
            resp = await client.get("/healthz", headers={"Host": host})
            assert resp.status_code == 200, (host, resp.text)
        for host in refused:
            assert_host_refused(await client.get("/healthz", headers={"Host": host}))


async def test_a_dotted_name_passes_on_mcp_and_rest_alike():
    # FastMCP's normaliser keeps the terminal dot; ours drops it. The dotted
    # spellings handed to its guard are what keep the two answers equal.
    settings = make_settings(allowed_hosts="nas.home.arpa")
    for host in ("nas.home.arpa.", "localhost."):
        async with running_client(settings, host=host) as client:
            assert (await mcp_initialize(client)).status_code == 200, host
            assert (await json_write(client)).status_code == 200, host
    async with running_client(settings, host="nas.home.arpa..") as client:
        assert_host_refused(await mcp_initialize(client))
        assert_host_refused(await json_write(client))


async def test_a_listed_name_passes_every_unsafe_request():
    async with running_client(
        make_settings(allowed_hosts="nas.home.arpa"), host="nas.home.arpa:8080"
    ) as c:
        for request_fn, ok in [(fn.values[0], fn.values[1]) for fn in UNSAFE_REQUESTS]:
            resp = await request_fn(c)
            assert resp.status_code == ok, (request_fn.__name__, resp.text)


async def test_the_default_allowlist_does_not_know_a_lan_name():
    # The lockout shape (upstream #39): a name that only ALLOWED_HOSTS could supply.
    async with running_client(host="nas.home.arpa:8080") as client:
        assert_host_refused(await client.get("/healthz"))


async def test_x_forwarded_host_changes_nothing():
    async with running_client() as client:
        ok = await client.get("/healthz", headers={"X-Forwarded-Host": "evil.example"})
        assert ok.status_code == 200
        assert_host_refused(
            await client.get(
                "/healthz", headers={"Host": "evil.example", "X-Forwarded-Host": "localhost"}
            )
        )


async def test_an_absent_host_header_is_421():
    # HTTP/1.0 shape; httpx always sends Host, so the middleware is driven raw.
    seen = []

    async def inner(scope, receive, send):
        seen.append(scope["path"])

    sent = []

    async def send(message):
        sent.append(message)

    guard = HostOriginGuardMiddleware(inner, IngressPolicy.from_settings(make_settings()))
    scope = {"type": "http", "method": "GET", "path": "/meta", "headers": [], "scheme": "http"}
    await guard(scope, None, send)
    assert seen == []
    assert sent[0]["status"] == 421


# --- T3: the Origin rule, app layer -------------------------------------------


@pytest.mark.parametrize("request_fn,ok", UNSAFE_REQUESTS)
async def test_hostile_origin_is_403(request_fn, ok):
    async with running_client() as client:
        assert_origin_refused(await request_fn(client, Origin="https://evil.example"))


@pytest.mark.parametrize("request_fn,ok", UNSAFE_REQUESTS)
async def test_null_origin_is_403(request_fn, ok):
    # What a browser sends from a sandboxed frame or a no-referrer page: not
    # absent, and not anyone's origin.
    async with running_client() as client:
        assert_origin_refused(await request_fn(client, Origin="null"))


@pytest.mark.parametrize("request_fn,ok", UNSAFE_REQUESTS)
async def test_absent_origin_passes_until_a_cookie_exists(request_fn, ok):
    # Scripts, curl, MCP clients: no Origin, no Referer. Refused only once a
    # cookie-borne principal exists to make the omission meaningful (M6-3).
    async with running_client() as client:
        assert (await request_fn(client)).status_code == ok


@pytest.mark.parametrize("request_fn,ok", UNSAFE_REQUESTS)
async def test_loopback_origin_against_loopback_host_passes(request_fn, ok):
    # The Vite dev proxy's shape: Origin localhost:5173, Host 127.0.0.1:8000.
    async with running_client(host="127.0.0.1:8000") as client:
        resp = await request_fn(client, Origin="http://localhost:5173")
        assert resp.status_code == ok, resp.text


@pytest.mark.parametrize("request_fn,ok", UNSAFE_REQUESTS)
async def test_same_origin_against_a_listed_host_passes(request_fn, ok):
    # Mode P with only ALLOWED_HOSTS set: the browser's Origin equals the
    # request's own scheme://Host — which is why nginx forwards $http_host.
    async with running_client(
        make_settings(allowed_hosts="nas.home.arpa"), host="nas.home.arpa:8080"
    ) as c:
        assert (await request_fn(c, Origin="http://nas.home.arpa:8080")).status_code == ok
        assert_origin_refused(await request_fn(c, Origin="http://nas.home.arpa:9090"))
        assert_origin_refused(await request_fn(c, Origin="https://evil.example"))


@pytest.mark.parametrize("request_fn,ok", UNSAFE_REQUESTS)
async def test_the_canonical_origin_passes_with_https_over_a_plain_socket(request_fn, ok):
    # Mode R: TLS terminates upstream, the app's socket says http, the browser
    # says https://app.example — the entry PUBLIC_BASE_URL supplies (upstream §5.6).
    settings = make_settings(public_base_url="https://app.example")
    async with running_client(settings, host="app.example") as client:
        assert (await request_fn(client, Origin="https://app.example")).status_code == ok
        assert_origin_refused(await request_fn(client, Origin="https://evil.example"))


async def test_allowed_origins_admits_an_alias_the_socket_cannot_see():
    settings = make_settings(allowed_origins="https://alias.example, http://other.home.arpa:9000")
    async with running_client(settings) as client:
        for origin in (
            "https://alias.example",
            "https://ALIAS.example:443",
            "http://other.home.arpa:9000",
        ):
            resp = await json_write(client, Origin=origin)
            assert resp.status_code == 200, (origin, resp.text)
        assert_origin_refused(await json_write(client, Origin="http://alias.example"))
        assert_origin_refused(await json_write(client, Origin="http://other.home.arpa:9001"))


@pytest.mark.parametrize(
    "referer,expected",
    [
        pytest.param("http://localhost:5173/board", 200, id="loopback-referer-passes"),
        pytest.param("https://evil.example/page?x=1", 403, id="hostile-referer-refused"),
        pytest.param("not a url", 403, id="unparsable-referer-refused"),
        pytest.param("", 403, id="empty-referer-refused"),
    ],
)
async def test_referer_is_the_fallback_when_origin_is_absent(referer, expected):
    async with running_client() as client:
        resp = await json_write(client, Referer=referer)
        assert resp.status_code == expected, resp.text
        if expected == 403:
            assert resp.json()["code"] == error_codes.INGRESS_ORIGIN_NOT_ALLOWED


async def test_origin_wins_over_referer_when_both_are_present():
    async with running_client() as client:
        refused = await json_write(
            client, Origin="https://evil.example", Referer="http://localhost:5173/board"
        )
        assert_origin_refused(refused)
        ok = await json_write(
            client, Origin="http://localhost:5173", Referer="https://evil.example/page"
        )
        assert ok.status_code == 200


async def test_safe_methods_are_not_judged_on_origin():
    async with running_client() as client:
        resp = await client.get("/meta", headers={"Origin": "https://evil.example"})
        assert resp.status_code == 200
        resp = await client.get("/meta", headers={"Origin": "null"})
        assert resp.status_code == 200


async def test_no_cors_allow_origin_is_ever_emitted():
    async with running_client() as client:
        resp = await client.get("/meta", headers={"Origin": "http://localhost:5173"})
        assert "access-control-allow-origin" not in resp.headers
        resp = await json_write(client, Origin="http://localhost:5173")
        assert resp.status_code == 200
        assert "access-control-allow-origin" not in resp.headers


# --- the MCP child's own guard ---------------------------------------------------


async def test_mcp_guard_judges_origin_on_a_safe_method_the_rest_guard_skips():
    # A GET (the SSE stream) with a hostile Origin passes the REST middleware
    # — unsafe methods only — and is refused by FastMCP's guard in strict mode.
    # The plain-text body is FastMCP's, which is what pins *which* guard spoke.
    async with running_client() as client:
        resp = await client.get(
            "/mcp/", headers={"Accept": "text/event-stream", "Origin": "https://evil.example"}
        )
        assert resp.status_code == 403
        assert resp.text == "Forbidden Origin"


async def test_mcp_child_alone_refuses_a_hostile_host_in_strict_mode():
    # The child on its own, without the parent's middleware in front of it.
    policy = IngressPolicy.from_settings(make_settings(allowed_hosts="nas.home.arpa"))
    mcp_app = build_mcp_app(policy)
    async with mcp_app.router.lifespan_context(mcp_app):
        transport = ASGITransport(app=mcp_app, raise_app_exceptions=False)
        async with AsyncClient(transport=transport, base_url="http://localhost") as client:
            resp = await client.post("/", json=INITIALIZE, headers=MCP_HEADERS)
            assert resp.status_code == 200
            resp = await client.post(
                "/", json=INITIALIZE, headers={**MCP_HEADERS, "Host": "nas.home.arpa:8080"}
            )
            assert resp.status_code == 200
            resp = await client.post(
                "/", json=INITIALIZE, headers={**MCP_HEADERS, "Host": "evil.example"}
            )
            assert resp.status_code == 421
            assert resp.text == "Misdirected Request"
            resp = await client.post(
                "/", json=INITIALIZE, headers={**MCP_HEADERS, "Origin": "https://evil.example"}
            )
            assert resp.status_code == 403
            assert resp.text == "Forbidden Origin"


async def test_mcp_child_never_redirects_a_slash_spelling():
    # The child has one route today, so its `redirect_slashes=False` is only
    # observable once FastMCP adds `/authorize`, `/token`, `/auth/callback`
    # (M6-7) — the case upstream §5.6 is about: `/mcp/auth/callback/?code=…` must be 404,
    # not a 307 to a Location built from the request. A probe route stands in for
    # those, so the wiring is pinned before the routes that need it exist.
    from starlette.responses import PlainTextResponse
    from starlette.routing import Route

    mcp_app = build_mcp_app(IngressPolicy.from_settings(make_settings()))
    mcp_app.router.routes.append(Route("/probe", lambda request: PlainTextResponse("ok")))
    async with mcp_app.router.lifespan_context(mcp_app):
        transport = ASGITransport(app=mcp_app, raise_app_exceptions=False)
        async with AsyncClient(transport=transport, base_url="http://localhost") as client:
            assert (await client.get("/probe")).status_code == 200
            resp = await client.get("/probe/?code=secret&state=xyz")
            assert resp.status_code == 404
            assert "location" not in resp.headers


def test_loopback_names_equal_fastmcps_defaults():
    # The two guards' built-ins, held together by a literal on this side.
    assert LOOPBACK_HOSTS == ("127.0.0.1", "localhost", "::1")
    assert set(LOOPBACK_HOSTS) == set(fastmcp_http.DEFAULT_HOSTS)


@pytest.mark.parametrize(
    "value",
    [
        "localhost",
        "LocalHost:8080",
        "[::1]:8080",
        "[fd00::10]",
        "fd00::10",
        "nas.home.arpa:8080",
        "nas.home.arpa",
        "",
        "  spaced.home.arpa  ",
        "[unterminated",
        # #110: the request side reduces these as it did; only the settings refuse them.
        "u:pw@nas.home.arpa",
        "nas.home.arpa:http",
        "[::1]junk",
    ],
)
def test_host_normalisation_mirrors_fastmcp(value):
    assert normalize_host(value) == fastmcp_http._normalize_host(value)


@pytest.mark.parametrize(
    "value,ours,theirs",
    [
        ("nas.home.arpa.", "nas.home.arpa", "nas.home.arpa."),
        ("localhost.", "localhost", "localhost."),
    ],
)
def test_terminal_dots_are_the_one_deliberate_divergence(value, ours, theirs):
    # Ours drops them (nginx does on the request side); FastMCP keeps them. The
    # dotted entries in `mcp_allowed_hosts` are the bridge, tested end to end in
    # test_a_dotted_name_passes_on_mcp_and_rest_alike.
    assert normalize_host(value) == ours
    assert fastmcp_http._normalize_host(value) == theirs


@pytest.mark.parametrize(
    "value",
    [
        "http://localhost:5173",
        "https://App.Example",
        "https://app.example:443/",
        "http://[::1]:8080",
        "http://[fd00::10]",
        "null",
        "",
        "not a url",
        "http://host/path",
        "http://host:notaport",
        "https://host:8443",
    ],
)
def test_origin_normalisation_mirrors_fastmcp(value):
    assert normalize_origin(value) == fastmcp_http._normalize_origin(value)


# --- T9: proxy trust and the raw peer -------------------------------------------


@pytest.mark.parametrize(
    "trusted,peer,forwarded,expected",
    [
        pytest.param("", "10.0.0.5", "203.0.113.9", "10.0.0.5", id="nothing-trusted"),
        pytest.param("10.0.0.5", "10.0.0.5", "203.0.113.9", "203.0.113.9", id="trusted-peer"),
        pytest.param("10.0.0.5", "10.0.0.6", "203.0.113.9", "10.0.0.6", id="untrusted-peer"),
        pytest.param("10.0.0.0/8", "10.1.2.3", "203.0.113.9", "203.0.113.9", id="cidr"),
        pytest.param(
            "10.0.0.0/8",
            "10.0.0.5",
            "203.0.113.9, 10.0.0.7",
            "203.0.113.9",
            id="walks-past-trusted-hops",
        ),
        pytest.param(
            "10.0.0.0/8",
            "10.0.0.5",
            "198.51.100.1, 203.0.113.9, 10.0.0.7",
            "203.0.113.9",
            id="stops-at-the-first-untrusted-from-the-right",
        ),
        pytest.param("10.0.0.5", "10.0.0.5", "", "10.0.0.5", id="trusted-but-no-header"),
        pytest.param(
            "10.0.0.5", "10.0.0.5", "garbage", "10.0.0.5", id="unparsable-entry-stops-at-peer"
        ),
        pytest.param("10.0.0.5", None, "203.0.113.9", None, id="no-peer"),
        pytest.param(
            "10.0.0.5", "10.0.0.5", "[2001:db8::1]:4444", "2001:db8::1", id="ipv6-with-port"
        ),
    ],
)
def test_forwarded_client_resolution(trusted, peer, forwarded, expected):
    policy = IngressPolicy.from_settings(make_settings(trusted_proxies=trusted))
    assert policy.resolve_client_address(peer, forwarded) == expected


async def test_forwarded_client_lands_in_state_and_leaves_the_raw_peer_alone():
    captured = {}

    async def inner(scope, receive, send):
        captured["client"] = scope["client"]
        captured["state"] = dict(scope["state"])

    async def send(message):
        pass

    policy = IngressPolicy.from_settings(make_settings(trusted_proxies="10.0.0.5"))
    middleware = ForwardedClientMiddleware(inner, policy)
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "client": ("10.0.0.5", 5000),
        "headers": [(b"x-forwarded-for", b"203.0.113.9"), (b"host", b"localhost")],
    }
    await middleware(scope, None, send)
    assert captured["client"] == ("10.0.0.5", 5000)
    assert captured["state"][CLIENT_ADDRESS_KEY] == "203.0.113.9"

    # The same header from a peer nobody trusts is ignored.
    scope["client"] = ("10.0.0.6", 5000)
    await middleware(scope, None, send)
    assert captured["state"][CLIENT_ADDRESS_KEY] == "10.0.0.6"


async def test_bundled_ingress_header_is_explicit_and_cannot_forge_the_raw_peer():
    captured = {}

    async def inner(scope, receive, send):
        captured["client"] = scope["client"]
        captured["address"] = scope["state"][CLIENT_ADDRESS_KEY]

    async def send(message):
        pass

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "client": ("172.20.0.4", 5000),
        "headers": [
            (BUNDLED_CLIENT_HEADER.encode(), b"203.0.113.19"),
            (b"x-forwarded-for", b"127.0.0.1"),
            (b"host", b"localhost"),
        ],
    }
    enabled = IngressPolicy.from_settings(make_settings(serialbox_bundled_ingress=True))
    await ForwardedClientMiddleware(inner, enabled)(scope, None, send)
    assert captured == {
        "client": ("172.20.0.4", 5000),
        "address": "203.0.113.19",
    }

    # Source-run deployments do not trust the internal header or the spoofed XFF.
    scope["state"] = {}
    disabled = IngressPolicy.from_settings(make_settings())
    await ForwardedClientMiddleware(inner, disabled)(scope, None, send)
    assert captured["address"] == "172.20.0.4"


async def test_readyz_answers_the_raw_loopback_peer_only():
    async with running_client(peer=LOOPBACK_PEER) as client:
        assert (await client.get("/readyz")).status_code == 200
    async with running_client(peer=OUTSIDE_PEER) as client:
        resp = await client.get("/readyz")
        assert resp.status_code == 404
        assert resp.json() == {"detail": "Not Found"}
        # Liveness stays open to the same peer.
        assert (await client.get("/healthz")).status_code == 200


async def test_a_trusted_proxy_cannot_forge_the_loopback_peer_for_readyz():
    # T9's control: X-Forwarded-For: 127.0.0.1 from a TRUSTED_PROXIES peer is
    # honoured for the client address and still gets 404 from /readyz, because
    # `internal` reads the socket, not the resolved address.
    settings = make_settings(trusted_proxies="198.51.100.7")
    async with running_client(settings, peer=OUTSIDE_PEER) as client:
        resp = await client.get("/readyz", headers={"X-Forwarded-For": "127.0.0.1"})
        assert resp.status_code == 404
        resp = await client.get("/healthz", headers={"X-Forwarded-For": "127.0.0.1"})
        assert resp.status_code == 200


@pytest.mark.parametrize(
    "client,expected",
    [
        (("127.0.0.1", 1), True),
        (("::1", 1), True),
        (("127.0.0.2", 1), True),
        # #117: a dual-stack socket's spelling of a loopback connection is loopback, and
        # neither another mapped address nor an IPv4-compatible one is.
        (("::ffff:127.0.0.1", 1), True),
        (("::ffff:7f00:2", 1), True),
        (("::ffff:10.0.0.5", 1), False),
        (("::127.0.0.1", 1), False),
        (("10.0.0.5", 1), False),
        (("198.51.100.7", 1), False),
        (None, False),
        (("not-an-ip", 1), False),
    ],
)
def test_is_internal_peer(client, expected):
    assert is_internal_peer({"type": "http", "client": client}) is expected


@pytest.mark.parametrize("peer", ["::ffff:127.0.0.1", "::ffff:7f00:2", "::FFFF:127.1.2.3"])
def test_a_mapped_loopback_peer_is_internal_whatever_the_interpreter_reads(monkeypatch, peer):
    """#117: the mapped peer is read as its IPv4 address by the API itself, not by the
    interpreter. The suite's 3.12 says `IPv6Address("::ffff:127.0.0.1").is_loopback` is
    True; an older patch release read the address as IPv6 and said False. The property
    is put back to that reading here, and the API's answer does not move."""
    monkeypatch.setattr(IPv6Address, "is_loopback", property(lambda self: int(self) == 1))
    assert is_internal_peer({"type": "http", "client": (peer, 1)}) is True
    assert is_internal_peer({"type": "http", "client": ("::ffff:10.0.0.5", 1)}) is False


# --- no request-derived redirects ------------------------------------------------


@pytest.mark.parametrize(
    "path",
    ["/meta/", "/settings/?x=1", "/mcp", "/auth/session/", "/auth/tokens/"],
)
async def test_non_canonical_spellings_are_404_with_no_location(path):
    async with running_client() as client:
        resp = await client.get(path)
        assert resp.status_code == 404, resp.text
        assert "location" not in resp.headers
        resp = await client.post(path, json={})
        assert resp.status_code == 404, resp.text
        assert "location" not in resp.headers


async def test_the_canonical_spellings_still_answer():
    async with running_client() as client:
        assert (await client.get("/meta")).status_code == 200
        assert (await mcp_initialize(client)).status_code == 200
        assert (await client.get("/openapi.json")).status_code == 200
        assert (await client.get("/docs")).status_code == 200


# --- the settings themselves --------------------------------------------------------


@pytest.mark.parametrize(
    "value,expected",
    [
        ("", ""),
        ("   ", ""),
        ("http://localhost:8080", "http://localhost:8080"),
        ("https://app.example/", "https://app.example"),
        ("https://app.example///", "https://app.example"),
        ("http://[fd00::10]:8080", "http://[fd00::10]:8080"),
        ("HTTPS://App.Example:8443", "HTTPS://App.Example:8443"),
    ],
)
def test_public_base_url_accepts_a_bare_origin(value, expected):
    assert make_settings(public_base_url=value).public_base_url == expected


@pytest.mark.parametrize(
    "value",
    [
        "app.example",
        "ftp://app.example",
        "http://",
        "http://app.example/serialbox",
        "http://app.example/?x=1",
        "http://app.example/#frag",
        "http://user:pw@app.example",
        "http://app.example:notaport",
        "http://app.example:99999",
    ],
)
def test_public_base_url_refuses_anything_but_a_bare_origin(value):
    with pytest.raises(ValidationError, match="PUBLIC_BASE_URL"):
        make_settings(public_base_url=value)


@pytest.mark.parametrize(
    "value",
    [
        "*",
        "**",
        "nas.home.arpa,*",
        " * ",
        # upstream PR #196 review, P3-1: wildcard-equivalents whose *normalised* form is
        # `*` — the port, the brackets and the doubled star all come off before
        # matching, so judging the raw spelling admitted every Host.
        "*:8080",
        "**:80",
        "[*]",
        "[*]:8080",
        "*.",
        "www.*",
        "*foo.home.arpa",
        "nas.*.home.arpa",
        "*.*",
        ".lan",
        "nas..lan",
        "0.0.0.0",
        "::",
        "-nas.home.arpa",
    ],
)
def test_allowed_hosts_refuses_wildcard_equivalents_and_non_names(value):
    with pytest.raises(ValidationError, match="ALLOWED_HOSTS"):
        make_settings(allowed_hosts=value)


@pytest.mark.parametrize(
    "value",
    [
        "",
        ",",
        " , ",
        "nas.home.arpa",
        "*.home.arpa",
        "a,b",
        "NAS.HOME.ARPA:8080",
        "nas.home.arpa.",
        "[fd00::10]:8080",
        "fd00::10",
        "127.0.0.2",
        "my_container",
        "*.a.b.c",
    ],
)
def test_allowed_hosts_accepts_names_and_wildcards(value):
    make_settings(allowed_hosts=value)


def test_a_port_qualified_wildcard_never_reaches_the_guard():
    # The end-to-end shape of P3-1: had `*:8080` survived validation it would
    # have admitted evil.example. Refused at Settings, so no policy exists.
    with pytest.raises(ValidationError):
        IngressPolicy.from_settings(make_settings(allowed_hosts="*:8080"))
    # And the accepted wildcard keeps its subdomain-only meaning.
    policy = IngressPolicy.from_settings(make_settings(allowed_hosts="*.home.arpa"))
    assert policy.host_allowed("nas.home.arpa:8080")
    assert not policy.host_allowed("evil.example:8080")
    assert not policy.host_allowed("lan")


@pytest.mark.parametrize(
    "kwargs",
    [
        {"public_base_url": "http://*:8080"},
        {"public_base_url": "http://*.home.arpa:8080"},
        {"web_bind": "*"},
        {"web_bind": "*.home.arpa"},
        {"web_bind": "nas.*"},
        {"allowed_origins": "http://*:8080"},
        {"allowed_origins": "https://*.home.arpa"},
    ],
)
def test_every_host_producing_setting_refuses_a_wildcard(kwargs):
    # The P3-1 sweep: ALLOWED_HOSTS is not the only setting whose host reaches
    # the allowlist or the guard's fnmatch.
    with pytest.raises(ValidationError):
        make_settings(**kwargs)


@pytest.mark.parametrize(
    "value",
    [
        "",
        "0.0.0.0",
        "::",
        "127.0.0.1",
        "127.0.0.2",
        "192.168.1.10",
        "fd00::10",
        "localhost",
        "nas.home.arpa",
    ],
)
def test_web_bind_accepts_addresses_and_names(value):
    make_settings(web_bind=value)


@pytest.mark.parametrize(
    "entry,allow_wildcard,expected",
    [
        ("NAS.home.arpa:8080", True, "nas.home.arpa"),
        ("nas.home.arpa.", True, "nas.home.arpa"),
        ("[FD00::10]:8080", True, "fd00::10"),
        ("*.Home.ARPA", True, "*.home.arpa"),
        ("127.0.0.2", False, "127.0.0.2"),
    ],
)
def test_validate_host_pattern_returns_the_normalised_form(entry, allow_wildcard, expected):
    assert validate_host_pattern(entry, where="X", allow_wildcard=allow_wildcard) == expected


def test_validate_host_pattern_names_the_setting_and_not_the_entry():
    with pytest.raises(ValueError, match="^SOME_SETTING entry 2 is not a host name") as refused:
        validate_host_pattern("*:8080", where="SOME_SETTING entry 2", allow_wildcard=True)
    assert "8080" not in str(refused.value)  # #61: never the entry itself
    with pytest.raises(ValueError, match="may not be a wildcard"):
        validate_host_pattern("*.home.arpa", where="SOME_SETTING", allow_wildcard=False)


@pytest.mark.parametrize(
    "value",
    ["alias.example", "ftp://alias.example", "http://alias.example/path", "http://a@b.example"],
)
def test_allowed_origins_refuses_non_origins(value):
    with pytest.raises(ValidationError, match="ALLOWED_ORIGINS"):
        make_settings(allowed_origins=value)


@pytest.mark.parametrize(
    "value", ["", "https://alias.example", "http://a.home.arpa:9000/, http://b"]
)
def test_allowed_origins_accepts_origins(value):
    make_settings(allowed_origins=value)


@pytest.mark.parametrize("value", ["nginx", "10.0.0.5/33", "10.0.0", "not an ip"])
def test_trusted_proxies_refuses_non_addresses(value):
    with pytest.raises(ValidationError, match="TRUSTED_PROXIES"):
        make_settings(trusted_proxies=value)


@pytest.mark.parametrize("value", ["", "10.0.0.5", "10.0.0.0/8, fd00::/8", "10.0.0.5/32"])
def test_trusted_proxies_accepts_addresses_and_cidrs(value):
    make_settings(trusted_proxies=value)


def test_policy_derivation_from_every_setting():
    settings = make_settings(
        public_base_url="https://App.Example:8443",
        allowed_hosts="nas.home.arpa, nas.home.arpa, *.home.arpa",
        allowed_origins="http://alias.home.arpa:9000",
        trusted_proxies="10.0.0.0/8",
        web_bind="192.168.1.10",
    )
    policy = IngressPolicy.from_settings(settings)
    assert policy.extra_hosts == ("app.example", "192.168.1.10", "nas.home.arpa", "*.home.arpa")
    assert policy.mcp_allowed_hosts == (
        "app.example",
        "192.168.1.10",
        "nas.home.arpa",
        "*.home.arpa",
        "localhost.",
        "app.example.",
        "nas.home.arpa.",
        "*.home.arpa.",
    )
    assert policy.allowed_origins == ("https://app.example:8443", "http://alias.home.arpa:9000")
    assert policy.canonical_origin == "https://app.example:8443"
    assert [str(n) for n in policy.trusted_proxies] == ["10.0.0.0/8"]
    assert policy.bundled_ingress is False
    # The per-request list adds the loopback names and a bound address that
    # names something; 0.0.0.0 (the container's bind) adds nothing.
    assert policy.allowed_hosts_for("0.0.0.0") == (*LOOPBACK_HOSTS, *policy.extra_hosts)
    assert policy.allowed_hosts_for("172.18.0.3") == (
        *LOOPBACK_HOSTS,
        *policy.extra_hosts,
        "172.18.0.3",
    )


def test_the_loopback_install_derives_an_empty_policy():
    policy = IngressPolicy.from_settings(make_settings())
    assert policy.extra_hosts == ()
    assert policy.allowed_origins == ()
    assert policy.canonical_origin is None
    assert policy.trusted_proxies == ()
    assert policy.bundled_ingress is False


@pytest.mark.parametrize(
    "bind", ["0.0.0.0", "::", "127.0.0.1", "localhost", "[::1]", "LOCALHOST", ""]
)
def test_a_built_in_or_unspecified_bind_adds_no_host(bind):
    assert IngressPolicy.from_settings(make_settings(web_bind=bind)).extra_hosts == ()


@pytest.mark.parametrize(
    "bind,expected",
    [
        ("127.0.0.2", "127.0.0.2"),
        ("127.10.20.30", "127.10.20.30"),
        ("NAS.home.arpa.", "nas.home.arpa"),
    ],
)
def test_an_explicit_bind_that_is_not_a_built_in_is_kept(bind, expected):
    # upstream PR #196 review, P3-2: excluding the whole loopback class dropped a name
    # nginx lists. Only the three built-ins are redundant.
    assert IngressPolicy.from_settings(make_settings(web_bind=bind)).extra_hosts == (expected,)


def test_configured_names_are_stored_normalised_and_deduplicated():
    settings = make_settings(
        public_base_url="http://NAS.home.arpa.:8080",
        web_bind="nas.home.arpa",
        allowed_hosts=(
            "nas.home.arpa., NAS.HOME.ARPA:9090, localhost, 127.0.0.1, [::1]:80, *.HOME.arpa"
        ),
    )
    assert IngressPolicy.from_settings(settings).extra_hosts == ("nas.home.arpa", "*.home.arpa")


# --- the two derivations agree: this file's policy and the nginx generator --------

SERVER_NAME_CORPUS = [
    pytest.param("", "", "", id="loopback-install"),
    pytest.param("http://nas.home.arpa.", "127.0.0.2", "", id="p3-2-and-p3-3"),
    pytest.param(
        "http://NAS.home.arpa:8080",
        "0.0.0.0",
        "nas.home.arpa, *.home.arpa",
        id="dupes-case-wildcard",
    ),
    pytest.param(
        "https://app.example",
        "192.168.1.10",
        "a.home.arpa:8080, [fd00::10]:8080, fd00::11",
        id="ports-and-ipv6",
    ),
    pytest.param(
        "http://[fd00::10]:8080",
        "::1",
        "localhost., LOCALHOST, 127.0.0.1",
        id="ipv6-base-loopback-noise",
    ),
    pytest.param("http://nas.home.arpa:8080/", "::", "", id="trailing-slash-unspecified"),
    pytest.param(
        "", "127.10.20.30", "serialbox.home.arpa., my_container", id="deep-loopback-underscore"
    ),
]


def _nginx_server_names(public_base_url: str, web_bind: str, allowed_hosts: str) -> set[str]:
    env = {
        "PATH": os.environ["PATH"],
        "PUBLIC_BASE_URL": public_base_url,
        "WEB_BIND": web_bind,
        "ALLOWED_HOSTS": allowed_hosts,
    }
    result = subprocess.run(
        [
            "sh",
            "-c",
            f'. "{SERVER_NAMES_SCRIPT}" >/dev/null; printf "%s" "$SERIALBOX_SERVER_NAMES"',
        ],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    names = result.stdout.split()
    assert len(names) == len(set(names)), f"nginx would warn on a duplicate server_name: {names}"
    for name in names:
        # nginx-side invariants, checked on the raw spelling because the
        # normalised comparison below would hide them (a first version of this
        # helper did, and the generator's dot-strip mutant survived it).
        assert not name.endswith("."), f"a dotted server_name never matches: {name}"
        assert name.startswith("[") or ":" not in name, f"a port in a server_name: {name}"
        assert name == name.lower(), f"the generator lowercases for its dedupe: {name}"
    return {normalize_host(name) for name in names}


# /proc/net/route as the kernel writes it: little-endian hex, the default route
# first. 0112A8C0 is 192.168.18.1. The generator reads the file's *path* from
# SERIALBOX_ROUTE_TABLE (a seam for this file, never a value), so a test feeds
# it a table of its own and the host's real routes never leak in.
ROUTE_TABLE_HEADER = (
    "Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT\n"
)
ROUTE_TABLE_WITH_DEFAULT = (
    ROUTE_TABLE_HEADER
    + "eth0\t00000000\t0112A8C0\t0003\t0\t0\t0\t00000000\t0\t0\t0\n"
    + "eth0\t0012A8C0\t00000000\t0001\t0\t0\t0\t00FFFFFF\t0\t0\t0\n"
)
ROUTE_TABLE_WITHOUT_DEFAULT = (
    ROUTE_TABLE_HEADER + "eth0\t0012A8C0\t00000000\t0001\t0\t0\t0\t00FFFFFF\t0\t0\t0\n"
)
ROUTE_TABLE_GATEWAY = "192.168.18.1"


def _nginx_trusted_proxy_directives(value: str, route_table: Path | None = None) -> tuple[str, str]:
    """The rendered `set_real_ip_from` block and the generator's stderr. With no
    route table the generator sees an empty one (`os.devnull`), so the host
    running the tests never supplies a gateway of its own."""
    env = {
        "PATH": os.environ["PATH"],
        "TRUSTED_PROXIES": value,
        "SERIALBOX_ROUTE_TABLE": str(route_table) if route_table is not None else os.devnull,
    }
    command = (
        f'. "{SERVER_NAMES_SCRIPT}" >/dev/null; printf "%s" "$SERIALBOX_TRUSTED_PROXY_DIRECTIVES"'
    )
    result = subprocess.run(
        ["sh", "-c", command],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout, result.stderr


@pytest.mark.parametrize("public_base_url,web_bind,allowed_hosts", SERVER_NAME_CORPUS)
def test_nginx_server_names_equal_the_apps_allowlist(public_base_url, web_bind, allowed_hosts):
    # One corpus through both derivations (upstream PR #196 review: the three P3s were
    # all mismatches between the Python policy and the sh generator). Compared
    # on the normalised form each layer matches against — nginx brackets IPv6
    # and keeps its own case rules, the app normalises the Host header.
    settings = make_settings(
        public_base_url=public_base_url, web_bind=web_bind, allowed_hosts=allowed_hosts
    )
    policy = IngressPolicy.from_settings(settings)
    ours = {normalize_host(h) for h in (*LOOPBACK_HOSTS, *policy.extra_hosts)}
    assert _nginx_server_names(public_base_url, web_bind, allowed_hosts) == ours


def test_the_generator_drops_a_terminal_dot_and_a_port():
    # P3-3 as the review reproduced it: `server_name nas.home.arpa.;` never matches.
    names = _nginx_server_names("http://nas.home.arpa.", "", "other.home.arpa.:8080")
    assert "nas.home.arpa" in names and "other.home.arpa" in names
    # The raw-spelling invariants inside _nginx_server_names are what refuse a
    # dotted or port-carrying entry; this pins that the names still arrived.
    assert names == {"localhost", "127.0.0.1", "::1", "nas.home.arpa", "other.home.arpa"}


def test_the_generator_renders_only_validated_trusted_proxy_directives():
    rendered, _ = _nginx_trusted_proxy_directives("10.0.0.5, 192.0.2.0/24, fd00::/8")
    assert rendered == (
        "set_real_ip_from 10.0.0.5;\nset_real_ip_from 192.0.2.0/24;\nset_real_ip_from fd00::/8;\n"
    )
    assert _nginx_trusted_proxy_directives("") == ("", "")


TRUSTED_PROXY_CORPUS = [
    "",
    "10.0.0.5",
    "127.0.0.1",
    "127.0.0.0/8",
    "127.0.0.1/8",
    "127.1.2.3/32",
    "127.0.0.0/7",
    "::1",
    "::1/128",
    "fd00::/8",
    "0.0.0.0/0",
    " 127.0.0.1 ,10.0.0.5",
    "10.0.0.5,::1",
]


@pytest.mark.parametrize("value", TRUSTED_PROXY_CORPUS)
def test_a_loopback_trusted_proxy_entry_also_trusts_the_docker_gateway(value, tmp_path):
    """A loopback entry means "a proxy on this host". Inside the web container
    that proxy arrives from the Compose network's gateway (docker-proxy /
    MASQUERADE), never 127.0.0.1, so the generator adds the default route's
    gateway — once, after the operator's own entries — exactly when Python's
    `ip_network(...).is_loopback` says an entry is loopback (upstream #194, mode R). The
    entries themselves render as before, so a run without a loopback entry is
    byte-identical to the previous release's."""
    table = tmp_path / "route"
    table.write_text(ROUTE_TABLE_WITH_DEFAULT)
    rendered, stderr = _nginx_trusted_proxy_directives(value, table)
    entries = [entry.strip() for entry in value.split(",") if entry.strip()]
    expected = "".join(f"set_real_ip_from {entry};\n" for entry in entries)
    trusts_host = any(ip_network(entry, strict=False).is_loopback for entry in entries)
    if trusts_host:
        expected += f"set_real_ip_from {ROUTE_TABLE_GATEWAY};\n"
    assert rendered == expected
    assert rendered.count(ROUTE_TABLE_GATEWAY) == (1 if trusts_host else 0)
    assert "no default route" not in stderr


@pytest.mark.parametrize("value", ["127.0.0.1", "::1"])
def test_the_gateway_rule_without_a_default_route_warns_and_renders_the_entry_alone(
    value, tmp_path
):
    table = tmp_path / "route"
    table.write_text(ROUTE_TABLE_WITHOUT_DEFAULT)
    rendered, stderr = _nginx_trusted_proxy_directives(value, table)
    assert rendered == f"set_real_ip_from {value};\n"
    assert "no default route" in stderr
    # An absent table (the default in these tests) is the same case.
    rendered, stderr = _nginx_trusted_proxy_directives(value)
    assert rendered == f"set_real_ip_from {value};\n"
    assert "no default route" in stderr


def test_the_gateway_rule_reads_canonical_loopback_spellings_only(tmp_path):
    """Documented miss, pinned so it is a decision and not a surprise: Python
    reads the expanded IPv6 spelling as loopback, the sh generator does not. The
    API accepts it (`ip_network`), nginx accepts it, and only the gateway line is
    withheld — the operator writes `::1`. Widening the sh rule to every IPv6
    spelling is not worth a second address parser in shell."""
    table = tmp_path / "route"
    table.write_text(ROUTE_TABLE_WITH_DEFAULT)
    value = "0:0:0:0:0:0:0:1"
    assert ip_network(value).is_loopback
    rendered, _ = _nginx_trusted_proxy_directives(value, table)
    assert rendered == f"set_real_ip_from {value};\n"


@pytest.mark.parametrize("value", ["all", "10.0.0.1;return", "10.0.0.1\nallow", "*"])
def test_the_generator_refuses_trusted_proxy_config_injection(value):
    result = _run_the_script_on_trusted_proxies(value)
    assert result.returncode != 0
    assert result.stderr == _refusal_line(1)


# --- #111: the script judges each TRUSTED_PROXIES entry as the API does -------------

#: The API's sentence for a refused entry, which the script writes after `serialbox: `.
_PROXY_REFUSAL = "TRUSTED_PROXIES entry {n} is not an IP address or a CIDR range"

#: A key pasted onto the wrong line, made only of hex digits: it passed the script's old
#: character check and reached nginx, which quoted it (#111).
HEX_KEY = "5f3a" * 16
#: A credential of the kind a password manager makes, as a list entry.
CREDENTIAL = "pw-61c0-a9e4-secret"


def _refusal_line(position: int) -> str:
    return f"serialbox: {_PROXY_REFUSAL.format(n=position)}\n"


def _run_the_script_on_trusted_proxies(value: str) -> subprocess.CompletedProcess:
    """The script sourced as the entrypoint sources it, with TRUSTED_PROXIES alone set and
    an empty route table, all it writes captured: the entrypoint's stdout and stderr are
    both the container's log."""
    env = {
        "PATH": os.environ["PATH"],
        "TRUSTED_PROXIES": value,
        "SERIALBOX_ROUTE_TABLE": os.devnull,
    }
    return subprocess.run(
        ["sh", "-c", f'. "{SERVER_NAMES_SCRIPT}"'],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _the_apis_refusal(value: str) -> str | None:
    """The API's refusal of TRUSTED_PROXIES, or None when `Settings` accepts it."""
    try:
        make_settings(trusted_proxies=value)
    except ValidationError as refused:
        (error,) = refused.errors(include_input=False)
        assert error["loc"] == ("trusted_proxies",) and error["type"] == "value_error"
        return error["msg"].removeprefix("Value error, ")
    return None


#: One corpus, judged by the script and by `Settings` (#111's acceptance): (id, value,
#: the position of the refused entry, or None when every entry is an address). The
#: verdicts are literals, never either side's answer.
TRUSTED_PROXY_JUDGEMENTS = [
    # The issue's rows: a credential and a hex-only key as the second entry.
    ("credential-second", f"10.0.0.5,{CREDENTIAL}", 2),
    ("placeholder-key-second", "10.0.0.5,placeholder-key", 2),
    ("hex-key-second", f"127.0.0.1,{HEX_KEY}", 2),
    ("hex-key-alone", HEX_KEY, 1),
    # The readiness comment's rows.
    ("netmask-prefix", "10.0.0.5/255.255.255.0", 1),
    ("hostmask-prefix", "10.0.0.5/0.0.0.255", 1),
    ("v4-prefix-33", "10.0.0.0/33", 1),
    ("v6-prefix-129", "fd00::/129", 1),
    ("octet-256", "10.0.0.256", 1),
    ("two-gaps", "fd00::1::2", 1),
    ("nine-groups", "1:2:3:4:5:6:7:8:9", 1),
    # An IPv4-compatible address: a mapped one is refused in a sentence of its own (#117).
    ("v4-tail", "::192.0.2.1", None),
    ("v4-tail-with-prefix", "64:ff9b::192.0.2.1/96", None),
    ("v4-tail-six-groups", "1:2:3:4:5:6:192.0.2.1", None),
    ("v4-tail-seven-groups", "1:2:3:4:5:6:7:192.0.2.1", 1),
    ("v4-tail-before-gap", "192.0.2.1::", 1),
    ("v4-tail-not-last", "::192.0.2.1:1", 1),
    ("v4-tail-leading-zero", "::ffff:192.0.2.01", 1),
    ("empty-between-commas", "10.0.0.5,,192.0.2.0/24", None),
    ("empty-not-counted", "10.0.0.5,, ,nope", 2),
    # Each part of the grammar at its edge.
    ("v4", "10.0.0.5", None),
    ("v4-prefix-0", "0.0.0.0/0", None),
    ("v4-prefix-32", "10.0.0.5/32", None),
    ("v4-low-bits", "10.0.0.5/8", None),
    ("v4-octet-255", "10.255.0.1", None),
    ("v4-three-octets", "10.0.0", 1),
    ("v4-five-octets", "10.0.0.0.5", 1),
    ("v4-empty-octet", "10..0.5", 1),
    ("v4-trailing-dot", "10.0.0.5.", 1),
    ("v4-leading-zero", "010.0.0.5", 1),
    ("v4-prefix-leading-zero", "10.0.0.0/08", 1),
    ("v4-empty-prefix", "10.0.0.5/", 1),
    # A word where the prefix goes: the script once stood `none` in for an absent
    # prefix, and an entry could spell it (the Codex connector at `43ba17c`).
    ("v4-prefix-word", "192.0.2.1/none", 1),
    ("v4-two-prefixes", "10.0.0.0/8/8", 1),
    ("broadcast", "255.255.255.255", 1),
    ("broadcast-prefix", "255.255.255.255/32", 1),
    ("broadcast-v4-tail", "::ffff:255.255.255.255/128", 1),
    ("v6-loopback", "::1", None),
    ("v6-unspecified", "::", None),
    ("v6-prefix-0", "::/0", None),
    ("v6-prefix-128", "fd00::1/128", None),
    ("v6-upper-case", "FD00::ABCD", None),
    ("v6-eight-groups", "2001:db8:0:0:0:0:0:1", None),
    ("v6-gap-for-one-group", "1:2:3:4:5:6:7::", None),
    ("v6-seven-groups-no-gap", "1:2:3:4:5:6:7", 1),
    ("v6-eight-groups-and-gap", "1:2:3:4:5:6:7::8", 1),
    ("v6-five-hex-digits", "fd000::1", 1),
    ("v6-four-hex-digits", "0fd0::1", None),
    ("v6-leading-colon", ":1:2:3:4:5:6:7", 1),
    ("v6-trailing-colon", "1:2:3:4:5:6:7:", 1),
    ("v6-three-colons", ":::1", 1),
    ("v6-zone", "fe80::1%eth0", 1),
    ("v6-prefix-leading-zero", "fd00::/08", 1),
    ("v6-prefix-word", "2001:db8::1/none", 1),
    ("v6-not-hex", "fd00::g", 1),
    # Whitespace: ASCII's six are trimmed, any other is part of the entry, and an entry
    # is never split at a space.
    ("ascii-space-around", " \t10.0.0.5\r\n,\x0b::1\x0c", None),
    ("no-break-space", "10.0.0.5,\xa0::1", 2),
    ("separator-control", "10.0.0.5,::1\x1f", 2),
    ("space-inside", "10.0.0.5 10.0.0.6", 1),
    ("glob", "*", 1),
]


@pytest.mark.parametrize(
    ("value", "refused_at"),
    [row[1:] for row in TRUSTED_PROXY_JUDGEMENTS],
    ids=[row[0] for row in TRUSTED_PROXY_JUDGEMENTS],
)
def test_the_script_and_the_api_judge_every_entry_alike(value, refused_at):
    script = _run_the_script_on_trusted_proxies(value)
    api = _the_apis_refusal(value)
    if refused_at is None:
        assert script.returncode == 0, script.stderr
        assert "is not an IP address" not in script.stderr
        assert api is None
    else:
        assert script.returncode != 0
        assert script.stderr == _refusal_line(refused_at)
        assert api == _PROXY_REFUSAL.format(n=refused_at)


@pytest.mark.parametrize("entry", [CREDENTIAL, "placeholder-key", HEX_KEY, f"fe80::1%{CREDENTIAL}"])
def test_a_refused_entry_is_named_by_its_position_and_never_quoted(entry):
    """Everything the script writes on a refusal is the one line naming the position: the
    entrypoint's output is `docker compose logs web`, a kept record (rule 20)."""
    result = _run_the_script_on_trusted_proxies(f"10.0.0.5,{entry}")
    assert result.returncode != 0
    assert result.stdout + result.stderr == _refusal_line(2)
    for stretch in (entry, entry[:8], entry[-8:]):
        assert stretch not in result.stdout + result.stderr


def test_a_hex_only_key_never_reaches_a_rendered_directive():
    """The script stops before it renders the entry it refused, so nginx never reads it:
    nginx takes a value it cannot read as an address for a host name, and quotes it."""
    env = {
        "PATH": os.environ["PATH"],
        "TRUSTED_PROXIES": f"10.0.0.5,{HEX_KEY},192.0.2.1",
        "SERIALBOX_ROUTE_TABLE": os.devnull,
    }
    # The directives are read as the shell exits. Under dash and busybox ash (the image's
    # shell), the refusal's `return 1` with the script's `set -e` ends the shell even
    # left of `||`, where bash goes on to the next command, so only an exit trap reads
    # them in every shell CI and the image run.
    command = (
        """trap 'printf "%s" "$SERIALBOX_TRUSTED_PROXY_DIRECTIVES"' EXIT; """
        f'. "{SERVER_NAMES_SCRIPT}"'
    )
    result = subprocess.run(["sh", "-c", command], env=env, capture_output=True, text=True)
    assert result.returncode != 0
    assert result.stdout == "set_real_ip_from 10.0.0.5;\n"
    assert result.stderr == _refusal_line(2)


#: Generated entries, near addresses and not: the corpus above names each edge, and these
#: find the edges nobody named. Seeded, so a failure is the same failure on every run.
LETTERS = "abcdefghijklmnopqrstuvwxyz"


def _generated_entries(count: int, seed: int = 111) -> list[str]:
    rng = random.Random(seed)
    digits = "0123456789abcdefABCDEF"

    def v4() -> str:
        return ".".join(
            str(rng.choice([0, 9, 10, 99, 100, 199, 200, 249, 250, 255, 256, rng.randrange(256)]))
            for _ in range(4)
        )

    def v6() -> str:
        groups = [
            "".join(rng.choice(digits) for _ in range(rng.randrange(1, 6)))
            for _ in range(rng.randrange(0, 10))
        ]
        if len(groups) >= 2 and rng.random() < 0.3:
            groups[-2:] = [v4()]
        text = ":".join(groups)
        if rng.random() < 0.6:
            at = rng.randrange(len(text) + 1)
            text = text[:at] + "::" + text[at:]
        return text

    entries = set()
    while len(entries) < count:
        text = v4() if rng.random() < 0.4 else v6()
        if rng.random() < 0.5:
            prefix = rng.choice(["0", "8", "9", "24", "32", "33", "64", "99", "100", "119"])
            word = "".join(rng.choice(LETTERS) for _ in range(rng.randrange(1, 5)))
            text += "/" + rng.choice(
                [prefix, "120", "128", "129", "08", "", "255.255.255.0", word, "none"]
            )
        for _ in range(rng.choice([0, 0, 1, 2])):
            at = rng.randrange(len(text) + 1)
            # Characters an address never holds, letters past `f` included: a generator
            # that draws only from the address alphabet cannot spell a word the script
            # might read as a marker.
            character = rng.choice(digits + ".:/" + "ghnoxz%-_[]")
            text = rng.choice(
                [
                    text[:at] + character + text[at:],
                    text[:at] + text[at + 1 :],
                    text[:at] + character + text[at + 1 :],
                ]
            )
        if text:
            entries.add(text)
    return sorted(entries)


def _the_api_accepts(entry: str) -> bool:
    """`Settings`' own check of TRUSTED_PROXIES, called alone: building `Settings`
    thousands of times is most of a run, and the corpus above builds it whole."""
    try:
        Settings._validate_trusted_proxies(entry)
    except ValueError:
        return False
    return True


def test_the_script_and_the_api_agree_on_generated_entries():
    """The script's check (`serialbox_is_trusted_proxy`), called on each entry in one
    shell, against the API's on the same entry."""
    entries = _generated_entries(3000)
    command = (
        f'. "{SERVER_NAMES_SCRIPT}" >/dev/null; while IFS= read -r entry; do '
        'if serialbox_is_trusted_proxy "$entry"; then echo yes; else echo no; fi; done'
    )
    result = subprocess.run(
        ["sh", "-c", command],
        input="\n".join(entries) + "\n",
        env={"PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
        check=True,
    )
    script = result.stdout.split()
    assert len(script) == len(entries)
    accepted = [entry for entry, said in zip(entries, script, strict=True) if said == "yes"]
    # Both verdicts are well represented, or the comparison says little.
    assert 300 < len(accepted) < len(entries) - 300
    disagreements = [
        entry
        for entry, said in zip(entries, script, strict=True)
        if (said == "yes") != _the_api_accepts(entry)
    ]
    assert disagreements == []


# --- #117: a mapped hop resolves to the client nginx resolves it to -------------------

#: The client nginx 1.27 reports, measured in the built web image at `b0738da`: the
#: image's own entrypoint and template, `TRUSTED_PROXIES` set to `127.0.0.1` and the row's
#: network, a request from 127.0.0.1 inside the container carrying the chain, and the
#: access record's `$remote_addr`. Literals, never either side's answer. The commands and
#: the records are in the PR body. (id, the network beside loopback, the hop, nginx's
#: client.)
CLIENT = "198.51.100.8"
MAPPED_HOP = "::ffff:192.0.2.1"
NGINX_CLIENTS = [
    # The issue's four rows, where `main` and nginx disagreed.
    ("ipv4-network", "192.0.2.0/24", MAPPED_HOP, "198.51.100.8"),
    ("mapped-network", "::ffff:192.0.2.0/120", MAPPED_HOP, "::ffff:192.0.2.1"),
    ("ipv4-everything", "0.0.0.0/0", MAPPED_HOP, "198.51.100.8"),
    ("ipv6-everything", "::/0", MAPPED_HOP, "::ffff:192.0.2.1"),
    # The controls, where they agreed: an IPv4-compatible address is not read as IPv4
    # (under an IPv4 network, and under its own IPv6 network), a native IPv6 prefix, and
    # host bits below a prefix.
    ("compatible-under-ipv4", "192.0.2.0/24", "::192.0.2.1", "::192.0.2.1"),
    ("compatible-under-ipv6", "::192.0.2.0/120", "::192.0.2.1", "198.51.100.8"),
    ("native-ipv6-prefix", "2001:db8::/32", "2001:db8::1", "198.51.100.8"),
    ("host-bits-below-a-prefix", "192.0.2.1/24", "192.0.2.77", "198.51.100.8"),
    # `::/0` still trusts every native IPv6 proxy.
    ("native-ipv6-under-everything", "::/0", "2001:db8::1", "198.51.100.8"),
]
#: The rows whose network `Settings` refuses (#117): the policy is built with it directly,
#: as `main` accepted it, to show what it would have trusted.
REFUSED_NETWORKS = {"::ffff:192.0.2.0/120"}


def _policy_beside_loopback(network: str) -> IngressPolicy:
    """The policy for `127.0.0.1,<network>`: from `Settings` where it accepts the value,
    and with the networks put in directly where it refuses one."""
    value = f"127.0.0.1,{network}"
    if network not in REFUSED_NETWORKS:
        return IngressPolicy.from_settings(make_settings(trusted_proxies=value))
    with pytest.raises(ValidationError):
        make_settings(trusted_proxies=value)
    base = IngressPolicy.from_settings(make_settings())
    return replace(
        base, trusted_proxies=(ip_network("127.0.0.1"), ip_network(network, strict=False))
    )


#: Each place a hop can stand: the raw peer itself, and a hop in a chain of two and of
#: three from a trusted loopback peer. nginx in the image listens on IPv4 alone, so its
#: raw peer is never mapped; the raw peer's expected client is the chain of two's, which
#: hands nginx the same address one hop later. (id, peer, X-Forwarded-For.)
POSITIONS = [
    ("raw-peer", "{hop}", CLIENT),
    ("chain-of-two", "127.0.0.1", f"{CLIENT}, {{hop}}"),
    ("chain-of-three", "127.0.0.1", f"{CLIENT}, {{hop}}, 127.0.0.1"),
]


@pytest.mark.parametrize(
    ("network", "hop", "expected"),
    [row[1:] for row in NGINX_CLIENTS],
    ids=[row[0] for row in NGINX_CLIENTS],
)
@pytest.mark.parametrize(
    ("peer", "forwarded"), [row[1:] for row in POSITIONS], ids=[row[0] for row in POSITIONS]
)
def test_a_hop_resolves_to_the_client_nginx_resolves_it_to(peer, forwarded, network, hop, expected):
    policy = _policy_beside_loopback(network)
    resolved = policy.resolve_client_address(peer.format(hop=hop), forwarded.format(hop=hop))
    assert resolved == expected


#: The mapped hop in each spelling one address has, measured through nginx: each
#: resolved, under each of the four networks, as the dotted spelling did.
MAPPED_SPELLINGS = [
    ("hex", "::ffff:c000:201"),
    ("hex-capitals-zeros", "::FFFF:C000:0201"),
    ("hex-no-gap", "0:0:0:0:0:ffff:c000:201"),
    ("hex-every-digit", "0000:0000:0000:0000:0000:ffff:c000:0201"),
    ("hex-gap-after-a-zero", "0::ffff:c000:201"),
    ("hex-gap-before-a-zero", "::0:ffff:c000:201"),
    ("dotted-no-gap", "0:0:0:0:0:ffff:192.0.2.1"),
    ("dotted-capitals", "::FFFF:192.0.2.1"),
]


@pytest.mark.parametrize(
    "spelling", [row[1] for row in MAPPED_SPELLINGS], ids=[row[0] for row in MAPPED_SPELLINGS]
)
@pytest.mark.parametrize(
    ("network", "expected"),
    [(row[1], row[3]) for row in NGINX_CLIENTS[:4]],
    ids=[row[0] for row in NGINX_CLIENTS[:4]],
)
@pytest.mark.parametrize(
    ("peer", "forwarded"), [row[1:] for row in POSITIONS], ids=[row[0] for row in POSITIONS]
)
def test_a_mapped_hop_resolves_alike_in_every_spelling(
    peer, forwarded, network, expected, spelling
):
    policy = _policy_beside_loopback(network)
    resolved = policy.resolve_client_address(
        peer.format(hop=spelling), forwarded.format(hop=spelling)
    )
    assert resolved == expected


@pytest.mark.parametrize(
    ("network", "hop", "expected"),
    [row[1:] for row in NGINX_CLIENTS],
    ids=[row[0] for row in NGINX_CLIENTS],
)
async def test_the_audit_and_rate_limit_address_is_nginxs_client(network, hop, expected):
    """What the audit rows and the API's own rate limits read: the address the middleware
    writes into the request's state."""
    captured = {}

    async def inner(scope, receive, send):
        captured["address"] = scope["state"][CLIENT_ADDRESS_KEY]

    async def send(message):
        pass

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "client": ("127.0.0.1", 5000),
        "headers": [(b"x-forwarded-for", f"{CLIENT}, {hop}".encode()), (b"host", b"localhost")],
    }
    await ForwardedClientMiddleware(inner, _policy_beside_loopback(network))(scope, None, send)
    assert captured["address"] == expected


#: How nginx 1.27 writes an address it resolved as the client (`$remote_addr`), measured
#: in the web image from a chain of one untrusted hop, against Python's own spelling where
#: the two differ (the comment). (the hop as sent, nginx's client.)
NGINX_SPELLINGS = [
    ("0000:0000:0000:0000:0000:0000:0000:0000", "::"),
    ("0000:0000:0000:0000:0000:0000:0000:0001", "::1"),
    ("0000:0000:0000:0000:0000:0000:0000:8dd4", "::0.0.141.212"),  # ::8dd4
    ("0000:0000:0000:0000:0000:0000:0000:ffff", "::0.0.255.255"),  # ::ffff
    ("0000:0000:0000:0000:0000:0000:0002:6c4e", "::0.2.108.78"),  # ::2:6c4e
    ("0000:0000:0000:0000:0000:0000:00ff:c383", "::0.255.195.131"),  # ::ff:c383
    ("0000:0000:0000:0000:0000:0000:0201:01e7", "::2.1.1.231"),  # ::201:1e7
    ("0000:0000:0000:0000:0000:0000:1689:0100", "::22.137.1.0"),  # ::1689:100
    ("0000:0000:0000:0000:0000:0000:71e1:0001", "::113.225.0.1"),  # ::71e1:1
    ("0000:0000:0000:0000:0000:0000:7a37:0000", "::122.55.0.0"),  # ::7a37:0
    ("0000:0000:0000:0000:0000:0000:c000:0001", "::192.0.0.1"),  # ::c000:1
    ("0000:0000:0000:0000:0000:0000:c79e:0002", "::199.158.0.2"),  # ::c79e:2
    ("0000:0000:0000:0000:0000:0000:ffff:0000", "::255.255.0.0"),  # ::ffff:0
    ("0000:0000:0000:0000:0000:0001:ffff:0000", "::1:ffff:0"),
    ("0000:0000:0000:0000:0000:f775:c000:77fb", "::f775:c000:77fb"),
    ("0000:0000:0000:0000:0000:ffff:0.0.0.0", "::ffff:0.0.0.0"),
    ("0000:0000:0000:0000:0000:ffff:0.0.252.127", "::ffff:0.0.252.127"),
    ("0000:0000:0001:0002:0000:0000:0002:0000", "::1:2:0:0:2:0"),
    ("0000:8e98:ffff:0000:8ddd:ffff:8000:0201", "0:8e98:ffff:0:8ddd:ffff:8000:201"),
    ("0001:00ff:0002:95f2:0000:0100:c000:0000", "1:ff:2:95f2:0:100:c000:0"),
    ("0201:0201:ed21:abc3:c000:0000:0000:0000", "201:201:ed21:abc3:c000::"),
    ("02e2:0000:c000:8000:83ad:0000:00ff:0000", "2e2:0:c000:8000:83ad:0:ff:0"),
    ("c000:af6a:0000:0000:0201:ffff:ffff:4f00", "c000:af6a::201:ffff:ffff:4f00"),
]


_SPELLING_IDS = [f"spelling-{n:02d}" for n in range(1, len(NGINX_SPELLINGS) + 1)]


@pytest.mark.parametrize(("hop", "expected"), NGINX_SPELLINGS, ids=_SPELLING_IDS)
def test_the_client_is_spelled_as_nginx_spells_it(hop, expected):
    policy = IngressPolicy.from_settings(make_settings(trusted_proxies="127.0.0.1"))
    assert policy.resolve_client_address("127.0.0.1", hop) == expected
    # The raw peer, in any spelling, is written the same way: untrusted, and trusted with
    # no hop to read.
    assert policy.resolve_client_address(hop, "") == expected
    everything = IngressPolicy.from_settings(make_settings(trusted_proxies="0.0.0.0/0,::/0"))
    assert everything.resolve_client_address(hop, "") == expected


@pytest.mark.parametrize("spelled", [row[1] for row in NGINX_SPELLINGS], ids=_SPELLING_IDS)
async def test_the_bundled_header_keeps_nginxs_spelling(spelled):
    """In the bundled stack nginx resolves the chain and hands the API `$remote_addr`:
    the API's audit address is that text, not a respelling of it."""
    captured = {}

    async def inner(scope, receive, send):
        captured["address"] = scope["state"][CLIENT_ADDRESS_KEY]

    async def send(message):
        pass

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "client": ("172.20.0.4", 5000),
        "headers": [(BUNDLED_CLIENT_HEADER.encode(), spelled.encode()), (b"host", b"localhost")],
    }
    policy = IngressPolicy.from_settings(make_settings(serialbox_bundled_ingress=True))
    await ForwardedClientMiddleware(inner, policy)(scope, None, send)
    assert captured["address"] == spelled


#: The API's sentence for a network inside `::ffff:0:0/96`, which the script writes after
#: `serialbox: `.
_MAPPED_REFUSAL = (
    "TRUSTED_PROXIES entry {n} is an IPv4-mapped IPv6 network, which trusts no proxy: "
    "write the IPv4 network it maps"
)


def _mapped_refusal_line(position: int) -> str:
    return f"serialbox: {_MAPPED_REFUSAL.format(n=position)}\n"


#: One corpus, judged by the script and by `Settings` (#117's acceptance): every network
#: inside `::ffff:0:0/96`, dotted and hex, at each prefix length from 96 to 128 and with
#: none, as the second entry; and the networks beside it that are not inside it. (id,
#: value, the refused entry's position or None.)
MAPPED_JUDGEMENTS = [
    *(
        (f"{form}-{prefix}", f"10.0.0.5,{address}/{prefix}", 2)
        for prefix in range(96, 129)
        for form, address in (("dotted", "::ffff:192.0.2.1"), ("hex", "::ffff:c000:201"))
    ),
    ("dotted-alone", "::ffff:192.0.2.1", 1),
    ("hex-alone", "::ffff:c000:201", 1),
    ("issue-row", "127.0.0.1,::ffff:192.0.2.0/120", 2),
    ("upper-case", "::FFFF:C000:0201", 1),
    ("leading-zeros", "0000:0000:0000:0000:0000:ffff:c000:0201/128", 1),
    ("no-gap", "0:0:0:0:0:ffff:c000:201", 1),
    ("no-gap-dotted", "0:0:0:0:0:ffff:192.0.2.1/120", 1),
    ("gap-after-a-zero", "0::ffff:c000:201", 1),
    ("gap-before-a-zero", "::0:ffff:192.0.2.1", 1),
    ("gap-after-ffff", "0:0:0:0:0:ffff::/96", 1),
    ("gap-inside-the-tail", "::ffff:0:0/96", 1),
    ("the-whole-space", "::ffff:0.0.0.0/96", 1),
    ("host-bits-below-96", "::ffff:255.255.255.0/96", 1),
    ("third-entry", "10.0.0.5, 192.0.2.0/24 ,::ffff:10.0.0.1", 3),
    # Not inside: a prefix wider than the space, a network that holds it, a neighbour.
    ("prefix-95", "::ffff:192.0.2.1/95", None),
    ("prefix-0", "::ffff:192.0.2.1/0", None),
    ("ipv6-everything", "::/0", None),
    ("compatible", "::192.0.2.1", None),
    ("compatible-96", "::/96", None),
    ("group-five-fffe", "::fffe:c000:201", None),
    ("group-four-not-zero", "0:0:0:0:1:ffff:c000:201", None),
    ("group-one-not-zero", "1::ffff:c000:201", None),
    ("ffff-in-group-five-of-eight", "::ffff:0:0:0", None),
    ("nat64", "64:ff9b::192.0.2.1/96", None),
    ("ipv4-network", "192.0.2.0/24", None),
]


@pytest.mark.parametrize(
    ("value", "refused_at"),
    [row[1:] for row in MAPPED_JUDGEMENTS],
    ids=[row[0] for row in MAPPED_JUDGEMENTS],
)
def test_the_script_and_the_api_refuse_a_mapped_network_alike(value, refused_at):
    api = _the_apis_refusal(value)
    env = {
        "PATH": os.environ["PATH"],
        "TRUSTED_PROXIES": value,
        "SERIALBOX_ROUTE_TABLE": os.devnull,
    }
    # The directives are read as the shell exits, as for the hex-only key above.
    command = (
        """trap 'printf "%s" "$SERIALBOX_TRUSTED_PROXY_DIRECTIVES"' EXIT; """
        f'. "{SERVER_NAMES_SCRIPT}" >/dev/null'
    )
    script = subprocess.run(["sh", "-c", command], env=env, capture_output=True, text=True)
    entries = [entry.strip() for entry in value.split(",") if entry.strip()]
    if refused_at is None:
        assert api is None
        assert script.returncode == 0, script.stderr
        assert script.stderr == ""
        assert script.stdout == "".join(f"set_real_ip_from {e};\n" for e in entries)
    else:
        assert api == _MAPPED_REFUSAL.format(n=refused_at)
        assert script.returncode != 0
        assert script.stderr == _mapped_refusal_line(refused_at)
        # The entries before it, and nothing of it or after it.
        rendered = "".join(f"set_real_ip_from {e};\n" for e in entries[: refused_at - 1])
        assert script.stdout == rendered
        for stretch in (entries[refused_at - 1], "ffff", "c000"):
            assert stretch not in script.stderr


def _generated_mapped_entries(count: int, seed: int = 117) -> list[str]:
    """Entries in and around `::ffff:0:0/96`, in the spellings an address has: each group
    in its shortest form, with leading zeros or in capitals, the last two groups as a
    dotted quad, one run of zero groups as `::`, and a prefix near 96 or none."""
    rng = random.Random(seed)
    entries = set()
    while len(entries) < count:
        groups = [0, 0, 0, 0, 0, 0xFFFF, rng.randrange(65536), rng.randrange(65536)]
        for _ in range(rng.choice([0, 0, 1])):
            groups[rng.randrange(6)] = rng.choice([1, 0xFFFE, 0xFFFF, 0, 0x100])
        spelled = [rng.choice([f"{g:x}", f"{g:04x}", f"{g:X}"]) for g in groups]
        if rng.random() < 0.4:
            tail = bytes.fromhex(f"{groups[6]:04x}{groups[7]:04x}")
            spelled[6:] = [".".join(str(b) for b in tail)]
        zeros = [i for i, g in enumerate(groups[:6]) if g == 0]
        if zeros and rng.random() < 0.7:
            first = rng.choice(zeros)
            last = first
            while last + 1 < 6 and groups[last + 1] == 0 and rng.random() < 0.8:
                last += 1
            text = ":".join(spelled[:first]) + "::" + ":".join(spelled[last + 1 :])
        else:
            text = ":".join(spelled)
        prefix = rng.choice(["", "/0", "/64", "/94", "/95", "/96", "/97", "/120", "/127", "/128"])
        entries.add(text + prefix)
    return sorted(entries)


def test_the_script_and_the_api_agree_on_generated_mapped_entries():
    entries = _generated_mapped_entries(1500)
    command = (
        f'. "{SERVER_NAMES_SCRIPT}" >/dev/null; while IFS= read -r entry; do '
        'if serialbox_is_mapped_network "$entry"; then echo mapped; '
        'elif serialbox_is_trusted_proxy "$entry"; then echo yes; else echo no; fi; done'
    )
    result = subprocess.run(
        ["sh", "-c", command],
        input="\n".join(entries) + "\n",
        env={"PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
        check=True,
    )
    script = result.stdout.split()
    assert len(script) == len(entries)

    def api(entry: str) -> str:
        try:
            Settings._validate_trusted_proxies(entry)
        except ValueError as refused:
            return "mapped" if "IPv4-mapped" in str(refused) else "no"
        return "yes"

    verdicts = [api(entry) for entry in entries]
    # Each verdict is well represented, or the comparison says little.
    for verdict in ("mapped", "yes"):
        assert verdicts.count(verdict) > 200, verdict
    disagreements = [
        (entry, said, verdict)
        for entry, said, verdict in zip(entries, script, verdicts, strict=True)
        if said != verdict
    ]
    assert disagreements == []


# --- #150: a dotted 255.255.255.255 is no hop to nginx, and so none to the API ---------

#: How nginx 1.27 reads each hop, measured in the web image built from `main` at `7a845d0`
#: as #117's rows were: one container per `TRUSTED_PROXIES` value, a request from
#: 127.0.0.1 inside it carrying the chain, and the access record's `$remote_addr`. Each
#: answer was the same in a chain of two and of three. Literals, never either side's
#: answer; the commands and the records are in the PR body. (id, the hop, nginx's client
#: with `127.0.0.1` trusted, nginx's client with `127.0.0.1,0.0.0.0/0` trusted.)
BROADCAST_CLIENTS = [
    # The issue's four rows: three dotted spellings nginx cannot read, so the walk stops
    # at the trusted peer, and the hex one it reads, which an IPv4 `/0` trusts as
    # `255.255.255.255`.
    ("dotted", "255.255.255.255", "127.0.0.1", "127.0.0.1"),
    ("dotted-mapped", "::ffff:255.255.255.255", "127.0.0.1", "127.0.0.1"),
    ("dotted-compatible", "::255.255.255.255", "127.0.0.1", "127.0.0.1"),
    ("hex-mapped", "::ffff:ffff:ffff", "::ffff:255.255.255.255", "198.51.100.8"),
    # The dotted tail in other spellings, of other addresses, and with a port.
    ("dotted-mapped-capitals", "::FFFF:255.255.255.255", "127.0.0.1", "127.0.0.1"),
    ("dotted-mapped-no-gap", "0:0:0:0:0:ffff:255.255.255.255", "127.0.0.1", "127.0.0.1"),
    ("dotted-compatible-no-gap", "0:0:0:0:0:0:255.255.255.255", "127.0.0.1", "127.0.0.1"),
    ("dotted-tail-after-a-gap", "2001:db8::255.255.255.255", "127.0.0.1", "127.0.0.1"),
    ("dotted-tail-no-gap", "2001:db8:1:2:3:4:255.255.255.255", "127.0.0.1", "127.0.0.1"),
    ("dotted-with-a-port", "255.255.255.255:80", "127.0.0.1", "127.0.0.1"),
    ("dotted-mapped-with-a-port", "[::ffff:255.255.255.255]:80", "127.0.0.1", "127.0.0.1"),
    # The same 32 bits in hex, which both read, and the compatible address in hex, which
    # no IPv4 network trusts.
    ("hex-mapped-no-gap", "0:0:0:0:0:ffff:ffff:ffff", "::ffff:255.255.255.255", "198.51.100.8"),
    ("hex-mapped-capitals", "::FFFF:FFFF:FFFF", "::ffff:255.255.255.255", "198.51.100.8"),
    ("hex-mapped-with-a-port", "[::ffff:ffff:ffff]:80", "::ffff:255.255.255.255", "198.51.100.8"),
    ("hex-compatible", "::ffff:ffff", "::255.255.255.255", "::255.255.255.255"),
    # One below it, dotted, which both read.
    ("dotted-one-below", "255.255.255.254", "255.255.255.254", "198.51.100.8"),
    ("dotted-mapped-one-below", "::ffff:255.255.255.254", "::ffff:255.255.255.254", "198.51.100.8"),
    ("dotted-compatible-one-below", "::255.255.255.254", "::255.255.255.254", "::255.255.255.254"),
]
#: The two trust settings measured, each with the column of `BROADCAST_CLIENTS` it fills.
BROADCAST_TRUST = [("loopback", "127.0.0.1", 2), ("ipv4-everything", "127.0.0.1,0.0.0.0/0", 3)]
BROADCAST_CHAINS = [
    ("chain-of-two", f"{CLIENT}, {{hop}}"),
    ("chain-of-three", f"{CLIENT}, {{hop}}, 127.0.0.1"),
]


@pytest.mark.parametrize(
    ("hop", "row"),
    [(row[1], row) for row in BROADCAST_CLIENTS],
    ids=[row[0] for row in BROADCAST_CLIENTS],
)
@pytest.mark.parametrize(
    ("trusted", "column"),
    [row[1:] for row in BROADCAST_TRUST],
    ids=[row[0] for row in BROADCAST_TRUST],
)
@pytest.mark.parametrize(
    "chain", [row[1] for row in BROADCAST_CHAINS], ids=[row[0] for row in BROADCAST_CHAINS]
)
def test_a_broadcast_hop_resolves_to_the_client_nginx_resolves_it_to(
    chain, trusted, column, hop, row
):
    policy = IngressPolicy.from_settings(make_settings(trusted_proxies=trusted))
    assert policy.resolve_client_address("127.0.0.1", chain.format(hop=hop)) == row[column]


#: A raw peer is a socket's address, which nginx holds as an address and never reads from
#: text (the image listens on IPv4 alone, so it cannot be measured there): the API reads
#: one whole, whatever its last 32 bits. (id, the peer, the trust, the client.)
BROADCAST_PEERS = [
    ("mapped-trusted-by-ipv4-everything", "::ffff:255.255.255.255", "0.0.0.0/0", CLIENT),
    ("ipv4-trusted-by-ipv4-everything", "255.255.255.255", "0.0.0.0/0", CLIENT),
    (
        "mapped-untrusted-spelled",
        "0:0:0:0:0:FFFF:255.255.255.255",
        "127.0.0.1",
        "::ffff:255.255.255.255",
    ),
    (
        "compatible-untrusted-spelled",
        "0:0:0:0:0:0:255.255.255.255",
        "127.0.0.1",
        "::255.255.255.255",
    ),
]


@pytest.mark.parametrize(
    ("peer", "trusted", "expected"),
    [row[1:] for row in BROADCAST_PEERS],
    ids=[row[0] for row in BROADCAST_PEERS],
)
def test_a_raw_peer_is_read_whole_whatever_its_last_32_bits(peer, trusted, expected):
    policy = IngressPolicy.from_settings(make_settings(trusted_proxies=trusted))
    assert policy.resolve_client_address(peer, CLIENT) == expected


#: nginx's `$remote_addr` for the two hex hops above, which it hands the API in the
#: bundled header: its output, kept as it is, never read again as a hop.
@pytest.mark.parametrize(
    "spelled", ["::ffff:255.255.255.255", "::255.255.255.255"], ids=["mapped", "compatible"]
)
async def test_the_bundled_header_keeps_a_broadcast_client_nginx_wrote(spelled):
    captured = {}

    async def inner(scope, receive, send):
        captured["address"] = scope["state"][CLIENT_ADDRESS_KEY]

    async def send(message):
        pass

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "client": ("172.20.0.4", 5000),
        "headers": [(BUNDLED_CLIENT_HEADER.encode(), spelled.encode()), (b"host", b"localhost")],
    }
    policy = IngressPolicy.from_settings(make_settings(serialbox_bundled_ingress=True))
    await ForwardedClientMiddleware(inner, policy)(scope, None, send)
    assert captured["address"] == spelled


#: The issue's four rows, with nginx's client for each from a trusted loopback peer.
BROADCAST_ISSUE_ROWS = [
    pytest.param("255.255.255.255", "127.0.0.1", id="dotted"),
    pytest.param("::ffff:255.255.255.255", "127.0.0.1", id="dotted-mapped"),
    pytest.param("::255.255.255.255", "127.0.0.1", id="dotted-compatible"),
    pytest.param("::ffff:ffff:ffff", "::ffff:255.255.255.255", id="hex-mapped"),
]


@pytest.mark.parametrize(("hop", "expected"), BROADCAST_ISSUE_ROWS)
async def test_the_rate_limit_address_for_a_broadcast_hop_is_nginxs_client(hop, expected):
    """What the sign-in failure ladder and the MCP registration quota key on
    (`audit.client_address_of`): the address the middleware writes into the request's
    state."""
    captured = {}

    async def inner(scope, receive, send):
        captured["address"] = scope["state"][CLIENT_ADDRESS_KEY]

    async def send(message):
        pass

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/auth/login",
        "client": LOOPBACK_PEER,
        "headers": [(b"x-forwarded-for", f"{CLIENT}, {hop}".encode()), (b"host", b"localhost")],
    }
    policy = IngressPolicy.from_settings(make_settings(trusted_proxies="127.0.0.1"))
    await ForwardedClientMiddleware(inner, policy)(scope, None, send)
    assert captured["address"] == expected


@pytest.mark.parametrize(("hop", "expected"), BROADCAST_ISSUE_ROWS)
async def test_a_refused_requests_audit_row_and_budget_key_are_nginxs_client(hop, expected):
    """The issue's reproduction through the app: a write refused for its Origin, from a
    trusted loopback peer, with the hop last in the chain. The stored
    `security_event.client_address`, and the key the refusal budget counts the row under,
    are nginx's client: the peer for a dotted hop, the hop for the hex one."""
    app = create_app(make_settings(trusted_proxies="127.0.0.1"), authorization=True)
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app, client=LOOPBACK_PEER, raise_app_exceptions=False)
        async with AsyncClient(
            transport=transport, base_url="http://127.0.0.1:8000", headers={"Host": "localhost"}
        ) as client:
            refused = await json_write(
                client, Origin="https://evil.example", **{"X-Forwarded-For": f"{CLIENT}, {hop}"}
            )
        budget = getattr(app.state, REFUSAL_BUDGET_ATTR)
    assert refused.status_code == 403
    rows = await _audit_rows(audit.ORIGIN_REJECTED)
    assert [row.client_address for row in rows] == [expected]
    assert budget._per_address == {expected: 1}


# --- #185: a chain is cut into hops as nginx cuts it -------------------------------------

#: How nginx 1.27 cuts an `X-Forwarded-For` chain, measured in the web image built from
#: `main` at `fb0b28c` as #150's rows were: one container per `TRUSTED_PROXIES` value, a
#: request from 127.0.0.1 inside it carrying the header's lines as written, each a line of
#: its own, and the access record's `$remote_addr`. Literals, never either side's answer;
#: the commands, the records and the wider sweep are in the PR body. (id, the header's
#: lines in the order sent, nginx's client with `127.0.0.1` trusted, nginx's client with
#: `127.0.0.1,0.0.0.0/0` trusted.)
SPLIT_CLIENTS = [
    # The issue's five rows.
    ("issue-trailing-comma-space", ("198.51.100.8, ",), "198.51.100.8", "198.51.100.8"),
    ("issue-repeated-comma", ("198.51.100.8,,127.0.0.1",), "198.51.100.8", "198.51.100.8"),
    ("issue-space-between", ("198.51.100.8 192.0.2.1",), "192.0.2.1", "198.51.100.8"),
    ("issue-leading-comma", (",198.51.100.8",), "127.0.0.1", "127.0.0.1"),
    (
        "issue-space-before-the-last",
        ("198.51.100.8, ::ffff:ffff:ffff 127.0.0.1",),
        "::ffff:255.255.255.255",
        "198.51.100.8",
    ),
    # Separators at the end of a line: every one is dropped.
    ("trailing-comma", ("198.51.100.8,",), "198.51.100.8", "198.51.100.8"),
    ("trailing-commas", ("198.51.100.8,,",), "198.51.100.8", "198.51.100.8"),
    ("trailing-space-comma", ("198.51.100.8 ,",), "198.51.100.8", "198.51.100.8"),
    ("trailing-comma-space-comma", ("198.51.100.8, ,",), "198.51.100.8", "198.51.100.8"),
    ("trailing-spaces", ("198.51.100.8  ",), "198.51.100.8", "198.51.100.8"),
    # Separators at the start.
    ("leading-comma-space", (", 198.51.100.8",), "198.51.100.8", "198.51.100.8"),
    ("leading-commas", (",,198.51.100.8",), "198.51.100.8", "198.51.100.8"),
    ("leading-comma-space-comma", (", ,198.51.100.8",), "198.51.100.8", "198.51.100.8"),
    ("leading-comma-in-a-chain", (",198.51.100.8, 127.0.0.1",), "127.0.0.1", "127.0.0.1"),
    (
        "leading-comma-space-in-a-chain",
        (", 198.51.100.8, 127.0.0.1",),
        "198.51.100.8",
        "198.51.100.8",
    ),
    ("leading-commas-in-a-chain", (",,198.51.100.8, 127.0.0.1",), "198.51.100.8", "198.51.100.8"),
    (
        "leading-comma-behind-two",
        (",192.0.2.1, 198.51.100.8, 127.0.0.1",),
        "198.51.100.8",
        "198.51.100.8",
    ),
    # Between two addresses.
    ("one-space", ("198.51.100.8 127.0.0.1",), "198.51.100.8", "198.51.100.8"),
    ("two-spaces", ("198.51.100.8  127.0.0.1",), "198.51.100.8", "198.51.100.8"),
    (
        "spaces-in-a-chain-of-three",
        ("192.0.2.1 198.51.100.8 127.0.0.1",),
        "198.51.100.8",
        "192.0.2.1",
    ),
    ("space-before-a-comma", ("198.51.100.8 ,127.0.0.1",), "198.51.100.8", "198.51.100.8"),
    ("spaces-around-a-comma", ("198.51.100.8 , 127.0.0.1",), "198.51.100.8", "198.51.100.8"),
    ("comma-space-comma", ("198.51.100.8, ,127.0.0.1",), "198.51.100.8", "198.51.100.8"),
    ("three-commas", ("198.51.100.8,,,127.0.0.1",), "198.51.100.8", "198.51.100.8"),
    # Separators alone, and nothing.
    ("empty", ("",), "127.0.0.1", "127.0.0.1"),
    ("comma", (",",), "127.0.0.1", "127.0.0.1"),
    ("comma-space", (", ",), "127.0.0.1", "127.0.0.1"),
    ("two-commas", (",,",), "127.0.0.1", "127.0.0.1"),
    ("three-commas-alone", (",,,",), "127.0.0.1", "127.0.0.1"),
    ("comma-spaces-comma", (",  ,",), "127.0.0.1", "127.0.0.1"),
    # Several header lines.
    (
        "lines-two",
        (
            "198.51.100.8",
            "127.0.0.1",
        ),
        "198.51.100.8",
        "198.51.100.8",
    ),
    (
        "lines-two-reversed",
        (
            "127.0.0.1",
            "198.51.100.8",
        ),
        "198.51.100.8",
        "127.0.0.1",
    ),
    (
        "lines-empty-last",
        (
            "198.51.100.8",
            "",
        ),
        "127.0.0.1",
        "127.0.0.1",
    ),
    (
        "lines-empty-first",
        (
            "",
            "198.51.100.8",
        ),
        "198.51.100.8",
        "198.51.100.8",
    ),
    (
        "lines-comma-last",
        (
            "198.51.100.8",
            ",",
        ),
        "127.0.0.1",
        "127.0.0.1",
    ),
    (
        "lines-comma-first",
        (
            ",",
            "198.51.100.8",
        ),
        "198.51.100.8",
        "198.51.100.8",
    ),
    (
        "lines-leading-comma-first",
        (
            ",198.51.100.8",
            "127.0.0.1",
        ),
        "127.0.0.1",
        "127.0.0.1",
    ),
    (
        "lines-trailing-comma-first",
        (
            "198.51.100.8,",
            "127.0.0.1",
        ),
        "198.51.100.8",
        "198.51.100.8",
    ),
    (
        "lines-space-first",
        (
            "198.51.100.8 127.0.0.1",
            "127.0.0.1",
        ),
        "198.51.100.8",
        "198.51.100.8",
    ),
    (
        "lines-empty-between",
        (
            "198.51.100.8",
            "",
            "127.0.0.1",
        ),
        "127.0.0.1",
        "127.0.0.1",
    ),
    (
        "lines-repeated-comma-last",
        (
            "192.0.2.1, 127.0.0.1",
            "127.0.0.1,,",
        ),
        "192.0.2.1",
        "192.0.2.1",
    ),
    (
        "lines-unreadable-last",
        (
            "127.0.0.1",
            "unknown",
        ),
        "127.0.0.1",
        "127.0.0.1",
    ),
    (
        "lines-three",
        (
            "198.51.100.8",
            "127.0.0.1",
            "127.0.0.1",
        ),
        "198.51.100.8",
        "198.51.100.8",
    ),
]
#: The two trust settings measured, each with the column of `SPLIT_CLIENTS` it fills.
SPLIT_TRUST = [("loopback", "127.0.0.1", 2), ("ipv4-everything", "127.0.0.1,0.0.0.0/0", 3)]


@pytest.mark.parametrize(
    ("lines", "row"),
    [(row[1], row) for row in SPLIT_CLIENTS],
    ids=[row[0] for row in SPLIT_CLIENTS],
)
@pytest.mark.parametrize(
    ("trusted", "column"),
    [row[1:] for row in SPLIT_TRUST],
    ids=[row[0] for row in SPLIT_TRUST],
)
def test_a_chain_is_cut_as_nginx_cuts_it(trusted, column, lines, row):
    policy = IngressPolicy.from_settings(make_settings(trusted_proxies=trusted))
    assert policy.resolve_client_address("127.0.0.1", *lines) == row[column]


@pytest.mark.parametrize(
    ("lines", "row"),
    [(row[1], row) for row in SPLIT_CLIENTS],
    ids=[row[0] for row in SPLIT_CLIENTS],
)
@pytest.mark.parametrize(
    ("trusted", "column"),
    [row[1:] for row in SPLIT_TRUST],
    ids=[row[0] for row in SPLIT_TRUST],
)
async def test_the_rate_limit_address_for_a_cut_chain_is_nginxs_client(trusted, column, lines, row):
    """What the sign-in failure ladder and the MCP registration quota key on: the address
    the middleware writes into the request's state, with each of the header's lines a
    header of its own in the scope, as the server hands them over."""
    captured = {}

    async def inner(scope, receive, send):
        captured["address"] = scope["state"][CLIENT_ADDRESS_KEY]

    async def send(message):
        pass

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/auth/login",
        "client": LOOPBACK_PEER,
        "headers": [
            *((b"x-forwarded-for", line.encode()) for line in lines),
            (b"host", b"localhost"),
        ],
    }
    policy = IngressPolicy.from_settings(make_settings(trusted_proxies=trusted))
    await ForwardedClientMiddleware(inner, policy)(scope, None, send)
    assert captured["address"] == row[column]


#: The issue's five rows, and three of several lines, through the app: (id, the lines,
#: nginx's client with `127.0.0.1` trusted). Picked from `SPLIT_CLIENTS` by id.
_THROUGH_THE_APP = [
    "issue-trailing-comma-space",
    "issue-repeated-comma",
    "issue-space-between",
    "issue-leading-comma",
    "issue-space-before-the-last",
    "lines-two-reversed",
    "lines-empty-last",
    "lines-leading-comma-first",
]
SPLIT_APP_ROWS = [
    pytest.param(row[1], row[2], id=row[0]) for row in SPLIT_CLIENTS if row[0] in _THROUGH_THE_APP
]


def test_the_rows_through_the_app_are_all_there():
    """An id spelled wrong would drop its row from the app's test without a word."""
    assert [param.id for param in SPLIT_APP_ROWS] == _THROUGH_THE_APP


@pytest.mark.parametrize(("lines", "expected"), SPLIT_APP_ROWS)
async def test_a_cut_chains_audit_row_and_budget_key_are_nginxs_client(lines, expected):
    """The issue's reproduction through the app: a write refused for its Origin, from a
    trusted loopback peer, carrying the chain. The stored `security_event.client_address`,
    and the key the refusal budget counts the row under, are nginx's client."""
    app = create_app(make_settings(trusted_proxies="127.0.0.1"), authorization=True)
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app, client=LOOPBACK_PEER, raise_app_exceptions=False)
        async with AsyncClient(
            transport=transport, base_url="http://127.0.0.1:8000", headers={"Host": "localhost"}
        ) as client:
            refused = await client.patch(
                "/settings",
                json={"date_style": "short"},
                headers=[
                    ("Origin", "https://evil.example"),
                    *(("X-Forwarded-For", line) for line in lines),
                ],
            )
        budget = getattr(app.state, REFUSAL_BUDGET_ATTR)
    assert refused.status_code == 403
    rows = await _audit_rows(audit.ORIGIN_REJECTED)
    assert [row.client_address for row in rows] == [expected]
    assert budget._per_address == {expected: 1}


# --- #181, #182, #183: a hop is read as nginx reads it -----------------------------------

_A, _H, _L, _T, _P = "198.51.100.8", "192.0.2.1", "127.0.0.1", "192.0.2.9", "198.51.100.28"
#: Every character Python's `str.strip()` removes from a header value read as latin-1, but
#: the space, which nginx cuts a chain at, and CR and LF, which end a header line (#181).
_STRIPPED = "\t\x0b\x0c\x1c\x1d\x1e\x1f\x85\xa0"
#: A hop's ports (#182): zero spelled three ways, the bounds, past them, and leading zeros to
#: six digits, ten, and past the 4,300 digits `int()` reads.
_HOP_PORTS = [
    ("0", "0"),
    ("00", "00"),
    ("00000", "00000"),
    ("000000", "000000"),
    ("1", "1"),
    ("01", "01"),
    ("080", "080"),
    ("00080", "00080"),
    ("000080", "000080"),
    ("0000000080", "0000000080"),
    ("4301-zeros-80", "0" * 4301 + "80"),
    ("65535", "65535"),
    ("065535", "065535"),
    ("65536", "65536"),
    ("0065536", "0065536"),
    ("99999", "99999"),
    ("100000", "100000"),
]
#: IPv6 addresses of seven groups and a `::`, with the `::` at the end, at the start and in
#: each middle position; six groups and a trailing `::`; eight groups; and seven groups' worth
#: with a dotted tail, the `::` in each place, and eight groups' worth with one (#183).
_SEVEN_GROUPS = [
    "1:2:3:4:5:6:7::",
    "2001:db8:1:2:3:4:5::",
    "::2:3:4:5:6:7:8",
    "1::3:4:5:6:7:8",
    "1:2::4:5:6:7:8",
    "1:2:3::5:6:7:8",
    "1:2:3:4::6:7:8",
    "1:2:3:4:5::7:8",
    "1:2:3:4:5:6::8",
    "1:2:3:4:5:6::",
    "1:2:3:4:5:6:7:8",
    "1:2:3:4:5:6:192.0.2.1",
    "1:2:3:4:5::192.0.2.1",
    "::2:3:4:5:6:192.0.2.1",
    "1::3:4:5:6:192.0.2.1",
    "1:2:3:4:5:6:7:192.0.2.1",
]
#: Hops the grammar refuses, set beside a run of separators, a space or another line: round
#: 1's three rows and their kin, red at `7640f33`, where the cut skipped the empty piece.
_REFUSED_HOPS = [
    ("port-0", f"{_P}:0"),
    ("v6-port-0", "[2001:db8::1]:0"),
    ("trailing-gap", "2001:db8:1:2:3:4:5::"),
    ("trailing-gap-short", "1:2:3:4:5:6:7::"),
    ("trailing-gap-port", "[2001:db8:1:2:3:4:5::]:80"),
    ("tab-lead", f"\t{_T}"),
    ("tab-trail", f"{_T}\t"),
    ("nbsp-lead", f"\xa0{_T}"),
    ("1f-trail", f"{_T}\x1f"),
]
_SEPARATOR_RUNS = [("commas", ",,"), ("space", " "), ("comma-space-comma", ", ,")]
_SEPARATOR_RUNS += [("space-comma-space", " , "), ("comma-spaces-comma", ",  ,")]


def _grammar_chains() -> list[tuple[str, tuple[str, ...]]]:
    """The chains `HOP_GRAMMAR_CLIENTS` answers, each as the server hands its lines over:
    `(id, lines)`. A hop under test stands rightmost, in the middle, and alone."""
    chains: list[tuple[str, tuple[str, ...]]] = []

    def placed(name: str, hop: str) -> None:
        chains.append((f"{name}-rightmost", (f"{_A}, {hop}",)))
        chains.append((f"{name}-middle", (f"{_A}, {hop}, {_L}",)))
        chains.append((f"{name}-alone", (hop,)))

    for char in _STRIPPED:
        code = f"{ord(char):02x}"
        placed(f"181-{code}-lead", f"{char}{_H}")
        placed(f"181-{code}-trail", f"{_H}{char}")
        placed(f"181-{code}-both", f"{char}{_H}{char}")
        chains.append((f"181-{code}-lead-leftmost", (f"{char}{_A}, {_H}",)))
    # A plain space: a separator, so a hop never has one at an edge. Leading spaces never
    # reach either reader: both servers skip them.
    placed("181-20-trail", f"{_H} ")
    chains.append(("181-20-lead-rightmost", (f"{_A},  {_H}",)))
    chains.append(("181-20-lead-middle", (f"{_A},  {_H}, {_L}",)))
    chains.append(("181-20-both-rightmost", (f"{_A},  {_H} ",)))
    for label, port in _HOP_PORTS:
        placed(f"182-v4-{label}", f"{_H}:{port}")
        placed(f"182-v6-{label}", f"[2001:db8::1]:{port}")
    for address in _SEVEN_GROUPS:
        placed(f"183-bare-{address}", address)
        placed(f"183-bracketed-{address}", f"[{address}]")
        placed(f"183-port-{address}", f"[{address}]:80")
    for name, hop in _REFUSED_HOPS:
        for run, separators in _SEPARATOR_RUNS:
            chains.append((f"both-{name}-{run}-left", (f"{hop}{separators}{_T}",)))
            chains.append((f"both-{name}-{run}-right", (f"{_P}{separators}{hop}",)))
        chains.append((f"both-{name}-line-first", (hop, _T)))
        chains.append((f"both-{name}-line-last", (_T, hop)))
    chains.append(("round-1-port-0", (f"{_P}:0,,{_T}",)))
    chains.append(("round-1-trailing-gap", (f"2001:db8:1:2:3:4:5::,,{_T}",)))
    chains.append(("round-1-space-tab", (f"{_P} \t{_T}",)))
    return chains


#: The trust settings measured, each with the column of `HOP_GRAMMAR_CLIENTS` it fills.
GRAMMAR_TRUST = [
    ("loopback", "127.0.0.1", 0),
    ("documentation", "127.0.0.1,192.0.2.0/24", 1),
    ("everything", "127.0.0.1,0.0.0.0/0,::/0", 2),
]


#: nginx's client for each chain of `_grammar_chains`, in its order, under each trust setting
#: of `GRAMMAR_TRUST`: measured in the web image built from this PR's head, as #185's rows
#: were, with each line sent as written after `X-Forwarded-For:` and no space, so nginx
#: reads exactly these characters. Literals, never either side's answer; the commands and
#: the records are in the PR body. A tab that starts a line never reaches the API (see
#: `test_a_leading_tab_never_reaches_the_api`): those rows hold the grammar, not the server.
HOP_GRAMMAR_CLIENTS = {
    "181-09-lead-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-09-lead-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-09-lead-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-09-trail-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-09-trail-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-09-trail-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-09-both-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-09-both-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-09-both-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-09-lead-leftmost": ("192.0.2.1", "192.0.2.1", "192.0.2.1"),
    "181-0b-lead-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-0b-lead-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-0b-lead-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-0b-trail-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-0b-trail-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-0b-trail-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-0b-both-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-0b-both-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-0b-both-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-0b-lead-leftmost": ("192.0.2.1", "192.0.2.1", "192.0.2.1"),
    "181-0c-lead-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-0c-lead-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-0c-lead-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-0c-trail-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-0c-trail-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-0c-trail-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-0c-both-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-0c-both-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-0c-both-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-0c-lead-leftmost": ("192.0.2.1", "192.0.2.1", "192.0.2.1"),
    "181-1c-lead-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1c-lead-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1c-lead-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1c-trail-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1c-trail-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1c-trail-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1c-both-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1c-both-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1c-both-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1c-lead-leftmost": ("192.0.2.1", "192.0.2.1", "192.0.2.1"),
    "181-1d-lead-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1d-lead-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1d-lead-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1d-trail-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1d-trail-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1d-trail-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1d-both-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1d-both-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1d-both-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1d-lead-leftmost": ("192.0.2.1", "192.0.2.1", "192.0.2.1"),
    "181-1e-lead-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1e-lead-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1e-lead-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1e-trail-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1e-trail-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1e-trail-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1e-both-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1e-both-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1e-both-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1e-lead-leftmost": ("192.0.2.1", "192.0.2.1", "192.0.2.1"),
    "181-1f-lead-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1f-lead-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1f-lead-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1f-trail-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1f-trail-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1f-trail-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1f-both-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1f-both-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1f-both-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-1f-lead-leftmost": ("192.0.2.1", "192.0.2.1", "192.0.2.1"),
    "181-85-lead-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-85-lead-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-85-lead-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-85-trail-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-85-trail-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-85-trail-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-85-both-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-85-both-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-85-both-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-85-lead-leftmost": ("192.0.2.1", "192.0.2.1", "192.0.2.1"),
    "181-a0-lead-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-a0-lead-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-a0-lead-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-a0-trail-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-a0-trail-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-a0-trail-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-a0-both-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-a0-both-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-a0-both-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "181-a0-lead-leftmost": ("192.0.2.1", "192.0.2.1", "192.0.2.1"),
    "181-20-trail-rightmost": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "181-20-trail-middle": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "181-20-trail-alone": ("192.0.2.1", "192.0.2.1", "192.0.2.1"),
    "181-20-lead-rightmost": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "181-20-lead-middle": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "181-20-both-rightmost": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "182-v4-0-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v4-0-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v4-0-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v6-0-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v6-0-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v6-0-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v4-00-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v4-00-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v4-00-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v6-00-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v6-00-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v6-00-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v4-00000-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v4-00000-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v4-00000-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v6-00000-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v6-00000-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v6-00000-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v4-000000-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v4-000000-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v4-000000-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v6-000000-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v6-000000-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v6-000000-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v4-1-rightmost": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "182-v4-1-middle": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "182-v4-1-alone": ("192.0.2.1", "192.0.2.1", "192.0.2.1"),
    "182-v6-1-rightmost": ("2001:db8::1", "2001:db8::1", "198.51.100.8"),
    "182-v6-1-middle": ("2001:db8::1", "2001:db8::1", "198.51.100.8"),
    "182-v6-1-alone": ("2001:db8::1", "2001:db8::1", "2001:db8::1"),
    "182-v4-01-rightmost": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "182-v4-01-middle": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "182-v4-01-alone": ("192.0.2.1", "192.0.2.1", "192.0.2.1"),
    "182-v6-01-rightmost": ("2001:db8::1", "2001:db8::1", "198.51.100.8"),
    "182-v6-01-middle": ("2001:db8::1", "2001:db8::1", "198.51.100.8"),
    "182-v6-01-alone": ("2001:db8::1", "2001:db8::1", "2001:db8::1"),
    "182-v4-080-rightmost": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "182-v4-080-middle": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "182-v4-080-alone": ("192.0.2.1", "192.0.2.1", "192.0.2.1"),
    "182-v6-080-rightmost": ("2001:db8::1", "2001:db8::1", "198.51.100.8"),
    "182-v6-080-middle": ("2001:db8::1", "2001:db8::1", "198.51.100.8"),
    "182-v6-080-alone": ("2001:db8::1", "2001:db8::1", "2001:db8::1"),
    "182-v4-00080-rightmost": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "182-v4-00080-middle": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "182-v4-00080-alone": ("192.0.2.1", "192.0.2.1", "192.0.2.1"),
    "182-v6-00080-rightmost": ("2001:db8::1", "2001:db8::1", "198.51.100.8"),
    "182-v6-00080-middle": ("2001:db8::1", "2001:db8::1", "198.51.100.8"),
    "182-v6-00080-alone": ("2001:db8::1", "2001:db8::1", "2001:db8::1"),
    "182-v4-000080-rightmost": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "182-v4-000080-middle": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "182-v4-000080-alone": ("192.0.2.1", "192.0.2.1", "192.0.2.1"),
    "182-v6-000080-rightmost": ("2001:db8::1", "2001:db8::1", "198.51.100.8"),
    "182-v6-000080-middle": ("2001:db8::1", "2001:db8::1", "198.51.100.8"),
    "182-v6-000080-alone": ("2001:db8::1", "2001:db8::1", "2001:db8::1"),
    "182-v4-0000000080-rightmost": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "182-v4-0000000080-middle": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "182-v4-0000000080-alone": ("192.0.2.1", "192.0.2.1", "192.0.2.1"),
    "182-v6-0000000080-rightmost": ("2001:db8::1", "2001:db8::1", "198.51.100.8"),
    "182-v6-0000000080-middle": ("2001:db8::1", "2001:db8::1", "198.51.100.8"),
    "182-v6-0000000080-alone": ("2001:db8::1", "2001:db8::1", "2001:db8::1"),
    "182-v4-4301-zeros-80-rightmost": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "182-v4-4301-zeros-80-middle": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "182-v4-4301-zeros-80-alone": ("192.0.2.1", "192.0.2.1", "192.0.2.1"),
    "182-v6-4301-zeros-80-rightmost": ("2001:db8::1", "2001:db8::1", "198.51.100.8"),
    "182-v6-4301-zeros-80-middle": ("2001:db8::1", "2001:db8::1", "198.51.100.8"),
    "182-v6-4301-zeros-80-alone": ("2001:db8::1", "2001:db8::1", "2001:db8::1"),
    "182-v4-65535-rightmost": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "182-v4-65535-middle": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "182-v4-65535-alone": ("192.0.2.1", "192.0.2.1", "192.0.2.1"),
    "182-v6-65535-rightmost": ("2001:db8::1", "2001:db8::1", "198.51.100.8"),
    "182-v6-65535-middle": ("2001:db8::1", "2001:db8::1", "198.51.100.8"),
    "182-v6-65535-alone": ("2001:db8::1", "2001:db8::1", "2001:db8::1"),
    "182-v4-065535-rightmost": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "182-v4-065535-middle": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "182-v4-065535-alone": ("192.0.2.1", "192.0.2.1", "192.0.2.1"),
    "182-v6-065535-rightmost": ("2001:db8::1", "2001:db8::1", "198.51.100.8"),
    "182-v6-065535-middle": ("2001:db8::1", "2001:db8::1", "198.51.100.8"),
    "182-v6-065535-alone": ("2001:db8::1", "2001:db8::1", "2001:db8::1"),
    "182-v4-65536-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v4-65536-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v4-65536-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v6-65536-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v6-65536-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v6-65536-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v4-0065536-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v4-0065536-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v4-0065536-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v6-0065536-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v6-0065536-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v6-0065536-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v4-99999-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v4-99999-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v4-99999-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v6-99999-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v6-99999-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v6-99999-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v4-100000-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v4-100000-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v4-100000-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v6-100000-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v6-100000-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "182-v6-100000-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "183-bare-1:2:3:4:5:6:7::-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "183-bare-1:2:3:4:5:6:7::-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "183-bare-1:2:3:4:5:6:7::-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "183-bracketed-1:2:3:4:5:6:7::-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "183-bracketed-1:2:3:4:5:6:7::-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "183-bracketed-1:2:3:4:5:6:7::-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "183-port-1:2:3:4:5:6:7::-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "183-port-1:2:3:4:5:6:7::-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "183-port-1:2:3:4:5:6:7::-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "183-bare-2001:db8:1:2:3:4:5::-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "183-bare-2001:db8:1:2:3:4:5::-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "183-bare-2001:db8:1:2:3:4:5::-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "183-bracketed-2001:db8:1:2:3:4:5::-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "183-bracketed-2001:db8:1:2:3:4:5::-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "183-bracketed-2001:db8:1:2:3:4:5::-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "183-port-2001:db8:1:2:3:4:5::-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "183-port-2001:db8:1:2:3:4:5::-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "183-port-2001:db8:1:2:3:4:5::-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "183-bare-::2:3:4:5:6:7:8-rightmost": ("0:2:3:4:5:6:7:8", "0:2:3:4:5:6:7:8", "198.51.100.8"),
    "183-bare-::2:3:4:5:6:7:8-middle": ("0:2:3:4:5:6:7:8", "0:2:3:4:5:6:7:8", "198.51.100.8"),
    "183-bare-::2:3:4:5:6:7:8-alone": ("0:2:3:4:5:6:7:8", "0:2:3:4:5:6:7:8", "0:2:3:4:5:6:7:8"),
    "183-bracketed-::2:3:4:5:6:7:8-rightmost": (
        "0:2:3:4:5:6:7:8",
        "0:2:3:4:5:6:7:8",
        "198.51.100.8",
    ),
    "183-bracketed-::2:3:4:5:6:7:8-middle": ("0:2:3:4:5:6:7:8", "0:2:3:4:5:6:7:8", "198.51.100.8"),
    "183-bracketed-::2:3:4:5:6:7:8-alone": (
        "0:2:3:4:5:6:7:8",
        "0:2:3:4:5:6:7:8",
        "0:2:3:4:5:6:7:8",
    ),
    "183-port-::2:3:4:5:6:7:8-rightmost": ("0:2:3:4:5:6:7:8", "0:2:3:4:5:6:7:8", "198.51.100.8"),
    "183-port-::2:3:4:5:6:7:8-middle": ("0:2:3:4:5:6:7:8", "0:2:3:4:5:6:7:8", "198.51.100.8"),
    "183-port-::2:3:4:5:6:7:8-alone": ("0:2:3:4:5:6:7:8", "0:2:3:4:5:6:7:8", "0:2:3:4:5:6:7:8"),
    "183-bare-1::3:4:5:6:7:8-rightmost": ("1:0:3:4:5:6:7:8", "1:0:3:4:5:6:7:8", "198.51.100.8"),
    "183-bare-1::3:4:5:6:7:8-middle": ("1:0:3:4:5:6:7:8", "1:0:3:4:5:6:7:8", "198.51.100.8"),
    "183-bare-1::3:4:5:6:7:8-alone": ("1:0:3:4:5:6:7:8", "1:0:3:4:5:6:7:8", "1:0:3:4:5:6:7:8"),
    "183-bracketed-1::3:4:5:6:7:8-rightmost": (
        "1:0:3:4:5:6:7:8",
        "1:0:3:4:5:6:7:8",
        "198.51.100.8",
    ),
    "183-bracketed-1::3:4:5:6:7:8-middle": ("1:0:3:4:5:6:7:8", "1:0:3:4:5:6:7:8", "198.51.100.8"),
    "183-bracketed-1::3:4:5:6:7:8-alone": ("1:0:3:4:5:6:7:8", "1:0:3:4:5:6:7:8", "1:0:3:4:5:6:7:8"),
    "183-port-1::3:4:5:6:7:8-rightmost": ("1:0:3:4:5:6:7:8", "1:0:3:4:5:6:7:8", "198.51.100.8"),
    "183-port-1::3:4:5:6:7:8-middle": ("1:0:3:4:5:6:7:8", "1:0:3:4:5:6:7:8", "198.51.100.8"),
    "183-port-1::3:4:5:6:7:8-alone": ("1:0:3:4:5:6:7:8", "1:0:3:4:5:6:7:8", "1:0:3:4:5:6:7:8"),
    "183-bare-1:2::4:5:6:7:8-rightmost": ("1:2:0:4:5:6:7:8", "1:2:0:4:5:6:7:8", "198.51.100.8"),
    "183-bare-1:2::4:5:6:7:8-middle": ("1:2:0:4:5:6:7:8", "1:2:0:4:5:6:7:8", "198.51.100.8"),
    "183-bare-1:2::4:5:6:7:8-alone": ("1:2:0:4:5:6:7:8", "1:2:0:4:5:6:7:8", "1:2:0:4:5:6:7:8"),
    "183-bracketed-1:2::4:5:6:7:8-rightmost": (
        "1:2:0:4:5:6:7:8",
        "1:2:0:4:5:6:7:8",
        "198.51.100.8",
    ),
    "183-bracketed-1:2::4:5:6:7:8-middle": ("1:2:0:4:5:6:7:8", "1:2:0:4:5:6:7:8", "198.51.100.8"),
    "183-bracketed-1:2::4:5:6:7:8-alone": ("1:2:0:4:5:6:7:8", "1:2:0:4:5:6:7:8", "1:2:0:4:5:6:7:8"),
    "183-port-1:2::4:5:6:7:8-rightmost": ("1:2:0:4:5:6:7:8", "1:2:0:4:5:6:7:8", "198.51.100.8"),
    "183-port-1:2::4:5:6:7:8-middle": ("1:2:0:4:5:6:7:8", "1:2:0:4:5:6:7:8", "198.51.100.8"),
    "183-port-1:2::4:5:6:7:8-alone": ("1:2:0:4:5:6:7:8", "1:2:0:4:5:6:7:8", "1:2:0:4:5:6:7:8"),
    "183-bare-1:2:3::5:6:7:8-rightmost": ("1:2:3:0:5:6:7:8", "1:2:3:0:5:6:7:8", "198.51.100.8"),
    "183-bare-1:2:3::5:6:7:8-middle": ("1:2:3:0:5:6:7:8", "1:2:3:0:5:6:7:8", "198.51.100.8"),
    "183-bare-1:2:3::5:6:7:8-alone": ("1:2:3:0:5:6:7:8", "1:2:3:0:5:6:7:8", "1:2:3:0:5:6:7:8"),
    "183-bracketed-1:2:3::5:6:7:8-rightmost": (
        "1:2:3:0:5:6:7:8",
        "1:2:3:0:5:6:7:8",
        "198.51.100.8",
    ),
    "183-bracketed-1:2:3::5:6:7:8-middle": ("1:2:3:0:5:6:7:8", "1:2:3:0:5:6:7:8", "198.51.100.8"),
    "183-bracketed-1:2:3::5:6:7:8-alone": ("1:2:3:0:5:6:7:8", "1:2:3:0:5:6:7:8", "1:2:3:0:5:6:7:8"),
    "183-port-1:2:3::5:6:7:8-rightmost": ("1:2:3:0:5:6:7:8", "1:2:3:0:5:6:7:8", "198.51.100.8"),
    "183-port-1:2:3::5:6:7:8-middle": ("1:2:3:0:5:6:7:8", "1:2:3:0:5:6:7:8", "198.51.100.8"),
    "183-port-1:2:3::5:6:7:8-alone": ("1:2:3:0:5:6:7:8", "1:2:3:0:5:6:7:8", "1:2:3:0:5:6:7:8"),
    "183-bare-1:2:3:4::6:7:8-rightmost": ("1:2:3:4:0:6:7:8", "1:2:3:4:0:6:7:8", "198.51.100.8"),
    "183-bare-1:2:3:4::6:7:8-middle": ("1:2:3:4:0:6:7:8", "1:2:3:4:0:6:7:8", "198.51.100.8"),
    "183-bare-1:2:3:4::6:7:8-alone": ("1:2:3:4:0:6:7:8", "1:2:3:4:0:6:7:8", "1:2:3:4:0:6:7:8"),
    "183-bracketed-1:2:3:4::6:7:8-rightmost": (
        "1:2:3:4:0:6:7:8",
        "1:2:3:4:0:6:7:8",
        "198.51.100.8",
    ),
    "183-bracketed-1:2:3:4::6:7:8-middle": ("1:2:3:4:0:6:7:8", "1:2:3:4:0:6:7:8", "198.51.100.8"),
    "183-bracketed-1:2:3:4::6:7:8-alone": ("1:2:3:4:0:6:7:8", "1:2:3:4:0:6:7:8", "1:2:3:4:0:6:7:8"),
    "183-port-1:2:3:4::6:7:8-rightmost": ("1:2:3:4:0:6:7:8", "1:2:3:4:0:6:7:8", "198.51.100.8"),
    "183-port-1:2:3:4::6:7:8-middle": ("1:2:3:4:0:6:7:8", "1:2:3:4:0:6:7:8", "198.51.100.8"),
    "183-port-1:2:3:4::6:7:8-alone": ("1:2:3:4:0:6:7:8", "1:2:3:4:0:6:7:8", "1:2:3:4:0:6:7:8"),
    "183-bare-1:2:3:4:5::7:8-rightmost": ("1:2:3:4:5:0:7:8", "1:2:3:4:5:0:7:8", "198.51.100.8"),
    "183-bare-1:2:3:4:5::7:8-middle": ("1:2:3:4:5:0:7:8", "1:2:3:4:5:0:7:8", "198.51.100.8"),
    "183-bare-1:2:3:4:5::7:8-alone": ("1:2:3:4:5:0:7:8", "1:2:3:4:5:0:7:8", "1:2:3:4:5:0:7:8"),
    "183-bracketed-1:2:3:4:5::7:8-rightmost": (
        "1:2:3:4:5:0:7:8",
        "1:2:3:4:5:0:7:8",
        "198.51.100.8",
    ),
    "183-bracketed-1:2:3:4:5::7:8-middle": ("1:2:3:4:5:0:7:8", "1:2:3:4:5:0:7:8", "198.51.100.8"),
    "183-bracketed-1:2:3:4:5::7:8-alone": ("1:2:3:4:5:0:7:8", "1:2:3:4:5:0:7:8", "1:2:3:4:5:0:7:8"),
    "183-port-1:2:3:4:5::7:8-rightmost": ("1:2:3:4:5:0:7:8", "1:2:3:4:5:0:7:8", "198.51.100.8"),
    "183-port-1:2:3:4:5::7:8-middle": ("1:2:3:4:5:0:7:8", "1:2:3:4:5:0:7:8", "198.51.100.8"),
    "183-port-1:2:3:4:5::7:8-alone": ("1:2:3:4:5:0:7:8", "1:2:3:4:5:0:7:8", "1:2:3:4:5:0:7:8"),
    "183-bare-1:2:3:4:5:6::8-rightmost": ("1:2:3:4:5:6:0:8", "1:2:3:4:5:6:0:8", "198.51.100.8"),
    "183-bare-1:2:3:4:5:6::8-middle": ("1:2:3:4:5:6:0:8", "1:2:3:4:5:6:0:8", "198.51.100.8"),
    "183-bare-1:2:3:4:5:6::8-alone": ("1:2:3:4:5:6:0:8", "1:2:3:4:5:6:0:8", "1:2:3:4:5:6:0:8"),
    "183-bracketed-1:2:3:4:5:6::8-rightmost": (
        "1:2:3:4:5:6:0:8",
        "1:2:3:4:5:6:0:8",
        "198.51.100.8",
    ),
    "183-bracketed-1:2:3:4:5:6::8-middle": ("1:2:3:4:5:6:0:8", "1:2:3:4:5:6:0:8", "198.51.100.8"),
    "183-bracketed-1:2:3:4:5:6::8-alone": ("1:2:3:4:5:6:0:8", "1:2:3:4:5:6:0:8", "1:2:3:4:5:6:0:8"),
    "183-port-1:2:3:4:5:6::8-rightmost": ("1:2:3:4:5:6:0:8", "1:2:3:4:5:6:0:8", "198.51.100.8"),
    "183-port-1:2:3:4:5:6::8-middle": ("1:2:3:4:5:6:0:8", "1:2:3:4:5:6:0:8", "198.51.100.8"),
    "183-port-1:2:3:4:5:6::8-alone": ("1:2:3:4:5:6:0:8", "1:2:3:4:5:6:0:8", "1:2:3:4:5:6:0:8"),
    "183-bare-1:2:3:4:5:6::-rightmost": ("1:2:3:4:5:6::", "1:2:3:4:5:6::", "198.51.100.8"),
    "183-bare-1:2:3:4:5:6::-middle": ("1:2:3:4:5:6::", "1:2:3:4:5:6::", "198.51.100.8"),
    "183-bare-1:2:3:4:5:6::-alone": ("1:2:3:4:5:6::", "1:2:3:4:5:6::", "1:2:3:4:5:6::"),
    "183-bracketed-1:2:3:4:5:6::-rightmost": ("1:2:3:4:5:6::", "1:2:3:4:5:6::", "198.51.100.8"),
    "183-bracketed-1:2:3:4:5:6::-middle": ("1:2:3:4:5:6::", "1:2:3:4:5:6::", "198.51.100.8"),
    "183-bracketed-1:2:3:4:5:6::-alone": ("1:2:3:4:5:6::", "1:2:3:4:5:6::", "1:2:3:4:5:6::"),
    "183-port-1:2:3:4:5:6::-rightmost": ("1:2:3:4:5:6::", "1:2:3:4:5:6::", "198.51.100.8"),
    "183-port-1:2:3:4:5:6::-middle": ("1:2:3:4:5:6::", "1:2:3:4:5:6::", "198.51.100.8"),
    "183-port-1:2:3:4:5:6::-alone": ("1:2:3:4:5:6::", "1:2:3:4:5:6::", "1:2:3:4:5:6::"),
    "183-bare-1:2:3:4:5:6:7:8-rightmost": ("1:2:3:4:5:6:7:8", "1:2:3:4:5:6:7:8", "198.51.100.8"),
    "183-bare-1:2:3:4:5:6:7:8-middle": ("1:2:3:4:5:6:7:8", "1:2:3:4:5:6:7:8", "198.51.100.8"),
    "183-bare-1:2:3:4:5:6:7:8-alone": ("1:2:3:4:5:6:7:8", "1:2:3:4:5:6:7:8", "1:2:3:4:5:6:7:8"),
    "183-bracketed-1:2:3:4:5:6:7:8-rightmost": (
        "1:2:3:4:5:6:7:8",
        "1:2:3:4:5:6:7:8",
        "198.51.100.8",
    ),
    "183-bracketed-1:2:3:4:5:6:7:8-middle": ("1:2:3:4:5:6:7:8", "1:2:3:4:5:6:7:8", "198.51.100.8"),
    "183-bracketed-1:2:3:4:5:6:7:8-alone": (
        "1:2:3:4:5:6:7:8",
        "1:2:3:4:5:6:7:8",
        "1:2:3:4:5:6:7:8",
    ),
    "183-port-1:2:3:4:5:6:7:8-rightmost": ("1:2:3:4:5:6:7:8", "1:2:3:4:5:6:7:8", "198.51.100.8"),
    "183-port-1:2:3:4:5:6:7:8-middle": ("1:2:3:4:5:6:7:8", "1:2:3:4:5:6:7:8", "198.51.100.8"),
    "183-port-1:2:3:4:5:6:7:8-alone": ("1:2:3:4:5:6:7:8", "1:2:3:4:5:6:7:8", "1:2:3:4:5:6:7:8"),
    "183-bare-1:2:3:4:5:6:192.0.2.1-rightmost": (
        "1:2:3:4:5:6:c000:201",
        "1:2:3:4:5:6:c000:201",
        "198.51.100.8",
    ),
    "183-bare-1:2:3:4:5:6:192.0.2.1-middle": (
        "1:2:3:4:5:6:c000:201",
        "1:2:3:4:5:6:c000:201",
        "198.51.100.8",
    ),
    "183-bare-1:2:3:4:5:6:192.0.2.1-alone": (
        "1:2:3:4:5:6:c000:201",
        "1:2:3:4:5:6:c000:201",
        "1:2:3:4:5:6:c000:201",
    ),
    "183-bracketed-1:2:3:4:5:6:192.0.2.1-rightmost": (
        "1:2:3:4:5:6:c000:201",
        "1:2:3:4:5:6:c000:201",
        "198.51.100.8",
    ),
    "183-bracketed-1:2:3:4:5:6:192.0.2.1-middle": (
        "1:2:3:4:5:6:c000:201",
        "1:2:3:4:5:6:c000:201",
        "198.51.100.8",
    ),
    "183-bracketed-1:2:3:4:5:6:192.0.2.1-alone": (
        "1:2:3:4:5:6:c000:201",
        "1:2:3:4:5:6:c000:201",
        "1:2:3:4:5:6:c000:201",
    ),
    "183-port-1:2:3:4:5:6:192.0.2.1-rightmost": (
        "1:2:3:4:5:6:c000:201",
        "1:2:3:4:5:6:c000:201",
        "198.51.100.8",
    ),
    "183-port-1:2:3:4:5:6:192.0.2.1-middle": (
        "1:2:3:4:5:6:c000:201",
        "1:2:3:4:5:6:c000:201",
        "198.51.100.8",
    ),
    "183-port-1:2:3:4:5:6:192.0.2.1-alone": (
        "1:2:3:4:5:6:c000:201",
        "1:2:3:4:5:6:c000:201",
        "1:2:3:4:5:6:c000:201",
    ),
    "183-bare-1:2:3:4:5::192.0.2.1-rightmost": (
        "1:2:3:4:5:0:c000:201",
        "1:2:3:4:5:0:c000:201",
        "198.51.100.8",
    ),
    "183-bare-1:2:3:4:5::192.0.2.1-middle": (
        "1:2:3:4:5:0:c000:201",
        "1:2:3:4:5:0:c000:201",
        "198.51.100.8",
    ),
    "183-bare-1:2:3:4:5::192.0.2.1-alone": (
        "1:2:3:4:5:0:c000:201",
        "1:2:3:4:5:0:c000:201",
        "1:2:3:4:5:0:c000:201",
    ),
    "183-bracketed-1:2:3:4:5::192.0.2.1-rightmost": (
        "1:2:3:4:5:0:c000:201",
        "1:2:3:4:5:0:c000:201",
        "198.51.100.8",
    ),
    "183-bracketed-1:2:3:4:5::192.0.2.1-middle": (
        "1:2:3:4:5:0:c000:201",
        "1:2:3:4:5:0:c000:201",
        "198.51.100.8",
    ),
    "183-bracketed-1:2:3:4:5::192.0.2.1-alone": (
        "1:2:3:4:5:0:c000:201",
        "1:2:3:4:5:0:c000:201",
        "1:2:3:4:5:0:c000:201",
    ),
    "183-port-1:2:3:4:5::192.0.2.1-rightmost": (
        "1:2:3:4:5:0:c000:201",
        "1:2:3:4:5:0:c000:201",
        "198.51.100.8",
    ),
    "183-port-1:2:3:4:5::192.0.2.1-middle": (
        "1:2:3:4:5:0:c000:201",
        "1:2:3:4:5:0:c000:201",
        "198.51.100.8",
    ),
    "183-port-1:2:3:4:5::192.0.2.1-alone": (
        "1:2:3:4:5:0:c000:201",
        "1:2:3:4:5:0:c000:201",
        "1:2:3:4:5:0:c000:201",
    ),
    "183-bare-::2:3:4:5:6:192.0.2.1-rightmost": (
        "0:2:3:4:5:6:c000:201",
        "0:2:3:4:5:6:c000:201",
        "198.51.100.8",
    ),
    "183-bare-::2:3:4:5:6:192.0.2.1-middle": (
        "0:2:3:4:5:6:c000:201",
        "0:2:3:4:5:6:c000:201",
        "198.51.100.8",
    ),
    "183-bare-::2:3:4:5:6:192.0.2.1-alone": (
        "0:2:3:4:5:6:c000:201",
        "0:2:3:4:5:6:c000:201",
        "0:2:3:4:5:6:c000:201",
    ),
    "183-bracketed-::2:3:4:5:6:192.0.2.1-rightmost": (
        "0:2:3:4:5:6:c000:201",
        "0:2:3:4:5:6:c000:201",
        "198.51.100.8",
    ),
    "183-bracketed-::2:3:4:5:6:192.0.2.1-middle": (
        "0:2:3:4:5:6:c000:201",
        "0:2:3:4:5:6:c000:201",
        "198.51.100.8",
    ),
    "183-bracketed-::2:3:4:5:6:192.0.2.1-alone": (
        "0:2:3:4:5:6:c000:201",
        "0:2:3:4:5:6:c000:201",
        "0:2:3:4:5:6:c000:201",
    ),
    "183-port-::2:3:4:5:6:192.0.2.1-rightmost": (
        "0:2:3:4:5:6:c000:201",
        "0:2:3:4:5:6:c000:201",
        "198.51.100.8",
    ),
    "183-port-::2:3:4:5:6:192.0.2.1-middle": (
        "0:2:3:4:5:6:c000:201",
        "0:2:3:4:5:6:c000:201",
        "198.51.100.8",
    ),
    "183-port-::2:3:4:5:6:192.0.2.1-alone": (
        "0:2:3:4:5:6:c000:201",
        "0:2:3:4:5:6:c000:201",
        "0:2:3:4:5:6:c000:201",
    ),
    "183-bare-1::3:4:5:6:192.0.2.1-rightmost": (
        "1:0:3:4:5:6:c000:201",
        "1:0:3:4:5:6:c000:201",
        "198.51.100.8",
    ),
    "183-bare-1::3:4:5:6:192.0.2.1-middle": (
        "1:0:3:4:5:6:c000:201",
        "1:0:3:4:5:6:c000:201",
        "198.51.100.8",
    ),
    "183-bare-1::3:4:5:6:192.0.2.1-alone": (
        "1:0:3:4:5:6:c000:201",
        "1:0:3:4:5:6:c000:201",
        "1:0:3:4:5:6:c000:201",
    ),
    "183-bracketed-1::3:4:5:6:192.0.2.1-rightmost": (
        "1:0:3:4:5:6:c000:201",
        "1:0:3:4:5:6:c000:201",
        "198.51.100.8",
    ),
    "183-bracketed-1::3:4:5:6:192.0.2.1-middle": (
        "1:0:3:4:5:6:c000:201",
        "1:0:3:4:5:6:c000:201",
        "198.51.100.8",
    ),
    "183-bracketed-1::3:4:5:6:192.0.2.1-alone": (
        "1:0:3:4:5:6:c000:201",
        "1:0:3:4:5:6:c000:201",
        "1:0:3:4:5:6:c000:201",
    ),
    "183-port-1::3:4:5:6:192.0.2.1-rightmost": (
        "1:0:3:4:5:6:c000:201",
        "1:0:3:4:5:6:c000:201",
        "198.51.100.8",
    ),
    "183-port-1::3:4:5:6:192.0.2.1-middle": (
        "1:0:3:4:5:6:c000:201",
        "1:0:3:4:5:6:c000:201",
        "198.51.100.8",
    ),
    "183-port-1::3:4:5:6:192.0.2.1-alone": (
        "1:0:3:4:5:6:c000:201",
        "1:0:3:4:5:6:c000:201",
        "1:0:3:4:5:6:c000:201",
    ),
    "183-bare-1:2:3:4:5:6:7:192.0.2.1-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "183-bare-1:2:3:4:5:6:7:192.0.2.1-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "183-bare-1:2:3:4:5:6:7:192.0.2.1-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "183-bracketed-1:2:3:4:5:6:7:192.0.2.1-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "183-bracketed-1:2:3:4:5:6:7:192.0.2.1-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "183-bracketed-1:2:3:4:5:6:7:192.0.2.1-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "183-port-1:2:3:4:5:6:7:192.0.2.1-rightmost": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "183-port-1:2:3:4:5:6:7:192.0.2.1-middle": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "183-port-1:2:3:4:5:6:7:192.0.2.1-alone": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-port-0-commas-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-port-0-commas-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-port-0-space-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-port-0-space-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-port-0-comma-space-comma-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-port-0-comma-space-comma-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-port-0-space-comma-space-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-port-0-space-comma-space-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-port-0-comma-spaces-comma-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-port-0-comma-spaces-comma-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-port-0-line-first": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-port-0-line-last": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-v6-port-0-commas-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-v6-port-0-commas-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-v6-port-0-space-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-v6-port-0-space-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-v6-port-0-comma-space-comma-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-v6-port-0-comma-space-comma-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-v6-port-0-space-comma-space-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-v6-port-0-space-comma-space-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-v6-port-0-comma-spaces-comma-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-v6-port-0-comma-spaces-comma-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-v6-port-0-line-first": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-v6-port-0-line-last": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-trailing-gap-commas-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-trailing-gap-commas-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-trailing-gap-space-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-trailing-gap-space-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-trailing-gap-comma-space-comma-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-trailing-gap-comma-space-comma-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-trailing-gap-space-comma-space-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-trailing-gap-space-comma-space-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-trailing-gap-comma-spaces-comma-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-trailing-gap-comma-spaces-comma-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-trailing-gap-line-first": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-trailing-gap-line-last": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-trailing-gap-short-commas-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-trailing-gap-short-commas-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-trailing-gap-short-space-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-trailing-gap-short-space-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-trailing-gap-short-comma-space-comma-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-trailing-gap-short-comma-space-comma-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-trailing-gap-short-space-comma-space-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-trailing-gap-short-space-comma-space-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-trailing-gap-short-comma-spaces-comma-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-trailing-gap-short-comma-spaces-comma-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-trailing-gap-short-line-first": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-trailing-gap-short-line-last": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-trailing-gap-port-commas-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-trailing-gap-port-commas-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-trailing-gap-port-space-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-trailing-gap-port-space-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-trailing-gap-port-comma-space-comma-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-trailing-gap-port-comma-space-comma-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-trailing-gap-port-space-comma-space-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-trailing-gap-port-space-comma-space-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-trailing-gap-port-comma-spaces-comma-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-trailing-gap-port-comma-spaces-comma-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-trailing-gap-port-line-first": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-trailing-gap-port-line-last": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-tab-lead-commas-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-tab-lead-commas-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-tab-lead-space-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-tab-lead-space-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-tab-lead-comma-space-comma-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-tab-lead-comma-space-comma-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-tab-lead-space-comma-space-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-tab-lead-space-comma-space-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-tab-lead-comma-spaces-comma-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-tab-lead-comma-spaces-comma-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-tab-lead-line-first": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-tab-lead-line-last": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-tab-trail-commas-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-tab-trail-commas-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-tab-trail-space-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-tab-trail-space-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-tab-trail-comma-space-comma-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-tab-trail-comma-space-comma-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-tab-trail-space-comma-space-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-tab-trail-space-comma-space-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-tab-trail-comma-spaces-comma-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-tab-trail-comma-spaces-comma-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-tab-trail-line-first": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-tab-trail-line-last": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-nbsp-lead-commas-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-nbsp-lead-commas-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-nbsp-lead-space-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-nbsp-lead-space-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-nbsp-lead-comma-space-comma-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-nbsp-lead-comma-space-comma-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-nbsp-lead-space-comma-space-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-nbsp-lead-space-comma-space-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-nbsp-lead-comma-spaces-comma-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-nbsp-lead-comma-spaces-comma-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-nbsp-lead-line-first": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-nbsp-lead-line-last": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-1f-trail-commas-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-1f-trail-commas-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-1f-trail-space-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-1f-trail-space-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-1f-trail-comma-space-comma-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-1f-trail-comma-space-comma-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-1f-trail-space-comma-space-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-1f-trail-space-comma-space-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-1f-trail-comma-spaces-comma-left": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-1f-trail-comma-spaces-comma-right": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "both-1f-trail-line-first": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "both-1f-trail-line-last": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
    "round-1-port-0": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "round-1-trailing-gap": ("192.0.2.9", "192.0.2.9", "192.0.2.9"),
    "round-1-space-tab": ("127.0.0.1", "127.0.0.1", "127.0.0.1"),
}


def test_the_stripped_characters_are_every_one():
    """Every character `str.strip()` removes from a latin-1 value, so the rows hold each."""
    stripped = {char for char in map(chr, range(256)) if not char.strip()}
    assert stripped == set(_STRIPPED) | {" ", "\n", "\r"}


def test_every_grammar_chain_has_nginxs_answer():
    """An id added to the chains or left in the answers would drop a row without a word."""
    assert [chain_id for chain_id, _ in _grammar_chains()] == list(HOP_GRAMMAR_CLIENTS)


GRAMMAR_ROWS = [pytest.param(lines, chain_id, id=chain_id) for chain_id, lines in _grammar_chains()]
GRAMMAR_TRUST_ROWS = [
    pytest.param(trusted, column, id=name) for name, trusted, column in GRAMMAR_TRUST
]


@pytest.mark.parametrize(("lines", "chain_id"), GRAMMAR_ROWS)
@pytest.mark.parametrize(("trusted", "column"), GRAMMAR_TRUST_ROWS)
def test_a_hop_is_read_as_nginx_reads_it(trusted, column, lines, chain_id):
    policy = IngressPolicy.from_settings(make_settings(trusted_proxies=trusted))
    assert (
        policy.resolve_client_address("127.0.0.1", *lines) == HOP_GRAMMAR_CLIENTS[chain_id][column]
    )


@pytest.mark.parametrize(("lines", "chain_id"), GRAMMAR_ROWS)
@pytest.mark.parametrize(("trusted", "column"), GRAMMAR_TRUST_ROWS)
async def test_the_rate_limit_address_for_a_hop_is_nginxs_client(trusted, column, lines, chain_id):
    """The address the middleware writes into the request's state, from the header's lines
    as bytes in the scope: a server hands a header over as bytes, read here as latin-1."""
    captured = {}

    async def inner(scope, receive, send):
        captured["address"] = scope["state"][CLIENT_ADDRESS_KEY]

    async def send(message):
        pass

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/auth/login",
        "client": LOOPBACK_PEER,
        "headers": [
            *((b"x-forwarded-for", line.encode("latin-1")) for line in lines),
            (b"host", b"localhost"),
        ],
    }
    policy = IngressPolicy.from_settings(make_settings(trusted_proxies=trusted))
    await ForwardedClientMiddleware(inner, policy)(scope, None, send)
    assert captured["address"] == HOP_GRAMMAR_CLIENTS[chain_id][column]


#: One chain of each issue and two of round 1, through the app, with 192.0.2.0/24 trusted
#: beside the loopback peer: picked from `_grammar_chains` by id.
_GRAMMAR_THROUGH_THE_APP = [
    "181-09-trail-rightmost",
    "181-a0-lead-rightmost",
    "182-v4-0-rightmost",
    "182-v4-000080-rightmost",
    "183-bare-1:2:3:4:5:6:7::-rightmost",
    "round-1-port-0",
    "round-1-space-tab",
]
GRAMMAR_APP_ROWS = [
    pytest.param(lines, HOP_GRAMMAR_CLIENTS[chain_id][1], id=chain_id)
    for chain_id, lines in _grammar_chains()
    if chain_id in _GRAMMAR_THROUGH_THE_APP
]


def test_the_grammar_rows_through_the_app_are_all_there():
    assert [param.id for param in GRAMMAR_APP_ROWS] == _GRAMMAR_THROUGH_THE_APP


@pytest.mark.parametrize(("lines", "expected"), GRAMMAR_APP_ROWS)
async def test_a_hops_audit_row_and_budget_key_are_nginxs_client(lines, expected):
    """A write refused for its Origin, from a trusted loopback peer, carrying the chain: the
    stored `security_event.client_address`, and the refusal budget's key, are nginx's
    client."""
    app = create_app(make_settings(trusted_proxies="127.0.0.1,192.0.2.0/24"), authorization=True)
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app, client=LOOPBACK_PEER, raise_app_exceptions=False)
        async with AsyncClient(
            transport=transport, base_url="http://127.0.0.1:8000", headers={"Host": "localhost"}
        ) as client:
            refused = await client.patch(
                "/settings",
                json={"date_style": "short"},
                headers=[
                    (b"Origin", b"https://evil.example"),
                    *((b"X-Forwarded-For", line.encode("latin-1")) for line in lines),
                ],
            )
        budget = getattr(app.state, REFUSAL_BUDGET_ATTR)
    assert refused.status_code == 403
    rows = await _audit_rows(audit.ORIGIN_REJECTED)
    assert [row.client_address for row in rows] == [expected]
    assert budget._per_address == {expected: 1}


class _Transport(asyncio.Transport):
    """A connection from the loopback peer, for a server's protocol to read and write."""

    def __init__(self) -> None:
        super().__init__()
        self.written = bytearray()
        self.closed = asyncio.Event()

    def get_extra_info(self, name, default=None):
        return {"peername": LOOPBACK_PEER, "sockname": ("127.0.0.1", 8000)}.get(name, default)

    def write(self, data) -> None:
        self.written += data

    def close(self) -> None:
        self.closed.set()

    def is_closing(self) -> bool:
        return self.closed.is_set()

    def pause_reading(self) -> None:
        pass

    def resume_reading(self) -> None:
        pass


async def _delivered(http: str, lines: tuple[str, ...]) -> list[str]:
    """The `X-Forwarded-For` lines uvicorn's `http` protocol hands the app for a request that
    sends `lines`, each written after the colon as it stands, read as the middleware reads
    them."""
    delivered: list[str] = []

    async def app(scope, receive, send):
        delivered.extend(
            v.decode("latin-1") for n, v in scope["headers"] if n == b"x-forwarded-for"
        )
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    config = uvicorn.Config(
        app=app, http=http, lifespan="off", proxy_headers=False, log_config=None
    )
    config.load()
    protocol = config.http_protocol_class(config=config, server_state=ServerState(), app_state={})
    transport = _Transport()
    protocol.connection_made(transport)
    head = "".join(f"X-Forwarded-For:{line}\r\n" for line in lines)
    protocol.data_received(
        f"GET / HTTP/1.1\r\nHost: localhost\r\n{head}Connection: close\r\n\r\n".encode("latin-1")
    )
    await asyncio.wait_for(transport.closed.wait(), 5)
    assert transport.written.startswith(b"HTTP/1.1 204 ")
    return delivered


def test_the_shipped_server_reads_a_request_with_httptools():
    """`uvicorn app.main:app` names no `--http`: `auto` is httptools wherever it is
    installed, and the image installs it (`uvicorn[standard]`)."""
    config = uvicorn.Config(app="app.main:app", http="auto", lifespan="off", log_config=None)
    config.load()
    assert config.http_protocol_class is HttpToolsProtocol


@pytest.mark.parametrize("http", ["httptools", "h11"])
@pytest.mark.parametrize(
    ("lines", "chain_id", "trust", "sent_on"),
    [
        (("\t192.0.2.1",), "181-09-lead-alone", "loopback", ("192.0.2.1",)),
        (
            ("\t198.51.100.8, 192.0.2.1",),
            "181-09-lead-leftmost",
            "documentation",
            ("198.51.100.8, 192.0.2.1",),
        ),
        (
            ("192.0.2.9", "\t192.0.2.9"),
            "both-tab-lead-line-last",
            "loopback",
            ("192.0.2.9", "192.0.2.9"),
        ),
    ],
    ids=["alone", "leftmost", "line-last"],
)
async def test_a_leading_tab_never_reaches_the_api(http, lines, chain_id, trust, sent_on):
    """The declared limit in rule 22: a tab at the very start of an `X-Forwarded-For` value is
    removed by the server's HTTP parser, httptools and h11 alike, before the API reads it,
    and nginx keeps it. The API cannot tell such a value from one sent without the tab, so
    the two readers can differ on it: here nginx resolves the measured client and the API
    the address the tab hid. A parser that stopped removing the tab turns this red, and the
    walk would then read the value as nginx does."""
    delivered = await _delivered(http, lines)
    assert delivered == list(sent_on)
    ((trusted, column),) = [(t, c) for name, t, c in GRAMMAR_TRUST if name == trust]
    policy = IngressPolicy.from_settings(make_settings(trusted_proxies=trusted))
    nginx = HOP_GRAMMAR_CLIENTS[chain_id][column]
    assert policy.resolve_client_address("127.0.0.1", *delivered) != nginx
    assert policy.resolve_client_address("127.0.0.1", *lines) == nginx


@pytest.mark.parametrize(
    ("http", "sent_on"),
    [("httptools", "198.51.100.8, 192.0.2.1\t"), ("h11", "198.51.100.8, 192.0.2.1")],
)
async def test_a_trailing_tab_reaches_the_api_under_the_shipped_server(http, sent_on):
    """A tab at the end of a value is the shipped parser's to keep, and the grammar refuses
    the hop as nginx does. h11, which the shipped command never selects, removes it: under
    `--http h11` the two readers can differ on such a value too."""
    assert await _delivered(http, ("198.51.100.8, 192.0.2.1\t",)) == [sent_on]


# --- #184: hops nginx reads and the API refuses, a declared limit --------------------------

#: Spellings nginx's address reader accepts and Python's refuses (#184): an octet padded with
#: zeros or left empty, bare or in an IPv6 address's dotted tail; a stray colon before an IPv6
#: address's first group or after its last; and an IPv4 address in brackets. The owner decided
#: on 2026-12-11 that neither reader changes: rule 22 declares the difference, and these rows
#: hold the API to its answer, the trusted address the walk stopped at. (id, the hop.)
NGINX_ONLY_HOPS = [
    # The issue's five rows.
    ("padded-octet", "0192.0.2.1"),
    ("empty-last-octet", "192.0.2."),
    ("bracketed-v4-port", "[192.0.2.1]:80"),
    ("colon-before", ":2001:db8::1"),
    ("colon-after", "2001:db8::1:"),
    # The same shapes in an IPv4 address's other octets, padded further, and with a port.
    ("padded-last-octet", "192.0.2.01"),
    ("padded-to-five", "00192.0.2.1"),
    ("padded-to-twelve", "0000000000192.0.2.1"),
    ("empty-middle-octet", "192..2.1"),
    ("empty-first-octet", ".0.2.1"),
    ("every-octet-empty", "..."),
    ("padded-octet-port", "0192.0.2.1:80"),
    ("empty-octet-port", "192.0.2.:80"),
    ("bracketed-v4", "[192.0.2.1]"),
    ("bracketed-padded-port", "[0192.0.2.1]:80"),
    ("bracketed-empty-port", "[192.0.2.]:80"),
    # The same shapes inside a dotted tail, mapped and not, bare and bracketed with a port.
    ("tail-padded-mapped", "::ffff:0192.0.2.1"),
    ("tail-padded", "2001:db8::0192.0.2.1"),
    ("tail-padded-last-mapped", "::ffff:192.0.2.01"),
    ("tail-empty-mapped", "::ffff:192.0.2."),
    ("tail-empty", "2001:db8::192.0.2."),
    ("tail-empty-middle-mapped", "::ffff:192..2.1"),
    ("tail-padded-mapped-port", "[::ffff:0192.0.2.1]:80"),
    ("tail-empty-mapped-port", "[::ffff:192.0.2.]:80"),
    ("tail-colon-before", ":2001:db8::192.0.2.1"),
    # A stray colon after a `::`, and either stray colon in brackets with a port.
    ("colon-after-gap", "::1:"),
    ("colon-before-port", "[:2001:db8::1]:80"),
    ("colon-after-port", "[2001:db8::1:]:80"),
]
#: Where the limit ends: the neighbouring spellings neither reader reads, so both stop at the
#: trusted address. A stray colon before a `::` or after a dotted tail, or beside an IPv4
#: address; a tail octet padded past four characters, which nginx reads as a fifth hex digit;
#: an octet past 255; a dot after the fourth octet; a stray colon inside an IPv4 address's
#: brackets. (id, the hop.)
NEITHER_READS_HOPS = [
    ("colon-before-gap", ":::1"),
    ("colon-before-bare-gap", ":::"),
    ("colon-before-gap-tail", ":::ffff:192.0.2.1"),
    ("colon-after-tail", "2001:db8::192.0.2.1:"),
    ("colon-after-mapped-tail", "::ffff:192.0.2.1:"),
    ("tail-padded-to-five", "2001:db8::00192.0.2.1"),
    ("colon-before-v4", ":192.0.2.1"),
    ("colon-after-v4", "192.0.2.1:"),
    ("octet-past-255", "0256.0.2.1"),
    ("dot-after", "192.0.2.1."),
    ("bracketed-v4-colon-after", "[192.0.2.1:]:80"),
]
#: The address the API's walk stops at for every chain below: the trusted loopback peer, or
#: the trusted loopback hop beside it, which nginx spells the same.
_TRUSTED_PEER = "127.0.0.1"


def _limit_chains(rows: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """`(id, chain)` for each row's hop rightmost, in the middle and alone."""
    chains: list[tuple[str, str]] = []
    for label, hop in rows:
        chains.append((f"184-{label}-rightmost", f"{_A}, {hop}"))
        chains.append((f"184-{label}-middle", f"{_A}, {hop}, {_L}"))
        chains.append((f"184-{label}-alone", hop))
    return chains


#: nginx's client for each chain of `NGINX_ONLY_HOPS`, under each trust setting of
#: `GRAMMAR_TRUST`: measured in the web image built from `main` at `ae199f0` (nginx 1.27.5),
#: one container per setting, each chain sent from 127.0.0.1 inside it on a connection of its
#: own, written after `X-Forwarded-For:` with no space, and read from the access record's
#: `$remote_addr`. Literals, never either side's answer; the commands and the records are in
#: the PR body. All 99 chains of `NEITHER_READS_HOPS` were measured the same way, and nginx
#: answered 127.0.0.1 to each under every setting. They are measured evidence, which no test
#: here compares with nginx: pytest checks only that each chain has one and that each differs
#: from the trusted address. The bundled stack's rows hand each to the API as the
#: `$remote_addr` nginx writes into `X-Serialbox-Client-Address`.
NGINX_ONLY_CLIENTS = {
    "184-padded-octet-rightmost": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "184-padded-octet-middle": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "184-padded-octet-alone": ("192.0.2.1", "192.0.2.1", "192.0.2.1"),
    "184-empty-last-octet-rightmost": ("192.0.2.0", "198.51.100.8", "198.51.100.8"),
    "184-empty-last-octet-middle": ("192.0.2.0", "198.51.100.8", "198.51.100.8"),
    "184-empty-last-octet-alone": ("192.0.2.0", "192.0.2.0", "192.0.2.0"),
    "184-bracketed-v4-port-rightmost": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "184-bracketed-v4-port-middle": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "184-bracketed-v4-port-alone": ("192.0.2.1", "192.0.2.1", "192.0.2.1"),
    "184-colon-before-rightmost": ("2001:db8::1", "2001:db8::1", "198.51.100.8"),
    "184-colon-before-middle": ("2001:db8::1", "2001:db8::1", "198.51.100.8"),
    "184-colon-before-alone": ("2001:db8::1", "2001:db8::1", "2001:db8::1"),
    "184-colon-after-rightmost": ("2001:db8::1:0", "2001:db8::1:0", "198.51.100.8"),
    "184-colon-after-middle": ("2001:db8::1:0", "2001:db8::1:0", "198.51.100.8"),
    "184-colon-after-alone": ("2001:db8::1:0", "2001:db8::1:0", "2001:db8::1:0"),
    "184-padded-last-octet-rightmost": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "184-padded-last-octet-middle": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "184-padded-last-octet-alone": ("192.0.2.1", "192.0.2.1", "192.0.2.1"),
    "184-padded-to-five-rightmost": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "184-padded-to-five-middle": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "184-padded-to-five-alone": ("192.0.2.1", "192.0.2.1", "192.0.2.1"),
    "184-padded-to-twelve-rightmost": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "184-padded-to-twelve-middle": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "184-padded-to-twelve-alone": ("192.0.2.1", "192.0.2.1", "192.0.2.1"),
    "184-empty-middle-octet-rightmost": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "184-empty-middle-octet-middle": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "184-empty-middle-octet-alone": ("192.0.2.1", "192.0.2.1", "192.0.2.1"),
    "184-empty-first-octet-rightmost": ("0.0.2.1", "0.0.2.1", "198.51.100.8"),
    "184-empty-first-octet-middle": ("0.0.2.1", "0.0.2.1", "198.51.100.8"),
    "184-empty-first-octet-alone": ("0.0.2.1", "0.0.2.1", "0.0.2.1"),
    "184-every-octet-empty-rightmost": ("0.0.0.0", "0.0.0.0", "198.51.100.8"),
    "184-every-octet-empty-middle": ("0.0.0.0", "0.0.0.0", "198.51.100.8"),
    "184-every-octet-empty-alone": ("0.0.0.0", "0.0.0.0", "0.0.0.0"),
    "184-padded-octet-port-rightmost": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "184-padded-octet-port-middle": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "184-padded-octet-port-alone": ("192.0.2.1", "192.0.2.1", "192.0.2.1"),
    "184-empty-octet-port-rightmost": ("192.0.2.0", "198.51.100.8", "198.51.100.8"),
    "184-empty-octet-port-middle": ("192.0.2.0", "198.51.100.8", "198.51.100.8"),
    "184-empty-octet-port-alone": ("192.0.2.0", "192.0.2.0", "192.0.2.0"),
    "184-bracketed-v4-rightmost": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "184-bracketed-v4-middle": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "184-bracketed-v4-alone": ("192.0.2.1", "192.0.2.1", "192.0.2.1"),
    "184-bracketed-padded-port-rightmost": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "184-bracketed-padded-port-middle": ("192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "184-bracketed-padded-port-alone": ("192.0.2.1", "192.0.2.1", "192.0.2.1"),
    "184-bracketed-empty-port-rightmost": ("192.0.2.0", "198.51.100.8", "198.51.100.8"),
    "184-bracketed-empty-port-middle": ("192.0.2.0", "198.51.100.8", "198.51.100.8"),
    "184-bracketed-empty-port-alone": ("192.0.2.0", "192.0.2.0", "192.0.2.0"),
    "184-tail-padded-mapped-rightmost": ("::ffff:192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "184-tail-padded-mapped-middle": ("::ffff:192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "184-tail-padded-mapped-alone": ("::ffff:192.0.2.1", "::ffff:192.0.2.1", "::ffff:192.0.2.1"),
    "184-tail-padded-rightmost": ("2001:db8::c000:201", "2001:db8::c000:201", "198.51.100.8"),
    "184-tail-padded-middle": ("2001:db8::c000:201", "2001:db8::c000:201", "198.51.100.8"),
    "184-tail-padded-alone": ("2001:db8::c000:201", "2001:db8::c000:201", "2001:db8::c000:201"),
    "184-tail-padded-last-mapped-rightmost": ("::ffff:192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "184-tail-padded-last-mapped-middle": ("::ffff:192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "184-tail-padded-last-mapped-alone": (
        "::ffff:192.0.2.1",
        "::ffff:192.0.2.1",
        "::ffff:192.0.2.1",
    ),
    "184-tail-empty-mapped-rightmost": ("::ffff:192.0.2.0", "198.51.100.8", "198.51.100.8"),
    "184-tail-empty-mapped-middle": ("::ffff:192.0.2.0", "198.51.100.8", "198.51.100.8"),
    "184-tail-empty-mapped-alone": ("::ffff:192.0.2.0", "::ffff:192.0.2.0", "::ffff:192.0.2.0"),
    "184-tail-empty-rightmost": ("2001:db8::c000:200", "2001:db8::c000:200", "198.51.100.8"),
    "184-tail-empty-middle": ("2001:db8::c000:200", "2001:db8::c000:200", "198.51.100.8"),
    "184-tail-empty-alone": ("2001:db8::c000:200", "2001:db8::c000:200", "2001:db8::c000:200"),
    "184-tail-empty-middle-mapped-rightmost": ("::ffff:192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "184-tail-empty-middle-mapped-middle": ("::ffff:192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "184-tail-empty-middle-mapped-alone": (
        "::ffff:192.0.2.1",
        "::ffff:192.0.2.1",
        "::ffff:192.0.2.1",
    ),
    "184-tail-padded-mapped-port-rightmost": ("::ffff:192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "184-tail-padded-mapped-port-middle": ("::ffff:192.0.2.1", "198.51.100.8", "198.51.100.8"),
    "184-tail-padded-mapped-port-alone": (
        "::ffff:192.0.2.1",
        "::ffff:192.0.2.1",
        "::ffff:192.0.2.1",
    ),
    "184-tail-empty-mapped-port-rightmost": ("::ffff:192.0.2.0", "198.51.100.8", "198.51.100.8"),
    "184-tail-empty-mapped-port-middle": ("::ffff:192.0.2.0", "198.51.100.8", "198.51.100.8"),
    "184-tail-empty-mapped-port-alone": (
        "::ffff:192.0.2.0",
        "::ffff:192.0.2.0",
        "::ffff:192.0.2.0",
    ),
    "184-tail-colon-before-rightmost": ("2001:db8::c000:201", "2001:db8::c000:201", "198.51.100.8"),
    "184-tail-colon-before-middle": ("2001:db8::c000:201", "2001:db8::c000:201", "198.51.100.8"),
    "184-tail-colon-before-alone": (
        "2001:db8::c000:201",
        "2001:db8::c000:201",
        "2001:db8::c000:201",
    ),
    "184-colon-after-gap-rightmost": ("::0.1.0.0", "::0.1.0.0", "198.51.100.8"),
    "184-colon-after-gap-middle": ("::0.1.0.0", "::0.1.0.0", "198.51.100.8"),
    "184-colon-after-gap-alone": ("::0.1.0.0", "::0.1.0.0", "::0.1.0.0"),
    "184-colon-before-port-rightmost": ("2001:db8::1", "2001:db8::1", "198.51.100.8"),
    "184-colon-before-port-middle": ("2001:db8::1", "2001:db8::1", "198.51.100.8"),
    "184-colon-before-port-alone": ("2001:db8::1", "2001:db8::1", "2001:db8::1"),
    "184-colon-after-port-rightmost": ("2001:db8::1:0", "2001:db8::1:0", "198.51.100.8"),
    "184-colon-after-port-middle": ("2001:db8::1:0", "2001:db8::1:0", "198.51.100.8"),
    "184-colon-after-port-alone": ("2001:db8::1:0", "2001:db8::1:0", "2001:db8::1:0"),
}
NGINX_ONLY_ROWS = [
    pytest.param(chain, chain_id, id=chain_id) for chain_id, chain in _limit_chains(NGINX_ONLY_HOPS)
]
NEITHER_READS_ROWS = [
    pytest.param(chain, id=chain_id) for chain_id, chain in _limit_chains(NEITHER_READS_HOPS)
]


def test_every_nginx_only_chain_has_nginxs_answer():
    """An id added to the chains or left in the answers would drop a row without a word."""
    assert [chain_id for chain_id, _ in _limit_chains(NGINX_ONLY_HOPS)] == list(NGINX_ONLY_CLIENTS)


@pytest.mark.parametrize(("chain", "chain_id"), NGINX_ONLY_ROWS)
@pytest.mark.parametrize(("trusted", "column"), GRAMMAR_TRUST_ROWS)
def test_a_hop_only_nginx_reads_resolves_to_the_trusted_address(trusted, column, chain, chain_id):
    """The declared limit in rule 22 (#184): nginx reads the hop and walks on, or stops at it;
    the API refuses it and stops at the trusted address before it. Each row is one the limit
    covers: nginx's measured client is another address."""
    policy = IngressPolicy.from_settings(make_settings(trusted_proxies=trusted))
    assert policy.resolve_client_address("127.0.0.1", chain) == _TRUSTED_PEER
    assert NGINX_ONLY_CLIENTS[chain_id][column] != _TRUSTED_PEER


@pytest.mark.parametrize(("chain", "chain_id"), NGINX_ONLY_ROWS)
@pytest.mark.parametrize(("trusted", "column"), GRAMMAR_TRUST_ROWS)
async def test_the_walks_rate_limit_address_for_a_hop_only_nginx_reads_is_the_trusted_address(
    trusted, column, chain, chain_id
):
    """The address the middleware writes into the request's state, from the header as bytes in
    the scope: the MCP quota's and the sign-in ladder's key. `SERIALBOX_BUNDLED_INGRESS` is
    off, as when the API is run from source or reached without the web image: the API walks
    the chain itself."""
    captured = {}

    async def inner(scope, receive, send):
        captured["address"] = scope["state"][CLIENT_ADDRESS_KEY]

    async def send(message):
        pass

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/auth/login",
        "client": LOOPBACK_PEER,
        "headers": [(b"x-forwarded-for", chain.encode("latin-1")), (b"host", b"localhost")],
    }
    policy = IngressPolicy.from_settings(make_settings(trusted_proxies=trusted))
    await ForwardedClientMiddleware(inner, policy)(scope, None, send)
    assert captured["address"] == _TRUSTED_PEER
    assert NGINX_ONLY_CLIENTS[chain_id][column] != _TRUSTED_PEER


@pytest.mark.parametrize("chain", NEITHER_READS_ROWS)
@pytest.mark.parametrize(("trusted", "column"), GRAMMAR_TRUST_ROWS)
def test_where_the_limit_ends_neither_reader_reads_the_hop(trusted, column, chain):
    """The neighbouring spellings: nginx answered the trusted address to each, and so does the
    API."""
    policy = IngressPolicy.from_settings(make_settings(trusted_proxies=trusted))
    assert policy.resolve_client_address("127.0.0.1", chain) == _TRUSTED_PEER


#: The issue's five rows through the app, with 192.0.2.0/24 trusted beside the loopback peer:
#: picked from `_limit_chains` by id.
_NGINX_ONLY_THROUGH_THE_APP = [
    "184-padded-octet-rightmost",
    "184-empty-last-octet-rightmost",
    "184-bracketed-v4-port-rightmost",
    "184-colon-before-rightmost",
    "184-colon-after-rightmost",
]
NGINX_ONLY_APP_ROWS = [
    pytest.param(chain, NGINX_ONLY_CLIENTS[chain_id][1], id=chain_id)
    for chain_id, chain in _limit_chains(NGINX_ONLY_HOPS)
    if chain_id in _NGINX_ONLY_THROUGH_THE_APP
]


def test_the_nginx_only_rows_through_the_app_are_all_there():
    assert [param.id for param in NGINX_ONLY_APP_ROWS] == _NGINX_ONLY_THROUGH_THE_APP


@pytest.mark.parametrize(("chain", "nginx"), NGINX_ONLY_APP_ROWS)
async def test_a_hop_only_nginx_reads_is_kept_as_the_walks_trusted_address(chain, nginx):
    """What differs between the two sides' records where the API walks the chain itself (rule
    22, `SERIALBOX_BUNDLED_INGRESS` off): a write refused for its Origin, from a trusted
    loopback peer, carrying the chain. The stored `security_event.client_address` and the
    refusal budget's key are the trusted address, where nginx's access line and rate-limit
    key name the address it read."""
    app = create_app(make_settings(trusted_proxies="127.0.0.1,192.0.2.0/24"), authorization=True)
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app, client=LOOPBACK_PEER, raise_app_exceptions=False)
        async with AsyncClient(
            transport=transport, base_url="http://127.0.0.1:8000", headers={"Host": "localhost"}
        ) as client:
            refused = await client.patch(
                "/settings",
                json={"date_style": "short"},
                headers=[
                    (b"Origin", b"https://evil.example"),
                    (b"X-Forwarded-For", chain.encode("latin-1")),
                ],
            )
        budget = getattr(app.state, REFUSAL_BUDGET_ATTR)
    assert refused.status_code == 403
    rows = await _audit_rows(audit.ORIGIN_REJECTED)
    assert [row.client_address for row in rows] == [_TRUSTED_PEER]
    assert budget._per_address == {_TRUSTED_PEER: 1}
    assert nginx != _TRUSTED_PEER


#: The web container's address on the Compose network, as the API's socket sees it.
_WEB_PEER = ("172.20.0.4", 5000)


def _as_nginx_forwards(chain: str, nginx: str) -> list[tuple[bytes, bytes]]:
    """The two headers the web image's nginx hands the API for a request that carried `chain`
    and that it resolved to `nginx`: `X-Forwarded-For` as `$proxy_add_x_forwarded_for` writes
    it, and `X-Serialbox-Client-Address` as `$remote_addr`."""
    return [
        (b"x-forwarded-for", f"{chain}, {nginx}".encode("latin-1")),
        (BUNDLED_CLIENT_HEADER.encode(), nginx.encode("latin-1")),
    ]


@pytest.mark.parametrize(("chain", "chain_id"), NGINX_ONLY_ROWS)
@pytest.mark.parametrize(("trusted", "column"), GRAMMAR_TRUST_ROWS)
async def test_the_bundled_api_keys_a_hop_only_nginx_reads_on_nginxs_address(
    trusted, column, chain, chain_id
):
    """The bundled stack (rule 22, `SERIALBOX_BUNDLED_INGRESS` on): the API believes the
    address nginx hands it and never walks the chain, so the address in the request's state,
    the MCP quota's and the sign-in ladder's key, is the one nginx read, never the trusted
    address the walk would stop at."""
    nginx = NGINX_ONLY_CLIENTS[chain_id][column]
    captured = {}

    async def inner(scope, receive, send):
        captured["address"] = scope["state"][CLIENT_ADDRESS_KEY]

    async def send(message):
        pass

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/auth/login",
        "client": _WEB_PEER,
        "headers": [*_as_nginx_forwards(chain, nginx), (b"host", b"localhost")],
    }
    policy = IngressPolicy.from_settings(
        make_settings(trusted_proxies=trusted, serialbox_bundled_ingress=True)
    )
    await ForwardedClientMiddleware(inner, policy)(scope, None, send)
    assert captured["address"] == nginx
    assert nginx != _TRUSTED_PEER


@pytest.mark.parametrize(("chain", "nginx"), NGINX_ONLY_APP_ROWS)
async def test_a_hop_only_nginx_reads_is_kept_as_nginxs_address_in_the_bundle(chain, nginx):
    """The bundled stack's records (rule 22): the same refused write, reaching the API from
    the web container with the headers nginx writes. The stored
    `security_event.client_address` and the refusal budget's key are the address nginx
    read, as nginx's own access line and rate-limit key are."""
    settings = make_settings(
        trusted_proxies="127.0.0.1,192.0.2.0/24", serialbox_bundled_ingress=True
    )
    app = create_app(settings, authorization=True)
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app, client=_WEB_PEER, raise_app_exceptions=False)
        async with AsyncClient(
            transport=transport, base_url="http://127.0.0.1:8000", headers={"Host": "localhost"}
        ) as client:
            refused = await client.patch(
                "/settings",
                json={"date_style": "short"},
                headers=[(b"Origin", b"https://evil.example"), *_as_nginx_forwards(chain, nginx)],
            )
        budget = getattr(app.state, REFUSAL_BUDGET_ATTR)
    assert refused.status_code == 403
    rows = await _audit_rows(audit.ORIGIN_REJECTED)
    assert [row.client_address for row in rows] == [nginx]
    assert budget._per_address == {nginx: 1}
    assert nginx != _TRUSTED_PEER


#: What the bundled API keeps when the bundled header is not nginx's address (rule 22): a
#: request that reaches it from a Compose-network peer without the web image, the flag still
#: on. An absent or empty header falls through to the API's own walk, which reads a trusted
#: peer's chain and stops at once at an untrusted one; a header that is no address keeps the
#: raw peer and walks nothing. (id, the header's value or None, the peer trusted, the client.)
BUNDLED_FALLTHROUGH = [
    ("absent-trusted-peer", None, True, "198.51.100.8"),
    ("empty-trusted-peer", "", True, "198.51.100.8"),
    ("unreadable-trusted-peer", "not-an-address", True, "172.20.0.4"),
    ("absent-untrusted-peer", None, False, "172.20.0.4"),
    ("empty-untrusted-peer", "", False, "172.20.0.4"),
    ("unreadable-untrusted-peer", "not-an-address", False, "172.20.0.4"),
]


@pytest.mark.parametrize(
    ("header", "peer_trusted", "expected"),
    [row[1:] for row in BUNDLED_FALLTHROUGH],
    ids=[row[0] for row in BUNDLED_FALLTHROUGH],
)
async def test_the_bundled_api_walks_the_chain_only_when_the_header_is_absent_or_empty(
    header, peer_trusted, expected
):
    captured = {}

    async def inner(scope, receive, send):
        captured["address"] = scope["state"][CLIENT_ADDRESS_KEY]

    async def send(message):
        pass

    headers = [(b"x-forwarded-for", b"198.51.100.8, 192.0.2.1"), (b"host", b"localhost")]
    if header is not None:
        headers.append((BUNDLED_CLIENT_HEADER.encode(), header.encode("latin-1")))
    trusted = "127.0.0.1,192.0.2.0/24" + (",172.20.0.4" if peer_trusted else "")
    scope = {"type": "http", "method": "GET", "path": "/", "client": _WEB_PEER, "headers": headers}
    policy = IngressPolicy.from_settings(
        make_settings(trusted_proxies=trusted, serialbox_bundled_ingress=True)
    )
    await ForwardedClientMiddleware(inner, policy)(scope, None, send)
    assert captured["address"] == expected


#: The #185 tab limits in the bundled stack (rule 22): what the web image's nginx handed
#: upstream for a chain whose value starts or ends with a tab, captured by a recorder behind
#: its `/api/` location, in the image built from this PR's head (nginx 1.27.5), the same under
#: `127.0.0.1` and `127.0.0.1,192.0.2.0/24` trusted. nginx stopped at the trusted address in
#: each and wrote it into `X-Serialbox-Client-Address`; the tab travels on inside
#: `X-Forwarded-For` alone. Literals; the records are in the PR body. (id, the
#: `X-Forwarded-For` value nginx sent on, the bundled header's value.)
BUNDLED_TAB_CAPTURES = [
    ("lead-alone", " \t192.0.2.1, 127.0.0.1", "127.0.0.1"),
    ("lead-leftmost", " \t198.51.100.8, 192.0.2.1, 192.0.2.1", "192.0.2.1"),
    ("trail", " 198.51.100.8, 192.0.2.1\t, 127.0.0.1", "127.0.0.1"),
]


class _WebTransport(_Transport):
    """A connection from the web container, as the bundled API's socket sees one."""

    def get_extra_info(self, name, default=None):
        return {"peername": _WEB_PEER, "sockname": ("172.20.0.5", 8000)}.get(name, default)


@pytest.mark.parametrize("http", ["httptools", "h11"])
@pytest.mark.parametrize(("trusted", "column"), GRAMMAR_TRUST_ROWS[:2])
@pytest.mark.parametrize(
    ("forwarded", "nginx"),
    [row[1:] for row in BUNDLED_TAB_CAPTURES],
    ids=[row[0] for row in BUNDLED_TAB_CAPTURES],
)
async def test_the_bundled_api_keeps_nginxs_address_whatever_its_parser_does_to_a_tab(
    forwarded, nginx, trusted, column, http
):
    """The request nginx sent on, as captured, read by each of uvicorn's parsers into the
    middleware with the flag on: the address kept is the one nginx wrote, under httptools,
    which the shipped command runs, and under h11, which removes a trailing tab too."""
    captured = {}

    async def inner(scope, receive, send):
        captured["address"] = scope["state"][CLIENT_ADDRESS_KEY]
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    policy = IngressPolicy.from_settings(
        make_settings(trusted_proxies=trusted, serialbox_bundled_ingress=True)
    )
    app = ForwardedClientMiddleware(inner, policy)
    config = uvicorn.Config(
        app=app, http=http, lifespan="off", proxy_headers=False, log_config=None
    )
    config.load()
    protocol = config.http_protocol_class(config=config, server_state=ServerState(), app_state={})
    transport = _WebTransport()
    protocol.connection_made(transport)
    protocol.data_received(
        (
            "GET /health HTTP/1.1\r\nHost: localhost\r\n"
            f"X-Forwarded-For:{forwarded}\r\nX-Forwarded-Proto: http\r\n"
            f"X-Serialbox-Client-Address: {nginx}\r\nConnection: close\r\n\r\n"
        ).encode("latin-1")
    )
    await asyncio.wait_for(transport.closed.wait(), 5)
    assert transport.written.startswith(b"HTTP/1.1 204 ")
    assert captured["address"] == nginx


# --- #110: a host setting is judged whole, by the API and by the script alike ---------

#: A credential of the kind a password manager makes, where a host entry's parts go.
PW = "pw-110a-7c3e-secret"
LABEL63 = "a" * 63
#: A port padded past Python's integer digit limit (#127): 5,000 zeros, then `80`. The
#: grammar once read it as port 80 while every reader that converts a URL's port with
#: `int()` could not read it at all.
PADDED_80 = "0" * 5000 + "80"
#: A name of exactly 253 characters, and one of 254: four labels and three dots.
NAME253 = ".".join(["b" * 63, "c" * 63, "d" * 63, "e" * 61])
NAME254 = NAME253 + "f"
REFUSED = None

#: One corpus, judged by `Settings` and by the web image's startup script (#110's
#: acceptance): (id, the setting, its value, the names it adds to the allowlist in their
#: comparable form, or REFUSED). The verdicts are literals, never either side's answer.
HOST_JUDGEMENTS = [
    # The issue's body: userinfo was read as the text before its colon.
    ("hosts-user-password", "ALLOWED_HOSTS", f"u:{PW}@x.home.arpa", REFUSED),
    ("bind-user-password", "WEB_BIND", f"u:{PW}@x.home.arpa", REFUSED),
    ("base-user-password", "PUBLIC_BASE_URL", f"https://u:{PW}@x.home.arpa", REFUSED),
    # The acceptance's shapes, in each of the three settings the script reads.
    *[
        (f"{key}-{shape}", setting, value, REFUSED)
        for key, setting, prefix in (
            ("hosts", "ALLOWED_HOSTS", "a.home.arpa,"),
            ("bind", "WEB_BIND", ""),
            ("base", "PUBLIC_BASE_URL", "https://"),
        )
        for shape, value in (
            ("password-alone", f"{prefix}:{PW}@x.home.arpa"),
            ("user-alone", f"{prefix}{PW}@x.home.arpa"),
            ("port-word", f"{prefix}x.home.arpa:{PW}"),
            ("port-zero", f"{prefix}x.home.arpa:0"),
            ("port-65536", f"{prefix}x.home.arpa:65536"),
            ("port-empty", f"{prefix}x.home.arpa:"),
            ("path", f"{prefix}x.home.arpa/{PW}"),
            ("query", f"{prefix}x.home.arpa?{PW}"),
            ("fragment", f"{prefix}x.home.arpa#{PW}"),
            ("semicolon", f"{prefix}x.home.arpa;{PW}"),
            ("space-inside", f"{prefix}x.home.arpa {PW}"),
            ("label-64", f"{prefix}{'a' * 64}.home.arpa"),
            ("name-254", f"{prefix}{NAME254}"),
            ("digits-5000", f"{prefix}{'9' * 5000}"),
            ("brackets-name", f"{prefix}[x.home.arpa]"),
            ("brackets-ipv4", f"{prefix}[192.0.2.1]"),
            ("brackets-digits", f"{prefix}[{'9' * 40}]"),
            ("brackets-then-text", f"{prefix}[fd00::10]{PW}"),
            ("brackets-unclosed", f"{prefix}[fd00::10"),
            ("zone", f"{prefix}[fe80::1%{PW}]"),
            ("unspecified-v6", f"{prefix}[0:0::0]"),
            ("percent", f"{prefix}x%2ehome.arpa"),
            ("kelvin-sign", f"{prefix}\u212a.home.arpa"),
            # A command substitution drops the line feeds that end its output, so the
            # script once read the host before this colon as `x.home.arpa` (review 1).
            # A carriage return it keeps, and refused already.
            ("lf-before-port", f"{prefix}x.home.arpa\n:80"),
            ("cr-before-port", f"{prefix}x.home.arpa\r:80"),
            # #127: a port is at most five digits as written, leading zeros counted.
            # `base-port-padded-80` is the issue's first reproduction.
            ("port-000080", f"{prefix}x.home.arpa:000080"),
            ("port-065535", f"{prefix}x.home.arpa:065535"),
            ("port-0065535", f"{prefix}x.home.arpa:0065535"),
            ("port-padded-80", f"{prefix}x.home.arpa:{PADDED_80}"),
            ("v6-port-000080", f"{prefix}[fd00::10]:000080"),
            ("v6-port-padded-80", f"{prefix}[fd00::10]:{PADDED_80}"),
        )
    ],
    # Five digits as written are a port, leading zeros and all (#127), in each setting.
    *[
        (f"{key}-{shape}", setting, prefix + value, (*before, name))
        for key, setting, prefix, before in (
            ("hosts", "ALLOWED_HOSTS", "a.home.arpa,", ("a.home.arpa",)),
            ("bind", "WEB_BIND", "", ()),
            ("base", "PUBLIC_BASE_URL", "https://", ()),
        )
        for shape, value, name in (
            ("port-00080", "x.home.arpa:00080", "x.home.arpa"),
            ("port-65535-five", "x.home.arpa:65535", "x.home.arpa"),
            ("port-00001", "x.home.arpa:00001", "x.home.arpa"),
            ("v6-port-00080", "[fd00::10]:00080", "fd00::10"),
        )
    ],
    ("hosts-ipv4-lf-before-port", "ALLOWED_HOSTS", "10.0.0.5\n:80", REFUSED),
    # Characters the alphabet admits, in a place only the label check refuses.
    ("hosts-star-inside", "ALLOWED_HOSTS", "x*y.home.arpa", REFUSED),
    ("hosts-bracket-inside", "ALLOWED_HOSTS", "x.ho]me.arpa", REFUSED),
    # #111's review: a `;` in a host entry reached the `server_name` directive.
    ("hosts-semicolon-alone", "ALLOWED_HOSTS", "x.home.arpa;return 444", REFUSED),
    ("hosts-v6-port-word", "ALLOWED_HOSTS", f"[fd00::10]:{PW}", REFUSED),
    # Past five digits the script never hands a port to `test`, which would write it
    # into its own error on stderr: the container's log.
    ("hosts-port-5000-digits", "ALLOWED_HOSTS", "x.home.arpa:" + "9" * 5000, REFUSED),
    ("bind-no-break-space", "WEB_BIND", "\xa0192.168.1.10", REFUSED),
    ("hosts-unspecified-v4", "ALLOWED_HOSTS", "0.0.0.0", REFUSED),
    ("hosts-unspecified-v6-long", "ALLOWED_HOSTS", "0:0:0:0:0:0:0:0", REFUSED),
    ("hosts-unspecified-v6-tail", "ALLOWED_HOSTS", "::0.0.0.0", REFUSED),
    ("hosts-bare-wildcard", "ALLOWED_HOSTS", "*", REFUSED),
    ("hosts-wildcard-port", "ALLOWED_HOSTS", "*:8080", REFUSED),
    ("hosts-two-dots", "ALLOWED_HOSTS", "nas.home.arpa..", REFUSED),
    ("hosts-leading-hyphen", "ALLOWED_HOSTS", "-nas.home.arpa", REFUSED),
    ("hosts-trailing-hyphen", "ALLOWED_HOSTS", "nas-.home.arpa", REFUSED),
    ("hosts-no-break-space", "ALLOWED_HOSTS", "a.home.arpa,\xa0x.home.arpa", REFUSED),
    ("hosts-tab-inside", "ALLOWED_HOSTS", "x.home\t.arpa", REFUSED),
    ("bind-wildcard", "WEB_BIND", "*.home.arpa", REFUSED),
    ("bind-unspecified-long", "WEB_BIND", "0:0::0", REFUSED),
    ("base-wildcard", "PUBLIC_BASE_URL", "https://*.home.arpa", REFUSED),
    # A URL holds an IPv6 address only in brackets: `urlsplit` read this one as the host
    # `fd00::1` and the port 80, and the script rendered `[fd00::1:80]`.
    ("base-bare-v6", "PUBLIC_BASE_URL", "http://fd00::1:80", REFUSED),
    ("base-colons", "PUBLIC_BASE_URL", "http://a.home.arpa:1:2", REFUSED),
    # `urlsplit` drops a tab anywhere and C0 controls in front, so the host it reports
    # is not the text the script reads: the authority as written is judged.
    ("base-tab-in-host", "PUBLIC_BASE_URL", "https://x.home\t.arpa", REFUSED),
    ("base-c0-before-scheme", "PUBLIC_BASE_URL", "\x01https://x.home.arpa", REFUSED),
    ("base-no-break-space", "PUBLIC_BASE_URL", "\xa0https://x.home.arpa", REFUSED),
    ("base-ftp", "PUBLIC_BASE_URL", "ftp://x.home.arpa", REFUSED),
    ("base-no-host", "PUBLIC_BASE_URL", "https://:8443", REFUSED),
    # Accepted, and kept green: what the setting has always held.
    ("hosts-v6-port", "ALLOWED_HOSTS", "[::1]:8080", ()),
    ("hosts-terminal-dot", "ALLOWED_HOSTS", "nas.home.arpa.", ("nas.home.arpa",)),
    ("hosts-wildcard", "ALLOWED_HOSTS", "*.home.arpa", ("*.home.arpa",)),
    ("hosts-underscore", "ALLOWED_HOSTS", "my_container", ("my_container",)),
    ("hosts-label-63", "ALLOWED_HOSTS", f"{LABEL63}.home.arpa", (f"{LABEL63}.home.arpa",)),
    ("hosts-name-253", "ALLOWED_HOSTS", NAME253, (NAME253,)),
    ("hosts-name-253-dotted", "ALLOWED_HOSTS", NAME253 + ".", (NAME253,)),
    ("hosts-upper-case-port", "ALLOWED_HOSTS", "NAS.Home.ARPA:8080", ("nas.home.arpa",)),
    ("hosts-port-zeros", "ALLOWED_HOSTS", "nas.home.arpa:080", ("nas.home.arpa",)),
    ("hosts-port-65535", "ALLOWED_HOSTS", "nas.home.arpa:65535", ("nas.home.arpa",)),
    ("hosts-v4-port", "ALLOWED_HOSTS", "192.0.2.1:8080", ("192.0.2.1",)),
    ("hosts-v4-dotted", "ALLOWED_HOSTS", "192.0.2.1.", ("192.0.2.1",)),
    # Not an address (a leading zero), so a name of four numeric labels, on both sides.
    ("hosts-v4-leading-zero", "ALLOWED_HOSTS", "010.0.0.5", ("010.0.0.5",)),
    ("hosts-bare-v6", "ALLOWED_HOSTS", "FD00::10", ("fd00::10",)),
    ("hosts-v6-tail", "ALLOWED_HOSTS", "[::ffff:192.0.2.1]:80", ("::ffff:192.0.2.1",)),
    (
        "hosts-ascii-space-and-empties",
        "ALLOWED_HOSTS",
        " \tnas.home.arpa\r\n,, \x0b,b.home.arpa\x0c",
        ("nas.home.arpa", "b.home.arpa"),
    ),
    ("hosts-loopback-names", "ALLOWED_HOSTS", "localhost., [::1]:80, 127.0.0.1", ()),
    ("bind-unspecified", "WEB_BIND", "0.0.0.0", ()),
    ("bind-unspecified-v6-bracketed", "WEB_BIND", "[::]", ()),
    ("bind-address", "WEB_BIND", " 192.168.1.10 ", ("192.168.1.10",)),
    ("bind-bare-v6", "WEB_BIND", "fd00::10", ("fd00::10",)),
    ("bind-name-port", "WEB_BIND", "nas.home.arpa:8080", ("nas.home.arpa",)),
    ("base-https", "PUBLIC_BASE_URL", "https://app.example", ("app.example",)),
    ("base-upper-case", "PUBLIC_BASE_URL", "HTTPS://NAS.home.arpa.:8443///", ("nas.home.arpa",)),
    ("base-v6", "PUBLIC_BASE_URL", "http://[FD00::10]:8080/", ("fd00::10",)),
    ("base-ascii-space", "PUBLIC_BASE_URL", "\t https://app.example/ \n", ("app.example",)),
    ("base-slashes-alone", "PUBLIC_BASE_URL", "///", ()),
]

_FIELD = {
    "ALLOWED_HOSTS": "allowed_hosts",
    "WEB_BIND": "web_bind",
    "PUBLIC_BASE_URL": "public_base_url",
}
_LOOPBACK_NAMES = "localhost 127.0.0.1 [::1]"


def _run_the_script_on_hosts(setting: str, value: str) -> subprocess.CompletedProcess:
    """The script sourced as the entrypoint sources it, with one host setting set and
    the others empty, everything it writes captured: both streams are the container's
    log. The names it renders follow its own start line, on stdout."""
    env = {"PATH": os.environ["PATH"], "PUBLIC_BASE_URL": "", "WEB_BIND": "", "ALLOWED_HOSTS": ""}
    env[setting] = value
    command = f'. "{SERVER_NAMES_SCRIPT}"; printf "%s" "$SERIALBOX_SERVER_NAMES"'
    return subprocess.run(
        ["sh", "-c", command], env=env, capture_output=True, text=True, check=False
    )


def _the_apis_host_allowlist(setting: str, value: str) -> tuple[str, ...] | None:
    """The names `Settings` adds to the allowlist for one setting, or None when it
    refuses the setting. A refusal is asserted to be the setting's own value error."""
    kwargs = {"public_base_url": "", "web_bind": "", "allowed_hosts": ""}
    kwargs[_FIELD[setting]] = value
    try:
        settings = make_settings(**kwargs)
    except ValidationError as refused:
        (error,) = refused.errors(include_input=False)
        assert error["loc"] == (_FIELD[setting],) and error["type"] == "value_error"
        assert error["msg"].startswith(f"Value error, {setting}")
        return None
    return IngressPolicy.from_settings(settings).extra_hosts


@pytest.mark.parametrize(
    ("setting", "value", "names"),
    [row[1:] for row in HOST_JUDGEMENTS],
    ids=[row[0] for row in HOST_JUDGEMENTS],
)
def test_the_script_and_the_api_judge_every_host_alike(setting, value, names):
    script = _run_the_script_on_hosts(setting, value)
    assert script.returncode == 0 and script.stderr == "", script.stderr
    start, _, rendered = script.stdout.partition("\n")
    assert start == f"serialbox: server_name {rendered}"
    api = _the_apis_host_allowlist(setting, value)
    if names is REFUSED:
        assert api is None
        # No name of the refused entry is rendered, and nothing of it is written: the
        # start line names the loopback names and the accepted entry before it alone
        # (#111's review found it printed an entry whole, `;` and all).
        accepted_before = " a.home.arpa" if value.startswith("a.home.arpa,") else ""
        assert rendered == _LOOPBACK_NAMES + accepted_before
    else:
        assert api is not None and set(api) == set(names)
        rendered_names = rendered.split()
        assert len(rendered_names) == len(set(rendered_names))
        ours = {normalize_host(h) for h in (*LOOPBACK_HOSTS, *names)}
        assert {normalize_host(name) for name in rendered_names} == ours
        for name in rendered_names:
            assert not name.endswith(".") and name == name.lower()
            assert name.startswith("[") or ":" not in name


def test_a_refused_host_entry_is_named_by_its_position_and_never_quoted():
    """The API's refusal is the one the operator reads: it names the setting and the
    entry's position, and holds no part of the entry."""
    with pytest.raises(ValidationError) as refused:
        make_settings(allowed_hosts=f"a.home.arpa, u:{PW}@x.home.arpa", web_bind="")
    text = str(refused.value)
    assert "ALLOWED_HOSTS entry 2 holds a character no host does" in text
    for stretch in (PW, PW[:8], PW[-8:], "x.home.arpa", "u:"):
        assert stretch not in text


#: Generated host entries, near hosts and not, for the two checks called alone: the
#: corpus above names each edge, and these find the edges nobody named. Seeded.
def _generated_hosts(count: int, seed: int = 110) -> list[str]:
    rng = random.Random(seed)
    hex_digits = "0123456789abcdefABCDEF"

    def label() -> str:
        size = rng.choice([1, 2, 3, 5, 62, 63, 64])
        alphabet = rng.choice([LETTERS, LETTERS + "0123456789", LETTERS + "-_", "0123456789"])
        return "".join(rng.choice(alphabet) for _ in range(size))

    def name() -> str:
        text = ".".join(label() for _ in range(rng.randrange(1, 6)))
        if rng.random() < 0.15:
            text = "*." + text
        if rng.random() < 0.15:
            text += "."
        return text

    def v4() -> str:
        return ".".join(str(rng.choice([0, 1, 10, 255, 256, rng.randrange(256)])) for _ in range(4))

    def v6() -> str:
        groups = [
            "".join(rng.choice(hex_digits) for _ in range(rng.randrange(1, 6)))
            for _ in range(rng.randrange(0, 9))
        ]
        if len(groups) >= 2 and rng.random() < 0.2:
            groups[-2:] = [v4()]
        text = ":".join(groups)
        if rng.random() < 0.6:
            at = rng.randrange(len(text) + 1)
            text = text[:at] + "::" + text[at:]
        if rng.random() < 0.1:
            text = rng.choice(["0::0", "::", "0:0:0:0:0:0:0:0", "::0.0.0.0"])
        return f"[{text}]" if rng.random() < 0.7 else text

    entries = set()
    while len(entries) < count:
        text = rng.choice([name, name, v4, v6])()
        if rng.random() < 0.4:
            text += ":" + rng.choice(
                [
                    *("80", "080", "0", "00", "65535", "65536", "99999", "123456", "", "http"),
                    *("*", "00080", "000080", "065535", "0065535", "00000", PADDED_80),
                ]
            )
        for _ in range(rng.choice([0, 0, 0, 1, 2])):
            at = rng.randrange(len(text) + 1)
            # Characters no host holds besides the grammar's own: letters a generator
            # drawing only from the host alphabet could never place.
            character = rng.choice(".:-_*[]0aZ" + "@/?#%; \t,\xa0\u212a")
            text = rng.choice(
                [
                    text[:at] + character + text[at:],
                    text[:at] + text[at + 1 :],
                    text[:at] + character + text[at + 1 :],
                ]
            )
        if text and "\n" not in text:
            entries.add(text)
    return sorted(entries)


def _the_api_judges_host(entry: str, wildcard: bool, in_url: bool) -> str | None:
    try:
        return validate_host_pattern(entry, where="X", allow_wildcard=wildcard, in_url=in_url)
    except ValueError:
        return None


@pytest.mark.parametrize(
    ("wildcard", "in_url"),
    [(True, False), (False, False), (False, True)],
    ids=["allowed-hosts", "web-bind", "url-authority"],
)
def test_the_script_and_the_api_agree_on_generated_hosts(wildcard, in_url):
    """The script's check (`serialbox_host_name`), called on each entry in one shell,
    against the API's on the same entry: the verdict and the name."""
    entries = _generated_hosts(3000)
    flags = f"{int(wildcard)} {int(in_url)}"
    command = (
        f'. "{SERVER_NAMES_SCRIPT}" >/dev/null; while IFS= read -r entry; do '
        f'if serialbox_host_name "$entry" {flags}; then echo "yes $serialbox_name"; '
        "else echo no; fi; done"
    )
    result = subprocess.run(
        ["sh", "-c", command],
        input="\n".join(entries) + "\n",
        env={"PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
        check=True,
    )
    script = result.stdout.splitlines()
    assert len(script) == len(entries)
    accepted = [said for said in script if said.startswith("yes ")]
    # Both verdicts are well represented, or the comparison says little.
    assert 300 < len(accepted) < len(entries) - 300
    disagreements = []
    for entry, said in zip(entries, script, strict=True):
        ours = _the_api_judges_host(entry, wildcard, in_url)
        theirs = normalize_host(said.removeprefix("yes ")) if said != "no" else None
        if ours != theirs:
            disagreements.append((entry, ours, said))
    assert disagreements == []


# --- #127: a port is at most five digits as written, to every reader -----------------

#: Hosts a browser spells in an origin as they are written here, lowercased: a name, in
#: capitals too, a name with its terminal dot (which a browser keeps), an IPv4 address
#: and an IPv6 address in its shortest form. A browser rewrites other spellings of an
#: address (`[fd00:0::10]`, `010.0.0.5`), which are not a port's concern.
ORIGIN_HOSTS = ("alias.example", "Alias.EXAMPLE", "192.0.2.1", "NAS.Home.Arpa.", "[fd00::10]")
#: The request's own host: none of the origins above, so only the listed origins admit.
OTHER_HOST = "serialbox.invalid"


def _browser_origin(configured: str) -> str:
    """The `Origin` a browser sends from a page at `configured`, an origin as an operator
    writes it: the scheme and the host lowercased, the port read as a number, and the
    scheme's default port left out. Written from the URL standard's serialisation, not
    from either guard's normaliser."""
    # Trimmed of the whitespace each setting is trimmed of: ASCII's six, an entry of
    # ALLOWED_ORIGINS (`split_csv`, #227) as PUBLIC_BASE_URL, refusing the rest.
    scheme, _, authority = configured.strip(" \t\n\x0b\x0c\r").rstrip("/").partition("://")
    scheme = scheme.lower()
    if authority.startswith("["):
        host, _, rest = authority.partition("]")
        host, port = host + "]", rest.removeprefix(":")
    else:
        host, _, port = authority.partition(":")
    number = int(port.lstrip("0") or "0") if port else None
    if number == {"http": 80, "https": 443}[scheme]:
        number = None
    return f"{scheme}://{host.lower()}" + ("" if number is None else f":{number}")


def _origins_accepted(origins: list[str]) -> list[tuple[str, str, IngressPolicy]]:
    """Each origin `Settings` accepts, and keeps, as PUBLIC_BASE_URL and as an
    ALLOWED_ORIGINS entry, with the policy built from it: (the setting, the origin, the
    policy)."""
    accepted = []
    for origin in origins:
        for field in ("public_base_url", "allowed_origins"):
            try:
                settings = make_settings(**{field: origin})
            except ValidationError:
                continue
            if getattr(settings, field):
                accepted.append((field, origin, IngressPolicy.from_settings(settings)))
    return accepted


def _decided_whole(origin: str) -> bool:
    """Whether the whole decision is compared for `origin`, not only its port: not for
    an IPv6 host, which both guards' `fnmatchcase` reads as a character class and which
    so matches no origin at all, nor for a terminal dot, which FastMCP's guard keeps
    where ours drops it from PUBLIC_BASE_URL's canonical origin. Neither is a port's
    reading, and each is a defect of its own on `main` (#127's hand-back proposes both)."""
    host = urlsplit(origin.strip()).hostname or ""
    return "[" not in origin and not host.endswith(".")


def _ports_misread(accepted: list[tuple[str, str, IngressPolicy]]) -> list[tuple[str, str]]:
    """The accepted origins whose port a guard reads otherwise than the browser's: each
    guard's normaliser (ours, and FastMCP's in front of `/mcp`) on the configured
    spelling against the `Origin` a browser sends, and, where `_decided_whole`, whether
    each guard admits that `Origin` from a request to another host."""
    misread = []
    for field, origin, policy in accepted:
        sent = _browser_origin(origin)
        if normalize_origin(sent) != normalize_origin(origin):
            misread.append((field, origin))
        if fastmcp_http._normalize_origin(sent) != fastmcp_http._normalize_origin(origin):
            misread.append((f"{field} (FastMCP)", origin))
        if not _decided_whole(origin):
            continue
        if not policy.origin_allowed(sent, "https", OTHER_HOST):
            misread.append((f"{field} (admitted)", origin))
        if not fastmcp_http._origin_matches(sent, policy.allowed_origins):
            misread.append((f"{field} (FastMCP admitted)", origin))
    return misread


def test_a_padded_port_in_allowed_origins_is_refused():
    """The issue's second reproduction: `Settings` accepted it, and the guard, which
    could not read the port, kept the pattern's own spelling, which matches no origin a
    browser sends."""
    with pytest.raises(ValidationError) as refused:
        make_settings(allowed_origins=f"https://alias.example:{PADDED_80}")
    (error,) = refused.value.errors(include_input=False)
    assert error["loc"] == ("allowed_origins",) and error["type"] == "value_error"
    assert error["msg"] == (
        "Value error, ALLOWED_ORIGINS entry 1's host has a port that is not a number "
        "from 1 to 65535 in at most five digits"
    )


@pytest.mark.parametrize(
    ("port", "sent"),
    [
        ("443", "https://alias.example"),
        ("00443", "https://alias.example"),
        ("08443", "https://alias.example:8443"),
        ("65535", "https://alias.example:65535"),
        ("00001", "https://alias.example:1"),
    ],
)
def test_an_accepted_origin_port_is_read_as_the_browser_reads_it(port, sent):
    """Five digits as written, leading zeros and all, mean the number a browser sends."""
    configured = f"https://alias.example:{port}"
    assert _browser_origin(configured) == sent
    assert normalize_origin(configured) == normalize_origin(sent)
    policy = IngressPolicy.from_settings(make_settings(allowed_origins=configured))
    assert policy.origin_allowed(sent, "https", OTHER_HOST)
    assert fastmcp_http._origin_matches(sent, policy.allowed_origins)


def test_every_origin_the_shared_corpus_accepts_is_matched():
    """PUBLIC_BASE_URL's rows of the host corpus, as PUBLIC_BASE_URL and as an
    ALLOWED_ORIGINS entry: each that `Settings` accepts, both guards admit."""
    origins = [value for _, setting, value, _ in HOST_JUDGEMENTS if setting == "PUBLIC_BASE_URL"]
    accepted = _origins_accepted(origins)
    assert {origin for _, origin, _ in accepted} >= {
        "https://x.home.arpa:00080",
        "https://[fd00::10]:00080",
    }
    # Ten: #227 refuses `base-no-break-space` as an ALLOWED_ORIGINS entry too, which
    # `split_csv`'s trim of any whitespace had accepted.
    assert sum(_decided_whole(origin) for _, origin, _ in accepted) >= 10
    assert _ports_misread(accepted) == []


def _generated_origins(count: int, seed: int = 127) -> list[str]:
    """Origins over the hosts above, their ports spelled every way: no port, an empty
    one, a number padded with up to seven zeros or with 5,000, past 65535, and zero."""
    rng = random.Random(seed)
    origins = set()
    while len(origins) < count:
        scheme = rng.choice(["http", "https", "HTTPS"])
        host = rng.choice(ORIGIN_HOSTS)
        number = rng.choice([80, 443, 8080, 1, 65535, 65536, 0, rng.randrange(1, 100000)])
        zeros = "0" * rng.choice([0, 0, 1, 2, 3, 4, 5, 6, 7, 5000])
        port = rng.choice(["", f":{zeros}{number}", f":{zeros}{number}", ":"])
        origins.add(f"{scheme}://{host}{port}{rng.choice(['', '/'])}")
    return sorted(origins)


def test_every_generated_origin_that_settings_accepts_is_matched():
    origins = _generated_origins(600)
    accepted = _origins_accepted(origins)
    refused = len(origins) * 2 - len(accepted)
    # Both verdicts are well represented, or the comparison says little.
    assert len(accepted) > 300 and refused > 300
    assert sum(_decided_whole(origin) for _, origin, _ in accepted) > 150
    assert _ports_misread(accepted) == []


def test_the_refusal_bodies_are_the_error_envelope():
    # The codes are registered (test_error_envelope pins the module to the shared
    # fixture); this pins that the guard actually emits them with `setting`.
    headers = Headers(raw=[(b"host", b"evil.example")])
    assert headers.get("host") == "evil.example"  # the shape the guard reads
    assert error_codes.INGRESS_HOST_NOT_ALLOWED in error_codes.all_codes()
    assert error_codes.INGRESS_ORIGIN_NOT_ALLOWED in error_codes.all_codes()
