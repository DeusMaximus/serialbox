"""#260. Drive the public actions and check the committed rows in fresh sessions."""

import asyncio
from datetime import UTC, date, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, text

from app.auth import Scope, administrator
from app.auth.resolver import INJECTED_PRINCIPAL_ATTR
from app.db import get_engine, session_scope
from app.exceptions import ConflictError
from app.main import app
from app.models import (
    Assignment,
    AuditLog,
    Correction,
    Event,
    Installation,
    Item,
    ItemSlot,
    Link,
    Placement,
    Section,
)
from app.services import audit_log
from app.services.operations import Dates, Operation
from app.services.write_gate import acquire_write_gate
from tests.conftest import claim_principal, mint_bearer, second_tenant
from tests.test_items import _new
from tests.test_records import SECRET, _create, _get, _image, _patch, _post, _refused, _rows

pytestmark = pytest.mark.anyio
A, B, C, D = ("2025-01-01", "2025-02-01", "2025-03-01", "2025-04-01")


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


async def _item(api, form="part", **data):
    return (await _new(api, form, **data))["id"]


def _path(item, action):
    return f"/items/{item}/{action}"


async def _act(api, part, parent=None, *, action="install", **body):
    if parent:
        body["parent_item_id"] = parent
    return await _post(api, _path(part, action)[1:], **body)


async def _bays(api):
    product = (await _create(api, "products"))["id"]
    for name in ("B", "A"):
        await _post(api, "product-slots", product_id=product, name=name, slot_type="bay")
    host = await _item(api, "device", product_id=product)
    slots = await _get(api, _path(host, "slots"))
    assert [s["name"] for s in slots] == ["A", "B"]
    return host, slots[0]["id"], slots[1]["id"]


@pytest.mark.parametrize("form", ["assembly", "device", "expansion", "accessory", "part"])
async def test_forms(api, form):
    part = await _item(api, form)
    parent = await _item(api)
    if form != "part":
        _refused(
            await api.post(_path(part, "install"), json={"parent_item_id": parent}),
            422,
            "id",
            "Rule 1",
        )
    if form == "accessory":
        _refused(
            await api.post(_path(parent, "install"), json={"parent_item_id": part}),
            422,
            "parent_item_id",
            "Rule 1",
        )
        assert not await _rows(Installation)
    else:
        assert (await _act(api, parent, part))["parent_item_id"] == part


async def test_tree(api):
    chain = [await _item(api) for _ in range(5)]
    for parent, child in zip(chain, chain[1:], strict=False):
        await _act(api, child, parent)
    for index in (0, 3, 4):
        _refused(
            await api.post(_path(chain[0], "install"), json={"parent_item_id": chain[index]}),
            409,
            "parent_item_id",
            "S1:",
        )
    root = await _item(api, "assembly")
    await _act(api, chain[0], root)
    # The schema's own example breaks both the form rule and S1. Name the loop.
    _refused(
        await api.post(_path(root, "install"), json={"parent_item_id": chain[-1]}),
        409,
        "parent_item_id",
        "S1:",
    )
    _refused(
        await api.post(_path(chain[0], "move"), json={"parent_item_id": chain[-1]}),
        409,
        "parent_item_id",
        "S1:",
    )
    rows = await _get(api, _path(chain[0], "tree"))
    assert [(r["item_id"], r["parent_item_id"], r["depth"]) for r in rows] == [
        (key, chain[i - 1] if i else None, i) for i, key in enumerate(chain)
    ]
    await _act(api, chain[2], root, action="move")
    assert [r["item_id"] for r in await _get(api, _path(chain[0], "tree"))] == chain[:2]


async def test_corrupt_loop(api):
    a, b, c = [await _item(api) for _ in range(3)]
    stay = await _act(api, b, a)
    async with session_scope() as s:
        row = await s.get(Installation, UUID(stay["id"]))
        opening = Event(
            tenant_id=row.tenant_id, item_id=UUID(a), type="installed", operation_id=uuid4()
        )
        s.add(opening)
        await s.flush()
        s.add(
            Installation(
                tenant_id=row.tenant_id,
                item_id=UUID(a),
                parent_item_id=UUID(b),
                item_form="part",
                parent_form="part",
                opened_event_id=opening.id,
            )
        )
    async with asyncio.timeout(5):
        for response in (
            await api.get(_path(a, "tree")),
            await api.get("/items/" + b),
            await api.post(_path(c, "install"), json={"parent_item_id": a}),
        ):
            _refused(response, 409, "id", "S1: integrity")


