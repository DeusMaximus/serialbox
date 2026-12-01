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
import typing
import uuid
from pathlib import Path
from typing import Annotated, Any, Literal

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError
from httpx import ASGITransport, AsyncClient
from pydantic import AfterValidator, BaseModel, TypeAdapter, model_validator
from pydantic_core import PydanticCustomError, PydanticKnownError
from sqlalchemy import select, text
from starlette.requests import Request

from app.auth.principal import Scope
from app.auth.registry import MCP_TOOL_SCOPES
from app.db import get_sessionmaker
from app.log_hygiene import PrivateLogRecords
from app.main import app, create_app
from app.mcp import _build, mcp
from app.models import SecurityEvent
from app.schemas.auth import TokenCreate
from app.services import audit
from app.services.text import UNSTORABLE_MESSAGE
from tests import test_ingress as ingress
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
from tests.test_unstorable_text import _dependants, _mcp_tools, _models_in, _request_models

REPO = Path(__file__).resolve().parents[2]

# Literals, not the fix's constants, so the file imports on a tree without them and a
# negative control measures the assertions (testing-and-review.md, step 10).
UNRECOGNISED_KEY = "<unrecognised key>"
UNRECOGNISED_VERSION = "unrecognised"
UNREGISTERED = "Invalid value"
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
    assert [tool["name"] for tool in result["result"]["tools"]] == ["get_meta"]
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


async def _takes_a_derived(data: _Derived) -> dict:
    return {}


@pytest.fixture
def probe_tools(monkeypatch):
    names = []
    for fn in (_raises, _takes_a_mapping, _takes_a_derived):
        monkeypatch.setitem(MCP_TOOL_SCOPES, fn.__name__, Scope.READ)
        mcp.tool(fn)
        names.append(fn.__name__)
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
    values: dict[str, int] | None = None
    style: Literal["short", "long"] | None = None


@pytest.fixture
async def probe(monkeypatch):
    from app import refusals

    if hasattr(refusals, "RULES"):  # absent on a tree without the registry
        monkeypatch.setitem(refusals.RULES, _EVEN[0], refusals.Rule(*_EVEN, params=("most",)))
    probe_app = create_app()

    @probe_app.post("/probe")
    async def probe_route(body: _Provenance) -> dict:
        return {}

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
    """The secret is in `allowed`, which no finding was raised on: only the whole
    request finds it."""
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


async def test_a_custom_type_shows_no_parameter_and_no_words_of_its_own(probe):
    assert await _refused(probe, {"bounded": "x"}) == {
        "type": "probe_bound",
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


def test_a_schema_built_in_a_tool_body_from_the_request_echoes_nothing():
    with pytest.raises(ToolError) as caught:
        _build(_Provenance, "data", derived={"allowed": [SECRET], "choice": "other"})
    assert str(caught.value) == "invalid data.derived: Input should be …"


def test_a_registered_rule_refuses_a_parameter_it_did_not_register():
    from app.refusals import Rule

    with pytest.raises(TypeError):
        Rule(*_EVEN, params=("most",)).error(most=8, value=SECRET)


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


def _request_schemas() -> list[Any]:
    """Every schema a request is validated against: the REST bodies and every other
    parameter FastAPI reads, every `RequestModel`, and every MCP tool's arguments."""
    from app.schemas.base import RequestModel

    schemas: list[Any] = []
    models = set(_request_models())
    pending = [RequestModel]
    while pending:
        model = pending.pop()
        models.add(model)
        pending.extend(model.__subclasses__())
    schemas += [model.__pydantic_core_schema__ for model in models]
    for _route, dependant in _dependants():
        for param in (
            *dependant.path_params,
            *dependant.query_params,
            *dependant.header_params,
            *dependant.cookie_params,
        ):
            schemas.append(TypeAdapter(param.field_info.annotation).core_schema)
    return schemas


async def test_every_validator_a_request_runs_is_registered():
    """Rule 20's provenance: a validator's errors reach a refusal with parameters and
    words only because the rule they belong to is registered. Read from the schemas,
    not from the registry, so an empty walk cannot pass: it must find the one the
    base class runs."""
    found: set[str] = set()
    for schema in _request_schemas():
        if isinstance(schema, dict):
            found |= _validators(schema)
    for tool in (await _mcp_tools()).values():
        for hint in typing.get_type_hints(tool.fn).values():
            for model in _models_in(hint):
                found |= _validators(model.__pydantic_core_schema__)
    from app.refusals import VALIDATORS

    assert "app.schemas.base.RequestModel._text_is_storable" in found
    assert found <= set(VALIDATORS), found - set(VALIDATORS)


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
