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

The image's command, every command the project documents and the launch configuration's
starter (`.claude/launch.json`) run this module (`python -m app.launch app.main:app …`).
A direct `uvicorn app.main:app`, which no document or configuration runs, still reads its
options from the environment as uvicorn declares. The module holds uvicorn's options and
no other variable: `_UVICORN_COMPLETE`, click's shell completion, still prints a
completion script and exits 0 with no server, and Python reads its own variables
(`PYTHONWARNINGS` among them) before this module runs.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping

import click
from uvicorn.main import main as uvicorn_main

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


def main(argv: list[str] | None = None) -> None:
    """Refuse the environment if it sets a `UVICORN_` variable, with the status 1 and the
    refusal on standard error; otherwise run uvicorn's command line on `argv` (the
    process's own arguments when it is `None`), under uvicorn's own name, so a usage error
    reads as the `uvicorn` script's. uvicorn's command line ends the process itself, as
    click's standalone mode does, so its exits are the `uvicorn` script's too."""
    named, others = refused(os.environ)
    if named or others:
        sys.stderr.write(refusal(named, others))
        sys.stderr.flush()
        raise SystemExit(1)
    uvicorn_main(args=argv, prog_name="uvicorn")


if __name__ == "__main__":
    main()
