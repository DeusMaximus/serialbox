"""Items and asset tags (`docs/schema.md` → *Items, sections and asset tags*). `items` is
the only table a device, an assembly, a part, an accessory, an expansion or a kit is a
row in: there is no systems table (rule 13).
"""

import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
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
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDPrimaryKeyMixin
from app.models.vocabularies import one_of


class Item(UUIDPrimaryKeyMixin, Base):
    """One individually tracked physical object, or one assembly. This is the only table a device,
    an assembly, a part, an accessory, an expansion or a kit is ever a row in. There is no systems
    table (rule 13)."""

    __tablename__ = "items"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The one section the item belongs to (rule 12).
    section_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: Null: uncategorised. Held to the item's own section by a three-column key.
    category_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: A complete device, an assembly, a part, an accessory or an expansion. Set when the item is
    #: created. Nothing that happens changes it; one recorded wrongly is corrected (rule 4).
    form: Mapped[str] = mapped_column(Text)
    #: The model. Null: no model recorded, and always null for an assembly.
    product_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: A system's name, such as ATLAS. Null: unnamed.
    name: Mapped[str | None] = mapped_column(Text)
    #: Null: none recorded. Whether the hardware has no serial or nobody typed it in is not
    #: distinguished, and nothing in M1 depends on the difference.
    serial: Mapped[str | None] = mapped_column(Text)
    #: 1 for a single unit. More than 1 makes the item a kit of that many identical units, tracked
    #: as one item.
    unit_count: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    #: Lifecycle stage.
    stage: Mapped[str] = mapped_column(Text)
    #: How a disposed item went. Null: it is not disposed.
    disposition: Mapped[str | None] = mapped_column(Text)
    #: Working, degraded, failed or unknown. Unknown is the default, never "working" (rule 6).
    condition: Mapped[str] = mapped_column(Text, server_default=text("'unknown'"))
    #: Lets household users see the record before it is in service (M3 reads it).
    visible_early: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    #: When someone last confirmed the item is where and what the record says. Null: never verified.
    last_verified_on: Mapped[date | None] = mapped_column(Date)
    #: When the item was first sold at retail, by anyone. Unknown: not recorded.
    original_purchase_on: Mapped[date | None] = mapped_column(Date)
    original_purchase_on_latest: Mapped[date | None] = mapped_column(Date)
    original_purchase_precision: Mapped[str] = mapped_column(Text, server_default=text("'unknown'"))
    #: When the item was made. Unknown: not recorded.
    manufactured_on: Mapped[date | None] = mapped_column(Date)
    manufactured_on_latest: Mapped[date | None] = mapped_column(Date)
    manufactured_precision: Mapped[str] = mapped_column(Text, server_default=text("'unknown'"))
    #: Null: none.
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), onupdate=func.now()
    )

    __table_args__ = (
        one_of("form", "item_form"),
        one_of("stage", "item_stage"),
        one_of("disposition", "item_disposition"),
        one_of("condition", "item_condition"),
        one_of("original_purchase_precision", "date_precision"),
        one_of("manufactured_precision", "date_precision"),
        UniqueConstraint("tenant_id", "id", name="uq_items_tenant_id_id"),
        UniqueConstraint("tenant_id", "id", "form", name="uq_items_tenant_id_id_form"),
        CheckConstraint("unit_count >= 1", name="unit_count_positive"),
        CheckConstraint("unit_count = 1 OR form = 'part'", name="kit_is_a_part"),
        CheckConstraint(
            (
                "form <> 'assembly' OR (serial IS NULL AND product_id IS NULL AND unit_count = 1 "
                "AND original_purchase_precision = 'unknown' AND manufactured_precision = "
                "'unknown')"
            ),
            name="assembly_has_no_identity",
        ),
        CheckConstraint(
            "stage <> 'building' OR form = 'assembly'", name="building_is_for_assemblies"
        ),
        CheckConstraint(
            (
                "(stage = 'disposed' AND disposition IS NOT NULL) OR (stage <> 'disposed' AND "
                "disposition IS NULL)"
            ),
            name="disposition_matches_stage",
        ),
        CheckConstraint(
            (
                "(original_purchase_precision = 'unknown' AND original_purchase_on IS NULL AND "
                "original_purchase_on_latest IS NULL) OR (original_purchase_precision = 'exact' "
                "AND original_purchase_on IS NOT NULL AND original_purchase_on_latest IS NOT NULL "
                "AND original_purchase_on_latest = original_purchase_on) OR "
                "(original_purchase_precision = 'approximate' AND original_purchase_on IS NOT NULL "
                "AND original_purchase_on_latest IS NOT NULL AND original_purchase_on_latest > "
                "original_purchase_on)"
            ),
            name="original_purchase_date_shape",
        ),
        CheckConstraint(
            (
                "(manufactured_precision = 'unknown' AND manufactured_on IS NULL AND "
                "manufactured_on_latest IS NULL) OR (manufactured_precision = 'exact' AND "
                "manufactured_on IS NOT NULL AND manufactured_on_latest IS NOT NULL AND "
                "manufactured_on_latest = manufactured_on) OR (manufactured_precision = "
                "'approximate' AND manufactured_on IS NOT NULL AND manufactured_on_latest IS NOT "
                "NULL AND manufactured_on_latest > manufactured_on)"
            ),
            name="manufactured_date_shape",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "section_id"],
            ["sections.tenant_id", "sections.id"],
            name="fk_items_section_id_sections",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["products.tenant_id", "products.id"],
            name="fk_items_product_id_products",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "section_id", "category_id"],
            ["categories.tenant_id", "categories.section_id", "categories.id"],
            name="fk_items_category_id_categories",
            ondelete="RESTRICT",
        ),
        Index("ix_items_section_stage", "tenant_id", "section_id", "stage"),
        Index("ix_items_serial", "tenant_id", "serial"),
        Index("ix_items_product_id", "tenant_id", "product_id"),
        Index("ix_items_name", "tenant_id", text("lower(name)")),
    )


