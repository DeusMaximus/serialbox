"""Every check and unique rule revision 001 holds, refused by the database itself (#4).

Each probe writes one row that breaks one rule, straight into the database (no
service is involved), and asserts the refusal's SQLSTATE and the name of the
constraint that spoke: a refusal by some other constraint fails the probe. Each also
writes the controls the rule must accept, including the null case `docs/schema.md`
→ *Nulls* gives the check's kind, so a probe cannot pass by refusing everything.

The probe list is a literal. `test_every_rule_the_document_names_has_a_probe` holds it
to the document: every check and unique the document names is probed here, or is a
vocabulary or dated-fact check (their matrices are `test_schema_vocabularies.py` and
`test_schema_dated_facts.py`), or is a key target listed in `KEY_TARGETS` with why.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import text

from tests import schema_doc as doc
from tests.db_rows import CHECK, LINK_ENDS, UNIQUE, Rows, database, n, refused

pytestmark = pytest.mark.anyio

Overrides = dict[str, Any] | Callable[[Rows], Awaitable[dict[str, Any]]]


@dataclass(frozen=True)
class Probe:
    """`table` written with `bad` is refused by `constraint`; with each of `ok`, accepted.
    `bad` and each `ok` are overrides of a valid row, or an async function of the
    tenant's `Rows` returning them (which may write the rows a duplicate needs)."""

    constraint: str
    table: str
    bad: Overrides
    ok: tuple[Overrides, ...] = ()
    sqlstate: str = CHECK
    label: str = ""

    @property
    def id(self) -> str:
        return self.constraint + (f"-{self.label}" if self.label else "")


@dataclass(frozen=True)
class Statement:
    """A probe that is a statement rather than an insert: the singleton settings."""

    constraint: str
    sql: str
    ok_sql: tuple[str, ...] = field(default=())
    sqlstate: str = CHECK
    label: str = ""

    @property
    def id(self) -> str:
        return self.constraint + (f"-{self.label}" if self.label else "")


def C(constraint, table, bad, *ok, label=""):  # noqa: N802
    return Probe(constraint, table, bad, tuple(ok), CHECK, label)


def dup(
    table: str, key: Callable[[dict], dict] | None = None, first: dict | None = None, **same: Any
) -> Callable[[Rows], Awaitable[dict]]:
    """A second row that repeats a first one's key: `same` are written on both, and
    `key(first_row)` adds what the second copies from the first."""

    async def build(rows: Rows) -> dict:
        row = await rows.add(table, **(first or {}), **same)
        return {**same, **(key(row) if key else {})}

    return build


def U(constraint, table, bad, *ok, label=""):  # noqa: N802
    return Probe(constraint, table, bad, tuple(ok), UNIQUE, label)


D1, D2, D3 = date(2025, 2, 12), date(2025, 3, 1), date(2025, 3, 31)
NOW = datetime(2026, 11, 22, 3, 0, tzinfo=UTC)
SHA = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


async def _bare_tenant(rows: Rows) -> uuid.UUID:
    tenant_id = uuid.uuid4()
    await rows.conn.execute(
        text("INSERT INTO tenant (id, name, is_default) VALUES (:id, :name, false)"),
        {"id": tenant_id, "name": f"Bare {n()}"},
    )
    return tenant_id


def settings(**values):
    async def build(rows: Rows) -> dict:
        return {"tenant_id": await _bare_tenant(rows), **values}

    return build


async def _item(rows: Rows, **kw) -> uuid.UUID:
    return (await rows.add("items", **kw))["id"]


async def _event(rows: Rows, item_id: uuid.UUID, **kw) -> uuid.UUID:
    return (await rows.event(item_id, **kw))["id"]


#: The form a table's item has to have for a row to be valid at all: a role is for a system.
ITEM_FOR = {"role_periods": {"form": "device"}}

#: `item_form`'s five values (Appendix A), as a literal: the probes below name each.
FORMS = ("device", "assembly", "part", "accessory", "expansion")


async def _end(rows: Rows, link_type: str, end: str) -> uuid.UUID:
    """An item of the form `link_type` takes at its `end`, or a part where it names none."""
    forms = LINK_ENDS.get(link_type, ("part", "part"))
    return await _item(rows, form=forms[0 if end == "from" else 1])


async def _role_on(rows: Rows, form: str) -> dict:
    return {"item_id": await _item(rows, form=form)}


def installed(item: str = "part", parent: str = "part"):
    """An installation of an item of one form in an item of another."""

    async def build(rows: Rows) -> dict:
        return {
            "item_id": await _item(rows, form=item),
            "parent_item_id": await _item(rows, form=parent),
        }

    return build


def linked(link_type: str, from_form: str, to_form: str):
    """A link of `link_type` from an item of one form to an item of another."""

    async def build(rows: Rows) -> dict:
        return {
            "type": link_type,
            "from_item_id": await _item(rows, form=from_form),
            "to_item_id": await _item(rows, form=to_form),
        }

    return build


#: Every pair of forms `ck_links_ends_by_type` accepts for the three types it rules on.
LINK_ENDS_ACCEPTED = {
    "used_with": [("accessory", "device"), ("accessory", "assembly")],
    "attached_to": [("expansion", "device"), ("expansion", "assembly")],
    "reserved_for": [("part", "assembly")],
}


def _wrong_ends(link_type: str) -> list[tuple[str, str]]:
    """Each pair that differs from an accepted one at exactly one end: every wrong form
    at `from` with a right `to`, and every wrong form at `to` with a right `from`."""
    accepted = LINK_ENDS_ACCEPTED[link_type]
    right_from = {f for f, _ in accepted}
    right_to = {t for _, t in accepted}
    a_from, a_to = accepted[0]
    return [(f, a_to) for f in FORMS if f not in right_from] + [
        (a_from, t) for t in FORMS if t not in right_to
    ]


def same_event(table: str, column: str = "item_id"):
    """`closed_event_id` equal to `opened_event_id`, on an event of the row's item."""

    async def build(rows: Rows) -> dict:
        item_id = await _item(rows, **ITEM_FOR.get(table, {}))
        event_id = await _event(rows, item_id)
        return {column: item_id, "opened_event_id": event_id, "closed_event_id": event_id}

    return build


def closed(table: str, column: str = "item_id"):
    """A closed row: opened and closed by two events of its item."""

    async def build(rows: Rows) -> dict:
        item_id = await _item(rows, **ITEM_FOR.get(table, {}))
        return {
            column: item_id,
            "opened_event_id": await _event(rows, item_id),
            "closed_event_id": await _event(rows, item_id),
        }

    return build


def second_open(table: str, column: str = "item_id", **extra):
    """A second open row for an item that already has one."""

    async def build(rows: Rows) -> dict:
        item_id = await _item(rows, **ITEM_FOR.get(table, {}))
        await rows.add(table, **{column: item_id}, **extra)
        return {column: item_id, **extra}

    return build


def second_after_close(table: str, column: str = "item_id", **extra):
    """An open row beside a closed one for the same item: accepted."""

    async def build(rows: Rows) -> dict:
        item_id = await _item(rows, **ITEM_FOR.get(table, {}))
        await rows.add(
            table,
            **{column: item_id},
            closed_event_id=await _event(rows, item_id),
            **extra,
        )
        return {column: item_id, **extra}

    return build


# --- the probes ------------------------------------------------------------------


async def _principal(rows: Rows) -> uuid.UUID:
    return (await rows.add("principal"))["id"]


async def _membership(rows: Rows) -> uuid.UUID:
    return (await rows.add("membership", principal_id=await _principal(rows)))["id"]


async def _slot_on(rows: Rows, item_id: uuid.UUID) -> uuid.UUID:
    return (await rows.add("item_slots", item_id=item_id))["id"]


async def _two_installs_one_slot(rows: Rows) -> dict:
    parent = await _item(rows)
    slot = await _slot_on(rows, parent)
    await rows.add("installations", parent_item_id=parent, slot_id=slot)
    return {"parent_item_id": parent, "slot_id": slot}


async def _slot_freed(rows: Rows) -> dict:
    parent = await _item(rows)
    slot = await _slot_on(rows, parent)
    first = await _item(rows)
    await rows.add(
        "installations",
        item_id=first,
        parent_item_id=parent,
        slot_id=slot,
        closed_event_id=await _event(rows, first),
    )
    return {"parent_item_id": parent, "slot_id": slot}


async def _reopen_with_used_event(rows: Rows) -> dict:
    item_id = await _item(rows)
    opened = await _event(rows, item_id)
    await rows.add("installations", item_id=item_id, opened_event_id=opened)
    return {
        "item_id": item_id,
        "opened_event_id": opened,
        "closed_event_id": await _event(rows, item_id),
    }


async def _close_with_used_event(rows: Rows) -> dict:
    item_id = await _item(rows)
    closing = await _event(rows, item_id)
    await rows.add("installations", item_id=item_id, closed_event_id=closing)
    return {"item_id": item_id, "closed_event_id": closing}


async def _link_twice(rows: Rows, **kw) -> dict:
    item_id = await _item(rows)
    await rows.add("links", from_item_id=item_id, **kw)
    return {"from_item_id": item_id, **kw}


def link_again(**kw):
    async def build(rows: Rows) -> dict:
        return await _link_twice(rows, **kw)

    return build


def second_attachment(link_type: str):
    async def build(rows: Rows) -> dict:
        item_id = await _end(rows, link_type, "from")
        await rows.add("links", type=link_type, from_item_id=item_id)
        return {"type": link_type, "from_item_id": item_id}

    return build


