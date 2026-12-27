"""A membership's write has its `audit_log` row (#70).

Rules 17 and 16, and `docs/schema.md` → *The audit log*: a membership is a
tenant-owned row and one of the audited tables, so the operation that creates one
writes one `audit_log` row about it, in its transaction, through the one writer
(`app.services.audit_log`). `tenancy.create_principal` is the one path that writes a
membership, and a first claim is its one caller in the server: the setup form, the
first provider sign-in in OIDC mode, and the host-side `recovery reset-password` on
an unclaimed instance.

- **Each claim commits exactly one row about the membership it creates:** a create,
  with the row's whole image after and none before, naming the claimed tenant and the
  membership's own id.
- **Its actor is the claim's** (the owner's decision, 2026-12-04: the source follows
  the credential the row names). Both request claims are `ui`, with the new principal
  and the browser session the claim opens. The recovery claim is `host`, with neither.
- **One operation has one actor:** the membership's row carries the same
  `operation_id`, source, principal and credential as the claim's `tenant_settings`
  row and its person's (#26, `test_claim_person.py`), and the claim writes no other
  audit row.
- **Nothing else writes one:** a refused claim, a claim on a claimed instance, an
  OIDC rebind of the existing administrator, a recovery reset on a claimed instance
  and a sign-in.
- **Nothing of it outlives a claim that fails after it was written:** a fault once
  the claim's audit rows are flushed leaves no membership, no audit row, no session and the
  currency as it was, on each path.

Every test has a second tenant holding a membership of its own, written before the
claim, so a row about the wrong membership, or one row per membership, shows.
"""

from __future__ import annotations

import asyncio
import contextlib
import uuid

import pytest
from sqlalchemy import select

from app.auth import recovery
from app.db import get_sessionmaker
from app.models import AuditLog, Membership, PrincipalRecord, Role, Tenant
from app.models import Session as SessionRow
from app.services import audit, tenancy
from app.services.auth import RecoveryError, recovery_reset_password
from tests.oidc_fake import FakeIdp, oidc_app
from tests.test_auth_local import (
    ORIGIN,
    PASSWORD,
    _issue_setup_token,
    _reset_budget,
    fresh_client,
)
from tests.test_auth_oidc import _auth_error, _callback, _params, _sign_in, _start, fresh_browser
from tests.test_auth_oidc import _issue_setup_token as _issue_oidc_setup_token
from tests.test_reference_currency_claim import _currencies, _setup_body, _two_tenants

pytestmark = pytest.mark.anyio

#: Every column of `membership`, as the image names them: an image that loses or
#: invents a column shows.
MEMBERSHIP_COLUMNS = {"id", "tenant_id", "principal_id", "role", "created_at", "updated_at"}


# --- the state every test starts from, and reads back ---------------------------------


async def _two_tenants_with_a_member() -> tuple[uuid.UUID, uuid.UUID]:
    """The default tenant, unclaimed, and a second tenant holding a currency and one
    user's membership. The user is no administrator, so the instance stays unclaimed,
    and is written straight in, as a fixture: it has no audit row of its own."""
    default, other = await _two_tenants()
    async with get_sessionmaker()() as session:
        await tenancy.create_principal(
            session, tenant=await session.get(Tenant, other), role=Role.USER, login_name="member"
        )
        await session.commit()
    return default, other


async def _membership_rows() -> list[AuditLog]:
    async with get_sessionmaker()() as session:
        rows = await session.execute(select(AuditLog).where(AuditLog.entity_type == "membership"))
        return list(rows.scalars())


async def _every_audit_row() -> list[AuditLog]:
    async with get_sessionmaker()() as session:
        return list((await session.execute(select(AuditLog))).scalars())


async def _administrator(tenant: uuid.UUID) -> tuple[PrincipalRecord, Membership]:
    """The one administrator the claim created in `tenant`, and its membership."""
    async with get_sessionmaker()() as session:
        ((principal, membership),) = (
            await session.execute(
                select(PrincipalRecord, Membership)
                .join(Membership, Membership.principal_id == PrincipalRecord.id)
                .where(Membership.tenant_id == tenant, Membership.role == Role.ADMINISTRATOR)
            )
        ).all()
        return principal, membership


async def _sessions_of(principal_id: uuid.UUID) -> list[SessionRow]:
    async with get_sessionmaker()() as session:
        rows = await session.execute(
            select(SessionRow).where(SessionRow.principal_id == principal_id)
        )
        return list(rows.scalars())


def _the_membership_create(row: AuditLog, membership: Membership) -> None:
    """The row a claim writes about the membership it created: a create of that row,
    in its tenant, with the whole row after and nothing before."""
    assert (row.tenant_id, row.entity_type, row.entity_id) == (
        membership.tenant_id,
        "membership",
        membership.id,
    )
    assert row.action == "create"
    assert row.before is None
    assert row.changeset_id is None and row.changeset_status is None
    assert set(row.after) == MEMBERSHIP_COLUMNS
    assert row.after["id"] == str(membership.id)
    assert row.after["tenant_id"] == str(membership.tenant_id)
    assert row.after["principal_id"] == str(membership.principal_id)
    assert row.after["role"] == "administrator"
    # Columns the database filled in are read back, not left out or null.
    assert row.after["created_at"] == membership.created_at.isoformat()
    assert row.after["updated_at"] == membership.updated_at.isoformat()
    # The server's own sentence for the role, as written here and not read from the
    # code: never the user's, and never built from what the claimer sent.
    assert row.summary == "Administrator membership created"


