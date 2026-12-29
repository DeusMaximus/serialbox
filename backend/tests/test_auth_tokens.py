"""Personal access tokens (upstream §5.5 family 6 and the `pat:*` principals, upstream §5.6;
upstream §5.8
T5/T6/T7/T10/T11; M6-4, upstream #189).

Management runs under a real injected administrator (`client` with `admin`:
a token belongs to the principal that minted it); the bearer tests
run on the **shipped** app as a real anonymous caller (`anon_client`) presenting
real tokens minted through the route, so the principal comes from the header
and nothing else. The MCP transport is exercised on a fresh enforced app with
its lifespan entered (the FastMCP session manager), driven by hand over the
streamable-HTTP protocol — initialize, initialized, tools/call — because the
transport is bearer-only and the in-memory client carries no header; the
in-memory client is used where the point is the tool-scope middleware alone,
with the pytest seam standing in for the bearer.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app import error_codes
from app.auth import credentials
from app.auth import tokens as token_format
from app.auth.budget import FailureBudgets
from app.auth.mcp_auth import INJECTED_MCP_PRINCIPAL_ATTR
from app.auth.principal import Scope, pat
from app.auth.registry import MCP_TOOL_SCOPES
from app.auth.resolver import INVALID_TOKEN_CHALLENGE
from app.auth.setup_token import setup_token_state
from app.db import get_sessionmaker
from app.main import app, create_app
from app.mcp import mcp as mcp_server
from app.models import PersonalAccessToken, SecurityEvent
from app.routers.auth import BUDGET_ATTR
from app.services import audit
from app.services import tokens as token_service

pytestmark = pytest.mark.anyio

READ = ["read"]
WRITE = ["read", "write"]
TOKEN_SHAPE = re.compile(r"^ptk_([0-9a-f]{12})_([A-Za-z0-9_-]{40,})$")
ORIGIN = {"Origin": "http://test"}
PASSWORD = "correct-horse-battery-staple"

LOOPBACK = ("127.0.0.1", 12345)
MCP_HEADERS = {"Accept": "application/json, text/event-stream"}


def _bearer(raw: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {raw}"}


async def _mint(client, *, name="script", scopes=WRITE, expires_at=None) -> tuple[str, dict]:
    body = {"name": name, "scopes": scopes}
    if expires_at is not None:
        body["expires_at"] = expires_at
    resp = await client.post("/auth/tokens", json=body)
    assert resp.status_code == 201, resp.text
    payload = resp.json()
    return payload["token"], payload


async def _audit_rows(event_type: str) -> list[SecurityEvent]:
    async with get_sessionmaker()() as session:
        rows = await session.execute(
            select(SecurityEvent)
            .where(SecurityEvent.event_type == event_type)
            .order_by(SecurityEvent.occurred_at)
        )
        return list(rows.scalars().all())


async def _row(token_id: str) -> PersonalAccessToken:
    async with get_sessionmaker()() as session:
        row = await session.get(PersonalAccessToken, uuid.UUID(token_id))
        assert row is not None
        return row


async def _mint_direct(
    *, name="script", scopes=(Scope.WRITE,), expires_at=None, principal=None
) -> tuple[str, str]:
    """Mint through the service — for tests on `anon_client`, which clears the
    injected administrator the route-based `_mint` relies on. The token belongs
    to `principal`, or to a fresh administrator in the default tenant. Returns
    `(raw, id)`."""
    from app.auth.principal import administrator
    from tests.conftest import claim_principal

    if principal is None:
        principal_id, tenant_id = await claim_principal(login_name=f"holder-{uuid.uuid4().hex[:8]}")
        principal = administrator(principal_id=principal_id, tenant_id=tenant_id)
    async with get_sessionmaker()() as session:
        raw, row = await token_service.mint_token(
            session, name=name, scopes=set(scopes), expires_at=expires_at, principal=principal
        )
        return raw, str(row.id)


async def _revoke_direct(token_id: str) -> None:
    from app.auth.principal import administrator

    async with get_sessionmaker()() as session:
        row = await session.get(PersonalAccessToken, uuid.UUID(token_id))
        holder = administrator(principal_id=row.principal_id)
    async with get_sessionmaker()() as session:
        await token_service.revoke_token(session, uuid.UUID(token_id), principal=holder)


async def _claim(client) -> str:
    """Claim the (reset-to-unclaimed) instance through the real route; the
    client keeps the session cookie. Returns the CSRF token."""
    token = setup_token_state(app).issue()
    resp = await client.post(
        "/auth/setup",
        json={
            "login_name": "admin",
            "token": token,
            "password": PASSWORD,
            "reference_currency": "AUD",
        },
        headers=ORIGIN,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["csrf_token"]


# --- the token itself -------------------------------------------------------------


def test_the_token_shape_and_what_the_database_holds():
    public_id, raw = token_format.mint_raw()
    match = TOKEN_SHAPE.match(raw)
    assert match and match.group(1) == public_id
    assert token_format.public_id_of(raw) == public_id
    # The stored digest is of the whole token and never equals it.
    assert credentials.digest(raw) != raw and len(credentials.digest(raw)) == 64


@pytest.mark.parametrize(
    "raw",
    ["", "ptk", "ptk_", "ptk_abc_def", "ptk_0123456789ab", "ptk_0123456789ab_short", "nonsense"],
)
def test_a_string_not_shaped_like_a_token_names_no_public_id(raw):
    assert token_format.public_id_of(raw) is None


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (None, None),
        ("Bearer abc", "abc"),
        ("bearer abc", "abc"),  # the scheme is case-insensitive (RFC 7235 §2.1)
        ("BEARER  abc ", "abc"),
        ("Bearer", token_format.MALFORMED),
        ("Bearer ", token_format.MALFORMED),
        ("Basic dXNlcjpwYXNz", token_format.MALFORMED),
        ("Token abc", token_format.MALFORMED),
        ("", token_format.MALFORMED),
    ],
)
def test_only_a_bearer_header_carries_a_token(header, expected):
    headers = {} if header is None else {"authorization": header}
    assert token_format.bearer_from_headers(headers) is expected or (
        token_format.bearer_from_headers(headers) == expected
    )


def test_scopes_round_trip_and_write_implies_read_in_the_column():
    assert token_format.encode_scopes({Scope.READ}) == "read"
    assert token_format.encode_scopes({Scope.WRITE}) == "read,write"
    assert token_format.decode_scopes("read,write") == frozenset({Scope.READ, Scope.WRITE})
    with pytest.raises(ValueError):
        token_format.decode_scopes("read,everything")


# --- management (family 6): mint, list, revoke ------------------------------------


async def test_mint_shows_the_token_once_and_the_list_never_does(client, admin):
    raw, minted = await _mint(client, name="  nightly sync  ", scopes=WRITE)
    match = TOKEN_SHAPE.match(raw)
    assert match, raw
    assert minted["token_prefix"] == match.group(1)
    assert minted["name"] == "nightly sync"  # trimmed
    assert minted["scopes"] == WRITE
    assert minted["expires_at"] is None and minted["revoked_at"] is None
    assert minted["last_used_at"] is None

    listed = await client.get("/auth/tokens")
    assert listed.status_code == 200
    assert listed.headers.get("cache-control") == "no-store"
    rows = listed.json()
    assert [r["id"] for r in rows] == [minted["id"]]
    assert "token" not in rows[0] and "secret_hash" not in rows[0]
    assert raw not in listed.text

    row = await _row(minted["id"])
    assert row.secret_hash == credentials.digest(raw)
    assert row.token_prefix == match.group(1)


async def test_a_token_holds_its_grant_narrowed_by_its_principals_role():
    """A scope narrows a principal and never widens it (brief → *Users and
    permissions*): the resolved bearer holds the intersection of the token's
    grant and the role's scopes — everything granted for an administrator,
    nothing for a user (whose role is M3's to define)."""
    from app.models import Membership, Role
    from tests.conftest import claim_principal

    principal_id, tenant_id = await claim_principal(login_name="holder")
    from app.auth.principal import administrator

    raw, _ = await _mint_direct(
        scopes=(Scope.WRITE, Scope.SENSITIVE),
        principal=administrator(principal_id=principal_id, tenant_id=tenant_id),
    )
    async with get_sessionmaker()() as session:
        resolved = await token_service.resolve_bearer(session, raw)
        assert resolved.principal.scopes == {Scope.READ, Scope.WRITE, Scope.SENSITIVE}
        assert (resolved.principal.principal_id, resolved.principal.tenant_id) == (
            principal_id,
            tenant_id,
        )
        membership = (
            await session.execute(select(Membership).where(Membership.principal_id == principal_id))
        ).scalar_one()
        membership.role = Role.USER
        await session.commit()
    async with get_sessionmaker()() as session:
        demoted = await token_service.resolve_bearer(session, raw)
        assert demoted.ok
        assert demoted.principal.scopes == frozenset()


async def test_the_mint_response_is_no_store(client, admin):
    resp = await client.post("/auth/tokens", json={"name": "x", "scopes": READ})
    assert resp.status_code == 201
    assert resp.headers.get("cache-control") == "no-store"


@pytest.mark.parametrize(
    ("requested", "stored"),
    [
        (["read"], "read"),
        (["write"], "read,write"),
        (["read", "write"], "read,write"),
        (["write", "read"], "read,write"),
        (["read", "sensitive"], "read,sensitive"),
        (["sensitive", "write"], "read,write,sensitive"),
    ],
)
async def test_the_stored_grant_is_canonical(client, admin, requested, stored):
    _raw, minted = await _mint(client, scopes=requested)
    assert (await _row(minted["id"])).scopes == stored
    assert minted["scopes"] == stored.split(",")


@pytest.mark.parametrize(
    ("scopes", "code"),
    [
        ([], error_codes.REQUEST_VALIDATION),  # the schema's min_length
        (["admin"], error_codes.AUTH_TOKEN_SCOPE_INVALID),
        (["read", "admin"], error_codes.AUTH_TOKEN_SCOPE_INVALID),
        (["write", "admin"], error_codes.AUTH_TOKEN_SCOPE_INVALID),
        # Sensitive alone grants nothing to read the sensitive field with.
        (["sensitive"], error_codes.AUTH_TOKEN_SCOPE_INVALID),
        (["everything"], error_codes.REQUEST_VALIDATION),  # not a Scope at all
        (["collection:read"], error_codes.REQUEST_VALIDATION),  # the source's old spelling
    ],
)
async def test_no_admin_and_no_unknown_scope_can_be_minted(client, admin, scopes, code):
    resp = await client.post("/auth/tokens", json={"name": "x", "scopes": scopes})
    assert resp.status_code == 422, resp.text
    assert resp.json()["code"] == code
    async with get_sessionmaker()() as session:
        assert await session.scalar(select(func.count()).select_from(PersonalAccessToken)) == 0


@pytest.mark.parametrize(
    ("name", "code"),
    [
        ("", error_codes.REQUEST_VALIDATION),
        ("   ", error_codes.NAME_BLANK),
        ("\t\n", error_codes.NAME_BLANK),
        ("n" * 101, error_codes.VALUE_OUT_OF_RANGE),
    ],
)
async def test_a_token_needs_a_real_name(client, admin, name, code):
    resp = await client.post("/auth/tokens", json={"name": name, "scopes": READ})
    assert resp.status_code == 422, resp.text
    assert resp.json()["code"] == code


async def test_expiry_null_future_and_past(client, admin):
    _raw, never = await _mint(client, expires_at=None)
    assert never["expires_at"] is None
    future = (datetime.now(UTC) + timedelta(days=30)).isoformat()
    _raw, dated = await _mint(client, expires_at=future)
    assert datetime.fromisoformat(dated["expires_at"]) == datetime.fromisoformat(future)
    past = (datetime.now(UTC) - timedelta(seconds=1)).isoformat()
    resp = await client.post("/auth/tokens", json={"name": "x", "scopes": READ, "expires_at": past})
    assert resp.status_code == 422
    assert resp.json()["code"] == error_codes.AUTH_TOKEN_EXPIRY_IN_PAST
    naive = await client.post(
        "/auth/tokens", json={"name": "x", "scopes": READ, "expires_at": "2099-01-01T00:00:00"}
    )
    assert naive.status_code == 422
    assert naive.json()["code"] == error_codes.SETTINGS_VALUE_INVALID


#: The reproduction's name (#69): a value the caller chose, which no kept record and no
#: response but the mint's own may hold.
EXPIRY_PLACEHOLDER = "placeholder-credential-value"

#: (expires_at as sent, the refusal's code, or None where it mints). Literals (#69). The
#: latest instant a stored expiry can be read back as is the last microsecond of 9999 in
#: UTC (Python's `datetime.max`; the column itself, `timestamptz`, holds more). A negative
#: offset moves the UTC instant later: `-01:00` on 23:59:59 is 00:59:59 in year 10000, the
#: reproduction, and `-01:00` on 23:00:00 is one second past the last whole second that
#: mints. A positive offset on year 1's first hour overflows at the other end, an instant
#: already refused as past.
OUT_OF_RANGE = error_codes.SETTINGS_VALUE_INVALID
IN_THE_PAST = error_codes.AUTH_TOKEN_EXPIRY_IN_PAST
EXPIRY_BOUNDARY = [
    ("9999-12-31T23:59:59Z", None),
    ("9999-12-31T23:59:59.999999Z", None),
    ("9999-12-31T22:59:59-01:00", None),
    ("9999-12-31T23:00:00-01:00", OUT_OF_RANGE),
    ("9999-12-31T23:59:59-01:00", OUT_OF_RANGE),
    ("9999-12-31T23:59:59-00:01", OUT_OF_RANGE),
    ("0001-01-01T00:00:00+01:00", IN_THE_PAST),
]


@pytest.mark.parametrize(("expires_at", "code"), EXPIRY_BOUNDARY)
async def test_an_expiry_utc_cannot_hold_is_a_422_naming_the_field(
    http_client, admin, expires_at, code
):
    """#69: an expiry whose UTC instant falls past what a stored expiry can be read back
    as is refused by the service, naming `expires_at`, not a 500 at the database; the
    last instant inside it mints and reads back as sent."""
    resp = await http_client.post(
        "/auth/tokens",
        json={"name": EXPIRY_PLACEHOLDER, "scopes": READ, "expires_at": expires_at},
    )
    if code is None:
        assert resp.status_code == 201, resp.text
        stored = datetime.fromisoformat(resp.json()["expires_at"])
        assert stored == datetime.fromisoformat(expires_at)
        return
    assert resp.status_code == 422, resp.text
    body = resp.json()
    assert body["code"] == code
    if code == OUT_OF_RANGE:
        assert body["params"] == {"field": "expires_at"}
    assert EXPIRY_PLACEHOLDER not in resp.text and expires_at not in resp.text


@pytest.mark.parametrize(("expires_at", "code"), EXPIRY_BOUNDARY)
async def test_the_expiry_bound_is_the_services(admin, expires_at, code):
    """The predicate is the service's (rule 16), so every writer that mints holds it: the
    service refuses what the route refuses, with the same domain error."""
    value = datetime.fromisoformat(expires_at)
    if code is None:
        assert token_service.validate_expiry(value, now=datetime.now(UTC)) == value
        return
    with pytest.raises(token_service.InvalidInputError) as refused:
        token_service.validate_expiry(value, now=datetime.now(UTC))
    assert refused.value.code == code


async def test_revoke_is_idempotent_and_an_unknown_id_is_404(client, admin):
    _raw, minted = await _mint(client)
    first = await client.delete(f"/auth/tokens/{minted['id']}")
    assert first.status_code == 204
    revoked_at = (await _row(minted["id"])).revoked_at
    assert revoked_at is not None
    again = await client.delete(f"/auth/tokens/{minted['id']}")
    assert again.status_code == 204
    assert (await _row(minted["id"])).revoked_at == revoked_at  # not re-stamped
    listed = (await client.get("/auth/tokens")).json()
    assert listed[0]["revoked_at"] is not None
    missing = await client.delete(f"/auth/tokens/{uuid.uuid4()}")
    assert missing.status_code == 404
    assert missing.json()["code"] == error_codes.AUTH_TOKEN_NOT_FOUND


async def test_mint_and_revoke_are_audited_without_the_secret(client, admin):
    raw, minted = await _mint(client, scopes=READ)
    await client.delete(f"/auth/tokens/{minted['id']}")
    minted_rows = await _audit_rows(audit.TOKEN_MINTED)
    revoked_rows = await _audit_rows(audit.TOKEN_REVOKED)
    assert [(e.principal_kind, e.target, e.detail) for e in minted_rows] == [
        ("session", "/auth/tokens", f"token={minted['id']} scopes=read")
    ]
    assert [(e.principal_kind, e.target, e.detail) for e in revoked_rows] == [
        # The route template, never the path as sent (rule 20, #34); the detail names
        # the token.
        ("session", "/auth/tokens/{token_id}", f"token={minted['id']}")
    ]
    async with get_sessionmaker()() as session:
        for event in (await session.execute(select(SecurityEvent))).scalars():
            assert raw not in (event.detail or "") and raw not in (event.target or "")


async def test_a_token_cannot_manage_tokens(anon_client):
    """Family 6 is `admin` — the owner's session alone (T6). A write
    token, the strongest bearer there is, is 403 on every management route."""
    raw, token_id = await _mint_direct(scopes=(Scope.WRITE,))
    for method, path in (
        ("GET", "/auth/tokens"),
        ("POST", "/auth/tokens"),
        ("DELETE", f"/auth/tokens/{token_id}"),
    ):
        resp = await anon_client.request(
            method, path, headers=_bearer(raw), json={"name": "x", "scopes": READ}
        )
        assert resp.status_code == 403, (method, path, resp.text)
        assert resp.json()["code"] == error_codes.AUTH_FORBIDDEN
    # Nothing was minted or revoked by the attempt.
    assert (await _row(token_id)).revoked_at is None
    async with get_sessionmaker()() as session:
        assert await session.scalar(select(func.count()).select_from(PersonalAccessToken)) == 1


# --- the bearer on REST (families 4/5/6, and 2/3) ---------------------------------


async def test_a_read_token_reads_and_cannot_reconfigure(anon_client):
    raw, _ = await _mint_direct(scopes=(Scope.READ,))
    assert (await anon_client.get("/meta", headers=_bearer(raw))).status_code == 200
    assert (await anon_client.get("/settings", headers=_bearer(raw))).status_code == 200
    settings = await anon_client.patch(
        "/settings", json={"date_style": "short"}, headers=_bearer(raw)
    )
    assert settings.status_code == 403
    assert settings.json()["code"] == error_codes.AUTH_FORBIDDEN


async def test_a_write_token_owes_no_origin_or_csrf_and_is_still_not_admin(anon_client):
    """A bearer-borne unsafe request owes neither an Origin nor the session-bound
    CSRF token (upstream §5.6: those are the cookie's controls): the starter template
    has no write route a write token reaches, so the proof is which refusal an
    unsafe admin route gives it — the scope's, never the cookie's."""
    raw, _ = await _mint_direct(scopes=(Scope.WRITE,))
    settings = await anon_client.patch(
        "/settings", json={"date_style": "short"}, headers=_bearer(raw)
    )
    assert settings.status_code == 403
    assert settings.json()["code"] == error_codes.AUTH_FORBIDDEN


@pytest.mark.parametrize(
    ("method", "path"),
    [("POST", "/auth/login"), ("POST", "/auth/logout"), ("POST", "/auth/setup")],
)
async def test_a_token_is_refused_on_the_auth_actions(anon_client, method, path):
    """Family 3 (upstream §5.5): a token cannot log in, log out or claim — 403, not the
    action's own answer."""
    raw, _ = await _mint_direct(scopes=(Scope.WRITE,))
    resp = await anon_client.request(
        method,
        path,
        headers={**_bearer(raw), **ORIGIN},
        json={"login_name": "admin", "password": PASSWORD, "token": "irrelevant"},
    )
    assert resp.status_code == 403, resp.text
    assert resp.json()["code"] == error_codes.AUTH_FORBIDDEN


async def test_the_session_read_admits_a_token_and_reports_the_instance_state(anon_client):
    raw, _ = await _mint_direct(scopes=(Scope.WRITE,))
    resp = await anon_client.get("/auth/session", headers=_bearer(raw))
    assert resp.status_code == 200
    body = resp.json()
    # The token's holder claimed the instance; a token is never a signed-in browser.
    assert body["state"] == "anonymous"
    assert body["csrf_token"] is None
    assert body["login_name"] is None and body["role"] is None


async def test_liveness_admits_a_valid_bearer(anon_client):
    raw, _ = await _mint_direct(scopes=(Scope.READ,))
    assert (await anon_client.get("/healthz", headers=_bearer(raw))).status_code == 200


async def test_a_bearer_beside_a_cookie_is_decided_as_a_bearer(anon_client):
    await _claim(anon_client)  # the client now carries a session cookie
    raw, _ = await _mint_direct(scopes=(Scope.WRITE,))
    # No CSRF token, no Origin — a cookie-borne PATCH would be refused by the
    # cookie's controls; the bearer makes the request bearer-borne, and what
    # refuses it is the bearer's scope.
    as_bearer = await anon_client.patch(
        "/settings", json={"date_style": "short"}, headers=_bearer(raw)
    )
    assert as_bearer.status_code == 403
    assert as_bearer.json()["code"] == error_codes.AUTH_FORBIDDEN
    # And a *failing* bearer beside a valid cookie is 401 — the cookie is not
    # consulted once a bearer was presented (upstream §5.5, no silent downgrade).
    wrong = await anon_client.get("/meta", headers=_bearer(_wrong_secret(raw)))
    assert wrong.status_code == 401
    assert wrong.json()["code"] == error_codes.AUTH_BEARER_INVALID
    # The cookie alone still works: it was never revoked.
    assert (await anon_client.get("/meta")).status_code == 200


async def test_a_token_in_the_query_string_is_not_a_credential(anon_client):
    """A well-shaped *fake* token — a live one never travels in a URI, not even
    here (Codex upstream #202 round 2, f5): request lines are what access logs record.
    The anonymous 401 is the proof the parameter is ignored — an implementation
    honouring it would answer `auth.bearer_invalid` for this value."""
    fake = f"ptk_{'0' * 12}_{'A' * 43}"
    resp = await anon_client.get("/meta", params={"access_token": fake})
    assert resp.status_code == 401
    assert resp.json()["code"] == error_codes.AUTH_UNAUTHENTICATED  # anon, not "invalid"
    assert resp.headers["www-authenticate"] == "Bearer"


async def test_an_anonymous_401_carries_the_bearer_challenge(anon_client):
    resp = await anon_client.get("/meta")
    assert resp.status_code == 401
    assert resp.headers["www-authenticate"] == "Bearer"


async def test_every_401_carries_a_challenge_and_the_form_failures_are_403(anon_client):
    """RFC 9110 §15.5.2: a 401 owes a challenge applicable to the resource. The
    family-3 routes refuse a bearer, so a wrong setup token and a wrong password
    cannot be 401s at all — they are 403 (`CredentialRejectedError`), with no
    challenge and the same codes as before (Codex upstream #202 round 2, f4). Every 401
    the app *does* produce carries one: the scoped-route anon 401, the failed
    bearer, the MCP transport's."""
    setup_token_state(app).issue()
    wrong_token = await anon_client.post(
        "/auth/setup",
        json={
            "login_name": "admin",
            "token": "not-it",
            "password": PASSWORD,
            "reference_currency": "AUD",
        },
        headers=ORIGIN,
    )
    assert wrong_token.status_code == 403
    assert wrong_token.json()["code"] == error_codes.AUTH_SETUP_TOKEN_INVALID
    assert "www-authenticate" not in wrong_token.headers
    setattr(app.state, BUDGET_ATTR, FailureBudgets())
    await _claim(anon_client)
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test"
    ) as fresh:
        wrong_password = await fresh.post(
            "/auth/login",
            json={"login_name": "admin", "password": "not-the-password"},
            headers=ORIGIN,
        )
        assert wrong_password.status_code == 403
        assert wrong_password.json()["code"] == error_codes.AUTH_LOGIN_FAILED
        assert "www-authenticate" not in wrong_password.headers
        # And every 401 that remains names its scheme.
        raw, _ = await _mint_direct()
        for headers in ({}, _bearer(_wrong_secret(raw))):
            resp = await fresh.get("/meta", headers=headers)
            assert resp.status_code == 401
            assert resp.headers["www-authenticate"].startswith("Bearer"), headers