async def test_slot_snapshots(api):
    template = await _create(api, "product-slots", "Bay")
    product = template["product_id"]
    part = await _item(api, product_id=product)
    [bay] = await _get(api, _path(part, "slots"))
    assert bay["product_slot_id"] == template["id"] != bay["id"]
    assert bay["slot_type"] is None and bay["sort_order"] == 0
    [audit] = await _rows(AuditLog, entity_id=UUID(bay["id"]))
    [created] = await _rows(AuditLog, entity_id=UUID(part))
    assert audit.operation_id == created.operation_id
    assert audit.after == await _image("item_slots", bay["id"])
    accessory = await _item(api, "accessory", product_id=product)
    assert await _get(api, _path(accessory, "slots")) == []
    await _patch(api, "/product-slots/" + template["id"], archived=True)
    await _post(
        api, "product-slots", product_id=product, name="Other", sort_order=-1, slot_type="type"
    )
    assert await _get(api, _path(part, "slots")) == [bay]
    other = await _item(api)
    await _patch(api, "/items/" + other, product_id=product)
    [copy] = await _get(api, _path(other, "slots"))
    assert (copy["name"], copy["sort_order"], copy["slot_type"]) == ("Other", -1, "type")
    await _patch(api, "/items/" + other, product_id=None, reason="wrong")
    await _patch(api, "/items/" + other, product_id=product)
    assert await _get(api, _path(other, "slots")) == [copy]


async def test_slots(api):
    host, a, b = await _bays(api)
    first, second = [await _item(api) for _ in range(2)]
    stay = await _act(api, first, host, slot_id=a, purpose=" disk ")
    node = (await _get(api, _path(host, "tree")))[1]
    assert (node["slot_id"], node["slot"], node["purpose"], node["installation_id"]) == (
        a,
        "A",
        "disk",
        stay["id"],
    )
    _refused(
        await api.post(_path(second, "install"), json=dict(parent_item_id=first, slot_id=b)),
        422,
        "slot_id",
        "parent",
    )
    _refused(
        await api.post(_path(second, "install"), json=dict(parent_item_id=host, slot_id=a)),
        409,
        "slot_id",
        "S6:",
    )
    rival = await _act(api, second, host)
    _refused(
        await api.post(_path(second, "move"), json=dict(parent_item_id=host, slot_id=a)),
        409,
        "slot_id",
        "S6:",
    )
    path = "/installations/" + rival["id"]
    _refused(await api.patch(path, json=dict(slot_id=a, reason="bay")), 409, "slot_id", "S6:")
    async with session_scope() as s:
        (await s.get(ItemSlot, UUID(b))).removed_at = datetime.now(UTC)
    _refused(await api.patch(path, json=dict(slot_id=b, reason="bay")), 409, "slot_id", "S19:")
    await _act(api, second, action="remove")
    _refused(
        await api.post(_path(second, "install"), json=dict(parent_item_id=host, slot_id=b)),
        409,
        "slot_id",
        "S19:",
    )
    assert (await _patch(api, path, slot_id=b, reason="old bay"))["slot_id"] == b
    assert [slot["id"] for slot in await _get(api, _path(host, "slots"))] == [a]


@pytest.mark.parametrize("end", ["from", "to", "same", "closed"])
async def test_link_slots(api, end):
    host, a, _ = await _bays(api)
    part, other = [await _item(api) for _ in range(2)]
    source = host if end == "from" else part if end == "same" else other
    async with session_scope() as s:
        item = await s.get(Item, UUID(source))
        values = dict(tenant_id=item.tenant_id, item_id=item.id, operation_id=uuid4())
        opening = Event(**values, type="linked")
        s.add(opening)
        closing = None
        if end == "closed":
            closing = Event(**values, type="unlinked", seq=1)
            s.add(closing)
        await s.flush()
        s.add(
            Link(
                tenant_id=item.tenant_id,
                type="uplinks_to",
                from_item_id=item.id,
                from_form=item.form,
                to_item_id=UUID(other if end == "from" else host),
                to_form="part" if end == "from" else "device",
                from_slot_id=UUID(a) if end == "from" else None,
                to_slot_id=None if end == "from" else UUID(a),
                opened_event_id=opening.id,
                closed_event_id=closing.id if closing else None,
            )
        )
    result = await api.post(_path(part, "install"), json=dict(parent_item_id=host, slot_id=a))
    if end in ("same", "closed"):
        assert result.status_code == 201
    else:
        _refused(result, 409, "slot_id", "S6:")