async def _same_far_port(rows: Rows) -> dict:
    switch = await _item(rows)
    port = await _slot_on(rows, switch)
    await rows.add("links", type="connected_to", to_item_id=switch, to_slot_id=port)
    return {"type": "connected_to", "to_item_id": switch, "to_slot_id": port}


async def _same_near_port(rows: Rows) -> dict:
    device = await _item(rows)
    port = await _slot_on(rows, device)
    await rows.add("links", type="uplinks_to", from_item_id=device, from_slot_id=port)
    return {"type": "uplinks_to", "from_item_id": device, "from_slot_id": port}


async def _port_carries_two_types(rows: Rows) -> dict:
    """An access point's uplink and its power on one PoE port: accepted."""
    switch = await _item(rows)
    port = await _slot_on(rows, switch)
    access_point = await _item(rows)
    await rows.add(
        "links", type="uplinks_to", from_item_id=access_point, to_item_id=switch, to_slot_id=port
    )
    return {
        "type": "powered_by",
        "from_item_id": access_point,
        "to_item_id": switch,
        "to_slot_id": port,
    }


async def _replaces_two(rows: Rows) -> dict:
    item_id = await _item(rows)
    await rows.add("lineage", item_id=item_id)
    return {"item_id": item_id}


async def _harvested_twice(rows: Rows) -> dict:
    item_id = await _item(rows)
    await rows.add("lineage", type="harvested_from", item_id=item_id)
    return {"type": "harvested_from", "item_id": item_id}


async def _replaced_by_two(rows: Rows) -> dict:
    old = await _item(rows)
    await rows.add("lineage", predecessor_item_id=old)
    return {"predecessor_item_id": old}


async def _two_primaries(rows: Rows) -> dict:
    item_id = await _item(rows)
    await rows.add("assignments", item_id=item_id)
    return {"item_id": item_id}


async def _person_twice(rows: Rows) -> dict:
    item_id = await _item(rows)
    person = (await rows.add("people"))["id"]
    await rows.add("assignments", item_id=item_id, person_id=person)
    return {"item_id": item_id, "person_id": person, "kind": "secondary"}


async def _secondaries(rows: Rows) -> dict:
    item_id = await _item(rows)
    await rows.add("assignments", item_id=item_id, kind="secondary")
    return {"item_id": item_id, "kind": "secondary"}


async def _two_disposals(rows: Rows) -> dict:
    item_id = await _item(rows)
    event = await _event(rows, item_id)
    await rows.add("disposals", item_id=item_id, event_id=event)
    return {"item_id": item_id, "event_id": event}


async def _second_untracked(rows: Rows) -> dict:
    acquisition = (await rows.add("acquisitions"))["id"]
    await rows.add("acquisition_lines", acquisition_id=acquisition, kind="untracked")
    return {"acquisition_id": acquisition, "kind": "untracked"}


async def _untracked_and_shipping(rows: Rows) -> dict:
    acquisition = (await rows.add("acquisitions"))["id"]
    await rows.add("acquisition_lines", acquisition_id=acquisition, kind="untracked")
    return {"acquisition_id": acquisition, "kind": "shipping"}


async def _same_position(rows: Rows) -> dict:
    line = await rows.add("acquisition_lines")
    return {"acquisition_id": line["acquisition_id"], "position": line["position"]}


async def _funded_twice(rows: Rows) -> dict:
    item_id = await _item(rows)
    await rows.add("acquisition_line_items", item_id=item_id)
    return {"item_id": item_id}


async def _coverage_line_twice(rows: Rows) -> dict:
    line = (await rows.add("acquisition_lines", kind="coverage"))["id"]
    await rows.add("coverages", acquisition_line_id=line)
    return {"acquisition_line_id": line}


async def _covered_twice(rows: Rows) -> dict:
    row = await rows.add("coverage_items")
    return {"coverage_id": row["coverage_id"], "item_id": row["item_id"]}


async def _limit_twice(rows: Rows) -> dict:
    row = await rows.add("coverage_usage_limits")
    return {"coverage_id": row["coverage_id"]}


async def _template_limit_twice(rows: Rows) -> dict:
    template = (await rows.add("coverage_templates"))["id"]
    await rows.add("coverage_usage_limits", template_id=template)
    return {"template_id": template}


async def _maintenance_with_failure(rows: Rows) -> dict:
    item_id = await _item(rows)
    return {
        "item_id": item_id,
        "kind": "maintenance",
        "failure_event_id": await _event(rows, item_id),
    }


async def _failure_with_failure(rows: Rows) -> dict:
    item_id = await _item(rows)
    return {"item_id": item_id, "failure_event_id": await _event(rows, item_id)}


async def _case_about_its_system(rows: Rows) -> dict:
    item_id = await _item(rows)
    return {"item_id": item_id, "system_item_id": item_id}


async def _confirmed(rows: Rows, **kw) -> dict:
    return {
        "status": "confirmed",
        "confirmed_at": NOW,
        "result": {"t1": str(uuid.uuid4())},
        "confirmed_by_principal_id": await _principal(rows),
        **kw,
    }


def confirmed(**kw):
    async def build(rows: Rows) -> dict:
        return await _confirmed(rows, **kw)

    return build


async def _changeset_with_draft_confirmer(rows: Rows) -> dict:
    return {"confirmed_by_principal_id": await _principal(rows)}


def manifest(version) -> dict:
    return {"manifest": {"version": version, "operations": []}}


async def _same_local_id(rows: Rows) -> dict:
    row = await rows.add("changeset_files")
    return {"changeset_id": row["changeset_id"], "local_id": row["local_id"]}


async def _two_reservations(rows: Rows) -> dict:
    changeset = (await rows.add("changesets"))["id"]
    reserved = {"state": "reserved", "changeset_id": changeset, "changeset_local_id": "t2"}
    await rows.add("asset_tags", **reserved)
    return reserved


async def _two_current_tags(rows: Rows) -> dict:
    item_id = await _item(rows)
    await rows.add("asset_tags", item_id=item_id)
    return {"item_id": item_id}


async def _retired_and_current(rows: Rows) -> dict:
    item_id = await _item(rows)
    await rows.add("asset_tags", item_id=item_id, state="retired", retired_at=NOW)
    return {"item_id": item_id}


async def _reserved(rows: Rows, **kw) -> dict:
    changeset = (await rows.add("changesets"))["id"]
    return {"state": "reserved", "changeset_id": changeset, "changeset_local_id": "t1", **kw}


def reserved(**kw):
    async def build(rows: Rows) -> dict:
        return await _reserved(rows, **kw)

    return build


async def _reserved_with_item(rows: Rows) -> dict:
    return await _reserved(rows, item_id=await _item(rows))


async def _assigned_in_changeset(rows: Rows) -> dict:
    return {"changeset_id": (await rows.add("changesets"))["id"]}


async def _same_occurrence(rows: Rows) -> dict:
    await rows.add("alert_states", rule="backup_failed", basis_key="")
    return {"rule": "backup_failed", "basis_key": ""}


async def _acknowledged(rows: Rows) -> dict:
    return {"acknowledged_at": NOW, "acknowledged_by_principal_id": await _principal(rows)}


async def _same_operation_seq(rows: Rows) -> dict:
    row = await rows.add("events")
    return {"operation_id": row["operation_id"], "seq": 0}


async def _next_in_operation(rows: Rows) -> dict:
    row = await rows.add("events")
    return {"operation_id": row["operation_id"], "seq": 1}


async def _event_about_its_system(rows: Rows) -> dict:
    item_id = await _item(rows)
    return {"item_id": item_id, "system_item_id": item_id}


async def _section_change(rows: Rows, both: bool) -> dict:
    section = (await rows.section())["id"]
    other = (await rows.add("sections"))["id"]
    out = {"type": "section_changed", "to_section_id": other}
    if both:
        out["from_section_id"] = section
    return out


async def _correction_of_item(rows: Rows, same: bool) -> dict:
    item_id = await _item(rows)
    return {
        "entity_type": "items",
        "entity_id": item_id if same else uuid.uuid4(),
        "item_id": item_id,
    }


async def _correction_of_item_with_none(rows: Rows) -> dict:
    return {"entity_type": "items", "entity_id": await _item(rows), "item_id": None}


async def _two_people_one_membership(rows: Rows) -> dict:
    membership = await _membership(rows)
    await rows.add("people", membership_id=membership)
    return {"membership_id": membership}


async def _place_own_parent(rows: Rows) -> dict:
    place = uuid.uuid4()
    return {"id": place, "parent_id": place}


async def _sibling_names(rows: Rows, parent: bool, same_parent: bool = True) -> dict:
    parent_id = (await rows.add("places"))["id"] if parent else None
    await rows.add("places", parent_id=parent_id, name="Shed")
    if not same_parent:
        parent_id = (await rows.add("places"))["id"]
    return {"parent_id": parent_id, "name": "shed"}


async def _same_category(rows: Rows) -> dict:
    section = (await rows.section())["id"]
    await rows.add("categories", section_id=section, name="NVMe drive")
    return {"section_id": section, "name": "nvme DRIVE"}


async def _same_category_other_section(rows: Rows) -> dict:
    first = (await rows.add("sections"))["id"]
    await rows.add("categories", section_id=first, name="NVMe drive")
    return {"section_id": (await rows.add("sections"))["id"], "name": "NVMe drive"}


async def _same_product(rows: Rows, maker: bool, model: str | None) -> dict:
    party = (await rows.add("parties"))["id"] if maker else None
    await rows.add("products", manufacturer_party_id=party, name="Optiplex", model_number=model)
    return {
        "manufacturer_party_id": party,
        "name": "OPTIPLEX",
        "model_number": model.upper() if model else None,
    }


