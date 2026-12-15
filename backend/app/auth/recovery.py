"""The host-side break-glass recovery command (upstream §5.6, credentials lost; upstream §5.7;
upstream #188).

**Never an HTTP endpoint.** The operator runs it inside the API container (or from
source) when an administrator is locked out — a forgotten password, a lost
second factor. It resets a principal's local credential and revokes its sessions,
or just revokes sessions, straight against the database. Being host-only is the
point: the ability to overwrite a credential must require shell access to the
host, not a request, so no network path can reach it (upstream §5.6, route bypass).

    python -m app.auth.recovery list-principals      # who can sign in, and how
    python -m app.auth.recovery reset-password --login-name admin   # prompts
    python -m app.auth.recovery reset-password --login-name admin --password-stdin < secret
    python -m app.auth.recovery revoke-sessions      # sign every browser out
    python -m app.auth.recovery prune-audit --older-than-days 180
    python -m app.auth.recovery rebind-oidc          # OIDC mode: forget a bound identity

**Nothing here assumes one administrator** (rule 15). A command acts on the
principal it is told about — `--login-name`, or `--principal` with an id from
`list-principals` — and, told about none, on the only administrator there is,
refusing when there are several. `reset-password` never sets a password a
principal cannot sign in with: a principal with no sign-in name (one first bound
in OIDC mode) is refused unless `--login-name` gives it one, beside `--principal`
(#102). On an unclaimed instance `reset-password
--login-name NAME --reference-currency CODE` claims it: the first administrator,
in the default tenant, with the reference currency whoever runs it chose (#58).
Both are required then, and `--reference-currency` is refused on a claimed
instance: a claim chooses the currency once, and this command never changes it.

`--password-stdin` takes the first line of standard input and ignores what follows. The
password is that line with its one line ending, LF or CRLF, removed: leading, interior
and trailing spaces and tabs are part of it, and a line that still ends in a carriage
return is refused, nothing written (#120). A file saved on Windows works as it is. The
line is read as bytes and is UTF-8, as the sign-in form sends a password, whatever the
locale: a first line that is not is refused in the server's sentence, nothing written,
and what follows it is never decoded. The prompt refuses typed input it cannot read as
text the same way (#240).

What the command prints on standard output, a stored display name included, is printed
whole on a writable stream of any encoding: a character the stream cannot hold is written
as a backslash escape, as standard error always writes one. That is encoding only: a
closed or broken standard output, or a standard error that cannot be written, still loses
what the command meant to write there (#240).

A command line the parser refuses is refused with the refusing parser's usage line, one
of the server's sentences and exit status 2. Nothing typed is quoted: text cannot tell a
password pasted into the wrong place from a typo (#119).

Every command prints what it did and appends an audit event, except
`list-principals`, which only reads.
`rebind-oidc` (upstream #191) clears one principal's `(issuer, subject)` (the one
`--principal` names, or else the only principal holding one), revokes its sessions and
purges every MCP OAuth grant (upstream #214) — the provider's refresh tokens behind them
are asked to be revoked at the provider, best effort, after the commit; the instance
then prints a setup token at its next start, and the next provider login that presents
it is bound to that administrator — the operator never types a subject. It is how a lost
identity-provider account, or a change of provider, is recovered from.

No command reports success for a principal it leaves unable to sign in (#121).
`reset-password` refuses a principal that holds no membership, and `rebind-oidc` one
that is not an administrator, since only a claim binds and a claim binds only an
administrator; in OIDC mode `rebind-oidc` also refuses while another administrator
already holds no binding, since the one setup token could not say which of the two it
is for. With no `--principal`, `rebind-oidc` refuses where no principal holds a binding:
there is none to clear, and the command is never a way to sign everyone out (#160).
Named by `--principal`, a principal that holds no binding is refused for the same reason
(#187), after the two refusals above, which speak first when they apply too.
Each refusal writes nothing, not even a security event, and exits with status 1. A
success says what to do next in the mode the instance is in: a password is no way in
while it signs in at a provider, and a binding cleared in local mode is made again only
by a claim once it is in OIDC mode.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import sys
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

import asyncpg
from sqlalchemy import event
from sqlalchemy.exc import DataError, DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import log_hygiene
from app.config import counts_back_from_now, days_written, get_settings
from app.db import get_sessionmaker
from app.exceptions import InvalidInputError
from app.services import audit as audit_service
from app.services import auth as auth_service
from app.services import oidc as oidc_service

# The parser chooses the command. Never put an option, a row or a driver's
# message in advice an operator might paste into a support request (#237).
_CHECK_WRITE = {
    "reset-password": (
        "Check security_event for auth.recovery_run targeting recovery reset-password "
        "and verify the intended principal with `list-principals` before retrying."
    ),
    "revoke-sessions": (
        "Check security_event for auth.recovery_run targeting recovery revoke-sessions "
        "before retrying. A retry signs out new sessions too."
    ),
    "prune-audit": (
        "Check security_event for auth.audit_pruned targeting maintenance prune-audit "
        "before retrying. A retry uses a later cutoff."
    ),
}
_UNREACHABLE = (
    "Could not connect to the database for {action}. "
    "Check that the database is running and the connection settings are correct."
)
_DISCONNECTED = (
    "Lost the database connection during the OIDC rebind. "
    "Once the database is reachable, run `list-principals` and check the intended "
    "administrator. If the original binding is still in place, retry `rebind-oidc` "
    "with the same arguments. If the binding is clear, do not retry. This run did "
    "not ask the provider to revoke any purged grants. "
)


def _action(command: str) -> str:
    return "the OIDC rebind" if command == "rebind-oidc" else f"`{command}`"


def _failure(error: Exception, *, command: str, mode: str, checkout: bool, committed: bool) -> str:
    """Classify by type alone. SQLAlchemy wraps a statement's asyncpg error
    in its adapter's error, then DBAPIError. Even with parameters hidden the
    driver can quote a row (#177, #235)."""
    action = _action(command)
    driver = error
    invalidated = isinstance(error, DBAPIError) and error.connection_invalidated
    if isinstance(error, DBAPIError):
        driver = getattr(error.orig, "__cause__", None)
    if invalidated or isinstance(driver, (ConnectionError, asyncpg.PostgresConnectionError)):
        if checkout:
            return _UNREACHABLE.format(action=action)
        if command == "rebind-oidc":
            return _DISCONNECTED + REBIND_NEXT[mode]
        if command == "list-principals":
            advice = "Retry once the database is reachable."
        else:
            advice = "The change may have committed. " + _CHECK_WRITE[command]
        return f"Lost the database connection during {action}. {advice}"

    # A lost connection always gets the cautious advice above. For other
    # failures we may have seen a commit even before the service returned.
    after = ""
    if committed:
        if command == "rebind-oidc":
            after = (
                " The binding was cleared. This run did not contact the provider. "
                + REBIND_NEXT[mode]
            )
        else:
            after = " " + _CHECK_WRITE[command]
    if isinstance(error, (DataError, IntegrityError)) or isinstance(
        driver, (asyncpg.DataError, asyncpg.IntegrityConstraintViolationError)
    ):
        state = "security events" if command == "prune-audit" else "sign-in state"
        if not committed:
            return f"Could not complete {action}. Check the stored {state}."
        # Say it once, the commit first (#240).
        return (
            f"{action[0].upper()}{action[1:]} committed, then failed. Check the stored {state}."
            + after
        )
    if committed and command != "rebind-oidc":
        after = " The change committed." + after
    # The API's renderer needs neither the record factory nor the process hooks.
    # If rendering itself fails, never let the interpreter print either exception.
    sentence = f"An unexpected error occurred during {action}." + after
    try:
        return sentence + "\n" + log_hygiene._frames(error)
    except Exception:
        return sentence


async def _database[T](command: str, service: Callable[..., Awaitable[T]], **kwargs) -> T:
    """One session and failure boundary for every command. Build settings
    outside it so a settings refusal keeps its own text."""
    mode = _mode()
    checkout = True
    committed = False

    def after_commit(session):
        nonlocal committed
        if not session.in_nested_transaction():
            committed = True

    try:
        async with get_sessionmaker()() as session:
            event.listen(session.sync_session, "after_commit", after_commit)
            # The driver raises a server refusal raw at connect. The dialect's
            # first statements can already fail with a wrapped disconnect.
            try:
                await session.connection()
            except (OSError, asyncpg.PostgresError, asyncpg.ClientConfigurationError):
                action = _action(command)
                raise auth_service.RecoveryError(_UNREACHABLE.format(action=action)) from None
            checkout = False
            return await service(session, **kwargs)
    except (auth_service.RecoveryError, InvalidInputError):
        raise
    except Exception as exc:
        raise auth_service.RecoveryError(
            _failure(exc, command=command, mode=mode, checkout=checkout, committed=committed)
        ) from None


async def _rebind_oidc(
    principal_id: uuid.UUID | None,
) -> tuple[oidc_service.RebindOutcome, int | None]:
    settings = get_settings()
    outcome = await _database(
        "rebind-oidc",
        oidc_service.recovery_rebind_oidc,
        settings=settings,
        principal_id=principal_id,
    )
    # After the commit and outside the write gate: the provider is asked, best effort.
    try:
        revoked_upstream = await oidc_service.revoke_purged_grants_upstream(
            settings, outcome.upstream
        )
    except Exception:
        # The rebind committed. The provider count alone is unknown, even if
        # some revocations succeeded before the failure.
        revoked_upstream = None
    return outcome, revoked_upstream


async def _prune_audit(session: AsyncSession, older_than_days: int) -> int:
    before = datetime.now(UTC) - timedelta(days=older_than_days)
    return await audit_service.prune_events(session, before=before)


#: What a reported success tells the operator to do next, by the mode the instance is in
#: (#121): a principal the command acted on signs in in that mode, or the report says what
#: lets it. A password is no way in while the instance signs in through a provider, and a
#: binding cleared in local mode is made again only by a claim in OIDC mode.
RESET_NEXT = {
    "local": "Sign in with the new password.",
    "oidc": (
        "This instance signs in at the identity provider (AUTH_MODE=oidc), never with a "
        "password: the password signs in once AUTH_MODE is local."
    ),
}
REBIND_NEXT = {
    "oidc": (
        "Restart the API to get a setup token, then sign in at the identity provider with "
        "it; that identity is bound to the administrator left unbound."
    ),
    "local": (
        "This instance signs in with passwords (AUTH_MODE=local), where no binding is "
        "used: an administrator with no password gets one from `reset-password "
        "--principal <id> --login-name <name>`. Once AUTH_MODE is oidc, the API prints a "
        "setup token at its start; sign in at the identity provider with it, and that "
        "identity is bound to the administrator left unbound."
    ),
}


#: `--password-stdin`'s refusal of a line that still ends in a carriage return once its
#: one line ending is removed (#120). The server's sentence: it quotes nothing read.
STDIN_PASSWORD_ENDS_IN_CR = (
    "the password read from standard input still ends in a carriage return once its "
    "line ending is removed, which a typed password never does; pipe it as one line "
    "ending in a single LF or CRLF"
)


#: `--password-stdin`'s refusal of a first line that is not UTF-8 text (#240). The
#: server's sentence: it names no byte and no position of what was read.
STDIN_PASSWORD_NOT_UTF8 = (
    "the password read from standard input is not UTF-8 text, which a password typed "
    "at the sign-in screen always is; save it as UTF-8 and pipe it again"
)
#: The prompt's refusal of typed input it cannot read as text (#240).
TYPED_PASSWORD_UNREADABLE = (
    "the password typed could not be read as text in the terminal's encoding; type it "
    "in a terminal whose encoding matches the locale's, or pipe it as UTF-8 with "
    "--password-stdin"
)


def _password_from_stdin(line: bytes) -> str:
    """The password standard input's first line carries, read as the bytes it is (#240).
    The line is UTF-8, as the sign-in form sends a password, whatever encoding or error
    handler the stream was opened with: a line that is not is refused before anything is
    read from or written to the database, in a sentence that names no byte of it. Its
    framing is then #120's (`_password_from_line`). Only the first line is decoded, so
    what follows it is never read as text."""
    try:
        text = line.decode("utf-8")
    except UnicodeDecodeError:
        raise SystemExit(STDIN_PASSWORD_NOT_UTF8) from None
    return _password_from_line(text)


def _typed(prompt: str) -> str:
    """One password typed at `getpass`'s prompt. It decodes what was typed in the
    terminal's encoding, strictly; with no terminal it reads standard input, whose
    error handler may keep an undecodable byte as a lone surrogate. Either is refused
    in the server's sentence, which names nothing typed (#240)."""
    try:
        typed = getpass.getpass(prompt)
        typed.encode("utf-8")
    except UnicodeError:
        raise SystemExit(TYPED_PASSWORD_UNREADABLE) from None
    return typed


def _password_from_line(line: str) -> str:
    """The password a line from standard input carries (#120): the line with exactly one
    line ending removed, CRLF or LF, and nothing else. Leading, interior and trailing
    spaces and tabs are part of the password. A carriage return left at its end is a
    framing accident (a CRLF after a stray CR, an old Mac line ending), never something
    typed, so the line is refused before anything is read from or written to the
    database. An empty line, or nothing before end of file, is an empty password, which
    the service refuses as too short."""
    if line.endswith("\r\n"):
        line = line[:-2]
    elif line.endswith("\n"):
        line = line[:-1]
    if line.endswith("\r"):
        raise SystemExit(STDIN_PASSWORD_ENDS_IN_CR)
    return line


def _read_password(from_stdin: bool) -> str:
    if from_stdin:
        # The first line only: what follows it is not the password and is never used.
        return _password_from_stdin(sys.stdin.buffer.readline())
    first = _typed("New password: ")
    second = _typed("Confirm password: ")
    if first != second:
        raise SystemExit("The passwords did not match.")
    return first


#: The flag that carries each field a service refusal can name here, so the
#: command says where to put the value the service asked for.
_FLAGS = {"reference_currency": "--reference-currency"}


def _with_its_flag(refusal: InvalidInputError) -> str:
    """The service's refusal, in its own words, with the flag its field is passed
    by. The service judges the value (one predicate for every writer); this
    command only says which flag it meant."""
    flag = _FLAGS.get((refusal.params or {}).get("field", ""))
    return f"{refusal} Pass it with {flag}." if flag else str(refusal)


#: What the command's parser says when it refuses a command line (#119). argparse's own
#: refusals quote what was typed: an unknown command, an unknown option, an extra
#: argument, a value given to a flag that takes none, a value its type could not read.
#: Text cannot tell a password pasted into the wrong place from a typo, so each refusal
#: is one of these sentences, which name at most an option or a command by the name the
#: parser declared for it, and never hold anything typed (rule 20).
NO_COMMAND = "name a command (the usage line lists them)"
UNKNOWN_COMMAND = "that is not one of this program's commands (the usage line lists them)"
UNKNOWN_OPTION = "an option this command does not have was given (--help lists its options)"
EXTRA_ARGUMENT = "an argument this command does not take was given (--help lists what it takes)"
NEEDS_A_VALUE = "expected one argument"
TAKES_NO_VALUE = "takes no value"
NOT_A_PRINCIPAL_ID = "not a principal id (`list-principals` shows them)"
NOT_DAYS = "not a whole number of days"
DAYS_OUT_OF_RANGE = "must be at least 1, and no more days than the calendar goes back"
NOT_A_VALUE = "not a value this option takes (--help describes it)"
UNREADABLE = "the command line could not be read (--help describes it)"

#: What a `type=` conversion may refuse with: its own sentence, never the conversion's.
_TYPE_REFUSALS = {s: s for s in (NOT_A_PRINCIPAL_ID, NOT_DAYS, DAYS_OUT_OF_RANGE)}
#: Sentences this module hands `error` itself.
_OWN_REFUSALS = {s: s for s in (UNKNOWN_OPTION, EXTRA_ARGUMENT)}


class _Parser(argparse.ArgumentParser):
    """The command's parser, and every command's (`add_subparsers` makes them of the
    parser's own class): its refusals are the server's sentences (#119).

    argparse hands `error` a message it built with what was typed in it. `error` never
    writes that message: it reads which refusal it is from argparse's fixed text before
    the first place anything typed can stand, and writes the usage line and one of the
    sentences above, with the option it concerns named as the parser declared it. A
    message it does not recognise is `UNREADABLE`. Abbreviated options are off, so a
    prefix of an option is refused, never guessed at."""

    def __init__(self, *args, **kwargs):
        kwargs["allow_abbrev"] = False
        super().__init__(*args, **kwargs)

    def parse_args(self, args=None, namespace=None):
        # argparse joins what it could not place into its refusal; the parser only says
        # whether any of it reads as an option.
        parsed, extras = self.parse_known_args(args, namespace)
        if extras:
            looks_like_option = any(e.startswith("-") and e != "--" for e in extras)
            self.error(UNKNOWN_OPTION if looks_like_option else EXTRA_ARGUMENT)
        return parsed

    def error(self, message: str):
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: error: {self._sentence(message)}\n")

    def _declared_names(self) -> list[str]:
        """How argparse names each argument this parser declares (`-h/--help`, the
        command's `command`, `--principal`)."""
        return [
            "/".join(action.option_strings) if action.option_strings else action.dest
            for action in self._actions
        ]

    def _sentence(self, message: str) -> str:
        if message in _OWN_REFUSALS:
            return _OWN_REFUSALS[message]
        if message == "the following arguments are required: command":
            return NO_COMMAND
        for name in self._declared_names():
            if not message.startswith(f"argument {name}: "):
                continue
            rest = message[len(f"argument {name}: ") :]
            if rest.startswith("invalid choice: "):
                return UNKNOWN_COMMAND
            if rest in _TYPE_REFUSALS:
                said = _TYPE_REFUSALS[rest]
            elif rest == "expected one argument":
                said = NEEDS_A_VALUE
            elif rest.startswith("ignored explicit argument "):
                said = TAKES_NO_VALUE
            else:
                said = NOT_A_VALUE
            return f"argument {name}: {said}"
        return UNREADABLE


def _principal_id(raw: str) -> uuid.UUID:
    """`--principal`'s value as an id. argparse's own refusal of a type quotes the
    value it could not read; this one is the server's sentence and quotes nothing
    (rule 20)."""
    try:
        return uuid.UUID(raw)
    except ValueError:
        raise argparse.ArgumentTypeError(NOT_A_PRINCIPAL_ID) from None


def _days(raw: str) -> int:
    """`--older-than-days`'s value: a whole number of days that the clock can count back
    from now, read in the grammar `AUDIT_RETENTION_DAYS` is read in (`days_written`, #211)
    and judged by the predicate it is judged by (#201). Each refusal is the server's
    sentence (#119), and no conversion of the text is made outside the grammar."""
    days = days_written(raw)
    if days is None:
        raise argparse.ArgumentTypeError(NOT_DAYS)
    if not counts_back_from_now(days):
        raise argparse.ArgumentTypeError(DAYS_OUT_OF_RANGE)
    return days


def _mode() -> str:
    """The sign-in mode the instance is in: the operator's `AUTH_MODE`, which the API
    reads from the same settings."""
    return str(get_settings().auth_mode)


def _principal_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--principal",
        type=_principal_id,
        default=None,
        help="the principal's id, from list-principals",
    )


