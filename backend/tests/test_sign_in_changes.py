"""What changing `OIDC_ISSUER` or `AUTH_MODE` does to the bound administrator (#60).

Both env templates state what an operator's change costs: the administrator's next
sign-in, the setup token, the browser sessions, the personal access tokens and the MCP
grants, and the way back. #57's worker read the issuer half from the code; #60 measured
both halves, and each test here holds what one or more of the templates' sentences say
(`tests/test_release_artifacts.py` holds that the sentences are there).

An operator's change is a new process with new settings: a new app, its lifespan entered,
on the same database. A change of issuer is a second fake provider (`tests/oidc_fake.py`)
at another issuer, answering the same subject, which is the case that could be confused
for the administrator. The state each test starts from is reached through the product's
own flows: the setup screen's claim, the provider sign-in, the MCP OAuth link and a
minted personal access token.

Two results are held here as they are today and proposed by #60 as issues for the owner:
a new issuer ends no session or grant the old one opened, and an MCP grant from before a
switch to local mode works again after the switch back. The tests for them say so; a
change to either changes the templates' sentence and the test together.

The setup token's banner (#103) is held here too, since these are the states it is
printed in: it says which setup the token is for, no administrator yet or an
administrator waiting to be bound, and the setup screen's `first_claim` says the same.

So is `recovery reset-password` on the administrator a switch to local mode leaves with
no sign-in name (#102): it refuses rather than set a password that cannot be signed in
with, unless `--login-name` gives the principal a name beside `--principal`. Its matrix
drives the principal's name (none, its own, another principal's), one administrator and
two, each combination of the two flags, and the instance in each mode.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import sys
import uuid
from contextlib import asynccontextmanager

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app import error_codes
from app.auth import credentials, recovery
from app.auth.sessions import PLAIN_COOKIE_NAME
from app.auth.setup_token import setup_token_state
from app.config import Settings
from app.db import get_sessionmaker
from app.main import create_app
from app.models import AuditLog, Credential, PrincipalRecord, Role, SecurityEvent
from app.models import Session as SessionRow
from app.services import auth as auth_service
from app.services import oidc
from app.services.auth import RecoveryError
from app.services.oidc import CallbackError
from tests.conftest import claim_principal
from tests.oidc_fake import BASE, ORIGIN, OWNER_SUB, FakeIdp, oidc_settings
from tests.test_auth_oidc import _auth_error, _sign_in
from tests.test_mcp_oauth import INITIALIZE, MCP_HEADERS, _bearer, link, oauth_app

pytestmark = pytest.mark.anyio

ISSUER_B = "https://idp-b.test"
PASSWORD = "correct-horse-battery-staple"


# --- the harness ---------------------------------------------------------------------


def _provider(issuer: str | None = None) -> FakeIdp:
    fake = FakeIdp()
    if issuer is not None:
        fake.issuer = issuer
    return fake


@asynccontextmanager
async def _oidc_start(fake: FakeIdp):
    """The API started in oidc mode with `OIDC_ISSUER` naming `fake`'s issuer."""
    async with oauth_app(fake, issuer=fake.issuer) as (live, client):
        yield live, client


@asynccontextmanager
async def _local_start():
    """The API started in local mode, lifespan entered."""
    live = create_app(Settings(auth_mode="local"), authorization=True)
    async with live.router.lifespan_context(live):
        async with _browser(live) as client:
            yield live, client


def _browser(live) -> AsyncClient:
    return AsyncClient(
        transport=ASGITransport(app=live, client=("127.0.0.1", 12345), raise_app_exceptions=False),
        base_url=BASE,
    )


def _printed_a_setup_token(live) -> bool:
    """Whether the start announced a setup token: the lifespan issues one only when it
    prints the banner (`setup_token.announce`)."""
    return setup_token_state(live).digest is not None


