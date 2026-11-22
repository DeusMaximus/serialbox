"""Acquisitions: one receipt in one currency, its lines, and each item a line funded with
its share (`docs/schema.md` → *Acquisitions*; rules 7 and 8).
"""

import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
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


class Acquisition(UUIDPrimaryKeyMixin, Base):
    """How one or more items arrived: one order, gift, trade, warranty replacement or harvest. One
    receipt, in one currency."""

    __tablename__ = "acquisitions"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: How the items arrived.
    kind: Mapped[str] = mapped_column(Text)
    #: When the acquisition happened: the order date of a purchase. Unknown: not recorded.
    acquired_on: Mapped[date | None] = mapped_column(Date)
    acquired_on_latest: Mapped[date | None] = mapped_column(Date)
    acquired_precision: Mapped[str] = mapped_column(Text, server_default=text("'unknown'"))
    #: New, used or refurbished. Unknown is the default.
    condition: Mapped[str] = mapped_column(Text, server_default=text("'unknown'"))
    #: Who sold or gave it. Null: not recorded.
    seller_party_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: A business or a private individual, as it was for this sale. Unknown is the default, and is
    #: never read as private.
    seller_type: Mapped[str] = mapped_column(Text, server_default=text("'unknown'"))
    #: The marketplace it went through. Null: none recorded.
    marketplace_party_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: The seller's order number. Null: none recorded.
    order_reference: Mapped[str | None] = mapped_column(Text)
    #: ISO 4217 code of every amount on this acquisition's lines and shares. Stored once, here. No
    #: amount entered on another receipt is ever stored under it.
    currency: Mapped[str] = mapped_column(Text)
    #: `warranty_replacement` only: the claim that produced it. Null: not a replacement, or no claim
    #: was recorded.
    claim_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: Null: none.
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), onupdate=func.now()
    )

    __table_args__ = (
        one_of("kind", "acquisition_kind"),
        one_of("acquired_precision", "date_precision"),
        one_of("condition", "acquisition_condition"),
        one_of("seller_type", "seller_type"),
        UniqueConstraint("tenant_id", "id", name="uq_acquisitions_tenant_id_id"),
        CheckConstraint(
            (
                "(acquired_precision = 'unknown' AND acquired_on IS NULL AND acquired_on_latest IS "
                "NULL) OR (acquired_precision = 'exact' AND acquired_on IS NOT NULL AND "
                "acquired_on_latest IS NOT NULL AND acquired_on_latest = acquired_on) OR "
                "(acquired_precision = 'approximate' AND acquired_on IS NOT NULL AND "
                "acquired_on_latest IS NOT NULL AND acquired_on_latest > acquired_on)"
            ),
            name="acquired_date_shape",
        ),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_code"),
        CheckConstraint(
            "claim_id IS NULL OR kind = 'warranty_replacement'", name="claim_for_replacement"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "seller_party_id"],
            ["parties.tenant_id", "parties.id"],
            name="fk_acquisitions_seller_party_id_parties",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "marketplace_party_id"],
            ["parties.tenant_id", "parties.id"],
            name="fk_acquisitions_marketplace_party_id_parties",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "claim_id"],
            ["claims.tenant_id", "claims.id"],
            name="fk_acquisitions_claim_id_claims",
            ondelete="RESTRICT",
            # This key closes the cycle acquisitions -> claims -> coverages ->
            # acquisition_lines -> acquisitions, so it is the one added after the
            # tables when the metadata is sorted (revision 001 adds every key last).
            use_alter=True,
        ),
        Index("ix_acquisitions_acquired", "tenant_id", "acquired_on"),
        Index("ix_acquisitions_seller", "tenant_id", "seller_party_id"),
    )


