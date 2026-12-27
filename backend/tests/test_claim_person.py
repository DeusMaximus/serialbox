"""Claiming creates the administrator's person (#26).

`docs/schema.md` → *Whose is it?*: every membership has a person, and the operation
that creates a membership creates or links its person in the same transaction.
`tenancy.create_principal` is the one path that writes a membership, so it writes the
person too, and holds the tenant to invariant S12 (every membership has a person who
is not archived) once both rows are written. A first claim is its one caller in the
server: the setup form, the first provider sign-in in OIDC mode, and the host-side
`recovery reset-password` on an unclaimed instance.

- **Each claim leaves exactly one person, linked to the membership it creates, in the
  claimed tenant**, named as the interface names the principal: the sign-in name in
  local mode, the provider's display name in OIDC mode, and the role's name
  (`Administrator`) when the provider sends none.
- **Its audit row** (rule 17) is a create, with the row's whole image after and none
  before, in the claim's one operation, under the claim's actor: `ui` with the new
  principal and the session the claim opens for the two request claims, `host` with
  neither for the recovery command.
- **A claim that fails leaves no person and no membership:** a refused claim, and a
  fault once all three of the claim's audit rows are flushed, on each path.
- **A second tenant's administrator gets its own person and touches nothing in the
  first,** with two tenants that each hold a membership.
- **S12 is checked where a membership is written:** a tenant already holding a
  membership with no person, or with an archived one, is given no other membership,
  and a tenant beside it is.

Every test has a second tenant holding a member and the member's person, written
before the claim, so a person in the wrong tenant, or one person per membership, shows.
"""

from __future__ import annotations

import contextlib
import uuid

import pytest
from sqlalchemy import select, text

from app.db import get_sessionmaker
from app.models import AuditLog, Membership, Person, PrincipalRecord, Role, Tenant
from app.models import Session as SessionRow
from app.services import audit, tenancy
from app.services.auth import RecoveryError, recovery_reset_password
from tests.conftest import claim_principal
from tests.oidc_fake import FakeIdp, oidc_app
from tests.test_auth_local import ORIGIN, PASSWORD, _issue_setup_token, _reset_budget
from tests.test_auth_oidc import _auth_error, _callback, _params, _sign_in, _start
from tests.test_auth_oidc import _issue_setup_token as _issue_oidc_setup_token
from tests.test_reference_currency_claim import _setup_body, _two_tenants

pytestmark = pytest.mark.anyio

#: Every column of `people`, as the image names them: an image that loses or invents a
#: column shows. Written out here, not read from the model.
PERSON_COLUMNS = {
    "id",
    "tenant_id",
    "name",
    "membership_id",
    "notes",
    "archived_at",
    "created_at",
    "updated_at",
}
#: The person's audit summary: the server's own sentence, never the person's name.
PERSON_CREATED = "Person created for a new membership"


# --- the state every test starts from, and reads back ---------------------------------


async def _two_tenants_with_a_member() -> tuple[uuid.UUID, uuid.UUID]:
    """The default tenant, unclaimed, and a second tenant holding a currency and one
    user's membership, with its person. The user is no administrator, so the instance
    stays unclaimed, and is written through the tenancy service as a fixture: its rows
    have no audit row of their own."""
    default, other = await _two_tenants()
    async with get_sessionmaker()() as session:
        await tenancy.create_principal(
            session, tenant=await session.get(Tenant, other), role=Role.USER, login_name="member"
        )
        await session.commit()
    return default, other


async def _people() -> list[Person]:
    async with get_sessionmaker()() as session:
        return list((await session.execute(select(Person))).scalars())


async def _memberships() -> list[Membership]:
    async with get_sessionmaker()() as session:
        return list((await session.execute(select(Membership))).scalars())


async def _every_audit_row() -> list[AuditLog]:
    async with get_sessionmaker()() as session:
        return list((await session.execute(select(AuditLog))).scalars())


async def _administrator(tenant: uuid.UUID) -> tuple[PrincipalRecord, Membership]:
    """The one administrator in `tenant`, and its membership."""
    async with get_sessionmaker()() as session:
        ((principal, membership),) = (
            await session.execute(
                select(PrincipalRecord, Membership)
                .join(Membership, Membership.principal_id == PrincipalRecord.id)
                .where(Membership.tenant_id == tenant, Membership.role == Role.ADMINISTRATOR)
            )
        ).all()
        return principal, membership


