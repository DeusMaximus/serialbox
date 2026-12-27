"""One gated Operation per action. The REST boundary records and commits it."""

from sqlalchemy import func, or_

from app.models import (
    Assignment,
    Event,
    Installation,
    Item,
    ItemSlot,
    Link,
    Placement,
    SupportPeriod,
)
from app.refusals import CONTAINMENT_RULES as RULES
from app.schemas import containment as schema
from app.schemas.items import EditItem
from app.services import audit_log, items, tree, visibility
from app.services.operations import Dates, Operation
from app.services.records import _invalid, _one
from app.services.tree import conflict


async def slots(session, principal, reference):
    item = await items.resolve(session, principal, reference)
    query = (
        visibility.visible(principal, ItemSlot)
        .where(ItemSlot.item_id == item.id, ItemSlot.removed_at.is_(None))
        .order_by(ItemSlot.sort_order, func.lower(ItemSlot.name), ItemSlot.id)
    )
    return list(await session.scalars(query))


async def composition(session, principal, reference):
    return await tree.composition(
        session, principal, await items.resolve(session, principal, reference)
    )


async def _stay(op, row):
    opening = await _one(op.session, op.principal, Event, row.opened_event_id)
    closing = (
        await _one(op.session, op.principal, Event, row.closed_event_id)
        if row.closed_event_id
        else None
    )
    return schema.Stay.model_validate(
        dict(
            {c.key: getattr(row, c.key) for c in Installation.__table__.columns},
            opened_at=opening.occurred_at,
            opened_at_latest=opening.occurred_at_latest,
            closed_at=closing.occurred_at if closing else None,
            closed_at_latest=closing.occurred_at_latest if closing else None,
        )
    )


async def _slot(op, parent, part, key, *, current, exclude=None):
    if key is None:
        return
    slot = await _one(op.session, op.principal, ItemSlot, key, "slot_id")
    if slot.item_id != parent.id:
        _invalid("slot_id", RULES["slot"])
    if not current:
        return
    if slot.removed_at is not None:
        conflict("slot_id", "removed")
    occupied = op.visible(Installation).where(
        Installation.slot_id == key,
        Installation.closed_event_id.is_(None),
        Installation.id != exclude,
    )
    linked = op.visible(Link).where(
        Link.closed_event_id.is_(None),
        Link.from_item_id != part.id,
        or_(Link.from_slot_id == key, Link.to_slot_id == key),
    )
    if await op.session.scalar(occupied) or await op.session.scalar(linked):
        conflict("slot_id", "occupied")


async def _check_dates(op, row, event_ids, field):
    if event_ids:
        await op.check_interval_dates(event_ids, field)
    end = op.visible(Event).subquery()
    # S7. Unknown bounds compare with nothing. An open end alone is unbounded.
    start = op.visible(Event).subquery()
    stays = (
        op.visible(Installation)
        .join(start, start.c.id == Installation.opened_event_id)
        .outerjoin(end, end.c.id == Installation.closed_event_id)
        .with_only_columns(
            Installation.id,
            Installation.item_id,
            Installation.slot_id,
            Installation.opened_event_id,
            Installation.closed_event_id,
            start.c.occurred_at_latest.label("starts_by"),
            end.c.occurred_at.label("ends_from"),
        )
        .where(
            start.c.occurred_at_latest.is_not(None),
            or_(Installation.closed_event_id.is_(None), end.c.occurred_at.is_not(None)),
        )
        .subquery()
    )
    other = stays.alias()
    a, b = stays.c, other.c
    overlap = (
        op.visible(Installation)
        .join(stays, a.id == Installation.id)
        .join(other, (a.id != b.id) & or_(a.item_id == b.item_id, a.slot_id == b.slot_id))
        .where(
            or_(a.id == row.id, a.opened_event_id.in_(event_ids), a.closed_event_id.in_(event_ids)),
            or_(b.closed_event_id.is_(None), a.starts_by < b.ends_from),
            or_(a.closed_event_id.is_(None), b.starts_by < a.ends_from),
        )
    )
    if await op.session.scalar(overlap):
        conflict(field, "overlap")


async def _independent(op, part):
    for model, rule in (
        (Placement, "placement"),
        (Assignment, "assignment"),
        (SupportPeriod, "assignment"),
    ):
        if await op.session.scalar(
            op.visible(model).where(model.item_id == part.id, model.closed_event_id.is_(None))
        ):
            conflict("id", rule)


async def _current(op, reference, *, require_installed):
    part = await items.resolve(op.session, op.principal, reference)
    if part.stage in visibility.ARCHIVED_STAGES:
        conflict("id", "archived")
    old = await op.session.scalar(
        op.visible(Installation).where(
            Installation.item_id == part.id, Installation.closed_event_id.is_(None)
        )
    )
    if require_installed and old is None:
        conflict("id", "loose")
    if not require_installed and old:
        conflict("id", "installed")
    return part, old


