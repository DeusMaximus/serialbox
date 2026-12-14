"""An MCP grant's ending is audited with its tenant (#8; rules 15 and 17).

The grant's tenant travels in the encrypted grant record, written when the
grant is issued and carried across every refresh. Every path that ends a
grant — a client's revocation of either half, a refresh that names another
identity (on the client's exchange or behind a request), the host-side rebind
purge, and a change of sign-in binding (#101: met on the grant's use or its
refresh, or swept at a start at another issuer or in local mode) — writes
`auth.mcp_grant_revoked` with the tenant the grant was issued in. Nothing
consults the membership to find it, so a grant whose principal has
lost its membership, its binding or its provider can still be ended and its row
still names the tenant. And the tenant id is never in an issued token: a
proxy-issued JWT is signed, not encrypted, and its payload is the client's to
read (rule 15: nothing in the UI, API or MCP exposes the tenant key).

A purge that cannot read a grant's record (the rebind under another signing key, a
start in local mode with no key, a start in OIDC mode under another key) attributes its
ending from what the grant's row stores beside the record: its tenant and its client's
fingerprint, in the clear, written with the record and gone with it (#124), and believed
as written, not as proof of whose grant it is (#143). A readable record that names no
tenant takes its tenant from there too. A record naming a tenant that is gone keeps
its client and ends with no tenant (#177). A grant with no usable source of a
tenant says so, and nothing guesses one. A row can hold a value Python
cannot parse, which Postgres keeps all the same. Reading it never stops the purge,
whichever key the purge holds (#142). Nor does a pending code whose provider response
carries an id_token Python cannot parse: a start's sweep reads its issuer as none, which
ends it.

Two principals in two tenants, so a tenant that came from the wrong
place — the default tenant, the other grant's, a lookup — shows.
"""

from __future__ import annotations

import asyncio
import base64
import json
import secrets
import uuid
from contextlib import asynccontextmanager
from itertools import permutations
from urllib.parse import parse_qsl, urlsplit

import pytest
from sqlalchemy import delete, text
from sqlalchemy.exc import IntegrityError

from app.auth.mcp_oauth_state import (
    GRANT_COLLECTION,
    MCP_OAUTH_STATE_TABLE,
    build_state_store,
    state_value_opener,
)
from app.config import Settings
from app.db import get_sessionmaker
from app.main import create_app
from app.models import Membership, PrincipalRecord, Role, Tenant
from app.services import audit, tenancy
from app.services import oidc as oidc_module
from tests.conftest import give_reference_currency, second_tenant
from tests.oidc_fake import (
    CLIENT_SECRET,
    ISSUER,
    OTHER_SIGNING_KEY_HEX,
    OWNER_SUB,
    SIGNING_KEY_HEX,
    FakeIdp,
    oidc_settings,
)
from tests.test_mcp_oauth import (
    _audit_reference,
    _bind_administrator,
    _decode_issued,
    _events,
    _pkce,
    _provider_refresh,
    _provider_tokens,
    _query,
    _state_rows,
    authorize,
    consent,
    initialize,
    link,
    oauth_app,
    refresh,
    register,
    revoke,
)

pytestmark = pytest.mark.anyio

#: The second tenant's principal, bound at the same provider.
SECOND_SUB = "second-tenant-subject-3"
#: The issuer `OIDC_ISSUER` names after a change (#101).
OTHER_ISSUER = "https://idp-b.test"

#: Every path that ends a grant and writes `auth.mcp_grant_revoked` — a literal,
#: never read from the code under test (an emptied list would be a skip).
ENDINGS = [
    "revoke_access_token",
    "revoke_refresh_token",
    "upstream_identity_on_exchange",
    "upstream_identity_on_request",
    "rebind_purge",
    "another_issuer_on_use",
    "another_issuer_on_refresh",
    "start_at_another_issuer",
    "start_in_local_mode",
]
#: The endings a change of sign-in binding makes (#101): met by the API restarted under
#: the new one, after the grants were linked under the old.
UNDER_ANOTHER_BINDING = {
    "another_issuer_on_use",
    "another_issuer_on_refresh",
    "start_at_another_issuer",
    "start_in_local_mode",
}
#: The endings that end every grant at once, run by the host and not by a client.
BY_THE_HOST = {"rebind_purge", "start_at_another_issuer", "start_in_local_mode"}


async def _two_tenants() -> dict[str, tuple[uuid.UUID, uuid.UUID]]:
    """The default tenant's administrator bound to `OWNER_SUB` and a second
    tenant's administrator bound to `SECOND_SUB`: `{sub: (principal, tenant)}`."""
    await _bind_administrator()
    other = await second_tenant()
    async with get_sessionmaker()() as session:
        owner = (await tenancy.administrators(session))[0]
        owner_caller = await tenancy.caller_for(session, owner.id)
        # The second tenant's claim would have chosen its currency (S17; #58).
        await give_reference_currency(session, other)
        second = await tenancy.create_principal(
            session,
            tenant=await session.get(Tenant, other),
            role=Role.ADMINISTRATOR,
            oidc_issuer=ISSUER,
            oidc_subject=SECOND_SUB,
        )
        await session.commit()
        assert owner_caller is not None and owner_caller.tenant_id != other
        return {
            OWNER_SUB: (owner.id, owner_caller.tenant_id),
            SECOND_SUB: (second.principal.id, other),
        }


def _id_token(fake: FakeIdp, sub: str) -> str:
    """A fresh id_token for `sub`, as a provider's refresh response carries it."""
    return fake.issue(sub=sub, nonce=None, omit=("nonce",), jti=secrets.token_hex(8))


async def _renew(client, fake: FakeIdp, grant: dict, sub: str, *, expires_in: int) -> None:
    """One ordinary refresh of `grant` through the client's exchange, the
    provider re-issuing `sub`'s id_token; the grant's tokens become the
    successors. `expires_in` is the new upstream lifetime."""
    fake.next_refresh = _provider_refresh(
        fake, id_token=_id_token(fake, sub), expires_in=expires_in
    )
    renewed = await refresh(client, grant["client_id"], grant["body"]["refresh_token"])
    assert renewed.status_code == 200, renewed.text
    grant["body"] = renewed.json()


async def _end(client, fake: FakeIdp, ending: str, grant: dict, other_sub: str) -> None:
    """End one grant by `ending` (all but the rebind purge, which ends every
    grant at once). The upstream endings bring back the *other* principal's
    id_token: verified, bound now, and not the identity that authorized this
    grant — so the grant ends."""
    tokens, client_id = grant["body"], grant["client_id"]
    if ending == "revoke_access_token":
        answered = await revoke(client, client_id, tokens["access_token"])
        assert answered.status_code == 200, answered.text
    elif ending == "revoke_refresh_token":
        answered = await revoke(client, client_id, tokens["refresh_token"])
        assert answered.status_code == 200, answered.text
    elif ending == "upstream_identity_on_exchange":
        fake.next_refresh = _provider_refresh(fake, id_token=_id_token(fake, other_sub))
        answered = await refresh(client, client_id, tokens["refresh_token"])
        assert answered.status_code == 401, answered.text
        assert answered.json()["error"] == "invalid_grant"
    elif ending == "upstream_identity_on_request":
        fake.next_refresh = _provider_refresh(fake, id_token=_id_token(fake, other_sub))
        answered = await initialize(client, tokens["access_token"])
        assert answered.status_code == 401, answered.text[:300]
    else:  # pragma: no cover - the literal list above is the whole domain
        raise AssertionError(ending)


