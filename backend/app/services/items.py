"""Item state and its history. The caller owns the transaction and audit operation."""

from datetime import UTC, datetime, timedelta

from app import error_codes
from app.exceptions import ConflictError
from app.models import (
    VOCABULARIES,
    Assignment,
    Category,
    Event,
    Installation,
    Item,
    Membership,
    Ownership,
    Person,
    Place,
    Placement,
    Product,
    Section,
)
from app.refusals import ITEM_RULES
from app.schemas import items as schema
from app.services import asset_tags, audit_log, costs, visibility
from app.services.operations import Dates, Operation
from app.services.records import _check_rename, _day, _invalid, _missing, _one

_SYSTEMS = {"device", "assembly"}
_FACTS = ("manufactured", "original_purchase")


def _now() -> datetime:
    return datetime.now(UTC)


def _latest_verification():
    """The server's UTC date plus one day, for a person ahead of UTC (#273)."""
    return _now().astimezone(UTC).date() + timedelta(days=1)


async def resolve(session, principal, reference):
    key = await asset_tags.resolve(session, principal, reference)
    return await _one(session, principal, Item, key)


async def root(session, principal, item):
    """Follow only current installations. A closed edge is history."""
    seen = set()
    while item.id not in seen:
        seen.add(item.id)
        edge = await session.scalar(
            visibility.visible(principal, Installation).where(
                Installation.item_id == item.id, Installation.closed_event_id.is_(None)
            )
        )
        if edge is None:
            return item
        item = await _one(session, principal, Item, edge.parent_item_id)
    raise ConflictError(
        "S1: the installation tree contains a loop.",
        code=error_codes.RECORD_CONFLICT,
        params={"field": "id"},
    )


async def _open(session, principal, model, item):
    query = visibility.visible(principal, model).where(
        model.item_id == item.id, model.closed_event_id.is_(None)
    )
    if model is Assignment:
        query = query.where(Assignment.kind == "primary")
    return await session.scalar(query)


async def _view(session, principal, item):
    host = await root(session, principal, item)
    placement = await _open(session, principal, Placement, host)
    owner = await _open(session, principal, Ownership, item)
    primary = await _open(session, principal, Assignment, host)
    # Partial indexes guarantee at most one. Check the other half on stored rows.
    if owner is None:
        _invalid("owner_id", "S11: owner_id is required for every item.")
    if host.form in _SYSTEMS and host.stage != "disposed" and primary is None:
        _invalid("assignee_person_id", "S11: a system requires a primary person or place.")
    tag = await asset_tags.current(session, principal, item)
    fields = {c.key: getattr(item, c.key) for c in Item.__table__.columns}
    if visibility.can_read_costs(principal):
        # The route omits unset fields for disabled tags. Preserve explicit
        # nulls inside cost so an unknown amount is visible as such.
        fields["cost"] = (await costs.own(session, principal, item)).model_dump()
    if tag:
        fields["asset_tag"] = tag.tag
    else:
        section = await _one(session, principal, Section, item.section_id)
        category = (
            await _one(session, principal, Category, item.category_id) if item.category_id else None
        )
        config = await asset_tags.settings(session, principal)
        if asset_tags.enabled(item, category, section, config):
            fields["asset_tag"] = None
    return schema.Item.model_validate(
        dict(
            fields,
            owner_id=owner.person_id,
            root_id=host.id,
            assignee_person_id=primary.person_id if primary else None,
            assignee_place_id=primary.place_id if primary else None,
            place_id=placement.place_id if placement else None,
            position=placement.position if placement else None,
        )
    )


async def read(session, principal, reference):
    return await _view(session, principal, await resolve(session, principal, reference))


async def _section(op, key):
    query = op.visible(Section).where(Section.archived_at.is_(None))
    row = await op.session.scalar(
        query.where(Section.id == key if key else Section.key == "devices")
    )
    if row is None:
        _missing("section_id")
    return row


