"""Direct item entry (#259). Read back persisted intervals, events and audit images."""

import asyncio
from datetime import UTC, date, datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, text

from app.auth import Scope, administrator
from app.auth.resolver import INJECTED_PRINCIPAL_ATTR
from app.db import get_engine, session_scope
from app.main import app
from app.models import (
    AssetTag,
    Assignment,
    AuditLog,
    Changeset,
    Correction,
    Event,
    Installation,
    Item,
    Ownership,
    Placement,
    Section,
)
from app.services import operations
from app.services.write_gate import acquire_write_gate
from tests.conftest import claim_principal, mint_bearer, second_tenant
from tests.test_records import SECRET, _create, _get, _image, _patch, _post, _refused, _rows

pytestmark = pytest.mark.anyio
SETTINGS = "/asset-tag-settings"
DEVICE = dict(form="device", stage="in_hand")
EARLY, LATE = "2020-01-01", "2020-12-31"


@pytest.fixture
async def api(http_client, admin):
    setattr(
        app.state,
        INJECTED_PRINCIPAL_ATTR,
        administrator(
            principal_id=admin.principal_id, tenant_id=admin.tenant_id, subject=str(uuid4())
        ),
    )
    return http_client


async def _new(client, form="device", **values):
    return await _post(client, "items", **{**DEVICE, "form": form, **values})


@pytest.mark.parametrize("form", ["device", "assembly", "part", "accessory", "expansion"])
async def test_item_forms(api, form):
    [person] = (await _get(api, "/people"))["items"]
    system = form in {"device", "assembly"}
    units = 4 if form == "part" else 1
    item = await _new(api, form, unit_count=units, serial=None, original_purchase_on=None)
    path = "/items/" + item["id"]
    assert await _get(api, path) == item
    assert item["form"] == form and item["unit_count"] == units
    assert item["serial"] is item["manufactured_on"] is item["original_purchase_on"] is None
    assert (
        item["condition"]
        == item["manufactured_precision"]
        == item["original_purchase_precision"]
        == "unknown"
    )
    assert item["owner_id"] == person["id"]
    assert item["assignee_person_id"] == (person["id"] if system else None)
    assert item["assignee_place_id"] is item["place_id"] is None
    assert ("asset_tag" in item) == system
    [stored] = await _rows(Item)
    assert str(stored.id) == item["id"]
    [owner] = await _rows(Ownership, item_id=stored.id, closed_event_id=None)
    assert str(owner.person_id) == person["id"]
    assignments = await _rows(Assignment, item_id=stored.id, closed_event_id=None)
    assert len(assignments) == int(system)
    events = sorted(await _rows(Event), key=lambda e: e.seq)
    assert [e.type for e in events] == [
        "stage_changed",
        "ownership_changed",
    ] + (["assignment_changed"] if system else [])
    assert [e.seq for e in events] == list(range(len(events)))
    assert (events[0].from_stage, events[0].to_stage) == (None, "in_hand")
    assert owner.opened_event_id == events[1].id
    if system:
        assert assignments[0].opened_event_id == events[2].id
        assert assignments[0].kind == "primary"
        assert assignments[0].person_id == owner.person_id
    assert all(
        e.occurred_at is e.occurred_at_latest is None and e.occurred_precision == "unknown"
        for e in events
    )
    audits = await _rows(AuditLog)
    assert (
        {a.operation_id for a in audits}
        == {e.operation_id for e in events}
        == {events[0].operation_id}
    )
    expected = ["items", "ownerships"] + ["events"] * len(events)
    if system:
        expected += ["assignments", "tenant_settings", "asset_tags"]
    assert sorted(a.entity_type for a in audits) == sorted(expected)
    for a in audits:
        assert a.source == "ui" and a.credential_kind == "session"
        if a.entity_type == "tenant_settings":
            assert a.before["asset_tag_next"] == 1 and a.after["asset_tag_next"] == 2
        else:
            assert a.before is None and a.after == await _image(a.entity_type, str(a.entity_id))
    edited = await _patch(
        api,
        path,
        stage="building" if form == "assembly" else "in_service",
        notes="  kept ",
        condition="failed",
        last_verified_on=EARLY,
    )
    assert edited["notes"] == "kept" and edited["last_verified_on"] == EARLY
    assert edited["stage"] == ("building" if form == "assembly" else "in_service")
    assert await _get(api, path) == edited
    changes = sorted(
        [e for e in await _rows(Event) if e.operation_id != events[0].operation_id],
        key=lambda e: e.seq,
    )
    assert [e.type for e in changes] == ["stage_changed", "condition_changed", "verified"]
    assert (changes[0].from_stage, changes[0].to_stage) == ("in_hand", edited["stage"])
    assert (changes[1].from_condition, changes[1].to_condition) == ("unknown", "failed")
    assert changes[2].occurred_at.isoformat() == EARLY
    assert not await _rows(Correction)


async def test_event_dates(api):
    async with session_scope() as s:
        start = await s.scalar(text("SELECT clock_timestamp()"))
    item = await _new(
        api,
        occurred_at=EARLY,
        occurred_at_latest=LATE,
        condition="working",
        manufactured_on=EARLY,
        original_purchase_on=EARLY,
        original_purchase_on_latest=LATE,
    )
    assert item["manufactured_precision"] == "exact"
    assert item["manufactured_on"] == item["manufactured_on_latest"] == EARLY
    assert item["original_purchase_precision"] == "approximate"
    assert item["original_purchase_on_latest"] == LATE
    async with session_scope() as s:
        end = await s.scalar(text("SELECT clock_timestamp()"))
    events = await _rows(Event)
    assert len(events) == 4
    [initial] = [e for e in events if e.type == "condition_changed"]
    assert (initial.from_condition, initial.to_condition) == (None, "working")
    for e in events:
        assert (e.occurred_at, e.occurred_at_latest, e.occurred_precision) == (
            date.fromisoformat(EARLY),
            date.fromisoformat(LATE),
            "approximate",
        )
        assert start <= e.recorded_at <= end
    path = "/items/" + item["id"]
    changed = await _patch(api, path, manufactured_on=None, original_purchase_on=EARLY)
    assert (
        changed["manufactured_on_latest"] is None and changed["manufactured_precision"] == "unknown"
    )
    assert (
        changed["original_purchase_on_latest"] == EARLY
        and changed["original_purchase_precision"] == "exact"
    )
    assert len(await _rows(Event)) == 4 and not await _rows(Correction)
    for key in ("manufactured_on", "original_purchase_on", "occurred_at"):
        for data, field in [
            ({key: "2023-02-29"}, key),
            ({key + "_latest": LATE}, key),
            ({key: LATE, key + "_latest": EARLY}, key + "_latest"),
            ({key: EARLY, key + "_latest": None}, key + "_latest"),
            ({key: None, key + "_latest": LATE}, key + "_latest"),
        ]:
            _refused(await api.patch(path, json=data), 422, field)
    assert await _get(api, path) == changed