async def _provider_sign_in(fake: FakeIdp, live, *, setup_token: str | None = None):
    """A fresh browser's sign-in at the provider as the administrator's subject: the
    callback's `auth_error` (None on success) and the browser's cookie, or the start's
    refusal code when the start itself is refused."""
    async with _browser(live) as browser:
        body = {"setup_token": setup_token, "reference_currency": "AUD"} if setup_token else {}
        started = await browser.post("/auth/oidc/start", json=body, headers=ORIGIN)
        if started.status_code != 200:
            return ("start", started.status_code, started.json()["code"]), None
        response = await _sign_in(fake, browser, sub=OWNER_SUB, setup_token=setup_token)
        return _auth_error(response), browser.cookies.get(PLAIN_COOKIE_NAME)


async def _session_state(live, cookie: str) -> tuple[str, int]:
    async with _browser(live) as browser:
        browser.cookies.set(PLAIN_COOKIE_NAME, cookie)
        state = (await browser.get("/auth/session")).json()["state"]
        return state, (await browser.get("/meta")).status_code


async def _bearer_reaches(client, token: str) -> tuple[int, int]:
    """(REST, MCP) status for a bearer: `/meta` and an MCP initialize."""
    rest = (await client.get("/meta", headers=_bearer(token))).status_code
    mcp = await client.post("/mcp/", json=INITIALIZE, headers={**MCP_HEADERS, **_bearer(token)})
    return rest, mcp.status_code


async def _mcp_reaches(client, access_token: str) -> int:
    response = await client.post(
        "/mcp/", json=INITIALIZE, headers={**MCP_HEADERS, **_bearer(access_token)}
    )
    return response.status_code


async def _administrator() -> PrincipalRecord:
    async with get_sessionmaker()() as session:
        (row,) = (await session.execute(select(PrincipalRecord))).scalars().all()
        return row


async def _sessions() -> list[tuple[str, bool]]:
    """Every session row: the mode that minted it, and whether it is revoked."""
    async with get_sessionmaker()() as session:
        rows = await session.execute(select(SessionRow).order_by(SessionRow.created_at))
        return [(row.auth_mode, row.revoked_at is not None) for row in rows.scalars()]


async def _mint_pat() -> str:
    from app.auth import administrator
    from app.auth.principal import Scope
    from app.services import tenancy
    from tests.conftest import mint_bearer

    async with get_sessionmaker()() as session:
        (admin,) = await tenancy.administrators(session)
        caller = await tenancy.caller_for(session, admin.id)
    raw, _ = await mint_bearer(
        {Scope.WRITE},
        name="before the change",
        principal=administrator(principal_id=admin.id, tenant_id=caller.tenant_id),
    )
    return raw


@pytest.fixture
async def claimed_through_the_provider():
    """An instance claimed in oidc mode at provider A, as an operator leaves it: the
    administrator bound to (A, subject), one browser signed in, one MCP client linked
    and one personal access token. Returns the provider and the three credentials."""
    fake = _provider()
    async with _oidc_start(fake) as (live, client):
        assert _printed_a_setup_token(live)
        token = setup_token_state(live).issue()
        error, cookie = await _provider_sign_in(fake, live, setup_token=token)
        assert error is None and cookie
        linked = await link(client, fake)
        assert linked["status"] == 200, linked["body"]
    pat = await _mint_pat()
    admin = await _administrator()
    assert (admin.oidc_issuer, admin.oidc_subject) == (fake.issuer, OWNER_SUB)
    return fake, cookie, pat, linked


@pytest.fixture
async def claimed_with_a_password():
    """An instance claimed in local mode through the setup screen: one browser signed
    in and one personal access token."""
    async with _local_start() as (live, client):
        assert _printed_a_setup_token(live)
        claimed = await client.post(
            "/auth/setup",
            json={
                "login_name": "admin",
                "token": setup_token_state(live).issue(),
                "password": PASSWORD,
                "reference_currency": "AUD",
            },
            headers=ORIGIN,
        )
        assert claimed.status_code == 200, claimed.text
        cookie = client.cookies[PLAIN_COOKIE_NAME]
    return cookie, await _mint_pat()


async def _password_sign_in(client, login_name: str = "admin") -> int:
    response = await client.post(
        "/auth/login", json={"login_name": login_name, "password": PASSWORD}, headers=ORIGIN
    )
    return response.status_code