async def _links(op, item, section, values):
    product_id = values.get("product_id")
    if product_id and (not item or item.product_id != product_id):
        product = await _one(
            op.session, op.principal, Product, product_id, "product_id", current=True
        )
        if not item and "category_id" not in values and product.default_category_id:
            default = await op.session.scalar(
                op.visible(Category).where(
                    Category.id == product.default_category_id,
                    Category.section_id == section.id,
                    Category.archived_at.is_(None),
                )
            )
            if default:
                values["category_id"] = default.id
    old = item.category_id if item else None
    key = values.get("category_id", old)
    if key is None:
        return None
    category = await _one(
        op.session, op.principal, Category, key, "category_id", current=key != old
    )
    if category.section_id != section.id:
        _invalid("category_id", "category_id must belong to the item's section.")
    return category


def _details(payload, item=None):
    values = payload.model_dump(include=set(schema.Details.model_fields), exclude_unset=True)
    for key in ("name", "serial", "notes"):
        if key in values:
            values[key] = values[key] or None
    for key in ("place_id", "position", "asset_tag"):
        values.pop(key, None)
    when = Dates.take(values, "occurred_at")
    for fact in _FACTS:
        key = fact + "_on"
        if key in values or key + "_latest" in values:
            dates = Dates.take(values, key)
            values[key] = dates.earliest
            values[key + "_latest"] = dates.latest
            values[fact + "_precision"] = dates.precision
    if "last_verified_on" in values:
        day = _day("last_verified_on", payload.last_verified_on)
        stored = item.last_verified_on if item is not None else None
        if item is not None and (
            (day is None and stored is not None) or (stored and day and day < stored)
        ):
            _invalid("last_verified_on", ITEM_RULES["last_verified_on"])
        # Repeating the stored day claims nothing new, whatever the clock says now.
        if day is not None and day != stored and day > _latest_verification():
            _invalid("last_verified_on", ITEM_RULES["last_verified_on_future"])
        values["last_verified_on"] = day
    if item is None:
        values["form"] = payload.form
        values.setdefault("condition", "unknown")
        values.setdefault("unit_count", 1)
    for field in ("form", "condition", "stage"):
        if field in values and values[field] not in VOCABULARIES["item_" + field]:
            _invalid(field, f"{field} must be a recognised item {field}.")
    if values.get("stage") in visibility.ARCHIVED_STAGES:
        _invalid("stage", "stage cannot retire or dispose of an item here.")
    if values.get("disposition") is not None:
        _invalid("disposition", "disposition is only valid for a disposed item.")
    form = item.form if item else payload.form
    if "unit_count" in values:
        count = values["unit_count"]
        if count is None or not 1 <= count <= 2**31 - 1:
            _invalid("unit_count", "unit_count must be between 1 and 2147483647.")
        if count != 1 and form != "part":
            _invalid("unit_count", "Only a part can have a unit_count greater than one.")
    if form == "assembly":
        for field in ("serial", "product_id", "original_purchase_on", "manufactured_on"):
            if values.get(field) is not None:
                _invalid(field, f"An assembly cannot have its own {field}.")
    elif values.get("stage") == "building":
        _invalid("stage", "Only an assembly can have the building stage.")
    return values, when


async def _people(op, item, section, payload, when):
    owner = payload.owner_id
    if owner is None:
        membership = await op.session.scalar(
            op.visible(Membership).where(Membership.principal_id == op.principal.principal_id)
        )
        if membership:
            person = await op.session.scalar(
                op.visible(Person).where(
                    Person.membership_id == membership.id, Person.archived_at.is_(None)
                )
            )
            if person:
                owner = person.id
        if owner is None:
            _invalid(
                "owner_id", "S11: supply owner_id when the acting membership has no active person."
            )
    else:
        await _one(op.session, op.principal, Person, owner, "owner_id", current=True)
    event = await op.event(item, "ownership_changed", when)
    await op.insert(Ownership, item_id=item.id, person_id=owner, opened_event_id=event.id)

    person_id, place_id = payload.assignee_person_id, payload.assignee_place_id
    if person_id and place_id:
        _invalid("assignee_place_id", "S11: supply only one primary person or place.")
    if not person_id and not place_id:
        if item.form not in _SYSTEMS:
            return
        if section.default_primary_assignee == "place":
            place_id = payload.place_id
            if not place_id:
                _invalid(
                    "assignee_place_id", "S11: supply a primary place or person for this system."
                )
        else:
            person_id = owner
    if person_id:
        await _one(op.session, op.principal, Person, person_id, "assignee_person_id", current=True)
    else:
        await _one(op.session, op.principal, Place, place_id, "assignee_place_id", current=True)
    event = await op.event(item, "assignment_changed", when)
    await op.insert(
        Assignment,
        item_id=item.id,
        kind="primary",
        person_id=person_id,
        place_id=place_id,
        opened_event_id=event.id,
    )


