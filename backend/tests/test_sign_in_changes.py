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

What a change ends (#101): the start that sees a new issuer signs out every browser
session and purges every MCP grant, authorization code and consent transaction the old
issuer opened, and a start in local mode purges every grant, code and transaction, so a
grant from before a round trip through local mode does not come back. Nothing is revoked
at the old provider. Each credential is refused on its own on every use too, so the
tests drive the sweep left out as well as run; the sweep is read from what is stored, so
a start with nothing changed, and a second start after a change, end nothing.

The setup token's banner (#103) is held here too, since these are the states it is
printed in: it says which setup the token is for, no administrator yet or an
administrator waiting to be bound, and the setup screen's `first_claim` says the same.

So is `recovery reset-password` on the administrator a switch to local mode leaves with
no sign-in name (#102): it refuses rather than set a password that cannot be signed in
with, unless `--login-name` gives the principal a name beside `--principal`. Its matrix
drives the principal's name (none, its own, another principal's), one administrator and
two, each combination of the two flags, and the instance in each mode.

And the command's parser (#119): every refusal it makes is the server's sentence and
quotes nothing typed, through a real process, each byte of what it writes written out.

And what no command reports success for (#121): `reset-password` on a principal with no
membership, `rebind-oidc` on one that is not an administrator, and, in oidc mode,
`rebind-oidc` while another administrator in any tenant already holds no binding. Each
is refused in both modes and two tenants with no row changed, whole, of the ten tables
in `RECOVERY_TABLES` (#159). A sweep runs both commands against every state a principal
can be in, in both modes, and does what each reported success says: the principal signs
in in the mode the instance is in, or the report names the step that lets it (a switch
to local mode, or a claim).

And `rebind-oidc` naming no principal where nobody is bound (#160): there is no binding
to clear, so it refuses in the server's sentence under the write gate and changes no row
of `RECOVERY_TABLES`, in both modes and every state an instance with nobody bound can be
in; with one principal bound it rebinds that one, as it always has.

And `rebind-oidc --principal` naming a principal that holds no binding (#187): there is
none to clear either, so it refuses the same way, after #121's two refusals, which speak
first, in both modes, as its own process too, and changes no row of any table; named,
the bound administrator is rebound as it always has been.
"""

from __future__ import annotations

import argparse
import ast
import asyncio
import base64
import contextlib
import inspect
import io
import json
import os
import re
import socket
import subprocess
import sys
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import asyncpg
import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from key_value.aio._utils import managed_entry as kv_managed_entry
from key_value.aio._utils import time_to_live as kv_time_to_live
from sqlalchemy import select
from sqlalchemy import text as sa_text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DataError, DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app import config, error_codes
from app.auth import administrator, credentials, recovery
from app.auth.mcp_oauth_state import (
    CODE_COLLECTION,
    GRANT_COLLECTION,
    GRANT_COLLECTIONS,
    JTI_COLLECTION,
    MCP_OAUTH_STATE_TABLE,
    REFRESH_COLLECTION,
    TRANSACTION_COLLECTION,
    build_state_store,
)
from app.auth.sessions import PLAIN_COOKIE_NAME
from app.auth.setup_token import setup_token_state
from app.config import Settings
from app.db import get_engine, get_sessionmaker, session_scope
from app.main import create_app
from app.models import (
    AuditLog,
    Credential,
    PrincipalRecord,
    Role,
    SecurityEvent,
    TenantSettings,
)
from app.models import Session as SessionRow
from app.models.enums import AuthMode
from app.services import audit, audit_log, oidc, tenancy, tenant_settings
from app.services import auth as auth_service
from app.services.auth import RecoveryError
from app.services.oidc import CallbackError
from app.services.write_gate import acquire_write_gate
from tests.child_database import CHOSEN, reaches_the_configured
from tests.conftest import claim_principal, mint_bearer, second_tenant
from tests.oidc_fake import (
    BASE,
    CLIENT_ID,
    CLIENT_SECRET,
    ORIGIN,
    OTHER_SIGNING_KEY_HEX,
    OWNER_SUB,
    SIGNING_KEY_HEX,
    FakeIdp,
    oidc_settings,
)
from tests.test_auth_oidc import _auth_error, _sign_in
from tests.test_mcp_oauth import (
    INITIALIZE,
    MCP_HEADERS,
    _audit_reference,
    _bearer,
    _pkce,
    _provider_refresh,
    authorize,
    consent,
    exchange,
    idp_return,
    link,
    oauth_app,
    refresh,
    register,
)
from tests.test_settings_errors import _local_date_clocks, _pin_a_local_date
from tests.test_write_gate import _backend_pid, _parked_behind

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
async def _oidc_start(fake: FakeIdp, **overrides):
    """The API started in oidc mode with `OIDC_ISSUER` naming `fake`'s issuer."""
    async with oauth_app(fake, issuer=fake.issuer, **overrides) as (live, client):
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


async def _claimed_at(fake: FakeIdp, *, expires_in: int = 300):
    """Claim the instance in oidc mode at `fake`, sign one browser in, link one MCP
    client whose provider access token lasts `expires_in` seconds, and mint one personal
    access token: the cookie, the token and the link."""
    async with _oidc_start(fake) as (live, client):
        assert _printed_a_setup_token(live)
        token = setup_token_state(live).issue()
        error, cookie = await _provider_sign_in(fake, live, setup_token=token)
        assert error is None and cookie
        linked = await link(client, fake, expires_in=expires_in)
        assert linked["status"] == 200, linked["body"]
    pat = await _mint_pat()
    admin = await _administrator()
    assert (admin.oidc_issuer, admin.oidc_subject) == (fake.issuer, OWNER_SUB)
    return cookie, pat, linked


@pytest.fixture
async def claimed_through_the_provider():
    """An instance claimed in oidc mode at provider A, as an operator leaves it: the
    administrator bound to (A, subject), one browser signed in, one MCP client linked
    and one personal access token. Returns the provider and the three credentials."""
    fake = _provider()
    cookie, pat, linked = await _claimed_at(fake)
    return fake, cookie, pat, linked


async def _events() -> list[SecurityEvent]:
    """Every security event, in the order written."""
    async with get_sessionmaker()() as session:
        rows = await session.execute(select(SecurityEvent).order_by(SecurityEvent.occurred_at))
        return list(rows.scalars())


async def _events_since(seen: list[SecurityEvent]) -> list[tuple[str, str | None, str]]:
    """The security events written since `seen`: (type, target, detail), a transaction
    at a time. `occurred_at` is the transaction's `now()`, so the rows one transaction
    writes tie and come back in no fixed order; within a transaction they are sorted."""
    known = {row.id for row in seen}
    rows = [row for row in await _events() if row.id not in known]
    rows.sort(key=lambda row: (row.occurred_at, row.event_type, row.target or "", row.detail))
    return [(row.event_type, row.target, row.detail) for row in rows]


async def _state_keys() -> set[tuple[str, str]]:
    """Every row of the MCP OAuth state table, by (collection, key)."""
    async with get_sessionmaker()() as session:
        rows = await session.execute(sa_text("SELECT collection, key FROM mcp_oauth_state"))
        return {(row[0], row[1]) for row in rows}


async def _collections() -> set[str]:
    return {collection for collection, _ in await _state_keys()}


async def _no_sweep(*_args, **_kwargs) -> oidc.BindingSweep:
    """The start's sweep left out (#101): what a credential meets on its own use."""
    return oidc.BindingSweep()


async def _exchange_pending(client, pending: dict):
    return await exchange(client, pending["client_id"], pending["code"], pending["verifier"])


async def _pending_code_and_transaction(client, fake: FakeIdp) -> tuple[dict, str]:
    """An authorization code issued and not exchanged, and a consent transaction in
    flight whose browser never came back from the provider: the exchange's arguments,
    and the transaction's id."""
    registered = await register(client)
    client_id = registered.json()["client_id"]
    verifier, challenge = _pkce()
    started = await authorize(client, client_id, challenge=challenge)
    approved = await consent(client, started.headers["location"])
    returned = await idp_return(client, fake, approved.headers["location"])
    assert returned.status_code == 302, returned.text
    code = dict(parse_qsl(urlsplit(returned.headers["location"]).query))["code"]
    _, other_challenge = _pkce()
    waiting = await authorize(client, client_id, challenge=other_challenge)
    in_flight = await consent(client, waiting.headers["location"])
    assert in_flight.status_code == 302, in_flight.text
    txn_id = dict(parse_qsl(urlsplit(waiting.headers["location"]).query))["txn_id"]
    return {"client_id": client_id, "code": code, "verifier": verifier}, txn_id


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


#: The grant collections as a start leaves them once it has ended every grant: a refresh
#: token's own row names no grant, so it waits for its expiry (`oidc._purge_mcp_grants`).
ENDED = {"mcp-upstream-tokens", "mcp-jti-mappings", "mcp-authorization-codes"}


def _binding_changed(mode: str, sessions=0, grants=0, codes=0, transactions=0) -> tuple:
    """The `auth.binding_changed` row a start writes when it ends anything (#101)."""
    return (
        "auth.binding_changed",
        "startup",
        f"auth_mode={mode} sessions_revoked={sessions} grants_purged={grants} "
        f"codes_purged={codes} transactions_purged={transactions} provider_tokens=not_revoked",
    )


def _jti(token: str) -> str:
    """The token id an access or refresh token the proxy issued carries, read unverified:
    the key of its mapping."""
    payload = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))["jti"]


async def _sql(statement: str, **params) -> None:
    async with get_sessionmaker()() as session:
        await session.execute(sa_text(statement), params)
        await session.commit()


def _grant_ended(client_id: str, target: str = "startup") -> tuple:
    return (
        audit.MCP_GRANT_REVOKED,
        target,
        f"client={_audit_reference(client_id)} ended_by=binding_changed",
    )


async def test_a_new_issuer_ends_what_the_old_one_opened_at_the_start_that_sees_it(
    claimed_through_the_provider,
):
    """Templates: a new OIDC_ISSUER's start signs out every browser session and unlinks
    every MCP client the old issuer opened; their tokens are not revoked at the old
    provider; personal access tokens keep working. On `main` the session was still
    signed in and the grant still initialised (#101). The start audits each grant it
    ends, in its tenant, and one row with the counts; a second start ends nothing more
    and writes nothing."""
    old, cookie, pat, linked = claimed_through_the_provider
    admin = await _administrator()
    seen = await _events()
    new = _provider(ISSUER_B)
    async with _oidc_start(new) as (live, client):
        assert await _sessions() == [("oidc", True)]
        assert not ENDED & await _collections()
        assert await _session_state(live, cookie) == ("anonymous", 401)
        assert await _mcp_reaches(client, linked["body"]["access_token"]) == 401
        assert await _bearer_reaches(client, pat) == (200, 200)
    # One transaction: its rows come back sorted (`_events_since`).
    assert await _events_since(seen) == sorted(
        [
            _grant_ended(linked["client_id"]),
            (audit.SESSIONS_REVOKED, "startup", "count=1"),
            _binding_changed("oidc", sessions=1, grants=1),
        ]
    )
    async with get_sessionmaker()() as session:
        caller = await tenancy.caller_for(session, admin.id)
    [grant_row] = [r for r in await _events() if r.event_type == audit.MCP_GRANT_REVOKED]
    assert grant_row.tenant_id == caller.tenant_id
    # Nothing was asked of either provider: the old one is not the configured one.
    assert old.revoked == [] and new.revoked == []
    assert "POST /revoke" not in old.calls + new.calls

    settled = (await _what_recovery_writes(), await _state_keys())
    async with _oidc_start(new):
        pass
    assert (await _what_recovery_writes(), await _state_keys()) == settled


async def _drop_the_id_token(code: str) -> None:
    """The code's stored provider response, written back without its id_token: a code
    whose issuer cannot be read."""
    store, wrapped = build_state_store(oidc_settings())
    try:
        record = await wrapped.get(key=code, collection=CODE_COLLECTION)
        assert isinstance(record, dict) and record["idp_tokens"].pop("id_token")
        await wrapped.put(key=code, value=record, collection=CODE_COLLECTION, ttl=300)
    finally:
        await store.close()


@pytest.mark.parametrize("id_token", ["names_the_old_issuer", "absent"])
async def test_a_new_issuer_ends_the_codes_and_the_consent_transactions_in_flight(
    claimed_through_the_provider, id_token
):
    """An authorization code the old issuer's provider answered and nobody exchanged,
    and a consent transaction whose browser never came back from it, go at the start at
    the new issuer, counted in its row; the code is then refused at the exchange. A code
    whose response holds no id_token names no issuer, and goes with them."""
    old, _, _, linked = claimed_through_the_provider
    async with _oidc_start(old) as (_, client):
        pending, txn_id = await _pending_code_and_transaction(client, old)
    if id_token == "absent":
        await _drop_the_id_token(pending["code"])
    assert ("mcp-oauth-transactions", txn_id) in await _state_keys()
    seen = await _events()
    async with _oidc_start(_provider(ISSUER_B)) as (_, client):
        assert not (ENDED | {TRANSACTION_COLLECTION}) & await _collections()
        answered = await _exchange_pending(client, pending)
        assert answered.status_code == 401, answered.text
        assert answered.json()["error"] == "invalid_grant"
    assert _binding_changed(
        "oidc", sessions=1, grants=1, codes=1, transactions=1
    ) in await _events_since(seen)


@pytest.mark.parametrize("credential", ["access", "refresh", "code"])
async def test_what_a_new_issuer_cannot_read_under_a_new_key_never_comes_back(
    claimed_through_the_provider, credential
):
    """Issuer A under signing key K1, then B under K2, then A and K1 again (#122 round
    1): the old grant's record, its mappings and a code nobody exchanged are another
    key's at B's start, and unreadable, so their binding cannot be told. They are ended
    there all the same, the grant's row naming the client and the tenant its row stores
    beside the record (#124; on `main` it named neither). Back at A with K1, the old
    access token, the old refresh token
    (the provider would honour it, and sends no id_token) and the old code are all
    refused, and the provider is asked nothing."""
    old, _, _, linked = claimed_through_the_provider
    pending = None
    if credential == "code":
        async with _oidc_start(old) as (_, client):
            pending, _ = await _pending_code_and_transaction(client, old)
    seen = await _events()
    async with _oidc_start(_provider(ISSUER_B), mcp_oauth_signing_key=OTHER_SIGNING_KEY_HEX):
        pass
    old.refresh_tokens.add(linked["body"]["refresh_token"])
    old.next_refresh = _provider_refresh(old, id_token=None)
    async with _oidc_start(old) as (_, client):
        if credential == "access":
            assert await _mcp_reaches(client, linked["body"]["access_token"]) == 401
        else:
            if credential == "refresh":
                answered = await refresh(
                    client, linked["client_id"], linked["body"]["refresh_token"]
                )
            else:
                answered = await _exchange_pending(client, pending)
            assert answered.status_code == 401, answered.text
            assert answered.json()["error"] == "invalid_grant"
    assert [f for f in old.token_requests if f.get("grant_type") == "refresh_token"] == []
    assert not ENDED & await _collections()
    in_flight = int(pending is not None)
    assert await _events_since(seen) == sorted(
        [
            _grant_ended(linked["client_id"]),
            (audit.SESSIONS_REVOKED, "startup", "count=1"),
            _binding_changed("oidc", sessions=1, grants=1, codes=in_flight, transactions=in_flight),
        ]
    )
    [grant_row] = [
        row
        for row in await _events()
        if row.id not in {e.id for e in seen} and row.event_type == audit.MCP_GRANT_REVOKED
    ]
    async with get_sessionmaker()() as session:
        caller = await tenancy.caller_for(session, (await _administrator()).id)
    assert grant_row.tenant_id == caller.tenant_id


async def test_a_code_alone_of_the_old_issuer_takes_the_consent_transactions_with_it(
    claimed_through_the_provider,
):
    """The old issuer's session and grant already ended some other way, and only a code
    it answered is left: the start at the new issuer purges it, and the consent
    transactions in flight with it, as a start that ends anything does."""
    old, _, _, _ = claimed_through_the_provider
    async with _oidc_start(old) as (_, client):
        await _pending_code_and_transaction(client, old)
    await _sql("UPDATE session SET revoked_at = now()")
    await _sql(
        f"DELETE FROM {MCP_OAUTH_STATE_TABLE} WHERE collection IN (:grants, :jtis)",
        grants="mcp-upstream-tokens",
        jtis=JTI_COLLECTION,
    )
    seen = await _events()
    async with _oidc_start(_provider(ISSUER_B)):
        pass
    assert not {CODE_COLLECTION, TRANSACTION_COLLECTION} & await _collections()
    assert await _events_since(seen) == [_binding_changed("oidc", codes=1, transactions=1)]


async def test_a_start_leaves_an_expired_row_to_the_cull(claimed_through_the_provider):
    """A row the store reads as absent because it expired is no credential, and not
    one this instance cannot read either: a start at the same issuer lists live rows
    only, so an expired grant record, mapping or code is not ended, counted or
    audited. The proxy's cull removes it."""
    fake, _, _, _ = claimed_through_the_provider
    async with _oidc_start(fake) as (_, client):
        await _pending_code_and_transaction(client, fake)
    await _sql(
        f"UPDATE {MCP_OAUTH_STATE_TABLE} SET expires_at = now() - interval '1 minute' "
        "WHERE collection IN (:grants, :jtis, :codes)",
        grants="mcp-upstream-tokens",
        jtis=JTI_COLLECTION,
        codes=CODE_COLLECTION,
    )
    assert ENDED <= await _collections()
    before = (await _what_recovery_writes(), await _state_keys())
    async with _oidc_start(fake):
        assert (await _what_recovery_writes(), await _state_keys()) == before


async def test_a_session_whose_principal_is_bound_nowhere_is_ended_in_oidc_mode(
    claimed_through_the_provider,
):
    """An OIDC-mode browser session whose principal has no stored issuer (SQL NULL) is
    not the configured issuer's: the start's sweep revokes it, as the resolver refuses
    it."""
    fake, cookie, _, _ = claimed_through_the_provider
    await _sql("UPDATE principal SET oidc_issuer = NULL, oidc_subject = NULL")
    async with _oidc_start(fake) as (live, _):
        assert await _sessions() == [("oidc", True)]
        assert await _session_state(live, cookie) == ("unclaimed", 401)


async def test_without_the_sweep_a_new_issuer_still_refuses_the_session_and_ends_the_grant(
    claimed_through_the_provider, monkeypatch
):
    """The per-request predicate does not depend on the start's sweep (#101): with the
    sweep left out, the old issuer's browser session is refused (and stays unrevoked,
    since nothing revoked it), and its MCP grant is refused and ended at its first use,
    audited on the route that met it. Personal access tokens keep working."""
    _, cookie, pat, linked = claimed_through_the_provider
    monkeypatch.setattr(oidc, "end_what_another_binding_opened", _no_sweep, raising=False)
    seen = await _events()
    async with _oidc_start(_provider(ISSUER_B)) as (live, client):
        assert await _session_state(live, cookie) == ("anonymous", 401)
        assert await _mcp_reaches(client, linked["body"]["access_token"]) == 401
        assert await _bearer_reaches(client, pat) == (200, 200)
    assert await _sessions() == [("oidc", False)]
    assert "mcp-upstream-tokens" not in await _collections()
    # The presented token's own mapping goes with the record (its sibling's is left
    # pointing at nothing, as `/mcp/revoke` leaves it).
    assert (JTI_COLLECTION, _jti(linked["body"]["access_token"])) not in await _state_keys()
    assert await _events_since(seen) == [_grant_ended(linked["client_id"], "/mcp/")]


@pytest.mark.parametrize("sweep", ["run", "left_out"])
@pytest.mark.parametrize("id_token", ["omitted", "new_issuer"])
@pytest.mark.parametrize("path", ["explicit", "transparent"])
async def test_a_grant_is_never_refreshed_under_a_new_issuer(monkeypatch, path, id_token, sweep):
    """The new issuer's provider honours the old one's refresh token (the same provider
    at a new address). Sending no id_token on refresh (OpenID Connect Core §12.2), it
    refreshed the grant on `main` under the binding to the old issuer, on the client's
    exchange and on the refresh behind a request (#101); one naming the new issuer was
    refused and the grant ended. Now neither reaches the provider: the grant is ended
    first, by the start's sweep or, left out, by the refresh that meets it."""
    if sweep == "left_out":
        monkeypatch.setattr(oidc, "end_what_another_binding_opened", _no_sweep, raising=False)
    old = _provider()
    # The transparent refresh needs a provider access token past its expiry.
    _, _, linked = await _claimed_at(old, expires_in=(-5 if path == "transparent" else 300))
    new = _provider(ISSUER_B)
    new.refresh_tokens |= old.refresh_tokens
    sent = None if id_token == "omitted" else new.issue(sub=OWNER_SUB, nonce=None, omit=("nonce",))
    new.next_refresh = _provider_refresh(new, id_token=sent)
    async with _oidc_start(new) as (_, client):
        if path == "explicit":
            answered = await refresh(client, linked["client_id"], linked["body"]["refresh_token"])
            assert answered.status_code == 401, answered.text
            assert answered.json()["error"] == "invalid_grant"
            # Ended by the refresh itself, not only by the use that follows, and the
            # refresh token's own entry with it.
            assert not {"mcp-upstream-tokens", REFRESH_COLLECTION} & await _collections()
        else:
            assert await _mcp_reaches(client, linked["body"]["access_token"]) == 401
        assert await _mcp_reaches(client, linked["body"]["access_token"]) == 401
    assert [f for f in new.token_requests if f.get("grant_type") == "refresh_token"] == []
    assert "mcp-upstream-tokens" not in await _collections()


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
    access tokens keep working; MCP clients are refused in local mode, and the start
    has unlinked them (`test_a_start_in_local_mode_unlinks_every_mcp_client_for_good`)."""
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
    fake, cookie, _, linked = claimed_through_the_provider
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
            # The reset signed out the session the provider sign-in opened before it,
            # and ends no MCP grant: it changes the password, not the binding (#101).
            assert await _session_state(live, cookie) == ("anonymous", 401)
            assert await _mcp_reaches(client, linked["body"]["access_token"]) == 200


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
    # The bytes a pipe holds, as `--password-stdin` reads them (#240).
    sys.stdin = io.TextIOWrapper(io.BytesIO((password + "\n").encode()), encoding="utf-8")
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


# --- no command reports success for a principal that cannot sign in (#121) -----------
#
# Recovery restores an administrator's way in. It never creates a membership, changes a
# role, or acts on a principal it cannot leave able to sign in: `reset-password` refuses
# a principal with no membership, `rebind-oidc` one that is not an administrator, and in
# OIDC mode `rebind-oidc` refuses while another administrator already holds no binding.
# No shipped path builds the first two states in M0, so the fixtures build them: a
# principal's membership is deleted, or a user is created through the tenancy service.
# Each refusal runs the command as the operator does, after the instance is claimed
# through the provider with a browser signed in and an MCP client linked, and asserts
# that no row of the ten tables in `RECOVERY_TABLES` changed, in any column: the tables
# are written out, and no other table is compared (#159).

NO_MEMBERSHIP = (
    "this principal holds no membership, so it has no role in any tenant and no "
    "password would let it sign in; this command never gives it one "
    "(`list-principals` shows its role as -)"
)
NOT_AN_ADMINISTRATOR = (
    "this principal is not an administrator: a binding is made only by a claim, a "
    "claim binds only an administrator, and this command never gives a principal a "
    "role (`list-principals` shows each role)"
)
ANOTHER_ADMINISTRATOR_UNBOUND = (
    "another administrator already holds no OIDC binding, so rebind-oidc changed "
    "nothing: a claim binds an administrator only while exactly one holds no binding, "
    "and rebind-oidc cannot choose between two that hold none (`list-principals` shows "
    "which administrators are bound)"
)
#: What a reported success tells the operator to do next, by the instance's mode.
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
REBIND_DONE = (
    "OIDC binding cleared. {sessions} session(s) revoked. 0 MCP grant(s) and 0 pending "
    "code(s) purged, 0 revoked at the provider. {next}\n"
)
#: The subject each row acts on, and the subjects a provider asserts for it.
SUBJECT, BEFORE_SUB, AFTER_SUB, OTHER_SUB = "subject", "subject-before", "subject-after", "other"


#: The tables a refused recovery command is held to leave as they were (#159), written
#: out and never read from the code under test: every table `reset-password` and
#: `rebind-oidc` write on a success (principals, credentials, memberships, sessions, the
#: MCP OAuth state, security events, and on a claim of an unclaimed instance its tenant's
#: settings row and audit rows), and the two other ways in, which neither writes
#: (personal access tokens and OIDC login transactions).
RECOVERY_TABLES = (
    "principal",
    "credential",
    "membership",
    "session",
    "personal_access_token",
    "mcp_oauth_state",
    "security_event",
    "audit_log",
    "tenant_settings",
    "oidc_login",
)


async def _what_any_recovery_writes() -> dict[str, list[str]]:
    """Every row of every table in `RECOVERY_TABLES`, whole: each row as Postgres's
    `to_jsonb` spells it, every column it has, sorted. A write to any column of any of
    these tables, in any tenant, changes it. Other tables are not compared. Private to
    #121's tests: the shared `_what_recovery_writes` (#102) stays as it is."""
    async with get_sessionmaker()() as session:
        return {
            table: sorted(
                (await session.execute(sa_text(f"SELECT to_jsonb(t)::text FROM {table} t")))
                .scalars()
                .all()
            )
            for table in RECOVERY_TABLES
        }


def _tenants_holding(snapshot: dict[str, list[str]]) -> dict[str, set]:
    """The tenants each table's rows belong to: its own tenant key, or the tenant of the
    principal a row is of, by that principal's membership. `mcp_oauth_state` and
    `oidc_login` carry neither and are left out."""
    rows = {table: [json.loads(row) for row in snapshot[table]] for table in snapshot}
    tenant_of = {row["principal_id"]: row["tenant_id"] for row in rows["membership"]}
    held = {
        table: {row["tenant_id"] for row in rows[table]}
        for table in ("membership", "security_event", "audit_log", "tenant_settings")
    }
    held["principal"] = {tenant_of.get(row["id"]) for row in rows["principal"]}
    for table in ("credential", "session", "personal_access_token"):
        held[table] = {tenant_of.get(row["principal_id"]) for row in rows[table]}
    return held


async def _a_claimed_tenant() -> uuid.UUID:
    """A second tenant with its settings row and the audit row of the reference currency
    its claim chose, written as a claim writes them, and nobody in it yet."""
    second = await second_tenant()
    async with get_sessionmaker()() as session:
        session.add(TenantSettings(tenant_id=second))
        await session.flush()
        chosen = await tenant_settings.choose_reference_currency(
            session, tenant_id=second, code="AUD"
        )
        await audit_log.record(session, audit_log.HOST, chosen)
        await session.commit()
    return second


async def _their_tenant(fake: FakeIdp) -> tuple[uuid.UUID, uuid.UUID]:
    """A second tenant with a row of its own in every table `_tenants_holding` reads
    (#159): its settings row and the audit row of the reference currency its claim
    chose, written as a claim writes them; its administrator, bound at `fake`, with a
    password, a browser session and a personal access token, and the security event
    of the token's minting. The tenant and its administrator."""
    second = await _a_claimed_tenant()
    their_admin = await _principal(
        role="administrator",
        tenant_id=second,
        login_name="their-admin",
        oidc=(fake.issuer, "theirs"),
    )
    await mint_bearer(
        name="theirs", principal=administrator(principal_id=their_admin, tenant_id=second)
    )
    return second, their_admin


async def _default_tenant_id() -> uuid.UUID:
    async with get_sessionmaker()() as session:
        return (await tenancy.default_tenant(session)).id


def _in_mode(monkeypatch, mode: str, fake: FakeIdp) -> None:
    """The command run with the instance's settings in `mode`: the API's `AUTH_MODE`,
    and in oidc mode the provider `fake` stands for."""
    settings = oidc_settings(issuer=fake.issuer) if mode == "oidc" else Settings(auth_mode="local")
    monkeypatch.setattr(recovery, "get_settings", lambda: settings)


async def _principal(
    *,
    role: str,
    tenant_id=None,
    login_name: str | None = None,
    oidc: tuple[str, str] | None = None,
    mode: str = "local",
) -> uuid.UUID:
    """A principal in `tenant_id` (the default when None) with `role` (`administrator`,
    `user`, or `none`: its membership deleted, as no shipped path leaves one), its
    password `PASSWORD` when it has a sign-in name, and one live browser session of
    `mode`."""
    principal_id, _ = await claim_principal(
        login_name=login_name,
        tenant_id=tenant_id,
        role=Role.USER if role == "user" else Role.ADMINISTRATOR,
        oidc=oidc,
    )
    async with get_sessionmaker()() as session:
        if login_name is not None:
            session.add(
                Credential(
                    principal_id=principal_id,
                    secret_hash=credentials.hash_password(PASSWORD),
                    algorithm=credentials.ALGORITHM,
                )
            )
        if role == "none":
            await session.execute(
                sa_text("DELETE FROM membership WHERE principal_id = :id"), {"id": principal_id}
            )
        _, row = auth_service.new_session_row(
            datetime.now(UTC), principal_id=principal_id, auth_mode=AuthMode(mode)
        )
        session.add(row)
        await session.commit()
    return principal_id


async def _principal_row(principal_id) -> PrincipalRecord:
    async with get_sessionmaker()() as session:
        return await session.get(PrincipalRecord, principal_id)


async def _claim_as(fake: FakeIdp, live, sub: str) -> str | None:
    """A sign-in at the provider as `sub`, presenting the setup token the start printed:
    the callback's `auth_error`, None when it signed in."""
    async with _browser(live) as browser:
        token = setup_token_state(live).issue()
        response = await _sign_in(fake, browser, sub=sub, setup_token=token)
        return _auth_error(response)


#: (label, command, subject's role, subject bound, the flags, another administrator left
#: unbound and in which tenant, the refusal). The subject is named by `--principal`, or
#: by `--login-name` alone where the flags say so.
REFUSAL_ROWS = [
    ("reset-none-principal", "reset-password", "none", False, ("principal",), None, NO_MEMBERSHIP),
    (
        "reset-none-principal-own-name",
        "reset-password",
        "none",
        False,
        ("principal", "own-name"),
        None,
        NO_MEMBERSHIP,
    ),
    ("reset-none-own-name", "reset-password", "none", True, ("own-name",), None, NO_MEMBERSHIP),
    (
        "reset-nameless-none-principal-new-name",
        "reset-password",
        "none",
        True,
        ("principal", "new-name", "nameless"),
        None,
        NO_MEMBERSHIP,
    ),
    ("rebind-user-bound", "rebind-oidc", "user", True, ("principal",), None, NOT_AN_ADMINISTRATOR),
    (
        "rebind-user-unbound",
        "rebind-oidc",
        "user",
        False,
        ("principal",),
        None,
        NOT_AN_ADMINISTRATOR,
    ),
    ("rebind-none-bound", "rebind-oidc", "none", True, ("principal",), None, NOT_AN_ADMINISTRATOR),
    (
        "rebind-none-unbound",
        "rebind-oidc",
        "none",
        False,
        ("principal",),
        None,
        NOT_AN_ADMINISTRATOR,
    ),
    # The two rows above with the subject unbound, and the last row below, pin which
    # sentence speaks when #187's refusal of a principal with no binding applies too:
    # #121's, which is decided first.
    # In oidc mode, another administrator already waiting to be bound, in the subject's
    # tenant or the other one: the claim counts every tenant's.
    (
        "rebind-another-unbound-same-tenant",
        "rebind-oidc",
        "administrator",
        True,
        ("principal",),
        "same",
        ANOTHER_ADMINISTRATOR_UNBOUND,
    ),
    (
        "rebind-another-unbound-other-tenant",
        "rebind-oidc",
        "administrator",
        True,
        ("principal",),
        "other",
        ANOTHER_ADMINISTRATOR_UNBOUND,
    ),
    (
        "rebind-unbound-another-unbound",
        "rebind-oidc",
        "administrator",
        False,
        ("principal",),
        "other",
        ANOTHER_ADMINISTRATOR_UNBOUND,
    ),
]


def _refusal_modes(row) -> list[str]:
    """Every row refuses in both modes but the other administrator's, a claim's refusal,
    which holds in oidc mode only."""
    return ["oidc"] if row[-1] == ANOTHER_ADMINISTRATOR_UNBOUND else ["local", "oidc"]


@pytest.mark.parametrize("tenant", ["default", "second"])
@pytest.mark.parametrize(
    ("label", "command", "role", "bound", "flags", "another", "refusal", "mode"),
    [
        pytest.param(*row, mode, id=f"{row[0]}-{mode}")
        for row in REFUSAL_ROWS
        for mode in _refusal_modes(row)
    ],
)
async def test_recovery_refuses_a_principal_it_would_leave_unable_to_sign_in(
    claimed_through_the_provider,
    monkeypatch,
    label,
    command,
    role,
    bound,
    flags,
    another,
    refusal,
    mode,
    tenant,
):
    """Each of the three states, in each mode, with the subject in the default tenant
    beside the claimed administrator or in a second tenant with an administrator of its
    own: the command exits non-zero with the server's sentence alone on standard error,
    quoting nothing typed (rule 20), and every row of the ten tables in
    `RECOVERY_TABLES` is as it was, whole (#159): principals, credentials, memberships,
    sessions, personal access tokens, the MCP OAuth state, security events, audit rows,
    tenant settings and OIDC login transactions. Each table holds rows before the
    command runs, and each but the MCP OAuth state and the OIDC login transactions,
    which belong to no tenant, holds rows of both tenants, so a write to either tenant's
    has something to change. On `main` each reported success. Another tenant's
    administrator never makes a refusal about this principal's own role or membership
    go away."""
    fake, *_ = claimed_through_the_provider
    second, _ = await _their_tenant(fake)
    # A password in the default tenant whatever the row: its administrator was claimed
    # at the provider and has none.
    await _principal(role="user", login_name="lodger")
    tenant_id = second if tenant == "second" else None
    nameless = "nameless" in flags
    subject_id = await _principal(
        role=role,
        tenant_id=tenant_id,
        login_name=None if nameless else SUBJECT,
        oidc=(fake.issuer, BEFORE_SUB) if bound else None,
        mode=mode,
    )
    if another is not None:
        other_tenant = None if tenant == "second" else second
        await claim_principal(
            login_name="waiting", tenant_id=tenant_id if another == "same" else other_tenant
        )
    argv = [command]
    if "principal" in flags:
        argv += ["--principal", str(subject_id)]
    if "own-name" in flags:
        argv += ["--login-name", SUBJECT.upper()]
    if "new-name" in flags:
        argv += ["--login-name", NEW]
    if command == "reset-password":
        argv.append("--password-stdin")
    _in_mode(monkeypatch, mode, fake)
    before = await _what_any_recovery_writes()
    assert [table for table in RECOVERY_TABLES if not before[table]] == [], "empty tables"
    default = await _default_tenant_id()
    for table, tenants in _tenants_holding(before).items():
        assert {str(default), str(second)} <= tenants, f"{table} holds a row of each tenant"
    code, out, err = await asyncio.to_thread(_command, argv)
    assert (code, out, err) == (1, "", refusal + "\n")
    assert str(subject_id) not in err and PASSWORD not in err and NEW not in err
    assert await _what_any_recovery_writes() == before


async def test_the_claim_after_a_rebind_counts_every_tenants_unbound_administrators():
    """Why the other administrator is counted in every tenant: the setup token is the
    instance's, and the claim it carries refuses when more than one administrator, in
    any tenant, is left unbound (`complete_login`). Two unbound administrators in two
    tenants, as a rebind on `main` could leave them, and neither can be bound."""
    fake = _provider()
    await claim_principal(login_name="first")
    await claim_principal(login_name="second", tenant_id=await second_tenant())
    async with _oidc_start(fake) as (live, _):
        assert _printed_a_setup_token(live)
        assert await _claim_as(fake, live, AFTER_SUB) == CallbackError.IDENTITY_REFUSED
    async with get_sessionmaker()() as session:
        assert len(await oidc.unbound_administrators(session)) == 2


#: (label, the administrators beside the subject left unbound, whether the subject is
#: bound, the flags, the refusal, what the claim at the provider answers next). #190: the
#: states #121's other-administrator refusal speaks in, and the one beside them where
#: nobody is bound and #160's refusal speaks first, each named and with no target.
ANOTHER_UNBOUND_STATES = [
    ("one-waiting-named", 1, True, ("principal",), "another", None),
    ("one-waiting-no-target", 1, True, (), "another", None),
    ("two-waiting-named", 2, True, ("principal",), "another", "refused"),
    ("two-waiting-no-target", 2, True, (), "another", "refused"),
    ("both-unbound-named", 1, False, ("principal",), "another", "refused"),
    ("both-unbound-no-target", 1, False, (), "nobody", "refused"),
]


@pytest.mark.parametrize(
    ("label", "waiting", "bound", "flags", "refusal", "claim"),
    [pytest.param(*row, id=row[0]) for row in ANOTHER_UNBOUND_STATES],
)
async def test_a_rebind_beside_an_unbound_administrator_names_no_step_that_refuses(
    monkeypatch, label, waiting, bound, flags, refusal, claim
):
    """#190: in oidc mode, beside another administrator that holds no binding, the
    refusal names no step to take, writes nothing, and what it says of the claim is what
    the claim then does. The subject is in the default tenant and each administrator left
    unbound beside it in a second tenant, as the claim counts every tenant's. With one
    left unbound beside a bound subject, the setup token's claim binds that one and leaves
    the subject's binding alone. With two that hold none, the subject among them or not,
    the claim refuses and both stay unbound: what #121's sentence sent the operator to do
    before #190 refuses there, as PR #188's reviewer measured. Where nobody is bound and
    no principal is named, #160's sentence speaks, and it names no step either."""
    fake = _provider()
    second = await _a_claimed_tenant()
    subject_id = await _principal(
        role="administrator",
        login_name=SUBJECT,
        oidc=(fake.issuer, BEFORE_SUB) if bound else None,
        mode="oidc",
    )
    others = [
        await _principal(
            role="administrator", tenant_id=second, login_name=f"waiting-{n}", mode="oidc"
        )
        for n in range(waiting)
    ]
    argv = ["rebind-oidc"] + (["--principal", str(subject_id)] if "principal" in flags else [])
    _in_mode(monkeypatch, "oidc", fake)
    before = await _what_any_recovery_writes()
    code, out, err = await asyncio.to_thread(_command, argv)
    sentence = ANOTHER_ADMINISTRATOR_UNBOUND if refusal == "another" else NOBODY_BOUND
    assert (code, out, err) == (1, "", sentence + "\n")
    assert "setup token" not in err and "sign in" not in err and "run this again" not in err
    assert await _what_any_recovery_writes() == before

    async with _oidc_start(fake) as (live, _):
        assert _printed_a_setup_token(live)
        answered = await _claim_as(fake, live, AFTER_SUB)
    subject = await _principal_row(subject_id)
    assert subject.oidc_subject == (BEFORE_SUB if bound else None)
    if claim is None:
        assert answered is None
        assert [(await _principal_row(other)).oidc_subject for other in others] == [AFTER_SUB]
    else:
        assert answered == CallbackError.IDENTITY_REFUSED
        assert [(await _principal_row(other)).oidc_subject for other in others] == [None] * len(
            others
        )
    async with get_sessionmaker()() as session:
        assert len(await oidc.unbound_administrators(session)) == (
            0 if claim is None else waiting + (0 if bound else 1)
        )


@pytest.mark.parametrize("mode", ["local", "oidc"])
async def test_a_rebind_naming_no_principal_refuses_a_user_holding_the_only_binding(
    monkeypatch, mode
):
    """Named by neither flag, `rebind-oidc` acts on the only principal holding a
    binding. When that principal is a user, it is refused as `--principal` naming it
    is, and no row of `RECOVERY_TABLES` changes."""
    fake = _provider()
    await claim_principal(login_name="admin")
    await _principal(role="user", login_name="lodger", oidc=(fake.issuer, BEFORE_SUB), mode=mode)
    _in_mode(monkeypatch, mode, fake)
    before = await _what_any_recovery_writes()
    code, out, err = await asyncio.to_thread(_command, ["rebind-oidc"])
    assert (code, out, err) == (1, "", NOT_AN_ADMINISTRATOR + "\n")
    assert await _what_any_recovery_writes() == before


@pytest.mark.parametrize("subject", ["bound", "unbound"])
async def test_a_rebind_counts_only_the_other_administrators_left_unbound(monkeypatch, subject):
    """The other-administrator check counts administrators alone, and the subject is
    not its own other: an unbound user and a principal with no membership beside it, and
    a bound administrator in another tenant, refuse nothing in oidc mode, and the claim
    that follows binds the subject. In local mode an unbound administrator beside it
    refuses nothing either: no claim follows there. An unbound subject is refused, since
    it holds no binding to clear (#187), and the sentence that refuses it says so: were
    the subject its own other, #121's sentence would speak first."""
    fake = _provider()
    await claim_principal(
        login_name="their-admin", tenant_id=await second_tenant(), oidc=(fake.issuer, OWNER_SUB)
    )
    subject_id = await _principal(
        role="administrator", oidc=(fake.issuer, BEFORE_SUB) if subject == "bound" else None
    )
    await _principal(role="user", login_name="lodger")
    await _principal(role="none", login_name="nobody")
    _in_mode(monkeypatch, "oidc", fake)
    before = await _what_any_recovery_writes()
    code, out, err = await asyncio.to_thread(
        _command, ["rebind-oidc", "--principal", str(subject_id)]
    )
    if subject == "unbound":
        assert (code, out, err) == (1, "", NOT_BOUND + "\n")
        assert await _what_any_recovery_writes() == before
        return
    assert (code, out, err) == (0, REBIND_DONE.format(sessions=1, next=REBIND_NEXT["oidc"]), "")
    async with _oidc_start(fake) as (live, _):
        assert _printed_a_setup_token(live)
        assert await _claim_as(fake, live, AFTER_SUB) is None
    assert (await _principal_row(subject_id)).oidc_subject == AFTER_SUB

    await claim_principal(login_name="waiting")
    _in_mode(monkeypatch, "local", fake)
    code, out, err = await asyncio.to_thread(
        _command, ["rebind-oidc", "--principal", str(subject_id)]
    )
    assert (code, out, err) == (0, REBIND_DONE.format(sessions=1, next=REBIND_NEXT["local"]), "")
    assert (await _principal_row(subject_id)).oidc_subject is None


async def test_a_rebind_takes_the_write_gate_before_it_counts_the_unbound(monkeypatch):
    """Rule 18: whether another administrator is left unbound is read from several rows,
    so the rebind takes the write gate before it reads them. Two administrators are
    bound; a writer holding the gate clears the first's binding, as a rebind of it does.
    A rebind of the second waits behind it having written nothing, then reads the first
    unbound and refuses. Read before the gate, it would have seen the first still bound,
    and the two rebinds together would leave two administrators no claim can tell apart."""
    fake = _provider()
    first_id = await _principal(role="administrator", oidc=(fake.issuer, OWNER_SUB))
    second_id = await _principal(role="administrator", oidc=(fake.issuer, BEFORE_SUB))
    loop = asyncio.get_running_loop()
    rebinder_pid: asyncio.Future[int] = loop.create_future()

    async def rebind() -> oidc.RebindOutcome:
        async with get_sessionmaker()() as session:
            rebinder_pid.set_result(await _backend_pid(session))
            return await oidc.recovery_rebind_oidc(
                session, settings=oidc_settings(issuer=fake.issuer), principal_id=second_id
            )

    async with session_scope() as holder:
        await acquire_write_gate(holder)
        holder_pid = await _backend_pid(holder)
        row = await holder.get(PrincipalRecord, first_id)
        row.oidc_issuer = row.oidc_subject = None
        await holder.flush()
        task = asyncio.create_task(rebind())
        await asyncio.wait_for(asyncio.shield(rebinder_pid), timeout=5)
        for _ in range(400):
            if task.done() or await _parked_behind(holder_pid, rebinder_pid.result()):
                break
            await asyncio.sleep(0.01)
        assert not task.done(), "the rebind ran while the gate was held"
        assert await _parked_behind(holder_pid, rebinder_pid.result())
    with pytest.raises(RecoveryError) as refused:
        await asyncio.wait_for(task, timeout=10)
    assert str(refused.value) == ANOTHER_ADMINISTRATOR_UNBOUND
    assert (await _principal_row(second_id)).oidc_subject == BEFORE_SUB


# --- a rebind naming no principal where nobody is bound (#160) -----------------------
#
# Named by no `--principal`, `rebind-oidc` acts on the only principal holding a binding.
# Where none holds one there is no binding to clear, so it refuses in the server's
# sentence, under the write gate and before anything is written. Before #160 it revoked
# every browser session of every principal and purged every MCP grant, and reported a
# success. Each state is driven in both modes: an empty instance, users only, a principal
# with no membership, one unbound administrator, an unbound administrator in each of two
# tenants, and a populated two-tenant instance with browser sessions, a personal access
# token and an MCP grant. No shipped path leaves an MCP grant beside nobody bound (a
# rebind and a start's sweep purge them), so the populated instance is claimed and linked
# through the provider and its administrator's binding is then cleared in the database.

NOBODY_BOUND = (
    "no principal holds an OIDC binding, so rebind-oidc has none to clear and changed "
    "nothing: no session was revoked and no MCP grant purged (`list-principals` shows "
    "which principals are bound)"
)
#: The instance states #160's matrix runs the command against, written out.
NOBODY_BOUND_STATES = [
    "empty",
    "users-only",
    "no-membership",
    "one-unbound-administrator",
    "unbound-administrators-two-tenants",
    "populated",
]


async def _populated(fake: FakeIdp, mode: str) -> dict:
    """The two-tenant instance #160's matrix and its control share: the administrator
    claimed at `fake`, bound, with a browser session, a linked MCP client and a personal
    access token (`_claimed_at`); a user with a password and a browser session of `mode`
    beside it; and a second tenant with its settings and audit rows and a user of its own
    with a password and a browser session. Users only beside the administrator, so that it
    is the only one: in oidc mode an administrator left unbound beside it would refuse the
    control's rebind (#121). Returns the MCP link `_claimed_at` made."""
    _, _, linked = await _claimed_at(fake)
    await _principal(role="user", login_name="lodger", mode=mode)
    second = await _a_claimed_tenant()
    await _principal(role="user", tenant_id=second, login_name="their-lodger", mode=mode)
    return linked


async def _unbind_everyone() -> None:
    """Every principal's binding cleared in the database, as no shipped path leaves it
    beside a live MCP grant."""
    async with get_sessionmaker()() as session:
        await session.execute(
            sa_text("UPDATE principal SET oidc_issuer = NULL, oidc_subject = NULL")
        )
        await session.commit()


async def _nobody_bound(state: str, fake: FakeIdp, mode: str) -> None:
    """The instance in `state`, every browser session of `mode`, and nobody bound."""
    if state == "users-only":
        await _principal(role="user", login_name="lodger", mode=mode)
        await _principal(
            role="user", tenant_id=await _a_claimed_tenant(), login_name="their-lodger", mode=mode
        )
    elif state == "no-membership":
        await _principal(role="none", login_name="nobody", mode=mode)
    elif state == "one-unbound-administrator":
        await _principal(role="administrator", login_name="admin", mode=mode)
    elif state == "unbound-administrators-two-tenants":
        await _principal(role="administrator", login_name="admin", mode=mode)
        await _principal(
            role="administrator",
            tenant_id=await _a_claimed_tenant(),
            login_name="their-admin",
            mode=mode,
        )
    elif state == "populated":
        await _populated(fake, mode)
        await _unbind_everyone()
    else:
        assert state == "empty"


def _provider_step_recorded(monkeypatch) -> list:
    """The command's provider step after the commit (`revoke_purged_grants_upstream`),
    replaced by one that records what it was handed and reports each accepted, so that no
    test here reaches a network."""
    handed: list = []

    async def provider_step(settings, purged, *, http_client=None):
        handed.append(list(purged))
        return len(purged)

    monkeypatch.setattr(oidc, "revoke_purged_grants_upstream", provider_step)
    return handed


@pytest.mark.parametrize("mode", ["local", "oidc"])
@pytest.mark.parametrize("state", NOBODY_BOUND_STATES)
async def test_a_rebind_naming_no_principal_refuses_where_nobody_is_bound(monkeypatch, state, mode):
    """Each state, in each mode: the command exits 1 with the server's sentence alone on
    standard error, prints nothing, never reaches the provider step, and every row of
    the ten tables in `RECOVERY_TABLES` is as it was, whole (#159). Before #160 each
    reported a success: it wrote a rebind's security events even on an empty instance,
    and in every other state it revoked each live browser session, and in the populated
    one purged the MCP grant too."""
    fake = _provider()
    await _nobody_bound(state, fake, mode)
    handed = _provider_step_recorded(monkeypatch)
    _in_mode(monkeypatch, mode, fake)
    before = await _what_any_recovery_writes()
    if state != "empty":
        assert [row for row in before["session"] if '"revoked_at": null' in row], "live sessions"
    if state == "populated":
        assert [table for table in RECOVERY_TABLES if not before[table]] == [], "empty tables"
        assert GRANT_COLLECTION in await _collections()
        default = await _default_tenant_id()
        held = _tenants_holding(before)
        for table in ("principal", "credential", "membership", "session", "tenant_settings"):
            assert len(held[table] - {None}) == 2, f"{table} holds a row of each tenant"
        assert held["personal_access_token"] == {str(default)}
    code, out, err = await asyncio.to_thread(_command, ["rebind-oidc"])
    assert (code, out, err) == (1, "", NOBODY_BOUND + "\n")
    assert handed == []
    assert await _what_any_recovery_writes() == before


@pytest.mark.parametrize("mode", ["local", "oidc"])
async def test_a_rebind_naming_no_principal_refuses_as_its_own_process(mode):
    """The populated instance with nobody bound, and the command run as the operator runs
    it, as its own process on the settings its environment gives it: exit status 1,
    nothing on standard output, and standard error exactly the server's sentence, so it
    holds nothing of the command line but the command's name as the parser declares it,
    and nothing of the instance (no principal's id or name, no issuer). No row changes."""
    fake = _provider()
    await _nobody_bound("populated", fake, mode)
    environment = {"AUTH_MODE": mode}
    if mode == "oidc":
        environment |= {
            "OIDC_ISSUER": fake.issuer,
            "OIDC_CLIENT_ID": CLIENT_ID,
            "OIDC_CLIENT_SECRET": CLIENT_SECRET,
            "PUBLIC_BASE_URL": BASE,
            "MCP_OAUTH_SIGNING_KEY": SIGNING_KEY_HEX,
        }
    before = await _what_any_recovery_writes()
    run = await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-m", "app.auth.recovery", "rebind-oidc"],
        cwd=Path(__file__).resolve().parents[1],
        env={**os.environ, **environment},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=120,
    )
    assert (run.returncode, run.stdout, run.stderr) == (1, b"", NOBODY_BOUND.encode() + b"\n")
    assert await _what_any_recovery_writes() == before


@pytest.mark.parametrize("mode", ["local", "oidc"])
async def test_a_rebind_naming_no_principal_still_rebinds_the_one_principal_bound(
    monkeypatch, mode
):
    """The control: the same populated instance with its administrator still bound. The
    command does what it did before #160, and what it ends is recorded: the
    administrator's binding is cleared and its one browser session revoked, the two
    users' sessions and the personal access token are left as they were, the MCP grant
    is purged and, after the commit, handed to the provider step (in oidc mode, where its
    record can be read; in local mode the purge has no key to read it with), and the
    security events say each of those, on the host, with the run's counts."""
    fake = _provider()
    linked = await _populated(fake, mode)
    handed = _provider_step_recorded(monkeypatch)
    _in_mode(monkeypatch, mode, fake)
    async with get_sessionmaker()() as session:
        (admin,) = await tenancy.administrators(session)
        tenant_id = (await tenancy.caller_for(session, admin.id)).tenant_id
    assert (admin.oidc_issuer, admin.oidc_subject) == (fake.issuer, OWNER_SUB)
    seen = await _events()
    before = await _what_any_recovery_writes()
    code, out, err = await asyncio.to_thread(_command, ["rebind-oidc"])
    upstream = 1 if mode == "oidc" else 0
    assert (code, err) == (0, "")
    assert out == (
        f"OIDC binding cleared. 1 session(s) revoked. 1 MCP grant(s) and 0 pending code(s) "
        f"purged, {upstream} revoked at the provider. {REBIND_NEXT[mode]}\n"
    )
    assert [len(purged) for purged in handed] == [upstream]
    row = await _principal_row(admin.id)
    assert (row.oidc_issuer, row.oidc_subject) == (None, None)
    async with get_sessionmaker()() as session:
        sessions = (await session.execute(select(SessionRow))).scalars().all()
    assert sorted((s.principal_id == admin.id, s.revoked_at is not None) for s in sessions) == [
        (False, False),
        (False, False),
        (True, True),
    ]
    assert GRANT_COLLECTION not in await _collections()
    after = await _what_any_recovery_writes()
    for table in ("credential", "membership", "personal_access_token", "audit_log"):
        assert after[table] == before[table], table
    for table in ("tenant_settings", "oidc_login"):
        assert after[table] == before[table], table
    host = ("internal", "recovery rebind-oidc", "host")
    written = [row for row in await _events() if row.id not in {r.id for r in seen}]
    assert all((r.principal_kind, r.target, r.client_address) == host for r in written)
    assert sorted((r.event_type, r.detail, r.tenant_id) for r in written) == sorted(
        [
            (audit.SESSIONS_REVOKED, "count=1", tenant_id),
            (
                audit.MCP_GRANT_REVOKED,
                f"client={_audit_reference(linked['client_id'])} ended_by=rebind",
                tenant_id,
            ),
            (audit.OIDC_REBIND, f"principal={admin.id}", tenant_id),
            (
                audit.RECOVERY_RUN,
                "sessions_revoked=1 grants_purged=1 codes_purged=0",
                None,
            ),
        ]
    )


async def test_a_rebind_naming_no_principal_reads_who_is_bound_under_the_write_gate():
    """Rule 18: whether anyone holds a binding is read under the write gate, before the
    refusal is decided. One administrator is unbound; a writer holding the gate binds it,
    as a claim's callback binds an unbound administrator under the gate. A rebind naming
    no principal waits behind it having written nothing, then reads the binding the
    writer committed and rebinds that administrator. Read before the gate, it would have
    found nobody bound and refused, though the instance held a binding by the time the
    command answered."""
    fake = _provider()
    admin_id = await _principal(role="administrator", login_name="admin")
    loop = asyncio.get_running_loop()
    rebinder_pid: asyncio.Future[int] = loop.create_future()

    async def rebind() -> oidc.RebindOutcome:
        async with get_sessionmaker()() as session:
            rebinder_pid.set_result(await _backend_pid(session))
            return await oidc.recovery_rebind_oidc(
                session, settings=oidc_settings(issuer=fake.issuer)
            )

    async with session_scope() as holder:
        await acquire_write_gate(holder)
        holder_pid = await _backend_pid(holder)
        row = await holder.get(PrincipalRecord, admin_id)
        row.oidc_issuer, row.oidc_subject = fake.issuer, BEFORE_SUB
        await holder.flush()
        task = asyncio.create_task(rebind())
        await asyncio.wait_for(asyncio.shield(rebinder_pid), timeout=5)
        for _ in range(400):
            if task.done() or await _parked_behind(holder_pid, rebinder_pid.result()):
                break
            await asyncio.sleep(0.01)
        assert not task.done(), "the rebind ran while the gate was held"
        assert await _parked_behind(holder_pid, rebinder_pid.result())
    outcome = await asyncio.wait_for(task, timeout=10)
    assert (outcome.sessions_revoked, outcome.grants_purged) == (1, 0)
    assert (await _principal_row(admin_id)).oidc_subject is None


# --- a rebind naming a principal that holds no binding (#187) -------------------------
#
# Named by `--principal`, `rebind-oidc` acts on that principal. Where it holds no binding
# there is none to clear, so it refuses in the server's sentence, under the write gate and
# before anything is written, as #160's refusal does with nobody bound. Before #187 it
# revoked that principal's browser sessions, purged every MCP grant and pending code on
# the instance, and reported a success. #121's two refusals speak first: a principal that
# is not an administrator, and, in oidc mode, any principal while another administrator
# is left unbound, are refused in #121's sentence whether or not it is bound, as the
# `rebind-user-unbound`, `rebind-none-unbound` and `rebind-unbound-another-unbound` rows
# of `REFUSAL_ROWS` pin. Each state is driven in both modes, in process and as its own
# process: an administrator alone, one beside a bound administrator, and a populated
# two-tenant instance with browser sessions (one expired), a personal access token, an
# MCP grant, an authorization code not yet exchanged, a consent transaction and a
# provider sign-in in flight, the named administrator being the one the grant is of
# (its binding cleared in the database, as no shipped path leaves it) or the second
# tenant's, never bound, beside the bound one (as a claim in local mode leaves it).

NOT_BOUND = (
    "this principal holds no OIDC binding, so rebind-oidc has none to clear and changed "
    "nothing: no session was revoked and no MCP grant purged (`list-principals` shows "
    "which principals are bound)"
)
#: The instance states #187's matrix names an unbound administrator in, written out.
NOT_BOUND_STATES = [
    "alone",
    "beside-a-bound-one",
    "populated",
    "populated-their-administrator",
]


async def _every_table() -> dict[str, list[str]]:
    """Every row of every table in the database's public schema, whole, as
    `_what_any_recovery_writes` reads the ten in `RECOVERY_TABLES`. The tables are named
    by Postgres's catalogue, never by the code under test."""
    async with get_sessionmaker()() as session:
        tables = (
            await session.execute(
                sa_text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
        ).scalars()
        return {
            table: sorted(
                (await session.execute(sa_text(f'SELECT to_jsonb(t)::text FROM "{table}" t')))
                .scalars()
                .all()
            )
            for table in sorted(tables)
        }


async def _populated_in_flight(fake: FakeIdp, mode: str) -> dict:
    """#160's populated instance (`_populated`), its administrator bound, with what is in
    flight beside it: an authorization code issued and not exchanged and a consent
    transaction whose browser never came back (`_pending_code_and_transaction`), a
    provider sign-in started and never finished, and an expired browser session of the
    administrator's, never revoked. What is in flight is opened before the users are
    added, since the start that opens it ends a session of another mode's, or of a
    principal bound nowhere, as every start does (#101). Returns the MCP link
    `_claimed_at` made."""
    _, _, linked = await _claimed_at(fake)
    async with _oidc_start(fake) as (live, client):
        await _pending_code_and_transaction(client, fake)
        async with _browser(live) as browser:
            started = await browser.post("/auth/oidc/start", json={}, headers=ORIGIN)
            assert started.status_code == 200, started.text
    await _principal(role="user", login_name="lodger", mode=mode)
    second = await _a_claimed_tenant()
    await _principal(role="user", tenant_id=second, login_name="their-lodger", mode=mode)
    async with get_sessionmaker()() as session:
        (admin,) = await tenancy.administrators(session)
        _, row = auth_service.new_session_row(
            datetime.now(UTC) - timedelta(days=90), principal_id=admin.id, auth_mode=AuthMode(mode)
        )
        session.add(row)
        await session.commit()
    return linked


async def _named_unbound(state: str, fake: FakeIdp, mode: str) -> uuid.UUID:
    """The instance in `state`, every browser session of `mode`, and the administrator
    the command names, which holds no binding."""
    if state == "alone":
        return await _principal(role="administrator", login_name="admin", mode=mode)
    if state == "beside-a-bound-one":
        await _principal(
            role="administrator", login_name="bound", oidc=(fake.issuer, OWNER_SUB), mode=mode
        )
        return await _principal(role="administrator", login_name="admin", mode=mode)
    await _populated_in_flight(fake, mode)
    if state == "populated":
        await _unbind_everyone()
        async with get_sessionmaker()() as session:
            (admin,) = await tenancy.administrators(session)
        return admin.id
    assert state == "populated-their-administrator"
    async with get_sessionmaker()() as session:
        (second,) = (
            await session.execute(sa_text("SELECT id FROM tenant WHERE NOT is_default"))
        ).scalars()
    return await _principal(
        role="administrator", tenant_id=second, login_name="their-admin", mode=mode
    )


def _own_process(argv: list[str], mode: str, fake: FakeIdp) -> subprocess.CompletedProcess:
    """`python -m app.auth.recovery <argv>` as its own process, as the operator runs it,
    on the settings its environment gives it in `mode`: in oidc mode, the provider `fake`
    stands for."""
    environment = {"AUTH_MODE": mode}
    if mode == "oidc":
        environment |= {
            "OIDC_ISSUER": fake.issuer,
            "OIDC_CLIENT_ID": CLIENT_ID,
            "OIDC_CLIENT_SECRET": CLIENT_SECRET,
            "PUBLIC_BASE_URL": BASE,
            "MCP_OAUTH_SIGNING_KEY": SIGNING_KEY_HEX,
        }
    return subprocess.run(
        [sys.executable, "-m", "app.auth.recovery", *argv],
        cwd=Path(__file__).resolve().parents[1],
        env={**os.environ, **environment},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=120,
    )


@pytest.mark.parametrize("mode", ["local", "oidc"])
@pytest.mark.parametrize("state", NOT_BOUND_STATES)
async def test_a_rebind_naming_an_administrator_with_no_binding_refuses(monkeypatch, state, mode):
    """Each state, in each mode, the unbound administrator named by `--principal`: the
    command exits 1 with the server's sentence alone on standard error, prints nothing,
    never reaches the provider step, and every row of the ten tables in
    `RECOVERY_TABLES` is as it was, whole (#159), and so is every row of every other
    table. Run again as its own process, it says the same, byte for byte, and still
    changes nothing. The sentence is written out here, so it holds nothing of the
    command line but the command's name and nothing of the instance; the principal's id,
    the issuer and the subject are checked for by name too. Before #187 each reported a
    success: it revoked the named administrator's browser sessions, and in the populated
    states purged every MCP grant and pending code too."""
    fake = _provider()
    subject_id = await _named_unbound(state, fake, mode)
    assert (await _principal_row(subject_id)).oidc_subject is None
    handed = _provider_step_recorded(monkeypatch)
    _in_mode(monkeypatch, mode, fake)
    before = await _what_any_recovery_writes()
    everything = await _every_table()
    live = [
        row
        for row in before["session"]
        if f'"principal_id": "{subject_id}"' in row and '"revoked_at": null' in row
    ]
    assert live, "the named administrator has a session to end"
    if state.startswith("populated"):
        assert [table for table in RECOVERY_TABLES if not before[table]] == [], "empty tables"
        assert {GRANT_COLLECTION, CODE_COLLECTION, TRANSACTION_COLLECTION} <= (await _collections())
        held = _tenants_holding(before)
        for table in ("principal", "credential", "membership", "session", "tenant_settings"):
            assert len(held[table] - {None}) == 2, f"{table} holds a row of each tenant"
    argv = ["rebind-oidc", "--principal", str(subject_id)]
    code, out, err = await asyncio.to_thread(_command, argv)
    assert (code, out, err) == (1, "", NOT_BOUND + "\n")
    assert handed == []
    assert await _what_any_recovery_writes() == before
    assert await _every_table() == everything
    run = await asyncio.to_thread(_own_process, argv, mode, fake)
    assert (run.returncode, run.stdout, run.stderr) == (1, b"", NOT_BOUND.encode() + b"\n")
    for said in (err, run.stderr.decode()):
        for held_back in (str(subject_id), fake.issuer, OWNER_SUB, CLIENT_ID):
            assert held_back not in said
    assert await _every_table() == everything


@pytest.mark.parametrize("mode", ["local", "oidc"])
async def test_a_rebind_refused_for_no_binding_leaves_its_caller_nothing_to_commit(mode):
    """The service, called as a caller that catches the refusal and commits what its
    session holds: the refusal is the service's `RecoveryError` in the server's sentence,
    and every table is as it was, so nothing was written, flushed or not, before it was
    raised. The instance is the populated one with the second tenant's administrator
    named, which a claim in local mode leaves as it is."""
    fake = _provider()
    subject_id = await _named_unbound("populated-their-administrator", fake, mode)
    settings = oidc_settings(issuer=fake.issuer) if mode == "oidc" else Settings(auth_mode="local")
    everything = await _every_table()
    async with get_sessionmaker()() as session:
        with pytest.raises(RecoveryError) as refused:
            await oidc.recovery_rebind_oidc(session, settings=settings, principal_id=subject_id)
        await session.commit()
    assert type(refused.value) is RecoveryError
    assert str(refused.value) == NOT_BOUND
    assert await _every_table() == everything


@pytest.mark.parametrize("mode", ["local", "oidc"])
async def test_a_rebind_naming_the_bound_administrator_still_rebinds_it(monkeypatch, mode):
    """The control: the populated instance of the matrix with its administrator still
    bound, named by `--principal`. The command does what it did before #187, and what it
    ends is recorded: the administrator's binding is cleared and its two browser
    sessions revoked (the expired one too), the users' sessions and the personal access
    token are left as they were, the MCP grant and the pending code are purged and,
    after the commit, handed to the provider step (in oidc mode, where their records can
    be read; in local mode the purge has no key to read them with), and the security
    events say each of those, on the host, with the run's counts."""
    fake = _provider()
    linked = await _populated_in_flight(fake, mode)
    handed = _provider_step_recorded(monkeypatch)
    _in_mode(monkeypatch, mode, fake)
    async with get_sessionmaker()() as session:
        (admin,) = await tenancy.administrators(session)
        tenant_id = (await tenancy.caller_for(session, admin.id)).tenant_id
    assert (admin.oidc_issuer, admin.oidc_subject) == (fake.issuer, OWNER_SUB)
    seen = await _events()
    before = await _what_any_recovery_writes()
    code, out, err = await asyncio.to_thread(
        _command, ["rebind-oidc", "--principal", str(admin.id)]
    )
    upstream = 2 if mode == "oidc" else 0
    assert (code, err) == (0, "")
    assert out == (
        f"OIDC binding cleared. 2 session(s) revoked. 1 MCP grant(s) and 1 pending code(s) "
        f"purged, {upstream} revoked at the provider. {REBIND_NEXT[mode]}\n"
    )
    assert [len(purged) for purged in handed] == [upstream]
    row = await _principal_row(admin.id)
    assert (row.oidc_issuer, row.oidc_subject) == (None, None)
    async with get_sessionmaker()() as session:
        sessions = (await session.execute(select(SessionRow))).scalars().all()
    assert sorted((s.principal_id == admin.id, s.revoked_at is not None) for s in sessions) == [
        (False, False),
        (False, False),
        (True, True),
        (True, True),
    ]
    assert not {GRANT_COLLECTION, CODE_COLLECTION} & await _collections()
    after = await _what_any_recovery_writes()
    for table in ("credential", "membership", "personal_access_token", "audit_log"):
        assert after[table] == before[table], table
    for table in ("tenant_settings", "oidc_login"):
        assert after[table] == before[table], table
    host = ("internal", "recovery rebind-oidc", "host")
    written = [row for row in await _events() if row.id not in {r.id for r in seen}]
    assert all((r.principal_kind, r.target, r.client_address) == host for r in written)
    assert sorted((r.event_type, r.detail, r.tenant_id) for r in written) == sorted(
        [
            (audit.SESSIONS_REVOKED, "count=2", tenant_id),
            (
                audit.MCP_GRANT_REVOKED,
                f"client={_audit_reference(linked['client_id'])} ended_by=rebind",
                tenant_id,
            ),
            (audit.OIDC_REBIND, f"principal={admin.id}", tenant_id),
            (
                audit.RECOVERY_RUN,
                "sessions_revoked=2 grants_purged=1 codes_purged=1",
                None,
            ),
        ]
    )


@pytest.mark.parametrize("mode", ["local", "oidc"])
@pytest.mark.parametrize("writer", ["binds", "unbinds"])
async def test_a_rebind_naming_a_principal_reads_its_binding_under_the_write_gate(writer, mode):
    """Rule 18: whether the named principal holds a binding is read under the write
    gate, before the refusal is decided. A writer holding the gate binds the named
    administrator, as a claim's callback binds an unbound one under the gate, or clears
    its binding, as another rebind of it does. The rebind waits behind it having written
    nothing, then reads what the writer committed: it rebinds the administrator the
    writer bound, and refuses the one the writer unbound, writing nothing. Read before
    the gate, it would refuse the first and end the second's sessions."""
    fake = _provider()
    admin_id = await _principal(
        role="administrator",
        login_name="admin",
        oidc=None if writer == "binds" else (fake.issuer, BEFORE_SUB),
        mode=mode,
    )
    settings = oidc_settings(issuer=fake.issuer) if mode == "oidc" else Settings(auth_mode="local")
    before = await _what_any_recovery_writes()
    loop = asyncio.get_running_loop()
    rebinder_pid: asyncio.Future[int] = loop.create_future()

    async def rebind() -> oidc.RebindOutcome:
        async with get_sessionmaker()() as session:
            rebinder_pid.set_result(await _backend_pid(session))
            return await oidc.recovery_rebind_oidc(
                session, settings=settings, principal_id=admin_id
            )

    async with session_scope() as holder:
        await acquire_write_gate(holder)
        holder_pid = await _backend_pid(holder)
        row = await holder.get(PrincipalRecord, admin_id)
        if writer == "binds":
            row.oidc_issuer, row.oidc_subject = fake.issuer, BEFORE_SUB
        else:
            row.oidc_issuer = row.oidc_subject = None
        await holder.flush()
        task = asyncio.create_task(rebind())
        await asyncio.wait_for(asyncio.shield(rebinder_pid), timeout=5)
        for _ in range(400):
            if task.done() or await _parked_behind(holder_pid, rebinder_pid.result()):
                break
            await asyncio.sleep(0.01)
        assert not task.done(), "the rebind ran while the gate was held"
        assert await _parked_behind(holder_pid, rebinder_pid.result())
    if writer == "binds":
        outcome = await asyncio.wait_for(task, timeout=10)
        assert (outcome.sessions_revoked, outcome.grants_purged) == (1, 0)
        assert (await _principal_row(admin_id)).oidc_subject is None
        return
    with pytest.raises(RecoveryError) as refused:
        await asyncio.wait_for(task, timeout=10)
    assert str(refused.value) == NOT_BOUND
    after = await _what_any_recovery_writes()
    assert {table: rows for table, rows in after.items() if table != "principal"} == {
        table: rows for table, rows in before.items() if table != "principal"
    }
    assert (await _principal_row(admin_id)).oidc_subject is None


@pytest.mark.parametrize("mode", ["local", "oidc"])
@pytest.mark.parametrize("named", ["named", "nameless"])
@pytest.mark.parametrize("bound", ["bound", "unbound"])
@pytest.mark.parametrize("role", ["administrator", "user", "none"])
@pytest.mark.parametrize("command", ["reset-password", "rebind-oidc"])
async def test_every_reported_success_leaves_a_way_in(
    monkeypatch, command, role, bound, named, mode
):
    """The sweep: each command that names a principal, against each state a principal
    can be in (administrator, user, no membership; bound and unbound; with a sign-in name
    and a password, and with neither), in each mode, beside an administrator the
    instance was claimed by. A refusal changes no row of `RECOVERY_TABLES`. A success
    leaves the principal able to sign in in the mode the instance is in, or its report
    says what does, and the test does what the report says: a password signs in in
    local mode; a rebind's claim, in oidc mode, binds the subject with the setup token
    the next start prints. `rebind-oidc` naming a principal that holds no binding refuses
    (#187): there is no binding to clear.
    `list-principals`, `revoke-sessions` and `prune-audit` name no principal."""
    fake = _provider()
    await claim_principal(login_name=None, oidc=(fake.issuer, OWNER_SUB))
    subject_id = await _principal(
        role=role,
        login_name=SUBJECT if named == "named" else None,
        oidc=(fake.issuer, BEFORE_SUB) if bound == "bound" else None,
        mode=mode,
    )
    name = SUBJECT if named == "named" else NEW
    argv = [command, "--principal", str(subject_id)]
    if command == "reset-password":
        argv += ["--login-name", name, "--password-stdin"]
    _in_mode(monkeypatch, mode, fake)
    before = await _what_any_recovery_writes()
    code, out, err = await asyncio.to_thread(_command, argv)
    if role == "none" or (command == "rebind-oidc" and role == "user"):
        refusal = NO_MEMBERSHIP if command == "reset-password" else NOT_AN_ADMINISTRATOR
        assert (code, out, err) == (1, "", refusal + "\n")
        assert await _what_any_recovery_writes() == before
        return
    if command == "rebind-oidc" and bound == "unbound":
        # No binding to clear (#187).
        assert (code, out, err) == (1, "", NOT_BOUND + "\n")
        assert await _what_any_recovery_writes() == before
        return
    if command == "reset-password":
        assert (code, out, err) == (
            0,
            f"Password reset. 1 session(s) revoked. {RESET_NEXT[mode]}\n",
            "",
        )
        # In oidc mode this start is the switch the report names.
        async with _local_start() as (_, client):
            assert await _password_sign_in(client, name) == 200
        return
    assert (code, out, err) == (0, REBIND_DONE.format(sessions=1, next=REBIND_NEXT[mode]), "")
    if mode == "local":
        if named == "nameless":
            # The report's way to a password, as it gives it.
            argv = ["reset-password", "--principal", str(subject_id), "--login-name", NEW]
            assert (await asyncio.to_thread(_command, [*argv, "--password-stdin"]))[0] == 0
        async with _local_start() as (_, client):
            assert await _password_sign_in(client, name) == 200
    # The claim either report names: in oidc mode now, and in local mode once AUTH_MODE
    # is oidc.
    async with _oidc_start(fake) as (live, _):
        assert _printed_a_setup_token(live)
        assert await _claim_as(fake, live, AFTER_SUB) is None
    assert (await _principal_row(subject_id)).oidc_subject == AFTER_SUB


# --- the command's parser refuses in the server's sentences (#119) --------------------
#
# argparse's own refusals quote what was typed: an unknown command, an unknown option, an
# extra argument, a value given to a flag that takes none, a value its type could not
# read. Each row runs the command as the operator does, as a real process, with a
# placeholder credential typed where a password could be pasted by mistake, and asserts
# the exit status, that nothing is printed, and every byte written to standard error:
# the usage line of the parser that refused, unchanged from `main`, and the sentence.

PROG = "python -m app.auth.recovery"
#: A placeholder credential, typed wherever the operator might paste one by mistake.
TYPED = "placeholder-secret-typed-here"
#: The command's five commands, written out.
COMMANDS = ["list-principals", "reset-password", "revoke-sessions", "prune-audit", "rebind-oidc"]
#: Each parser's `--help` on `main` at `c8e56ee`, byte for byte, at 80 columns.
HELP = Path(__file__).parent / "fixtures" / "recovery_help"

#: The parser's sentences, written out: never read from the code under test.
NO_COMMAND = "name a command (the usage line lists them)"
UNKNOWN_COMMAND = "that is not one of this program's commands (the usage line lists them)"
UNKNOWN_OPTION = "an option this command does not have was given (--help lists its options)"
EXTRA_ARGUMENT = "an argument this command does not take was given (--help lists what it takes)"
TAKES_NO_VALUE = "argument -h/--help: takes no value"
NOT_DAYS = "argument --older-than-days: not a whole number of days"
DAYS_OUT_OF_RANGE = (
    "argument --older-than-days: must be at least 1, and no more days than the calendar goes back"
)
NOT_A_PRINCIPAL_ID = "argument --principal: not a principal id (`list-principals` shows them)"


def _expects_a_value(flag: str) -> str:
    return f"argument {flag}: expected one argument"


#: (row, the command line, the parser that refuses it: "" for the command's own, else the
#: command's, and the sentence). The five shapes #119 names are the unknown command, the
#: unknown option, the extra argument, the value on a flag that takes none, and the value
#: a type could not read; each occurs on every command it can.
PARSER_ROWS: list[tuple[str, list[str], str, str]] = [
    ("no-command", [], "", NO_COMMAND),
    ("unknown-command", [TYPED], "", UNKNOWN_COMMAND),
    ("unknown-command-before-a-command", [TYPED, "list-principals"], "", UNKNOWN_COMMAND),
    ("top-unknown-option", [f"--{TYPED}", "list-principals"], "", UNKNOWN_OPTION),
    ("top-unknown-option-alone", [f"--{TYPED}"], "", NO_COMMAND),
    ("top-help-abbreviated", ["--he", "list-principals"], "", UNKNOWN_OPTION),
    ("top-help-value", [f"--help={TYPED}"], "", TAKES_NO_VALUE),
    ("top-help-dash-value", [f"-h={TYPED}"], "", TAKES_NO_VALUE),
    *[
        row
        for command in COMMANDS
        for row in (
            (f"{command}-unknown-option", [command, f"--{TYPED}"], "", UNKNOWN_OPTION),
            (
                f"{command}-unknown-option-value",
                [command, f"--{TYPED}={TYPED}"],
                "",
                UNKNOWN_OPTION,
            ),
            (f"{command}-unknown-short-option", [command, f"-{TYPED}"], "", UNKNOWN_OPTION),
            (f"{command}-help-abbreviated", [command, "--he"], "", UNKNOWN_OPTION),
            (f"{command}-extra-argument", [command, TYPED], "", EXTRA_ARGUMENT),
            (f"{command}-extra-after-dashes", [command, "--", TYPED], "", EXTRA_ARGUMENT),
            (f"{command}-extra-and-option", [command, TYPED, f"--{TYPED}"], "", UNKNOWN_OPTION),
            (f"{command}-help-value", [command, f"--help={TYPED}"], command, TAKES_NO_VALUE),
            (f"{command}-help-dash-value", [command, f"-h={TYPED}"], command, TAKES_NO_VALUE),
        )
    ],
    (
        "reset-password-flag-value",
        ["reset-password", f"--password-stdin={TYPED}"],
        "reset-password",
        "argument --password-stdin: takes no value",
    ),
    (
        "reset-password-flag-abbreviated",
        ["reset-password", "--password", TYPED],
        "",
        UNKNOWN_OPTION,
    ),
    *[
        row
        for command in ("reset-password", "rebind-oidc")
        for row in (
            (
                f"{command}-principal-not-an-id",
                [command, "--principal", TYPED],
                command,
                NOT_A_PRINCIPAL_ID,
            ),
            (
                f"{command}-principal-joined",
                [command, f"--principal={TYPED}"],
                command,
                NOT_A_PRINCIPAL_ID,
            ),
            (f"{command}-principal-abbreviated", [command, "--princ", TYPED], "", UNKNOWN_OPTION),
            (
                f"{command}-principal-missing",
                [command, "--principal"],
                command,
                _expects_a_value("--principal"),
            ),
        )
    ],
    *[
        (
            f"reset-password-{flag[2:]}-missing",
            ["reset-password", flag],
            "reset-password",
            _expects_a_value(flag),
        )
        for flag in ("--login-name", "--reference-currency")
    ],
    (
        "reset-password-login-name-option-like",
        ["reset-password", "--login-name", f"-{TYPED}"],
        "reset-password",
        _expects_a_value("--login-name"),
    ),
    (
        "prune-audit-days-not-a-number",
        ["prune-audit", "--older-than-days", TYPED],
        "prune-audit",
        NOT_DAYS,
    ),
    (
        "prune-audit-days-joined",
        ["prune-audit", f"--older-than-days={TYPED}"],
        "prune-audit",
        NOT_DAYS,
    ),
    # Nothing written, and whitespace alone (#153): no count, so none is assumed.
    ("prune-audit-days-empty", ["prune-audit", "--older-than-days="], "prune-audit", NOT_DAYS),
    (
        "prune-audit-days-whitespace",
        ["prune-audit", "--older-than-days", " \t "],
        "prune-audit",
        NOT_DAYS,
    ),
    # Digits past `int()`'s limit: a count the grammar reads and the range refuses
    # (#211), where `int()`'s refusal was translated before.
    (
        "prune-audit-days-past-int-digits",
        ["prune-audit", "--older-than-days", "9" * 5000],
        "prune-audit",
        DAYS_OUT_OF_RANGE,
    ),
    # #211: a count is ASCII digits between ASCII whitespace, as AUDIT_RETENTION_DAYS's
    # is; `int()` read each of these as 30. `tests/test_settings_errors.py` holds the
    # grammar's whole table; these are the process the operator runs.
    *[
        (
            f"prune-audit-days-{row}",
            ["prune-audit", "--older-than-days", text],
            "prune-audit",
            NOT_DAYS,
        )
        for row, text in (
            ("plus", "+30"),
            ("underscore", "3_0"),
            ("fullwidth", "\uff13\uff10"),
            ("no-break-space", "\u00a030"),
        )
    ],
    (
        "prune-audit-days-point-zero",
        ["prune-audit", "--older-than-days=30.0"],
        "prune-audit",
        NOT_DAYS,
    ),
    (
        "prune-audit-days-zero",
        ["prune-audit", "--older-than-days", "0"],
        "prune-audit",
        DAYS_OUT_OF_RANGE,
    ),
    # A sign is no ASCII digit (#211): the floor's refusal until then.
    (
        "prune-audit-days-negative",
        ["prune-audit", "--older-than-days", "-1"],
        "prune-audit",
        NOT_DAYS,
    ),
    # Zero as written with leading zeros is zero, and the floor refuses it (#211).
    (
        "prune-audit-days-zeros",
        ["prune-audit", "--older-than-days", "000"],
        "prune-audit",
        DAYS_OUT_OF_RANGE,
    ),
    (
        "prune-audit-days-past-the-calendar",
        ["prune-audit", "--older-than-days", "800000"],
        "prune-audit",
        DAYS_OUT_OF_RANGE,
    ),
    (
        "prune-audit-days-past-timedelta",
        ["prune-audit", "--older-than-days", "1500000000"],
        "prune-audit",
        DAYS_OUT_OF_RANGE,
    ),
    ("prune-audit-days-abbreviated", ["prune-audit", "--older-than", TYPED], "", UNKNOWN_OPTION),
    (
        "prune-audit-days-missing",
        ["prune-audit", "--older-than-days"],
        "prune-audit",
        _expects_a_value("--older-than-days"),
    ),
]


def _process(argv: list[str]) -> tuple[int, str, str]:
    """`python -m app.auth.recovery <argv>` as its own process, nothing on its standard
    input, at 80 columns: its exit status, standard output and standard error."""
    run = subprocess.run(
        [sys.executable, "-m", "app.auth.recovery", *argv],
        cwd=Path(__file__).resolve().parents[1],
        env={**os.environ, "COLUMNS": "80"},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=120,
    )
    return run.returncode, run.stdout.decode(), run.stderr.decode()


def _help(speaker: str) -> str:
    return (HELP / f"{speaker or 'top'}.txt").read_text()


def _usage(speaker: str) -> str:
    """A parser's usage line: its `--help` up to the first blank line."""
    return _help(speaker).split("\n\n", 1)[0] + "\n"


@pytest.mark.parametrize(
    ("argv", "speaker", "said"),
    [pytest.param(argv, speaker, said, id=row) for row, argv, speaker, said in PARSER_ROWS],
)
def test_the_parser_refuses_in_the_servers_sentences(argv, speaker, said):
    """Each refusal is the refusing parser's usage line, unchanged, and one of the
    server's sentences, which names an option only as the parser declared it and holds
    nothing typed; the exit status is argparse's 2 (#119)."""
    code, out, err = _process(argv)
    prog = f"{PROG} {speaker}" if speaker else PROG
    assert (code, out, err) == (2, "", f"{_usage(speaker)}{prog}: error: {said}\n")
    assert TYPED not in out + err


@pytest.mark.parametrize("speaker", ["", *COMMANDS])
def test_the_parsers_help_and_usage_are_unchanged(speaker):
    """`--help` of the command and of each of its commands is byte for byte what it was
    on `main`, so each refusal's usage line is too."""
    assert _process([speaker, "--help"] if speaker else ["--help"]) == (0, _help(speaker), "")


#: Every message argparse can build, by its template's first literal, as the 3.12
#: releases in `CHECKED_AGAINST` build them, and what becomes of it here: the rows that
#: drive it, or why this parser never raises it. A template the running argparse can
#: build and no row holds fails the check below, so a new Python cannot add a refusal
#: nobody has looked at (#119). A row the running argparse cannot build fails it too,
#: unless `SINCE` names a later release as the first to build it (#158).
_NOT_A_REFUSAL = "help text, or the frame every refusal is written in"
_BUILT = "raised while a parser is built, never by a command line"
ARGPARSE_TEMPLATES: dict[str, tuple[str, ...] | str] = {
    "usage: ": _NOT_A_REFUSAL,
    "%(heading)s:": _NOT_A_REFUSAL,
    " (default: %(default)s)": _NOT_A_REFUSAL,
    "options": _NOT_A_REFUSAL,
    "positional arguments": _NOT_A_REFUSAL,
    "subcommands": _NOT_A_REFUSAL,
    "show this help message and exit": _NOT_A_REFUSAL,
    "show program's version number and exit": _NOT_A_REFUSAL,
    "%(prog)s: error: %(message)s\n": _NOT_A_REFUSAL,
    "argument %(argument_name)s: %(message)s": _NOT_A_REFUSAL,
    ".__call__() not defined": _BUILT,
    "'required' is an invalid argument for positionals": _BUILT,
    "cannot have multiple subparser arguments": _BUILT,
    "cannot merge actions - two groups are named %r": _BUILT,
    "conflicting option string: %s": _BUILT,
    "conflicting subparser alias: %s": _BUILT,
    "conflicting subparser: %s": _BUILT,
    "dest= is required for options like %r": _BUILT,
    "invalid conflict_resolution value: %r": _BUILT,
    "invalid option string %(option)r: ": _BUILT,
    "mutually exclusive arguments must be optional": _BUILT,
    "can't open '%(filename)s': %(error)s": "no argument is a FileType",
    'argument "-" with mode %r': "no argument is a FileType",
    "%r is not callable": "each type is a function",
    "ambiguous option: %(option)s could match %(matches)s": (
        "abbreviations are off, and -h is each parser's only short option"
    ),
    "expected %s argument": "every option takes exactly one value or none",
    "expected at least one argument": "every option takes exactly one value or none",
    "expected at most one argument": "every option takes exactly one value or none",
    "not allowed with argument %s": "no mutually exclusive group",
    "one of the arguments %s is required": "no mutually exclusive group",
    "unexpected option string: %s": "argparse's own 'shouldn't ever get here'",
    "unknown parser %(parser_name)r (choices: %(choices)s)": (
        "the command is checked against the choices first"
    ),
    "invalid %(type)s value: %(value)r": "each type refuses in a sentence of its own",
    "the following arguments are required: %s": ("no-command", "top-unknown-option-alone"),
    "invalid choice: %(value)r (choose from %(choices)s)": (
        "unknown-command",
        "unknown-command-before-a-command",
    ),
    "unrecognized arguments: %s": (
        "top-unknown-option",
        *(f"{c}-unknown-option" for c in COMMANDS),
        *(f"{c}-extra-argument" for c in COMMANDS),
    ),
    "ignored explicit argument %r": (
        "top-help-value",
        "top-help-dash-value",
        "reset-password-flag-value",
        *(f"{c}-help-value" for c in COMMANDS),
    ),
    "expected one argument": (
        "reset-password-principal-missing",
        "reset-password-login-name-missing",
        "prune-audit-days-missing",
    ),
}
#: How argparse names each argument the command declares, written out.
DECLARED_NAMES = [
    "-h/--help",
    "command",
    "--login-name",
    "--reference-currency",
    "--principal",
    "--password-stdin",
    "--older-than-days",
]


#: The Python releases whose argparse source the table was read against (#158).
CHECKED_AGAINST = "3.12.0 to 3.12.16"
#: The rows not every release in `CHECKED_AGAINST` builds, each with the first release
#: whose argparse passes its literal to `_()`. Each is help text: every one of these
#: releases builds the same refusals.
SINCE: dict[str, tuple[int, int, int]] = {
    " (default: %(default)s)": (3, 12, 3),
    "%(heading)s:": (3, 12, 3),
    "show program's version number and exit": (3, 12, 3),
    "subcommands": (3, 12, 7),
}
#: The rows each release's argparse cannot build, measured from its source, for the
#: first and last release of each set (#158). Written out, never read from `SINCE`.
_HELP_SINCE_3_12_3 = (
    " (default: %(default)s)",
    "%(heading)s:",
    "show program's version number and exit",
)
LACKS: dict[tuple[int, int, int], tuple[str, ...]] = {
    (3, 12, 0): (*_HELP_SINCE_3_12_3, "subcommands"),
    (3, 12, 2): (*_HELP_SINCE_3_12_3, "subcommands"),
    (3, 12, 3): ("subcommands",),
    (3, 12, 6): ("subcommands",),
    (3, 12, 7): (),
    (3, 12, 16): (),
}


def _argparse_templates() -> set[str]:
    """The first literal of each string argparse passes to `_()` or `ngettext()`."""
    source = inspect.getsource(argparse)
    literal = r"""'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*\""""
    return {
        ast.literal_eval(found)
        for found in re.findall(rf"\b(?:_|ngettext)\(\s*({literal})", source)
    }


def _unlooked_at(built: set[str], release: tuple[int, int, int]) -> list[str]:
    """What the table misses of an argparse that builds `built` on Python `release`, one
    sentence for each: a template no row holds, and a row it cannot build that no later
    release is named as adding. Empty when the table holds that argparse."""
    python = "Python " + ".".join(map(str, release))
    said = [
        f"argparse on {python} can build {template!r}, which no row of the table holds "
        f"(it was read against {CHECKED_AGAINST})"
        for template in sorted(built - set(ARGPARSE_TEMPLATES))
    ]
    return said + [
        f"argparse on {python} cannot build {template!r}, which the table holds and "
        f"names no later release as adding"
        for template in sorted(set(ARGPARSE_TEMPLATES) - built)
        if not (template in SINCE and release < SINCE[template])
    ]


def test_every_refusal_argparse_can_raise_the_parser_has_looked_at():
    """The table above holds every message the running argparse can build, and each
    refusal is either driven by a row or never raised by this parser, with the reason
    (#119). A row it cannot build is one a later release added (#158)."""
    assert set(SINCE) <= set(ARGPARSE_TEMPLATES)
    assert _unlooked_at(_argparse_templates(), sys.version_info[:3]) == []
    rows = {row for row, *_ in PARSER_ROWS}
    for template, fate in ARGPARSE_TEMPLATES.items():
        if isinstance(fate, tuple):
            assert fate and set(fate) <= rows, template


_RELEASES = [pytest.param(r, lacks, id=".".join(map(str, r))) for r, lacks in LACKS.items()]
#: A template no argparse builds, put where a later Python could add one.
_UNSEEN = "a refusal nobody has looked at: %r"
#: A refusal every release builds.
_CALLABLE = ("%r is not callable",)


@pytest.mark.parametrize(("release", "lacks"), _RELEASES)
def test_the_table_holds_each_release_it_was_read_against(release, lacks):
    """On whichever Python runs the suite, the check holds the argparse each release
    builds: it misses nothing of it, and refuses a template no row holds (#158)."""
    built = set(ARGPARSE_TEMPLATES) - set(lacks)
    assert _unlooked_at(built, release) == []
    assert _unlooked_at(built | {_UNSEEN}, release) == [
        f"argparse on Python {'.'.join(map(str, release))} can build {_UNSEEN!r}, which "
        f"no row of the table holds (it was read against {CHECKED_AGAINST})"
    ]


@pytest.mark.parametrize(
    ("release", "lacks", "refused"),
    [
        pytest.param((3, 12, 3), LACKS[(3, 12, 2)], _HELP_SINCE_3_12_3, id="3.12.2-as-3.12.3"),
        pytest.param((3, 12, 7), LACKS[(3, 12, 6)], ("subcommands",), id="3.12.6-as-3.12.7"),
        pytest.param((3, 13, 0), ("subcommands",), ("subcommands",), id="dropped-by-3.13.0"),
        pytest.param((3, 12, 16), _CALLABLE, _CALLABLE, id="refusal-on-3.12.16"),
        pytest.param((3, 12, 0), _CALLABLE, _CALLABLE, id="refusal-on-3.12.0"),
    ],
)
def test_a_row_a_release_cannot_build_is_refused_unless_a_later_one_added_it(
    release, lacks, refused
):
    """A row an argparse cannot build passes only on a release older than the one
    `SINCE` names: an older argparse given a later release's number, a template a later
    Python drops, and a refusal no release lacks are each refused, by name (#158)."""
    assert _unlooked_at(set(ARGPARSE_TEMPLATES) - set(lacks), release) == [
        f"argparse on Python {'.'.join(map(str, release))} cannot build {template!r}, "
        f"which the table holds and names no later release as adding"
        for template in sorted(refused)
    ]


def _filled(template: str) -> str:
    """A template with the placeholder in every place argparse puts what it was given."""
    return re.sub(r"%(?:\([a-z_]+\))?[rs]", TYPED, template)


def test_the_parser_writes_nothing_of_any_message_argparse_hands_it():
    """Whatever argparse hands the parser's `error`, any refusal it can build with the
    placeholder in each of its places, alone or as an argument's under each name the
    command declares, what the parser writes holds no placeholder and it exits 2: a
    refusal no row reaches, and one a later argparse adds, falls to a sentence too."""
    refusals = [
        _filled(t)
        for t, fate in ARGPARSE_TEMPLATES.items()
        if fate is not _NOT_A_REFUSAL and fate is not _BUILT
    ]
    assert len(refusals) == 17
    parser = recovery.build_parser()
    (commands,) = (a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    for refusing in (parser, *commands.choices.values()):
        for message in refusals + [f"argument {n}: {m}" for n in DECLARED_NAMES for m in refusals]:
            err = io.StringIO()
            with contextlib.redirect_stderr(err), pytest.raises(SystemExit) as stopped:
                refusing.error(message)
            assert stopped.value.code == 2
            assert TYPED not in err.getvalue(), message


# --- what an accepted `prune-audit --older-than-days` becomes (#153) -------------------
#
# #119's rows drive every value the parser refuses; these drive the values it accepts.
# Each is read on a pinned clock and carried through `_prune_audit` to the database: only
# the rows strictly before the cutoff go, the row at the cutoff and the later ones stay,
# the prune's own row records the cutoff, and the report names the count. The clocks are
# `app.config`'s, which `_days`'s predicate reads (#201), and `recovery`'s, which
# `_prune_audit` counts back from, pinned together in three states (#154's), so the
# calendar's bound is a number the test writes out, never one it hopes for.

#: (label, the instant both clocks are pinned to, the most days the calendar goes
#: back from it), the days written out as `date.toordinal() - 1` gives them. The first and
#: the last microsecond of a day go back as far, to the calendar's first day; a year on
#: goes a year further.
PRUNE_CLOCKS = [
    ("midnight", datetime(2026, 12, 13, tzinfo=UTC), 739962),
    ("last-microsecond", datetime(2026, 12, 13, 23, 59, 59, 999999, tzinfo=UTC), 739962),
    ("a-year-on", datetime(2027, 12, 13, tzinfo=UTC), 740327),
]
#: (row, what follows `prune-audit` on the command line, the count it becomes), written
#: out: the flag left off is the default, 180.
ACCEPTED_DAYS = [
    ("omitted", [], 180),
    ("one", ["--older-than-days", "1"], 1),
    ("the-default-written", ["--older-than-days", "180"], 180),
    ("ten-years", ["--older-than-days", "3650"], 3650),
    ("joined", ["--older-than-days=30"], 30),
    ("leading-zeros", ["--older-than-days", "0030"], 30),
    ("between-whitespace", ["--older-than-days", " 30\t"], 30),
]
#: The rows a prune is held against, by when each occurred: a microsecond before the
#: cutoff, at it, a microsecond after it, and at the pinned instant.
BEFORE, AT_CUTOFF, AFTER, AT_NOW = "test.before", "test.at_cutoff", "test.after", "test.now"


def _pin_recovery_clock(monkeypatch, instant: datetime) -> None:
    """The command's two clocks read `instant`: `app.config`'s, by which `_days` judges
    the count (`counts_back_from_now`, #201), and `app.auth.recovery`'s, from which
    `_prune_audit` counts back. Each is read, so neither pin is idle."""

    class Pinned(datetime):
        @classmethod
        def now(cls, tz=None):
            return instant if tz is None else instant.astimezone(tz)

    monkeypatch.setattr(config, "datetime", Pinned)
    monkeypatch.setattr(recovery, "datetime", Pinned)


def _prune_clocks():
    return pytest.mark.parametrize(
        ("instant", "bound"),
        [pytest.param(instant, bound, id=label) for label, instant, bound in PRUNE_CLOCKS],
    )


def _accepted_days():
    return pytest.mark.parametrize(
        ("after_command", "days"),
        [pytest.param(given, days, id=row) for row, given, days in ACCEPTED_DAYS],
    )


async def _seed_around(cutoff: datetime, instant: datetime) -> list[str]:
    """A security event at each of `BEFORE`, `AT_CUTOFF`, `AFTER` and `AT_NOW`, but
    `BEFORE` where the calendar has no microsecond before the cutoff: the event types
    seeded, in the order they occurred."""
    rows = [(AT_CUTOFF, cutoff), (AFTER, cutoff + timedelta(microseconds=1)), (AT_NOW, instant)]
    with contextlib.suppress(OverflowError):
        rows.insert(0, (BEFORE, cutoff - timedelta(microseconds=1)))
    async with get_sessionmaker()() as session:
        session.add_all(SecurityEvent(event_type=kind, occurred_at=at) for kind, at in rows)
        await session.commit()
    return [kind for kind, _ in rows]


async def _security_events() -> list[tuple[str, datetime, str | None]]:
    """Every security event: its type, when it occurred and its detail, oldest first,
    the prune's own row last whatever its time. asyncpg writes the calendar's first
    microsecond, `datetime(1, 1, 1, tzinfo=UTC)`, as Postgres's `-infinity` and reads
    that back as a naive `datetime.min`: read here as the instant it was written."""
    async with get_sessionmaker()() as session:
        rows = (await session.execute(select(SecurityEvent))).scalars()
        events = [
            (
                row.event_type,
                row.occurred_at.replace(tzinfo=UTC)
                if row.occurred_at == datetime.min
                else row.occurred_at,
                row.detail,
            )
            for row in rows
        ]
    return sorted(events, key=lambda e: (e[0] == audit.AUDIT_PRUNED, e[1]))


def _days_parsed(after_command: list[str]) -> int:
    return recovery.build_parser().parse_args(["prune-audit", *after_command]).older_than_days


@_prune_clocks()
@_accepted_days()
def test_an_accepted_older_than_days_is_the_count_written(
    monkeypatch, after_command, days, instant, bound
):
    """Each accepted value parses as the count it writes, on each state of the clock."""
    _pin_recovery_clock(monkeypatch, instant)
    assert _days_parsed(after_command) == days


@_prune_clocks()
@_accepted_days()
async def test_an_accepted_older_than_days_prunes_only_what_is_before_its_cutoff(
    monkeypatch, after_command, days, instant, bound
):
    """The command, run as the operator runs it, deletes the one row before the cutoff
    `days` back from the pinned instant, keeps the row at the cutoff and the later ones,
    records the cutoff in its own row and names the count in its report."""
    _pin_recovery_clock(monkeypatch, instant)
    await _prunes_only_what_is_before(instant - timedelta(days=days), instant, after_command, days)


async def _prunes_only_what_is_before(
    cutoff: datetime, instant: datetime, after_command: list[str], days: int
) -> None:
    """`prune-audit`, run as the operator runs it with `after_command`, deletes the one row
    before `cutoff`, keeps the row at it and the later ones, records `cutoff` in its own
    row and names `days` in its report."""
    assert await _seed_around(cutoff, instant) == [BEFORE, AT_CUTOFF, AFTER, AT_NOW]
    code, out, err = await asyncio.to_thread(_command, ["prune-audit", *after_command])
    assert (code, out, err) == (0, f"Deleted 1 audit event(s) older than {days} days.\n", "")
    events = await _security_events()
    assert [(kind, at) for kind, at, _ in events[:-1]] == [
        (AT_CUTOFF, cutoff),
        (AFTER, cutoff + timedelta(microseconds=1)),
        (AT_NOW, instant),
    ]
    assert (events[-1][0], events[-1][2]) == (
        audit.AUDIT_PRUNED,
        f"deleted=1 before={cutoff.isoformat()}",
    )


@_local_date_clocks()
@_accepted_days()
async def test_prune_audit_counts_back_on_the_utc_clock(
    monkeypatch, after_command, days, instant, hours_ahead
):
    """#212: on a clock whose local date is a day behind UTC's or a day ahead, `app.config`'s
    and `app.auth.recovery`'s alike, each accepted count prunes what is before the cutoff
    that many days back from the instant in UTC, and the prune's own row records that
    cutoff, in UTC (`test_settings_errors.py` holds the retention pass the same way)."""
    _pin_a_local_date(monkeypatch, (config, recovery), instant, hours_ahead)
    await _prunes_only_what_is_before(instant - timedelta(days=days), instant, after_command, days)


#: The cutoff each clock's bound counts back to, written out, and how many seeded rows
#: occurred before it: the calendar's first day, at the time of day the clock reads. A
#: cutoff at the calendar's first microsecond has no microsecond before it.
BOUND_CUTOFFS = {
    "midnight": ("0001-01-01T00:00:00+00:00", 0),
    "last-microsecond": ("0001-01-01T23:59:59.999999+00:00", 1),
    "a-year-on": ("0001-01-01T00:00:00+00:00", 0),
}


@_prune_clocks()
async def test_older_than_days_at_the_calendars_bound_prunes_and_the_next_day_is_refused(
    monkeypatch, instant, bound
):
    """The most days the calendar goes back from the pinned instant parses as itself and
    prunes back to the calendar's first day; one more is refused by `_days`'s bound, in
    its sentence, before anything is read or written."""
    _pin_recovery_clock(monkeypatch, instant)
    monkeypatch.setenv("COLUMNS", "80")
    (label,) = (label for label, at, _ in PRUNE_CLOCKS if at == instant)
    assert _days_parsed(["--older-than-days", str(bound)]) == bound
    written, before = BOUND_CUTOFFS[label]
    cutoff = datetime.fromisoformat(written)
    seeded = await _seed_around(cutoff, instant)
    assert seeded == [BEFORE][:before] + [AT_CUTOFF, AFTER, AT_NOW]

    refused = await asyncio.to_thread(_command, ["prune-audit", f"--older-than-days={bound + 1}"])
    assert refused == (
        2,
        "",
        f"{_usage('prune-audit')}{PROG} prune-audit: error: {DAYS_OUT_OF_RANGE}\n",
    )
    assert [kind for kind, _, _ in await _security_events()] == seeded

    argv = ["prune-audit", "--older-than-days", str(bound)]
    code, out, err = await asyncio.to_thread(_command, argv)
    assert (code, out, err) == (
        0,
        f"Deleted {before} audit event(s) older than {bound} days.\n",
        "",
    )
    events = await _security_events()
    assert [kind for kind, _, _ in events] == [AT_CUTOFF, AFTER, AT_NOW, audit.AUDIT_PRUNED]
    assert events[0][1] == cutoff
    assert events[-1][2] == f"deleted={before} before={written}"


# --- reset-password and a name typed otherwise than it is stored (#118) ----------------

#: The names this block's principals sign in with. Each holds a `k`, which the Kelvin
#: sign (U+212A) lower-cases to: a character the stored form folds.
KEEPER, KESTREL, LOCKSMITH = "keeper", "kestrel", "locksmith"

#: How the operator types a name: its stored form changed one way each.
TYPINGS = {
    "capitals": str.upper,
    "whitespace": lambda name: f"  {name}\t",
    "kelvin": lambda name: name.replace("k", "K"),
}

#: (the instance before the command, `--principal` given, the name `--login-name` types
#: otherwise, what the command does): a name is the one the principal it acts on ends
#: with, beside the password; a sentence is the refusal. The first administrator is bound
#: at the provider, signing in as KEEPER ("named") or with no sign-in name ("nameless"),
#: and a user signs in as LOCKSMITH, the name another principal holds. "unclaimed" has
#: no principal, and the command claims it.
STORED_FORM_ROWS = {
    "own-name": ("named", False, KEEPER, KEEPER),
    "own-name-and-principal": ("named", True, KEEPER, KEEPER),
    "new-name": ("nameless", True, KESTREL, KESTREL),
    "held-name": ("nameless", True, LOCKSMITH, LOGIN_NAME_HELD),
    "first-claim": ("unclaimed", False, KEEPER, KEEPER),
}


@pytest.mark.parametrize("mode", ["local", "oidc"])
@pytest.mark.parametrize("typing", list(TYPINGS))
@pytest.mark.parametrize("row", list(STORED_FORM_ROWS))
async def test_reset_password_reads_a_name_typed_otherwise_in_its_stored_form(row, typing, mode):
    """`reset-password --login-name` typed in capitals, between spaces and a tab, or
    with a character the stored form folds: the command, as the operator runs it, reads
    the name in its stored form wherever it uses it. It finds the principal that signs
    in with it, keeps a principal's own name, gives a new one stored as it is stored,
    claims an instance under it, and refuses a name another principal holds in the
    server's sentence, writing nothing. Then started in local mode the password signs
    in with the stored name, or is refused; in oidc mode the password route does not
    exist and the provider still signs the administrator in (#118)."""
    state, principal, name, expected = STORED_FORM_ROWS[row]
    typed = TYPINGS[typing](name)
    assert typed != name and typed.strip().lower() == name
    fake = _provider()
    argv = ["reset-password", "--login-name", typed, "--password-stdin"]
    if state == "unclaimed":
        argv += ["--reference-currency", "AUD"]
    else:
        first_id, _ = await claim_principal(
            login_name=KEEPER if state == "named" else None, oidc=(fake.issuer, OWNER_SUB)
        )
        await claim_principal(login_name=LOCKSMITH, role=Role.USER)
        if principal:
            argv += ["--principal", str(first_id)]
    before = await _what_recovery_writes()
    code, out, err = await asyncio.to_thread(_command, argv)
    if expected == LOGIN_NAME_HELD:
        assert (code, out, err) == (1, "", LOGIN_NAME_HELD + "\n")
        assert await _what_recovery_writes() == before
    else:
        assert (code, out, err) == (0, RESET_DONE.format(revoked=0), "")
        async with get_sessionmaker()() as session:
            (acted_on,) = await tenancy.administrators(session)
            credential = (
                await session.execute(
                    select(Credential).where(Credential.principal_id == acted_on.id)
                )
            ).scalar_one()
        assert acted_on.login_name == expected
        assert credentials.verify_password(credential.secret_hash, PASSWORD)
        after = await _what_recovery_writes()
        names = sorted(login_name for _, login_name, _ in after["principals"])
        assert names == ([expected] if state == "unclaimed" else sorted([expected, LOCKSMITH]))
        if state != "unclaimed":
            assert acted_on.id == first_id
            assert [c for c in after["credentials"] if c[0] != str(first_id)] == before[
                "credentials"
            ]
    if mode == "local":
        async with _local_start() as (_, client):
            assert await _password_sign_in(client, name) == (
                403 if expected == LOGIN_NAME_HELD else 200
            )
    else:
        async with _oidc_start(fake) as (live, client):
            assert await _password_sign_in(client, name) == 404
            if state != "unclaimed":
                error, signed_in = await _provider_sign_in(fake, live)
                assert error is None and signed_in


async def test_a_start_in_local_mode_unlinks_every_mcp_client_for_good(
    claimed_through_the_provider,
):
    """Templates: a start in local mode unlinks every MCP client, since local mode
    links none; switched back to oidc, the administrator is still bound and each client
    must link again; the tokens the provider issued behind them are not revoked at the
    provider. On `main` the grant was kept in the store, refused in local mode, and
    worked again after the switch back with nobody signing in (#101). In local mode
    there is no proxy to refuse it on its use, and back in oidc mode at the same issuer
    nothing about it is foreign: the local start's purge is what ends it. The browser
    session the switch to local signed out stays signed out. A code nobody exchanged and
    a consent transaction in flight go with the grants."""
    fake, cookie, pat, linked = claimed_through_the_provider
    async with _oidc_start(fake) as (_, client):
        await _pending_code_and_transaction(client, fake)
    seen = await _events()
    async with _local_start() as (_, client):
        assert await _mcp_reaches(client, linked["body"]["access_token"]) == 401
        assert await _bearer_reaches(client, pat) == (200, 200)
    assert not (set(GRANT_COLLECTIONS) | {TRANSACTION_COLLECTION}) & await _collections()
    # The mode's sweep first, as the switch always signed the other mode's session out
    # (upstream #191), then the binding's; each transaction's rows sorted (`_events_since`).
    [mode, revoked, changed, (kind, target, detail)] = await _events_since(seen)
    assert (revoked[0], mode[0]) == (audit.SESSIONS_REVOKED, audit.AUTH_MODE_CHANGED)
    # The grant's own row, read or not: whether the record could be read depends on the
    # signing key a switch to local mode left in place, and its row names its client
    # either way (#124).
    assert (kind, target, detail) == _grant_ended(linked["client_id"])
    assert changed == _binding_changed("local", grants=1, codes=1, transactions=1)
    assert fake.revoked == [] and "POST /revoke" not in fake.calls
    async with _oidc_start(fake) as (live, client):
        assert not _printed_a_setup_token(live)
        assert await _mcp_reaches(client, linked["body"]["access_token"]) == 401
        assert await _session_state(live, cookie) == ("anonymous", 401)
        assert await _bearer_reaches(client, pat) == (200, 200)
        error, signed_in = await _provider_sign_in(fake, live)
        assert error is None and signed_in
        relinked = await link(client, fake)
        assert relinked["status"] == 200, relinked["body"]
        assert await _mcp_reaches(client, relinked["body"]["access_token"]) == 200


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


# --- what a start reads the change from (#101) -----------------------------------------


async def test_a_start_with_nothing_changed_ends_nothing_and_writes_nothing(
    claimed_through_the_provider,
):
    """Restarted at the same issuer, with an authorization code and a consent transaction
    in flight beside the session and the grant: nothing is revoked or purged, and no
    security event is written. The code is still exchanged, and the grant and the
    session still work."""
    fake, cookie, _, linked = claimed_through_the_provider
    async with _oidc_start(fake) as (_, client):
        pending, _ = await _pending_code_and_transaction(client, fake)
    before = (await _what_recovery_writes(), await _state_keys())
    async with _oidc_start(fake) as (live, client):
        assert (await _what_recovery_writes(), await _state_keys()) == before
        assert await _session_state(live, cookie) == ("signed_in", 200)
        assert await _mcp_reaches(client, linked["body"]["access_token"]) == 200
        answered = await _exchange_pending(client, pending)
        assert answered.status_code == 200, answered.text


async def test_a_start_in_local_mode_with_nothing_of_oidc_ends_nothing(claimed_with_a_password):
    """Local mode restarted in local mode: the table has nothing to purge, and the start
    writes no row."""
    cookie, _ = claimed_with_a_password
    before = (await _what_recovery_writes(), await _state_keys())
    async with _local_start() as (live, _):
        assert (await _what_recovery_writes(), await _state_keys()) == before
        assert await _session_state(live, cookie) == ("signed_in", 200)


async def test_only_what_another_issuer_opened_is_ended_across_principals_and_tenants(
    claimed_through_the_provider, monkeypatch
):
    """Two administrators in two tenants, bound at two issuers with the same subject,
    each with a browser session and an MCP grant. A start at either issuer ends the
    other's credentials and only those: the session and the grant it keeps go on
    working, and each ended grant is audited in its own tenant."""
    old, first_cookie, _, first_link = claimed_through_the_provider
    first = await _administrator()
    other = await second_tenant()
    second_id, _ = await claim_principal(
        login_name=None, tenant_id=other, role=Role.ADMINISTRATOR, oidc=(ISSUER_B, OWNER_SUB)
    )
    new = _provider(ISSUER_B)
    # The second administrator's credentials, opened at the new issuer with the start's
    # sweep left out, so that the first administrator's are still live beside them.
    monkeypatch.setattr(oidc, "end_what_another_binding_opened", _no_sweep, raising=False)
    async with _oidc_start(new) as (live, client):
        error, second_cookie = await _provider_sign_in(new, live)
        assert error is None and second_cookie
        second_link = await link(client, new)
        assert second_link["status"] == 200, second_link["body"]
    monkeypatch.undo()
    async with get_sessionmaker()() as session:
        first_tenant = (await tenancy.caller_for(session, first.id)).tenant_id

    async def start_at(fake, cookies, links) -> list[tuple]:
        seen = await _events()
        async with _oidc_start(fake) as (live, client):
            kept_cookie, ended_cookie = cookies
            kept_link, ended_link = links
            assert await _session_state(live, kept_cookie) == ("signed_in", 200)
            assert await _mcp_reaches(client, kept_link["body"]["access_token"]) == 200
            assert await _session_state(live, ended_cookie) == ("anonymous", 401)
            assert await _mcp_reaches(client, ended_link["body"]["access_token"]) == 401
        return [
            (row.event_type, row.tenant_id)
            for row in await _events()
            if row.id not in {e.id for e in seen} and row.event_type == audit.MCP_GRANT_REVOKED
        ], await _events_since(seen)

    grants, written = await start_at(new, (second_cookie, first_cookie), (second_link, first_link))
    assert grants == [(audit.MCP_GRANT_REVOKED, first_tenant)]
    assert _binding_changed("oidc", sessions=1, grants=1) in written
    # The other way round: the first administrator signs in and links again at the old
    # issuer, the sweep left out again, and a start there ends the second's alone.
    monkeypatch.setattr(oidc, "end_what_another_binding_opened", _no_sweep, raising=False)
    async with _oidc_start(old) as (live, client):
        error, first_cookie = await _provider_sign_in(old, live)
        assert error is None and first_cookie
        first_link = await link(client, old)
        assert first_link["status"] == 200, first_link["body"]
    monkeypatch.undo()
    grants, written = await start_at(old, (first_cookie, second_cookie), (first_link, second_link))
    assert grants == [(audit.MCP_GRANT_REVOKED, other)]
    assert _binding_changed("oidc", sessions=1, grants=1) in written
    assert second_id != first.id


async def test_the_sweep_takes_the_write_gate_before_it_reads(claimed_through_the_provider):
    """Rule 18: the sweep decides from the principals' stored issuers, so it takes the
    write gate before it reads them. A writer holding the gate rebinds the administrator
    at the new issuer; the sweep waits behind it without having revoked anything, and
    then reads the rebind and keeps the session that is now the configured issuer's."""
    _, _, _, linked = claimed_through_the_provider
    admin = await _administrator()
    loop = asyncio.get_running_loop()
    sweeper_pid: asyncio.Future[int] = loop.create_future()

    async def sweep() -> oidc.BindingSweep:
        async with get_sessionmaker()() as session:
            sweeper_pid.set_result(await _backend_pid(session))
            return await oidc.end_what_another_binding_opened(
                session, settings=oidc_settings(issuer=ISSUER_B), oidc_issuer=ISSUER_B
            )

    async with session_scope() as holder:
        await acquire_write_gate(holder)
        holder_pid = await _backend_pid(holder)
        row = await holder.get(PrincipalRecord, admin.id)
        row.oidc_issuer = ISSUER_B
        await holder.flush()
        task = asyncio.create_task(sweep())
        await asyncio.wait_for(asyncio.shield(sweeper_pid), timeout=5)
        for _ in range(400):
            if task.done() or await _parked_behind(holder_pid, sweeper_pid.result()):
                break
            await asyncio.sleep(0.01)
        assert not task.done(), "the sweep ran while the gate was held"
        assert await _parked_behind(holder_pid, sweeper_pid.result())
        assert await _sessions() == [("oidc", False)]
    swept = await asyncio.wait_for(task, timeout=10)
    assert await _sessions() == [("oidc", False)]
    # The grant's record still names the old issuer: that is the grant's own binding.
    assert (swept.sessions_revoked, swept.grants_purged) == (0, 1)
    assert linked["status"] == 200


# --- the read a deletion is decided from (#125) ------------------------------------------


async def _one_key(collection: str) -> str:
    """The key of `collection`'s one row."""
    [key] = [key for name, key in await _state_keys() if name == collection]
    return key


async def _the_row_named(collection: str, linked: dict, pending: dict) -> str:
    """The row of `collection` a case acts on: the one grant record, the mapping of the
    linked client's access token, or the code nobody exchanged."""
    if collection == JTI_COLLECTION:
        return _jti(linked["body"]["access_token"])
    if collection == CODE_COLLECTION:
        return pending["code"]
    return await _one_key(collection)


def _hold_after_the_listing(monkeypatch, collection: str, key: str, between: str) -> list[bool]:
    """The start's sweep held after it lists `collection`, before it reads anything of
    it, while `key`'s row expires or is culled; then let go. A row that `expires` has its
    expiry moved to one microsecond past the instant the sweep's transaction lists by
    (the database's `now()` in that transaction), so that it was live when listed and is
    past its expiry, by the database's clock and the process's, before the read. A row
    that `is_culled` is deleted, as the proxy's cull deletes a row once its own later
    clock is past the expiry. Returns whether each listing of `collection` named the
    row, which the test asserts: a row never listed proves nothing."""
    listings: list[bool] = []
    listed_by = oidc._keys

    # `**listing`: `main`'s listing took `live`, which this branch's does not (#125).
    async def held(session, listed: str, **listing) -> list[str]:
        keys = await listed_by(session, listed, **listing)
        if listed != collection:
            return keys
        listings.append(key in keys)
        where = "WHERE collection = :collection AND key = :key"
        if between == "expires":
            at = (await session.execute(sa_text("SELECT now()"))).scalar_one()
            expiry = at + timedelta(microseconds=1)
            await _sql(
                f"UPDATE {MCP_OAUTH_STATE_TABLE} SET expires_at = :expiry {where}",
                expiry=expiry,
                collection=collection,
                key=key,
            )
            async with get_sessionmaker()() as other:
                passed = await other.execute(
                    sa_text("SELECT clock_timestamp() > :expiry"), {"expiry": expiry}
                )
                assert passed.scalar_one() and datetime.now(UTC) > expiry
        else:
            await _sql(
                f"DELETE FROM {MCP_OAUTH_STATE_TABLE} {where}", collection=collection, key=key
            )
        return keys

    monkeypatch.setattr(oidc, "_keys", held)
    return listings


@pytest.mark.parametrize("between", ["expires", "is_culled"])
@pytest.mark.parametrize("collection", [GRANT_COLLECTION, JTI_COLLECTION, CODE_COLLECTION])
async def test_a_row_gone_between_the_listing_and_the_read_is_not_one_it_cannot_read(
    claimed_through_the_provider, monkeypatch, collection, between
):
    """One issuer and one signing key throughout, with a grant, its mappings, a code
    nobody exchanged and an unrelated consent transaction in flight. A grant record,
    mapping or code that the start's sweep lists live and that expires, or is culled,
    before the sweep reads it is not a row this instance cannot read (#125): nothing is
    ended, counted or audited, no `auth.binding_changed` row is written, and the consent
    transaction survives. A row that expired is left to the cull. On `main` the store
    read it as absent, by the process's clock, so the start ended it as unreadable and,
    for a grant or a code, wrote the binding change and purged the transaction."""
    fake, _, _, linked = claimed_through_the_provider
    async with _oidc_start(fake) as (_, client):
        pending, txn_id = await _pending_code_and_transaction(client, fake)
    key = await _the_row_named(collection, linked, pending)
    seen, writes, rows = await _events(), await _what_recovery_writes(), await _state_keys()
    assert {(collection, key), (TRANSACTION_COLLECTION, txn_id)} <= rows
    listings = _hold_after_the_listing(monkeypatch, collection, key, between)
    async with _oidc_start(fake):
        pass
    monkeypatch.undo()
    assert listings == [True]
    assert await _events_since(seen) == []
    left = rows if between == "expires" else rows - {(collection, key)}
    assert await _state_keys() == left
    assert await _what_recovery_writes() == writes


@pytest.mark.parametrize("change", ["signing_key", "issuer"])
async def test_an_expired_row_is_gone_at_a_start_that_changes_the_binding(
    claimed_through_the_provider, change
):
    """An expired grant record, mapping and code are gone, not unreadable and not
    another issuer's, at a start under another signing key or at another issuer (#125):
    none is ended, counted or audited, and the cull is left to remove them. Under
    another key the start writes nothing, and the consent transaction in flight
    survives. At another issuer the browser session is still signed out, and the
    transactions go with it, as at any start that ends something; the binding change's
    row counts no grant and no code. Only a live row is the read's to answer for: an
    expired row read as live would be ended as one this instance cannot read, or as
    the old issuer's."""
    fake, _, _, _ = claimed_through_the_provider
    async with _oidc_start(fake) as (_, client):
        _, txn_id = await _pending_code_and_transaction(client, fake)
    await _sql(
        f"UPDATE {MCP_OAUTH_STATE_TABLE} SET expires_at = now() - interval '1 minute' "
        "WHERE collection IN (:grants, :jtis, :codes)",
        grants=GRANT_COLLECTION,
        jtis=JTI_COLLECTION,
        codes=CODE_COLLECTION,
    )
    seen, writes, rows = await _events(), await _what_recovery_writes(), await _state_keys()
    assert ENDED <= {collection for collection, _ in rows}
    if change == "signing_key":
        async with _oidc_start(fake, mcp_oauth_signing_key=OTHER_SIGNING_KEY_HEX):
            pass
        assert await _events_since(seen) == []
        assert (await _what_recovery_writes(), await _state_keys()) == (writes, rows)
        return
    async with _oidc_start(_provider(ISSUER_B)):
        pass
    assert await _events_since(seen) == sorted(
        [
            (audit.SESSIONS_REVOKED, "startup", "count=1"),
            _binding_changed("oidc", sessions=1, transactions=1),
        ]
    )
    assert await _state_keys() == rows - {(TRANSACTION_COLLECTION, txn_id)}


@pytest.mark.parametrize("issuer", ["unchanged", "new"])
async def test_the_process_clock_never_decides_which_rows_are_live(
    claimed_through_the_provider, monkeypatch, issuer
):
    """With the process's clock two hours ahead of the database's, and a grant record,
    its mappings and a code one hour from their expiry by the database's, one clock
    decides what is live, the database's, in the sweep's own transaction (#125). At the
    same issuer with the same signing key the start ends nothing and writes nothing. On
    `main` the store read each row against the process's clock, as absent, and the start
    ended the grant and the code as unreadable. At a new issuer the rows are live, read,
    and ended by the issuer they name: the grant's row names its client, and the code
    and the consent transaction go with it. A sweep that read them by the process's
    clock would take them for gone and keep them."""
    fake, _, _, linked = claimed_through_the_provider
    async with _oidc_start(fake) as (_, client):
        await _pending_code_and_transaction(client, fake)
    await _sql(
        f"UPDATE {MCP_OAUTH_STATE_TABLE} SET expires_at = now() + interval '1 hour' "
        "WHERE collection IN (:grants, :jtis, :codes)",
        grants=GRANT_COLLECTION,
        jtis=JTI_COLLECTION,
        codes=CODE_COLLECTION,
    )
    seen, before = await _events(), (await _what_recovery_writes(), await _state_keys())
    assert {GRANT_COLLECTION, JTI_COLLECTION, CODE_COLLECTION} <= {c for c, _ in before[1]}

    def ahead() -> datetime:
        return datetime.now(UTC) + timedelta(hours=2)

    # Every process clock the sweep, the store or its entries could ask.
    monkeypatch.setattr(kv_time_to_live, "now", ahead)
    monkeypatch.setattr(kv_managed_entry, "now", ahead)
    monkeypatch.setattr(oidc, "_now", ahead)
    async with _oidc_start(fake if issuer == "unchanged" else _provider(ISSUER_B)):
        pass
    monkeypatch.undo()
    if issuer == "unchanged":
        assert await _events_since(seen) == []
        assert (await _what_recovery_writes(), await _state_keys()) == before
        return
    assert await _events_since(seen) == sorted(
        [
            _grant_ended(linked["client_id"]),
            (audit.SESSIONS_REVOKED, "startup", "count=1"),
            _binding_changed("oidc", sessions=1, grants=1, codes=1, transactions=1),
        ]
    )
    left = await _state_keys()
    assert not (ENDED | {TRANSACTION_COLLECTION}) & {collection for collection, _ in left}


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


async def test_rebind_refuses_a_failed_purge_in_its_own_words(
    claimed_through_the_provider, monkeypatch
):
    """Force a real database refusal at the ending's insert. Postgres quotes the
    failing row (including its tenant) in the error. The command must not."""
    fake, *_ = claimed_through_the_provider
    before = await _every_table()
    await _sql(
        "ALTER TABLE security_event ADD CONSTRAINT refuse_ending_177 "
        "CHECK (event_type <> 'auth.mcp_grant_revoked') NOT VALID"
    )
    try:
        monkeypatch.setenv("MCP_OAUTH_SIGNING_KEY", "")
        result = await asyncio.to_thread(_own_process, ["rebind-oidc"], "local", fake)
    finally:
        await _sql("ALTER TABLE security_event DROP CONSTRAINT refuse_ending_177")
    assert await _every_table() == before
    assert (result.returncode, result.stdout, result.stderr) == (
        1,
        b"",
        b"Could not complete the OIDC rebind. Check the stored sign-in state.\n",
    )


# A failure of the rebind, as the operator sees it (#235). The driver can include
# the very same row in failures that call for different advice.
UNREACHABLE = (
    "Could not connect to the database for the OIDC rebind. "
    "Check that the database is running and the connection settings are correct.\n"
)
DISCONNECTED = (
    "Lost the database connection during the OIDC rebind. "
    "Once the database is reachable, run `list-principals` and check the intended "
    "administrator. If the original binding is still in place, retry `rebind-oidc` "
    "with the same arguments. If the binding is clear, do not retry. This run did "
    "not ask the provider to revoke any purged grants. "
)
STORED = "Could not complete the OIDC rebind. Check the stored sign-in state.\n"
UNEXPECTED = "An unexpected error occurred during the OIDC rebind.\n"


def test_rebind_unreachable_database(monkeypatch):
    """Run the command against a closed loopback port. Release the socket first:
    a bound but non-listening socket can leave connect waiting for a timeout."""
    with socket.socket() as held:
        held.bind(("127.0.0.1", 0))
        port = held.getsockname()[1]
    monkeypatch.setenv("DATABASE_URL", f"postgresql+asyncpg://test@127.0.0.1:{port}/{CHOSEN}")
    assert not reaches_the_configured(os.environ)
    assert _process(["rebind-oidc"]) == (1, "", UNREACHABLE)


@pytest.mark.parametrize("missing", ["database", "role"])
def test_rebind_server_refuses_connection(monkeypatch, missing):
    """A real refusal from the suite's server. Neither name is created, and the
    missing role is given only a dummy password and the suite's own database."""
    url = make_url(os.environ["DATABASE_URL"])
    assert url.database == CHOSEN
    absent = f"absent_{uuid.uuid4().hex}"
    if missing == "database":
        url = url.set(database=absent)
    else:
        url = url.set(username=absent, password="unused")
    monkeypatch.setenv("DATABASE_URL", url.render_as_string(hide_password=False))
    assert not reaches_the_configured(os.environ)
    assert _process(["rebind-oidc"]) == (1, "", UNREACHABLE)


def _lost_connection(message):
    return DBAPIError(None, None, RuntimeError(message), connection_invalidated=True)


@pytest.mark.parametrize(
    ("where", "error", "expected"),
    [
        ("connect", ConnectionRefusedError, UNREACHABLE),
        ("connect", TimeoutError, UNREACHABLE),
        ("connect", socket.gaierror, UNREACHABLE),
        ("connect", OSError, UNREACHABLE),
        ("connect", asyncpg.CannotConnectNowError, UNREACHABLE),
        ("connect", asyncpg.InvalidPasswordError, UNREACHABLE),
        ("connect", asyncpg.TooManyConnectionsError, UNREACHABLE),
        ("connect", asyncpg.ClientConfigurationError, UNREACHABLE),
        ("connect", TypeError, UNEXPECTED),
        ("connect", RuntimeError, UNEXPECTED),
        ("codec", asyncpg.ConnectionDoesNotExistError, UNREACHABLE),
        ("checkout", asyncpg.ConnectionDoesNotExistError, UNREACHABLE),
        ("invalidated", _lost_connection, UNREACHABLE),
        ("checkout", asyncpg.CheckViolationError, STORED),
        ("checkout", asyncpg.DataError, STORED),
        ("checkout", asyncpg.PostgresSyntaxError, UNEXPECTED),
        ("statement", asyncpg.ConnectionDoesNotExistError, DISCONNECTED),
        ("statement", asyncpg.CheckViolationError, STORED),
        ("statement", asyncpg.DataError, STORED),
        ("statement", asyncpg.PostgresSyntaxError, UNEXPECTED),
        ("service", _lost_connection, DISCONNECTED),
        ("service", ConnectionResetError, DISCONNECTED),
        ("service", lambda msg: IntegrityError(None, None, RuntimeError(msg)), STORED),
        ("service", lambda msg: DataError(None, None, RuntimeError(msg)), STORED),
        ("service", TypeError, UNEXPECTED),
        ("service", OSError, UNEXPECTED),
    ],
    ids=[
        "refused",
        "timeout",
        "dns",
        "multiple-addresses",
        "starting",
        "credentials",
        "too-many-connections",
        "configuration",
        "connect-type-error",
        "connect-bug",
        "codec-disconnect",
        "checkout-disconnect",
        "checkout-invalidated",
        "checkout-constraint",
        "checkout-data",
        "checkout-syntax",
        "disconnect",
        "constraint",
        "data",
        "syntax",
        "invalidated",
        "reset",
        "wrapped-constraint",
        "wrapped-data",
        "service-bug",
        "other-os-error",
    ],
)
def test_rebind_failure_sentence(monkeypatch, where, error, expected):
    """The adapter wraps statement errors even during checkout (the dialect's
    first prepare), whereas the driver's own connect raises raw errors."""

    _in_mode(monkeypatch, "local", _provider())
    row = "Failing row contains (private-row-235)"
    cause = ValueError("private-cause-235")
    failure = error(row)
    failure.add_note("private-note-235")

    async def fail(*args, **kwargs):
        raise failure from cause

    if where == "connect":
        monkeypatch.setattr(asyncpg, "connect", fail)
    elif where == "invalidated":
        monkeypatch.setattr(AsyncSession, "connection", fail)
    elif where in ("checkout", "codec"):
        # The suite's database guard already used the app's engine. Give the
        # command a fresh dialect for its first-connect SQL, as in a new process.
        engine = create_async_engine(get_engine().url, poolclass=NullPool)
        maker = async_sessionmaker(engine)
        monkeypatch.setattr(recovery, "get_sessionmaker", lambda: maker)
        method = "prepare" if where == "checkout" else "set_type_codec"
        monkeypatch.setattr(asyncpg.Connection, method, fail)
    elif where == "statement":
        rebind = oidc.recovery_rebind_oidc

        async def at_service(*args, **kwargs):
            # Install only now so a first-connect statement cannot speak for
            # the rebind's own first statement, which takes the write gate.
            monkeypatch.setattr(asyncpg.Connection, "prepare", fail)
            return await rebind(*args, **kwargs)

        monkeypatch.setattr(oidc, "recovery_rebind_oidc", at_service)
    else:
        monkeypatch.setattr(oidc, "recovery_rebind_oidc", fail)
    code, out, err = _command(["rebind-oidc"])
    assert (code, out) == (1, "")
    if expected == UNEXPECTED:
        assert err.startswith(UNEXPECTED + "builtins.ValueError: <omitted>\n")
        assert "The above exception was the direct cause" in err
        assert "in _database" in err and "in fail" in err
        assert f".{error.__name__}: <omitted>\n" in err
        assert "private-" not in err and "[SQL:" not in err
    elif expected == DISCONNECTED:
        assert err == DISCONNECTED + REBIND_NEXT["local"] + "\n"
    else:
        assert err == expected


@pytest.mark.parametrize("mode", ["local", "oidc"])
@pytest.mark.parametrize("error", [ConnectionError, TypeError])
async def test_rebind_provider_failure_after_commit(monkeypatch, mode, error):
    """A bug after commit leaves the local counts and next step known. Only
    the provider count is unknown, and the exception is never printed."""
    fake = _provider()
    await _populated_in_flight(fake, mode)
    _in_mode(monkeypatch, mode, fake)
    async with get_sessionmaker()() as session:
        (admin,) = await tenancy.administrators(session)

    async def fail(*args, **kwargs):
        raise error("private-provider-235") from ValueError("private-cause-235")

    monkeypatch.setattr(oidc, "revoke_purged_grants_upstream", fail)
    assert await asyncio.to_thread(_command, ["rebind-oidc"]) == (
        1,
        "OIDC binding cleared. 2 session(s) revoked. 1 MCP grant(s) and 1 pending code(s) "
        f"purged, number revoked at the provider unknown. {REBIND_NEXT[mode]}\n",
        "Warning: could not confirm revocation at the provider.\n",
    )
    row = await _principal_row(admin.id)
    assert (row.oidc_issuer, row.oidc_subject) == (None, None)
    assert not {GRANT_COLLECTION, CODE_COLLECTION} & await _collections()
    async with get_sessionmaker()() as session:
        sessions = (
            await session.scalars(select(SessionRow).filter_by(principal_id=admin.id))
        ).all()
        assert len(sessions) == 2 and all(s.revoked_at is not None for s in sessions)


@pytest.mark.parametrize("mode", ["local", "oidc"])
@pytest.mark.parametrize("committed", [False, True])
async def test_rebind_lost_commit_reply(monkeypatch, mode, committed):
    """The same disconnect on either side of a real commit. Only the operator
    can check the intended administrator once the database is reachable."""
    fake = _provider()
    await _populated_in_flight(fake, mode)
    _in_mode(monkeypatch, mode, fake)
    handed = _provider_step_recorded(monkeypatch)
    async with get_sessionmaker()() as session:
        (admin,) = await tenancy.administrators(session)

    commit = AsyncSession.commit

    async def lose_reply(session):
        if committed:
            await commit(session)
        raise ConnectionResetError("private-commit-235")

    with monkeypatch.context() as patch:
        patch.setattr(AsyncSession, "commit", lose_reply)
        result = await asyncio.to_thread(_command, ["rebind-oidc"])
    assert not handed
    code, listed, err = await asyncio.to_thread(_command, ["list-principals"])
    assert (code, err) == (0, "")
    (row,) = (line for line in listed.splitlines() if line.startswith(str(admin.id)))
    assert ("oidc_bound=no" if committed else "oidc_bound=yes") in row
    records = {GRANT_COLLECTION, CODE_COLLECTION}
    assert await _collections() & records == (set() if committed else records)
    assert result == (1, "", DISCONNECTED + REBIND_NEXT[mode] + "\n")


def test_rebind_unexpected_group_as_a_process():
    """The actual CLI's stderr, including an implicit context and a member's
    explicit cause. No installed API hooks, SQL, parameters, notes or messages."""
    assert not reaches_the_configured(os.environ)
    probe = """
import logging, sys, threading, traceback, warnings
import asyncpg
from sqlalchemy.exc import DBAPIError

def hooks():
    return (logging.getLogRecordFactory(), sys.excepthook, sys.unraisablehook,
            threading.excepthook, warnings.showwarning, traceback.print_exc,
            logging.Handler.handleError)

original = hooks()
from app.auth import recovery

class Bug(Exception):
    def __str__(self):
        return "private-str-235"
    def __repr__(self):
        return "private-repr-235"

def member():
    try:
        raise ValueError("private-cause-235")
    except ValueError as cause:
        nested = Bug("private-args-235")
        nested.add_note("private-member-note-235")
        raise nested from cause

async def fail(*args, **kwargs):
    try:
        member()
    except Bug as caught:
        first = caught
    try:
        raise KeyError("private-context-235")
    except KeyError:
        sql = DBAPIError(
            "private-sql-235", ("private-parameter-235",), RuntimeError("private-row-235")
        )
        group = ExceptionGroup("private-group-235", [first, sql])
        group.add_note("private-group-note-235")
        raise group

asyncpg.connect = fail
try:
    recovery.main(["rebind-oidc"])
finally:
    assert "app.main" not in sys.modules and hooks() == original
"""
    run = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=60)
    assert (run.returncode, run.stdout) == (1, "")
    err = run.stderr
    assert err.startswith(UNEXPECTED + "Traceback (most recent call last):\n")
    assert "private-" not in err and "[SQL:" not in err and "[parameters:" not in err
    for frame in ("in _database", "in fail", "in member"):
        assert frame in err
    offset = 0
    for text in (
        "builtins.KeyError: <omitted>",
        "During handling of the above exception, another exception occurred:",
        "builtins.ExceptionGroup: <omitted>",
        "builtins.ValueError: <omitted>",
        "The above exception was the direct cause of the following exception:",
        "__main__.Bug: <omitted>",
        "sqlalchemy.exc.DBAPIError: <omitted>",
    ):
        offset = err.index(text, offset) + len(text)


def test_rebind_renderer_failure(monkeypatch):
    """A failure of the diagnostic must never expose either exception."""
    from app import log_hygiene

    async def fail(*args, **kwargs):
        raise RuntimeError("private-row-235")

    def broken(error):
        raise LookupError("private-renderer-235")

    monkeypatch.setattr(oidc, "recovery_rebind_oidc", fail)
    monkeypatch.setattr(log_hygiene, "_frames", broken)
    assert _command(["rebind-oidc"]) == (1, "", UNEXPECTED)


@pytest.mark.parametrize(
    "point",
    [
        "renderer",
        "explicit-cause",
        "double-interrupt",
        "base-exception",
        "system-exit",
        "checkout",
        "classify",
        "refusal",
    ],
)
def test_rebind_interrupted_as_a_process(point):
    """Stopping while handling a failure must not make the interpreter print
    it. Run as a process so Python decides which links and exit code to show."""
    assert not reaches_the_configured(os.environ)
    probe = """
import signal, sys
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession
from app import log_hygiene
from app.auth import recovery

point = sys.argv[1]
row = "private-" + "row-235"
signal.signal(signal.SIGINT, signal.default_int_handler)

def stop(error, **kwargs):
    if point == "system-exit":
        raise SystemExit(23)
    if point == "explicit-cause":
        raise KeyboardInterrupt from error
    if point == "double-interrupt":
        signal.raise_signal(signal.SIGINT)
        signal.raise_signal(signal.SIGINT)
        raise AssertionError("expected the runner to interrupt")
    if point == "base-exception":
        raise BaseException()
    raise KeyboardInterrupt

async def checkout(session):
    if point == "checkout":
        raise DBAPIError(None, None, RuntimeError(row))

async def service(*args, **kwargs):
    if point == "refusal":
        raise recovery.auth_service.RecoveryError("service refusal") from RuntimeError(row)
    raise RuntimeError(row)

AsyncSession.connection = checkout
recovery.oidc_service.recovery_rebind_oidc = service
if point in ("checkout", "classify"):
    recovery._failure = stop
elif point == "refusal":
    recovery.auth_service.RecoveryError.__str__ = stop
else:
    log_hygiene._frames = stop

recovery.main(["rebind-oidc"])
"""
    run = subprocess.run(
        [sys.executable, "-c", probe, point], capture_output=True, text=True, timeout=60
    )
    assert run.stdout == ""
    if point == "system-exit":
        assert (run.returncode, run.stderr) == (23, "")
        return
    assert "private-row-235" not in run.stderr
    assert run.stderr.count("Traceback (most recent call last):") == 1
    if point == "base-exception":
        assert run.returncode == 1 and run.stderr.endswith("\nBaseException\n")
    else:
        # CPython either terminates by SIGINT or reports the shell's 128 + SIGINT.
        assert run.returncode in (-2, 130)
        assert run.stderr.endswith("\nKeyboardInterrupt\n")


# #237. The same row, with the same text, must earn different advice depending
# on the exception and the command. A read never leaves a commit in doubt.
_RECOVERY_COMMANDS = {
    "list-principals": (auth_service, "recovery_list_principals"),
    "reset-password": (auth_service, "recovery_reset_password"),
    "revoke-sessions": (auth_service, "recovery_revoke_sessions"),
    "prune-audit": (audit, "prune_events"),
}
_CHECK_WRITE = {
    "reset-password": "Check security_event for auth.recovery_run targeting "
    "recovery reset-password "
    "and verify the intended principal with `list-principals` before retrying.",
    "revoke-sessions": "Check security_event for auth.recovery_run targeting "
    "recovery revoke-sessions "
    "before retrying. A retry signs out new sessions too.",
    "prune-audit": "Check security_event for auth.audit_pruned targeting maintenance prune-audit "
    "before retrying. A retry uses a later cutoff.",
}


def _recovery_args(command):
    if command == "reset-password":
        return [
            command,
            "--password-stdin",
            "--login-name",
            "private237",
            "--reference-currency",
            "AUD",
        ]
    return [command]


def _lost_advice(command):
    advice = "Retry once the database is reachable."
    if command != "list-principals":
        advice = "The change may have committed. " + _CHECK_WRITE[command]
    return f"Lost the database connection during `{command}`. {advice}\n"


@pytest.mark.parametrize("command", _RECOVERY_COMMANDS)
@pytest.mark.parametrize("point", ["closed", "server", "settings"])
def test_recovery_connection_as_a_process(monkeypatch, command, point):
    url = make_url(os.environ["DATABASE_URL"])
    assert url.database == CHOSEN
    if point == "closed":
        with socket.socket() as held:
            held.bind(("127.0.0.1", 0))
            port = held.getsockname()[1]
        url = url.set(host="127.0.0.1", port=port)
    elif point == "server":
        url = url.set(username=f"absent_{uuid.uuid4().hex}", password="unused")
    else:
        monkeypatch.setenv("WEB_PORT", "private-port-237")
    monkeypatch.setenv("DATABASE_URL", url.render_as_string(hide_password=False))
    assert not reaches_the_configured(os.environ)
    run = subprocess.run(
        [sys.executable, "-m", "app.auth.recovery", *_recovery_args(command)],
        input=PASSWORD + "\n",
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert (run.returncode, run.stdout) == (1, "")
    if point == "settings":
        assert "ValidationError" in run.stderr and "WEB_PORT" in run.stderr
        assert "private-" not in run.stderr
    else:
        assert run.stderr == (
            f"Could not connect to the database for `{command}`. "
            "Check that the database is running and the connection settings are correct.\n"
        )


@pytest.mark.parametrize("command", _RECOVERY_COMMANDS)
@pytest.mark.parametrize("kind", ["data", "constraint", "disconnect", "bug", "refusal"])
def test_recovery_failure(monkeypatch, command, kind):
    """Use the real adapter and server for the data error. A cast of the
    synthetic row fails with SQLSTATE 22P02 and quotes it in the driver."""
    row = f"private-row-237 {PASSWORD}"

    async def fail(session, **kwargs):
        if kind == "data":
            await session.execute(
                sa_text("SELECT CAST(CAST(:row AS text) AS integer)"), {"row": row}
            )
        if kind == "constraint":
            raise IntegrityError(None, None, RuntimeError(row))
        if kind == "disconnect":
            raise _lost_connection(row)
        if kind == "refusal":
            raise auth_service.RecoveryError("service refusal") from RuntimeError(row)
        raise TypeError(row) from ValueError(row)

    monkeypatch.setattr(*_RECOVERY_COMMANDS[command], fail)
    code, out, err = _command(_recovery_args(command))
    assert (code, out) == (1, "")
    assert "private-row-237" not in err and "private237" not in err and PASSWORD not in err
    if kind == "refusal":
        assert err == "service refusal\n"
    elif kind == "disconnect":
        assert err == _lost_advice(command)
    elif kind == "bug":
        assert err.startswith(f"An unexpected error occurred during `{command}`.\n")
        assert "in fail" in err and "builtins.ValueError: <omitted>" in err
        assert err.endswith("builtins.TypeError: <omitted>\n")
    else:
        state = "security events" if command == "prune-audit" else "sign-in state"
        assert err == f"Could not complete `{command}`. Check the stored {state}.\n"


@pytest.mark.parametrize("command", _CHECK_WRITE)
@pytest.mark.parametrize("point", ["before", "after", "report", "close"])
async def test_recovery_commit(monkeypatch, command, point):
    """Lose the reply on either side of a real commit, or fail closing a
    session after the service returned. Inspect the precise event we advise."""
    commit, close = AsyncSession.commit, AsyncSession.close

    message = "private-failure-237"

    async def lose_reply(session):
        if point == "report":
            await commit(session)
            raise RuntimeError(message)
        if point == "after":
            await commit(session)
        raise ConnectionResetError("private-reply-237")

    async def failed_close(session):
        await close(session)
        raise RuntimeError(message)

    with monkeypatch.context() as patch:
        if point == "close":
            patch.setattr(AsyncSession, "close", failed_close)
        else:
            patch.setattr(AsyncSession, "commit", lose_reply)
        code, out, err = await asyncio.to_thread(_command, _recovery_args(command))

    async with get_sessionmaker()() as session:
        events = (await session.scalars(select(SecurityEvent))).all()
    matches = [e for e in events if f"{e.event_type} targeting {e.target}" in _CHECK_WRITE[command]]
    assert len(matches) == int(point != "before")
    assert (code, out) == (1, "")
    if point in ("close", "report"):
        assert err.startswith(
            f"An unexpected error occurred during `{command}`. "
            f"The change committed. {_CHECK_WRITE[command]}\n"
        )
        assert ("in failed_close" if point == "close" else "in lose_reply") in err
        assert message not in err
    else:
        assert err == _lost_advice(command)


@pytest.mark.parametrize("command", [*_RECOVERY_COMMANDS, "rebind-oidc"])
def test_recovery_interrupted_during_close(command):
    """One SIGINT as the failed service's session closes. The runner turns
    cancellation into KeyboardInterrupt with the original failure in its chain."""
    assert not reaches_the_configured(os.environ)
    probe = """
import asyncio, signal, sys
from sqlalchemy.ext.asyncio import AsyncSession
from app.auth import recovery

signal.signal(signal.SIGINT, signal.default_int_handler)
close = AsyncSession.close

async def interrupt(session):
    AsyncSession.close = close
    signal.raise_signal(signal.SIGINT)
    await asyncio.sleep(0.3)
    await close(session)

async def fail(*args, **kwargs):
    raise RuntimeError("private-" + "row-237")

async def checkout(session):
    pass

AsyncSession.close = interrupt
AsyncSession.connection = checkout
recovery.auth_service.recovery_list_principals = fail
recovery.auth_service.recovery_reset_password = fail
recovery.auth_service.recovery_revoke_sessions = fail
recovery.audit_service.prune_events = fail
recovery.oidc_service.recovery_rebind_oidc = fail
recovery.main(sys.argv[1:])
"""
    run = subprocess.run(
        [sys.executable, "-c", probe, *_recovery_args(command)],
        input=PASSWORD + "\n",
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert run.returncode in (-2, 130)
    assert run.stdout == ""
    assert "private-row-237" not in run.stderr
    assert run.stderr.count("Traceback (most recent call last):") == 1
    assert run.stderr.endswith("\nKeyboardInterrupt\n")


async def test_recovery_rebind_after_commit(monkeypatch):
    """The commit succeeded but building the service result failed. There
    is no outcome to hand to the provider or counts to report."""
    fake = _provider()
    await _populated_in_flight(fake, "local")
    _in_mode(monkeypatch, "local", fake)
    handed = _provider_step_recorded(monkeypatch)
    message = "private-result-237"

    def fail(**kwargs):
        raise TypeError(message)

    monkeypatch.setattr(oidc, "RebindOutcome", fail)
    code, out, err = await asyncio.to_thread(_command, ["rebind-oidc"])
    assert not handed
    assert not {GRANT_COLLECTION, CODE_COLLECTION} & await _collections()
    assert (code, out) == (1, "")
    assert err.startswith(
        "An unexpected error occurred during the OIDC rebind. "
        "The binding was cleared. This run did not contact the provider. "
        + REBIND_NEXT["local"]
        + "\n"
    )
    assert "in fail" in err and message not in err


# #240. What the command prints, on an ASCII stdout (`PYTHONIOENCODING=ascii`, a
# terminal that is not UTF-8). On `main` `list-principals` stopped at the first stored
# character the stream could not hold, with a traceback naming it, and an OIDC-mode
# `rebind-oidc` committed and then stopped at the em dash in its next step: the binding
# cleared, nothing said, and the provider's warning lost too.
_ASCII_PROBE = """
import sys
from app.auth import recovery
from app.services import oidc

async def accepted(settings, purged, *, http_client=None):
    return len(purged)

async def fails(settings, purged, *, http_client=None):
    raise RuntimeError("private-" + "provider-240")

step = sys.argv[1]
if step != "none":
    oidc.revoke_purged_grants_upstream = accepted if step == "accepted" else fails
raise SystemExit(recovery.main(sys.argv[2:]))
"""
_REBIND_ASCII = re.compile(
    r"OIDC binding cleared\. [1-9]\d* session\(s\) revoked\. [1-9]\d* MCP grant\(s\) and "
    r"[1-9]\d* pending code\(s\) purged, (?P<provider>[^.]*)\. (?P<next>.*)\n",
    re.DOTALL,
)


NEW_PASSWORD = "new-horse-battery-staple"
_STORE_WARNING = re.compile(
    r"^<@beartype\(key_value\.[^\n]*UserWarning: A configured store is unstable[^\n]*\n",
    re.MULTILINE,
)


def _printed(
    argv: list[str], mode: str, fake: FakeIdp, *, stream: str = "ascii", step: str = "none"
) -> tuple[int, str, str]:
    """The command as its own process, standard output opened with `stream`, the provider
    step replaced by `step` (`none` keeps the command's own), the password on stdin."""
    assert not reaches_the_configured(os.environ)
    environment = {**os.environ, "AUTH_MODE": mode, "PYTHONIOENCODING": stream}
    environment.pop("PYTHONUTF8", None)
    if mode == "oidc":
        environment |= {
            "OIDC_ISSUER": fake.issuer,
            "OIDC_CLIENT_ID": CLIENT_ID,
            "OIDC_CLIENT_SECRET": CLIENT_SECRET,
            "PUBLIC_BASE_URL": BASE,
            "MCP_OAUTH_SIGNING_KEY": SIGNING_KEY_HEX,
        }
    run = subprocess.run(
        [sys.executable, "-c", _ASCII_PROBE, step, *argv],
        cwd=Path(__file__).resolve().parents[1],
        env=environment,
        input=(NEW_PASSWORD + "\n").encode(),
        capture_output=True,
        timeout=120,
    )
    encoding = stream.partition(":")[0]
    # The key-value store's own warning, which every OIDC-mode start writes.
    err = _STORE_WARNING.sub("", run.stderr.decode(encoding))
    return run.returncode, run.stdout.decode(encoding), err


_STORED_NAME = "Zoë Ångström — lab"


async def _a_stored_name_no_ascii_stream_holds() -> uuid.UUID:
    """An administrator signing in as `admin`, whose display name ASCII cannot hold."""
    principal_id = await _principal(role="administrator", login_name="admin")
    await _sql(
        "UPDATE principal SET display_name = :name WHERE id = :id",
        name=_STORED_NAME,
        id=principal_id,
    )
    return principal_id


async def test_list_principals_prints_a_stored_name_on_an_ascii_stdout():
    """Every row, whole: on a UTF-8 stdout the stored name as stored, and on an ASCII one
    each character the stream cannot hold as its backslash escape, exactly what the UTF-8
    stdout printed, escaped. Nothing on standard error."""
    fake = _provider()
    await _populated_in_flight(fake, "local")
    await _a_stored_name_no_ascii_stream_holds()
    utf8 = await asyncio.to_thread(_printed, ["list-principals"], "local", fake, stream="utf-8")
    assert utf8[0] == 0 and utf8[2] == ""
    # A stream that holds the name gets it as stored, before the ASCII run is compared
    # with this one: escaping both would make the two agree (#240's review).
    assert f"display_name={_STORED_NAME}\n" in utf8[1]
    code, out, err = await asyncio.to_thread(_printed, ["list-principals"], "local", fake)
    assert (code, err) == (0, "")
    assert out == utf8[1].encode("ascii", "backslashreplace").decode("ascii")
    assert "display_name=Zo\\xeb \\xc5ngstr\\xf6m \\u2014 lab\n" in out


@pytest.mark.parametrize(
    ("argv", "mode", "printed"),
    [
        (["reset-password", "--password-stdin"], "local", RESET_DONE.format(revoked=1)),
        (
            ["reset-password", "--password-stdin"],
            "oidc",
            "Password reset. 1 session(s) revoked. " + RESET_NEXT["oidc"] + "\n",
        ),
        (["revoke-sessions"], "local", "1 session(s) revoked. Every browser must sign in again.\n"),
        (["prune-audit"], "local", "Deleted 0 audit event(s) older than 180 days.\n"),
    ],
    ids=["reset-password-local", "reset-password-oidc", "revoke-sessions", "prune-audit"],
)
async def test_a_writer_prints_its_result_on_an_ascii_stdout(argv, mode, printed):
    """The writers' results, written out, on an ASCII stdout, beside a stored name the
    stream cannot hold."""
    fake = _provider()
    await _a_stored_name_no_ascii_stream_holds()
    assert await asyncio.to_thread(_printed, argv, mode, fake) == (0, printed, "")


@pytest.mark.parametrize(
    ("mode", "step", "provider", "code", "warned"),
    [
        ("local", "none", "0 revoked at the provider", 0, ""),
        ("oidc", "accepted", "[1-9][0-9]* revoked at the provider", 0, ""),
        (
            "oidc",
            "fails",
            "number revoked at the provider unknown",
            1,
            "Warning: could not confirm revocation at the provider.\n",
        ),
    ],
    ids=["local", "oidc", "oidc-provider-fails"],
)
async def test_a_rebind_reports_its_commit_on_an_ascii_stdout(mode, step, provider, code, warned):
    """The rebind's report, whole, after its commit: the counts, the provider's, the next
    step in the mode the instance is in and, when the provider step fails, its warning.
    The binding is cleared, as the report says."""
    fake = _provider()
    await _populated_in_flight(fake, mode)
    (admin_id,) = [p.id for p in await _administrators()]
    assert (await _principal_row(admin_id)).oidc_subject is not None
    said = await asyncio.to_thread(_printed, ["rebind-oidc"], mode, fake, step=step)
    assert (said[0], said[2]) == (code, warned)
    report = _REBIND_ASCII.fullmatch(said[1])
    assert report is not None, said[1]
    assert re.fullmatch(provider, report["provider"])
    assert report["next"] == REBIND_NEXT[mode]
    assert "private-provider-240" not in said[1] + said[2]
    assert (await _principal_row(admin_id)).oidc_subject is None


async def _administrators():
    async with get_sessionmaker()() as session:
        return await tenancy.administrators(session)


# #240, N2: SQLAlchemy dispatches `after_commit` when a savepoint is released too. Only
# the command's own transaction committing is a commit the report may claim.
@pytest.mark.parametrize("command", [*_RECOVERY_COMMANDS, "rebind-oidc"])
async def test_a_released_savepoint_is_no_commit(monkeypatch, command):
    """A service that releases a real savepoint, then fails before its own commit,
    committed nothing, and the report says nothing of a commit."""
    seen = await _events()

    row = "private-" + "row-240"

    async def fail(session, **kwargs):
        async with session.begin_nested():
            await session.execute(sa_text("SELECT 1"))
        raise TypeError(row)

    if command == "rebind-oidc":
        monkeypatch.setattr(oidc, "recovery_rebind_oidc", fail)
        _in_mode(monkeypatch, "local", _provider())
    else:
        monkeypatch.setattr(*_RECOVERY_COMMANDS[command], fail)
    code, out, err = await asyncio.to_thread(_command, _recovery_args(command))
    action = "the OIDC rebind" if command == "rebind-oidc" else f"`{command}`"
    assert (code, out) == (1, "")
    assert err.startswith(f"An unexpected error occurred during {action}.\n"), err
    assert "in fail" in err and "private-row-240" not in err
    assert await _events_since(seen) == []


# #240, N3: a stored-state failure after a confirmed commit says the commit once, first.
@pytest.mark.parametrize("command", [*_CHECK_WRITE, "rebind-oidc"])
async def test_a_stored_state_failure_after_the_commit_says_it_once(monkeypatch, command):
    close = AsyncSession.close

    async def failed_close(session):
        await close(session)
        raise IntegrityError(None, None, RuntimeError("private-" + "row-240"))

    if command == "rebind-oidc":
        fake = _provider()
        await _populated_in_flight(fake, "local")
        _in_mode(monkeypatch, "local", fake)
        handed = _provider_step_recorded(monkeypatch)
        after = (
            "The OIDC rebind committed, then failed. Check the stored sign-in state. "
            "The binding was cleared. This run did not contact the provider. "
            + REBIND_NEXT["local"]
        )
    else:
        handed = []
        state = "security events" if command == "prune-audit" else "sign-in state"
        after = (
            f"`{command}` committed, then failed. Check the stored {state}. "
            + _CHECK_WRITE[command]
        )
    seen = await _events()
    with monkeypatch.context() as patch:
        patch.setattr(AsyncSession, "close", failed_close)
        code, out, err = await asyncio.to_thread(_command, _recovery_args(command))
    assert (code, out, err) == (1, "", after + "\n")
    assert handed == []
    written = {event_type for event_type, _, _ in await _events_since(seen)}
    assert (
        "auth.audit_pruned" in written
        if command == "prune-audit"
        else "auth.recovery_run" in written
    )
