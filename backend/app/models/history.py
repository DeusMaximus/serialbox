"""Events and corrections (`docs/schema.md` → *Events and corrections*). The date a thing
happened is stored on its event and nowhere else (rule 5). A correction is never an
event (rule 4).
"""

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDPrimaryKeyMixin
from app.models.vocabularies import one_of


class Event(UUIDPrimaryKeyMixin, Base):
    """A dated thing that happened to hardware. Every change to an item's state or relationships
    writes one, and the row that holds the new state points back at it. The date a thing happened is
    stored here and nowhere else."""

    __tablename__ = "events"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The item it happened to.
    item_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: What happened.
    type: Mapped[str] = mapped_column(Text)
    #: When it happened. Unknown: nobody knows when.
    occurred_at: Mapped[date | None] = mapped_column(Date)
    occurred_at_latest: Mapped[date | None] = mapped_column(Date)
    occurred_precision: Mapped[str] = mapped_column(Text, server_default=text("'unknown'"))
    #: When it was recorded. For a record a changeset created, the moment of confirmation.
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    #: Shared by every event of one operation, and by that operation's audit rows. A move of
    #: contents is one operation and many events.
    operation_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: Order within the operation, which is also the order within a day.
    seq: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    #: The root of the tree the item was in when it happened, as recorded. Null: the item was not
    #: installed in anything, or the item is itself the root.
    system_item_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: `stage_changed` only: the stage before. Null on the event that records an item's first stage.
    from_stage: Mapped[str | None] = mapped_column(Text)
    #: `stage_changed` only: the stage after.
    to_stage: Mapped[str | None] = mapped_column(Text)
    #: `stage_changed` only: the disposition after. Null: none.
    to_disposition: Mapped[str | None] = mapped_column(Text)
    #: `condition_changed` only: the condition before.
    from_condition: Mapped[str | None] = mapped_column(Text)
    #: `condition_changed` only: the condition after.
    to_condition: Mapped[str | None] = mapped_column(Text)
    #: `section_changed` only: the section left.
    from_section_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: `section_changed` only: the section joined.
    to_section_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: Null: none.
    notes: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        one_of("type", "event_type"),
        one_of("occurred_precision", "date_precision"),
        one_of("from_stage", "item_stage"),
        one_of("to_stage", "item_stage"),
        one_of("to_disposition", "item_disposition"),
        one_of("from_condition", "item_condition"),
        one_of("to_condition", "item_condition"),
        UniqueConstraint("tenant_id", "id", name="uq_events_tenant_id_id"),
        UniqueConstraint("tenant_id", "item_id", "id", name="uq_events_tenant_id_item_id_id"),
        CheckConstraint(
            (
                "(occurred_precision = 'unknown' AND occurred_at IS NULL AND occurred_at_latest IS "
                "NULL) OR (occurred_precision = 'exact' AND occurred_at IS NOT NULL AND "
                "occurred_at_latest IS NOT NULL AND occurred_at_latest = occurred_at) OR "
                "(occurred_precision = 'approximate' AND occurred_at IS NOT NULL AND "
                "occurred_at_latest IS NOT NULL AND occurred_at_latest > occurred_at)"
            ),
            name="occurred_date_shape",
        ),
        UniqueConstraint("tenant_id", "operation_id", "seq", name="uq_events_operation_seq"),
        CheckConstraint("seq >= 0", name="seq_non_negative"),
        CheckConstraint(
            "(type = 'stage_changed') = (to_stage IS NOT NULL)", name="stage_change_shape"
        ),
        CheckConstraint(
            "type = 'stage_changed' OR (from_stage IS NULL AND to_disposition IS NULL)",
            name="stage_fields_only_on_stage_change",
        ),
        CheckConstraint(
            "(to_stage IS NOT DISTINCT FROM 'disposed') = (to_disposition IS NOT NULL)",
            name="disposition_with_disposal",
        ),
        CheckConstraint("system_item_id <> item_id", name="system_is_another_item"),
        CheckConstraint(
            "(type = 'condition_changed') = (to_condition IS NOT NULL)",
            name="condition_change_shape",
        ),
        CheckConstraint(
            "type = 'condition_changed' OR from_condition IS NULL",
            name="condition_fields_only_on_condition_change",
        ),
        CheckConstraint(
            (
                "(type = 'section_changed') = (to_section_id IS NOT NULL) AND (type = "
                "'section_changed') = (from_section_id IS NOT NULL)"
            ),
            name="section_change_shape",
        ),
        CheckConstraint("type <> 'note' OR notes IS NOT NULL", name="note_has_text"),
        ForeignKeyConstraint(
            ["tenant_id", "item_id"],
            ["items.tenant_id", "items.id"],
            name="fk_events_item_id_items",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "system_item_id"],
            ["items.tenant_id", "items.id"],
            name="fk_events_system_item_id_items",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "from_section_id"],
            ["sections.tenant_id", "sections.id"],
            name="fk_events_from_section_id_sections",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "to_section_id"],
            ["sections.tenant_id", "sections.id"],
            name="fk_events_to_section_id_sections",
            ondelete="RESTRICT",
        ),
        Index("ix_events_item", "tenant_id", "item_id", "occurred_at"),
        Index("ix_events_system", "tenant_id", "system_item_id", "occurred_at"),
    )


class Correction(UUIDPrimaryKeyMixin, Base):
    """A record of a recorded fact being put right: what the row said before, what it says now, and
    why. A correction is never an event, and it never appears as something that happened to the
    hardware (rule 4)."""

    __tablename__ = "corrections"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The table of the corrected row.
    entity_type: Mapped[str] = mapped_column(Text)
    #: The corrected row's id. Not a foreign key: a `removed` correction outlives the row.
    entity_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: The item whose history the correction belongs to, for the item page. Null: the corrected row
    #: has no single item, such as a product.
    item_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: `amended`: fields changed in place. `removed`: a mistaken row was taken out.
    kind: Mapped[str] = mapped_column(Text)
    #: Why the earlier record was wrong.
    reason: Mapped[str] = mapped_column(Text)
    #: The row as it was.
    before: Mapped[Any] = mapped_column(JSONB)
    #: The row as it is now. Null: the row was removed.
    after: Mapped[Any | None] = mapped_column(JSONB)
    #: When the correction was made.
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    #: Shared with the correction's audit rows.
    operation_id: Mapped[uuid.UUID] = mapped_column(Uuid)

    __table_args__ = (
        one_of("entity_type", "correctable_tables"),
        one_of("kind", "correction_kind"),
        UniqueConstraint("tenant_id", "id", name="uq_corrections_tenant_id_id"),
        CheckConstraint("(kind = 'removed') = (after IS NULL)", name="removed_has_no_after"),
        CheckConstraint(
            "entity_type <> 'items' OR item_id IS NOT DISTINCT FROM entity_id",
            name="item_is_itself",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "item_id"],
            ["items.tenant_id", "items.id"],
            name="fk_corrections_item_id_items",
            ondelete="RESTRICT",
        ),
        Index("ix_corrections_entity", "tenant_id", "entity_type", "entity_id"),
        Index("ix_corrections_item", "tenant_id", "item_id"),
    )