# --- OIDC_ISSUER ---------------------------------------------------------------------


async def test_a_new_issuer_refuses_the_administrators_next_sign_in_and_prints_no_token(
    claimed_through_the_provider,
):
    """Templates: a new OIDC_ISSUER refuses the administrator's next sign-in, and no
    setup token is printed. The subject is the same at the new issuer: the binding is the
    pair, so the same subject elsewhere is a stranger."""
    other = _provider(ISSUER_B)
    async with _oidc_start(other) as (live, _):
        assert not _printed_a_setup_token(live)
        error, cookie = await _provider_sign_in(other, live)
        assert error == CallbackError.IDENTITY_REFUSED
        assert cookie is None
    admin = await _administrator()
    assert (admin.oidc_issuer, admin.oidc_subject) != (ISSUER_B, OWNER_SUB)


async def test_a_new_issuer_ends_no_browser_session_or_linked_mcp_client(
    claimed_through_the_provider,
):
    """Templates: the change of issuer ends no browser session or linked MCP client. A
    session is stamped with the mode that minted it, not the issuer, and an MCP grant is
    checked against the principal's row, which still holds the old pair. Held as it is
    today: #60 proposes to the owner that a start at another issuer end them, as a start
    in another mode ends the sessions. Personal access tokens are the principal's own,
    in every configuration."""
    _, cookie, pat, linked = claimed_through_the_provider
    async with _oidc_start(_provider(ISSUER_B)) as (live, client):
        assert await _session_state(live, cookie) == ("signed_in", 200)
        assert await _mcp_reaches(client, linked["body"]["access_token"]) == 200
        assert await _bearer_reaches(client, pat) == (200, 200)
    assert await _sessions() == [("oidc", False)]


async def test_rebind_first_then_the_new_issuer_binds_with_the_setup_token_it_prints(
    claimed_through_the_provider,
):
    """Templates: run `rebind-oidc` first (it signs the administrator out everywhere and
    unlinks every MCP client), then change the line and sign in at the new provider with
    the setup token the API prints. Run while the settings still name the old provider,
    the rebind asks that provider to revoke what the MCP client held, as the recovery
    command does after its commit. The administrator stays the same principal, and its
    personal access tokens keep working."""
    old, cookie, pat, linked = claimed_through_the_provider
    before = await _administrator()
    old_settings = oidc_settings(issuer=old.issuer)
    async with get_sessionmaker()() as session:
        outcome = await oidc.recovery_rebind_oidc(session, settings=old_settings)
    asked = await oidc.revoke_purged_grants_upstream(
        old_settings,
        outcome.upstream,
        http_client=AsyncClient(transport=httpx.MockTransport(old.handler)),
    )
    assert (outcome.sessions_revoked, outcome.grants_purged, asked) == (1, 1, 1)
    # The provider's refresh token behind the grant: the one it handed out at the link.
    assert [form["token"] for form in old.revoked] == sorted(old.refresh_tokens)

    new = _provider(ISSUER_B)
    async with _oidc_start(new) as (live, client):
        assert _printed_a_setup_token(live)
        assert await _session_state(live, cookie) == ("unclaimed", 401)
        assert await _mcp_reaches(client, linked["body"]["access_token"]) == 401
        assert await _bearer_reaches(client, pat) == (200, 200)
        refused, _ = await _provider_sign_in(new, live)
        assert refused == ("start", 403, error_codes.AUTH_SETUP_TOKEN_INVALID)
        from app.auth.budget import FailureBudgets
        from app.routers.auth import BUDGET_ATTR

        setattr(live.state, BUDGET_ATTR, FailureBudgets())  # past the refusal just made
        error, signed_in = await _provider_sign_in(
            new, live, setup_token=setup_token_state(live).issue()
        )
        assert error is None and signed_in
    after = await _administrator()
    assert after.id == before.id
    assert (after.oidc_issuer, after.oidc_subject) == (ISSUER_B, OWNER_SUB)


# --- AUTH_MODE: oidc to local ------------------------------------------------------------


