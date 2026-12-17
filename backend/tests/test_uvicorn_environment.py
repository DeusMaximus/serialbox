"""The API's command takes no uvicorn option from the environment (#217).

uvicorn's command line reads each option it is not given from `UVICORN_<OPTION>`, and
Compose hands the `api` service the whole `.env`. The image's command is `app.launch`,
which refuses every variable whose name begins `UVICORN_` before uvicorn reads one, and
otherwise runs uvicorn's command line with the arguments it was given.

- **The sweep's table**, as a literal: every variable uvicorn's command line reads at the
  locked version, and whether the image's command passes the option, so the variable
  changes nothing. uvicorn's own parser says where each value came from, under the
  image's arguments and the development command's.
- **The refusal**, in the launcher's process: each declared name, a value empty, blank,
  the placeholder or one uvicorn accepts; a name uvicorn does not declare, the bare
  prefix, one holding a control character; several at once. The refusal names a declared
  variable by the declaration's spelling, counts any other, quotes no value, and never
  runs uvicorn.
- **The image's command from source**, as a process: the variables whose effect a rule
  names (`UVICORN_FACTORY`, `UVICORN_HTTP`, `UVICORN_RELOAD`) and the ones whose value
  uvicorn's parser would quote, refused before uvicorn reads them; and the control, the
  same variables under a direct `uvicorn`.

- **The launch configuration's starter** (`.claude/launch.json`), as a process from the
  repository's root: refused the same way. Its arguments, the image's and the development
  command's, under uvicorn's own parser and `Config` through the launcher: no proxy
  headers and no root path, `FORWARDED_ALLOW_IPS` read and never applied. A flag of
  uvicorn's own, `--version`, still reaches uvicorn's command line.

- **One worker** (#216): the launcher's `Config` refuses the start of uvicorn's
  supervisor of more than one worker, from `--workers` or `WEB_CONCURRENCY` (the
  environment's or an `--env-file`'s), and a `WEB_CONCURRENCY` uvicorn's `int()` cannot
  read, quoting nothing of either; a count under `--reload`, which uvicorn ignores, is not
  refused. Any other `ValueError` of `Config`'s, a real invalid logging configuration's,
  propagates as uvicorn raised it, unless `WEB_CONCURRENCY` is unreadable beside it (#244).
  Each value swept against uvicorn's own `Config` in the launcher's process; each
  starter under `--workers 2` or `WEB_CONCURRENCY=2` as a process, refused once with the
  parent gone; the image's command with `WEB_CONCURRENCY` set, refused and serving as
  before; and the control, a direct `uvicorn` restarting a refused child for as long as
  its parent runs, rule 20's known limit.

The development command, Playwright's and the first-claim spec's run the launcher too;
Integration runs the last two. No backend test reads them, so a change to them alone
runs no backend job (`ci_changes.py`). The launch configuration is read here, so
`ci_changes.py` runs Backend for it.
"""

from __future__ import annotations

import importlib
import json
import logging
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import ModuleType
from typing import NamedTuple

import pytest
from _pytest.logging import LogCaptureHandler
from click.core import ParameterSource
from uvicorn.main import main as uvicorn_main

from tests.child_database import reaches_the_configured
from tests.keeper import supervised
from tests.test_outside_logging import SPAWNED_SETTINGS_RECORD
from tests.test_settings_errors import _child_env

PLACEHOLDER = "placeholder-credential-value"
BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent

#: The sweep's table (#217): every environment variable uvicorn 0.52.1's command line
#: reads, mapped to whether the image's command passes its option. The options are
#: uvicorn's parameter names in capitals, not its flags: `--reload-dir` is read from
#: `UVICORN_RELOAD_DIRS` and `--header` from `UVICORN_HEADERS`. `UVICORN_APP` is the
#: argument's own variable.
SWEEP: dict[str, bool] = {
    "UVICORN_APP": True,
    "UVICORN_HOST": True,
    "UVICORN_PORT": True,
    "UVICORN_UDS": False,
    "UVICORN_FD": False,
    "UVICORN_RELOAD": False,
    "UVICORN_RELOAD_DIRS": False,
    "UVICORN_RELOAD_INCLUDES": False,
    "UVICORN_RELOAD_EXCLUDES": False,
    "UVICORN_RELOAD_DELAY": False,
    "UVICORN_WORKERS": True,
    "UVICORN_LOOP": False,
    "UVICORN_HTTP": False,
    "UVICORN_WS": False,
    "UVICORN_WS_MAX_SIZE": False,
    "UVICORN_WS_MAX_QUEUE": False,
    "UVICORN_WS_PING_INTERVAL": False,
    "UVICORN_WS_PING_TIMEOUT": False,
    "UVICORN_WS_PER_MESSAGE_DEFLATE": False,
    "UVICORN_LIFESPAN": False,
    "UVICORN_INTERFACE": False,
    "UVICORN_ENV_FILE": False,
    "UVICORN_LOG_CONFIG": False,
    "UVICORN_LOG_LEVEL": False,
    "UVICORN_ACCESS_LOG": False,
    "UVICORN_USE_COLORS": False,
    "UVICORN_PROXY_HEADERS": True,
    "UVICORN_SERVER_HEADER": False,
    "UVICORN_DATE_HEADER": False,
    "UVICORN_FORWARDED_ALLOW_IPS": False,
    "UVICORN_ROOT_PATH": False,
    "UVICORN_LIMIT_CONCURRENCY": False,
    "UVICORN_BACKLOG": False,
    "UVICORN_LIMIT_MAX_REQUESTS": False,
    "UVICORN_LIMIT_MAX_REQUESTS_JITTER": False,
    "UVICORN_TIMEOUT_KEEP_ALIVE": False,
    "UVICORN_TIMEOUT_GRACEFUL_SHUTDOWN": False,
    "UVICORN_TIMEOUT_WORKER_HEALTHCHECK": False,
    "UVICORN_SSL_KEYFILE": False,
    "UVICORN_SSL_CERTFILE": False,
    "UVICORN_SSL_KEYFILE_PASSWORD": False,
    "UVICORN_SSL_VERSION": False,
    "UVICORN_SSL_CERT_REQS": False,
    "UVICORN_SSL_CA_CERTS": False,
    "UVICORN_SSL_CIPHERS": False,
    "UVICORN_HEADERS": False,
    "UVICORN_VERSION": False,
    "UVICORN_APP_DIR": False,
    "UVICORN_H11_MAX_INCOMPLETE_EVENT_SIZE": False,
    "UVICORN_RESET_CONTEXTVARS": False,
    "UVICORN_FACTORY": False,
}

