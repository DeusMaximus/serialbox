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
"""

from __future__ import annotations

import asyncio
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

from app.log_hygiene import PrivateLogRecords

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


#: A real server's route runs a task group whose two tasks fail with the caller's text.
ROUTE_SCRIPT = """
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
sock = socket.socket(fileno=int(sys.argv[1]))
uvicorn.Server(uvicorn.Config(main.create_app(authorization=True), http="h11",
    proxy_headers=False, workers=1)).run(sockets=[sock])
"""


def test_under_a_real_server_a_route_s_task_group_names_each_failure(tmp_path):
    """Under a real uvicorn: the route's task group fails, the answer is a 500, and
    `uvicorn.error`'s "Exception in ASGI application" names each task's type and frame,
    never a message."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    logfile = tmp_path / "uvicorn.log"
    with logfile.open("w") as output:
        process = subprocess.Popen(
            [sys.executable, "-c", ROUTE_SCRIPT, str(listener.fileno()), PLACEHOLDER],
            pass_fds=(listener.fileno(),),
            stdout=output,
            stderr=subprocess.STDOUT,
            env={**os.environ, "AUTH_MODE": "local"},
            cwd=BACKEND,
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
    assert "builtins.ExceptionGroup: <omitted>" in logged, logged
    # The script runs from `-c`, so its frames have no source line.
    assert "builtins.ValueError: <omitted>" in logged and ", in import_rows\n" in logged, logged
    assert "builtins.KeyError: <omitted>" in logged and ", in fetch_document\n" in logged, logged
    assert PLACEHOLDER not in logged, logged
