"""What a kept record holds of an exception: an exception group's members, and whether a
link is a cause or a context (rule 20; #83).

A kept record holds an exception's frames and type, never its message (#69). The shape
it writes them in followed only `__cause__` and `__context__`, so two things were wrong:

- **An exception group's members were dropped.** asyncio's `TaskGroup` and anyio's task
  groups (which Starlette and FastMCP run requests and sessions under) raise these, and
  the record said `builtins.ExceptionGroup: <omitted>` and nothing about what failed.
- **Every link read as a cause.** Python writes "The above exception was the direct cause
  of the following exception" only for `raise … from …`, and "During handling of the
  above exception, another exception occurred" for an implicit context.

The layout is Python's own (`traceback.TracebackException`), with each type line the
server's: `<module>.<qualname>: <omitted>`. So the expected text is Python's own
traceback of the same exception, with its type lines rewritten that way. That is the
traceback module's output, never the code under test's. Every message, a group's
included, holds the caller's text, and the record holds none of it.

#88 adds anyio's task groups, and a group whose class replaces `exceptions`: its members
are read from the group itself, not from what the subclass hands back.

#94 runs a failure under a real server through a task group the framework runs, not the
test: Starlette's, for a `BaseHTTPMiddleware` and for a streaming response's body, and
the MCP mount's, for a tool body. Each test pins the shape of the exception the record was
made from, so a framework upgrade that changes it fails here first.

#98 holds the records `uvicorn.error` makes from an exception's text rather than from the
exception: a lifespan's failure at startup or at shutdown, whose text is the whole
traceback, and a record whose message is an exception object (a bind that fails).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import socket
import subprocess
import sys
import time
import traceback
from pathlib import Path

import anyio
import pytest
from fastmcp import Client
from uvicorn.lifespan import on as uvicorn_lifespan

from app.auth.principal import Scope
from app.log_hygiene import PrivateLogRecords
from tests.conftest import mint_bearer

#: The caller's text in every message: a value nothing the server keeps may hold.
PLACEHOLDER = "placeholder-credential-value"

BACKEND = Path(__file__).resolve().parents[1]

#: Python's two sentences between the links of a chain, as `traceback` writes them.
CAUSE = "The above exception was the direct cause of the following exception:"
CONTEXT = "During handling of the above exception, another exception occurred:"

#: A type line of Python's own traceback whose message holds the caller's text: its
#: margin (a group member's `|` and the spaces before it), the type's name, the message.
_TYPE_LINE = re.compile(rf"^(?P<margin>[ |]*)(?P<name>[A-Za-z]\w*): .*{PLACEHOLDER}.*$", re.M)


def _kept(exc: BaseException, logger: str = "uvicorn.error") -> str:
    """The exception as a kept record holds it: logged through the record factory on a
    logger whose exception keeps frames and type, and formatted as a handler would."""
    factory = PrivateLogRecords(logging.LogRecord)
    record = factory(
        logger, logging.ERROR, __file__, 1, "Exception in ASGI application", (), _info(exc), "probe"
    )
    return logging.Formatter("%(message)s").format(record)


def _info(exc: BaseException):
    return type(exc), exc, exc.__traceback__


def _python_s_own(exc: BaseException) -> str:
    """Python's traceback of `exc`, each type line rewritten as the server writes one.
    Every exception here is a builtin, whose module Python's own line leaves out."""
    text = "".join(traceback.format_exception(exc)).rstrip("\n")
    assert PLACEHOLDER in text, text
    return _TYPE_LINE.sub(r"\g<margin>builtins.\g<name>: <omitted>", text)


def _raise(exc: BaseException) -> None:
    raise exc


def _caught(make) -> BaseException:
    try:
        make()
    except BaseException as exc:  # noqa: BLE001 -- the row's exception, whatever it is
        return exc
    raise AssertionError("the row raised nothing")


# --- the rows: each builds an exception whose every message holds the caller's text -----


def first_member():
    raise KeyError(PLACEHOLDER)


def second_member():
    try:
        raise LookupError(PLACEHOLDER)
    except LookupError as inner:
        raise ValueError(PLACEHOLDER) from inner


def _members() -> list[BaseException]:
    return [_caught(first_member), _caught(second_member)]


def a_group_of_two():
    """Two members, the second with a cause: what a task group raises when two of its
    tasks fail."""
    raise ExceptionGroup(PLACEHOLDER, _members())


def interrupted():
    raise KeyboardInterrupt(PLACEHOLDER)


def a_nested_group():
    """A group inside a group inside a group, each level with a member of its own. The
    outer one holds a `BaseException`, so it is a `BaseExceptionGroup`."""
    innermost = _caught(lambda: _raise(ExceptionGroup(PLACEHOLDER, [_caught(first_member)])))
    inner = _caught(
        lambda: _raise(ExceptionGroup(PLACEHOLDER, [innermost, _caught(second_member)]))
    )
    raise BaseExceptionGroup(PLACEHOLDER, [_caught(interrupted), inner])


def a_cause_and_a_context():
    """`raise … from …` over an exception raised while handling another."""
    try:
        try:
            raise KeyError(PLACEHOLDER)
        except KeyError:
            raise LookupError(PLACEHOLDER)  # noqa: B904 -- the implicit context is the row
    except LookupError as handled:
        raise ValueError(PLACEHOLDER) from handled


def a_context_suppressed():
    """`raise … from None`: the context is there, and suppressed."""
    try:
        raise KeyError(PLACEHOLDER)
    except KeyError:
        raise ValueError(PLACEHOLDER) from None


def a_group_raised_while_handling_one():
    """A group whose own context is a group, each with members."""
    try:
        a_group_of_two()
    except ExceptionGroup:
        raise ExceptionGroup(PLACEHOLDER, [_caught(first_member)])  # noqa: B904


def a_wide_group():
    """More members than Python writes (fifteen), the rest counted."""
    raise ExceptionGroup(PLACEHOLDER, [_caught(first_member) for _ in range(17)])


def a_deep_group():
    """Groups nested deeper than Python writes (ten), the rest elided."""
    exc: BaseException = _caught(first_member)
    for _ in range(12):
        exc = _caught(lambda inner=exc: _raise(ExceptionGroup(PLACEHOLDER, [inner])))
    raise exc


