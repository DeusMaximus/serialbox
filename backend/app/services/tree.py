"""Current and dated containment. Every walk returns the cycle marker."""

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


async def check_dated_loop(
    op, part, *, parent=None, start=None, changes=None, field="parent_item_id"
):
    """S1 over S7's certain spans. Carry the intersection all the way up."""
    _, stays = _dated_stays(op, changes)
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


def _move_chains(stays):
    """A move has no loose interval. Group the stays between install and removal."""
    e = stays.c
    prior = stays.alias()
    first = ~select(prior.c.item_id).where(prior.c.closed_event_id == e.opened_event_id).exists()
    chain = (
        select(stays, e.opened_event_id.label("first"), literal(0).label("step"))
        .where(first)
        .cte("chain", recursive=True)
    )
    chain = chain.union_all(
        select(stays, chain.c.first, chain.c.step + 1).join_from(
            chain, stays, e.opened_event_id == chain.c.closed_event_id
        )
    ).suffix_with("CYCLE opened_event_id SET is_cycle USING visited")
    c = chain.c
    forward = dict(partition_by=c.first, order_by=c.step)
    backward = dict(partition_by=c.first, order_by=c.step.desc())
    # Even a move with no known date is bounded by earlier and later moves.
    # An open chain stays installed even after its last move.
    return select(
        c.item_id,
        c.parent_item_id,
        c.first,
        func.max(c.start_min).over(**forward).label("earliest"),
        func.min(c.end_max).over(**backward).label("latest"),
        func.min(c.start_max).over(partition_by=c.first).label("installed_by"),
        case(
            (
                func.first_value(c.closed_event_id).over(**backward).is_not(None),
                func.max(c.end_min).over(partition_by=c.first),
            )
        ).label("removed_from"),
        func.first_value(c.closed_event_id).over(**backward).label("removal"),
        literal_column("chain.is_cycle").label("broken"),
    ).cte("moves")


def _days(lo, hi, *, certain=False):
    # An unknown outer bound doesn't limit what is possible. For certainty
    # the caller must supply a known start and a known or open end.
    bounds = "()" if certain else "[]"
    return case(
        (lo > hi, func.datemultirange()), else_=func.datemultirange(func.daterange(lo, hi, bounds))
    )


def _possible_edges(stays):
    chain = _move_chains(stays)
    c = chain.c
    covered = case(
        (
            c.installed_by.is_not(None) & (c.removal.is_(None) | c.removed_from.is_not(None)),
            _days(c.installed_by, c.removed_from, certain=True),
        ),
        else_=func.datemultirange(),
    )
    runs = select(chain, covered.label("covered")).cte("runs")
    other = runs.alias()
    # Exclude days certainly spent in a different installation. This can
    # split a possible span in two, hence a multirange all the way up.
    occupied = (
        select(func.range_agg(other.c.covered))
        .where(other.c.item_id == runs.c.item_id, other.c.first != runs.c.first)
        .scalar_subquery()
    )
    days = _days(runs.c.earliest, runs.c.latest).op("-")(
        func.coalesce(occupied, func.datemultirange())
    )
    return select(runs, days.label("days")).cte("edges")


def _history(seed, stays):
    """Follow every possible path on a common day, including boundary days."""
    edges = _possible_edges(stays)
    edge = edges.c
    path = seed.cte("history", recursive=True)
    overlap = path.c.days.op("*")(edge.days)
    path = path.union_all(
        select(path.c.event_id, overlap, edge.parent_item_id, path.c.subject)
        .join_from(path, edges, edge.item_id == path.c.item_id)
        .where(~func.isempty(overlap), edge.parent_item_id.is_distinct_from(path.c.subject))
    ).suffix_with("CYCLE item_id SET is_cycle USING visited")
    # The item itself is a possible root on days it can have been loose.
    installed = (
        select(func.range_agg(edge.covered)).where(edge.item_id == path.c.item_id).scalar_subquery()
    )
    loose = path.c.days.op("-")(func.coalesce(installed, func.datemultirange()))
    return select(
        path.c.event_id,
        path.c.item_id,
        (~func.isempty(loose)).label("root"),
        literal_column("history.is_cycle").label("cycle"),
        select(edge.item_id).where(edge.broken).exists().label("broken"),
    ).cte("candidates")


def _choose(rows, subject, preferred, field):
    """Prefer the current (or recorded) root. Discard cyclic paths."""
    if any(row.broken for row in rows):
        conflict("id", "integrity")
    roots = {row.item_id for row in rows if row.root and not row.cycle}
    if not roots and any(row.cycle for row in rows):
        conflict("id", "integrity")
    root_id = preferred or subject
    if root_id not in roots:
        if len(roots) != 1:
            conflict(field, "system")
        root_id = roots.pop()
    return None if root_id == subject else root_id


async def event_system(op, item, when, parent_id, current, field):
    if when.earliest is None:
        return current
    _, stays = _dated_stays(op, {})
    seed = select(
        literal(item.id, type_=Item.id.type).label("event_id"),
        _days(literal(when.earliest), literal(when.latest)).label("days"),
        literal(parent_id or item.id, type_=Item.id.type).label("item_id"),
        literal(item.id if parent_id else None, type_=Item.id.type).label("subject"),
    )
    candidates = _history(seed, stays)
    query = (
        op.visible(Item)
        .join(candidates, candidates.c.item_id == Item.id)
        .with_only_columns(candidates)
    )
    rows = (await op.session.execute(query)).all()
    return _choose(rows, item.id, current, field)


async def corrected_roots(op, part, changes, field):
    """Judge the proposed dates directly. A corrupt baseline can be repaired."""
    dates, stays = _dated_stays(op, changes)
    into, out = stays.alias(), stays.alias()
    # The destination owns a move. Removal names the departing parent.
    origin = func.coalesce(into.c.parent_item_id, out.c.parent_item_id, dates.c.item_id)
    seed = (
        select(
            dates.c.id.label("event_id"),
            _days(dates.c.lo, dates.c.hi).label("days"),
            origin.label("item_id"),
            case((origin != dates.c.item_id, dates.c.item_id)).label("subject"),
        )
        .outerjoin(into, into.c.opened_event_id == dates.c.id)
        .outerjoin(out, out.c.closed_event_id == dates.c.id)
        .where(dates.c.lo.is_not(None))
    )
    candidates = _history(seed, stays)
    query = (
        op.visible(Event)
        .join(candidates, candidates.c.event_id == Event.id)
        .add_columns(candidates)
        .order_by(Event.id)
    )
    revised = {}
    for event, group in groupby(await op.session.execute(query), key=lambda row: row[0]):
        rows = list(group)
        if event.id not in changes and not any(node.item_id == part.id for node in rows):
            continue
        system = _choose(rows, event.item_id, event.system_item_id, field)
        if system != event.system_item_id:
            revised[event] = system
    return revised
