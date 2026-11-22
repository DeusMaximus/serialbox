"""Cases and claims (`docs/schema.md` → *Cases and claims*). Claim progress lives in
`claims` and nowhere on the item (rule 3).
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
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDPrimaryKeyMixin
from app.models.vocabularies import one_of


class Case(UUIDPrimaryKeyMixin, Base):
    """A failure or maintenance matter concerning one item: symptoms, entries, costs and outcome."""

    __tablename__ = "cases"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The affected item.
    item_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: Failure or maintenance.
    kind: Mapped[str] = mapped_column(Text)
    #: Open or resolved.
    status: Mapped[str] = mapped_column(Text, server_default=text("'open'"))
    #: A one-line summary.
    title: Mapped[str] = mapped_column(Text)
    #: Null: none recorded.
    symptoms: Mapped[str | None] = mapped_column(Text)
    #: When the trouble was first noticed. Unknown: not recorded.
    first_symptoms_on: Mapped[date | None] = mapped_column(Date)
    first_symptoms_on_latest: Mapped[date | None] = mapped_column(Date)
    first_symptoms_precision: Mapped[str] = mapped_column(Text, server_default=text("'unknown'"))
    #: The `condition_changed` event that recorded the failure. It holds the failure date. Null: the
    #: case has no failure event, such as maintenance.
    failure_event_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: The system the item was in. Null: it was in none, or that was not recorded.
    system_item_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: The installation the item was in. It gives the slot, which is what makes slot history. Null:
    #: not installed, or not recorded.
    installation_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: The household user who reported it (M3). Null: the administrator opened it.
    reported_by_person_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: What came of it, in words. Null: none yet.
    outcome: Mapped[str | None] = mapped_column(Text)
    #: When the case was resolved. Unknown: not resolved, or resolved at a time nobody recorded.
    resolved_on: Mapped[date | None] = mapped_column(Date)
    resolved_on_latest: Mapped[date | None] = mapped_column(Date)
    resolved_precision: Mapped[str] = mapped_column(Text, server_default=text("'unknown'"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), onupdate=func.now()
    )

    __table_args__ = (
        one_of("kind", "case_kind"),
        one_of("status", "case_status"),
        one_of("first_symptoms_precision", "date_precision"),
        one_of("resolved_precision", "date_precision"),
        UniqueConstraint("tenant_id", "id", name="uq_cases_tenant_id_id"),
        CheckConstraint(
            (
                "(first_symptoms_precision = 'unknown' AND first_symptoms_on IS NULL AND "
                "first_symptoms_on_latest IS NULL) OR (first_symptoms_precision = 'exact' AND "
                "first_symptoms_on IS NOT NULL AND first_symptoms_on_latest IS NOT NULL AND "
                "first_symptoms_on_latest = first_symptoms_on) OR (first_symptoms_precision = "
                "'approximate' AND first_symptoms_on IS NOT NULL AND first_symptoms_on_latest IS "
                "NOT NULL AND first_symptoms_on_latest > first_symptoms_on)"
            ),
            name="first_symptoms_date_shape",
        ),
        CheckConstraint(
            (
                "(resolved_precision = 'unknown' AND resolved_on IS NULL AND resolved_on_latest IS "
                "NULL) OR (resolved_precision = 'exact' AND resolved_on IS NOT NULL AND "
                "resolved_on_latest IS NOT NULL AND resolved_on_latest = resolved_on) OR "
                "(resolved_precision = 'approximate' AND resolved_on IS NOT NULL AND "
                "resolved_on_latest IS NOT NULL AND resolved_on_latest > resolved_on)"
            ),
            name="resolved_date_shape",
        ),
        CheckConstraint(
            "resolved_precision = 'unknown' OR status = 'resolved'",
            name="resolved_date_needs_status",
        ),
        CheckConstraint(
            "resolved_on_latest >= first_symptoms_on", name="resolved_not_before_symptoms"
        ),
        CheckConstraint(
            "failure_event_id IS NULL OR kind = 'failure'", name="failure_event_for_failure"
        ),
        CheckConstraint("system_item_id <> item_id", name="system_is_another_item"),
        ForeignKeyConstraint(
            ["tenant_id", "item_id"],
            ["items.tenant_id", "items.id"],
            name="fk_cases_item_id_items",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "system_item_id"],
            ["items.tenant_id", "items.id"],
            name="fk_cases_system_item_id_items",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "reported_by_person_id"],
            ["people.tenant_id", "people.id"],
            name="fk_cases_reported_by_person_id_people",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "item_id", "installation_id"],
            ["installations.tenant_id", "installations.item_id", "installations.id"],
            name="fk_cases_installation_id_installations",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "item_id", "failure_event_id"],
            ["events.tenant_id", "events.item_id", "events.id"],
            name="fk_cases_failure_event_id_events",
            ondelete="RESTRICT",
        ),
        Index("ix_cases_item", "tenant_id", "item_id"),
        Index("ix_cases_system", "tenant_id", "system_item_id"),
        Index("ix_cases_installation", "tenant_id", "installation_id"),
        Index("ix_cases_open", "tenant_id", "status"),
    )


class Claim(UUIDPrimaryKeyMixin, Base):
    """A case taken to a supplier. Its progress is a status and a follow-up date, with dated entries
    on the case. Claim progress lives here and nowhere on the item (rule 3)."""

    __tablename__ = "claims"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The case.
    case_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: Who the claim is with. Null: not recorded.
    party_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: The coverage claimed under. Null: none recorded.
    coverage_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: The supplier's reference, such as an RMA number. Null: none yet.
    reference: Mapped[str | None] = mapped_column(Text)
    #: Open, waiting on the supplier, or resolved.
    status: Mapped[str] = mapped_column(Text, server_default=text("'open'"))
    #: When to chase it. A plan, not a fact, so it has no precision. Null: no follow-up set.
    follow_up_on: Mapped[date | None] = mapped_column(Date)
    #: How it ended. Null: not resolved, or resolved with no outcome recorded.
    outcome: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), onupdate=func.now()
    )

    __table_args__ = (
        one_of("status", "claim_status"),
        one_of("outcome", "claim_outcome"),
        UniqueConstraint("tenant_id", "id", name="uq_claims_tenant_id_id"),
        UniqueConstraint("tenant_id", "case_id", "id", name="uq_claims_tenant_id_case_id_id"),
        CheckConstraint("outcome IS NULL OR status = 'resolved'", name="outcome_when_resolved"),
        ForeignKeyConstraint(
            ["tenant_id", "case_id"],
            ["cases.tenant_id", "cases.id"],
            name="fk_claims_case_id_cases",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "party_id"],
            ["parties.tenant_id", "parties.id"],
            name="fk_claims_party_id_parties",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "coverage_id"],
            ["coverages.tenant_id", "coverages.id"],
            name="fk_claims_coverage_id_coverages",
            ondelete="RESTRICT",
        ),
        Index(
            "ix_claims_follow_up",
            "tenant_id",
            "follow_up_on",
            postgresql_where=text("status <> 'resolved'"),
        ),
    )


class CaseEntry(UUIDPrimaryKeyMixin, Base):
    """A dated entry on a case: a note, an action taken, a diagnostic, a piece of correspondence. A
    claim's progress is its entries."""

    __tablename__ = "case_entries"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The case.
    case_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: The claim the entry is about. Null: it is about the case as a whole.
    claim_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: What sort of entry.
    kind: Mapped[str] = mapped_column(Text)
    #: When it happened. Unknown: nobody knows when.
    occurred_at: Mapped[date | None] = mapped_column(Date)
    occurred_at_latest: Mapped[date | None] = mapped_column(Date)
    occurred_precision: Mapped[str] = mapped_column(Text, server_default=text("'unknown'"))
    #: When it was recorded.
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    #: The entry.
    body: Mapped[str] = mapped_column(Text)

    __table_args__ = (
        one_of("kind", "case_entry_kind"),
        one_of("occurred_precision", "date_precision"),
        UniqueConstraint("tenant_id", "id", name="uq_case_entries_tenant_id_id"),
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
        ForeignKeyConstraint(
            ["tenant_id", "case_id"],
            ["cases.tenant_id", "cases.id"],
            name="fk_case_entries_case_id_cases",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "case_id", "claim_id"],
            ["claims.tenant_id", "claims.case_id", "claims.id"],
            name="fk_case_entries_claim_id_claims",
            ondelete="RESTRICT",
        ),
        Index("ix_case_entries_case", "tenant_id", "case_id", "occurred_at"),
    )


