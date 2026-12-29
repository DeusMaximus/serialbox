"""The REST writers and readers of reference records (#258), against real tenants."""

import asyncio
import json
import re
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from sqlalchemy import event, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import Scope, administrator, registry
from app.auth.resolver import INJECTED_PRINCIPAL_ATTR
from app.db import get_engine, get_sessionmaker, session_scope
from app.main import app
from app.models import (
    AuditLog,
    Correction,
    Event,
    Place,
    ProductFieldValue,
    Section,
    Session,
)
from app.services import audit_log
from app.services.write_gate import acquire_write_gate
from tests.conftest import claim_principal, mint_bearer, second_tenant
from tests.db_rows import Rows, database
from tests.test_auth_tokens import _claim

pytestmark = pytest.mark.anyio
COLLECTIONS = ("people", "places", "parties", "categories", "products", "product-slots")
SECRET = "placeholder-private-input"


async def _post(client, collection, **data):
    reply = await client.post("/" + collection, json=data)
    assert reply.status_code == 201, reply.text
    assert "tenant_id" not in reply.text
    return reply.json()


async def _create(client, collection, name="First"):
    extra = {}
    if collection == "places":
        extra["kind"] = "room"
    if collection == "product-slots":
        extra["product_id"] = (await _post(client, "products", name="Host model"))["id"]
    return await _post(client, collection, name=name, **extra)


async def _get(client, path):
    response = await client.get(path)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    assert "tenant_id" not in response.text
    return response.json()


async def _patch(client, path, **data):
    response = await client.patch(path, json=data)
    assert response.status_code == 200, response.text
    assert "tenant_id" not in response.text
    return response.json()


def _refused(response, status, field, invariant=None):
    assert response.status_code == status, response.text
    body = response.json()
    assert (
        body["code"]
        == {422: "record.invalid", 409: "record.conflict", 404: "record.missing"}[status]
    )
    assert body["params"] == {"field": field}
    if invariant:
        assert invariant in body["detail"]
    assert SECRET not in response.text


async def _rows(model, **where):
    async with get_sessionmaker()() as session:
        return list(await session.scalars(select(model).filter_by(**where)))


async def _image(table, key):
    # All stored columns, independently of the writer's image function.
    async with get_sessionmaker()() as session:
        row = (
            (await session.execute(text(f"SELECT * FROM {table} WHERE id=:id"), {"id": UUID(key)}))
            .mappings()
            .one()
        )
    return {
        k: v.isoformat()
        if isinstance(v, date | datetime)
        else str(v)
        if isinstance(v, UUID | Decimal)
        else v
        for k, v in row.items()
    }


@pytest.mark.parametrize("collection", COLLECTIONS)
@pytest.mark.parametrize("source", ["ui", "api"])
async def test_lifecycle_and_images(anon_client, collection, source):
    client = anon_client
    if source == "ui":
        csrf = await _claim(client)
        client.headers.update({"Origin": "http://test", "X-CSRF-Token": csrf})
        [credential] = await _rows(Session)
    else:
        raw, credential = await mint_bearer()
        client.headers["Authorization"] = f"Bearer {raw}"
    table = collection.replace("-", "_")
    row = await _create(client, collection, name="  First  ")
    key = row["id"]
    path = f"/{collection}/{key}"
    assert row["name"] == "First" and row["archived_at"] is None
    assert await _get(client, path) == row
    assert row in (await _get(client, "/" + collection))["items"]
    images = [await _image(table, key)]
    for extra in ({}, {"reason": None}, {"reason": ""}, {"reason": "  "}):
        _refused(await client.patch(path, json={"name": SECRET, **extra}), 422, "reason")
    assert await _get(client, path) == row
    corrected = await _patch(client, path, name="Fixed", reason="  Typo  ")
    assert corrected["name"] == "Fixed"
    images.append(await _image(table, key))
    renamed = await _patch(client, path, rename="New name")
    assert renamed["name"] == "New name"
    images.append(await _image(table, key))
    archived = await _patch(client, path, archived=True)
    assert archived["archived_at"] is not None
    images.append(await _image(table, key))
    assert await _get(client, path) == archived
    assert archived not in (await _get(client, "/" + collection))["items"]
    assert archived in (await _get(client, "/" + collection + "?include_archived=true"))["items"]
    assert (await client.delete(path)).status_code == 405
    assert await _patch(client, path, archived=True) == archived
    restored = await _patch(client, path, archived=False)
    assert restored["archived_at"] is None
    images.append(await _image(table, key))
    assert await _get(client, path) == restored

    [correction] = await _rows(Correction)
    assert (correction.entity_type, correction.entity_id, correction.kind, correction.reason) == (
        table,
        UUID(key),
        "amended",
        "Typo",
    )
    assert (correction.before, correction.after) == tuple(images[:2])
    assert correction.item_id is None
    assert await _rows(Event) == []
    [audit] = await _rows(AuditLog, entity_type="corrections")
    assert audit.entity_id == correction.id
    assert audit.operation_id == correction.operation_id
    assert audit.action == "create" and audit.before is None
    assert audit.after == await _image("corrections", str(correction.id))
    log = await _rows(AuditLog, entity_id=UUID(key))
    assert len(log) == len(images) == len({r.operation_id for r in log})
    for i, image in enumerate(images):
        [entry] = [r for r in log if r.after == image]
        assert entry.entity_type == table
        assert entry.action == ("update" if i else "create")
        assert entry.before == (images[i - 1] if i else None)
        assert (entry.operation_id == correction.operation_id) == (i == 1)
    for entry in [*log, audit]:
        assert str(entry.tenant_id) == images[0]["tenant_id"]
        assert entry.source == source and entry.principal_id == credential.principal_id
        assert entry.credential_id == credential.id
        assert entry.credential_kind == ("session" if source == "ui" else "pat")
        assert entry.changeset_id is None
        assert "New name" not in entry.summary