#: The development command's arguments (`AGENTS.md` → Commands), and the options they
#: pass. Playwright's and the first-claim spec's add `--host` and `--port`.
DEV_ARGS = ["app.main:app", "--no-proxy-headers"]
DEV_PASSES = {"UVICORN_APP", "UVICORN_PROXY_HEADERS"}

#: The options the launch configuration's starter passes (`launch_config_args`).
LAUNCH_CONFIG_PASSES = {"UVICORN_APP", "UVICORN_APP_DIR", "UVICORN_PROXY_HEADERS"}

HEADING = "The environment was refused; the process stops\n"
REMEDY = "Remove each from the environment; in the packaged stack, from .env\n"


def _named(name: str) -> str:
    return f"{name}: the API takes no uvicorn option from the environment\n"


def image_command() -> list[str]:
    """The image's command, as the `Dockerfile`'s `CMD` line writes it in JSON."""
    (line,) = [
        line
        for line in (BACKEND / "Dockerfile").read_text().splitlines()
        if line.startswith("CMD ")
    ]
    return json.loads(line.removeprefix("CMD "))


def image_args() -> list[str]:
    """The arguments the image's command hands uvicorn: everything from the app on."""
    command = image_command()
    return command[command.index("app.main:app") :]


def launch_config_command() -> list[str]:
    """The launch configuration's API starter (`.claude/launch.json`, which an editor's
    launcher starts from the repository's root), after `uv run --project backend`: the
    interpreter of the backend's environment and its arguments."""
    configurations = json.loads((ROOT / ".claude/launch.json").read_text())["configurations"]
    (api,) = [entry for entry in configurations if entry["name"] == "api"]
    assert api["runtimeExecutable"] == "uv"
    args = api["runtimeArgs"]
    assert args[:4] == ["run", "--project", "backend", "python"]
    return args[4:]


def launch_config_args() -> list[str]:
    """The arguments the launch configuration's starter hands uvicorn."""
    command = launch_config_command()
    return command[command.index("app.main:app") :]


def _launch() -> ModuleType:
    """The launcher, imported by each test that drives it, so that a tree without it fails
    each of them rather than the file's collection."""
    return importlib.import_module("app.launch")


# --- the sweep's table ------------------------------------------------------------------


def test_the_launcher_refuses_by_name_every_variable_the_sweep_found():
    """What the launcher knows uvicorn reads is the sweep's table, and each name begins
    with the prefix it refuses: an upgrade that adds an option fails here until the table
    has a row for it."""
    launch = _launch()
    assert launch.DECLARED == frozenset(SWEEP)
    assert all(name.startswith(launch.PREFIX) for name in SWEEP)
    assert launch.uvicorn_main is uvicorn_main
    assert uvicorn_main.context_settings["auto_envvar_prefix"] == "UVICORN"


@pytest.mark.parametrize(
    "shape,passes",
    [
        ("image", {name for name, passed in SWEEP.items() if passed}),
        ("dev", DEV_PASSES),
        ("launch-config", LAUNCH_CONFIG_PASSES),
    ],
)
@pytest.mark.parametrize("name", list(SWEEP))
def test_uvicorn_reads_each_variable_its_command_does_not_pass(shape, passes, name, monkeypatch):
    """Under the command's own arguments, uvicorn's parser takes the variable's value from
    the environment exactly when the command does not pass its option: the table's second
    column, and the reason a launcher is needed at all."""
    args = {"image": image_args, "dev": lambda: DEV_ARGS, "launch-config": launch_config_args}[
        shape
    ]()
    for other in [key for key in os.environ if key.startswith("UVICORN_")]:
        monkeypatch.delenv(other)
    monkeypatch.setenv(name, "1")
    ctx = uvicorn_main.make_context("uvicorn", list(args), resilient_parsing=True)
    parameter = name.removeprefix("UVICORN_").lower()
    expected = ParameterSource.COMMANDLINE if name in passes else ParameterSource.ENVIRONMENT
    assert ctx.get_parameter_source(parameter) is expected


# --- the refusal, in the launcher's process ---------------------------------------------