async def test_to_local_the_provider_bound_administrator_has_no_password_and_no_token(
    claimed_through_the_provider,
):
    """Templates: to local, the administrator has no password and no setup token is
    printed; the start signs out every browser session the other mode opened; personal
    access tokens keep working; MCP clients are refused in local mode."""
    _, cookie, pat, linked = claimed_through_the_provider
    async with _local_start() as (live, client):
        assert not _printed_a_setup_token(live)
        assert await _session_state(live, cookie) == ("anonymous", 401)
        assert await _bearer_reaches(client, pat) == (200, 200)
        assert await _mcp_reaches(client, linked["body"]["access_token"]) == 401
        assert await _password_sign_in(client) == 403
    assert await _sessions() == [("oidc", True)]
    assert (await _administrator()).login_name is None


@pytest.mark.parametrize("mode", ["local", "oidc"])
async def test_to_local_reset_password_with_the_principal_and_a_name_lets_it_sign_in(
    claimed_through_the_provider, mode
):
    """Templates: `list-principals` shows its id, then `reset-password --principal <id>
    --login-name <name>`. The command, as the operator runs it, on the host. Started in
    local mode the administrator signs in with the password; started in oidc mode it is
    still bound, and the password route does not exist (#102)."""
    fake, cookie, *_ = claimed_through_the_provider
    admin = await _administrator()
    code, listed, _ = await asyncio.to_thread(_command, ["list-principals"])
    assert code == 0
    assert f"{admin.id}  role=administrator  login_name=-  oidc_bound=yes" in listed
    argv = ["reset-password", "--principal", str(admin.id), "--login-name", "admin"]
    code, out, err = await asyncio.to_thread(_command, [*argv, "--password-stdin"])
    assert (code, out, err) == (0, RESET_DONE.format(revoked=1), "")
    after = await _administrator()
    assert (after.login_name, after.oidc_subject) == ("admin", OWNER_SUB)
    if mode == "local":
        async with _local_start() as (_, client):
            assert await _password_sign_in(client) == 200
    else:
        async with _oidc_start(fake) as (live, client):
            assert await _password_sign_in(client) == 404
            error, signed_in = await _provider_sign_in(fake, live)
            assert error is None and signed_in
            # The reset signed out the session the provider sign-in opened before it.
            assert await _session_state(live, cookie) == ("anonymous", 401)


# --- reset-password and a principal with no sign-in name (#102) -----------------------

#: The command's refusals and its report, written out: the sentences it prints.
NO_SIGN_IN_NAME = (
    "this principal has no sign-in name, so a password would not let it sign in; "
    "give it one with --login-name, naming the principal with --principal "
    "(`list-principals` shows its id)"
)
NO_SUCH_LOGIN_NAME = (
    "no principal signs in with the name --login-name gives; to give a principal "
    "with no sign-in name one, name it with --principal as well (`list-principals` "
    "shows them)"
)
LOGIN_NAME_HELD = (
    "another principal already signs in with the name --login-name gives; choose "
    "another (`list-principals` shows the names in use)"
)
LOGIN_NAME_DIFFERS = (
    "this principal already signs in with a name other than the one --login-name "
    "gives, and this command does not rename a principal (`list-principals` shows "
    "its name)"
)
SEVERAL_ADMINISTRATORS = (
    "this instance has more than one administrator; name the one to act on with "
    "--login-name or --principal (`list-principals` shows them)"
)
NO_SUCH_PRINCIPAL = "no principal has the id --principal gives (`list-principals` shows them)"
RESET_DONE = "Password reset. {revoked} session(s) revoked. Sign in with the new password.\n"


def _command(argv: list[str], password: str = PASSWORD) -> tuple[int, str, str]:
    """`python -m app.auth.recovery <argv>` as the operator runs it, the password on
    standard input: its exit status, what it printed and what it wrote to standard error.
    A `SystemExit` carrying text is what the interpreter writes to standard error, with
    status 1."""
    stdin = sys.stdin
    sys.stdin = io.StringIO(password + "\n")
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = recovery.main(argv)
            except SystemExit as stopped:
                if isinstance(stopped.code, str):
                    print(stopped.code, file=sys.stderr)
                    code = 1
                else:
                    code = stopped.code or 0
    finally:
        sys.stdin = stdin
    return code, out.getvalue(), err.getvalue()