async def test_last_used_is_touched_on_use_and_not_on_failure(anon_client):
    raw, token_id = await _mint_direct(scopes=(Scope.READ,))
    assert (await _row(token_id)).last_used_at is None
    await anon_client.get("/meta", headers=_bearer(_wrong_secret(raw)))
    assert (await _row(token_id)).last_used_at is None
    before = datetime.now(UTC)
    assert (await anon_client.get("/meta", headers=_bearer(raw))).status_code == 200
    touched = (await _row(token_id)).last_used_at
    assert touched is not None and touched >= before - timedelta(seconds=5)


# --- presented and failed: one answer for every reason (T7, T11) --------------------


def _wrong_secret(raw: str) -> str:
    public_id = token_format.public_id_of(raw)
    return f"ptk_{public_id}_{'A' * 43}"


async def _expire(token_id: str) -> None:
    async with get_sessionmaker()() as session:
        row = await session.get(PersonalAccessToken, uuid.UUID(token_id))
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        await session.commit()


async def _failures() -> dict[str, dict[str, str]]:
    """Every failure kind as the headers a client would send: an unknown id
    (right shape, no row), a wrong secret (real id), malformed strings, the
    wrong scheme, an empty bearer, a revoked token and an expired one."""
    live, _ = await _mint_direct()
    revoked_raw, revoked_id = await _mint_direct()
    await _revoke_direct(revoked_id)
    expired_raw, expired_id = await _mint_direct()
    await _expire(expired_id)
    return {
        "unknown id": _bearer(f"ptk_{'0' * 12}_{'B' * 43}"),
        "wrong secret": _bearer(_wrong_secret(live)),
        "malformed": _bearer("ptk_not-a-token"),
        "not shaped at all": _bearer("nonsense"),
        "wrong scheme": {"Authorization": "Basic dXNlcjpwYXNz"},
        "empty bearer": {"Authorization": "Bearer "},
        "revoked": _bearer(revoked_raw),
        "expired": _bearer(expired_raw),
    }


