"""MCP tools — thin wrappers over the same service layer the REST API uses
(rule 16), so agents hit identical business logic without any duplicated rules.

The starter template mounts the server with no domain tools (#2): `get_meta` is
the one tool, enough to prove the mount, the bearer and the per-tool scope check
end to end. Tools are hand-curated, never generated from OpenAPI (AGENTS.md →
Settled decisions), and each one declares its scope in
`app/auth/registry.MCP_TOOL_SCOPES`, or the enumeration test fails.
"""

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import mcp.types as mt
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.exceptions import ValidationError as ArgumentsRefused
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app import __version__
from app.db import session_scope
from app.exceptions import DomainError
from app.refusals import Declared, declared, schema_names, sentence
from app.schemas.base import RequestModel
from app.services.meta import instance_meta

mcp = FastMCP(
    "serialbox",
    # Left unset this reports FastMCP's own version, so a client would show the
    # framework's number wearing the app's name.
    version=__version__,
    # A tool body's unexpected exception reaches the caller as "Error calling tool
    # '<name>'", never as its text (rule 20; #34): only a `ToolError` the server built
    # carries words, and those are the refusal policy's or a service's own.
    mask_error_details=True,
    instructions=(
        "Serialbox is a self-hosted inventory for personal and household technology. "
        "This build has no inventory tools yet; get_meta reports the version."
    ),
)


class ArgumentRefusals(Middleware):
    """A tool's arguments refused as REST refuses a body (rule 20; #9): naming the
    argument and the rule, never a value the caller sent. FastMCP validates the
    arguments before the body runs and answers a failure with pydantic's own text,
    which spells each refused value (`input_value='…'`) at any depth. Outermost, so
    it sees every call's refusal; the log line FastMCP writes beside it is
    `app.log_hygiene`'s."""

    async def on_call_tool(
        self,
        context: MiddlewareContext[mt.CallToolRequestParams],
        call_next: CallNext[mt.CallToolRequestParams, object],
    ):
        try:
            return await call_next(context)
        except ArgumentsRefused as exc:
            cause = exc.__cause__
            if not isinstance(cause, ValidationError):
                raise ArgumentsRefused("invalid arguments", log_level=logging.WARNING) from None
            sent = context.message.arguments
            stated = declared(*tool_argument_schemas(context.message.name))
            refusal = sentence(cause, sent=sent, stated=stated)
            raise ArgumentsRefused(refusal, log_level=logging.WARNING) from None


mcp.add_middleware(ArgumentRefusals())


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


def tool_argument_schemas(name: str | None = None) -> list[Any]:
    """The core schema each declared tool's arguments are validated against, as
    FastMCP builds it (the function's parameters with their annotations' metadata);
    only the tool named `name` when one is. What a refusal's parameters are trusted
    from (rule 20)."""
    from fastmcp.server.dependencies import without_injected_parameters
    from fastmcp.tools.function_tool import FunctionTool
    from fastmcp.utilities.types import get_cached_typeadapter

    return [
        get_cached_typeadapter(without_injected_parameters(component.fn)).core_schema
        for component in mcp.local_provider._components.values()
        if isinstance(component, FunctionTool) and (name is None or component.name == name)
    ]


def declared_tool_parameters() -> Declared:
    """What every declared tool's arguments state: the parameters a kept record may
    show (rule 20; `app.log_hygiene`), which sees no request to check against."""
    return declared(*tool_argument_schemas())


def declared_parameter_names() -> set[str]:
    """Every name the declared tools' inputs recognise, at any depth: what a kept
    record may spell a finding's location with (rule 20; `app.log_hygiene`). Read from
    the tools FastMCP holds, so a tool registered later is included."""
    names: set[str] = set()
    for component in mcp.local_provider._components.values():
        parameters = getattr(component, "parameters", None)
        if isinstance(parameters, dict):
            names |= schema_names(parameters)
    return names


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

    Each finding is what `app.refusals` lets a refusal say (rule 20): the argument
    and the rule, never the value, as a REST 422 says it. The first write tool brings
    the test that fails on a request schema called in this module other than through
    here."""
    try:
        return schema(**fields)
    except ValidationError as exc:
        stated = declared(schema.__pydantic_core_schema__)
        raise ToolError(sentence(exc, argument, sent=fields, stated=stated)) from None


@mcp.tool
async def get_meta() -> dict:
    """Instance identity: the app version and the interface languages this build
    serves. The same function serves REST's GET /meta, so the two surfaces cannot
    disagree."""
    return (await instance_meta()).model_dump(mode="json")