@pytest.mark.parametrize(
    ("form", "field", "value", "rule"),
    [
        ("device", "stage", "building", "assembly"),
        ("part", "stage", "retired", "retire"),
        ("part", "stage", "disposed", "dispose"),
        ("device", "stage", "wrong", "stage"),
        ("part", "condition", "wrong", "condition"),
        ("part", "condition", None, "condition"),
        ("part", "unit_count", 0, "unit_count"),
        ("part", "unit_count", 2**31, "unit_count"),
        ("device", "unit_count", 2, "part"),
        ("assembly", "serial", SECRET, "assembly"),
        ("assembly", "product_id", str(uuid4()), "assembly"),
        ("assembly", "manufactured_on", EARLY, "assembly"),
        ("assembly", "original_purchase_on", EARLY, "assembly"),
        ("device", "disposition", "sold", "disposed"),
        ("part", "last_verified_on", "2025-02-29", "calendar"),
    ],
)
async def test_item_rules(api, form, field, value, rule):
    data = {field: value}
    _refused(await api.post("/items", json={**DEVICE, "form": form, **data}), 422, field, rule)
    assert not await _rows(Item)
    item = await _new(api, form)
    path = "/items/" + item["id"]
    _refused(await api.patch(path, json=data), 422, field, rule)
    assert await _get(api, path) == item


async def test_clients_cannot_set_history_or_change_form(api):
    _refused(await api.post("/items", json={**DEVICE, "form": SECRET}), 422, "form")
    item = await _new(api)
    path = "/items/" + item["id"]
    for field in (
        "id",
        "tenant_id",
        "recorded_at",
        "created_at",
        "operation_id",
        "occurred_precision",
        "form",
        "owner_id",
        "section_id",
    ):
        response = await api.patch(path, json={field: SECRET})
        assert response.status_code == 422 and response.json()["code"] == "request.validation"
        assert SECRET not in response.text
        if field not in ("form", "owner_id", "section_id"):
            response = await api.post("/items", json={**DEVICE, field: SECRET})
            assert response.status_code == 422 and response.json()["code"] == "request.validation"
    assert await _get(api, path) == item


@pytest.mark.parametrize("field", ["serial", "product_id", "name"])
async def test_item_corrections(api, field):
    values = ["A", "B"]
    if field == "product_id":
        values = [(await _create(api, "products", v))["id"] for v in values]
    item = await _new(api, "part")
    path = "/items/" + item["id"]
    first = await _patch(api, path, reason="first", **{field: values[0]})
    assert first[field] == values[0]
    assert await _patch(api, path, **{field: values[0]}) == first
    assert not await _rows(Correction)
    for value in (values[1], None):
        before = await _image("items", item["id"])
        for extra in ({}, {"reason": None}, {"reason": "  "}):
            _refused(await api.patch(path, json={field: value, **extra}), 422, "reason")
            assert await _image("items", item["id"]) == before
        edited = await _patch(api, path, reason="  typo  ", **{field: value})
        assert edited[field] == value
        after = await _image("items", item["id"])
        [c] = [c for c in await _rows(Correction) if c.before == before]
        assert (c.kind, c.reason, c.item_id, c.entity_id, c.after) == (
            "amended",
            "typo",
            UUID(item["id"]),
            UUID(item["id"]),
            after,
        )
        [a] = await _rows(AuditLog, operation_id=c.operation_id, entity_type="items")
        assert (a.before, a.after) == (before, after)
        [audit] = await _rows(AuditLog, operation_id=c.operation_id, entity_type="corrections")
        assert audit.after == await _image("corrections", str(c.id))
    await _patch(api, path, rename="new", notes="changed")
    assert len(await _rows(Correction)) == 2 and len(await _rows(Event)) == 2


async def test_ledger(api, admin):
    await _patch(api, SETTINGS, asset_tag_prefix="LAB", asset_tag_digits=3, asset_tag_next=9)
    a = await _new(api, asset_tag="lab009")
    b = await _new(api, asset_tag="LAB010")
    assert (await _get(api, SETTINGS))["asset_tag_next"] == 9
    [old] = await _rows(AssetTag, tag="lab009")
    before = await _image("asset_tags", str(old.id))
    a = await _patch(api, "/items/LAB009", asset_tag="NEW")
    assert a["asset_tag"] == "NEW" and await _get(api, "/items/lab009") == a
    [retired] = await _rows(AssetTag, state="retired")
    [change] = [a for a in await _rows(AuditLog, entity_id=old.id) if a.before]
    assert change.before == before and change.after == await _image("asset_tags", str(old.id))
    assert retired.retired_at and retired.tag == "lab009" and str(retired.item_id) == a["id"]
    _refused(await api.patch("/items/NEW", json={"asset_tag": "Lab010"}), 409, "asset_tag")
    _refused(await api.post("/items", json={**DEVICE, "asset_tag": "LAB009"}), 409, "asset_tag")
    assert await _get(api, "/items/new") == a
    async with session_scope() as s:
        draft = Changeset(tenant_id=admin.tenant_id, source="import", manifest={"version": 1})
        s.add(draft)
        await s.flush()
        s.add(
            AssetTag(
                tenant_id=admin.tenant_id,
                tag="lab011",
                state="reserved",
                origin="explicit",
                changeset_id=draft.id,
                changeset_local_id="item",
            )
        )
    _refused(await api.get("/items/LAB011"), 409, "asset_tag", "draft")
    auto = await _new(api, "assembly")
    assert auto["asset_tag"] == "LAB012" and (await _get(api, SETTINGS))["asset_tag_next"] == 13
    assert await _get(api, "/items/lab010") == b
    assert (await _patch(api, "/items/lab009", asset_tag=None))["asset_tag"] is None
    assert (await _get(api, "/items/new"))["id"] == a["id"]
    _refused(await api.patch("/items/lab009", json={"asset_tag": "NEW"}), 409, "asset_tag")
    assert not await _rows(Correction)


