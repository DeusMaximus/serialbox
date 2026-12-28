"""Menu counts, lists and search over the same visible items (#262)."""

from sqlalchemy import case, func, or_

from app.models import (
    VOCABULARIES,
    AssetTag,
    Installation,
    Item,
    Place,
    Placement,
    Product,
    RolePeriod,
    Section,
)
from app.refusals import LIST_RULES
from app.schemas.item_lists import Counts, Entry, Parts, Row
from app.schemas.records import Page
from app.services import costs, tree, visibility
from app.services.records import _invalid, _missing
from app.services.text import refuse_unstorable_text


async def _inventory(session, principal, section_id, *, all_sections=False, include_archived=False):
    sections = visibility.visible(principal, Section).with_only_columns(Section.id)
    query = visibility.visible(principal, Item)
    if all_sections:
        query = query.where(Item.section_id.in_(sections))
    else:
        section = await session.scalar(
            sections.where(Section.id == section_id if section_id else Section.key == "devices")
        )
        if section is None:
            _missing("section_id")
        query = query.where(Item.section_id == section)
    if not include_archived:
        query = query.where(Item.stage.not_in(visibility.ARCHIVED_STAGES))

    roles = (
        visibility.visible(principal, RolePeriod)
        .where(RolePeriod.closed_event_id.is_(None))
        .subquery()
    )
    # Only a device or assembly can have a role. An absent role belongs in Systems.
    entry = case(
        (Item.form == "part", "parts"),
        (Item.form == "accessory", "accessories"),
        (Item.form == "expansion", "expansions"),
        (roles.c.role.in_(("smartphone", "tablet")), "phones_tablets"),
        else_="systems",
    )
    return query.outerjoin(roles, roles.c.item_id == Item.id), entry, roles.c.role


async def counts(session, principal, section_id=None) -> Counts:
    query, entry, _ = await _inventory(session, principal, section_id)
    grouped = query.with_only_columns(entry, func.count()).group_by(entry)
    return Counts(**dict((await session.execute(grouped)).all()))


def _matches(principal, q):
    # The ledger can match several old labels as well as today's. A semi-join
    # keeps one row per item, even if the name and serial also matched.
    def contains(column):
        return func.strpos(func.lower(column), func.lower(q)) > 0

    terms = [contains(Item.name), contains(Item.serial)]
    if q.isascii():
        labels = visibility.visible(principal, AssetTag).where(
            AssetTag.item_id == Item.id, contains(AssetTag.tag)
        )
        terms.append(labels.exists())
    return or_(*terms)


async def _placements(session, principal, roots):
    places = visibility.visible(principal, Place).subquery()
    query = (
        visibility.visible(principal, Placement)
        .join(places, places.c.id == Placement.place_id)
        .where(Placement.closed_event_id.is_(None), Placement.item_id.in_(roots))
        .with_only_columns(Placement.item_id, places.c.id, places.c.name, Placement.position)
    )
    return {row.item_id: row for row in await session.execute(query)}


async def _rows(session, principal, page):
    if not page:
        return []
    paths = await tree.parent_paths(session, principal, [i.id for i in page if i.form == "part"])
    roots = {}
    for item in page:
        path = paths.get(item.id, [])
        if path is not None:
            roots[item.id] = path[-1].item_id if path else item.id
    placements = await _placements(session, principal, set(roots.values()))
    amounts = await costs.own_by_item(session, principal, page)
    rows = []
    for item in page:
        root_id = roots.get(item.id)
        place = placements.get(root_id)
        data = dict(item)
        if item.id in amounts:
            data["cost"] = amounts[item.id].model_dump()
        if data["asset_tag"] is None:
            del data["asset_tag"]
        rows.append(
            Row(
                **data,
                root_id=root_id,
                path=paths.get(item.id, []),
                place_id=place.id if place else None,
                place_name=place.name if place else None,
                position=place.position if place else None,
            )
        )
    return rows


async def page(
    session,
    principal,
    *,
    entry: Entry | None = None,
    parts: Parts | None = None,
    role: str | None = None,
    q: str | None = None,
    section_id=None,
    all_sections=False,
    include_archived=False,
    offset=0,
    limit=50,
) -> Page[Row]:
    refuse_unstorable_text("q", q)
    q = q.strip() if q else None
    if all_sections and (not q or entry or section_id):
        _invalid("all_sections", LIST_RULES["all_sections"])
    if parts is not None and entry != "parts":
        _invalid("parts", LIST_RULES["parts"])
    if role is not None and role not in VOCABULARIES["system_role"]:
        _invalid("role", LIST_RULES["role"])

    query, menu, current_role = await _inventory(
        session, principal, section_id, all_sections=all_sections, include_archived=include_archived
    )
    if entry:
        query = query.where(menu == entry)
    if role:
        query = query.where(current_role == role)
    if entry == "parts" and parts != "all":
        installed = (
            visibility.visible(principal, Installation)
            .where(Installation.item_id == Item.id, Installation.closed_event_id.is_(None))
            .exists()
        )
        query = query.where(installed if parts == "installed" else ~installed)
    if q:
        query = query.where(_matches(principal, q))

    products = visibility.visible(principal, Product).subquery()
    tags = visibility.visible(principal, AssetTag).where(AssetTag.state == "assigned").subquery()
    query = (
        query.outerjoin(products, products.c.id == Item.product_id)
        .outerjoin(tags, tags.c.item_id == Item.id)
        .with_only_columns(
            Item.id,
            Item.section_id,
            Item.form,
            current_role,
            Item.name,
            Item.serial,
            Item.stage,
            Item.disposition,
            tags.c.tag.label("asset_tag"),
            products.c.id.label("product_id"),
            products.c.name.label("product_name"),
        )
        .order_by(func.lower(Item.name), Item.id)
        .offset(offset)
        .limit(limit + 1)
    )
    found = (await session.execute(query)).mappings().all()
    return Page[Row](
        items=await _rows(session, principal, found[:limit]),
        offset=offset,
        limit=limit,
        has_more=len(found) > limit,
    )
