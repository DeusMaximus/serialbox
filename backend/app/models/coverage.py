"""Coverage: templates, the coverage applied to each item, and usage limits
(`docs/schema.md` → *Coverage*). An item with no coverage row has unknown coverage,
never expired coverage (rule 6).
"""

import uuid
from datetime import date, datetime
from decimal import Decimal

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

from app.models.base import Base, UUIDPrimaryKeyMixin
from app.models.vocabularies import one_of


class CoverageTemplate(UUIDPrimaryKeyMixin, Base):
    """A reusable description of coverage, such as "manufacturer warranty, five years from
    purchase". Applying it to an item creates that item's own `coverages` row, so one drive's
    coverage can change without touching its neighbours'."""

    __tablename__ = "coverage_templates"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The template's name.
    name: Mapped[str] = mapped_column(Text)
    #: The kind of coverage.
    type: Mapped[str] = mapped_column(Text)
    #: Who provides it. Null: not recorded.
    provider_party_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: The model it is offered for by default. Null: any.
    product_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: The term. Null: the template sets no term.
    duration_months: Mapped[int | None] = mapped_column(Integer)
    #: Null: none.
    terms: Mapped[str | None] = mapped_column(Text)
    #: Null: none.
    claim_instructions: Mapped[str | None] = mapped_column(Text)
    #: Who a claim goes to. Null: not recorded.
    claim_via_party_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: Null: current.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), onupdate=func.now()
    )

    __table_args__ = (
        one_of("type", "coverage_type"),
        UniqueConstraint("tenant_id", "id", name="uq_coverage_templates_tenant_id_id"),
        Index("uq_coverage_templates_name", "tenant_id", text("lower(name)"), unique=True),
        CheckConstraint("duration_months > 0", name="duration_positive"),
        ForeignKeyConstraint(
            ["tenant_id", "provider_party_id"],
            ["parties.tenant_id", "parties.id"],
            name="fk_coverage_templates_provider_party_id_parties",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["products.tenant_id", "products.id"],
            name="fk_coverage_templates_product_id_products",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "claim_via_party_id"],
            ["parties.tenant_id", "parties.id"],
            name="fk_coverage_templates_claim_via_party_id_parties",
            ondelete="RESTRICT",
        ),
    )


class Coverage(UUIDPrimaryKeyMixin, Base):
    """A warranty, extended warranty or protection, linked to the items it covers. An item with no
    coverage row has unknown coverage, which is not expired coverage (rule 6)."""

    __tablename__ = "coverages"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The kind of coverage.
    type: Mapped[str] = mapped_column(Text)
    #: The plan's name. Null: none.
    name: Mapped[str | None] = mapped_column(Text)
    #: Who provides it. Null: not recorded.
    provider_party_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: The template it was created from. Null: entered directly.
    template_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: The `coverage` line that bought it. Null: it was not bought separately.
    acquisition_line_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: When coverage starts. Unknown: not recorded.
    starts_on: Mapped[date | None] = mapped_column(Date)
    starts_on_latest: Mapped[date | None] = mapped_column(Date)
    starts_precision: Mapped[str] = mapped_column(Text, server_default=text("'unknown'"))
    #: The term. Null: no term recorded.
    duration_months: Mapped[int | None] = mapped_column(Integer)
    #: When coverage ends. Unknown: the end is not known, or the coverage is open-ended. Never read
    #: as expired.
    ends_on: Mapped[date | None] = mapped_column(Date)
    ends_on_latest: Mapped[date | None] = mapped_column(Date)
    ends_precision: Mapped[str] = mapped_column(Text, server_default=text("'unknown'"))
    #: Where the end date comes from: entered as recorded, calculated from the start and the term,
    #: or confirmed by the provider. Null exactly when the end is unknown.
    end_basis: Mapped[str | None] = mapped_column(Text)
    #: Why a provider-confirmed date stands in place of the calculation. Null: none.
    basis_note: Mapped[str | None] = mapped_column(Text)
    #: True for coverage with no fixed end, such as a lifetime warranty.
    open_ended: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    #: Null: none.
    terms: Mapped[str | None] = mapped_column(Text)
    #: Null: none.
    claim_instructions: Mapped[str | None] = mapped_column(Text)
    #: Who a claim goes to. Null: not recorded.
    claim_via_party_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: Null: none.
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), onupdate=func.now()
    )

    __table_args__ = (
        one_of("type", "coverage_type"),
        one_of("starts_precision", "date_precision"),
        one_of("ends_precision", "date_precision"),
        one_of("end_basis", "coverage_end_basis"),
        UniqueConstraint("tenant_id", "id", name="uq_coverages_tenant_id_id"),
        CheckConstraint(
            (
                "(starts_precision = 'unknown' AND starts_on IS NULL AND starts_on_latest IS NULL) "
                "OR (starts_precision = 'exact' AND starts_on IS NOT NULL AND starts_on_latest IS "
                "NOT NULL AND starts_on_latest = starts_on) OR (starts_precision = 'approximate' "
                "AND starts_on IS NOT NULL AND starts_on_latest IS NOT NULL AND starts_on_latest > "
                "starts_on)"
            ),
            name="starts_date_shape",
        ),
        CheckConstraint(
            (
                "(ends_precision = 'unknown' AND ends_on IS NULL AND ends_on_latest IS NULL) OR "
                "(ends_precision = 'exact' AND ends_on IS NOT NULL AND ends_on_latest IS NOT NULL "
                "AND ends_on_latest = ends_on) OR (ends_precision = 'approximate' AND ends_on IS "
                "NOT NULL AND ends_on_latest IS NOT NULL AND ends_on_latest > ends_on)"
            ),
            name="ends_date_shape",
        ),
        UniqueConstraint("tenant_id", "acquisition_line_id", name="uq_coverages_acquisition_line"),
        CheckConstraint("duration_months > 0", name="duration_positive"),
        CheckConstraint(
            "(ends_precision = 'unknown') = (end_basis IS NULL)", name="basis_when_end_known"
        ),
        CheckConstraint(
            "NOT open_ended OR ends_precision = 'unknown'", name="open_ended_has_no_end"
        ),
        CheckConstraint("ends_on_latest >= starts_on", name="ends_not_before_start"),
        CheckConstraint(
            (
                "end_basis IS DISTINCT FROM 'calculated' OR COALESCE(duration_months IS NOT NULL "
                "AND starts_precision <> 'unknown' AND ends_precision <> 'unknown' AND ends_on = "
                "(starts_on + make_interval(months => duration_months))::date AND ends_on_latest = "
                "(starts_on_latest + make_interval(months => duration_months))::date, false)"
            ),
            name="calculated_matches_inputs",
        ),
        CheckConstraint(
            "end_basis IS DISTINCT FROM 'provider_confirmed' OR basis_note IS NOT NULL",
            name="confirmed_has_note",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "provider_party_id"],
            ["parties.tenant_id", "parties.id"],
            name="fk_coverages_provider_party_id_parties",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "template_id"],
            ["coverage_templates.tenant_id", "coverage_templates.id"],
            name="fk_coverages_template_id_coverage_templates",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "acquisition_line_id"],
            ["acquisition_lines.tenant_id", "acquisition_lines.id"],
            name="fk_coverages_acquisition_line_id_acquisition_lines",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "claim_via_party_id"],
            ["parties.tenant_id", "parties.id"],
            name="fk_coverages_claim_via_party_id_parties",
            ondelete="RESTRICT",
        ),
        Index("ix_coverages_ends", "tenant_id", "ends_on"),
    )