@pytest.fixture
def launched(monkeypatch, capsys):
    """Run the launcher's `main` on the image's arguments with `environ` added to an
    environment holding no `UVICORN_` variable, uvicorn's command line replaced by a
    recorder that returns: the exit's code (`None` when `main` returns), standard error,
    and what uvicorn was called with."""

    def run(environ: dict[str, str]) -> tuple[object, str, list[tuple]]:
        for key in [key for key in os.environ if key.upper().startswith("UVICORN")]:
            monkeypatch.delenv(key)
        for key, value in environ.items():
            monkeypatch.setenv(key, value)
        calls: list[tuple] = []
        launch = _launch()

        def recorder(*args, **kwargs):
            calls.append((args, kwargs))
            return 0

        monkeypatch.setattr(launch, "uvicorn_main", recorder)
        code = None
        try:
            launch.main(image_args())
        except SystemExit as stopped:
            code = stopped.code
        captured = capsys.readouterr()
        assert captured.out == ""
        return code, captured.err, calls

    return run


@pytest.mark.parametrize("name", list(SWEEP))
def test_refusal_names_each_declared_variable(name, launched):
    code, err, calls = launched({name: PLACEHOLDER})
    assert (code, calls) == (1, [])
    assert err == HEADING + _named(name) + REMEDY
    assert PLACEHOLDER not in err


@pytest.mark.parametrize(
    "value",
    ["", " ", "\t", "true", "h11", PLACEHOLDER],
    ids=["empty", "space", "tab", "true", "h11", "placeholder"],
)
@pytest.mark.parametrize("name", ["UVICORN_RELOAD", "UVICORN_HTTP", "UVICORN_FACTORY"])
def test_refusal_reads_no_value(name, value, launched):
    """A variable is refused whatever it holds, the empty value included, which uvicorn's
    parser would ignore: a line in `.env` naming one is the operator's mistake either
    way."""
    code, err, calls = launched({name: value})
    assert (code, calls) == (1, [])
    assert err == HEADING + _named(name) + REMEDY


@pytest.mark.parametrize(
    "name",
    ["UVICORN_FOO", "UVICORN_", "UVICORN_RELOAD_DIR", "UVICORN_HEADER", "UVICORN_\x1b[2J"],
    ids=["undeclared", "bare-prefix", "flag-spelling", "header-flag-spelling", "control"],
)
def test_refusal_counts_a_variable_uvicorn_does_not_declare(name, launched):
    """A name beginning `UVICORN_` that uvicorn does not read is refused too, since the
    operator meant something by it, and counted, never named: its name is the operator's
    text. The flag's spelling of an option (`--reload-dir`, `--header`) is such a name."""
    code, err, calls = launched({name: PLACEHOLDER})
    assert (code, calls) == (1, [])
    assert err == (
        HEADING + "1 other variable whose name begins UVICORN_: the API takes none\n" + REMEDY
    )


def test_refusal_names_and_counts_several_at_once(launched):
    code, err, calls = launched(
        {
            "UVICORN_RELOAD": PLACEHOLDER,
            "UVICORN_HTTP": PLACEHOLDER,
            "UVICORN_FOO": PLACEHOLDER,
            "UVICORN_FACTORY": PLACEHOLDER,
            "UVICORN_BAR": PLACEHOLDER,
        }
    )
    assert (code, calls) == (1, [])
    assert err == (
        HEADING
        + _named("UVICORN_FACTORY")
        + _named("UVICORN_HTTP")
        + _named("UVICORN_RELOAD")
        + "2 other variables whose name begins UVICORN_: the API takes none\n"
        + REMEDY
    )


@pytest.mark.parametrize(
    "environ",
    [
        {},
        {"uvicorn_reload": "true"},
        {"XUVICORN_RELOAD": "true"},
        {"WEB_CONCURRENCY": "1"},
        {"FORWARDED_ALLOW_IPS": "*"},
    ],
    ids=["none", "lower-case", "inner-prefix", "web-concurrency", "forwarded-allow-ips"],
)
def test_without_a_uvicorn_variable_the_launcher_runs_uvicorn(environ, launched):
    """Nothing that uvicorn's command line does not read as an option is refused: a name
    in lower case (the environment's names are case-sensitive on Linux), one with the
    prefix inside it, and uvicorn's two other variables, which the image's arguments
    override (`--workers 1`, `--no-proxy-headers`; #216 owns the worker count). uvicorn's
    command line runs with the arguments as given, under its own name."""
    code, err, calls = launched(environ)
    assert (code, err) == (None, "")
    assert calls == [((), {"args": image_args(), "prog_name": "uvicorn"})]


# --- the image's command from source, as a process --------------------------------------

#: The variables a rule's sentence names (rule 20: `--factory`; rule 22: `--http h11`;
#: rule 20, #175: `--reload`), and those whose value uvicorn's own parser quotes back or
#: acts on before the app is imported.
PROCESS_ROWS = {
    "factory": ("UVICORN_FACTORY", "true"),
    "http": ("UVICORN_HTTP", "h11"),
    "reload": ("UVICORN_RELOAD", "true"),
    "lifespan": ("UVICORN_LIFESPAN", PLACEHOLDER),
    "env-file": ("UVICORN_ENV_FILE", PLACEHOLDER),
    "version": ("UVICORN_VERSION", "true"),
}


class Ran(NamedTuple):
    returncode: int | None
    stdout: str
    stderr: str