def build_parser() -> _Parser:
    """The command's parser, its five commands' parsers inside it."""
    parser = _Parser(
        prog="python -m app.auth.recovery",
        description="Host-side recovery for a locked-out administrator (never an HTTP endpoint).",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list-principals", help="list every principal, its sign-in name and role")
    reset = sub.add_parser(
        "reset-password",
        help="set a principal's password and revoke its sessions; claims an unclaimed instance",
    )
    reset.add_argument(
        "--login-name",
        default=None,
        help="the sign-in name of the principal to act on; with --principal, the name "
        "given to a principal that has none",
    )
    reset.add_argument(
        "--reference-currency",
        default=None,
        help="an ISO 4217 code, such as EUR: required when this claims an unclaimed "
        "instance, and refused on a claimed one",
    )
    _principal_argument(reset)
    reset.add_argument(
        "--password-stdin",
        action="store_true",
        help="read the new password from the first line of stdin, its one LF or CRLF "
        "removed, instead of prompting",
    )
    sub.add_parser(
        "revoke-sessions", help="revoke every browser session without changing any password"
    )
    prune = sub.add_parser("prune-audit", help="delete old audit events and record the prune")
    prune.add_argument(
        "--older-than-days",
        type=_days,
        default=180,
        help="delete events older than this many days (default: 180)",
    )
    rebind = sub.add_parser(
        "rebind-oidc",
        help="OIDC mode: clear a principal's bound identity and revoke its sessions; the "
        "next start prints a setup token and the next provider login binds",
    )
    _principal_argument(rebind)
    return parser


def _escape_what_stdout_cannot_encode() -> None:
    """Standard output writes a character its encoding cannot hold as a backslash
    escape, as standard error always does, so a result (a stored display name, the
    usage line, `--help`) is printed whole on an ASCII stream and never fails after a
    commit with the character it could not write (#240). A stream that is not a text
    file of the interpreter's (none, or one a caller swapped in) is left as it is."""
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if reconfigure is not None:
        reconfigure(errors="backslashreplace")


def main(argv: list[str] | None = None) -> int:
    _escape_what_stdout_cannot_encode()
    args = build_parser().parse_args(argv)

    # A stop can arrive even during session close, before we handle the
    # failure, or during conversion to SystemExit. Suppress both implicit
    # context and explicit cause without changing the stop's exit behaviour.
    try:
        try:
            return _dispatch(args)
        except auth_service.RecoveryError as exc:
            raise SystemExit(str(exc)) from exc
        except InvalidInputError as exc:
            raise SystemExit(_with_its_flag(exc)) from exc
    except BaseException as stop:
        raise stop from None


def _dispatch(args: argparse.Namespace) -> int:
    if args.command == "list-principals":
        rows = asyncio.run(_database(args.command, auth_service.recovery_list_principals))
        if not rows:
            print("No principals: the instance is unclaimed.")
        for row in rows:
            print(
                f"{row['id']}  role={row['role'] or '-'}  login_name={row['login_name'] or '-'}  "
                f"oidc_bound={'yes' if row['oidc_bound'] else 'no'}  "
                f"display_name={row['display_name'] or '-'}"
            )
        return 0

    if args.command == "reset-password":
        password = _read_password(args.password_stdin)
        revoked = asyncio.run(
            _database(
                args.command,
                auth_service.recovery_reset_password,
                password=password,
                login_name=args.login_name,
                principal_id=args.principal,
                reference_currency=args.reference_currency,
            )
        )
        print(f"Password reset. {revoked} session(s) revoked. {RESET_NEXT[_mode()]}")
        return 0

    if args.command == "revoke-sessions":
        revoked = asyncio.run(_database(args.command, auth_service.recovery_revoke_sessions))
        print(f"{revoked} session(s) revoked. Every browser must sign in again.")
        return 0

    if args.command == "rebind-oidc":
        outcome, revoked_upstream = asyncio.run(_rebind_oidc(args.principal))
        provider = (
            "number revoked at the provider unknown"
            if revoked_upstream is None
            else f"{revoked_upstream} revoked at the provider"
        )
        print(
            f"OIDC binding cleared. {outcome.sessions_revoked} session(s) revoked. "
            f"{outcome.grants_purged} MCP grant(s) and {outcome.codes_purged} pending code(s) "
            f"purged, {provider}. {REBIND_NEXT[_mode()]}"
        )
        if revoked_upstream is None:
            print("Warning: could not confirm revocation at the provider.", file=sys.stderr)
            return 1
        return 0

    deleted = asyncio.run(
        _database(args.command, _prune_audit, older_than_days=args.older_than_days)
    )
    print(f"Deleted {deleted} audit event(s) older than {args.older_than_days} days.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