@pytest.fixture
async def writer(http_client, admin):
    setattr(
        app.state,
        INJECTED_PRINCIPAL_ATTR,
        administrator(
            principal_id=admin.principal_id, tenant_id=admin.tenant_id, subject=str(uuid4())
        ),
    )
    return http_client


async def test_membership_archive_and_unlink(writer):
    [person] = (await _get(writer, "/people"))["items"]
    assert person["membership_id"]
    path = "/people/" + person["id"]
    for field, value in [("archived", True), ("membership_id", None)]:
        response = await writer.patch(path, json={field: value, "notes": SECRET})
        _refused(response, 409, field, "S12")
        assert await _get(writer, path) == person
    assert await _rows(AuditLog) == []
    assert (await _patch(writer, path, rename="New display"))["membership_id"] == person[
        "membership_id"
    ]


async def test_place_loop(writer):
    parent = None
    places = []
    for kind in ("site", "room", "rack", "shelf"):
        parent = (await _post(writer, "places", name=kind, kind=kind, parent_id=parent))["id"]
        places.append(parent)
    root, middle, _, last = places
    await _patch(writer, "/places/" + middle, archived=True)
    for candidate in (root, last):
        _refused(
            await writer.patch("/places/" + root, json={"parent_id": candidate}),
            422,
            "parent_id",
            "S13",
        )
    assert (await _get(writer, "/places/" + root))["parent_id"] is None
    await _patch(writer, "/places/" + last, parent_id=None)
    assert (await _patch(writer, "/places/" + root, parent_id=last))["parent_id"] == last


async def test_place_move_waits_then_checks_the_committed_tree(writer):
    first, second = [await _create(writer, "places", name) for name in ("one", "two")]
    async with session_scope() as holder:
        await acquire_write_gate(holder)
        pid = await holder.scalar(text("select pg_backend_pid()"))
        task = asyncio.create_task(
            writer.patch("/places/" + first["id"], json={"parent_id": second["id"]})
        )
        try:
            async with asyncio.timeout(8):
                while not task.done():
                    if await holder.scalar(
                        text(
                            "SELECT EXISTS (SELECT FROM pg_locks WHERE NOT granted "
                            "AND :pid = ANY(pg_blocking_pids(pid)))"
                        ),
                        {"pid": pid},
                    ):
                        break
                    await asyncio.sleep(0.01)
            assert not task.done()
            await asyncio.wait_for(_get(writer, "/places"), timeout=3)
            row = await holder.get(Place, UUID(second["id"]))
            row.parent_id = UUID(first["id"])
            await holder.commit()
        finally:
            await holder.rollback()
            reply = await asyncio.wait_for(task, timeout=5)
    _refused(reply, 422, "parent_id", "S13")