@pytest.mark.parametrize("path", ["/meta", "/auth/session", "/healthz", "/auth/tokens"])
async def test_every_failed_bearer_is_the_same_401_on_every_route(anon_client, path):
    """Presented and failed → 401 with `error="invalid_token"`, the anonymous
    families included (upstream §5.5), and byte-identical bodies across the reasons (T11)."""
    bodies = {}
    for reason, headers in (await _failures()).items():
        resp = await anon_client.get(path, headers=headers)
        assert resp.status_code == 401, (reason, path, resp.text)
        assert resp.headers["www-authenticate"] == INVALID_TOKEN_CHALLENGE, reason
        assert resp.headers.get("cache-control") == "no-store" or path == "/healthz"
        bodies[reason] = resp.json()
    assert len({json.dumps(b, sort_keys=True) for b in bodies.values()}) == 1, bodies
    assert next(iter(bodies.values()))["code"] == error_codes.AUTH_BEARER_INVALID


async def test_a_failed_bearer_is_not_a_login_attempt(anon_client):
    """A stale bearer on `POST /auth/login` is 401 `bearer_invalid` — and
    retrying without it enters the normal login flow (upstream §5.5)."""
    raw, _ = await _mint_direct()
    stale = await anon_client.post(
        "/auth/login",
        json={"login_name": "admin", "password": PASSWORD},
        headers={**_bearer(_wrong_secret(raw)), **ORIGIN},
    )
    assert stale.status_code == 401
    assert stale.json()["code"] == error_codes.AUTH_BEARER_INVALID
    assert await _audit_rows(audit.LOGIN_FAILED) == []
    # Without it: no principal signs in as "admin", so the login's own refusal
    # — a different status and code, from the login flow.
    plain = await anon_client.post(
        "/auth/login", json={"login_name": "admin", "password": PASSWORD}, headers=ORIGIN
    )
    assert plain.status_code == 403
    assert plain.json()["code"] == error_codes.AUTH_LOGIN_FAILED


