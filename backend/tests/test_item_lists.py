"""The menu, paged lists and search (#262), through REST against Postgres."""

from datetime import UTC, datetime
from urllib.parse import urlencode

import pytest
from sqlalchemy import event, text

from app.auth import Scope
from app.db import get_engine
from app.services import visibility
from tests.conftest import mint_bearer
from tests.db_rows import Rows
from tests.test_records import SECRET, _get, _refused

pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("admin")]

EMPTY = dict(systems=0, phones_tablets=0, parts=0, accessories=0, expansions=0)


async def _items(client, **params):
    return (await _get(client, "/items?" + urlencode(params)))["items"]


async def _names(client, **params):
    return [item["name"] for item in await _items(client, **params)]


async def test_menu_and_current_roles(http_client):
    assert await _get(http_client, "/item-counts") == EMPTY
    async with get_engine().begin() as conn:
        rows = await Rows.default(conn)
        await rows.add("items", form="assembly", name="Build", stage="building")
        await rows.add("items", form="device", name="Printer", stage="planned")
        await rows.add("items", form="expansion", name="Dock")
        await rows.add("items", form="accessory", name="Monitor")
        for role in (
            "smartphone",
            "tablet",
            "server",
            "desktop",
            "laptop",
            "headless_host",
            "handheld",
        ):
            item = await rows.add("items", name=role, form="device")
            if role == "server":
                end = await rows.event(item["id"])
                await rows.add(
                    "role_periods", item_id=item["id"], role="tablet", closed_event_id=end["id"]
                )
            await rows.add("role_periods", item_id=item["id"], role=role)

    assert await _get(http_client, "/item-counts") == dict(
        systems=7, phones_tablets=2, parts=0, accessories=1, expansions=1
    )
    assert await _names(http_client, entry="systems") == [
        "Build",
        "desktop",
        "handheld",
        "headless_host",
        "laptop",
        "Printer",
        "server",
    ]
    assert await _names(http_client, entry="phones_tablets") == ["smartphone", "tablet"]
    assert await _names(http_client, entry="systems", role="tablet") == []
    assert await _names(http_client, entry="phones_tablets", role="tablet") == ["tablet"]
    assert await _names(http_client, entry="systems", role="server") == ["server"]
    assert await _names(http_client, entry="accessories") == ["Monitor"]
    assert await _names(http_client, entry="expansions") == ["Dock"]
    assert len(await _items(http_client)) == 11


async def test_current_installations_only(http_client):
    async with get_engine().begin() as conn:
        rows = await Rows.default(conn)
        host = await rows.add("items", form="expansion", name="Dock")
        for name in ("Installed", "Removed"):
            part = await rows.add("items", name=name, condition="failed")
            end = (await rows.event(part["id"]))["id"] if name == "Removed" else None
            await rows.add(
                "installations", item_id=part["id"], parent_item_id=host["id"], closed_event_id=end
            )
        await rows.add("items", name="Kit", unit_count=2, stage="in_hand")
    assert await _get(http_client, "/item-counts") == {**EMPTY, "parts": 3, "expansions": 1}
    assert await _names(http_client, entry="parts") == ["Kit", "Removed"]
    assert await _names(http_client, entry="parts", parts="spare") == ["Kit", "Removed"]
    assert await _names(http_client, entry="parts", parts="installed") == ["Installed"]
    assert await _names(http_client, entry="parts", parts="all") == ["Installed", "Kit", "Removed"]
    assert await _names(http_client, q="install") == ["Installed"]


async def test_search_is_literal_and_returns_each_match_once(http_client):
    async with get_engine().begin() as conn:
        rows = await Rows.default(conn)
        first = await rows.add("items", name="SSD 100%_x", serial="SN_42")
        await rows.add("items", name="Spare", serial="SN_42")
        await rows.add("items", name="ssd 1000ax", serial="SNx42")
        await rows.add("items", name="磁盤", serial=None)
        await rows.add("asset_tags", item_id=first["id"], tag="LAB%_new")
        for tag in ("LAB%_old", "LAB%_older"):
            await rows.add(
                "asset_tags",
                item_id=first["id"],
                tag=tag,
                state="retired",
                retired_at=datetime.now(UTC),
            )
        draft = await rows.add("changesets")
        await rows.add(
            "asset_tags",
            tag="Held",
            state="reserved",
            changeset_id=draft["id"],
            changeset_local_id="one",
        )
    assert await _names(http_client, q="sn_42") == ["Spare", "SSD 100%_x"]
    assert await _names(http_client, q=" SN_42 ") == ["Spare", "SSD 100%_x"]
    for query in ("SsD 100%", "lab%_NEW", "lab%_old", "%_"):
        [match] = await _items(http_client, q=query)
        assert match["id"] == str(first["id"])
        assert match["asset_tag"] == "LAB%_new"
    assert await _names(http_client, q="磁") == ["磁盤"]
    assert await _names(http_client, q="Held") == []
    for query in ("", "  "):
        assert len(await _items(http_client, q=query)) == 4