class AcquisitionLine(UUIDPrimaryKeyMixin, Base):
    """One line of a receipt. Everything the receipt charged or took off is a line, so the lines add
    up to what was paid."""

    __tablename__ = "acquisition_lines"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The acquisition.
    acquisition_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: Order on the receipt.
    position: Mapped[int] = mapped_column(Integer)
    #: `item`: funds one or more items. `coverage`: buys coverage. `shipping`: delivery and
    #: handling. `discount`: an amount taken off. `untracked`: things bought that are not inventory.
    kind: Mapped[str] = mapped_column(Text)
    #: The line as the receipt words it. Null: none.
    description: Mapped[str | None] = mapped_column(Text)
    #: The line total in the acquisition's currency, in minor units. A discount is stored positive.
    #: Null: unknown, allowed on `item` and `coverage` lines only. Zero is a fact: a warranty
    #: replacement's line is 0.
    amount_minor: Mapped[int | None] = mapped_column(BigInteger)
    #: The line total converted to the reference currency of the day, snapshotted at entry and never
    #: recalculated. Null: no snapshot was taken, usually because the receipt was already in the
    #: reference currency.
    ref_minor: Mapped[int | None] = mapped_column(BigInteger)
    #: The snapshot's own currency. Null exactly when the snapshot is. It is on the row, so a
    #: snapshot can never be read under another label.
    ref_currency: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), onupdate=func.now()
    )

    __table_args__ = (
        one_of("kind", "acquisition_line_kind"),
        UniqueConstraint("tenant_id", "id", name="uq_acquisition_lines_tenant_id_id"),
        CheckConstraint("(ref_minor IS NULL) = (ref_currency IS NULL)", name="ref_pair"),
        CheckConstraint("ref_currency ~ '^[A-Z]{3}$'", name="ref_currency_code"),
        UniqueConstraint(
            "tenant_id", "acquisition_id", "position", name="uq_acquisition_lines_position"
        ),
        CheckConstraint("position >= 1", name="position_positive"),
        Index(
            "uq_acquisition_lines_one_untracked",
            "tenant_id",
            "acquisition_id",
            unique=True,
            postgresql_where=text("kind = 'untracked'"),
        ),
        CheckConstraint("amount_minor >= 0 AND ref_minor >= 0", name="amount_non_negative"),
        CheckConstraint(
            "kind IN ('item', 'coverage') OR amount_minor IS NOT NULL",
            name="amount_known_unless_item_or_coverage",
        ),
        CheckConstraint("ref_minor IS NULL OR amount_minor IS NOT NULL", name="ref_needs_amount"),
        CheckConstraint("amount_minor <> 0 OR ref_minor = 0", name="ref_zero_when_amount_zero"),
        ForeignKeyConstraint(
            ["tenant_id", "acquisition_id"],
            ["acquisitions.tenant_id", "acquisitions.id"],
            name="fk_acquisition_lines_acquisition_id_acquisitions",
            ondelete="RESTRICT",
        ),
        Index("ix_acquisition_lines_acquisition", "tenant_id", "acquisition_id"),
    )


class AcquisitionLineItem(UUIDPrimaryKeyMixin, Base):
    """The link between an `item` line and each item it funded, with that item's share of the line.
    An item appears here once in its life, so its cost can be counted once."""

    __tablename__ = "acquisition_line_items"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The line.
    line_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: The item.
    item_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: The item's share of the line's amount, in the acquisition's currency. Null: unknown. Never
    #: invented, and never read as 0. It has no snapshot of its own: its part of the line's snapshot
    #: is derived on read.
    allocated_minor: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), onupdate=func.now()
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_acquisition_line_items_tenant_id_id"),
        UniqueConstraint("tenant_id", "item_id", name="uq_acquisition_line_items_item"),
        CheckConstraint("allocated_minor >= 0", name="allocated_non_negative"),
        ForeignKeyConstraint(
            ["tenant_id", "line_id"],
            ["acquisition_lines.tenant_id", "acquisition_lines.id"],
            name="fk_acquisition_line_items_line_id_acquisition_lines",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "item_id"],
            ["items.tenant_id", "items.id"],
            name="fk_acquisition_line_items_item_id_items",
            ondelete="RESTRICT",
        ),
        Index("ix_acquisition_line_items_line", "tenant_id", "line_id"),
    )
