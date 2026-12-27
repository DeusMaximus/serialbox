"""The REST error envelope (upstream #25): {detail, code, params}, additive over the old body.

`detail` is the pre-#25 contract, unchanged — string for a domain refusal,
FastAPI's list for request validation, and the whole pre-existing suite passing
untouched is the standing proof nothing about it moved. What this file pins is
the *additive* half and the registries that keep the two sides honest:

- the wire matrix: one endpoint per exception class + the FastAPI 422, each
  asserting the full body (which also pins the envelope's key set), the exact
  code, and params equal to the fixture's declaration for that code;
- the registry: `app/error_codes.py` == the union of the inventory and shared fixtures
  `frontend/src/lib/__fixtures__/api-error-codes.json` (the catalogue suite
  reads the same file from its side);
- code shape: exactly two snake_case segments, because the catalogue key is
  `api.<domain>.<condition>` and the catalogue caps nesting at three levels,
  refusing plural-suffixed leaves that aren't plurals;
- MCP: a ToolError still carries the bare English sentence — no code, no JSON.

`http_client` throughout the wire matrix: the point is which status and body a
failure earns, and a broken handler must read as a 500 body, not a re-raised
exception (rule 6).
"""

import json
import re
import uuid
from pathlib import Path

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from app import error_codes
from app.main import app
from app.mcp import mcp

_FIXTURE_PATH = (
    Path(__file__).resolve().parents[2] / "frontend/src/lib/__fixtures__/api-error-codes.json"
)
_SHARED = json.loads(_FIXTURE_PATH.read_text(encoding="utf-8"))["codes"]
_INVENTORY = json.loads(
    (Path(__file__).parent / "fixtures/record-error-codes.json").read_text(encoding="utf-8")
)["codes"]
_FIXTURE = {**_SHARED, **_INVENTORY}

# i18next's plural suffixes — a code leaf ending in one would collide with the
# catalogue's plural handling for its own `api.*` entry.
_PLURAL_SUFFIXES = ("_zero", "_one", "_two", "_few", "_many", "_other")


# --- the registry ---------------------------------------------------------------


def test_fixture_and_module_hold_the_same_codes():
    assert set(_INVENTORY) == {"record.conflict", "record.invalid", "record.missing"}
    assert _INVENTORY.keys().isdisjoint(_SHARED)
    module = set(error_codes.all_codes())
    fixture = set(_FIXTURE)
    assert module == fixture, (
        f"only in app/error_codes.py: {sorted(module - fixture)}; "
        f"only in api-error-codes.json: {sorted(fixture - module)}"
    )


def test_codes_are_exactly_two_snake_case_segments():
    for code in error_codes.all_codes():
        assert re.fullmatch(r"[a-z0-9_]+\.[a-z0-9_]+", code), code


def test_no_two_constants_share_a_code():
    codes = error_codes.all_codes()
    assert len(codes) == len(set(codes))


def test_no_code_leaf_wears_a_plural_suffix():
    for code in error_codes.all_codes():
        leaf = code.rsplit(".", 1)[1]
        assert not leaf.endswith(_PLURAL_SUFFIXES), code


def test_declared_params_are_snake_case_identifiers():
    for code, entry in _FIXTURE.items():
        for param in entry["params"]:
            assert re.fullmatch(r"[a-z0-9_]+", param), f"{code}: {param}"


# --- the wire matrix ------------------------------------------------------------


def _declared(code: str) -> set[str]:
    return set(_FIXTURE[code]["params"])


async def test_404_carries_the_full_envelope(http_client, admin):
    token_id = uuid.uuid4()
    resp = await http_client.delete(f"/auth/tokens/{token_id}")
    assert resp.status_code == 404
    # Full-body equality: this is what pins the envelope's key set to exactly
    # {detail, code, params}, and the params to the fixture's declaration.
    assert resp.json() == {
        "detail": "That access token no longer exists.",
        "code": "auth.token_not_found",
        "params": {},
    }
    assert _declared("auth.token_not_found") == set()


