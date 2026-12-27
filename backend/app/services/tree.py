"""Current composition, in either direction. Every walk returns the cycle marker."""

from itertools import groupby

from sqlalchemy import Date, case, func, literal, literal_column, null, or_, select

from app import error_codes
from app.exceptions import ConflictError
from app.models import Event, Installation, Item, ItemSlot, ProductSlot
from app.refusals import CONTAINMENT_RULES
from app.schemas.containment import Node
from app.services import visibility


def conflict(field, rule):
    raise ConflictError(
        CONTAINMENT_RULES[rule], code=error_codes.RECORD_CONFLICT, params={"field": field}
    )


async def copy_slots(op, item):
    """Take each current template once. Never rewrite an existing bay or its history."""
    if item.product_id is None or item.form == "accessory":
        return
    existing = op.visible(ItemSlot).where(
        ItemSlot.item_id == item.id,
        (ItemSlot.product_slot_id == ProductSlot.id)
        | (
            ItemSlot.removed_at.is_(None)
            & (func.lower(ItemSlot.name) == func.lower(ProductSlot.name))
        ),
    )
    templates = op.visible(ProductSlot).where(
        ProductSlot.product_id == item.product_id,
        ProductSlot.archived_at.is_(None),
        ~existing.exists(),
    )
    for slot in await op.session.scalars(templates):
        await op.insert(
            ItemSlot,
            item_id=item.id,
            product_slot_id=slot.id,
            name=slot.name,
            slot_type=slot.slot_type,
            sort_order=slot.sort_order,
        )


def _walk(principal, start, *, down):
    # A visible anchor and visible edges, including on the recursive term.
    seed = (
        visibility.visible(principal, Item)
        .where(Item.id == start.id)
        .with_only_columns(
            Item.id.label("item_id"),
            null().cast(Installation.id.type).label("edge_id"),
            literal(0).label("depth"),
        )
    )
    path = seed.cte("walk", recursive=True)
    source, target = Installation.item_id, Installation.parent_item_id
    if down:
        source, target = target, source
    step = (
        visibility.visible(principal, Installation)
        .with_only_columns(target, Installation.id, path.c.depth + 1)
        .join(path, source == path.c.item_id)
        .where(Installation.closed_event_id.is_(None))
    )
    return path.union_all(step).suffix_with("CYCLE item_id SET is_cycle USING visited")


async def root(session, principal, item, *, installing=None):
    path = _walk(principal, item, down=False)
    query = (
        visibility.visible(principal, Item)
        .join(path, Item.id == path.c.item_id)
        .add_columns(literal_column("walk.is_cycle").label("is_cycle"))
        .order_by(path.c.depth)
    )
    rows = (await session.execute(query.execution_options(populate_existing=True))).all()
    if any(cycle for _, cycle in rows):
        conflict("id", "integrity")
    if installing and any(node.id == installing.id for node, _ in rows):
        conflict("parent_item_id", "loop")
    return rows[-1][0]


async def composition(session, principal, item):
    path = _walk(principal, item, down=True)
    edges = visibility.visible(principal, Installation).subquery()
    slots = visibility.visible(principal, ItemSlot).subquery()
    query = (
        visibility.visible(principal, Item)
        .join(path, path.c.item_id == Item.id)
        .outerjoin(edges, edges.c.id == path.c.edge_id)
        .outerjoin(slots, slots.c.id == edges.c.slot_id)
        .with_only_columns(
            path.c.item_id,
            Item.name,
            Item.form,
            edges.c.parent_item_id,
            path.c.edge_id.label("installation_id"),
            edges.c.slot_id,
            slots.c.name.label("slot"),
            edges.c.purpose,
            path.c.depth,
            literal_column("walk.is_cycle").label("is_cycle"),
        )
        .order_by(path.c.depth, path.c.item_id)
    )
    rows = (await session.execute(query)).mappings().all()
    if any(row.is_cycle for row in rows):
        conflict("id", "integrity")
    return [Node.model_validate(row) for row in rows]