async def _field(client, kind, **extra):
    field = await _post(
        client,
        "product-fields",
        key=kind,
        label=kind,
        description="Description",
        data_type=kind,
        **extra,
    )
    assert field in (await _get(client, "/product-fields"))["items"]
    return field["id"]


async def test_select_and_atomic_rollback(writer):
    field = await _field(writer, "select", options=[" A ", "B"])
    good = {"field_id": field, "value_text": "A"}
    bad = {**good, "value_text": SECRET}
    _refused(
        await writer.post("/products", json={"name": "bad", "specifications": [bad]}),
        422,
        "value_text",
        "S15",
    )
    assert (await _get(writer, "/products"))["items"] == []
    product = await _post(writer, "products", name="Model", specifications=[good])
    path = "/products/" + product["id"]
    assert product["specifications"][0]["value_text"] == "A"
    _refused(
        await writer.patch(
            path, json={"name": "Changed", "reason": "Typo", "specifications": [bad]}
        ),
        422,
        "value_text",
        "S15",
    )
    assert await _get(writer, path) == product
    assert await _rows(Correction) == []
    assert len(await _rows(AuditLog)) == 3
    changed = await _patch(writer, path, specifications=[{**good, "value_text": "B"}])
    assert changed["specifications"][0]["value_text"] == "B"
    [stored] = await _rows(ProductFieldValue)
    assert stored.value_text == "B"
    logs = await _rows(AuditLog, entity_id=stored.id)
    assert len(logs) == 2
    [edit] = [r for r in logs if r.action == "update"]
    assert edit.before["value_text"] == "A" and edit.after["value_text"] == "B"


async def test_specification_types(writer):
    specs = [
        {"field_id": await _field(writer, "text"), "value_text": "Interface"},
        {"field_id": await _field(writer, "yes_no"), "value_bool": False},
        {
            "field_id": await _field(writer, "number", unit="GB"),
            "value_number": "0",
            "value_unit": "TB",
        },
        {"field_id": await _field(writer, "date"), "value_date": "2024-02-29"},
    ]
    product = await _post(writer, "products", name="Model", specifications=specs)
    assert (await _get(writer, "/products"))["items"] == [product]
    for spec in specs:
        assert any(spec.items() <= stored.items() for stored in product["specifications"])
    [entry] = await _rows(AuditLog, entity_type="products")
    assert len(await _rows(AuditLog, entity_type="fields")) == 4
    assert len(await _rows(AuditLog, operation_id=entry.operation_id)) == 5
    for row in await _rows(ProductFieldValue):
        [audit] = await _rows(AuditLog, entity_id=row.id)
        assert audit.after == await _image("product_field_values", str(row.id))
    path = "/products/" + product["id"]
    for wrong in [
        [specs[0], specs[0]],
        [{**specs[0], "value_bool": False}],
        [{"field_id": specs[0]["field_id"], "value_date": "2026-01-01"}],
        [{**specs[0], "value_unit": "TB"}],
        [{**specs[0], "value_text": " "}],
        [{**specs[-1], "value_date": "2023-02-29"}],
        [{**specs[2], "value_number": "1e999999"}],
    ]:
        assert (await writer.patch(path, json={"specifications": wrong})).status_code == 422
    assert await _get(writer, path) == product


async def test_two_tenants(writer, admin):
    records = {name: await _create(writer, name) for name in COLLECTIONS}
    field = await _field(writer, "text")
    other = await second_tenant()
    principal, _ = await claim_principal(tenant_id=other, login_name="second")
    async with session_scope() as s:
        s.add(
            Section(
                tenant_id=other,
                key="devices",
                name="Devices",
                system_features=True,
                default_primary_assignee="person",
            )
        )
    setattr(
        app.state,
        INJECTED_PRINCIPAL_ATTR,
        administrator(principal_id=principal, tenant_id=other, subject=str(uuid4())),
    )
    for name, row in records.items():
        path = f"/{name}/{row['id']}"
        _refused(await writer.get(path), 404, "id")
        _refused(await writer.patch(path, json={"rename": "new"}), 404, "id")
        for query in ("", "?include_archived=true"):
            assert row["id"] not in json.dumps(await _get(writer, "/" + name + query))
        await _create(writer, name)
    assert (await _get(writer, "/product-fields"))["items"] == []
    for collection, key, value in [
        ("places", "parent_id", records["places"]["id"]),
        ("categories", "section_id", records["categories"]["section_id"]),
        ("products", "manufacturer_party_id", records["parties"]["id"]),
        ("products", "default_category_id", records["categories"]["id"]),
        ("product-slots", "product_id", records["products"]["id"]),
        ("products", "specifications", [{"field_id": field, "value_text": "x"}]),
    ]:
        data = {"name": "Another", key: value}
        if collection == "places":
            data["kind"] = "rack"
        _refused(
            await writer.post("/" + collection, json=data),
            404,
            "field_id" if key == "specifications" else key,
        )
    _refused(
        await writer.get("/product-slots?product_id=" + records["products"]["id"]),
        404,
        "product_id",
    )
    assert len(await _rows(AuditLog, tenant_id=admin.tenant_id)) == 8