async def _no_sweep(*_args, **_kwargs) -> oidc_module.BindingSweep:
    return oidc_module.BindingSweep()


async def _end_under_another_binding(ending: str, grants: dict[str, dict], monkeypatch) -> None:
    """The API restarted under another binding than the one the grants were issued
    under: at another issuer, or in local mode. A start ends them all; a use or a
    refresh, with the start's sweep left out, ends the one it meets."""
    if ending == "start_in_local_mode":
        # The signing key kept, as a switch of AUTH_MODE alone leaves it: the purge
        # reads each record for its tenant.
        live = create_app(
            Settings(auth_mode="local", mcp_oauth_signing_key=SIGNING_KEY_HEX),
            authorization=True,
        )
        async with live.router.lifespan_context(live):
            pass
        return
    other = FakeIdp()
    other.issuer = OTHER_ISSUER
    if ending == "start_at_another_issuer":
        async with oauth_app(other, issuer=OTHER_ISSUER):
            pass
        return
    monkeypatch.setattr(oidc_module, "end_what_another_binding_opened", _no_sweep, raising=False)
    async with oauth_app(other, issuer=OTHER_ISSUER) as (_, client):
        for grant in grants.values():
            if ending == "another_issuer_on_use":
                answered = await initialize(client, grant["body"]["access_token"])
                assert answered.status_code == 401, answered.text[:300]
            else:
                answered = await refresh(client, grant["client_id"], grant["body"]["refresh_token"])
                assert answered.status_code == 401, answered.text
                assert answered.json()["error"] == "invalid_grant"


@pytest.mark.parametrize("renewed_first", [False, True], ids=["as_issued", "after_a_refresh"])
@pytest.mark.parametrize("ending", ENDINGS)
async def test_every_grant_ending_records_the_principal_and_tenant_it_was_issued_to(
    ending, renewed_first, monkeypatch
):
    """Two principals in two tenants, one grant each, each ended by `ending`:
    each `auth.mcp_grant_revoked` row names its own grant's principal and its
    own grant's tenant. The reviewed head of PR #7 wrote the principal and
    `tenant_id = NULL` on the first four paths, and the rebind purge wrote
    neither. `after_a_refresh` is the record's other state — rewritten by a
    refresh, which must carry the tenant forward, not drop it."""
    monkeypatch.setattr(oidc_module, "get_settings", oidc_settings, raising=False)
    fake = FakeIdp()
    principals = await _two_tenants()
    # The transparent refresh needs an upstream token past its expiry.
    lifetime = -5 if ending == "upstream_identity_on_request" else 300
    grants: dict[str, dict] = {}
    async with oauth_app(fake) as (_, client):
        for sub in (OWNER_SUB, SECOND_SUB):
            grants[sub] = await link(client, fake, sub=sub, expires_in=lifetime)
            assert grants[sub]["status"] == 200, grants[sub]["body"]
            if renewed_first:
                await _renew(client, fake, grants[sub], sub, expires_in=lifetime)
        # The control for what follows: each grant's row holds its attribution (#124).
        assert await _attributions_in_the_clear() == _attributed(grants, principals)
        if ending == "rebind_purge":
            owner_principal = principals[OWNER_SUB][0]
            async with get_sessionmaker()() as session:
                outcome = await oidc_module.recovery_rebind_oidc(
                    session, principal_id=owner_principal
                )
            assert outcome.grants_purged == 2
        elif ending not in UNDER_ANOTHER_BINDING:
            for sub, other in ((OWNER_SUB, SECOND_SUB), (SECOND_SUB, OWNER_SUB)):
                await _end(client, fake, ending, grants[sub], other)
    if ending in UNDER_ANOTHER_BINDING:
        await _end_under_another_binding(ending, grants, monkeypatch)
    # The attribution went with its grant, whichever path ended it (#124).
    await _nothing_of_the_tenants_in_the_clear(principals)
    assert "mcp-upstream-tokens" not in {c for c, _ in await _state_rows()}
    rows = await _events(audit.MCP_GRANT_REVOKED)
    assert len(rows) == 2
    by_client = {row.detail.split(" ")[0]: row for row in rows}
    for sub, (principal_id, tenant_id) in principals.items():
        row = by_client[f"client={_audit_reference(grants[sub]['client_id'])}"]
        assert row.tenant_id == tenant_id
        if ending in BY_THE_HOST:
            # The host ran it: no principal of its own, the grant's tenant.
            assert (row.principal_kind, row.principal_id) == ("internal", None)
        else:
            assert (row.principal_kind, row.principal_id, row.principal_subject) == (
                "mcp:write",
                principal_id,
                sub,
            )
    # The issuance rows carried the same pairs all along (the control).
    issued = await _events(audit.MCP_GRANT_ISSUED)
    assert {(r.principal_id, r.tenant_id) for r in issued} == set(principals.values())


async def _lose_membership(principal_id: uuid.UUID) -> None:
    async with get_sessionmaker()() as session:
        await session.execute(delete(Membership).where(Membership.principal_id == principal_id))
        await session.commit()


async def _lose_binding(principal_id: uuid.UUID) -> None:
    async with get_sessionmaker()() as session:
        row = await session.get(PrincipalRecord, principal_id)
        row.oidc_issuer = None
        row.oidc_subject = None
        await session.commit()


@pytest.mark.parametrize("presented", ["access_token", "refresh_token"])
@pytest.mark.parametrize("lost", ["membership", "binding", "provider"])
async def test_a_grant_whose_principal_lost_its_footing_is_revoked_into_its_tenant(lost, presented):
    """Revocation keeps its contract (RFC 7009 §2.1): a client can end a grant
    after the principal's membership, its identity binding or the provider is
    gone — and recording the tenant must not make it depend on any of them.
    The second tenant's grant, so the default tenant is the wrong answer; the
    row still names the tenant the grant was issued in."""
    fake = FakeIdp()
    principals = await _two_tenants()
    principal_id, tenant_id = principals[SECOND_SUB]
    async with oauth_app(fake) as (_, client):
        grant = await link(client, fake, sub=SECOND_SUB)
        assert grant["status"] == 200, grant["body"]
        if lost == "membership":
            await _lose_membership(principal_id)
        elif lost == "binding":
            await _lose_binding(principal_id)
        else:
            fake.network_down = True
        # The grant is dead for use either way (the provider case aside, whose
        # token is still within its upstream lifetime).
        if lost != "provider":
            assert (await initialize(client, grant["body"]["access_token"])).status_code == 401
        answered = await revoke(client, grant["client_id"], grant["body"][presented])
        assert answered.status_code == 200, answered.text
        assert "mcp-upstream-tokens" not in {c for c, _ in await _state_rows()}
    (row,) = await _events(audit.MCP_GRANT_REVOKED)
    assert (row.principal_id, row.tenant_id, row.principal_subject) == (
        principal_id,
        tenant_id,
        SECOND_SUB,
    )
    assert row.detail == (f"client={_audit_reference(grant['client_id'])} presented={presented}")


def _keys(value: object) -> set[str]:
    """Every key at any depth of a decoded JSON value."""
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in _keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in _keys(v)}
    return set()