async def _session_of(principal_id: uuid.UUID) -> SessionRow:
    async with get_sessionmaker()() as session:
        (row,) = (
            await session.execute(select(SessionRow).where(SessionRow.principal_id == principal_id))
        ).scalars()
        return row


def _image(row) -> tuple:
    """A row's every column, for a before-and-after comparison."""
    return tuple(getattr(row, column.key) for column in row.__mapper__.column_attrs)


async def _the_claimed_person(default: uuid.UUID, other: uuid.UUID, membership: Membership):
    """Exactly one person per membership: the member's in the second tenant, and one
    for the claim's membership, in the claimed tenant, linked to it, current. Returns
    the claim's."""
    people = await _people()
    by_membership = {person.membership_id: person for person in people}
    assert len(people) == 2 and len(by_membership) == 2, [
        (p.tenant_id, p.membership_id) for p in people
    ]
    person = by_membership[membership.id]
    assert person.tenant_id == default == membership.tenant_id
    assert person.archived_at is None and person.notes is None
    (member,) = [p for p in people if p is not person]
    assert member.tenant_id == other and member.name == "member"
    return person


def _the_claims_rows(rows: list[AuditLog]) -> dict[str, AuditLog]:
    """A claim's audit rows: its settings row, its membership's and its person's, and
    no other, sharing one operation and one actor. By entity type."""
    by_type = {row.entity_type: row for row in rows}
    assert len(rows) == 3 and set(by_type) == {"tenant_settings", "membership", "people"}, [
        (row.entity_type, row.action) for row in rows
    ]
    who = ("operation_id", "source", "principal_id", "credential_kind", "credential_id")
    assert len({tuple(getattr(row, k) for k in who) for row in rows}) == 1
    return by_type


def _the_person_create(row: AuditLog, person: Person) -> None:
    """The row a claim writes about the person it created: a create of that row, in
    its tenant, with the whole row after and nothing before."""
    assert (row.tenant_id, row.entity_type, row.entity_id) == (
        person.tenant_id,
        "people",
        person.id,
    )
    assert row.action == "create"
    assert row.before is None
    assert row.changeset_id is None and row.changeset_status is None
    assert set(row.after) == PERSON_COLUMNS
    assert row.after["id"] == str(person.id)
    assert row.after["tenant_id"] == str(person.tenant_id)
    assert row.after["membership_id"] == str(person.membership_id)
    assert row.after["name"] == person.name
    assert row.after["notes"] is None and row.after["archived_at"] is None
    # Columns the database filled in are read back, not left out or null.
    assert row.after["created_at"] == person.created_at.isoformat()
    assert row.after["updated_at"] == person.updated_at.isoformat()
    assert row.summary == PERSON_CREATED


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


@pytest.mark.parametrize("typed", ["admin", "  Admin "])
async def test_the_setup_form_creates_the_administrators_person(anon_client, typed):
    """Named by the sign-in name as stored: trimmed and lower case, whatever was typed."""
    default, other = await _two_tenants_with_a_member()
    resp = await anon_client.post(
        "/auth/setup", json=_setup_body(_issue_setup_token(), login_name=typed), headers=ORIGIN
    )
    assert resp.status_code == 200, resp.text
    principal, membership = await _administrator(default)
    person = await _the_claimed_person(default, other, membership)
    assert person.name == principal.login_name == "admin"
    rows = _the_claims_rows(await _every_audit_row())
    _the_person_create(rows["people"], person)
    _is_the_browsers(rows["people"], principal, await _session_of(principal.id))


@pytest.mark.parametrize("typed", ["admin", "  Admin "])
async def test_recovery_creates_the_administrators_person_as_the_host(typed):
    default, other = await _two_tenants_with_a_member()
    async with get_sessionmaker()() as session:
        await recovery_reset_password(
            session, password=PASSWORD, login_name=typed, reference_currency="EUR"
        )
    principal, membership = await _administrator(default)
    person = await _the_claimed_person(default, other, membership)
    assert person.name == principal.login_name == "admin"
    rows = _the_claims_rows(await _every_audit_row())
    _the_person_create(rows["people"], person)
    _is_the_hosts(rows["people"])