async def test_lifecycle(api):
    place = (await _create(api, "places"))["id"]
    host = await _new(api, place_id=place, position="U3")
    other = await _item(api, "expansion")
    part = await _item(
        api, place_id=place, assignee_place_id=place, condition="failed", stage="in_service"
    )
    initial = await _act(api, part, host["asset_tag"], occurred_at=A, occurred_at_latest=B)
    assert (initial["opened_at"], initial["opened_at_latest"]) == (A, B)
    key = UUID(part)
    [installed] = await _rows(Event, id=UUID(initial["opened_event_id"]))
    assert (
        installed.occurred_precision == "approximate"
        and str(installed.system_item_id) == host["id"]
    )
    assert installed.recorded_at.date() > installed.occurred_at_latest
    for model in (Assignment, Placement):
        [old] = await _rows(model, item_id=key)
        assert old.closed_event_id == installed.id
    audits = await _rows(AuditLog, operation_id=installed.operation_id)
    assert sorted(x.entity_type for x in audits) == [
        "assignments",
        "events",
        "installations",
        "placements",
    ]
    for row in audits:
        assert row.source == "ui"
        assert row.after == await _image(row.entity_type, str(row.entity_id))
    current = await _get(api, "/items/" + part)
    assert (current["root_id"], current["position"], current["assignee_person_id"]) == (
        host["id"],
        "U3",
        host["owner_id"],
    )
    _refused(await api.patch("/items/" + part, json={"place_id": place}), 422, "place_id", "S2:")
    moved = await _act(api, part, other, action="move", occurred_at=C)
    [move] = await _rows(Event, id=UUID(moved["opened_event_id"]))
    assert move.type == "moved" and move.system_item_id == UUID(other)
    assert (await _image("installations", initial["id"]))["closed_event_id"] == str(move.id)
    assert sorted(x.entity_type for x in await _rows(AuditLog, operation_id=move.operation_id)) == [
        "events",
        "installations",
        "installations",
    ]
    out = await _act(
        api, part, action="remove", place_id=place, position="Shelf", occurred_at=D, stage="in_hand"
    )
    [removed] = await _rows(Event, id=UUID(out["closed_event_id"]))
    assert removed.system_item_id == UUID(other)
    events = await _rows(Event, operation_id=removed.operation_id)
    assert sorted((e.seq, e.type) for e in events) == [
        (0, "removed"),
        (1, "placed"),
        (2, "stage_changed"),
    ]
    assert not await _rows(Assignment, item_id=key, closed_event_id=None)
    loose = await _get(api, "/items/" + part)
    assert (loose["root_id"], loose["position"], loose["stage"], loose["condition"]) == (
        part,
        "Shelf",
        "in_hand",
        "failed",
    )
    assert loose["assignee_person_id"] is loose["assignee_place_id"] is None
    assert not await _rows(Correction)


@pytest.mark.parametrize("loop", [False, True])
async def test_race(api, loop):
    part, one, two = [await _item(api) for _ in range(3)]
    pairs = [(part, one), (one, part) if loop else (part, two)]
    async with session_scope() as holder:
        await acquire_write_gate(holder)
        pid = await holder.scalar(text("select pg_backend_pid()"))
        tasks = [
            asyncio.create_task(api.post(_path(x, "install"), json={"parent_item_id": y}))
            for x, y in pairs
        ]
        try:
            async with asyncio.timeout(10):
                while not any(t.done() for t in tasks):
                    waiting = await holder.scalar(
                        text(
                            "select count(*) from pg_locks where not granted "
                            "and locktype='advisory' and :holder=any(pg_blocking_pids(pid))"
                        ),
                        {"holder": pid},
                    )
                    if waiting == 2:
                        break
                    await asyncio.sleep(0.01)
                assert not any(t.done() for t in tasks)
                assert len(await _get(api, _path(part, "tree"))) == 1
        finally:
            await holder.commit()
            replies = await asyncio.wait_for(asyncio.gather(*tasks), 10)
    winner, loser = sorted(replies, key=lambda response: response.status_code)
    assert winner.status_code == 201
    _refused(loser, 409, "parent_item_id" if loop else "id", "S1:" if loop else "already")
    [row] = await _rows(Installation)
    assert (str(row.item_id), str(row.parent_item_id)) == pairs[replies.index(winner)]
    assert row.closed_event_id is None
    [opened] = await _rows(Event, type="installed")
    assert opened.id == row.opened_event_id


