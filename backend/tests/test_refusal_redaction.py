"""A refusal never echoes a value the caller sent in a body or a tool's arguments (rule
20; #9).

`app/refusals.py` is the policy: a refusal says where and which rule, in the server's
words, and never carries a value the caller sent in a body or a tool's arguments. This
file holds it on every surface the issue names, within the limits rule 20 states, each
driven with the shared fixture of credential-bearing shapes
(`tests/fixtures/credential_shapes.json`). What it does not hold is #34's (the MCP
transport's envelope and identifier refusals, the libraries' scalar diagnostics,
caller-chosen paths, parameter provenance) and #35's (an inventory independent of the
route table, and each shape in an otherwise valid request):

- REST: every field of every request body, an undeclared field, the whole body, the
  raw body in other encodings, a path parameter, and the parser-stage refusals that
  never reach the 422 handler (a body over its budget).
- MCP: a tool's arguments as FastMCP validates them, over the in-memory client and the
  HTTP transport; a request schema built inside a tool body (`_build`); a service's
  refusal converted to a tool error (`_tool_session`); and the SDK's own refusal of
  `arguments` that aren't an object.
- The log lines and security events written beside each.
- The parts of the policy one at a time, through a probe app: a custom validator that
  formats the value into its message, a `PydanticCustomError`, a discriminated union.
- The MCP OAuth protocol routes, which the policy does not render (see their section).

Every REST case goes through `http_client`, whose 500 comes back as a response: a
refusal that crashed would otherwise read as one that echoed nothing.
"""

import inspect
import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal

import pytest
from fastapi.dependencies.utils import get_dependant
from fastmcp import Client
from fastmcp.exceptions import ToolError
from httpx import ASGITransport, AsyncClient
from pydantic import AfterValidator, BaseModel, Field
from pydantic_core import PydanticCustomError
from sqlalchemy import text

from app.auth.principal import Scope
from app.auth.registry import MCP_TOOL_SCOPES, iter_effective_routes
from app.db import get_sessionmaker
from app.main import app, create_app
from app.mcp import _build, _tool_session, mcp
from app.models.enums import DateStyle
from app.schemas.auth import TokenCreate
from app.schemas.settings import InstanceSettingsUpdate
from app.services.instance_settings import update_instance_settings
from tests.oidc_fake import FakeIdp
from tests.test_auth_tokens import (
    INITIALIZE,
    MCP_HEADERS,
    _enforced_mcp,
    _mcp_call_tool,
    _mint_direct,
    _sse_json,
)
from tests.test_mcp_oauth import NATIVE_CB, oauth_app, register

_FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "credential_shapes.json").read_text(encoding="utf-8")
)
SECRET: str = _FIXTURE["secret"]
SECRET_NUMBER: int = _FIXTURE["secret_number"]
ORIGIN = {"Origin": "http://test"}
JWT_BEARER = "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"
INITIALIZED = {"jsonrpc": "2.0", "method": "notifications/initialized"}


