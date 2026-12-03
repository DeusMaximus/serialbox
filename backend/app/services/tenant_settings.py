"""A tenant's settings — the service layer (`docs/schema.md` → `tenant_settings`).

For now one setting has a writer: the **reference currency**, which is one somebody
chose (#58; rule 6). No setting, template line or default names a currency. The
seeded row holds none, and the operation that gives a tenant its first administrator
writes the code that whoever claims chose, in the same transaction:

1. `canonical_reference_currency` judges the submitted code, the one predicate
   every writer uses (the setup form, the OIDC start, the recovery command);
2. `choose_reference_currency` writes it to the tenant's row, **before** the
   administrator is created, because `tenancy.create_principal` refuses to give a
   tenant an administrator while it has no currency (invariant S17);
3. `ChosenCurrency.record` writes the `audit_log` row once the claim knows who
   wrote: the new principal under the session the claim opens, or the host.

Nothing here clears a currency, and nothing writes one outside a first claim. A
screen that shows and changes it is a later issue.

Callers hold the write gate (rule 18) before they read what they decide from.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app import error_codes
from app.exceptions import InvalidInputError
from app.models import TenantSettings
from app.services import audit_log

#: A submitted ISO 4217 code by its shape: three letters A to Z, in either case, which
#: are stored upper-cased, as `ck_tenant_settings_reference_currency_code` holds them.
#: Matched before the upper-casing, so that a letter outside A to Z which upper-cases
#: into it (a dotless i, a long s) is refused, not stored as something nobody typed.
#: Whether the three letters are a listed currency is checked nowhere in the schema,
#: for any currency column.
REFERENCE_CURRENCY_RE = re.compile(r"[A-Za-z]{3}")

#: The field a refusal names, in a request body and in a tool's arguments.
REFERENCE_CURRENCY_FIELD = "reference_currency"

_CURRENCY_REQUIRED = "Choose a reference currency: the first administrator sets it."
_CURRENCY_INVALID = "A reference currency is a three-letter ISO 4217 code, such as EUR."
_MISSING_SETTINGS = (
    "the tenant's settings row is missing — migrations create it; run `alembic upgrade head`"
)
_SUMMARY = "Reference currency chosen at the first claim"


def canonical_reference_currency(raw: str | None) -> str:
    """The stored form of a submitted reference currency: trimmed, held to three
    letters A to Z in either case, and upper-cased. The 422 names the field and the
    rule, and never the value (rule 20). The browser restates this
    (`frontend/src/lib/referenceCurrency.ts`), and one fixture holds both."""
    if raw is None or not raw.strip():
        raise InvalidInputError(
            _CURRENCY_REQUIRED,
            code=error_codes.SETTINGS_REFERENCE_CURRENCY_REQUIRED,
            params={"field": REFERENCE_CURRENCY_FIELD},
        )
    code = raw.strip()
    if not REFERENCE_CURRENCY_RE.fullmatch(code):
        raise InvalidInputError(
            _CURRENCY_INVALID,
            code=error_codes.SETTINGS_REFERENCE_CURRENCY_INVALID,
            params={"field": REFERENCE_CURRENCY_FIELD},
        )
    return code.upper()


@dataclass(frozen=True)
class ChosenCurrency:
    """A reference currency written to a tenant's row and not yet audited: the row's
    images either side of the write. The claim that chose it calls `record` once it
    knows who wrote."""

    tenant_id: uuid.UUID
    before: dict[str, Any]
    after: dict[str, Any]

    async def record(self, session: AsyncSession, actor: audit_log.Actor) -> None:
        """The write's `audit_log` row: an update of the tenant's settings, with
        both images, in the claim's transaction (rule 17)."""
        await audit_log.record_update(
            session,
            actor=actor,
            tenant_id=self.tenant_id,
            entity_type=TenantSettings.__tablename__,
            entity_id=self.tenant_id,
            summary=_SUMMARY,
            before=self.before,
            after=self.after,
        )


async def choose_reference_currency(
    session: AsyncSession, *, tenant_id: uuid.UUID, code: str
) -> ChosenCurrency:
    """Write the reference currency a first claim chose to `tenant_id`'s row, and
    no other. `code` is `canonical_reference_currency`'s. The caller holds the
    write gate, has found the tenant unclaimed, and records the write
    (`ChosenCurrency.record`) before it commits. A currency an earlier revision 001
    seeded on a database nobody claimed is replaced: nothing was recorded under it."""
    row = await session.get(TenantSettings, tenant_id, with_for_update=True)
    if row is None:
        raise RuntimeError(_MISSING_SETTINGS)
    await session.refresh(row)
    before = audit_log.image(row)
    row.reference_currency = code
    await session.flush()
    await session.refresh(row)
    return ChosenCurrency(tenant_id=tenant_id, before=before, after=audit_log.image(row))