def _env(extra: dict[str, str]) -> dict[str, str]:
    """The environment a row's process runs with: the suite's, with no `UVICORN_` or
    `WEB_CONCURRENCY` variable, the instance's settings against the suite's own database,
    and `extra`."""
    base = {
        key: val
        for key, val in os.environ.items()
        if not key.startswith("UVICORN_") and key != "WEB_CONCURRENCY"
    }
    env = {**base, **_child_env({"AUTH_MODE": "local"}), **extra}
    assert not reaches_the_configured(env)
    return env


def _run(argv: list[str], name: str | None, value: str = "", cwd: Path = BACKEND) -> Ran:
    """`python argv` from `cwd`, with `name` set to `value` (when named) and no other
    `UVICORN_` variable, against the suite's own database were it to get as far as
    connecting, `supervised` (#230): a mutant that lets a start through leaves it serving,
    and it goes with the runner however the runner ends. A run still going after 20
    seconds is serving: its process group is stopped, a reloader's child with it, and its
    status is `None`."""
    env = _env({})
    if name is not None:
        env[name] = value
    assert not reaches_the_configured(env)
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        with supervised([sys.executable, *argv], env, out, err, cwd=cwd) as process:
            try:
                status = process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                status = None
        out.seek(0)
        err.seek(0)
        return Ran(status, out.read().decode(), err.read().decode())


def _image_args_on_loopback() -> list[str]:
    """The image's arguments, bound to a port the system hands out on loopback, in case
    a run gets as far as serving."""
    args = image_args()
    args[args.index("--host") + 1] = "127.0.0.1"
    args[args.index("--port") + 1] = "0"
    return args


@pytest.mark.parametrize("row", list(PROCESS_ROWS))
def test_the_image_s_command_refuses_before_uvicorn_reads(row):
    """The image's command, from source: the refusal is the process's whole output, with
    the status 1. uvicorn wrote nothing, so it read nothing; the app was never imported."""
    name, value = PROCESS_ROWS[row]
    command = image_command()
    program = command[1:] if command[0] == "python" else ["-m", *command]
    program = program[: program.index("app.main:app")]
    result = _run([*program, *_image_args_on_loopback()], name, value)
    assert (result.returncode, result.stdout) == (1, ""), result.stderr
    assert result.stderr == HEADING + _named(name) + REMEDY


#: What a direct `uvicorn` does with each row the launcher refuses, before it imports the
#: app or with nothing of the app's: the status, and a fragment of what it writes.
UNLAUNCHED = {
    "lifespan": (2, f"Invalid value for '--lifespan': '{PLACEHOLDER}'"),
    "env-file": (2, f"Path '{PLACEHOLDER}' does not exist"),
    "version": (0, "Running uvicorn "),
}


@pytest.mark.parametrize("row", list(UNLAUNCHED))
def test_unlaunched_uvicorn_reads_the_variable(row):
    """The control: the same arguments under uvicorn's own command line act on the
    variable, and quote the value where its parser refuses it, so the rows above reach
    the channel the refusal holds."""
    name, value = PROCESS_ROWS[row]
    status, fragment = UNLAUNCHED[row]
    result = _run(["-m", "uvicorn", *_image_args_on_loopback()], name, value)
    assert result.returncode == status, result.stderr
    assert fragment in result.stdout + result.stderr


@pytest.mark.parametrize("row", list(PROCESS_ROWS))
def test_the_launch_configuration_s_starter_refuses_before_uvicorn_reads(row):
    """The launch configuration's starter, as its `runtimeArgs` write it, from the
    repository's root: the same refusal and nothing else. `uv run --project backend
    python` is the backend environment's interpreter, the one this suite runs in."""
    name, value = PROCESS_ROWS[row]
    command = launch_config_command()
    assert command[:2] == ["-m", "app.launch"]
    result = _run(command, name, value, cwd=ROOT)
    assert (result.returncode, result.stdout) == (1, ""), result.stderr
    assert result.stderr == HEADING + _named(name) + REMEDY


def test_the_launcher_hands_uvicorn_its_own_command_line():
    """With no `UVICORN_` variable, `python -m app.launch --version` is uvicorn's own
    `--version`: the launcher hands uvicorn the process's arguments, not a list of its
    own."""
    result = _run(["-m", "app.launch", "--version"], None)
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("Running uvicorn "), result.stdout


@pytest.mark.parametrize(
    ("shape", "workers"),
    [("image", 1), ("dev", 4), ("launch-config", 4)],
)
def test_the_commands_take_no_proxy_headers_and_no_root_path(shape, workers, monkeypatch):
    """Each command's arguments through the launcher, uvicorn's command line and its
    `Config`, with `FORWARDED_ALLOW_IPS` and `WEB_CONCURRENCY` set as an operator's
    `.env` could set them: no proxy headers, so the middleware that would apply the
    allowed addresses is never installed, and no root path. The image's `--workers 1`
    overrides `WEB_CONCURRENCY`, and a command without it reads it, which the launcher's
    `Config` then refuses above one (#216, below). `Config` is built here as uvicorn's own,
    as `run` would build it, with only `log_config` replaced, so the suite's logging is left
    as it was."""
    import uvicorn

    # `uvicorn.main` is the command, which the package exports under its module's name.
    module = importlib.import_module("uvicorn.main")
    args = {"image": image_args, "dev": lambda: DEV_ARGS, "launch-config": launch_config_args}[
        shape
    ]()
    for key in [key for key in os.environ if key.upper().startswith("UVICORN")]:
        monkeypatch.delenv(key)
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", "*")
    monkeypatch.setenv("WEB_CONCURRENCY", "4")
    calls: list[tuple] = []
    monkeypatch.setattr(module, "run", lambda app, **kwargs: calls.append((app, kwargs)))
    with pytest.raises(SystemExit) as exit_:
        _launch().main(list(args))
    assert exit_.value.code == 0
    ((app, kwargs),) = calls
    # `run` takes `app_dir` for itself, onto `sys.path`, and builds `Config` from the rest.
    kwargs = {key: value for key, value in kwargs.items() if key != "app_dir"}
    config = uvicorn.Config(app, **{**kwargs, "log_config": None})
    assert (config.proxy_headers, config.root_path) == (False, "")
    assert config.forwarded_allow_ips == "*"
    assert config.workers == workers


