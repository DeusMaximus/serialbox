"""The audit log of record (`docs/schema.md` → *The audit log*; rule 17): who changed which
tenant-owned row, through what, and from which confirmed changeset. Append-only and
never pruned. Not the security-event log (`security_event`) and not the event table.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import JSON_DOCUMENT, Base, UUIDPrimaryKeyMixin
from app.models.vocabularies import one_of


class AuditLog(UUIDPrimaryKeyMixin, Base):
    """Who changed a record: one row per row written, from the first write. Append-only and never
    pruned. It is not the event table, and neither stands in for the other (rule 17)."""

    __tablename__ = "audit_log"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: When the write happened.
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    #: What the write came through.
    source: Mapped[str] = mapped_column(Text)
    #: Who wrote. Null: scheduled work or a host-side command, neither of which has a signed-in
    #: caller.
    principal_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("principal.id", ondelete="RESTRICT")
    )
    #: The kind of credential used: a session, a personal access token, an MCP grant. Null:
    #: scheduled work or a host-side command.
    credential_kind: Mapped[str | None] = mapped_column(Text)
    #: The credential's id, never its secret. Not a foreign key: a credential can be removed, and
    #: the audit row stays. Null: scheduled work or a host-side command.
    credential_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: The confirmed changeset that created the record. Null: the write was not a confirmed
    #: changeset's. Always null on a row written while a changeset is still a draft.
    changeset_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: `confirmed` whenever `changeset_id` is set, and null otherwise. It exists to be the third
    #: column of the key below.
    changeset_status: Mapped[str | None] = mapped_column(Text)
    #: Shared by every row of one operation, and by that operation's events.
    operation_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: The table written.
    entity_type: Mapped[str] = mapped_column(Text)
    #: The row written. For `tenant_settings`, the tenant's id. Not a foreign key: the audit row
    #: outlives a removed row.
    entity_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: What was done to it.
    action: Mapped[str] = mapped_column(Text)
    #: A one-line description for the review list.
    summary: Mapped[str] = mapped_column(Text)
    #: The row before. Null: it was created, or the row is about a changeset. Secret values are
    #: never written here.
    before: Mapped[Any | None] = mapped_column(JSON_DOCUMENT)
    #: The row after. Null: it was deleted, or the row is about a changeset.
    after: Mapped[Any | None] = mapped_column(JSON_DOCUMENT)

    __table_args__ = (
        one_of("source", "audit_source"),
        one_of("credential_kind", "credential_kind"),
        one_of("entity_type", "audited_tables"),
        one_of("action", "audit_action"),
        UniqueConstraint("tenant_id", "id", name="uq_audit_log_tenant_id_id"),
        CheckConstraint("action <> 'create' OR before IS NULL", name="create_has_no_before"),
        CheckConstraint("action <> 'delete' OR after IS NULL", name="delete_has_no_after"),
        CheckConstraint(
            (
                "action <> 'update' OR entity_type = 'changesets' OR (before IS NOT NULL AND after "
                "IS NOT NULL)"
            ),
            name="update_has_both_images",
        ),
        CheckConstraint(
            "action NOT IN ('confirm', 'discard') OR entity_type = 'changesets'",
            name="changeset_actions",
        ),
        CheckConstraint(
            "num_nulls(principal_id, credential_kind, credential_id) IN (0, 3)", name="who_is_whole"
        ),
        CheckConstraint("source <> 'host' OR principal_id IS NULL", name="host_has_no_principal"),
        CheckConstraint(
            (
                "entity_type <> 'changesets' OR (before IS NULL AND after IS NULL AND changeset_id "
                "IS NULL)"
            ),
            name="no_draft_images",
        ),
        CheckConstraint("changeset_status = 'confirmed'", name="changeset_status_confirmed"),
        CheckConstraint(
            "(changeset_id IS NULL) = (changeset_status IS NULL)", name="changeset_status_pair"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "changeset_id", "changeset_status"],
            ["changesets.tenant_id", "changesets.id", "changesets.status"],
            name="fk_audit_log_changeset_id_changesets",
            ondelete="RESTRICT",
            deferrable=True,
            initially="DEFERRED",
        ),
        Index("ix_audit_log_recorded", "tenant_id", "recorded_at"),
        Index("ix_audit_log_entity", "tenant_id", "entity_type", "entity_id"),
        Index("ix_audit_log_changeset", "tenant_id", "changeset_id"),
        Index("ix_audit_log_operation", "tenant_id", "operation_id"),
    )