@pytest.mark.parametrize(
    "step",
    [
        "INSERT INTO events",
        "UPDATE installations",
        "INSERT INTO installations",
        "INSERT INTO audit_log",
    ],
)
async def test_rollback(api, step):
    part, parent, other = [await _item(api) for _ in range(3)]
    stay = await _act(api, part, parent)
    before = await _image("installations", stay["id"])
    audit = {r.id for r in await _rows(AuditLog)}
    hit = []

    def inject(conn, cursor, sql, params, context, many):
        if sql.startswith(step + " "):
            hit.append(step)
            raise RuntimeError("after write")

    engine = get_engine().sync_engine
    event.listen(engine, "after_cursor_execute", inject)
    try:
        response = await api.post(_path(part, "move"), json={"parent_item_id": other})
    finally:
        event.remove(engine, "after_cursor_execute", inject)
    assert hit == [step] and response.status_code == 500
    [stored] = await _rows(Installation)
    assert stored.closed_event_id is None
    assert await _image("installations", str(stored.id)) == before
    assert not await _rows(Event, type="moved")
    assert {r.id for r in await _rows(AuditLog)} == audit


@pytest.mark.parametrize("by", ["item", "slot"])
async def test_overlap(api, by):
    host, a, b = await _bays(api)
    part = await _item(api)
    await _act(api, part, host, slot_id=a, occurred_at=A, occurred_at_latest=B)
    await _act(api, part, action="remove", occurred_at=C, occurred_at_latest=D)
    next_part = part if by == "item" else await _item(api)
    body = dict(parent_item_id=host, slot_id=b if by == "item" else a, occurred_at=B)
    _refused(await api.post(_path(next_part, "install"), json=body), 409, "occurred_at", "S7:")
    assert not await _rows(Installation, closed_event_id=None)
    stay = await _act(api, next_part, **body, occurred_at_latest=C)
    path = "/installations/" + stay["id"]
    _refused(
        await api.patch(path, json=dict(opened_at=B, reason="changed")), 409, "opened_at", "S7:"
    )
    assert (await _patch(api, path))["opened_at_latest"] == C
    await _patch(api, path, opened_at=None, reason="unknown")
    await _act(api, next_part, action="remove", occurred_at=None)
    await _act(api, next_part, host, occurred_at=C)


async def test_amend_slots_and_dates(api):
    host, a, b = await _bays(api)
    part = await _item(api)
    stay = await _act(api, part, host, occurred_at=B)
    path = "/installations/" + stay["id"]
    _refused(await api.patch(path, json=dict(closed_at=None, reason="typo")), 422, "closed_at")
    for reason in (None, "", "  "):
        _refused(
            await api.patch(path, json=dict(slot_id=a, reason=reason)),
            422,
            "reason",
            "reason is required to correct a recorded fact",
        )
    await _act(api, part, action="remove", occurred_at=C)
    ids = {e.id for e in await _rows(Event)}
    result = await _patch(api, path, slot_id=a, opened_at=A, closed_at=D, reason="  bay log  ")
    assert (result["slot_id"], result["opened_at"], result["closed_at"]) == (a, A, D)
    corrections = await _rows(Correction)
    assert len(corrections) == 3
    assert {row.entity_id for row in corrections} == {
        UUID(result[k]) for k in ("id", "opened_event_id", "closed_event_id")
    }
    assert len({r.operation_id for r in corrections}) == 1
    audit = await _rows(AuditLog, operation_id=corrections[0].operation_id)
    assert len(audit) == 6
    for row in corrections:
        assert row.kind == "amended" and row.item_id == UUID(part) and row.reason == "bay log"
        [change] = [r for r in audit if r.entity_id == row.entity_id]
        assert row.before == change.before != row.after
        assert row.after == change.after == await _image(row.entity_type, str(row.entity_id))
    assert {e.id for e in await _rows(Event)} == ids
    await _patch(api, path, slot_id=a, opened_at=A, closed_at=D)
    assert len(await _rows(Correction)) == 3
    await _act(api, await _item(api), host, slot_id=b, occurred_at=B)
    _refused(await api.patch(path, json=dict(slot_id=b, reason="changed")), 409, "slot_id", "S7:")
    assert (await _patch(api, path, slot_id=None, reason="not known"))["slot_id"] is None


@pytest.mark.parametrize("kind", ["place_id", "assignee_place_id", "installation"])
async def test_interval_order(api, kind):
    host = await _item(api)
    data = {} if kind == "installation" else {kind: (await _create(api, "places"))["id"]}
    part = await _item(api, occurred_at=B, **data)
    if data:
        _refused(
            await api.post(_path(part, "install"), json=dict(parent_item_id=host, occurred_at=A)),
            422,
            "occurred_at",
            "S14:",
        )
    stay = await _act(api, part, host, occurred_at=B)
    path = "/installations/" + stay["id"]
    if data:
        _refused(
            await api.patch(path, json=dict(opened_at=A, reason="date")), 422, "opened_at", "S14:"
        )
    _refused(
        await api.post(_path(part, "remove"), json=dict(occurred_at=A)), 422, "occurred_at", "S14:"
    )
    await _act(api, part, action="remove", occurred_at=A, occurred_at_latest=B)
    for field, day in (("opened_at", C), ("closed_at", A)):
        _refused(await api.patch(path, json={field: day, "reason": "date"}), 422, field, "S14:")
    assert not await _rows(Correction)
    assert (await _patch(api, path, closed_at=B, reason="day"))["closed_at"] == B


