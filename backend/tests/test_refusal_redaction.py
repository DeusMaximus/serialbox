"""A refusal never echoes a value the caller sent in a body or a tool's arguments (rule
20; #9).

`app/refusals.py` is the policy: a refusal says where and which rule, in the server's
words, and never carries a value the caller sent in a body or a tool's arguments. This
file holds it on every surface the issue names, within the limits rule 20 states, each
driven with the shared fixture of credential-bearing shapes
(`tests/fixtures/credential_shapes.json`). #34's parts (the MCP transport's envelope
and identifier refusals, the libraries' scalar and preformatted diagnostics,
caller-chosen paths, parameter provenance, registered rules) are held in
`tests/test_refusal_provenance.py`, with the same fixture:

- REST: every route and what it reads, from an inventory written by hand and held to
  the route table in both directions, with any body the walk can't name fields in, or
  read by a route listed as taking none, refused (#35). Then every field of every
  request body, alone and in an otherwise valid request, so the field's service rule
  answers too (#35); an undeclared field, the whole body, the raw body in other
  encodings, a path parameter, and the parser-stage refusals that never reach the 422
  handler (a body over its budget).
- MCP: a tool's arguments as FastMCP validates them, over the in-memory client and the
  HTTP transport; a request schema built inside a tool body (`_build`); a service's
  refusal converted to a tool error (`_tool_session`); and the SDK's own refusal of
  `arguments` that aren't an object.
- The log lines and security events written beside each.
- The parts of the policy one at a time, through a probe app: a custom validator that
  formats the value into its message, a `PydanticCustomError`, a discriminated union.
- The MCP OAuth protocol routes, which the policy does not render (see their section).

Every REST case goes through a client whose 500 comes back as a response (`http_client`,
or one built the same way): a refusal that crashed would otherwise read as one that
echoed nothing.
"""

import inspect
import json
import logging
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal

import fastapi.routing
import pytest
from annotated_types import MaxLen
from fastapi import Body, FastAPI, Form, Request
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute
from fastmcp import Client
from fastmcp.exceptions import ToolError
from httpx import ASGITransport, AsyncClient
from pydantic import AfterValidator, BaseModel, Field
from pydantic_core import PydanticCustomError
from sqlalchemy import text

from app import error_codes
from app.auth import administrator
from app.auth.principal import Scope
from app.auth.registry import MCP_TOOL_SCOPES, iter_effective_routes
from app.auth.resolver import INJECTED_PRINCIPAL_ATTR
from app.auth.setup_token import setup_token_state
from app.db import get_sessionmaker
from app.main import app, create_app
from app.mcp import _build, _tool_session, mcp
from app.models.enums import DateStyle
from app.schemas.auth import TokenCreate
from app.schemas.settings import InstanceSettingsUpdate
from app.services.instance_settings import update_instance_settings
from tests.conftest import claim_principal
from tests.declared import declare_at_startup, declare_routes
from tests.oidc_fake import ORIGIN as OIDC_ORIGIN
from tests.oidc_fake import FakeIdp, oidc_app, oidc_settings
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
    """Without the re-enabling above, every log assertion here would pass on silence.
    The line it hears is an unregistered library record's: its words are withheld, its
    location kept (`app.log_hygiene`, #34)."""
    with _every_log_line() as lines:
        logging.getLogger("fastmcp.server.server").warning("heard %s", "this")
    [line] = lines
    assert line.startswith("MCP library diagnostic at fastmcp.server.server.")
    assert "heard" not in line and "this" not in line.split(":")[0]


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


# --- REST: the inventory of routes and what each reads (#35) ----------------------------

#: Stands for the setup token in a valid body: the walk issues one and puts it there.
ISSUED = "<the issued setup token>"
PASSWORD = "correct-horse-battery-staple"


@dataclass(frozen=True)
class Reads:
    """What one route reads from the caller. `body` is a request the route accepts in
    `state`, with every field the model declares, so a shape put in one field leaves the
    rest valid and the field's own rule, the service's included, is what answers.
    `protocol` marks a route FastAPI doesn't serve and the policy doesn't render (the
    discovery documents; see the MCP OAuth section)."""

    body: dict[str, Any] | None = None
    state: str | None = None
    path: tuple[str, ...] = ()
    query: tuple[str, ...] = ()
    header: tuple[str, ...] = ()
    cookie: tuple[str, ...] = ()
    protocol: bool = False


