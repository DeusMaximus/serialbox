"""The reference currency is one somebody chose, at the first claim (#58).

Rules 6, 7, 15, 16 and 17, and `docs/schema.md` → `tenant_settings`:

- **Before the first claim it is nobody's.** `test_schema_seeds.py` holds that a
  database migrated from empty has none at any revision.
- **Each first-claim path writes the chosen one**, to the claimed tenant's row and
  no other, in the claim's transaction: the setup form (`POST /auth/setup`), the
  first provider sign-in in OIDC mode, and the host-side `recovery reset-password`.
  Each refuses a claim that names none, and leaves nothing behind.
- **Nothing else writes it:** an OIDC rebind, a recovery reset on a claimed
  instance, a sign-in, and a claim that is refused.
- **Each write is one `audit_log` row** (rule 17): an update of the tenant's
  settings with both images, `ui` with the new principal and the session the claim
  opens, or `host` with neither.
- **Invariant S17:** a tenant is given an administrator only once it has a
  reference currency, and the document's own query finds a tenant that breaks it.

Every test has a second tenant beside the default one, holding a currency of its
own, so a write that reached the wrong row, or every row, shows.
"""

from __future__ import annotations

import asyncio
import io
import re
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select, text

from app import error_codes
from app.auth import recovery
from app.db import get_sessionmaker
from app.exceptions import InvalidInputError
from app.models import AuditLog, Membership, OidcLogin, PrincipalRecord, Role, Tenant
from app.models import Session as SessionRow
from app.services import audit, tenancy
from app.services.auth import RecoveryError, recovery_reset_password
from app.services.oidc import CallbackError
from tests.conftest import second_tenant
from tests.oidc_fake import FakeIdp, oidc_app
from tests.test_auth_local import (
    ORIGIN,
    PASSWORD,
    _audit_count,
    _issue_setup_token,
    _reset_budget,
    fresh_client,
)
from tests.test_auth_oidc import ORIGIN as OIDC_ORIGIN
from tests.test_auth_oidc import (
    _auth_error,
    _callback,
    _params,
    _sign_in,
    _start,
    fresh_browser,
)
from tests.test_auth_oidc import _issue_setup_token as _issue_oidc_setup_token

pytestmark = pytest.mark.anyio

#: The currency the second tenant holds throughout: no claim of the default tenant
#: may change it.
OTHER = "CHF"
#: What a first claim finds on the default tenant's row: nobody's (a database the
#: edited revision 001 built), or what an earlier revision 001 seeded.
FOUND = [None, "AUD"]
#: Codes as someone might submit them, with the form the service stores.
CHOSEN = [("EUR", "EUR"), ("jpy", "JPY"), (" nzd ", "NZD"), ("AUD", "AUD")]


# --- the state every test starts from, and reads back ---------------------------------


async def _default_tenant_id() -> uuid.UUID:
    async with get_sessionmaker()() as session:
        return (await tenancy.default_tenant(session)).id


async def _two_tenants(found: str | None = None) -> tuple[uuid.UUID, uuid.UUID]:
    """The default tenant, holding `found`, and a second tenant holding `OTHER`."""
    default = await _default_tenant_id()
    other = await second_tenant()
    async with get_sessionmaker()() as session:
        await session.execute(
            text("UPDATE tenant_settings SET reference_currency = :c WHERE tenant_id = :t"),
            {"c": found, "t": default},
        )
        await session.execute(
            text("INSERT INTO tenant_settings (tenant_id, reference_currency) VALUES (:t, :c)"),
            {"t": other, "c": OTHER},
        )
        await session.commit()
    return default, other


async def _currencies() -> dict[uuid.UUID, str | None]:
    async with get_sessionmaker()() as session:
        rows = await session.execute(
            text("SELECT tenant_id, reference_currency FROM tenant_settings")
        )
        return dict(rows.all())


async def _audit_rows() -> list[AuditLog]:
    """The audit rows about a tenant's settings. A claim writes exactly one. Its
    row about the membership it creates is not counted here, so that this file says
    how many rows the currency has, not the claim (`test_membership_audit.py`, #70)."""
    async with get_sessionmaker()() as session:
        rows = await session.execute(
            select(AuditLog).where(AuditLog.entity_type == "tenant_settings")
        )
        return list(rows.scalars())


async def _every_audit_row() -> list[AuditLog]:
    async with get_sessionmaker()() as session:
        return list((await session.execute(select(AuditLog))).scalars())