async def test_no_issued_token_carries_a_tenant_id():
    """Rule 15: the tenant key is never exposed, and a proxy-issued token's
    payload is readable by whoever holds it. Every access and refresh token
    issued to either tenant's grant — at the code exchange and at a refresh —
    holds neither tenant's id in any spelling, nor a key naming a tenant. The
    principal id is there (the binding needs it): the control that the decode
    read the claims at all. And the state table, where the record carries the
    tenant, holds it only encrypted."""
    fake = FakeIdp()
    principals = await _two_tenants()
    issued: list[tuple[str, dict]] = []
    async with oauth_app(fake) as (_, client):
        for sub in (OWNER_SUB, SECOND_SUB):
            grant = await link(client, fake, sub=sub)
            assert grant["status"] == 200, grant["body"]
            issued.append((sub, grant["body"]))
            await _renew(client, fake, grant, sub, expires_in=300)
            issued.append((sub, grant["body"]))
        stored = json.dumps(
            [
                {k: v for k, v in value.items() if k != ATTRIBUTION_KEY or c != GRANT_COLLECTION}
                for c, value in await _state_rows()
            ]
        )
    tenant_spellings = {
        spelling
        for _, tenant_id in principals.values()
        for spelling in (str(tenant_id), tenant_id.hex, str(tenant_id).upper())
    }
    for sub, body in issued:
        for half in ("access_token", "refresh_token"):
            payload = _decode_issued(body[half])
            dumped = json.dumps(payload)
            assert str(principals[sub][0]) in dumped, (sub, half)
            assert not [s for s in tenant_spellings if s in dumped], (sub, half, payload)
            assert not [k for k in _keys(payload) if "tenant" in k.lower()], (sub, half)
    assert len(issued) == 4
    # Where the tenant does travel — the grant record — it is encrypted too, and in the
    # clear only as its row's attribution, beside the record (#124).
    assert not [s for s in tenant_spellings if s in stored]


# --- a grant's attribution, beside its record (#124) ---------------------------------------

#: The purges that end every grant at once, each run where every grant record is
#: unreadable to it — a literal, never read from the code under test: `recovery
#: rebind-oidc` under another signing key, a start in local mode with no signing key, and
#: a start in OIDC mode, at the same issuer, under another signing key.
UNREAD_PURGES = [
    "rebind_under_another_key",
    "start_in_local_mode_without_a_key",
    "start_under_another_key",
]
#: What each purge's `auth.mcp_grant_revoked` row says it was: (target, ended_by).
PURGED_AS = {
    "rebind_under_another_key": ("recovery rebind-oidc", "rebind"),
    "start_in_local_mode_without_a_key": ("startup", "binding_changed"),
    "start_under_another_key": ("startup", "binding_changed"),
}
#: Where the stored value keeps the encrypted record: the one key a reader of the clear
#: leaves out. The library's spelling, written here rather than imported from it.
ENCRYPTED = "__encrypted_data__"
#: Where a grant's stored value keeps its attribution beside the record, written here
#: rather than imported, so that the tests import on a tree that has none.
ATTRIBUTION_KEY = "serialbox_attribution"


async def _clear_values() -> list[tuple[str, str, dict]]:
    """Every row of the state table as (collection, key, what its value holds in the
    clear): the stored value without the encrypted record."""
    async with get_sessionmaker()() as session:
        rows = await session.execute(
            text(f"SELECT collection, key, value FROM {MCP_OAUTH_STATE_TABLE}")
        )
        return [
            (collection, key, {name: v for name, v in value.items() if name != ENCRYPTED})
            for collection, key, value in rows
        ]


def _attributed(
    grants: dict[str, dict], principals: dict[str, tuple[uuid.UUID, uuid.UUID]]
) -> set[tuple[str, str, str]]:
    """The attributions the grants' rows should hold: (collection, tenant, client)."""
    return {
        (GRANT_COLLECTION, str(principals[sub][1]), _audit_reference(grant["client_id"]))
        for sub, grant in grants.items()
    }


async def _attributions_in_the_clear() -> set[tuple[str, str, str]]:
    """Every attribution the table holds in the clear, as (collection, tenant, client)."""
    found = set()
    for collection, _, value in await _clear_values():
        if ATTRIBUTION_KEY in value:
            attribution = value[ATTRIBUTION_KEY]
            assert set(attribution) == {"tenant_id", "client"}, attribution
            found.add((collection, attribution["tenant_id"], attribution["client"]))
    return found


async def _nothing_of_the_tenants_in_the_clear(
    principals: dict[str, tuple[uuid.UUID, uuid.UUID]],
) -> None:
    """What an ended or expired grant leaves: no row of any collection holds an
    attribution, or either tenant's id in any spelling, in the clear."""
    dumped = json.dumps(await _clear_values())
    assert ATTRIBUTION_KEY not in dumped
    for _, tenant_id in principals.values():
        for spelling in (str(tenant_id), tenant_id.hex, str(tenant_id).upper()):
            assert spelling not in dumped, spelling


async def _link_both(
    principals: dict[str, tuple[uuid.UUID, uuid.UUID]], *, renewed_first: bool = False
) -> dict[str, dict]:
    """One grant for each tenant's administrator, under the usual signing key, and,
    `renewed_first`, each rewritten once by a refresh."""
    fake = FakeIdp()
    grants: dict[str, dict] = {}
    async with oauth_app(fake) as (_, client):
        for sub in principals:
            grants[sub] = await link(client, fake, sub=sub)
            assert grants[sub]["status"] == 200, grants[sub]["body"]
            if renewed_first:
                await _renew(client, fake, grants[sub], sub, expires_in=300)
    assert await _attributions_in_the_clear() == _attributed(grants, principals)
    return grants


async def _records_unreadable_to(purge: str) -> None:
    """The control: the purge cannot read any grant record. In local mode with no key it
    opens nothing; under another key, each record opens under the key that wrote it and
    not under the purge's."""
    if purge == "start_in_local_mode_without_a_key":
        return
    written = state_value_opener(oidc_settings())
    purging = state_value_opener(oidc_settings(mcp_oauth_signing_key=OTHER_SIGNING_KEY_HEX))
    async with get_sessionmaker()() as session:
        stored = (
            await session.execute(
                text(f"SELECT value::text FROM {MCP_OAUTH_STATE_TABLE} WHERE collection = :c"),
                {"c": GRANT_COLLECTION},
            )
        ).scalars()
        stored = list(stored)
    assert len(stored) == 2
    assert all(written(value) is not None and purging(value) is None for value in stored)


async def _purge_unread(purge: str, principals: dict[str, tuple[uuid.UUID, uuid.UUID]]) -> None:
    """Run `purge` where it cannot read the grant records."""
    if purge == "rebind_under_another_key":
        async with get_sessionmaker()() as session:
            outcome = await oidc_module.recovery_rebind_oidc(
                session,
                settings=oidc_settings(mcp_oauth_signing_key=OTHER_SIGNING_KEY_HEX),
                principal_id=principals[OWNER_SUB][0],
            )
        # Nothing was read, so there is nothing to ask the provider to revoke.
        assert (outcome.grants_purged, outcome.upstream) == (2, [])
    elif purge == "start_in_local_mode_without_a_key":
        live = create_app(Settings(auth_mode="local", mcp_oauth_signing_key=""), authorization=True)
        async with live.router.lifespan_context(live):
            pass
    else:
        async with oauth_app(FakeIdp(), mcp_oauth_signing_key=OTHER_SIGNING_KEY_HEX):
            pass


async def _endings() -> list[tuple[str, uuid.UUID | None, str | None, str | None, object]]:
    """Every `auth.mcp_grant_revoked` row: (detail, tenant, target, principal kind,
    principal), sorted by detail."""
    rows = await _events(audit.MCP_GRANT_REVOKED)
    return sorted(
        (row.detail, row.tenant_id, row.target, row.principal_kind, row.principal_id)
        for row in rows
    )