def _read_and_write_routes(application):
    index = registry.build_route_index(application)
    return {
        (method, route.path): route.tags
        for route in index.routes
        if index.policy_for(route.endpoint).family in (4, 5) or route.path == "/asset-tag-settings"
        for method in route.methods
    }


async def test_walk_includes_another_collection_tag(monkeypatch):
    probe = FastAPI(openapi_url=None)
    monkeypatch.setattr(registry, "_COLLECTION_TAGS", registry._COLLECTION_TAGS | {"another"})

    @probe.get("/another", tags=["another"])
    async def read():
        pass

    @probe.post("/another", tags=["another"])
    async def write():
        pass

    assert set(_read_and_write_routes(probe)) == {("GET", "/another"), ("POST", "/another")}


async def test_every_registered_inventory_read_is_scoped_and_writes_take_the_gate_first(
    writer, monkeypatch
):
    routes = _read_and_write_routes(app)
    # These two family-4 reads describe the instance. Neither reads inventory.
    instance = {("GET", "/meta"), ("GET", "/settings")}
    assert {
        tag
        for key, tags in routes.items()
        if key not in instance and key != ("PATCH", "/asset-tag-settings")
        for tag in tags
    } == (registry._COLLECTION_TAGS)
    from app.services import visibility

    original = visibility.visible

    def mark(principal, model):
        return original(principal, model).execution_options(visible_table=model.__tablename__)

    monkeypatch.setattr(visibility, "visible", mark)
    statements = []

    def observe(conn, cursor, statement, parameters, context, many):
        statements.append((statement.strip(), context.execution_options.get("visible_table")))

    engine = get_engine().sync_engine
    event.listen(engine, "before_cursor_execute", observe)
    seen = set()
    try:

        async def drive(method, path, body=None, **keys):
            assert (method, path) in routes
            seen.add((method, path))
            statements.clear()
            reply = await writer.request(method, path.format(**keys), json=body)
            assert reply.status_code == (201 if method == "POST" else 200), reply.text
            reads = []
            for sql, mark in statements:
                assert not re.search(r"(UPDATE|DELETE FROM) (audit_log|corrections)\b", sql)
                if sql.startswith(("SELECT", "WITH")) and "pg_advisory_xact_lock" not in sql:
                    if (method, path) == ("GET", "/settings"):
                        assert "FROM instance_settings" in sql, sql
                    else:
                        assert mark and f"FROM {mark}" in sql, sql
                    reads.append(mark)
            if (method, path) == ("GET", "/meta"):
                assert not reads
            else:
                assert reads
            locks = [i for i, (sql, _) in enumerate(statements) if "pg_advisory_xact_lock" in sql]
            assert locks == ([] if method == "GET" else [0])
            return reply.json()

        for method, path in sorted(instance):
            await drive(method, path)
        field = await drive(
            "POST",
            "/product-fields",
            dict(key="k", label="label", description="d", data_type="text"),
        )
        await drive("GET", "/product-fields")
        ids = {}
        for name in COLLECTIONS:
            path = "/" + name
            data = {"name": name}
            if name == "places":
                data["kind"] = "site"
            if name == "products":
                data.update(
                    manufacturer_party_id=ids["parties"],
                    default_category_id=ids["categories"],
                    specifications=[dict(field_id=field["id"], value_text="v")],
                )
            if name == "product-slots":
                data["product_id"] = ids["products"]
            row = await drive("POST", path, data)
            ids[name] = row["id"]
            await drive("GET", path)
            detail = path + "/{record_id}"
            await drive("GET", detail, record_id=row["id"])
            await drive("PATCH", detail, dict(name="Fixed", reason="Typo"), record_id=row["id"])
        config = await drive("GET", "/asset-tag-settings")
        await drive(
            "PATCH",
            "/asset-tag-settings",
            dict(
                asset_tag_prefix="LAB",
                section=dict(
                    section_id=config["sections"][0]["section_id"], asset_tags_in_use=True
                ),
            ),
        )
        item = await drive(
            "POST",
            "/items",
            dict(
                form="device", stage="ordered", product_id=ids["products"], place_id=ids["places"]
            ),
        )
        await drive("GET", "/items")
        await drive("GET", "/item-counts")
        await drive("GET", "/items/{record_id}", record_id=item["asset_tag"])
        await drive(
            "PATCH",
            "/items/{record_id}",
            dict(stage="in_hand", asset_tag="Label", place_id=None),
            record_id=item["asset_tag"],
        )

        # Containment (#260)
        part = await drive("POST", "/items", dict(form="part", stage="in_hand"))
        path = "/items/{record_id}/"
        [slot] = await drive("GET", path + "slots", record_id=item["id"])
        target = dict(parent_item_id="Label", occurred_at="2026-02-01")
        stay = await drive("POST", path + "install", target, record_id=part["id"])
        await drive("GET", path + "tree", record_id="Label")
        await drive(
            "PATCH",
            "/installations/{record_id}",
            dict(opened_at="2026-01-01", reason="Receipt"),
            record_id=stay["id"],
        )
        await drive("POST", path + "move", dict(target, slot_id=slot["id"]), record_id=part["id"])
        await drive("POST", path + "remove", dict(place_id=ids["places"]), record_id=part["id"])
        # An item's history (#264): every read scoped, the related records too.
        history = await drive("GET", path + "events", record_id="Label")
        assert {row["type"] for row in history["items"]} >= {"installed", "moved", "removed"}

        # Acquisitions (#261)
        receipt = await drive(
            "POST",
            "/acquisitions",
            dict(
                kind="purchase",
                currency="USD",
                seller_party_id=ids["parties"],
                lines=[dict(kind="item", amount="2", shares=[dict(item_id="Label")])],
            ),
        )
        await drive("GET", "/acquisitions")
        assert await drive("GET", "/tenant-settings") == dict(
            reference_currency="AUD", supported=True
        )
        await drive("GET", "/acquisitions/{record_id}", record_id=receipt["id"])
        await drive(
            "PATCH",
            "/acquisitions/{record_id}",
            dict(
                reason="Price",
                lines=[
                    dict(
                        id=receipt["lines"][0]["id"],
                        amount="3",
                        shares=[dict(id=receipt["lines"][0]["shares"][0]["id"], allocated="3")],
                    )
                ],
            ),
            record_id=receipt["id"],
        )
    finally:
        event.remove(engine, "before_cursor_execute", observe)
    assert seen == routes.keys()