class CaseCost(UUIDPrimaryKeyMixin, Base):
    """Money spent on a case: a repair, a part that is not inventory, a shipping fee for a return.
    It counts in historical spending only, never in inventory spending and never in a system's
    hardware cost (rule 8)."""

    __tablename__ = "case_costs"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The case.
    case_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: What it was for.
    description: Mapped[str] = mapped_column(Text)
    #: The amount, in minor units. Null: a cost was incurred and its amount is unknown. Never read
    #: as 0.
    amount_minor: Mapped[int | None] = mapped_column(BigInteger)
    #: ISO 4217 code.
    currency: Mapped[str] = mapped_column(Text)
    #: The amount in the reference currency of the day, snapshotted at entry. Null: no snapshot.
    ref_minor: Mapped[int | None] = mapped_column(BigInteger)
    #: The snapshot's currency. Null exactly when the snapshot is.
    ref_currency: Mapped[str | None] = mapped_column(Text)
    #: When the cost was incurred. Unknown: not recorded.
    incurred_on: Mapped[date | None] = mapped_column(Date)
    incurred_on_latest: Mapped[date | None] = mapped_column(Date)
    incurred_precision: Mapped[str] = mapped_column(Text, server_default=text("'unknown'"))
    #: Who was paid. Null: not recorded.
    party_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), onupdate=func.now()
    )

    __table_args__ = (
        one_of("incurred_precision", "date_precision"),
        UniqueConstraint("tenant_id", "id", name="uq_case_costs_tenant_id_id"),
        CheckConstraint(
            (
                "(incurred_precision = 'unknown' AND incurred_on IS NULL AND incurred_on_latest IS "
                "NULL) OR (incurred_precision = 'exact' AND incurred_on IS NOT NULL AND "
                "incurred_on_latest IS NOT NULL AND incurred_on_latest = incurred_on) OR "
                "(incurred_precision = 'approximate' AND incurred_on IS NOT NULL AND "
                "incurred_on_latest IS NOT NULL AND incurred_on_latest > incurred_on)"
            ),
            name="incurred_date_shape",
        ),
        CheckConstraint(
            "currency ~ '^[A-Z]{3}$' AND ref_currency ~ '^[A-Z]{3}$'", name="currency_code"
        ),
        CheckConstraint("(ref_minor IS NULL) = (ref_currency IS NULL)", name="ref_pair"),
        CheckConstraint("ref_currency <> currency", name="ref_in_another_currency"),
        CheckConstraint("amount_minor <> 0 OR ref_minor = 0", name="ref_zero_when_amount_zero"),
        CheckConstraint("ref_minor IS NULL OR amount_minor IS NOT NULL", name="ref_needs_amount"),
        CheckConstraint("amount_minor >= 0 AND ref_minor >= 0", name="amount_non_negative"),
        ForeignKeyConstraint(
            ["tenant_id", "case_id"],
            ["cases.tenant_id", "cases.id"],
            name="fk_case_costs_case_id_cases",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "party_id"],
            ["parties.tenant_id", "parties.id"],
            name="fk_case_costs_party_id_parties",
            ondelete="RESTRICT",
        ),
        Index("ix_case_costs_case", "tenant_id", "case_id"),
    )