async def _principals() -> list[PrincipalRecord]:
    async with get_sessionmaker()() as session:
        return list((await session.execute(select(PrincipalRecord))).scalars())


async def _sessions() -> list[SessionRow]:
    async with get_sessionmaker()() as session:
        return list((await session.execute(select(SessionRow))).scalars())


async def _nothing_was_written(default: uuid.UUID, other: uuid.UUID, found: str | None) -> None:
    """A refused claim leaves the instance as it was: the currencies, no principal,
    no membership, no audit row."""
    assert await _currencies() == {default: found, other: OTHER}
    assert await _principals() == []
    assert await _every_audit_row() == []
    async with get_sessionmaker()() as session:
        assert (await session.execute(select(Membership))).scalars().all() == []


def _the_settings_update(
    row: AuditLog, *, tenant: uuid.UUID, before: str | None, after: str
) -> None:
    """The audit row every first claim writes, whoever wrote it: an update of the
    claimed tenant's settings row, with the whole row either side."""
    assert (row.tenant_id, row.entity_type, row.entity_id) == (tenant, "tenant_settings", tenant)
    assert row.action == "update"
    assert row.changeset_id is None and row.changeset_status is None
    assert row.before["reference_currency"] == before
    assert row.after["reference_currency"] == after
    # Both images are the whole row, and nothing else in it moved.
    assert (
        set(row.before)
        == set(row.after)
        >= {
            "tenant_id",
            "formatting_locale",
            "time_zone",
            "reference_currency",
            "asset_tag_next",
            "digest_time",
            "updated_at",
        }
    )
    assert row.before["tenant_id"] == row.after["tenant_id"] == str(tenant)
    unchanged = set(row.before) - {"reference_currency", "updated_at"}
    assert {k: row.before[k] for k in unchanged} == {k: row.after[k] for k in unchanged}
    # The server's own sentence: it quotes no code.
    assert after not in row.summary and row.summary


def _is_the_browsers(row: AuditLog, principal: PrincipalRecord, session: SessionRow) -> None:
    assert row.source == "ui"
    assert (row.principal_id, row.credential_kind, row.credential_id) == (
        principal.id,
        "session",
        session.id,
    )


def _is_the_hosts(row: AuditLog) -> None:
    assert row.source == "host"
    assert (row.principal_id, row.credential_kind, row.credential_id) == (None, None, None)


def _setup_body(token: str, **overrides) -> dict:
    body = {
        "token": token,
        "login_name": "admin",
        "password": PASSWORD,
        "reference_currency": "EUR",
    }
    body.update(overrides)
    return {key: value for key, value in body.items() if value is not ...}


# --- the session read: which `unclaimed` asks ---------------------------------------


async def test_the_session_read_says_a_first_claim_is_owed_only_while_nobody_has_claimed(
    anon_client,
):
    unclaimed = (await anon_client.get("/auth/session")).json()
    assert (unclaimed["state"], unclaimed["first_claim"]) == ("unclaimed", True)
    claimed = await anon_client.post(
        "/auth/setup", json=_setup_body(_issue_setup_token()), headers=ORIGIN
    )
    assert claimed.status_code == 200, claimed.text
    assert (claimed.json()["state"], claimed.json()["first_claim"]) == ("signed_in", False)
    async with fresh_client() as browser:
        anonymous = (await browser.get("/auth/session")).json()
    assert (anonymous["state"], anonymous["first_claim"]) == ("anonymous", False)


async def test_in_oidc_mode_a_rebind_is_unclaimed_and_not_a_first_claim():
    fake = FakeIdp()
    async with oidc_app(fake) as (live, browser):
        first = (await browser.get("/auth/session")).json()
        assert (first["state"], first["first_claim"]) == ("unclaimed", True)
        token = _issue_oidc_setup_token(live)
        assert _auth_error(await _sign_in(fake, browser, setup_token=token)) is None
        # The administrator's binding is cleared: the setup screen again, and no
        # currency to choose.
        assert await asyncio.to_thread(recovery.main, ["rebind-oidc"]) == 0
        async with fresh_browser(live) as other:
            rebind = (await other.get("/auth/session")).json()
        assert (rebind["state"], rebind["first_claim"]) == ("unclaimed", False)


# --- the setup form ------------------------------------------------------------------