async def _open(op, part, old, payload):
    parent = await items.resolve(
        op.session, op.principal, payload.parent_item_id, field="parent_item_id"
    )
    if parent.form == "accessory":
        _invalid("parent_item_id", RULES["parent"])
    if parent.stage in visibility.ARCHIVED_STAGES:
        conflict("parent_item_id", "archived")
    host = await tree.root(op.session, op.principal, parent, installing=part)
    if part.form != "part":
        _invalid("id", RULES["part"])
    if old and (old.parent_item_id, old.slot_id) == (parent.id, payload.slot_id):
        conflict("parent_item_id", "same")
    await _slot(op, parent, part, payload.slot_id, current=True)
    when = Dates.take(payload.model_dump(exclude_unset=True), "occurred_at")
    event = await op.event(
        part, "moved" if old else "installed", when, system_item_id=host.id, parent_id=parent.id
    )
    if old:
        await op.update(old, closed_event_id=event.id)
    else:
        for model in (Placement, Assignment):
            for interval in await op.session.scalars(
                op.visible(model).where(model.item_id == part.id, model.closed_event_id.is_(None))
            ):
                await op.update(interval, closed_event_id=event.id)
    await _independent(op, part)
    row = await op.insert(
        Installation,
        item_id=part.id,
        item_form=part.form,
        parent_item_id=parent.id,
        parent_form=parent.form,
        slot_id=payload.slot_id,
        purpose=payload.purpose or None,
        opened_event_id=event.id,
    )
    await _check_dates(op, row, [event.id], "occurred_at")
    return await _stay(op, row)


async def install(op: Operation, reference, payload: schema.Destination):
    part, old = await _current(op, reference, require_installed=False)
    return await _open(op, part, old, payload)


async def move(op: Operation, reference, payload: schema.Destination):
    part, old = await _current(op, reference, require_installed=True)
    return await _open(op, part, old, payload)


async def remove(op: Operation, reference, payload: schema.Removal):
    part, old = await _current(op, reference, require_installed=True)
    host = await tree.root(op.session, op.principal, part)
    when = Dates.take(payload.model_dump(exclude_unset=True), "occurred_at")
    event = await op.event(
        part, "removed", when, system_item_id=host.id, parent_id=old.parent_item_id
    )
    await op.update(old, closed_event_id=event.id)
    await _check_dates(op, old, [event.id], "occurred_at")
    if payload.place_id or payload.position:
        await items.place(op, part, payload.place_id, payload.position or None, when)
    if payload.stage is not None:
        await items.edit(
            op,
            reference,
            EditItem(**payload.model_dump(exclude_unset=True, exclude={"place_id", "position"})),
        )
    return await _stay(op, old)


async def _correct(op, row, reason, **values):
    change = await op.update(row, **values)
    if change:
        op.writes.append(
            await audit_log.amended(
                op.session, change, operation_id=op.id, reason=reason, item_id=row.item_id
            )
        )


async def amend(op: Operation, key, payload: schema.Amendment):
    row = await _one(op.session, op.principal, Installation, key)
    part = await _one(op.session, op.principal, Item, row.item_id)
    parent = await _one(op.session, op.principal, Item, row.parent_item_id)
    current = row.closed_event_id is None
    if current:
        await tree.root(op.session, op.principal, part)
        await _independent(op, part)
    values = payload.model_dump(exclude_unset=True)
    slot_id = values.get("slot_id", row.slot_id)
    await _slot(op, parent, part, slot_id, current=current, exclude=row.id)
    await _correct(op, row, payload.reason, slot_id=slot_id)
    changed = {}
    updates = {}
    field = "slot_id"
    for name, event_id in (("opened_at", row.opened_event_id), ("closed_at", row.closed_event_id)):
        if name not in values and name + "_latest" not in values:
            continue
        if event_id is None:
            _invalid(name, RULES["open"])
        when = Dates.take(values, name)
        event = await _one(op.session, op.principal, Event, event_id)
        if when == Dates(event.occurred_at, event.occurred_at_latest):
            continue
        changed[event.id] = when
        updates[event] = dict(
            occurred_at=when.earliest,
            occurred_at_latest=when.latest,
            occurred_precision=when.precision,
        )
        field = name
    if changed:
        # Leave an unrelated discrepancy in the existing timeline alone.
        before = await tree.corrected_roots(op, part, {})
        roots = await tree.corrected_roots(op, part, changed)
        for event, system in roots.items():
            if event not in before or before[event] != system:
                updates.setdefault(event, {})["system_item_id"] = system
        for event, fields in updates.items():
            await _correct(op, event, payload.reason, **fields)
    await _check_dates(op, row, list(changed), field)
    return await _stay(op, row)