async def test_410_with_no_params_sends_an_empty_object(anon_client):
    from tests.test_auth_local import claim, fresh_client

    await claim(anon_client)
    async with fresh_client() as browser:
        resp = await browser.post(
            "/auth/setup",
            json={
                "login_name": "second",
                "token": "irrelevant",
                "password": "x" * 20,
                "reference_currency": "AUD",
            },
            headers={"Origin": "http://test"},
        )
    assert resp.status_code == 410
    body = resp.json()
    assert body["code"] == "auth.setup_claimed"
    assert isinstance(body["detail"], str)
    assert body["params"] == {}


async def test_422_from_the_service_keeps_the_string_detail(http_client):
    resp = await http_client.patch("/settings", json={"date_style": None})
    assert resp.status_code == 422
    body = resp.json()
    # The string-vs-list shape is the discriminator between "the service
    # refused" and "the schema spoke" — both halves pinned, here and below.
    assert isinstance(body["detail"], str)
    assert body["code"] == "settings.field_required"
    assert body["params"] == {"field": "date_style"}
    assert set(body["params"]) == _declared("settings.field_required")


async def test_422_from_request_validation_keeps_the_list_detail(http_client):
    resp = await http_client.post("/auth/tokens", json={})
    assert resp.status_code == 422
    body = resp.json()
    assert body["code"] == "request.validation"
    assert isinstance(body["detail"], list) and body["detail"]
    for finding in body["detail"]:
        # FastAPI's own finding shape, byte-compatible with the default body.
        assert {"type", "loc", "msg"} <= set(finding)
    assert set(body["params"]) == _declared("request.validation")
    for entry in body["params"]["errors"]:
        assert set(entry) == {"field", "type"}
        # loc[0] (the source, "body") is stripped — the field path stands alone.
        assert not entry["field"].startswith("body")


# --- MCP stays English text -----------------------------------------------------


async def test_tool_error_is_the_bare_sentence():
    from app.auth.mcp_auth import INJECTED_MCP_PRINCIPAL_ATTR
    from app.auth.principal import pat
    from app.models import Role

    # A user's token holds nothing until M3: the scope refusal is the tool error.
    setattr(mcp, INJECTED_MCP_PRINCIPAL_ATTR, pat(write=False, role=Role.USER))
    async with Client(mcp) as client:
        with pytest.raises(ToolError) as excinfo:
            await client.call_tool("get_meta", {})
    # Exact equality: no code prefix, no JSON envelope — the English sentence is
    # the whole MCP surface.
    assert str(excinfo.value) == "read is required to call get_meta; this credential holds no scope"


# --- OpenAPI --------------------------------------------------------------------


def test_openapi_documents_the_envelope():
    schema = app.openapi()
    components = schema["components"]["schemas"]
    # All three members required, both envelopes: the handlers always emit all
    # three, and a weaker generated client is a contract drift.
    assert set(components["ErrorEnvelope"]["required"]) == {"detail", "code", "params"}
    assert set(components["ValidationErrorEnvelope"]["required"]) == {"detail", "code", "params"}
    # Sampled route: the shared responses actually landed on the routers.
    revoke = schema["paths"]["/auth/tokens/{token_id}"]["delete"]
    assert "404" in revoke["responses"]
    assert "ErrorEnvelope" in json.dumps(revoke["responses"]["404"])
    # The parser-stage 400 is declared on every router too.
    assert "400" in revoke["responses"]
    assert "ErrorEnvelope" in json.dumps(revoke["responses"]["400"])


# --- parser-stage 400s ------------------------------------------------------------
# The template has no multipart route, so these drive the handler through a
# probe route on an app of their own — the handler is the app factory's, the
# route is the test's.


def _form_app():
    from fastapi import Form
    from httpx import ASGITransport, AsyncClient

    from app.main import create_app

    probe = create_app()

    @probe.post("/probe-form")
    async def probe_form(field: str = Form(...)) -> dict:
        return {"field": field}

    return AsyncClient(
        transport=ASGITransport(app=probe, raise_app_exceptions=False), base_url="http://test"
    )


async def test_multipart_with_no_boundary_gets_the_envelope():
    async with _form_app() as client:
        resp = await client.post(
            "/probe-form", content=b"broken", headers={"content-type": "multipart/form-data"}
        )
    assert resp.status_code == 400
    body = resp.json()
    assert set(body) == {"detail", "code", "params"}
    assert body["code"] == "request.body_invalid"
    assert body["params"] == {}
    # The wording belongs to the framework — assert its presence, not its bytes.
    assert isinstance(body["detail"], str) and body["detail"]


