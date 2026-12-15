"""What the api process writes outside the logging module (rule 20's "The process's
other loggers" and its known limit; #79).

#69 made every record the logging module writes keep only server-owned text. The
interpreter writes to stderr through six more channels, each of which prints an
exception's message or a warning's words as they are:

- `sys.excepthook`: an exception nothing caught in the main thread;
- `threading.excepthook`: an exception that ended a thread;
- `sys.unraisablehook`: "Exception ignored in …" (a finaliser, a generator or an async
  generator closed without a caller, at shutdown too, a weak reference's callback, an
  `atexit` callback), with the object's repr;
- `warnings.showwarning`: a warning's words and its source line;
- `logging.Handler.handleError`: a handler that failed, with the record's message and
  arguments;
- `traceback.print_exc`, called by `multiprocessing`'s bootstrap: an exception that ended
  a process it started, as uvicorn's `--reload` and `--workers N` import the app in one
  (#175).

`install_log_hygiene` (run by `app.main` before it imports anything else, #84, and again
by `create_app`) holds each one: its exception keeps frames and type, never a message,
and the words are the server's. Each channel is driven in a
process of its own that imports the app as uvicorn does, with the caller's text in the
message, and stderr is read whole. The same script without the app is the control: it
proves the row reaches the channel it names. The `migrate` service and the recovery CLI
install nothing. Recovery handles database failures itself (#237).

An import inside `app.main` that fails is held the same way (#84): the install is its
first statement, and `app.log_hygiene` imports no other module of the app's.
"""

from __future__ import annotations

import ast
import contextlib
import functools
import logging
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import types
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import IO, NamedTuple

import pytest

import mutation_test
from app import log_hygiene
from app.log_hygiene import PrivateLogRecords
from tests.child_database import reaches_the_configured
from tests.test_settings_errors import _child_env

#: The caller's text in every row: a value nothing the server keeps may hold.
PLACEHOLDER = "placeholder-credential-value"

BACKEND = Path(__file__).resolve().parents[1]

#: The server's record for a warning, as a literal: a test naming the fix's constant
#: fails to import against a tree without it, and masks the whole file.
WARNING_RECORD = "Warning at %s:%s: %s; its words are withheld (rule 20)"

#: A row: what the script does, and the lines the held channel must write.
CHANNELS: dict[str, tuple[str, tuple[str, ...]]] = {
    "main thread": (
        "def run_import():\n    raise RuntimeError('row failed: ' + PH)\nrun_import()\n",
        ("Uncaught exception; the process stops\n", ", in run_import\n"),
    ),
    "thread": (
        "import threading\n"
        "def import_rows():\n"
        "    raise ValueError('row failed: ' + PH)\n"
        "worker = threading.Thread(target=import_rows, name='importer')\n"
        "worker.start(); worker.join()\n",
        ("Exception in thread importer\n", ", in import_rows\n", "builtins.ValueError: <omitted>"),
    ),
    "finaliser": (
        "class Holder:\n"
        "    def __del__(self):\n"
        "        raise RuntimeError('finaliser failed: ' + PH)\n"
        "Holder()\n",
        ("Exception ignored in: builtins.function Holder.__del__\n", ", in __del__\n"),
    ),
    "generator": (
        "def rows():\n"
        "    try:\n"
        "        yield 1\n"
        "    finally:\n"
        "        raise RuntimeError('cleanup failed: ' + PH)\n"
        "reader = rows(); next(reader); del reader\n",
        ("Exception ignored in: builtins.generator rows\n", ", in rows\n"),
    ),
    "generator at shutdown": (
        "def rows():\n"
        "    try:\n"
        "        yield 1\n"
        "    finally:\n"
        "        raise RuntimeError('cleanup failed: ' + PH)\n"
        "reader = rows(); next(reader)\n",
        ("Exception ignored in: builtins.generator rows\n", ", in rows\n"),
    ),
    "async generator": (
        "async def rows():\n"
        "    try:\n"
        "        yield 1\n"
        "    finally:\n"
        "        raise RuntimeError('cleanup failed: ' + PH)\n"
        "reader = rows()\n"
        "try:\n"
        "    reader.asend(None).send(None)\n"
        "except StopIteration:\n"
        "    pass\n"
        "del reader\n",
        ("Exception ignored in: builtins.async_generator rows\n", ", in rows\n"),
    ),
    "weak reference callback": (
        "import weakref\n"
        "class Job:\n"
        "    def __repr__(self):\n"
        "        return 'Job for ' + PH\n"
        "    def forget(self, _ref):\n"
        "        raise RuntimeError('callback failed')\n"
        "class Row:\n"
        "    pass\n"
        "job = Job(); row = Row(); ref = weakref.ref(row, job.forget); del row\n",
        ("Exception ignored in: builtins.method Job.forget\n", ", in forget\n"),
    ),
    "atexit callback": (
        "import atexit\n"
        "def flush():\n"
        "    raise RuntimeError('flush failed: ' + PH)\n"
        "atexit.register(flush)\n",
        ("Exception ignored in atexit callback: builtins.function flush\n", ", in flush\n"),
    ),
    "warning": (
        "import warnings\nwarnings.warn('odd row: ' + PH)\n",
        ("Warning at <string>:", ": builtins.UserWarning; its words are withheld (rule 20)\n"),
    ),
    "captured warning": (
        "import logging, warnings\n"
        "logging.basicConfig()\n"
        "logging.captureWarnings(True)\n"
        "warnings.warn('odd row: ' + PH)\n",
        ("WARNING:py.warnings:Library diagnostic at py.warnings.", "; its words are withheld"),
    ),
    "handler failure": (
        "import logging\nlogging.getLogger('serialbox.importer').error('row %d', PH)\n",
        (
            "--- Logging error ---\n"
            "A handler failed to write the record at serialbox.importer.<module>:4.\n",
            "builtins.TypeError: <omitted>",
        ),
    ),
}

#: Every row but the warnings' carries an exception whose type is kept.
_TYPED = {"thread", "warning", "captured warning", "handler failure"}


def _stderr(script: str, *, held: bool) -> subprocess.CompletedProcess[str]:
    prelude = "import app.main\n" if held else ""
    return subprocess.run(
        [sys.executable, "-c", f"{prelude}PH = {PLACEHOLDER!r}\n{script}"],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=BACKEND,
        env={**os.environ, "AUTH_MODE": "local"},
    )


@pytest.mark.parametrize("channel", list(CHANNELS))
def test_a_channel_keeps_frames_and_type_and_never_the_message(channel):
    """Each channel, held: its record says the server's sentence, keeps the frames (the
    raising function's own) and the type, and stderr holds nothing of the caller's."""
    script, lines = CHANNELS[channel]
    result = _stderr(script, held=True)
    assert PLACEHOLDER not in result.stderr, result.stderr
    for line in lines:
        assert line in result.stderr, result.stderr
    if channel not in _TYPED:
        assert "builtins.RuntimeError: <omitted>" in result.stderr, result.stderr
    assert result.returncode == (1 if channel == "main thread" else 0), result.stderr


@pytest.mark.parametrize("channel", list(CHANNELS))
def test_unheld_the_channel_writes_the_message(channel):
    """The control: without the app, the same script writes the caller's text, so each
    row above reaches the channel it names."""
    result = _stderr(CHANNELS[channel][0], held=False)
    assert PLACEHOLDER in result.stderr, result.stderr


def _hook_args(**fields):
    return types.SimpleNamespace(**fields)


