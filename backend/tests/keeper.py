"""What a test runs a process under when the process may outlive the test runner (#222,
#230).

A `finally` is no stop: SIGTERM and SIGKILL end a process without running one. A process
a test starts in the runner's own group goes with a kill of that group, as the mutation
harness's limit sends, but a SIGTERM to the runner alone leaves it running, reparented,
with its port and its database connection. A process in a session of its own (no
controlling terminal, or a group to stop whole) is reached by neither, and a test never
starts one bare (#93: `.agents/testing-and-review.md` → "Mutation testing").

So a test starts any process that may not end on its own under `supervised`: a real
server (`serving`), uvicorn's supervisors (`tests/test_outside_logging.py`), a start a
mutant may let serve (`tests/test_uvicorn_environment.py`), and a command that must find
no terminal (`without_a_terminal`). The keeper ends what it leads when the runner goes,
however the runner goes. `tests/test_outside_logging.py` holds the runner that is ended
while each of these is up, and the sweep of every process a test starts.
"""

import contextlib
import os
import signal
import socket
import subprocess
import sys
import tempfile
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import IO

BACKEND = Path(__file__).resolve().parents[1]

#: What a supervised command runs under (#222): the leader of a process group of its own,
#: in a session of its own, which starts the command it is given in that group and ends
#: when it ends. Its standard input is the read end of a pipe whose write end the runner
#: alone holds, so the kernel closes it when the runner goes, however it goes: an exit, a
#: ^C, SIGTERM, which ends a process without running a `finally`, or SIGKILL, which the
#: mutation harness sends a run's session at its limit and which cannot reach a group in
#: another session. Then the keeper kills the group it leads, the command and every child
#: it started, and itself; it names the group by its own id, so the kill reaches that
#: group or none. SIGTERM, which the runner's own stop sends the whole group, it outlasts
#: until the command has stopped, so the runner's wait ends when the command has written
#: its last. It ends with the command's status, so a command that ends on its own is read
#: as it ended (#216). `-I`: the command's environment is the keeper's, and the keeper
#: reads none of it. Its first two arguments (#230) are the descriptor the command reads
#: as its standard input, or nothing for `/dev/null`, and the descriptors, comma
#: separated, the command keeps (a socket the test bound); the rest is the command.
KEEPER = (
    "import os, signal, subprocess, sys, threading\n"
    "signal.signal(signal.SIGTERM, lambda *_: None)\n"
    "given, kept, *command = sys.argv[1:]\n"
    "server = subprocess.Popen(\n"
    "    command,\n"
    "    stdin=int(given) if given else subprocess.DEVNULL,\n"
    "    pass_fds=[int(fd) for fd in kept.split(',') if fd],\n"
    ")\n"
    "def lifeline():\n"
    "    while os.read(0, 512):\n"
    "        pass\n"
    "    os.killpg(os.getpid(), signal.SIGKILL)\n"
    "threading.Thread(target=lifeline, daemon=True).start()\n"
    "sys.exit(server.wait())\n"
)


@contextlib.contextmanager
def supervised(
    command: list[str],
    env: dict[str, str],
    stdout: IO[bytes] | int,
    stderr: IO[bytes] | int,
    cwd: Path = BACKEND,
    *,
    stdin: int | None = None,
    pass_fds: Iterable[int] = (),
) -> Iterator[subprocess.Popen[bytes]]:
    """`command` under `KEEPER`, in a session of its own, from `cwd`, until the block
    ends; the process given is the keeper. `stdin` is a descriptor the command reads as
    its standard input (`/dev/null` when none), and `pass_fds` the descriptors it keeps.
    Then its group is stopped whole: SIGTERM, and SIGKILL if it has not ended 15 seconds
    later. A `finally` runs only when Python unwinds; whatever ends the runner without
    unwinding it ends the group through the keeper's lifeline."""
    kept = [*pass_fds]
    process = subprocess.Popen(
        [
            sys.executable,
            "-I",
            "-c",
            KEEPER,
            "" if stdin is None else str(stdin),
            ",".join(map(str, kept)),
            *command,
        ],
        cwd=cwd,
        env=env,
        stdin=subprocess.PIPE,
        stdout=stdout,
        stderr=stderr,
        pass_fds=[*([] if stdin is None else [stdin]), *kept],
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


@contextlib.contextmanager
def serving(
    script: str, *args: str, log: Path, env: dict[str, str] | None = None
) -> Iterator[tuple[subprocess.Popen[bytes], int]]:
    """A real server, `python -c script <socket> *args` from `backend/`, with `AUTH_MODE`
    local and `env` over the suite's own environment, `supervised` until the block ends:
    the keeper and the port of the socket the test bound and the script serves on, whose
    descriptor is the script's first argument. Everything it writes goes to `log`. The
    block waits for it to serve, or for it to end; on the way out it is stopped and waited
    for, so `log` then holds all it wrote."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    command = [sys.executable, "-c", script, str(listener.fileno()), *args]
    with (
        listener,
        log.open("wb") as output,
        supervised(
            command,
            {**os.environ, "AUTH_MODE": "local", **(env or {})},
            output,
            output,
            pass_fds=[listener.fileno()],
        ) as process,
    ):
        listener.close()
        yield process, port


def without_a_terminal(
    command: list[str], env: dict[str, str], given: bytes, *, cwd: Path = BACKEND, timeout: float
) -> tuple[int, bytes, bytes]:
    """`command` with no controlling terminal, `given` on its standard input: its status,
    standard output and standard error once it has ended. A process finds no terminal
    only in a session of its own, which a kill of the runner's group never reaches, so it
    runs `supervised` (#230). `given` is written whole, and the pipe closed, before the
    command starts, so it is no more than a pipe holds; a command still running after
    `timeout` seconds raises `subprocess.TimeoutExpired`, and is stopped."""
    read, write = os.pipe()
    with os.fdopen(write, "wb") as pipe:
        pipe.write(given)
    with (
        os.fdopen(read, "rb") as source,
        tempfile.TemporaryFile() as out,
        tempfile.TemporaryFile() as err,
    ):
        with supervised(command, env, out, err, cwd, stdin=source.fileno()) as process:
            status = process.wait(timeout=timeout)
        out.seek(0)
        err.seek(0)
        return status, out.read(), err.read()