def a_group_that_is_its_member_s_context():
    """A cycle through a group: the member's context is the group that holds it."""
    member = _caught(first_member)
    group = _caught(lambda: _raise(ExceptionGroup(PLACEHOLDER, [member])))
    member.__context__ = group
    raise group


def a_chain_that_loops():
    """Two exceptions, each the other's context: Python's own raise never makes one, and
    an assignment can."""
    first = _caught(first_member)
    second = _caught(lambda: _raise(ValueError(PLACEHOLDER)))
    first.__context__, second.__context__ = second, first
    raise first


def a_chain_that_loops_further_down():
    """A chain whose loop doesn't return to its newest link: the newest's context is an
    exception whose context and the one before it are each other's."""
    newest = _caught(first_member)
    middle = _caught(lambda: _raise(ValueError(PLACEHOLDER)))
    oldest = _caught(lambda: _raise(LookupError(PLACEHOLDER)))
    newest.__context__ = middle
    middle.__context__, oldest.__context__ = oldest, middle
    raise newest


def causes_that_loop():
    """Two exceptions, each the other's cause."""
    first = _caught(first_member)
    second = _caught(lambda: _raise(ValueError(PLACEHOLDER)))
    first.__cause__, second.__cause__ = second, first
    raise first


def a_group_never_raised():
    """A group built and handed to the logger without being raised: no traceback of its
    own, and its members' frames."""
    raise ValueError(PLACEHOLDER) from ExceptionGroup(PLACEHOLDER, _members())


ROWS = {
    "group of two": a_group_of_two,
    "nested group": a_nested_group,
    "cause and context": a_cause_and_a_context,
    "context suppressed": a_context_suppressed,
    "group in a group's context": a_group_raised_while_handling_one,
    "wide group": a_wide_group,
    "deep group": a_deep_group,
    "cycle through a group": a_group_that_is_its_member_s_context,
    "chain that loops": a_chain_that_loops,
    "chain that loops further down": a_chain_that_loops_further_down,
    "causes that loop": causes_that_loop,
    "group never raised": a_group_never_raised,
}


@pytest.mark.parametrize("row", ROWS)
def test_a_kept_exception_is_python_s_traceback_with_the_server_s_type_lines(row):
    exc = _caught(ROWS[row])
    kept = _kept(exc)
    assert PLACEHOLDER not in kept, kept
    assert kept == "Exception in ASGI application\n" + _python_s_own(exc)


def test_a_group_names_every_member_with_its_frames_and_its_own_chain():
    """The acceptance row, by name rather than against Python's text: the group, both
    members and the second member's cause, each with its type and the frame that raised
    it, and the cause sentence inside the second member."""
    kept = _kept(_caught(a_group_of_two))
    assert PLACEHOLDER not in kept, kept
    for kind in ("ExceptionGroup", "KeyError", "LookupError", "ValueError"):
        assert f"builtins.{kind}: <omitted>" in kept, kept
    for frame in ("a_group_of_two", "first_member", "second_member"):
        assert f", in {frame}\n" in kept, kept
    assert "  + Exception Group Traceback (most recent call last):\n" in kept, kept
    assert "+---------------- 1 ----------------\n" in kept, kept
    assert "+---------------- 2 ----------------\n" in kept, kept
    second = kept.split("+---------------- 2 ----------------\n", 1)[1]
    assert f"    | {CAUSE}\n" in second, kept
    assert second.index("builtins.LookupError") < second.index("builtins.ValueError"), kept
    assert CONTEXT not in kept, kept


def test_a_nested_group_names_the_members_at_every_depth():
    kept = _kept(_caught(a_nested_group))
    assert PLACEHOLDER not in kept, kept
    assert kept.count("builtins.ExceptionGroup: <omitted>") == 2, kept
    assert kept.count("builtins.BaseExceptionGroup: <omitted>") == 1, kept
    # interrupted at depth one, second_member's pair at depth two, first_member at three.
    assert "    | builtins.KeyboardInterrupt: <omitted>\n" in kept, kept
    assert kept.count("builtins.KeyError: <omitted>") == 1, kept
    assert "        | builtins.KeyError: <omitted>\n" in kept, kept
    assert "      | builtins.ValueError: <omitted>\n" in kept, kept
    assert "      | builtins.LookupError: <omitted>\n" in kept, kept


def test_a_cause_and_a_context_each_get_python_s_sentence_in_their_place():
    kept = _kept(_caught(a_cause_and_a_context))
    assert PLACEHOLDER not in kept, kept
    order = [
        "builtins.KeyError: <omitted>",
        CONTEXT,
        "builtins.LookupError: <omitted>",
        CAUSE,
        "builtins.ValueError: <omitted>",
    ]
    places = [kept.find(part) for part in order]
    assert -1 not in places and places == sorted(places), kept
    assert kept.count(CAUSE) == 1 and kept.count(CONTEXT) == 1, kept


def test_a_suppressed_context_is_not_written():
    kept = _kept(_caught(a_context_suppressed))
    assert "builtins.KeyError" not in kept and CONTEXT not in kept and CAUSE not in kept, kept
    assert "builtins.ValueError: <omitted>" in kept, kept


def test_a_cycle_through_a_group_finishes():
    kept = _kept(_caught(a_group_that_is_its_member_s_context))
    assert PLACEHOLDER not in kept, kept
    assert kept.count("builtins.ExceptionGroup: <omitted>") == 1, kept
    assert kept.count("builtins.KeyError: <omitted>") == 1, kept


def test_a_member_a_group_holds_more_than_once_is_walked_once():
    """A member already written is written again as its frames and type alone, so a
    group that shares members cannot multiply its own record. Python writes each copy
    whole: a group of fifteen copies of a group of fifteen copies, ten deep, is 15**10
    blocks. Here three copies, three deep: one walk of each group, and every other copy
    numbered in its place with its type."""
    group = _caught(lambda: _raise(ExceptionGroup(PLACEHOLDER, [_caught(second_member)])))
    for _ in range(3):
        group = _caught(lambda shared=group: _raise(ExceptionGroup(PLACEHOLDER, [shared] * 3)))
    kept = _kept(group)
    assert PLACEHOLDER not in kept, kept
    # The member and its cause, once: under every copy walked, 27 times.
    assert kept.count("builtins.ValueError: <omitted>") == 1, kept
    assert kept.count("builtins.LookupError: <omitted>") == 1, kept
    # The top group, and three copies at each of the three levels below it.
    assert kept.count("builtins.ExceptionGroup: <omitted>") == 10, kept
    assert kept.count("+---------------- 3 ----------------\n") == 3, kept


