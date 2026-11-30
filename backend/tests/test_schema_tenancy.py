"""Rule 15 in the database: the second-tenant fixture and the composite keys (#4).

`.agents/testing-and-review.md` → *Fixtures*: revision 001's tests insert a second
tenant to prove the per-tenant uniqueness rules and the composite foreign keys. Every
case here runs in two tenants, the seeded default one and a second inserted beside it
in the test's own transaction:

- the same asset tag, the same external reference and the same place path are each
  accepted once in each tenant, and refused a second time in either;
- each of the 100 foreign keys between tenant-owned tables (Appendix B, the literal
  list) refuses a row of tenant B that names tenant A's row, on that key by name;
- each three-column key also refuses a row that names a row of its own tenant under
  the wrong parent: a slot of another item, an event of another item, a category of
  another section, a field of another type, a claim of another case, a draft changeset,
  and (#38) an installation, a link or a role period whose repeated form is not its
  item's.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import text

from tests import schema_doc as doc
from tests.db_rows import FOREIGN_KEY, UNIQUE, Rows, database, refused

pytestmark = pytest.mark.anyio

NOW = datetime(2026, 11, 22, 3, 0, tzinfo=UTC)


async def _two_tenants(conn) -> tuple[Rows, Rows]:
    a, b = await Rows.default(conn), await Rows.second(conn)
    assert a.tenant_id != b.tenant_id
    return a, b


# --- per-tenant uniqueness ---------------------------------------------------------
async def _place_path(rows: Rows) -> dict:
    site = await rows.add("places", name="Home", parent_id=None)
    room = await rows.add("places", name="Office", parent_id=site["id"], kind="room")
    return {"name": "rack", "kind": "rack", "parent_id": room["id"]}


async def _site(rows: Rows) -> dict:
    return {"name": "Home", "kind": "site", "parent_id": None}


async def _tag(rows: Rows) -> dict:
    return {"tag": "LAB00001"}


async def _reference(rows: Rows) -> dict:
    return {"source": "oldtool", "external_id": "asset/27"}


UNIQUE_PER_TENANT: list[tuple[str, str, Callable[[Rows], Awaitable[dict]]]] = [
    ("uq_asset_tags_tag", "asset_tags", _tag),
    ("uq_external_references_pair", "external_references", _reference),
    ("uq_places_path", "places", _place_path),
    ("uq_places_path", "places", _site),
]


@pytest.mark.parametrize(
    ("constraint", "table", "key"),
    UNIQUE_PER_TENANT,
    ids=[f"{c}-{k.__name__}" for c, _, k in UNIQUE_PER_TENANT],
)
async def test_the_same_key_is_accepted_in_two_tenants_and_refused_twice_in_one(
    constraint, table, key
):
    async with database() as conn:
        a, b = await _two_tenants(conn)
        key_a, key_b = await key(a), await key(b)
        await a.add(table, **key_a)
        await b.add(table, **key_b)
        for rows, again in ((a, key_a), (b, key_b)):
            values = await rows.values(table, **again)
            error = await refused(conn, *rows.sql(table, values))
            assert (error.sqlstate, error.constraint_name) == (UNIQUE, constraint)


async def test_a_tag_resolves_without_case_in_its_own_tenant_only():
    """`LAB00019` typed as `lab00019` is the same tag in tenant A, and a different
    tenant's `LAB00019` is no clash."""
    async with database() as conn:
        a, b = await _two_tenants(conn)
        await a.add("asset_tags", tag="LAB00019")
        await b.add("asset_tags", tag="lab00019")
        values = await a.values("asset_tags", tag="lab00019")
        error = await refused(conn, *a.sql("asset_tags", values))
        assert error.constraint_name == "uq_asset_tags_tag"


# --- composite foreign keys ------------------------------------------------------
async def _confirmed_changeset(rows: Rows) -> dict:
    principal = (await rows.add("principal"))["id"]
    return {
        "status": "confirmed",
        "confirmed_at": NOW,
        "result": {},
        "confirmed_by_principal_id": principal,
    }


#: What the referenced row needs beyond a valid one: the audit log's key names a
#: confirmed changeset, so the parent is one, and only the tenant differs.
PARENT: dict[str, Callable[[Rows], Awaitable[dict]]] = {
    "fk_audit_log_changeset_id_changesets": _confirmed_changeset,
    # A role is for a system, so the item a role period names is a device.
    "fk_role_periods_item_id_items": lambda rows: _fixed({"form": "device"})(rows),
    # And so the event that bounds a role period is an event of a device.
    "fk_role_periods_opened_event_id_events": lambda rows: _event_of_a_device(rows),
    "fk_role_periods_closed_event_id_events": lambda rows: _event_of_a_device(rows),
}


async def _event_of_a_device(rows: Rows) -> dict:
    return {"item_id": (await rows.add("items", form="device"))["id"]}