NOTHING = Reads()
PROTOCOL = Reads(protocol=True)
#: The states a valid body is valid in (`_in_state`).
STATES = ("signed in", "unclaimed", "claimed", "OIDC, unbound")

#: Every route the app itself registers (the `/mcp` mount's are the MCP sections'), and
#: what each reads from the caller, written by hand from the routers rather than read off
#: the route table: a walk that takes its routes from the code under test can't see what
#: the code under test leaves out (#35). `test_the_inventory_is_the_route_table` holds it
#: to the route table in both directions, so a route or an input added, removed or renamed
#: fails there until it is listed here, and once listed the walks below drive it.
INVENTORY: dict[tuple[str, str], Reads] = {
    ("GET", "/meta"): NOTHING,
    ("GET", "/settings"): NOTHING,
    ("PATCH", "/settings"): Reads(
        body={"interface_language": "en-AU", "date_style": "medium", "hour_cycle": "h23"},
        state="signed in",
    ),
    ("GET", "/auth/session"): NOTHING,
    ("POST", "/auth/setup"): Reads(
        body={
            "token": ISSUED,
            "login_name": "walker",
            "password": PASSWORD,
            "reference_currency": "AUD",
        },
        state="unclaimed",
    ),
    ("POST", "/auth/login"): Reads(
        body={"login_name": "admin", "password": PASSWORD}, state="claimed"
    ),
    ("POST", "/auth/oidc/start"): Reads(
        body={"setup_token": ISSUED, "reference_currency": "AUD"}, state="OIDC, unbound"
    ),
    ("GET", "/auth/oidc/callback"): Reads(query=("state", "code", "error")),
    ("POST", "/auth/logout"): NOTHING,
    ("GET", "/auth/tokens"): NOTHING,
    ("POST", "/auth/tokens"): Reads(
        body={"name": "walk", "scopes": ["read"], "expires_at": None}, state="signed in"
    ),
    ("DELETE", "/auth/tokens/{token_id}"): Reads(path=("token_id",)),
    ("GET", "/openapi.json"): NOTHING,
    ("GET", "/docs"): NOTHING,
    ("GET", "/redoc"): NOTHING,
    ("GET", "/healthz"): NOTHING,
    ("GET", "/readyz"): NOTHING,
    ("GET", "/.well-known/oauth-authorization-server/mcp"): PROTOCOL,
    ("HEAD", "/.well-known/oauth-authorization-server/mcp"): PROTOCOL,
    ("OPTIONS", "/.well-known/oauth-authorization-server/mcp"): PROTOCOL,
    ("GET", "/.well-known/openid-configuration/mcp"): PROTOCOL,
    ("HEAD", "/.well-known/openid-configuration/mcp"): PROTOCOL,
    ("OPTIONS", "/.well-known/openid-configuration/mcp"): PROTOCOL,
    ("GET", "/.well-known/oauth-protected-resource/mcp/"): PROTOCOL,
    ("HEAD", "/.well-known/oauth-protected-resource/mcp/"): PROTOCOL,
    ("OPTIONS", "/.well-known/oauth-protected-resource/mcp/"): PROTOCOL,
}
# Each request has a valid control. For an edit, create its target in that request's
# own database. Name and rename are mutually exclusive, exercised separately below.
_PAGE = ("offset", "limit", "include_archived")
_PRODUCT = {
    "manufacturer_party_id": None,
    "model_number": "model",
    "default_category_id": None,
    "end_of_life_on": None,
    "end_of_life_on_latest": None,
    "notes": None,
    "specifications": [],
}
_REFERENCE_INPUTS = {
    "/people": ({"notes": None}, {"notes": None, "membership_id": None}),
    "/places": ({"kind": "room", "parent_id": None, "notes": None},) * 2,
    "/parties": ({"url": None, "notes": None},) * 2,
    "/categories": ({"section_id": None, "asset_tags_in_use": None}, {"asset_tags_in_use": False}),
    "/products": (_PRODUCT, _PRODUCT),
    "/product-slots": (
        {"product_id": None, "slot_type": None, "sort_order": 0},
        {"slot_type": None, "sort_order": 1},
    ),
}
for _path, (_new, _patch) in _REFERENCE_INPUTS.items():
    _detail = _path + "/{record_id}"
    INVENTORY["GET", _path] = Reads(
        query=_PAGE + (("product_id",) if _path == "/product-slots" else ())
    )
    INVENTORY["GET", _detail] = Reads(path=("record_id",))
    INVENTORY["POST", _path] = Reads(body={"name": "First", **_new}, state="signed in")
    INVENTORY["PATCH", _detail] = Reads(
        body={"name": "Corrected", "rename": None, "reason": "Typo", "archived": False, **_patch},
        path=("record_id",),
        state="signed in",
    )