async def _same_slot_name(rows: Rows) -> dict:
    product = (await rows.add("products"))["id"]
    await rows.add("product_slots", product_id=product, name="M.2 slot 2")
    return {"product_id": product, "name": "m.2 SLOT 2"}


async def _same_item_slot_name(rows: Rows, removed: bool) -> dict:
    item_id = await _item(rows)
    await rows.add("item_slots", item_id=item_id, name="Bay 3", removed_at=NOW if removed else None)
    return {"item_id": item_id, "name": "bay 3"}


async def _same_field_key(rows: Rows) -> dict:
    await rows.add("fields", key="capacity")
    return {"key": "capacity"}


async def _same_value(rows: Rows) -> dict:
    row = await rows.add("product_field_values")
    return {"product_id": row["product_id"], "field_id": row["field_id"]}


async def _number_field(rows: Rows, **kw) -> dict:
    field_id = (await rows.add("fields", data_type="number", unit="TB"))["id"]
    return {"field_id": field_id, "data_type": "number", "value_number": None, **kw}


def number_value(**kw):
    async def build(rows: Rows) -> dict:
        return await _number_field(rows, **kw)

    return build


async def _same_section_key(rows: Rows) -> dict:
    await rows.add("sections", key="infrastructure")
    return {"key": "infrastructure"}


async def _same_party(rows: Rows) -> dict:
    await rows.add("parties", name="Example Computers")
    return {"name": "EXAMPLE computers"}


async def _same_template(rows: Rows) -> dict:
    await rows.add("coverage_templates", name="Manufacturer, five years")
    return {"name": "manufacturer, FIVE years"}


async def _same_target_name(rows: Rows) -> dict:
    await rows.add("notification_targets", name="Phone")
    return {"name": "phone"}


async def _same_pair(rows: Rows) -> dict:
    await rows.add("external_references", source="unifi", external_id="abc")
    return {"source": "unifi", "external_id": "abc", "item_id": await _item(rows)}


async def _same_pair_other_kind(rows: Rows) -> dict:
    """`unifi:abc` claimed by an item cannot also be claimed by a place."""
    await rows.add("external_references", source="unifi", external_id="abc")
    return {"source": "unifi", "external_id": "abc", "place_id": (await rows.add("places"))["id"]}


async def _two_targets(rows: Rows) -> dict:
    return {"item_id": await _item(rows), "product_id": (await rows.add("products"))["id"]}


async def _no_target(rows: Rows) -> dict:
    return {"item_id": None}


async def _attached_twice(rows: Rows) -> dict:
    row = await rows.add("attachment_links")
    return {"attachment_id": row["attachment_id"], "item_id": row["item_id"]}


async def _attachment_two_targets(rows: Rows) -> dict:
    return {"item_id": await _item(rows), "case_id": (await rows.add("cases"))["id"]}


async def _limit_two_owners(rows: Rows) -> dict:
    return {
        "template_id": (await rows.add("coverage_templates"))["id"],
        "coverage_id": (await rows.add("coverages"))["id"],
    }


async def _limit_on_template(rows: Rows) -> dict:
    return {"template_id": (await rows.add("coverage_templates"))["id"], "coverage_id": None}


async def _same_login(rows: Rows) -> dict:
    await rows.add("principal", login_name="riley")
    return {"login_name": "riley"}


async def _same_oidc(rows: Rows) -> dict:
    identity = {"oidc_issuer": "https://id.example.com", "oidc_subject": "subject-1"}
    await rows.add("principal", **identity)
    return identity


async def _same_principal(rows: Rows, table: str) -> dict:
    principal = await _principal(rows)
    await rows.add(table, principal_id=principal)
    return {"principal_id": principal}


def same_principal(table: str):
    async def build(rows: Rows) -> dict:
        return await _same_principal(rows, table)

    return build


def same_value(table: str, column: str, value: Any):
    async def build(rows: Rows) -> dict:
        await rows.add(table, **{column: value})
        return {column: value}

    return build


async def _second_default(rows: Rows) -> dict:
    return {"name": "Another default", "is_default": True}


# --- more builders ------------------------------------------------
async def _with_product(rows: Rows, **kw) -> dict:
    return {"product_id": (await rows.add("products"))["id"], **kw}


async def _in_itself(rows: Rows) -> dict:
    item_id = await _item(rows)
    return {"item_id": item_id, "parent_item_id": item_id}


async def _link_to_itself(rows: Rows) -> dict:
    item_id = await _item(rows)
    return {"from_item_id": item_id, "to_item_id": item_id}


async def _port(rows: Rows, link_type: str, end: str) -> dict:
    """A link of `link_type` naming a port at its `end`."""
    out: dict[str, Any] = {"type": link_type}
    item_id = await _end(rows, link_type, end)
    out[f"{end}_item_id"] = item_id
    out[f"{end}_slot_id"] = await _slot_on(rows, item_id)
    if end == "to":
        out["from_item_id"] = await _end(rows, link_type, "from")
    return out


async def _same_link(rows: Rows, open_first: bool) -> dict:
    a, b = await _item(rows), await _item(rows)
    extra = {} if open_first else {"closed_event_id": await _event(rows, a)}
    await rows.add("links", from_item_id=a, to_item_id=b, **extra)
    return {"from_item_id": a, "to_item_id": b}


async def _own_predecessor(rows: Rows) -> dict:
    item_id = await _item(rows)
    return {"item_id": item_id, "predecessor_item_id": item_id}


async def _replaced_and_harvested(rows: Rows) -> dict:
    """A device replaced once and harvested from once: two kinds, accepted."""
    old = await _item(rows)
    await rows.add("lineage", predecessor_item_id=old)
    return {"type": "harvested_from", "predecessor_item_id": old}


async def _assignee_both(rows: Rows) -> dict:
    return {
        "person_id": (await rows.add("people"))["id"],
        "place_id": (await rows.add("places"))["id"],
    }


async def _assignee_place(rows: Rows, kind: str = "primary") -> dict:
    return {"kind": kind, "person_id": None, "place_id": (await rows.add("places"))["id"]}


async def _with_claim(rows: Rows, kind: str) -> dict:
    return {"kind": kind, "claim_id": (await rows.add("claims"))["id"]}


async def _acknowledged_by_only(rows: Rows) -> dict:
    return {"acknowledged_by_principal_id": await _principal(rows)}


async def _who(rows: Rows, kind, cred) -> dict:
    return {"principal_id": await _principal(rows), "credential_kind": kind, "credential_id": cred}


async def _host_who(rows: Rows) -> dict:
    """A host-side write that names a principal and its credential."""
    return {**await _who(rows, kind="session", cred=uuid.uuid4()), "source": "host"}


ISSUER = "https://id.example.com"