def _fixed(values: dict) -> Callable[[Rows], Awaitable[dict]]:
    async def build(rows: Rows) -> dict:
        return values

    return build


async def _section_change_to(rows: Rows) -> dict:
    return {"type": "section_changed", "to_section_id": (await rows.section())["id"]}


async def _section_change_from(rows: Rows) -> dict:
    return {"type": "section_changed", "from_section_id": (await rows.section())["id"]}


#: What the referring row needs so that the key under test is what it breaks: a link
#: type that has the port, a replacement that may name a claim, one target and not
#: two, a reservation for a draft, both sections of a section move.
CHILD: dict[str, Callable[[Rows], Awaitable[dict]]] = {
    # A type that has a near port and no rule about the forms at its ends, so the slot's
    # own item can be the `from` end whatever its form.
    "fk_links_from_slot_id_item_slots": _fixed({"type": "uplinks_to"}),
    # The five keys that carry a form: the row says a form of its own, so the tenant (in
    # the crossing test) or the form (in the three-column test) is the only thing wrong.
    "fk_installations_item_id_items": _fixed({"item_form": "part"}),
    "fk_installations_parent_item_id_items": _fixed({"parent_form": "device"}),
    "fk_links_from_item_id_items": _fixed({"from_form": "part"}),
    "fk_links_to_item_id_items": _fixed({"to_form": "part"}),
    "fk_role_periods_item_id_items": _fixed({"item_form": "assembly"}),
    "fk_links_to_slot_id_item_slots": _fixed({"type": "connected_to"}),
    "fk_acquisitions_claim_id_claims": _fixed({"kind": "warranty_replacement"}),
    "fk_asset_tags_changeset_id_changesets": _fixed(
        {"state": "reserved", "item_id": None, "changeset_local_id": "t1"}
    ),
    "fk_events_from_section_id_sections": _section_change_to,
    "fk_events_to_section_id_sections": _section_change_from,
    "fk_assignments_place_id_places": _fixed({"person_id": None}),
    "fk_coverage_usage_limits_template_id_coverage_templates": _fixed({"coverage_id": None}),
    "fk_audit_log_changeset_id_changesets": _fixed({"changeset_status": "confirmed"}),
    **{
        f"fk_external_references_{column}_{target}": _fixed({"item_id": None})
        for column, target in [
            ("product_id", "products"),
            ("place_id", "places"),
            ("person_id", "people"),
            ("acquisition_id", "acquisitions"),
        ]
    },
    **{
        f"fk_attachment_links_{column}_{target}": _fixed({"item_id": None})
        for column, target in [
            ("product_id", "products"),
            ("acquisition_id", "acquisitions"),
            ("coverage_id", "coverages"),
            ("case_id", "cases"),
            ("case_entry_id", "case_entries"),
        ]
    },
}

#: The one deferred key is checked at commit; a probe asks for it now.
DEFERRED = {"fk_audit_log_changeset_id_changesets"}


async def _own_event(rows: Rows) -> dict:
    item_id = (await rows.add("items"))["id"]
    return {"opened_event_id": (await rows.event(item_id))["id"]}


async def _own_disposal_event(rows: Rows) -> dict:
    item_id = (await rows.add("items"))["id"]
    return {"event_id": (await rows.event(item_id))["id"]}


#: Item keys implied by another key on the same row. An interval row's `item_id` is
#: also the middle column of its opening event's three-column key, which is not null,
#: and a disposal's is its event's: a row naming another tenant's item cannot name an
#: event of that item in its own tenant, so the event key refuses it too. Across
#: tenants these item keys can never be the only refusal, and the probe gives the row
#: an event of its own tenant and accepts either key. Five of them are held by the
#: catalog test alone. The three that carry a form (`installations.item_id`,
#: `links.from_item_id`, `role_periods.item_id`) are the only refusal of a form that
#: disagrees with its item, which the three-column test drives.
IMPLIED_BY_THE_EVENT_KEY = {
    f"fk_{table}_{item}_items": (f"fk_{table}_{event}_events", builder)
    for table, item, event, builder in [
        ("installations", "item_id", "opened_event_id", _own_event),
        ("placements", "item_id", "opened_event_id", _own_event),
        ("links", "from_item_id", "opened_event_id", _own_event),
        ("ownerships", "item_id", "opened_event_id", _own_event),
        ("assignments", "item_id", "opened_event_id", _own_event),
        ("support_periods", "item_id", "opened_event_id", _own_event),
        ("role_periods", "item_id", "opened_event_id", _own_event),
        ("disposals", "item_id", "event_id", _own_disposal_event),
    ]
}

KEYS = doc.tenant_foreign_keys()


