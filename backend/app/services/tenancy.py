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
The design of these tables is *Schema design*'s (#3); their signed-off form
lands in revision 001 (#4).
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import error_codes
from app.exceptions import InvalidInputError
from app.models import Membership, PrincipalRecord, Role, Tenant

#: A sign-in name: what local password sign-in names a principal by. Short,
#: case-insensitive (stored lowercased), and from a small alphabet so it reads
#: the same in a log line, a URL and a shell.
LOGIN_NAME_RE = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")

_MISSING_DEFAULT_TENANT = (
    "the default tenant is missing — migrations create it; run `alembic upgrade head`"
)
_LOGIN_NAME_INVALID = (
    "A sign-in name is 1 to 64 letters, digits, dots, hyphens or underscores, "
    "starting with a letter or digit."
)


@dataclass(frozen=True)
class Caller:
    """What a principal record resolves to for a request: the principal, the
    tenant its membership names, and the role it holds there."""

    principal_id: uuid.UUID
    tenant_id: uuid.UUID
    role: Role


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


async def create_principal(
    session: AsyncSession,
    *,
    tenant: Tenant,
    role: Role,
    login_name: str | None = None,
    oidc_issuer: str | None = None,
    oidc_subject: str | None = None,
    display_name: str | None = None,
) -> PrincipalRecord:
    """A principal and its one membership, in `tenant` with `role`. The caller
    holds the write gate and commits."""
    principal = PrincipalRecord(
        login_name=login_name,
        oidc_issuer=oidc_issuer,
        oidc_subject=oidc_subject,
        display_name=display_name,
    )
    session.add(principal)
    await session.flush()
    session.add(Membership(principal_id=principal.id, tenant_id=tenant.id, role=role))
    await session.flush()
    return principal
