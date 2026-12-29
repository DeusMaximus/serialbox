"""MCP tools — thin wrappers over the same service layer the REST API uses
(rule 16), so agents hit identical business logic without any duplicated rules.

Tools are hand-curated, never generated from OpenAPI (AGENTS.md →
Settled decisions), and each one declares its scope in
`app/auth/registry.MCP_TOOL_SCOPES`, or the enumeration test fails.
"""

import logging
import os
from collections.abc import AsyncIterator, Callable, Iterable, Mapping
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any
from uuid import UUID

import mcp.types as mt
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.exceptions import ValidationError as ArgumentsRefused
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app import __version__
from app.auth.mcp_auth import ToolScopeMiddleware, current_tool_principal
from app.db import session_scope
from app.exceptions import DomainError
from app.refusals import NOTHING, Declared, declared, schema_names, sentence
from app.schemas.base import RequestModel
from app.schemas.item_lists import Entry, Parts
from app.schemas.records import Limit, Name, Offset
from app.services import acquisitions, containment, item_lists, items
from app.services.meta import instance_meta
from app.services.read_snapshot import begin_read_snapshot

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
        "Use search to find items, get_item for details, get_system for installed parts "
        "and get_acquisition for a purchase. Inventory tools are read-only."
    ),
)


class ArgumentRefusals(Middleware):
    """A tool's arguments refused as REST refuses a body (rule 20; #9): naming the
    argument and the rule, never a value the caller sent. FastMCP validates the
    arguments before the body runs and answers a failure with pydantic's own text,
    which spells each refused value (`input_value='…'`) at any depth. Outermost, so
    it sees every call's refusal; the log line FastMCP writes beside it is
    `app.log_hygiene`'s.

    The parameters a refusal shows are those the snapshot holds for the tool the call
    runs, by identity (#144): the tool is resolved before the call, as FastMCP resolves
    it, and for the length of the call it is what the record kept beside a refusal is
    rendered against too (`declared_tool_parameters`)."""

    async def on_call_tool(
        self,
        context: MiddlewareContext[mt.CallToolRequestParams],
        call_next: CallNext[mt.CallToolRequestParams, object],
    ):
        held = await _held(context.message)
        reset = _CALLED.set(held)
        try:
            return await call_next(context)
        except ArgumentsRefused as exc:
            cause = exc.__cause__
            if not isinstance(cause, ValidationError):
                raise ArgumentsRefused("invalid arguments", log_level=logging.WARNING) from None
            stated = held.stated if held is not None else NOTHING
            refusal = sentence(cause, stated=stated)
            raise ArgumentsRefused(refusal, log_level=logging.WARNING) from None
        finally:
            _CALLED.reset(reset)


#: The tool the call in flight runs, as the snapshot holds it, or None when it holds no
#: such tool (#144). `ArgumentRefusals` sets it around each call; the record FastMCP keeps
#: beside a refused call is written inside the call, and reads it.
_CALLED: ContextVar["HeldTool | None"] = ContextVar("serialbox_called_tool", default=None)


async def _held(message: mt.CallToolRequestParams) -> "HeldTool | None":
    """The tool a call runs, when the snapshot holds it by identity (#144): resolved by
    name as FastMCP resolves a call that names no version, then held only when it is the
    tool the snapshot took under that name (`Declarations.tool`). None for any other,
    and for a call that names a version: the snapshot holds one tool per name and no
    version, so it cannot say which of several the call runs."""
    if message.meta:
        return None
    return declarations().tool(message.name, await mcp.get_tool(message.name))


mcp.add_middleware(ArgumentRefusals())


# Per-tool scope from the registry's tool map (upstream §5.5 family 7; upstream #189): every
# `tools/call` resolves a principal — the verified bearer over HTTP, the pytest
# seam in memory — and a tool whose declared scope it lacks is refused before
# the wrapper runs. One middleware, not thirty checks.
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


def _identity(component: Any) -> Any:
    """What makes a tool the tool it is (#144): the function it was made from, never the
    component FastMCP wraps it in, which a factory that builds its components anew makes
    again for the same function."""
    return getattr(component, "fn", None)


@dataclass(frozen=True)
class HeldTool:
    """A tool as the snapshot holds it (#144): the function it was made from, which is
    what makes it this tool, and the constants its arguments state.

    "The same tool" is the function, not the component FastMCP wraps it in: a tool
    registered again from the same function, as a factory that builds its components
    anew would, is the same tool, and one made from another function under the same
    name is not."""

    #: The function the tool was made from, held by identity.
    fn: Callable[..., Any]
    #: What its arguments state: the parameters its refusal, and the record kept beside
    #: it, may show.
    stated: Declared
    #: Every name its inputs declare, at any depth: what the record kept beside its
    #: refusal may spell a finding's location with.
    names: frozenset[str]


