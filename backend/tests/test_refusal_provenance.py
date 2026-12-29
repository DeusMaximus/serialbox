"""Rule 20's provenance and output contract (#34).

The contract goes by where the text ends up (the owner's answers on #34): what goes
back only to the caller who sent it may name the caller's own keys, and what the server
keeps holds only server-owned text. Each part of a refusal is server-owned because of
how it was made (`app/refusals.py`), never because of the name it travels under. This
file holds what #34 added, driven with the shared fixture
(`tests/fixtures/credential_shapes.json`, its shapes and its malformed envelopes):

- The MCP transport: a malformed JSON-RPC envelope is refused with its code and its
  envelope and without the secret, and still names its fields; an identifier the server
  does not hold (a tool name, a resource URI, a prompt name, a method, a session ID, a
  protocol version) is refused without it; a tool body's unexpected exception is masked.
  Each in the response and in every log line at DEBUG.
- Provenance: a custom error raised under pydantic's own type name, pydantic's own
  error raised by a validator, a `Literal` built from another field, a custom type's
  parameter: none reaches a refusal. Registered rules keep their words, and every
  validator a request schema runs is registered.
- Path components: `loc` names the caller's key in the response and in no kept record;
  the access log keeps the path and drops the query; `security_event.target` is a route
  template or `unrouted`, read back from the final persisted row.
- The MCP libraries' log records: unregistered words withheld, registered ones with
  their arguments' policies, exceptions as frames and types.
"""

import json
import logging
import re
import sys
import uuid
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Any, Literal

import pytest
from fastapi import Body, Depends, Query
from fastapi.dependencies.utils import get_dependant
from fastmcp import Client
from fastmcp.exceptions import ToolError
from fastmcp.server.dependencies import without_injected_parameters
from fastmcp.utilities.types import get_cached_typeadapter
from httpx import ASGITransport, AsyncClient
from pydantic import AfterValidator, BaseModel, Field, TypeAdapter, model_validator
from pydantic_core import PydanticCustomError, PydanticKnownError
from sqlalchemy import select, text
from starlette.requests import Request

from app.auth.principal import Scope
from app.auth.registry import MCP_TOOL_SCOPES, iter_effective_routes
from app.db import get_sessionmaker
from app.log_hygiene import PrivateLogRecords
from app.main import app, create_app
from app.mcp import _build, mcp
from app.models import SecurityEvent
from app.schemas.auth import TokenCreate
from app.services import audit
from app.services.text import UNSTORABLE_MESSAGE
from tests import test_ingress as ingress
from tests.declared import declare_at_startup, declare_routes
from tests.test_auth_tokens import (
    INITIALIZE,
    MCP_HEADERS,
    _enforced_mcp,
    _mint_direct,
    _revoke_direct,
    _sse_json,
)
from tests.test_refusal_redaction import (
    _FIXTURE,
    INITIALIZED,
    SECRET,
    SECRET_NUMBER,
    SHAPE_VALUES,
    TEXT_SHAPES,
    _echoes,
    _every_log_line,
    _place,
)
from tests.test_unstorable_text import _mcp_tools, _request_models

REPO = Path(__file__).resolve().parents[2]

# Literals, not the fix's constants, so the file imports on a tree without them and a
# negative control measures the assertions (testing-and-review.md, step 10).
UNRECOGNISED_KEY = "<unrecognised key>"
UNRECOGNISED_VERSION = "unrecognised"
UNREGISTERED = "Invalid value"
UNREGISTERED_TYPE = "unregistered"
UNROUTED = "unrouted"
WITHHELD = "MCP library diagnostic at %s; its words are withheld (rule 20)"


def _no_line_echoes(lines: list[str]) -> None:
    echoed = [line for line in lines if _echoes(line)]
    assert not echoed, echoed[:3]


async def _events_echo() -> list[str]:
    async with get_sessionmaker()() as session:
        rows = (await session.execute(text("SELECT * FROM security_event"))).all()
    return [str(tuple(row)) for row in rows if _echoes(str(tuple(row)))]


# --- the MCP transport ----------------------------------------------------------------


async def _bearer() -> dict[str, str]:
    raw, _ = await _mint_direct(scopes=(Scope.READ,))
    return {"Authorization": f"Bearer {raw}"}


async def _session(client: AsyncClient, bearer: dict[str, str]) -> dict[str, str]:
    init = await client.post("/mcp/", json=INITIALIZE, headers={**MCP_HEADERS, **bearer})
    assert init.status_code == 200, init.text
    common = {**MCP_HEADERS, **bearer, "mcp-session-id": init.headers["mcp-session-id"]}
    ack = await client.post("/mcp/", json=INITIALIZED, headers=common)
    assert ack.status_code == 202, ack.text
    return common


def _messages(resp) -> list[dict]:
    """The JSON-RPC messages of a response, whether a JSON body or an event stream."""
    if resp.headers.get("content-type", "").startswith("text/event-stream"):
        return _sse_json(resp.text)
    parsed = resp.json()
    return parsed if isinstance(parsed, list) else [parsed]


ENVELOPES = [
    pytest.param(_place(entry["body"]), entry["code"], id=entry["id"])
    for entry in _FIXTURE["envelopes"]
]


def test_the_fixture_s_envelopes_are_the_issue_s():
    """Absent fields, a wrong `jsonrpc` and scalar `params`, each carrying a secret; read
    from the file, so no mutant can empty the parametrize."""
    ids = {entry["id"] for entry in _FIXTURE["envelopes"]}
    assert {"absent fields", "wrong jsonrpc", "scalar params"} <= ids
    assert all(
        SECRET in json.dumps(param.values[0]) or "271828" in json.dumps(param.values[0])
        for param in ENVELOPES
    )


@pytest.mark.parametrize(("body", "code"), ENVELOPES)
async def test_a_malformed_envelope_is_refused_with_its_code_and_without_the_secret(
    anon_client, body, code
):
    bearer = await _bearer()
    with _every_log_line() as lines:
        async with _enforced_mcp() as client:
            common = await _session(client, bearer)
            alone = await client.post("/mcp/", json=body, headers={**MCP_HEADERS, **bearer})
            inside = await client.post("/mcp/", json=body, headers=common)
    for resp in (alone, inside):
        assert not _echoes(resp.text), resp.text[:400]
        [message] = _messages(resp)
        assert message["jsonrpc"] == "2.0"
        assert set(message["error"]) == {"code", "message"}, message
    [message] = _messages(inside)
    assert message["error"]["code"] == code
    _no_line_echoes(lines)


async def test_an_envelope_refusal_still_names_its_fields(anon_client):
    """The control: the policy renders the SDK's refusal, it does not blank it."""
    bearer = await _bearer()
    async with _enforced_mcp() as client:
        wrong = await client.post(
            "/mcp/",
            json={"jsonrpc": "1.0", "id": 1, "method": "ping"},
            headers={**MCP_HEADERS, **bearer},
        )
        scalar = await client.post(
            "/mcp/",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": "x"},
            headers={**MCP_HEADERS, **bearer},
        )
    assert wrong.status_code == 400
    assert wrong.json()["id"] is None
    assert wrong.json()["error"]["code"] == -32602
    assert wrong.json()["error"]["message"].startswith(
        "Validation error: invalid JSONRPCRequest.jsonrpc: Input should be '2.0'; "
    )
    assert (
        "invalid JSONRPCRequest.params: Input should be a valid dictionary"
        in (scalar.json()["error"]["message"])
    )


async def test_a_well_formed_request_is_answered_as_before(anon_client):
    """The control on the other side: a result passes through untouched, and a fixed
    library sentence stands."""
    bearer = await _bearer()
    async with _enforced_mcp() as client:
        common = await _session(client, bearer)
        listed = await client.post(
            "/mcp/", json={"jsonrpc": "2.0", "id": 5, "method": "tools/list"}, headers=common
        )
        gone = await client.post(
            "/mcp/",
            json={"jsonrpc": "2.0", "id": 6, "method": "ping"},
            headers={**MCP_HEADERS, **bearer, "mcp-session-id": uuid.uuid4().hex},
        )
    [result] = _messages(listed)
    assert sorted(tool["name"] for tool in result["result"]["tools"]) == [
        "get_acquisition",
        "get_item",
        "get_meta",
        "get_system",
        "search",
    ]
    assert gone.status_code == 404
    assert gone.json()["error"] == {"code": -32600, "message": "Session not found"}