async def test_tag_policy(api):
    config = await _get(api, SETTINGS)
    [section] = config["sections"]
    assert section["asset_tags_in_use"] is None
    for form in ("part", "accessory", "expansion"):
        assert "asset_tag" not in await _new(api, form)
        _refused(
            await api.post("/items", json={**DEVICE, "form": form, "asset_tag": SECRET}),
            422,
            "asset_tag",
            "read-only",
        )
    assert (await _get(api, SETTINGS))["asset_tag_next"] == 1
    await _patch(
        api,
        SETTINGS,
        asset_tags_parts=True,
        asset_tags_accessories=True,
        asset_tags_expansions=True,
    )
    for n, form in enumerate(("part", "accessory", "expansion"), 1):
        assert (await _new(api, form))["asset_tag"] == f"{n:05d}"
    await _patch(api, SETTINGS, section={**section, "asset_tags_in_use": False})
    enabled = await _post(api, "categories", name="Labelled", asset_tags_in_use=True)
    disabled = await _post(api, "categories", name="Plain", asset_tags_in_use=False)
    product = await _post(api, "products", name="Model", default_category_id=enabled["id"])
    assert (await _new(api, product_id=product["id"]))["asset_tag"] == "00004"
    item = await _new(api, product_id=product["id"], category_id=None)
    assert "asset_tag" not in item
    path = "/items/" + item["id"]
    await _patch(api, path, category_id=enabled["id"], asset_tag="Old")
    _refused(
        await api.patch(path, json={"category_id": None, "asset_tag": SECRET}), 422, "asset_tag"
    )
    assert (await _get(api, path))["category_id"] == enabled["id"]
    await _patch(api, path, category_id=disabled["id"])
    await _patch(api, SETTINGS, section={**section, "asset_tags_in_use": True})
    for value in (None, "New", "   "):
        _refused(await api.patch(path, json={"asset_tag": value}), 422, "asset_tag")
    assert (await _patch(api, "/items/old", notes="readable"))["asset_tag"] == "Old"
    assert "asset_tag" not in await _new(api, category_id=disabled["id"])
    await _patch(api, SETTINGS, section=section, asset_tags_systems=False)
    untagged = await _new(api)
    assert "asset_tag" not in untagged
    await _patch(api, SETTINGS, asset_tags_systems=True)
    assert (await _get(api, "/items/" + untagged["id"]))["asset_tag"] is None
    assert (await _new(api, asset_tag=None))["asset_tag"] is None
    await _patch(api, SETTINGS, asset_tag_auto=False)
    assert (await _new(api))["asset_tag"] is None
    assert (await _new(api, asset_tag="Manual"))["asset_tag"] == "Manual"
    assert (await _get(api, SETTINGS))["asset_tag_next"] == 5


async def test_tag_boundaries(api):
    config = await _get(api, SETTINGS)
    for key in (
        "asset_tag_auto",
        "asset_tag_digits",
        "asset_tag_next",
        "asset_tag_prefix",
        "asset_tags_parts",
    ):
        _refused(await api.patch(SETTINGS, json={key: None}), 422, key)
    for key, value in (
        ("asset_tag_next", 0),
        ("asset_tag_next", 2**63),
        ("asset_tag_digits", 13),
        ("asset_tag_digits", 0),
        ("asset_tag_auto", 1),
        ("asset_tag_prefix", "x" * 181),
    ):
        response = await api.patch(SETTINGS, json={key: value})
        assert response.status_code == 422 and response.json()["code"] == "request.validation"
    for tag in ("a/b", "a\\b", ".", "..", str(uuid4()), "a\nb"):
        _refused(await api.post("/items", json={**DEVICE, "asset_tag": tag}), 422, "asset_tag")
        _refused(await api.patch(SETTINGS, json={"asset_tag_prefix": tag}), 422, "asset_tag_prefix")
    assert (await api.get("/items/a%00b")).status_code == 422
    _refused(await api.patch(SETTINGS, json={"asset_tag_next": 2**63 - 1}), 422, "asset_tag_next")
    assert await _get(api, SETTINGS) == config
    await _patch(api, SETTINGS, asset_tag_digits=1, asset_tag_next=2**63 - 2)
    assert (await _new(api))["asset_tag"] == str(2**63 - 2)
    _refused(await api.post("/items", json=DEVICE), 422, "asset_tag_next")
    assert (await _get(api, SETTINGS))["asset_tag_next"] == 2**63 - 1
    assert len(await _rows(Item)) == 1