@dataclass(frozen=True)
class Declarations:
    """What the server declared before its first request (rule 20; #67): the only
    source a refusal's parameters, and a kept record's location names, come from.

    Built once, by `freeze_declarations`, when the app is built, and read-only after: a
    tool, a model or a core schema that appears or changes later adds nothing to it.
    Each part holds the constants `app.refusals.declared` copied out, never a schema to
    read again."""

    #: Each tool FastMCP held, by its name, with the function it was made from and what
    #: its arguments state (`HeldTool`).
    tools: Mapping[str, HeldTool]
    #: Each request model a tool body may build (`_build`), by identity, with what it
    #: states.
    models: Mapping[int, tuple[type, Declared]]

    def model(self, schema: Any) -> Declared | None:
        """What `schema` states, when it is the very class the snapshot holds; None for
        any other object, a class of the same name included."""
        entry = self.models.get(id(schema))
        return entry[1] if entry is not None and entry[0] is schema else None

    def tool(self, name: str, component: Any) -> HeldTool | None:
        """The tool held under `name`, when `component` is made from the very function
        the snapshot holds there; None for any other object, a tool registered later
        under the same name included (#144)."""
        entry = self.tools.get(name)
        return entry if entry is not None and _identity(component) is entry.fn else None


#: What the server trusts before it has frozen its declarations: nothing.
NONE_DECLARED = Declarations(tools=MappingProxyType({}), models=MappingProxyType({}))

_declarations: Declarations = NONE_DECLARED


def read_declarations(models: Iterable[type] | None = None) -> Declarations:
    """What the tools FastMCP holds now and the request models the code defines now
    (or `models`) declare, copied into a new snapshot. `freeze_declarations` installs
    the server's one; a test that models a tool or a model declared at startup builds
    its own here."""
    from fastmcp.server.dependencies import without_injected_parameters
    from fastmcp.tools.function_tool import FunctionTool
    from fastmcp.utilities.types import get_cached_typeadapter

    tools: dict[str, HeldTool] = {}
    for component in mcp.local_provider._components.values():
        if isinstance(component, FunctionTool):
            adapter = get_cached_typeadapter(without_injected_parameters(component.fn))
            parameters = component.parameters if isinstance(component.parameters, dict) else {}
            tools[component.name] = HeldTool(
                fn=_identity(component),
                stated=declared(adapter.core_schema),
                names=frozenset(schema_names(parameters)),
            )
    chosen = request_models() if models is None else list(models)
    return Declarations(
        tools=MappingProxyType(tools),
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
    """What the arguments of the tool the call in flight runs state, when the snapshot
    holds that tool by identity: the parameters the record kept beside its refusal may
    show (rule 20; `app.log_hygiene`). Nothing outside a call, and nothing for a tool
    the snapshot does not hold, one registered later under a declared tool's name
    included (#144)."""
    held = _CALLED.get()
    return held.stated if held is not None else NOTHING


def declared_parameter_names() -> frozenset[str]:
    """Every name the inputs of the tool the call in flight runs recognise, at any
    depth, when the snapshot holds that tool by identity: what the record kept beside
    its refusal may spell a finding's location with (rule 20; `app.log_hygiene`). None
    outside a call, or for a tool the snapshot does not hold (#144)."""
    held = _CALLED.get()
    return held.names if held is not None else frozenset()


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


@asynccontextmanager
async def _read_session() -> AsyncIterator[AsyncSession]:
    """As on REST, pin the snapshot before the first service read."""
    async with _tool_session() as session:
        await begin_read_snapshot(session)
        yield session


@mcp.tool
async def get_item(record_id: str) -> dict:
    """Read one item by UUID or current or retired asset tag, including its
    location, assignee and own cost where visible."""
    async with _read_session() as session:
        item = await items.read(session, current_tool_principal(), record_id)
        return item.model_dump(mode="json", exclude_unset=True)


@mcp.tool
async def search(
    q: Name | None = None,
    offset: Offset = 0,
    limit: Limit = 50,
    include_archived: bool = False,
    section_id: UUID | None = None,
    entry: Entry | None = None,
    parts: Parts | None = None,
    role: str | None = None,
    all_sections: bool = False,
) -> dict:
    """Find items by literal substring of name, serial or current or retired tag,
    ignoring case. Omit q to list. Defaults to Devices. Use all_sections with a
    nonblank q and no entry or section_id. Only the parts entry takes parts
    (default spare). Advance offset by limit while has_more is true."""
    async with _read_session() as session:
        page = await item_lists.page(
            session,
            current_tool_principal(),
            q=q,
            offset=offset,
            limit=limit,
            include_archived=include_archived,
            section_id=section_id,
            entry=entry,
            parts=parts,
            role=role,
            all_sections=all_sections,
        )
        return page.model_dump(mode="json", exclude_unset=True)


@mcp.tool
async def get_system(record_id: str) -> list[dict]:
    """Read the installation tree by item UUID or current or retired asset tag.
    The starting item is at depth zero. Each part names its parent and slot."""
    async with _read_session() as session:
        nodes = await containment.composition(session, current_tool_principal(), record_id)
        return [node.model_dump(mode="json") for node in nodes]


@mcp.tool
async def get_acquisition(record_id: UUID) -> dict:
    """Read an acquisition by UUID, including its lines, amounts and item shares."""
    async with _read_session() as session:
        receipt = await acquisitions.read(session, current_tool_principal(), record_id)
        return receipt.model_dump(mode="json")