@pytest.fixture
def process_records():
    """What `serialbox.process` writes, formatted as the factory leaves it."""
    lines: list[str] = []

    class Collect(logging.Handler):
        def emit(self, record):
            lines.append(logging.Formatter().format(record))

    logger = logging.getLogger("serialbox.process")
    handler = Collect()
    logger.addHandler(handler)
    # The suite's migrations run alembic's `fileConfig`, which disables every logger
    # that exists by then; uvicorn's configuration disables none.
    disabled, logger.disabled = logger.disabled, False
    previous = logging.getLogRecordFactory()
    if not isinstance(previous, PrivateLogRecords):
        logging.setLogRecordFactory(PrivateLogRecords(previous))
    try:
        yield lines
    finally:
        logger.removeHandler(handler)
        logger.disabled = disabled
        logging.setLogRecordFactory(previous)


def _raised(message: str) -> RuntimeError:
    try:
        raise RuntimeError(message)
    except RuntimeError as exc:
        return exc


def test_an_unregistered_sentence_and_an_object_s_repr_are_not_kept(process_records):
    """A sentence CPython's source does not write is the default one, and an object that
    is not code is named by its type, never its repr."""

    class Row:
        def __repr__(self):
            return f"Row({PLACEHOLDER})"

    exc = _raised(PLACEHOLDER)
    log_hygiene._unraisable(
        _hook_args(
            err_msg=f"Exception ignored in {PLACEHOLDER}",
            object=Row(),
            exc_type=RuntimeError,
            exc_value=exc,
            exc_traceback=exc.__traceback__,
        )
    )
    (line,) = process_records
    assert line.startswith(
        "Exception ignored in: tests.test_outside_logging."
        "test_an_unregistered_sentence_and_an_object_s_repr_are_not_kept.<locals>.Row\n"
    ), line
    assert "builtins.RuntimeError: <omitted>" in line, line
    assert PLACEHOLDER not in line, line


def test_a_registered_sentence_is_kept(process_records):
    exc = _raised(PLACEHOLDER)
    log_hygiene._unraisable(
        _hook_args(
            err_msg="Exception ignored on threading shutdown",
            object=None,
            exc_type=RuntimeError,
            exc_value=exc,
            exc_traceback=exc.__traceback__,
        )
    )
    (line,) = process_records
    assert line.startswith("Exception ignored on threading shutdown: <unknown>\n"), line
    assert PLACEHOLDER not in line, line


def test_a_hook_handed_no_exception_names_its_type(process_records):
    """A hook may be handed a type without an exception object: the type stands for it."""
    log_hygiene._uncaught(ValueError, None, None)
    assert process_records == [
        "Uncaught exception; the process stops (builtins.ValueError: <omitted>)"
    ]


def test_a_thread_that_exits_writes_nothing(process_records):
    """`SystemExit` ends a thread silently, as the interpreter's own hook has it."""
    log_hygiene._thread_died(
        _hook_args(
            exc_type=SystemExit,
            exc_value=SystemExit(PLACEHOLDER),
            exc_traceback=None,
            thread=threading.current_thread(),
        )
    )
    assert process_records == []


def test_a_hook_whose_record_fails_writes_a_fixed_sentence(monkeypatch, capsys):
    """A hook never raises: an exception escaping it makes CPython print that one, with
    its message, so a failed record leaves one fixed sentence."""

    class Broken:
        def error(self, *args, **kwargs):
            raise RuntimeError(PLACEHOLDER)

    monkeypatch.setattr(log_hygiene, "_process_log", Broken())
    log_hygiene._uncaught(RuntimeError, _raised(PLACEHOLDER), None)
    assert capsys.readouterr().err == (
        "An exception was not reported: writing its record failed (rule 20).\n"
    )


@pytest.mark.parametrize(
    ("msg", "args"),
    [
        # logging.captureWarnings' own record: the warning's words, formatted.
        ("%s", (f"x.py:1: UserWarning: {PLACEHOLDER}\n",)),
        # The server's template, with something other than a place and a category.
        (WARNING_RECORD, ("x.py", "1", PLACEHOLDER)),
        (WARNING_RECORD, ("x.py", 1, ["UserWarning", PLACEHOLDER])),
        # Another template with the server's argument shape (a place, a line, a text):
        # only the server's own template is kept, whatever its arguments look like.
        ("%s:%s: %s", ("x.py", 1, PLACEHOLDER)),
    ],
)
def test_any_other_warning_record_keeps_its_place_and_not_its_words(msg, args):
    record = PrivateLogRecords(logging.LogRecord)(
        "py.warnings", logging.WARNING, __file__, 1, msg, args, None
    )
    assert record.msg == "Library diagnostic at %s; its words are withheld (rule 20)"
    assert record.args == (f"py.warnings.{record.funcName}:1",)
    assert PLACEHOLDER not in record.getMessage()


def test_the_server_s_warning_record_is_kept():
    record = PrivateLogRecords(logging.LogRecord)(
        "py.warnings",
        logging.WARNING,
        __file__,
        1,
        WARNING_RECORD,
        ("x.py", 7, "builtins.UserWarning"),
        None,
    )
    assert record.getMessage() == (
        "Warning at x.py:7: builtins.UserWarning; its words are withheld (rule 20)"
    )


#: Where the `migrate` service and the recovery CLI run: neither builds the app.
UNREACHABLE = "postgresql+asyncpg://nobody:unused@127.0.0.1:1/serialbox_unreachable"


@pytest.mark.parametrize(
    "command",
    [["-m", "alembic", "upgrade", "head"], ["-m", "app.auth.recovery", "list-principals"]],
    ids=["migrate", "recovery"],
)
def test_migrate_and_recovery_report_a_failed_connection_without_the_api_hooks(command):
    """A first start that can't reach the database fails in `migrate`, and its whole
    error is how the operator finds out why (the owner's call on PR #77). The
    recovery command gives connection advice without the driver text (#237)."""
    env = {**os.environ, "DATABASE_URL": UNREACHABLE}
    # A port nothing listens on, and a database that is not the configured one (#178).
    assert not reaches_the_configured(env)
    result = subprocess.run(
        [sys.executable, *command],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=BACKEND,
        env=env,
    )
    assert result.returncode == 1, result.stderr
    if command[1] == "app.auth.recovery":
        assert result.stdout == ""
        assert result.stderr == (
            "Could not connect to the database for `list-principals`. "
            "Check that the database is running and the connection settings are correct.\n"
        )
        return
    assert "Traceback (most recent call last):" in result.stderr, result.stderr
    assert "ConnectionRefusedError: [Errno " in result.stderr, result.stderr
    assert "Connect call failed" in result.stderr, result.stderr
    assert "Uncaught exception; the process stops" not in result.stderr, result.stderr
    assert "<omitted>" not in result.stderr, result.stderr


def test_the_hooks_are_installed_by_the_app_alone():
    """Importing what `migrate` and the recovery CLI import leaves the interpreter's
    hooks in place; building the app installs the server's."""
    probe = (
        "import logging, sys, threading, traceback, warnings\n"
        "def hooks():\n"
        "    return (sys.excepthook is sys.__excepthook__,\n"
        "            threading.excepthook is threading.__excepthook__,\n"
        "            sys.unraisablehook is sys.__unraisablehook__,\n"
        "            warnings.showwarning is warnings._showwarning_orig,\n"
        "            logging.Handler.handleError.__module__ == 'logging',\n"
        "            traceback.print_exc.__module__ == 'traceback')\n"
        "import app.auth.recovery, app.config, app.log_hygiene, app.models\n"
        "print(hooks())\n"
        "import app.main\n"
        "print(hooks())\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=BACKEND,
        env={**os.environ, "AUTH_MODE": "local"},
    )
    assert result.stdout.splitlines() == [
        "(True, True, True, True, True, True)",
        "(False, False, False, False, False, False)",
    ], result.stderr


#: uvicorn's command line as the image runs it (`Dockerfile`), through the launcher that
#: refuses a `UVICORN_` variable first (#217), on a port the system hands out. Each row's
#: import fails before it binds.
UVICORN = (
    "from app.launch import main\n"
    "main(['app.main:app', '--host', '127.0.0.1', '--port', '0',\n"
    "      '--no-proxy-headers', '--workers', '1'])\n"
)