async def test_concurrent_tags(api):
    # Both writes queue behind the same real transaction. One more writer fails
    # after its counter update (the owner lookup), wherever it runs in the queue.
    bad = {**DEVICE, "owner_id": str(uuid4())}
    async with session_scope() as holder:
        await acquire_write_gate(holder)
        pid = await holder.scalar(text("select pg_backend_pid()"))
        tasks = [
            asyncio.create_task(api.post("/items", json=body)) for body in (DEVICE, bad, DEVICE)
        ]
        try:
            async with asyncio.timeout(10):
                while not any(t.done() for t in tasks):
                    count = await holder.scalar(
                        text(
                            "SELECT count(*) FROM pg_locks WHERE NOT granted "
                            "AND locktype='advisory' "
                            "AND :pid = ANY(pg_blocking_pids(pid))"
                        ),
                        {"pid": pid},
                    )
                    if count == 3:
                        break
                    await asyncio.sleep(0.01)
                assert not any(t.done() for t in tasks)
                assert (await _get(api, SETTINGS))["asset_tag_next"] == 1
        finally:
            await holder.commit()
            first, refused, second = await asyncio.wait_for(asyncio.gather(*tasks), 10)
    _refused(refused, 404, "owner_id")
    assert first.status_code == second.status_code == 201
    assert {first.json()["asset_tag"], second.json()["asset_tag"]} == {"00001", "00002"}
    assert {t.tag for t in await _rows(AssetTag)} == {"00001", "00002"}
    assert len(await _rows(Item)) == 2
    assert (await _get(api, SETTINGS))["asset_tag_next"] == 3


@pytest.mark.parametrize(
    "step",
    [
        "items",
        "tenant_settings",
        "asset_tags",
        "events",
        "ownerships",
        "assignments",
        "placements",
        "audit_log",
    ],
)
async def test_failed_creation(api, step):
    place = await _create(api, "places")
    config = await _get(api, SETTINGS)
    before = await _rows(AuditLog)
    hit = []

    def fail(conn, cursor, statement, parameters, context, many):
        if statement.startswith((f"INSERT INTO {step} ", f"UPDATE {step} ")):
            hit.append(step)
            raise RuntimeError("injected after SQL")

    engine = get_engine().sync_engine
    event.listen(engine, "after_cursor_execute", fail)
    try:
        response = await api.post("/items", json={**DEVICE, "place_id": place["id"]})
    finally:
        event.remove(engine, "after_cursor_execute", fail)
    assert hit == [step] and response.status_code == 500
    for model in (Item, Assignment, Ownership, Event, AssetTag, Placement):
        assert not await _rows(model)
    assert {r.id for r in await _rows(AuditLog)} == {r.id for r in before}
    assert await _get(api, SETTINGS) == config
    assert (await _new(api))["asset_tag"] == "00001"


@pytest.mark.parametrize("table", ["assignments", "ownerships"])
async def test_s11_on_stage_change(api, table):
    item = await _new(api)
    async with session_scope() as s:
        await s.execute(text(f"DELETE FROM {table}"))
    field = "owner_id" if table == "ownerships" else "assignee_person_id"
    _refused(await api.patch("/items/" + item["id"], json={"stage": "ordered"}), 422, field, "S11")
    [stored] = await _rows(Item)
    assert stored.stage == "in_hand" and len(await _rows(Event)) == 3


async def test_people_and_places(api):
    owner = (await _create(api, "people"))["id"]
    place = (await _create(api, "places"))["id"]
    [actor] = [p for p in (await _get(api, "/people"))["items"] if p["membership_id"]]
    item = await _new(api, owner_id=owner, assignee_place_id=place)
    assert item["owner_id"] == owner and item["place_id"] is None
    assert item["assignee_place_id"] == place and item["assignee_person_id"] is None
    item = await _new(api, "assembly", owner_id=owner, assignee_person_id=actor["id"])
    assert item["owner_id"] == owner and item["assignee_person_id"] == actor["id"]
    _refused(
        await api.post(
            "/items", json={**DEVICE, "assignee_person_id": owner, "assignee_place_id": place}
        ),
        422,
        "assignee_place_id",
        "S11",
    )
    await _patch(api, "/people/" + owner, archived=True)
    await _patch(api, "/places/" + place, archived=True)
    for key, value in (
        ("owner_id", owner),
        ("assignee_person_id", owner),
        ("place_id", place),
        ("assignee_place_id", place),
    ):
        _refused(await api.post("/items", json={**DEVICE, key: value}), 404, key)
    assert (await _get(api, "/items/" + item["id"]))["owner_id"] == owner


async def test_placement_intervals(api):
    a, b = [(await _create(api, "places", name))["id"] for name in ("A", "B")]
    item = await _new(api, place_id=a, position="U1", occurred_at=EARLY, occurred_at_latest=LATE)
    path = "/items/" + item["id"]
    assert await _patch(api, path, place_id=a, position="U1") == item
    assert len(await _rows(Placement)) == 1
    _refused(await api.patch(path, json={"position": "U2"}), 422, "position")
    _refused(
        await api.patch(
            path,
            json={
                "place_id": b,
                "stage": "ordered",
                "occurred_at": "2018-01-01",
                "occurred_at_latest": "2019-12-31",
            },
        ),
        422,
        "occurred_at",
        "S14",
    )
    assert await _get(api, path) == item
    assert len(await _rows(Placement)) == 1
    updated = await _patch(
        api, path, place_id=b, occurred_at="2019-01-01", occurred_at_latest=EARLY
    )
    assert updated["place_id"] == b and updated["position"] is None
    [first] = await _rows(Placement, place_id=UUID(a))
    [second] = await _rows(Placement, place_id=UUID(b))
    assert first.closed_event_id == second.opened_event_id and second.closed_event_id is None
    [event] = await _rows(Event, id=first.closed_event_id)
    assert event.type == "placed"
    assert sorted(
        a.entity_type for a in await _rows(AuditLog, operation_id=event.operation_id)
    ) == ["events", "placements", "placements"]
    await _patch(api, path, place_id=a, occurred_at="2019-01-01")
    assert (await _patch(api, path, place_id=None, occurred_at=None))["place_id"] is None
    assert not await _rows(Placement, closed_event_id=None)


