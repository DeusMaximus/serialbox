"""The API's command (#217): uvicorn's own command line, taking no option from the
environment.

uvicorn's command line reads every option it is not given from an environment variable,
`UVICORN_` and the option's name (click's `auto_envvar_prefix`), and Compose hands the
`api` service the whole `.env`. So a line there would choose any option the command does
not pass: `UVICORN_RELOAD` a reloader and a spawned child, `UVICORN_FACTORY` another way
of loading the app, `UVICORN_HTTP` another parser, `UVICORN_LOG_CONFIG` or
`UVICORN_LOG_LEVEL` another logging setup, `UVICORN_ROOT_PATH` another path in the access
log. A value uvicorn's own parser rejects (`UVICORN_LIFESPAN`, `UVICORN_ENV_FILE`) never
reaches the app at all: uvicorn quotes it back in its usage error. Rules 20 and 22 were
measured under the options the command passes and uvicorn's defaults for the rest, so the
API takes none from the environment. This module refuses, before uvicorn reads anything,
every variable whose name begins `UVICORN_`, whatever its value, the empty one included;
otherwise it runs uvicorn's command line with the arguments it was given, as the
`uvicorn` script does.

The refusal names each variable uvicorn declares by the declaration's own spelling, counts
any other whose name begins `UVICORN_` without naming it (its name is the operator's text,
not the server's), and quotes no value. It imports nothing of the app's: the refusal is
written before `app.main`'s first statement, by a module that holds no request.

The API runs one worker (#216): its sign-in failure budget is held in the process's
memory (`app/auth/budget.py`), so a second worker would keep a second budget. And under
uvicorn's supervisor a start that is refused never ends: the supervisor restarts a child
that dies with any status but its own startup failure's, and a child whose import of the
app is refused dies with 1, so each child writes its refusal again and again for as long
as the parent runs. So this module refuses, before uvicorn binds a
socket, imports the app or starts a process, the start of any supervisor of more than one
worker, in the server's sentence and quoting nothing of the count. It judges the count
uvicorn resolves, where uvicorn has resolved it: the `Config` that uvicorn's `run` builds,
from `--workers` or, when that is not given, `WEB_CONCURRENCY`, which `Config` reads with
`int()`. By then `Config` has set up logging and loaded any `--env-file`, writing its own
line that it is loading one; no socket is bound, no app imported and no process started
(#244). A `WEB_CONCURRENCY` that `int()` cannot read, which `Config` would raise with its
value in the message, is refused the same way, even where `Config` failed first on
something else. Any other `ValueError` of `Config`'s, an invalid logging configuration
among them, is uvicorn's and propagates as it would: refusing it as the count would tell
the operator the wrong thing. Under `--reload` uvicorn ignores a worker count, with its
own warning, and runs one serving process (the reloader and its child are two processes):
that start is not refused. The image's
command passes `--workers 1`, which `WEB_CONCURRENCY` cannot override, so its start is
the same as before.

The image's command, every command the project documents and the launch configuration's
starter (`.claude/launch.json`) run this module (`python -m app.launch app.main:app …`).
A direct `uvicorn app.main:app`, which no document or configuration runs, still reads its
options from the environment as uvicorn declares, and still runs as many workers as it is
given, restarting a refused child for as long as its parent runs. The module holds
uvicorn's options and no other variable: `_UVICORN_COMPLETE`, click's shell completion,
still prints a completion script and exits 0 with no server, and Python reads its own
variables (`PYTHONWARNINGS` among them) before this module runs.
"""

from __future__ import annotations

import importlib
import os
import sys
from collections.abc import Callable, Mapping
from typing import Any, NoReturn

import click
from uvicorn.config import Config
from uvicorn.main import main as uvicorn_main

#: The module whose `run` builds uvicorn's `Config` by this name. The package exports the
#: command under the module's own name, so `uvicorn.main` as an attribute is the command.
COMMAND_MODULE = importlib.import_module("uvicorn.main")

#: What every name the refusal holds begins with: the prefix uvicorn's command line puts
#: before an option's name, and the `UVICORN_APP` its argument reads.
PREFIX = "UVICORN_"


def declared_names(command: click.Command) -> frozenset[str]:
    """Every environment variable `command` reads, as click reads one: each parameter's
    own `envvar`, and, for an option that allows it, the command's `auto_envvar_prefix`,
    an underscore and the option's name in capitals."""
    prefix = command.context_settings.get("auto_envvar_prefix")
    names: set[str] = set()
    for param in command.params:
        if isinstance(param.envvar, str):
            names.add(param.envvar)
        elif param.envvar:
            names.update(param.envvar)
        if prefix and isinstance(param, click.Option) and param.allow_from_autoenv and param.name:
            names.add(f"{prefix}_{param.name.upper()}")
    return frozenset(names)


#: The variables uvicorn's command line reads at the installed version.
DECLARED = declared_names(uvicorn_main)

