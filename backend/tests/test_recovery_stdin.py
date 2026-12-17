"""How `recovery reset-password --password-stdin` frames a password piped as a line (#120).

The command takes the first line of standard input and removes exactly one line ending,
CRLF or LF. Nothing else is removed: leading, interior and trailing spaces and tabs are
part of the password. A line that still ends in a carriage return after that (`\\r\\r\\n`,
an old Mac line ending) is refused with the server's sentence and nothing written. An
empty line, and end of file with nothing read, are an empty password, which the service
refuses as too short. What follows the first line is never the password.

On `main` the command removed one LF and nothing else, so a line saved on Windows set the
password with its carriage return: the command reported the reset, and the password as
typed was then refused at sign-in.

Every row runs the command as the operator does, as a real process with the bytes on its
standard input, in two states: an instance claimed with a password, one browser signed
in, and an unclaimed instance, which the same command claims. Each row asserts the exit
status and what was printed, what is stored, and a sign-in.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import select

from app.auth import credentials
from app.auth.setup_token import setup_token_state
from app.db import get_sessionmaker
from app.models import Credential
from tests.keeper import without_a_terminal
from tests.oidc_fake import ORIGIN
from tests.test_sign_in_changes import _local_start, _what_recovery_writes

pytestmark = pytest.mark.anyio

BACKEND = Path(__file__).resolve().parents[1]

#: The password the claimed instance was set up with, and the one each row pipes.
CLAIMED = "correct-horse-battery-staple"
NEW = "new-horse-battery-staple"
SPACED = " \t new horse\tbattery  staple \t"

#: What the command prints, written out.
RESET_DONE = "Password reset. {revoked} session(s) revoked. Sign in with the new password.\n"
ENDS_IN_CR = (
    "the password read from standard input still ends in a carriage return once its "
    "line ending is removed, which a typed password never does; pipe it as one line "
    "ending in a single LF or CRLF\n"
)
TOO_SHORT = "The password needs at least 12 characters.\n"

#: (row, the bytes piped, the password stored, or the refusal printed). Literal: never
#: derived from the code under test.
ROWS = [
    ("crlf", f"{NEW}\r\n", ("set", NEW)),
    ("lf", f"{NEW}\n", ("set", NEW)),
    ("no-final-newline", NEW, ("set", NEW)),
    ("eof-nothing", "", ("refused", TOO_SHORT)),
    ("empty-line", "\n", ("refused", TOO_SHORT)),
    ("empty-crlf-line", "\r\n", ("refused", TOO_SHORT)),
    ("cr-crlf", f"{NEW}\r\r\n", ("refused", ENDS_IN_CR)),
    ("lone-cr", f"{NEW}\r", ("refused", ENDS_IN_CR)),
    ("cr-alone", "\r", ("refused", ENDS_IN_CR)),
    ("old-mac-lines", f"{NEW}\rsecond-line-is-not-it\r", ("refused", ENDS_IN_CR)),
    ("second-line", f"{NEW}\nsecond-line-is-not-it\n", ("set", NEW)),
    ("second-line-crlf", f"{NEW}\r\nsecond-line-is-not-it\r\n", ("set", NEW)),
    ("whitespace-lf", f"{SPACED}\n", ("set", SPACED)),
    ("whitespace-crlf", f"{SPACED}\r\n", ("set", SPACED)),
    ("whitespace-eof", SPACED, ("set", SPACED)),
    ("interior-cr", "new-horse\rbattery-staple\n", ("set", "new-horse\rbattery-staple")),
]


def _recovery(argv: list[str], stdin: str) -> tuple[int, str, str]:
    """`python -m app.auth.recovery <argv>` as its own process, `stdin` piped to it as
    bytes: its exit status, what it printed and what it wrote to standard error. It reads
    the suite's database from `DATABASE_URL`, which the conftest set."""
    run = subprocess.run(
        [sys.executable, "-m", "app.auth.recovery", *argv],
        cwd=BACKEND,
        env={**os.environ, "AUTH_MODE": "local"},
        input=stdin.encode(),
        capture_output=True,
        timeout=120,
    )
    return run.returncode, run.stdout.decode(), run.stderr.decode()


async def _claim_with_a_password() -> None:
    """An instance claimed in local mode through the setup screen, one browser signed in."""
    async with _local_start() as (live, client):
        claimed = await client.post(
            "/auth/setup",
            json={
                "login_name": "admin",
                "token": setup_token_state(live).issue(),
                "password": CLAIMED,
                "reference_currency": "AUD",
            },
            headers=ORIGIN,
        )
        assert claimed.status_code == 200, claimed.text


async def _stored_hash() -> str:
    async with get_sessionmaker()() as session:
        (row,) = (await session.execute(select(Credential))).scalars().all()
        return row.secret_hash