async def test_installed_place(api, admin):
    location = (await _create(api, "places"))["id"]
    host = await _new(api, place_id=location, position="U3")
    parent = host
    for _ in range(3):
        part = await _new(api, "part")
        async with session_scope() as s:
            opened = Event(
                tenant_id=admin.tenant_id,
                item_id=UUID(part["id"]),
                type="installed",
                operation_id=uuid4(),
            )
            s.add(opened)
            await s.flush()
            s.add(
                Installation(
                    tenant_id=admin.tenant_id,
                    item_id=opened.item_id,
                    item_form="part",
                    parent_item_id=UUID(parent["id"]),
                    parent_form=parent["form"],
                    opened_event_id=opened.id,
                )
            )
        parent = part
    path = "/items/" + part["id"]
    data = await _get(api, path)
    assert (data["root_id"], data["place_id"], data["position"]) == (host["id"], location, "U3")
    assert data["assignee_person_id"] == host["owner_id"]
    _refused(await api.patch(path, json={"place_id": location}), 422, "place_id", "S2")
    updated = await _patch(api, path, condition="failed", last_verified_on=EARLY)
    assert updated["place_id"] == location and updated["condition"] == "failed"
    changes = await _rows(Event, system_item_id=UUID(host["id"]))
    assert {e.type for e in changes} == {"verified", "condition_changed"}
    assert {e.item_id for e in changes} == {UUID(part["id"])}
    await _patch(api, "/items/" + host["id"], place_id=None)
    assert (await _get(api, path))["place_id"] is None
    assert not await _rows(Placement, closed_event_id=None)


async def test_tenant_links_and_sections(api):
    place = (await _create(api, "places"))["id"]
    person = (await _create(api, "people"))["id"]
    product = (await _create(api, "products"))["id"]
    category = await _create(api, "categories")
    item = await _new(api, asset_tag="Label")
    other = await second_tenant()
    principal, _ = await claim_principal(login_name="other", tenant_id=other)
    async with session_scope() as s:
        for key in ("devices", "other"):
            s.add(
                Section(
                    tenant_id=other,
                    key=key,
                    name=key,
                    system_features=key == "devices",
                    default_primary_assignee="person" if key == "devices" else "place",
                )
            )
    setattr(
        app.state,
        INJECTED_PRINCIPAL_ATTR,
        administrator(principal_id=principal, tenant_id=other, subject=str(uuid4())),
    )
    for key in ("Label", item["id"]):
        _refused(await api.get("/items/" + key), 404, "id")
        _refused(await api.patch("/items/" + key, json={"notes": "edit"}), 404, "id")
    for field, value in (
        ("owner_id", person),
        ("assignee_person_id", person),
        ("assignee_place_id", place),
        ("product_id", product),
        ("category_id", category["id"]),
        ("section_id", item["section_id"]),
        ("place_id", place),
    ):
        _refused(await api.post("/items", json={**DEVICE, field: value}), 404, field)
    _refused(
        await api.patch(
            SETTINGS,
            json={
                "asset_tag_next": 9,
                "section": {"section_id": item["section_id"], "asset_tags_in_use": True},
            },
        ),
        404,
        "section_id",
    )
    assert (await _get(api, SETTINGS))["asset_tag_next"] == 1
    second = await _new(api, asset_tag="label")
    assert second["owner_id"] != item["owner_id"] and await _get(api, "/items/Label") == second
    [section] = await _rows(Section, key="other")
    cat = await _post(api, "categories", name="Remote", section_id=str(section.id))
    _refused(
        await api.post("/items", json={**DEVICE, "category_id": cat["id"]}),
        422,
        "category_id",
        "section",
    )
    _refused(
        await api.patch("/items/label", json={"category_id": cat["id"]}),
        422,
        "category_id",
        "section",
    )
    _refused(
        await api.post("/items", json={**DEVICE, "section_id": str(section.id)}),
        422,
        "assignee_place_id",
        "S11",
    )
    room = await _create(api, "places")
    other_item = await _new(api, section_id=str(section.id), place_id=room["id"])
    assert other_item["assignee_place_id"] == room["id"]


async def test_item_pat(anon_client):
    token, cred = await mint_bearer()
    anon_client.headers["Authorization"] = "Bearer " + token
    item = await _new(anon_client)
    assert (await anon_client.patch(SETTINGS, json={"asset_tag_next": 42})).status_code == 403
    assert (await _get(anon_client, SETTINGS))["asset_tag_next"] == 2
    for row in await _rows(AuditLog):
        assert (row.source, row.credential_kind, row.credential_id) == ("api", "pat", cred.id)
    reader, _ = await mint_bearer([Scope.READ])
    anon_client.headers["Authorization"] = "Bearer " + reader
    assert await _get(anon_client, "/items/00001") == item
    assert (await anon_client.post("/items", json=DEVICE)).status_code == 403
    assert (await anon_client.patch("/items/00001", json={"notes": "text"})).status_code == 403


@pytest.mark.parametrize(
    "collection",
    ["items", "people", "parties", "places", "categories", "products", "product-slots"],
)
async def test_rename_needs_a_new_name(api, collection):
    if collection == "items":
        row = await _new(api, name="First")
    else:
        row = await _create(api, collection)
    path = f"/{collection}/{row['id']}"
    count = len(await _rows(AuditLog))
    for value in (None, "", " \t "):
        _refused(await api.patch(path, json={"rename": value}), 422, "rename", "blank")
    _refused(await api.patch(path, json={"rename": "Next", "name": "Also"}), 422, "rename")
    assert await _get(api, path) == row
    assert len(await _rows(AuditLog)) == count
    assert (await _patch(api, path, rename="  Next  "))["name"] == "Next"
    assert not await _rows(Correction)