async def test_sections_tenants_and_archive(http_client):
    async with get_engine().begin() as conn:
        rows = await Rows.default(conn)
        other = await rows.add("sections")
        await rows.add("items", name="Local", serial="Shared")
        await rows.add(
            "items", name="Switch", serial="Shared", section_id=other["id"], form="device"
        )
        await rows.add(
            "items",
            name="Gone",
            serial="Shared",
            stage="disposed",
            disposition="sold",
            form="expansion",
        )
        await rows.add("items", name="Kept", serial="Shared", stage="retired", form="device")
        foreign = await Rows.second(conn)
        alien = await foreign.add("items", name=SECRET, serial="Shared", form="device")
        await foreign.add("asset_tags", tag="Foreign", item_id=alien["id"])

    assert await _names(http_client, q="Shared") == ["Local"]
    assert await _names(http_client, q="Shared", section_id=other["id"]) == ["Switch"]
    assert await _names(http_client, q="Shared", all_sections=True) == ["Local", "Switch"]
    assert await _names(http_client, q="Foreign", all_sections=True) == []
    assert await _get(http_client, "/item-counts") == {**EMPTY, "parts": 1}
    assert await _get(http_client, f"/item-counts?section_id={other['id']}") == {
        **EMPTY,
        "systems": 1,
    }
    for path in ("/items", "/item-counts"):
        _refused(
            await http_client.get(path, params={"section_id": str(alien["section_id"])}),
            404,
            "section_id",
        )
    found = await _items(http_client, q="Shared", all_sections=True, include_archived=True)
    assert [(row["name"], row["stage"], row["disposition"]) for row in found] == [
        ("Gone", "disposed", "sold"),
        ("Kept", "retired", None),
        ("Local", "in_service", None),
        ("Switch", "in_service", None),
    ]
    assert await _names(http_client, entry="expansions", include_archived=True) == ["Gone"]


async def test_visible_product_and_placement(http_client, monkeypatch):
    async with get_engine().begin() as conn:
        rows = await Rows.default(conn)
        product = await rows.add("products", name="Model")
        item = await rows.add("items", form="device", product_id=product["id"])
        await rows.add("asset_tags", item_id=item["id"], tag="Label")
        place = await rows.add("places", name="Rack")
        end = await rows.event(item["id"])
        await rows.add("placements", item_id=item["id"], closed_event_id=end["id"])
        await rows.add("placements", item_id=item["id"], place_id=place["id"], position="U12")
        await rows.add("role_periods", item_id=item["id"], role="server")
    [row] = await _items(http_client)
    assert row["name"] is None and row["asset_tag"] == "Label" and row["role"] == "server"
    assert (row["product_id"], row["product_name"]) == (str(product["id"]), "Model")
    assert (row["place_id"], row["place_name"], row["position"]) == (
        str(place["id"]),
        "Rack",
        "U12",
    )
    assert row["cost"]["reason"] == "no_acquisition" and "notes" not in row
    original = visibility.visible
    hidden = {"products", "places", "asset_tags", "role_periods"}

    def restrict(principal, model):
        query = original(principal, model)
        return query.where(False) if model.__tablename__ in hidden else query

    monkeypatch.setattr(visibility, "visible", restrict)
    [masked] = await _items(http_client)
    for key in ("product_id", "product_name", "place_id", "place_name", "position", "role"):
        assert masked[key] is None
    assert "asset_tag" not in masked
    assert await _items(http_client, q="Label") == []
    hidden.clear()
    hidden.add("placements")
    [unplaced] = await _items(http_client)
    assert unplaced["place_name"] is None and unplaced["position"] is None
    hidden.add("items")
    assert await _items(http_client) == []
    assert await _get(http_client, "/item-counts") == EMPTY