PROBES: list[Probe | Statement] = [
    # --- tenancy and sign-in ------------------------------------------------------
    U("uq_tenant_one_default", "tenant", _second_default, {"name": "Another", "is_default": False}),
    C(
        "ck_principal_login_name_lowercase",
        "principal",
        {"login_name": "Riley"},
        {"login_name": "riley"},
        {"login_name": None},
    ),
    C(
        "ck_principal_oidc_identity_whole",
        "principal",
        {"oidc_issuer": ISSUER},
        {"oidc_issuer": ISSUER, "oidc_subject": "s"},
        {"oidc_issuer": None, "oidc_subject": None},
        label="issuer-alone",
    ),
    C(
        "ck_principal_oidc_identity_whole",
        "principal",
        {"oidc_subject": "s"},
        label="subject-alone",
    ),
    U("uq_principal_login_name", "principal", _same_login, {"login_name": None}),
    U("uq_principal_oidc_identity", "principal", _same_oidc),
    U("uq_membership_principal_id", "membership", same_principal("membership")),
    U("uq_credential_principal_id", "credential", same_principal("credential")),
    U("ix_session_token_hash", "session", same_value("session", "token_hash", "digest-x")),
    U(
        "ix_personal_access_token_token_prefix",
        "personal_access_token",
        same_value("personal_access_token", "token_prefix", "prefixx"),
    ),
    U("ix_oidc_login_state_hash", "oidc_login", same_value("oidc_login", "state_hash", "s")),
    C(
        "ck_oidc_login_reference_currency_code",
        "oidc_login",
        {"reference_currency": "eur"},
        {"reference_currency": "EUR"},
        {"reference_currency": None},
        label="lower-case",
    ),
    C(
        "ck_oidc_login_reference_currency_code",
        "oidc_login",
        {"reference_currency": "EURO"},
        label="four-letters",
    ),
    C(
        "ck_security_event_event_type_shape",
        "security_event",
        {"event_type": "Auth.Login"},
        {"event_type": "auth.login_failed"},
        {"event_type": "ingress.host_rejected"},
        {"event_type": "auth.mcp.grant_issued"},
        label="upper-case",
    ),
    C(
        "ck_security_event_event_type_shape",
        "security_event",
        {"event_type": "auth"},
        label="no-dot",
    ),
    C(
        "ck_security_event_event_type_shape",
        "security_event",
        {"event_type": "auth."},
        label="empty-part",
    ),
    C(
        "ck_security_event_event_type_shape",
        "security_event",
        {"event_type": "auth.login-failed"},
        label="hyphen",
    ),
    Statement(
        "ck_instance_settings_singleton",
        "INSERT INTO instance_settings (id, interface_language, date_style, hour_cycle) "
        "VALUES (2, 'en-AU', 'locale', 'locale')",
    ),
    Statement(
        "ck_instance_settings_backup_keep_positive",
        "UPDATE instance_settings SET backup_keep = 0",
        ("UPDATE instance_settings SET backup_keep = 1",),
    ),
    C(
        "ck_tenant_settings_reference_currency_code",
        "tenant_settings",
        settings(reference_currency="aud"),
        settings(reference_currency="USD"),
        # Nobody has chosen one: an unclaimed tenant's row (#58).
        settings(reference_currency=None),
        label="lower-case",
    ),
    C(
        "ck_tenant_settings_reference_currency_code",
        "tenant_settings",
        settings(reference_currency="AUDD"),
        label="four-letters",
    ),
    C(
        "ck_tenant_settings_asset_tag_digits_range",
        "tenant_settings",
        settings(asset_tag_digits=0),
        settings(asset_tag_digits=1),
        settings(asset_tag_digits=12),
        label="zero",
    ),
    C(
        "ck_tenant_settings_asset_tag_digits_range",
        "tenant_settings",
        settings(asset_tag_digits=13),
        label="thirteen",
    ),
    C(
        "ck_tenant_settings_asset_tag_next_positive",
        "tenant_settings",
        settings(asset_tag_next=0),
        settings(asset_tag_next=1),
    ),
    C(
        "ck_tenant_settings_digest_weekday_range",
        "tenant_settings",
        settings(digest_weekday=0),
        settings(digest_weekday=7),
        label="zero",
    ),
    C(
        "ck_tenant_settings_digest_weekday_range",
        "tenant_settings",
        settings(digest_weekday=8),
        label="eight",
    ),
    C(
        "ck_tenant_settings_coverage_window_positive",
        "tenant_settings",
        settings(coverage_window_days=0),
        settings(coverage_window_days=1),
    ),
    C(
        "ck_backup_runs_finished_when_done",
        "backup_runs",
        {"status": "succeeded"},
        {"status": "running"},
        {"status": "failed", "finished_at": NOW},
        label="done-no-end",
    ),
    C(
        "ck_backup_runs_finished_when_done",
        "backup_runs",
        {"status": "running", "finished_at": NOW},
        label="running-with-end",
    ),
    C(
        "ck_backup_runs_finished_not_before_started",
        "backup_runs",
        {"status": "failed", "started_at": NOW, "finished_at": NOW - timedelta(seconds=1)},
        {"status": "failed", "started_at": NOW, "finished_at": NOW},
    ),
    C(
        "ck_backup_runs_no_error_when_succeeded",
        "backup_runs",
        {"status": "succeeded", "finished_at": NOW, "error": "disk full"},
        {"status": "failed", "finished_at": NOW, "error": "disk full"},
    ),
    C(
        "ck_backup_runs_size_when_succeeded",
        "backup_runs",
        {"status": "failed", "finished_at": NOW, "size_bytes": 10},
        {"status": "succeeded", "finished_at": NOW, "size_bytes": 10},
        {"status": "succeeded", "finished_at": NOW, "size_bytes": None},
    ),
    C(
        "ck_backup_runs_size_non_negative",
        "backup_runs",
        {"status": "succeeded", "finished_at": NOW, "size_bytes": -1},
        {"status": "succeeded", "finished_at": NOW, "size_bytes": 0},
    ),
    # --- reference records --------------------------------------------------------
    U(
        "uq_people_tenant_id_membership_id",
        "people",
        _two_people_one_membership,
        {"membership_id": None},
    ),
    C("ck_places_not_own_parent", "places", _place_own_parent, {"parent_id": None}),
    U(
        "uq_places_path",
        "places",
        lambda r: _sibling_names(r, parent=False),
        lambda r: _sibling_names(r, parent=True, same_parent=False),
        label="top-level",
    ),
    U("uq_places_path", "places", lambda r: _sibling_names(r, parent=True), label="siblings"),
    U("uq_sections_tenant_id_key", "sections", _same_section_key),
    U("uq_categories_name", "categories", _same_category, _same_category_other_section),
    U("uq_parties_name", "parties", _same_party),
    U(
        "uq_products_identity",
        "products",
        lambda r: _same_product(r, True, "7010"),
        {"name": "OPTIPLEX", "model_number": "7020"},
        label="maker-and-model",
    ),
    U(
        "uq_products_identity",
        "products",
        lambda r: _same_product(r, False, None),
        label="nulls-not-distinct",
    ),
    U("uq_product_slots_name", "product_slots", _same_slot_name),
    C(
        "ck_fields_options_for_select",
        "fields",
        {"data_type": "select"},
        {"data_type": "select", "options": ["one"]},
        label="select-without",
    ),
    C(
        "ck_fields_options_for_select",
        "fields",
        {"data_type": "text", "options": ["one"]},
        label="text-with",
    ),
    *[
        C(
            "ck_fields_options_is_a_list",
            "fields",
            {"data_type": "select", "options": bad},
            *(
                [
                    {"data_type": "select", "options": ["one"]},
                    {"data_type": "select", "options": ["one", "two"]},
                    {"data_type": "select", "options": [""]},
                    {"data_type": "select", "options": [" "]},
                    {"data_type": "text", "options": None},
                ]
                if i == 0
                else []
            ),
            label=label,
        )
        for i, (label, bad) in enumerate(
            [
                ("empty", []),
                ("a-string", "one"),
                ("an-object", {"one": 1}),
                ("a-number", [1]),
                ("a-null", [None]),
                ("a-boolean", [True]),
                ("an-object-element", [{"a": "b"}]),
                ("nested", [["one"]]),
                ("nested-empty", [[]]),
                ("mixed-nested", ["one", ["two"]]),
            ]
        )
    ],
    C(
        "ck_fields_unit_for_number",
        "fields",
        {"data_type": "text", "unit": "TB"},
        {"data_type": "number", "unit": "TB"},
        {"data_type": "number", "unit": None},
    ),
    U("uq_fields_key", "fields", _same_field_key, {"key": "capacity_2"}),
    C("ck_product_field_values_one_value", "product_field_values", {"value_number": 4}),
    C(
        "ck_product_field_values_value_matches_type",
        "product_field_values",
        number_value(value_text="4"),
        number_value(value_number=4, value_unit="TB"),
    ),
    C(
        "ck_product_field_values_unit_with_number",
        "product_field_values",
        {"value_unit": "TB"},
        number_value(value_number=4, value_unit=None),
    ),
    U("uq_product_field_values_product_field", "product_field_values", _same_value),
    # --- items and tags -----------------------------------------------------------
    C(
        "ck_items_unit_count_positive",
        "items",
        {"form": "part", "unit_count": 0},
        {"form": "part", "unit_count": 1},
    ),
    C(
        "ck_items_kit_is_a_part",
        "items",
        {"form": "device", "unit_count": 2},
        {"form": "part", "unit_count": 2},
    ),
    C(
        "ck_items_assembly_has_no_identity",
        "items",
        {"form": "assembly", "serial": "S1"},
        {"form": "assembly"},
        {"form": "device", "serial": "S1"},
        label="serial",
    ),
    C(
        "ck_items_assembly_has_no_identity",
        "items",
        lambda r: _with_product(r, form="assembly"),
        label="product",
    ),
    C(
        "ck_items_assembly_has_no_identity",
        "items",
        {
            "form": "assembly",
            "original_purchase_precision": "exact",
            "original_purchase_on": D1,
            "original_purchase_on_latest": D1,
        },
        label="purchase",
    ),
    C(
        "ck_items_building_is_for_assemblies",
        "items",
        {"form": "device", "stage": "building"},
        {"form": "assembly", "stage": "building"},
    ),
    C(
        "ck_items_disposition_matches_stage",
        "items",
        {"stage": "disposed"},
        {"stage": "disposed", "disposition": "sold"},
        label="disposed-without",
    ),
    C(
        "ck_items_disposition_matches_stage",
        "items",
        {"stage": "retired", "disposition": "sold"},
        label="retired-with",
    ),
    U(
        "uq_item_slots_name",
        "item_slots",
        lambda r: _same_item_slot_name(r, removed=False),
        lambda r: _same_item_slot_name(r, removed=True),
    ),
    C(
        "ck_asset_tags_tag_not_blank",
        "asset_tags",
        {"tag": " "},
        {"tag": "LAB00001"},
        label="whitespace",
    ),
    C("ck_asset_tags_tag_not_blank", "asset_tags", {"tag": ""}, label="empty"),
    C(
        "ck_asset_tags_reserved_by_changeset",
        "asset_tags",
        _assigned_in_changeset,
        reserved(origin="explicit"),
        label="assigned-in-draft",
    ),
    C(
        "ck_asset_tags_reserved_by_changeset",
        "asset_tags",
        {"state": "reserved", "item_id": None, "changeset_local_id": "t1"},
        label="reserved-without-draft",
    ),
    C(
        "ck_asset_tags_reserved_has_no_item",
        "asset_tags",
        _reserved_with_item,
        label="reserved-with-item",
    ),
    C(
        "ck_asset_tags_reserved_has_no_item",
        "asset_tags",
        {"item_id": None},
        label="assigned-without-item",
    ),
    C("ck_asset_tags_reserved_local_id", "asset_tags", reserved(changeset_local_id=None)),
    C(
        "ck_asset_tags_reserved_is_explicit",
        "asset_tags",
        reserved(origin="auto"),
        {"origin": "auto"},
    ),
    C(
        "ck_asset_tags_retired_has_time",
        "asset_tags",
        {"state": "retired"},
        {"state": "retired", "retired_at": NOW},
        label="retired-without",
    ),
    C("ck_asset_tags_retired_has_time", "asset_tags", {"retired_at": NOW}, label="assigned-with"),
    U("uq_asset_tags_current", "asset_tags", _two_current_tags, _retired_and_current),
    U(
        "uq_asset_tags_one_per_draft_record",
        "asset_tags",
        _two_reservations,
        reserved(changeset_local_id="t3"),
    ),
    U(
        "uq_asset_tags_tag",
        "asset_tags",
        dup("asset_tags", first={"tag": "LAB00019"}, key=lambda row: {"tag": "lab00019"}),
        label="case",
    ),
    # --- events and corrections ---------------------------------------------------
    C("ck_events_seq_non_negative", "events", {"seq": -1}, {"seq": 0}, {"seq": 1}),
    U("uq_events_operation_seq", "events", _same_operation_seq, _next_in_operation),
    C(
        "ck_events_stage_change_shape",
        "events",
        {"type": "stage_changed"},
        {"type": "stage_changed", "to_stage": "in_service"},
        label="no-new-stage",
    ),
    C(
        "ck_events_stage_change_shape",
        "events",
        {"type": "note", "to_stage": "in_service"},
        label="stage-on-a-note",
    ),
    C(
        "ck_events_stage_fields_only_on_stage_change",
        "events",
        {"from_stage": "planned"},
        {"type": "stage_changed", "from_stage": "planned", "to_stage": "ordered"},
    ),
    C(
        "ck_events_disposition_with_disposal",
        "events",
        {"type": "stage_changed", "to_stage": "disposed"},
        {"type": "stage_changed", "to_stage": "disposed", "to_disposition": "sold"},
        label="disposed-without",
    ),
    C(
        "ck_events_disposition_with_disposal",
        "events",
        {"type": "stage_changed", "to_stage": "retired", "to_disposition": "sold"},
        label="retired-with",
    ),
    C(
        "ck_events_system_is_another_item",
        "events",
        _event_about_its_system,
        {"system_item_id": None},
    ),
    C(
        "ck_events_condition_change_shape",
        "events",
        {"type": "condition_changed"},
        {"type": "condition_changed", "to_condition": "failed"},
        label="no-new-condition",
    ),
    C(
        "ck_events_condition_change_shape",
        "events",
        {"to_condition": "failed"},
        label="condition-on-a-note",
    ),
    C(
        "ck_events_condition_fields_only_on_condition_change",
        "events",
        {"from_condition": "working"},
        {"type": "condition_changed", "from_condition": "working", "to_condition": "failed"},
    ),
    C(
        "ck_events_section_change_shape",
        "events",
        lambda r: _section_change(r, both=False),
        lambda r: _section_change(r, both=True),
    ),
    C("ck_events_note_has_text", "events", {"notes": None}, {"type": "verified", "notes": None}),
    C(
        "ck_corrections_removed_has_no_after",
        "corrections",
        {"kind": "removed"},
        {"kind": "removed", "after": None},
        label="removed-with-after",
    ),
    C(
        "ck_corrections_removed_has_no_after",
        "corrections",
        {"after": None},
        label="amended-without-after",
    ),
    C(
        "ck_corrections_item_is_itself",
        "corrections",
        lambda r: _correction_of_item(r, same=False),
        lambda r: _correction_of_item(r, same=True),
        label="another-item",
    ),
    C(
        "ck_corrections_item_is_itself",
        "corrections",
        _correction_of_item_with_none,
        label="no-item",
    ),
    # --- containment and placement ------------------------------------------------
    C("ck_installations_not_in_itself", "installations", lambda r: _in_itself(r)),
    C(
        "ck_installations_closed_by_another_event",
        "installations",
        same_event("installations"),
        closed("installations"),
    ),
    U(
        "uq_installations_one_open",
        "installations",
        second_open("installations"),
        second_after_close("installations"),
    ),
    U("uq_installations_slot_open", "installations", _two_installs_one_slot, _slot_freed),
    U("uq_installations_opened_event", "installations", _reopen_with_used_event),
    U("uq_installations_closed_event", "installations", _close_with_used_event),
    # What may go in what (rule 1): only a part is installed, and never in an accessory.
    *[
        C(
            "ck_installations_only_a_part_is_installed",
            "installations",
            installed(item=form),
            installed(item="part"),
            label=form,
        )
        for form in FORMS
        if form != "part"
    ],
    C(
        "ck_installations_nothing_in_an_accessory",
        "installations",
        installed(parent="accessory"),
        *[installed(parent=form) for form in FORMS if form != "accessory"],
    ),
    C(
        "ck_placements_closed_by_another_event",
        "placements",
        same_event("placements"),
        closed("placements"),
    ),
    U(
        "uq_placements_one_open",
        "placements",
        second_open("placements"),
        second_after_close("placements"),
    ),
    # --- links ----------------------------------------------------------------------
    C("ck_links_not_to_itself", "links", lambda r: _link_to_itself(r)),
    C(
        "ck_links_closed_by_another_event",
        "links",
        same_event("links", "from_item_id"),
        closed("links", "from_item_id"),
    ),
    *[
        C(
            "ck_links_ports_by_type",
            "links",
            lambda r, t=t, end=end: _port(r, t, end),
            *[lambda r, t=t2, end=e2: _port(r, t, end) for t2, e2 in ok],
            label=f"{t}-{end}",
        )
        for t, end, ok in [
            ("used_with", "to", [("attached_to", "to"), ("attached_to", "from")]),
            ("used_with", "from", [("uplinks_to", "to"), ("uplinks_to", "from")]),
            ("reserved_for", "to", [("connected_to", "to")]),
            ("reserved_for", "from", [("powered_by", "to")]),
            ("connected_to", "from", []),
            ("powered_by", "from", []),
        ]
    ],
    U(
        "uq_links_one_open_attachment",
        "links",
        second_attachment("attached_to"),
        {"type": "attached_to"},
    ),
    U("uq_links_one_open_reservation", "links", second_attachment("reserved_for")),
    U(
        "uq_links_no_duplicate_open",
        "links",
        lambda r: _same_link(r, open_first=True),
        lambda r: _same_link(r, open_first=False),
    ),
    U("uq_links_to_slot_open", "links", _same_far_port, _port_carries_two_types),
    # The forms a link's type runs between. Each wrong pair differs from a right one at
    # one end.
    *[
        C(
            "ck_links_ends_by_type",
            "links",
            linked(link_type, from_form, to_form),
            *[linked(link_type, f, t) for f, t in LINK_ENDS_ACCEPTED[link_type]],
            label=f"{link_type}-{from_form}-to-{to_form}",
        )
        for link_type in LINK_ENDS_ACCEPTED
        for from_form, to_form in _wrong_ends(link_type)
    ],
    # An accessory is an end of a *used with* link and of no other: each of the other
    # three types refuses one at either end, and takes every pair of the other forms.
    *[
        C(
            "ck_links_ends_by_type",
            "links",
            linked(link_type, *pair),
            *[linked(link_type, f, t) for f in FORMS for t in FORMS if "accessory" not in (f, t)],
            label=f"{link_type}-{pair[0]}-to-{pair[1]}",
        )
        for link_type in ("connected_to", "uplinks_to", "powered_by")
        for pair in (("accessory", "part"), ("part", "accessory"), ("accessory", "accessory"))
    ],
    U("uq_links_from_slot_open", "links", _same_near_port),
    # --- lineage, people ------------------------------------------------------------
    C("ck_lineage_not_its_own_predecessor", "lineage", lambda r: _own_predecessor(r)),
    U("uq_lineage_item_type", "lineage", _replaces_two, label="replacement"),
    U("uq_lineage_item_type", "lineage", _harvested_twice, label="harvest"),
    U(
        "uq_lineage_one_replacement",
        "lineage",
        _replaced_by_two,
        lambda r: _replaced_and_harvested(r),
    ),
    C(
        "ck_ownerships_closed_by_another_event",
        "ownerships",
        same_event("ownerships"),
        closed("ownerships"),
    ),
    U(
        "uq_ownerships_one_open",
        "ownerships",
        second_open("ownerships"),
        second_after_close("ownerships"),
    ),
    C(
        "ck_assignments_one_assignee",
        "assignments",
        lambda r: _assignee_both(r),
        lambda r: _assignee_place(r),
        label="both",
    ),
    C("ck_assignments_one_assignee", "assignments", {"person_id": None}, label="neither"),
    C(
        "ck_assignments_secondary_is_a_person",
        "assignments",
        lambda r: _assignee_place(r, kind="secondary"),
        {"kind": "secondary"},
    ),
    C(
        "ck_assignments_closed_by_another_event",
        "assignments",
        same_event("assignments"),
        closed("assignments"),
    ),
    U("uq_assignments_one_primary", "assignments", _two_primaries, _secondaries),
    U("uq_assignments_person_once", "assignments", _person_twice),
    C(
        "ck_support_periods_closed_by_another_event",
        "support_periods",
        same_event("support_periods"),
        closed("support_periods"),
    ),
    U(
        "uq_support_periods_one_open",
        "support_periods",
        second_open("support_periods"),
        second_after_close("support_periods"),
    ),
    C(
        "ck_role_periods_closed_by_another_event",
        "role_periods",
        same_event("role_periods"),
        closed("role_periods"),
    ),
    U(
        "uq_role_periods_one_open",
        "role_periods",
        second_open("role_periods"),
        second_after_close("role_periods"),
    ),
    # A role is for a system: a device or an assembly, and no other form.
    *[
        C(
            "ck_role_periods_role_is_for_a_system",
            "role_periods",
            lambda r, form=form: _role_on(r, form),
            lambda r: _role_on(r, "device"),
            lambda r: _role_on(r, "assembly"),
            label=form,
        )
        for form in FORMS
        if form not in ("device", "assembly")
    ],
    # --- disposals --------------------------------------------------------------------
    C(
        "ck_disposals_proceeds_pair",
        "disposals",
        {"proceeds_minor": 5000},
        {"proceeds_minor": 5000, "proceeds_currency": "AUD"},
        {},
        label="amount-alone",
    ),
    C(
        "ck_disposals_proceeds_pair",
        "disposals",
        {"proceeds_currency": "AUD"},
        label="currency-alone",
    ),
    C(
        "ck_disposals_proceeds_ref_pair",
        "disposals",
        {"proceeds_minor": 5000, "proceeds_currency": "USD", "proceeds_ref_minor": 7500},
        {
            "proceeds_minor": 5000,
            "proceeds_currency": "USD",
            "proceeds_ref_minor": 7500,
            "proceeds_ref_currency": "AUD",
        },
        label="snapshot-alone",
    ),
    C(
        "ck_disposals_proceeds_ref_pair",
        "disposals",
        {"proceeds_minor": 5000, "proceeds_currency": "USD", "proceeds_ref_currency": "AUD"},
        label="currency-alone",
    ),
    C(
        "ck_disposals_proceeds_ref_in_another_currency",
        "disposals",
        {
            "proceeds_minor": 5000,
            "proceeds_currency": "AUD",
            "proceeds_ref_minor": 5000,
            "proceeds_ref_currency": "AUD",
        },
    ),
    C(
        "ck_disposals_proceeds_ref_zero_when_proceeds_zero",
        "disposals",
        {
            "proceeds_minor": 0,
            "proceeds_currency": "USD",
            "proceeds_ref_minor": 15000,
            "proceeds_ref_currency": "AUD",
        },
        {
            "proceeds_minor": 0,
            "proceeds_currency": "USD",
            "proceeds_ref_minor": 0,
            "proceeds_ref_currency": "AUD",
        },
        {"proceeds_minor": 0, "proceeds_currency": "USD"},
    ),
    C(
        "ck_disposals_proceeds_ref_needs_amount",
        "disposals",
        {"proceeds_ref_minor": 7500, "proceeds_ref_currency": "AUD"},
    ),
    C(
        "ck_disposals_proceeds_non_negative",
        "disposals",
        {"proceeds_minor": -1, "proceeds_currency": "AUD"},
        {"proceeds_minor": 0, "proceeds_currency": "AUD"},
        label="amount",
    ),
    C(
        "ck_disposals_proceeds_non_negative",
        "disposals",
        {
            "proceeds_minor": 1,
            "proceeds_currency": "USD",
            "proceeds_ref_minor": -1,
            "proceeds_ref_currency": "AUD",
        },
        label="snapshot",
    ),
    C(
        "ck_disposals_proceeds_currency_code",
        "disposals",
        {"proceeds_minor": 1, "proceeds_currency": "aud"},
        label="lower-case",
    ),
    C(
        "ck_disposals_proceeds_currency_code",
        "disposals",
        {"proceeds_minor": 1, "proceeds_currency": "AUDD"},
        label="four-letters",
    ),
    C(
        "ck_disposals_proceeds_currency_code",
        "disposals",
        {
            "proceeds_minor": 1,
            "proceeds_currency": "USD",
            "proceeds_ref_minor": 1,
            "proceeds_ref_currency": "aud",
        },
        label="snapshot-lower-case",
    ),
    U("uq_disposals_event", "disposals", _two_disposals),
    # --- acquisitions -----------------------------------------------------------------
    C(
        "ck_acquisitions_currency_code",
        "acquisitions",
        {"currency": "aud"},
        {"currency": "EUR"},
        label="lower-case",
    ),
    C("ck_acquisitions_currency_code", "acquisitions", {"currency": "AU"}, label="two-letters"),
    C(
        "ck_acquisitions_claim_for_replacement",
        "acquisitions",
        lambda r: _with_claim(r, "purchase"),
        lambda r: _with_claim(r, "warranty_replacement"),
    ),
    C(
        "ck_acquisition_lines_amount_known_unless_item_or_coverage",
        "acquisition_lines",
        {"kind": "shipping", "amount_minor": None},
        {"kind": "item", "amount_minor": None},
        {"kind": "coverage", "amount_minor": None},
        {"kind": "shipping", "amount_minor": 0},
        label="shipping",
    ),
    C(
        "ck_acquisition_lines_amount_known_unless_item_or_coverage",
        "acquisition_lines",
        {"kind": "discount", "amount_minor": None},
        label="discount",
    ),
    C(
        "ck_acquisition_lines_amount_known_unless_item_or_coverage",
        "acquisition_lines",
        {"kind": "untracked", "amount_minor": None},
        label="untracked",
    ),
    C(
        "ck_acquisition_lines_amount_non_negative",
        "acquisition_lines",
        {"amount_minor": -1},
        {"amount_minor": 0},
        label="amount",
    ),
    C(
        "ck_acquisition_lines_amount_non_negative",
        "acquisition_lines",
        {"ref_minor": -1, "ref_currency": "USD"},
        label="snapshot",
    ),
    C(
        "ck_acquisition_lines_position_positive",
        "acquisition_lines",
        {"position": 0},
        {"position": 1},
    ),
    C(
        "ck_acquisition_lines_ref_currency_code",
        "acquisition_lines",
        {"ref_minor": 100, "ref_currency": "usd"},
        {"ref_minor": 100, "ref_currency": "USD"},
    ),
    C(
        "ck_acquisition_lines_ref_pair",
        "acquisition_lines",
        {"ref_minor": 100},
        label="snapshot-alone",
    ),
    C(
        "ck_acquisition_lines_ref_pair",
        "acquisition_lines",
        {"ref_currency": "USD"},
        label="currency-alone",
    ),
    C(
        "ck_acquisition_lines_ref_needs_amount",
        "acquisition_lines",
        {"amount_minor": None, "ref_minor": 100, "ref_currency": "USD"},
    ),
    C(
        "ck_acquisition_lines_ref_zero_when_amount_zero",
        "acquisition_lines",
        {"amount_minor": 0, "ref_minor": 15000, "ref_currency": "AUD"},
        {"amount_minor": 0, "ref_minor": 0, "ref_currency": "AUD"},
        {"amount_minor": 0},
    ),
    U(
        "uq_acquisition_lines_one_untracked",
        "acquisition_lines",
        _second_untracked,
        _untracked_and_shipping,
    ),
    U("uq_acquisition_lines_position", "acquisition_lines", _same_position),
    C(
        "ck_acquisition_line_items_allocated_non_negative",
        "acquisition_line_items",
        {"allocated_minor": -1},
        {"allocated_minor": 0},
        {"allocated_minor": None},
    ),
    U("uq_acquisition_line_items_item", "acquisition_line_items", _funded_twice),
    # --- coverage ---------------------------------------------------------------------
    C(
        "ck_coverage_templates_duration_positive",
        "coverage_templates",
        {"duration_months": 0},
        {"duration_months": 60},
        {"duration_months": None},
    ),
    U("uq_coverage_templates_name", "coverage_templates", _same_template),
    C(
        "ck_coverages_duration_positive",
        "coverages",
        {"duration_months": 0},
        {"duration_months": 12},
        {"duration_months": None},
    ),
    C(
        "ck_coverages_basis_when_end_known",
        "coverages",
        {"ends_precision": "exact", "ends_on": D2, "ends_on_latest": D2},
        {"ends_precision": "exact", "ends_on": D2, "ends_on_latest": D2, "end_basis": "recorded"},
        label="end-without-basis",
    ),
    C(
        "ck_coverages_basis_when_end_known",
        "coverages",
        {"end_basis": "recorded"},
        label="basis-without-end",
    ),
    C(
        "ck_coverages_open_ended_has_no_end",
        "coverages",
        {
            "open_ended": True,
            "ends_precision": "exact",
            "ends_on": D2,
            "ends_on_latest": D2,
            "end_basis": "recorded",
        },
        {"open_ended": True},
    ),
    C(
        "ck_coverages_ends_not_before_start",
        "coverages",
        {
            "starts_precision": "exact",
            "starts_on": D2,
            "starts_on_latest": D2,
            "ends_precision": "exact",
            "ends_on": D1,
            "ends_on_latest": D1,
            "end_basis": "recorded",
        },
        {
            "starts_precision": "exact",
            "starts_on": D2,
            "starts_on_latest": D2,
            "ends_precision": "exact",
            "ends_on": D2,
            "ends_on_latest": D2,
            "end_basis": "recorded",
        },
        {"ends_precision": "exact", "ends_on": D1, "ends_on_latest": D1, "end_basis": "recorded"},
        {
            "starts_precision": "approximate",
            "starts_on": D1,
            "starts_on_latest": D3,
            "ends_precision": "exact",
            "ends_on": D2,
            "ends_on_latest": D2,
            "end_basis": "recorded",
        },
    ),
    C(
        "ck_coverages_calculated_matches_inputs",
        "coverages",
        {
            "starts_precision": "exact",
            "starts_on": D1,
            "starts_on_latest": D1,
            "duration_months": 12,
            "ends_precision": "exact",
            "ends_on": date(2026, 2, 13),
            "ends_on_latest": date(2026, 2, 13),
            "end_basis": "calculated",
        },
        {
            "starts_precision": "exact",
            "starts_on": D1,
            "starts_on_latest": D1,
            "duration_months": 12,
            "ends_precision": "exact",
            "ends_on": date(2026, 2, 12),
            "ends_on_latest": date(2026, 2, 12),
            "end_basis": "calculated",
        },
        {
            "starts_precision": "exact",
            "starts_on": D1,
            "starts_on_latest": D1,
            "duration_months": None,
            "ends_precision": "exact",
            "ends_on": date(2026, 2, 13),
            "ends_on_latest": date(2026, 2, 13),
            "end_basis": "recorded",
        },
        label="wrong-end",
    ),
    C(
        "ck_coverages_calculated_matches_inputs",
        "coverages",
        {
            "starts_precision": "exact",
            "starts_on": D1,
            "starts_on_latest": D1,
            "ends_precision": "exact",
            "ends_on": date(2026, 2, 12),
            "ends_on_latest": date(2026, 2, 12),
            "end_basis": "calculated",
        },
        label="no-term",
    ),
    C(
        "ck_coverages_calculated_matches_inputs",
        "coverages",
        {
            "duration_months": 12,
            "ends_precision": "exact",
            "ends_on": date(2026, 2, 12),
            "ends_on_latest": date(2026, 2, 12),
            "end_basis": "calculated",
        },
        label="unknown-start",
    ),
    C(
        "ck_coverages_confirmed_has_note",
        "coverages",
        {
            "ends_precision": "exact",
            "ends_on": D2,
            "ends_on_latest": D2,
            "end_basis": "provider_confirmed",
        },
        {
            "ends_precision": "exact",
            "ends_on": D2,
            "ends_on_latest": D2,
            "end_basis": "provider_confirmed",
            "basis_note": "Confirmed by the provider by email.",
        },
    ),
    U(
        "uq_coverages_acquisition_line",
        "coverages",
        _coverage_line_twice,
        {"acquisition_line_id": None},
    ),
    U("uq_coverage_items_pair", "coverage_items", _covered_twice),
    C(
        "ck_coverage_usage_limits_limit_positive",
        "coverage_usage_limits",
        {"limit_value": 0},
        {"limit_value": 0.5},
    ),
    C(
        "ck_coverage_usage_limits_one_owner",
        "coverage_usage_limits",
        _limit_two_owners,
        _limit_on_template,
        label="both",
    ),
    C(
        "ck_coverage_usage_limits_one_owner",
        "coverage_usage_limits",
        {"coverage_id": None},
        label="neither",
    ),
    U("uq_coverage_usage_limits_coverage_metric", "coverage_usage_limits", _limit_twice),
    U("uq_coverage_usage_limits_template_metric", "coverage_usage_limits", _template_limit_twice),
    # --- cases and claims -------------------------------------------------------------
    C(
        "ck_cases_failure_event_for_failure",
        "cases",
        _maintenance_with_failure,
        _failure_with_failure,
        {"kind": "maintenance"},
    ),
    C(
        "ck_cases_resolved_date_needs_status",
        "cases",
        {"resolved_precision": "exact", "resolved_on": D2, "resolved_on_latest": D2},
        {
            "resolved_precision": "exact",
            "resolved_on": D2,
            "resolved_on_latest": D2,
            "status": "resolved",
        },
        {"status": "resolved"},
    ),
    C(
        "ck_cases_resolved_not_before_symptoms",
        "cases",
        {
            "first_symptoms_precision": "exact",
            "first_symptoms_on": D2,
            "first_symptoms_on_latest": D2,
            "status": "resolved",
            "resolved_precision": "exact",
            "resolved_on": D1,
            "resolved_on_latest": D1,
        },
        {
            "first_symptoms_precision": "exact",
            "first_symptoms_on": D2,
            "first_symptoms_on_latest": D2,
            "status": "resolved",
            "resolved_precision": "exact",
            "resolved_on": D2,
            "resolved_on_latest": D2,
        },
        {
            "status": "resolved",
            "resolved_precision": "exact",
            "resolved_on": D1,
            "resolved_on_latest": D1,
        },
    ),
    C("ck_cases_system_is_another_item", "cases", _case_about_its_system, {"system_item_id": None}),
    C(
        "ck_claims_outcome_when_resolved",
        "claims",
        {"outcome": "replaced"},
        {"outcome": "replaced", "status": "resolved"},
        {"status": "resolved"},
    ),
    C("ck_case_costs_currency_code", "case_costs", {"currency": "aud"}, label="lower-case"),
    C(
        "ck_case_costs_currency_code",
        "case_costs",
        {"ref_minor": 100, "ref_currency": "usd"},
        label="snapshot-lower-case",
    ),
    C("ck_case_costs_ref_pair", "case_costs", {"ref_minor": 100}, label="snapshot-alone"),
    C("ck_case_costs_ref_pair", "case_costs", {"ref_currency": "USD"}, label="currency-alone"),
    C(
        "ck_case_costs_ref_in_another_currency",
        "case_costs",
        {"ref_minor": 1200, "ref_currency": "AUD"},
        {"ref_minor": 800, "ref_currency": "USD"},
    ),
    C(
        "ck_case_costs_ref_zero_when_amount_zero",
        "case_costs",
        {"amount_minor": 0, "ref_minor": 100, "ref_currency": "USD"},
        {"amount_minor": 0, "ref_minor": 0, "ref_currency": "USD"},
        {"amount_minor": 0},
    ),
    C(
        "ck_case_costs_ref_needs_amount",
        "case_costs",
        {"amount_minor": None, "ref_minor": 100, "ref_currency": "USD"},
        {"amount_minor": None},
    ),
    C(
        "ck_case_costs_amount_non_negative",
        "case_costs",
        {"amount_minor": -1},
        {"amount_minor": 0},
        label="amount",
    ),
    C(
        "ck_case_costs_amount_non_negative",
        "case_costs",
        {"ref_minor": -1, "ref_currency": "USD"},
        label="snapshot",
    ),
    # --- changesets -------------------------------------------------------------------
    C(
        "ck_changesets_confirmed_fields",
        "changesets",
        {"status": "confirmed"},
        confirmed(),
        label="confirmed-says-nothing",
    ),
    C(
        "ck_changesets_confirmed_fields",
        "changesets",
        confirmed(result=None),
        label="confirmed-without-result",
    ),
    C(
        "ck_changesets_confirmed_fields",
        "changesets",
        confirmed(confirmed_at=None),
        label="confirmed-without-time",
    ),
    C(
        "ck_changesets_confirmed_fields",
        "changesets",
        confirmed(confirmed_by_principal_id=None),
        label="confirmed-without-who",
    ),
    C(
        "ck_changesets_confirmed_fields",
        "changesets",
        {"confirmed_at": NOW},
        label="draft-with-time",
    ),
    C(
        "ck_changesets_confirmed_fields",
        "changesets",
        _changeset_with_draft_confirmer,
        label="draft-with-who",
    ),
    *[
        C(
            "ck_changesets_manifest_has_version",
            "changesets",
            manifest(bad),
            *(
                [manifest(v) for v in (1, 1.0, 1.00, 2, 2.0, 12345678901234567890)]
                if i == 0
                else []
            ),
            label=label,
        )
        for i, (label, bad) in enumerate(
            [
                ("zero", 0),
                ("negative", -1),
                ("fraction", 1.5),
                ("null", None),
                ("a-string", "1"),
                ("a-boolean", True),
                ("an-object", {"n": 1}),
                ("an-array", [1]),
            ]
        )
    ],
    C(
        "ck_changesets_manifest_has_version",
        "changesets",
        {"manifest": {"operations": []}},
        label="missing",
    ),
    C("ck_changesets_manifest_has_version", "changesets", {"manifest": [1]}, label="not-an-object"),
    C("ck_changesets_revision_non_negative", "changesets", {"revision": -1}, {"revision": 0}),
    C(
        "ck_changeset_files_byte_size_non_negative",
        "changeset_files",
        {"byte_size": -1},
        {"byte_size": 0},
    ),
    *[
        C(
            "ck_changeset_files_sha256_shape",
            "changeset_files",
            {"sha256": bad},
            *([{"sha256": "0" * 64}, {"sha256": SHA}] if i == 0 else []),
            label=label,
        )
        for i, (label, bad) in enumerate(
            [
                ("upper-case", SHA.upper()),
                ("short", SHA[:63]),
                ("long", SHA + "0"),
                ("a-path", "../" + SHA[3:]),
                ("empty", ""),
            ]
        )
    ],
    U("uq_changeset_files_local_id", "changeset_files", _same_local_id),
    # --- external references and attachments ------------------------------------------
    C("ck_external_references_one_target", "external_references", _two_targets, label="two"),
    C("ck_external_references_one_target", "external_references", _no_target, label="none"),
    C(
        "ck_external_references_source_shape",
        "external_references",
        {"source": "Sheet"},
        {"source": "sheet"},
        {"source": "old-tool_2.x"},
        label="upper-case",
    ),
    C(
        "ck_external_references_source_shape",
        "external_references",
        {"source": "a:b"},
        label="colon",
    ),
    C(
        "ck_external_references_source_shape",
        "external_references",
        {"source": "-sheet"},
        label="leading-hyphen",
    ),
    C(
        "ck_external_references_external_id_not_blank",
        "external_references",
        {"external_id": "  "},
        {"external_id": "asset/27"},
    ),
    U(
        "uq_external_references_pair",
        "external_references",
        _same_pair,
        {"source": "unifi", "external_id": "abd"},
        label="same-kind",
    ),
    U(
        "uq_external_references_pair",
        "external_references",
        _same_pair_other_kind,
        label="another-kind",
    ),
    C("ck_attachments_stored_shape", "attachments", {"sha256": None}, label="stored-no-digest"),
    C("ck_attachments_stored_shape", "attachments", {"byte_size": None}, label="stored-no-size"),
    C(
        "ck_attachments_stored_shape",
        "attachments",
        {
            "storage": "linked",
            "sha256": None,
            "byte_size": 10,
            "external_source": "paperless",
            "external_id": "27",
        },
        label="linked-with-size",
    ),
    C(
        "ck_attachments_stored_has_name",
        "attachments",
        {"filename": None},
        {
            "storage": "linked",
            "filename": None,
            "media_type": None,
            "sha256": None,
            "byte_size": None,
            "external_source": "paperless",
            "external_id": "27",
        },
        label="no-name",
    ),
    C("ck_attachments_stored_has_name", "attachments", {"media_type": None}, label="no-media-type"),
    C("ck_attachments_byte_size_non_negative", "attachments", {"byte_size": -1}, {"byte_size": 0}),
    C(
        "ck_attachments_linked_shape",
        "attachments",
        {"storage": "linked", "sha256": None, "byte_size": None, "external_source": "paperless"},
        label="linked-no-id",
    ),
    C(
        "ck_attachments_linked_shape",
        "attachments",
        {"external_source": "paperless"},
        label="stored-with-source",
    ),
    *[
        C(
            "ck_attachments_sha256_shape",
            "attachments",
            {"sha256": bad},
            *([{"sha256": "f" * 64}] if i == 0 else []),
            label=label,
        )
        for i, (label, bad) in enumerate(
            [
                ("upper-case", SHA.upper()),
                ("short", SHA[:63]),
                ("a-path", "../" + SHA[3:]),
            ]
        )
    ],
    C("ck_attachment_links_one_target", "attachment_links", _attachment_two_targets, label="two"),
    C("ck_attachment_links_one_target", "attachment_links", {"item_id": None}, label="none"),
    U("uq_attachment_links_once", "attachment_links", _attached_twice),
    # --- attention and the audit log --------------------------------------------------
    *[
        C(
            "ck_notification_targets_url_hint_shape",
            "notification_targets",
            {"url_hint": bad},
            *(
                [
                    {"url_hint": "https://ntfy.example.com"},
                    {"url_hint": "mailto://example.com"},
                    {"url_hint": "https://hooks.example.net:8443"},
                ]
                if i == 0
                else []
            ),
            label=label,
        )
        for i, (label, bad) in enumerate(
            [
                ("a-path", "https://ntfy.example.com/topic"),
                ("a-user", "https://token@ntfy.example.com"),
                ("a-query", "https://ntfy.example.com?auth=x"),
                ("no-scheme", "ntfy.example.com"),
                ("a-fragment", "https://ntfy.example.com#x"),
            ]
        )
    ],
    U("uq_notification_targets_name", "notification_targets", _same_target_name),
    C(
        "ck_alert_states_subject_pair",
        "alert_states",
        {"subject_type": "item"},
        {"subject_type": "item", "subject_id": uuid.uuid4()},
        label="type-alone",
    ),
    C(
        "ck_alert_states_subject_pair",
        "alert_states",
        {"subject_id": uuid.uuid4()},
        label="id-alone",
    ),
    C(
        "ck_alert_states_acknowledged_pair",
        "alert_states",
        {"acknowledged_at": NOW},
        _acknowledged,
        label="time-alone",
    ),
    C(
        "ck_alert_states_acknowledged_pair",
        "alert_states",
        _acknowledged_by_only,
        label="who-alone",
    ),
    U(
        "uq_alert_states_occurrence",
        "alert_states",
        _same_occurrence,
        {"rule": "backup_failed", "basis_key": "2026-11-21"},
    ),
    C(
        "ck_audit_log_create_has_no_before",
        "audit_log",
        {"before": {"name": "old"}},
        {"action": "update", "before": {"name": "old"}},
    ),
    C(
        "ck_audit_log_delete_has_no_after",
        "audit_log",
        {"action": "delete"},
        {"action": "delete", "after": None, "before": {"name": "ATLAS"}},
    ),
    C(
        "ck_audit_log_update_has_both_images",
        "audit_log",
        {"action": "update"},
        {"action": "update", "before": {"name": "old"}},
        {"action": "update", "entity_type": "changesets", "after": None},
        label="no-before",
    ),
    C(
        "ck_audit_log_update_has_both_images",
        "audit_log",
        {"action": "update", "before": {"name": "old"}, "after": None},
        label="no-after",
    ),
    C(
        "ck_audit_log_changeset_actions",
        "audit_log",
        {"action": "confirm"},
        {"action": "confirm", "entity_type": "changesets", "after": None},
        label="confirm",
    ),
    C(
        "ck_audit_log_changeset_actions",
        "audit_log",
        {"action": "discard", "after": None},
        {"action": "discard", "entity_type": "changesets", "after": None},
        label="discard",
    ),
    C(
        "ck_audit_log_who_is_whole",
        "audit_log",
        lambda r: _who(r, kind=None, cred=None),
        lambda r: _who(r, kind="session", cred=uuid.uuid4()),
        label="principal-alone",
    ),
    C(
        "ck_audit_log_who_is_whole",
        "audit_log",
        {"credential_kind": "pat", "credential_id": uuid.uuid4()},
        label="credential-alone",
    ),
    C(
        "ck_audit_log_host_has_no_principal",
        "audit_log",
        lambda r: _host_who(r),
        {"source": "host"},
        lambda r: _who(r, kind="session", cred=uuid.uuid4()),
    ),
    C(
        "ck_audit_log_no_draft_images",
        "audit_log",
        {"action": "update", "entity_type": "changesets", "after": {"manifest": "x"}},
        {"action": "create", "entity_type": "changesets", "after": None},
        label="image",
    ),
    C(
        "ck_audit_log_no_draft_images",
        "audit_log",
        {
            "action": "update",
            "entity_type": "changesets",
            "after": None,
            "changeset_id": uuid.uuid4(),
            "changeset_status": "confirmed",
        },
        label="key",
    ),
    C(
        "ck_audit_log_changeset_status_confirmed",
        "audit_log",
        {"changeset_id": uuid.uuid4(), "changeset_status": "draft"},
    ),
    C(
        "ck_audit_log_changeset_status_pair",
        "audit_log",
        {"changeset_id": uuid.uuid4()},
        label="key-alone",
    ),
    C(
        "ck_audit_log_changeset_status_pair",
        "audit_log",
        {"changeset_status": "confirmed"},
        label="status-alone",
    ),
]


