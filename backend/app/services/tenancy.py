"""Tenants, principals and memberships — the service layer (rule 15; #2).

The one place outside the migrations that knows how a caller's tenant is found.
Nothing here reads a tenant or a principal by a fixed id, and nothing assumes
there is one of either:

- the tenant a first claim lands in is the row the database marks `is_default`
  (one at most, by a partial unique index), read by `default_tenant`;
- a principal's tenant and role are its membership's (`membership_of`), and a
  request carries both from the resolver onwards (`app.auth.principal`);
- "is the instance claimed" is "does any administrator membership exist", not
  "is row 1 filled in";
- the administrators are a list (`administrators`), and a caller that needs one
  of them (the recovery command, an OIDC rebind) names it or is refused when
  the choice is ambiguous.

This module writes nothing on its own behalf beyond `create_principal`, and its
callers hold the write gate (rule 18) before they read what they decide from.
`create_principal` is the one path that writes a membership, so it is where the two
invariants that read the rows of `membership` are checked: S17, a tenant is given an
administrator only once it has a reference currency (#58), and S12, every membership
has a person who is not archived (`docs/schema.md` → *The invariants*). It creates
the membership's person in the same transaction (#26; `docs/schema.md` → *Whose is
it?*). It hands back the membership's and the person's audit rows as writes not yet
recorded (`NewPrincipal.membership`, `NewPrincipal.person`), which its caller records
with the operation's other rows once it knows who wrote (rule 17; #70): a claim opens
the session its rows name after this has run.
The design of these tables is *Schema design*'s (#3); their signed-off form
lands in revision 001 (#4).
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import error_codes
from app.auth import Principal
from app.exceptions import InvalidInputError
from app.models import Membership, Person, PrincipalRecord, Role, Tenant, TenantSettings
from app.services import audit_log, visibility

#: A sign-in name: what local password sign-in names a principal by. Short,
#: case-insensitive (stored lowercased), and from a small alphabet so it reads
#: the same in a log line, a URL and a shell.
LOGIN_NAME_RE = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")

_MISSING_DEFAULT_TENANT = (
    "the default tenant is missing — migrations create it; run `alembic upgrade head`"
)
_S17 = (
    "S17: a tenant is given an administrator only once it has a reference currency — "
    "the operation that claims it writes the one somebody chose first"
)
_S12 = (
    "S12: every membership has a person who is not archived — "
    "the operation that creates a membership creates its person"
)
#: The membership's audit summary, by role: the server's own sentence.
_MEMBERSHIP_CREATED = {
    Role.ADMINISTRATOR: "Administrator membership created",
    Role.USER: "User membership created",
}
#: The person's audit summary: the server's own sentence, never the person's name.
_PERSON_CREATED = "Person created for a new membership"
#: A new membership's person's name when the sign-in gives none, by role: a principal
#: bound at a provider that sent no email, name or preferred username, and with no
#: sign-in name. `people.name` is never null, and this names the role, not a person.
UNNAMED_PERSON = {
    Role.ADMINISTRATOR: "Administrator",
    Role.USER: "User",
}
_LOGIN_NAME_INVALID = (
    "A sign-in name is 1 to 64 letters, digits, dots, hyphens or underscores, "
    "starting with a letter or digit."
)


class InvariantBroken(RuntimeError):
    """A write would leave the stored state breaking one of the invariants the
    service holds (`docs/schema.md` → *The invariants*). The message names it. A
    defect in the operation that tried, never a client's error."""


@dataclass(frozen=True)
class Caller:
    """What a principal record resolves to for a request: the principal, the
    tenant its membership names, and the role it holds there."""

    principal_id: uuid.UUID
    tenant_id: uuid.UUID
    role: Role


@dataclass(frozen=True)
class NewPrincipal:
    """What `create_principal` wrote: the principal, and its membership's audit row,
    and its person's, which the caller records (`audit_log.record`) before it commits.
    The principal is a sign-in table's row, in the security-event log; the membership
    and the person are the tenant's, in the audit log (rule 17)."""

    principal: PrincipalRecord
    membership: audit_log.Write
    person: audit_log.Write


def canonical_login_name(raw: str) -> str:
    """The stored form of a sign-in name, or the 422 naming the field."""
    value = raw.strip().lower()
    if not LOGIN_NAME_RE.fullmatch(value):
        raise InvalidInputError(
            _LOGIN_NAME_INVALID,
            code=error_codes.AUTH_LOGIN_NAME_INVALID,
            params={"field": "login_name"},
        )
    return value


async def default_tenant(session: AsyncSession) -> Tenant:
    """The tenant the migration created for this instance — where a first claim
    lands. Deployment breakage, not client error, when it is missing."""
    row = (
        await session.execute(select(Tenant).where(Tenant.is_default.is_(True)))
    ).scalar_one_or_none()
    if row is None:
        raise RuntimeError(_MISSING_DEFAULT_TENANT)
    return row


async def membership_of(session: AsyncSession, principal_id: uuid.UUID) -> Membership | None:
    """The principal's membership — exactly one per principal for now."""
    return (
        await session.execute(select(Membership).where(Membership.principal_id == principal_id))
    ).scalar_one_or_none()


async def caller_for(session: AsyncSession, principal_id: uuid.UUID) -> Caller | None:
    """The principal, its tenant and its role, or None for a principal with no
    membership (which then holds no scope and is refused like a stale
    credential)."""
    membership = await membership_of(session, principal_id)
    if membership is None:
        return None
    return Caller(principal_id=principal_id, tenant_id=membership.tenant_id, role=membership.role)


