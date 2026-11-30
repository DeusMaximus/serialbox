"""Containment, placement, typed links, lineage, and the facts about people: the interval
tables and their kin (`docs/schema.md` → *Containment and placement*, *Typed links*,
*Lineage and cost*, *Ownership, assignment, support and roles*). An interval row holds
no date of its own: its opening and closing events do.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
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

from app.models.base import Base, UUIDPrimaryKeyMixin
from app.models.vocabularies import one_of


class Installation(UUIDPrimaryKeyMixin, Base):
    """One stay of an item inside another: the containment tree. A row is open while the item is
    still installed."""

    __tablename__ = "installations"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The installed item. Always a part.
    item_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: The installed item's form, repeated here to be the third column of its key. Always `part`.
    item_form: Mapped[str] = mapped_column(Text)
    #: What it is installed in: a complete device, an assembly, an expansion or another part.
    parent_item_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: The parent's form, repeated here to be the third column of its key. Never `accessory`.
    parent_form: Mapped[str] = mapped_column(Text)
    #: The parent's slot. Null: no particular slot. Slots are optional at every level.
    slot_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: What the part does there, such as `VM storage`. Null: not said.
    purpose: Mapped[str | None] = mapped_column(Text)
    #: The event that installed it. It holds the date.
    opened_event_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: The event that took it out. Null: still installed.
    closed_event_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)

    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_installations_tenant_id_id"),
        UniqueConstraint(
            "tenant_id", "item_id", "id", name="uq_installations_tenant_id_item_id_id"
        ),
        Index(
            "uq_installations_one_open",
            "tenant_id",
            "item_id",
            unique=True,
            postgresql_where=text("closed_event_id IS NULL"),
        ),
        Index(
            "uq_installations_slot_open",
            "tenant_id",
            "slot_id",
            unique=True,
            postgresql_where=text("closed_event_id IS NULL AND slot_id IS NOT NULL"),
        ),
        UniqueConstraint("tenant_id", "opened_event_id", name="uq_installations_opened_event"),
        UniqueConstraint("tenant_id", "closed_event_id", name="uq_installations_closed_event"),
        CheckConstraint("item_id <> parent_item_id", name="not_in_itself"),
        CheckConstraint("item_form = 'part'", name="only_a_part_is_installed"),
        CheckConstraint("parent_form <> 'accessory'", name="nothing_in_an_accessory"),
        CheckConstraint("closed_event_id <> opened_event_id", name="closed_by_another_event"),
        ForeignKeyConstraint(
            ["tenant_id", "item_id", "item_form"],
            ["items.tenant_id", "items.id", "items.form"],
            name="fk_installations_item_id_items",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "parent_item_id", "parent_form"],
            ["items.tenant_id", "items.id", "items.form"],
            name="fk_installations_parent_item_id_items",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "parent_item_id", "slot_id"],
            ["item_slots.tenant_id", "item_slots.item_id", "item_slots.id"],
            name="fk_installations_slot_id_item_slots",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "item_id", "opened_event_id"],
            ["events.tenant_id", "events.item_id", "events.id"],
            name="fk_installations_opened_event_id_events",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "item_id", "closed_event_id"],
            ["events.tenant_id", "events.item_id", "events.id"],
            name="fk_installations_closed_event_id_events",
            ondelete="RESTRICT",
        ),
        Index(
            "ix_installations_parent_open",
            "tenant_id",
            "parent_item_id",
            postgresql_where=text("closed_event_id IS NULL"),
        ),
        Index("ix_installations_parent", "tenant_id", "parent_item_id"),
        Index("ix_installations_item", "tenant_id", "item_id"),
        Index("ix_installations_slot", "tenant_id", "slot_id"),
    )


class Placement(UUIDPrimaryKeyMixin, Base):
    """Where an item that is not installed physically is. An installed item has no open placement:
    its place is the place of the root of its tree."""

    __tablename__ = "placements"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The item.
    item_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: Where it is.
    place_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: A position within the place, such as `U12`. Null: none.
    position: Mapped[str | None] = mapped_column(Text)
    #: The event that put it there.
    opened_event_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: The event that moved it on. Null: still there.
    closed_event_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)

    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_placements_tenant_id_id"),
        Index(
            "uq_placements_one_open",
            "tenant_id",
            "item_id",
            unique=True,
            postgresql_where=text("closed_event_id IS NULL"),
        ),
        CheckConstraint("closed_event_id <> opened_event_id", name="closed_by_another_event"),
        ForeignKeyConstraint(
            ["tenant_id", "item_id"],
            ["items.tenant_id", "items.id"],
            name="fk_placements_item_id_items",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "place_id"],
            ["places.tenant_id", "places.id"],
            name="fk_placements_place_id_places",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "item_id", "opened_event_id"],
            ["events.tenant_id", "events.item_id", "events.id"],
            name="fk_placements_opened_event_id_events",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "item_id", "closed_event_id"],
            ["events.tenant_id", "events.item_id", "events.id"],
            name="fk_placements_closed_event_id_events",
            ondelete="RESTRICT",
        ),
        Index(
            "ix_placements_place_open",
            "tenant_id",
            "place_id",
            postgresql_where=text("closed_event_id IS NULL"),
        ),
        Index("ix_placements_item", "tenant_id", "item_id"),
    )


class Link(UUIDPrimaryKeyMixin, Base):
    """A typed, dated link between two items. It never contains anything and never rolls up into a
    system's core cost."""

    __tablename__ = "links"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: Which of the six links.
    type: Mapped[str] = mapped_column(Text)
    #: The item the link is a fact about: the accessory, the expansion, the cable, the
    #: downstream device, the powered device, the reserved part.
    from_item_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: The `from` item's form, repeated here to be the third column of its key.
    from_form: Mapped[str] = mapped_column(Text)
    #: What it is linked to: the system, the host, the far-end device, the upstream device, the
    #: power source, the build.
    to_item_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: The `to` item's form, repeated here to be the third column of its key.
    to_form: Mapped[str] = mapped_column(Text)
    #: The port on the `from` item that the link uses. Null: none named.
    from_slot_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: The port on the `to` item that the link occupies. Null: none named.
    to_slot_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: The event that made the link.
    opened_event_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: The event that ended it. Null: the link stands.
    closed_event_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: Null: none.
    notes: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        one_of("type", "link_type"),
        UniqueConstraint("tenant_id", "id", name="uq_links_tenant_id_id"),
        CheckConstraint("from_item_id <> to_item_id", name="not_to_itself"),
        CheckConstraint(
            (
                "(type IN ('attached_to', 'connected_to', 'uplinks_to', 'powered_by') OR "
                "to_slot_id IS NULL) AND (type IN ('attached_to', 'uplinks_to') OR from_slot_id IS "
                "NULL)"
            ),
            name="ports_by_type",
        ),
        CheckConstraint(
            (
                "(type <> 'used_with' OR (from_form = 'accessory' AND to_form IN ('device', "
                "'assembly'))) AND (type <> 'attached_to' OR (from_form = 'expansion' AND to_form "
                "IN ('device', 'assembly'))) AND (type <> 'reserved_for' OR (from_form = 'part' "
                "AND to_form = 'assembly')) AND (type = 'used_with' OR (from_form <> 'accessory' "
                "AND to_form <> 'accessory'))"
            ),
            name="ends_by_type",
        ),
        Index(
            "uq_links_one_open_attachment",
            "tenant_id",
            "from_item_id",
            unique=True,
            postgresql_where=text("type = 'attached_to' AND closed_event_id IS NULL"),
        ),
        Index(
            "uq_links_one_open_reservation",
            "tenant_id",
            "from_item_id",
            unique=True,
            postgresql_where=text("type = 'reserved_for' AND closed_event_id IS NULL"),
        ),
        Index(
            "uq_links_no_duplicate_open",
            "tenant_id",
            "type",
            "from_item_id",
            "to_item_id",
            "from_slot_id",
            "to_slot_id",
            unique=True,
            postgresql_nulls_not_distinct=True,
            postgresql_where=text("closed_event_id IS NULL"),
        ),
        Index(
            "uq_links_to_slot_open",
            "tenant_id",
            "to_slot_id",
            "type",
            unique=True,
            postgresql_where=text("closed_event_id IS NULL AND to_slot_id IS NOT NULL"),
        ),
        Index(
            "uq_links_from_slot_open",
            "tenant_id",
            "from_slot_id",
            "type",
            unique=True,
            postgresql_where=text("closed_event_id IS NULL AND from_slot_id IS NOT NULL"),
        ),
        CheckConstraint("closed_event_id <> opened_event_id", name="closed_by_another_event"),
        ForeignKeyConstraint(
            ["tenant_id", "from_item_id", "from_form"],
            ["items.tenant_id", "items.id", "items.form"],
            name="fk_links_from_item_id_items",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "to_item_id", "to_form"],
            ["items.tenant_id", "items.id", "items.form"],
            name="fk_links_to_item_id_items",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "from_item_id", "from_slot_id"],
            ["item_slots.tenant_id", "item_slots.item_id", "item_slots.id"],
            name="fk_links_from_slot_id_item_slots",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "to_item_id", "to_slot_id"],
            ["item_slots.tenant_id", "item_slots.item_id", "item_slots.id"],
            name="fk_links_to_slot_id_item_slots",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "from_item_id", "opened_event_id"],
            ["events.tenant_id", "events.item_id", "events.id"],
            name="fk_links_opened_event_id_events",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "from_item_id", "closed_event_id"],
            ["events.tenant_id", "events.item_id", "events.id"],
            name="fk_links_closed_event_id_events",
            ondelete="RESTRICT",
        ),
        Index(
            "ix_links_from_open",
            "tenant_id",
            "from_item_id",
            "type",
            postgresql_where=text("closed_event_id IS NULL"),
        ),
        Index(
            "ix_links_to_open",
            "tenant_id",
            "to_item_id",
            "type",
            postgresql_where=text("closed_event_id IS NULL"),
        ),
    )


