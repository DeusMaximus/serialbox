"""What the process's other loggers keep (rule 20's "The process's other loggers"; #69).

A log record is something the server keeps, so it holds only text the server owns. #64
swept the loggers the process installs and found two channels that kept the caller's
text through a library's own diagnostic; #69 closes both:

- **The HTTP clients' request record** (`httpx`, `httpx2`) named every URL it fetched,
  and the CIMD fetch fetches a URL the caller chose: an unauthenticated caller's client
  ID, and the key set that client's document names. The record now names a URL only
  when the server named it (the configured issuer's discovery document and the
  endpoints that document names).
- **An unexpected exception's message**, which a database error writes with its
  statement's parameters: `uvicorn.error`, `asyncio`, `concurrent.futures` and the app's
  own loggers now keep its frames and type.

The CIMD rows drive FastMCP's real `CIMDFetcher → ssrf_safe_fetch_response → httpx2`
path, replacing only DNS validation (a pinned documentation address) and the transport.
The route's exception runs under a real uvicorn, whose error log is absent under
`ASGITransport`. The rest drive each logger's own record through the record factory.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import gc
import json
import logging
import os
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import httpx2
import pytest
from fastmcp.server.auth import ssrf
from joserfc.jwk import RSAKey
from sqlalchemy.exc import DBAPIError, StatementError

from app.db import get_engine, get_sessionmaker
from app.log_hygiene import PrivateLogRecords
from app.models import PersonalAccessToken
from tests.oidc_fake import FakeIdp
from tests.test_mcp_oauth import CIMD_CB, _bind_administrator, _pkce, authorize, oauth_app
from tests.test_mcp_oauth_clients import ASSERTION_TYPE, TOKEN_URL, assertion, browser_leg

pytestmark = pytest.mark.anyio

#: The caller's text in every row: a value no record the server keeps may hold.
PLACEHOLDER = "placeholder-credential-value"

#: A CIMD client whose client ID, and whose key set, sit under a path holding the
#: caller's text (the reproduction's shape, from PR #66's round).
CLIENT_ID = f"https://client.example/{PLACEHOLDER}/client.json"
JWKS_URI = f"https://client.example/{PLACEHOLDER}/jwks.json"

#: The address the pinned DNS answers: a documentation address (RFC 5737).
PINNED_ADDRESS = "203.0.113.1"

#: The loggers rule 20 says write nothing of a request, and the SDK's client logger.
QUIET_LOGGERS = (
    "authlib",
    "asyncpg",
    "griffe",
    "key_value",
    "dotenv",
    "watchfiles",
    "opentelemetry",
    "mcp.client",
)

#: What the HTTP clients' record says for a URL the server did not name. Literals.
WITHHELD_FETCH = 'HTTP Request: GET <omitted> "HTTP/1.1 200 OK"'
#: The provider's discovery document, fetched by the app's own `httpx`: a URL the
#: configuration names, kept as named.
DISCOVERY_FETCH = (
    'HTTP Request: GET https://idp.test/.well-known/openid-configuration "HTTP/1.1 200 OK"'
)
JWKS_FETCH = 'HTTP Request: GET https://idp.test/jwks "HTTP/1.1 200 OK"'


@contextmanager
def everything_logged():
    """Every record any logger writes while the block runs, at every level, formatted as
    a handler would write it (its exception included). The root logger is opened to
    DEBUG, so a library's diagnostic that the shipped levels would drop is written
    too, and FastMCP's own logger, which does not propagate, is collected beside it.
    SQLAlchemy's stays at WARNING: rule 20 says it writes statements only at INFO,
    which nothing here sets (`test_sqlalchemy_writes_no_statement_and_hides_parameters`)."""
    lines: list[str] = []

    class Collect(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            lines.append(logging.Formatter("%(name)s %(message)s").format(record))

    handler = Collect(logging.NOTSET)
    root, fastmcp, sqlalchemy = (logging.getLogger(n) for n in ("", "fastmcp", "sqlalchemy"))
    saved = [(logger, logger.level) for logger in (root, fastmcp, sqlalchemy)]
    # The suite's migrations run alembic's `fileConfig`, which disables every logger
    # that existed then; the process uvicorn runs never calls it.
    disabled = [
        logger
        for logger in logging.root.manager.loggerDict.values()
        if isinstance(logger, logging.Logger) and logger.disabled
    ]
    for logger in disabled:
        logger.disabled = False
    root.setLevel(logging.DEBUG)
    fastmcp.setLevel(logging.DEBUG)
    sqlalchemy.setLevel(logging.WARNING)
    root.addHandler(handler)
    fastmcp.addHandler(handler)
    try:
        yield lines
    finally:
        root.removeHandler(handler)
        fastmcp.removeHandler(handler)
        for logger, level in saved:
            logger.setLevel(level)
        for logger in disabled:
            logger.disabled = True


def _keeps_nothing_of_the_caller(lines: list[str]) -> None:
    echoed = [line for line in lines if PLACEHOLDER in line]
    assert not echoed, echoed[:3]


def _record(name: str, msg: str, args: tuple = (), exc_info=None) -> logging.LogRecord:
    factory = PrivateLogRecords(logging.LogRecord)
    return factory(name, logging.ERROR, __file__, 1, msg, args, exc_info, "probe")


def _raised(message: str):
    """A chained exception, each link's message holding `message`."""
    try:
        try:
            raise KeyError(message)
        except KeyError as inner:
            raise ValueError(f"wrapped {message}") from inner
    except ValueError as exc:
        return type(exc), exc, exc.__traceback__