@pytest.mark.parametrize(
    ("claims", "named"),
    [
        # The provider's display name, as the identity line shows it: the email first.
        ({}, "owner@example.test"),
        ({"email": None, "name": "  Alex Example "}, "Alex Example"),
        # A provider that sends none: no sign-in name either, so the fixed word.
        ({"email": None}, "Administrator"),
        ({"email": "   "}, "Administrator"),
    ],
)
async def test_the_first_provider_sign_in_creates_the_administrators_person(claims, named):
    default, other = await _two_tenants_with_a_member()
    fake = FakeIdp()
    async with oidc_app(fake) as (live, browser):
        token = _issue_oidc_setup_token(live)
        assert _auth_error(await _sign_in(fake, browser, setup_token=token, **claims)) is None
    principal, membership = await _administrator(default)
    assert principal.oidc_subject is not None and principal.login_name is None
    person = await _the_claimed_person(default, other, membership)
    assert person.name == named
    rows = _the_claims_rows(await _every_audit_row())
    _the_person_create(rows["people"], person)
    _is_the_browsers(rows["people"], principal, await _session_of(principal.id))


# --- a claim that fails ------------------------------------------------------------------


async def _nothing_was_kept(default: uuid.UUID) -> None:
    """The claimed tenant holds no person and no membership, and nothing was audited.
    The second tenant's member and person are as the fixture wrote them."""
    assert await _every_audit_row() == []
    for row in (*await _people(), *await _memberships()):
        assert row.tenant_id != default


async def test_a_refused_setup_claim_creates_no_person(anon_client):
    """A wrong token and a claim that names no currency."""
    default, _ = await _two_tenants_with_a_member()
    token = _issue_setup_token()
    wrong = await anon_client.post("/auth/setup", json=_setup_body("not-the-token"), headers=ORIGIN)
    assert wrong.status_code == 403, wrong.text
    _reset_budget()
    none = await anon_client.post(
        "/auth/setup", json=_setup_body(token, reference_currency=None), headers=ORIGIN
    )
    assert none.status_code == 422, none.text
    await _nothing_was_kept(default)


async def test_a_refused_recovery_claim_creates_no_person():
    default, _ = await _two_tenants_with_a_member()
    async with get_sessionmaker()() as session:
        with pytest.raises(RecoveryError):
            await recovery_reset_password(session, password=PASSWORD, reference_currency="EUR")
    await _nothing_was_kept(default)


async def test_a_refused_provider_claim_creates_no_person():
    default, _ = await _two_tenants_with_a_member()
    fake = FakeIdp()
    async with oidc_app(fake) as (live, browser):
        started = await _start(browser, setup_token=_issue_oidc_setup_token(live))
        assert started.status_code == 200, started.text
        params = _params(started.json()["authorization_url"])
        refused = await _callback(browser, state=params["state"], code=None, error="access_denied")
        assert _auth_error(refused) is not None
    await _nothing_was_kept(default)


class _Fault(Exception):
    """Raised by the probe below, and by nothing else."""


@pytest.fixture
def fault_after_the_rows(monkeypatch) -> list[int]:
    """The claim's next security event, once its session holds a person in the claimed
    tenant and the claim's three audit rows, raises instead of writing. Every claim
    path writes one after recording them, so the fault lands after the person and its
    row are flushed and before the commit. Returns what it saw when it fired: a probe
    that never fired proves nothing."""
    fired: list[int] = []
    original = audit.record_event

    async def record_event(session, *args, **kwargs):
        rows = (await session.execute(select(AuditLog))).scalars().all()
        people = (await session.execute(select(Person))).scalars().all()
        if len(rows) == 3 and len(people) == 2:
            fired.append(len(rows))
            raise _Fault
        return await original(session, *args, **kwargs)

    monkeypatch.setattr(audit, "record_event", record_event)
    return fired


async def test_a_setup_claim_that_fails_after_its_rows_keeps_no_person(
    anon_client, fault_after_the_rows
):
    default, _ = await _two_tenants_with_a_member()
    resp = await anon_client.post(
        "/auth/setup", json=_setup_body(_issue_setup_token()), headers=ORIGIN
    )
    assert resp.status_code == 500, resp.text
    assert fault_after_the_rows == [3]
    await _nothing_was_kept(default)


async def test_a_recovery_claim_that_fails_after_its_rows_keeps_no_person(fault_after_the_rows):
    default, _ = await _two_tenants_with_a_member()
    async with get_sessionmaker()() as session:
        with pytest.raises(_Fault):
            await recovery_reset_password(
                session, password=PASSWORD, login_name="admin", reference_currency="EUR"
            )
    assert fault_after_the_rows == [3]
    await _nothing_was_kept(default)