class Lineage(UUIDPrimaryKeyMixin, Base):
    """Where an item came from: the item it replaced under warranty, or the device it was harvested
    from. A permanent fact, not an interval."""

    __tablename__ = "lineage"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: Which kind.
    type: Mapped[str] = mapped_column(Text)
    #: The newer item: the replacement, or the part harvested.
    item_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: The item it replaced, or the device it was taken out of.
    predecessor_item_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: Null: none.
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )

    __table_args__ = (
        one_of("type", "lineage_type"),
        UniqueConstraint("tenant_id", "id", name="uq_lineage_tenant_id_id"),
        UniqueConstraint("tenant_id", "item_id", "type", name="uq_lineage_item_type"),
        Index(
            "uq_lineage_one_replacement",
            "tenant_id",
            "predecessor_item_id",
            unique=True,
            postgresql_where=text("type = 'replacement_for'"),
        ),
        CheckConstraint("item_id <> predecessor_item_id", name="not_its_own_predecessor"),
        ForeignKeyConstraint(
            ["tenant_id", "item_id"],
            ["items.tenant_id", "items.id"],
            name="fk_lineage_item_id_items",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "predecessor_item_id"],
            ["items.tenant_id", "items.id"],
            name="fk_lineage_predecessor_item_id_items",
            ondelete="RESTRICT",
        ),
        Index("ix_lineage_predecessor", "tenant_id", "predecessor_item_id"),
    )