async def place(op, item, place_id, position, when):
    if (await root(op.session, op.principal, item)).id != item.id:
        _invalid("place_id", "S2: an installed item takes its place from its root.")
    if position and not place_id:
        _invalid("position", "position requires a place_id.")
    old = await _open(op.session, op.principal, Placement, item)
    if (place_id, position) == ((old.place_id, old.position) if old else (None, None)):
        return
    if place_id:
        await _one(op.session, op.principal, Place, place_id, "place_id", current=True)
    if old:
        opening = await _one(op.session, op.principal, Event, old.opened_event_id)
        if when.latest and opening.occurred_at and when.latest < opening.occurred_at:
            _invalid("occurred_at", "S14: a placement cannot end before it began.")
    event = await op.event(item, "placed", when)
    if old:
        await op.update(old, closed_event_id=event.id)
    if place_id:
        await op.insert(
            Placement,
            item_id=item.id,
            place_id=place_id,
            position=position,
            opened_event_id=event.id,
        )


async def _events(op, item, before, when):
    host = await root(op.session, op.principal, item)
    system = host.id if host.id != item.id else None
    for field in ("stage", "condition"):
        old, new = before.get(field), getattr(item, field)
        if field == "condition" and old is None and new == "unknown":
            continue
        if new != old:
            await op.event(
                item,
                field + "_changed",
                when,
                system_item_id=system,
                **{"from_" + field: old, "to_" + field: new},
            )
    day = item.last_verified_on
    if day and day.isoformat() != before.get("last_verified_on"):
        await op.event(item, "verified", Dates(day, day), system_item_id=system)


async def create(op: Operation, payload: schema.NewItem):
    values, when = _details(payload)
    section = await _section(op, payload.section_id)
    if payload.form == "assembly" and not section.system_features:
        _invalid("form", "The assembly form requires a section with system features.")
    category = await _links(op, None, section, values)
    item = await op.insert(Item, section_id=section.id, **values)
    await asset_tags.assign(op, item, category, section, payload, creating=True)
    await _events(op, item, {}, when)
    await _people(op, item, section, payload, when)
    if payload.place_id or payload.position:
        await place(op, item, payload.place_id, payload.position or None, when)
    return await _view(op.session, op.principal, item)


async def edit(op: Operation, reference, payload: schema.EditItem):
    item = await resolve(op.session, op.principal, reference)
    if item.stage in visibility.ARCHIVED_STAGES:
        _invalid("stage", "An archived item cannot be edited here.")
    values, when = _details(payload, item)
    section = await _one(op.session, op.principal, Section, item.section_id)
    category = await _links(op, item, section, values)
    correction = any(
        key in values and getattr(item, key) is not None and getattr(item, key) != values[key]
        for key in ("name", "serial", "product_id")
    )
    _check_rename(payload)
    if "rename" in payload.model_fields_set:
        values["name"] = payload.rename
    change = await op.update(item, **values)
    if correction:
        op.writes.append(
            await audit_log.amended(op.session, change, operation_id=op.id, reason=payload.reason)
        )
    if change:
        await _events(op, item, change.before, when)
    await asset_tags.assign(op, item, category, section, payload, creating=False)
    if "place_id" in payload.model_fields_set:
        await place(op, item, payload.place_id, payload.position or None, when)
    elif "position" in payload.model_fields_set:
        _invalid("position", "position requires a place_id.")
    return await _view(op.session, op.principal, item)