#: A module of the app's whose import fails with the caller's text in its message, as a
#: module whose body raises does: `{target}` is the module.
FAILING_MODULE = (
    "import importlib.abc, importlib.util, sys\n"
    "class Failing(importlib.abc.MetaPathFinder, importlib.abc.Loader):\n"
    "    def find_spec(self, name, path=None, target=None):\n"
    "        return importlib.util.spec_from_loader(name, self) if name == {target!r} else None\n"
    "    def create_module(self, spec):\n"
    "        return None\n"
    "    def exec_module(self, module):\n"
    "        raise RuntimeError('module failed: ' + PH)\n"
    "sys.meta_path.insert(0, Failing())\n"
)

#: A module of the app's whose import ends the process with an exit (`SystemExit`), as a
#: line calling `sys.exit(code)` does: `{target}` is the module, `{code}` the exit's code
#: as Python source, which may name `TEXT` and `Unprintable` (whose `str()` raises with
#: `TEXT` in its message, from a line that does not spell it). Before it exits, the module
#: writes a file named after the process (`SpawnProcess-1`, `MainProcess`) to `{reached}`,
#: holding whether the hooks were in place: the proof, apart from what the process writes,
#: that each process the row starts reached the exit. Written as a process's
#: `sitecustomize`, it is in every process the row starts, a child `multiprocessing`
#: spawns included (#215).
EXITING_MODULE = (
    "import importlib.abc, importlib.util, multiprocessing, pathlib, sys, traceback\n"
    "TEXT = {text!r}\n"
    "REACHED = pathlib.Path({reached!r})\n"
    "class Unprintable:\n"
    "    def __str__(self):\n"
    "        return str(int(TEXT))\n"
    "class Exiting(importlib.abc.MetaPathFinder, importlib.abc.Loader):\n"
    "    def find_spec(self, name, path=None, target=None):\n"
    "        return importlib.util.spec_from_loader(name, self) if name == {target!r} else None\n"
    "    def create_module(self, spec):\n"
    "        return None\n"
    "    def exec_module(self, module):\n"
    "        from app import log_hygiene\n"
    "        held = sys.excepthook is log_hygiene._uncaught\n"
    "        held = held and traceback.print_exc is log_hygiene._child_ended\n"
    "        (REACHED / multiprocessing.current_process().name).write_text(str(held))\n"
    "        raise SystemExit({code})\n"
    "sys.meta_path.insert(0, Exiting())\n"
)

#: The text of the exit a row ends with: the caller's text, which a known limit prints.
EXIT_TEXT = "exit with " + PLACEHOLDER

#: The module whose import exits: the one `app.main` imports the reviewer's reproduction
#: exited in, after the install (#215).
EXITING_TARGET = "app.mcp"


def _exiting_site(tmp: Path, code: str) -> tuple[dict[str, str], Path]:
    """The environment that makes every process a row starts exit with `code` (Python
    source) while `app.main` imports `EXITING_TARGET`: a `sitecustomize` of the row's own,
    first on the path. And the directory each process that reached the exit writes to."""
    site, reached = tmp / "site", tmp / "reached"
    site.mkdir()
    reached.mkdir()
    (site / "sitecustomize.py").write_text(
        EXITING_MODULE.format(
            target=EXITING_TARGET, code=code, text=EXIT_TEXT, reached=str(reached)
        )
    )
    return {"PYTHONPATH": str(site)}, reached


def _reached(reached: Path) -> dict[str, str]:
    """Each process that reached the exit, by name, and whether the hooks were in place."""
    return {path.name: path.read_text() for path in reached.iterdir()}


#: A row: what makes an import inside `app.main` fail (a prelude, the environment), the
#: module whose import fails, and the type its record keeps. A library's settings read
#: the operator's environment when `app.main` imports the library (FastMCP's is the one
#: library settings object built at import, measured for #84), and pydantic's refusal
#: quotes the value; one of the app's own modules is the other kind. The app's module
#: is the first `app.main` imports after the install.
IMPORT_FAILURES: dict[str, tuple[str, dict[str, str], str, str]] = {
    "library settings": (
        "",
        {"FASTMCP_LOG_LEVEL": PLACEHOLDER},
        "fastmcp",
        "pydantic_core._pydantic_core.ValidationError: <omitted>",
    ),
    "app module": (
        FAILING_MODULE.format(target="app.error_codes"),
        {},
        "app.error_codes",
        "builtins.RuntimeError: <omitted>",
    ),
}


def _failed_import(script: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=BACKEND,
        env={**os.environ, "AUTH_MODE": "local", **env},
    )


@pytest.mark.parametrize("row", list(IMPORT_FAILURES))
def test_an_import_that_fails_inside_app_main_keeps_frames_and_type(row):
    """The api process as the image starts it, when an import inside `app.main` fails:
    the uncaught exception is the server's record, with the frames down through
    `app.main` and the type, and nothing of its message. pydantic writes the refused
    value in capitals, so the check ignores case."""
    prelude, env, _module, kept_type = IMPORT_FAILURES[row]
    result = _failed_import(f"PH = {PLACEHOLDER!r}\n{prelude}{UVICORN}", env)
    assert result.returncode == 1, result.stderr
    assert result.stderr.startswith("Uncaught exception; the process stops\n"), result.stderr
    assert f'{BACKEND / "app" / "main.py"}", line ' in result.stderr, result.stderr
    assert kept_type in result.stderr, result.stderr
    assert PLACEHOLDER not in result.stderr.lower(), result.stderr


@pytest.mark.parametrize("row", list(IMPORT_FAILURES))
def test_unheld_the_failed_import_writes_its_message(row):
    """The control: the same module imported without `app.main` fails with the caller's
    text in its message, so the row reaches the channel the test above reads."""
    prelude, env, module, _kept_type = IMPORT_FAILURES[row]
    result = _failed_import(f"PH = {PLACEHOLDER!r}\n{prelude}import {module}\n", env)
    assert result.returncode == 1, result.stderr
    assert "Traceback (most recent call last):" in result.stderr, result.stderr
    assert PLACEHOLDER in result.stderr.lower(), result.stderr


#: Rows that raise a `ValidationError` nothing catches, once `app.main` has built its
#: settings: neither is the refusal it holds (#149), so each keeps its frames and type and
#: no message. A model of the script's own, whose refusal quotes the caller's text
#: (pydantic's `input_value=`), and the app's own `Settings` built and refused again,
#: whose refusal quotes nothing: the same model and the same text, raised somewhere else.
#: Each with what its message says unheld.
AFTER_THE_START: dict[str, tuple[str, str]] = {
    "another model": (
        "from pydantic import BaseModel\nclass Row(BaseModel):\n    count: int\nRow(count=PH)\n",
        PLACEHOLDER,
    ),
    "settings refused elsewhere": (
        "from app.config import Settings\nSettings(_env_file=None, trusted_proxies=PH)\n",
        "TRUSTED_PROXIES entry 1 is not an IP address",
    ),
}


@pytest.mark.parametrize("row", list(AFTER_THE_START))
def test_a_validation_error_the_start_did_not_raise_keeps_no_message(row):
    """Only the refusal `app.main` raised building its settings is written as its text:
    the hook knows it by the object, never by its type or its model (#149)."""
    script, said = AFTER_THE_START[row]
    result = _stderr(script, held=True)
    assert result.returncode == 1, result.stderr
    assert result.stderr.startswith("Uncaught exception; the process stops\n"), result.stderr
    assert "pydantic_core._pydantic_core.ValidationError: <omitted>" in result.stderr
    assert "The settings were refused" not in result.stderr
    assert said not in result.stderr, result.stderr
    assert "validation error" not in result.stderr, result.stderr


