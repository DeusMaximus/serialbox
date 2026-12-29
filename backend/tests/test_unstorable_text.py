"""Text the database cannot hold is a refusal naming the field, never a 500 (upstream #346).

Rule 16's writers: REST and MCP share the request schemas, and the filters that reach
a query as an argument have the services. `services/text.py` is the one predicate they
all read, and the importer (M1) reads it too when it arrives. The starter template's
writers are few — instance settings, token names, the sign-in actions, the OIDC
callback and the MCP OAuth proxy — and each is driven here.

Driven through `http_client`, whose 500 comes back as a response: the point of each
test is which status a bad value earns.
"""

import inspect
import json
import time
import types
import typing

import pytest
from fastapi.dependencies.utils import get_dependant
from fastmcp.server.auth.cimd import CIMDFetcher
from pydantic import BaseModel

from app.auth.registry import iter_effective_routes
from app.auth.sessions import PLAIN_COOKIE_NAME
from app.auth.setup_token import setup_token_state
from app.main import app
from app.mcp import mcp
from app.routers.auth import OIDC_PROVIDER_ATTR
from app.schemas.base import RequestModel
from app.services import oidc as oidc_service
from app.services.oidc import CallbackError, OidcLoginRefused, validate_id_token_claims
from app.services.text import (
    UNSTORABLE_MESSAGE,
    has_utf8_form,
    is_storable_text,
    require_storable_text,
)
from tests.oidc_fake import OWNER_SUB, FakeIdp
from tests.test_auth_oidc import (
    ORIGIN,
    _administrator,
    _auth_error,
    _callback,
    _params,
    _sign_in,
    _start,
    fresh_browser,
    oidc_app,
)
from tests.test_mcp_oauth import (
    CIMD_CB,
    CIMD_ID,
    NATIVE_CB,
    _bind_administrator,
    _cimd_document,
    _pkce,
    _state_rows,
    authorize,
    oauth_app,
)

UNSTORABLE = [
    pytest.param("a\x00b", id="NUL inside"),
    pytest.param("\x00", id="NUL alone"),
    pytest.param(" \x00 ", id="NUL inside whitespace"),
    pytest.param("a\ud800b", id="unpaired leading surrogate"),
    pytest.param("\udc00", id="unpaired trailing surrogate"),
]
NUL_ONLY = [pytest.param("a\x00b", id="NUL inside"), pytest.param("\x00", id="NUL alone")]
#: Text that looks as unusual and is not: the control on every refusal.
ORDINARY = [
    pytest.param("Rack\tunit\nB", id="tab and newline"),
    pytest.param("\x01bell\x7f", id="other control characters"),
    pytest.param("😀", id="outside the BMP, a surrogate pair in JSON"),
    pytest.param("サーバー", id="not English"),
    pytest.param("�", id="the replacement character"),
]
ZERO_ID = "00000000-0000-0000-0000-000000000000"

# --- the predicate -------------------------------------------------------------------


@pytest.mark.parametrize("value", UNSTORABLE)
def test_what_a_column_cannot_hold(value):
    assert not is_storable_text(value)
    with pytest.raises(ValueError, match="can't store"):
        require_storable_text(value)


@pytest.mark.parametrize("value", [*ORDINARY, pytest.param("", id="empty")])
def test_what_it_can(value):
    assert is_storable_text(value)
    assert require_storable_text(value) == value


# --- REST: every writer that takes a body --------------------------------------------


def _json(body) -> str:
    """A body with what `json.dumps` would refuse to emit as UTF-8 escaped, so it
    reaches the parser as the JSON a client could send."""
    return json.dumps(body)