def _one_operation(rows: list[AuditLog]) -> tuple[AuditLog, AuditLog]:
    """A claim's audit rows: the settings row, the membership's and its person's
    (#26), and no other, sharing one operation and one actor. Returns the first two."""
    by_type = {row.entity_type: row for row in rows}
    assert len(rows) == 3 and set(by_type) == {"tenant_settings", "membership", "people"}, [
        (row.entity_type, row.action) for row in rows
    ]
    settings, membership = by_type["tenant_settings"], by_type["membership"]
    who = ("operation_id", "source", "principal_id", "credential_kind", "credential_id")
    for other in (membership, by_type["people"]):
        assert [getattr(other, k) for k in who] == [getattr(settings, k) for k in who]
    return settings, membership


def _is_the_browsers(row: AuditLog, principal: PrincipalRecord, session: SessionRow) -> None:
    assert (row.source, row.principal_id, row.credential_kind, row.credential_id) == (
        "ui",
        principal.id,
        "session",
        session.id,
    )


def _is_the_hosts(row: AuditLog) -> None:
    assert (row.source, row.principal_id, row.credential_kind, row.credential_id) == (
        "host",
        None,
        None,
        None,
    )


# --- the three claims ------------------------------------------------------------------


async def test_the_setup_form_records_the_membership_it_creates(anon_client):
    default, _ = await _two_tenants_with_a_member()
    resp = await anon_client.post(
        "/auth/setup", json=_setup_body(_issue_setup_token()), headers=ORIGIN
    )
    assert resp.status_code == 200, resp.text
    principal, membership = await _administrator(default)
    (session,) = await _sessions_of(principal.id)
    _, row = _one_operation(await _every_audit_row())
    _the_membership_create(row, membership)
    _is_the_browsers(row, principal, session)


async def test_recovery_records_the_membership_it_creates_as_the_host():
    default, _ = await _two_tenants_with_a_member()
    async with get_sessionmaker()() as session:
        await recovery_reset_password(
            session, password=PASSWORD, login_name="admin", reference_currency="EUR"
        )
    _, membership = await _administrator(default)
    _, row = _one_operation(await _every_audit_row())
    _the_membership_create(row, membership)
    _is_the_hosts(row)


async def test_the_first_provider_sign_in_records_the_membership_it_creates():
    default, _ = await _two_tenants_with_a_member()
    fake = FakeIdp()
    async with oidc_app(fake) as (live, browser):
        token = _issue_oidc_setup_token(live)
        assert _auth_error(await _sign_in(fake, browser, setup_token=token)) is None
    principal, membership = await _administrator(default)
    assert principal.oidc_subject is not None
    (session,) = await _sessions_of(principal.id)
    _, row = _one_operation(await _every_audit_row())
    _the_membership_create(row, membership)
    _is_the_browsers(row, principal, session)


# --- what writes none --------------------------------------------------------------------


async def test_a_refused_setup_claim_records_no_membership(anon_client):
    """A wrong token, a claim that names no currency, and a second claim once the
    instance is claimed: the first two write no membership and no row, and the third
    leaves the first claim's one row as it was."""
    await _two_tenants_with_a_member()
    token = _issue_setup_token()
    wrong = await anon_client.post("/auth/setup", json=_setup_body("not-the-token"), headers=ORIGIN)
    assert wrong.status_code == 403, wrong.text
    _reset_budget()  # the wrong token cost an attempt; the claims below are not about that
    none = await anon_client.post(
        "/auth/setup", json=_setup_body(token, reference_currency=None), headers=ORIGIN
    )
    assert none.status_code == 422, none.text
    assert await _every_audit_row() == []

    claimed = await anon_client.post("/auth/setup", json=_setup_body(token), headers=ORIGIN)
    assert claimed.status_code == 200, claimed.text
    (first,) = await _membership_rows()
    async with fresh_client() as browser:
        again = await browser.post(
            "/auth/setup",
            json=_setup_body(_issue_setup_token(), login_name="second"),
            headers=ORIGIN,
        )
    assert again.status_code == 410, again.text
    assert [row.id for row in await _membership_rows()] == [first.id]


async def test_a_refused_recovery_claim_records_no_membership():
    await _two_tenants_with_a_member()
    async with get_sessionmaker()() as session:
        with pytest.raises(RecoveryError):
            # An unclaimed instance, and no sign-in name for its first administrator.
            await recovery_reset_password(session, password=PASSWORD, reference_currency="EUR")
    assert await _every_audit_row() == []