async def test_use_after_revoke_is_audited_even_though_the_request_is_refused(anon_client):
    raw, token_id = await _mint_direct(scopes=(Scope.WRITE,))
    await _revoke_direct(token_id)
    resp = await anon_client.get("/meta", headers=_bearer(raw))
    assert resp.status_code == 401
    rows = await _audit_rows(audit.TOKEN_USE_AFTER_REVOKE)
    assert [(e.principal_kind, e.principal_subject, e.target, e.detail) for e in rows] == [
        ("pat:write", token_id, "/meta", f"token={token_id}")
    ]
    # …in the token's tenant (rules 15 and 17).
    assert rows[0].tenant_id is not None
    # A wrong secret against the revoked id is a guess, not a leak: no row.
    await anon_client.get("/meta", headers=_bearer(_wrong_secret(raw)))
    assert len(await _audit_rows(audit.TOKEN_USE_AFTER_REVOKE)) == 1


async def test_an_expired_token_is_refused_without_a_leak_row(anon_client):
    raw, token_id = await _mint_direct(scopes=(Scope.WRITE,))
    await _expire(token_id)
    assert (await anon_client.get("/meta", headers=_bearer(raw))).status_code == 401
    assert await _audit_rows(audit.TOKEN_USE_AFTER_REVOKE) == []