async def _sign_in(password: str) -> tuple[int, str]:
    """A fresh browser's sign-in as `admin` with `password`, on a fresh start in local
    mode, and the session state the instance reports."""
    async with _local_start() as (_, client):
        state = (await client.get("/auth/session")).json()["state"]
        response = await client.post(
            "/auth/login",
            json={"login_name": "admin", "password": password},
            headers=ORIGIN,
        )
        return response.status_code, state


def _near_misses(piped: str, stored: str) -> set[str]:
    """What a framing that removed too much or too little would have stored instead."""
    first = piped.split("\n", 1)[0] + ("\n" if "\n" in piped else "")
    return {
        piped,
        first,
        first.rstrip("\n"),
        first.rstrip("\r\n"),
        first.strip(),
        stored.strip(),
        stored + "\r",
    } - {stored}


@pytest.mark.parametrize("state", ["claimed", "unclaimed"])
@pytest.mark.parametrize(("piped", "expected"), [row[1:] for row in ROWS], ids=[r[0] for r in ROWS])
async def test_a_piped_password_is_its_first_line_with_one_line_ending_removed(
    state, piped, expected
):
    """Each row: the exit status and what the command printed, the stored hash, and a
    sign-in. A refusal writes nothing at all: no password, no session revoked, no
    security event or audit row, and the instance is as it was."""
    argv = ["reset-password", "--password-stdin"]
    if state == "claimed":
        await _claim_with_a_password()
    else:
        argv += ["--login-name", "admin", "--reference-currency", "AUD"]
    before = await _what_recovery_writes()

    code, out, err = await asyncio.to_thread(_recovery, argv, piped)

    outcome, value = expected
    if outcome == "refused":
        assert (code, out, err) == (1, "", value)
        assert NEW not in err and "second-line" not in err
        assert await _what_recovery_writes() == before
        if state == "claimed":
            assert await _sign_in(CLAIMED) == (200, "anonymous")
        else:
            assert (await _sign_in(CLAIMED))[1] == "unclaimed"
        return

    revoked = 1 if state == "claimed" else 0
    assert (code, out, err) == (0, RESET_DONE.format(revoked=revoked), "")
    assert await _sign_in(value) == (200, "anonymous")
    stored = await _stored_hash()
    assert credentials.verify_password(stored, value)
    for other in _near_misses(piped, value):
        assert not credentials.verify_password(stored, other), repr(other)


# #240. The first line is read as bytes and is UTF-8 whatever the stream's encoding or
# error handler, so each row runs under a strict UTF-8 stdin (`LC_ALL=en_US.UTF-8` from
# source), a `surrogateescape` one (the C and C.UTF-8 locales, where Python's UTF-8 mode
# is on) and an ASCII one. On `main` the strict stream printed a traceback naming one byte
# of the password and its position, and the escaping one handed the hasher a lone
# surrogate and called the bad file a bug.
NOT_UTF8 = (
    "the password read from standard input is not UTF-8 text, which a password typed "
    "at the sign-in screen always is; save it as UTF-8 and pipe it again\n"
)
TYPED_UNREADABLE = (
    "the password typed could not be read as text in the terminal's encoding; type it "
    "in a terminal whose encoding matches the locale's, or pipe it as UTF-8 with "
    "--password-stdin\n"
)
UMLAUT = "new-hörse-battery-stäple"
STREAMS = {
    "strict": "utf-8:strict",
    "surrogateescape": "utf-8:surrogateescape",
    "ascii": "ascii",
}
#: (row, the bytes piped, the password stored, or None for the refusal). Literal.
UNDECODABLE_ROWS = [
    ("invalid-start-byte", b"abc\xffdef-secret-horse\n", None),
    ("truncated-sequence", UMLAUT.encode()[:-2] + b"\xc3\n", None),
    ("latin-1", UMLAUT.encode("latin-1") + b"\n", None),
    ("encoded-surrogate", b"new-horse-\xed\xa0\x80-battery\n", None),
    ("undecodable-before-crlf", b"new-horse-battery\xff\r\n", None),
    ("non-ascii", UMLAUT.encode() + b"\n", UMLAUT),
    ("non-ascii-crlf", UMLAUT.encode() + b"\r\n", UMLAUT),
    ("undecodable-second-line", NEW.encode() + b"\n\xff\xfe-second-line\n", NEW),
]
#: What a refusal must never hold: the bytes, their position, the decoder's words.
UNSAID = ("0xff", "\\xff", "0xc3", "0xed", "position", "Unicode", "codec", "Traceback")


