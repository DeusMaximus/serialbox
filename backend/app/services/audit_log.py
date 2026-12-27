"""The audit log of record: the writer (rule 17; `docs/schema.md` → *The audit log*).

`audit_log` says who changed a tenant-owned row, through what, with the row before
and after. It is not the security-event log (`app.services.audit` writes that one,
for sign-in tables and instance settings) and not the event table.

#58 built it for one row, the reference currency a first claim chooses, #70 added
the membership the same claim creates, and #26 the membership's person. It is no
larger than those three rows need. An operation hands it each row it wrote (a `Write`:
a create or an update, with its images), and `record` writes them under one actor and
one `operation_id`, in the caller's transaction. M1's operations extend it (a
delete, a changeset's rows) as they arrive.

A claim writes its rows before it knows who wrote them: the principal and the session
it opens are created by the claim itself. So it holds each row as a `Write` and
records them together once the actor exists, which is also how one operation comes to
have one actor (`docs/schema.md` → *The audit log*).

**The source follows the credential the row names** (the owner's decision,
2026-12-04): a write made directly under a browser session is `ui`, under a personal
access token `api`, under an MCP grant `mcp`, and a command run on the host is `host`,
with no credential. The client that sent the request plays no part. An import keeps its
own source, `import`, and what a confirmed changeset's rows name otherwise is M1's
(`docs/schema.md` → *The audit log*).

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


@dataclass(frozen=True)
class Write:
    """One row an operation wrote, not yet recorded: what was done to which row, the
    server's own sentence for it, and the row's images. `record` gives it its actor."""

    tenant_id: uuid.UUID
    entity_type: str
    entity_id: uuid.UUID
    action: str
    summary: str
    before: dict[str, Any] | None
    after: dict[str, Any] | None


def created(
    *,
    tenant_id: uuid.UUID,
    entity_type: str,
    entity_id: uuid.UUID,
    summary: str,
    after: dict[str, Any],
) -> Write:
    """A row created: its image after, and none before (`ck_audit_log_create_has_no_before`)."""
    return Write(tenant_id, entity_type, entity_id, "create", summary, None, after)


def updated(
    *,
    tenant_id: uuid.UUID,
    entity_type: str,
    entity_id: uuid.UUID,
    summary: str,
    before: dict[str, Any],
    after: dict[str, Any],
) -> Write:
    """A row updated: both images (`ck_audit_log_update_has_both_images`)."""
    return Write(tenant_id, entity_type, entity_id, "update", summary, before, after)


async def record(session: AsyncSession, actor: Actor, *writes: Write) -> list[AuditLog]:
    """One operation's audit rows, in the caller's transaction: one per row it wrote,
    each naming `actor` and the one `operation_id` they share (one operation has one
    actor). A summary is the server's own sentence and never quotes a secret."""
    if not writes:
        raise ValueError("an operation records the rows it wrote, and this one names none")
    operation_id = uuid.uuid4()
    rows = [
        AuditLog(
            tenant_id=write.tenant_id,
            source=actor.source,
            principal_id=actor.principal_id,
            credential_kind=actor.credential_kind,
            credential_id=actor.credential_id,
            operation_id=operation_id,
            entity_type=write.entity_type,
            entity_id=write.entity_id,
            action=write.action,
            summary=write.summary,
            before=write.before,
            after=write.after,
        )
        for write in writes
    ]
    session.add_all(rows)
    await session.flush()
    return rows