@pytest.mark.parametrize("row", list(AFTER_THE_START))
def test_unheld_the_validation_error_writes_its_message(row):
    """The control: without the app the same row writes its message, so the row above
    reaches the channel and has a message to withhold."""
    script, said = AFTER_THE_START[row]
    result = _stderr(script, held=False)
    assert result.returncode == 1, result.stderr
    assert said in result.stderr, result.stderr


def _settings_refused(monkeypatch, value: str):
    from pydantic import ValidationError

    from app.config import Settings

    monkeypatch.setenv("TRUSTED_PROXIES", value)
    try:
        Settings(_env_file=None)
    except ValidationError as refused:
        return refused
    raise AssertionError("the settings were not refused")


def test_the_held_refusal_is_its_own_text_in_one_record(monkeypatch, process_records):
    """The refusal `app.main` holds is written as the server's sentence and its own text,
    and no uncaught-exception record beside it."""
    monkeypatch.setattr(log_hygiene, "_settings_refusal", None)
    refused = _settings_refused(monkeypatch, "192.0.2.0/33")
    log_hygiene.hold_settings_refusal(refused)
    log_hygiene._uncaught(type(refused), refused, refused.__traceback__)
    assert process_records == ["The settings were refused; the process stops\n" + str(refused)]
    assert "TRUSTED_PROXIES entry 1 is not an IP address or a CIDR range" in process_records[0]
    assert "192.0.2" not in process_records[0]


def test_a_refusal_with_the_same_text_is_not_the_held_one(monkeypatch, process_records):
    """Another refusal of the same model, with the same text, is not the one held: it is
    known by the object, so it keeps its frames and type and no message."""
    monkeypatch.setattr(log_hygiene, "_settings_refusal", None)
    log_hygiene.hold_settings_refusal(_settings_refused(monkeypatch, "192.0.2.0/33"))
    other = _settings_refused(monkeypatch, "192.0.2.0/33")
    log_hygiene._uncaught(type(other), other, other.__traceback__)
    (line,) = process_records
    assert line.startswith("Uncaught exception; the process stops\n"), line
    assert line.endswith("pydantic_core._pydantic_core.ValidationError: <omitted>"), line
    assert "TRUSTED_PROXIES" not in line, line


def test_only_a_validation_error_is_held(monkeypatch, process_records):
    """What is handed over is held only when it is a `ValidationError`: any other
    exception keeps no message, even handed over."""
    monkeypatch.setattr(log_hygiene, "_settings_refusal", None)
    exc = _raised(PLACEHOLDER)
    log_hygiene.hold_settings_refusal(exc)
    log_hygiene._uncaught(RuntimeError, exc, exc.__traceback__)
    (line,) = process_records
    assert line.startswith("Uncaught exception; the process stops\n"), line
    assert PLACEHOLDER not in line, line


def test_the_install_is_app_main_s_first_statement():
    """`app.main`'s first two statements import the hygiene and install it, so nothing it
    imports comes first: not one of the app's own modules, and not a library whose import
    happens not to fail in the rows above. A comment above them is no statement."""
    tree = ast.parse((BACKEND / "app" / "main.py").read_text())
    first, second = tree.body[:2]
    assert isinstance(first, ast.ImportFrom), ast.dump(first)
    assert (first.module, first.level) == ("app.log_hygiene", 0), ast.dump(first)
    assert [(alias.name, alias.asname) for alias in first.names] == [
        ("install_log_hygiene", None)
    ], ast.dump(first)
    assert isinstance(second, ast.Expr), ast.dump(second)
    call = second.value
    assert isinstance(call, ast.Call), ast.dump(second)
    assert isinstance(call.func, ast.Name), ast.dump(second)
    assert call.func.id == "install_log_hygiene", ast.dump(second)
    assert (call.args, call.keywords) == ([], []), ast.dump(second)


def test_importing_the_hygiene_pulls_in_no_other_app_module():
    """`app.main` installs the hygiene before it imports anything else, so the module
    that installs it imports no other module of the app's: one that did would fail, if
    it failed, before the install."""
    probe = (
        "import sys\n"
        "import app.log_hygiene\n"
        "print(sorted(m for m in sys.modules if m == 'app' or m.startswith('app.')))\n"
    )
    result = _failed_import(probe, {})
    assert result.stdout.splitlines() == ["['app', 'app.log_hygiene']"], result.stderr


def test_a_hook_installed_later_stays_in_charge():
    """The hooks go in once per process: a hook something installs after the app is
    built (pytest's, in the suite) is still in place after the app is built again."""
    probe = (
        "import logging, sys, threading, traceback, warnings\n"
        "import app.main\n"
        "from app.log_hygiene import install_log_hygiene\n"
        "def later(*args):\n"
        "    pass\n"
        "sys.excepthook = threading.excepthook = sys.unraisablehook = later\n"
        "warnings.showwarning = logging.Handler.handleError = traceback.print_exc = later\n"
        "install_log_hygiene()\n"
        "app.main.create_app()\n"
        "print((sys.excepthook is later, threading.excepthook is later,\n"
        "       sys.unraisablehook is later, warnings.showwarning is later,\n"
        "       logging.Handler.handleError is later, traceback.print_exc is later))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=BACKEND,
        env={**os.environ, "AUTH_MODE": "local"},
    )
    assert result.stdout.splitlines() == ["(True, True, True, True, True, True)"], result.stderr


# --- an exception that ends a process `multiprocessing` started (#175) ------------------

#: uvicorn's command line in the two shapes that import the app in a process
#: `multiprocessing` starts, and how many children each starts at once. Neither is the
#: shipped command, which runs one worker in its own process and refuses `UVICORN_RELOAD`
#: (#217); a developer passes `--reload`. The launcher refuses `--workers` above one
#: (#216), so these rows start uvicorn directly, the route rule 20 names a known limit,
#: where a child's record is still written (`tests/test_uvicorn_environment.py` holds the
#: launcher's refusal and this route's restarts). The reloader watches a directory of the
#: row's own, so nothing the suite writes restarts it.
SPAWNED: dict[str, tuple[tuple[str, ...], int]] = {
    "workers": (("--workers", "2"), 2),
    "reload": (("--reload", "--reload-dir", "{watched}"), 1),
}

#: The setting each row refuses. FastMCP's settings, built when `app.main` imports the
#: library, quote the value; the api's own quote nothing, and their refusal is the one
#: uncaught exception that keeps its words (#149).
SPAWNED_REFUSALS: dict[str, dict[str, str]] = {
    "library settings": {"FASTMCP_LOG_LEVEL": PLACEHOLDER},
    "api settings": {"TRUSTED_PROXIES": PLACEHOLDER},
}

#: The api's refusal of `SPAWNED_REFUSALS`' row, as the shipped command writes it: the
#: server's sentence, then the refusal's own text.
SPAWNED_SETTINGS_RECORD = (
    "The settings were refused; the process stops\n"
    "1 validation error for Settings\n"
    "trusted_proxies\n"
    "  Value error, TRUSTED_PROXIES entry 1 is not an IP address or a CIDR range"
    " [type=value_error]\n"
)

#: The last line of what a child writes as it ends: the type with no message, held; the
#: footer pydantic ends an error with, in the api's refusal and in any text unheld; an
#: exit's text, which the bootstrap writes (#215).
_CHILD_END = re.compile(
    r"^(?:\S+ValidationError: <omitted>|    For further information visit \S+|"
    + re.escape(EXIT_TEXT)
    + r")$",
    re.M,
)