@pytest.mark.parametrize("digits", [12, 1])
async def test_tag_sequence_avoids_uuids(api, digits):
    config = await _get(api, SETTINGS)
    [section] = config["sections"]
    prefix = "aaaaaaaa-aaaa-aaaa-aaaa-"
    # Either immediately or as the number grows, this would produce a UUID.
    refused = await api.patch(
        SETTINGS,
        json={
            "asset_tag_prefix": prefix,
            "asset_tag_digits": digits,
            "asset_tag_next": 1,
            "section": {**section, "asset_tags_in_use": False},
        },
    )
    _refused(refused, 422, "asset_tag_prefix", "UUID")
    assert await _get(api, SETTINGS) == config
    assert not await _rows(AuditLog)
    assert (await _new(api))["asset_tag"] == "00001"

    # A longer suffix is safe. Resetting just the counter would make it unsafe.
    long = 10**12
    saved = await _patch(api, SETTINGS, asset_tag_prefix=prefix, asset_tag_next=long)
    _refused(await api.patch(SETTINGS, json={"asset_tag_next": 1}), 422, "asset_tag_prefix")
    assert await _get(api, SETTINGS) == saved
    assert (await _new(api))["asset_tag"] == prefix + str(long)

    # The prefix can already contain part of the final group.
    saved = await _patch(
        api, SETTINGS, asset_tag_prefix=prefix + "A" * 10, asset_tag_digits=3, asset_tag_next=9
    )
    _refused(await api.patch(SETTINGS, json={"asset_tag_digits": 1}), 422, "asset_tag_prefix")
    assert await _get(api, SETTINGS) == saved
    assert (await _new(api))["asset_tag"] == prefix + "A" * 10 + "009"


@pytest.mark.parametrize("start,attempt", [(LATE, None), (LATE, EARLY)])
async def test_verification_cannot_go_back(api, start, attempt):
    item = await _new(api, last_verified_on=start)
    path = "/items/" + item["id"]
    count = len(await _rows(AuditLog))
    body = {"last_verified_on": attempt, "condition": "failed", "reason": SECRET}
    _refused(await api.patch(path, json=body), 422, "last_verified_on", "earlier")
    assert await _get(api, path) == item
    assert len(await _rows(AuditLog)) == count
    if start:
        assert await _patch(api, path, last_verified_on=start) == item
    later = "2024-06-01"
    updated = await _patch(api, path, last_verified_on=later, occurred_at=EARLY)
    assert (await _get(api, path))["last_verified_on"] == updated["last_verified_on"] == later
    events = await _rows(Event, type="verified")
    assert sorted(e.occurred_at.isoformat() for e in events) == (
        [start, later] if start else [later]
    )
    assert all(
        e.occurred_precision == "exact" and e.occurred_at == e.occurred_at_latest for e in events
    )
    assert not await _rows(Correction)


def _clock(monkeypatch, now):
    monkeypatch.setattr(operations, "_now", lambda: now)


# Every instant here falls on the UTC day 2024-03-10, except the next day's first.
_DAY, _NEXT = date(2024, 3, 10), date(2024, 3, 11)
_PLUS_14, _MINUS_12 = timezone(timedelta(hours=14)), timezone(timedelta(hours=-12))


# Each writer gets both a single day and a range starting on a valid day.
# The same request with a valid date must actually write the events under test.
@pytest.mark.parametrize("upper", [False, True], ids=["exact", "range"])
@pytest.mark.parametrize(
    "now",
    [datetime(2024, 3, 10, tzinfo=UTC), datetime(2024, 3, 10, 23, 59, 59, 999999, tzinfo=UTC)],
)
async def test_future_event_dates(api, monkeypatch, now, upper):
    _clock(monkeypatch, now)
    first = _DAY.isoformat()
    limit = _NEXT.isoformat()
    beyond = "2024-03-12"
    field = "occurred_at_latest" if upper else "occurred_at"
    bad = {"occurred_at": first, field: beyond} if upper else {field: beyond}
    good = {**bad, field: limit}
    place = (await _create(api, "places"))["id"]
    body = dict(**DEVICE, condition="working", place_id=place, notes=SECRET)
    before = await _history()
    _future_refused(await api.post("/items", json={**body, **bad}), field)
    assert await _history() == before and not await _rows(Item)

    await _post(api, "items", **body, **good)
    events = await _rows(Event)
    assert sorted(e.type for e in events) == [
        "assignment_changed",
        "condition_changed",
        "ownership_changed",
        "placed",
        "stage_changed",
    ]
    expected = (_DAY, _NEXT, "approximate") if upper else (_NEXT, _NEXT, "exact")
    assert all(
        (e.occurred_at, e.occurred_at_latest, e.occurred_precision) == expected for e in events
    )


@pytest.mark.parametrize("upper", [False, True], ids=["exact", "range"])
@pytest.mark.parametrize(
    "change,kind",
    [
        ({"stage": "in_service"}, "stage_changed"),
        ({"condition": "failed"}, "condition_changed"),
        ({"place_id": None}, "placed"),
    ],
)
async def test_future_edit_dates(api, monkeypatch, change, kind, upper):
    _clock(monkeypatch, datetime(2024, 3, 10, tzinfo=UTC))
    place = (await _create(api, "places"))["id"]
    item = await _new(api, condition="working", place_id=place)
    path = "/items/" + item["id"]
    field = "occurred_at_latest" if upper else "occurred_at"
    before = await _history()
    body = {**change, field: "2024-03-12"}
    if upper:
        body["occurred_at"] = EARLY
    _future_refused(await api.patch(path, json=body), field)
    assert await _history() == before and await _get(api, path) == item
    body[field] = _NEXT.isoformat()
    await _patch(api, path, **body)
    [event] = [e for e in await _rows(Event) if e.id not in before[0]]
    assert (event.type, event.occurred_at_latest) == (kind, _NEXT)


async def _history():
    # Read in fresh sessions. An amendment could change an existing event without adding one.
    return (
        {
            e.id: (e.occurred_at, e.occurred_at_latest, e.occurred_precision)
            for e in await _rows(Event)
        },
        {a.id for a in await _rows(AuditLog)},
    )


def _future_refused(response, field):
    _refused(response, 422, field)
    assert response.json()["detail"] == f"{field} cannot be later than tomorrow in UTC."


async def test_event_date_controls(api, monkeypatch):
    _clock(monkeypatch, datetime(2024, 3, 10, tzinfo=UTC))
    # Editable facts are independent, even beside an unknown occurrence.
    future = "2999-01-01"
    item = await _new(
        api,
        occurred_at=None,
        occurred_at_latest=None,
        manufactured_on=future,
        original_purchase_on=EARLY,
        original_purchase_on_latest=future,
    )
    assert item["manufactured_on"] == item["original_purchase_on_latest"] == future
    assert all(e.occurred_precision == "unknown" for e in await _rows(Event))
    today = _DAY.isoformat()
    await _patch(
        api,
        "/items/" + item["id"],
        condition="working",
        occurred_at=today,
        occurred_at_latest=today,
    )
    [event] = await _rows(Event, type="condition_changed")
    assert (event.occurred_at, event.occurred_at_latest, event.occurred_precision) == (
        _DAY,
        _DAY,
        "exact",
    )