@pytest.mark.parametrize("renewed_first", [False, True], ids=["as_issued", "after_a_refresh"])
@pytest.mark.parametrize("purge", UNREAD_PURGES)
async def test_a_purge_that_cannot_read_a_grant_attributes_its_ending_from_its_row(
    purge, renewed_first
):
    """Two tenants, one grant each, and a purge that can read neither record (#124): each
    `auth.mcp_grant_revoked` row names its own grant's tenant and client, read from what
    the grant's row stores beside the record, and the attribution goes with the grant.
    On `main` both rows had no tenant and no client. `after_a_refresh` is the row
    rewritten by a refresh, which writes the attribution again."""
    principals = await _two_tenants()
    grants = await _link_both(principals, renewed_first=renewed_first)
    await _records_unreadable_to(purge)
    await _purge_unread(purge, principals)
    await _nothing_of_the_tenants_in_the_clear(principals)
    assert GRANT_COLLECTION not in {c for c, _ in await _state_rows()}
    target, ended_by = PURGED_AS[purge]
    assert await _endings() == sorted(
        (
            f"client={_audit_reference(grants[sub]['client_id'])} ended_by={ended_by}",
            tenant_id,
            target,
            "internal",
            None,
        )
        for sub, (_, tenant_id) in principals.items()
    )


#: A tenant id of the shape written that names no tenant (#143): a literal no test makes,
#: since a tenant's id is drawn at random.
NO_SUCH_TENANT = "00000000-0000-4000-8000-000000000143"
#: What a grant's row can hold beside its record that is no attribution to believe — a
#: literal: nothing, as a grant issued before #124 holds, four shapes no writer makes,
#: and the shape written naming a tenant that does not exist (#143), each from the
#: attribution written (`{"tenant_id": …, "client": …}`) and the grant's client id. Each
#: is the second tenant's grant's, so the default tenant is the wrong answer.
NOT_BELIEVED = {
    "none": None,
    "the_raw_client_id": lambda written, client_id: {**written, "client": client_id},
    "a_tenant_spelled_otherwise": lambda written, _: {
        **written,
        "tenant_id": uuid.UUID(written["tenant_id"]).hex,
    },
    "another_field": lambda written, _: {**written, "subject": SECOND_SUB},
    "not_an_object": lambda written, _: written["tenant_id"],
    "a_tenant_that_does_not_exist": lambda written, _: {**written, "tenant_id": NO_SUCH_TENANT},
}


async def _store_beside_the_second_grant(principals, grants, stored: str) -> None:
    """Replace what the second tenant's grant's row holds beside its record by
    `NOT_BELIEVED[stored]`: remove it, or write it in another shape."""
    if stored == "none":
        await _write_beside_the_second_grant(principals, None)
        return
    written = _written_for_the_second_grant(principals, grants)
    await _write_beside_the_second_grant(
        principals, json.dumps(NOT_BELIEVED[stored](written, grants[SECOND_SUB]["client_id"]))
    )
    if stored == "a_tenant_that_does_not_exist":
        # The control: the id is no tenant's, so believed it would fail the event's
        # foreign key, and the shape is the one written.
        async with get_sessionmaker()() as session:
            assert await session.get(Tenant, uuid.UUID(NO_SUCH_TENANT)) is None


def _written_for_the_second_grant(principals, grants) -> dict[str, str]:
    """The attribution the second tenant's grant's row holds as written."""
    return {
        "tenant_id": str(principals[SECOND_SUB][1]),
        "client": _audit_reference(grants[SECOND_SUB]["client_id"]),
    }


async def _write_beside_the_second_grant(principals, stored: str | None) -> None:
    """Replace what the second tenant's grant's row holds beside its record by the JSON
    text `stored`, which Postgres must take as `jsonb`, or remove it (None)."""
    tenant_id = str(principals[SECOND_SUB][1])
    where = "WHERE collection = :collection AND value -> :attribution ->> 'tenant_id' = :tenant"
    params = {"collection": GRANT_COLLECTION, "attribution": ATTRIBUTION_KEY, "tenant": tenant_id}
    async with get_sessionmaker()() as session:
        if stored is None:
            statement = f"UPDATE {MCP_OAUTH_STATE_TABLE} SET value = value - :attribution {where}"
        else:
            params["stored"] = stored
            statement = (
                f"UPDATE {MCP_OAUTH_STATE_TABLE} SET value = jsonb_set(value, "
                f"ARRAY[CAST(:attribution AS text)], CAST(:stored AS jsonb)) {where}"
            )
        changed = await session.execute(text(statement), params)
        assert changed.rowcount == 1
        await session.commit()


@pytest.mark.parametrize("stored", list(NOT_BELIEVED))
@pytest.mark.parametrize("purge", UNREAD_PURGES)
async def test_a_grant_with_no_attribution_is_ended_with_no_tenant_and_says_so(purge, stored):
    """A grant whose row stores no attribution beside its record, as one issued before
    #124 does, or one of a shape no writer makes, is ended by a purge that cannot read the
    record all the same, and its row names no tenant and no client: its detail says the
    tenant is unknown, in a fixed word, and nothing guesses one, the default tenant
    included. The other tenant's grant is attributed as ever. On `main` the row said
    nothing of its tenant: no tenant read as none (rule 6). An attribution of the shape
    written naming a tenant that does not exist (#143) is none either: before #143 it was
    believed, the event's insert failed its foreign key, and the purge rolled back with
    both grants still there."""
    principals = await _two_tenants()
    grants = await _link_both(principals)
    await _store_beside_the_second_grant(principals, grants, stored)
    await _records_unreadable_to(purge)
    await _purge_unread(purge, principals)
    await _nothing_of_the_tenants_in_the_clear(principals)
    assert GRANT_COLLECTION not in {c for c, _ in await _state_rows()}
    target, ended_by = PURGED_AS[purge]
    owner_tenant = principals[OWNER_SUB][1]
    assert await _endings() == sorted(
        [
            (
                f"client={_audit_reference(grants[OWNER_SUB]['client_id'])} ended_by={ended_by}",
                owner_tenant,
                target,
                "internal",
                None,
            ),
            (f"tenant=unknown ended_by={ended_by}", None, target, "internal", None),
        ]
    )


async def test_an_expired_grant_takes_its_attribution_with_it():
    """The attribution is part of its grant's row, so it expires with the grant (#124):
    once the rows are past their expiry, the proxy's cull, which a registration runs,
    removes both, and nothing of either tenant is left in the clear. Until the cull the
    expired rows still hold it, which no purge ends or audits (#125), so the cull is
    what removed it."""
    principals = await _two_tenants()
    grants = await _link_both(principals)
    async with get_sessionmaker()() as session:
        await session.execute(
            text(
                f"UPDATE {MCP_OAUTH_STATE_TABLE} SET expires_at = now() - interval '1 minute' "
                "WHERE collection = :collection"
            ),
            {"collection": GRANT_COLLECTION},
        )
        await session.commit()
    assert await _attributions_in_the_clear() == _attributed(grants, principals)
    async with oauth_app(FakeIdp()) as (_, client):
        for grant in grants.values():
            assert (await initialize(client, grant["body"]["access_token"])).status_code == 401
        assert (await register(client)).status_code == 201
    await _nothing_of_the_tenants_in_the_clear(principals)
    assert GRANT_COLLECTION not in {c for c, _ in await _state_rows()}
    assert await _events(audit.MCP_GRANT_REVOKED) == []