async def test_shared_move(api):
    host, a, b = await _bays(api)
    part = await _item(api)
    first = await _act(api, part, host, slot_id=a, occurred_at=B)
    second = await _act(api, part, host, action="move", slot_id=b, occurred_at=C)
    await _act(api, await _item(api), host, slot_id=a, occurred_at=C)
    path = "/installations/" + second["id"]
    # Both violations are on the *previous* installation.
    _refused(await api.patch(path, json=dict(opened_at=A, reason="time")), 422, "opened_at", "S14:")
    _refused(await api.patch(path, json=dict(opened_at=D, reason="time")), 409, "opened_at", "S7:")
    await _patch(api, path, opened_at=B, reason="time")
    assert (await _patch(api, "/installations/" + first["id"]))["closed_at"] == B
    [change] = await _rows(Correction)
    assert str(change.entity_id) == second["opened_event_id"]


@pytest.mark.parametrize("model,rule", [(Placement, "S2:"), (Assignment, "S3:")])
async def test_broken_root(api, model, rule):
    place = (await _create(api, "places"))["id"]
    host = await _item(api)
    part = await _item(api, place_id=place, assignee_place_id=place)
    stay = await _act(api, part, host)
    [interval] = await _rows(model, item_id=UUID(part))
    async with session_scope() as session:
        (await session.get(model, interval.id)).closed_event_id = None
    _refused(
        await api.patch("/installations/" + stay["id"], json=dict(opened_at=B, reason="time")),
        409,
        "id",
        rule,
    )
    assert not await _rows(Correction)


async def test_orphan(api):
    part = await _item(api)
    principal = getattr(app.state, INJECTED_PRINCIPAL_ATTR)
    with pytest.raises(ConflictError, match="S18:"):
        async with session_scope() as session:
            op = await Operation.start(session, principal, audit_log.rest_actor(principal))
            item = await session.get(Item, UUID(part))
            await op.event(item, "installed", Dates(None, None))
            await op.record()
    assert not await _rows(Event, type="installed")


async def test_references(api):
    await _patch(api, "/asset-tag-settings", asset_tags_parts=True)
    part = await _item(api, asset_tag="disk")
    other = await _item(api)
    for label in (UUID(other).hex, "{" + other + "}", "urn:uuid:" + other):
        host = await _item(api, "device", asset_tag=label)
        await _patch(api, "/items/" + host, asset_tag="new" + label)
        stay = await _act(api, "DISK", label.upper())
        assert (stay["parent_item_id"], stay["item_id"]) == (host, part)
        assert (await _get(api, _path(label, "tree")))[1]["item_id"] == part
        await _act(api, part, action="remove")
    for label in ("", " ", "\u00a0" + other, SECRET):
        _refused(
            await api.post(_path(part, "install"), json=dict(parent_item_id=label)),
            404,
            "parent_item_id",
        )


async def test_tenants(api):
    host, slot, _ = await _bays(api)
    part = await _item(api)
    stay = await _act(api, part, host, slot_id=slot)
    tenant = await second_tenant()
    principal, _ = await claim_principal(login_name="other", tenant_id=tenant)
    async with session_scope() as s:
        s.add(
            Section(
                tenant_id=tenant,
                key="devices",
                name="Devices",
                system_features=True,
                default_primary_assignee="person",
            )
        )
    setattr(
        app.state,
        INJECTED_PRINCIPAL_ATTR,
        administrator(principal_id=principal, tenant_id=tenant, subject=str(uuid4())),
    )
    for action in ("tree", "slots"):
        _refused(await api.get(_path(host, action)), 404, "id")
    _refused(await api.patch("/installations/" + stay["id"], json={}), 404, "id")
    local = await _item(api)
    _refused(
        await api.post(_path(local, "install"), json=dict(parent_item_id=host)),
        404,
        "parent_item_id",
    )
    own = await _item(api, "device")
    _refused(
        await api.post(_path(local, "install"), json=dict(parent_item_id=own, slot_id=slot)),
        404,
        "slot_id",
    )
    await _act(api, local, own)
    assert [r["item_id"] for r in await _get(api, _path(own, "tree"))] == [own, local]


