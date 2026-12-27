"""Reference records: the people, places, sections, categories, parties and products that
items refer to (`docs/schema.md` → *Reference records*). All are tenant-owned, and none
is deleted once something refers to it: each has `archived_at` (rule 4).
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import JSON_DOCUMENT, Base, UUIDPrimaryKeyMixin
from app.models.vocabularies import one_of


class Person(UUIDPrimaryKeyMixin, Base):
    """Someone who can own, use or borrow things. A person signs in only if linked to a
    membership."""

    __tablename__ = "people"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The person's name.
    name: Mapped[str] = mapped_column(Text)
    #: The membership this person signs in with. Null: the person has no sign-in.
    membership_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: Null: none.
    notes: Mapped[str | None] = mapped_column(Text)
    #: Set when the person is retired from pickers. Null: current. Never deleted once history names
    #: them (rule 4).
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), onupdate=func.now()
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_people_tenant_id_id"),
        UniqueConstraint("tenant_id", "membership_id", name="uq_people_tenant_id_membership_id"),
        ForeignKeyConstraint(
            ["tenant_id", "membership_id"],
            ["membership.tenant_id", "membership.id"],
            name="fk_people_membership_id_membership",
            ondelete="RESTRICT",
        ),
    )


class Place(UUIDPrimaryKeyMixin, Base):
    """The place hierarchy: site, then room, then rack, shelf or box. A supplier's premises or
    another household is a site."""

    __tablename__ = "places"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The place this one is in. Null: a top-level place.
    parent_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: The name within its parent.
    name: Mapped[str] = mapped_column(Text)
    #: What sort of place.
    kind: Mapped[str] = mapped_column(Text)
    #: Null: none.
    notes: Mapped[str | None] = mapped_column(Text)
    #: Set for a historical place, such as a previous address. Null: current.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), onupdate=func.now()
    )

    __table_args__ = (
        one_of("kind", "place_kind"),
        UniqueConstraint("tenant_id", "id", name="uq_places_tenant_id_id"),
        Index(
            "uq_places_path",
            "tenant_id",
            "parent_id",
            text("lower(name)"),
            unique=True,
            postgresql_nulls_not_distinct=True,
        ),
        CheckConstraint("parent_id <> id", name="not_own_parent"),
        ForeignKeyConstraint(
            ["tenant_id", "parent_id"],
            ["places.tenant_id", "places.id"],
            name="fk_places_parent_id_places",
            ondelete="RESTRICT",
        ),
    )


class Section(UUIDPrimaryKeyMixin, Base):
    """A separate inventory with its own lists, categories and feature set. Revision 001 creates
    Devices for the default tenant. M2 adds Infrastructure as a row, not as a schema change."""

    __tablename__ = "sections"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: A stable slug, such as `devices`.
    key: Mapped[str] = mapped_column(Text)
    #: The display name.
    name: Mapped[str] = mapped_column(Text)
    #: Whether items here get roles, the building stage, assemblies and *used with* links.
    system_features: Mapped[bool] = mapped_column(Boolean)
    #: What a new item's primary assignee defaults to: a person (Devices) or a place
    #: (Infrastructure).
    default_primary_assignee: Mapped[str] = mapped_column(Text)
    #: Whether items in this section use asset tags. Null: the setting for the item's form
    #: decides (`tenant_settings`). A category's own value comes first.
    asset_tags_in_use: Mapped[bool | None] = mapped_column(Boolean)
    #: Position in the section switcher.
    sort_order: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    #: Null: current.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), onupdate=func.now()
    )

    __table_args__ = (
        one_of("default_primary_assignee", "assignee_kind"),
        UniqueConstraint("tenant_id", "id", name="uq_sections_tenant_id_id"),
        UniqueConstraint("tenant_id", "key", name="uq_sections_tenant_id_key"),
    )


class Category(UUIDPrimaryKeyMixin, Base):
    """A section's categories: descriptions and filters such as "NVMe drive" or "monitor". A
    category can also say whether its items use asset tags, whatever their form's setting says."""

    __tablename__ = "categories"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The section the category belongs to.
    section_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: The category name.
    name: Mapped[str] = mapped_column(Text)
    #: Whether items in this category use asset tags. Null: the section's value decides, and
    #: then the setting for the item's form (`tenant_settings`).
    asset_tags_in_use: Mapped[bool | None] = mapped_column(Boolean)
    #: Null: current.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), onupdate=func.now()
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_categories_tenant_id_id"),
        UniqueConstraint(
            "tenant_id", "section_id", "id", name="uq_categories_tenant_id_section_id_id"
        ),
        Index("uq_categories_name", "tenant_id", "section_id", text("lower(name)"), unique=True),
        ForeignKeyConstraint(
            ["tenant_id", "section_id"],
            ["sections.tenant_id", "sections.id"],
            name="fk_categories_section_id_sections",
            ondelete="RESTRICT",
        ),
    )