async def test_unreadable_multipart_body_gets_the_envelope():
    async with _form_app() as client:
        resp = await client.post(
            "/probe-form",
            content=b"broken",
            headers={"content-type": "multipart/form-data; boundary=foo"},
        )
    assert resp.status_code == 400
    body = resp.json()
    assert set(body) == {"detail", "code", "params"}
    assert body["code"] == "request.body_invalid"


async def test_unrouted_paths_keep_the_stock_body(http_client):
    """The delegation half of the 400 branch: Starlette's own 404/405 for paths
    that aren't the API stay deliberately outside the machine contract."""
    resp = await http_client.get("/no/such/route")
    assert resp.status_code == 404
    assert resp.json() == {"detail": "Not Found"}


# --- the raise-site audit (upstream #169 review, P3) -------------------------------------

# Codes emitted by handlers in main.py rather than raised by a service.
# Codes a handler or middleware builds into a response directly rather than
# raising: FastAPI's two parser-stage handlers in app/main.py, and the ingress
# guard's two refusals — 421 and 403 — that `_refusal` in app/ingress.py emits
# before routing, so no exception handler is ever involved (upstream §5.6, M6-1).
_HANDLER_CODES = {
    "request.validation",
    "request.body_invalid",
    "ingress.host_not_allowed",
    "ingress.origin_not_allowed",
    # nginx alone emits this one — `limit_req` on the three OAuth endpoints
    # (frontend/nginx/default.conf.template); the app has no raise site for it.
    "ingress.rate_limited",
    # Rendered, never raised: the pre-routing gate and the protocol guards
    # answer it before any handler (upstream #221 item 1), and nginx's
    # `client_max_body_size` answers the same code on the same routes.
    "ingress.body_too_large",
    # Rendered by the MCP OAuth registration guard when the client-record
    # collection is at its cap (upstream #221 item 2); no raise site.
    "auth.mcp_registrations_full",
}


def _extract_code_and_params(call) -> tuple[str | None, set[str] | None]:
    """The resolved `code=` and the keys of a literal `params=` dict (None when
    params isn't a literal dict) from one Call node."""
    import ast

    code: str | None = None
    params_keys: set[str] | None = set()
    for keyword in call.keywords:
        if keyword.arg == "code":
            value = keyword.value
            if isinstance(value, ast.Attribute):
                code = getattr(error_codes, value.attr, None)
            elif isinstance(value, ast.Constant):
                code = value.value
        elif keyword.arg == "params":
            if isinstance(keyword.value, ast.Dict) and all(
                isinstance(key, ast.Constant) for key in keyword.value.keys
            ):
                params_keys = {key.value for key in keyword.value.keys}
            else:
                params_keys = None
    return code, params_keys


def _walk_app():
    import ast

    app_dir = Path(__file__).resolve().parents[1] / "app"
    for path in sorted(app_dir.rglob("*.py")):
        yield path, app_dir, ast.parse(path.read_text(encoding="utf-8"))


def _raise_sites() -> list[tuple[str, str | None, set[str] | None]]:
    """Every domain-error raise in app/, with its resolved code and the keys of
    its literal params dict (None when params isn't a literal dict)."""
    import ast

    sites: list[tuple[str, str | None, set[str] | None]] = []
    for path, app_dir, tree in _walk_app():
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call)):
                continue
            func = node.exc.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
            if name not in (
                "NotFoundError",
                "ConflictError",
                "InvalidInputError",
                "DomainError",
                "UnauthenticatedError",
                "CredentialRejectedError",
                "ForbiddenError",
                "GoneError",
                "RateLimitedError",
                "UnavailableError",
            ):
                continue
            code, params_keys = _extract_code_and_params(node.exc)
            sites.append((f"{path.relative_to(app_dir)}:{node.lineno}", code, params_keys))
    return sites