async def test_token(anon_client):
    token, cred = await mint_bearer()
    anon_client.headers["Authorization"] = "Bearer " + token
    part, host = [await _item(anon_client) for _ in range(2)]
    stay = await _act(anon_client, part, host)
    [audit] = await _rows(AuditLog, entity_id=UUID(stay["id"]))
    assert (audit.source, audit.credential_id) == ("api", cred.id)
    read, _ = await mint_bearer([Scope.READ])
    anon_client.headers["Authorization"] = "Bearer " + read
    assert len(await _get(anon_client, _path(host, "tree"))) == 2
    assert (await anon_client.post(_path(part, "remove"), json={})).status_code == 403
    assert (await anon_client.patch("/installations/" + stay["id"], json={})).status_code == 403


async def test_corrected_timeline(api):
    host, board, disk = [await _item(api) for _ in range(3)]
    await _act(api, disk, board, occurred_at=A)
    stay = await _act(api, board, host, occurred_at=B)
    await _patch(api, "/items/" + disk, condition="failed", occurred_at=C)
    await _patch(api, "/items/" + disk, condition="working")
    [failure] = await _rows(Event, type="condition_changed", to_condition="failed")
    [unknown] = await _rows(Event, type="condition_changed", to_condition="working")
    assert failure.system_item_id == unknown.system_item_id == UUID(host)
    path = "/installations/" + stay["id"]
    await _patch(api, path, opened_at=D, reason="log")
    assert (await _image("events", str(failure.id)))["system_item_id"] == board
    assert (await _image("events", str(unknown.id)))["system_item_id"] == host
    [correction] = await _rows(Correction, entity_id=failure.id)
    assert correction.item_id == UUID(disk)
    await _patch(api, path, opened_at=B, reason="earlier")
    assert (await _image("events", str(failure.id)))["system_item_id"] == host
    assert (await _get(api, "/items/" + disk))["root_id"] == host


async def test_action_state(api):
    part, host = [await _item(api) for _ in range(2)]
    _refused(await api.post(_path(part, "remove"), json={}), 409, "id", "open installation")
    target = dict(parent_item_id=host)
    _refused(await api.post(_path(part, "move"), json=target), 409, "id", "open installation")
    for body, field in (
        (dict(occurred_at_latest=C), "occurred_at"),
        (dict(occurred_at=C, occurred_at_latest=A), "occurred_at_latest"),
        (dict(occurred_at="2025-02-29"), "occurred_at"),
    ):
        _refused(await api.post(_path(part, "install"), json=dict(target, **body)), 422, field)
    await _act(api, part, host)
    _refused(await api.post(_path(part, "move"), json=target), 409, "parent_item_id", "change")
    for body, field, status in (
        (dict(position="box"), "position", 422),
        (dict(place_id=str(uuid4())), "place_id", 404),
        (dict(stage="disposed"), "stage", 422),
    ):
        _refused(await api.post(_path(part, "remove"), json=body), status, field)
    assert not await _rows(Event, type="removed")
    await _act(api, part, action="remove")
    loose = await _get(api, "/items/" + part)
    assert loose["stage"] == "in_hand" and loose["place_id"] is None


@pytest.mark.parametrize("action", ["install", "move", "remove", "condition", "verified"])
async def test_backdated_attribution(api, action):
    host = await _item(api, "device")
    board, disk = await _item(api), await _item(api)
    await _act(api, board, host, occurred_at=B)
    if action == "move":
        await _act(api, disk, host)
    elif action != "install":
        await _act(api, disk, board, occurred_at=None if action == "remove" else "2024-12-01")
    if action in ("install", "move"):
        stay = await _act(api, disk, board, action=action, occurred_at=A)
        key = stay["opened_event_id"]
    elif action == "remove":
        stay = await _act(api, disk, action="remove", occurred_at=A)
        key = stay["closed_event_id"]
    else:
        body = (
            dict(condition="failed", occurred_at=A)
            if action == "condition"
            else dict(last_verified_on=A, occurred_at=D)
        )
        await _patch(api, "/items/" + disk, **body)
        kind = "condition_changed" if action == "condition" else "verified"
        [observed] = await _rows(Event, item_id=UUID(disk), type=kind)
        key = str(observed.id)
    stored = await _image("events", key)
    assert stored["occurred_at"] == A
    assert stored["system_item_id"] == board, (stored["system_item_id"], host, board)
    [audit] = await _rows(AuditLog, entity_id=UUID(key))
    assert audit.after == stored


