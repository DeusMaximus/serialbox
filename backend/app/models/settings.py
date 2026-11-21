"""The instance-settings singleton.

Settings come in two scopes (brief → *Tenancy readiness*): instance settings,
read the same by every tenant, and tenant settings. Which setting belongs to
which scope is *Schema design*'s call (#3), so the starter template carries the
mechanism with only the presentation settings the brief does not name as
tenant-scoped: the interface language, the date style and the hour cycle. The
formatting locale, time zone and reference currency the source carried here are
tenant settings by the brief, and the template creates no tenant setting.

Exactly one row, created by the migration that creates the table. The CHECK pins
the primary key to ``SINGLETON_ROW_ID`` so a second row is a constraint violation
rather than a second set of preferences. That id is the singleton's, not a
tenant's or a principal's: an instance has one set of instance settings.
"""

from sqlalchemy import CheckConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin
from app.models.enums import DateStyle, HourCycle, text_enum

#: The one primary-key value the singleton CHECK allows.
SINGLETON_ROW_ID = 1


class InstanceSettings(TimestampMixin, Base):
    __tablename__ = "instance_settings"

    id: Mapped[int] = mapped_column(primary_key=True, default=SINGLETON_ROW_ID)
    # BCP 47 tag of the interface language. en-AU is the canonical source
    # catalogue and fallback; additional languages ship with the repo.
    interface_language: Mapped[str]
    date_style: Mapped[DateStyle] = mapped_column(text_enum(DateStyle, "date_style"))
    hour_cycle: Mapped[HourCycle] = mapped_column(text_enum(HourCycle, "hour_cycle"))

    __table_args__ = (CheckConstraint(f"id = {SINGLETON_ROW_ID}", name="singleton"),)