#: The sentences of the refusal. Each names a variable only by `DECLARED`'s spelling.
HEADING = "The environment was refused; the process stops"
NAMED = "{name}: the API takes no uvicorn option from the environment"
OTHER = "{count} other variable{s} whose name begins UVICORN_: the API takes none"
REMEDY = "Remove each from the environment; in the packaged stack, from .env"


def refused(environ: Mapping[str, str]) -> tuple[tuple[str, ...], int]:
    """What `environ` sets that the API refuses: the declared names, sorted, each in
    `DECLARED`'s spelling, and how many other names begin `PREFIX`. A value is never
    read: a variable set to nothing is refused like any other."""
    named = tuple(sorted(name for name in DECLARED if name in environ))
    others = sum(1 for name in environ if name.startswith(PREFIX) and name not in DECLARED)
    return named, others


def refusal(named: tuple[str, ...], others: int) -> str:
    """The text the refusal writes: the heading, a line for each declared name, one for
    the others when there are any, and the remedy."""
    lines = [HEADING, *(NAMED.format(name=name) for name in named)]
    if others:
        lines.append(OTHER.format(count=others, s="" if others == 1 else "s"))
    lines.append(REMEDY)
    return "".join(f"{line}\n" for line in lines)


#: The sentences of the worker count's refusal (#216). `{source}` is `--workers` when the
#: command line gave the count and `WEB_CONCURRENCY` otherwise; the count is never quoted.
WORKERS_HEADING = "The worker count was refused; the process stops"
WORKERS_NAMED = (
    "{source}: the API runs one worker, since its sign-in failure budget is held in the"
    " process's memory"
)
WORKERS_UNREAD = "WEB_CONCURRENCY: not a number of workers uvicorn can read"
WORKERS_REMEDY = {
    "--workers": "Pass --workers 1, as the image's command does",
    "WEB_CONCURRENCY": (
        "Set WEB_CONCURRENCY to 1 or remove it from the environment, or pass --workers 1,"
        " as the image's command does"
    ),
}


def workers_refusal(source: str, unread: bool = False) -> str:
    """The text the worker count's refusal writes: the heading, what was refused (a count
    above one from `source`, or with `unread` a `WEB_CONCURRENCY` that `int()` cannot
    read), and the remedy for that source."""
    what = WORKERS_UNREAD if unread else WORKERS_NAMED.format(source=source)
    return "".join(f"{line}\n" for line in (WORKERS_HEADING, what, WORKERS_REMEDY[source]))


def _refuse(text: str) -> NoReturn:
    sys.stderr.write(text)
    sys.stderr.flush()
    raise SystemExit(1)


def _unreadable(value: str | None) -> bool:
    """Whether `value`, `WEB_CONCURRENCY` as the environment holds it, is one `Config`'s
    `int()` refuses. An absent one is not."""
    if value is None:
        return False
    try:
        int(value)
    except ValueError:
        return True
    return False


def one_worker(build: Callable[..., Config]) -> Callable[..., Config]:
    """`build`, uvicorn's `Config`, refusing a configuration under which uvicorn's `run`
    would start its supervisor of more than one worker: a resolved count above one, not
    under `--reload`, which ignores it. When `Config` raises a `ValueError`, a
    `WEB_CONCURRENCY` in the environment that `int()` refuses, judged only when the command
    line gave no count, is refused in its place, whichever failure `Config` met first; any
    other `ValueError` propagates as uvicorn raised it (#244). `Config` sets up logging
    before it loads an `--env-file`, so where logging fails, a count only the file holds
    is never read and logging's error propagates. What it returns is `build`'s own object,
    so nothing downstream sees another type."""

    def config(*args: Any, **kwargs: Any) -> Config:
        source = "WEB_CONCURRENCY" if kwargs.get("workers") is None else "--workers"
        try:
            built = build(*args, **kwargs)
        except ValueError:
            if source == "WEB_CONCURRENCY" and _unreadable(os.environ.get("WEB_CONCURRENCY")):
                _refuse(workers_refusal(source, unread=True))
            raise
        if built.workers > 1 and not built.should_reload:
            _refuse(workers_refusal(source))
        return built

    return config


def main(argv: list[str] | None = None) -> None:
    """Refuse the environment if it sets a `UVICORN_` variable, with the status 1 and the
    refusal on standard error; otherwise run uvicorn's command line on `argv` (the
    process's own arguments when it is `None`), under uvicorn's own name, so a usage error
    reads as the `uvicorn` script's, with its `Config` refusing more than one worker
    (`one_worker`) in the same way. uvicorn's command line ends the process itself, as
    click's standalone mode does, so its exits are the `uvicorn` script's too. The
    `Config` it held before is put back as it ends, so a caller in the same process, a
    test, finds uvicorn as it was."""
    named, others = refused(os.environ)
    if named or others:
        _refuse(refusal(named, others))
    built = COMMAND_MODULE.Config
    COMMAND_MODULE.Config = one_worker(built)
    try:
        uvicorn_main(args=argv, prog_name="uvicorn")
    finally:
        COMMAND_MODULE.Config = built


if __name__ == "__main__":
    main()
