"""Two principals in two tenants (rule 15; #2's acceptance).

Each principal's browser session, personal access token and MCP credential
resolves to that principal and its own tenant, and to nothing of the other's.
The second tenant exists only here, the way brief → *Tenancy readiness* says it
should: a small fixture, the test that catches the bugs that would otherwise
surface the day tenancy ships.

Rows that diverge need more than one row, so every case has two of everything,
and each assertion names the principal and the tenant it expects rather than
"some tenant".
"""

import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from app.auth.mcp_auth import PersonalAccessTokenVerifier, principal_from_access_token
from app.auth.mcp_oauth import IdentityBinding, IdTokenIdentityCheck
from app.auth.principal import PrincipalKind, Scope, administrator
from app.auth.resolver import INJECTED_PRINCIPAL_ATTR
from app.db import get_sessionmaker
from app.main import app
from app.models.enums import AuthMode
from app.services import auth as auth_service
from app.services import tenancy
from app.services import tokens as token_service
from tests.conftest import claim_principal, mint_bearer, second_tenant

pytestmark = pytest.mark.anyio

ISSUER = "https://id.example.com"
PASSWORD = "correct-horse-battery-staple"
ORIGIN = {"Origin": "http://test"}


@pytest.fixture
async def two_tenants():
    """`first` in the default tenant, `second` in another; each with a password
    and an OIDC identity of its own. Returns `{name: (principal_id, tenant_id)}`."""
    other = await second_tenant()
    first = await claim_principal(login_name="first", oidc=(ISSUER, "subject-first"))
    second = await claim_principal(
        login_name="second", tenant_id=other, oidc=(ISSUER, "subject-second")
    )
    for name in ("first", "second"):
        async with get_sessionmaker()() as session:
            await auth_service.recovery_reset_password(session, password=PASSWORD, login_name=name)
    assert first[1] != second[1]
    return {"first": first, "second": second}


def _browser() -> AsyncClient:
    return AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test"
    )


async def test_each_browser_session_resolves_in_its_own_tenant(two_tenants):
    if hasattr(app.state, INJECTED_PRINCIPAL_ATTR):
        delattr(app.state, INJECTED_PRINCIPAL_ATTR)
    for name, (principal_id, tenant_id) in two_tenants.items():
        async with _browser() as browser:
            login = await browser.post(
                "/auth/login", json={"login_name": name, "password": PASSWORD}, headers=ORIGIN
            )
            assert login.status_code == 200, login.text
            assert login.json()["login_name"] == name
            raw = next(iter(browser.cookies.values()))
        async with get_sessionmaker()() as session:
            row = await auth_service.resolve_session(
                session, raw, auth_mode=AuthMode.LOCAL, oidc_issuer=None
            )
            principal = await auth_service.principal_for_session(session, row)
        assert principal.kind is PrincipalKind.SESSION
        assert (principal.principal_id, principal.tenant_id) == (principal_id, tenant_id)


async def test_each_token_resolves_in_its_own_tenant_on_rest_and_on_mcp(two_tenants):
    for principal_id, tenant_id in two_tenants.values():
        raw, _row = await mint_bearer(
            {Scope.READ},
            principal=administrator(principal_id=principal_id, tenant_id=tenant_id),
        )
        # REST: the resolver's helper.
        async with get_sessionmaker()() as session:
            rest = (await token_service.resolve_bearer(session, raw)).principal
        # MCP: the verifier the mount runs, and the principal a tool call gets.
        access = await PersonalAccessTokenVerifier().verify_token(raw)
        assert access is not None
        over_mcp = principal_from_access_token(access)
        for principal in (rest, over_mcp):
            assert principal.kind is PrincipalKind.PAT
            assert (principal.principal_id, principal.tenant_id) == (principal_id, tenant_id)


async def test_each_mcp_grant_resolves_in_its_own_tenant(two_tenants):
    """The MCP OAuth grant's binding names the principal it was issued to; the
    per-request check resolves it to that principal's tenant, and a binding
    that names the other principal for this identity resolves to nothing."""
    check = IdTokenIdentityCheck(lambda: None)  # the provider is not consulted here
    for name, (principal_id, tenant_id) in two_tenants.items():
        binding = IdentityBinding(ISSUER, f"subject-{name}", str(principal_id), "digest")
        caller = await check.still_bound(binding)
        assert caller is not None
        assert (caller.principal_id, caller.tenant_id) == (principal_id, tenant_id)
    first_id, _ = two_tenants["first"]
    crossed = IdentityBinding(ISSUER, "subject-second", str(first_id), "digest")
    assert await check.still_bound(crossed) is None


async def test_a_principal_lists_and_revokes_only_its_own_tokens(two_tenants, client):
    principals = {
        name: administrator(principal_id=principal_id, tenant_id=tenant_id)
        for name, (principal_id, tenant_id) in two_tenants.items()
    }
    _, first_token = await mint_bearer({Scope.READ}, principal=principals["first"])
    _, second_token = await mint_bearer({Scope.READ}, principal=principals["second"])

    setattr(app.state, INJECTED_PRINCIPAL_ATTR, principals["first"])
    listed = (await client.get("/auth/tokens")).json()
    assert [row["id"] for row in listed] == [str(first_token.id)]
    # The other principal's token is as absent as one that never existed.
    refused = await client.delete(f"/auth/tokens/{second_token.id}")
    assert refused.status_code == 404
    assert refused.json()["code"] == "auth.token_not_found"
    async with get_sessionmaker()() as session:
        rows = await token_service.list_tokens(session, principal=principals["second"])
    assert [(row.id, row.revoked_at) for row in rows] == [(second_token.id, None)]


async def test_a_principal_without_a_membership_holds_nothing(two_tenants):
    """A credential whose principal has no membership resolves to no caller:
    the bearer is refused like any other failure, never given a default tenant."""
    principal_id, tenant_id = two_tenants["first"]
    raw, _ = await mint_bearer(
        {Scope.READ}, principal=administrator(principal_id=principal_id, tenant_id=tenant_id)
    )
    async with get_sessionmaker()() as session:
        membership = await tenancy.membership_of(session, principal_id)
        await session.delete(membership)
        await session.commit()
    async with get_sessionmaker()() as session:
        assert await tenancy.caller_for(session, principal_id) is None
        resolution = await token_service.resolve_bearer(session, raw)
    assert not resolution.ok
    assert resolution.reason == "unbound"


async def test_nothing_reads_a_tenant_by_a_fixed_id():
    """The default tenant's id is whatever the migration generated: two fresh
    ids never collide with it, and the service finds it by its mark alone."""
    async with get_sessionmaker()() as session:
        default = await tenancy.default_tenant(session)
    assert default.is_default is True
    assert default.id not in {uuid.UUID(int=0), uuid.UUID(int=1)}
