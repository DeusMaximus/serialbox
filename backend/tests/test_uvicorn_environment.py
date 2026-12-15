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

The development command, Playwright's and the first-claim spec's run the launcher too;
Integration runs the last two. No backend test reads them, so a change to them alone
runs no backend job (`ci_changes.py`). The launch configuration is read here, so
`ci_changes.py` runs Backend for it.
"""

from __future__ import annotations

import importlib
import json
import os
import signal
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import NamedTuple

import pytest
from click.core import ParameterSource
from uvicorn.main import main as uvicorn_main

from tests.child_database import reaches_the_configured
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


def _run(argv: list[str], name: str | None, value: str = "", cwd: Path = BACKEND) -> Ran:
    """`python argv` from `cwd`, with `name` set to `value` (when named) and no other
    `UVICORN_` variable, against the suite's own database were it to get as far as
    connecting. A run still going after 20 seconds is serving: its process group is
    stopped, a reloader's child with it, and its status is `None`."""
    base = {key: val for key, val in os.environ.items() if not key.startswith("UVICORN_")}
    env = {**base, **_child_env({"AUTH_MODE": "local"})}
    if name is not None:
        env[name] = value
    assert not reaches_the_configured(env)
    process = subprocess.Popen(
        [sys.executable, *argv],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=cwd,
        env=env,
        start_new_session=True,
    )
    try:
        out, err = process.communicate(timeout=20)
        return Ran(process.returncode, out, err)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        out, err = process.communicate()
        return Ran(None, out, err)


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
    overrides `WEB_CONCURRENCY`, and a command without it reads it (#216's). `Config` is
    built as `run` builds it, with only `log_config` replaced, so the suite's logging is
    left as it was."""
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