def test_a_task_group_s_failures_are_each_named():
    """asyncio's `TaskGroup`, as a route or a background job runs one: two tasks fail
    with the caller's text, and the record names both tasks' types and frames."""

    async def import_rows():
        raise ValueError(PLACEHOLDER)

    async def fetch_document():
        raise KeyError(PLACEHOLDER)

    async def run():
        async with asyncio.TaskGroup() as group:
            group.create_task(import_rows())
            group.create_task(fetch_document())

    exc = _caught(lambda: asyncio.run(run()))
    kept = _kept(exc, logger="serialbox.jobs")
    assert PLACEHOLDER not in kept, kept
    assert "builtins.ExceptionGroup: <omitted>" in kept, kept
    assert "builtins.ValueError: <omitted>" in kept and ", in import_rows\n" in kept, kept
    assert "builtins.KeyError: <omitted>" in kept and ", in fetch_document\n" in kept, kept


def test_an_anyio_task_group_s_failures_are_each_named():
    """anyio's task group, which Starlette and FastMCP run requests and sessions under:
    two tasks fail with the caller's text, and the record names both tasks' types and
    frames. It is Python's own traceback with the server's type lines, anyio's sentence for
    the group withheld like any other message (#88)."""

    async def import_rows():
        raise ValueError(PLACEHOLDER)

    async def fetch_document():
        raise KeyError(PLACEHOLDER)

    async def run():
        async with anyio.create_task_group() as group:
            group.start_soon(import_rows)
            group.start_soon(fetch_document)

    exc = _caught(lambda: anyio.run(run))
    # The row is what it says: anyio's group, holding both tasks' failures.
    assert type(exc) is ExceptionGroup and len(exc.exceptions) == 2, exc
    kept = _kept(exc, logger="serialbox.jobs")
    assert PLACEHOLDER not in kept, kept
    assert exc.message not in kept, kept
    assert "  | builtins.ExceptionGroup: <omitted>\n" in kept, kept
    assert "+---------------- 1 ----------------\n" in kept, kept
    assert "+---------------- 2 ----------------\n" in kept, kept
    assert "    | builtins.ValueError: <omitted>\n" in kept and ", in import_rows\n" in kept, kept
    assert "    | builtins.KeyError: <omitted>\n" in kept and ", in fetch_document\n" in kept, kept
    # anyio's sentence for the group holds no placeholder, so its line is rewritten here.
    python_s = _python_s_own(exc)
    group_line = f"  | ExceptionGroup: {exc}\n"
    assert python_s.count(group_line) == 1, python_s
    expected = python_s.replace(group_line, "  | builtins.ExceptionGroup: <omitted>\n")
    assert kept == "Exception in ASGI application\n" + expected


#: What a group that replaces its members hands back: an exception that is none of them,
#: whose message holds the caller's text, and an object that is no exception at all.
def _not_its_members() -> tuple:
    return (PermissionError(PLACEHOLDER), f"not an exception: {PLACEHOLDER}")


class GroupThatReplacesItsMembers(ExceptionGroup):
    @property
    def exceptions(self):
        return _not_its_members()


class BaseGroupThatReplacesItsMembers(BaseExceptionGroup):
    @property
    def exceptions(self):
        return _not_its_members()


def a_group_of_two_as(kind: type) -> BaseException:
    """`a_group_of_two`'s members in a group of `kind`, raised from one place whatever
    the kind, so two kinds' tracebacks differ only in the group's type."""

    def raise_it():
        raise kind(PLACEHOLDER, _members())

    return _caught(raise_it)


@pytest.mark.parametrize("kind", [GroupThatReplacesItsMembers, BaseGroupThatReplacesItsMembers])
def test_a_group_that_replaces_its_members_is_written_from_its_own(kind):
    """A subclass whose `exceptions` hands back something else: the record is written
    from the members the group was built with, and writing it does not raise. It is
    Python's own traceback of a plain group of the same members, with the subclass's type
    line (#88)."""
    exc = a_group_of_two_as(kind)
    # The row is what it says: the group's `exceptions` is the replacement, not its members.
    assert type(exc) is kind, exc
    assert [type(e) for e in exc.exceptions] == [PermissionError, str], exc.exceptions
    kept = _kept(exc)
    assert PLACEHOLDER not in kept, kept
    assert "PermissionError" not in kept, kept
    assert "not an exception" not in kept, kept
    for member in ("KeyError", "LookupError", "ValueError"):
        assert f"    | builtins.{member}: <omitted>\n" in kept, kept
    plain = _python_s_own(a_group_of_two_as(ExceptionGroup))
    plain_line = "  | builtins.ExceptionGroup: <omitted>\n"
    assert plain.count(plain_line) == 1, plain
    own_line = f"  | {kind.__module__}.{kind.__qualname__}: <omitted>\n"
    assert kept == "Exception in ASGI application\n" + plain.replace(plain_line, own_line)


#: How a script ends: uvicorn serving `app` on the socket the test bound, as the
#: shipped image runs it (one worker, h11, no forwarded headers).
SERVE = r"""
sock = socket.socket(fileno=int(sys.argv[1]))
uvicorn.Server(uvicorn.Config(app, http="h11", proxy_headers=False, workers=1)).run(sockets=[sock])
"""


def _start(script: str, *args: str, log: Path, env: dict[str, str] | None = None):
    """Start a real uvicorn running `script` on a socket the test bound, everything it
    writes to `log`. Returns the process and the port."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    with log.open("w") as output:
        process = subprocess.Popen(
            [sys.executable, "-c", script, str(listener.fileno()), *args],
            pass_fds=(listener.fileno(),),
            stdout=output,
            stderr=subprocess.STDOUT,
            env={**os.environ, "AUTH_MODE": "local", **(env or {})},
            cwd=BACKEND,
        )
    listener.close()
    return process, port


def _a_server_that_stops(script: str, *args: str, log: Path) -> int:
    """A real uvicorn running `script` that stops on its own (its startup fails), waited
    for. Returns its exit status; `log` then holds all it wrote."""
    process, _port = _start(script, *args, log=log)
    try:
        return process.wait(timeout=30)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()


@contextlib.contextmanager
def _a_real_server(script: str, *args: str, log: Path, env: dict[str, str] | None = None):
    """A real uvicorn running `script` on a socket the test bound, everything it writes to
    `log`. Yields the port once the server accepts connections; on the way out the server
    is stopped and waited for, so `log` then holds all it wrote."""
    process, port = _start(script, *args, log=log, env=env)
    try:
        deadline = time.monotonic() + 20
        while True:
            assert process.poll() is None, log.read_text()
            try:
                socket.create_connection(("127.0.0.1", port), timeout=2).close()
                break
            except OSError:
                pass
            assert time.monotonic() < deadline, log.read_text()
            time.sleep(0.05)
        yield port
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def _get(port: int, path: str) -> int:
    """GET `path` and read until the server closes the connection, which uvicorn does
    only after it has written the failure's record. Returns the status."""
    with socket.create_connection(("127.0.0.1", port), timeout=5) as conn:
        conn.sendall(
            f"GET {path} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n".encode()
        )
        answer = b""
        while chunk := conn.recv(65536):
            answer += chunk
    return int(answer.split(b" ", 2)[1])