async def _what_recovery_writes() -> dict:
    """Everything `reset-password` writes, as it stands: every principal's name and
    binding, every password hash, every session and whether it is revoked, and every
    security event and audit-log row."""
    async with get_sessionmaker()() as session:

        async def rows(model):
            return list((await session.execute(select(model))).scalars())

        return {
            "principals": sorted(
                (str(p.id), p.login_name, p.oidc_subject) for p in await rows(PrincipalRecord)
            ),
            "credentials": sorted(
                (str(c.principal_id), c.secret_hash) for c in await rows(Credential)
            ),
            "sessions": sorted((str(r.id), r.revoked_at) for r in await rows(SessionRow)),
            "security_events": sorted(str(e.id) for e in await rows(SecurityEvent)),
            "audit_log": sorted(str(a.id) for a in await rows(AuditLog)),
        }


@pytest.mark.parametrize("mode", ["local", "oidc"])
@pytest.mark.parametrize("named", ["neither", "principal"])
async def test_to_local_reset_password_without_a_name_refuses_and_writes_nothing(
    claimed_through_the_provider, mode, named
):
    """The issue's middle row: the administrator a switch to local mode leaves with no
    sign-in name, reset with neither flag or with `--principal` alone. On `main` the
    command reported success and the sign-in was then 403. It refuses, says which flag
    gives the name, exits non-zero, and writes nothing: no password, no session revoked,
    no security event or audit row. Then started in either mode, the instance is as the
    switch left it."""
    fake, cookie, *_ = claimed_through_the_provider
    admin = await _administrator()
    before = await _what_recovery_writes()
    argv = ["reset-password", "--password-stdin"]
    if named == "principal":
        argv += ["--principal", str(admin.id)]
    code, out, err = await asyncio.to_thread(_command, argv)
    assert (code, out, err) == (1, "", NO_SIGN_IN_NAME + "\n")
    assert PASSWORD not in err
    assert await _what_recovery_writes() == before
    if mode == "local":
        async with _local_start() as (_, client):
            assert await _password_sign_in(client) == 403
    else:
        async with _oidc_start(fake) as (live, _):
            assert await _session_state(live, cookie) == ("signed_in", 200)


#: The principals each row starts from: the first administrator (named `warden`, or
#: bound at a provider with no sign-in name), a second administrator `deputy` when there
#: are two, and always a user `lodger`, whose name is the one "another principal holds".
FIRST, SECOND, MEMBER, NEW = "warden", "deputy", "lodger", "steward"

#: (first administrator's name, administrators, the flags, what the command does): a
#: name is the principal that ends with a password and that name; a sentence a refusal.
#: `--principal` names the first administrator.
RESET_ROWS = [
    # Neither flag: the only administrator, or a refusal to guess.
    (FIRST, 1, (False, None), FIRST),
    (None, 1, (False, None), NO_SIGN_IN_NAME),
    (FIRST, 2, (False, None), SEVERAL_ADMINISTRATORS),
    (None, 2, (False, None), SEVERAL_ADMINISTRATORS),
    # --principal alone.
    (FIRST, 1, (True, None), FIRST),
    (None, 1, (True, None), NO_SIGN_IN_NAME),
    (FIRST, 2, (True, None), FIRST),
    (None, 2, (True, None), NO_SIGN_IN_NAME),
    # --login-name alone picks the principal that signs in with it, and never names one.
    (FIRST, 1, (False, FIRST), FIRST),
    (None, 1, (False, FIRST), NO_SUCH_LOGIN_NAME),
    (FIRST, 2, (False, FIRST), FIRST),
    (None, 2, (False, FIRST), NO_SUCH_LOGIN_NAME),
    (FIRST, 1, (False, MEMBER), MEMBER),
    (None, 1, (False, MEMBER), MEMBER),
    (FIRST, 2, (False, MEMBER), MEMBER),
    (None, 2, (False, MEMBER), MEMBER),
    # Both flags: a name given to a principal with none, its own name kept, any other
    # refused.
    (FIRST, 1, (True, FIRST), FIRST),
    (None, 1, (True, FIRST), FIRST),
    (FIRST, 2, (True, FIRST), FIRST),
    (None, 2, (True, FIRST), FIRST),
    (FIRST, 1, (True, NEW), LOGIN_NAME_DIFFERS),
    (None, 1, (True, NEW), NEW),
    (FIRST, 2, (True, NEW), LOGIN_NAME_DIFFERS),
    (None, 2, (True, NEW), NEW),
    (FIRST, 1, (True, MEMBER), LOGIN_NAME_DIFFERS),
    (None, 1, (True, MEMBER), LOGIN_NAME_HELD),
    (FIRST, 2, (True, MEMBER), LOGIN_NAME_DIFFERS),
    (None, 2, (True, MEMBER), LOGIN_NAME_HELD),
    (None, 2, (True, SECOND), LOGIN_NAME_HELD),
]