#: Each identifier the server may not hold, in the request that names it.
IDENTIFIERS = [
    pytest.param("tools/call", {"name": SECRET, "arguments": {}}, id="a tool name"),
    pytest.param("resources/read", {"uri": f"x://{SECRET}"}, id="a resource URI"),
    pytest.param("prompts/get", {"name": SECRET}, id="a prompt name"),
    pytest.param("prompts/get", {"name": SECRET, "arguments": {"a": SECRET}}, id="a prompt's"),
    pytest.param(SECRET, {}, id="a method"),
]


@pytest.mark.parametrize(("method", "params"), IDENTIFIERS)
async def test_an_identifier_the_server_does_not_hold_is_refused_without_it(
    anon_client, method, params
):
    bearer = await _bearer()
    with _every_log_line() as lines:
        async with _enforced_mcp() as client:
            common = await _session(client, bearer)
            resp = await client.post(
                "/mcp/",
                json={"jsonrpc": "2.0", "id": 9, "method": method, "params": params},
                headers=common,
            )
    assert not _echoes(resp.text), resp.text[:400]
    [message] = _messages(resp)
    assert message["id"] == 9
    if "error" in message:
        assert "data" not in message["error"]
    else:
        assert message["result"]["isError"] is True
    _no_line_echoes(lines)


@pytest.mark.parametrize("verb", ["POST", "GET", "DELETE"])
async def test_a_session_id_the_server_does_not_hold_is_refused_without_it(anon_client, verb):
    """The SDK refuses it with a fixed body, and logs it at INFO already formatted into
    its message: an unregistered record, whose words are withheld."""
    bearer = await _bearer()
    with _every_log_line() as lines:
        async with _enforced_mcp() as client:
            resp = await client.request(
                verb,
                "/mcp/",
                json={"jsonrpc": "2.0", "id": 1, "method": "ping"} if verb == "POST" else None,
                headers={**MCP_HEADERS, **bearer, "mcp-session-id": SECRET},
            )
    assert resp.status_code == 404
    assert not _echoes(resp.text)
    assert any(line.startswith("MCP library diagnostic at mcp.") for line in lines)
    _no_line_echoes(lines)