#: A real server's route runs a task group whose two tasks fail with the caller's text.
ROUTE_SCRIPT = (
    r"""
import asyncio, socket, sys, uvicorn
import app.main as main

async def import_rows():
    raise ValueError("row failed for " + sys.argv[2])

async def fetch_document():
    raise KeyError(sys.argv[2])

async def healthz():
    async with asyncio.TaskGroup() as group:
        group.create_task(import_rows())
        group.create_task(fetch_document())

main.healthz = healthz
app = main.create_app(authorization=True)
"""
    + SERVE
)


def test_under_a_real_server_a_route_s_task_group_names_each_failure(tmp_path):
    """Under a real uvicorn: the route's task group fails, the answer is a 500, and
    `uvicorn.error`'s "Exception in ASGI application" names each task's type and frame,
    never a message."""
    log = tmp_path / "uvicorn.log"
    with _a_real_server(ROUTE_SCRIPT, PLACEHOLDER, log=log) as port:
        answered = _get(port, "/healthz")
    logged = log.read_text()
    assert answered == 500, logged
    assert "Exception in ASGI application" in logged, logged
    assert "builtins.ExceptionGroup: <omitted>" in logged, logged
    # The script runs from `-c`, so its frames have no source line.
    assert "builtins.ValueError: <omitted>" in logged and ", in import_rows\n" in logged, logged
    assert "builtins.KeyError: <omitted>" in logged and ", in fetch_document\n" in logged, logged
    assert PLACEHOLDER not in logged, logged


# --- under a real server, through a task group the framework runs (#94) ----------------
#
# Starlette runs a `BaseHTTPMiddleware`'s call and a streaming response's body under anyio
# task groups of its own, and FastMCP runs a session's requests under the SDK's. A failure
# that passes through one may reach the log as the exception that was raised, as a group
# the framework made around it, or as a group in a group. Each test below reads, from the
# server, the exception the record was made from (`OBSERVER`), pins its shape, and compares
# what the server wrote with Python's own traceback of that exception, each type line the
# server's. A framework upgrade that changes the shape fails on the shape first.

#: Installed by a script after `create_app`, around the record factory the app installed:
#: for every record made with an exception, it writes to the file named by the script's
#: last argument the record's logger, the exception's shape (`_shape`), Python's own
#: traceback of it, and each type line Python writes for it with the server's beside it.
#: That file is the test's own channel, never the server's output; the observer hands the
#: factory its arguments untouched.
OBSERVER = r"""
import json, logging, traceback

def _shape(exc, path=()):
    # A group's members in brackets; a cause after "from"; a context after "during", or
    # after "suppressing" when Python leaves it out; "itself" for an exception already on
    # the way down, where a link loops back.
    if any(exc is seen for seen in path):
        return "itself"
    path = (*path, exc)
    text = type(exc).__name__
    if isinstance(exc, BaseExceptionGroup):
        text += "[" + ", ".join(_shape(member, path) for member in exc.exceptions) + "]"
    if exc.__cause__ is not None:
        text += " from " + _shape(exc.__cause__, path)
    if exc.__context__ is not None and exc.__context__ is not exc.__cause__:
        how = "suppressing" if exc.__suppress_context__ else "during"
        text += f" ({how} {_shape(exc.__context__, path)})"
    return text

def _every(exc, seen):
    if any(exc is other for other in seen):
        return
    seen.append(exc)
    yield exc
    for link in (exc.__cause__, exc.__context__):
        if link is not None:
            yield from _every(link, seen)
    if isinstance(exc, BaseExceptionGroup):
        for member in exc.exceptions:
            yield from _every(member, seen)

def _seen(logger, exc, **more):
    lines = [
        [traceback.format_exception_only(each)[-1].rstrip("\n"),
         f"{type(each).__module__}.{type(each).__qualname__}: <omitted>"]
        for each in _every(exc, [])
    ]
    seen = {"logger": logger, "shape": _shape(exc),
            "python_s_own": "".join(traceback.format_exception(exc)).rstrip("\n"),
            "type_lines": lines, **more}
    with open(sys.argv[-1], "a") as out:
        out.write(json.dumps(seen) + "\n")

_made = logging.getLogRecordFactory()

def _observe(*args, **kwargs):
    exc_info = args[6] if len(args) > 6 else kwargs.get("exc_info")
    if exc_info and isinstance(exc_info, tuple) and exc_info[1] is not None:
        _seen(args[0], exc_info[1])
    return _made(*args, **kwargs)

logging.setLogRecordFactory(_observe)
"""


