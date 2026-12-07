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
from collections.abc import AsyncIterator, Iterable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from types import MappingProxyType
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
from app.refusals import NOTHING, Declared, declared, schema_names, sentence, union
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
            stated = declarations().tools.get(context.message.name, NOTHING)
            refusal = sentence(cause, stated=stated)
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


def request_models() -> list[type[RequestModel]]:
    """Every request model the code defines now: each subclass of `RequestModel`, at
    any depth."""
    found: list[type[RequestModel]] = []
    pending = list(RequestModel.__subclasses__())
    while pending:
        model = pending.pop()
        if model not in found:
            found.append(model)
            pending.extend(model.__subclasses__())
    return found


@dataclass(frozen=True)
class Declarations:
    """What the server declared before its first request (rule 20; #67): the only
    source a refusal's parameters, and a kept record's location names, come from.

    Built once, by `freeze_declarations`, when the app is built, and read-only after: a
    tool, a model or a core schema that appears or changes later adds nothing to it.
    Each part holds the constants `app.refusals.declared` copied out, never a schema to
    read again."""

    #: What each tool's arguments state, by the tool's name.
    tools: Mapping[str, Declared]
    #: What every tool's arguments state together: what a kept record, which never knows
    #: which call it was written beside, may show.
    every_tool: Declared
    #: Every name the tools' inputs declare, at any depth: what a kept record may spell
    #: a finding's location with.
    names: frozenset[str]
    #: Each request model a tool body may build (`_build`), by identity, with what it
    #: states.
    models: Mapping[int, tuple[type, Declared]]

    def model(self, schema: Any) -> Declared | None:
        """What `schema` states, when it is the very class the snapshot holds; None for
        any other object, a class of the same name included."""
        entry = self.models.get(id(schema))
        return entry[1] if entry is not None and entry[0] is schema else None


#: What the server trusts before it has frozen its declarations: nothing.
NONE_DECLARED = Declarations(
    tools=MappingProxyType({}),
    every_tool=NOTHING,
    names=frozenset(),
    models=MappingProxyType({}),
)

_declarations: Declarations = NONE_DECLARED


def read_declarations(models: Iterable[type] | None = None) -> Declarations:
    """What the tools FastMCP holds now and the request models the code defines now
    (or `models`) declare, copied into a new snapshot. `freeze_declarations` installs
    the server's one; a test that models a tool or a model declared at startup builds
    its own here."""
    from fastmcp.server.dependencies import without_injected_parameters
    from fastmcp.tools.function_tool import FunctionTool
    from fastmcp.utilities.types import get_cached_typeadapter

    tools: dict[str, Declared] = {}
    names: set[str] = set()
    for component in mcp.local_provider._components.values():
        if isinstance(component, FunctionTool):
            adapter = get_cached_typeadapter(without_injected_parameters(component.fn))
            tools[component.name] = declared(adapter.core_schema)
        parameters = getattr(component, "parameters", None)
        if isinstance(parameters, dict):
            names |= schema_names(parameters)
    chosen = request_models() if models is None else list(models)
    return Declarations(
        tools=MappingProxyType(tools),
        every_tool=union(*tools.values()),
        names=frozenset(names),
        models=MappingProxyType(
            {id(model): (model, declared(model.__pydantic_core_schema__)) for model in chosen}
        ),
    )


def freeze_declarations() -> Declarations:
    """Fix what the server declares, once: `app.main.create_app` calls this when it
    builds the app, before any request. A later call changes nothing and returns the
    snapshot already fixed."""
    global _declarations
    if _declarations is NONE_DECLARED:
        _declarations = read_declarations()
    return _declarations


def declarations() -> Declarations:
    """The server's snapshot of what it declares (`NONE_DECLARED` until it is fixed)."""
    return _declarations


def declared_tool_parameters() -> Declared:
    """What every declared tool's arguments state: the parameters a kept record may
    show (rule 20; `app.log_hygiene`), from the snapshot."""
    return declarations().every_tool


def declared_parameter_names() -> frozenset[str]:
    """Every name the declared tools' inputs recognise, at any depth: what a kept
    record may spell a finding's location with (rule 20; `app.log_hygiene`), from the
    snapshot, so a tool registered later adds none."""
    return declarations().names


@asynccontextmanager
async def _tool_session() -> AsyncIterator[AsyncSession]:
    """One transaction per tool call; domain errors surface as MCP tool errors."""
    try:
        async with session_scope() as session:
            yield session
    except DomainError as exc:
        raise ToolError(str(exc)) from exc


#: What a tool body that hands `_build` a class the server did not declare is answered
#: with (#67): a fixed sentence, naming nothing the call carried.
UNDECLARED_MODEL = "This tool built a request the server does not declare"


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

    `schema` is a request model the server declared (`Declarations.models`), by
    identity: any other class, one a tool body made from an argument included, is
    refused with `UNDECLARED_MODEL` before it is called (#67). A choice that depends on
    data is checked in the service, with a registered sentence, never by a schema built
    for the request. Each finding is what `app.refusals` lets a refusal say (rule 20):
    the argument and the rule, never the value, as a REST 422 says it, with only the
    parameters the snapshot holds for `schema`. The first write tool brings the test
    that fails on a request schema called in this module other than through here."""
    stated = declarations().model(schema)
    if stated is None:
        raise ToolError(UNDECLARED_MODEL)
    try:
        return schema(**fields)
    except ValidationError as exc:
        raise ToolError(sentence(exc, argument, stated=stated)) from None


@mcp.tool
async def get_meta() -> dict:
    """Instance identity: the app version and the interface languages this build
    serves. The same function serves REST's GET /meta, so the two surfaces cannot
    disagree."""
    return (await instance_meta()).model_dump(mode="json")