async def test_a_protocol_version_the_server_does_not_hold_is_refused_without_it(anon_client):
    """The modern transport names the versions it supports, and names back the one
    requested only when it is a version the SDK knows."""
    bearer = await _bearer()
    meta = {
        "io.modelcontextprotocol/protocolVersion": SECRET,
        "io.modelcontextprotocol/clientCapabilities": {},
    }
    with _every_log_line() as lines:
        async with _enforced_mcp() as client:
            resp = await client.post(
                "/mcp/",
                json={"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {"_meta": meta}},
                headers={
                    **MCP_HEADERS,
                    **bearer,
                    "mcp-protocol-version": SECRET,
                    "mcp-method": "tools/list",
                },
            )
    assert not _echoes(resp.text), resp.text[:400]
    [message] = _messages(resp)
    assert message["error"]["code"] == -32022
    from mcp_types.version import MODERN_PROTOCOL_VERSIONS

    assert message["error"]["data"] == {
        "supported": list(MODERN_PROTOCOL_VERSIONS),
        "requested": UNRECOGNISED_VERSION,
    }
    _no_line_echoes(lines)


async def _raises(note: str) -> dict:
    raise RuntimeError(f"failed while reading {note}")


async def _takes_a_mapping(values: dict[str, int]) -> dict:
    return {}


class _Derived(BaseModel):
    """A schema built from a request: `choice` must be one of `allowed`, so the error
    pydantic raises names `allowed`'s values as its own `expected`."""

    allowed: list[str]
    choice: str

    @model_validator(mode="after")
    def _choice_is_allowed(self):
        TypeAdapter(Literal[tuple(self.allowed)]).validate_python(self.choice)  # type: ignore[misc]
        return self


class _DerivedNumbers(BaseModel):
    """The same, with numbers: a PIN is a number, and pydantic spells it in `expected`."""

    allowed: list[int]
    choice: int

    @model_validator(mode="after")
    def _choice_is_allowed(self):
        TypeAdapter(Literal[tuple(self.allowed)]).validate_python(self.choice)  # type: ignore[misc]
        return self


class _DerivedKeys(BaseModel):
    """The same, its members the keys of a mapping the caller sent: only a search of the
    request's keys, at depth, finds them."""

    allowed: dict[str, int]
    choice: str

    @model_validator(mode="after")
    def _choice_is_allowed(self):
        TypeAdapter(Literal[tuple(self.allowed)]).validate_python(self.choice)  # type: ignore[misc]
        return self


async def _takes_a_derived(data: _Derived) -> dict:
    return {}


@pytest.fixture
def probe_tools(monkeypatch):
    names = []
    for fn in (_raises, _takes_a_mapping, _takes_a_derived):
        monkeypatch.setitem(MCP_TOOL_SCOPES, fn.__name__, Scope.READ)
        mcp.tool(fn)
        names.append(fn.__name__)
    declare_at_startup(monkeypatch)
    yield
    for name in names:
        mcp.local_provider.remove_tool(name)


async def _tool_refusal(client: Client, name: str, arguments: dict) -> str:
    with pytest.raises(ToolError) as caught:
        await client.call_tool(name, arguments)
    return str(caught.value)


async def test_a_tool_body_s_exception_is_masked(probe_tools):
    with _every_log_line() as lines:
        async with Client(mcp) as client:
            refusal = await _tool_refusal(client, "_raises", {"note": SECRET})
    assert refusal == "Error calling tool '_raises'"
    # FastMCP logs the exception: its frames and type stay, its message goes.
    assert any("builtins.RuntimeError: <omitted>" in line for line in lines)
    _no_line_echoes(lines)


async def test_a_tool_argument_s_key_is_named_to_the_caller_and_kept_as_a_marker(probe_tools):
    """`loc` names the caller's key in the response (a tool's refusal goes back only to
    the caller), and FastMCP's log line spells it as the marker."""
    with _every_log_line() as lines:
        async with Client(mcp) as client:
            refusal = await _tool_refusal(client, "_takes_a_mapping", {"values": {SECRET: "x"}})
    assert refusal == (
        f"invalid values.{SECRET}: Input should be a valid integer, unable to parse string as "
        "an integer"
    )
    [line] = [line for line in lines if line.startswith("Invalid arguments for tool")]
    assert line.startswith("Invalid arguments for tool '_takes_a_mapping': ")
    assert f"('values', '{UNRECOGNISED_KEY}')" in line
    _no_line_echoes(lines)


async def test_a_tool_argument_s_schema_built_from_the_request_echoes_nothing(probe_tools):
    async with Client(mcp) as client:
        refusal = await _tool_refusal(
            client, "_takes_a_derived", {"data": {"allowed": [SECRET], "choice": "other"}}
        )
    assert not _echoes(refusal), refusal
    assert refusal == "invalid data: Input should be …"


# --- provenance: what a parameter and a sentence are made from ---------------------------


def _collides(value: str) -> str:
    # A custom error under pydantic's own type name, its parameter the value (#30's
    # review, finding 3).
    raise PydanticCustomError("literal_error", "Invalid value", {"expected": value})


def _known(value: str) -> str:
    # Pydantic's own error, raised by a validator with the value as its parameter:
    # indistinguishable at runtime from the one the schema raises.
    raise PydanticKnownError("literal_error", {"expected": value})


def _bounded(value: str) -> str:
    # A custom type whose parameter is no value of the caller's: still not the schema's.
    raise PydanticCustomError("probe_bound", "at most {limit} of these", {"limit": 4})


def _custom_type(value: str) -> str:
    # A custom error whose type is the input itself (the round's finding 2, second half).
    raise PydanticCustomError(value, "Invalid value")


#: A rule with a registered parameter, for the probe below: the error is built as
#: `Rule.error` builds it, so the file imports on a tree without the registry.
_EVEN = ("probe_even", "must be even and at most {most}")


def _even(value: int) -> int:
    if value % 2:
        raise PydanticCustomError(*_EVEN, {"most": 8})
    return value


class _Provenance(BaseModel):
    collided: Annotated[str, AfterValidator(_collides)] | None = None
    known: Annotated[str, AfterValidator(_known)] | None = None
    bounded: Annotated[str, AfterValidator(_bounded)] | None = None
    even: Annotated[int, AfterValidator(_even)] | None = None
    derived: _Derived | None = None
    numbers: _DerivedNumbers | None = None
    keyed: _DerivedKeys | None = None
    typed: Annotated[str, AfterValidator(_custom_type)] | None = None
    values: dict[str, int] | None = None
    style: Literal["short", "long"] | None = None


#: The probe rule's registered value (#67: a rule registers its values).
_EVEN_MOST = {"most": 8}


@pytest.fixture
async def probe(monkeypatch):
    from app import refusals

    if hasattr(refusals, "RULES"):  # absent on a tree without the registry
        rule = refusals.Rule(*_EVEN, params=_EVEN_MOST)
        monkeypatch.setattr(refusals, "RULES", MappingProxyType({**refusals.RULES, _EVEN[0]: rule}))
    probe_app = create_app()

    @probe_app.post("/probe")
    async def probe_route(body: _Provenance) -> dict:
        return {}

    declare_routes(probe_app)

    async with AsyncClient(
        transport=ASGITransport(app=probe_app, raise_app_exceptions=False),
        base_url="http://test",
    ) as client:
        yield client


async def _refused(client, body) -> dict:
    resp = await client.post("/probe", json=body)
    assert resp.status_code == 422, resp.text
    assert not _echoes(resp.text), resp.text
    [finding] = resp.json()["detail"]
    return finding


@pytest.mark.parametrize("field", ["collided", "known"])
async def test_pydantic_s_own_type_name_does_not_make_a_parameter_the_schema_s(probe, field):
    assert await _refused(probe, {field: SECRET}) == {
        "type": "literal_error",
        "loc": ["body", field],
        "msg": "Input should be …",
    }


async def test_a_literal_built_from_another_field_echoes_nothing(probe):
    """The secret is in `allowed`, which no finding was raised on: no declaration states
    it, so it is withheld (#67; the backstop that used to find it in the request is
    gone)."""
    finding = await _refused(probe, {"derived": {"allowed": [SECRET], "choice": "other"}})
    assert finding == {
        "type": "literal_error",
        "loc": ["body", "derived"],
        "msg": "Input should be …",
    }


async def test_a_literal_built_from_another_field_s_numbers_echoes_nothing(probe):
    finding = await _refused(
        probe, {"numbers": {"allowed": [SECRET_NUMBER], "choice": SECRET_NUMBER + 1}}
    )
    assert finding == {
        "type": "literal_error",
        "loc": ["body", "numbers"],
        "msg": "Input should be …",
    }


@pytest.mark.parametrize("value", [pytest.param("q", id="short"), pytest.param(SECRET, id="long")])
async def test_a_literal_built_from_a_mapping_s_keys_echoes_nothing(probe, value):
    """A key nested two levels down is the only place the parameter's text came from:
    the search that used to find it there is gone, and no declaration states it (#67)."""
    finding = await _refused(probe, {"keyed": {"allowed": {value: 1}, "choice": "other"}})
    assert finding == {
        "type": "literal_error",
        "loc": ["body", "keyed"],
        "msg": "Input should be …",
    }


async def test_a_custom_type_shows_no_parameter_and_no_words_of_its_own(probe):
    assert await _refused(probe, {"bounded": "x"}) == {
        "type": UNREGISTERED_TYPE,
        "loc": ["body", "bounded"],
        "msg": UNREGISTERED,
    }


async def test_a_registered_rule_shows_its_words_and_its_parameters(probe):
    assert await _refused(probe, {"even": 3}) == {
        "type": "probe_even",
        "loc": ["body", "even"],
        "msg": "must be even and at most 8",
        "ctx": {"most": 8},
    }


async def test_a_declared_literal_still_names_what_it_expects(probe):
    """The control: the schema's own parameter, with nothing the caller sent in it."""
    assert await _refused(probe, {"style": "sideways"}) == {
        "type": "literal_error",
        "loc": ["body", "style"],
        "msg": "Input should be 'short' or 'long'",
        "ctx": {"expected": "'short' or 'long'"},
    }


@pytest.mark.parametrize(("name", "shape"), SHAPE_VALUES)
async def test_no_shape_reaches_a_probe_field(probe, name, shape):
    for field in ("collided", "known", "bounded", "even", "derived", "style"):
        resp = await probe.post("/probe", json={field: shape})
        assert resp.status_code == 422, f"{name} {field}: {resp.text[:200]}"
        assert not _echoes(resp.text), f"{name} {field}: {resp.text[:300]}"


def test_a_schema_built_in_a_tool_body_from_the_request_echoes_nothing(monkeypatch):
    declare_at_startup(monkeypatch, _Provenance)
    with pytest.raises(ToolError) as caught:
        _build(_Provenance, "data", derived={"allowed": [SECRET], "choice": "other"})
    assert str(caught.value) == "invalid data.derived: Input should be …"


def test_a_registered_rule_s_error_carries_its_registered_values_only():
    """#67: a rule registers its values, not only its parameters' names. Its error is
    built from them, and a value that is not a constant is refused where the rule is
    declared."""
    from app.refusals import Rule

    error = Rule(*_EVEN, params=_EVEN_MOST).error()
    assert (error.type, error.context) == (_EVEN[0], _EVEN_MOST)
    with pytest.raises(TypeError):
        Rule(*_EVEN, params={"most": [8]})


def test_a_registered_rule_s_words_reach_an_mcp_refusal():
    with pytest.raises(ToolError) as caught:
        _build(TokenCreate, "data", name="a\x00b", scopes=["read"])
    assert str(caught.value) == f"invalid data.name: {UNSTORABLE_MESSAGE}"


def _validators(schema: Any) -> set[str]:
    """Every function validator a core schema runs, as `module.qualname`."""
    found: set[str] = set()
    stack = [schema]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            kind = node.get("type")
            if isinstance(kind, str) and kind.startswith("function-") and "function" in node:
                function = node["function"].get("function")
                found.add(f"{function.__module__}.{function.__qualname__}")
            stack.extend(value for key, value in node.items() if key != "serialization")
        elif isinstance(node, list):
            stack.extend(node)
    return found


def _route_dependants(application) -> Any:
    """Each route's parameters as FastAPI reads them, dependencies included."""

    def flatten(dependant):
        yield dependant
        for child in dependant.dependencies:
            yield from flatten(child)

    for route in iter_effective_routes(application):
        yield from flatten(get_dependant(path=route.path, call=route.endpoint))


def _route_schemas(application) -> list[Any]:
    """The schema each REST input is validated against: every body, path, query, header
    and cookie parameter, as FastAPI validates it, the field with its metadata (#64: the
    bare annotation drops an `Annotated` validator)."""
    return [
        param._type_adapter.core_schema
        for dependant in _route_dependants(application)
        for param in (
            *dependant.path_params,
            *dependant.query_params,
            *dependant.header_params,
            *dependant.cookie_params,
            *dependant.body_params,
        )
    ]


def _tool_schemas(tools) -> list[Any]:
    """The schema each MCP tool's arguments are validated against, as FastMCP builds it
    (`FunctionTool.run`): the whole call, every argument with its metadata (#64: the
    models found in the type hints miss a primitive's or an item's validator)."""
    return [
        get_cached_typeadapter(without_injected_parameters(tool.fn)).core_schema for tool in tools
    ]


def _request_schemas(application, tools) -> list[Any]:
    """Every schema a request is validated against: every REST input, every
    `RequestModel`, and every MCP tool's arguments."""
    from app.schemas.base import RequestModel

    models = set(_request_models())
    pending = [RequestModel]
    while pending:
        model = pending.pop()
        models.add(model)
        pending.extend(model.__subclasses__())
    return [
        *(model.__pydantic_core_schema__ for model in models),
        *_route_schemas(application),
        *_tool_schemas(tools),
    ]


def _unregistered(application, tools) -> tuple[set[str], set[str]]:
    """Every validator the walk finds, and those the registry doesn't name."""
    from app.refusals import VALIDATORS

    found: set[str] = set()
    for schema in _request_schemas(application, tools):
        found |= _validators(schema)
    return found, found - set(VALIDATORS)


async def test_every_validator_a_request_runs_is_registered():
    """Rule 20's provenance: a validator's errors reach a refusal with parameters and
    words only because the rule they belong to is registered. Read from the schemas,
    not from the registry, so an empty walk cannot pass: it must find the one the
    base class runs."""
    found, unregistered = _unregistered(app, (await _mcp_tools()).values())
    assert "app.schemas.base.RequestModel._text_is_storable" in found
    assert unregistered == set()


def test_every_registered_rule_is_one_the_browser_has_words_for():
    """The shared fixture is the subject: the catalogue suite holds `en-AU` to a
    `validation.request.<type>` entry for each rule it lists, so a rule the server
    registers is never shown in the browser as its English fallback."""
    from app.refusals import RULES

    fixture = REPO / "frontend/src/lib/__fixtures__/registered-rules.json"
    listed = json.loads(fixture.read_text(encoding="utf-8"))["rules"]
    assert "text_unstorable" in listed
    assert sorted(RULES) == sorted(listed)


def test_the_walk_sees_an_unregistered_validator():
    """The walk's own control: a validator nobody registered is found."""
    from app.refusals import VALIDATORS

    found = _validators(_Provenance.__pydantic_core_schema__)
    assert f"{__name__}._collides" in found
    assert not found <= set(VALIDATORS)


# Each shape a validator can sit in, each its own function so a control proves the walk
# reached that shape and no other (#64, finding 2).
def _in_a_model(value: str) -> str:
    return value


def _in_a_primitive(value: str) -> str:
    return value


def _in_an_item(value: str) -> str:
    return value


def _in_a_query(value: str) -> str:
    return value


def _in_a_path(value: str) -> str:
    return value


def _in_a_body(value: str) -> str:
    return value


class _WalkBody(BaseModel):
    note: Annotated[str, AfterValidator(_in_a_model)]


async def _walk_primitive(value: Annotated[str, AfterValidator(_in_a_primitive)]) -> dict:
    return {}


async def _walk_items(values: list[Annotated[str, AfterValidator(_in_an_item)]]) -> dict:
    return {}


async def _walk_model(data: _WalkBody) -> dict:
    return {}


def _named(*functions) -> set[str]:
    return {f"{__name__}.{function.__name__}" for function in functions}


@pytest.mark.parametrize(
    ("tool", "validator"),
    [
        pytest.param(_walk_model, _in_a_model, id="a model field"),
        pytest.param(_walk_primitive, _in_a_primitive, id="a primitive argument"),
        pytest.param(_walk_items, _in_an_item, id="a container's item"),
    ],
)
async def test_the_check_fails_for_a_tool_s_unregistered_validator(monkeypatch, tool, validator):
    """The check's negative control on the MCP side: a tool with a validator nobody
    registered, wherever in its arguments it sits, fails the check. Read through the
    tools FastMCP holds, as the check reads them."""
    monkeypatch.setitem(MCP_TOOL_SCOPES, tool.__name__, Scope.READ)
    mcp.tool(tool)
    try:
        _found, unregistered = _unregistered(app, (await _mcp_tools()).values())
    finally:
        mcp.local_provider.remove_tool(tool.__name__)
    assert unregistered == _named(validator)


@pytest.mark.parametrize(
    ("where", "validator"),
    [
        pytest.param("model", _in_a_model, id="a model field"),
        pytest.param("query", _in_a_query, id="a query parameter"),
        pytest.param("path", _in_a_path, id="a path parameter"),
        pytest.param("body", _in_a_body, id="a primitive body"),
    ],
)
async def test_the_check_fails_for_a_route_s_unregistered_validator(where, validator):
    """The same on the REST side: a route that reads an input through a validator nobody
    registered fails the check, whichever kind of input it is."""
    probe_app = create_app()
    if where == "model":

        @probe_app.post("/walk")
        async def walk_model(body: _WalkBody) -> dict:
            return {}

    elif where == "query":

        @probe_app.get("/walk")
        async def walk_query(q: Annotated[str, AfterValidator(_in_a_query)]) -> dict:
            return {}

    elif where == "path":

        @probe_app.get("/walk/{key}")
        async def walk_path(key: Annotated[str, AfterValidator(_in_a_path)]) -> dict:
            return {}

    else:

        @probe_app.post("/walk")
        async def walk_body(
            value: Annotated[str, AfterValidator(_in_a_body), Body(embed=True)],
        ) -> dict:
            return {}

    _found, unregistered = _unregistered(probe_app, (await _mcp_tools()).values())
    assert unregistered == _named(validator)


# --- path components: loc, the access log, security_event.target -----------------------


async def test_a_mapping_key_is_named_to_the_caller_and_kept_nowhere(probe):
    """The owner's answer: a field path names the caller's own keys, in the response
    only. Nothing the server keeps records a 422's findings."""
    with _every_log_line() as lines:
        resp = await probe.post("/probe", json={"values": {SECRET: "wrong"}})
    assert resp.status_code == 422
    assert resp.json()["detail"][0]["loc"] == ["body", "values", SECRET]
    assert resp.json()["params"]["errors"] == [{"field": f"values.{SECRET}", "type": "int_parsing"}]
    _no_line_echoes(lines)
    assert await _events_echo() == []


def test_a_kept_location_spells_an_unrecognised_key_as_the_marker():
    from app.refusals import recorded_location

    assert recorded_location(("values", SECRET, 3), {"values"}) == (
        "values",
        UNRECOGNISED_KEY,
        3,
    )


def test_the_nginx_access_log_keeps_the_path_and_drops_the_query():
    """The access log's exception stands (the owner's answer): the operator's log keeps
    the path a caller chose, every proxy in front keeps it too, and the query goes."""
    template = (REPO / "frontend/nginx/default.conf.template").read_text(encoding="utf-8")
    assert re.search(
        r"map \$request_uri \$serialbox_log_path \{\s*~\^\(\[\^\?\]\*\) \$1;\s*\}", template
    ), "the log path is the request URI up to its query"
    log_format = re.search(r"log_format serialbox (.*?);\n", template, re.DOTALL)
    assert log_format is not None
    assert "$serialbox_log_path" in log_format.group(1)
    for query in ("$request_uri", "$request ", "$args", "$query_string", "$is_args", "$uri"):
        assert query not in log_format.group(1)


async def _event_targets(*event_types: str) -> list[str | None]:
    async with get_sessionmaker()() as session:
        rows = await session.execute(
            select(SecurityEvent.target)
            .where(SecurityEvent.event_type.in_(event_types))
            .order_by(SecurityEvent.occurred_at)
        )
        return list(rows.scalars().all())


@pytest.mark.parametrize(
    ("method", "path", "target"),
    [
        pytest.param("GET", "/meta", "/meta", id="a route"),
        pytest.param(
            "DELETE", f"/auth/tokens/{SECRET}", "/auth/tokens/{token_id}", id="a route's template"
        ),
        pytest.param("GET", f"/{SECRET}?code={SECRET}", UNROUTED, id="no route"),
    ],
)
async def test_a_refused_token_s_row_names_the_route_template(anon_client, method, path, target):
    """A revoked token presented with its secret is audited before routing, on any
    path: the row names the template, never the path."""
    raw, token_id = await _mint_direct(scopes=(Scope.READ,))
    await _revoke_direct(token_id)
    resp = await anon_client.request(method, path, headers={"Authorization": f"Bearer {raw}"})
    assert resp.status_code == 401
    assert await _event_targets(audit.TOKEN_USE_AFTER_REVOKE) == [target]
    assert await _events_echo() == []


async def test_an_ingress_refusal_s_row_names_the_route_template():
    settings = ingress.make_settings()
    async with ingress.running_client(
        settings, peer=ingress.OUTSIDE_PEER, host="evil.example", authorization=True
    ) as client:
        assert (await client.get(f"/{SECRET}?code={SECRET}")).status_code == 421
        assert (await client.get(f"/auth/tokens/{SECRET}")).status_code == 421
    async with ingress.running_client(
        settings, peer=ingress.OUTSIDE_PEER, authorization=True
    ) as client:
        resp = await client.patch(f"/{SECRET}", json={}, headers={"Origin": "https://evil.example"})
        assert resp.status_code == 403
        resp = await client.patch("/settings", json={}, headers={"Origin": "https://evil.example"})
        assert resp.status_code == 403
    assert await _event_targets(audit.HOST_REJECTED) == [UNROUTED, "/auth/tokens/{token_id}"]
    assert await _event_targets(audit.ORIGIN_REJECTED) == [UNROUTED, "/settings"]
    assert await _events_echo() == []


@pytest.mark.parametrize(
    ("path", "target"),
    [
        pytest.param(f"/auth/tokens/{SECRET}", "/auth/tokens/{token_id}", id="a route"),
        pytest.param(f"/{SECRET}", UNROUTED, id="no route"),
    ],
)
async def test_an_event_recorded_with_no_target_names_the_request_s_template(path, target):
    """`record_event`'s default, for a caller that passes a request and no target."""
    request = Request(
        {
            "type": "http",
            "method": "DELETE",
            "path": path,
            "root_path": "",
            "headers": [],
            "app": app,
        }
    )
    async with get_sessionmaker()() as session:
        await audit.record_event(session, "probe.event", request=request)
        await session.commit()
    assert await _event_targets("probe.event") == [target]


async def test_the_oidc_callback_s_query_values_are_kept_nowhere():
    """The callback's query is the provider's redirect, which anyone can forge: every
    text shape in `state`, `code`, `error` and `error_description`, and nothing of it in
    the redirect, a log line or a row (rule 20; #35 listed it and did not drive it)."""
    from tests.oidc_fake import FakeIdp, oidc_app

    async with oidc_app(FakeIdp()) as (_live, browser):
        with _every_log_line() as lines:
            for name, value in TEXT_SHAPES:
                for params in (
                    {"state": value, "code": value},
                    {"state": value, "error": value, "error_description": value},
                    {"code": value},
                ):
                    resp = await browser.get("/auth/oidc/callback", params=params)
                    assert resp.status_code in (302, 422), f"{name}: {resp.status_code}"
                    assert not _echoes(resp.text), f"{name}: {resp.text[:200]}"
                    assert not _echoes(resp.headers.get("location", "")), name
    # `httpx` is the test's own client logging the URL it requested, not the server.
    _no_line_echoes([line for line in lines if not line.startswith("HTTP Request: ")])
    assert await _events_echo() == []


# --- the MCP libraries' log records -------------------------------------------------------


def _record(name: str, msg: str, args: tuple, exc_info=None) -> logging.LogRecord:
    factory = PrivateLogRecords(logging.LogRecord)
    return factory(name, logging.WARNING, __file__, 1, msg, args, exc_info, "probe")


def test_an_unregistered_library_record_keeps_its_place_and_not_its_words():
    record = _record("mcp.server.probe", f"Rejected {SECRET}: %s", (SECRET,))
    assert record.getMessage() == WITHHELD % "mcp.server.probe.probe:1"


def test_a_registered_library_record_keeps_its_words_and_withholds_its_arguments():
    findings = [{"type": "int_parsing", "loc": (SECRET,), "msg": "x", "input": SECRET}]
    record = _record(
        "fastmcp.server.server", "Invalid arguments for tool %r: %s", (SECRET, findings)
    )
    rendered = record.getMessage()
    assert rendered.startswith(f"Invalid arguments for tool '{UNRECOGNISED_KEY}': ")
    assert not _echoes(rendered), rendered
    declared = _record(
        "fastmcp.server.server", "Invalid arguments for tool %r: %s", ("get_meta", "not findings")
    )
    assert declared.getMessage() == "Invalid arguments for tool 'get_meta': <omitted>"


def test_a_library_record_s_exception_keeps_its_frames_and_types_only():
    try:
        try:
            raise KeyError(SECRET)
        except KeyError as inner:
            raise ValueError(f"wrapped {SECRET}") from inner
    except ValueError as exc:
        record = _record("mcp.server.probe", "failed", (), (type(exc), exc, exc.__traceback__))
    line = logging.Formatter().format(record)
    assert "builtins.KeyError: <omitted>" in line and "builtins.ValueError: <omitted>" in line
    assert "test_a_library_record_s_exception_keeps_its_frames_and_types_only" in line
    assert not _echoes(line), line


# --- #64: a bound the declared schema states, what a kept record keeps, the type ----------
#
# The backstop searched the whole request for a kept parameter's text, so a short valid
# value withheld a bound the schema declares: the name `1` hid `scopes`' `min_length`
# (the round's finding 4). A parameter the declared schema states is trusted; since #67
# any other is withheld, in a response and in a kept record alike (finding 1), and the
# request is never searched.

#: `TokenCreate.scopes`' refusal for an empty list, every parameter shown.
SCOPES_TOO_SHORT = {
    "type": "too_short",
    "loc": ["body", "scopes"],
    "msg": "List should have at least 1 item after validation",
    "ctx": {"field_type": "List", "min_length": 1},
}

#: Values beside `TokenCreate.name`'s `max_length` (200): a substring of the bound's
#: text, the bound itself, and one that contains it (the control: never withheld).
BESIDE_THE_BOUND = [
    pytest.param("20", id="a substring of the bound"),
    pytest.param("200", id="the bound"),
    pytest.param("2001", id="contains the bound"),
]


@pytest.mark.parametrize(
    "name",
    [
        pytest.param("1", id="equal to min_length"),
        pytest.param("s", id="a substring of field_type"),
        pytest.param("List", id="equal to field_type"),
        pytest.param("probe", id="the control"),
        pytest.param("10", id="contains min_length"),
    ],
)
async def test_a_short_valid_value_does_not_hide_a_declared_bound(client, name):
    """The round's reproduction: an empty `scopes` beside a valid name."""
    resp = await client.post("/auth/tokens", json={"name": name, "scopes": []})
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"] == [SCOPES_TOO_SHORT]


@pytest.mark.parametrize("value", BESIDE_THE_BOUND)
async def test_a_value_beside_a_declared_bound_does_not_hide_it(client, value):
    """A bound with more than one character, with the colliding value in another field
    (an unknown scope, whose own refusal names the members the enum declares)."""
    resp = await client.post("/auth/tokens", json={"name": "x" * 201, "scopes": [value]})
    assert resp.status_code == 422, resp.text
    by_field = {tuple(finding["loc"]): finding for finding in resp.json()["detail"]}
    assert by_field[("body", "name")] == {
        "type": "string_too_long",
        "loc": ["body", "name"],
        "msg": "String should have at most 200 characters",
        "ctx": {"max_length": 200},
    }
    assert by_field[("body", "scopes", 0)]["ctx"] == {
        "expected": "'read', 'write', 'admin' or 'sensitive'"
    }


def _paged(limit: Annotated[int, Query(le=50)] = 10) -> int:
    return limit


@pytest.mark.parametrize("note", ["5", "50", "500"])
async def test_a_bound_declared_on_a_dependency_s_query_parameter_is_shown(note):
    """A route's inputs include its dependencies': a query parameter's bound, beside a
    value that collides with it."""
    probe_app = create_app()

    @probe_app.get("/bounded")
    async def bounded(limit: Annotated[int, Depends(_paged)], note: str = "") -> dict:
        return {}

    declare_routes(probe_app)

    async with AsyncClient(
        transport=ASGITransport(app=probe_app, raise_app_exceptions=False),
        base_url="http://test",
    ) as probe_client:
        resp = await probe_client.get("/bounded", params={"limit": 51, "note": note})
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"] == [
        {
            "type": "less_than_equal",
            "loc": ["query", "limit"],
            "msg": "Input should be less than or equal to 50",
            "ctx": {"le": 50},
        }
    ]