def _the_refusal(resp, field: str) -> None:
    assert resp.status_code == 422, f"{resp.status_code} {resp.text[:200]}"
    body = resp.json()
    assert body["code"] == "request.validation", body
    # `text_unstorable` is our validator, a registered rule (rule 20, #34), whose words
    # the refusal shows. A constrained `str` (a `min_length`, a pattern) hands the value
    # to pydantic's core first, which has its own word for a value with no UTF-8 form,
    # so that one never reaches ours. Either is a named refusal.
    types_for_field = {
        finding["type"] for finding in body["params"]["errors"] if finding["field"] == field
    }
    assert types_for_field & {"text_unstorable", "string_unicode"}, body
    for finding in body["detail"]:
        if finding["type"] == "text_unstorable":
            assert finding["msg"] == UNSTORABLE_MESSAGE


@pytest.mark.parametrize("value", UNSTORABLE)
@pytest.mark.parametrize("field", ["interface_language"])
async def test_the_settings_refuse_it(http_client, field, value):
    before = (await http_client.get("/settings")).json()
    resp = await http_client.patch(
        "/settings", content=_json({field: value}), headers={"content-type": "application/json"}
    )
    _the_refusal(resp, field)
    assert (await http_client.get("/settings")).json() == before


@pytest.mark.parametrize("value", UNSTORABLE)
async def test_a_token_name_refuses_it(http_client, admin, value):
    resp = await http_client.post(
        "/auth/tokens",
        content=_json({"name": value, "scopes": ["read"]}),
        headers={"content-type": "application/json"},
    )
    _the_refusal(resp, "name")


@pytest.mark.parametrize("value", ORDINARY)
async def test_ordinary_text_is_still_stored_as_written(http_client, admin, value):
    resp = await http_client.post("/auth/tokens", json={"name": value, "scopes": ["read"]})
    assert resp.status_code == 201, resp.text
    assert resp.json()["name"] == value.strip()


async def test_the_refusal_can_echo_a_surrogate_in_a_field_the_model_never_declared(http_client):
    """The 422 names the undeclared key it refuses, and that is what used to fail:
    rendering the body as UTF-8, which is a 500 from the handler the 422 was on its way
    out of."""
    resp = await http_client.patch(
        "/settings",
        content='{"\\ud800": "\\ud800"}',
        headers={"content-type": "application/json"},
    )
    assert resp.status_code == 422, f"{resp.status_code} {resp.text[:200]}"
    assert resp.json()["code"] == "request.validation"


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(
            '{"name": 1e999, "scopes": ["read"]}', id="an overflowing number, a string field"
        ),
        pytest.param('{"name": "n", "scopes": [1e999]}', id="an enum field"),
        pytest.param('{"name": "n", "scopes": -1e999}', id="minus infinity"),
        pytest.param('{"name": NaN, "scopes": ["read"]}', id="NaN, which Python's JSON reads"),
        pytest.param('{"name": Infinity, "scopes": ["\\ud800"]}', id="beside a surrogate"),
        pytest.param('{"name": "\\ud800", "scopes": ["\\udc00", 1e999]}', id="inside a list"),
    ],
)
async def test_the_refusal_stands_whatever_it_cannot_echo(http_client, admin, body):
    """The other value JSON can spell and a response can't (Codex, upstream #353 round 2): Python
    reads `1e999` as infinity, and the 422 echoing it failed on `allow_nan=False`. Valid
    JSON has no spelling for it, so the value is what gets left out. The finding names
    the field, which is what the caller needs."""
    resp = await http_client.post(
        "/auth/tokens", content=body, headers={"content-type": "application/json"}
    )
    assert resp.status_code == 422, f"{resp.status_code} {resp.text[:200]}"
    parsed = json.loads(resp.content, parse_constant=_no_constants)
    assert parsed["code"] == "request.validation"
    assert parsed["params"]["errors"]
    assert all("input" not in finding for finding in parsed["detail"])


def _no_constants(name: str):
    raise AssertionError(f"the response is not JSON: it spells {name}")


async def test_an_anonymous_route_refuses_it_too(http_client):
    resp = await http_client.post(
        "/auth/login",
        content='{"login_name": "admin", "password": 1e999}',
        headers={"content-type": "application/json"},
    )
    assert resp.status_code == 422, f"{resp.status_code} {resp.text[:200]}"