def _assert_frames_and_types_only(line: str, *types: str) -> None:
    assert PLACEHOLDER not in line, line
    assert "Traceback (most recent call last):" in line, line
    for kind in types:
        assert f"{kind}: <omitted>" in line, line


# --- the HTTP clients' request record ----------------------------------------------------


@pytest.fixture
def pinned_cimd(monkeypatch):
    """FastMCP's SSRF-safe fetch with DNS answering `PINNED_ADDRESS` and the transport
    serving the client's document and key set: every other part of the fetch is the
    one production runs, `httpx2`'s request record included."""
    key = RSAKey.generate_key(2048, parameters={"kid": "client-key"})
    documents = {"client.json": None, "jwks.json": {"keys": [key.as_dict(private=False)]}}
    fetched: list[str] = []

    def serve(request: httpx2.Request) -> httpx2.Response:
        fetched.append(str(request.url))
        assert request.url.host == PINNED_ADDRESS, request.url
        body = documents[request.url.path.rsplit("/", 1)[-1]]
        return httpx2.Response(
            200, headers={"content-type": "application/json"}, content=json.dumps(body)
        )

    real_client = httpx2.AsyncClient

    class PinnedTransport(real_client):
        def __init__(self, *args, **kwargs):
            kwargs.setdefault("transport", httpx2.MockTransport(serve))
            if kwargs["transport"] is None:
                kwargs["transport"] = httpx2.MockTransport(serve)
            super().__init__(*args, **kwargs)

    async def resolve(hostname: str, port: int = 443) -> list[str]:
        assert hostname == "client.example", hostname
        return [PINNED_ADDRESS]

    monkeypatch.setattr(ssrf, "resolve_hostname", resolve)
    monkeypatch.setattr(ssrf, "is_ip_allowed", lambda ip: ip == PINNED_ADDRESS)
    monkeypatch.setattr(httpx2, "AsyncClient", PinnedTransport)

    def document(**overrides) -> None:
        documents["client.json"] = {
            "client_id": CLIENT_ID,
            "client_name": "Some web client",
            "redirect_uris": [CIMD_CB],
            "token_endpoint_auth_method": "none",
            "grant_types": ["authorization_code", "refresh_token"],
            "scope": "openid",
            **overrides,
        }

    document()
    return document, key, fetched