async def _bounded(
    name: Annotated[str, Field(max_length=200)],
    scopes: Annotated[list[str], Field(min_length=1)],
    note: str = "",
) -> dict:
    return {}


async def _runtime_literal(allowed: str, choice: str) -> dict:
    """A schema built in a tool body from one argument, refusing another: FastMCP logs
    its findings beside the refused call (the round's finding 1)."""
    TypeAdapter(Literal[allowed]).validate_python(choice)  # type: ignore[valid-type]
    return {}


async def _runtime_bound(limit: int, text: str) -> dict:
    """The same with a numeric bound."""
    TypeAdapter(Annotated[str, Field(max_length=limit)]).validate_python(text)
    return {}


async def _typed_by_input(value: Annotated[str, AfterValidator(_custom_type)]) -> dict:
    return {}


@pytest.fixture
def bound_tools(monkeypatch):
    tools = (_bounded, _runtime_literal, _runtime_bound, _takes_a_derived, _typed_by_input)
    for fn in tools:
        monkeypatch.setitem(MCP_TOOL_SCOPES, fn.__name__, Scope.READ)
        mcp.tool(fn)
    declare_at_startup(monkeypatch)
    yield
    for fn in tools:
        mcp.local_provider.remove_tool(fn.__name__)


def _kept_line(lines: list[str], tool: str) -> str:
    [line] = [line for line in lines if line.startswith(f"Invalid arguments for tool '{tool}'")]
    return line


