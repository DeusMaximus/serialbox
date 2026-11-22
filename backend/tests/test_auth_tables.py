"""The tenancy and authentication tables (upstream §5.5–upstream §5.6; brief → *Tenancy readiness*;
#2).

What this pins that no other suite does: the shape of the starter template's tables —
the migration seeds **one default tenant and no principal**, the fail-closed
state a fresh install starts in; a principal holds exactly one membership; an
OIDC identity names one principal; every credential belongs to a principal;
the security-event log can carry a tenant key; and nothing here holds a
recoverable secret. Portability is held by construction for now: there is no
CSV declaration yet (M1's), and when there is one, its registry test owns the
"never portable" check.
"""

import uuid

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.db import get_sessionmaker
from app.models import (
    Credential,
    Membership,
    PersonalAccessToken,
    PrincipalRecord,
    Role,
    SecurityEvent,
    Session,
    Tenant,
)
from app.services import tenancy
from tests.conftest import claim_principal, second_tenant


async def test_the_migration_seeds_one_default_tenant_and_no_principal():
    """The state a fresh install fails closed from: one tenant, marked default,
    and nobody who can sign in."""
    async with get_sessionmaker()() as session:
        tenants = (await session.execute(select(Tenant))).scalars().all()
        assert [t.is_default for t in tenants] == [True]
        for model in (PrincipalRecord, Membership, Credential, Session, PersonalAccessToken):
            count = await session.scalar(select(func.count()).select_from(model))
            assert count == 0, f"{model.__tablename__} should be empty on a fresh install"
        assert await tenancy.is_claimed(session) is False


async def test_a_second_default_tenant_is_refused():
    """At most one tenant is the default: what a first claim lands in is a fact
    the database holds, not an id the code assumes."""
    async with get_sessionmaker()() as session:
        session.add(Tenant(name="Another default", is_default=True))
        with pytest.raises(IntegrityError):
            await session.flush()
        await session.rollback()


async def test_a_second_non_default_tenant_is_allowed():
    tenant_id = await second_tenant()
    async with get_sessionmaker()() as session:
        assert (await session.get(Tenant, tenant_id)).is_default is False
        assert (await tenancy.default_tenant(session)).id != tenant_id


async def test_a_principal_holds_exactly_one_membership():
    principal_id, _ = await claim_principal()
    other = await second_tenant()
    async with get_sessionmaker()() as session:
        session.add(Membership(principal_id=principal_id, tenant_id=other, role=Role.USER))
        with pytest.raises(IntegrityError):
            await session.flush()
        await session.rollback()


async def test_an_oidc_identity_names_one_principal():
    await claim_principal(login_name="first", oidc=("https://id.example.com", "subject-1"))
    with pytest.raises(IntegrityError):
        await claim_principal(login_name="second", oidc=("https://id.example.com", "subject-1"))


async def test_an_oidc_identity_is_whole_or_absent():
    async with get_sessionmaker()() as session:
        session.add(PrincipalRecord(login_name="half", oidc_issuer="https://id.example.com"))
        with pytest.raises(IntegrityError):
            await session.flush()
        await session.rollback()


async def test_a_sign_in_name_is_unique_and_stored_lowercased():
    await claim_principal(login_name="admin")
    with pytest.raises(IntegrityError):
        await claim_principal(login_name="admin")
    async with get_sessionmaker()() as session:
        session.add(PrincipalRecord(login_name="Admin"))
        with pytest.raises(IntegrityError):
            await session.flush()
        await session.rollback()


@pytest.mark.parametrize("model", [Credential, Session, PersonalAccessToken])
async def test_every_credential_belongs_to_a_principal(model):
    """No credential without a principal behind it: the column is required and
    the key is enforced."""
    column = model.__table__.columns["principal_id"]
    assert column.nullable is False
    assert {fk.column.table.name for fk in column.foreign_keys} == {"principal"}


async def test_a_role_outside_the_vocabulary_is_refused_by_the_database():
    """Rule 19: the role is text with a CHECK, so the database refuses a value
    the code does not know."""
    principal_id, tenant_id = await claim_principal()
    async with get_sessionmaker()() as session:
        with pytest.raises(IntegrityError):
            await session.execute(
                text(
                    "INSERT INTO membership (id, principal_id, tenant_id, role) "
                    "VALUES (:id, :p, :t, 'owner')"
                ),
                {"id": uuid.uuid4(), "p": principal_id, "t": tenant_id},
            )
        await session.rollback()


async def test_a_tenant_history_references_cannot_be_deleted():
    """Rule 4's shape: a tenant a membership names is retired, never deleted —
    the key is RESTRICT."""
    _, tenant_id = await claim_principal()
    async with get_sessionmaker()() as session:
        with pytest.raises(IntegrityError):
            await session.execute(text("DELETE FROM tenant WHERE id = :t"), {"t": tenant_id})
        await session.rollback()


async def test_secret_columns_are_digests_not_recoverable_secrets():
    """A shape check, not a behaviour one: the token/credential/session tables
    expose only `*_hash` / prefix columns, never a plaintext secret column —
    so a schema drift that added one is caught here (upstream §5.6 credential leakage)."""
    session_columns = set(Session.__table__.columns.keys())
    assert "token_hash" in session_columns
    assert not any(c in session_columns for c in ("token", "secret", "password"))

    pat_columns = set(PersonalAccessToken.__table__.columns.keys())
    assert {"token_prefix", "secret_hash"} <= pat_columns
    assert "secret" not in pat_columns and "token" not in pat_columns

    cred_columns = set(Credential.__table__.columns.keys())
    assert "secret_hash" in cred_columns
    assert "password" not in cred_columns and "secret" not in cred_columns


def test_security_event_is_append_only_carries_no_body_and_can_carry_a_tenant():
    """Audit rows have no `updated_at` (append-only) and no column that would
    hold a request body or a secret — only the who/where/what upstream §5.6 lists —
    and they carry the tenant key wherever an event has one (rules 15, 17)."""
    columns = set(SecurityEvent.__table__.columns.keys())
    assert "updated_at" not in columns
    assert {
        "event_type",
        "tenant_id",
        "principal_id",
        "principal_kind",
        "principal_subject",
        "client_address",
        "target",
    } <= columns
    assert not any(c in columns for c in ("body", "payload", "secret", "token"))
    tenant = SecurityEvent.__table__.columns["tenant_id"]
    assert {fk.column.table.name for fk in tenant.foreign_keys} == {"tenant"}