async def test_the_cimd_fetch_keeps_no_url_the_caller_chose(pinned_cimd):
    """The reproduction: `/mcp/authorize` in OIDC mode with a client ID holding the
    caller's text answers 302, and no record any logger writes holds it. `httpx2`'s
    record still says a GET was answered 200; the provider's own fetches, at URLs the
    configuration and its discovery document name, are kept as named."""
    _document, _key, fetched = pinned_cimd
    with everything_logged() as lines:
        async with oauth_app(FakeIdp()) as (_, client):
            _verifier, challenge = _pkce()
            started = await authorize(client, CLIENT_ID, CIMD_CB, challenge=challenge)
    assert started.status_code == 302, started.text
    assert fetched == [f"https://{PINNED_ADDRESS}/{PLACEHOLDER}/client.json"]
    server = [line for line in lines if line.startswith(("httpx2 ", "httpx "))]
    assert f"httpx2 {WITHHELD_FETCH}" in server, server
    assert f"httpx {DISCOVERY_FETCH}" in server and f"httpx {JWKS_FETCH}" in server, server
    _keeps_nothing_of_the_caller(lines)


async def test_the_cimd_key_set_fetch_keeps_no_url_the_caller_chose(pinned_cimd):
    """The document's `jwks_uri`, fetched for `private_key_jwt` through the same seam:
    the client links with an assertion its key set verifies, and neither fetch keeps
    the caller's text."""
    document, key, fetched = pinned_cimd
    document(token_endpoint_auth_method="private_key_jwt", jwks_uri=JWKS_URI)
    fake = FakeIdp()
    await _bind_administrator()
    with everything_logged() as lines:
        async with oauth_app(fake) as (_, client):
            code, verifier = await browser_leg(client, fake, CLIENT_ID, CIMD_CB)
            exchanged = await client.post(
                "/mcp/token",
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": CIMD_CB,
                    "client_id": CLIENT_ID,
                    "code_verifier": verifier,
                    "client_assertion_type": ASSERTION_TYPE,
                    "client_assertion": assertion(key, CLIENT_ID, TOKEN_URL),
                },
            )
    assert exchanged.status_code == 200, exchanged.text
    assert f"https://{PINNED_ADDRESS}/{PLACEHOLDER}/jwks.json" in fetched, fetched
    withheld = [line for line in lines if line == f"httpx2 {WITHHELD_FETCH}"]
    assert len(withheld) == len(fetched) >= 2, (withheld, fetched)
    _keeps_nothing_of_the_caller(lines)
    # Rule 20: the loggers it says write nothing of a request wrote nothing at all over
    # a whole link (authlib's error class, the state store and the pool run in it), and
    # the SDK's client logger, in no server path, wrote nothing either.
    quiet = [line for line in lines if line.split(" ", 1)[0].startswith(QUIET_LOGGERS)]
    assert not quiet, quiet[:3]


#: (URL as the client logs it, kept). Literals: the discovery document of a configured
#: issuer is kept as `httpx` spells it; the same origin at another path, another query,
#: or another scheme is not (the CIMD client ID may sit on the issuer's own host).
NAMED = "https://idp.named.test/.well-known/openid-configuration"
URLS = [
    (NAMED, True),
    (httpx.URL(NAMED), True),
    (httpx2.URL(NAMED), True),
    (f"https://idp.named.test/{PLACEHOLDER}/client.json", False),
    (f"{NAMED}?{PLACEHOLDER}=1", False),
    ("http://idp.named.test/.well-known/openid-configuration", False),
    (f"https://{PLACEHOLDER}.test/.well-known/openid-configuration", False),
    ("", False),
    (None, False),
]


def _provider(issuer: str) -> None:
    """A provider for `issuer`, built as the app builds one: the server's own call that
    names the issuer's discovery document."""
    from app.services.oidc import OidcProvider

    OidcProvider(
        issuer=issuer,
        client_id="c",
        client_secret="s",
        public_base_url="https://serialbox.example",
    )