def _row_id(row) -> str:
    first, admins, (principal, login_name), _ = row
    flags = "+".join(
        [*(["principal"] if principal else []), *([f"login={login_name}"] if login_name else [])]
    )
    return f"{first or 'nameless'}-{admins}admin-{flags or 'neither'}"


@pytest.mark.parametrize(
    ("first", "admins", "flags", "expected"),
    [pytest.param(*row, id=_row_id(row)) for row in RESET_ROWS],
)
async def test_reset_password_acts_only_where_the_password_can_be_signed_in_with(
    first, admins, flags, expected
):
    """Each combination of the two flags, over a first administrator with a name and
    with none, one administrator and two, and a name another principal holds. A refusal
    is the service's `RecoveryError` in the server's sentence, never the database's
    unique-key error, quoting nothing typed (rule 20), and it writes nothing. A reset
    leaves the principal it acted on with that name and the password, which signs in."""
    first_id, _ = await claim_principal(
        login_name=first, oidc=None if first else ("https://idp.test", "subject-1")
    )
    if admins == 2:
        await claim_principal(login_name=SECOND)
    await claim_principal(login_name=MEMBER, role=Role.USER)
    principal, login_name = flags
    before = await _what_recovery_writes()
    async with get_sessionmaker()() as session:
        call = auth_service.recovery_reset_password(
            session,
            password=PASSWORD,
            login_name=login_name,
            principal_id=first_id if principal else None,
        )
        if expected not in (FIRST, MEMBER, NEW):
            with pytest.raises(RecoveryError) as refused:
                await call
            said = str(refused.value)
            assert said == expected
            assert PASSWORD not in said and (login_name is None or login_name not in said)
            assert await _what_recovery_writes() == before
            return
        await call
    async with get_sessionmaker()() as session:
        named = select(PrincipalRecord).where(PrincipalRecord.login_name == expected)
        acted_on = (await session.execute(named)).scalar_one()
        credential = (
            await session.execute(select(Credential).where(Credential.principal_id == acted_on.id))
        ).scalar_one()
    assert credentials.verify_password(credential.secret_hash, PASSWORD)
    after = await _what_recovery_writes()
    assert [c for c in after["credentials"] if c[0] != str(acted_on.id)] == before["credentials"]
    if expected != MEMBER:
        assert acted_on.id == first_id
        async with _local_start() as (_, client):
            assert await _password_sign_in(client, expected) == 200


async def test_reset_password_names_no_principal_id_it_was_given():
    """`--principal` with an id no principal has: the server's sentence, which quotes
    neither the id nor anything else typed (rule 20). `rebind-oidc` says the same."""
    await claim_principal(login_name=FIRST)
    unknown = uuid.uuid4()
    before = await _what_recovery_writes()
    async with get_sessionmaker()() as session:
        with pytest.raises(RecoveryError) as refused:
            await auth_service.recovery_reset_password(
                session, password=PASSWORD, principal_id=unknown, login_name=NEW
            )
    async with get_sessionmaker()() as session:
        with pytest.raises(RecoveryError) as rebind:
            await oidc.recovery_rebind_oidc(session, principal_id=unknown)
    for said in (str(refused.value), str(rebind.value)):
        assert said == NO_SUCH_PRINCIPAL
        assert str(unknown) not in said and NEW not in said and PASSWORD not in said
    assert await _what_recovery_writes() == before