async def test_paging_and_archived_names(writer):
    for name in ("Zulu", "alpha", "Beta"):
        await _create(writer, "parties", name)
    first = await _get(writer, "/parties?limit=2")
    assert [row["name"] for row in first["items"]] == ["alpha", "Beta"]
    assert (first["offset"], first["limit"], first["has_more"]) == (0, 2, True)
    last = await _get(writer, "/parties?limit=2&offset=2")
    assert [row["name"] for row in last["items"]] == ["Zulu"] and not last["has_more"]
    for query in (
        "limit=0",
        "limit=101",
        "offset=-1",
        "offset=2147483648",
        "include_archived=maybe",
    ):
        assert (await writer.get("/parties?" + query)).status_code == 422
    party = last["items"][0]["id"]
    product = await _post(writer, "products", name="Model", manufacturer_party_id=party)
    archived = await _patch(writer, "/parties/" + party, archived=True)
    page = await _get(writer, "/parties?limit=2")
    assert page["items"] == first["items"] and not page["has_more"]
    assert (await _get(writer, "/parties?limit=2&offset=2&include_archived=true"))["items"] == [
        archived
    ]
    _refused(await writer.post("/parties", json={"name": " zULU "}), 409, "name")
    _refused(
        await writer.post("/products", json={"name": "Another", "manufacturer_party_id": party}),
        404,
        "manufacturer_party_id",
    )
    assert (await _patch(writer, "/products/" + product["id"], notes="ok"))[
        "manufacturer_party_id"
    ] == party