class Party(UUIDPrimaryKeyMixin, Base):
    """An outside party: a seller, a marketplace, a manufacturer, a coverage provider or a claim
    counterparty. One table, because the same business is often several of these. This is rule 4's
    "supplier"."""

    __tablename__ = "parties"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The party's name.
    name: Mapped[str] = mapped_column(Text)
    #: Null: none recorded.
    url: Mapped[str | None] = mapped_column(Text)
    #: Null: none.
    notes: Mapped[str | None] = mapped_column(Text)
    #: Null: current. Never deleted once history names it.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), onupdate=func.now()
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_parties_tenant_id_id"),
        Index("uq_parties_name", "tenant_id", text("lower(name)"), unique=True),
    )


class Product(UUIDPrimaryKeyMixin, Base):
    """Shared model information, reused by many items. Editing a product never rewrites an item's
    history."""

    __tablename__ = "products"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The maker. Null: not recorded.
    manufacturer_party_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: The model name.
    name: Mapped[str] = mapped_column(Text)
    #: Null: none recorded.
    model_number: Mapped[str | None] = mapped_column(Text)
    #: Pre-fills a new item's category. Null: no default.
    default_category_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: When the maker stops supporting the model. Unknown: not recorded.
    end_of_life_on: Mapped[date | None] = mapped_column(Date)
    end_of_life_on_latest: Mapped[date | None] = mapped_column(Date)
    end_of_life_precision: Mapped[str] = mapped_column(Text, server_default=text("'unknown'"))
    #: Null: none.
    notes: Mapped[str | None] = mapped_column(Text)
    #: Null: current. Never deleted once an item uses it.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), onupdate=func.now()
    )

    __table_args__ = (
        one_of("end_of_life_precision", "date_precision"),
        UniqueConstraint("tenant_id", "id", name="uq_products_tenant_id_id"),
        Index(
            "uq_products_identity",
            "tenant_id",
            "manufacturer_party_id",
            text("lower(name)"),
            text("lower(model_number)"),
            unique=True,
            postgresql_nulls_not_distinct=True,
        ),
        CheckConstraint(
            (
                "(end_of_life_precision = 'unknown' AND end_of_life_on IS NULL AND "
                "end_of_life_on_latest IS NULL) OR (end_of_life_precision = 'exact' AND "
                "end_of_life_on IS NOT NULL AND end_of_life_on_latest IS NOT NULL AND "
                "end_of_life_on_latest = end_of_life_on) OR (end_of_life_precision = 'approximate' "
                "AND end_of_life_on IS NOT NULL AND end_of_life_on_latest IS NOT NULL AND "
                "end_of_life_on_latest > end_of_life_on)"
            ),
            name="end_of_life_date_shape",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "manufacturer_party_id"],
            ["parties.tenant_id", "parties.id"],
            name="fk_products_manufacturer_party_id_parties",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "default_category_id"],
            ["categories.tenant_id", "categories.id"],
            name="fk_products_default_category_id_categories",
            ondelete="RESTRICT",
        ),
    )


class ProductSlot(UUIDPrimaryKeyMixin, Base):
    """What a model can physically take: one row per bay, port or socket. A "2 × SFP+" model has two
    rows."""

    __tablename__ = "product_slots"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The model.
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: For example `M.2 slot 2` or `Bay 3`.
    name: Mapped[str] = mapped_column(Text)
    #: A free-text type key such as `m2-2280` or `sfp+`, compared with a part's form factor to warn,
    #: never to block. Null: untyped, so no fit warning is possible.
    slot_type: Mapped[str | None] = mapped_column(Text)
    #: Display order.
    sort_order: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), onupdate=func.now()
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_product_slots_tenant_id_id"),
        Index("uq_product_slots_name", "tenant_id", "product_id", text("lower(name)"), unique=True),
        ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["products.tenant_id", "products.id"],
            name="fk_product_slots_product_id_products",
            ondelete="RESTRICT",
        ),
    )


