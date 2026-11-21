"""MCP tools — thin wrappers over the same service layer the REST API uses
(rule 16), so agents hit identical business logic without any duplicated rules.

The starter template mounts the server with no domain tools (#2): `get_meta` is
the one tool, enough to prove the mount, the bearer and the per-tool scope check
end to end. Tools are hand-curated, never generated from OpenAPI (AGENTS.md →
Settled decisions), and each one declares its scope in
`app/auth/registry.MCP_TOOL_SCOPES`, or the enumeration test fails.
"""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app import __version__
from app.db import session_scope
from app.exceptions import DomainError
from app.schemas.base import RequestModel
from app.services.meta import instance_meta

mcp = FastMCP(
    "serialbox",
    # Left unset this reports FastMCP's own version, so a client would show the
    # framework's number wearing the app's name.
    version=__version__,
    instructions=(
        "Serialbox is a self-hosted inventory for personal and household technology. "
        "This build has no inventory tools yet; get_meta reports the version."
    ),
)


# Per-tool scope from the registry's tool map (upstream §5.5 family 7; upstream #189): every
# `tools/call` resolves a principal — the verified bearer over HTTP, the pytest
# seam in memory — and a tool whose declared scope it lacks is refused before
# the wrapper runs. One middleware, not thirty checks.
from app.auth.mcp_auth import ToolScopeMiddleware  # noqa: E402

mcp.add_middleware(ToolScopeMiddleware(mcp))

# Test-only modern-hold instrumentation (upstream #244): off unless the environment arms
# it, so it runs after the scope check above and never in the shipped image.
# See app/mcp_hold_probe.py — it adds no tool and no route.
from app.mcp_hold_probe import hold_probe_seconds, install_hold_probe  # noqa: E402

install_hold_probe(mcp, hold_probe_seconds(os.environ))


@asynccontextmanager
async def _tool_session() -> AsyncIterator[AsyncSession]:
    """One transaction per tool call; domain errors surface as MCP tool errors."""
    try:
        async with session_scope() as session:
            yield session
    except DomainError as exc:
        raise ToolError(str(exc)) from exc


def _build[M: RequestModel](schema: type[M], argument: str | None, /, **fields: Any) -> M:
    """A request schema built inside a tool body, refused as the tool's other
    refusals are: a `ToolError` naming the argument (upstream #354).

    FastMCP validates a tool's own arguments before the body runs and names the
    field when one fails. A `ValidationError` raised *by the body* it treats as the
    server's fault, and the SDK answers it as "Invalid request parameters", naming
    nothing — so an agent could not tell which argument to correct, where REST
    answers the same value with a 422 naming the field (rule 16). `argument` is
    the tool argument `fields` came from (a wrapper object's name), or None where
    each field is an argument of its own.

    Each finding is the schema's own message, which names the rule and not the
    value: the `input` a REST 422 echoes is left out, as `_EchoResponse` leaves
    out one it cannot encode. The first write tool brings the test that fails on
    a request schema called in this module other than through here."""
    try:
        return schema(**fields)
    except ValidationError as exc:
        findings = []
        for error in exc.errors(include_url=False):
            path = ".".join(str(part) for part in (argument, *error["loc"]) if part is not None)
            message = error["msg"].removeprefix("Value error, ")
            findings.append(f"invalid {path}: {message}" if path else message)
        raise ToolError("; ".join(findings)) from None


@mcp.tool
async def get_meta() -> dict:
    """Instance identity: the app version and the interface languages this build
    serves. The same function serves REST's GET /meta, so the two surfaces cannot
    disagree."""
    return (await instance_meta()).model_dump(mode="json")