@pytest.mark.parametrize("field", ["model_number", "manufacturer_party_id", "slot_type"])
async def test_identity_fields_and_preferences(writer, field):
    model = await _create(writer, "products")
    path = "/products/" + model["id"]
    first, second = "M1", "M2"
    if field == "manufacturer_party_id":
        first = (await _create(writer, "parties", "Maker A"))["id"]
        second = (await _create(writer, "parties", "Maker B"))["id"]
    if field == "slot_type":
        slot = await _post(writer, "product-slots", product_id=model["id"], name="Port")
        path = "/product-slots/" + slot["id"]
        first, second = "socket", "bay"

    original = await _get(writer, path)
    key = UUID(original["id"])
    assert original[field] is None
    filled = await _patch(writer, path, **{field: first})
    assert filled[field] == first
    assert await _patch(writer, path, **{field: first}) == filled
    assert not await _rows(Correction)
    [entry] = await _rows(AuditLog, entity_id=key, action="update")
    assert entry.before[field] is None and entry.after[field] == first

    for previous, value in ((first, second), (second, None)):
        _refused(await writer.patch(path, json={field: value}), 422, "reason")
        assert (await _get(writer, path))[field] == previous
        assert (await _patch(writer, path, reason="Typo", **{field: value}))[field] == value
        [change] = [
            c for c in await _rows(Correction, entity_id=key) if c.before[field] == previous
        ]
        assert change.kind == "amended" and change.after[field] == value
        [audit] = await _rows(AuditLog, entity_id=key, operation_id=change.operation_id)
        assert (audit.before, audit.after) == (change.before, change.after)

    # An optional reason does not turn a first entry into a correction either.
    await _patch(writer, path, reason="Recorded later", **{field: first})
    assert (await _get(writer, path))[field] == first
    assert len(await _rows(Correction)) == 2
    assert len(await _rows(AuditLog, entity_id=key, action="update")) == 4


@pytest.mark.parametrize("link", ["omitted", "same", "different"])
async def test_item_amendment_names_the_item_itself(link):
    async with (
        database() as conn,
        AsyncSession(bind=conn, join_transaction_mode="create_savepoint") as session,
    ):
        rows = await Rows.default(conn)
        item_id = (await rows.add("items"))["id"]
        change = audit_log.updated(
            tenant_id=rows.tenant_id,
            entity_type="items",
            entity_id=item_id,
            before={"serial": "A"},
            after={"serial": "B"},
            summary="Item updated",
        )
        operation = uuid4()
        if link == "different":
            with pytest.raises(ValueError, match="item_id"):
                await audit_log.amended(
                    session, change, operation_id=operation, reason="Typo", item_id=uuid4()
                )
            assert await session.scalar(select(Correction)) is None
            return
        kwargs = {} if link == "omitted" else {"item_id": item_id}
        write = await audit_log.amended(
            session, change, operation_id=operation, reason="Typo", **kwargs
        )
        stored = await session.get(Correction, write.entity_id)
        assert stored.item_id == stored.entity_id == item_id
        assert write.after["item_id"] == str(item_id)


async def test_place_kind_and_preferences(writer):
    place = await _create(writer, "places")
    path = "/places/" + place["id"]
    _refused(await writer.patch(path, json={"kind": "box"}), 422, "reason")
    assert (await _patch(writer, path, reason="Typo", kind="box"))["kind"] == "box"
    await _patch(writer, path, kind="box")
    model = await _create(writer, "products")
    path = "/products/" + model["id"]
    _refused(await writer.patch(path, json={"rename": "A", "name": "B"}), 422, "rename")
    category = await _create(writer, "categories")
    for flag in (False, True, None):
        assert (await _patch(writer, "/categories/" + category["id"], asset_tags_in_use=flag))[
            "asset_tags_in_use"
        ] is flag
    await _patch(writer, path, notes="  note  ", default_category_id=category["id"])
    assert (await _get(writer, path))["notes"] == "note"
    assert (await _patch(writer, path, notes="  "))["notes"] is None
    assert len(await _rows(Correction)) == 1


