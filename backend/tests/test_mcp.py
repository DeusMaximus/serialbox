"""The MCP mount with no domain tools (#2): one read tool, enough to prove the
mount, the per-tool scope check and the REST parity end to end. Tools arrive
with M1, hand-curated, each declaring its scope in the registry."""

from fastmcp import Client

from app import __version__
from app.auth.mcp_auth import INJECTED_MCP_PRINCIPAL_ATTR, current_tool_principal
from app.auth.principal import Scope, administrator
from app.auth.registry import MCP_TOOL_SCOPES
from app.mcp import mcp

#: The tools the starter template ships, as a literal.
EXPECTED_TOOLS = {"get_meta"}


async def test_the_template_exposes_its_one_tool_and_no_domain_tool():
    async with Client(mcp) as client:
        tools = await client.list_tools()
    assert {t.name for t in tools} == EXPECTED_TOOLS
    assert set(MCP_TOOL_SCOPES) == EXPECTED_TOOLS
    assert MCP_TOOL_SCOPES["get_meta"] is Scope.READ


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