class ItemSlot(UUIDPrimaryKeyMixin, Base):
    """The slots of one item. They are copied from the product's slots when the item is created or
    given a product, and can then be renamed, added to or removed on that item alone, when the
    hardware has been modified. Installations and link ends point here, never at `product_slots`, so
    editing a product never moves a part."""

    __tablename__ = "item_slots"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The item that has the slot.
    item_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: The product slot this was copied from. Null: added on this item.
    product_slot_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: For example `M.2 slot 2` or `Bay 3`.
    name: Mapped[str] = mapped_column(Text)
    #: As on `product_slots`. Null: untyped.
    slot_type: Mapped[str | None] = mapped_column(Text)
    #: Display order.
    sort_order: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    #: Set when the slot no longer exists on the hardware. Null: present. The row stays, because
    #: slot history points at it.
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), onupdate=func.now()
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_item_slots_tenant_id_id"),
        UniqueConstraint("tenant_id", "item_id", "id", name="uq_item_slots_tenant_id_item_id_id"),
        Index(
            "uq_item_slots_name",
            "tenant_id",
            "item_id",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("removed_at IS NULL"),
        ),
        ForeignKeyConstraint(
            ["tenant_id", "item_id"],
            ["items.tenant_id", "items.id"],
            name="fk_item_slots_item_id_items",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "product_slot_id"],
            ["product_slots.tenant_id", "product_slots.id"],
            name="fk_item_slots_product_slot_id_product_slots",
            ondelete="RESTRICT",
        ),
    )


class AssetTag(UUIDPrimaryKeyMixin, Base):
    """The tag ledger: every asset tag that has ever been assigned to an item or is held by a draft.
    It is both the home of live tags and the reservation table, so one unique index holds a tag
    against live items, against other drafts and against reuse."""

    __tablename__ = "asset_tags"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The tag as written, such as `LAB00019`.
    tag: Mapped[str] = mapped_column(Text)
    #: `reserved`: held by a draft changeset. `assigned`: an item's current tag. `retired`: an
    #: item's former tag, kept so it is never reused and an old label still resolves.
    state: Mapped[str] = mapped_column(Text)
    #: Allocated from the counter, or given explicitly (typed, or imported).
    origin: Mapped[str] = mapped_column(Text)
    #: The item the tag is or was on. Null: the tag is only reserved.
    item_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: The draft holding the reservation. Null: the tag is not a reservation. Discarding the draft
    #: deletes the row and frees the tag.
    changeset_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: The manifest's temporary id of the record the reservation is for. Null: not a reservation.
    changeset_local_id: Mapped[str | None] = mapped_column(Text)
    #: When the tag stopped being the item's current tag. Null: not retired.
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )

    __table_args__ = (
        one_of("state", "asset_tag_state"),
        one_of("origin", "asset_tag_origin"),
        UniqueConstraint("tenant_id", "id", name="uq_asset_tags_tenant_id_id"),
        Index("uq_asset_tags_tag", "tenant_id", text("lower(tag)"), unique=True),
        Index(
            "uq_asset_tags_current",
            "tenant_id",
            "item_id",
            unique=True,
            postgresql_where=text("state = 'assigned'"),
        ),
        CheckConstraint("btrim(tag) <> ''", name="tag_not_blank"),
        CheckConstraint(
            "(state = 'reserved') = (changeset_id IS NOT NULL)", name="reserved_by_changeset"
        ),
        CheckConstraint("(state = 'reserved') = (item_id IS NULL)", name="reserved_has_no_item"),
        CheckConstraint(
            "(state = 'reserved') = (changeset_local_id IS NOT NULL)", name="reserved_local_id"
        ),
        CheckConstraint("state <> 'reserved' OR origin = 'explicit'", name="reserved_is_explicit"),
        Index(
            "uq_asset_tags_one_per_draft_record",
            "tenant_id",
            "changeset_id",
            "changeset_local_id",
            unique=True,
            postgresql_where=text("state = 'reserved'"),
        ),
        CheckConstraint("(state = 'retired') = (retired_at IS NOT NULL)", name="retired_has_time"),
        ForeignKeyConstraint(
            ["tenant_id", "item_id"],
            ["items.tenant_id", "items.id"],
            name="fk_asset_tags_item_id_items",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "changeset_id"],
            ["changesets.tenant_id", "changesets.id"],
            name="fk_asset_tags_changeset_id_changesets",
            ondelete="CASCADE",
        ),
        Index("ix_asset_tags_changeset_id", "tenant_id", "changeset_id"),
    )