async def test_the_command_quotes_nothing_typed_into_a_flag():
    """Typed as the operator would mistype it: the password pasted into `--principal`,
    and a name another principal holds given to a principal with none. argparse's own
    refusal of a type quotes the value; the command's is the server's sentence."""
    admin_id, _ = await claim_principal(login_name=None, oidc=("https://idp.test", "subject-1"))
    await claim_principal(login_name=MEMBER, role=Role.USER)
    before = await _what_recovery_writes()
    code, out, err = await asyncio.to_thread(
        _command, ["reset-password", "--principal", PASSWORD, "--password-stdin"]
    )
    assert (code, out) == (2, "")
    assert err.endswith(
        "error: argument --principal: not a principal id (`list-principals` shows them)\n"
    ), err
    assert PASSWORD not in err
    argv = ["reset-password", "--principal", str(admin_id), "--login-name", MEMBER]
    code, out, err = await asyncio.to_thread(_command, [*argv, "--password-stdin"])
    assert (code, out, err) == (1, "", LOGIN_NAME_HELD + "\n")
    assert await _what_recovery_writes() == before


async def test_back_to_oidc_the_administrator_is_still_bound_and_mcp_clients_work_again(
    claimed_through_the_provider,
):
    """Templates (`.env.example`): switched back to oidc, the administrator is still
    bound and those clients work again. The browser session the switch to local signed
    out stays signed out. Held as it is today: #60 proposes to the owner that a start in
    local mode end the grants as it ends the sessions."""
    fake, cookie, _, linked = claimed_through_the_provider
    async with _local_start():
        pass
    async with _oidc_start(fake) as (live, client):
        assert not _printed_a_setup_token(live)
        assert await _mcp_reaches(client, linked["body"]["access_token"]) == 200
        assert await _session_state(live, cookie) == ("anonymous", 401)
        error, signed_in = await _provider_sign_in(fake, live)
        assert error is None and signed_in


# --- AUTH_MODE: local to oidc ------------------------------------------------------------


async def test_to_oidc_the_administrator_binds_with_the_setup_token_the_api_prints(
    claimed_with_a_password,
):
    """Templates: to oidc, the administrator is not bound yet, so the API prints a setup
    token at start, and the first provider sign-in with it is bound to that
    administrator; the start signs out every browser session the other mode opened;
    personal access tokens keep working."""
    cookie, pat = claimed_with_a_password
    before = await _administrator()
    fake = _provider()
    async with _oidc_start(fake) as (live, client):
        assert _printed_a_setup_token(live)
        assert await _session_state(live, cookie) == ("unclaimed", 401)
        assert await _bearer_reaches(client, pat) == (200, 200)
        refused, _ = await _provider_sign_in(fake, live)
        assert refused == ("start", 403, error_codes.AUTH_SETUP_TOKEN_INVALID)
        from app.auth.budget import FailureBudgets
        from app.routers.auth import BUDGET_ATTR

        setattr(live.state, BUDGET_ATTR, FailureBudgets())
        error, signed_in = await _provider_sign_in(
            fake, live, setup_token=setup_token_state(live).issue()
        )
        assert error is None and signed_in
    after = await _administrator()
    assert after.id == before.id and after.login_name == "admin"
    assert (after.oidc_issuer, after.oidc_subject) == (fake.issuer, OWNER_SUB)
    assert await _sessions() == [("local", True), ("oidc", False)]


async def test_back_to_local_the_kept_password_works_again(claimed_with_a_password):
    """`.env.example`: its password is kept, unused, and works again if you switch
    back. In oidc mode the password route does not exist."""
    fake = _provider()
    async with _oidc_start(fake) as (live, client):
        error, _ = await _provider_sign_in(fake, live, setup_token=setup_token_state(live).issue())
        assert error is None
        assert await _password_sign_in(client) == 404
    async with _local_start() as (_, client):
        assert await _password_sign_in(client) == 200


