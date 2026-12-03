"""Settings by scope, and the backup runs (`docs/schema.md` → *Settings by scope*).

Settings come in two scopes (brief → *Tenancy readiness*): instance settings, read
the same by every tenant, and tenant settings, read from the tenant's own row even
while there is one tenant (rule 15). The interface language, the date style and the
hour cycle are the instance's; the formatting locale, the time zone, the reference
currency, the asset-tag counter and the digest are the tenant's. Settings the process
needs before it can reach the database, and every secret, stay in the environment.

`instance_settings`:

Exactly one row, created by the migration that creates the table. The CHECK pins
the primary key to ``SINGLETON_ROW_ID`` so a second row is a constraint violation
rather than a second set of preferences. That id is the singleton's, not a
tenant's or a principal's: an instance has one set of instance settings.
"""

import uuid
from datetime import datetime, time

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    Text,
    Time,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import DateStyle, HourCycle, TextEnum
from app.models.vocabularies import one_of

#: The one primary-key value the singleton CHECK allows.
SINGLETON_ROW_ID = 1


class InstanceSettings(TimestampMixin, Base):
    __tablename__ = "instance_settings"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False, default=SINGLETON_ROW_ID)
    # BCP 47 tag of the interface language. en-AU is the canonical source
    # catalogue and fallback; additional languages ship with the repo.
    interface_language: Mapped[str]
    date_style: Mapped[DateStyle] = mapped_column(TextEnum(DateStyle))
    hour_cycle: Mapped[HourCycle] = mapped_column(TextEnum(HourCycle))
    #: How often the scheduled backup runs (M1 builds the run).
    backup_frequency: Mapped[str] = mapped_column(Text, server_default=text("'daily'"))
    #: When, in UTC. The instance has no time zone of its own.
    backup_time_utc: Mapped[time] = mapped_column(Time, server_default=text("'03:00'"))
    #: How many backups the target keeps.
    backup_keep: Mapped[int] = mapped_column(Integer, server_default=text("14"))

    __table_args__ = (
        one_of("date_style", "date_style"),
        one_of("hour_cycle", "hour_cycle"),
        one_of("backup_frequency", "backup_frequency"),
        CheckConstraint(f"id = {SINGLETON_ROW_ID}", name="singleton"),
        CheckConstraint("backup_keep > 0", name="backup_keep_positive"),
    )


class TenantSettings(Base):
    """A tenant's settings: one row per tenant, created with the tenant. Every one of these is read
    from here even while there is one tenant. The starter template creates no tenant setting, so
    this table is new in revision 001."""

    __tablename__ = "tenant_settings"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"), primary_key=True
    )
    #: BCP 47 tag for dates, numbers and money. Separate from the interface language on purpose.
    formatting_locale: Mapped[str] = mapped_column(Text, server_default=text("'en-AU'"))
    #: IANA zone name. It decides what "today" is for a live event.
    time_zone: Mapped[str] = mapped_column(Text, server_default=text("'UTC'"))
    #: ISO 4217 code. The default for new entries and the currency of new conversion snapshots.
    #: Changing it never restates a stored amount (rule 7). Null: nobody has chosen one, because
    #: the tenant has no administrator yet. Never a default (rule 6).
    reference_currency: Mapped[str | None] = mapped_column(Text)
    #: Whether a new record of a kind that uses tags gets the next number.
    asset_tag_auto: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    #: Whether devices and assemblies use asset tags.
    asset_tags_systems: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    #: Whether parts use asset tags.
    asset_tags_parts: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    #: Whether accessories use asset tags.
    asset_tags_accessories: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    #: Whether expansions use asset tags.
    asset_tags_expansions: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    #: For example `LAB`. Empty: no prefix.
    asset_tag_prefix: Mapped[str] = mapped_column(Text, server_default=text("''"))
    #: Zero-filled number length.
    asset_tag_digits: Mapped[int] = mapped_column(SmallInteger, server_default=text("5"))
    #: The next number to try. A row, not a sequence, so a rolled-back preview gives its numbers
    #: back.
    asset_tag_next: Mapped[int] = mapped_column(BigInteger, server_default=text("1"))
    #: How often the digest is sent.
    digest_frequency: Mapped[str] = mapped_column(Text, server_default=text("'weekly'"))
    #: ISO weekday for a weekly digest (1 is Monday).
    digest_weekday: Mapped[int] = mapped_column(SmallInteger, server_default=text("1"))
    #: When, in the tenant's time zone.
    digest_time: Mapped[time] = mapped_column(Time, server_default=text("'08:00'"))
    #: How far ahead "coverage ending" looks.
    coverage_window_days: Mapped[int] = mapped_column(Integer, server_default=text("90"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), onupdate=func.now()
    )

    __table_args__ = (
        one_of("digest_frequency", "digest_frequency"),
        CheckConstraint("reference_currency ~ '^[A-Z]{3}$'", name="reference_currency_code"),
        CheckConstraint("asset_tag_digits BETWEEN 1 AND 12", name="asset_tag_digits_range"),
        CheckConstraint("asset_tag_next >= 1", name="asset_tag_next_positive"),
        CheckConstraint("digest_weekday BETWEEN 1 AND 7", name="digest_weekday_range"),
        CheckConstraint("coverage_window_days > 0", name="coverage_window_positive"),
    )


class BackupRun(UUIDPrimaryKeyMixin, Base):
    """One run of the scheduled backup, which covers the database and the attachments. The attention
    view reads this table for "failed" and "overdue". New in revision 001: the starter template has
    no such table."""

    __tablename__ = "backup_runs"

    #: When the run began.
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    #: Null: still running, or the process died before it could say.
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: Where the run stands.
    status: Mapped[str] = mapped_column(Text)
    #: Null: not known, because the run has not succeeded.
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    #: What went wrong, without any credential. Null: nothing did.
    error: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        one_of("status", "backup_status"),
        CheckConstraint("(status = 'running') = (finished_at IS NULL)", name="finished_when_done"),
        CheckConstraint("finished_at >= started_at", name="finished_not_before_started"),
        CheckConstraint("status <> 'succeeded' OR error IS NULL", name="no_error_when_succeeded"),
        CheckConstraint("size_bytes IS NULL OR status = 'succeeded'", name="size_when_succeeded"),
        CheckConstraint("size_bytes >= 0", name="size_non_negative"),
        Index("ix_backup_runs_started_at", "started_at"),
    )