INVENTORY["GET", "/product-fields"] = Reads(query=_PAGE)
INVENTORY["POST", "/product-fields"] = Reads(
    body={
        "key": "size",
        "label": "Size",
        "description": "Size in units",
        "data_type": "number",
        "options": None,
        "unit": "mm",
    },
    state="signed in",
)
_ITEM = dict(
    stage="in_hand",
    condition="unknown",
    disposition=None,
    name="Label",
    serial=None,
    product_id=None,
    category_id=None,
    unit_count=1,
    notes=None,
    last_verified_on=None,
    original_purchase_on=None,
    original_purchase_on_latest=None,
    manufactured_on=None,
    manufactured_on_latest=None,
    occurred_at=None,
    occurred_at_latest=None,
    asset_tag=None,
    place_id=None,
    position=None,
)
INVENTORY["GET", "/items"] = Reads(
    query=_PAGE + ("section_id", "entry", "parts", "role", "q", "all_sections")
)
INVENTORY["GET", "/item-counts"] = Reads(query=("section_id",))
INVENTORY["POST", "/items"] = Reads(
    body=dict(
        _ITEM,
        form="device",
        section_id=None,
        owner_id=None,
        assignee_person_id=None,
        assignee_place_id=None,
    ),
    state="signed in",
)
INVENTORY["GET", "/items/{record_id}"] = Reads(path=("record_id",))
INVENTORY["GET", "/items/{record_id}/events"] = Reads(
    path=("record_id",), query=("offset", "limit")
)
INVENTORY["PATCH", "/items/{record_id}"] = Reads(
    body=dict(_ITEM, reason="Corrected", rename=None),
    path=("record_id",),
    state="signed in",
)
INVENTORY["GET", "/asset-tag-settings"] = NOTHING
INVENTORY["PATCH", "/asset-tag-settings"] = Reads(
    body=dict(
        asset_tag_prefix="LAB",
        asset_tag_auto=True,
        asset_tag_next=2,
        asset_tag_digits=5,
        asset_tags_systems=True,
        asset_tags_parts=False,
        asset_tags_accessories=False,
        asset_tags_expansions=False,
        section=None,
    ),
    state="signed in",
)
for action in ("tree", "slots"):
    INVENTORY["GET", "/items/{record_id}/" + action] = Reads(path=("record_id",))
for action in ("install", "move", "remove"):
    destination = (
        dict(place_id=None, position=None, stage=None)
        if action == "remove"
        else dict(parent_item_id="Host", slot_id=None, purpose=None)
    )
    INVENTORY["POST", "/items/{record_id}/" + action] = Reads(
        path=("record_id",),
        state="signed in",
        body=dict(destination, occurred_at=None, occurred_at_latest=None),
    )
INVENTORY["PATCH", "/installations/{record_id}"] = Reads(
    path=("record_id",),
    state="signed in",
    body=dict(
        slot_id=None,
        opened_at=None,
        opened_at_latest=None,
        closed_at=None,
        closed_at_latest=None,
        reason="Correction",
    ),
)
_RECEIPT = dict(
    kind="purchase",
    currency="USD",
    condition="used",
    seller_type="unknown",
    seller_party_id=None,
    marketplace_party_id=None,
    acquired_on=None,
    acquired_on_latest=None,
    order_reference=None,
    notes=None,
)
INVENTORY["GET", "/acquisitions"] = Reads(query=("offset", "limit"))
INVENTORY["GET", "/tenant-settings"] = NOTHING
INVENTORY["GET", "/acquisitions/{record_id}"] = Reads(path=("record_id",))
INVENTORY["POST", "/acquisitions"] = Reads(
    body=dict(_RECEIPT, lines=[dict(kind="shipping", amount="1")]),
    state="signed in",
)
INVENTORY["PATCH", "/acquisitions/{record_id}"] = Reads(
    body=dict(_RECEIPT, lines=[], add_lines=[], notes="Corrected", reason="Typo"),
    path=("record_id",),
    state="signed in",
)
BODY_ROUTES = [
    (method, path, reads) for (method, path), reads in INVENTORY.items() if reads.body is not None
]