# --- one worker (#216) ------------------------------------------------------------------

#: The worker count's refusal, written out: its heading, what each source refused says,
#: and the remedy for each source. The count is never in it.
WORKERS_HEADING = "The worker count was refused; the process stops\n"
WORKERS_REFUSED = {
    "--workers": (
        "--workers: the API runs one worker, since its sign-in failure budget is held in"
        " the process's memory\n"
        "Pass --workers 1, as the image's command does\n"
    ),
    "WEB_CONCURRENCY": (
        "WEB_CONCURRENCY: the API runs one worker, since its sign-in failure budget is held"
        " in the process's memory\n"
        "Set WEB_CONCURRENCY to 1 or remove it from the environment, or pass --workers 1,"
        " as the image's command does\n"
    ),
    "unread": (
        "WEB_CONCURRENCY: not a number of workers uvicorn can read\n"
        "Set WEB_CONCURRENCY to 1 or remove it from the environment, or pass --workers 1,"
        " as the image's command does\n"
    ),
}

#: A count past `int()`'s digit limit (4300 digits), which it refuses with its own message.
PAST_DIGIT_LIMIT = "9" * 4301

#: (`--workers`, `--reload`, `WEB_CONCURRENCY` or `None` for absent, what the launcher's
#: `Config` does): `runs`, or the refusal `WORKERS_REFUSED` names. A count uvicorn turns
#: into one (`0`, through `workers or 1`) or reads as below two (`-2`) runs one server;
#: `--reload` ignores a count; `--workers` given means `WEB_CONCURRENCY` is never read.
WORKER_ROWS: dict[str, tuple[int | None, bool, str | None, str]] = {
    "unset": (None, False, None, "runs"),
    "workers-1": (1, False, None, "runs"),
    "workers-0": (0, False, None, "runs"),
    "workers-negative": (-1, False, None, "runs"),
    "workers-2": (2, False, None, "--workers"),
    "workers-8": (8, False, None, "--workers"),
    "workers-2-reload": (2, True, None, "runs"),
    "workers-1-env-4": (1, False, "4", "runs"),
    "workers-1-env-unreadable": (1, False, PLACEHOLDER, "runs"),
    "workers-2-env-1": (2, False, "1", "--workers"),
    "env-1": (None, False, "1", "runs"),
    "env-0": (None, False, "0", "runs"),
    "env-negative": (None, False, "-2", "runs"),
    "env-2": (None, False, "2", "WEB_CONCURRENCY"),
    "env-padded-2": (None, False, " 2 ", "WEB_CONCURRENCY"),
    "env-2-reload": (None, True, "2", "runs"),
    "env-empty": (None, False, "", "unread"),
    "env-blank": (None, False, " ", "unread"),
    "env-placeholder": (None, False, PLACEHOLDER, "unread"),
    "env-past-digit-limit": (None, False, PAST_DIGIT_LIMIT, "unread"),
    "env-placeholder-reload": (None, True, PLACEHOLDER, "unread"),
}


#: uvicorn's loggers: the two its default configuration gives handlers, and the one its
#: `Config` writes its warnings and its env-file line through.
UVICORN_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access")


@pytest.fixture
def uvicorn_logging():
    """uvicorn's loggers in a known state for the row: no handler of their own, `uvicorn`
    holding a `NullHandler` and propagating nothing, so a record `Config` writes goes
    nowhere, whatever another test left installed (a handler bound to a stream that test
    has closed writes "--- Logging error ---" to this row's standard error, #216). After the
    row, each still holds only what the fixture gave it, beside pytest's own capture
    handlers, so the row configured no logging of its own, and each is put back as it
    was."""
    loggers = [logging.getLogger(name) for name in UVICORN_LOGGERS]
    saved = [(list(logger.handlers), logger.propagate) for logger in loggers]
    quiet = logging.NullHandler()
    for logger in loggers:
        logger.handlers = [quiet] if logger.name == "uvicorn" else []
    loggers[0].propagate = False
    try:
        yield
        # pytest's own capture handlers come and go with each phase; any other is the row's.
        held = [
            [handler for handler in logger.handlers if not isinstance(handler, LogCaptureHandler)]
            for logger in loggers
        ]
        assert held == [[quiet], [], []]
    finally:
        for logger, (handlers, propagate) in zip(loggers, saved, strict=True):
            logger.handlers = handlers
            logger.propagate = propagate


def _config_kwargs(workers: int | None, reload: bool, watched: Path) -> dict[str, object]:
    """`Config`'s arguments for a row, as `run` would pass them for these two options:
    with no logging configured, so the suite's is left as it was, and a reloader watching
    a directory of the row's own."""
    kwargs: dict[str, object] = {"workers": workers, "reload": reload, "log_config": None}
    if reload:
        kwargs["reload_dirs"] = [str(watched)]
    return kwargs