@pytest.mark.parametrize("action", ["install", "move", "remove", "opened_at", "closed_at"])
@pytest.mark.parametrize("upper", [False, True], ids=["exact", "range"])
async def test_future_containment_dates(api, monkeypatch, action, upper):
    _clock(monkeypatch, datetime(2024, 3, 10, tzinfo=UTC))
    part = (await _new(api, "part"))["id"]
    path = f"/items/{part}/"
    parent = (await _new(api))["id"]
    if action != "install":
        stay = await _post(api, f"items/{part}/install", parent_item_id=parent)
    if action == "closed_at":
        await _post(api, f"items/{part}/remove")

    if action in ("opened_at", "closed_at"):
        key = action
        send, path, body = api.patch, "/installations/" + stay["id"], {"reason": SECRET}
        if action == "closed_at":
            body["opened_at"] = EARLY
    else:
        key = "occurred_at"
        send, path = api.post, path + action
        if action == "remove":
            body = {"stage": "in_service", "place_id": (await _create(api, "places"))["id"]}
        else:
            body = {"parent_item_id": parent if action == "install" else (await _new(api))["id"]}
    field = key + "_latest" if upper else key
    before = await _history()
    if upper:
        body[key] = EARLY
    _future_refused(await send(path, json={**body, field: "2024-03-12"}), field)
    assert await _history() == before and not await _rows(Correction)
    result = await send(path, json={**body, field: _NEXT.isoformat()})
    assert result.status_code == (201 if key == "occurred_at" else 200), result.text
    bound = "closed_at" if action in ("remove", "closed_at") else "opened_at"
    assert result.json()[bound + "_latest"] == _NEXT.isoformat()


@pytest.mark.parametrize("append", [False, True])
@pytest.mark.parametrize("upper", [False, True], ids=["exact", "range"])
async def test_future_receipt_item_dates(api, monkeypatch, append, upper):
    _clock(monkeypatch, datetime(2024, 3, 10, tzinfo=UTC))
    header = dict(
        kind="purchase", currency="AUD", acquired_on=EARLY, acquired_on_latest="2999-01-01"
    )
    field = "occurred_at_latest" if upper else "occurred_at"
    new = {**DEVICE, field: "2024-03-12"}
    if upper:
        new["occurred_at"] = EARLY
    lines = [dict(kind="item", shares=[dict(new_item=DEVICE), dict(new_item=new)])]
    if append:
        receipt = await _post(api, "acquisitions", **header, lines=[dict(kind="coverage")])
        send, path, body = api.patch, "/acquisitions/" + receipt["id"], dict(add_lines=lines)
    else:
        send, path, body = api.post, "/acquisitions", dict(**header, lines=lines)
    before = await _history()
    _future_refused(await send(path, json=body), field)
    assert await _history() == before and not await _rows(Item)
    if append:
        assert await _get(api, path) == receipt
    else:
        assert not (await _get(api, path))["items"]
    new[field] = _NEXT.isoformat()
    response = await send(path, json=body)
    assert response.status_code == (200 if append else 201), response.text
    assert response.json()["acquired_on_latest"] == "2999-01-01"
    assert len(await _rows(Event, occurred_at_latest=_NEXT)) == 3


@pytest.mark.parametrize(
    "now,today",
    [
        (datetime(2024, 3, 10, tzinfo=UTC), _DAY),
        (datetime(2024, 3, 10, 23, 59, 59, 999999, tzinfo=UTC), _DAY),
        (datetime(2024, 3, 11, tzinfo=UTC), _NEXT),
        (datetime(2024, 3, 11, 13, 59, 59, 999999, tzinfo=_PLUS_14), _DAY),
        (datetime(2024, 3, 9, 12, tzinfo=_MINUS_12), _DAY),
    ],
)
async def test_verification_cannot_be_in_the_future(api, monkeypatch, now, today):
    _clock(monkeypatch, now)
    tomorrow, beyond = today + timedelta(days=1), today + timedelta(days=2)
    for day in (beyond, date(2999, 12, 31)):
        body = {**DEVICE, "last_verified_on": day.isoformat(), "notes": SECRET}
        _refused(await api.post("/items", json=body), 422, "last_verified_on", "later")
    assert not await _rows(Item) and not await _rows(AuditLog)
    item = await _new(api, last_verified_on=today.isoformat())
    assert (await _new(api, last_verified_on=tomorrow.isoformat()))["last_verified_on"] == (
        tomorrow.isoformat()
    )
    path = "/items/" + item["id"]
    count = len(await _rows(AuditLog))
    for day in (beyond, date(2999, 1, 1)):
        body = {"last_verified_on": day.isoformat(), "condition": "failed"}
        _refused(await api.patch(path, json=body), 422, "last_verified_on", "later")
    assert await _get(api, path) == item
    assert len(await _rows(AuditLog)) == count
    updated = await _patch(api, path, last_verified_on=tomorrow.isoformat())
    assert updated["last_verified_on"] == tomorrow.isoformat()
    assert sorted(e.occurred_at for e in await _rows(Event, type="verified")) == [
        today,
        tomorrow,
        tomorrow,
    ]

    # The stored day stands once the clock is behind it: repeating it claims nothing.
    _clock(monkeypatch, now - timedelta(days=5))
    count = len(await _rows(AuditLog))
    assert await _patch(api, path, last_verified_on=tomorrow.isoformat()) == updated
    assert len(await _rows(AuditLog)) == count
    assert len(await _rows(Event, type="verified")) == 3