class CoverageItem(UUIDPrimaryKeyMixin, Base):
    """Which items a coverage covers."""

    __tablename__ = "coverage_items"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The coverage.
    coverage_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: A covered item.
    item_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_coverage_items_tenant_id_id"),
        UniqueConstraint("tenant_id", "coverage_id", "item_id", name="uq_coverage_items_pair"),
        ForeignKeyConstraint(
            ["tenant_id", "coverage_id"],
            ["coverages.tenant_id", "coverages.id"],
            name="fk_coverage_items_coverage_id_coverages",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "item_id"],
            ["items.tenant_id", "items.id"],
            name="fk_coverage_items_item_id_items",
            ondelete="RESTRICT",
        ),
        Index("ix_coverage_items_item", "tenant_id", "item_id"),
    )


class CoverageUsageLimit(UUIDPrimaryKeyMixin, Base):
    """A usage limit that ends coverage early, whichever comes first: written data, power-on hours,
    pages, distance. Stored from M1 and compared with nothing until M4's telemetry."""

    __tablename__ = "coverage_usage_limits"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The coverage the limit is on. Null: it is on a template.
    coverage_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: The template the limit is on. Null: it is on a coverage.
    template_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: What is limited.
    metric: Mapped[str] = mapped_column(Text)
    #: The limit. Not money.
    limit_value: Mapped[Decimal] = mapped_column(Numeric)
    #: The unit as stated, such as `TB` or `h`.
    unit: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )

    __table_args__ = (
        one_of("metric", "usage_metric"),
        UniqueConstraint("tenant_id", "id", name="uq_coverage_usage_limits_tenant_id_id"),
        CheckConstraint("num_nonnulls(coverage_id, template_id) = 1", name="one_owner"),
        CheckConstraint("limit_value > 0", name="limit_positive"),
        UniqueConstraint(
            "tenant_id", "coverage_id", "metric", name="uq_coverage_usage_limits_coverage_metric"
        ),
        UniqueConstraint(
            "tenant_id", "template_id", "metric", name="uq_coverage_usage_limits_template_metric"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "coverage_id"],
            ["coverages.tenant_id", "coverages.id"],
            name="fk_coverage_usage_limits_coverage_id_coverages",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "template_id"],
            ["coverage_templates.tenant_id", "coverage_templates.id"],
            name="fk_coverage_usage_limits_template_id_coverage_templates",
            ondelete="RESTRICT",
        ),
    )