class Ownership(UUIDPrimaryKeyMixin, Base):
    """Whose an item is, over time. Every item has an owner from the moment it is confirmed."""

    __tablename__ = "ownerships"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The item.
    item_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: The owner.
    person_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: The event that made them the owner.
    opened_event_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: The event that transferred it on. Null: the current owner.
    closed_event_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)

    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_ownerships_tenant_id_id"),
        Index(
            "uq_ownerships_one_open",
            "tenant_id",
            "item_id",
            unique=True,
            postgresql_where=text("closed_event_id IS NULL"),
        ),
        CheckConstraint("closed_event_id <> opened_event_id", name="closed_by_another_event"),
        ForeignKeyConstraint(
            ["tenant_id", "item_id"],
            ["items.tenant_id", "items.id"],
            name="fk_ownerships_item_id_items",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "person_id"],
            ["people.tenant_id", "people.id"],
            name="fk_ownerships_person_id_people",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "item_id", "opened_event_id"],
            ["events.tenant_id", "events.item_id", "events.id"],
            name="fk_ownerships_opened_event_id_events",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "item_id", "closed_event_id"],
            ["events.tenant_id", "events.item_id", "events.id"],
            name="fk_ownerships_closed_event_id_events",
            ondelete="RESTRICT",
        ),
        Index(
            "ix_ownerships_person_open",
            "tenant_id",
            "person_id",
            postgresql_where=text("closed_event_id IS NULL"),
        ),
        Index("ix_ownerships_item", "tenant_id", "item_id"),
    )


