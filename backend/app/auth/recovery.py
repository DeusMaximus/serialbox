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
return is refused, nothing written (#120). A file saved on Windows works as it is.

Every command prints what it did and appends an audit event, except
`list-principals`, which only reads.
`rebind-oidc` (upstream #191) clears one principal's `(issuer, subject)`, revokes its
sessions and purges every MCP OAuth grant (upstream #214) — the provider's refresh
tokens behind them are asked to be revoked at the provider, best effort, after
the commit; the instance then prints a setup token at its next start, and the
next provider login that presents it is bound to that administrator — the
operator never types a subject. It is how a lost identity-provider account, or a
change of provider, is recovered from.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import sys
import uuid
from datetime import UTC, datetime, timedelta

from app.config import get_settings
from app.db import get_sessionmaker
from app.exceptions import InvalidInputError
from app.services import audit as audit_service
from app.services import auth as auth_service
from app.services import oidc as oidc_service


async def _rebind_oidc(principal_id: uuid.UUID | None) -> tuple[oidc_service.RebindOutcome, int]:
    settings = get_settings()
    async with get_sessionmaker()() as session:
        outcome = await oidc_service.recovery_rebind_oidc(
            session, settings=settings, principal_id=principal_id
        )
    # After the commit and outside the write gate: the provider is asked, best effort.
    revoked_upstream = await oidc_service.revoke_purged_grants_upstream(settings, outcome.upstream)
    return outcome, revoked_upstream


async def _reset_password(
    password: str,
    login_name: str | None,
    principal_id: uuid.UUID | None,
    reference_currency: str | None = None,
) -> int:
    async with get_sessionmaker()() as session:
        return await auth_service.recovery_reset_password(
            session,
            password=password,
            login_name=login_name,
            principal_id=principal_id,
            reference_currency=reference_currency,
        )


async def _revoke_sessions() -> int:
    async with get_sessionmaker()() as session:
        return await auth_service.recovery_revoke_sessions(session)


async def _list_principals() -> list[dict]:
    async with get_sessionmaker()() as session:
        return await auth_service.recovery_list_principals(session)


async def _prune_audit(older_than_days: int) -> int:
    before = datetime.now(UTC) - timedelta(days=older_than_days)
    async with get_sessionmaker()() as session:
        return await audit_service.prune_events(session, before=before)


#: `--password-stdin`'s refusal of a line that still ends in a carriage return once its
#: one line ending is removed (#120). The server's sentence: it quotes nothing read.
STDIN_PASSWORD_ENDS_IN_CR = (
    "the password read from standard input still ends in a carriage return once its "
    "line ending is removed, which a typed password never does; pipe it as one line "
    "ending in a single LF or CRLF"
)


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
        return _password_from_line(sys.stdin.readline())
    first = getpass.getpass("New password: ")
    second = getpass.getpass("Confirm password: ")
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


def _principal_id(raw: str) -> uuid.UUID:
    """`--principal`'s value as an id. argparse's own refusal of a type quotes the
    value it could not read; this one is the server's sentence and quotes nothing
    (rule 20)."""
    try:
        return uuid.UUID(raw)
    except ValueError:
        raise argparse.ArgumentTypeError(
            "not a principal id (`list-principals` shows them)"
        ) from None


def _principal_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--principal",
        type=_principal_id,
        default=None,
        help="the principal's id, from list-principals",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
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
        type=int,
        default=180,
        help="delete events older than this many days (default: 180)",
    )
    rebind = sub.add_parser(
        "rebind-oidc",
        help="OIDC mode: clear a principal's bound identity and revoke its sessions; the "
        "next start prints a setup token and the next provider login binds",
    )
    _principal_argument(rebind)

    args = parser.parse_args(argv)

    if args.command == "list-principals":
        rows = asyncio.run(_list_principals())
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
        try:
            revoked = asyncio.run(
                _reset_password(password, args.login_name, args.principal, args.reference_currency)
            )
        except auth_service.RecoveryError as exc:
            raise SystemExit(str(exc)) from exc
        except InvalidInputError as exc:
            raise SystemExit(_with_its_flag(exc)) from exc
        print(f"Password reset. {revoked} session(s) revoked. Sign in with the new password.")
        return 0

    if args.command == "revoke-sessions":
        revoked = asyncio.run(_revoke_sessions())
        print(f"{revoked} session(s) revoked. Every browser must sign in again.")
        return 0

    if args.command == "rebind-oidc":
        try:
            outcome, revoked_upstream = asyncio.run(_rebind_oidc(args.principal))
        except auth_service.RecoveryError as exc:
            raise SystemExit(str(exc)) from exc
        print(
            f"OIDC binding cleared. {outcome.sessions_revoked} session(s) revoked. "
            f"{outcome.grants_purged} MCP grant(s) and {outcome.codes_purged} pending code(s) "
            f"purged, {revoked_upstream} revoked at the provider. Restart the API to get a "
            "setup token, then sign in at the identity provider with it — that identity "
            "is bound to the administrator left unbound."
        )
        return 0

    if args.older_than_days < 1:
        parser.error("--older-than-days must be at least 1")
    deleted = asyncio.run(_prune_audit(args.older_than_days))
    print(f"Deleted {deleted} audit event(s) older than {args.older_than_days} days.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