async def test_an_ordinary_422_keeps_the_default_bytes(http_client):
    """`_EchoResponse` is the surrogate's path alone: non-ASCII still leaves as UTF-8.
    A 422 finding echoes no value (#9), so the non-ASCII is a key the finding names."""
    resp = await http_client.patch(
        "/settings",
        content='{"date_style": "sideways", "サーバー": 1}',
        headers={"content-type": "application/json"},
    )
    assert resp.status_code == 422, resp.text
    assert "サーバー".encode() in resp.content


# --- sign-in: a credential is hashed or compared, and never stored as written --------


@pytest.mark.parametrize(
    ("path", "body", "field"),
    [
        ("/auth/login", {"login_name": "admin", "password": "a\ud800b"}, "password"),
        ("/auth/login", {"login_name": "a\ud800b", "password": "p"}, "login_name"),
        (
            "/auth/setup",
            {"login_name": "admin", "token": "t", "password": "a\ud800b"},
            "password",
        ),
        ("/auth/setup", {"login_name": "admin", "token": "a\ud800b", "password": "p"}, "token"),
    ],
)
async def test_a_credential_with_no_utf8_form_is_a_422(http_client, path, body, field):
    """Their fields are constrained, so pydantic's core refuses this itself. What was
    the 500 is the handler, echoing the value in a body it could not encode."""
    resp = await http_client.post(
        path, content=_json(body), headers={"content-type": "application/json"}
    )
    _the_refusal(resp, field)


@pytest.mark.parametrize(
    "path_and_body",
    [
        ("/auth/login", {"login_name": "admin", "password": "a\x00b"}),
        ("/auth/login", {"login_name": "a\x00b", "password": "p"}),
        (
            "/auth/setup",
            {
                "login_name": "admin",
                "token": "a\x00b",
                "password": "p",
                "reference_currency": "AUD",
            },
        ),
    ],
)
async def test_a_nul_in_a_credential_stays_a_wrong_answer(http_client, path_and_body):
    """Never stored as written, so never this defect. A 422 here would also lock out
    a principal whose password holds one, which is why these models stay off the base.
    A sign-in name with a NUL is a malformed name — the same wrong answer, not a 422
    that would tell a guesser which names are well-formed."""
    path, body = path_and_body
    resp = await http_client.post(path, json=body)
    assert resp.status_code == 403, f"{resp.status_code} {resp.text[:200]}"


# --- MCP OAuth: the state store's keys are the client's to name ----------------------


async def test_oauth_lookups_by_a_nul_key_are_the_protocol_s_own_refusals():
    fake = FakeIdp()
    await _bind_administrator()
    async with oauth_app(fake) as (_live, client):
        _verifier, challenge = _pkce()
        resp = await authorize(client, "a\x00b", challenge=challenge)
        assert resp.status_code == 400, f"{resp.status_code} {resp.text[:200]}"

        for grant in (
            {"grant_type": "authorization_code", "code": "c", "code_verifier": "v"},
            {"grant_type": "refresh_token", "refresh_token": "r"},
        ):
            resp = await client.post("/mcp/token", data={**grant, "client_id": "a\x00b"})
            assert resp.status_code == 401, f"{resp.status_code} {resp.text[:200]}"
            assert resp.json()["error"] == "invalid_client"

        resp = await client.post("/mcp/revoke", data={"client_id": "a\x00b", "token": "t"})
        assert resp.status_code == 401, f"{resp.status_code} {resp.text[:200]}"
        assert resp.json()["error"] == "invalid_client"
        assert await _state_rows() == []