def _observed(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def _server_s(seen: dict) -> str:
    """Python's own traceback of the exception the observer saw, each type line rewritten
    as the server writes one: what the server's record must hold, line for line."""
    text = seen["python_s_own"]
    assert PLACEHOLDER in text, text
    server_s = dict(seen["type_lines"])
    lines = []
    for line in text.split("\n"):
        margin, rest = re.match(r"([ |]*)(.*)", line).groups()
        lines.append(margin + server_s[rest] if rest in server_s else line)
    return "\n".join(lines)


#: The script the Starlette rows run: `/healthz` fails with the caller's text, once
#: (`one`: a `ValueError` raised from a `LookupError`) or as an asyncio task group whose
#: two tasks fail (`two`), through a `BaseHTTPMiddleware` or in a streaming response's body.
STARLETTE_SCRIPT = (
    r"""
import asyncio, socket, sys, uvicorn
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import StreamingResponse
import app.main as main

placeholder, through, failure = sys.argv[2:5]

async def import_rows():
    raise ValueError("row failed for " + placeholder)

async def fetch_document():
    raise KeyError(placeholder)

async def fail():
    if failure == "one":
        try:
            raise LookupError(placeholder)
        except LookupError as inner:
            raise ValueError(placeholder) from inner
    async with asyncio.TaskGroup() as group:
        group.create_task(import_rows())
        group.create_task(fetch_document())

async def rows():
    yield b"first row"
    await fail()

async def healthz():
    if through == "stream":
        return StreamingResponse(rows())
    await fail()

main.healthz = healthz
app = main.create_app(authorization=True)
if through == "middleware":
    async def dispatch(request, call_next):
        return await call_next(request)
    app.add_middleware(BaseHTTPMiddleware, dispatch=dispatch)
"""
    + OBSERVER
    + SERVE
)

#: Each row: what the failure passes through, the failure, the status the caller gets,
#: and the shape `uvicorn.error` was handed, as Starlette 1.4 and anyio 4.14 hand it over.
#: Both paths hand over **the bare exception**, the route's own group when the route
#: raised one, never a group the framework made. The framework's group is left in the
#: exception's context, which Python leaves out:
#:
#: - anyio wraps a failure in a group even when the task group holds just one, the body's
#:   own included (`TaskGroup.__aexit__`), and Starlette unwraps a group of one
#:   (`create_collapsing_task_group`), raising the member again from its own cause. Its
#:   context is then anyio's group, suppressed, which holds the exception itself.
#: - **A `BaseHTTPMiddleware`**: the route runs in a task of the middleware's task group,
#:   which catches the failure; `call_next` raises it again in the group's body, so the
#:   group holds it as the body's. The exception unwrapped is the one the body raised, so
#:   `contextlib` gives it back its traceback: no frame of the unwrapping is in it.
#: - **A streaming response's body**: the body is sent from a task of a task group
#:   Starlette runs (the server speaks ASGI 2.3), and fails there; the body of that group,
#:   which listened for a disconnect, is cancelled, and anyio's group has that cancellation
#:   as its own suppressed context. The frames of the unwrapping are in the traceback. The
#:   response had started, so the caller has a 200 whose body stops short.
STARLETTE_ROWS = [
    pytest.param(
        "middleware",
        "one",
        500,
        "ValueError from LookupError (suppressing ExceptionGroup[itself])",
        id="middleware-one",
    ),
    pytest.param(
        "middleware",
        "two",
        500,
        "ExceptionGroup[ValueError, KeyError] (suppressing ExceptionGroup[itself])",
        id="middleware-two",
    ),
    pytest.param(
        "stream",
        "one",
        200,
        "ValueError from LookupError"
        " (suppressing ExceptionGroup[itself] (suppressing CancelledError))",
        id="stream-one",
    ),
    pytest.param(
        "stream",
        "two",
        200,
        "ExceptionGroup[ValueError, KeyError]"
        " (suppressing ExceptionGroup[itself] (suppressing CancelledError))",
        id="stream-two",
    ),
]


@pytest.mark.parametrize(("through", "failure", "status", "shape"), STARLETTE_ROWS)
def test_under_a_real_server_a_failure_through_starlette_s_task_group_keeps_frames_and_types(
    tmp_path, through, failure, status, shape
):
    """Under a real uvicorn, a failure that passes through a task group Starlette runs:
    `uvicorn.error`'s "Exception in ASGI application" is Python's own traceback of what
    it was handed, every frame and every type, and holds none of the caller's text."""
    log, observed = tmp_path / "uvicorn.log", tmp_path / "observed.jsonl"
    with _a_real_server(
        STARLETTE_SCRIPT, PLACEHOLDER, through, failure, str(observed), log=log
    ) as port:
        answered = _get(port, "/healthz")
    logged = log.read_text()
    assert answered == status, logged
    # One record carried an exception, `uvicorn.error`'s, and this is its shape.
    seen = _observed(observed)
    assert [record["logger"] for record in seen] == ["uvicorn.error"], seen
    assert seen[0]["shape"] == shape, seen[0]["python_s_own"]
    assert "Exception in ASGI application\n" + _server_s(seen[0]) + "\n" in logged, logged
    assert PLACEHOLDER not in logged, logged
    # The failing frames, named: the script runs from `-c`, so they have no source line.
    if failure == "one":
        assert "builtins.LookupError: <omitted>" in logged, logged
        assert "builtins.ValueError: <omitted>" in logged and ", in fail\n" in logged, logged
    else:
        assert "| builtins.ExceptionGroup: <omitted>" in logged, logged
        assert "| builtins.ValueError: <omitted>" in logged and ", in import_rows\n" in logged
        assert "| builtins.KeyError: <omitted>" in logged and ", in fetch_document\n" in logged
    if through == "stream":
        assert ", in rows\n" in logged, logged
    else:
        assert ", in dispatch\n" in logged, logged


#: The script the MCP row runs: a tool whose body runs an anyio task group in which two
#: tasks fail with the caller's text, on the shipped `mcp` server behind the shipped mount.
MCP_SCRIPT = (
    r"""
import anyio, socket, sys, uvicorn
from app.auth.principal import Scope
from app.auth.registry import MCP_TOOL_SCOPES
from app.mcp import mcp
import app.main as main

placeholder = sys.argv[2]

async def import_rows():
    raise ValueError("row failed for " + placeholder)

async def fetch_document():
    raise KeyError(placeholder)

async def sync_rows(note: str) -> dict:
    async with anyio.create_task_group() as group:
        group.start_soon(import_rows)
        group.start_soon(fetch_document)
    return {}

MCP_TOOL_SCOPES["sync_rows"] = Scope.READ
mcp.tool(sync_rows)
app = main.create_app(authorization=True)
"""
    + OBSERVER
    + SERVE
)


async def test_under_a_real_server_a_tool_s_task_group_failure_keeps_frames_and_types(tmp_path):
    """Through the MCP mount under a real uvicorn: a tool body's task group fails with the
    caller's text (in its arguments too). FastMCP catches the failure where it calls the
    tool and writes it there, then masks it: the caller gets "Error calling tool
    'sync_rows'" and nothing more (rule 20). So the failure never reaches a task group the
    framework runs: the SDK's session and request groups see only the masked result, and
    `uvicorn.error` writes nothing. The one record is FastMCP's, made from the tool's own
    anyio group as the tool raised it, and it keeps the group's members' frames and types
    and none of the caller's text."""
    raw, _ = await mint_bearer({Scope.READ})
    log, observed = tmp_path / "uvicorn.log", tmp_path / "observed.jsonl"
    # FastMCP writes through Rich, which folds a line at the terminal's width (80 when
    # there is none). A fold could part the caller's text across two lines and hide it
    # from the check below, so the server is given a width no line here reaches.
    with _a_real_server(
        MCP_SCRIPT, PLACEHOLDER, str(observed), log=log, env={"COLUMNS": "1000"}
    ) as port:
        async with Client(f"http://127.0.0.1:{port}/mcp/", auth=raw) as client:
            result = await client.call_tool(
                "sync_rows", {"note": PLACEHOLDER}, raise_on_error=False
            )
    # Rich writes each line of a record after columns of its own (the time, the level),
    # and pads it to the width; what the server wrote is read without the padding.
    logged = "\n".join(line.rstrip() for line in log.read_text().split("\n"))
    assert result.is_error, result
    assert [block.text for block in result.content] == ["Error calling tool 'sync_rows'"]
    seen = _observed(observed)
    assert [record["logger"] for record in seen] == ["fastmcp.server.server"], seen
    assert seen[0]["shape"] == "ExceptionGroup[ValueError, KeyError]", seen[0]["python_s_own"]
    assert "Exception in ASGI application" not in logged, logged
    assert PLACEHOLDER not in logged, logged
    # Line for line, each line of what the server wrote ending in Python's own.
    written = logged.split("\n")
    expected = _server_s(seen[0]).split("\n")
    start = next(i for i, line in enumerate(written) if line.endswith(expected[0]))
    for offset, line in enumerate(expected):
        assert written[start + offset].endswith(line.rstrip()), (offset, line, logged)
    assert "| builtins.ExceptionGroup: <omitted>" in logged, logged
    assert "| builtins.ValueError: <omitted>" in logged and ", in import_rows\n" in logged
    assert "| builtins.KeyError: <omitted>" in logged and ", in fetch_document\n" in logged


# --- a lifespan's failure (#98) --------------------------------------------------------
#
# Starlette catches a lifespan's failure and sends `traceback.format_exc()` as the message
# of `lifespan.startup.failed` or `lifespan.shutdown.failed`; uvicorn writes that message
# as the text of a `uvicorn.error` record, with no exception (`LifespanOn.send`). The
# record holds the traceback the exception's message is in, so the record factory writes
# it from the exception being handled while the message is sent, when the text is exactly
# Python's traceback of that exception, and withholds any other text whole.

#: Wrapped around `app` by a script, after `OBSERVER`: when the app sends a lifespan's
#: failure, it writes to the observer's file the message's type, the message, and the
#: exception being handled as it is sent (`_seen`), then hands the message on untouched.
LIFESPAN_OBSERVER = r"""
served = app

async def app(scope, receive, send):
    if scope["type"] != "lifespan":
        return await served(scope, receive, send)

    async def observed(message):
        if message["type"].endswith(".failed"):
            _seen(message["type"], sys.exception(), message=message.get("message"))
        await send(message)

    await served(scope, receive, observed)
"""

#: The script the lifespan rows run: the shipped app's lifespan, wrapped in one that
#: fails with the caller's text at startup or at shutdown, either around the shipped one
#: (`outside`) or within it (`inside`, so the failure passes through the app's lifespan and
#: the MCP session manager's task group): once (`bare`), raised from another (`chained`),
#: or as an asyncio task group whose two tasks fail (`group`).
LIFESPAN_SCRIPT = (
    r"""
import asyncio, contextlib, socket, sys, uvicorn
import app.main as main

placeholder, when, where, failure = sys.argv[2:6]

async def import_rows():
    raise ValueError("row failed for " + placeholder)

async def fetch_document():
    raise KeyError(placeholder)

async def fail():
    if failure == "bare":
        raise ValueError(placeholder)
    if failure == "chained":
        try:
            raise LookupError(placeholder)
        except LookupError as inner:
            raise ValueError(placeholder) from inner
    async with asyncio.TaskGroup() as group:
        group.create_task(import_rows())
        group.create_task(fetch_document())

app = main.create_app(authorization=True)
shipped = app.router.lifespan_context

@contextlib.asynccontextmanager
async def lifespan(app_):
    if (when, where) == ("startup", "outside"):
        await fail()
    async with shipped(app_) as state:
        if (when, where) == ("startup", "inside"):
            await fail()
        yield state
        if (when, where) == ("shutdown", "inside"):
            await fail()
    if (when, where) == ("shutdown", "outside"):
        await fail()

app.router.lifespan_context = lifespan
"""
    + OBSERVER
    + LIFESPAN_OBSERVER
    + SERVE
)

#: Each row: when the lifespan fails, where, how, and the shape of the exception Starlette
#: handles as it sends the failure, as Starlette 1.4, FastAPI and the MCP SDK hand it over.
#: Within the shipped lifespan, the failure passes through the MCP session manager's anyio
#: task group, which wraps it in a group of its own, with the failure itself as the group's
#: suppressed context (anyio raises the group `from None` while handling it).
LIFESPAN_ROWS = [
    pytest.param("startup", "outside", "bare", "ValueError", id="startup-bare"),
    pytest.param(
        "startup", "outside", "chained", "ValueError from LookupError", id="startup-chained"
    ),
    pytest.param(
        "startup", "outside", "group", "ExceptionGroup[ValueError, KeyError]", id="startup-group"
    ),
    pytest.param("shutdown", "outside", "bare", "ValueError", id="shutdown-bare"),
    pytest.param(
        "shutdown", "outside", "chained", "ValueError from LookupError", id="shutdown-chained"
    ),
    pytest.param(
        "shutdown",
        "outside",
        "group",
        "ExceptionGroup[ValueError, KeyError]",
        id="shutdown-group",
    ),
    pytest.param(
        "startup",
        "inside",
        "chained",
        "ExceptionGroup[ValueError from LookupError] (suppressing ValueError from LookupError)",
        id="startup-inside-chained",
    ),
    pytest.param(
        "shutdown",
        "inside",
        "group",
        "ExceptionGroup[ExceptionGroup[ValueError, KeyError]]"
        " (suppressing ExceptionGroup[ValueError, KeyError])",
        id="shutdown-inside-group",
    ),
]


@pytest.mark.parametrize(("when", "where", "failure", "shape"), LIFESPAN_ROWS)
def test_under_a_real_server_a_lifespan_failure_keeps_frames_and_types(
    tmp_path, when, where, failure, shape
):
    """Under a real uvicorn, the lifespan fails at startup or at shutdown with the
    caller's text: `uvicorn.error` writes the server's sentence and Python's own traceback
    of the exception Starlette was handling, every frame and every type, holds none of the
    caller's text, and still says the startup or the shutdown failed."""
    log, observed = tmp_path / "uvicorn.log", tmp_path / "observed.jsonl"
    args = (PLACEHOLDER, when, where, failure, str(observed))
    if when == "startup":
        assert _a_server_that_stops(LIFESPAN_SCRIPT, *args, log=log) == 3, log.read_text()
    else:
        with _a_real_server(LIFESPAN_SCRIPT, *args, log=log):
            pass
    logged = log.read_text()
    # The app sent one failure, and no record was handed an exception: uvicorn wrote the
    # message as a record's text.
    seen = _observed(observed)
    assert [record["logger"] for record in seen] == [f"lifespan.{when}.failed"], seen
    assert seen[0]["shape"] == shape, seen[0]["python_s_own"]
    # What Starlette sent is Python's own traceback of the exception it was handling.
    assert seen[0]["message"] == seen[0]["python_s_own"] + "\n"
    assert (
        "ERROR:    Exception in the application's lifespan\n" + _server_s(seen[0]) + "\n"
    ) in logged, logged
    assert PLACEHOLDER not in logged, logged
    assert f"ERROR:    Application {when} failed. Exiting.\n" in logged, logged
    # The failing frames and types, named: the script runs from `-c`, so its frames have
    # no source line.
    assert ", in fail\n" in logged and ", in lifespan\n" in logged, logged
    assert "builtins.ValueError: <omitted>" in logged, logged
    if failure == "chained":
        assert "builtins.LookupError: <omitted>" in logged, logged
    if failure == "group":
        assert "| builtins.ExceptionGroup: <omitted>" in logged, logged
        assert ", in import_rows\n" in logged and ", in fetch_document\n" in logged, logged
        assert "| builtins.KeyError: <omitted>" in logged, logged
    if where == "inside":
        assert f'{os.path.join("app", "main.py")}", line' in logged, logged


#: A real server whose bind fails: the port is held by the test. uvicorn writes the
#: `OSError` as a record's message (`logger.error(exc)` in `Server.startup`), after the
#: app is built and its lifespan has started.
BIND_SCRIPT = r"""
import sys, uvicorn
import app.main as main

app = main.create_app(authorization=True)
uvicorn.Server(
    uvicorn.Config(app, host="127.0.0.1", port=int(sys.argv[2]), http="h11", proxy_headers=False)
).run()
"""


def test_under_a_real_server_an_exception_written_as_a_message_keeps_frames_and_type(tmp_path):
    """A bind that fails: `uvicorn.error` writes the server's sentence with the record's
    code location, and the `OSError`'s frames and type, never its message (which names the
    address)."""
    log = tmp_path / "uvicorn.log"
    with socket.socket() as held:
        held.bind(("127.0.0.1", 0))
        held.listen()
        port = held.getsockname()[1]
        status = _a_server_that_stops(BIND_SCRIPT, str(port), log=log)
    logged = log.read_text()
    assert status == 3, logged
    assert re.search(r"ERROR:    Exception at uvicorn\.error\.startup:\d+\n", logged), logged
    assert "Traceback (most recent call last):\n" in logged, logged
    assert ", in startup\n" in logged and ", in create_server\n" in logged, logged
    assert "builtins.OSError: <omitted>\n" in logged, logged
    assert "attempting to bind" not in logged and str(port) not in logged, logged


# The record factory alone, for each kind of text the lifespan's record can hold. A record
# is made as uvicorn makes it: on `uvicorn.error`, from `LifespanOn.send`'s file and name.


def _lifespan_record(text, *, pathname: str | None = None, func: str = "send") -> str:
    """`text` written as uvicorn writes a lifespan's failure, through the record factory,
    and formatted as a handler would."""
    factory = PrivateLogRecords(logging.LogRecord)
    record = factory(
        "uvicorn.error",
        logging.ERROR,
        pathname or uvicorn_lifespan.__file__,
        121,
        text,
        (),
        None,
        func,
    )
    return logging.Formatter("%(message)s").format(record)


@pytest.mark.parametrize("row", ROWS)
def test_a_lifespan_failure_is_written_from_the_exception_being_handled(row):
    """Starlette's text, written while it handles the exception, is that exception's
    traceback: the record is the server's sentence and Python's own traceback of it, each
    type line the server's, as any kept exception is. The rows are the kept exceptions'
    own: groups, chains, cycles."""
    try:
        ROWS[row]()
    except BaseException as exc:  # noqa: BLE001 -- the row's exception, whatever it is
        written = _lifespan_record(traceback.format_exc())
        caught = exc
    assert PLACEHOLDER not in written, written
    assert written == "Exception in the application's lifespan\n" + _python_s_own(caught)


def _another_s_traceback() -> str:
    try:
        raise LookupError(PLACEHOLDER)
    except LookupError:
        return traceback.format_exc()


#: Text the lifespan's record holds that is not the traceback of the exception being
#: handled, and whether an exception is being handled as it is written.
NOT_ITS_TRACEBACK = {
    "plain text, nothing handled": (f"startup failed for {PLACEHOLDER}\n", False),
    "plain text, while handling": (f"startup failed for {PLACEHOLDER}\n", True),
    "another's traceback, nothing handled": (_another_s_traceback(), False),
    "another's traceback, while handling": (_another_s_traceback(), True),
    "Python's text for no exception": (f"NoneType: None\n{PLACEHOLDER}", False),
    "Python's text for no exception alone": ("NoneType: None\n", False),
    "empty": ("", True),
}


@pytest.mark.parametrize("row", NOT_ITS_TRACEBACK)
def test_a_lifespan_s_other_text_is_withheld_whole(row):
    """Text that is not the traceback of the exception being handled (none at all,
    another's, or one with a line added below) is withheld whole: the record says where
    it was written and nothing else, frames included."""
    text, handling = NOT_ITS_TRACEBACK[row]
    if handling:
        try:
            raise ValueError(PLACEHOLDER)
        except ValueError:
            written = _lifespan_record(text)
    else:
        written = _lifespan_record(text)
    assert re.fullmatch(
        r"Library diagnostic at uvicorn\.error\.send:121; its words are withheld \(rule 20\)",
        written,
    ), written


def test_a_traceback_with_a_line_added_is_withheld_whole():
    """The exception's own traceback with a line after it that looks like a frame: the
    text is not Python's, so none of it is kept."""
    try:
        raise ValueError(PLACEHOLDER)
    except ValueError:
        forged = traceback.format_exc() + f'  File "{PLACEHOLDER}", line 1, in run\n'
        written = _lifespan_record(forged)
    assert written == (
        "Library diagnostic at uvicorn.error.send:121; its words are withheld (rule 20)"
    )


@pytest.mark.parametrize(
    ("pathname", "func"),
    [
        pytest.param(str(BACKEND / "uvicorn" / "lifespan" / "on.py"), "send", id="another-file"),
        pytest.param(None, "startup", id="another-function"),
    ],
)
def test_uvicorn_s_other_records_keep_their_words(pathname, func):
    """A `uvicorn.error` record written anywhere but the lifespan's `send` keeps its words:
    uvicorn's own sentences, "Application startup failed. Exiting." among them."""
    for sentence in ("Application startup failed. Exiting.", "Waiting for application startup."):
        try:
            raise ValueError(PLACEHOLDER)
        except ValueError:
            assert _lifespan_record(sentence, pathname=pathname, func=func) == sentence


def test_an_exception_written_as_a_message_keeps_frames_and_type():
    """`logger.error(exc)` on `uvicorn.error`: the server's sentence with the record's code
    location, and the exception's frames and type, never its message."""
    exc = _caught(second_member)
    written = _lifespan_record(exc, func="startup")
    assert PLACEHOLDER not in written, written
    assert written == "Exception at uvicorn.error.startup:121\n" + _python_s_own(exc)


def test_an_exception_handed_beside_one_written_as_a_message_is_the_record_s():
    """`logger.error(exc, exc_info=other)`: the exception handed to the record is the one
    it keeps, frames and type; the one written as its message is withheld like any
    message."""
    written_as_message = _caught(first_member)
    handed = _caught(second_member)
    factory = PrivateLogRecords(logging.LogRecord)
    record = factory(
        "uvicorn.error",
        logging.ERROR,
        uvicorn_lifespan.__file__,
        121,
        written_as_message,
        (),
        _info(handed),
        "startup",
    )
    written = logging.Formatter("%(message)s").format(record)
    assert PLACEHOLDER not in written, written
    assert written == "Exception at uvicorn.error.startup:121\n" + _python_s_own(handed)


def _through_uvicorn_error(log) -> str:
    """What `log(logger)` writes on `uvicorn.error` through Python's own logger, the record
    factory in place, formatted as a handler would."""
    lines: list[str] = []

    class Collect(logging.Handler):
        def emit(self, record):
            lines.append(logging.Formatter("%(message)s").format(record))

    logger = logging.getLogger("uvicorn.error")
    handler = Collect()
    logger.addHandler(handler)
    # The suite's migrations run alembic's `fileConfig`, which disables every logger that
    # exists by then.
    disabled, logger.disabled = logger.disabled, False
    previous = logging.getLogRecordFactory()
    if not isinstance(previous, PrivateLogRecords):
        logging.setLogRecordFactory(PrivateLogRecords(previous))
    try:
        log(logger)
    finally:
        logger.removeHandler(handler)
        logger.disabled = disabled
        logging.setLogRecordFactory(previous)
    assert len(lines) == 1, lines
    return lines[0]


def test_an_exception_written_as_a_message_with_exc_info_and_nothing_handled_keeps_its_frames():
    """`logger.error(exc, exc_info=True)` with no exception being handled: logging hands
    the record `(None, None, None)`, which holds no exception, so the one written as the
    message is the record's, frames and type."""
    saved = _caught(second_member)
    assert sys.exception() is None
    written = _through_uvicorn_error(lambda logger: logger.error(saved, exc_info=True))
    assert PLACEHOLDER not in written, written
    location = re.match(r"Exception at uvicorn\.error\.<lambda>:\d+\n", written)
    assert location, written
    assert written[location.end() :] == _python_s_own(saved), written


def test_through_python_s_logger_an_exception_being_handled_is_the_record_s():
    """`logger.error(exc, exc_info=True)` while another exception is handled: logging
    hands that one, and it is the record's; the one written as the message is withheld."""
    saved = _caught(first_member)
    try:
        second_member()
    except ValueError as handled:
        written = _through_uvicorn_error(lambda logger: logger.error(saved, exc_info=True))
        caught = handled
    assert PLACEHOLDER not in written, written
    location = re.match(r"Exception at uvicorn\.error\.<lambda>:\d+\n", written)
    assert location, written
    assert written[location.end() :] == _python_s_own(caught), written


def test_an_exception_written_as_a_message_with_exc_info_false_keeps_its_frames():
    """`logger.error(exc, exc_info=False)`: logging leaves `False` on the record, which is no
    tuple to read a handed exception from, so the one written as the message is the
    record's, frames and type."""
    saved = _caught(second_member)
    written = _through_uvicorn_error(lambda logger: logger.error(saved, exc_info=False))
    assert PLACEHOLDER not in written, written
    location = re.match(r"Exception at uvicorn\.error\.<lambda>:\d+\n", written)
    assert location, written
    assert written[location.end() :] == _python_s_own(saved), written


def test_a_handed_exception_that_is_no_exception_subclass_is_the_record_s():
    """`logger.error(exc, exc_info=SystemExit(...))`: a handed `BaseException` that is not an
    `Exception` is still the record's, frames and type; the one written as the message is
    withheld."""
    saved = _caught(second_member)
    handed = _caught(lambda: _raise(SystemExit(PLACEHOLDER)))
    assert not isinstance(handed, Exception)
    written = _through_uvicorn_error(lambda logger: logger.error(saved, exc_info=handed))
    assert PLACEHOLDER not in written, written
    location = re.match(r"Exception at uvicorn\.error\.<lambda>:\d+\n", written)
    assert location, written
    assert written[location.end() :] == _python_s_own(handed), written