#: What a supervisor runs under (#222): the leader of a process group of its own, in a
#: session of its own, which starts the command it is given in that group and ends when it
#: ends. Its standard input is the read end of a pipe whose write end the runner alone
#: holds, so the kernel closes it when the runner goes, however it goes: an exit, a ^C,
#: SIGTERM, which ends a process without running a `finally`, or SIGKILL, which the
#: mutation harness sends a run's session at its limit and which cannot reach a group in
#: another session. Then the keeper kills the group it leads, the supervisor and every
#: child it started, and itself; it names the group by its own id, so the kill reaches
#: that group or none. SIGTERM, which the runner's own stop sends the whole group, it
#: outlasts until the supervisor has stopped, so the runner's wait ends when the supervisor
#: has written its last. It ends with the command's status, so a command that ends on its
#: own is read as it ended (#216). `-I`: the row's environment is the supervisor's, and
#: the keeper reads none of it.
KEEPER = (
    "import os, signal, subprocess, sys, threading\n"
    "signal.signal(signal.SIGTERM, lambda *_: None)\n"
    "server = subprocess.Popen(sys.argv[1:], stdin=subprocess.DEVNULL)\n"
    "def lifeline():\n"
    "    while os.read(0, 512):\n"
    "        pass\n"
    "    os.killpg(os.getpid(), signal.SIGKILL)\n"
    "threading.Thread(target=lifeline, daemon=True).start()\n"
    "sys.exit(server.wait())\n"
)


@contextlib.contextmanager
def _supervised(
    command: list[str],
    env: dict[str, str],
    stdout: IO[bytes],
    stderr: IO[bytes],
    cwd: Path = BACKEND,
) -> Iterator[subprocess.Popen[bytes]]:
    """`command` under `KEEPER`, in a session of its own, from `cwd`, until the block
    ends; the process given is the keeper. Then its group is stopped whole: SIGTERM, and
    SIGKILL if it has not ended 15 seconds later. A `finally` runs only when Python
    unwinds; whatever ends the runner without unwinding it ends the group through the
    keeper's lifeline."""
    process = subprocess.Popen(
        [sys.executable, "-I", "-c", KEEPER, *command],
        cwd=cwd,
        env=env,
        stdin=subprocess.PIPE,
        stdout=stdout,
        stderr=stderr,
        start_new_session=True,
    )
    try:
        yield process
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGTERM)
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
        process.stdin.close()


def _at_once[K, V](calls: dict[K, Callable[[], V]]) -> dict[K, V]:
    """What each call returned, each run on a thread of its own, all at a time; the first
    call, in `calls`' order, that raised raises here. The threads are daemons (#222): a ^C,
    which unwinds the runner's main thread, ends the runner without waiting for the calls,
    as a thread pool's exit would for as long as a call waits, and every supervisor a call
    started goes with the runner, through its keeper."""
    results: dict[K, V] = {}
    errors: dict[K, BaseException] = {}

    def call(key: K, function: Callable[[], V]) -> None:
        try:
            results[key] = function()
        except BaseException as error:  # raised on the runner's thread, below
            errors[key] = error

    threads = [threading.Thread(target=call, args=item, daemon=True) for item in calls.items()]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    for key in calls:
        if key in errors:
            raise errors[key]
    return {key: results[key] for key in calls}


def _spawned(
    shape: str, overrides: dict[str, str], tmp: Path, exit_code: str | None = None
) -> tuple[str, str, dict[str, str]]:
    """Both streams of uvicorn in `shape`, read once every child it starts at once has
    written what it ends with, or after 90 seconds. Then its process group is stopped
    (`_supervised`): the parent never exits on its own, since it restarts a child that
    dies (`--workers`) or waits for a change (`--reload`). With `exit_code` (Python
    source), each child exits with it while `app.main` imports `EXITING_TARGET`, and the
    run also waits until each child it starts at once (`SpawnProcess-1` to `-N`, a restart
    being a later number) has said it reached the exit; what each said is the third value
    (#215)."""
    flags, children = SPAWNED[shape]
    watched = tmp / "watched"
    watched.mkdir()
    initial = {f"SpawnProcess-{number}" for number in range(1, children + 1)}
    reached = None
    if exit_code is not None:
        site, reached = _exiting_site(tmp, exit_code)
        overrides = {**overrides, **site}
    env = {**os.environ, **_child_env({"AUTH_MODE": "local", **overrides})}
    # The child fails before it connects; were it to serve, it reaches the suite's own.
    assert not reaches_the_configured(env)
    command = [
        sys.executable,
        "-m",
        "uvicorn",
        "app.main:app",
        "--host",
        "127.0.0.1",
        "--port",
        "0",
        "--no-proxy-headers",
        *(flag.format(watched=watched) for flag in flags),
    ]
    out, err = tmp / "stdout", tmp / "stderr"
    with (
        out.open("ab") as stdout,  # appended: two children write
        err.open("ab") as stderr,
        _supervised(command, env, stdout, stderr) as process,
    ):
        deadline = time.monotonic() + 90
        while (
            (
                len(_CHILD_END.findall(err.read_text())) < children
                or (reached is not None and not initial <= set(_reached(reached)))
            )
            and process.poll() is None
            and time.monotonic() < deadline
        ):
            time.sleep(0.2)
    return out.read_text(), err.read_text(), _reached(reached) if reached else {}


@pytest.fixture(scope="module")
def spawned_runs(tmp_path_factory) -> dict[tuple[str, str], tuple[str, str, dict[str, str]]]:
    """Every shape with every refusal, run once, all at a time: each is its own process
    group, and each costs a few seconds, most of it the child's import. A child of the
    `text exit` rows refuses nothing and exits with `EXIT_TEXT` instead (#215)."""
    rows = {
        (shape, refusal): (overrides, None)
        for shape in SPAWNED
        for refusal, overrides in SPAWNED_REFUSALS.items()
    } | {(shape, "text exit"): ({}, "TEXT") for shape in SPAWNED}
    return _at_once(
        {
            row: functools.partial(
                _spawned, row[0], overrides, tmp_path_factory.mktemp(row[0]), exit_code
            )
            for row, (overrides, exit_code) in rows.items()
        }
    )


@pytest.mark.parametrize("shape", list(SPAWNED))
def test_a_spawned_child_s_uncaught_exception_keeps_frames_and_type(spawned_runs, shape):
    """Under `--workers 2` and `--reload` the app is imported in a child `multiprocessing`
    started, whose bootstrap prints what ended it with `traceback.print_exc()`. Held, each
    child writes the record the shipped command writes, whole: the frames down through
    `app.main` and the type, and nothing of the message, in either stream. pydantic writes
    the refused value in capitals, so the check ignores case."""
    out, err, _reached = spawned_runs[shape, "library settings"]
    _flags, children = SPAWNED[shape]
    assert PLACEHOLDER not in (out + err).lower(), err
    records = err.count("Uncaught exception; the process stops\n")
    assert records >= children, err
    assert err.count("Process SpawnProcess-") >= children, err
    # Each record is one write, so it is there whole or not at all.
    assert err.count("\npydantic_core._pydantic_core.ValidationError: <omitted>\n") == records
    assert f'{BACKEND / "app" / "main.py"}", line ' in err, err
    assert "validation error" not in err and "For further information" not in err, err
    assert out == ""


@pytest.mark.parametrize("shape", list(SPAWNED))
def test_a_spawned_child_s_settings_refusal_is_its_own_text_in_one_record(spawned_runs, shape):
    """The api's own refusal, in a spawned child, is the one record the shipped command
    writes, once for each child each time it starts, and nothing else of the exception."""
    out, err, _reached = spawned_runs[shape, "api settings"]
    _flags, children = SPAWNED[shape]
    records = err.count(SPAWNED_SETTINGS_RECORD)
    assert records >= children, err
    assert err.count("The settings were refused") == records, err
    assert err.count("Process SpawnProcess-") >= children, err
    assert "Traceback" not in err and "Uncaught exception" not in err, err
    assert "<omitted>" not in err and PLACEHOLDER not in (out + err).lower(), err
    assert out == ""