@pytest.mark.parametrize(
    "path",
    [
        "/mcp/consent?txn_id=a%00b",
        "/mcp/auth/callback?state=a%00b&code=c",
        "/mcp/authorize?client_id=https%3A%2F%2Fclient.test%2Fa%00b&response_type=code"
        "&redirect_uri=http%3A%2F%2F127.0.0.1%3A1%2Fcb&code_challenge=x"
        "&code_challenge_method=S256",
    ],
    ids=["consent's transaction", "the provider's return", "a document URL as client id"],
)
async def test_the_other_keys_a_browser_names_are_never_a_500(path):
    fake = FakeIdp()
    await _bind_administrator()
    async with oauth_app(fake) as (_live, client):
        resp = await client.get(path, follow_redirects=False)
        assert resp.status_code < 500, f"{resp.status_code} {resp.text[:200]}"
        assert await _state_rows() == []


async def test_a_registered_client_s_nul_code_is_an_invalid_grant():
    """A real client, so the lookup that reaches the store is the code's, not the
    client's: the row key under test is one the request named."""
    fake = FakeIdp()
    await _bind_administrator()
    async with oauth_app(fake) as (_live, client):
        registered = await client.post(
            "/mcp/register",
            json={
                "redirect_uris": [NATIVE_CB],
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
            },
        )
        assert registered.status_code == 201, registered.text
        resp = await client.post(
            "/mcp/token",
            data={
                "grant_type": "authorization_code",
                "client_id": registered.json()["client_id"],
                "code": "a\x00b",
                "code_verifier": "v" * 43,
                "redirect_uri": NATIVE_CB,
            },
        )
        assert resp.status_code == 401, f"{resp.status_code} {resp.text[:200]}"
        assert resp.json()["error"] == "invalid_grant"


# --- OIDC: text a provider sends is text someone sent --------------------------------


def _setup_token_is_live(live, token: str) -> bool:
    return setup_token_state(live).matches(token)


@pytest.mark.parametrize("subject", NUL_ONLY)
async def test_an_unstorable_subject_is_refused_and_keeps_the_setup_token(subject):
    """`sub` is identity, so never edited: refused by the claim contract, on the way
    to the callback's ordinary error. The first claim was a 500 that left the owner
    unclaimed with the setup token already spent, which needs a restart to get back
    (Codex, upstream #353 round 1). The token still works, and the same provider can claim."""
    fake = FakeIdp()
    async with oidc_app(fake) as (live, browser):
        token = setup_token_state(live).issue()
        resp = await _sign_in(fake, browser, sub=subject, setup_token=token)
        assert _auth_error(resp) == CallbackError.FAILED
        assert (await _administrator()).claimed_at is None
        assert _setup_token_is_live(live, token)

        assert _auth_error(await _sign_in(fake, browser, setup_token=token)) is None
        assert (await _administrator()).oidc_subject == OWNER_SUB


@pytest.mark.parametrize("subject", UNSTORABLE)
def test_the_claim_contract_refuses_it_for_the_mcp_proxy_too(subject):
    """`nonce=None` is the proxy's call: one validator, so one answer on both paths.
    The surrogates are driven here because the fake provider's encoder can't sign them;
    a real provider's JSON can spell them, and they decode to this."""
    now = int(time.time())
    claims = {
        "iss": "https://idp.test",
        "aud": "client",
        "iat": now,
        "exp": now + 300,
        "sub": subject,
    }
    with pytest.raises(OidcLoginRefused):
        validate_id_token_claims(claims, issuer="https://idp.test", client_id="client", nonce=None)
    claims["sub"] = "ordinary"
    validate_id_token_claims(claims, issuer="https://idp.test", client_id="client", nonce=None)