async def test_two_thousand_items_are_paged_in_sql(http_client):
    engine = get_engine()
    async with engine.begin() as conn:
        rows = await Rows.default(conn)
        ids = (
            await conn.execute(
                text("""
            INSERT INTO items (id, tenant_id, section_id, form, name, stage)
            SELECT gen_random_uuid(), :tenant, :section, 'device', 'Same', 'in_service'
            FROM generate_series(1, 2000) RETURNING id
        """),
                {"tenant": rows.tenant_id, "section": (await rows.section())["id"]},
            )
        ).scalars()
        ordered = sorted(map(str, ids))

    reads = []

    def observe(conn, cursor, statement, parameters, context, many):
        reads.append((statement, cursor.rowcount))

    event.listen(engine.sync_engine, "after_cursor_execute", observe)
    try:
        pages = [(offset, 100) for offset in range(0, 2000, 100)]
        for offset, limit in [*pages, (0, 50), (1999, 1), (2000, 50)]:
            reads.clear()
            page = await _get(http_client, f"/items?entry=systems&offset={offset}&limit={limit}")
            assert [row["id"] for row in page["items"]] == ordered[offset : offset + limit]
            assert (page["offset"], page["limit"], page["has_more"]) == (
                offset,
                limit,
                offset + limit < 2000,
            )
            assert 1 <= len(reads) <= 4
            assert all(0 <= size <= limit + 1 for _, size in reads), reads
            assert any("LIMIT" in sql and "OFFSET" in sql for sql, _ in reads)
    finally:
        event.remove(engine.sync_engine, "after_cursor_execute", observe)


async def test_list_refusals(http_client):
    for key, value in (
        ("limit", 0),
        ("limit", 101),
        ("offset", -1),
        ("offset", 2**31),
        ("entry", SECRET),
        ("parts", SECRET),
        ("section_id", SECRET),
        ("include_archived", SECRET),
        ("all_sections", SECRET),
        ("q", SECRET * 10),
    ):
        response = await http_client.get("/items", params={key: value})
        assert response.status_code == 422 and response.json()["code"] == "request.validation"
        assert response.json()["detail"][0]["loc"] == ["query", key]
        assert SECRET not in response.text
    for params, key in (
        ({"role": SECRET}, "role"),
        ({"role": SECRET + "\x00"}, "role"),
        ({"all_sections": True, "q": "  "}, "all_sections"),
        (
            {"all_sections": True, "q": "a", "section_id": "00000000-0000-0000-0000-000000000000"},
            "all_sections",
        ),
        ({"parts": "installed"}, "parts"),
        ({"all_sections": True}, "all_sections"),
        ({"q": "a", "entry": "systems", "all_sections": True}, "all_sections"),
    ):
        _refused(await http_client.get("/items", params=params), 422, key)
    response = await http_client.get("/items", params={"q": SECRET + "\x00"})
    assert response.status_code == 422 and response.json()["code"] == "request.text_unstorable"
    assert response.json()["params"] == {"field": "q"} and SECRET not in response.text


async def test_read_token_and_tag_named_counts(anon_client, admin):
    for path in ("/items", "/item-counts"):
        assert (await anon_client.get(path)).status_code == 401
    token, _ = await mint_bearer([Scope.READ], principal=admin)
    anon_client.headers["Authorization"] = "Bearer " + token
    async with get_engine().begin() as conn:
        rows = await Rows.default(conn)
        part = await rows.add("items", form="part", name="Cable")
        await rows.add("asset_tags", item_id=part["id"], tag="counts")
        owner = await rows.add("people")
        await rows.add("ownerships", item_id=part["id"], person_id=owner["id"])
    assert await _get(anon_client, "/item-counts") == {**EMPTY, "parts": 1}
    assert await _names(anon_client, q="COUNTS") == ["Cable"]
    assert (await _get(anon_client, "/items/counts"))["id"] == str(part["id"])


