"""An item's history (#264): the events of the item and those recorded with it as
their system, newest first. A read only. Every related record a row names is
looked up through the visibility rule, and one the caller cannot see is masked
(rule 11)."""

from sqlalchemy import or_

from app.models import (
    AssetTag,
    Assignment,
    Event,
    Installation,
    Item,
    ItemSlot,
    Ownership,
    Person,
    Place,
    Placement,
    Product,
)
from app.schemas import history as schema
from app.schemas.records import Page
from app.services import items, visibility


async def _by_id(session, principal, model, keys, *columns):
    keys = {key for key in keys if key is not None}
    if not keys:
        return {}
    query = (
        visibility.visible(principal, model)
        .where(model.id.in_(keys))
        .with_only_columns(model.id, *columns)
    )
    return {row.id: row for row in await session.execute(query)}


async def _by_event(session, principal, model, column, event_ids, *where):
    query = visibility.visible(principal, model).where(column.in_(event_ids), *where)
    return {getattr(row, column.key): row for row in await session.scalars(query)}


async def _items(session, principal, keys):
    """The items a page names, each with its tag and its product's name, so an
    unnamed item can be called what the lists call it. A product or tag the
    caller cannot see is left out like any other hidden record (rule 11)."""
    keys = {key for key in keys if key is not None}
    if not keys:
        return {}
    products = visibility.visible(principal, Product).subquery()
    tags = visibility.visible(principal, AssetTag).where(AssetTag.state == "assigned").subquery()
    query = (
        visibility.visible(principal, Item)
        .where(Item.id.in_(keys))
        .outerjoin(products, products.c.id == Item.product_id)
        .outerjoin(tags, tags.c.item_id == Item.id)
        .with_only_columns(
            Item.id,
            Item.name,
            Item.form,
            tags.c.tag.label("asset_tag"),
            products.c.name.label("product"),
        )
    )
    return {row.id: row for row in await session.execute(query)}


def _item(found, key):
    row = found.get(key)
    return schema.ItemLink(
        item_id=row.id if row else None,
        name=row.name if row else None,
        form=row.form if row else None,
        asset_tag=row.asset_tag if row else None,
        product=row.product if row else None,
    )


def _stay(stay, parents, slots):
    if stay is None:
        return None
    parent = parents.get(stay.parent_item_id)
    slot = slots.get(stay.slot_id) if stay.slot_id else None
    # A hidden parent masks the slot on it too.
    return schema.Stay(
        item_id=parent.id if parent else None,
        name=parent.name if parent else None,
        asset_tag=parent.asset_tag if parent else None,
        product=parent.product if parent else None,
        slot_id=slot.id if parent and slot else None,
        slot=slot.name if parent and slot else None,
    )


def _place(placement, places):
    if placement is None:
        return None
    place = places.get(placement.place_id)
    return schema.PlaceLink(
        place_id=place.id if place else None,
        name=place.name if place else None,
        position=placement.position if place else None,
    )


async def page(session, principal, reference, *, offset=0, limit=50) -> Page[schema.Event]:
    item = await items.resolve(session, principal, reference)
    query = (
        visibility.visible(principal, Event)
        .where(or_(Event.item_id == item.id, Event.system_item_id == item.id))
        .order_by(
            Event.occurred_at_latest.desc().nulls_last(),
            Event.recorded_at.desc(),
            Event.seq.desc(),
            Event.id.desc(),
        )
        .offset(offset)
        .limit(limit + 1)
    )
    found = list(await session.scalars(query))
    events = found[:limit]
    ids = [event.id for event in events]
    opened = await _by_event(session, principal, Installation, Installation.opened_event_id, ids)
    closed = await _by_event(session, principal, Installation, Installation.closed_event_id, ids)
    placed = await _by_event(session, principal, Placement, Placement.opened_event_id, ids)
    left = await _by_event(session, principal, Placement, Placement.closed_event_id, ids)
    owners = await _by_event(session, principal, Ownership, Ownership.opened_event_id, ids)
    assigned = await _by_event(
        session,
        principal,
        Assignment,
        Assignment.opened_event_id,
        ids,
        Assignment.kind == "primary",
    )
    stays = [*opened.values(), *closed.values()]
    known = await _items(
        session,
        principal,
        [e.item_id for e in events]
        + [e.system_item_id for e in events]
        + [s.parent_item_id for s in stays],
    )
    slots = await _by_id(session, principal, ItemSlot, [s.slot_id for s in stays], ItemSlot.name)
    places = await _by_id(
        session,
        principal,
        Place,
        [p.place_id for p in (*placed.values(), *left.values())]
        + [a.place_id for a in assigned.values()],
        Place.name,
    )
    people = await _by_id(
        session,
        principal,
        Person,
        [o.person_id for o in owners.values()] + [a.person_id for a in assigned.values()],
        Person.name,
    )

    rows = []
    for event in events:
        owner = owners.get(event.id)
        person = people.get(owner.person_id) if owner else None
        assignment = assigned.get(event.id)
        assignee = None
        if assignment:
            who = (
                people.get(assignment.person_id)
                if assignment.person_id
                else places.get(assignment.place_id)
            )
            assignee = schema.Assignee(
                person_id=assignment.person_id if who and assignment.person_id else None,
                place_id=assignment.place_id if who and assignment.place_id else None,
                name=who.name if who else None,
            )
        rows.append(
            schema.Event(
                id=event.id,
                type=event.type,
                item=_item(known, event.item_id),
                occurred_at=event.occurred_at,
                occurred_at_latest=event.occurred_at_latest,
                occurred_precision=event.occurred_precision,
                recorded_at=event.recorded_at,
                system=_item(known, event.system_item_id) if event.system_item_id else None,
                from_stage=event.from_stage,
                to_stage=event.to_stage,
                to_disposition=event.to_disposition,
                from_condition=event.from_condition,
                to_condition=event.to_condition,
                notes=event.notes,
                installed_in=_stay(opened.get(event.id), known, slots),
                removed_from=_stay(closed.get(event.id), known, slots),
                placed_at=_place(placed.get(event.id), places),
                left_place=_place(left.get(event.id), places),
                owner=schema.PersonLink(
                    person_id=person.id if person else None,
                    name=person.name if person else None,
                )
                if owner
                else None,
                assignee=assignee,
            )
        )
    return Page[schema.Event](items=rows, offset=offset, limit=limit, has_more=len(found) > limit)
