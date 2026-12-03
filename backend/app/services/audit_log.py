"""The audit log of record: the writer (rule 17; `docs/schema.md` → *The audit log*).

`audit_log` says who changed a tenant-owned row, through what, with the row before
and after. It is not the security-event log (`app.services.audit` writes that one,
for sign-in tables and instance settings) and not the event table.

This is the first writer, built by #58 for one row: the reference currency a first
claim chooses. It is no larger than that row needs. It records an update of one row
with both images, in the caller's transaction, and M1's operations extend it (a
create, a delete, a changeset's rows) as they arrive.

Nothing here updates or deletes an audit row: the log is append-only.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any

from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog

#: A command run on the host (`python -m app.auth.recovery`): no principal runs it.
SOURCE_HOST = "host"
#: The browser, under a session.
SOURCE_UI = "ui"
#: `audit_log.credential_kind` for a browser session.
CREDENTIAL_SESSION = "session"


@dataclass(frozen=True)
class Actor:
    """Who wrote and through what: a principal with the credential it used, or a
    host-side command with neither (`ck_audit_log_who_is_whole`,
    `ck_audit_log_host_has_no_principal`)."""

    source: str
    principal_id: uuid.UUID | None = None
    credential_kind: str | None = None
    credential_id: uuid.UUID | None = None


#: A host-side command: whoever holds the machine, never a signed-in principal.
HOST = Actor(source=SOURCE_HOST)


def browser_session(principal_id: uuid.UUID, session_id: uuid.UUID) -> Actor:
    """A principal writing through the browser, under the session `session_id`."""
    return Actor(
        source=SOURCE_UI,
        principal_id=principal_id,
        credential_kind=CREDENTIAL_SESSION,
        credential_id=session_id,
    )


def _plain(value: Any) -> Any:
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime | date | time):
        return value.isoformat()
    return value


def image(row: Any) -> dict[str, Any]:
    """A mapped row as an audit image: every column by its name, as JSON holds it.
    The caller refreshes the row first where the database fills a column in."""
    return {
        column.key: _plain(getattr(row, column.key)) for column in inspect(row).mapper.column_attrs
    }


async def record_update(
    session: AsyncSession,
    *,
    actor: Actor,
    tenant_id: uuid.UUID,
    entity_type: str,
    entity_id: uuid.UUID,
    summary: str,
    before: dict[str, Any],
    after: dict[str, Any],
    operation_id: uuid.UUID | None = None,
) -> AuditLog:
    """One audit row for one updated row, in the caller's transaction. `before` and
    `after` are the row's images (`image`); `summary` is the server's own sentence
    and never quotes a secret. `operation_id` joins the rows of one operation, and
    is this row's own when the operation writes one."""
    row = AuditLog(
        tenant_id=tenant_id,
        source=actor.source,
        principal_id=actor.principal_id,
        credential_kind=actor.credential_kind,
        credential_id=actor.credential_id,
        operation_id=operation_id or uuid.uuid4(),
        entity_type=entity_type,
        entity_id=entity_id,
        action="update",
        summary=summary,
        before=before,
        after=after,
    )
    session.add(row)
    await session.flush()
    return row