@pytest.mark.parametrize("found", FOUND)
@pytest.mark.parametrize(("submitted", "stored"), CHOSEN)
async def test_the_setup_form_claims_with_the_chosen_currency(
    anon_client, found, submitted, stored
):
    default, other = await _two_tenants(found)
    resp = await anon_client.post(
        "/auth/setup",
        json=_setup_body(_issue_setup_token(), reference_currency=submitted),
        headers=ORIGIN,
    )
    assert resp.status_code == 200, resp.text
    assert await _currencies() == {default: stored, other: OTHER}
    (principal,) = await _principals()
    (session,) = await _sessions()
    (row,) = await _audit_rows()
    _the_settings_update(row, tenant=default, before=found, after=stored)
    _is_the_browsers(row, principal, session)
    # The claim itself stays a security event; the currency is the audit log's.
    assert await _audit_count(audit.SETUP_CLAIMED) == 1


@pytest.mark.parametrize("found", FOUND)
@pytest.mark.parametrize(
    ("currency", "code"),
    [
        (..., error_codes.SETTINGS_REFERENCE_CURRENCY_REQUIRED),
        (None, error_codes.SETTINGS_REFERENCE_CURRENCY_REQUIRED),
        ("", error_codes.SETTINGS_REFERENCE_CURRENCY_REQUIRED),
        ("   ", error_codes.SETTINGS_REFERENCE_CURRENCY_REQUIRED),
        ("EURO", error_codes.SETTINGS_REFERENCE_CURRENCY_INVALID),
        ("Qx7", error_codes.SETTINGS_REFERENCE_CURRENCY_INVALID),
        ("Zq9Kd", error_codes.SETTINGS_REFERENCE_CURRENCY_INVALID),
    ],
    ids=["left-out", "null", "empty", "blank", "four-letters", "a-digit", "five"],
)
async def test_the_setup_form_refuses_a_claim_with_no_currency_and_keeps_nothing(
    anon_client, found, currency, code
):
    """Every way of naming no currency (left out, null, empty, blank) is refused by
    one layer, the service's predicate, with one code, and so is a value that is not
    a code. The setup token is still good afterwards: the refusal claimed nothing."""
    default, other = await _two_tenants(found)
    token = _issue_setup_token()
    resp = await anon_client.post(
        "/auth/setup", json=_setup_body(token, reference_currency=currency), headers=ORIGIN
    )
    assert resp.status_code == 422, resp.text
    body = resp.json()
    # The service spoke, not the request schema: a domain error's envelope, whose
    # `detail` is one sentence and whose `params` name the field.
    assert body["code"] == code
    assert isinstance(body["detail"], str)
    assert body["params"] == {"field": "reference_currency"}
    # The rule, never the value (rule 20).
    assert not isinstance(currency, str) or currency.strip() == "" or currency not in resp.text
    await _nothing_was_written(default, other, found)
    assert await _audit_count(audit.SETUP_CLAIMED) == 0

    again = await anon_client.post("/auth/setup", json=_setup_body(token), headers=ORIGIN)
    assert again.status_code == 200, again.text
    assert await _currencies() == {default: "EUR", other: OTHER}


async def test_a_wrong_setup_token_or_a_claimed_instance_writes_no_currency(anon_client):
    default, other = await _two_tenants()
    _issue_setup_token()
    wrong = await anon_client.post("/auth/setup", json=_setup_body("not-the-token"), headers=ORIGIN)
    assert wrong.status_code == 403, wrong.text
    await _nothing_was_written(default, other, None)
    _reset_budget()  # the wrong token cost an attempt; the claim below is not about that

    first = await anon_client.post(
        "/auth/setup",
        json=_setup_body(_issue_setup_token(), reference_currency="EUR"),
        headers=ORIGIN,
    )
    assert first.status_code == 200, first.text
    async with fresh_client() as browser:
        second = await browser.post(
            "/auth/setup",
            json=_setup_body(_issue_setup_token(), login_name="second", reference_currency="USD"),
            headers=ORIGIN,
        )
    assert second.status_code == 410, second.text
    assert second.json()["code"] == error_codes.AUTH_SETUP_CLAIMED
    # A claimed instance is never asked again, and keeps what it has.
    assert await _currencies() == {default: "EUR", other: OTHER}
    assert len(await _audit_rows()) == 1
    assert len(await _principals()) == 1