def _place(value: Any) -> Any:
    if value == "{secret}":
        return SECRET
    if value == "{secret_number}":
        return SECRET_NUMBER
    if isinstance(value, dict):
        return {_place(key): _place(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_place(item) for item in value]
    return value


def _shape(entry: dict) -> Any:
    value = _place(entry["value"])
    return value * entry["repeat"] if "repeat" in entry else value


SHAPES = [pytest.param(_shape(entry), id=entry["id"]) for entry in _FIXTURE["shapes"]]
SHAPE_VALUES = [(entry["id"], _shape(entry)) for entry in _FIXTURE["shapes"]]
#: The shapes a URL path or a form field can carry: text.
TEXT_SHAPES = [(name, value) for name, value in SHAPE_VALUES if isinstance(value, str)]
TEXT_PARAMS = [pytest.param(name, value, id=name) for name, value in TEXT_SHAPES]


def _echoes(text_: str) -> bool:
    return SECRET in text_ or str(SECRET_NUMBER) in text_


def test_the_fixture_is_the_issue_s_list():
    """The issue's five shapes (nested, in a list, under an unlisted name, as a wrong
    type, over-long) are each in the file, and nothing is empty. Read from the file, not
    from the code under test, so no mutant can empty a parametrize."""
    ids = {entry["id"] for entry in _FIXTURE["shapes"]}
    assert {"nested", "in a list", "under an unlisted name", "over-long", "as a number"} <= ids
    assert len(SHAPES) == len(_FIXTURE["shapes"]) >= 10
    assert TEXT_SHAPES and len(SECRET) >= 16


# --- the log lines and events beside a refusal -------------------------------------------


class _Collector(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(record.getMessage())
        if record.exc_info:
            self.lines.append(logging.Formatter().formatException(record.exc_info))
        if record.exc_text:
            self.lines.append(record.exc_text)


@contextmanager
def _every_log_line() -> Iterator[list[str]]:
    """Every record any logger writes meanwhile, at every level. FastMCP's loggers don't
    propagate to the root, so they get the handler too; debug is switched on, since an
    operator may switch it on. And every logger is enabled: the suite's migrations run
    Alembic's `fileConfig`, which disables each logger that already exists (FastMCP's
    among them), while the shipped API process never runs it."""
    collector = _Collector()
    loggers = [logging.getLogger(), logging.getLogger("fastmcp"), logging.getLogger("mcp")]
    existing = [
        logger
        for logger in logging.root.manager.loggerDict.values()
        if isinstance(logger, logging.Logger)
    ]
    saved = [(logger, logger.level) for logger in loggers]
    disabled = [logger for logger in existing if logger.disabled]
    for logger in loggers:
        logger.addHandler(collector)
        logger.setLevel(logging.DEBUG)
    for logger in disabled:
        logger.disabled = False
    try:
        yield collector.lines
    finally:
        for logger, level in saved:
            logger.removeHandler(collector)
            logger.setLevel(level)
        for logger in disabled:
            logger.disabled = True


def test_the_log_capture_hears_fastmcp():
    """Without the re-enabling above, every log assertion here would pass on silence."""
    with _every_log_line() as lines:
        logging.getLogger("fastmcp.server.server").warning("heard %s", "this")
    assert lines == ["heard this"]


async def _events_echo() -> list[str]:
    async with get_sessionmaker()() as session:
        rows = (await session.execute(text("SELECT * FROM security_event"))).all()
    return [str(tuple(row)) for row in rows if _echoes(str(tuple(row)))]


# --- REST: the four bodies the briefed round reproduced (PR #7, at 721e47b) ------------


@pytest.mark.parametrize(
    ("body", "field", "rule"),
    [
        pytest.param(
            {"surprise": {"nested": {"password": SECRET}}},
            "surprise",
            "extra_forbidden",
            id="nested in an object",
        ),
        pytest.param(
            {"surprise": [{"password": SECRET}]}, "surprise", "extra_forbidden", id="in a list"
        ),
        pytest.param(
            {"surprise": {"refresh_token": SECRET}},
            "surprise",
            "extra_forbidden",
            id="under a name no list holds",
        ),
        pytest.param(
            {"interface_language": [{"client_secret": SECRET}]},
            "interface_language",
            "string_type",
            id="in a list under a known field",
        ),
    ],
)
async def test_the_review_s_four_bodies_echo_nothing(http_client, body, field, rule):
    resp = await http_client.patch("/settings", json=body)
    assert resp.status_code == 422, resp.text
    assert resp.json()["code"] == "request.validation"
    assert SECRET not in resp.text
    # Still names the field and the rule.
    assert {"field": field, "type": rule} in resp.json()["params"]["errors"]


# --- REST: every shape in every field of every request body -----------------------------


def _body_routes() -> list[tuple[str, str, type[BaseModel]]]:
    """(method, path, model) for each REST route that takes a request body, read off the
    app's route table: a route added later is driven without anyone listing it."""
    found = []
    for route in iter_effective_routes(app):
        dependant = get_dependant(path=route.path, call=route.endpoint)
        for param in dependant.body_params:
            model = param.field_info.annotation
            if inspect.isclass(model) and issubclass(model, BaseModel):
                for method in sorted(route.methods - {"HEAD"}):
                    found.append((method, route.path, model))
    return found


BODY_ROUTES = _body_routes()
#: Where a shape goes in a body: in each declared field, under an undeclared name, or as
#: the whole body.
PLACEMENTS = [
    pytest.param(method, path, placement, id=f"{method} {path} {placement}")
    for method, path, model in BODY_ROUTES
    for placement in (*model.model_fields, "<undeclared>", "<whole body>")
]


def test_the_walk_finds_every_body_route_this_suite_knows():
    """A literal floor, so a walk that broke finds less and fails rather than skips."""
    assert {(method, path) for method, path, _ in BODY_ROUTES} >= {
        ("PATCH", "/settings"),
        ("POST", "/auth/tokens"),
        ("POST", "/auth/setup"),
        ("POST", "/auth/login"),
        ("POST", "/auth/oidc/start"),
    }
    assert {model.__name__ for _, _, model in BODY_ROUTES} >= {
        "InstanceSettingsUpdate",
        "TokenCreate",
        "SetupRequest",
        "LoginRequest",
        "OidcStartRequest",
    }
    assert len(PLACEMENTS) >= 22


@pytest.mark.parametrize(("method", "path", "placement"), PLACEMENTS)
async def test_no_shape_in_any_field_is_echoed(http_client, admin, method, path, placement):
    """Each shape alone in the body, so every other required field is missing too: a
    missing field's finding is raised on the whole body, the shape included. A shape
    the schema accepts reaches the service, whose refusal is held to the same rule."""
    with _every_log_line() as lines:
        for name, shape in SHAPE_VALUES:
            if placement == "<whole body>":
                body = shape
            elif placement == "<undeclared>":
                body = {"surprise": shape}
            else:
                body = {placement: shape}
            resp = await http_client.request(method, path, json=body, headers=ORIGIN)
            assert 400 <= resp.status_code < 500, f"{name}: {resp.status_code} {resp.text[:300]}"
            assert not _echoes(resp.text), f"{name}: {resp.text[:400]}"
    assert not [line for line in lines if _echoes(line)]
    assert await _events_echo() == []


RAW_BODIES = [
    pytest.param("text/plain", SECRET, id="text"),
    pytest.param("application/x-www-form-urlencoded", f"password={SECRET}", id="a form"),
    pytest.param("multipart/form-data", f"password={SECRET}", id="multipart, no boundary"),
    pytest.param("application/json", '{"password": "' + SECRET + '"', id="JSON cut short"),
    pytest.param("application/json", '["' + SECRET + '"]', id="a JSON array"),
    pytest.param("application/json", SECRET, id="not JSON at all"),
]


@pytest.mark.parametrize(("content_type", "content"), RAW_BODIES)
@pytest.mark.parametrize(("method", "path"), sorted({(m, p) for m, p, _ in BODY_ROUTES}))
async def test_a_body_that_isn_t_the_model_echoes_nothing(
    http_client, admin, method, path, content_type, content
):
    resp = await http_client.request(
        method, path, content=content, headers={**ORIGIN, "content-type": content_type}
    )
    assert 400 <= resp.status_code < 500, f"{resp.status_code} {resp.text[:300]}"
    assert SECRET not in resp.text


async def test_a_body_over_its_budget_is_refused_before_it_is_read(anon_client):
    """The parser-stage refusal that never reaches the 422 handler: the pre-routing gate's
    413, on the anonymous action with the smallest budget."""
    resp = await anon_client.post(
        "/auth/login",
        json={"login_name": "admin", "password": SECRET * 2000},
        headers=ORIGIN,
    )
    assert resp.status_code == 413, resp.text[:300]
    assert SECRET not in resp.text


@pytest.mark.parametrize(("name", "value"), TEXT_PARAMS)
async def test_a_path_parameter_echoes_nothing(http_client, admin, name, value):
    """A UUID's parser reads the input: its message names the first wrong character."""
    resp = await http_client.delete(f"/auth/tokens/{value}", headers=ORIGIN)
    assert resp.status_code == 422, resp.text[:300]
    assert SECRET not in resp.text
    assert resp.json()["detail"] == [
        {"type": "uuid_parsing", "loc": ["path", "token_id"], "msg": "Input should be a valid UUID"}
    ]


# --- REST: the control — an ordinary refusal still names its field and rule -------------


async def test_an_ordinary_422_names_its_field_and_rule(http_client):
    resp = await http_client.patch("/settings", json={"date_style": "sideways"})
    assert resp.status_code == 422
    expected = "'locale', 'short', 'medium', 'long' or 'full'"
    assert resp.json() == {
        "detail": [
            {
                "type": "enum",
                "loc": ["body", "date_style"],
                "msg": f"Input should be {expected}",
                "ctx": {"expected": expected},
            }
        ],
        "code": "request.validation",
        "params": {"errors": [{"field": "date_style", "type": "enum"}]},
    }


async def test_a_bound_is_still_named_with_its_number(http_client, admin):
    resp = await http_client.post("/auth/tokens", json={"name": "n" * 201, "scopes": ["read"]})
    assert resp.status_code == 422
    assert resp.json()["detail"] == [
        {
            "type": "string_too_long",
            "loc": ["body", "name"],
            "msg": "String should have at most 200 characters",
            "ctx": {"max_length": 200},
        }
    ]


@pytest.mark.parametrize(
    ("value", "rule"),
    [
        pytest.param("not a tag", "not a locale tag", id="not a tag"),
        # A credential can be a well-formed tag: five to eight letters is a language.
        pytest.param("placehld", "not an interface language", id="a tag this build lacks"),
        pytest.param("en-placehld-placehld", "the tag repeats a variant", id="a repeated variant"),
    ],
)
async def test_a_service_refusal_names_its_field_and_rule_and_not_the_value(
    http_client, value, rule
):
    """Each of the settings service's three sentences: the starter template's source
    formats the value into all three, and the over-long one is the fixture's shape."""
    resp = await http_client.patch("/settings", json={"interface_language": value})
    assert resp.status_code == 422
    assert resp.json()["code"] == "settings.value_invalid"
    assert resp.json()["params"] == {"field": "interface_language"}
    assert resp.json()["detail"].startswith(f"interface_language: {rule}")
    assert "placehld" not in resp.text and value not in resp.text


# --- REST: the policy's parts, one at a time, through a probe app ----------------------


def _formats_its_value(value: dict) -> dict:
    # The mistake the message rule exists for: a validator that says what it got.
    raise ValueError(f"no good: {value!r}")


def _formats_its_numbers(value: list[int]) -> list[int]:
    raise ValueError(f"no good: {value}")


def _clean_rule(value: int) -> int:
    if value % 2:
        raise ValueError("must be even")
    return value


def _custom_type(value: str) -> str:
    raise PydanticCustomError("probe_rule", "the probe refuses {what}", {"what": value})


def _custom_type_with_a_schema_name(value: str) -> str:
    # A parameter named as pydantic's own are, carrying the value (Greptile, PR #30).
    raise PydanticCustomError("probe_named_rule", "Invalid value", {"expected": value})


class _Cat(BaseModel):
    kind: Literal["cat"]


class _Dog(BaseModel):
    kind: Literal["dog"]


class _Probe(BaseModel):
    note: Annotated[dict, AfterValidator(_formats_its_value)] | None = None
    numbers: Annotated[list[int], AfterValidator(_formats_its_numbers)] | None = None
    even: Annotated[int, AfterValidator(_clean_rule)] | None = None
    custom: Annotated[str, AfterValidator(_custom_type)] | None = None
    named: Annotated[str, AfterValidator(_custom_type_with_a_schema_name)] | None = None
    pet: Annotated[_Cat | _Dog, Field(discriminator="kind")] | None = None
    when: datetime | None = None
    tagged: list[Annotated[str, Field(max_length=4)]] | None = None


@pytest.fixture
async def probe_client():
    probe = create_app()

    @probe.post("/probe")
    async def probe_route(body: _Probe) -> dict:
        return {}

    async with AsyncClient(
        transport=ASGITransport(app=probe, raise_app_exceptions=False), base_url="http://test"
    ) as client:
        yield client


async def _probe(client, body) -> dict:
    resp = await client.post("/probe", json=body)
    assert resp.status_code == 422, resp.text
    assert not _echoes(resp.text), resp.text
    [finding] = resp.json()["detail"]
    return finding


@pytest.mark.parametrize("shape", SHAPES)
async def test_a_validator_s_message_that_holds_the_value_is_withheld(probe_client, shape):
    """`message` and `context` look for the value's strings at every depth: the secret
    nested three levels down in a dict is still found in the sentence."""
    finding = await _probe(probe_client, {"note": {"wrapped": shape}})
    assert finding == {"type": "value_error", "loc": ["body", "note"], "msg": "Value error"}


async def test_a_mapping_key_is_part_of_the_value(probe_client):
    """The key is the value's only string here: nothing else would give it away."""
    finding = await _probe(probe_client, {"note": {SECRET: None}})
    assert finding["msg"] == "Value error"


async def test_a_number_is_part_of_the_value(probe_client):
    """A PIN: the value holds no string at all."""
    finding = await _probe(probe_client, {"numbers": [SECRET_NUMBER]})
    assert finding["msg"] == "Value error"


async def test_a_validator_s_own_words_stand(probe_client):
    assert await _probe(probe_client, {"even": 3}) == {
        "type": "value_error",
        "loc": ["body", "even"],
        "msg": "Value error, must be even",
        "ctx": {"error": "must be even"},
    }


async def test_a_custom_error_type_keeps_neither_its_context_nor_a_message_with_the_value(
    probe_client,
):
    assert await _probe(probe_client, {"custom": SECRET}) == {
        "type": "probe_rule",
        "loc": ["body", "custom"],
        "msg": "Invalid value",
    }


async def test_a_custom_error_type_keeps_no_parameter_even_under_a_schema_name(probe_client):
    """`SCHEMA_CONTEXT` names pydantic's parameters for pydantic's types: a custom type
    chose its own, whatever it called them."""
    assert await _probe(probe_client, {"named": SECRET}) == {
        "type": "probe_named_rule",
        "loc": ["body", "named"],
        "msg": "Invalid value",
    }


async def test_a_discriminator_s_tag_is_the_caller_s_value(probe_client):
    finding = await _probe(probe_client, {"pet": {"kind": SECRET}})
    assert finding["type"] == "union_tag_invalid"
    assert finding["msg"] == (
        "Input tag … found using 'kind' does not match any of the expected tags: 'cat', 'dog'"
    )
    assert finding["ctx"] == {"discriminator": "'kind'", "expected_tags": "'cat', 'dog'"}


async def test_a_parser_s_reading_of_the_input_is_withheld(probe_client):
    finding = await _probe(probe_client, {"when": f"{SECRET[:3]}9-01-01"})
    assert finding == {
        "type": "datetime_from_date_parsing",
        "loc": ["body", "when"],
        "msg": "Input should be a valid datetime or date",
    }


async def test_a_finding_inside_a_list_names_its_index(probe_client):
    finding = await _probe(probe_client, {"tagged": ["ok", SECRET]})
    assert finding == {
        "type": "string_too_long",
        "loc": ["body", "tagged", 1],
        "msg": "String should have at most 4 characters",
        "ctx": {"max_length": 4},
    }


# --- MCP: a tool's arguments, a schema built in a body, a service's refusal -------------


async def _probe_arguments(
    label: Annotated[str, Field(max_length=8)],
    style: DateStyle,
    names: list[str],
    when: datetime,
    count: int,
) -> dict:
    return {}


PROBE_ARGUMENTS = ("label", "style", "names", "when", "count")


@pytest.fixture
def probe_tool(monkeypatch):
    monkeypatch.setitem(MCP_TOOL_SCOPES, "_probe_arguments", Scope.READ)
    mcp.tool(_probe_arguments)
    yield "_probe_arguments"
    mcp.local_provider.remove_tool("_probe_arguments")


async def _tool_refusal(client: Client, name: str, arguments: dict) -> str:
    with pytest.raises(ToolError) as caught:
        await client.call_tool(name, arguments)
    return str(caught.value)


@pytest.mark.parametrize("argument", [*PROBE_ARGUMENTS, "password", "surprise"])
async def test_no_shape_in_any_tool_argument_is_echoed(probe_tool, argument):
    """Each shape alone, so the other arguments are missing too, and pydantic's text for
    a missing argument spells the whole call. `password` and `surprise` aren't arguments:
    an unexpected one is refused with its value."""
    with _every_log_line() as lines:
        async with Client(mcp) as client:
            for name, shape in SHAPE_VALUES:
                refusal = await _tool_refusal(client, probe_tool, {argument: shape})
                assert not _echoes(refusal), f"{name}: {refusal}"
                assert refusal.startswith("invalid ")
                # And the tool with no arguments at all, which refuses any.
                refusal = await _tool_refusal(client, "get_meta", {argument: shape})
                assert not _echoes(refusal), f"{name}: {refusal}"
    assert not [line for line in lines if _echoes(line)]


async def test_a_tool_s_refusal_names_the_argument_and_the_rule(probe_tool):
    """The control: what REST's 422 says, as one line."""
    async with Client(mcp) as client:
        refusal = await _tool_refusal(
            client,
            probe_tool,
            {"label": "ok", "style": "sideways", "names": [], "when": "2026-01-01T00:00:00Z"},
        )
    assert refusal == (
        "invalid style: Input should be 'locale', 'short', 'medium', 'long' or 'full'; "
        "invalid count: Missing required argument"
    )


@pytest.mark.parametrize(
    ("schema", "field"),
    [
        *[(InstanceSettingsUpdate, name) for name in InstanceSettingsUpdate.model_fields],
        *[(TokenCreate, name) for name in TokenCreate.model_fields],
        (_Probe, "note"),
        (_Probe, "custom"),
    ],
)
async def test_a_schema_built_in_a_tool_body_echoes_nothing(schema, field):
    """A shape the schema accepts builds (a string is a valid setting until the service
    reads it); every other is refused, naming the argument it came from."""
    refused = 0
    for name, shape in SHAPE_VALUES:
        try:
            _build(schema, "data", **{field: shape})
        except ToolError as refusal:
            refused += 1
            assert not _echoes(str(refusal)), f"{name}: {refusal}"
            assert str(refusal).startswith("invalid data.")
    assert refused >= len(SHAPE_VALUES) // 2


def test_a_schema_built_in_a_tool_body_withholds_a_discriminator_s_tag():
    with pytest.raises(ToolError) as caught:
        _build(_Probe, "data", pet={"kind": SECRET})
    assert str(caught.value) == (
        "invalid data.pet: Input tag … found using 'kind' does not match any of the "
        "expected tags: 'cat', 'dog'"
    )


@pytest.mark.parametrize(("name", "value"), TEXT_PARAMS)
async def test_a_service_s_refusal_converted_to_a_tool_error_echoes_nothing(name, value):
    """`_tool_session` hands the service's own sentence to the agent: the starter
    template's source still echoes an over-long value there."""
    with pytest.raises(ToolError) as caught:
        async with _tool_session() as session:
            await update_instance_settings(
                session, InstanceSettingsUpdate(interface_language=value)
            )
    assert SECRET not in str(caught.value)
    assert str(caught.value).startswith("interface_language: not a locale tag")


async def test_the_http_transport_echoes_nothing(anon_client):
    """The same conversion on the wire, and the SDK's own refusal of params that aren't
    a call (`arguments` a string), which never reaches FastMCP."""
    raw, _ = await _mint_direct(scopes=(Scope.READ,))
    bearer = {"Authorization": f"Bearer {raw}"}
    with _every_log_line() as lines:
        async with _enforced_mcp() as client:
            result = await _mcp_call_tool(
                client, bearer, "get_meta", {"password": {"nested": [SECRET]}}
            )
            assert result["isError"] is True
            assert SECRET not in json.dumps(result)
            init = await client.post("/mcp/", json=INITIALIZE, headers={**MCP_HEADERS, **bearer})
            common = {**MCP_HEADERS, **bearer, "mcp-session-id": init.headers["mcp-session-id"]}
            await client.post(
                "/mcp/",
                json={"jsonrpc": "2.0", "method": "notifications/initialized"},
                headers=common,
            )
            bad = await client.post(
                "/mcp/",
                json={
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "get_meta", "arguments": SECRET},
                },
                headers=common,
            )
            assert [m["error"]["message"] for m in _sse_json(bad.text) if m.get("id") == 3] == [
                "Invalid request parameters"
            ]
            assert SECRET not in bad.text
    assert not [line for line in lines if _echoes(line)]


# --- the MCP OAuth protocol routes -----------------------------------------------------
#
# Not rendered by `app.refusals`, deliberately. Their error bodies are the protocol's
# (RFC 6749 §5.2, RFC 7009 §2.2.1, RFC 7591 §3.2.2), written by the copied SDK handlers
# and the proxy, and the protocol fixes their parameter set and names which of them are
# credentials. The SDK renders a validation failure as `loc: msg`, never the input, and
# the proxy's own refusals are fixed sentences. What may appear is a public parameter
# the protocol has the server name back: a client_id, a redirect URI, a requested scope
# (the SDK's "Requested scopes are not valid: …"). So the routes are held here, by the
# fixture's shapes in every credential parameter, rather than rewritten.


async def _register(client, **fields):
    body = {
        "redirect_uris": [NATIVE_CB],
        "token_endpoint_auth_method": "none",
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "client_name": "test client",
        **fields,
    }
    return await client.post("/mcp/register", json=body)


async def test_the_protocol_routes_never_echo_a_credential_parameter():
    fake = FakeIdp()
    async with oauth_app(fake) as (_live, client):
        with _every_log_line() as lines:
            registered = await register(client)
            client_id = registered.json()["client_id"]
            refusals = []
            for name, shape in SHAPE_VALUES:
                for field in ("client_name", "redirect_uris", "token_endpoint_auth_method"):
                    if field == "client_name" and isinstance(shape, str):
                        continue  # a name is metadata the 201 returns, not a refusal
                    refusals.append((name, field, await _register(client, **{field: shape})))
                refusals.append((name, "jwks_uri", await _register(client, jwks_uri=shape)))
            for name, value in TEXT_SHAPES:
                for form in (
                    {
                        "grant_type": "authorization_code",
                        "code": value,
                        "client_id": client_id,
                        "code_verifier": value,
                        "redirect_uri": NATIVE_CB,
                    },
                    {"grant_type": "refresh_token", "refresh_token": value, "client_id": client_id},
                    {
                        "grant_type": "authorization_code",
                        "code": "c",
                        "client_id": client_id,
                        "client_secret": value,
                    },
                    {
                        "grant_type": "authorization_code",
                        "code": "c",
                        "client_id": client_id,
                        "client_assertion": value,
                        "client_assertion_type": JWT_BEARER,
                    },
                    {"grant_type": value, "client_id": client_id},
                ):
                    refusals.append((name, "token", await client.post("/mcp/token", data=form)))
                for form in (
                    {"token": value, "client_id": value},
                    {"token": "t", "client_id": client_id, "client_assertion": value},
                ):
                    refusals.append((name, "revoke", await client.post("/mcp/revoke", data=form)))
    assert len(refusals) >= 50
    for name, where, resp in refusals:
        assert resp.status_code >= 400, f"{name} {where}: {resp.status_code}"
        assert SECRET not in resp.text, f"{name} {where}: {resp.text[:300]}"
    assert not [line for line in lines if SECRET in line]