class Assignment(UUIDPrimaryKeyMixin, Base):
    """Who or what an item or system is for: one primary assignee, a person or a place, and any
    number of secondary users, who are people."""

    __tablename__ = "assignments"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The item or system.
    item_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: Primary assignee or secondary user.
    kind: Mapped[str] = mapped_column(Text)
    #: The person. Null: the assignee is a place.
    person_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: The place it serves. Null: the assignee is a person.
    place_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: The event that made the assignment.
    opened_event_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: The event that ended it. Null: current.
    closed_event_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)

    __table_args__ = (
        one_of("kind", "assignment_kind"),
        UniqueConstraint("tenant_id", "id", name="uq_assignments_tenant_id_id"),
        CheckConstraint("num_nonnulls(person_id, place_id) = 1", name="one_assignee"),
        CheckConstraint("kind = 'primary' OR person_id IS NOT NULL", name="secondary_is_a_person"),
        Index(
            "uq_assignments_one_primary",
            "tenant_id",
            "item_id",
            unique=True,
            postgresql_where=text("kind = 'primary' AND closed_event_id IS NULL"),
        ),
        Index(
            "uq_assignments_person_once",
            "tenant_id",
            "item_id",
            "person_id",
            unique=True,
            postgresql_where=text("closed_event_id IS NULL AND person_id IS NOT NULL"),
        ),
        CheckConstraint("closed_event_id <> opened_event_id", name="closed_by_another_event"),
        ForeignKeyConstraint(
            ["tenant_id", "item_id"],
            ["items.tenant_id", "items.id"],
            name="fk_assignments_item_id_items",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "person_id"],
            ["people.tenant_id", "people.id"],
            name="fk_assignments_person_id_people",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "place_id"],
            ["places.tenant_id", "places.id"],
            name="fk_assignments_place_id_places",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "item_id", "opened_event_id"],
            ["events.tenant_id", "events.item_id", "events.id"],
            name="fk_assignments_opened_event_id_events",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "item_id", "closed_event_id"],
            ["events.tenant_id", "events.item_id", "events.id"],
            name="fk_assignments_closed_event_id_events",
            ondelete="RESTRICT",
        ),
        Index(
            "ix_assignments_person_open",
            "tenant_id",
            "person_id",
            postgresql_where=text("closed_event_id IS NULL"),
        ),
        Index(
            "ix_assignments_place_open",
            "tenant_id",
            "place_id",
            postgresql_where=text("closed_event_id IS NULL"),
        ),
        Index("ix_assignments_item", "tenant_id", "item_id"),
    )


class SupportPeriod(UUIDPrimaryKeyMixin, Base):
    """When the administrator looks after an item. An item is supported while a row is open. The
    start and the end are events, so each can be exact, approximate or unknown."""

    __tablename__ = "support_periods"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The item.
    item_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: The event that started support.
    opened_event_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: The event that ended it. Null: still supported.
    closed_event_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)

    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_support_periods_tenant_id_id"),
        Index(
            "uq_support_periods_one_open",
            "tenant_id",
            "item_id",
            unique=True,
            postgresql_where=text("closed_event_id IS NULL"),
        ),
        CheckConstraint("closed_event_id <> opened_event_id", name="closed_by_another_event"),
        ForeignKeyConstraint(
            ["tenant_id", "item_id"],
            ["items.tenant_id", "items.id"],
            name="fk_support_periods_item_id_items",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "item_id", "opened_event_id"],
            ["events.tenant_id", "events.item_id", "events.id"],
            name="fk_support_periods_opened_event_id_events",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "item_id", "closed_event_id"],
            ["events.tenant_id", "events.item_id", "events.id"],
            name="fk_support_periods_closed_event_id_events",
            ondelete="RESTRICT",
        ),
        Index("ix_support_periods_item", "tenant_id", "item_id"),
    )