async def test_a_sign_in_after_the_claim_writes_no_currency_and_no_audit_row(anon_client):
    default, other = await _two_tenants()
    claimed = await anon_client.post(
        "/auth/setup", json=_setup_body(_issue_setup_token()), headers=ORIGIN
    )
    assert claimed.status_code == 200, claimed.text
    async with fresh_client() as browser:
        signed_in = await browser.post(
            "/auth/login", json={"login_name": "admin", "password": PASSWORD}, headers=ORIGIN
        )
        assert signed_in.status_code == 200, signed_in.text
    assert await _currencies() == {default: "EUR", other: OTHER}
    assert len(await _audit_rows()) == 1


async def test_two_claims_at_once_leave_one_currency_and_one_audit_row():
    """Two browsers claim with different currencies at the same moment. Under the
    write gate one wins and the other is refused as claimed: the stored currency,
    the one audit row and the one administrator all belong to the same claim."""
    default, other = await _two_tenants()
    token = _issue_setup_token()

    async def claim(name: str, currency: str):
        async with fresh_client() as browser:
            return (
                name,
                currency,
                await browser.post(
                    "/auth/setup",
                    json=_setup_body(token, login_name=name, reference_currency=currency),
                    headers=ORIGIN,
                ),
            )

    results = await asyncio.gather(claim("first", "EUR"), claim("second", "USD"))
    won = [(name, currency) for name, currency, resp in results if resp.status_code == 200]
    lost = [resp.status_code for _, _, resp in results if resp.status_code != 200]
    assert len(won) == 1 and len(lost) == 1 and lost[0] in (403, 410), [
        (resp.status_code, resp.text) for _, _, resp in results
    ]
    ((name, currency),) = won
    (principal,) = await _principals()
    (session,) = await _sessions()
    (row,) = await _audit_rows()
    assert principal.login_name == name
    assert await _currencies() == {default: currency, other: OTHER}
    _the_settings_update(row, tenant=default, before=None, after=currency)
    _is_the_browsers(row, principal, session)


# --- the recovery command ------------------------------------------------------------


@pytest.mark.parametrize("found", FOUND)
@pytest.mark.parametrize(("submitted", "stored"), CHOSEN)
async def test_recovery_claims_with_the_chosen_currency_as_the_host(found, submitted, stored):
    default, other = await _two_tenants(found)
    async with get_sessionmaker()() as session:
        await recovery_reset_password(
            session, password=PASSWORD, login_name="admin", reference_currency=submitted
        )
    assert await _currencies() == {default: stored, other: OTHER}
    (principal,) = await _principals()
    assert principal.login_name == "admin"
    (row,) = await _audit_rows()
    _the_settings_update(row, tenant=default, before=found, after=stored)
    _is_the_hosts(row)
    assert await _audit_count(audit.RECOVERY_RUN) == 1


@pytest.mark.parametrize("found", FOUND)
async def test_recovery_refuses_to_claim_with_no_currency_and_keeps_nothing(found):
    default, other = await _two_tenants(found)
    # The same predicate as the form's and the provider start's: naming none is the
    # service's refusal, with the same code, whichever way none was named.
    for code, expected in [
        (None, error_codes.SETTINGS_REFERENCE_CURRENCY_REQUIRED),
        ("", error_codes.SETTINGS_REFERENCE_CURRENCY_REQUIRED),
        ("   ", error_codes.SETTINGS_REFERENCE_CURRENCY_REQUIRED),
        ("EURO", error_codes.SETTINGS_REFERENCE_CURRENCY_INVALID),
    ]:
        async with get_sessionmaker()() as session:
            with pytest.raises(InvalidInputError) as refused:
                await recovery_reset_password(
                    session, password=PASSWORD, login_name="admin", reference_currency=code
                )
        assert refused.value.code == expected
        assert refused.value.params == {"field": "reference_currency"}
        await _nothing_was_written(default, other, found)
    assert await _audit_count(audit.RECOVERY_RUN) == 0