class Field(UUIDPrimaryKeyMixin, Base):
    """A field definition. In M1 these are the typed product specifications (capacity, interface,
    form factor, rated endurance). M2's stackable field groups extend this table and do not replace
    it (Later milestones)."""

    __tablename__ = "fields"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: A stable key, such as `capacity`.
    key: Mapped[str] = mapped_column(Text)
    #: The display label.
    label: Mapped[str] = mapped_column(Text)
    #: What the field means and which values are valid. MCP exposes it.
    description: Mapped[str] = mapped_column(Text)
    #: What carries the value. `product` in M1.
    target: Mapped[str] = mapped_column(Text)
    #: The value's type.
    data_type: Mapped[str] = mapped_column(Text)
    #: The default unit for a number. Null: the field has no unit.
    unit: Mapped[str | None] = mapped_column(Text)
    #: The allowed values of a `select` field. Null: not a select.
    options: Mapped[Any | None] = mapped_column(JSON_DOCUMENT)
    #: Null: current.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), onupdate=func.now()
    )

    __table_args__ = (
        one_of("target", "field_target"),
        one_of("data_type", "field_data_type"),
        UniqueConstraint("tenant_id", "id", name="uq_fields_tenant_id_id"),
        UniqueConstraint("tenant_id", "target", "key", name="uq_fields_key"),
        UniqueConstraint("tenant_id", "id", "data_type", name="uq_fields_tenant_id_id_data_type"),
        CheckConstraint(
            "(data_type = 'select') = (options IS NOT NULL)", name="options_for_select"
        ),
        CheckConstraint(
            (
                "CASE WHEN options IS NULL THEN true WHEN jsonb_typeof(options) = 'array' THEN "
                "jsonb_array_length(options) > 0 AND NOT jsonb_path_exists(options, 'strict $[*] ? "
                '(@.type() != "string")\') ELSE false END'
            ),
            name="options_is_a_list",
        ),
        CheckConstraint("unit IS NULL OR data_type = 'number'", name="unit_for_number"),
    )


class ProductFieldValue(UUIDPrimaryKeyMixin, Base):
    """One specification value of one product. No row means the value was never recorded, which is
    not the same as zero or "no" (rule 6)."""

    __tablename__ = "product_field_values"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The model.
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: The field. Held to the field's type by a three-column key.
    field_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: The field's type, repeated here so that the key below holds it equal to `fields.data_type`
    #: and the check below can read it.
    data_type: Mapped[str] = mapped_column(Text)
    #: Set for `text` and `select`.
    value_text: Mapped[str | None] = mapped_column(Text)
    #: Set for `number`. Not money: money is never numeric (rule 7).
    value_number: Mapped[Decimal | None] = mapped_column(Numeric)
    #: The unit as entered, such as `TB`. Null: the number has no unit, or the value is not a
    #: number.
    value_unit: Mapped[str | None] = mapped_column(Text)
    #: Set for `yes_no`.
    value_bool: Mapped[bool | None] = mapped_column(Boolean)
    #: Set for `date`.
    value_date: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), onupdate=func.now()
    )

    __table_args__ = (
        one_of("data_type", "field_data_type"),
        UniqueConstraint("tenant_id", "id", name="uq_product_field_values_tenant_id_id"),
        UniqueConstraint(
            "tenant_id", "product_id", "field_id", name="uq_product_field_values_product_field"
        ),
        CheckConstraint(
            "num_nonnulls(value_text, value_number, value_bool, value_date) = 1", name="one_value"
        ),
        CheckConstraint(
            (
                "(data_type IN ('text', 'select') AND value_text IS NOT NULL) OR (data_type = "
                "'number' AND value_number IS NOT NULL) OR (data_type = 'yes_no' AND value_bool IS "
                "NOT NULL) OR (data_type = 'date' AND value_date IS NOT NULL)"
            ),
            name="value_matches_type",
        ),
        CheckConstraint("value_unit IS NULL OR value_number IS NOT NULL", name="unit_with_number"),
        ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["products.tenant_id", "products.id"],
            name="fk_product_field_values_product_id_products",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "field_id", "data_type"],
            ["fields.tenant_id", "fields.id", "fields.data_type"],
            name="fk_product_field_values_field_id_fields",
            ondelete="RESTRICT",
        ),
    )