@pytest.mark.parametrize("beside", [{}, {"notes": "Checked the label"}])
async def test_null_verification_on_an_item_never_verified(api, beside):
    item = await _new(api)
    path = "/items/" + item["id"]
    count = len(await _rows(AuditLog))
    updated = await _patch(api, path, last_verified_on=None, **beside)
    assert updated == {**item, **beside, "updated_at": updated["updated_at"]}
    assert await _get(api, path) == updated and updated["last_verified_on"] is None
    assert not await _rows(Event, type="verified")
    assert len(await _rows(AuditLog)) == count + len(beside)
    if not beside:
        assert updated == item


async def test_initial_unknown_is_not_an_observation(api):
    item = await _new(api, condition="unknown")
    path = "/items/" + item["id"]
    assert len(await _rows(Event, type="stage_changed")) == 1
    assert not await _rows(Event, type="condition_changed")
    await _patch(api, path, condition="working")
    await _patch(api, path, condition="unknown")
    assert {
        (e.from_condition, e.to_condition) for e in await _rows(Event, type="condition_changed")
    } == {("unknown", "working"), ("working", "unknown")}


@pytest.mark.parametrize("enabled", [True, False])
async def test_own_tag_case(api, enabled):
    item = await _new(api, asset_tag="LAB1")
    if not enabled:
        await _patch(api, SETTINGS, asset_tags_systems=False)
    count = len(await _rows(AuditLog))
    assert await _patch(api, "/items/lab1", asset_tag="lab1") == item
    assert await _get(api, "/items/Lab1") == item
    [tag] = await _rows(AssetTag)
    assert tag.tag == "LAB1" and tag.state == "assigned"
    assert len(await _rows(AuditLog)) == count and not await _rows(Correction)
    edited = await _patch(api, "/items/LAB1", asset_tag="Lab1", notes="keep this change")
    assert edited["asset_tag"] == "LAB1" and edited["notes"] == "keep this change"
    assert len(await _rows(AuditLog, entity_id=tag.id)) == 1


@pytest.mark.parametrize("target", ["create", "edit", "settings"])
async def test_printable_ascii(api, target):
    item = await _new(api, asset_tag="A", name="Café", notes="測試")
    config = await _get(api, SETTINGS)
    field = "asset_tag_prefix" if target == "settings" else "asset_tag"
    count = len(await _rows(AuditLog))
    for invalid in ("é", "е", "\u0301", "\u200b", "\xa0", "\t", "\n", "\x1f", "\x7f"):
        for value in (invalid + SECRET, SECRET + invalid):
            if target == "create":
                response = await api.post("/items", json={**DEVICE, field: value})
            else:
                response = await api.patch(
                    SETTINGS if target == "settings" else "/items/A", json={field: value}
                )
            _refused(response, 422, field, "printable ASCII")
    assert await _get(api, SETTINGS) == config
    assert await _get(api, "/items/A") == item
    assert len(await _rows(AuditLog)) == count and len(await _rows(Item)) == 1
    assert item["name"] == "Café" and item["notes"] == "測試"


async def test_tag_spaces_and_overrides(api):
    [section] = (await _get(api, SETTINGS))["sections"]
    override = {**section, "asset_tags_in_use": True}
    category = await _post(api, "categories", name="Tags", asset_tags_in_use=True)
    for path, data in (
        (SETTINGS, {"section": {**override, "asset_tag_prefix": "é"}}),
        ("/categories/" + category["id"], {"asset_tag_prefix": "é"}),
    ):
        response = await api.patch(path, json=data)
        assert response.status_code == 422 and response.json()["code"] == "request.validation"
        assert "asset_tag_prefix" in response.text and "é" not in response.text
    config = await _patch(api, SETTINGS, section=override, asset_tag_prefix=" ~ A ")
    assert config["asset_tag_prefix"] == "~ A"
    assert (await _new(api, "part"))["asset_tag"] == "~ A00001"
    await _patch(api, SETTINGS, section={**section, "asset_tags_in_use": False})
    item = await _new(api, "part", category_id=category["id"], asset_tag=" A ~ ")
    assert item["asset_tag"] == "A ~" and await _get(api, "/items/A%20~") == item
    assert (await _patch(api, "/items/A%20~", asset_tag=" ~ ~ "))["asset_tag"] == "~ ~"


async def test_non_ascii_reference_is_missing(api):
    item = await _new(api, asset_tag="OLD")
    await _patch(api, "/items/OLD", asset_tag="other")
    # Simulate an earlier writer. Both spellings must be unreachable, even on a hit.
    async with session_scope() as s:
        await s.execute(text("UPDATE asset_tags SET tag='Café-1' WHERE state='retired'"))
    for method in (api.get, api.patch):
        kwargs = {} if method == api.get else {"json": {"notes": "edit"}}
        missing = await method("/items/not-found", **kwargs)
        _refused(missing, 404, "id")
        for label in ("Café-1", "Cafe\u0301-1"):
            response = await method("/items/" + label, **kwargs)
            assert response.status_code == 404 and response.json() == missing.json()
    _refused(
        await api.post("/items", json={**DEVICE, "asset_tag": "Cafe\u0301-1"}), 422, "asset_tag"
    )
    assert len(await _rows(Item)) == 1 and (await _get(api, "/items/other"))["id"] == item["id"]


@pytest.mark.parametrize("override", ["section", "category"])
async def test_composed_tag_is_checked(api, override):
    body = dict(form="part", stage="in_hand")
    if override == "section":
        [section] = (await _get(api, SETTINGS))["sections"]
        await _patch(api, SETTINGS, section={**section, "asset_tags_in_use": True})
    else:
        category = await _post(api, "categories", name="Tags", asset_tags_in_use=True)
        body["category_id"] = category["id"]
    async with session_scope() as s:
        await s.execute(text("UPDATE tenant_settings SET asset_tag_prefix='Café'"))
    _refused(await api.post("/items", json=body), 422, "asset_tag", "printable ASCII")
    assert not await _rows(Item) and not await _rows(AssetTag)
    assert (await _get(api, SETTINGS))["asset_tag_next"] == 1