@pytest.mark.parametrize(
    ("arguments", "refusal", "kept"),
    [
        pytest.param(
            {"name": "1", "scopes": []},
            "invalid scopes: List should have at least 1 item after validation",
            "'ctx': {'field_type': 'List', 'min_length': 1}",
            id="equal to min_length",
        ),
        *(
            pytest.param(
                {"name": "x" * 201, "scopes": ["a"], "note": value},
                "invalid name: String should have at most 200 characters",
                "'ctx': {'max_length': 200}",
                id=param.id,
            )
            for value, param in ((param.values[0], param) for param in BESIDE_THE_BOUND)
        ),
    ],
)
async def test_a_tool_argument_s_declared_bound_is_shown_and_kept(
    bound_tools, arguments, refusal, kept
):
    """Over MCP, in the refusal and in the record FastMCP keeps beside it: the bound is
    the tool's own declaration."""
    with _every_log_line() as lines:
        async with Client(mcp) as client:
            assert await _tool_refusal(client, "_bounded", arguments) == refusal
    assert kept in _kept_line(lines, "_bounded")


def test_a_schema_built_in_a_tool_body_shows_its_declared_bound():
    with pytest.raises(ToolError) as caught:
        _build(TokenCreate, "data", name="1", scopes=[])
    assert str(caught.value) == (
        "invalid data.scopes: List should have at least 1 item after validation"
    )