async def test_a_provider_claim_that_fails_after_its_rows_keeps_no_person(fault_after_the_rows):
    default, _ = await _two_tenants_with_a_member()
    fake = FakeIdp()
    async with oidc_app(fake) as (live, browser):
        with contextlib.suppress(_Fault):
            await _sign_in(fake, browser, setup_token=_issue_oidc_setup_token(live))
    assert fault_after_the_rows == [3]
    await _nothing_was_kept(default)


# --- two tenants --------------------------------------------------------------------------


async def test_a_second_tenants_administrator_gets_its_own_person_and_touches_nothing_in_the_first(
    anon_client,
):
    """The default tenant claimed through the setup form; then the second tenant, which
    holds a member already, given an administrator through the one path that writes a
    membership. Its person is in its own tenant and linked to its own membership, and
    the first tenant's people, memberships and audit rows are as they were."""
    default, other = await _two_tenants_with_a_member()
    resp = await anon_client.post(
        "/auth/setup", json=_setup_body(_issue_setup_token()), headers=ORIGIN
    )
    assert resp.status_code == 200, resp.text

    def first(rows):
        return sorted(_image(row) for row in rows if row.tenant_id == default)

    before = (first(await _people()), first(await _memberships()), first(await _every_audit_row()))
    assert [len(part) for part in before] == [1, 1, 3]

    principal_id, _ = await claim_principal(login_name="second-admin", tenant_id=other)

    after = (first(await _people()), first(await _memberships()), first(await _every_audit_row()))
    assert after == before
    _, membership = await _administrator(other)
    assert membership.principal_id == principal_id
    ours = [p for p in await _people() if p.tenant_id == other]
    assert sorted(p.name for p in ours) == ["member", "second-admin"]
    (person,) = [p for p in ours if p.membership_id == membership.id]
    assert person.name == "second-admin" and person.archived_at is None


# --- invariant S12, where a membership is written ----------------------------------------


@pytest.mark.parametrize("state", ["no person", "an archived person"])
async def test_a_tenant_with_a_membership_and_no_current_person_is_given_no_other(state):
    """A membership the claim's person never reached (an instance claimed before #26,
    or a person archived since): the tenant is refused another membership, naming S12,
    and nothing is written. A tenant beside it is given one all the same."""
    default, other = await _two_tenants_with_a_member()
    (member,) = await _memberships()
    async with get_sessionmaker()() as session:
        if state == "no person":
            await session.execute(
                text("DELETE FROM people WHERE membership_id = :m"), {"m": member.id}
            )
        else:
            await session.execute(
                text("UPDATE people SET archived_at = now() WHERE membership_id = :m"),
                {"m": member.id},
            )
        await session.commit()
    async with get_sessionmaker()() as session:
        assert await tenancy.memberships_without_a_person(session, other) == 1
        assert await tenancy.memberships_without_a_person(session, default) == 0
        with pytest.raises(tenancy.InvariantBroken, match=r"^S12: "):
            await tenancy.create_principal(
                session, tenant=await session.get(Tenant, other), role=Role.USER, login_name="u2"
            )
    assert [m.id for m in await _memberships()] == [member.id]
    assert len(await _people()) == (0 if state == "no person" else 1)

    principal_id, _ = await claim_principal(login_name="beside", tenant_id=default)
    _, membership = await _administrator(default)
    assert membership.principal_id == principal_id
    (person,) = [p for p in await _people() if p.tenant_id == default]
    assert person.membership_id == membership.id


@pytest.mark.parametrize(
    ("role", "named"), [(Role.ADMINISTRATOR, "Administrator"), (Role.USER, "User")]
)
async def test_a_principal_with_no_name_gives_its_person_its_roles(role, named):
    """No sign-in name and no display name: the person is named by the membership's
    role, never by another role's word."""
    _, other = await _two_tenants_with_a_member()
    async with get_sessionmaker()() as session:
        created = await tenancy.create_principal(
            session,
            tenant=await session.get(Tenant, other),
            role=role,
            oidc_issuer="https://idp.example.test",
            oidc_subject="no-name",
        )
        await session.commit()
    assert created.person.after["name"] == named
    (person,) = [p for p in await _people() if p.name != "member"]
    assert (person.tenant_id, person.name) == (other, named)