@pytest.mark.parametrize("shape", list(SPAWNED))
def test_a_spawned_child_s_text_exit_is_printed_as_its_text(spawned_runs, shape):
    """A known limit, pinned (#215): an exit that ends a child reaches neither the
    bootstrap's call to `print_exc` nor any hook, since the bootstrap handles `SystemExit`
    first, and a code that is text it writes as that text, on a line of its own, and nothing
    else of the exit: no `Process` line, no record, no frames. Every other line is uvicorn's
    parent's own, and stdout is empty. Each child the parent started at once said, apart
    from what it wrote, that it reached the exit with the hooks in place, so no line here is
    a restart's standing in for a child that never got there."""
    out, err, reached = spawned_runs[shape, "text exit"]
    _flags, children = SPAWNED[shape]
    initial = {f"SpawnProcess-{number}": "True" for number in range(1, children + 1)}
    assert {name: reached.get(name) for name in initial} == initial, reached
    lines = err.splitlines()
    assert lines.count(EXIT_TEXT) >= children, err
    others = [line for line in lines if line != EXIT_TEXT]
    assert [line for line in others if not line.startswith("INFO:     ")] == [], err
    assert out == ""


# --- a runner that ends while a supervisor is up (#222) --------------------------------

#: The exit a stalled row's children are held at: each sleeps for an hour while `app.main`
#: imports `EXITING_TARGET`, having said it reached it, so its supervisor is up, and its
#: children with it, for as long as the run that started it waits.
STALL = "__import__('time').sleep(3600)"

#: A runner's one test, in a directory of its own (`{root}`): a supervisor of each shape,
#: started through `_spawned` and `_at_once` as `spawned_runs` starts them, each child held
#: at `STALL`, so the test waits on them for `_spawned`'s 90 seconds. It writes the
#: runner's process id first. The runner inherits the suite's own database as
#: `DATABASE_URL`, which the suite's conftest set; the probe names it as a session of its
#: own is told it, so the conftest it imports reads the configured database from `.env`
#: again and the children's guard (`tests/child_database.py`) holds. Nothing in it
#: connects: the conftest is imported, never a plugin, and every child stalls first.
RUNNER_PROBE = """
import functools, os, sys
from pathlib import Path
os.environ["TEST_DATABASE_URL"] = os.environ.pop("DATABASE_URL")
os.environ.pop("DATABASE_POOL", None)
sys.path.insert(0, {backend!r})
from tests import test_outside_logging as rows
ROOT = Path({root!r})

def test_supervisors_up():
    (ROOT / "runner").write_text(str(os.getpid()))
    for shape in rows.SPAWNED:
        (ROOT / shape).mkdir()
    rows._at_once({{
        shape: functools.partial(rows._spawned, shape, {{}}, ROOT / shape, rows.STALL)
        for shape in rows.SPAWNED
    }})
"""

#: The mutation harness's limit for a run of `RUNNER_PROBE`: well past the few seconds
#: every supervisor takes to be up, so the limit stops a run that has them up.
RUNNER_LIMIT = 20

#: How a runner of `RUNNER_PROBE` is ended once every supervisor it started is up, and how
#: its parent reads the end: SIGTERM, to the runner alone, which ends it without running a
#: `finally`; SIGINT, to the runner alone, which pytest reads as an interrupt and ends the
#: session with status 2 while `_at_once`'s threads still wait; and the mutation harness's
#: limit, which stops the run's session whole with SIGKILL.
ENDINGS: dict[str, str] = {
    "SIGTERM": "status -15",
    "SIGINT": "status 2",
    "limit": f"stopped at the limit of {RUNNER_LIMIT}s",
}

#: The runner: pytest with none of the suite's own options or colours, so its run reads as
#: the harness's does.
RUNNER = [
    "env",
    *("-u", "PYTEST_ADDOPTS", "-u", "FORCE_COLOR", "-u", "PY_COLORS"),
    *(sys.executable, "-m", "pytest", "-p", "no:cacheprovider"),
]


def _processes() -> list[tuple[int, int, int, str]]:
    """Every process, as `ps` lists it: its id, its parent's, its group's, its state."""
    listing = subprocess.run(
        ["ps", "-A", "-o", "pid=,ppid=,pgid=,stat="],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    ).stdout
    rows = (line.split(None, 3) for line in listing.splitlines() if line.strip())
    return [(int(pid), int(ppid), int(pgid), stat) for pid, ppid, pgid, stat in rows]


def _alive(groups: list[int]) -> dict[int, list[int]]:
    """The processes of each group that have not ended. A zombie has ended: it waits only
    for whoever reaps it."""
    found: dict[int, list[int]] = {group: [] for group in groups}
    for pid, _parent, group, state in _processes():
        if group in found and not state.startswith("Z"):
            found[group].append(pid)
    return found


class Ended(NamedTuple):
    #: Each group a process the runner started leads, as the runner was ended, with the
    #: processes in each.
    before: dict[int, list[int]]
    #: How the runner ended, as its parent read it (`ENDINGS`), or that it had not.
    ended: str
    #: What was left of each group, read until none was left or for 10 seconds.
    after: dict[int, list[int]]
    #: Everything the runner wrote, for a failure's message.
    output: str


def _end_a_runner(ending: str, root: Path) -> Ended:
    """A runner of `RUNNER_PROBE`, ended by `ending` once every supervisor it started is
    up and every child each started at once has said it reached the stall. The runner is
    in this run's own group, never a session of its own, so a kill of this run reaches it;
    the harness's run is `run()`'s, which stops it. Whatever is left goes when this ends:
    the runner, and each group it started, stopped only while it has a process, so its id
    is still its own (#222)."""
    (root / "test_probe.py").write_text(RUNNER_PROBE.format(backend=str(BACKEND), root=str(root)))
    runner = thread = None
    outcome: dict[str, mutation_test.Outcome] = {}
    groups: list[int] = []
    if ending == "limit":
        thread = threading.Thread(
            target=lambda: outcome.update(
                run=mutation_test.run(
                    "supervisors_up",
                    ["test_probe.py"],
                    limit=RUNNER_LIMIT,
                    cwd=root,
                    pytest=[*RUNNER, f"--rootdir={root}"],
                )
            ),
            daemon=True,
        )
        thread.start()
    else:
        with (root / "output").open("w") as output:
            runner = subprocess.Popen(
                [*RUNNER, f"--rootdir={root}", "-q", "test_probe.py"],
                cwd=root,
                stdout=output,
                stderr=subprocess.STDOUT,
            )
    children = {
        shape: [root / shape / "reached" / f"SpawnProcess-{n}" for n in range(1, count + 1)]
        for shape, (_flags, count) in SPAWNED.items()
    }
    try:
        deadline = time.monotonic() + 60
        while not all(path.exists() for paths in children.values() for path in paths):
            running = thread.is_alive() if thread else runner.poll() is None
            if not running or time.monotonic() > deadline:
                break
            time.sleep(0.1)
        written = (root / "runner").read_text() if (root / "runner").exists() else ""
        # No id, no group: never 0, which `killpg` reads as this process's own group.
        if written.isdigit() and int(written) > 1:
            pid = int(written)
            groups = [
                child
                for child, parent, group, _state in _processes()
                if parent == pid and child == group
            ]
        before = _alive(groups)
        if thread:
            thread.join()
            ended = outcome["run"].summary if "run" in outcome else "no run"
        else:
            runner.send_signal(getattr(signal, ending))
            try:
                runner.wait(timeout=20)
                ended = f"status {runner.returncode}"
            except subprocess.TimeoutExpired:
                ended = "still running 20 seconds later"
        deadline = time.monotonic() + 10
        after = _alive(groups)
        while any(after.values()) and time.monotonic() < deadline:
            time.sleep(0.1)
            after = _alive(groups)
    finally:
        for group in groups:
            # A group whose last process ended since it was read: gone, or, on macOS,
            # EPERM while what is left waits to be reaped.
            if _alive([group])[group]:
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(group, signal.SIGKILL)
        if runner is not None:
            runner.kill()
            runner.wait()
        if thread is not None:
            thread.join()
    files = [root / "output"] if runner else []
    files += sorted(root.glob("*/stderr"))
    output = "\n".join(f"{path}:\n{path.read_text()}" for path in files if path.exists())
    return Ended(before, ended, after, output)