@pytest.mark.parametrize("request_id", [2, "2.0", "x2.0x"])
async def test_an_envelope_refusal_shows_what_the_envelope_declares(anon_client, request_id):
    """The JSON-RPC envelope's schema is the SDK's declaration: an `id` that collides
    with `'2.0'` does not hide it."""
    bearer = await _bearer()
    async with _enforced_mcp() as client:
        resp = await client.post(
            "/mcp/",
            json={"jsonrpc": "1.0", "id": request_id, "method": "ping"},
            headers={**MCP_HEADERS, **bearer},
        )
    assert resp.json()["error"]["message"].startswith(
        "Validation error: invalid JSONRPCRequest.jsonrpc: Input should be '2.0'; "
    )


#: A bound built from the request: short (so only the declared-only rule can catch it)
#: and long.
RUNTIME_VALUES = [pytest.param("q", id="short"), pytest.param(SECRET, id="long")]


@pytest.mark.parametrize("value", RUNTIME_VALUES)
async def test_a_bound_the_request_supplied_is_withheld_over_rest(probe, value):
    resp = await probe.post("/probe", json={"derived": {"allowed": [value], "choice": "other"}})
    assert resp.status_code == 422
    assert resp.json()["detail"] == [
        {"type": "literal_error", "loc": ["body", "derived"], "msg": "Input should be …"}
    ]


@pytest.mark.parametrize("value", RUNTIME_VALUES)
async def test_a_bound_the_request_supplied_is_withheld_from_a_tool_s_refusal_and_record(
    bound_tools, value
):
    """A tool argument whose schema is built from another field: the refusal and the
    kept record both withhold `expected`."""
    arguments = {"data": {"allowed": [value], "choice": "other"}}
    with _every_log_line() as lines:
        async with Client(mcp) as client:
            refusal = await _tool_refusal(client, "_takes_a_derived", arguments)
    assert refusal == "invalid data: Input should be …"
    assert _kept_line(lines, "_takes_a_derived") == (
        "Invalid arguments for tool '_takes_a_derived': "
        "[{'type': 'literal_error', 'loc': ('data',), 'msg': 'Input should be …'}]"
    )


@pytest.mark.parametrize(
    ("tool", "arguments", "kept"),
    [
        *(
            pytest.param(
                "_runtime_literal",
                {"allowed": value, "choice": "other"},
                "[{'type': 'literal_error', 'loc': (), 'msg': 'Input should be …'}]",
                id=f"a literal, {param.id}",
            )
            for value, param in ((param.values[0], param) for param in RUNTIME_VALUES)
        ),
        *(
            pytest.param(
                "_runtime_bound",
                {"limit": limit, "text": "x" * (limit + 1)},
                "[{'type': 'string_too_long', 'loc': (), "
                "'msg': 'String should have at most … characters'}]",
                id=f"a length, {name}",
            )
            for limit, name in ((3, "short"), (SECRET_NUMBER % 1000 + 1000, "long"))
        ),
    ],
)
async def test_a_bound_a_tool_body_built_from_the_request_is_not_kept(
    bound_tools, tool, arguments, kept
):
    """The round's finding 1: the record FastMCP keeps beside a refused call never saw
    the call, so it keeps only what a declared tool states. The caller's own refusal is
    the transport's fixed sentence."""
    with _every_log_line() as lines:
        async with Client(mcp) as client:
            with pytest.raises(Exception) as caught:
                await client.call_tool(tool, arguments)
    assert str(caught.value) == "Invalid request parameters"
    assert _kept_line(lines, tool) == f"Invalid arguments for tool '{tool}': {kept}"


async def test_a_type_built_from_the_input_reaches_no_422(probe):
    """The round's finding 2, second half: whoever raised the error chose its type."""
    resp = await probe.post("/probe", json={"typed": SECRET})
    assert resp.status_code == 422
    assert resp.json()["detail"] == [
        {"type": UNREGISTERED_TYPE, "loc": ["body", "typed"], "msg": UNREGISTERED}
    ]
    assert resp.json()["params"]["errors"] == [{"field": "typed", "type": UNREGISTERED_TYPE}]


async def test_a_type_built_from_the_input_reaches_no_kept_record(bound_tools):
    with _every_log_line() as lines:
        async with Client(mcp) as client:
            refusal = await _tool_refusal(client, "_typed_by_input", {"value": SECRET})
    assert refusal == f"invalid value: {UNREGISTERED}"
    assert _kept_line(lines, "_typed_by_input") == (
        "Invalid arguments for tool '_typed_by_input': "
        f"[{{'type': '{UNREGISTERED_TYPE}', 'loc': ('value',), 'msg': '{UNREGISTERED}'}}]"
    )
    _no_line_echoes(lines)


#: The shapes the line count is driven with: each finding carrying a parameter no
#: declaration states. #64's: a short bound beside the field's value, or beside a value
#: the request never carried (a validator transformed it). #67's: a long `expected` of
#: its own on each finding, beside a long request value (the review of PR #66, finding
#: 5), which made #64's backstop scan every request string for each distinct text.
COST_SHAPES = [
    pytest.param("short", id="the field's value"),
    pytest.param("transformed", id="transformed"),
    pytest.param("long", id="a long parameter beside a long value"),
]


def _policy_lines(size: int, shape: str) -> tuple[int, list]:
    """How many lines of `app/refusals.py` one refusal runs, for a request of `size`
    fields with a finding on each, every finding carrying a parameter of its own that no
    declaration states, so none may be shown. A count, not a time."""
    import inspect

    from app import refusals

    if shape == "long":
        request = {f"field{index:03d}": f"{index:03d}" + "v" * 3102 for index in range(size)}
        raw = [
            {
                "type": "literal_error",
                "loc": (key,),
                "input": value,
                "ctx": {"expected": "X" * 4096 + str(index)},
            }
            for index, (key, value) in enumerate(request.items())
        ]
    else:
        request = {f"field{index}": f"value{index}" for index in range(size)}
        raw = [
            {
                "type": "string_too_short",
                "loc": (key,),
                "input": value.upper() if shape == "transformed" else value,
                "ctx": {"min_length": 1000 + index},
            }
            for index, (key, value) in enumerate(request.items())
        ]
    # A tree before #67 searches the request (`sent`), and one before #64 takes no
    # `stated`: hand each what it takes.
    parameters = inspect.signature(refusals.findings).parameters
    arguments: dict[str, Any] = {}
    if "sent" in parameters:
        arguments["sent"] = request
    if "stated" in parameters:
        arguments["stated"] = {} if "sent" not in parameters else frozenset()
    count = 0

    def tracer(frame, event, _arg):
        nonlocal count
        if frame.f_code.co_filename != refusals.__file__:
            return None
        if event == "line":
            count += 1
        return tracer

    previous = sys.gettrace()
    sys.settrace(tracer)
    try:
        rendered = refusals.findings(raw, **arguments)
    finally:
        sys.settrace(previous)
    return count, [finding.get("ctx") for finding in rendered]