@pytest.mark.parametrize("row", list(WORKER_ROWS))
def test_one_worker_judges_the_count_uvicorn_resolves(
    row, monkeypatch, capsys, tmp_path, uvicorn_logging
):
    """The launcher's `Config`, against uvicorn's own: where uvicorn would run one server
    or a reloader, it returns uvicorn's own object with the count uvicorn resolved; where
    `run` would start its supervisor of more than one worker, it refuses with the status 1
    and the sentence for the count's source; where uvicorn's `int()` cannot read
    `WEB_CONCURRENCY`, which uvicorn raises with the value in its message, it refuses
    instead. Nothing of the value is written."""
    from uvicorn.config import Config

    workers, reload, web, expected = WORKER_ROWS[row]
    monkeypatch.delenv("WEB_CONCURRENCY", raising=False)
    if web is not None:
        monkeypatch.setenv("WEB_CONCURRENCY", web)
    kwargs = _config_kwargs(workers, reload, tmp_path)
    launch = _launch()
    if expected == "runs":
        built = launch.one_worker(Config)("app.main:app", **kwargs)
        assert type(built) is Config
        own = Config("app.main:app", **kwargs)
        assert (built.workers, built.should_reload) == (own.workers, own.should_reload)
        assert own.workers <= 1 or own.should_reload
        assert capsys.readouterr().err == ""
        return
    if expected == "unread":
        with pytest.raises(ValueError):  # the control: uvicorn's own `Config` raises
            Config("app.main:app", **kwargs)
    with pytest.raises(SystemExit) as stopped:
        launch.one_worker(Config)("app.main:app", **kwargs)
    assert stopped.value.code == 1
    err = capsys.readouterr().err
    assert err == WORKERS_HEADING + WORKERS_REFUSED[expected]
    assert PLACEHOLDER not in err and "9999" not in err


@pytest.mark.parametrize(
    ("in_file", "in_environment", "expected"),
    [
        ("2", None, "WEB_CONCURRENCY"),
        ("2", "1", "runs"),
        (PLACEHOLDER, None, "unread"),
        ("1", "2", "WEB_CONCURRENCY"),
    ],
    ids=["file-2", "environment-1-wins", "file-unreadable", "environment-2-wins"],
)
def test_one_worker_reads_an_env_file_s_count_as_uvicorn_does(
    in_file, in_environment, expected, monkeypatch, capsys, tmp_path, uvicorn_logging
):
    """`Config` loads an `--env-file` before it reads `WEB_CONCURRENCY`, and the
    environment's own value wins over the file's (`load_dotenv` overrides nothing): the
    launcher's `Config` judges the count after that, so a count only the file holds is
    refused too, and one the environment holds wins over the file's either way."""
    from uvicorn.config import Config

    env_file = tmp_path / "workers.env"
    env_file.write_text(f"WEB_CONCURRENCY={in_file}\n")
    # Set, then removed, so that the value `load_dotenv` writes is removed after the test.
    monkeypatch.setenv("WEB_CONCURRENCY", "1")
    monkeypatch.delenv("WEB_CONCURRENCY")
    if in_environment is not None:
        monkeypatch.setenv("WEB_CONCURRENCY", in_environment)
    launch = _launch()
    kwargs = {"workers": None, "env_file": str(env_file), "log_config": None}
    if expected == "runs":
        assert launch.one_worker(Config)("app.main:app", **kwargs).workers == 1
        assert capsys.readouterr().err == ""
        return
    with pytest.raises(SystemExit) as stopped:
        launch.one_worker(Config)("app.main:app", **kwargs)
    assert stopped.value.code == 1
    assert capsys.readouterr().err == WORKERS_HEADING + WORKERS_REFUSED[expected]


#: A logging configuration `logging.config.dictConfig` refuses with a `ValueError` of its
#: own, `Unsupported version: 2`, before it changes anything (#244).
BAD_LOG_CONFIG = {"version": 2}
BAD_LOG_CONFIG_ERROR = "Unsupported version: 2"

#: (`--workers`, `WEB_CONCURRENCY` in the environment or `None` for absent, one in an
#: `--env-file` or `None` for no file) beside the bad logging configuration, where the
#: count's refusal must not speak: no count at all, a readable one of one and of two,
#: `--workers 1` given beside an unreadable one, which `Config` never reads, and an
#: unreadable one only the file holds, which `Config` never loads, since it sets up logging
#: first.
OTHER_ERROR_ROWS: dict[str, tuple[int | None, str | None, str | None]] = {
    "web-concurrency-absent": (None, None, None),
    "web-concurrency-1": (None, "1", None),
    "web-concurrency-2": (None, "2", None),
    "workers-1-beside-unreadable": (1, PLACEHOLDER, None),
    "unreadable-in-env-file-only": (None, None, PLACEHOLDER),
}


def _bad_log_config(directory: Path) -> str:
    """A `--log-config` file in `directory` holding `BAD_LOG_CONFIG`, named `.json` so
    `Config` reads it with `dictConfig`."""
    path = directory / "logging.json"
    path.write_text(json.dumps(BAD_LOG_CONFIG))
    return str(path)