@pytest.mark.parametrize("logger", ["httpx", "httpx2"])
@pytest.mark.parametrize(("url", "kept"), URLS)
def test_a_request_record_names_only_a_url_the_server_named(logger, url, kept):
    _provider("https://idp.named.test")
    record = _record(logger, 'HTTP Request: %s %s "%s %d %s"', ("POST", url, "HTTP/1.1", 200, "OK"))
    expected = NAMED if kept else "<omitted>"
    assert record.getMessage() == f'HTTP Request: POST {expected} "HTTP/1.1 200 OK"'


@pytest.mark.parametrize("logger", ["httpx", "httpx2"])
def test_a_request_record_keeps_the_server_s_words_for_what_the_other_end_sent(logger):
    """The other end of a CIMD fetch is the caller's choice too: its reason phrase is
    replaced by the status's standard one, a protocol version that is not one is
    withheld, and a method is named as a declared verb."""
    record = _record(
        logger,
        'HTTP Request: %s %s "%s %d %s"',
        (f"GET{PLACEHOLDER}", CLIENT_ID, f"HTTP/{PLACEHOLDER}", 404, PLACEHOLDER),
    )
    assert record.getMessage() == 'HTTP Request: undeclared <omitted> "<omitted> 404 Not Found"'
    unknown = _record(logger, 'HTTP Request: %s %s "%s %d %s"', ("GET", "", "HTTP/2", 599, "x"))
    assert unknown.getMessage() == 'HTTP Request: GET <omitted> "HTTP/2 599 "'


@pytest.mark.parametrize(
    ("logger", "msg", "args"),
    [
        ("httpx", f"Redirecting to {PLACEHOLDER}", ()),
        ("httpx2", "HTTP Request: %s %s", ("GET", CLIENT_ID)),
        ("httpx", 'HTTP Request: %s %s "%s %d %s"', ("GET", CLIENT_ID, "HTTP/1.1", "200", "OK")),
        ("httpx._client", "%s", (PLACEHOLDER,)),
        ("httpcore.connection", f"connect_tcp.started host='{PLACEHOLDER}' port=443", ()),
        ("httpcore2.http11", "send_request_headers.started request=%r", (PLACEHOLDER,)),
    ],
)
def test_any_other_http_client_record_keeps_its_place_and_not_its_words(logger, msg, args):
    record = _record(logger, msg, args)
    assert record.getMessage() == (
        f"Library diagnostic at {logger}.probe:1; its words are withheld (rule 20)"
    )


# --- an unexpected exception ---------------------------------------------------------------


@pytest.mark.parametrize(
    "logger",
    [
        "uvicorn.error",
        "serialbox",
        "serialbox.audit",
        "asyncio",
        "concurrent.futures",
        # The HTTP clients and their transports, each by the logger it writes under: no
        # version in the lock writes an exception on one today (the orchestrator's mutants
        # on PR #77 found them claimed and not driven).
        "httpx",
        "httpx2",
        "httpcore.connection",
        "httpcore2.http11",
    ],
)
def test_an_exception_keeps_its_frames_and_types_only(logger):
    record = _record(logger, "Exception in ASGI application\n", (), _raised(PLACEHOLDER))
    line = logging.Formatter().format(record)
    _assert_frames_and_types_only(line, "builtins.KeyError", "builtins.ValueError")
    assert "_raised" in line, line


def test_a_logger_beside_them_keeps_its_exception_as_written():
    """The control: the policy is by logger, so a logger it doesn't name (a test's own)
    formats its exception as the logging module does."""
    record = _record("tests.probe", "failed", (), _raised(PLACEHOLDER))
    assert f"ValueError: wrapped {PLACEHOLDER}" in logging.Formatter().format(record)