@pytest.fixture(scope="module")
def ended_runners(tmp_path_factory) -> dict[str, Ended]:
    """Each ending, once, all at a time: each runner has a directory of its own, and each
    supervisor a group of its own."""
    return _at_once(
        {
            ending: functools.partial(_end_a_runner, ending, tmp_path_factory.mktemp(ending))
            for ending in ENDINGS
        }
    )


@pytest.mark.skipif(shutil.which("ps") is None, reason="no `ps` to list a group's processes")
@pytest.mark.parametrize("ending", list(ENDINGS))
def test_a_runner_s_supervisors_go_with_it_however_it_ends(ended_runners, ending):
    """A runner ended while a supervisor of each shape is up, by SIGTERM, by an interrupt
    while `_at_once`'s threads wait, or by the mutation harness's limit, leaves no process
    of any group it started (#222). Each supervisor was up as the runner ended: a group of
    its own, led by a process the runner started, with the supervisor and its children in
    it. The runner ended as `ENDINGS` has it: a runner that waits on its threads after an
    interrupt is still running when it should have ended."""
    before, ended, after, output = ended_runners[ending]
    assert len(before) == len(SPAWNED), (before, output)
    # The keeper, the supervisor and at least one child: what the group holds once up.
    assert all(len(processes) >= 3 for processes in before.values()), (before, output)
    assert ended == ENDINGS[ending], output
    assert after == {group: [] for group in before}, (after, output)


#: A supervisor that takes a second to stop once it is asked, and says when it is up and
#: when it has stopped.
SLOW_TO_STOP = (
    "import signal, sys, time\n"
    "def stop(*_):\n"
    "    time.sleep(1)\n"
    "    print('stopped', flush=True)\n"
    "    sys.exit(0)\n"
    "signal.signal(signal.SIGTERM, stop)\n"
    "print('up', flush=True)\n"
    "time.sleep(60)\n"
)


@pytest.mark.skipif(shutil.which("ps") is None, reason="no `ps` to list a group's processes")
def test_the_runner_s_stop_ends_once_the_supervisor_has_stopped(tmp_path):
    """`_supervised`'s own stop sends the group SIGTERM, which the keeper outlasts: the
    block ends once the supervisor has stopped and written its last, and nothing of its
    group is left (#222). A keeper that ended at the signal would end the wait at once,
    with the supervisor still stopping."""
    out, err = tmp_path / "stdout", tmp_path / "stderr"
    command = [sys.executable, "-c", SLOW_TO_STOP]
    with (
        out.open("wb") as stdout,
        err.open("wb") as stderr,
        _supervised(command, dict(os.environ), stdout, stderr) as process,
    ):
        deadline = time.monotonic() + 30
        while out.read_text() != "up\n" and time.monotonic() < deadline:
            time.sleep(0.05)
    group = process.pid
    written, left = out.read_text(), _alive([group])[group]
    deadline = time.monotonic() + 10  # what is left stops on its own, a second later
    while _alive([group])[group] and time.monotonic() < deadline:
        time.sleep(0.1)
    assert (written, left) == ("up\nstopped\n", []), err.read_text()


#: A process `multiprocessing` starts that imports one module and nothing else: the
#: bootstrap's channel without uvicorn. `{module}` is the module.
SPAWN_IMPORT = (
    "import importlib, multiprocessing\n"
    "child = multiprocessing.get_context('spawn').Process(\n"
    "    target=importlib.import_module, args=({module!r},))\n"
    "child.start()\n"
    "child.join()\n"
    "print(child.exitcode)\n"
)


@pytest.mark.parametrize(
    ("module", "held"), [("app.main", True), ("fastmcp", False)], ids=["app", "control"]
)
def test_a_spawned_child_is_held_once_it_imports_the_app(module, held):
    """The control: a child that imports the library alone fails with the caller's text,
    printed by the bootstrap, so the rows above reach a channel with a message to withhold.
    A child that imports the app installs the hold first and keeps no message."""
    env = {**os.environ, **_child_env({"AUTH_MODE": "local", "FASTMCP_LOG_LEVEL": PLACEHOLDER})}
    assert not reaches_the_configured(env)
    result = subprocess.run(
        [sys.executable, "-c", SPAWN_IMPORT.format(module=module)],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=BACKEND,
        env=env,
    )
    assert result.stdout == "1\n", result.stderr  # the child ended with the exception
    assert result.stderr.startswith("Process SpawnProcess-1:\n"), result.stderr
    if held:
        assert result.stderr.startswith(
            "Process SpawnProcess-1:\nUncaught exception; the process stops\n"
        ), result.stderr
        assert PLACEHOLDER not in result.stderr.lower(), result.stderr
    else:
        assert "Uncaught exception" not in result.stderr, result.stderr
        assert PLACEHOLDER in result.stderr.lower(), result.stderr


def test_any_other_caller_of_print_exc_gets_the_interpreter_s_own(capsys):
    """Only the bootstrap's call is the hook's: a library that prints the exception it
    is handling, as it asked, is not told the process stops."""
    try:
        raise RuntimeError("row failed: " + PLACEHOLDER)
    except RuntimeError:
        log_hygiene._child_ended()
    err = capsys.readouterr().err
    assert err.startswith("Traceback (most recent call last):\n"), err
    assert err.endswith(f"RuntimeError: row failed: {PLACEHOLDER}\n"), err
    assert "Uncaught exception" not in err, err


# --- an exit that ends the process (#215) ----------------------------------------------

#: Each exit a row ends with: its code as Python source, the process's status, all that the
#: one process's standard error holds, and the child's, where it differs, as the first and
#: last lines of the held record it writes. The interpreter in the one process and the
#: bootstrap in a child read the ordinary codes alike: text is written as that text, with
#: the status 1; None and the integers below write nothing, None as the status 0 and an
#: integer as its low eight bits, as Linux and macOS keep a status (#215). Two codes are
#: known to part them: `2**100`, too large for a status, is 255 in both, and the child
#: alone also writes an exception Python ignored; a code whose `str()` raises is a bare line
#: break in the one process, and in the child an uncaught exception, held. Both of the
#: child's are held records: frames and types. No other integer too large for a status is
#: a row, and rule 20 claims none.
EXITS: dict[str, tuple[str, int, str, tuple[str, str] | None]] = {
    "text": ("TEXT", 1, EXIT_TEXT + "\n", None),
    "integer": ("3", 3, "", None),
    "None": ("None", 0, "", None),
    "negative": ("-2", 254, "", None),
    "past 255": ("256", 0, "", None),
    "too large": (
        "2**100",
        255,
        "",
        ("Exception ignored in: builtins.module", "builtins.SystemError: <omitted>"),
    ),
    "unprintable": (
        "Unprintable()",
        1,
        "\n",
        ("Uncaught exception; the process stops", "builtins.UnboundLocalError: <omitted>"),
    ),
}

#: The two shapes an exit ends: the shipped command's one process, and a child
#: `multiprocessing` starts that imports the app, whose parent prints its exit status.
#: Each process is named as it says it reached the exit.
EXIT_SHAPES: dict[str, tuple[str, str]] = {
    "one process": (UVICORN, "MainProcess"),
    "child": (SPAWN_IMPORT.format(module="app.main"), "SpawnProcess-1"),
}


