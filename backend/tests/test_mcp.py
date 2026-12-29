"""Hand-curated reads through the MCP mount and the same principal's REST routes."""

from datetime import UTC, datetime
from urllib.parse import quote

import pytest
from fastmcp import Client

from app import __version__
from app.auth.mcp_auth import INJECTED_MCP_PRINCIPAL_ATTR, current_tool_principal
from app.auth.principal import Scope, administrator, session
from app.auth.registry import MCP_TOOL_SCOPES
from app.db import get_engine
from app.mcp import declarations, mcp
from app.models import Item, Role
from app.services import visibility
from tests.conftest import claim_principal, mint_bearer
from tests.db_rows import Rows
from tests.test_auth_tokens import _bearer, _enforced_mcp, _mcp_call_tool

EXPECTED_TOOLS = {
    "get_meta": set(),
    "get_item": {"record_id"},
    "get_system": {"record_id"},
    "get_acquisition": {"record_id"},
    "search": {
        "q",
        "offset",
        "limit",
        "include_archived",
        "entry",
        "parts",
        "role",
        "section_id",
        "all_sections",
    },
}


async def test_read_tools_scopes_and_frozen_arguments():
    async with Client(mcp) as client:
        tools = await client.list_tools()
    assert {t.name for t in tools} == EXPECTED_TOOLS.keys()
    assert MCP_TOOL_SCOPES == dict.fromkeys(EXPECTED_TOOLS, Scope.READ)
    for tool in tools:
        arguments = EXPECTED_TOOLS[tool.name]
        assert tool.input_schema["properties"].keys() == arguments
        held = declarations().tool(tool.name, await mcp.get_tool(tool.name))
        assert held is not None and arguments <= held.names


def test_the_server_reports_the_app_s_name_and_version():
    assert (mcp.name, mcp.version) == ("serialbox", __version__)


async def test_get_meta_matches_rest(client):
    # One function serves both surfaces — the parity is an equality.
    async with Client(mcp) as mcp_client:
        meta = (await mcp_client.call_tool("get_meta", {})).data
    assert meta == (await client.get("/meta")).json()
    assert set(meta) == {"version", "supported_interface_languages"}


async def test_a_tool_body_reads_the_caller_the_middleware_resolved(monkeypatch):
    """Every tool call resolves to a principal and its tenant before the body
    runs, and the body reads that caller rather than assuming a tenant (rule
    15). Proved with a probe tool on the shipped server, removed afterwards."""
    import uuid

    seen = []

    async def probe_caller() -> dict:
        caller = current_tool_principal()
        seen.append((caller.principal_id, caller.tenant_id))
        return {}

    principal = administrator(principal_id=uuid.uuid4(), tenant_id=uuid.uuid4())
    setattr(mcp, INJECTED_MCP_PRINCIPAL_ATTR, principal)
    monkeypatch.setitem(MCP_TOOL_SCOPES, "probe_caller", Scope.READ)
    mcp.tool(probe_caller)
    try:
        async with Client(mcp) as client:
            await client.call_tool("probe_caller", {})
    finally:
        mcp.local_provider.remove_tool("probe_caller")
    assert seen == [(principal.principal_id, principal.tenant_id)]


