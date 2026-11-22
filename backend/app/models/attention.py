"""Attention and notifications (`docs/schema.md` → *Attention, notifications and the audit
log*): what a person did about a computed condition, what was sent, and where.
Disposable state: losing every row loses no fact.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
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


class NotificationTarget(UUIDPrimaryKeyMixin, Base):
    """Where digests and webhooks go: one URL-style target each (ntfy, email, a webhook for n8n or
    Home Assistant)."""

    __tablename__ = "notification_targets"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The target's label.
    name: Mapped[str] = mapped_column(Text)
    #: The target URL, encrypted with an instance key. A target URL usually carries a token, so it
    #: is a credential: never exported, never logged, never echoed in an error (rule 20).
    url_ciphertext: Mapped[str] = mapped_column(Text)
    #: The scheme and host only, for display.
    url_hint: Mapped[str] = mapped_column(Text)
    #: Whether anything is sent to it.
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    #: Whether it receives the digest.
    sends_digest: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), onupdate=func.now()
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_notification_targets_tenant_id_id"),
        Index("uq_notification_targets_name", "tenant_id", text("lower(name)"), unique=True),
        CheckConstraint("url_hint ~ '^[a-z][a-z0-9+.-]*://[^/?#@]+$'", name="url_hint_shape"),
    )


class AlertState(UUIDPrimaryKeyMixin, Base):
    """What the administrator has done about a condition the attention view found: acknowledged it,
    or snoozed it. The conditions themselves are computed on every read and are never stored, so
    this table can be emptied without losing a fact."""

    __tablename__ = "alert_states"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: Which attention rule.
    rule: Mapped[str] = mapped_column(Text)
    #: What kind of record the condition is about. Null: the condition has no record, such as a
    #: failed backup.
    subject_type: Mapped[str | None] = mapped_column(Text)
    #: That record's id. Not a foreign key: this is disposable state about a computed condition,
    #: pruned when its subject or its condition goes. Null exactly when the type is.
    subject_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: What makes this occurrence distinct, such as the expiry date an alert is about. A changed
    #: basis is a new alert.
    basis_key: Mapped[str] = mapped_column(Text, server_default=text("''"))
    #: When the condition was first found.
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    #: Null: not acknowledged.
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: Null: not acknowledged.
    acknowledged_by_principal_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("principal.id", ondelete="RESTRICT")
    )
    #: Null: not snoozed.
    snoozed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        one_of("rule", "alert_rule"),
        one_of("subject_type", "alert_subject"),
        UniqueConstraint("tenant_id", "id", name="uq_alert_states_tenant_id_id"),
        UniqueConstraint(
            "tenant_id",
            "rule",
            "subject_type",
            "subject_id",
            "basis_key",
            name="uq_alert_states_occurrence",
            postgresql_nulls_not_distinct=True,
        ),
        CheckConstraint("(subject_type IS NULL) = (subject_id IS NULL)", name="subject_pair"),
        CheckConstraint(
            "(acknowledged_at IS NULL) = (acknowledged_by_principal_id IS NULL)",
            name="acknowledged_pair",
        ),
    )


class AlertDelivery(UUIDPrimaryKeyMixin, Base):
    """One delivery of one alert to one target, so the same condition is not sent every day."""

    __tablename__ = "alert_deliveries"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The occurrence.
    alert_state_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: Where it went.
    target_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: When.
    delivered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    #: Sent or failed.
    outcome: Mapped[str] = mapped_column(Text)
    #: A failure's reason, without the target URL. Null: none.
    detail: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        one_of("outcome", "delivery_outcome"),
        UniqueConstraint("tenant_id", "id", name="uq_alert_deliveries_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "alert_state_id"],
            ["alert_states.tenant_id", "alert_states.id"],
            name="fk_alert_deliveries_alert_state_id_alert_states",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "target_id"],
            ["notification_targets.tenant_id", "notification_targets.id"],
            name="fk_alert_deliveries_target_id_notification_targets",
            ondelete="CASCADE",
        ),
        Index("ix_alert_deliveries_alert", "tenant_id", "alert_state_id", "target_id"),
    )