def _exited(
    script: str, code: str, tmp: Path
) -> tuple[subprocess.CompletedProcess[str], dict[str, str]]:
    site, reached = _exiting_site(tmp, code)
    env = {**os.environ, **_child_env({"AUTH_MODE": "local", **site})}
    # The process exits before it connects; were it to serve, it reaches the suite's own.
    assert not reaches_the_configured(env)
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=BACKEND,
        env=env,
    )
    return result, _reached(reached)


@pytest.fixture(scope="module")
def exit_runs(
    tmp_path_factory,
) -> dict[tuple[str, str], tuple[subprocess.CompletedProcess[str], dict[str, str]]]:
    """Every shape with every exit, run once, all at a time."""
    rows = [(shape, code) for shape in EXIT_SHAPES for code in EXITS]
    with ThreadPoolExecutor(max_workers=len(rows)) as pool:
        runs = {
            row: pool.submit(
                _exited,
                EXIT_SHAPES[row[0]][0],
                EXITS[row[1]][0],
                tmp_path_factory.mktemp("exit"),
            )
            for row in rows
        }
    return {row: run.result() for row, run in runs.items()}


@pytest.mark.parametrize("code", list(EXITS))
@pytest.mark.parametrize("shape", list(EXIT_SHAPES))
def test_an_exit_s_status_and_what_each_shape_writes(exit_runs, shape, code):
    """An exit raised once the hooks are in, while `app.main` imports `EXITING_TARGET`, is
    no uncaught exception as it ends the process: no hook sees it, in either shape (#215).
    The process said it reached the exit, with the hooks in place, apart from what it
    wrote. Its status, and what its standard error holds, are `EXITS`' row: the known limit
    rule 20 states for text, nothing for an integer or None, and for the two codes the
    readers part at, the one process's text and the child's held record."""
    result, reached = exit_runs[shape, code]
    script, name = EXIT_SHAPES[shape]
    _code, status, written, child_record = EXITS[code]
    assert reached == {name: "True"}, result.stderr
    if shape == "one process":
        assert (result.returncode, result.stdout) == (status, ""), result.stderr
    else:  # the parent ends as it should, and prints the child's status
        assert (result.returncode, result.stdout) == (0, f"{status}\n"), result.stderr
    if shape == "one process" or child_record is None:
        assert result.stderr == written
        return
    first, last = child_record
    lines = result.stderr.splitlines()
    assert (lines[0], lines[-1]) == (first, last), result.stderr
    assert "Traceback (most recent call last):" in lines, result.stderr
    assert PLACEHOLDER not in result.stderr, result.stderr


#: The one module of the app's whose exits carry text: the host-side recovery command,
#: which prints its refusal whole and which the api never imports (rule 20).
TEXT_EXITS_ALLOWED = {"app/auth/recovery.py"}

#: What ends a process with a code: `SystemExit(…)`, `sys.exit(…)`, and the `exit` and
#: `quit` builtins (or `sys.exit` imported under its name).
_EXIT_CALLS = {"SystemExit", "exit", "quit"}


def _text_exits(source: str) -> list[int]:
    """The lines of `source` that end a process with a code that may be neither an integer
    nor None. Only no argument, or exactly one positional that is an integer or a None
    literal, passes: two arguments are a tuple, which both readers write as text
    (`SystemExit(1, "…")`), a starred or a computed argument cannot be read here, and any
    keyword is refused, whatever its value, so no spelling of a code is read past."""
    lines = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        named = isinstance(func, ast.Name) and func.id in _EXIT_CALLS
        sys_exit = (
            isinstance(func, ast.Attribute)
            and func.attr == "exit"
            and isinstance(func.value, ast.Name)
            and func.value.id == "sys"
        )
        if not (named or sys_exit):
            continue
        if node.keywords:
            lines.append(node.lineno)
            continue
        given = node.args
        if not given:
            continue
        only = given[0]
        literal = (
            len(given) == 1
            and isinstance(only, ast.Constant)
            and (only.value is None or type(only.value) is int)
        )
        if not literal:
            lines.append(node.lineno)
    return lines


@pytest.mark.parametrize(
    "source",
    [
        "raise SystemExit('stopped: ' + row)\n",
        "import sys\nsys.exit(reason)\n",
        "from sys import exit\nexit(f'{row}')\n",
        "quit(code='text')\n",
        "raise SystemExit(1, 'stopped: ' + row)\n",
        "raise SystemExit(None, row)\n",
        "import sys\nsys.exit(*codes)\n",
        "exit(**options)\n",
        "raise SystemExit(code=1)\n",
        "import sys\nsys.exit(status=None)\n",
        "exit(code=0)\n",
    ],
)
def test_the_exit_scan_sees_a_text_exit(source):
    assert _text_exits(source) == [source.count("\n")]


@pytest.mark.parametrize(
    "source", ["raise SystemExit\n", "raise SystemExit(2)\n", "sys.exit()\n", "sys.exit(None)\n"]
)
def test_the_exit_scan_passes_an_integer_or_none(source):
    assert _text_exits(source) == []


def test_no_module_the_api_imports_exits_with_text():
    """What keeps the known limit's premise for the app's own code (#215): no module of
    `app/` but the recovery command's ends a process with a code that may be text, and
    the api never imports that one. A locked library's are in command-line paths the
    server never runs, as rule 20 says."""
    files = sorted(path.relative_to(BACKEND).as_posix() for path in (BACKEND / "app").rglob("*.py"))
    assert "app/main.py" in files and set(TEXT_EXITS_ALLOWED) <= set(files)
    found = {
        name: lines
        for name in files
        if name not in TEXT_EXITS_ALLOWED and (lines := _text_exits((BACKEND / name).read_text()))
    }
    assert found == {}
    env = {**os.environ, **_child_env({"AUTH_MODE": "local"})}
    assert not reaches_the_configured(env)
    result = subprocess.run(
        [sys.executable, "-c", "import sys, app.main; print(sorted(sys.modules))"],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=BACKEND,
        env=env,
    )
    imported = ast.literal_eval(result.stdout)
    assert "app.main" in imported, result.stderr
    assert {path.removesuffix(".py").replace("/", ".") for path in TEXT_EXITS_ALLOWED}.isdisjoint(
        imported
    )


#: A real uvicorn whose route, sent the caller's text, ends a thread with it, warns with
#: it and drops an object whose finaliser raises with it, then answers.
ROUTE_SCRIPT = """
import socket, sys, threading, warnings, uvicorn
import app.main as main

def import_rows(text):
    raise ValueError("row failed: " + text)

class Holder:
    def __del__(self):
        raise RuntimeError("finaliser failed: " + sys.argv[2])

async def healthz():
    worker = threading.Thread(target=import_rows, args=(sys.argv[2],), name="importer")
    worker.start(); worker.join()
    warnings.warn("odd row: " + sys.argv[2])
    Holder()
    return {"status": "ok"}

main.healthz = healthz
sock = socket.socket(fileno=int(sys.argv[1]))
uvicorn.Server(uvicorn.Config(main.create_app(authorization=True), http="h11",
    proxy_headers=False, workers=1)).run(sockets=[sock])
"""


def test_under_a_real_server_a_route_s_thread_warning_and_finaliser_keep_no_message(
    tmp_path,
):
    """The api process as uvicorn runs it: what a route sets off outside a request's
    own exception (a thread's death, a warning, a finaliser) keeps frames and types."""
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
    assert answered == 200, logged
    assert "Exception in thread importer\n" in logged, logged
    assert "builtins.ValueError: <omitted>" in logged, logged
    assert ", in import_rows\n" in logged, logged
    assert ": builtins.UserWarning; its words are withheld (rule 20)" in logged, logged
    assert "Exception ignored in: builtins.function Holder.__del__\n" in logged, logged
    assert "builtins.RuntimeError: <omitted>" in logged, logged
    assert PLACEHOLDER not in logged, logged