async def test_a_database_error_keeps_no_parameter_in_its_record(admin):
    """The traceback the expiry reproduction wrote (#69): a statement whose parameters
    hold the caller's text fails at the driver. Its message names the parameters it
    could not encode; the record `uvicorn.error` writes for it keeps frames and types,
    and the engine leaves SQLAlchemy's parameter list out of the message (`hide_parameters`);
    the driver's own message beneath it still quotes the value it could not encode."""
    # The last instant Python holds, an hour west of UTC: past year 9999 in UTC.
    unholdable = datetime.max.replace(tzinfo=timezone(-timedelta(hours=1)))
    async with get_sessionmaker()() as session:
        session.add(
            PersonalAccessToken(
                principal_id=admin.principal_id,
                token_prefix="0123456789ab",
                secret_hash="x" * 64,
                name=PLACEHOLDER,
                scopes="read",
                expires_at=unholdable,
            )
        )
        with pytest.raises((DBAPIError, StatementError)) as failed:
            await session.flush()
        await session.rollback()
    assert PLACEHOLDER not in str(failed.value)
    exc = failed.value
    record = _record(
        "uvicorn.error", "Exception in ASGI application\n", (), (type(exc), exc, exc.__traceback__)
    )
    line = logging.Formatter().format(record)
    assert "Traceback (most recent call last):" in line
    # asyncpg's own message quotes the value it could not encode, as its repr.
    assert ": <omitted>" in line and "datetime.datetime(" not in line, line
    assert PLACEHOLDER not in line, line


async def test_the_expiry_reproduction_keeps_nothing_of_the_caller(http_client, admin):
    """The reproduction from PR #66's round, end to end: the caller's name beside an
    expiry UTC can't hold is a 422 naming the field, and no record any logger writes
    holds the name. On `main` at the branch's base it was a 500 whose traceback quoted
    both."""
    with everything_logged() as lines:
        resp = await http_client.post(
            "/auth/tokens",
            json={
                "name": PLACEHOLDER,
                "scopes": ["read"],
                "expires_at": "9999-12-31T23:59:59-01:00",
            },
        )
    assert resp.status_code == 422, resp.text
    assert resp.json()["params"] == {"field": "expires_at"}
    _keeps_nothing_of_the_caller(lines)


def test_sqlalchemy_writes_no_statement_and_hides_parameters():
    """Rule 20: SQLAlchemy writes statements and their parameters only at INFO, which
    nothing here sets, and the engine leaves its parameter list out of an error. The
    driver's own message can still quote a value: the database error's test drives that."""
    import app.main  # noqa: F401  (the process as uvicorn imports it)

    assert not logging.getLogger("sqlalchemy.engine").isEnabledFor(logging.INFO)
    assert get_engine().sync_engine.hide_parameters is True


def test_asyncio_keeps_its_sentence_and_not_the_context_it_appends():
    """A task that raised and was never awaited: asyncio's record is its sentence and
    the context it appends, the task's repr, which names the exception's message.
    The sentence is kept; the context is not, and the exception keeps frames and type."""
    loop = asyncio.new_event_loop()
    try:
        with everything_logged() as lines:

            async def fails():
                raise ValueError(PLACEHOLDER)

            task = loop.create_task(fails())
            loop.run_until_complete(asyncio.sleep(0))
            del task
            gc.collect()

            def callback(value):
                raise ValueError(value)

            loop.call_soon(callback, PLACEHOLDER)
            loop.run_until_complete(asyncio.sleep(0))
    finally:
        loop.close()
    records = [line for line in lines if line.startswith("asyncio ")]
    assert records[0].startswith("asyncio Task exception was never retrieved\nTraceback"), records
    _assert_frames_and_types_only(records[0], "builtins.ValueError")
    assert records[1].startswith(
        "asyncio Library diagnostic at asyncio.default_exception_handler:"
    ), records
    _assert_frames_and_types_only(records[1], "builtins.ValueError")
    _keeps_nothing_of_the_caller(lines)


def test_concurrent_futures_keeps_its_sentence_and_withholds_the_future():
    future: concurrent.futures.Future = concurrent.futures.Future()

    def callback(_done):
        raise ValueError(PLACEHOLDER)

    future.add_done_callback(callback)
    with everything_logged() as lines:
        future.set_result(PLACEHOLDER)
    records = [line for line in lines if line.startswith("concurrent.futures ")]
    assert len(records) == 1, lines
    assert records[0].startswith("concurrent.futures exception calling callback for '<omitted>'")
    _assert_frames_and_types_only(records[0], "builtins.ValueError")
    unregistered = _record(
        "concurrent.futures", "Future %s in unexpected state: %s", (PLACEHOLDER, PLACEHOLDER)
    )
    assert unregistered.getMessage() == (
        "Library diagnostic at concurrent.futures.probe:1; its words are withheld (rule 20)"
    )