# --- the banner says which setup the token is for (#103) ---------------------------------

#: The banner's sentences, written out: the line `announce` prints for each case.
NO_ADMINISTRATOR = "  This Serialbox instance has no administrator yet.\n"
WAITING = (
    "  This Serialbox instance has an administrator waiting to be\n"
    "  bound to an account at its identity provider.\n"
)
BECOMES_FIRST = "  — that account becomes the first administrator:"
BOUND_TO_EXISTING = "  — that account is bound to the administrator that exists:"


async def _oidc_banner(monkeypatch, fake: FakeIdp) -> tuple[str, bool]:
    """Start the API in oidc mode at `fake`'s issuer: the one banner it printed, and
    what the session read tells the setup screen (`first_claim`)."""
    from app.auth import setup_token
    from tests.test_auth_local import _LogRecorder

    recorder = _LogRecorder()
    monkeypatch.setattr(setup_token, "log", recorder)
    async with _oidc_start(fake) as (live, _):
        async with _browser(live) as browser:
            read = (await browser.get("/auth/session")).json()
    [banner] = [m for m in recorder.warnings if "setup token" in m]
    assert read["state"] == "unclaimed", read
    return banner, read["first_claim"]


async def test_the_banner_of_an_instance_nobody_has_claimed_says_it_has_no_administrator(
    monkeypatch,
):
    fake = _provider()
    banner, first_claim = await _oidc_banner(monkeypatch, fake)
    assert NO_ADMINISTRATOR in banner and BECOMES_FIRST in banner, banner
    assert WAITING not in banner and BOUND_TO_EXISTING not in banner, banner
    assert f"then sign in at {fake.issuer}\n" in banner, banner
    assert first_claim is True


async def test_after_rebind_oidc_the_banner_says_the_administrator_is_waiting_to_be_bound(
    monkeypatch, claimed_through_the_provider
):
    old, *_ = claimed_through_the_provider
    async with get_sessionmaker()() as session:
        await oidc.recovery_rebind_oidc(session, settings=oidc_settings(issuer=old.issuer))
    new = _provider(ISSUER_B)
    banner, first_claim = await _oidc_banner(monkeypatch, new)
    assert WAITING in banner and BOUND_TO_EXISTING in banner, banner
    assert NO_ADMINISTRATOR not in banner and BECOMES_FIRST not in banner, banner
    assert f"then sign in at {ISSUER_B}\n" in banner, banner
    assert first_claim is False


async def test_to_oidc_after_a_local_claim_the_banner_says_the_administrator_is_waiting(
    monkeypatch, claimed_with_a_password
):
    banner, first_claim = await _oidc_banner(monkeypatch, _provider())
    assert WAITING in banner and BOUND_TO_EXISTING in banner, banner
    assert NO_ADMINISTRATOR not in banner and BECOMES_FIRST not in banner, banner
    assert first_claim is False


async def test_in_local_mode_the_banner_of_an_unclaimed_instance_is_unchanged(monkeypatch):
    """Local mode has one setup: an unclaimed instance has no administrator."""
    from app.auth import setup_token
    from tests.test_auth_local import _LogRecorder

    recorder = _LogRecorder()
    monkeypatch.setattr(setup_token, "log", recorder)
    async with _local_start():
        pass
    [banner] = [m for m in recorder.warnings if "setup token" in m]
    assert NO_ADMINISTRATOR in banner and WAITING not in banner, banner


def test_the_banner_refuses_to_print_a_binding_in_local_mode():
    """Binding is an OIDC-mode setup: a caller that names it with no issuer is a
    programming error, refused before a token is issued."""
    from app.auth import setup_token

    live = create_app(Settings(auth_mode="local"), authorization=True)
    with pytest.raises(ValueError, match="OIDC-mode"):
        setup_token.announce(
            live, case=setup_token.SetupCase.BINDING, setup_url="http://localhost:8080/setup"
        )
    assert not _printed_a_setup_token(live)
