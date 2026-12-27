"""One caller-owned transaction, event sequence and audit trail for an inventory operation."""

from dataclasses import dataclass, field
from datetime import date
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import Principal
from app.models import Event, Item, TenantSettings
from app.services import audit_log, visibility
from app.services.records import _day, _invalid
from app.services.write_gate import acquire_write_gate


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

    async def record(self):
        if self.writes:
            await audit_log.record(self.session, self.actor, *self.writes, operation_id=self.id)