async def test_repair_history(api):
    a, b = await _item(api), await _item(api)
    stay = await _act(api, a, b, occurred_at=A)
    await _patch(api, "/items/" + a, condition="failed", occurred_at=C)
    await _act(api, a, action="remove", occurred_at=D)
    # Only a row written outside the service can now give us this baseline.
    bad = await _act(api, b, a, occurred_at="2025-05-01")
    async with session_scope() as session:
        event = await session.get(Event, UUID(bad["opened_event_id"]))
        event.occurred_at = event.occurred_at_latest = date.fromisoformat(B)
    path = "/installations/" + stay["id"]
    _refused(
        await api.patch("/items/" + a, json=dict(condition="working", occurred_at=C)),
        409,
        "id",
        "S1: integrity",
    )
    await _patch(api, path, closed_at="2025-01-15", reason="wrong month")
    [failure] = await _rows(Event, item_id=UUID(a), type="condition_changed")
    assert failure.system_item_id is None
    assert (await _get(api, "/items/" + b))["root_id"] == a
    _refused(await api.patch(path, json=dict(closed_at=D, reason="cycle")), 409, "closed_at", "S1:")
    assert (await _image("events", str(failure.id)))["system_item_id"] is None


@pytest.mark.parametrize("action", ["install", "move", "amend"])
async def test_dated_loop(api, action):
    a, b, c = [await _item(api) for _ in range(3)]
    stay = await _act(api, a, b, occurred_at=A)
    end = "2025-01-15" if action == "amend" else D
    await _act(api, a, action="remove", occurred_at=end)
    if action == "amend":
        await _act(api, b, a, occurred_at=B)
        # No observation inside the window to expose the cycle.
        path = "/installations/" + stay["id"]
        _refused(
            await api.patch(path, json=dict(closed_at=D, reason="cycle")), 409, "closed_at", "S1:"
        )
        assert (await _patch(api, path))["closed_at"] == end
    else:
        if action == "move":
            await _act(api, b, await _item(api), occurred_at=A)
        result = await api.post(_path(b, action), json=dict(parent_item_id=a, occurred_at=B))
        _refused(result, 409, "parent_item_id", "S1:")
    await _patch(api, "/items/" + a, condition="failed", occurred_at=C)
    await _act(api, c, a, occurred_at=C)


async def test_dated_intersection(api):
    a, b, c = [await _item(api) for _ in range(3)]
    await _act(api, a, b, occurred_at=A)
    await _act(api, a, action="remove", occurred_at=B)
    stay = await _act(api, b, c, occurred_at=B)
    # The path touches on B but has no common span, even though the
    # proposed edge overlaps both of the existing edges separately.
    await _act(api, c, a, occurred_at="2025-01-15", occurred_at_latest=B)
    path = "/installations/" + stay["id"]
    await _patch(api, path, opened_at=A, reason="earlier")
    [edge] = await _rows(Installation, item_id=UUID(c))
    _refused(
        await api.patch(
            "/installations/" + str(edge.id), json=dict(opened_at="2025-01-15", reason="earlier")
        ),
        409,
        "opened_at",
        "S1:",
    )


async def test_shared_loop(api):
    a, b, c = [await _item(api) for _ in range(3)]
    await _act(api, a, b, occurred_at=A)
    second = await _act(api, a, c, action="move", occurred_at=B)
    await _act(api, b, a, occurred_at=C)
    # Only the old installation would create a loop.
    result = await api.patch(
        "/installations/" + second["id"], json=dict(opened_at=D, reason="date")
    )
    _refused(result, 409, "opened_at", "S1:")


@pytest.mark.parametrize(
    "start,lo,hi,expect",
    [
        (A, B, C, "old"),
        (A, A, B, "refuse"),
        (None, A, "2025-01-31", "refuse"),
        (A, C, D, "current"),
        (A, D, D, "current"),
        (A, None, None, "current"),
    ],
)
async def test_historical_bounds(api, start, lo, hi, expect):
    old, current = await _item(api, "device"), await _item(api, "device")
    board, disk = await _item(api), await _item(api)
    await _act(api, board, old, occurred_at=start)
    await _act(api, board, current, action="move", occurred_at=D)
    dates = dict(occurred_at=lo, occurred_at_latest=hi)
    if expect == "refuse":
        result = await api.post(_path(disk, "install"), json=dict(parent_item_id=board, **dates))
        _refused(result, 409, "occurred_at", "do not settle which system")
        assert not await _rows(Installation, item_id=UUID(disk))
        return
    stay = await _act(api, disk, board, **dates)
    assert (await _image("events", stay["opened_event_id"]))["system_item_id"] == (
        old if expect == "old" else current
    )
    assert (await _get(api, "/items/" + disk))["root_id"] == current