async def test_nothing_a_grant_stores_in_the_clear_is_a_credential():
    """What the state table holds in the clear, read from the rows themselves (#124):
    every value is the encrypted record and its version, and a grant's row adds its
    attribution, the tenant the grant was issued in and its client's fingerprint, and
    nothing else. None of it is a token the provider or the proxy issued, an id_token, a
    subject, an authorization code or verifier, a client id as the client sent it, or the
    proxy's client secret — after a link and after a refresh, for both tenants."""
    fake = FakeIdp()
    principals = await _two_tenants()
    grants: dict[str, dict] = {}
    credentials = [CLIENT_SECRET, *principals]
    async with oauth_app(fake) as (_, client):
        for sub in principals:
            grant = grants[sub] = await link(client, fake, sub=sub)
            assert grant["status"] == 200, grant["body"]
            issued = [grant["body"]["access_token"], grant["body"]["refresh_token"]]
            credentials += [*issued, grant["client_id"], grant["code"], grant["verifier"]]
            credentials += [fake.next_token[k] for k in ("access_token", "refresh_token")]
            credentials.append(fake.next_token["id_token"])
            await _renew(client, fake, grant, sub, expires_in=300)
            credentials += [grant["body"]["access_token"], grant["body"]["refresh_token"]]
            credentials += [fake.next_refresh[k] for k in ("access_token", "refresh_token")]
            credentials.append(fake.next_refresh["id_token"])
    clear = await _clear_values()
    assert {collection for collection, _, _ in clear} >= {GRANT_COLLECTION}
    for collection, _, value in clear:
        expected = {"__encryption_version__"}
        if collection == GRANT_COLLECTION:
            expected.add(ATTRIBUTION_KEY)
        assert set(value) == expected, (collection, value)
    assert await _attributions_in_the_clear() == _attributed(grants, principals)
    dumped = json.dumps([value for _, _, value in clear])
    assert not [c for c in credentials if c in dumped]


#: The purges that end every grant at once and can read every grant record — a literal:
#: the rebind and a start in local mode under the signing key that wrote them, and a
#: start at another issuer.
READ_PURGES = ["rebind_purge", "start_in_local_mode", "start_at_another_issuer"]


@pytest.mark.parametrize("purge", READ_PURGES)
async def test_a_grant_from_before_124_is_attributed_from_its_record_when_it_is_read(
    purge, monkeypatch
):
    """A grant whose row stores no attribution beside its record, as one issued before
    #124, and whose record the purge can read: its ending names the tenant and client its
    record holds, as it did before #124, and not `tenant=unknown`. Only such a row shows
    the record's own tenant: wherever an attribution is stored it names the same one."""
    monkeypatch.setattr(oidc_module, "get_settings", oidc_settings, raising=False)
    principals = await _two_tenants()
    grants = await _link_both(principals)
    for sub in principals:
        await _strip_attribution(principals[sub][1])
    assert await _attributions_in_the_clear() == set()
    if purge == "rebind_purge":
        async with get_sessionmaker()() as session:
            outcome = await oidc_module.recovery_rebind_oidc(
                session, principal_id=principals[OWNER_SUB][0]
            )
        assert outcome.grants_purged == 2
    else:
        await _end_under_another_binding(purge, grants, monkeypatch)
    assert GRANT_COLLECTION not in {c for c, _ in await _state_rows()}
    target, ended_by = (
        ("recovery rebind-oidc", "rebind")
        if purge == "rebind_purge"
        else ("startup", "binding_changed")
    )
    assert await _endings() == sorted(
        (
            f"client={_audit_reference(grants[sub]['client_id'])} ended_by={ended_by}",
            tenant_id,
            target,
            "internal",
            None,
        )
        for sub, (_, tenant_id) in principals.items()
    )


async def _strip_attribution(tenant_id: uuid.UUID) -> None:
    """Remove what the grant issued in `tenant_id` stores beside its record."""
    async with get_sessionmaker()() as session:
        changed = await session.execute(
            text(
                f"UPDATE {MCP_OAUTH_STATE_TABLE} SET value = value - :attribution "
                "WHERE collection = :collection AND value -> :attribution ->> 'tenant_id' = :tenant"
            ),
            {
                "collection": GRANT_COLLECTION,
                "attribution": ATTRIBUTION_KEY,
                "tenant": str(tenant_id),
            },
        )
        assert changed.rowcount == 1
        await session.commit()


# --- what an attribution is believed for (#143) -------------------------------------------

#: How a grant's attribution can be rewritten to another grant's, each part of the shape
#: written — a literal: the second tenant's grant's row given the first tenant's id, the
#: first grant's client fingerprint, or both. Nothing binds an attribution to its grant
#: (#143, remedy 2), so a purge that cannot read the record believes it as written.
REWRITTEN = {
    "another_tenants_id": ("tenant_id",),
    "another_clients_fingerprint": ("client",),
    "both": ("tenant_id", "client"),
}


async def _rewrite_the_second_grants_attribution(principals, grants, rewritten: str) -> None:
    """Give the second tenant's grant's attribution the first grant's `REWRITTEN` parts."""
    first = {
        "tenant_id": str(principals[OWNER_SUB][1]),
        "client": _audit_reference(grants[OWNER_SUB]["client_id"]),
    }
    written = _written_for_the_second_grant(principals, grants)
    assert all(written[part] != first[part] for part in first)
    for part in REWRITTEN[rewritten]:
        written[part] = first[part]
    await _write_beside_the_second_grant(principals, json.dumps(written))


def _ended_as(grants, principals, ended_by: str, target: str, *, as_: dict[str, str]) -> list:
    """The `auth.mcp_grant_revoked` rows expected when each grant's ending names the
    tenant and client of the grant `as_` maps it to, field by field."""
    return sorted(
        (
            f"client={_audit_reference(grants[as_[sub]['client']]['client_id'])} "
            f"ended_by={ended_by}",
            principals[as_[sub]["tenant"]][1],
            target,
            "internal",
            None,
        )
        for sub in principals
    )


@pytest.mark.parametrize("rewritten", list(REWRITTEN))
@pytest.mark.parametrize("purge", UNREAD_PURGES)
async def test_an_attribution_rewritten_to_another_grants_is_believed_as_written(purge, rewritten):
    """What an attribution is (#143, remedy 2): what its row's last writer stored,
    believed as written, and not proof of whose grant it is. The second tenant's grant's
    row is given the first tenant's id, the first grant's client fingerprint, or both,
    each of the shape written and naming what exists, and a purge that cannot read either
    record ends it under what its row now says: every grant is gone, the first grant's
    ending is its own, and the second's names what was written, field by field. A
    rewrite takes a direct write to the state table, and whoever can make one can write
    the security-event log too. This pins the behaviour rule 17 states, so a change to it
    is a visible one."""
    principals = await _two_tenants()
    grants = await _link_both(principals)
    await _rewrite_the_second_grants_attribution(principals, grants, rewritten)
    await _records_unreadable_to(purge)
    await _purge_unread(purge, principals)
    await _nothing_of_the_tenants_in_the_clear(principals)
    assert GRANT_COLLECTION not in {c for c, _ in await _state_rows()}
    target, ended_by = PURGED_AS[purge]
    parts = REWRITTEN[rewritten]
    second = {
        "tenant": OWNER_SUB if "tenant_id" in parts else SECOND_SUB,
        "client": OWNER_SUB if "client" in parts else SECOND_SUB,
    }
    assert await _endings() == _ended_as(
        grants,
        principals,
        ended_by,
        target,
        as_={OWNER_SUB: {"tenant": OWNER_SUB, "client": OWNER_SUB}, SECOND_SUB: second},
    )