def _bodiless(inventory: dict[tuple[str, str], Reads]) -> list[tuple[str, str]]:
    return [key for key, reads in inventory.items() if reads.body is None and not reads.protocol]


BODILESS = _bodiless(INVENTORY)


class UnclassifiedBody(AssertionError):
    """A route reads its body in a way the walk can't name field by field."""


class InventoryDrift(AssertionError):
    """The route table and the inventory disagree."""


class UndeclaredBodyRead(AssertionError):
    """A route the inventory says takes no body read one."""


def _fastapi_routes(app_: FastAPI) -> dict[object, APIRoute]:
    """The routes FastAPI serves, by endpoint, included routers expanded. A plain
    Starlette route (a discovery document) is the protocol's: it has no dependant."""

    def leaves(routes):
        for route in routes:
            if type(route).__name__ == "_IncludedRouter":
                yield from leaves(route.original_router.routes)
            elif isinstance(route, APIRoute):
                yield route

    return {route.endpoint: route for route in leaves(app_.routes)}


def _params(dependant: Dependant, kind: str) -> list:
    """One kind of parameter, the route's dependencies' included, at every depth."""
    return [
        *getattr(dependant, kind),
        *(param for sub in dependant.dependencies for param in _params(sub, kind)),
    ]


def _body_model(method: str, path: str, route: APIRoute) -> type[BaseModel] | None:
    """The one model a route's body is, or None for no body. Anything else (a mapping, a
    scalar, a form, a file, two bodies, an embedded one) is refused, never skipped: the
    walk can't put a shape in a field it can't name."""
    params = _params(route.dependant, "body_params")
    if not params:
        return None
    if len(params) > 1 or getattr(params[0].field_info, "embed", False):
        raise UnclassifiedBody(f"{method} {path}: more than one body parameter, or embedded")
    model = params[0].field_info.annotation
    if not (inspect.isclass(model) and issubclass(model, BaseModel)):
        raise UnclassifiedBody(f"{method} {path}: its body parameter is {model!r}, not a model")
    return model


def _route_table(app_: FastAPI) -> dict[tuple[str, str], tuple | str]:
    """What `app_` registers, in the inventory's terms: per method and path, the body
    model's fields (None for no body), then the path, query, header and cookie
    parameters; or `protocol`."""
    served = _fastapi_routes(app_)
    found: dict[tuple[str, str], tuple | str] = {}
    for route in iter_effective_routes(app_):
        for method in route.methods:
            if route.endpoint not in served:
                found[(method, route.path)] = "protocol"
                continue
            api_route = served[route.endpoint]
            model = _body_model(method, route.path, api_route)
            found[(method, route.path)] = (
                None if model is None else tuple(sorted(model.model_fields)),
                *(
                    tuple(sorted(param.name for param in _params(api_route.dependant, kind)))
                    for kind in ("path_params", "query_params", "header_params", "cookie_params")
                ),
            )
    return found


def _listed(inventory: dict[tuple[str, str], Reads]) -> dict[tuple[str, str], tuple | str]:
    return {
        key: "protocol"
        if reads.protocol
        else (
            None if reads.body is None else tuple(sorted(reads.body)),
            tuple(sorted(reads.path)),
            tuple(sorted(reads.query)),
            tuple(sorted(reads.header)),
            tuple(sorted(reads.cookie)),
        )
        for key, reads in inventory.items()
    }


def _check_inventory(app_: FastAPI, inventory: dict[tuple[str, str], Reads]) -> None:
    table, listed = _route_table(app_), _listed(inventory)
    if table != listed:
        unlisted = {key: table[key] for key in table.keys() - listed.keys()}
        gone = sorted(listed.keys() - table.keys())
        changed = {
            key: {"listed": listed[key], "registered": table[key]}
            for key in table.keys() & listed.keys()
            if table[key] != listed[key]
        }
        raise InventoryDrift(f"unlisted {unlisted}; not registered {gone}; changed {changed}")


