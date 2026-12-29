"""One caller-owned transaction, event sequence and audit trail for an inventory operation."""

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import or_, union_all
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import Principal
from app.models import (
    Assignment,
    Event,
    Installation,
    Item,
    Link,
    Ownership,
    Placement,
    RolePeriod,
    SupportPeriod,
    TenantSettings,
)
from app.refusals import CONTAINMENT_RULES, EVENT_DATE_RULES
from app.services import audit_log, visibility
from app.services.records import _day, _invalid
from app.services.tree import conflict
from app.services.write_gate import acquire_write_gate


def _now() -> datetime:
    return datetime.now(UTC)


def latest_event_day() -> date:
    """The server's UTC date plus one day, for a person ahead of UTC (#273, #277)."""
    return _now().astimezone(UTC).date() + timedelta(days=1)


@dataclass(frozen=True)
class Dates:
    earliest: date | None
    latest: date | None

    @property
    def precision(self):
        if self.earliest is None:
            return "unknown"
        return "exact" if self.earliest == self.latest else "approximate"

    @classmethod
    def take(cls, values, key):
        """Consume both bounds together. A missing upper bound repeats the supplied day."""
        upper = key + "_latest"
        if upper in values and key not in values:
            _invalid(key, f"{key} must accompany the latest date.")
        first = values.pop(key, None)
        start = _day(key, first)
        end = _day(upper, values.pop(upper, first))
        if (start is None) != (end is None) or (start and end < start):
            _invalid(upper, f"{upper} requires an ordered date range or two nulls.")
        # Only event dates are bounded. Receipt, manufacture and purchase dates
        # are independent facts. The ordered upper bound also covers an exact day.
        if key in EVENT_DATE_RULES and end is not None:
            limit = latest_event_day()
            if end > limit:
                field = key if start > limit else upper
                _invalid(field, EVENT_DATE_RULES[field])
        return cls(start, end)


@dataclass
class Operation:
    session: AsyncSession
    principal: Principal
    actor: audit_log.Actor
    id: UUID = field(default_factory=uuid4)
    writes: list[audit_log.Write] = field(default_factory=list)
    seq: int = 0

    @classmethod
    async def start(cls, session, principal, actor):
        await acquire_write_gate(session, tenant_id=principal.tenant_id)
        return cls(session, principal, actor)

    def visible(self, model):
        return visibility.visible(self.principal, model).execution_options(populate_existing=True)

    async def insert(self, model, *, image_extra=None, **values):
        row = model(tenant_id=self.principal.tenant_id, **values)
        self.session.add(row)
        await self.session.flush()
        # INSERT RETURNING includes server defaults, in particular events.recorded_at.
        self.writes.append(
            audit_log.created(
                tenant_id=row.tenant_id,
                entity_type=model.__tablename__,
                entity_id=row.id,
                summary=f"{model.__name__} created",
                after=audit_log.image(row, **(image_extra or {})),
            )
        )
        return row

    async def update(self, row, *, before_extra=None, after_extra=None, **values):
        # A currency change corrects even an unchanged minor-unit integer.
        if before_extra == after_extra and all(
            getattr(row, key) == value for key, value in values.items()
        ):
            return None
        before = audit_log.image(row, **(before_extra or {}))
        for key, value in values.items():
            setattr(row, key, value)
        await self.session.flush()
        model = type(row)
        key = row.tenant_id if model is TenantSettings else row.id
        # Read back updated_at with the same visibility predicate as an ordinary read.
        query = self.visible(model)
        if model is not TenantSettings:
            query = query.where(model.id == key)
        stored = (await self.session.scalars(query)).one()
        change = audit_log.updated(
            tenant_id=stored.tenant_id,
            entity_type=model.__tablename__,
            entity_id=key,
            summary=f"{model.__name__} updated",
            before=before,
            after=audit_log.image(stored, **(after_extra or {})),
        )
        self.writes.append(change)
        return change

    async def event(
        self, item: Item, kind: str, when: Dates, *, system_item_id=None, **facts
    ) -> Event:
        event = await self.insert(
            Event,
            item_id=item.id,
            type=kind,
            system_item_id=system_item_id,
            occurred_at=when.earliest,
            occurred_at_latest=when.latest,
            occurred_precision=when.precision,
            operation_id=self.id,
            seq=self.seq,
            **facts,
        )
        self.seq += 1
        return event

    async def check_interval_dates(self, event_ids, field):
        """Check the final image. One event can close several intervals and open another."""
        intervals = []
        for model in (
            Installation,
            Placement,
            Assignment,
            Ownership,
            Link,
            RolePeriod,
            SupportPeriod,
        ):
            intervals.append(
                self.visible(model)
                .with_only_columns(model.opened_event_id, model.closed_event_id)
                .where(
                    or_(model.opened_event_id.in_(event_ids), model.closed_event_id.in_(event_ids))
                )
            )
        spans = union_all(*intervals).subquery()
        end = self.visible(Event).subquery()
        reversed_dates = (
            self.visible(Event)
            .join(spans, Event.id == spans.c.opened_event_id)
            .join(end, end.c.id == spans.c.closed_event_id)
            .where(end.c.occurred_at_latest < Event.occurred_at)
        )
        if await self.session.scalar(reversed_dates):
            _invalid(field, CONTAINMENT_RULES["order"])

    async def record(self):
        if self.writes:
            # Only after all actions have run can an installed event be an orphan.
            opened = self.visible(Installation).where(Installation.opened_event_id == Event.id)
            orphan = self.visible(Event).where(
                Event.operation_id == self.id, Event.type == "installed", ~opened.exists()
            )
            if await self.session.scalar(orphan):
                conflict("opened_event_id", "orphan")
            await audit_log.record(self.session, self.actor, *self.writes, operation_id=self.id)