def _dated_stays(op, changes):
    def bound(column, attr):
        if not changes:
            return column
        return case(
            {key: literal(getattr(when, attr), type_=Date) for key, when in changes.items()},
            value=Event.id,
            else_=column,
        )

    dates = (
        op.visible(Event)
        .with_only_columns(
            Event.id,
            Event.item_id,
            bound(Event.occurred_at, "earliest").label("lo"),
            bound(Event.occurred_at_latest, "latest").label("hi"),
        )
        .cte("dates")
    )
    opening, closing = dates.alias(), dates.alias()
    stays = (
        op.visible(Installation)
        .join(opening, opening.c.id == Installation.opened_event_id)
        .outerjoin(closing, closing.c.id == Installation.closed_event_id)
        .with_only_columns(
            Installation.item_id,
            Installation.parent_item_id,
            Installation.opened_event_id,
            Installation.closed_event_id,
            opening.c.lo.label("start_min"),
            opening.c.hi.label("start_max"),
            closing.c.lo.label("end_min"),
            closing.c.hi.label("end_max"),
        )
        .cte("stays")
    )
    return dates, stays


def _history(seed, stays):
    """Walk only edges that certainly span the entire occurrence range."""
    path = seed.cte("history", recursive=True)
    edge = stays.c
    path = path.union_all(
        select(path.c.event_id, path.c.lo, path.c.hi, edge.parent_item_id, path.c.depth + 1)
        .join_from(path, stays, edge.item_id == path.c.item_id)
        .where(
            edge.start_max < path.c.lo,
            or_(edge.closed_event_id.is_(None), edge.end_min > path.c.hi),
        )
    ).suffix_with("CYCLE item_id SET is_cycle USING visited")
    possible = (
        select(edge.item_id)
        .where(
            edge.item_id == path.c.item_id,
            or_(edge.start_min.is_(None), edge.start_min <= path.c.hi),
            or_(edge.end_max.is_(None), edge.end_max >= path.c.lo),
        )
        .exists()
    )
    return path, possible


async def event_system(op, item, when, parent_id, current):
    """An action fixes its immediate parent. Its ancestors depend on the date."""
    if when.earliest is None:
        return current
    _, stays = _dated_stays(op, {})
    seed = (
        op.visible(Item)
        .where(Item.id == (parent_id or item.id))
        .with_only_columns(
            Item.id.label("event_id"),
            literal(when.earliest).label("lo"),
            literal(when.latest).label("hi"),
            Item.id.label("item_id"),
            literal(0).label("depth"),
        )
    )
    path, possible = _history(seed, stays)
    query = (
        op.visible(Item)
        .join(path, path.c.item_id == Item.id)
        .with_only_columns(Item.id, literal_column("history.is_cycle"), possible)
        .order_by(path.c.depth)
    )
    rows = (await op.session.execute(query)).all()
    if any(cycle for _, cycle, _ in rows):
        conflict("id", "integrity")
    root_id, _, uncertain = rows[-1]
    # A closed stay may lead back to the part itself. That history cannot
    # establish a different root, and an event cannot name itself as system.
    if uncertain or (parent_id and root_id == item.id):
        return current
    return root_id if root_id != item.id else None


async def corrected_roots(op, part, changes):
    """Recompute only what a changed boundary can affect, including descendants.

    An installation event tells us its immediate parent even on a day with
    several moves. Higher up (and for other events) follow only certain edges.
    If a possible parent remains at the end, retain the recorded attribution.
    """

    dates, stays = _dated_stays(op, changes)
    into, out = stays.alias(), stays.alias()
    # A move belongs to the destination. A removal belongs to the former root.
    origin = func.coalesce(into.c.parent_item_id, out.c.parent_item_id, dates.c.item_id)
    seed = (
        select(
            dates.c.id.label("event_id"),
            dates.c.lo,
            dates.c.hi,
            origin.label("item_id"),
            literal(0).label("depth"),
        )
        .outerjoin(into, into.c.opened_event_id == dates.c.id)
        .outerjoin(out, out.c.closed_event_id == dates.c.id)
        .where(dates.c.lo.is_not(None))
    )
    path, possible = _history(seed, stays)
    query = (
        op.visible(Event)
        .join(path, path.c.event_id == Event.id)
        .add_columns(path.c.item_id, literal_column("history.is_cycle"), possible)
        .order_by(Event.id, path.c.depth)
    )
    revised = {}
    for event, group in groupby(await op.session.execute(query), key=lambda row: row[0]):
        rows = list(group)
        if event.id not in changes and not any(node == part.id for _, node, _, _ in rows):
            continue
        if any(cycle for _, _, cycle, _ in rows):
            # The old root cannot be known. Only the proposed walk can
            # decide whether this correction leaves a cycle behind.
            if not changes:
                continue
            conflict("id", "integrity")
        _, root_id, _, uncertain = rows[-1]
        if not uncertain:
            system = root_id if root_id != event.item_id else None
            if system != event.system_item_id:
                revised[event] = system
    return revised