@pytest.mark.parametrize("rewritten", list(REWRITTEN))
@pytest.mark.parametrize("purge", READ_PURGES)
async def test_a_record_the_purge_reads_is_believed_over_its_rows_attribution(
    purge, rewritten, monkeypatch
):
    """The control (#143): a current grant, whose row stores an attribution, rewritten as
    above to name the other grant's tenant, its client, or both, and a purge that reads
    every record. Each ending names its own record's tenant and client, field by field,
    and nothing of what was rewritten: a record read is believed over what its row
    stores beside it."""
    monkeypatch.setattr(oidc_module, "get_settings", oidc_settings, raising=False)
    principals = await _two_tenants()
    grants = await _link_both(principals)
    await _rewrite_the_second_grants_attribution(principals, grants, rewritten)
    if purge == "rebind_purge":
        async with get_sessionmaker()() as session:
            outcome = await oidc_module.recovery_rebind_oidc(
                session, principal_id=principals[OWNER_SUB][0]
            )
        assert outcome.grants_purged == 2
    else:
        await _end_under_another_binding(purge, grants, monkeypatch)
    assert GRANT_COLLECTION not in {c for c, _ in await _state_rows()}
    target, ended_by = (
        ("recovery rebind-oidc", "rebind")
        if purge == "rebind_purge"
        else ("startup", "binding_changed")
    )
    own = {sub: {"tenant": sub, "client": sub} for sub in principals}
    assert await _endings() == _ended_as(grants, principals, ended_by, target, as_=own)


# --- an attribution Python cannot parse (#142) ---------------------------------------------

#: What a grant's row can hold beside its record that Postgres keeps as `jsonb` and that
#: Python's parser refuses — a literal, as JSON text made from the attribution written,
#: with the error the parser raises and words of its message: a number past Python's
#: limit on an integer's digits (4,300), the attribution as written with its tenant id such
#: a number, and arrays nested past the depth the parser reaches (about 10,000 levels;
#: Postgres keeps about 16,000).
#: Each is the second tenant's grant's, so the default tenant is the wrong answer.
UNPARSABLE = {
    "a_number_past_the_digit_limit": (lambda _: "9" * 5000, ValueError, "4300 digits"),
    "a_tenant_id_past_the_digit_limit": (
        lambda written: f'{{"tenant_id": {"9" * 5000}, "client": {json.dumps(written["client"])}}}',
        ValueError,
        "4300 digits",
    ),
    "a_nesting_past_the_parser_depth": (
        lambda _: "[" * 12000 + "]" * 12000,
        RecursionError,
        "recursion depth",
    ),
}
#: The control beside them: a number at the limit, which parses, to a number, no object.
AT_THE_LIMIT = {"a_number_at_the_digit_limit": lambda _: "9" * 4300}
STORED_TEXT = {**{name: make for name, (make, _, _) in UNPARSABLE.items()}, **AT_THE_LIMIT}


async def _damage_the_second_grant(principals, grants, stored: str) -> None:
    """Write `STORED_TEXT[stored]` beside the second tenant's grant's record."""
    written = _written_for_the_second_grant(principals, grants)
    await _write_beside_the_second_grant(principals, STORED_TEXT[stored](written))


def test_each_unparsable_value_is_one_python_refuses():
    """The control for the rows below: each value Postgres takes (the write's own
    assertion) is one Python's parser refuses, for the reason named, and not a text that
    is no JSON; the row at the limit parses, to a number."""
    written = {"tenant_id": str(uuid.uuid4()), "client": "sha256:" + "0" * 64}
    for make, error, words in UNPARSABLE.values():
        with pytest.raises(error, match=words) as refused:
            json.loads(make(written))
        assert not isinstance(refused.value, json.JSONDecodeError)
    assert json.loads(AT_THE_LIMIT["a_number_at_the_digit_limit"](written)) == int("9" * 4300)


@pytest.mark.parametrize("stored", list(STORED_TEXT))
@pytest.mark.parametrize("purge", UNREAD_PURGES)
async def test_a_grant_whose_attribution_cannot_be_parsed_is_ended_with_no_tenant(purge, stored):
    """A grant whose row stores beside its record a value Python cannot parse is ended
    by a purge that cannot read the record all the same, and its row says the tenant is
    unknown, naming no tenant and no client; the other tenant's grant is ended and
    attributed as ever (#142). On `main` the parse raised in the purge, which rolled back:
    no grant was ended, no row was written, and the command or the start failed. The row
    at the limit parses, to no object, and was already read as no attribution."""
    principals = await _two_tenants()
    grants = await _link_both(principals)
    await _records_unreadable_to(purge)
    await _damage_the_second_grant(principals, grants, stored)
    await _purge_unread(purge, principals)
    await _nothing_of_the_tenants_in_the_clear(principals)
    assert GRANT_COLLECTION not in {c for c, _ in await _state_rows()}
    target, ended_by = PURGED_AS[purge]
    owner_tenant = principals[OWNER_SUB][1]
    assert await _endings() == sorted(
        [
            (
                f"client={_audit_reference(grants[OWNER_SUB]['client_id'])} ended_by={ended_by}",
                owner_tenant,
                target,
                "internal",
                None,
            ),
            (f"tenant=unknown ended_by={ended_by}", None, target, "internal", None),
        ]
    )


@pytest.mark.parametrize("stored", list(STORED_TEXT))
@pytest.mark.parametrize("purge", READ_PURGES)
async def test_a_grant_whose_stored_value_cannot_be_parsed_is_read_as_unreadable(
    purge, stored, monkeypatch
):
    """The other state: a purge holding the signing key that wrote both records (#142).
    A row whose stored value Python cannot parse is one this instance cannot read, as the
    store's own read finds it, so its record goes unread too: the grant is ended, and its
    row says the tenant is unknown. The other tenant's grant is attributed from its record.
    The row at the limit parses, so its record is read and names its tenant and client. On
    `main` the purge raised and rolled back, ending nothing."""
    monkeypatch.setattr(oidc_module, "get_settings", oidc_settings, raising=False)
    principals = await _two_tenants()
    grants = await _link_both(principals)
    await _damage_the_second_grant(principals, grants, stored)
    if purge == "rebind_purge":
        async with get_sessionmaker()() as session:
            outcome = await oidc_module.recovery_rebind_oidc(
                session, principal_id=principals[OWNER_SUB][0]
            )
        assert outcome.grants_purged == 2
    else:
        await _end_under_another_binding(purge, grants, monkeypatch)
    await _nothing_of_the_tenants_in_the_clear(principals)
    assert GRANT_COLLECTION not in {c for c, _ in await _state_rows()}
    target, ended_by = (
        ("recovery rebind-oidc", "rebind")
        if purge == "rebind_purge"
        else ("startup", "binding_changed")
    )
    second = (f"tenant=unknown ended_by={ended_by}", None)
    if stored in AT_THE_LIMIT:
        second = (
            f"client={_audit_reference(grants[SECOND_SUB]['client_id'])} ended_by={ended_by}",
            principals[SECOND_SUB][1],
        )
    assert await _endings() == sorted(
        [
            (
                f"client={_audit_reference(grants[OWNER_SUB]['client_id'])} ended_by={ended_by}",
                principals[OWNER_SUB][1],
                target,
                "internal",
                None,
            ),
            (*second, target, "internal", None),
        ]
    )


