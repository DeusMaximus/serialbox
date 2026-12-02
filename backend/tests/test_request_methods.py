"""A kept record names a request's method only when it is a verb the server declares
(#65; rule 20: what the server keeps holds only text the server owns).

A request's method is text the caller chooses. Three kept records named it as sent:
the ingress refusal's `security_event.detail`, uvicorn's access record and nginx's
access line. Each now names a declared verb in the server's own spelling and says
`undeclared` for anything else. This file holds the first two in process; the real
uvicorn under both parsers is `tests/test_access_logging.py`, the nginx template's
generated map is `tests/test_ingress_generation.py`, and nginx itself is the packaged
stack's (`ingress_matrix.py`'s method probe, scanned by CI's Integration job).

Axes, per the checklist:

- **Values of the method:** a declared safe verb, a declared unsafe verb, a lower-case
  spelling of a declared verb (methods are case-sensitive, and no route answers `get`),
  short upper-case verbs no route declares (`PUT`, which HTTP defines, and `BREW`, which
  nothing does), an undeclared token carrying a marker, the empty method, one far longer than
  `detail`'s 500 characters, one holding a NUL byte (which Postgres text cannot store),
  and, at the log record only, a value that is not a string at all.
- **Writers:** the ingress refusal's row, under both refusals it writes (a hostile Host
  and a hostile Origin), and uvicorn's access record.
- **The row is always written:** each value commits exactly one row, whose `detail` is
  the whole sentence, the setting included.

The expectations are literals, never read from the code under test, so this file
imports on a tree without the fix and its reds there are the negative control.
"""

from __future__ import annotations

import logging

import pytest
from sqlalchemy import select

from app.config import Settings
from app.db import get_sessionmaker
from app.main import create_app
from app.models import SecurityEvent
from app.services import audit

MARKER = "CALLERMETHODMARKER"
OUTSIDE_PEER = ("198.51.100.7", 40000)

#: (the method as sent, what a kept record names). Literals.
METHODS = [
    pytest.param("GET", "GET", id="declared-safe"),
    pytest.param("PATCH", "PATCH", id="declared-unsafe"),
    pytest.param("get", "undeclared", id="lower-case-declared"),
    # Short upper-case verbs no route declares, the realistic case: one HTTP defines,
    # one nothing does.
    pytest.param("PUT", "undeclared", id="undeclared-standard-verb"),
    pytest.param("BREW", "undeclared", id="undeclared-short-token"),
    pytest.param("FROB" + MARKER, "undeclared", id="undeclared-token"),
    pytest.param("", "undeclared", id="empty"),
    pytest.param(MARKER * 40, "undeclared", id="overlong"),
    pytest.param("GET\x00" + MARKER, "undeclared", id="nul-byte"),
]


async def _send(app, method: str, headers: list[tuple[bytes, bytes]]) -> int:
    """One request straight into the app's ASGI callable, so the method reaches the
    scope exactly as given: an HTTP client upper-cases it, and neither shipped parser
    admits an empty one."""
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": "/settings",
        "raw_path": b"/settings",
        "root_path": "",
        "query_string": b"",
        "headers": headers,
        "client": OUTSIDE_PEER,
        "server": ("127.0.0.1", 8000),
        "state": {},
    }
    sent: list[dict] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    await app(scope, receive, send)
    return next(m["status"] for m in sent if m["type"] == "http.response.start")


async def _rows() -> list[SecurityEvent]:
    async with get_sessionmaker()() as session:
        result = await session.execute(
            select(SecurityEvent).where(
                SecurityEvent.event_type.in_((audit.HOST_REJECTED, audit.ORIGIN_REJECTED))
            )
        )
        return list(result.scalars().all())


# --- the ingress refusal's row ----------------------------------------------------


@pytest.mark.parametrize("method,kept", METHODS)
@pytest.mark.parametrize(
    "refusal,headers,status,setting",
    [
        pytest.param(
            audit.HOST_REJECTED,
            [(b"host", b"evil.example")],
            421,
            "ALLOWED_HOSTS",
            id="hostile-host",
        ),
        pytest.param(
            audit.ORIGIN_REJECTED,
            [(b"host", b"localhost"), (b"origin", b"https://evil.example")],
            403,
            "ALLOWED_ORIGINS",
            id="hostile-origin",
        ),
    ],
)
async def test_the_ingress_refusal_row_names_only_a_declared_method(
    method, kept, refusal, headers, status, setting
):
    app = create_app(Settings(), authorization=True)
    async with app.router.lifespan_context(app):
        answered = await _send(app, method, headers)
    rows = await _rows()
    if refusal == audit.ORIGIN_REJECTED and method in ("GET",):
        # The Origin rule judges unsafe methods only: a safe GET is not refused, and no
        # row is written. Everything else here, undeclared methods included, is unsafe.
        assert answered != 403
        assert rows == []
        return
    assert answered == status
    # Exactly one row, written whatever the method was, and its whole sentence fits.
    assert [(row.event_type, row.detail) for row in rows] == [
        (refusal, f"method={kept} setting={setting}")
    ]
    assert MARKER not in rows[0].detail


# --- uvicorn's access record ------------------------------------------------------


def _access_record(method: object) -> str:
    """uvicorn's access record as the installed record factory leaves it, built with
    the five arguments both shipped parsers pass."""
    from app.log_hygiene import install_log_hygiene

    install_log_hygiene()
    record = logging.getLogRecordFactory()(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("198.51.100.7:40000", method, "/settings?code=" + MARKER, "1.1", 405),
        None,
    )
    return record.getMessage()


@pytest.mark.parametrize("method,kept", METHODS)
def test_the_access_record_names_only_a_declared_method(method, kept):
    assert _access_record(method) == f'198.51.100.7:40000 - "{kept} /settings HTTP/1.1" 405'


@pytest.mark.parametrize("method", [None, b"GET", 7], ids=["none", "bytes", "int"])
def test_an_access_record_method_that_is_not_text_is_undeclared(method):
    assert _access_record(method) == '198.51.100.7:40000 - "undeclared /settings HTTP/1.1" 405'


# --- the declaration --------------------------------------------------------------


def test_the_declared_methods_are_every_verb_the_server_declares():
    """`DECLARED_METHODS` is static, so the ingress render needs no live app. Held equal
    here, both ways, to the verbs the live route table serves and the declarations of
    the routes whose verbs only a declaration states (the transport, the protocol routes
    under the mount, the discovery documents): a verb a new route serves and the list
    lacks would be logged as `undeclared`, and a verb the list keeps that nothing serves
    is a caller's text the server does not own."""
    from app.auth.registry import DECLARED_METHODS, build_route_index
    from app.main import app

    index = build_route_index(app)
    served: set[str] = set(index.mcp.methods)
    for route in index.routes:
        served |= route.methods
    for policy in (*index.by_endpoint.values(), *index.mounted_by_endpoint.values()):
        served |= policy.methods
    assert set(DECLARED_METHODS) == served
    assert len(DECLARED_METHODS) == len(set(DECLARED_METHODS))
    # A literal beside the equality, so a route table that loses a verb cannot take the
    # list with it unseen.
    assert set(DECLARED_METHODS) == {"GET", "HEAD", "POST", "PATCH", "DELETE", "OPTIONS"}