@pytest.mark.parametrize("shape", COST_SHAPES)
def test_a_refusal_s_cost_follows_the_request_not_the_request_times_its_findings(shape):
    """The round's measured limit: 10,000 findings took about 4 seconds, because each
    finding copied the request's strings and searched every one of them; and a long
    parameter on each finding, beside long values, read 28,628 lines at 100 findings and
    354,428 at 400 (PR #66's review, finding 5). Four times the request (and so four
    times the findings) must cost about four times the lines, not sixteen."""
    (small, _), (large, shown) = _policy_lines(100, shape), _policy_lines(400, shape)
    assert large <= 5 * small, (small, large)
    # Each undeclared parameter is withheld, so the count is of the work a refusal does,
    # not of one that stopped early (#67).
    assert shown == [None] * 400


# --- #64: the transport rebuilds an error over several lines and under any type ----------
#
# The round measured two shapes `JsonRpcRefusals` passed as they came: an event whose
# `data:` spans several lines, and an error under a content type other than JSON or an
# event stream. No installed library sends either; each is driven here through a stand-in
# for the transport, so a library upgrade that starts to cannot reach a caller.

#: An error carrying the secret in its message and its data, as a library might send it.
_LEAKY = {
    "jsonrpc": "2.0",
    "id": 7,
    "error": {"code": -32601, "message": f"Unknown tool: {SECRET}", "data": SECRET},
}
_REBUILT = {"jsonrpc": "2.0", "id": 7, "error": {"code": -32601, "message": "Unknown tool"}}


def _stand_in(content_type: bytes | None, chunks: list[bytes], status: int = 200, headers=()):
    """An ASGI app that answers every request with `chunks` under `content_type`, with
    `headers` beside it, once it has read the request as any producer does."""

    async def app_(scope, receive, send):
        while (await receive()).get("more_body", False):
            pass
        sent = [(b"content-type", content_type)] if content_type is not None else []
        sent += list(headers)
        await send({"type": "http.response.start", "status": status, "headers": sent})
        for index, chunk in enumerate(chunks):
            more = index < len(chunks) - 1
            await send({"type": "http.response.body", "body": chunk, "more_body": more})

    return app_


#: The request every stand-in answers.
_CALL = {"jsonrpc": "2.0", "id": 7, "method": "tools/call"}


async def _through_the_wrapper(content_type, chunks, status=200, headers=(), content=None):
    from app.mcp_transport import JsonRpcRefusals

    wrapped = JsonRpcRefusals(_stand_in(content_type, chunks, status, headers))
    sent = json.dumps(_CALL).encode() if content is None else content
    async with AsyncClient(transport=ASGITransport(app=wrapped), base_url="http://test") as c:
        return await c.post("/", content=sent, headers={"content-type": "application/json"})


#: The event, its data spread over three lines at token boundaries.
_MULTILINE = (
    b"event: message\r\n"
    b'data: {"jsonrpc": "2.0", "id": 7,\r\n'
    b'data:  "error": {"code": -32601,\r\n'
    b'data: "message": '
    + json.dumps(f"Unknown tool: {SECRET}").encode()
    + b', "data": '
    + json.dumps(SECRET).encode()
    + b"}}\r\n\r\n"
)


def test_the_multiline_event_is_one_error_spread_over_lines():
    """The fixture's own check: a client joining the data lines reads the error."""
    data = [line[5:] for line in _MULTILINE.decode().split("\r\n") if line.startswith("data:")]
    assert len(data) == 3
    assert json.loads("\n".join(part[1:] if part.startswith(" ") else part for part in data)) == (
        _LEAKY
    )


async def test_an_error_spread_over_an_event_s_lines_is_rebuilt():
    """Whole, and split into two chunks at every byte."""
    for split in range(len(_MULTILINE)):
        chunks = [_MULTILINE[:split], _MULTILINE[split:]] if split else [_MULTILINE]
        resp = await _through_the_wrapper(b"text/event-stream", chunks)
        assert not _echoes(resp.text), (split, resp.text)
        assert _sse_json(resp.text) == [_REBUILT], split
        assert resp.text.startswith("event: message\r\n"), split


@pytest.mark.parametrize(
    "content_type",
    [
        pytest.param(None, id="none"),
        pytest.param(b"text/plain", id="plain text"),
        pytest.param(b"application/problem+json", id="problem+json"),
        pytest.param(b"application/json", id="JSON"),
    ],
)
@pytest.mark.parametrize("status", [200, 400])
async def test_an_error_under_any_content_type_is_rebuilt(content_type, status):
    body = json.dumps(_LEAKY).encode()
    resp = await _through_the_wrapper(content_type, [body[:10], body[10:]], status)
    assert not _echoes(resp.text), resp.text
    assert resp.json() == _REBUILT
    assert resp.status_code == status
    assert resp.headers["content-length"] == str(len(resp.content))


@pytest.mark.parametrize(
    ("content_type", "body"),
    [
        pytest.param(b"text/plain", b"Not Found", id="a body that is not JSON"),
        pytest.param(b"application/json", b'{"jsonrpc":"2.0","id":1,"result":{}}', id="a result"),
        pytest.param(None, b"", id="no body"),
    ],
)
async def test_a_body_with_no_error_leaves_as_it_came(content_type, body):
    """The control: what holds no JSON-RPC error is not touched, its headers included."""
    resp = await _through_the_wrapper(content_type, [body])
    assert resp.content == body
    assert resp.headers.get("content-type") == (content_type.decode() if content_type else None)
    assert "content-length" not in resp.headers or resp.headers["content-length"] == str(len(body))


# --- #68: the framings the transport reads, as a client reads them ----------------------
#
# Round 1 on #66 and its author measured four shapes `JsonRpcRefusals` passed as they
# came: a byte-order mark before the stream's first `data:` line, a finite event stream's
# stale `content-length`, a body under `content-encoding: gzip`, and a byte-order mark
# before a later `data:` line. No installed producer sends any of them; each is driven
# through the stand-in, whole and in two chunks cut at every byte.

#: Literals, not the fix's constants (step 10).
_BOM = b"\xef\xbb\xbf"
_REFUSED = {"jsonrpc": "2.0", "id": 7, "error": {"code": -32603, "message": "Internal error"}}
_LEAKY_BYTES = json.dumps(_LEAKY).encode()


def _splits(stream: bytes):
    """`stream` whole, then in two chunks cut at every byte."""
    yield [stream]
    for split in range(1, len(stream)):
        yield [stream[:split], stream[split:]]


async def test_a_stream_that_opens_with_a_byte_order_mark_is_read_past_it():
    """Item 1. The event-stream format ignores one byte-order mark at the start of the
    stream; the wrapper read the first line's field as `BOM + data` and passed the error
    as it came. The mark is read past, also when a chunk ends inside it, and not sent on."""
    stream = _BOM + b"data: " + _LEAKY_BYTES + b"\r\n\r\n"
    for chunks in _splits(stream):
        resp = await _through_the_wrapper(b"text/event-stream", chunks)
        assert not _echoes(resp.text), (len(chunks[0]), resp.text)
        assert _sse_json(resp.text) == [_REBUILT], len(chunks[0])
        assert resp.content.startswith(b"data: {"), len(chunks[0])


async def test_a_byte_order_mark_before_a_later_line_is_not_read_past():
    """Item 4. Past the stream's start, a byte-order mark is part of the line: its field
    is `\\ufeffdata`, which no client reads as data, so the line is not sent on (not
    rebuilt, which would read past a mark the format does not). The event's blank line
    and the event before it leave byte for byte."""
    first = b": ping\r\n\r\n"
    stream = first + _BOM + b"data: " + _LEAKY_BYTES + b"\r\n\r\n"
    for chunks in _splits(stream):
        resp = await _through_the_wrapper(b"text/event-stream", chunks)
        assert not _echoes(resp.text), (len(chunks[0]), resp.text)
        assert resp.content == first + b"\r\n", len(chunks[0])