def test_the_inventory_is_the_route_table():
    """Both directions, method by method and input by input."""
    _check_inventory(app, INVENTORY)


def test_the_inventory_is_the_route_table_in_oidc_mode():
    """The same routes in the other mode, where the discovery documents are FastMCP's."""
    _check_inventory(create_app(oidc_settings(), authorization=True), INVENTORY)


def test_the_inventory_drives_every_state():
    """Counted off the literal, so no mutant can empty a parametrize below."""
    assert len(INVENTORY) == 71
    assert len(BODY_ROUTES) == 27
    assert {reads.state for _, _, reads in BODY_ROUTES} == set(STATES)
    assert len(PLACEMENTS) == 238
    assert len(VALID_PLACEMENTS) == 184 * len(SHAPE_VALUES) + 16


def _probe_app(kind: str) -> tuple[FastAPI, dict[tuple[str, str], Reads]]:
    """The shipped routes and one more, listed in the inventory as taking no body: the
    inventory can be brought into line with any route, so what the route reads has to
    be held apart from what someone wrote down."""
    probe = create_app()
    if kind == "a raw Request body":

        @probe.post("/probe")
        async def raw(request: Request) -> dict:
            await request.json()
            return {}

    elif kind == "a form read from the request":

        @probe.post("/probe")
        async def raw_form(request: Request) -> dict:
            await request.form()
            return {}

    elif kind == "the ASGI receive":

        @probe.post("/probe")
        async def raw_receive(request: Request) -> dict:
            await request.receive()
            return {}

    elif kind == "an untyped Body()":

        @probe.post("/probe")
        async def untyped(payload: Annotated[dict, Body()]) -> dict:
            return {}

    elif kind == "a text Body()":

        @probe.post("/probe")
        async def text_body(payload: Annotated[str, Body()]) -> dict:
            return {}

    elif kind == "a model and a second body":

        @probe.post("/probe")
        async def two(payload: TokenCreate, extra: Annotated[str, Body()]) -> dict:
            return {}

    elif kind == "a form field":

        @probe.post("/probe")
        async def form(password: Annotated[str, Form()]) -> dict:
            return {}

    return probe, {**INVENTORY, ("POST", "/probe"): NOTHING}


@pytest.mark.parametrize(
    "kind", ["an untyped Body()", "a text Body()", "a model and a second body", "a form field"]
)
def test_a_body_the_walk_can_t_name_fields_in_turns_it_red(kind):
    probe, inventory = _probe_app(kind)
    with pytest.raises(UnclassifiedBody, match="POST /probe"):
        _check_inventory(probe, inventory)


@contextmanager
def _watching(monkeypatch) -> Iterator[tuple[set, set]]:
    """The endpoints FastAPI ran and those whose request body was read meanwhile. Every
    way to read a body through `Request` (`body()`, `json()`, `form()` on a form's
    content type, FastAPI's own parse) streams it, and a handler can also call the ASGI
    `receive` itself. Only `Request`'s private attributes get past both."""
    ran: set = set()
    read: set = set()
    stream = Request.stream
    receive = Request.receive
    run_endpoint = fastapi.routing.run_endpoint_function

    def watched_stream(self):
        read.add(self.scope.get("endpoint"))
        return stream(self)

    def watched_receive(self):
        inner = receive.fget(self)

        async def received():
            read.add(self.scope.get("endpoint"))
            return await inner()

        return received

    async def watched_run(*, dependant, values, is_coroutine):
        ran.add(dependant.call)
        return await run_endpoint(dependant=dependant, values=values, is_coroutine=is_coroutine)

    monkeypatch.setattr(Request, "stream", watched_stream)
    monkeypatch.setattr(Request, "receive", property(watched_receive))
    monkeypatch.setattr(fastapi.routing, "run_endpoint_function", watched_run)
    yield ran, read


#: The bodies `_check_reads` sends, as httpx's arguments: JSON, a form, and multipart.
BODY_ENCODINGS = (
    {"json": {"surprise": SECRET}},
    {"data": {"surprise": SECRET}},
    {"files": {"surprise": (None, SECRET)}},
)