def _piped_bytes(
    argv: list[str], stdin: bytes, stream: str, *, terminal: bool = True
) -> tuple[int, str, str]:
    """`_recovery` with `stdin` as raw bytes and the interpreter's standard streams opened
    with `stream` (`PYTHONIOENCODING`), the locale's own say taken away. With `terminal`
    false it runs with no controlling terminal, as `without_a_terminal` runs it (#230)."""
    environment = {**os.environ, "AUTH_MODE": "local", "PYTHONIOENCODING": stream}
    environment.pop("PYTHONUTF8", None)
    command = [sys.executable, "-m", "app.auth.recovery", *argv]
    if terminal:
        run = subprocess.run(
            command, cwd=BACKEND, env=environment, input=stdin, capture_output=True, timeout=120
        )
        code, out, err = run.returncode, run.stdout, run.stderr
    else:
        code, out, err = without_a_terminal(command, environment, stdin, timeout=120)
    return code, out.decode(), err.decode("utf-8", "backslashreplace")


@pytest.mark.parametrize("state", ["claimed", "unclaimed"])
@pytest.mark.parametrize("stream", STREAMS)
@pytest.mark.parametrize(
    ("piped", "stored"), [row[1:] for row in UNDECODABLE_ROWS], ids=[r[0] for r in UNDECODABLE_ROWS]
)
async def test_a_piped_password_is_read_as_utf8_whatever_the_stream(state, stream, piped, stored):
    """A first line that is not UTF-8 is refused in the server's sentence, exit 1, with
    nothing written and nothing of the line said; a UTF-8 one sets the password it
    holds, framed as #120 frames it, on every stream; a second line is never decoded."""
    argv = ["reset-password", "--password-stdin"]
    if state == "claimed":
        await _claim_with_a_password()
    else:
        argv += ["--login-name", "admin", "--reference-currency", "AUD"]
    before = await _what_recovery_writes()

    code, out, err = await asyncio.to_thread(_piped_bytes, argv, piped, STREAMS[stream])

    if stored is None:
        assert (code, out, err) == (1, "", NOT_UTF8)
        for unsaid in UNSAID:
            assert unsaid not in err
        assert await _what_recovery_writes() == before
        if state == "claimed":
            assert await _sign_in(CLAIMED) == (200, "anonymous")
        else:
            assert (await _sign_in(CLAIMED))[1] == "unclaimed"
        return
    revoked = 1 if state == "claimed" else 0
    assert (code, out, err) == (0, RESET_DONE.format(revoked=revoked), "")
    assert await _sign_in(stored) == (200, "anonymous")
    assert credentials.verify_password(await _stored_hash(), stored)


#: Where each stream refuses a confirmation that cannot be read after a first password
#: that can: the strict reader decodes ahead of the line it returns, so it refuses at the
#: first prompt; the escaping one hands the confirmation over as a lone surrogate.
_AT_CONFIRMATION = {"strict": "New password: ", "surrogateescape": "Confirm password: "}


@pytest.mark.parametrize("stream", ["strict", "surrogateescape"])
@pytest.mark.parametrize(
    ("typed", "stored", "refused_at"),
    [
        (b"abc\xffdef-secret-horse\n" * 2, None, None),
        ((UMLAUT.encode("latin-1") + b"\n") * 2, None, None),
        (UMLAUT.encode() + b"\n" + b"abc\xffdef-secret-horse\n", None, _AT_CONFIRMATION),
        ((UMLAUT.encode() + b"\n") * 2, UMLAUT, None),
    ],
    ids=["invalid-start-byte", "latin-1", "unreadable-confirmation", "non-ascii"],
)
async def test_a_typed_password_that_cannot_be_read_is_refused(stream, typed, stored, refused_at):
    """The prompt, with no terminal to open (`without_a_terminal`), reads standard
    input, as `getpass` falls back to: what it cannot read as text, strictly or kept as a
    lone surrogate, at either prompt, is refused in the server's sentence, exit 1,
    nothing written. What it can is the password, typed twice."""
    await _claim_with_a_password()
    before = await _what_recovery_writes()

    code, out, err = await asyncio.to_thread(
        _piped_bytes, ["reset-password"], typed, STREAMS[stream], terminal=False
    )

    if stored is None:
        assert (code, out) == (1, "")
        assert err.endswith(TYPED_UNREADABLE), err
        assert "The passwords did not match." not in err
        if (refused_at or {}).get(stream) == "Confirm password: ":
            assert "New password: " in err and "Confirm password: " in err
        else:
            # Refused at the first prompt, before the second is shown.
            assert "New password: " in err and "Confirm password: " not in err
        for unsaid in UNSAID:
            assert unsaid not in err
        assert await _what_recovery_writes() == before
        assert await _sign_in(CLAIMED) == (200, "anonymous")
        return
    assert (code, out) == (0, RESET_DONE.format(revoked=1))
    assert await _sign_in(stored) == (200, "anonymous")
