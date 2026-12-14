"""A row of the MCP OAuth proxy's state store this instance cannot read (#169; rules 17, 20).

Postgres keeps as `jsonb` what Python's parser refuses: a number past Python's limit on an
integer's digits and arrays nested past the parser's depth. It also keeps a value that is
not the object the proxy wrote, a scalar or an object of another shape. On `main` each of
these, in a grant record, a token-id mapping, a refresh token's metadata or a registered
client, made refresh and revocation answer 500, and a damaged authorization code, consent
transaction or consent CSRF token made its own route answer 500; using a token answered 401
already, except under another issuer (#101), where it was a 500 too. Every read the store
makes of a value now reads such a row as absent, so each route answers what the protocol
answers for a record it does not hold, and nothing of the value or of the parser's error
reaches the response, a kept record or a log.

Revocation ends what it can reach. A token whose grant record cannot be read ends the grant:
its row and the presented token's mapping go, and `auth.mcp_grant_revoked` names its client
(the presented token's, as for any revocation) and the tenant the purges name for the same
row: the one its row stores beside the record when usable and still present, otherwise none,
which the detail says (`tenant=unknown`, #142). Nothing of the record could be read, so the
provider is not asked. A token whose own mapping cannot be read leads to no grant: its row
goes and nothing is ended. A refresh token whose metadata cannot be read is still the token
the proxy signed: it is located from its signature, and its revocation ends its grant as
usual. A use or a refresh under another issuer (#101) ends an unreadable grant the same way.

Two tenants throughout: the second tenant's rows are damaged, so the default tenant is the
wrong answer, and the first tenant's grant beside them is the control, still usable after.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import uuid
from contextlib import nullcontext

import pytest
from cryptography.fernet import Fernet
from joserfc import jwk, jwt
from sqlalchemy import text

from app.auth.mcp_oauth import MCP_OAUTH_ATTR, SerialboxOAuthProxy
from app.auth.mcp_oauth_state import build_state_store
from app.db import get_sessionmaker
from app.services import audit
from app.services import oidc as oidc_module
from tests.conftest import second_tenant
from tests.oidc_fake import BASE, OWNER_SUB, SIGNING_KEY_HEX, FakeIdp, oidc_settings
from tests.test_mcp_oauth import (
    _audit_reference,
    _decode_issued,
    _events,
    _pkce,
    _provider_refresh,
    _query,
    authorize,
    exchange,
    idp_return,
    initialize,
    link,
    oauth_app,
    refresh,
    register,
    revoke,
)
from tests.test_mcp_oauth_tenancy import (
    NO_SUCH_TENANT,
    OTHER_ISSUER,
    SECOND_SUB,
    _delete_before_insert,
    _id_token,
    _no_sweep,
    _two_tenants,
)

pytestmark = pytest.mark.anyio

TABLE = "mcp_oauth_state"
#: The proxy's collections, as FastMCP names them: a literal, never read from the code.
GRANTS = "mcp-upstream-tokens"
MAPPINGS = "mcp-jti-mappings"
REFRESH_METADATA = "mcp-refresh-tokens"
CODES = "mcp-authorization-codes"
CLIENTS = "mcp-oauth-proxy-clients"
TRANSACTIONS = "mcp-oauth-transactions"
CSRF_TOKENS = "mcp-consent-csrf-tokens"
EVERY_COLLECTION = {GRANTS, MAPPINGS, REFRESH_METADATA, CODES, CLIENTS, TRANSACTIONS, CSRF_TOKENS}
#: Where a stored value keeps its encrypted record, and where a grant's keeps its
#: attribution beside it: the library's spelling and the proxy's, written here.
ENCRYPTED = "__encrypted_data__"
ATTRIBUTION = "serialbox_attribution"

#: A number past Python's limit on an integer's digits (4,300).
LONG = "9" * 5000


def _with(written: dict, key: str, raw: str) -> str:
    """The JSON text of `written` with `key` set to the JSON text `raw`, which may be one
    Python cannot parse."""
    kept = {name: value for name, value in written.items() if name != key}
    return json.dumps(kept)[:-1] + f', "{key}": {raw}}}'


#: What a row can hold in place of the value the proxy wrote, each a function from that
#: value to JSON text Postgres takes as `jsonb` — a literal: the whole value a number past
#: the digit limit, arrays nested past the parser's depth (about 10,000 levels; Postgres
#: keeps about 16,000), a scalar where an object is expected, and an object of another
#: shape than the record's.
WHOLE = {
    "a_number_past_the_digit_limit": lambda _: LONG,
    "a_nesting_past_the_parser_depth": lambda _: "[" * 12000 + "]" * 12000,
    "a_scalar": lambda _: "5",
    "an_object_of_another_shape": lambda _: '{"unexpected": true}',
}
#: …and, for a grant's row, what keeps the rest of the row as written: its encrypted
#: record replaced by a number past the limit, the attribution beside it intact, and the
#: attribution replaced by such a number (the case measured on PR #167), the record intact.
#: Python cannot parse either row whole; the purges' reader reads the first's attribution.
PART = {
    "the_record_past_the_digit_limit": lambda written: _with(written, ENCRYPTED, LONG),
    "the_attribution_past_the_digit_limit": lambda written: _with(written, ATTRIBUTION, LONG),
}
#: A value the damaged record carries, so a response or a kept record that holds any of
#: the record shows it.
SENTINEL = "sentinel-169-the-stored-value"


def _sealer():
    """The proxy's own encrypting wrapper, built from the test settings' signing key: what
    it seals, the proxy opens."""
    return build_state_store(oidc_settings())[1]


def _sealed(written: dict, plain: str) -> str:
    """The row as written, its envelope sealing the JSON text `plain` in place of the
    record: an envelope the proxy decrypts, its attribution (a grant's) intact."""
    sealer = _sealer()
    envelope = {
        **written,
        ENCRYPTED: base64.b64encode(sealer._encryption_fn(plain.encode())).decode(),
        "__encryption_version__": sealer.encryption_version,
    }
    return json.dumps(envelope)


def _opened(written: dict) -> dict:
    record = _sealer()._decrypt_value(written)
    assert isinstance(record, dict), written
    return record


def _a_field_of_another_type(written: dict) -> str:
    """The record intact but for one text field, which holds a list carrying the sentinel:
    pydantic refuses it, and its message quotes the input."""
    record = _opened(written)
    field = min(name for name, value in record.items() if isinstance(value, str))
    return _sealed(written, json.dumps({**record, field: [SENTINEL]}))


#: …and what the envelope seals in place of the record, decrypted by the proxy and then
#: not the record (#169's second review): an object of another shape, a record with one
#: field of another type, a scalar, and the record with a number past the digit limit
#: inside the envelope, which the wrapper's own parser refuses. Each carries the sentinel.
SEALED = {
    "a_sealed_object_of_another_shape": lambda written: _sealed(
        written, json.dumps({"unexpected": SENTINEL})
    ),
    "a_sealed_record_with_a_field_of_another_type": _a_field_of_another_type,
    "a_sealed_scalar": lambda written: _sealed(written, json.dumps(SENTINEL)),
    "a_sealed_record_past_the_digit_limit": lambda written: _sealed(
        written, _with({**_opened(written), "sentinel": SENTINEL}, "unexpected", LONG)
    ),
}
SHAPES = {**WHOLE, **SEALED}
GRANT_DAMAGE = {**WHOLE, **PART, **SEALED}
#: The grant damage whose row still names its tenant to the purges' reader.
NAMES_ITS_TENANT = {"the_record_past_the_digit_limit", *SEALED}


def test_each_damaged_value_is_one_python_cannot_read_as_the_record():
    """The control for every matrix below: each damaged text is one Python's parser
    refuses, or parses to something that is not the record's object, or is an envelope
    the proxy opens to something that is not the record: it carries the sentinel, and the
    record's own fields, where it keeps them, are not all as written."""
    record = {"client_id": "a-client", "expires_at": 1}
    written = _sealer()._encrypt_value(record)
    assert _opened(written) == record
    refused = {"a_number_past_the_digit_limit": ValueError}
    refused["a_nesting_past_the_parser_depth"] = RecursionError
    for name, make in GRANT_DAMAGE.items():
        stored = make(written)
        if name in refused or name in PART:
            with pytest.raises((ValueError, RecursionError)):
                json.loads(stored)
        elif name in SEALED:
            envelope = json.loads(stored)
            assert set(envelope) == set(written)
            sealed = base64.b64decode(envelope[ENCRYPTED])
            plain = _sealer()._decryption_fn(sealed, envelope["__encryption_version__"])
            assert SENTINEL.encode() in plain
            assert plain != json.dumps(record, separators=(",", ":")).encode()
        else:
            parsed = json.loads(stored)
            assert not isinstance(parsed, dict) or ENCRYPTED not in parsed


# --- the table, read and damaged directly ----------------------------------------------


async def _value(collection: str, key: str) -> str | None:
    async with get_sessionmaker()() as session:
        return (
            await session.execute(
                text(f"SELECT value::text FROM {TABLE} WHERE collection = :c AND key = :k"),
                {"c": collection, "k": key},
            )
        ).scalar()


async def _keys(collection: str) -> set[str]:
    async with get_sessionmaker()() as session:
        rows = await session.execute(
            text(f"SELECT key FROM {TABLE} WHERE collection = :c"), {"c": collection}
        )
        return {row[0] for row in rows}


async def _damage(collection: str, key: str, make) -> str:
    """Write `make(value as written)` in place of the row's value; returns its text as
    Postgres keeps it."""
    async with get_sessionmaker()() as session:
        written = (
            await session.execute(
                text(f"SELECT value FROM {TABLE} WHERE collection = :c AND key = :k"),
                {"c": collection, "k": key},
            )
        ).scalar()
        assert isinstance(written, dict), (collection, written)
        changed = await session.execute(
            text(
                f"UPDATE {TABLE} SET value = CAST(:v AS jsonb) WHERE collection = :c AND key = :k"
            ),
            {"v": make(written), "c": collection, "k": key},
        )
        assert changed.rowcount == 1
        await session.commit()
    stored = await _value(collection, key)
    assert stored is not None
    return stored


async def _grant_key(tenant_id: uuid.UUID) -> str:
    """The key of the grant row whose attribution names `tenant_id`."""
    async with get_sessionmaker()() as session:
        (key,) = (
            await session.execute(
                text(
                    f"SELECT key FROM {TABLE} WHERE collection = :c "
                    "AND value -> :a ->> 'tenant_id' = :t"
                ),
                {"c": GRANTS, "a": ATTRIBUTION, "t": str(tenant_id)},
            )
        ).scalars()
        return key


def _hash(token: str) -> str:
    """A refresh token's metadata key, as FastMCP derives it: written here, not imported."""
    return hashlib.sha256(token.encode()).hexdigest()


def _jti(token: str) -> str:
    return _decode_issued(token)["jti"]


#: What a damaged row, the parser or pydantic would put in a text that quoted them.
LEAKS = (
    SENTINEL,
    "9" * 64,
    "[[[[",
    "digits",
    "recursion",
    "unexpected",
    "validation error",
    "Input should",
    "input_value",
)


class _Kept(logging.Handler):
    """Every record any logger writes, as a handler would write it, its exception
    included, and every attribute it carries (an `extra` included), as text."""

    def __init__(self) -> None:
        super().__init__(level=logging.NOTSET)
        self.records: list[logging.LogRecord] = []
        self.texts: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        if any(record is seen for seen in self.records):
            return
        self.records.append(record)
        self.texts.append(logging.Formatter().format(record))
        self.texts.append(repr(sorted(vars(record).items(), key=lambda item: item[0])))


_KEPT: list[_Kept] = []


@pytest.fixture(autouse=True)
def _every_record_kept():
    """Every logger as the API process has it while each test runs (rule 20): the suite's
    migrations run Alembic's `fileConfig`, which disables each logger that existed then,
    `key_value`'s among them, and the API process never runs it. The root and FastMCP's
    own logger, which does not propagate, are opened to DEBUG, so a diagnostic the
    shipped levels would drop is written too."""
    kept = _Kept()
    loggers = [logging.getLogger(), logging.getLogger("fastmcp")]
    saved = [(logger, logger.level) for logger in loggers]
    disabled = [
        logger
        for logger in logging.root.manager.loggerDict.values()
        if isinstance(logger, logging.Logger) and logger.disabled
    ]
    for logger in disabled:
        logger.disabled = False
    for logger in loggers:
        logger.setLevel(logging.DEBUG)
        logger.addHandler(kept)
    _KEPT.append(kept)
    try:
        yield kept
    finally:
        _KEPT.remove(kept)
        for logger, level in saved:
            logger.removeHandler(kept)
            logger.setLevel(level)
        for logger in disabled:
            logger.disabled = True


def _nothing_kept() -> None:
    """No record written so far holds anything of the damaged row or of an error's words."""
    for kept in _KEPT:
        for written in kept.texts:
            for leaked in LEAKS:
                assert leaked not in written, (leaked, written[:600])


def _held_back(answered) -> None:
    """Nothing the damaged row held, nor the parser's or pydantic's words, is in the
    answer or in any record written."""
    assert answered.status_code != 500, answered.text[:300]
    for leaked in LEAKS:
        assert leaked not in answered.text, leaked
    _nothing_kept()


# --- two tenants, two grants -----------------------------------------------------------


class _Pair:
    """Two tenants' administrators, each with a grant linked on one running app."""

    def __init__(self, principals, grants, upstream_refresh):
        self.principals = principals
        self.grants = grants
        self.upstream_refresh = upstream_refresh

    @property
    def second(self) -> dict:
        return self.grants[SECOND_SUB]

    @property
    def second_tenant(self) -> uuid.UUID:
        return self.principals[SECOND_SUB][1]

    def token(self, half: str) -> str:
        return self.second["body"][half]


async def _link_two(client, fake: FakeIdp) -> _Pair:
    principals = await _two_tenants()
    grants, upstream_refresh = {}, {}
    for sub in (OWNER_SUB, SECOND_SUB):
        grants[sub] = await link(client, fake, sub=sub)
        assert grants[sub]["status"] == 200, grants[sub]["body"]
        upstream_refresh[sub] = fake.next_token["refresh_token"]
    return _Pair(principals, grants, upstream_refresh)


async def _the_first_tenants_grant_is_untouched(client, pair: _Pair, before: dict) -> None:
    """The control beside every damaged row: the first tenant's grant still serves a
    request, and its rows are as they were."""
    owner = pair.grants[OWNER_SUB]["body"]
    assert (await initialize(client, owner["access_token"])).status_code == 200
    assert {(c, k): await _value(c, k) for (c, k) in before} == before
    _nothing_kept()


async def _rows_of_the_first_tenant(pair: _Pair) -> dict[tuple[str, str], str]:
    owner = pair.grants[OWNER_SUB]["body"]
    keys = [
        (GRANTS, await _grant_key(pair.principals[OWNER_SUB][1])),
        (MAPPINGS, _jti(owner["access_token"])),
        (MAPPINGS, _jti(owner["refresh_token"])),
        (REFRESH_METADATA, _hash(owner["refresh_token"])),
    ]
    return {(collection, key): await _value(collection, key) for collection, key in keys}


async def _endings() -> list[tuple]:
    rows = await _events(audit.MCP_GRANT_REVOKED)
    return [
        (row.detail, row.tenant_id, row.target, row.principal_kind, row.principal_id)
        for row in rows
    ]


def _refreshed_upstream(fake: FakeIdp) -> bool:
    return any(form.get("grant_type") == "refresh_token" for form in fake.token_requests)


async def _act(client, fake: FakeIdp, pair: _Pair, action: str):
    if action == "use":
        return await initialize(client, pair.token("access_token"))
    if action == "refresh":
        fake.next_refresh = _provider_refresh(fake, id_token=_id_token(fake, SECOND_SUB))
        return await refresh(client, pair.second["client_id"], pair.token("refresh_token"))
    half = "access_token" if action == "revoke_access_token" else "refresh_token"
    return await revoke(client, pair.second["client_id"], pair.token(half))


def _refused_as(answered, action: str, *, error: str) -> None:
    """A use is the bearer's `invalid_token`; a refresh the token endpoint's `error`."""
    _held_back(answered)
    assert answered.status_code == 401, answered.text[:300]
    if action == "use":
        assert 'error="invalid_token"' in answered.headers["www-authenticate"]
    else:
        assert answered.json()["error"] == error


ACTIONS = ["use", "refresh", "revoke_access_token", "revoke_refresh_token"]
REVOCATIONS = {"revoke_access_token": "access_token", "revoke_refresh_token": "refresh_token"}


# --- a grant record ----------------------------------------------------------------------


@pytest.mark.parametrize("damage", list(GRANT_DAMAGE))
@pytest.mark.parametrize("action", ACTIONS)
async def test_a_grant_whose_record_cannot_be_read(action, damage):
    """The second tenant's grant record damaged. A use is `invalid_token` and a refresh
    `invalid_grant`, the provider not asked, and the row is left as it is. A revocation of
    either half is the RFC's 200 and ends the grant: its row and the presented token's
    mapping go, and one `auth.mcp_grant_revoked` row names the presented token's client,
    the grant's principal as its binding carries it, and the tenant the purges would name
    for the row: the second tenant where the attribution beside the record still parses,
    and otherwise none, which the detail says. The provider is not asked to revoke
    anything: nothing of the record could be read. On `main` the refresh and both
    revocations were 500 and the row stayed."""
    fake = FakeIdp()
    async with oauth_app(fake) as (_, client):
        pair = await _link_two(client, fake)
        control = await _rows_of_the_first_tenant(pair)
        grant_key = await _grant_key(pair.second_tenant)
        stored = await _damage(GRANTS, grant_key, GRANT_DAMAGE[damage])
        answered = await _act(client, fake, pair, action)
        assert not _refreshed_upstream(fake)
        if action in REVOCATIONS:
            presented = REVOCATIONS[action]
            _held_back(answered)
            assert (answered.status_code, answered.text) == (200, "")
            assert grant_key not in await _keys(GRANTS)
            assert _jti(pair.token(presented)) not in await _keys(MAPPINGS)
            tenant_id = pair.second_tenant if damage in NAMES_ITS_TENANT else None
            unknown = "" if damage in NAMES_ITS_TENANT else "tenant=unknown "
            client_ref = _audit_reference(pair.second["client_id"])
            assert await _endings() == [
                (
                    f"client={client_ref} {unknown}presented={presented}",
                    tenant_id,
                    "/mcp/revoke",
                    "mcp:write",
                    pair.principals[SECOND_SUB][0],
                )
            ]
            assert fake.revoked == []
        else:
            _refused_as(answered, action, error="invalid_grant")
            assert await _value(GRANTS, grant_key) == stored
            assert await _endings() == []
        await _the_first_tenants_grant_is_untouched(client, pair, control)


@pytest.mark.parametrize("state", ["live", "expired"])
@pytest.mark.parametrize("presented", ["access_token", "refresh_token"])
async def test_only_a_live_unreadable_grant_is_ended(presented, state):
    """The record's other state: a grant row that cannot be read and has expired is no
    grant (the store reads an expired row as absent, and the cull removes it), so a
    revocation that meets it ends nothing and records nothing; the live one is ended."""
    fake = FakeIdp()
    async with oauth_app(fake) as (_, client):
        pair = await _link_two(client, fake)
        grant_key = await _grant_key(pair.second_tenant)
        await _damage(GRANTS, grant_key, WHOLE["a_scalar"])
        if state == "expired":
            async with get_sessionmaker()() as session:
                await session.execute(
                    text(
                        f"UPDATE {TABLE} SET expires_at = now() - interval '1 minute' "
                        "WHERE collection = :c AND key = :k"
                    ),
                    {"c": GRANTS, "k": grant_key},
                )
                await session.commit()
        answered = await revoke(client, pair.second["client_id"], pair.token(presented))
        assert (answered.status_code, answered.text) == (200, "")
        ended = [detail for detail, *_ in await _endings()]
        if state == "live":
            client_ref = _audit_reference(pair.second["client_id"])
            assert ended == [f"client={client_ref} tenant=unknown presented={presented}"]
        else:
            assert ended == []


@pytest.mark.parametrize("met", ["readable_first", "unreadable_first"])
@pytest.mark.parametrize("damage", list(GRANT_DAMAGE))
@pytest.mark.parametrize("ending", ["another_issuer_on_use", "another_issuer_on_refresh"])
async def test_a_grant_met_under_another_binding_is_ended_unread(ending, damage, met, monkeypatch):
    """The other path that ends a grant from a presented token (#101): the API restarted
    at another issuer, its start's sweep left out, meets each tenant's grant on its use or
    its refresh and ends it. The first tenant's grant is ended in its tenant; the second's,
    whose record cannot be read, is ended too, in the tenant its row names beside the
    record or in none, which the detail says. Either grant may be met first. On `main` the
    damaged grant's use and its refresh were each 500."""
    fake = FakeIdp()
    async with oauth_app(fake) as (_, client):
        pair = await _link_two(client, fake)
        await _damage(GRANTS, await _grant_key(pair.second_tenant), GRANT_DAMAGE[damage])
    monkeypatch.setattr(oidc_module, "end_what_another_binding_opened", _no_sweep, raising=False)
    other = FakeIdp()
    other.issuer = OTHER_ISSUER
    order = (OWNER_SUB, SECOND_SUB) if met == "readable_first" else (SECOND_SUB, OWNER_SUB)
    async with oauth_app(other, issuer=OTHER_ISSUER) as (_, client):
        for sub in order:
            tokens, client_id = pair.grants[sub]["body"], pair.grants[sub]["client_id"]
            if ending == "another_issuer_on_use":
                answered = await initialize(client, tokens["access_token"])
            else:
                answered = await refresh(client, client_id, tokens["refresh_token"])
            _refused_as(
                answered,
                "use" if ending == "another_issuer_on_use" else "refresh",
                error="invalid_grant",
            )
    assert await _keys(GRANTS) == set()
    target = "/mcp/" if ending == "another_issuer_on_use" else "/mcp/token"
    owner_principal, owner_tenant = pair.principals[OWNER_SUB]
    second_principal, second_tenant = pair.principals[SECOND_SUB]
    named = damage in NAMES_ITS_TENANT
    ended = {
        OWNER_SUB: (
            f"client={_audit_reference(pair.grants[OWNER_SUB]['client_id'])} "
            "ended_by=binding_changed",
            owner_tenant,
            target,
            "mcp:write",
            owner_principal,
        ),
        SECOND_SUB: (
            f"client={_audit_reference(pair.second['client_id'])} "
            f"{'' if named else 'tenant=unknown '}ended_by=binding_changed",
            second_tenant if named else None,
            target,
            "mcp:write",
            second_principal,
        ),
    }
    assert await _endings() == [ended[sub] for sub in order]
    _nothing_kept()


def _resigned(token: str, *, expired: bool = False, key_hex: str = SIGNING_KEY_HEX) -> str:
    """`token`'s claims signed again: past their expiry, or with a key the proxy does not
    hold."""
    claims = {**_decode_issued(token)}
    if expired:
        claims["exp"] = claims["iat"] - 60
    return jwt.encode(
        {"alg": "HS256", "typ": "JWT"}, claims, jwk.import_key(bytes.fromhex(key_hex), "oct")
    )


@pytest.mark.parametrize("token", ["forged", "expired"])
@pytest.mark.parametrize("ending", ["another_issuer_on_use", "another_issuer_on_refresh"])
async def test_a_token_the_proxy_did_not_sign_or_that_expired_ends_nothing(
    ending, token, monkeypatch
):
    """The binding path's other states: a token for the unreadable grant that the proxy's
    key did not sign, or whose own expiry has passed, is refused before the grant is
    looked up, under another issuer as under the configured one: `invalid_token` on a use,
    `invalid_grant` on a refresh, and the grant row, its mappings and the audit log are
    as they were."""
    fake = FakeIdp()
    async with oauth_app(fake) as (_, client):
        pair = await _link_two(client, fake)
        grant_key = await _grant_key(pair.second_tenant)
        await _damage(GRANTS, grant_key, WHOLE["a_scalar"])
    rows = {
        (GRANTS, grant_key): await _value(GRANTS, grant_key),
        **{
            (MAPPINGS, _jti(pair.token(half))): await _value(MAPPINGS, _jti(pair.token(half)))
            for half in ("access_token", "refresh_token")
        },
    }
    monkeypatch.setattr(oidc_module, "end_what_another_binding_opened", _no_sweep, raising=False)
    other = FakeIdp()
    other.issuer = OTHER_ISSUER
    half = "access_token" if ending == "another_issuer_on_use" else "refresh_token"
    presented = (
        _resigned(pair.token(half), expired=True)
        if token == "expired"
        else _resigned(pair.token(half), key_hex="ab" * 32)
    )
    async with oauth_app(other, issuer=OTHER_ISSUER) as (_, client):
        if ending == "another_issuer_on_use":
            answered = await initialize(client, presented)
        else:
            answered = await refresh(client, pair.second["client_id"], presented)
        _refused_as(
            answered,
            "use" if ending == "another_issuer_on_use" else "refresh",
            error="invalid_grant",
        )
    assert {(c, k): await _value(c, k) for (c, k) in rows} == rows
    assert await _endings() == []


# --- a token's mapping, and a refresh token's metadata ----------------------------------


@pytest.mark.parametrize("damage", list(SHAPES))
@pytest.mark.parametrize("action", ACTIONS)
async def test_a_token_whose_mapping_cannot_be_read(action, damage):
    """The presented token's own mapping damaged: it leads to no grant. A use is
    `invalid_token`, a refresh `invalid_grant`, and the row is left as it is. A revocation
    is the RFC's 200 and removes the token's row (and a refresh token's metadata) and ends
    nothing: the grant it named cannot be found from it, so its record stays, readable,
    and no ending is recorded; the grant still serves its sibling token (a declared limit).
    On `main` the refresh and both revocations were 500."""
    fake = FakeIdp()
    async with oauth_app(fake) as (_, client):
        pair = await _link_two(client, fake)
        control = await _rows_of_the_first_tenant(pair)
        half = REVOCATIONS.get(action, "access_token" if action == "use" else "refresh_token")
        jti = _jti(pair.token(half))
        stored = await _damage(MAPPINGS, jti, SHAPES[damage])
        grant_key = await _grant_key(pair.second_tenant)
        grant = await _value(GRANTS, grant_key)
        answered = await _act(client, fake, pair, action)
        assert not _refreshed_upstream(fake)
        if action in REVOCATIONS:
            _held_back(answered)
            assert (answered.status_code, answered.text) == (200, "")
            assert jti not in await _keys(MAPPINGS)
            if half == "refresh_token":
                assert _hash(pair.token(half)) not in await _keys(REFRESH_METADATA)
        else:
            _refused_as(answered, action, error="invalid_grant")
            assert await _value(MAPPINGS, jti) == stored
        assert await _value(GRANTS, grant_key) == grant
        assert await _endings() == []
        assert fake.revoked == []
        if action in REVOCATIONS:
            # The declared limit, measured: the grant the unreadable mapping named lives
            # on through its sibling token's intact mapping until that token ends.
            if half == "access_token":
                fake.next_refresh = _provider_refresh(fake, id_token=_id_token(fake, SECOND_SUB))
                sibling = await refresh(
                    client, pair.second["client_id"], pair.token("refresh_token")
                )
            else:
                sibling = await initialize(client, pair.token("access_token"))
            assert sibling.status_code == 200, sibling.text[:300]
        await _the_first_tenants_grant_is_untouched(client, pair, control)


@pytest.mark.parametrize("damage", list(SHAPES))
@pytest.mark.parametrize("action", ACTIONS)
async def test_a_refresh_token_whose_metadata_cannot_be_read(action, damage):
    """The second grant's refresh-token metadata damaged. A use does not read it and
    serves the request. A refresh is `invalid_grant` and leaves the row. A revocation of
    the refresh token locates it from the proxy's own signature and ends the grant as any
    revocation does, in the grant's tenant, the provider asked to revoke its refresh token,
    and its row goes; one of the access token ends the grant through its own mapping, and
    the metadata row stays until its expiry, naming nothing. On `main` the refresh and both
    revocations were 500."""
    fake = FakeIdp()
    async with oauth_app(fake) as (_, client):
        pair = await _link_two(client, fake)
        control = await _rows_of_the_first_tenant(pair)
        key = _hash(pair.token("refresh_token"))
        stored = await _damage(REFRESH_METADATA, key, SHAPES[damage])
        answered = await _act(client, fake, pair, action)
        _held_back(answered)
        if action == "use":
            assert answered.status_code == 200, answered.text[:300]
        elif action == "refresh":
            _refused_as(answered, action, error="invalid_grant")
            assert not _refreshed_upstream(fake)
        else:
            presented = REVOCATIONS[action]
            assert (answered.status_code, answered.text) == (200, "")
            assert await _grant_key_or_none(pair.second_tenant) is None
            client_ref = _audit_reference(pair.second["client_id"])
            assert await _endings() == [
                (
                    f"client={client_ref} presented={presented}",
                    pair.second_tenant,
                    "/mcp/revoke",
                    "mcp:write",
                    pair.principals[SECOND_SUB][0],
                )
            ]
            assert [form["token"] for form in fake.revoked] == [pair.upstream_refresh[SECOND_SUB]]
        if action == "revoke_refresh_token":
            assert key not in await _keys(REFRESH_METADATA)
        else:
            assert await _value(REFRESH_METADATA, key) == stored
        if action not in REVOCATIONS:
            assert await _endings() == []
        await _the_first_tenants_grant_is_untouched(client, pair, control)


async def test_a_refresh_token_with_no_metadata_row_is_not_located():
    """The control for the lookup above: a refresh token with no metadata row at all
    under its hash, which FastMCP writes none of when the provider names no refresh
    lifetime, is not located by its signature alone. Its revocation is the RFC's 200 and
    ends nothing, as it always did: only a row that is there and cannot be read is."""
    fake = FakeIdp()
    async with oauth_app(fake) as (_, client):
        pair = await _link_two(client, fake)
        async with get_sessionmaker()() as session:
            removed = await session.execute(
                text(f"DELETE FROM {TABLE} WHERE collection = :c AND key = :k"),
                {"c": REFRESH_METADATA, "k": _hash(pair.token("refresh_token"))},
            )
            assert removed.rowcount == 1
            await session.commit()
        answered = await _act(client, fake, pair, "revoke_refresh_token")
        assert (answered.status_code, answered.text) == (200, "")
        assert await _grant_key_or_none(pair.second_tenant) is not None
        assert await _endings() == []
        assert fake.revoked == []


async def _grant_key_or_none(tenant_id: uuid.UUID) -> str | None:
    async with get_sessionmaker()() as session:
        return (
            await session.execute(
                text(
                    f"SELECT key FROM {TABLE} WHERE collection = :c "
                    "AND value -> :a ->> 'tenant_id' = :t"
                ),
                {"c": GRANTS, "a": ATTRIBUTION, "t": str(tenant_id)},
            )
        ).scalar()


# --- a registered client -----------------------------------------------------------------


@pytest.mark.parametrize("damage", list(SHAPES))
@pytest.mark.parametrize("action", ["authorize", *ACTIONS])
async def test_a_client_whose_record_cannot_be_read(action, damage):
    """The second grant's registered client damaged: a client this instance does not
    hold. Its authorization request is the SDK's `invalid_request` for an unknown client,
    its refresh and its revocations `invalid_client`, which is RFC 7009's answer for a
    client that cannot be authenticated; nothing is ended, and the grant's rows stay. A
    use does not read the client and serves the request. On `main` the authorization
    request, the refresh and both revocations were 500."""
    fake = FakeIdp()
    async with oauth_app(fake) as (_, client):
        pair = await _link_two(client, fake)
        control = await _rows_of_the_first_tenant(pair)
        client_id = pair.second["client_id"]
        stored = await _damage(CLIENTS, client_id, SHAPES[damage])
        grant_key = await _grant_key(pair.second_tenant)
        if action == "authorize":
            _, challenge = _pkce()
            answered = await authorize(client, client_id, challenge=challenge)
        else:
            answered = await _act(client, fake, pair, action)
        _held_back(answered)
        if action == "use":
            assert answered.status_code == 200, answered.text[:300]
        elif action == "authorize":
            assert answered.status_code == 400, answered.text[:300]
            assert answered.json()["error"] == "invalid_request"
        else:
            assert answered.status_code == 401, answered.text[:300]
            assert answered.json()["error"] == "invalid_client"
        assert await _value(CLIENTS, client_id) == stored
        assert grant_key in await _keys(GRANTS)
        assert await _endings() == []
        assert not _refreshed_upstream(fake)
        await _the_first_tenants_grant_is_untouched(client, pair, control)


# --- an authorization code, a consent transaction, a consent token ----------------------

#: The steps of a link before a grant exists, each meeting one damaged row — a literal:
#: the code at its exchange, the consent transaction at the consent page, at its form and
#: at the provider's callback, and the consent page's CSRF token at its form.
BEFORE_A_GRANT = {
    "code_at_its_exchange": CODES,
    "transaction_at_the_consent_page": TRANSACTIONS,
    "transaction_at_the_consent_form": TRANSACTIONS,
    "transaction_at_the_callback": TRANSACTIONS,
    "csrf_token_at_the_consent_form": CSRF_TOKENS,
}


async def _only_key(collection: str) -> str:
    (key,) = await _keys(collection)
    return key


@pytest.mark.parametrize("damage", list(SHAPES))
@pytest.mark.parametrize("step", list(BEFORE_A_GRANT))
async def test_a_link_whose_row_cannot_be_read_stops_with_the_protocols_answer(step, damage):
    """A link by the second tenant's administrator, beside the first tenant's grant, whose
    code, consent transaction or consent token is damaged before the step that reads it:
    a code is the token endpoint's `invalid_grant`, a transaction or a consent token the
    consent page's or the callback's 400, and nothing is issued. The damaged row is left
    to its expiry. On `main` each was 500."""
    fake = FakeIdp()
    async with oauth_app(fake) as (_, client):
        principals = await _two_tenants()
        owner = await link(client, fake, sub=OWNER_SUB)
        assert owner["status"] == 200, owner["body"]
        registered = await register(client)
        assert registered.status_code == 201, registered.text
        client_id = registered.json()["client_id"]
        verifier, challenge = _pkce()
        started = await authorize(client, client_id, challenge=challenge)
        location = started.headers["location"]
        collection = BEFORE_A_GRANT[step]
        stored = None
        if step == "transaction_at_the_consent_page":
            stored = await _damage(collection, _query(location)["txn_id"], SHAPES[damage])
            answered = await client.get(location)
        else:
            page = await client.get(location)
            csrf = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
            if step == "transaction_at_the_consent_form":
                stored = await _damage(collection, _query(location)["txn_id"], SHAPES[damage])
            elif step == "csrf_token_at_the_consent_form":
                stored = await _damage(collection, await _only_key(collection), SHAPES[damage])
            answered = await client.post(
                "/mcp/consent",
                data={
                    "txn_id": _query(location)["txn_id"],
                    "csrf_token": csrf,
                    "action": "approve",
                },
                headers={"Origin": BASE},
            )
            if stored is None:
                assert answered.status_code == 302, answered.text[:300]
                upstream = answered.headers["location"]
                if step == "transaction_at_the_callback":
                    stored = await _damage(collection, _query(upstream)["state"], SHAPES[damage])
                    answered = await idp_return(client, fake, upstream, sub=SECOND_SUB)
                else:
                    returned = await idp_return(client, fake, upstream, sub=SECOND_SUB)
                    code = _query(returned.headers["location"])["code"]
                    stored = await _damage(collection, code, SHAPES[damage])
                    answered = await exchange(client, client_id, code, verifier)
        _held_back(answered)
        if step == "code_at_its_exchange":
            assert answered.status_code == 401, answered.text[:300]
            assert answered.json()["error"] == "invalid_grant"
        else:
            assert answered.status_code == 400, answered.text[:300]
        assert stored in {await _value(collection, key) for key in await _keys(collection)}
        assert len(await _keys(GRANTS)) == 1
        issued = await _events(audit.MCP_GRANT_ISSUED)
        assert [row.tenant_id for row in issued] == [principals[OWNER_SUB][1]]
        assert (await initialize(client, owner["body"]["access_token"])).status_code == 200


# --- what the proxy reads through, and what it keeps of a damaged row ------------------


async def test_every_collection_the_proxy_reads_reads_a_record_of_another_shape_as_absent(
    monkeypatch,
):
    """The SDK builds an adapter per collection that raises on a record not of its
    model's shape, which no route caught. Every adapter on the built proxy, the record
    gate's included, is one of the seven collections and reads such a record as absent,
    and a proxy that would read an eighth refuses to build."""
    fake = FakeIdp()
    async with oauth_app(fake) as (live, _):
        proxy = getattr(live.state, MCP_OAUTH_ATTR).proxy
        adapters = [
            value
            for value in vars(proxy).values()
            if type(value).__name__ in {"PydanticAdapter", "ClientRecords"}
        ]
        adapters.append(proxy._upstream_token_store._inner)
        assert {a._default_collection for a in adapters} == EVERY_COLLECTION
        assert len(adapters) == len(EVERY_COLLECTION)
        # Each raises, as the SDK built it, so the library writes no record of the value,
        # and its own validation is the proxy's, which reads the refusal as absent.
        assert all(a._raise_on_validation_error is True for a in adapters)
        assert all("_validate_model" in vars(a) for a in adapters)
        assert all("ttl_many" in vars(a) for a in adapters)
        # Held again, as built: the control for the three refusals below.
        SerialboxOAuthProxy._read_unreadable_as_absent(proxy)
        switch = proxy._jti_mapping_store.__dict__.pop("_raise_on_validation_error")
        with pytest.raises(RuntimeError, match="validation switch"):
            SerialboxOAuthProxy._read_unreadable_as_absent(proxy)
        proxy._jti_mapping_store._raise_on_validation_error = switch
        with monkeypatch.context() as patched:
            patched.setattr(type(proxy._jti_mapping_store), "_validate_model", None)
            with pytest.raises(RuntimeError, match="validation switch"):
                SerialboxOAuthProxy._read_unreadable_as_absent(proxy)
        with monkeypatch.context() as patched:
            patched.setattr(type(proxy._jti_mapping_store), "ttl_many", None)
            with pytest.raises(RuntimeError, match="batch read"):
                SerialboxOAuthProxy._read_unreadable_as_absent(proxy)
        proxy._consent_csrf_store._default_collection = "mcp-another-collection"
        with pytest.raises(RuntimeError, match="moved a collection"):
            SerialboxOAuthProxy._read_unreadable_as_absent(proxy)


#: A record of no collection's shape, which every adapter refuses.
NO_RECORD = {"unexpected": [SENTINEL]}


async def test_every_read_an_adapter_makes_reads_a_record_of_another_shape_as_absent():
    """Each of the seven adapters, read every way the library reads (`get`, `get_many`,
    `ttl`, `ttl_many`), reads a sealed record of another shape as absent, writes the
    server's one record of it per read and nothing of the value; and the client records'
    write, which reads the row it is about to replace, writes over such a row, after
    which the record reads back."""
    fake = FakeIdp()
    async with oauth_app(fake) as (live, client):
        proxy = getattr(live.state, MCP_OAUTH_ATTR).proxy
        adapters = [
            value
            for value in vars(proxy).values()
            if type(value).__name__ in {"PydanticAdapter", "ClientRecords"}
        ]
        adapters.append(proxy._upstream_token_store._inner)
        assert len(adapters) == len(EVERY_COLLECTION)
        for adapter in adapters:
            collection = adapter._default_collection
            key = f"damaged-{collection}"
            await proxy._client_storage.put(key=key, value=NO_RECORD, collection=collection)
            assert await adapter.get(key=key) is None
            assert await adapter.get_many(keys=[key]) == [None]
            assert await adapter.ttl(key=key) == (None, None)
            assert await adapter.ttl_many(keys=[key]) == [(None, None)]
        _nothing_kept()
        (kept,) = _KEPT
        logged = [r for r in kept.records if "could not be read" in r.getMessage()]
        assert {r.name for r in logged} == {"serialbox.auth"}
        assert sorted(r.getMessage() for r in logged) == sorted(
            f"MCP OAuth: a stored value of {a._default_collection} could not be read; "
            "read as absent"
            for a in adapters
            for _ in range(4)
        )
        assert [r for r in kept.records if r.name.startswith("key_value")] == []

        registered = (await register(client)).json()["client_id"]
        records = proxy._client_store
        record = await records.get(key=registered)
        assert record is not None
        await _damage(CLIENTS, registered, SEALED["a_sealed_object_of_another_shape"])
        await records.keep(registered)
        assert await records.get(key=registered) is None
        await records.put(key=registered, value=record)
        assert await records.get(key=registered) == record
        _nothing_kept()


#: A damaged row's lifetime (#197): none, and one still running, which the store reads back
#: beside the value and a read of no record does not answer.
LIFETIMES = {"no_lifetime": None, "a_live_lifetime": 600}
#: An unlinked client record's lifetime, as written at registration: a day.
A_DAY = 24 * 60 * 60


def _sealed_under_another_key(plain: object) -> dict:
    """An envelope of the wrapper's shape sealing `plain` under another key, as a row an
    earlier signing key wrote: the proxy's wrapper cannot open it."""
    other = Fernet(Fernet.generate_key())
    return {
        ENCRYPTED: base64.b64encode(other.encrypt(json.dumps(plain).encode())).decode(),
        "__encryption_version__": _sealer().encryption_version,
    }


@pytest.mark.parametrize("lifetime", list(LIFETIMES.values()), ids=list(LIFETIMES))
async def test_a_row_read_as_no_record_has_no_lifetime_on_any_read(lifetime):
    """A row an adapter reads as no record answers as a row that is not there on every
    read, the batch read of records and their lifetimes included (#197): `ttl_many` kept
    the row's lifetime beside the record it read as absent, where `ttl` answered
    `(None, None)`. Each of the seven adapters, over a record of another shape (which the
    adapter refuses) and a value another signing key sealed (which the wrapper cannot
    open), each with no lifetime and with one still running, read alone and in one batch
    beside a key no row holds; and a client record that reads keeps its lifetime in a
    batch beside such a row."""
    fake = FakeIdp()
    async with oauth_app(fake) as (live, client):
        proxy = getattr(live.state, MCP_OAUTH_ATTR).proxy
        adapters = [
            value
            for value in vars(proxy).values()
            if type(value).__name__ in {"PydanticAdapter", "ClientRecords"}
        ]
        adapters.append(proxy._upstream_token_store._inner)
        assert {a._default_collection for a in adapters} == EVERY_COLLECTION
        assert len(adapters) == len(EVERY_COLLECTION)
        store = proxy._client_storage.key_value
        for adapter in adapters:
            collection = adapter._default_collection
            shape, other_key, absent = (
                f"{name}-{collection}" for name in ("another-shape", "another-key", "absent")
            )
            await proxy._client_storage.put(
                key=shape, value=NO_RECORD, collection=collection, ttl=lifetime
            )
            await store.put(
                key=other_key,
                value=_sealed_under_another_key(NO_RECORD),
                collection=collection,
                ttl=lifetime,
            )
            # The store holds both rows, each with the lifetime written: what the reads
            # below must not answer beside no record.
            held = await store.ttl_many(keys=[shape, other_key, absent], collection=collection)
            assert [value is not None for value, _ in held] == [True, True, False]
            if lifetime is None:
                assert [ttl for _, ttl in held] == [None, None, None]
            else:
                assert [0 < ttl <= lifetime for _, ttl in held[:2]] == [True, True]
            for key in (shape, other_key, absent):
                assert await adapter.get(key=key) is None
                assert await adapter.get_many(keys=[key]) == [None]
                assert await adapter.ttl(key=key) == (None, None)
                assert await adapter.ttl_many(keys=[key]) == [(None, None)]
            assert await adapter.ttl_many(keys=[shape, absent, other_key]) == [(None, None)] * 3

        registered = (await register(client)).json()["client_id"]
        records = proxy._client_store
        record = await records.get(key=registered)
        assert record is not None
        shape, other_key = f"another-shape-{CLIENTS}", f"another-key-{CLIENTS}"
        read = await records.ttl_many(keys=[shape, registered, other_key])
        assert [entry for entry, _ in read] == [None, record, None]
        assert read[0][1] is None and read[2][1] is None
        assert 0 < read[1][1] <= A_DAY
        assert await records.ttl(key=registered) == (record, pytest.approx(read[1][1], abs=5))
        _nothing_kept()
        (kept,) = _KEPT
        assert [r for r in kept.records if r.name.startswith("key_value")] == []


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        # Attached to a logger and to the root it propagates to: each record once.
        if not any(record is seen for seen in self.records):
            self.records.append(record)


@pytest.mark.parametrize(
    "damage", ["a_number_past_the_digit_limit", "a_sealed_record_with_a_field_of_another_type"]
)
async def test_a_damaged_row_is_logged_by_its_collection_and_nothing_of_its_value(damage):
    """The one record a damaged read writes, whether the store refused the value or an
    adapter the record it sealed: the server's sentence, naming the collection, and nothing
    of the value or of the parser's or pydantic's error (rule 20). Every logger the request
    reaches is captured, `key_value`'s included, so a record of the error elsewhere shows
    too."""
    fake = FakeIdp()
    async with oauth_app(fake) as (_, client):
        pair = await _link_two(client, fake)
        grant_key = await _grant_key(pair.second_tenant)
        await _damage(GRANTS, grant_key, GRANT_DAMAGE[damage])
        capture = _Capture()
        loggers = [logging.getLogger(), logging.getLogger("serialbox.auth")]
        saved = [(lg.disabled, lg.level) for lg in loggers]
        for lg in loggers:
            lg.disabled = False
            lg.setLevel(logging.DEBUG)
            lg.addHandler(capture)
        try:
            answered = await _act(client, fake, pair, "refresh")
        finally:
            for lg, (disabled, level) in zip(loggers, saved, strict=True):
                lg.removeHandler(capture)
                lg.disabled, lg.level = disabled, level
        _refused_as(answered, "refresh", error="invalid_grant")
    damaged = [r for r in capture.records if "could not be read" in r.getMessage()]
    assert [(r.name, r.getMessage()) for r in damaged] == [
        (
            "serialbox.auth",
            f"MCP OAuth: a stored value of {GRANTS} could not be read; read as absent",
        )
    ]
    assert capture.records
    for record in capture.records:
        assert "9" * 64 not in record.getMessage()
        assert "digits" not in record.getMessage()
        assert record.exc_info is None
    (kept,) = _KEPT
    assert [r for r in kept.records if r.name.startswith("key_value")] == []
    _nothing_kept()


@pytest.mark.parametrize("state", ["held", "gone"])
@pytest.mark.parametrize("action", ACTIONS)
async def test_proxy_holds_the_ending_tenant_through_insert(action, state, monkeypatch):
    """Both revocations and both ways of meeting the grant at another issuer.
    Only the stored tenant is used. The presented client's fingerprint wins."""
    fake = FakeIdp()
    async with oauth_app(fake) as (_, client):
        pair = await _link_two(client, fake)
        key = await _grant_key(pair.second_tenant)
        tenant = await second_tenant("Held") if state == "held" else None

        def damaged(value):
            value[ATTRIBUTION] = {
                "tenant_id": str(tenant) if tenant else NO_SUCH_TENANT,
                "client": _audit_reference("different"),
            }
            return PART["the_record_past_the_digit_limit"](value)

        await _damage(GRANTS, key, damaged)
    monkeypatch.setattr(oidc_module, "end_what_another_binding_opened", _no_sweep, raising=False)
    if action not in REVOCATIONS:
        fake.issuer = OTHER_ISSUER
    async with oauth_app(fake, issuer=fake.issuer) as (_, client):
        async with _delete_before_insert(monkeypatch, tenant) if tenant else nullcontext():
            answered = await _act(client, fake, pair, action)
        if action in REVOCATIONS:
            assert (answered.status_code, answered.text) == (200, "")
            target, detail = "/mcp/revoke", f"presented={REVOCATIONS[action]}"
        else:
            _refused_as(answered, action, error="invalid_grant")
            target = "/mcp/" if action == "use" else "/mcp/token"
            detail = "ended_by=binding_changed"
    assert key not in await _keys(GRANTS)
    if tenant is None:
        detail = f"tenant=unknown {detail}"
    assert await _endings() == [
        (
            f"client={_audit_reference(pair.second['client_id'])} {detail}",
            tenant,
            target,
            "mcp:write",
            pair.principals[SECOND_SUB][0],
        )
    ]