@pytest.mark.parametrize(
    ("claims", "stored"),
    [
        pytest.param({"email": "a\x00b"}, None, id="the only label"),
        pytest.param({"email": "a\x00b", "name": "Owner"}, "Owner", id="the next one is taken"),
        pytest.param(
            {"email": "\x00", "name": "a\x00b", "preferred_username": "owner"},
            "owner",
            id="the last one is taken",
        ),
        pytest.param({"email": "owner@idp.test"}, "owner@idp.test", id="control"),
    ],
)
async def test_an_unstorable_label_is_passed_over_on_a_first_claim(claims, stored):
    """A label, not an identity, and optional: a bad one is no reason to refuse the
    owner their instance."""
    fake = FakeIdp()
    async with oidc_app(fake) as (live, browser):
        token = setup_token_state(live).issue()
        assert _auth_error(await _sign_in(fake, browser, setup_token=token, **claims)) is None
        owner = await _administrator()
        assert (owner.oidc_subject, owner.display_name) == (OWNER_SUB, stored)
        assert not _setup_token_is_live(live, token)


def test_a_label_with_no_utf8_form_is_passed_over_too():
    assert oidc_service._display_name({"email": "\ud800", "name": "Owner"}) == "Owner"
    assert oidc_service._display_name({"email": "\udc00"}) is None


async def test_an_unstorable_label_leaves_a_returning_owner_s_alone():
    """The other state: the row has a label already, and the owner still signs in."""
    fake = FakeIdp()
    async with oidc_app(fake) as (live, browser):
        token = setup_token_state(live).issue()
        first = await _sign_in(fake, browser, setup_token=token, email="owner@idp.test")
        assert _auth_error(first) is None
        async with fresh_browser(live) as second:
            assert _auth_error(await _sign_in(fake, second, email="a\x00b")) is None
            assert PLAIN_COOKIE_NAME in second.cookies
        assert (await _administrator()).display_name == "owner@idp.test"


async def test_a_claim_that_rolls_back_keeps_the_setup_token(monkeypatch):
    """The other half of the first test, for any failure after the bind: the token is
    spent by what commits. Consuming it first lost it to whatever failed next."""
    fake = FakeIdp()

    async def failing(*_args, **_kwargs):
        raise RuntimeError("the audit insert failed")

    async with oidc_app(fake) as (live, browser):
        token = setup_token_state(live).issue()
        started = await _start(browser, setup_token=token)
        params = _params(started.json()["authorization_url"])
        fake.next_token = {"id_token": fake.issue(nonce=params["nonce"])}
        monkeypatch.setattr(oidc_service.audit, "record_event", failing)
        assert (await _callback(browser, state=params["state"])).status_code == 500
        monkeypatch.undo()

        assert (await _administrator()).claimed_at is None
        assert _setup_token_is_live(live, token)


async def test_the_oidc_start_refuses_a_setup_token_with_no_utf8_form():
    fake = FakeIdp()
    async with oidc_app(fake) as (_live, browser):
        resp = await browser.post(
            "/auth/oidc/start",
            content=_json({"setup_token": "a\ud800b"}),
            headers={"content-type": "application/json", **ORIGIN},
        )
        _the_refusal(resp, "setup_token")


UNUSABLE_ENDPOINTS = [
    pytest.param("https://idp.test/\ud800", id="a surrogate"),
    pytest.param("https://idp.test/a\x00b", id="a NUL"),
    pytest.param("https://idp.test/\x01", id="a control character"),
    pytest.param(["https://idp.test/token"], id="not a string"),
    pytest.param("javascript:alert(1)", id="not http"),
    pytest.param(None, id="null"),
]


@pytest.mark.parametrize("value", UNUSABLE_ENDPOINTS)
@pytest.mark.parametrize("field", ["authorization_endpoint", "token_endpoint", "jwks_uri"])
async def test_an_unusable_discovery_endpoint_is_an_unavailable_provider(field, value):
    """The operator's own provider, so low exposure, but the same text (Codex, upstream #353
    round 2): `str(...)` cached whatever the document said, and it failed later, as a
    500, at the start or after a good id_token at the callback. Refused where it enters,
    through the answer a provider with no document already gets."""
    fake = FakeIdp()
    fake.discovery_overrides = {field: value}
    async with oidc_app(fake) as (live, browser):
        token = setup_token_state(live).issue()
        resp = await _start(browser, setup_token=token)
        assert resp.status_code == 503, f"{resp.status_code} {resp.text[:200]}"
        assert resp.json()["code"] == "auth.oidc_provider_unavailable"
        assert _setup_token_is_live(live, token)