async def test_recovery_on_a_claimed_instance_never_writes_the_currency(anon_client):
    """A reset on a claimed instance changes a password and nothing about the
    currency: with no flag it leaves the row and the audit log as they were, and
    with the flag it is refused before it changes anything at all."""
    default, other = await _two_tenants()
    claimed = await anon_client.post(
        "/auth/setup", json=_setup_body(_issue_setup_token()), headers=ORIGIN
    )
    assert claimed.status_code == 200, claimed.text
    (before,) = await _audit_rows()

    async with get_sessionmaker()() as session:
        with pytest.raises(RecoveryError, match="already claimed"):
            await recovery_reset_password(
                session, password="another-long-passphrase", reference_currency="USD"
            )
    assert await _audit_count(audit.RECOVERY_RUN) == 0
    async with fresh_client() as browser:
        # The refused reset changed no password either.
        kept = await browser.post(
            "/auth/login", json={"login_name": "admin", "password": PASSWORD}, headers=ORIGIN
        )
        assert kept.status_code == 200, kept.text

    async with get_sessionmaker()() as session:
        await recovery_reset_password(session, password="another-long-passphrase")
    assert await _audit_count(audit.RECOVERY_RUN) == 1
    assert await _currencies() == {default: "EUR", other: OTHER}
    (after,) = await _audit_rows()
    assert after.id == before.id


def _piped(password: str) -> io.TextIOWrapper:
    """Standard input holding `password` as one line, as bytes, which is how
    `--password-stdin` reads it (#240)."""
    return io.TextIOWrapper(io.BytesIO((password + "\n").encode()), encoding="utf-8")


async def test_the_recovery_command_line_takes_the_currency(monkeypatch, capsys):
    default, other = await _two_tenants()
    monkeypatch.setattr("sys.stdin", _piped(PASSWORD))
    argv = ["reset-password", "--login-name", "admin", "--password-stdin"]

    # The service's own sentence, and the flag the command passes that field by.
    for extra in ([], ["--reference-currency", "EURO"]):
        monkeypatch.setattr("sys.stdin", _piped(PASSWORD))
        with pytest.raises(SystemExit) as stopped:
            await asyncio.to_thread(recovery.main, [*argv, *extra])
        said = str(stopped.value)
        assert said.endswith(" Pass it with --reference-currency."), said
        assert said.startswith("A reference currency is" if extra else "Choose a reference")
        assert "EURO" not in said
        await _nothing_was_written(default, other, None)

    monkeypatch.setattr("sys.stdin", _piped(PASSWORD))
    assert await asyncio.to_thread(recovery.main, [*argv, "--reference-currency", "eur"]) == 0
    assert "Password reset." in capsys.readouterr().out
    assert await _currencies() == {default: "EUR", other: OTHER}
    (row,) = await _audit_rows()
    _is_the_hosts(row)


# --- the first provider sign-in (OIDC mode) -------------------------------------------


@pytest.mark.parametrize("found", FOUND)
@pytest.mark.parametrize(("submitted", "stored"), CHOSEN)
async def test_the_first_provider_sign_in_claims_with_the_chosen_currency(found, submitted, stored):
    default, other = await _two_tenants(found)
    fake = FakeIdp()
    async with oidc_app(fake) as (live, browser):
        token = _issue_oidc_setup_token(live)
        started = await _start(browser, setup_token=token, reference_currency=submitted)
        assert started.status_code == 200, started.text
        # The choice rides on the sign-in's row, in its stored form, and is not yet
        # the setting: nothing is written until the callback claims.
        async with get_sessionmaker()() as session:
            (login,) = (await session.execute(select(OidcLogin))).scalars().all()
        assert (login.claiming, login.reference_currency) == (True, stored)
        assert await _currencies() == {default: found, other: OTHER}
        assert await _audit_rows() == []

        params = _params(started.json()["authorization_url"])
        fake.next_token = {
            "id_token": fake.issue(nonce=params["nonce"]),
            "access_token": "opaque-access-token",
            "token_type": "Bearer",
        }
        assert _auth_error(await _callback(browser, state=params["state"])) is None

    assert await _currencies() == {default: stored, other: OTHER}
    (principal,) = await _principals()
    (session_row,) = await _sessions()
    (row,) = await _audit_rows()
    _the_settings_update(row, tenant=default, before=found, after=stored)
    _is_the_browsers(row, principal, session_row)
    assert await _audit_count(audit.SETUP_CLAIMED) == 1


