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

Two principals in two tenants throughout, so a tenant that came from the wrong
place — the default tenant, the other grant's, a lookup — shows.
"""

from __future__ import annotations

import json
import secrets
import uuid

import pytest
from sqlalchemy import delete

from app.config import Settings
from app.db import get_sessionmaker
from app.main import create_app
from app.models import Membership, PrincipalRecord, Role, Tenant
from app.services import audit, tenancy
from app.services import oidc as oidc_module
from tests.conftest import give_reference_currency, second_tenant
from tests.oidc_fake import ISSUER, OWNER_SUB, SIGNING_KEY_HEX, FakeIdp, oidc_settings
from tests.test_mcp_oauth import (
    _audit_reference,
    _bind_administrator,
    _decode_issued,
    _events,
    _provider_refresh,
    _state_rows,
    initialize,
    link,
    oauth_app,
    refresh,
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
        stored = json.dumps(await _state_rows())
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
    # Where the tenant does travel — the grant record — it is encrypted too.
    assert not [s for s in tenant_spellings if s in stored]