async def test_path_and_inherited_place(http_client, monkeypatch):
    async with get_engine().begin() as conn:
        rows = await Rows.default(conn)
        root = await rows.add("items", name="pve02", form="device")
        rack = await rows.add("places", name="Rack")
        await rows.add("placements", item_id=root["id"], place_id=rack["id"], position="U7")
        tray = await rows.add("items", name="Tray")
        board = await rows.add("items", name="Board")
        drive = await rows.add("items", name="Drive")
        bay = await rows.add("item_slots", item_id=board["id"], name="M.2 slot 2")
        top = await rows.add("item_slots", item_id=root["id"], name="Bay 1")
        for child, parent, slot in (
            (tray, root, top["id"]),
            (board, tray, None),
            (drive, board, bay["id"]),
        ):
            await rows.add(
                "installations", item_id=child["id"], parent_item_id=parent["id"], slot_id=slot
            )
        # A different former host has no bearing on today's path.
        old = await rows.add("items", name="Old", form="device")
        end = await rows.event(drive["id"])
        await rows.add(
            "installations",
            item_id=drive["id"],
            parent_item_id=old["id"],
            closed_event_id=end["id"],
        )

    statements = []

    def capture(conn, cursor, sql, parameters, context, many):
        statements.append(sql)

    engine = get_engine().sync_engine
    event.listen(engine, "before_cursor_execute", capture)
    try:
        installed = await _items(http_client, entry="parts", parts="installed")
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert len(statements) <= 5
    assert [item["name"] for item in installed] == ["Board", "Drive", "Tray"]
    expected = [
        dict(item_id=str(board["id"]), name="Board", slot_id=str(bay["id"]), slot="M.2 slot 2"),
        dict(item_id=str(tray["id"]), name="Tray", slot_id=None, slot=None),
        dict(item_id=str(root["id"]), name="pve02", slot_id=str(top["id"]), slot="Bay 1"),
    ]
    for item, start in zip(installed, (1, 0, 2), strict=True):
        assert item["path"] == expected[start:]
        assert item["root_id"] == str(root["id"])
        assert (item["place_id"], item["place_name"], item["position"]) == (
            str(rack["id"]),
            "Rack",
            "U7",
        )
    [match] = await _items(http_client, q="Drive")
    assert match == installed[1]
    path = match["path"]
    assert f"{path[0]['slot']} of {path[-1]['name']}" == "M.2 slot 2 of pve02"
    [loose] = await _items(http_client, q="Old")
    assert loose["path"] == [] and loose["root_id"] == loose["id"] and loose["place_id"] is None

    original = visibility.visible
    hidden = {bay["id"]}

    def restrict(principal, model):
        return original(principal, model).where(model.id.not_in(hidden))

    monkeypatch.setattr(visibility, "visible", restrict)
    [masked] = await _items(http_client, q="Drive")
    assert masked["path"][0] == {**expected[0], "slot_id": None, "slot": None}
    hidden.add(tray["id"])
    [masked] = await _items(http_client, q="Drive")
    for key in ("path", "root_id", "place_id", "place_name", "position"):
        assert masked[key] is None


async def test_path_cycle(http_client):
    async with get_engine().begin() as conn:
        rows = await Rows.default(conn)
        one = await rows.add("items", name="One")
        two = await rows.add("items", name="Two")
        for child, parent in ((one, two), (two, one)):
            await rows.add("installations", item_id=child["id"], parent_item_id=parent["id"])
    _refused(await http_client.get("/items?q=One"), 409, "id", "S1")


async def test_list_cost_parity(http_client, monkeypatch):
    async with get_engine().begin() as conn:
        rows = await Rows.default(conn)
        order = await rows.add("acquisitions", currency="USD")
        line = await rows.add(
            "acquisition_lines",
            acquisition_id=order["id"],
            amount_minor=450,
            ref_minor=600,
            ref_currency="AUD",
        )
        for name, amount in (("Card", 300), ("Cable", 0), ("Case", None)):
            item = await rows.add("items", name=name)
            await rows.add("ownerships", item_id=item["id"])
            await rows.add(
                "acquisition_line_items",
                line_id=line["id"],
                item_id=item["id"],
                allocated_minor=amount,
            )

    for filters in ({"entry": "parts"}, {"q": "Ca"}):
        cable, card, case = await _items(http_client, **filters)
        assert cable["cost"]["amount_minor"] == 0
        assert card["cost"]["amount"] == "3.00" and card["cost"]["snapshot"]["amount"] == "4.00"
        assert case["cost"]["amount"] is None and case["cost"]["reason"] == "unknown_share"
        for item in (cable, card, case):
            assert item["cost"] == (await _get(http_client, "/items/" + item["id"]))["cost"]

    monkeypatch.setattr(visibility, "can_read_costs", lambda principal: False)
    for filters in ({"entry": "parts"}, {"q": "Ca"}):
        masked = await _items(http_client, **filters)
        assert len(masked) == 3 and all("cost" not in row for row in masked)
        assert str(order["id"]) not in str(masked) and str(line["id"]) not in str(masked)