@pytest.mark.parametrize("found", FOUND)
@pytest.mark.parametrize(
    ("currency", "code"),
    [
        (None, error_codes.SETTINGS_REFERENCE_CURRENCY_REQUIRED),
        ("", error_codes.SETTINGS_REFERENCE_CURRENCY_REQUIRED),
        ("   ", error_codes.SETTINGS_REFERENCE_CURRENCY_REQUIRED),
        ("EURO", error_codes.SETTINGS_REFERENCE_CURRENCY_INVALID),
        ("Zq9Kd", error_codes.SETTINGS_REFERENCE_CURRENCY_INVALID),
    ],
    ids=["left-out", "empty", "blank", "four-letters", "five"],
)
async def test_a_first_claim_at_the_provider_is_refused_at_the_start_with_no_currency(
    found, currency, code
):
    default, other = await _two_tenants(found)
    fake = FakeIdp()
    async with oidc_app(fake) as (live, browser):
        token = _issue_oidc_setup_token(live)
        refused = await _start(browser, setup_token=token, reference_currency=currency)
        assert refused.status_code == 422, refused.text
        assert refused.json()["code"] == code
        assert refused.json()["params"] == {"field": "reference_currency"}
        assert currency is None or currency.strip() == "" or currency not in refused.text
        # No sign-in began, and the token is still good.
        async with get_sessionmaker()() as session:
            assert (await session.execute(select(OidcLogin))).scalars().all() == []
        await _nothing_was_written(default, other, found)
        assert _auth_error(await _sign_in(fake, browser, setup_token=token)) is None
    assert await _currencies() == {default: "AUD", other: OTHER}


async def test_a_first_claim_whose_row_carries_no_currency_is_refused_at_the_callback():
    """The callback creates no administrator from a sign-in that chose nothing: a
    row written before revision 003, or one that lost its currency. The start is a
    real first claim, and the row's currency is then cleared underneath it."""
    default, other = await _two_tenants()
    fake = FakeIdp()
    async with oidc_app(fake) as (live, browser):
        token = _issue_oidc_setup_token(live)
        started = await _start(browser, setup_token=token, reference_currency="EUR")
        assert started.status_code == 200, started.text
        async with get_sessionmaker()() as session:
            await session.execute(text("UPDATE oidc_login SET reference_currency = NULL"))
            await session.commit()
        params = _params(started.json()["authorization_url"])
        fake.next_token = {
            "id_token": fake.issue(nonce=params["nonce"]),
            "access_token": "opaque-access-token",
            "token_type": "Bearer",
        }
        refused = await _callback(browser, state=params["state"])
        assert _auth_error(refused) == CallbackError.SETUP_REQUIRED
        await _nothing_was_written(default, other, None)
        assert await _sessions() == []
        # The setup token was not spent: the screen starts again, with a currency.
        assert _auth_error(await _sign_in(fake, browser, setup_token=token)) is None
    assert await _currencies() == {default: "AUD", other: OTHER}


async def test_a_rebind_and_a_sign_in_carry_and_write_no_currency():
    """Only a first claim chooses. A rebind (the administrator exists, unbound) and
    an ordinary sign-in each send a currency here, as a client that ignored
    `first_claim` might: nothing is stored on the sign-in's row and nothing is
    written from it."""
    default, other = await _two_tenants()
    fake = FakeIdp()
    async with oidc_app(fake) as (live, browser):
        token = _issue_oidc_setup_token(live)
        claimed = await _sign_in(fake, browser, setup_token=token, reference_currency="EUR")
        assert _auth_error(claimed) is None
        (first,) = await _audit_rows()

        assert await asyncio.to_thread(recovery.main, ["rebind-oidc"]) == 0
        async with fresh_browser(live) as other_browser:
            token = _issue_oidc_setup_token(live)
            started = await _start(other_browser, setup_token=token, reference_currency="USD")
            assert started.status_code == 200, started.text
            async with get_sessionmaker()() as session:
                rows = (
                    (await session.execute(select(OidcLogin).where(OidcLogin.used_at.is_(None))))
                    .scalars()
                    .all()
                )
            assert [(r.claiming, r.reference_currency) for r in rows] == [(True, None)]
            params = _params(started.json()["authorization_url"])
            fake.next_token = {
                "id_token": fake.issue(nonce=params["nonce"]),
                "access_token": "opaque-access-token",
                "token_type": "Bearer",
            }
            assert _auth_error(await _callback(other_browser, state=params["state"])) is None

        async with fresh_browser(live) as third:
            # Bound again: a plain sign-in, with a currency nobody asked for.
            plain = await third.post(
                "/auth/oidc/start", json={"reference_currency": "USD"}, headers=OIDC_ORIGIN
            )
            assert plain.status_code == 200, plain.text
            async with get_sessionmaker()() as session:
                rows = (
                    (await session.execute(select(OidcLogin).where(OidcLogin.used_at.is_(None))))
                    .scalars()
                    .all()
                )
            assert [(r.claiming, r.reference_currency) for r in rows] == [(False, None)]

    assert await _currencies() == {default: "EUR", other: OTHER}
    (still,) = await _audit_rows()
    assert still.id == first.id
    assert len(await _principals()) == 1