@pytest.mark.parametrize("action", ["install", "condition", "verified", "amend"])
async def test_unsettled_move(api, action):
    a, b, c = [await _item(api, "device") for _ in range(3)]
    board, disk = await _item(api), await _item(api)
    await _act(api, board, a, occurred_at=A)
    await _act(api, board, b, action="move", occurred_at=B, occurred_at_latest="2025-02-28")
    await _act(api, board, c, action="move", occurred_at=D)
    day = "2025-02-14"
    field = "occurred_at"
    if action == "install":
        result = await api.post(
            _path(disk, "install"), json=dict(parent_item_id=board, occurred_at=day)
        )
    elif action == "amend":
        stay = await _act(api, disk, board, occurred_at="2025-05-01")
        field = "opened_at"
        result = await api.patch(
            "/installations/" + stay["id"], json=dict(opened_at=day, reason="log")
        )
        assert (await _image("events", stay["opened_event_id"]))["occurred_at"] == "2025-05-01"
    else:
        await _act(api, disk, board, occurred_at="2025-01-15")
        if action == "verified":
            field = "last_verified_on"
        body = {field: day}
        if action == "condition":
            body["condition"] = "failed"
        result = await api.patch("/items/" + disk, json=body)
    _refused(result, 409, field, "do not settle which system")
    assert "move" in result.json()["detail"]


async def test_recorded_root(api):
    a, b, c = [await _item(api, "device") for _ in range(3)]
    board, disk = await _item(api), await _item(api)
    await _act(api, board, a, occurred_at=A)
    stay = await _act(api, board, b, action="move", occurred_at=B)
    event = (await _act(api, disk, board, occurred_at="2025-02-14"))["opened_event_id"]
    await _act(api, board, c, action="move", occurred_at=D)
    path = "/installations/" + stay["id"]
    await _patch(api, path, opened_at=B, opened_at_latest="2025-02-28", reason="month")
    assert (await _image("events", event))["system_item_id"] == b
    await _patch(api, path, opened_at=C, reason="day")
    assert (await _image("events", event))["system_item_id"] == a
    assert len(await _rows(Correction, entity_id=UUID(event))) == 1


async def test_descendant_ambiguity(api):
    a, b, c = [await _item(api, "device") for _ in range(3)]
    board, disk = await _item(api), await _item(api)
    await _act(api, board, a, occurred_at=A)
    await _act(api, board, b, action="move", occurred_at=B, occurred_at_latest="2025-02-28")
    stay = await _act(api, board, c, action="move", occurred_at="2025-02-10")
    event = (await _act(api, disk, board, occurred_at="2025-02-14"))["opened_event_id"]
    path = "/installations/" + stay["id"]
    result = await api.patch(path, json=dict(opened_at=D, reason="log"))
    _refused(result, 409, "opened_at", "do not settle which system")
    assert (await _image("events", event))["system_item_id"] == c
    assert (await _patch(api, path))["opened_at"] == "2025-02-10"
    assert not await _rows(Correction)


async def test_continuous_moves(api):
    host, current = await _item(api, "device"), await _item(api, "device")
    a, b, board, disk = [await _item(api) for _ in range(4)]
    for parent in (a, b):
        await _act(api, parent, host, occurred_at=A)
    await _act(api, board, host)
    await _act(api, board, a, action="move", occurred_at="2025-01-15")
    await _act(api, board, b, action="move", occurred_at=B, occurred_at_latest=C)
    await _act(api, board, current, action="move", occurred_at=D)
    # There is no loose board during the move, and both paths lead to host.
    stay = await _act(api, disk, board, occurred_at="2025-02-14")
    assert (await _image("events", stay["opened_event_id"]))["system_item_id"] == host


async def test_common_day(api):
    old, current = [await _item(api, "device") for _ in range(2)]
    a, b, board, disk = [await _item(api) for _ in range(4)]
    for parent in (a, b):
        await _act(api, parent, old, occurred_at=A)
    await _act(api, board, a, occurred_at=A)
    await _act(api, board, b, action="move", occurred_at=B)
    await _act(api, a, current, action="move", occurred_at=C)
    await _act(api, board, current, action="move", occurred_at=D)
    # A is possible before February, current through A only from March.
    stay = await _act(api, disk, board, occurred_at="2025-01-15", occurred_at_latest="2025-03-15")
    assert (await _image("events", stay["opened_event_id"]))["system_item_id"] == old


async def test_certain_previous_stay(api):
    old, current = [await _item(api, "device") for _ in range(2)]
    board, disk = await _item(api), await _item(api)
    await _act(api, board, old, occurred_at=A)
    await _act(api, board, action="remove", occurred_at=D)
    await _act(api, board, current)
    # The later unknown start cannot put the board in two devices in February.
    stay = await _act(api, disk, board, occurred_at=B)
    assert (await _image("events", stay["opened_event_id"]))["system_item_id"] == old