def test_every_raise_site_supplies_its_codes_declared_params():
    """The runtime matrix above exercises a handful of codes; this audits all of
    them: each site's literal params dict must carry at least the fixture's
    guaranteed keys, so no writer of a shared code can quietly stop sending
    what a translation is allowed to interpolate (upstream #169 review, P3)."""
    sites = _raise_sites()
    # Vacuity guard: an audit that finds nothing must fail, not pass.
    assert len(sites) >= 30, f"only {len(sites)} raise sites found — the walker broke"
    for where, code, params_keys in sites:
        assert code in _FIXTURE, f"{where}: code {code!r} is not in api-error-codes.json"
        assert params_keys is not None, (
            f"{where}: params must be a literal dict with constant keys — "
            "the audit cannot see through anything else"
        )
        declared = set(_FIXTURE[code]["params"])
        assert declared <= params_keys, (
            f"{where}: {code} guarantees {sorted(declared)} but sends {sorted(params_keys)}"
        )


def test_every_wire_code_is_raised_or_handler_emitted():
    """The other direction: a fixture code nothing emits is either dead or a
    handler's — and the handler set is named, not inferred."""
    raised = {code for _, code, _ in _raise_sites()}
    assert raised | _HANDLER_CODES == set(_FIXTURE)
    assert raised & _HANDLER_CODES == set()


# --- a 422 never echoes a credential (rule 20; Codex on PR #7, finding 1) --------

_SECRET = "hunter2-credential-value"


@pytest.mark.parametrize(
    ("path", "body", "field"),
    [
        # A missing field: pydantic echoes the whole body, password included.
        ("/auth/login", {"password": _SECRET}, "login_name"),
        ("/auth/setup", {"token": _SECRET, "password": _SECRET}, "login_name"),
        # A constrained field over its bound: pydantic echoes the value itself.
        ("/auth/login", {"login_name": "admin", "password": _SECRET * 300}, "password"),
        ("/auth/setup", {"login_name": "a", "token": _SECRET * 30, "password": "x"}, "token"),
        ("/auth/oidc/start", {"setup_token": _SECRET * 30}, "setup_token"),
        # The wrong type for a credential field.
        ("/auth/login", {"login_name": "admin", "password": [_SECRET]}, "password"),
        # Not an object at all: the echoed input is the bare body, named by no field.
        ("/auth/login", _SECRET, ""),
    ],
)
async def test_a_credential_route_s_422_names_the_field_and_echoes_no_value(
    anon_client, path, body, field
):
    resp = await anon_client.post(path, json=body, headers={"Origin": "http://test"})
    # The OIDC start is the other mode's 404 before it parses; the parse still
    # happens first on this app, so the 422 is what answers.
    assert resp.status_code == 422, resp.text
    assert _SECRET not in resp.text
    body_out = resp.json()
    assert body_out["code"] == "request.validation"
    assert field in {entry["field"] for entry in body_out["params"]["errors"]}
    assert all("input" not in finding for finding in body_out["detail"])


async def test_an_ordinary_422_names_the_field_and_echoes_no_value(http_client):
    """No 422 finding echoes a value, a credential or not (`app.refusals`; #9): the server
    can't tell a password typed into the wrong field from a typo. The finding names the
    field and the rule, which is what a client needs to see what it got wrong."""
    resp = await http_client.patch("/settings", json={"date_style": "sideways"})
    assert resp.status_code == 422
    [finding] = resp.json()["detail"]
    assert "input" not in finding
    assert (finding["loc"], finding["type"]) == (["body", "date_style"], "enum")
    assert "sideways" not in resp.text


async def test_a_credential_field_on_any_route_echoes_no_value():
    """Off the auth actions too: no finding echoes its input, whatever the field
    is named (`app.refusals`; #9). Kept from #7 as the case it was written for."""
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from pydantic import BaseModel, Field

    from app.main import create_app

    class Probe(BaseModel):
        name: str
        client_secret: str = Field(max_length=4)

    probe: FastAPI = create_app()

    @probe.post("/probe-credential")
    async def probe_credential(body: Probe) -> dict:
        return {}

    async with AsyncClient(
        transport=ASGITransport(app=probe, raise_app_exceptions=False), base_url="http://test"
    ) as client:
        long_secret = await client.post(
            "/probe-credential", json={"name": "n", "client_secret": _SECRET}
        )
        missing_name = await client.post("/probe-credential", json={"client_secret": _SECRET})
    for resp in (long_secret, missing_name):
        assert resp.status_code == 422
        assert _SECRET not in resp.text