def _raised_in_dict_config(error: BaseException) -> None:
    """`error` is `dictConfig`'s own: a `ValueError` with its own message, raised in
    `logging.config`, reached through uvicorn's `Config.configure_logging`."""
    import logging.config
    import traceback

    import uvicorn.config

    assert type(error) is ValueError
    assert str(error) == BAD_LOG_CONFIG_ERROR
    frames = traceback.extract_tb(error.__traceback__)
    assert Path(frames[-1].filename) == Path(logging.config.__file__)
    assert frames[-1].name == "configure"
    assert any(
        Path(frame.filename) == Path(uvicorn.config.__file__) and frame.name == "configure_logging"
        for frame in frames
    )


@pytest.mark.parametrize("row", list(OTHER_ERROR_ROWS))
def test_one_worker_leaves_another_startup_error_alone(
    row, monkeypatch, capsys, tmp_path, uvicorn_logging
):
    """A `ValueError` `Config` raises for anything but an unreadable count is uvicorn's,
    and the launcher's `Config` lets it through as uvicorn raised it: an invalid logging
    configuration ends the start with logging's own error, never with the worker count's
    refusal, which would tell the operator their count is unreadable (#244). uvicorn's own
    `Config` raises the same error for the row, the control."""
    from uvicorn.config import Config

    workers, in_environment, in_file = OTHER_ERROR_ROWS[row]
    # Set, then removed, so that anything `load_dotenv` writes is removed after the test.
    monkeypatch.setenv("WEB_CONCURRENCY", "1")
    monkeypatch.delenv("WEB_CONCURRENCY")
    if in_environment is not None:
        monkeypatch.setenv("WEB_CONCURRENCY", in_environment)
    kwargs: dict[str, object] = {"workers": workers, "log_config": _bad_log_config(tmp_path)}
    if in_file is not None:
        env_file = tmp_path / "workers.env"
        env_file.write_text(f"WEB_CONCURRENCY={in_file}\n")
        kwargs["env_file"] = str(env_file)
    with pytest.raises(ValueError) as own:
        Config("app.main:app", **kwargs)
    _raised_in_dict_config(own.value)
    with pytest.raises(ValueError) as launched:
        _launch().one_worker(Config)("app.main:app", **kwargs)
    _raised_in_dict_config(launched.value)
    assert os.environ.get("WEB_CONCURRENCY") == in_environment
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize(
    "value", ["", PLACEHOLDER, PAST_DIGIT_LIMIT], ids=["empty", "placeholder", "past-digit-limit"]
)
def test_one_worker_refuses_an_unreadable_count_beside_another_error(
    value, monkeypatch, capsys, tmp_path, uvicorn_logging
):
    """With both the logging configuration and `WEB_CONCURRENCY` unreadable, the
    count's refusal is what is written, with the status 1 and nothing of the value, as it
    is with the count alone: `Config` fails first on logging (the control, uvicorn's own
    `Config`, raises logging's error), and the launcher refuses the count in its place, so
    the operator is never shown the value (#244)."""
    from uvicorn.config import Config

    monkeypatch.setenv("WEB_CONCURRENCY", value)
    kwargs = {"workers": None, "log_config": _bad_log_config(tmp_path)}
    with pytest.raises(ValueError) as own:
        Config("app.main:app", **kwargs)
    _raised_in_dict_config(own.value)
    with pytest.raises(SystemExit) as stopped:
        _launch().one_worker(Config)("app.main:app", **kwargs)
    assert stopped.value.code == 1
    err = capsys.readouterr().err
    assert err == WORKERS_HEADING + WORKERS_REFUSED["unread"]
    assert PLACEHOLDER not in err and "9999" not in err


def test_the_launcher_runs_uvicorn_with_the_one_worker_config(monkeypatch, capsys, uvicorn_logging):
    """While uvicorn's command line runs, the `Config` its `run` builds by name is the
    launcher's, which refuses two workers; once it ends, uvicorn's own is back, so nothing
    else in the process finds it changed."""
    from uvicorn.config import Config

    module = importlib.import_module("uvicorn.main")
    for key in [key for key in os.environ if key.upper().startswith("UVICORN")]:
        monkeypatch.delenv(key)
    monkeypatch.delenv("WEB_CONCURRENCY", raising=False)
    seen: list[object] = []
    monkeypatch.setattr(module, "run", lambda app, **kwargs: seen.append(module.Config))
    assert module.Config is Config
    with pytest.raises(SystemExit) as ended:
        _launch().main(list(DEV_ARGS))
    assert ended.value.code == 0
    assert module.Config is Config
    ((during,),) = [seen]
    assert during is not Config
    with pytest.raises(SystemExit) as stopped:
        during("app.main:app", workers=2, log_config=None)
    assert stopped.value.code == 1
    assert capsys.readouterr().err == WORKERS_HEADING + WORKERS_REFUSED["--workers"]


def _with_workers(args: list[str], count: str) -> list[str]:
    """`args` with `--workers` set to `count`."""
    args = list(args)
    args[args.index("--workers") + 1] = count
    return args


#: Each starter that runs the launcher, as a process, given more than one worker the way
#: it can be: (its program, its arguments, the directory it runs from, the environment it
#: adds, the source the refusal names). The image's from source with `--workers 2` in
#: place of its own `1`, alone and with a setting the api refuses; the development
#: command's and the launch configuration's with `WEB_CONCURRENCY=2`, on loopback and a
#: port the system hands out in case they get as far as serving.
LOOPBACK = ["--host", "127.0.0.1", "--port", "0"]
REFUSED_SETTING = {"TRUSTED_PROXIES": PLACEHOLDER}
WORKER_STARTERS = {
    "image-workers-2": ("image", {}, "--workers"),
    "image-workers-2-refused-setting": ("image", REFUSED_SETTING, "--workers"),
    "dev-web-concurrency-2": ("dev", {"WEB_CONCURRENCY": "2"}, "WEB_CONCURRENCY"),
    "launch-config-web-concurrency-2": (
        "launch-config",
        {"WEB_CONCURRENCY": "2", **REFUSED_SETTING},
        "WEB_CONCURRENCY",
    ),
}