#: The unique keys no row can break, because they contain the primary key: each is the
#: target of a composite foreign key (rule 15). Removing one makes revision 001 fail to
#: apply, since the keys that point at it need it, and the catalog test names them all.
KEY_TARGETS = {
    "uq_items_tenant_id_id_form",
    "uq_categories_tenant_id_section_id_id",
    "uq_fields_tenant_id_id_data_type",
    "uq_item_slots_tenant_id_item_id_id",
    "uq_events_tenant_id_item_id_id",
    "uq_installations_tenant_id_item_id_id",
    "uq_claims_tenant_id_case_id_id",
    "uq_changesets_tenant_id_id_status",
}


async def _resolve(rows: Rows, overrides: Overrides) -> dict[str, Any]:
    return await overrides(rows) if callable(overrides) else dict(overrides)


@pytest.mark.parametrize("probe", PROBES, ids=lambda p: p.id)
async def test_the_database_refuses_the_violation_by_name(probe):
    async with database() as conn:
        if isinstance(probe, Statement):
            error = await refused(conn, probe.sql)
            assert (error.sqlstate, error.constraint_name) == (probe.sqlstate, probe.constraint)
            for sql in probe.ok_sql:
                await conn.execute(text(sql))
            return
        rows = await Rows.default(conn)
        values = await rows.values(probe.table, **await _resolve(rows, probe.bad))
        error = await refused(conn, *rows.sql(probe.table, values))
        assert (error.sqlstate, error.constraint_name) == (probe.sqlstate, probe.constraint), str(
            error
        )
        for ok in probe.ok:
            await rows.add(probe.table, **await _resolve(rows, ok))


async def test_every_rule_the_document_names_has_a_probe():
    """The probes are a literal, held to the document: every check and unique key a
    table section names is probed above, unless it is a vocabulary check, a dated-fact
    shape (each has its own matrix), or a key target."""
    vocabulary = {f"ck_{t}_{c}" for t, c in doc.vocabulary_columns()} | {
        "ck_audit_log_entity_type",
        "ck_corrections_entity_type",
    }
    shapes = {f.check for f in doc.dated_facts()}
    named = set().union(*doc.named_objects().values())
    unique_indexes = {
        name
        for table, body in doc.table_sections().items()
        for name in doc.named_objects()[table]
        if name.startswith("ix_") and f"`{name}`: unique" in body
    }
    rules = {x for x in named if x.startswith(("ck_", "uq_"))} | unique_indexes
    rules -= vocabulary | shapes | KEY_TARGETS
    rules -= {f"uq_{t}_tenant_id_id" for t in doc.tenant_owned_tables()}
    probed = {p.constraint for p in PROBES}
    assert rules - probed == set(), "named by the document and probed by nothing"
    assert probed - rules == set(), "probed here and not named by the document"
    assert KEY_TARGETS <= named