class RolePeriod(UUIDPrimaryKeyMixin, Base):
    """What a system is doing: a dated attribute, never a section. An item with no open row has no
    role, which is the only state of a part, an accessory or an expansion, and the normal state of
    everything in a section without system features."""

    __tablename__ = "role_periods"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The system.
    item_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: The system's form, repeated here to be the third column of its key. A device or an
    #: assembly.
    item_form: Mapped[str] = mapped_column(Text)
    #: The role.
    role: Mapped[str] = mapped_column(Text)
    #: The event that gave it the role.
    opened_event_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: The event that ended it. Null: its current role.
    closed_event_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)

    __table_args__ = (
        one_of("role", "system_role"),
        UniqueConstraint("tenant_id", "id", name="uq_role_periods_tenant_id_id"),
        Index(
            "uq_role_periods_one_open",
            "tenant_id",
            "item_id",
            unique=True,
            postgresql_where=text("closed_event_id IS NULL"),
        ),
        CheckConstraint("closed_event_id <> opened_event_id", name="closed_by_another_event"),
        CheckConstraint("item_form IN ('device', 'assembly')", name="role_is_for_a_system"),
        ForeignKeyConstraint(
            ["tenant_id", "item_id", "item_form"],
            ["items.tenant_id", "items.id", "items.form"],
            name="fk_role_periods_item_id_items",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "item_id", "opened_event_id"],
            ["events.tenant_id", "events.item_id", "events.id"],
            name="fk_role_periods_opened_event_id_events",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "item_id", "closed_event_id"],
            ["events.tenant_id", "events.item_id", "events.id"],
            name="fk_role_periods_closed_event_id_events",
            ondelete="RESTRICT",
        ),
        Index("ix_role_periods_item", "tenant_id", "item_id"),
    )


class Disposal(UUIDPrimaryKeyMixin, Base):
    """What a disposal needs beyond the stage change: who it went to when that is a business, and
    what came back for it. A person it went to is the item's next owner, in `ownerships`."""

    __tablename__ = "disposals"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The disposed item.
    item_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: The `stage_changed` event that disposed of it. It holds the date.
    event_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: The business it went to. Null: it went to a person, or to nobody (recycled, lost).
    recipient_party_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: What was received for it, in minor units. Null: not known, or nothing was received. Never
    #: read as 0.
    proceeds_minor: Mapped[int | None] = mapped_column(BigInteger)
    #: ISO 4217 code of the proceeds. Null exactly when the amount is.
    proceeds_currency: Mapped[str | None] = mapped_column(Text)
    #: The proceeds in the reference currency of the day, snapshotted at entry. Null: no conversion
    #: was taken.
    proceeds_ref_minor: Mapped[int | None] = mapped_column(BigInteger)
    #: The snapshot's currency. Null exactly when the snapshot is.
    proceeds_ref_currency: Mapped[str | None] = mapped_column(Text)
    #: Null: none.
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_disposals_tenant_id_id"),
        UniqueConstraint("tenant_id", "event_id", name="uq_disposals_event"),
        CheckConstraint(
            "(proceeds_minor IS NULL) = (proceeds_currency IS NULL)", name="proceeds_pair"
        ),
        CheckConstraint(
            "(proceeds_ref_minor IS NULL) = (proceeds_ref_currency IS NULL)",
            name="proceeds_ref_pair",
        ),
        CheckConstraint(
            "proceeds_ref_currency <> proceeds_currency", name="proceeds_ref_in_another_currency"
        ),
        CheckConstraint(
            "proceeds_minor <> 0 OR proceeds_ref_minor = 0",
            name="proceeds_ref_zero_when_proceeds_zero",
        ),
        CheckConstraint(
            "proceeds_ref_minor IS NULL OR proceeds_minor IS NOT NULL",
            name="proceeds_ref_needs_amount",
        ),
        CheckConstraint(
            "proceeds_minor >= 0 AND proceeds_ref_minor >= 0", name="proceeds_non_negative"
        ),
        CheckConstraint(
            "proceeds_currency ~ '^[A-Z]{3}$' AND proceeds_ref_currency ~ '^[A-Z]{3}$'",
            name="proceeds_currency_code",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "item_id"],
            ["items.tenant_id", "items.id"],
            name="fk_disposals_item_id_items",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "recipient_party_id"],
            ["parties.tenant_id", "parties.id"],
            name="fk_disposals_recipient_party_id_parties",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "item_id", "event_id"],
            ["events.tenant_id", "events.item_id", "events.id"],
            name="fk_disposals_event_id_events",
            ondelete="RESTRICT",
        ),
        Index("ix_disposals_item", "tenant_id", "item_id"),
    )