def _starter(shape: str) -> tuple[list[str], Path]:
    """A starter's whole command line after `python`, and where it runs from."""
    if shape == "image":
        command = image_command()
        program = command[1:] if command[0] == "python" else ["-m", *command]
        program = program[: program.index("app.main:app")]
        return [*program, *_with_workers(_image_args_on_loopback(), "2")], BACKEND
    if shape == "dev":
        return ["-m", "app.launch", *DEV_ARGS, *LOOPBACK], BACKEND
    return [*launch_config_command(), *LOOPBACK], ROOT


def _until(
    argv: list[str],
    extra: dict[str, str],
    tmp: Path,
    done=lambda err: False,
    cwd: Path = BACKEND,
    limit: float = 20,
) -> Ran:
    """`python argv` from `cwd` with `_env(extra)`, under `supervised` (#222), until
    `done(stderr)` holds, the process ends or `limit` seconds pass: its status when it
    ended (`None` when it was still running as the wait ended) and what it wrote. Its
    group is stopped after, so a supervisor a mutant starts goes with it, and with the
    runner however the runner ends."""
    out, err = tmp / "stdout", tmp / "stderr"
    with (
        out.open("ab") as stdout,
        err.open("ab") as stderr,
        supervised([sys.executable, *argv], _env(extra), stdout, stderr, cwd=cwd) as process,
    ):
        deadline = time.monotonic() + limit
        while not done(err.read_text()) and process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.2)
        status = process.poll()
    return Ran(status, out.read_text(), err.read_text())


@pytest.mark.parametrize("row", list(WORKER_STARTERS))
def test_more_than_one_worker_is_refused_once_and_the_parent_ends(row, tmp_path):
    """Each starter, as a real process, given two workers: the refusal is its whole
    output, written once, with the status 1, and the process is gone well inside the 20
    seconds the run waits; no socket was bound, no supervisor or child started, and the
    app was never imported, so a setting it would refuse is never read."""
    shape, extra, source = WORKER_STARTERS[row]
    argv, cwd = _starter(shape)
    result = _until(argv, extra, tmp_path, cwd=cwd)
    assert (result.returncode, result.stdout) == (1, ""), result.stderr
    assert result.stderr == WORKERS_HEADING + WORKERS_REFUSED[source]


def test_the_image_s_command_with_web_concurrency_starts_one_server(tmp_path):
    """The shipped command's start that is not refused is unchanged: with
    `WEB_CONCURRENCY=4`, as an operator's `.env` could hand it, its own `--workers 1` wins,
    and it starts one server, in its own process, with no supervisor, and serves."""
    command = image_command()
    argv = [*command[1 : command.index("app.main:app")], *_image_args_on_loopback()]
    assert "--workers" in argv and argv[argv.index("--workers") + 1] == "1"
    result = _until(
        argv,
        {"WEB_CONCURRENCY": "4"},
        tmp_path,
        lambda text: "Application startup complete." in text,
        limit=60,
    )
    err = result.stderr
    assert result.returncode is None, err
    assert "Application startup complete." in err
    assert err.count("Started server process") == 1, err
    assert "parent process" not in err and "worker count" not in err, err


def test_the_image_s_command_with_web_concurrency_refuses_a_setting_once(tmp_path):
    """The shipped command's start that is refused is unchanged: with `WEB_CONCURRENCY=4`
    and a setting the api refuses, it writes the settings' refusal once, nothing of the
    worker count, and exits 1."""
    command = image_command()
    argv = [*command[1 : command.index("app.main:app")], *_image_args_on_loopback()]
    result = _until(argv, {"WEB_CONCURRENCY": "4", **REFUSED_SETTING}, tmp_path)
    assert (result.returncode, result.stdout) == (1, ""), result.stderr
    assert result.stderr.count(SPAWNED_SETTINGS_RECORD) == 1, result.stderr
    assert result.stderr.startswith(SPAWNED_SETTINGS_RECORD), result.stderr
    assert "worker" not in result.stderr and PLACEHOLDER not in result.stderr.lower()


def test_unlaunched_uvicorn_restarts_a_refused_worker_for_as_long_as_it_runs(tmp_path):
    """The control, and rule 20's known limit: the same two workers and the same refused
    setting under a direct `uvicorn`, which no document or configuration runs, start the
    supervisor, which restarts each child the refusal ends, so the refusal is written
    again, past one for each worker, while the parent stays up."""
    args = _with_workers(_image_args_on_loopback(), "2")
    result = _until(
        ["-m", "uvicorn", *args],
        REFUSED_SETTING,
        tmp_path,
        lambda text: text.count(SPAWNED_SETTINGS_RECORD) > 2,
        limit=60,
    )
    err = result.stderr
    assert result.returncode is None, err
    assert err.count(SPAWNED_SETTINGS_RECORD) > 2, err
    assert "Started parent process" in err and "died" in err, err
    assert "worker count" not in err