async def _check_reads(
    app_: FastAPI,
    client: AsyncClient,
    inventory: dict[tuple[str, str], Reads],
    monkeypatch,
    origin: dict = ORIGIN,
) -> set:
    """Send every route the inventory says takes no body a body in each encoding a
    reader might want, and refuse any that reads it: `form()` reads nothing of a JSON
    body, so a form and a multipart body go too (the orchestrator's finding on PR #52).
    Returns the endpoints that ran: a read behind a refusal the request meets first goes
    unseen, so the caller says which must have run."""
    endpoints = {
        (method, route.path): route.endpoint
        for route in iter_effective_routes(app_)
        for method in route.methods
    }
    bodiless = _bodiless(inventory)
    with _watching(monkeypatch) as (ran, read):
        for method, path in bodiless:
            url = path.replace("{token_id}", str(uuid.uuid4())).replace(
                "{record_id}", str(uuid.uuid4())
            )
            for body in BODY_ENCODINGS:
                await client.request(method, url, **body, headers=origin)
    readers = sorted(key for key in bodiless if endpoints[key] in read)
    if readers:
        raise UndeclaredBodyRead(f"listed as taking no body, but read one: {readers}")
    return {key for key in bodiless if endpoints[key] in ran}


async def test_no_route_reads_a_body_it_does_not_declare(http_client, admin, monkeypatch):
    """Signed in, every route the inventory says takes no body runs its handler with a
    body sent, and none reads it. The OIDC callback's handler stops at its mode check
    here; the next test runs it past that."""
    ran = await _check_reads(app, http_client, INVENTORY, monkeypatch)
    assert ran == set(BODILESS)


async def test_no_route_reads_a_body_it_does_not_declare_in_oidc_mode(monkeypatch):
    async with oidc_app(FakeIdp()) as (live, browser):
        ran = await _check_reads(live, browser, INVENTORY, monkeypatch, OIDC_ORIGIN)
    assert ("GET", "/auth/oidc/callback") in ran


@pytest.mark.parametrize(
    "kind", ["a raw Request body", "a form read from the request", "the ASGI receive"]
)
async def test_a_route_that_reads_a_body_it_does_not_declare_turns_the_walk_red(monkeypatch, kind):
    """The issue's probe: a handler reading the request itself, listed as taking nothing,
    passes the inventory and is refused by the reads it makes. `form()` reads only a
    form's content type, so the walk sends one (the orchestrator's finding on PR #52)."""
    probe, inventory = _probe_app(kind)
    _check_inventory(probe, inventory)
    async with AsyncClient(
        transport=ASGITransport(app=probe, raise_app_exceptions=False), base_url="http://test"
    ) as client:
        with pytest.raises(UndeclaredBodyRead, match=r"'POST', '/probe'"):
            await _check_reads(probe, client, {("POST", "/probe"): NOTHING}, monkeypatch)


# --- REST: each shape alone in every field of every request body ------------------------

#: Where a shape goes in a body with nothing else in it: in each declared field, under an
#: undeclared name, or as the whole body.
PLACEMENTS = [
    pytest.param(method, path, placement, id=f"{method} {path} {placement}")
    for method, path, reads in BODY_ROUTES
    for placement in (*reads.body, "<undeclared>", "<whole body>")
]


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
            url = path.replace("{record_id}", str(uuid.uuid4()))
            resp = await http_client.request(method, url, json=body, headers=ORIGIN)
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


# --- REST: every shape in one field of an otherwise valid request (#35) -----------------


def _model_of(method: str, path: str) -> type[BaseModel]:
    [endpoint] = {
        route.endpoint
        for route in iter_effective_routes(app)
        if route.path == path and method in route.methods
    }
    model = _body_model(method, path, _fastapi_routes(app)[endpoint])
    assert model is not None
    return model


def _valid_values(method: str, path: str, field: str) -> list[tuple[str, Any]]:
    """The fixture's shapes, and for a text field with a length bound the secret
    repeated to that bound: the longest value the schema lets through to the service, so
    a tighter rule of the service's is met (the token name's 100 under the schema's 200).
    The fixture's over-long shape is past every schema bound and never gets that far."""
    info = _model_of(method, path).model_fields[field]
    bounds = [item.max_length for item in info.metadata if isinstance(item, MaxLen)]
    if not bounds or info.annotation not in (str, str | None):
        return SHAPE_VALUES
    return [*SHAPE_VALUES, ("at the schema's bound", (SECRET * min(bounds))[: min(bounds)])]