def test_the_app_s_own_records_keep_their_sentences():
    """The app's own loggers write the server's sentences: their words stay, and only an
    exception changes."""
    try:
        raise RuntimeError(PLACEHOLDER)
    except RuntimeError as exc:
        record = _record(
            "serialbox.audit",
            "audit retention pass failed; next in %ss",
            (60,),
            (type(exc), exc, exc.__traceback__),
        )
    line = logging.Formatter().format(record)
    assert line.startswith("audit retention pass failed; next in 60s\nTraceback"), line
    _assert_frames_and_types_only(line, "builtins.RuntimeError")


#: The real server's route raises this: a message holding the caller's text.
ROUTE_SCRIPT = """
import socket, sys, uvicorn
import app.main as main

async def healthz():
    raise RuntimeError("route failed for " + sys.argv[3])

main.healthz = healthz
sock = socket.socket(fileno=int(sys.argv[1]))
uvicorn.Server(uvicorn.Config(main.create_app(authorization=True), http=sys.argv[2],
    proxy_headers=False, workers=1)).run(sockets=[sock])
"""


@pytest.mark.parametrize("protocol", ["h11", "httptools"])
def test_a_route_s_unexpected_exception_keeps_its_frames_and_type(tmp_path, protocol):
    """Under a real uvicorn, both shipped parsers: a route that raises with the caller's
    text in its message is a 500, and `uvicorn.error`'s "Exception in ASGI application"
    keeps the traceback's frames (the route's own among them) and the type, never the
    message."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    logfile = tmp_path / "uvicorn.log"
    with logfile.open("w") as output:
        process = subprocess.Popen(
            [sys.executable, "-c", ROUTE_SCRIPT, str(listener.fileno()), protocol, PLACEHOLDER],
            pass_fds=(listener.fileno(),),
            stdout=output,
            stderr=subprocess.STDOUT,
            env={**os.environ, "AUTH_MODE": "local"},
            cwd=Path(__file__).resolve().parents[1],
        )
    listener.close()

    def status() -> int:
        with socket.create_connection(("127.0.0.1", port), timeout=2) as conn:
            conn.sendall(b"GET /healthz HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
            return int(conn.recv(65536).split(b" ", 2)[1])

    try:
        deadline = time.monotonic() + 20
        while True:
            assert process.poll() is None, logfile.read_text()
            try:
                answered = status()
                break
            except OSError:
                pass
            assert time.monotonic() < deadline, logfile.read_text()
            time.sleep(0.05)
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    logged = logfile.read_text()
    assert answered == 500, logged
    assert "Exception in ASGI application" in logged, logged
    assert "builtins.RuntimeError: <omitted>" in logged, logged
    # The route's own frame: the script runs from `-c`, so its frames have no source line.
    assert ", in healthz\n" in logged, logged
    assert PLACEHOLDER not in logged, logged


def test_the_kept_url_list_is_the_server_s():
    """Nothing but the server's own calls names a URL: the provider names its discovery
    document when built, and the endpoints that document names only once it has read
    it (`test_the_cimd_fetch_keeps_no_url_the_caller_chose` reads one)."""
    _provider("https://idp.built.test")
    record = _record(
        "httpx",
        'HTTP Request: %s %s "%s %d %s"',
        ("GET", "https://idp.built.test/.well-known/openid-configuration", "HTTP/1.1", 200, "OK"),
    )
    assert "https://idp.built.test/.well-known/openid-configuration" in record.getMessage()
    unread = _record(
        "httpx",
        'HTTP Request: %s %s "%s %d %s"',
        ("GET", "https://idp.built.test/jwks", "HTTP/1.1", 200, "OK"),
    )
    assert "<omitted>" in unread.getMessage()