@pytest.mark.parametrize("stored", list(UNPARSABLE))
async def test_a_start_with_nothing_changed_ends_only_the_grant_it_cannot_parse(stored):
    """Every start in OIDC mode reads every grant (#101), so a start at the same issuer
    under the same signing key meets the damaged row too (#142): it ends that grant alone,
    as a row it cannot read, saying the tenant is unknown, and keeps the other tenant's,
    whose attribution stays as written. On `main` the start raised, and the API did not
    start."""
    principals = await _two_tenants()
    grants = await _link_both(principals)
    await _damage_the_second_grant(principals, grants, stored)
    async with oauth_app(FakeIdp()):
        pass
    assert await _endings() == [
        ("tenant=unknown ended_by=binding_changed", None, "startup", "internal", None)
    ]
    assert await _attributions_in_the_clear() == _attributed(
        {OWNER_SUB: grants[OWNER_SUB]}, principals
    )


# --- a pending code whose id_token Python cannot parse (#142) ----------------------------

#: The id_token payloads a provider's token response can carry that Python's parser
#: refuses — a literal, as JSON text: arrays nested past the parser's depth (the measured
#: one) and a number past the digit limit, which the issuer's read already took as no
#: issuer. Each is the payload of an id_token of three parts, base64url as a JWT spells
#: it, unsigned: nothing verifies it before the exchange.
UNPARSABLE_PAYLOADS = {
    "a_nesting_past_the_parser_depth": "[" * 12000 + "]" * 12000,
    "a_number_past_the_digit_limit": "9" * 5000,
}
#: The starts whose sweep reads each pending code's issuer (`keep_issuer`) — a literal: at
#: the issuer the codes were issued under, and at another.
CODE_STARTS = ["nothing_changed", "at_another_issuer"]
CODE_COLLECTION = "mcp-authorization-codes"


def _unsigned_id_token(payload: str) -> str:
    """An id_token whose payload is `payload`, as a provider could send one."""
    encoded = base64.urlsafe_b64encode(payload.encode()).decode().rstrip("=")
    return f"eyJhbGciOiJSUzI1NiJ9.{encoded}.c2lnbmF0dXJl"


async def _pending_code(client, fake: FakeIdp, *, id_token: str | None = None) -> str:
    """An authorization code the provider answered and nobody exchanged, written by the
    proxy's own callback from the provider's token response: the usual one, or one whose
    id_token is `id_token`. Returns the code."""
    registered = await register(client)
    assert registered.status_code == 201, registered.text
    _, challenge = _pkce()
    started = await authorize(client, registered.json()["client_id"], challenge=challenge)
    approved = await consent(client, started.headers["location"])
    fake.next_token = _provider_tokens(fake)
    if id_token is not None:
        fake.next_token["id_token"] = id_token
    returned = await client.get(
        "/mcp/auth/callback",
        params={"code": FakeIdp.GOOD_CODE, "state": _query(approved.headers["location"])["state"]},
    )
    assert returned.status_code == 302, returned.text
    return dict(parse_qsl(urlsplit(returned.headers["location"]).query))["code"]


async def _code_keys() -> set[str]:
    async with get_sessionmaker()() as session:
        rows = await session.execute(
            text(f"SELECT key FROM {MCP_OAUTH_STATE_TABLE} WHERE collection = :c"),
            {"c": CODE_COLLECTION},
        )
        return {row[0] for row in rows}


@pytest.mark.parametrize("payload", list(UNPARSABLE_PAYLOADS))
@pytest.mark.parametrize("start", CODE_STARTS)
async def test_a_code_whose_id_token_cannot_be_parsed_never_stops_the_start(start, payload):
    """A pending code whose provider response carries an id_token whose payload Python
    cannot parse, put in the store by the provider's own answer at the callback, with no
    write to the table: the start's sweep reads its issuer as none, which the sweep's
    contract ends, and completes (#142). The control code beside it, issued under the
    same issuer, is kept by a start with nothing changed and ended by one at another
    issuer, as any code is; each tenant's grant likewise, its ending in its own tenant.
    On `main` the nested payload raised in the sweep and the API did not start; the
    long number already read as no issuer."""
    with pytest.raises((ValueError, RecursionError)):
        json.loads(UNPARSABLE_PAYLOADS[payload])
    principals = await _two_tenants()
    fake = FakeIdp()
    grants: dict[str, dict] = {}
    async with oauth_app(fake) as (_, client):
        for sub in principals:
            grants[sub] = await link(client, fake, sub=sub)
            assert grants[sub]["status"] == 200, grants[sub]["body"]
        control = await _pending_code(client, fake)
        damaged = await _pending_code(
            client, fake, id_token=_unsigned_id_token(UNPARSABLE_PAYLOADS[payload])
        )
    assert await _code_keys() == {control, damaged}
    if start == "nothing_changed":
        async with oauth_app(FakeIdp()):
            pass
        assert await _code_keys() == {control}
        assert await _endings() == []
        assert await _attributions_in_the_clear() == _attributed(grants, principals)
        codes, grants_purged = 1, 0
    else:
        other = FakeIdp()
        other.issuer = OTHER_ISSUER
        async with oauth_app(other, issuer=OTHER_ISSUER):
            pass
        assert await _code_keys() == set()
        assert await _endings() == sorted(
            (
                f"client={_audit_reference(grants[sub]['client_id'])} ended_by=binding_changed",
                tenant_id,
                "startup",
                "internal",
                None,
            )
            for sub, (_, tenant_id) in principals.items()
        )
        codes, grants_purged = 2, 2
    [summary] = await _events(audit.SIGN_IN_BINDING_CHANGED)
    assert f"grants_purged={grants_purged} codes_purged={codes} " in summary.detail


# --- an ending's sources and their lifetime (#177) ----------------------------------------


@pytest.mark.parametrize("purge", READ_PURGES)
async def test_a_missing_record_tenant_never_stops_a_purge(purge, monkeypatch):
    """Two real grants. The second record names a tenant that has gone, while its
    attribution still names a real one. Neither that tenant nor its client wins."""
    principals = await _two_tenants()
    grants = await _link_both(principals)
    gone = await second_tenant("Gone")
    await _change_grant_tenant(principals, gone, source="record")
    await _rewrite_the_second_grants_attribution(principals, grants, "both")
    async with get_sessionmaker()() as session:
        assert (await session.execute(delete(Tenant).where(Tenant.id == gone))).rowcount == 1
        await session.commit()
    if purge == "rebind_purge":
        async with get_sessionmaker()() as session:
            outcome = await oidc_module.recovery_rebind_oidc(
                session, settings=oidc_settings(), principal_id=principals[OWNER_SUB][0]
            )
        assert outcome.grants_purged == 2
        target, ended_by = "recovery rebind-oidc", "rebind"
    else:
        await _end_under_another_binding(purge, grants, monkeypatch)
        target, ended_by = "startup", "binding_changed"
    assert GRANT_COLLECTION not in {c for c, _ in await _state_rows()}
    assert await _endings() == sorted(
        (
            f"client={_audit_reference(grants[sub]['client_id'])} {marker}ended_by={ended_by}",
            tenant,
            target,
            "internal",
            None,
        )
        for sub, tenant, marker in [
            (OWNER_SUB, principals[OWNER_SUB][1], ""),
            (SECOND_SUB, None, "tenant=unknown "),
        ]
    )