async def test_a_refused_provider_claim_records_no_membership():
    """A first sign-in whose callback the provider refuses creates nobody."""
    await _two_tenants_with_a_member()
    fake = FakeIdp()
    async with oidc_app(fake) as (live, browser):
        token = _issue_oidc_setup_token(live)
        started = await _start(browser, setup_token=token)
        assert started.status_code == 200, started.text
        params = _params(started.json()["authorization_url"])
        refused = await _callback(browser, state=params["state"], code=None, error="access_denied")
        assert _auth_error(refused) is not None
    assert await _every_audit_row() == []


async def test_a_rebind_and_a_sign_in_record_no_membership():
    """The administrator exists and is rebound to an identity: the principal changes
    and its membership does not, so no membership row is written. Nor by a sign-in."""
    await _two_tenants_with_a_member()
    fake = FakeIdp()
    async with oidc_app(fake) as (live, browser):
        token = _issue_oidc_setup_token(live)
        assert _auth_error(await _sign_in(fake, browser, setup_token=token)) is None
        (first,) = await _membership_rows()
        assert await asyncio.to_thread(recovery.main, ["rebind-oidc"]) == 0
        async with fresh_browser(live) as other:
            token = _issue_oidc_setup_token(live)
            assert _auth_error(await _sign_in(fake, other, setup_token=token)) is None
        async with fresh_browser(live) as third:
            assert _auth_error(await _sign_in(fake, third)) is None
    assert [row.id for row in await _membership_rows()] == [first.id]
    assert len(await _every_audit_row()) == 3


async def test_a_recovery_reset_on_a_claimed_instance_records_no_membership(anon_client):
    await _two_tenants_with_a_member()
    claimed = await anon_client.post(
        "/auth/setup", json=_setup_body(_issue_setup_token()), headers=ORIGIN
    )
    assert claimed.status_code == 200, claimed.text
    (first,) = await _membership_rows()
    async with get_sessionmaker()() as session:
        await recovery_reset_password(session, password="another-long-passphrase")
    async with fresh_client() as browser:
        signed_in = await browser.post(
            "/auth/login",
            json={"login_name": "admin", "password": "another-long-passphrase"},
            headers=ORIGIN,
        )
        assert signed_in.status_code == 200, signed_in.text
    assert [row.id for row in await _membership_rows()] == [first.id]
    assert len(await _every_audit_row()) == 3


# --- a claim that fails after its rows are written -------------------------------------


class _Fault(Exception):
    """Raised by the probe below, and by nothing else."""


@pytest.fixture
def fault_after_both_rows(monkeypatch) -> list[int]:
    """The claim's next security event, once its session holds the claim's three audit
    rows (the settings', the membership's and the person's), raises instead of
    writing. Every claim path writes one after recording them (`auth.setup_claimed`,
    `auth.recovery_run`, or a revocation on the way to it), so the fault lands after
    the rows are flushed and before the commit. Returns the counts seen when it fired:
    a probe that never fired proves nothing."""
    fired: list[int] = []
    original = audit.record_event

    async def record_event(session, *args, **kwargs):
        rows = (await session.execute(select(AuditLog))).scalars().all()
        if len(rows) == 3:
            fired.append(len(rows))
            raise _Fault
        return await original(session, *args, **kwargs)

    monkeypatch.setattr(audit, "record_event", record_event)
    return fired


async def _nothing_was_kept(default: uuid.UUID, other: uuid.UUID) -> None:
    assert await _every_audit_row() == []
    assert await _currencies() == {default: None, other: "CHF"}
    async with get_sessionmaker()() as session:
        kept = await session.execute(select(Membership).where(Membership.tenant_id == default))
        assert kept.scalars().all() == []
        assert (await session.execute(select(SessionRow))).scalars().all() == []


async def test_a_setup_claim_that_fails_after_its_rows_keeps_none(
    anon_client, fault_after_both_rows
):
    default, other = await _two_tenants_with_a_member()
    resp = await anon_client.post(
        "/auth/setup", json=_setup_body(_issue_setup_token()), headers=ORIGIN
    )
    assert resp.status_code == 500, resp.text
    assert fault_after_both_rows == [3]
    await _nothing_was_kept(default, other)


async def test_a_recovery_claim_that_fails_after_its_rows_keeps_none(fault_after_both_rows):
    default, other = await _two_tenants_with_a_member()
    async with get_sessionmaker()() as session:
        with pytest.raises(_Fault):
            await recovery_reset_password(
                session, password=PASSWORD, login_name="admin", reference_currency="EUR"
            )
    assert fault_after_both_rows == [3]
    await _nothing_was_kept(default, other)


async def test_a_provider_claim_that_fails_after_its_rows_keeps_none(fault_after_both_rows):
    default, other = await _two_tenants_with_a_member()
    fake = FakeIdp()
    async with oidc_app(fake) as (live, browser):
        token = _issue_oidc_setup_token(live)
        with contextlib.suppress(_Fault):
            await _sign_in(fake, browser, setup_token=token)
    assert fault_after_both_rows == [3]
    await _nothing_was_kept(default, other)