@pytest.mark.parametrize("value", UNUSABLE_ENDPOINTS)
async def test_an_unusable_revocation_endpoint_is_no_revocation_endpoint(value):
    """Optional and best effort, so unlike the three above it costs nobody a sign-in:
    the provider has told us nothing usable, which is what omitting it says."""
    fake = FakeIdp()
    fake.discovery_overrides = {"revocation_endpoint": value}
    async with oidc_app(fake) as (live, browser):
        token = setup_token_state(live).issue()
        assert _auth_error(await _sign_in(fake, browser, setup_token=token)) is None
        provider = getattr(live.state, OIDC_PROVIDER_ATTR)
        assert (await provider.metadata()).revocation_endpoint is None


async def test_a_usable_revocation_endpoint_is_still_read():
    fake = FakeIdp()
    async with oidc_app(fake) as (live, browser):
        token = setup_token_state(live).issue()
        assert _auth_error(await _sign_in(fake, browser, setup_token=token)) is None
        provider = getattr(live.state, OIDC_PROVIDER_ATTR)
        assert (await provider.metadata()).revocation_endpoint == f"{fake.issuer}/revoke"


async def _cimd_authorize(monkeypatch, **document):
    """An ordinary authorization request from a client whose fetched document says
    this, followed to the consent page. The fetch is mocked beneath the fetcher."""

    async def fetched(_self, client_id_url):
        assert client_id_url == CIMD_ID
        return _cimd_document(**document)

    monkeypatch.setattr(CIMDFetcher, "fetch", fetched)
    fake = FakeIdp()
    await _bind_administrator()
    async with oauth_app(fake) as (_live, client):
        _verifier, challenge = _pkce()
        first = await authorize(client, CIMD_ID, CIMD_CB, challenge=challenge)
        if first.status_code != 302:
            return first
        return await client.get(first.headers["location"], follow_redirects=False)


async def test_a_fetched_client_document_with_no_utf8_form_is_an_unknown_client(monkeypatch):
    """Anyone can host one, and the consent page it reached could not be encoded (Codex,
    upstream #353 round 2). Its ids are identities, so nothing in it is edited: a document that
    can't be displayed or stored is a client we don't have."""
    resp = await _cimd_authorize(monkeypatch, client_name="a\ud800b")
    assert resp.status_code == 400, f"{resp.status_code} {resp.text[:200]}"


@pytest.mark.parametrize("name", ["Some web client", "a\x00b", "ホビーサーチ"])
async def test_a_fetched_client_document_it_can_encode_still_reaches_consent(monkeypatch, name):
    """A NUL leaves HTML as a character, and the state store encrypts: this is about
    the response's encoding, not the column's."""
    resp = await _cimd_authorize(monkeypatch, client_name=name)
    assert resp.status_code == 200, f"{resp.status_code} {resp.text[:200]}"


def test_has_utf8_form_reads_every_string_in_a_json_shape():
    assert has_utf8_form({"a": ["b", {"c": "😀\x00"}], "d": None, "e": 1.5})
    assert not has_utf8_form({"a": ["b", {"c": "\ud800"}]})
    assert not has_utf8_form({"\udc00": 1})
    assert has_utf8_form({"a": object()})  # the shape's other values are not its business


# --- nothing new gets past the sweep -------------------------------------------------


def _models_in(annotation) -> set[type[BaseModel]]:
    if inspect.isclass(annotation) and issubclass(annotation, BaseModel):
        found = {annotation}
        for field in annotation.model_fields.values():
            found |= _models_in(field.annotation)
        return found
    found = set()
    for arg in typing.get_args(annotation):
        found |= _models_in(arg)
    return found