async def test_a_future_expiry_still_admits(anon_client):
    future = datetime.now(UTC) + timedelta(hours=1)
    raw, _ = await _mint_direct(scopes=(Scope.READ,), expires_at=future)
    assert (await anon_client.get("/meta", headers=_bearer(raw))).status_code == 200


def _spy_compare_digest(monkeypatch) -> list[tuple[str, str]]:
    calls: list[tuple[str, str]] = []
    real = credentials.hmac.compare_digest

    def spying(a, b):
        calls.append((a, b))
        return real(a, b)

    monkeypatch.setattr(credentials.hmac, "compare_digest", spying)
    return calls


async def test_an_unknown_id_and_a_wrong_secret_do_the_same_compare(monkeypatch):
    """T11 by construction: the compare is `compare_digest` on the digests, and
    an id that names no row compares against `DUMMY_DIGEST` rather than
    returning early."""
    raw, token_id = await _mint_direct(scopes=(Scope.READ,))
    stored = (await _row(token_id)).secret_hash
    calls = _spy_compare_digest(monkeypatch)
    async with get_sessionmaker()() as session:
        unknown = await token_service.resolve_bearer(session, f"ptk_{'0' * 12}_{'B' * 43}")
        wrong = await token_service.resolve_bearer(session, _wrong_secret(raw))
        right = await token_service.resolve_bearer(session, raw)
    assert (unknown.ok, unknown.reason) == (False, "unknown")
    assert (wrong.ok, wrong.reason) == (False, "mismatch")
    assert right.ok and right.principal.label == "pat:read"
    assert [expected for _presented, expected in calls] == [
        token_format.DUMMY_DIGEST,
        stored,
        stored,
    ]


# --- MCP (T5: bearer only, never a cookie; T6: per-tool scope over HTTP) ------------


@asynccontextmanager
async def _enforced_mcp():
    """A fresh enforced app with its lifespan entered (the FastMCP session
    manager), as an ASGI client from a loopback peer with an allowed Host."""
    live = create_app(authorization=True)
    async with live.router.lifespan_context(live):
        transport = ASGITransport(app=live, client=LOOPBACK, raise_app_exceptions=False)
        async with AsyncClient(
            transport=transport, base_url="http://127.0.0.1:8000", headers={"Host": "localhost"}
        ) as client:
            yield client


INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test_auth_tokens", "version": "0"},
    },
}


def _sse_json(text: str) -> list[dict]:
    return [json.loads(line[5:].strip()) for line in text.splitlines() if line.startswith("data:")]


async def _mcp_call_tool(client, headers: dict[str, str], name: str, arguments: dict) -> dict:
    """Drive the streamable-HTTP protocol by hand: initialize, the initialized
    notification, then `tools/call`. Returns the JSON-RPC result."""
    init = await client.post("/mcp/", json=INITIALIZE, headers={**MCP_HEADERS, **headers})
    assert init.status_code == 200, init.text
    session_id = init.headers["mcp-session-id"]
    common = {**MCP_HEADERS, **headers, "mcp-session-id": session_id}
    ack = await client.post(
        "/mcp/",
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        headers=common,
    )
    assert ack.status_code == 202, ack.text
    call = await client.post(
        "/mcp/",
        json={
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
        headers=common,
    )
    assert call.status_code == 200, call.text
    messages = [m for m in _sse_json(call.text) if m.get("id") == 2]
    assert messages, call.text
    return messages[-1]["result"]


async def test_mcp_takes_a_bearer_and_never_a_cookie(anon_client):
    """T5. No credential → the SDK's 401 with `WWW-Authenticate: Bearer`; the
    owner's valid session cookie (CSRF token and all) → the same 401 — the
    transport does not parse cookies; the same request with a PAT → 200."""
    csrf = await _claim(anon_client)
    raw, _ = await _mint_direct(scopes=(Scope.READ,))
    cookie = "; ".join(f"{k}={v}" for k, v in anon_client.cookies.items())
    assert cookie
    async with _enforced_mcp() as mcp_client:
        bare = await mcp_client.post("/mcp/", json=INITIALIZE, headers=MCP_HEADERS)
        assert bare.status_code == 401
        # RFC 6750 §3.1: an absent credential earns the bare challenge — the same
        # word the REST dependency answers with — and no error attribute.
        assert bare.headers["www-authenticate"] == "Bearer"
        assert bare.headers.get("cache-control") == "no-store"
        with_cookie = await mcp_client.post(
            "/mcp/",
            json=INITIALIZE,
            # Everything a same-origin browser write would carry — and the
            # Origin is one the guard admits (loopback to loopback).
            headers={
                **MCP_HEADERS,
                "Cookie": cookie,
                "X-CSRF-Token": csrf,
                "Origin": "http://127.0.0.1:8000",
            },
        )
        assert with_cookie.status_code == 401
        assert with_cookie.headers["www-authenticate"] == "Bearer"  # nothing was presented
        assert "mcp-session-id" not in with_cookie.headers
        with_token = await mcp_client.post(
            "/mcp/", json=INITIALIZE, headers={**MCP_HEADERS, **_bearer(raw)}
        )
        assert with_token.status_code == 200
        assert with_token.headers["content-type"].startswith("text/event-stream")


@pytest.mark.parametrize(
    "form",
    ["Bearer {t}", "bearer {t}", "Bearer  {t}", "Bearer {t} ", "BEARER   {t}"],
)
async def test_every_accepted_header_form_is_accepted_on_both_surfaces(anon_client, form):
    """The single-parser invariant reaches the wire on both sides (Codex upstream #202
    round 1, f1): FastMCP's bearer backend drops exactly one space after the
    scheme and hands the rest over, so `Bearer  <token>` was 200 on REST and 401
    on MCP until the shared helper normalised the value. Every form the REST
    parser accepts must open an MCP session too."""
    raw, _ = await _mint_direct(scopes=(Scope.READ,))
    headers = {"Authorization": form.format(t=raw)}
    assert (await anon_client.get("/meta", headers=headers)).status_code == 200, form
    async with _enforced_mcp() as mcp_client:
        resp = await mcp_client.post("/mcp/", json=INITIALIZE, headers={**MCP_HEADERS, **headers})
        assert resp.status_code == 200, (form, resp.status_code, resp.text)
        assert "mcp-session-id" in resp.headers


async def test_mcp_refuses_a_failed_bearer_the_same_way():
    async with _enforced_mcp() as mcp_client:
        for reason, headers in (await _failures()).items():
            resp = await mcp_client.post(
                "/mcp/", json=INITIALIZE, headers={**MCP_HEADERS, **headers}
            )
            assert resp.status_code == 401, (reason, resp.text)
            # Presented and failed: the RFC 6750 `invalid_token` form, as on REST.
            assert resp.headers["www-authenticate"].startswith('Bearer error="invalid_token"'), (
                reason,
                resp.headers["www-authenticate"],
            )
            assert resp.headers.get("cache-control") == "no-store", reason


async def test_mcp_use_after_revoke_is_audited(client, admin):
    raw, minted = await _mint(client, scopes=READ)
    await client.delete(f"/auth/tokens/{minted['id']}")
    async with _enforced_mcp() as mcp_client:
        resp = await mcp_client.post(
            "/mcp/", json=INITIALIZE, headers={**MCP_HEADERS, **_bearer(raw)}
        )
        assert resp.status_code == 401
    rows = await _audit_rows(audit.TOKEN_USE_AFTER_REVOKE)
    assert [(e.principal_kind, e.principal_subject, e.client_address, e.target) for e in rows] == [
        ("pat:read", minted["id"], LOOPBACK[0], "/mcp/")
    ]


# --- a refused token is described from the row it matched (#32, rule 17) -------------
# A revoked token presented with its correct secret is audited as the token's own:
# its principal, its kind as its grant names it, and its id, read from the token row,
# whether or not that principal still resolves to a caller. The tenant is the one
# the principal's membership names while there is a membership. Nothing records
# the tenant a token was issued in, so once the membership is gone the row's tenant
# is null: never the default tenant, never another principal's. Two principals in
# two tenants, so a description taken from the wrong principal or the default tenant
# shows. Both surfaces, since both call `resolve_bearer`. A read and a write grant, so
# the kind has to be read from the grant.

SURFACES = ["rest", "mcp"]
GRANTS = [((Scope.READ,), "pat:read"), ((Scope.WRITE,), "pat:write")]


async def _revoked_token(
    principal_id: uuid.UUID, tenant_id: uuid.UUID, scopes: tuple[Scope, ...]
) -> tuple[str, str]:
    """A token minted for and revoked by its own principal. Returns `(raw, id)`."""
    from app.auth.principal import administrator

    holder = administrator(principal_id=principal_id, tenant_id=tenant_id)
    raw, token_id = await _mint_direct(scopes=scopes, principal=holder)
    await _revoke_direct(token_id)
    return raw, token_id


async def _drop_membership(principal_id: uuid.UUID) -> None:
    """No M0 operation removes a membership. This is the state a later one leaves."""
    from tests.conftest import drop_membership

    async with get_sessionmaker()() as session:
        assert await drop_membership(session, principal_id) == 1
        await session.commit()


async def _present_refused(surface: str, anon_client, raw: str) -> str:
    """Present `raw` on one surface. Asserts the 401 and returns the target the
    audit row should name."""
    if surface == "rest":
        resp = await anon_client.get("/meta", headers=_bearer(raw))
        target = "/meta"
    else:
        async with _enforced_mcp() as mcp_client:
            resp = await mcp_client.post(
                "/mcp/", json=INITIALIZE, headers={**MCP_HEADERS, **_bearer(raw)}
            )
        target = "/mcp/"
    assert resp.status_code == 401, (surface, resp.text)
    return target


@pytest.mark.parametrize("membership", ["kept", "deleted"])
@pytest.mark.parametrize(("scopes", "kind"), GRANTS, ids=["read", "write"])
@pytest.mark.parametrize("surface", SURFACES)
async def test_use_after_revoke_describes_the_token_from_its_row(
    anon_client, surface, scopes, kind, membership
):
    from tests.conftest import claim_principal, second_tenant

    first_id, default_tenant_id = await claim_principal(login_name="first")
    other_tenant_id = await second_tenant()
    second_id, _ = await claim_principal(login_name="second", tenant_id=other_tenant_id)
    first_raw, first_token = await _revoked_token(first_id, default_tenant_id, scopes)
    second_raw, second_token = await _revoked_token(second_id, other_tenant_id, scopes)
    if membership == "deleted":
        await _drop_membership(second_id)

    target = await _present_refused(surface, anon_client, second_raw)
    await _present_refused(surface, anon_client, first_raw)

    rows = await _audit_rows(audit.TOKEN_USE_AFTER_REVOKE)
    described = [
        (e.principal_id, e.principal_kind, e.principal_subject, e.tenant_id, e.target, e.detail)
        for e in rows
    ]
    assert described == [
        (
            second_id,
            kind,
            second_token,
            # The membership's tenant while there is one; with none, no tenant.
            other_tenant_id if membership == "kept" else None,
            target,
            f"token={second_token}",
        ),
        # The other principal's row is its own, in its own tenant.
        (first_id, kind, first_token, default_tenant_id, target, f"token={first_token}"),
    ]


@pytest.mark.parametrize("membership", ["kept", "deleted"])
async def test_use_after_revoke_names_the_grant_not_what_the_role_narrows_it_to(
    anon_client, membership
):
    """A user's role holds no scope until M3, so a user's write token authorises
    nothing. The refused row still names what the token carries, so its kind is
    the same whether or not the membership is there to narrow it."""
    from app.models import Role
    from tests.conftest import claim_principal, second_tenant

    tenant_id = await second_tenant()
    principal_id, _ = await claim_principal(login_name="user", tenant_id=tenant_id, role=Role.USER)
    raw, token_id = await _revoked_token(principal_id, tenant_id, (Scope.WRITE,))
    if membership == "deleted":
        await _drop_membership(principal_id)

    await _present_refused("rest", anon_client, raw)

    rows = await _audit_rows(audit.TOKEN_USE_AFTER_REVOKE)
    assert [(e.principal_id, e.principal_kind, e.principal_subject, e.tenant_id) for e in rows] == [
        (principal_id, "pat:write", token_id, tenant_id if membership == "kept" else None)
    ]


async def test_mcp_tool_scope_over_http(client, admin):
    """T6 on the wire, and #2's acceptance: a personal access token works on
    `/mcp`. A read token calls the read tool; a token whose principal's role
    holds nothing is refused by the scope check before the tool runs."""
    read_raw, _ = await _mint(client, scopes=READ)
    async with _enforced_mcp() as mcp_client:
        served = await _mcp_call_tool(mcp_client, _bearer(read_raw), "get_meta", {})
        assert served.get("isError") is not True, served
        text = " ".join(c.get("text", "") for c in served["content"])
        assert '"version"' in text


# --- the tool-scope middleware alone (in-memory, T6) --------------------------------
# All shipped tools are reads (#266). The write half of the rule —
# a read grant cannot call a write tool — is driven through a probe write tool
# registered on the shipped server for the test's duration, with its scope
# declared the way a real tool's would be.

#: The tools, as literals: the matrix drives every one (not derived from the map
#: under test); the equality below is the drift guard.
WRITE_TOOLS: list[str] = []

READ_CALLS = [
    ("get_meta", {}),
    ("get_item", {"record_id": "Card"}),
    ("get_system", {"record_id": "Card"}),
    ("get_acquisition", {"record_id": "00000000-0000-4000-8000-000000000266"}),
    ("search", {}),
]


def test_the_literal_tool_lists_match_the_registry():
    assert set(WRITE_TOOLS) == {n for n, s in MCP_TOOL_SCOPES.items() if s is Scope.WRITE}
    assert {n for n, _ in READ_CALLS} == {n for n, s in MCP_TOOL_SCOPES.items() if s is Scope.READ}


def _inject_mcp(principal) -> None:
    if principal is None:
        if hasattr(mcp_server, INJECTED_MCP_PRINCIPAL_ATTR):
            delattr(mcp_server, INJECTED_MCP_PRINCIPAL_ATTR)
    else:
        setattr(mcp_server, INJECTED_MCP_PRINCIPAL_ATTR, principal)


@pytest.fixture
def probe_write_tool(monkeypatch):
    """A write tool on the shipped server, declared `write` in the registry,
    removed again afterwards. It records each call that reached its body."""
    reached: list[str] = []

    async def probe_write(note: str) -> dict:
        reached.append(note)
        return {"ok": True}

    monkeypatch.setitem(MCP_TOOL_SCOPES, "probe_write", Scope.WRITE)
    mcp_server.tool(probe_write)
    yield reached
    mcp_server.local_provider.remove_tool("probe_write")


async def test_a_write_tool_refuses_a_read_grant_before_its_body_runs(probe_write_tool):
    """`pat:read` on a write tool → a tool error naming the scope (T6), and the
    tool body never ran; the same call under `pat:write` reaches it."""
    _inject_mcp(pat(write=False))
    async with Client(mcp_server) as c:
        with pytest.raises(ToolError) as refused:
            await c.call_tool("probe_write", {"note": "refused"})
    assert "write is required to call probe_write" in str(refused.value)
    assert probe_write_tool == []
    _inject_mcp(pat(write=True))
    async with Client(mcp_server) as c:
        result = await c.call_tool("probe_write", {"note": "admitted"})
    assert result.is_error is False
    assert probe_write_tool == ["admitted"]


async def test_a_user_role_narrows_a_write_grant_to_nothing(probe_write_tool):
    """A scope narrows a principal and never widens it: a write token held by a
    principal whose role holds nothing (a user, until M3) reaches no tool."""
    from app.models import Role

    _inject_mcp(pat(write=True, role=Role.USER))
    async with Client(mcp_server) as c:
        with pytest.raises(ToolError) as refused:
            await c.call_tool("probe_write", {"note": "user"})
    assert "this credential holds no scope" in str(refused.value)
    assert probe_write_tool == []


@pytest.mark.parametrize(("tool", "arguments"), READ_CALLS)
async def test_every_read_tool_serves_a_read_grant(tool, arguments, admin):
    from app.db import get_engine
    from tests.db_rows import Rows

    async with get_engine().begin() as conn:
        rows = await Rows.default(conn)
        card = await rows.add("items")
        await rows.add("ownerships", item_id=card["id"])
        await rows.add("asset_tags", item_id=card["id"], tag="Card")
        await rows.add("acquisitions", id=uuid.UUID("00000000-0000-4000-8000-000000000266"))
    _inject_mcp(pat(write=False, principal_id=admin.principal_id, tenant_id=admin.tenant_id))
    async with Client(mcp_server) as c:
        result = await c.call_tool(tool, arguments)
    assert result.is_error is False


@pytest.mark.parametrize(("tool", "arguments"), READ_CALLS)
async def test_every_read_tool_requires_read(tool, arguments):
    _inject_mcp(pat(write=False, granted=frozenset({Scope.SENSITIVE})))
    async with Client(mcp_server) as c:
        with pytest.raises(ToolError) as refused:
            await c.call_tool(tool, arguments)
    assert str(refused.value) == f"read is required to call {tool}; this credential holds sensitive"


async def test_in_memory_calls_with_no_principal_are_refused():
    """Fail closed: with neither a verified bearer nor the pytest seam, a tool
    call is refused — the seam is opt-in, never a default."""
    _inject_mcp(None)
    async with Client(mcp_server) as c:
        with pytest.raises(ToolError) as refused:
            await c.call_tool("get_meta", {})
    assert "Authentication required" in str(refused.value)


# --- T10: nothing secret in the logs -------------------------------------------------


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(record.getMessage() + " " + repr(record.args))


async def test_a_full_token_run_leaves_no_secret_in_the_logs(anon_client):
    """Every logger re-enabled (alembic's `fileConfig` disables the app's at
    session start), and the capture handler attached to **every** logger, not
    only root — uvicorn's `uvicorn` and `uvicorn.access` are non-propagating
    under the shipped configuration, so a root-only capture would read green
    past an access line (Codex upstream #202 round 1, f3) — at DEBUG for the whole run:
    mint, a REST read, an MCP initialize and tool call, a failed bearer, a
    revoke, a use-after-revoke. Then: no line carries the token, the owner
    password or the session cookie, and no audit row does either.

    What this proves is bounded by the transport: under ASGITransport there is
    no uvicorn access log and no nginx, so the request line is not exercised
    here at all. The packaged-stack proof is CI's log scan after the matrix
    (`.github/workflows/ci.yml`), and the reason the matrix's query-string row
    carries a fake token."""
    loggers = [
        lg for lg in logging.root.manager.loggerDict.values() if isinstance(lg, logging.Logger)
    ]
    was_disabled = {lg: lg.disabled for lg in loggers}
    levels = {lg: lg.level for lg in loggers}
    capture = _Capture()
    for lg in loggers:
        lg.disabled = False
        lg.setLevel(logging.DEBUG)
        lg.addHandler(capture)
    root_level = logging.root.level
    logging.root.addHandler(capture)
    logging.root.setLevel(logging.DEBUG)
    try:
        csrf = await _claim(anon_client)
        raw, token_id = await _mint_direct(name="log grep", scopes=(Scope.WRITE,))
        cookie_values = list(anon_client.cookies.values())
        assert (await anon_client.get("/meta", headers=_bearer(raw))).status_code == 200
        async with _enforced_mcp() as mcp_client:
            result = await _mcp_call_tool(mcp_client, _bearer(raw), "get_meta", {})
            assert result.get("isError") is not True
        assert (
            await anon_client.get("/meta", headers=_bearer(_wrong_secret(raw)))
        ).status_code == 401
        await _revoke_direct(token_id)
        assert (await anon_client.get("/meta", headers=_bearer(raw))).status_code == 401
    finally:
        logging.root.removeHandler(capture)
        logging.root.setLevel(root_level)
        for lg, disabled in was_disabled.items():
            lg.removeHandler(capture)
            lg.setLevel(levels[lg])
            lg.disabled = disabled
    assert capture.lines, "nothing was logged at all — the capture is broken"
    secrets_ = [raw, PASSWORD, csrf, *cookie_values]
    for line in capture.lines:
        for secret in secrets_:
            assert secret not in line, line
    async with get_sessionmaker()() as session:
        events = (await session.execute(select(SecurityEvent))).scalars().all()
    assert events
    for event in events:
        for secret in secrets_:
            assert secret not in (event.detail or "")
            assert secret not in (event.target or "")


async def test_the_open_mount_still_refuses_tool_calls_without_a_bearer():
    """Fail closed on the wire even where no verifier sits in front: the pre-auth
    app (`create_app()`, the harnesses) mounts the transport open, so an HTTP
    request reaches the tool-scope middleware with no access token — and the
    pytest seam, set here to an administrator, must not be consulted for a request
    that came over HTTP. Initialize succeeds (the mount is open); the call is
    refused."""
    from app.auth import administrator

    _inject_mcp(administrator())
    live = create_app()  # authorization off: the mount is open
    async with live.router.lifespan_context(live):
        transport = ASGITransport(app=live, client=LOOPBACK, raise_app_exceptions=False)
        async with AsyncClient(
            transport=transport, base_url="http://127.0.0.1:8000", headers={"Host": "localhost"}
        ) as client:
            result = await _mcp_call_tool(client, {}, "get_meta", {})
    assert result.get("isError") is True, result
    text = " ".join(c.get("text", "") for c in result["content"])
    assert "Authentication required" in text