#: Each shape in one field, every other field valid: the missing-sibling walk above can't
#: reach a service, because a token name sent without its scopes is refused for the
#: scopes first.
VALID_PLACEMENTS = [
    pytest.param(method, path, field, value, id=f"{method} {path} {field} {name}")
    for method, path, reads in BODY_ROUTES
    for field in reads.body
    for name, value in _valid_values(method, path, field)
]


@asynccontextmanager
async def _in_state(state: str) -> AsyncIterator[tuple[AsyncClient, str, dict]]:
    """A client on an app in `state`, the setup token a body there carries, and the
    app's own origin for an unsafe method."""
    if state == "OIDC, unbound":
        async with oidc_app(FakeIdp()) as (live, browser):
            yield browser, setup_token_state(live).issue(), OIDC_ORIGIN
        return
    if state == "signed in":
        principal_id, tenant_id = await claim_principal()
        principal = administrator(
            principal_id=principal_id, tenant_id=tenant_id, subject=str(uuid.uuid4())
        )
        setattr(app.state, INJECTED_PRINCIPAL_ATTR, principal)
    else:
        delattr(app.state, INJECTED_PRINCIPAL_ATTR)  # a real anonymous browser
    token = setup_token_state(app).issue()
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test"
    ) as client:
        if state == "claimed":
            body = {
                "token": token,
                "login_name": "admin",
                "password": PASSWORD,
                "reference_currency": "AUD",
            }
            claimed = await client.post("/auth/setup", json=body, headers=ORIGIN)
            assert claimed.status_code == 200, claimed.text
            client.cookies.clear()
        yield client, token, ORIGIN


def _valid_body(reads: Reads, token: str) -> dict[str, Any]:
    assert reads.body is not None
    return {field: token if value == ISSUED else value for field, value in reads.body.items()}


async def _target(client, origin, path, body, field=None):
    if path.startswith(("/items/{record_id}/", "/installations/")):

        async def create(url, **data):
            result = await client.post(url, json=data, headers=origin)
            assert result.status_code == 201, result.text
            return result.json()["id"]

        await create("/items", form="device", stage="in_hand", asset_tag="Host")
        part = await create("/items", form="part", stage="in_hand")
        if not path.endswith("/install"):
            other = await create("/items", form="device", stage="in_hand")
            stay = await create(f"/items/{part}/install", parent_item_id=other)
            if path.startswith("/installations/"):
                await create(f"/items/{part}/remove")
                return path.format(record_id=stay)
        return path.format(record_id=part)
    if path.startswith("/product-slots"):
        product = await client.post("/products", json={"name": "Model"}, headers=origin)
        assert product.status_code == 201, product.text
        product_id = product.json()["id"]
        if path == "/product-slots":
            body["product_id"] = product_id
    if "{record_id}" in path:
        collection = path.split("/{")[0]
        initial = dict(INVENTORY["POST", collection].body)
        if collection == "/product-slots":
            initial["product_id"] = product_id
        created = await client.post(collection, json=initial, headers=origin)
        assert created.status_code == 201, created.text
        path = path.replace("{record_id}", created.json()["id"])
        if "rename" in body:
            body.pop("name" if field == "rename" else "rename")
    return path


@pytest.mark.parametrize(("method", "path"), [(m, p) for m, p, _ in BODY_ROUTES])
async def test_the_inventory_s_valid_body_is_accepted(method, path):
    """The control: the rest of each placement's request is valid, so a refusal there is
    the placed field's."""
    reads = INVENTORY[(method, path)]
    async with _in_state(reads.state) as (client, token, origin):
        body = _valid_body(reads, token)
        url = await _target(client, origin, path, body)
        resp = await client.request(method, url, json=body, headers=origin)
    assert 200 <= resp.status_code < 300, resp.text[:300]