def _dependants():
    """Each REST route's parameters, as FastAPI reads them, dependencies included."""

    def flatten(dependant):
        yield dependant
        for child in dependant.dependencies:
            yield from flatten(child)

    for route in iter_effective_routes(app):
        for dependant in flatten(get_dependant(path=route.path, call=route.endpoint)):
            yield route, dependant


def _request_models() -> set[type[BaseModel]]:
    found: set[type[BaseModel]] = set()
    for _route, dependant in _dependants():
        for param in dependant.body_params:
            found |= _models_in(param.field_info.annotation)
    return found


async def _mcp_tools() -> dict:
    return {tool.name: tool for tool in await mcp.list_tools()}


def _is_text(annotation) -> bool:
    if typing.get_origin(annotation) is typing.Annotated:
        return _is_text(typing.get_args(annotation)[0])
    if annotation is str:
        return True
    if typing.get_origin(annotation) in (typing.Union, types.UnionType):
        return any(_is_text(arg) for arg in typing.get_args(annotation))
    return False


#: Every body type the route graph has today, spelled out so the walk below cannot
#: pass by finding nothing.
SOME_REQUEST_MODELS = {"InstanceSettingsUpdate", "TokenCreate", "LoginRequest"}


def test_every_request_body_comes_from_the_base():
    """Rule 9's shape: what a new route brings is a deliberate act. A new model on
    `BaseModel` would hold text the wildcard validator never sees. The three that stay
    there carry credentials and no text bound for a column: see the sign-in tests."""
    models = _request_models()
    assert SOME_REQUEST_MODELS <= {model.__name__ for model in models}
    strangers = {model.__name__ for model in models if not issubclass(model, RequestModel)}
    assert strangers == {"SetupRequest", "LoginRequest", "OidcStartRequest"}


def test_every_text_query_parameter_is_one_this_suite_drives():
    """A filter is refused by its service, not by a base class, so a new one needs an
    answer. `state`/`code`/`error` are the OIDC callback's: hashed or matched against
    fixed words, never handed to a query as written (the callback's own test covers
    them). Item search and the role vocabulary are driven in test_item_lists."""
    found = set()
    for route, dependant in _dependants():
        for param in (*dependant.query_params, *dependant.body_params):
            if _is_text(param.field_info.annotation):
                found.add((route.path, param.name))
    assert found == {
        ("/items", "role"),
        ("/items", "q"),
        ("/auth/oidc/callback", "state"),
        ("/auth/oidc/callback", "code"),
        ("/auth/oidc/callback", "error"),
    }


async def test_every_flat_text_argument_of_an_mcp_tool_is_accounted_for():
    """The MCP side of the same question, and the place REST's base class does not
    reach: a flat argument goes to a service or into a schema inside the tool."""
    # Item references go through asset_tags.resolve. Search checks q and
    # the role vocabulary in item_lists.page. Driven in test_mcp.
    accounted_for = {
        ("get_item", "record_id"),
        ("get_system", "record_id"),
        ("search", "q"),
        ("search", "role"),
    }
    assert set(await _mcp_tools()) == {
        "get_meta",
        "get_item",
        "get_system",
        "get_acquisition",
        "search",
    }
    found = set()
    for name, tool in (await _mcp_tools()).items():
        signature = inspect.signature(tool.fn)
        hints = typing.get_type_hints(tool.fn)
        for parameter in signature.parameters:
            if _is_text(hints.get(parameter)):
                found.add((name, parameter))
    assert found == accounted_for


async def test_every_mcp_body_type_comes_from_the_base():
    models: set[type[BaseModel]] = set()
    for tool in (await _mcp_tools()).values():
        for hint in typing.get_type_hints(tool.fn).values():
            models |= _models_in(hint)
    # These reads take no body; the rule stands for the first that does.
    assert {m.__name__ for m in models if not issubclass(m, RequestModel)} == set()