async def test_exact_approximate_and_unknown(writer):
    product = await _create(writer, "products")
    assert product["end_of_life_precision"] == "unknown"
    path = "/products/" + product["id"]
    exact = await _patch(writer, path, end_of_life_on="2028-02-29")
    assert (
        exact["end_of_life_precision"] == "exact" and exact["end_of_life_on_latest"] == "2028-02-29"
    )
    approximate = await _patch(
        writer, path, end_of_life_on="2028-02-01", end_of_life_on_latest="2028-02-29"
    )
    assert approximate["end_of_life_precision"] == "approximate"
    for invalid in [
        {"end_of_life_on": "2027-02-29"},
        {"end_of_life_on_latest": "2028-02-28"},
        {"end_of_life_on": "2028-03-01", "end_of_life_on_latest": "2028-02-01"},
    ]:
        assert (await writer.patch(path, json=invalid)).status_code == 422
    cleared = await _patch(writer, path, end_of_life_on=None)
    assert (
        cleared["end_of_life_on_latest"] is None and cleared["end_of_life_precision"] == "unknown"
    )


async def test_slot_order_and_boundaries(writer):
    model = (await _create(writer, "products"))["id"]
    await _create(writer, "product-slots")
    for name, order in (("z", -(2**31)), ("a", 2**31 - 1), ("b", 0)):
        await _post(writer, "product-slots", name=name, product_id=model, sort_order=order)
    slots = await _get(writer, "/product-slots?product_id=" + model)
    assert [s["name"] for s in slots["items"]] == ["z", "b", "a"]
    for value in (None, False, "1", 2**31, -(2**31) - 1):
        assert (
            await writer.patch(
                "/product-slots/" + slots["items"][0]["id"], json={"sort_order": value}
            )
        ).status_code == 422


async def test_read_token_cannot_write(anon_client):
    token, _ = await mint_bearer(scopes={Scope.READ})
    assert (await anon_client.get("/people")).status_code == 401
    anon_client.headers["Authorization"] = f"Bearer {token}"
    for name in (*COLLECTIONS, "product-fields"):
        await _get(anon_client, "/" + name)
        assert (await anon_client.post("/" + name, json={})).status_code == 403
    assert await _rows(AuditLog) == []


@pytest.mark.parametrize("collection", COLLECTIONS)
async def test_refusals_quote_no_input(writer, collection):
    for value in (SECRET + "\x00", SECRET + "!" * 201, {"nested": SECRET}):
        response = await writer.post("/" + collection, json={"name": value})
        assert response.status_code == 422 and response.json()["code"] == "request.validation"
        assert SECRET not in response.text
        assert any(e["loc"] == ["body", "name"] for e in response.json()["detail"])
    assert await _rows(AuditLog) == []


@pytest.mark.parametrize(
    ("value", "stored_value"), [("0.000000000000000001", "0.000000000000000001"), ("-0", "0")]
)
async def test_small_numbers_round_trip_as_plain_decimal_text(writer, value, stored_value):
    number = await _field(writer, "number")

    product = await _post(
        writer,
        "products",
        name="Model",
        specifications=[{"field_id": number, "value_number": value, "value_unit": "m"}],
    )
    [stored] = product["specifications"]
    assert stored["value_number"] == stored_value
    [row] = await _rows(ProductFieldValue)
    [entry] = await _rows(AuditLog, entity_id=row.id)
    assert entry.after == await _image("product_field_values", str(row.id))
    updated = await _patch(
        writer,
        "/products/" + product["id"],
        specifications=[
            {"field_id": number, "value_number": stored["value_number"], "value_unit": None}
        ],
    )
    assert updated["specifications"][0]["value_unit"] is None


@pytest.mark.parametrize("name", ["places", "parties", "categories", "products", "product-slots"])
async def test_conflict_does_not_rewrite_history(writer, name):
    row = await _create(writer, name, SECRET)
    duplicate = {"name": SECRET.upper()}
    if name == "places":
        duplicate["kind"] = "other"
    if name == "product-slots":
        duplicate["product_id"] = row["product_id"]
    _refused(await writer.post("/" + name, json=duplicate), 409, "name")
    other = await _post(writer, name, **{**duplicate, "name": "Other"})
    path = "/" + name + "/" + other["id"]
    _refused(await writer.patch(path, json={"name": SECRET, "reason": "Typo"}), 409, "name")
    assert await _get(writer, path) == other
    assert not await _rows(Correction)
    assert len(await _rows(AuditLog, entity_id=UUID(other["id"]))) == 1