async def is_claimed(session: AsyncSession) -> bool:
    """Whether any principal holds an administrator membership. A fresh
    instance has none: claiming it creates the first."""
    return bool(await session.scalar(select(exists().where(Membership.role == Role.ADMINISTRATOR))))


async def administrators(
    session: AsyncSession, *, tenant_id: uuid.UUID | None = None
) -> list[PrincipalRecord]:
    """Every principal holding an administrator membership — in `tenant_id`, or
    in any tenant — oldest first. A list, never "the" administrator."""
    query = (
        select(PrincipalRecord)
        .join(Membership, Membership.principal_id == PrincipalRecord.id)
        .where(Membership.role == Role.ADMINISTRATOR)
        .order_by(PrincipalRecord.created_at, PrincipalRecord.id)
    )
    if tenant_id is not None:
        query = query.where(Membership.tenant_id == tenant_id)
    return list((await session.execute(query)).scalars())


async def principal_by_login_name(session: AsyncSession, login_name: str) -> PrincipalRecord | None:
    return (
        await session.execute(
            select(PrincipalRecord).where(PrincipalRecord.login_name == login_name)
        )
    ).scalar_one_or_none()


async def principal_by_identity(
    session: AsyncSession, *, issuer: str, subject: str, for_update: bool = False
) -> PrincipalRecord | None:
    query = select(PrincipalRecord).where(
        PrincipalRecord.oidc_issuer == issuer, PrincipalRecord.oidc_subject == subject
    )
    if for_update:
        query = query.with_for_update()
    return (await session.execute(query)).scalar_one_or_none()


async def has_reference_currency(session: AsyncSession, tenant_id: uuid.UUID) -> bool:
    """Invariant S17's other half: whether `tenant_id`'s settings row holds a
    reference currency. A tenant with no settings row has none."""
    return bool(
        await session.scalar(
            select(
                exists().where(
                    TenantSettings.tenant_id == tenant_id,
                    TenantSettings.reference_currency.is_not(None),
                )
            )
        )
    )


def person_name(*, role: Role, login_name: str | None, display_name: str | None) -> str:
    """The name a new membership's person is given: what the interface shows for the
    principal (the provider's display name, else the sign-in name), or the role's
    `UNNAMED_PERSON` when it has neither. Both are stored trimmed and never blank."""
    return display_name or login_name or UNNAMED_PERSON[role]


async def memberships_without_a_person(
    session: AsyncSession, tenant_id: uuid.UUID, *, principal: Principal | None = None
) -> int:
    """Invariant S12's query in `tenant_id`: how many of its memberships have no person
    who is not archived (`docs/schema.md` → *What breaks each one*)."""
    # Claims have no principal yet. A signed-in inventory writer uses the same
    # predicate on the rows the visibility rule gives it.
    memberships = (
        select(Membership) if principal is None else visibility.visible(principal, Membership)
    )
    people = select(Person) if principal is None else visibility.visible(principal, Person)
    linked = people.where(
        Person.tenant_id == Membership.tenant_id,
        Person.membership_id == Membership.id,
        Person.archived_at.is_(None),
    ).exists()
    return (
        await session.scalar(
            memberships.with_only_columns(func.count(), maintain_column_froms=True).where(
                Membership.tenant_id == tenant_id, ~linked
            )
        )
    ) or 0


async def create_principal(
    session: AsyncSession,
    *,
    tenant: Tenant,
    role: Role,
    login_name: str | None = None,
    oidc_issuer: str | None = None,
    oidc_subject: str | None = None,
    display_name: str | None = None,
) -> NewPrincipal:
    """A principal, its one membership, in `tenant` with `role`, and the membership's
    person, in the same tenant and the caller's transaction (#26). The caller holds the
    write gate, records the membership's and the person's audit rows and commits. An
    administrator is refused while the tenant has no reference currency (invariant
    S17): a first claim writes the chosen one before it calls this. Once both rows are
    written the tenant's memberships are held to invariant S12."""
    if role == Role.ADMINISTRATOR and not await has_reference_currency(session, tenant.id):
        raise InvariantBroken(_S17)
    principal = PrincipalRecord(
        login_name=login_name,
        oidc_issuer=oidc_issuer,
        oidc_subject=oidc_subject,
        display_name=display_name,
    )
    session.add(principal)
    await session.flush()
    membership = Membership(principal_id=principal.id, tenant_id=tenant.id, role=role)
    session.add(membership)
    await session.flush()
    person = Person(
        tenant_id=tenant.id,
        membership_id=membership.id,
        name=person_name(role=role, login_name=login_name, display_name=display_name),
    )
    session.add(person)
    # The flush reads back what the database fills in (`id`, the timestamps), so each
    # image is the row as stored.
    await session.flush()
    if await memberships_without_a_person(session, tenant.id):
        raise InvariantBroken(_S12)
    return NewPrincipal(
        principal=principal,
        membership=audit_log.created(
            tenant_id=tenant.id,
            entity_type=Membership.__tablename__,
            entity_id=membership.id,
            summary=_MEMBERSHIP_CREATED[role],
            after=audit_log.image(membership),
        ),
        person=audit_log.created(
            tenant_id=tenant.id,
            entity_type=Person.__tablename__,
            entity_id=person.id,
            summary=_PERSON_CREATED,
            after=audit_log.image(person),
        ),
    )