async def test_a_line_whose_field_the_format_does_not_define_is_not_sent_on():
    """The same class as item 4: any field the format does not define is one every
    client ignores, whatever it carries."""
    stream = b"x-note: " + _LEAKY_BYTES + b"\ndata: " + _LEAKY_BYTES + b"\n\n"
    for chunks in _splits(stream):
        resp = await _through_the_wrapper(b"text/event-stream", chunks)
        assert not _echoes(resp.text), (len(chunks[0]), resp.text)
        assert _sse_json(resp.text) == [_REBUILT], len(chunks[0])
        assert resp.content.startswith(b"data: {"), len(chunks[0])


#: Every field the format defines, a comment, and a mark inside a value, with no error:
#: what the wrapper passes byte for byte.
_DEFINED = (
    b": ping - 2026-12-02 00:00:00\r\n\r\n"
    b"id: 1\r\nretry: 1000\r\nevent: message\r\n"
    b'data: {"jsonrpc":"2.0","id":7,"result":{"text":"\xef\xbb\xbf"}}\r\n'
    b"data\r\n\r\n"
)


async def test_the_fields_the_format_defines_leave_as_they_came():
    """The control for the two above: nothing the format defines is dropped, and a
    byte-order mark anywhere but the stream's start is left where it is."""
    for chunks in _splits(_DEFINED):
        resp = await _through_the_wrapper(b"text/event-stream", chunks)
        assert resp.content == _DEFINED, len(chunks[0])


#: Headers that describe a body's bytes, as a producer might send them.
_DIGESTS = [
    (b"content-md5", b"Q2hlY2sgSW50ZWdyaXR5IQ=="),
    (b"digest", b"sha-256=X48E9qOokqqrvdts8nOJRJN3OWDUoyWxBf7kbu9DBPE="),
    (b"content-digest", b"sha-256=:X48E9qOokqqrvdts8nOJRJN3OWDUoyWxBf7kbu9DBPE=:"),
    (b"repr-digest", b"sha-256=:X48E9qOokqqrvdts8nOJRJN3OWDUoyWxBf7kbu9DBPE=:"),
]


@pytest.mark.parametrize(
    "described",
    [pytest.param([], id="length"), pytest.param(_DIGESTS, id="length and digests")],
)
async def test_an_event_stream_leaves_without_headers_its_rewrite_would_make_stale(described):
    """Item 2. An event stream's start goes out before its events are read, so it leaves
    without a length, and streams chunked; and without any other header that describes
    the bytes. Before, a finite stream sent with its length kept that length over a
    shorter body."""
    stream = b"event: message\r\ndata: " + _LEAKY_BYTES + b"\r\n\r\n"
    length = [(b"content-length", str(len(stream)).encode())]
    for chunks in _splits(stream):
        resp = await _through_the_wrapper(b"text/event-stream", chunks, headers=length + described)
        assert not _echoes(resp.text), (len(chunks[0]), resp.text)
        assert _sse_json(resp.text) == [_REBUILT], len(chunks[0])
        assert "content-length" not in resp.headers, len(chunks[0])
        assert not {key.encode() for key in resp.headers} & {key for key, _ in _DIGESTS}


async def test_a_rebuilt_body_leaves_without_a_digest_of_the_body_it_replaced():
    """The whole-body side of item 2: the length is recomputed, the digests dropped."""
    body = _LEAKY_BYTES
    resp = await _through_the_wrapper(
        b"application/json", [body], headers=[(b"content-length", b"999"), *_DIGESTS]
    )
    assert resp.json() == _REBUILT
    assert resp.headers["content-length"] == str(len(resp.content))
    assert not {key.encode() for key in resp.headers} & {key for key, _ in _DIGESTS}


async def test_a_finite_event_stream_s_body_and_headers_agree_on_the_wire():
    """Item 2 through a real uvicorn socket, where a stale length is a broken response
    rather than a header: the stream leaves chunked, and the client reads all of it."""
    import httpx

    from app.mcp_transport import JsonRpcRefusals
    from tests.test_mcp_modern_hold import _RunningServer

    stream = b"event: message\r\ndata: " + _LEAKY_BYTES + b"\r\n\r\n"
    for chunks in ([stream], [stream[:40], stream[40:]]):
        stand_in = _stand_in(
            b"text/event-stream", chunks, headers=[(b"content-length", str(len(stream)).encode())]
        )
        async with _RunningServer(JsonRpcRefusals(stand_in)) as server:
            async with httpx.AsyncClient(base_url=server.base) as client:
                resp = await client.post("/", json=_CALL)
        assert not _echoes(resp.text), resp.text
        assert _sse_json(resp.text) == [_REBUILT]
        assert "content-length" not in resp.headers
        assert resp.headers["transfer-encoding"] == "chunked"


def _gzip(data: bytes) -> bytes:
    import gzip

    return gzip.compress(data, mtime=0)


def _deflate(data: bytes) -> bytes:
    import zlib

    return zlib.compress(data)


@pytest.mark.parametrize(
    ("content_type", "payload"),
    [
        pytest.param(b"application/json", _LEAKY_BYTES, id="JSON"),
        pytest.param(b"text/event-stream", b"data: " + _LEAKY_BYTES + b"\n\n", id="event stream"),
    ],
)
@pytest.mark.parametrize(
    ("coding", "compress"),
    [
        pytest.param(b"gzip", _gzip, id="gzip"),
        pytest.param(b"deflate", _deflate, id="deflate"),
        pytest.param(b"Identity, GZIP", _gzip, id="identity then gzip"),
    ],
)
async def test_a_compressed_body_is_refused_unread(content_type, payload, coding, compress):
    """Item 3. A body under an encoding other than identity was passed unread; the
    client decompressed the error as the library wrote it. The wrapper does not learn to
    decompress: it answers with the code's own sentence and the request's id, as a 502,
    and sends none of the producer's bytes."""
    compressed = compress(payload)
    for chunks in _splits(compressed):
        resp = await _through_the_wrapper(
            content_type, chunks, headers=[(b"content-encoding", coding)]
        )
        assert not _echoes(resp.text), (len(chunks[0]), resp.text)
        assert resp.status_code == 502, len(chunks[0])
        assert resp.json() == _REFUSED, len(chunks[0])
        assert "content-encoding" not in resp.headers
        assert resp.headers["content-length"] == str(len(resp.content))


@pytest.mark.parametrize(
    ("content_type", "payload"),
    [
        pytest.param(b"application/json", _LEAKY_BYTES, id="JSON"),
        pytest.param(b"text/event-stream", b"data: " + _LEAKY_BYTES + b"\n\n", id="event stream"),
    ],
)
async def test_an_identity_encoding_is_read_as_any_body(content_type, payload):
    """The control for the refusal: identity is no encoding, and the body is rebuilt."""
    resp = await _through_the_wrapper(
        content_type, [payload], headers=[(b"content-encoding", b"identity")]
    )
    assert not _echoes(resp.text), resp.text
    assert resp.status_code == 200
    assert _messages(resp) == [_REBUILT]


@pytest.mark.parametrize(
    ("sent", "answered"),
    [
        pytest.param(json.dumps(_CALL).encode(), 7, id="a number"),
        pytest.param(json.dumps({**_CALL, "id": "call-1"}).encode(), "call-1", id="a string"),
        pytest.param(json.dumps({**_CALL, "id": True}).encode(), None, id="a boolean"),
        pytest.param(json.dumps({**_CALL, "id": {"a": 1}}).encode(), None, id="an object"),
        pytest.param(json.dumps({"jsonrpc": "2.0", "method": "x"}).encode(), None, id="none"),
        pytest.param(json.dumps([_CALL]).encode(), None, id="a batch"),
        pytest.param(b"not json", None, id="not JSON"),
        pytest.param(b"", None, id="empty"),
    ],
)
async def test_a_refusal_answers_the_request_s_id_only_when_it_held_one(sent, answered):
    """The refusal's `id` is the request's, as the protocol has it, and null when the
    request held no id a JSON-RPC request may carry."""
    resp = await _through_the_wrapper(
        b"application/json",
        [_gzip(_LEAKY_BYTES)],
        headers=[(b"content-encoding", b"gzip")],
        content=sent,
    )
    assert resp.status_code == 502
    assert resp.json() == {**_REFUSED, "id": answered}
