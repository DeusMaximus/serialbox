"""Current and dated containment. Every walk returns the cycle marker."""

from sqlalchemy import Date, case, func, literal, literal_column, null, or_, select

from app import error_codes
from app.exceptions import ConflictError
from app.models import Event, Installation, Item, ItemSlot, ProductSlot
from app.refusals import CONTAINMENT_RULES
from app.schemas.containment import Node
from app.schemas.item_lists import Parent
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


def _walk(principal, start_ids, *, down):
    # A visible anchor and visible edges, including on the recursive term.
    seed = (
        visibility.visible(principal, Item)
        .where(Item.id.in_(start_ids))
        .with_only_columns(
            Item.id.label("start_id"),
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
        .with_only_columns(path.c.start_id, target, Installation.id, path.c.depth + 1)
        .join(path, source == path.c.item_id)
        .where(Installation.closed_event_id.is_(None))
    )
    return path.union_all(step).suffix_with("CYCLE item_id SET is_cycle USING visited")


async def parent_paths(session, principal, part_ids):
    """Walk all page parts together. Each step names the parent and its occupied slot."""
    paths = {key: [] for key in part_ids}
    if not paths:
        return paths
    path = _walk(principal, part_ids, down=False)
    parents = visibility.visible(principal, Item).subquery()
    slots = visibility.visible(principal, ItemSlot).subquery()
    query = (
        visibility.visible(principal, Installation)
        .join(path, path.c.edge_id == Installation.id)
        .outerjoin(parents, parents.c.id == path.c.item_id)
        .outerjoin(slots, slots.c.id == Installation.slot_id)
        .with_only_columns(
            path.c.start_id,
            parents.c.id.label("item_id"),
            parents.c.name,
            slots.c.id.label("slot_id"),
            slots.c.name.label("slot"),
            literal_column("walk.is_cycle").label("is_cycle"),
        )
        .order_by(path.c.depth)
    )
    for row in (await session.execute(query)).mappings():
        if row.is_cycle:
            conflict("id", "integrity")
        # A hidden intermediate parent must not reveal the root or its placement.
        if row.item_id is None:
            paths[row.start_id] = None
        elif paths[row.start_id] is not None:
            paths[row.start_id].append(Parent.model_validate(row))
    return paths


async def root(session, principal, item, *, installing=None):
    path = _walk(principal, [item.id], down=False)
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
    path = _walk(principal, [item.id], down=True)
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
            opening.c.hi.label("start_max"),
            closing.c.lo.label("end_min"),
        )
        .cte("stays")
    )
    return stays


async def check_dated_loop(
    op, part, *, parent=None, start=None, changes=None, field="parent_item_id"
):
    """S1 over S7's certain spans. Carry the intersection all the way up."""
    stays = _dated_stays(op, changes)
    e = stays.c
    known = e.start_max.is_not(None) & (e.closed_event_id.is_(None) | e.end_min.is_not(None))
    if parent is not None:
        seed = select(
            literal(parent.id, type_=Item.id.type).label("item_id"),
            literal(start).label("lo"),
            null().cast(Date).label("hi"),
        )
    else:
        # A shared move date can extend either of two stays.
        seed = select(
            e.parent_item_id.label("item_id"), e.start_max.label("lo"), e.end_min.label("hi")
        ).where(
            known,
            or_(e.opened_event_id.in_(changes), e.closed_event_id.in_(changes)),
            or_(e.end_min.is_(None), e.start_max < e.end_min),
        )
    path = seed.cte("spans", recursive=True)
    lo = func.greatest(path.c.lo, e.start_max)
    hi = func.least(path.c.hi, e.end_min)
    path = path.union_all(
        select(e.parent_item_id, lo, hi)
        .join_from(path, stays, path.c.item_id == e.item_id)
        .where(known, path.c.item_id != part.id, or_(hi.is_(None), lo < hi))
    ).suffix_with("CYCLE item_id SET is_cycle USING visited")
    query = (
        op.visible(Item)
        .join(path, path.c.item_id == Item.id)
        .with_only_columns(Item.id, literal_column("spans.is_cycle"))
    )
    for node, cycle in await op.session.execute(query):
        if node == part.id:
            conflict(field, "loop" if parent is not None else "dated_loop")
        if cycle:
            conflict("id", "integrity")