# --- invariant S17 --------------------------------------------------------------------


async def _create_administrator(tenant_id: uuid.UUID, *, role: Role = Role.ADMINISTRATOR):
    async with get_sessionmaker()() as session:
        tenant = await session.get(Tenant, tenant_id)
        created = await tenancy.create_principal(
            session, tenant=tenant, role=role, login_name=f"p{uuid.uuid4().hex[:8]}"
        )
        await session.commit()
        return created.principal.id


async def test_a_tenant_is_given_no_administrator_while_it_has_no_reference_currency():
    """S17, where it is checked: the one path that writes a membership. A tenant
    whose row holds no currency, and a tenant with no settings row at all, are each
    refused an administrator by name, while a tenant that has a currency is given
    one beside them, and a user needs none."""
    default = await _default_tenant_id()
    with_currency, bare = await second_tenant("With"), await second_tenant("Bare")
    async with get_sessionmaker()() as session:
        await session.execute(
            text("INSERT INTO tenant_settings (tenant_id, reference_currency) VALUES (:t, 'CHF')"),
            {"t": with_currency},
        )
        await session.commit()

    for tenant_id in (default, bare):
        with pytest.raises(tenancy.InvariantBroken, match="^S17: "):
            await _create_administrator(tenant_id)
    assert await _principals() == []

    await _create_administrator(with_currency)
    await _create_administrator(default, role=Role.USER)
    assert len(await _principals()) == 2
    async with get_sessionmaker()() as session:
        assert await tenancy.has_reference_currency(session, with_currency) is True
        assert await tenancy.has_reference_currency(session, default) is False
        assert await tenancy.has_reference_currency(session, bare) is False


def _s17_query() -> str:
    """The query `docs/schema.md` gives for S17, read from the document."""
    document = (Path(__file__).resolve().parents[2] / "docs/schema.md").read_text(encoding="utf-8")
    found = re.search(r"```sql\n(-- S17: [^\n]*\n.*?)```", document, re.DOTALL)
    assert found, "docs/schema.md has no S17 query"
    return found.group(1)


async def _breaking_s17() -> set[uuid.UUID]:
    async with get_sessionmaker()() as session:
        return set((await session.execute(text(_s17_query()))).scalars())


@pytest.mark.parametrize("path", ["form", "recovery", "provider"])
async def test_the_documents_s17_query_is_empty_after_each_claim_and_finds_a_break(path):
    """The invariant as the document states it, as a query: empty after a claim
    through each path, and it names exactly the tenant whose state is then broken
    by hand: its currency cleared, and its settings row removed."""
    default, other = await _two_tenants()
    assert await _breaking_s17() == set()
    if path == "form":
        async with fresh_client() as browser:
            resp = await browser.post(
                "/auth/setup", json=_setup_body(_issue_setup_token()), headers=ORIGIN
            )
            assert resp.status_code == 200, resp.text
    elif path == "recovery":
        async with get_sessionmaker()() as session:
            await recovery_reset_password(
                session, password=PASSWORD, login_name="admin", reference_currency="EUR"
            )
    else:
        fake = FakeIdp()
        async with oidc_app(fake) as (live, browser):
            token = _issue_oidc_setup_token(live)
            assert _auth_error(await _sign_in(fake, browser, setup_token=token)) is None
    assert await _breaking_s17() == set()

    async with get_sessionmaker()() as session:
        await session.execute(
            text("UPDATE tenant_settings SET reference_currency = NULL WHERE tenant_id = :t"),
            {"t": default},
        )
        await session.commit()
    assert await _breaking_s17() == {default}
    async with get_sessionmaker()() as session:
        await session.execute(
            text("DELETE FROM tenant_settings WHERE tenant_id = :t"), {"t": default}
        )
        await session.commit()
    assert await _breaking_s17() == {default}
    # Put the seeded row back: the suite's teardown resets it, and expects it there.
    async with get_sessionmaker()() as session:
        await session.execute(
            text("INSERT INTO tenant_settings (tenant_id) VALUES (:t)"), {"t": default}
        )
        await session.commit()