@pytest.fixture
async def inventory():
    """One purchase and a slotted part in a part, beside a tenant reusing a tag."""
    async with get_engine().begin() as conn:
        rows = await Rows.default(conn)
        host = await rows.add("items", name="Host", form="device")
        board = await rows.add("items", name="Board")
        card = await rows.add("items", name="Card", serial="SN_42%")
        for item in (host, board, card):
            await rows.add("ownerships", item_id=item["id"])
        await rows.add("assignments", item_id=host["id"])
        await rows.add("role_periods", item_id=host["id"], role="server")
        await rows.add("placements", item_id=host["id"], position="U3")
        await rows.add("asset_tags", item_id=host["id"], tag="Host-1")
        await rows.add("asset_tags", item_id=card["id"], tag="Card-1")
        await rows.add(
            "asset_tags",
            item_id=card["id"],
            tag="Old",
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
        await rows.add("installations", item_id=board["id"], parent_item_id=host["id"])
        slot = await rows.add("item_slots", item_id=board["id"], name="Bay")
        await rows.add(
            "installations", item_id=card["id"], parent_item_id=board["id"], slot_id=slot["id"]
        )
        receipt = await rows.add("acquisitions")
        line = await rows.add("acquisition_lines", acquisition_id=receipt["id"], amount_minor=450)
        await rows.add(
            "acquisition_line_items", line_id=line["id"], item_id=card["id"], allocated_minor=450
        )
        await rows.add("items", name="Archived", stage="retired")
        section = await rows.add("sections")
        await rows.add("items", name="Card reader", section_id=section["id"])
        other = await Rows.second(conn)
        foreign = await other.add("items", name="Other")
        await other.add("ownerships", item_id=foreign["id"])
        await other.add("asset_tags", item_id=foreign["id"], tag="CARD-1")
        await other.add(
            "asset_tags",
            item_id=foreign["id"],
            tag="Away",
            state="retired",
            retired_at=datetime.now(UTC),
        )
        away = await other.add("acquisitions")
    return dict(
        host=str(host["id"]),
        board=board["id"],
        card=str(card["id"]),
        receipt=str(receipt["id"]),
        section=str(section["id"]),
        tenant=other.tenant_id,
        foreign=str(foreign["id"]),
        away=str(away["id"]),
    )


async def _compare(client, headers, tool, *, status=200, **arguments):
    if tool == "search":
        path = "/items"
        params = {k: v for k, v in arguments.items() if v is not None}
    else:
        key = quote(arguments["record_id"], safe="")
        path = {
            "get_item": f"/items/{key}",
            "get_system": f"/items/{key}/tree",
            "get_acquisition": f"/acquisitions/{key}",
        }[tool]
        params = {}
    rest = await client.get(path, headers=headers, params=params)
    assert rest.status_code == status, rest.text
    answer = await _mcp_call_tool(client, headers, tool, arguments)
    assert "tenant_id" not in str(answer)
    if status != 200:
        assert answer["isError"] and "structuredContent" not in answer
        [error] = answer["content"]
        if status == 403:
            assert rest.json()["code"] == "auth.forbidden"
            assert (
                error["text"] == f"read is required to call {tool}; this credential holds no scope"
            )
        else:
            assert error["text"] == rest.json()["detail"]
        return
    assert not answer.get("isError"), answer
    # MCP structuredContent is an object. FastMCP wraps a top-level array.
    data = answer["structuredContent"]
    if tool == "get_system":
        data = data["result"]
    assert data == rest.json()
    return data


@pytest.mark.parametrize("scope", [Scope.READ, Scope.WRITE])
async def test_inventory_parity(inventory, scope):
    token, _ = await mint_bearer([scope])
    headers = _bearer(token)
    async with _enforced_mcp() as client:
        for ref in (inventory["card"], "cArD-1", "OLD"):
            item = await _compare(client, headers, "get_item", record_id=ref)
            assert item["id"] == inventory["card"] and item["asset_tag"] == "Card-1"
            assert item["cost"]["amount"] == "4.50" and item["position"] == "U3"
        for ref in (inventory["host"], "host-1"):
            tree = await _compare(client, headers, "get_system", record_id=ref)
            assert [(n["depth"], n["slot"]) for n in tree] == [(0, None), (1, None), (2, "Bay")]
        receipt = await _compare(client, headers, "get_acquisition", record_id=inventory["receipt"])
        assert receipt["lines"][0]["shares"][0]["item_id"] == inventory["card"]
        page = await _compare(client, headers, "search", q=" sn_42% ")
        [row] = page["items"]
        assert row["cost"] == item["cost"] and len(row["path"]) == 2


async def test_search_filters(inventory):
    token, _ = await mint_bearer([Scope.READ])
    async with _enforced_mcp() as client:
        for args, names in (
            ({}, ["Board", "Card", "Host"]),
            (dict(q=None), ["Board", "Card", "Host"]),
            (dict(q="  ", include_archived=True, limit=1, offset=1), ["Board"]),
            (dict(q="card", all_sections=True), ["Card", "Card reader"]),
            (dict(section_id=inventory["section"]), ["Card reader"]),
            (dict(entry="parts"), []),
            (dict(entry="parts", parts="installed", q="old"), ["Card"]),
            (dict(role="server"), ["Host"]),
        ):
            page = await _compare(client, _bearer(token), "search", **args)
            assert [r["name"] for r in page["items"]] == names


async def test_masked_cost(inventory, monkeypatch):
    token, _ = await mint_bearer([Scope.READ])
    # Until M3 a user has no inventory read at all. Exercise the mask separately.
    monkeypatch.setattr(visibility, "can_read_costs", lambda principal: False)
    async with _enforced_mcp() as client:
        item = await _compare(client, _bearer(token), "get_item", record_id="Card-1")
        [row] = (await _compare(client, _bearer(token), "search", q="Card"))["items"]
        for result in (item, row):
            assert "cost" not in result and inventory["receipt"] not in str(result)

        visible = visibility.visible

        def hide_board(principal, model):
            query = visible(principal, model)
            return query.where(Item.id != inventory["board"]) if model is Item else query

        monkeypatch.setattr(visibility, "visible", hide_board)
        [masked] = (await _compare(client, _bearer(token), "search", q="Card"))["items"]
        for key in ("path", "root_id", "place_id", "place_name", "position"):
            assert masked[key] is None


async def test_user_token_refused(inventory):
    uid, tenant = await claim_principal(login_name="member", role=Role.USER)
    user = session(role=Role.USER, principal_id=uid, tenant_id=tenant)
    token, _ = await mint_bearer([Scope.WRITE, Scope.SENSITIVE], principal=user)
    async with _enforced_mcp() as client:
        for tool, args in (
            ("get_item", dict(record_id="Card-1")),
            ("search", dict(q="Card")),
            ("get_system", dict(record_id="Host-1")),
            ("get_acquisition", dict(record_id=inventory["receipt"])),
        ):
            await _compare(client, _bearer(token), tool, status=403, **args)


async def test_tenant_resolution(inventory):
    uid, tenant = await claim_principal(login_name="other", tenant_id=inventory["tenant"])
    other, _ = await mint_bearer(
        [Scope.READ], principal=administrator(principal_id=uid, tenant_id=tenant)
    )
    local, _ = await mint_bearer([Scope.READ])
    async with _enforced_mcp() as client:
        for token, expected, missing, receipt in (
            (local, inventory["card"], "Away", inventory["away"]),
            (other, inventory["foreign"], "Old", inventory["receipt"]),
        ):
            headers = _bearer(token)
            item = await _compare(client, headers, "get_item", record_id="card-1")
            [root] = await _compare(client, headers, "get_system", record_id="card-1")
            [row] = (await _compare(client, headers, "search", q="card-1"))["items"]
            assert item["id"] == root["item_id"] == row["id"] == expected
            for tool in ("get_item", "get_system"):
                await _compare(client, headers, tool, status=404, record_id=missing)
                if token == local:
                    await _compare(client, headers, tool, status=409, record_id="Held")
            await _compare(client, headers, "get_acquisition", status=404, record_id=receipt)


@pytest.mark.parametrize(
    ("tool", "args", "rule"),
    [
        ("get_item", {"record_id": {"name": "private"}}, "valid string"),
        ("get_system", {"record_id": ["private"]}, "valid string"),
        ("get_acquisition", {"record_id": "private"}, "UUID"),
        ("search", {"q": "private" * 30}, "200"),
        ("search", {"entry": "private"}, "systems"),
        ("search", {"parts": "private"}, "installed"),
        ("search", {"offset": 2147483648}, "2147483647"),
        ("search", {"limit": 0}, "1"),
        ("search", {"limit": 101}, "100"),
        ("search", {"section_id": "private"}, "UUID"),
    ],
)
async def test_argument_refusals(tool, args, rule, caplog):
    from fastmcp.exceptions import ToolError

    async with Client(mcp) as client:
        with pytest.raises(ToolError) as error:
            await client.call_tool(tool, args)
    assert str(error.value).startswith(f"invalid {next(iter(args))}:")
    assert rule in str(error.value)
    assert "private" not in str(error.value) + caplog.text


async def test_service_refusals():
    token, _ = await mint_bearer([Scope.READ])
    async with _enforced_mcp() as client:
        for tool, args in (
            ("get_item", dict(record_id="bad\x00tag")),
            ("get_system", dict(record_id="bad\x00tag")),
            ("search", dict(q="bad\x00query")),
            ("search", dict(role="bad\x00role")),
            ("search", dict(parts="installed")),
            ("search", dict(all_sections=True)),
        ):
            await _compare(client, _bearer(token), tool, status=422, **args)