@pytest.mark.parametrize(("method", "path", "field", "value"), VALID_PLACEMENTS)
async def test_no_shape_in_an_otherwise_valid_request_is_echoed(method, path, field, value):
    """A shape the field accepts is stored, and a stored record shown back is not a
    refusal (a token's name is in its 201): only a refusal is held here."""
    reads = INVENTORY[(method, path)]
    with _every_log_line() as lines:
        async with _in_state(reads.state) as (client, token, origin):
            body = _valid_body(reads, token)
            url = await _target(client, origin, path, body, field)
            body[field] = value
            resp = await client.request(method, url, json=body, headers=origin)
    assert resp.status_code < 500, resp.text[:300]
    if resp.status_code >= 400:
        assert not _echoes(resp.text), resp.text[:400]
        assert not [line for line in lines if _echoes(line)]
        assert await _events_echo() == []


async def test_the_token_name_at_the_schema_s_bound_is_the_service_s_refusal():
    """The layer that spoke, for the placement the issue reproduced: the schema lets 200
    characters through and the service's rule refuses past 100."""
    reads = INVENTORY[("POST", "/auth/tokens")]
    async with _in_state("signed in") as (client, token, origin):
        body = {**_valid_body(reads, token), "name": (SECRET * 200)[:200]}
        resp = await client.post("/auth/tokens", json=body, headers=origin)
    assert resp.status_code == 422
    assert resp.json()["code"] == error_codes.VALUE_OUT_OF_RANGE
    assert resp.json()["params"] == {"value": 200}
    assert not _echoes(resp.text)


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
    # Words that share no string with the request (`{"even": 3}`), so only the policy can
    # withhold them: "must be even" held the field's own name, and #64's backstop hid the
    # words whether the policy did or not (#82, `redact-context-custom-words`).
    if value % 2:
        raise ValueError("odd numbers are refused")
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

    declare_routes(probe)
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
    """A validator's words never reach a refusal, wherever the value sits: here the
    secret is nested three levels down in a dict, and the sentence formats it."""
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


async def test_an_unregistered_validator_s_own_words_are_withheld(probe_client):
    """Nothing about a validator's words says where their text came from, so only a
    registered rule's are shown (rule 20, #34; `test_refusal_provenance.py` holds the
    registered ones)."""
    assert await _probe(probe_client, {"even": 3}) == {
        "type": "value_error",
        "loc": ["body", "even"],
        "msg": "Value error",
    }


async def test_a_custom_error_type_keeps_neither_its_context_nor_a_message_with_the_value(
    probe_client,
):
    """Its type too: whoever raised it chose that name (#64)."""
    assert await _probe(probe_client, {"custom": SECRET}) == {
        "type": "unregistered",
        "loc": ["body", "custom"],
        "msg": "Invalid value",
    }


async def test_a_custom_error_type_keeps_no_parameter_even_under_a_schema_name(probe_client):
    """Pydantic's parameters are shown for pydantic's types only: a custom type chose its
    own, whatever it called them."""
    assert await _probe(probe_client, {"named": SECRET}) == {
        "type": "unregistered",
        "loc": ["body", "named"],
        "msg": "Invalid value",
    }


async def test_a_discriminator_s_tag_is_the_caller_s_value(probe_client):
    finding = await _probe(probe_client, {"pet": {"kind": SECRET}})
    assert finding["type"] == "union_tag_invalid"
    # The discriminator's name is the schema's, though the caller sent it too (the key
    # `kind`): the declared schema states it, so it is shown (#64). The tag is the
    # caller's alone.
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
    declare_at_startup(monkeypatch)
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
async def test_a_schema_built_in_a_tool_body_echoes_nothing(monkeypatch, schema, field):
    """A shape the schema accepts builds (a string is a valid setting until the service
    reads it); every other is refused, naming the argument it came from. The probe is a
    model the server declared at startup (#67)."""
    declare_at_startup(monkeypatch, _Probe)
    refused = 0
    for name, shape in SHAPE_VALUES:
        try:
            _build(schema, "data", **{field: shape})
        except ToolError as refusal:
            refused += 1
            assert not _echoes(str(refusal)), f"{name}: {refusal}"
            assert str(refusal).startswith("invalid data.")
    assert refused >= len(SHAPE_VALUES) // 2


def test_a_schema_built_in_a_tool_body_withholds_a_discriminator_s_tag(monkeypatch):
    declare_at_startup(monkeypatch, _Probe)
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