async def _refused_on(conn, rows: Rows, key: doc.ForeignKey, values: dict[str, Any]):
    if key.name in DEFERRED:
        await conn.execute(text(f"SET CONSTRAINTS {key.name} IMMEDIATE"))
    error = await refused(conn, *rows.sql(key.table, values))
    allowed = {key.name}
    if key.name in IMPLIED_BY_THE_EVENT_KEY:
        allowed.add(IMPLIED_BY_THE_EVENT_KEY[key.name][0])
    assert error.sqlstate == FOREIGN_KEY, str(error)
    assert error.constraint_name in allowed, str(error)


async def test_appendix_b_lists_one_hundred_keys_between_tenant_owned_tables():
    assert len(KEYS) == 100
    assert sum(len(k.columns) == 3 for k in KEYS) == len(THREE_COLUMN)


@pytest.mark.parametrize("key", KEYS, ids=lambda k: k.name)
async def test_a_key_that_crosses_tenants_is_refused(key):
    """A row of tenant B naming tenant A's row, valid in every other way, is refused by
    the key itself: the tenant key is part of it (rule 15)."""
    async with database() as conn:
        a, b = await _two_tenants(conn)
        parent_extra = await PARENT[key.name](a) if key.name in PARENT else {}
        parent = await a.add(key.references, **parent_extra)
        extra = await CHILD[key.name](b) if key.name in CHILD else {}
        if key.name in IMPLIED_BY_THE_EVENT_KEY:
            extra = await IMPLIED_BY_THE_EVENT_KEY[key.name][1](b)
        values = await b.values(key.table, **extra, **{key.id_column: parent["id"]})
        await _refused_on(conn, b, key, values)
        extra = await CHILD[key.name](b) if key.name in CHILD else {}
        # The control: the same row naming tenant B's own row is accepted. A
        # three-column key's middle column takes the parent's value (its item, section,
        # case, type or status), so the row is the parent's own.
        own_parent_extra = await PARENT[key.name](b) if key.name in PARENT else {}
        own = await b.add(key.references, **own_parent_extra)
        middle = {
            column: own[referenced]
            for column, referenced in zip(key.columns, key.referenced_columns, strict=True)
            if referenced not in ("tenant_id", "id")
        }
        values = await b.values(key.table, **{**extra, **middle, key.id_column: own["id"]})
        await b.insert(key.table, values)
        if key.name in DEFERRED:
            await conn.execute(text(f"SET CONSTRAINTS {key.name} IMMEDIATE"))


async def _another_section(rows: Rows) -> dict:
    return {"section_id": (await rows.add("sections"))["id"]}


#: For each three-column key, a row of the same tenant whose middle column differs from
#: the referring row's: the default builders already put a new event, slot,
#: installation or claim on a new item or case.
THREE_COLUMN: dict[str, Callable[[Rows], Awaitable[dict]] | None] = {
    k.name: None for k in KEYS if len(k.columns) == 3
}
THREE_COLUMN["fk_items_category_id_categories"] = _another_section
# A form that disagrees with its item: the item is one form and the row (`CHILD`) says
# another, each a form the row's own checks accept, so the key is the only refusal.
THREE_COLUMN["fk_installations_item_id_items"] = _fixed({"form": "device"})
THREE_COLUMN["fk_installations_parent_item_id_items"] = _fixed({"form": "accessory"})
THREE_COLUMN["fk_links_from_item_id_items"] = _fixed({"form": "device"})
THREE_COLUMN["fk_links_to_item_id_items"] = _fixed({"form": "device"})
THREE_COLUMN["fk_role_periods_item_id_items"] = _fixed({"form": "device"})
THREE_COLUMN["fk_product_field_values_field_id_fields"] = _fixed({"data_type": "number"})


@pytest.mark.parametrize("name", sorted(THREE_COLUMN))
async def test_a_three_column_key_holds_the_row_to_its_own_parent(name):
    """A slot of another item, an event of another item, a category of another
    section, a field of another type, a claim of another case, an installation of
    another item, a changeset that is not confirmed, an item of another form: each
    refused in its own tenant."""
    key = next(k for k in KEYS if k.name == name)
    async with database() as conn:
        rows = await Rows.default(conn)
        maker = THREE_COLUMN[name]
        parent = await rows.add(key.references, **(await maker(rows) if maker else {}))
        extra = await CHILD[name](rows) if name in CHILD else {}
        values = await rows.values(key.table, **extra, **{key.id_column: parent["id"]})
        await _refused_on(conn, rows, key, values)


async def test_a_key_to_a_missing_row_is_refused_whatever_the_tenant():
    """And the plain case: an item in a section that does not exist."""
    async with database() as conn:
        rows = await Rows.default(conn)
        values = await rows.values("items", section_id=uuid.uuid4())
        error = await refused(conn, *rows.sql("items", values))
        assert (error.sqlstate, error.constraint_name) == (
            FOREIGN_KEY,
            "fk_items_section_id_sections",
        )