async def _change_grant_tenant(principals, tenant, *, source):
    """Change just one source on the second grant. The other names a different tenant."""
    _, wrapper = build_state_store(oidc_settings())
    async with get_sessionmaker()() as session:
        key, value = (
            await session.execute(
                text(
                    "SELECT key, value FROM mcp_oauth_state WHERE collection = :c "
                    "AND value -> 'serialbox_attribution' ->> 'tenant_id' = :t"
                ),
                {"c": GRANT_COLLECTION, "t": str(principals[SECOND_SUB][1])},
            )
        ).one()
        if source == "record":
            record = wrapper._decrypt_value(value)
            record["tenant_id"] = str(tenant)
            value.update(wrapper._encrypt_value(record))
            assert wrapper._decrypt_value(value) == record
        else:
            value[ATTRIBUTION_KEY]["tenant_id"] = str(tenant)
        await session.execute(
            text(
                "UPDATE mcp_oauth_state SET value = CAST(:v AS jsonb) "
                "WHERE collection = :c AND key = :k"
            ),
            {"c": GRANT_COLLECTION, "k": key, "v": json.dumps(value)},
        )
        await session.commit()


@pytest.mark.parametrize("source", ["record", "stored"])
async def test_purge_holds_the_ending_tenant_through_insert(source, monkeypatch):
    principals = await _two_tenants()
    grants = await _link_both(principals)
    # A bare tenant: no earlier event, membership or settings row can stop its deletion.
    tenant = await second_tenant("Held")
    await _change_grant_tenant(principals, tenant, source=source)
    settings = (
        oidc_settings()
        if source == "record"
        else oidc_settings(mcp_oauth_signing_key=OTHER_SIGNING_KEY_HEX)
    )
    async with _delete_before_insert(monkeypatch, tenant):
        async with get_sessionmaker()() as session:
            outcome = await oidc_module.recovery_rebind_oidc(
                session, settings=settings, principal_id=principals[OWNER_SUB][0]
            )
    assert outcome.grants_purged == 2
    assert GRANT_COLLECTION not in {c for c, _ in await _state_rows()}
    assert await _endings() == sorted(
        (
            f"client={_audit_reference(grants[sub]['client_id'])} ended_by=rebind",
            who,
            "recovery rebind-oidc",
            "internal",
            None,
        )
        for sub, who in [(OWNER_SUB, principals[OWNER_SUB][1]), (SECOND_SUB, tenant)]
    )


@asynccontextmanager
async def _delete_before_insert(monkeypatch, tenant):
    """At the last point before the event is even staged, prove the DELETE waits
    behind the very connection that inserts it. After commit only that FK stops it."""
    record = audit.record_event
    attempt = None
    blocked = False
    async with get_sessionmaker()() as other:
        waiter = await other.scalar(text("SELECT pg_backend_pid()"))

        async def before(session, event_type, **kwargs):
            nonlocal attempt, blocked
            if (
                event_type == audit.MCP_GRANT_REVOKED
                and (kwargs.get("tenant_id") or kwargs["principal"].tenant_id) == tenant
            ):
                assert attempt is None
                # A stronger lock would stop an ordinary edit too. Only KEY SHARE
                # permits this lock while still making the subsequent DELETE wait.
                assert (
                    await other.scalar(
                        text("SELECT id FROM tenant WHERE id = :id FOR NO KEY UPDATE NOWAIT"),
                        {"id": tenant},
                    )
                    == tenant
                )
                attempt = asyncio.create_task(
                    other.execute(delete(Tenant).where(Tenant.id == tenant))
                )
                async with asyncio.timeout(10):
                    while not attempt.done():
                        if await session.scalar(
                            text("SELECT pg_backend_pid() = ANY(pg_blocking_pids(:pid))"),
                            {"pid": waiter},
                        ):
                            blocked = True
                            break
                assert blocked, "DELETE did not wait for the ending's transaction"
            return await record(session, event_type, **kwargs)

        monkeypatch.setattr(audit, "record_event", before)
        try:
            yield
            assert attempt is not None and blocked, (
                "DELETE did not wait for the ending's transaction"
            )
            with pytest.raises(IntegrityError) as refused:
                await asyncio.wait_for(attempt, timeout=10)
            assert refused.value.orig.sqlstate == "23503"
            assert "fk_security_event_tenant_id_tenant" in str(refused.value.orig)
        finally:
            if attempt is not None:
                attempt.cancel()
                await asyncio.gather(attempt, return_exceptions=True)


async def test_attribution_by_source_and_usability():
    """One grant per purge, so even identical endings cannot hide a swap. Both
    tenants take each role. A malformed pair supplies neither field (#143)."""
    principals = await _two_tenants()
    settings = oidc_settings()
    _, wrapper = build_state_store(settings)
    client = _audit_reference("record")
    empty = _audit_reference("")
    beside = _audit_reference("stored")
    absent = object()
    async with get_sessionmaker()() as session:
        for (_, own), (_, other) in permutations(principals.values()):
            # Record field, expected field. Only a missing or invalid UUID defers
            # to the row. An absent client still has the fingerprint of no client.
            tenants = [
                (str(own), own),
                (NO_SUCH_TENANT, None),
                (absent, "stored"),
                (None, "stored"),
                ("", "stored"),
                (" ", "stored"),
                ("bad", "stored"),
            ]
            clients = [
                ("record", client),
                (absent, empty),
                (None, empty),
                ("", empty),
                (" ", _audit_reference(" ")),
            ]
            # Stored pair, accepted tenant and client if the record is unreadable.
            valid = {"tenant_id": str(other), "client": beside}
            rows = [
                (valid, other, beside),
                ({**valid, "tenant_id": str(own)}, own, beside),
                ({**valid, "tenant_id": NO_SUCH_TENANT}, None, None),
                ({**valid, "tenant_id": None}, None, None),
                ({**valid, "client": "bad"}, None, None),
                ({**valid, "client": None}, None, None),
                ({"tenant_id": "", "client": ""}, None, None),
                (absent, None, None),
                (None, None, None),
            ]
            records = [(None, "stored", "stored")]
            for raw_tenant, tenant in tenants:
                for raw_client, fingerprint in clients:
                    fields = {"tenant_id": raw_tenant, "client_id": raw_client}
                    records.append(
                        ({k: v for k, v in fields.items() if v is not absent}, tenant, fingerprint)
                    )
            for record, tenant, fingerprint in records:
                for stored, stored_tenant, stored_client in rows:
                    value = (
                        wrapper._encrypt_value(record) if record is not None else {ENCRYPTED: "!"}
                    )
                    if stored is not absent:
                        value[ATTRIBUTION_KEY] = stored
                    await session.execute(
                        text(
                            "INSERT INTO mcp_oauth_state (collection, key, value) "
                            "VALUES (:c, 'one', CAST(:v AS jsonb))"
                        ),
                        {"c": GRANT_COLLECTION, "v": json.dumps(value)},
                    )
                    await oidc_module._purge_mcp_grants(
                        session, settings, target="startup", ended_by="binding_changed"
                    )
                    await session.flush()
                    actual = (
                        await session.execute(
                            text(
                                "SELECT tenant_id, detail FROM security_event "
                                "WHERE event_type = 'auth.mcp_grant_revoked'"
                            )
                        )
                    ).one()
                    who = stored_tenant if tenant == "stored" else tenant
                    ref = stored_client if fingerprint == "stored" else fingerprint
                    detail = (
                        (f"client={ref} " if ref else "")
                        + ("" if who else "tenant=unknown ")
                        + "ended_by=binding_changed"
                    )
                    assert actual == (who, detail), (record, stored)
                    await session.execute(
                        text(
                            "DELETE FROM security_event WHERE event_type = 'auth.mcp_grant_revoked'"
                        )
                    )
