import asyncio
import io
import os

import pytest
from alembic.config import Config
from alembic.runtime.environment import EnvironmentContext
from alembic.script import ScriptDirectory
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool, Pool

from alembic import command
from app.config import Settings

# Point the app at a dedicated test database BEFORE app.db creates its engine.
# By default the connection follows the same .env/POSTGRES_* configuration as
# source development, but uses a sibling database that tests can safely reset.
_configured_url = make_url(Settings().database_url)
_default_test_url = _configured_url.set(
    database=f"{_configured_url.database}_test"
).render_as_string(hide_password=False)
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", _default_test_url)
#: The database this session was told it may destroy, kept as chosen here: the
#: environment variable can change later, this cannot (#170).
_CHOSEN_URL = make_url(os.environ["DATABASE_URL"])

# Each test runs in its own event loop; pooled asyncpg connections are loop-bound,
# so disable pooling entirely for tests.
os.environ["DATABASE_POOL"] = "null"

from app.db import get_engine, get_sessionmaker  # noqa: E402
from app.main import app  # noqa: E402
from app.services.instance_settings import DEFAULTS as _SETTINGS_DEFAULTS  # noqa: E402

#: Auth and tenancy tables, in an order their keys allow. Never portable, but they
#: accumulate across tests: setup claims the instance and login/setup write principals,
#: memberships, credentials, sessions and security events; the MCP OAuth proxy's state
#: store (upstream #192) keeps registrations, transactions and encrypted upstream tokens
#: an OIDC-mode test leaves behind.
#:
#: Deleted rather than truncated. A `TRUNCATE … CASCADE` of `principal` now cascades
#: through every table revision 001 keys to a principal or a membership (`people`,
#: `changesets`, `audit_log` and what hangs off them), about forty tables, on every test,
#: which cost the suite about half its run time again.
#: Inventory writes (#258) are removed in foreign key order too.
_CLEANUP = (
    # A first claim writes three audit rows, about the tenant's settings (#58), the
    # membership (#70) and its person (#26), and they name the principal.
    "DELETE FROM audit_log",
    "DELETE FROM corrections",
    "DELETE FROM asset_tags",
    "DELETE FROM role_periods",
    "DELETE FROM assignments",
    "DELETE FROM ownerships",
    "DELETE FROM placements",
    "DELETE FROM links",
    "DELETE FROM support_periods",
    "DELETE FROM installations",
    "DELETE FROM item_slots",
    "DELETE FROM events",
    "DELETE FROM acquisition_line_items",
    "DELETE FROM acquisition_lines",
    "DELETE FROM acquisitions",
    "DELETE FROM items",
    "DELETE FROM changesets",
    "DELETE FROM product_field_values",
    "DELETE FROM fields",
    "DELETE FROM product_slots",
    "DELETE FROM products",
    "DELETE FROM parties",
    "DELETE FROM categories",
    "DELETE FROM places",
    "UPDATE sections SET asset_tags_in_use = NULL WHERE asset_tags_in_use IS NOT NULL",
    "DELETE FROM sections WHERE key <> 'devices' "
    "OR tenant_id IN (SELECT id FROM tenant WHERE NOT is_default)",
    "DELETE FROM security_event",
    "DELETE FROM session",
    "DELETE FROM personal_access_token",
    "DELETE FROM credential",
    "DELETE FROM oidc_login",
    "DELETE FROM mcp_oauth_state",
    # Every membership has a person (#26), which names it: the person goes first. Only
    # a membership's person is left by a test; nothing else refers to one yet.
    "DELETE FROM people",
    "DELETE FROM membership",
    "DELETE FROM principal",
)

#: The default tenant is seeded once by the migration and found by its
#: `is_default` mark. Between tests every *other* tenant goes — a test that needs
#: a second tenant inserts one — and the default stays, with its id, as it would
#: on a real instance.
_DROP_OTHER_TENANTS = "DELETE FROM tenant WHERE NOT is_default"
#: A second tenant that was given an administrator has a settings row (invariant S17).
_DROP_OTHER_SETTINGS = (
    "DELETE FROM tenant_settings WHERE tenant_id IN (SELECT id FROM tenant WHERE NOT is_default)"
)
#: The default tenant's reference currency goes back to nobody's, as the migration
#: seeds it: the next test's instance is unclaimed, and an unclaimed tenant has none.
_RESET_CURRENCY = (
    "UPDATE tenant_settings SET reference_currency = NULL, asset_tag_next = DEFAULT, "
    "asset_tag_auto = DEFAULT, asset_tag_prefix = DEFAULT, asset_tag_digits = DEFAULT, "
    "asset_tags_systems = DEFAULT, asset_tags_parts = DEFAULT, "
    "asset_tags_accessories = DEFAULT, asset_tags_expansions = DEFAULT"
)

# The instance_settings singleton is deliberately NOT in _TABLES — truncating it
# would delete the row migrations created, which nothing at runtime can do.
# It is reset to its bootstrap values instead, the same shape the migration seeds.
_RESET_SETTINGS = (
    "INSERT INTO instance_settings (id, interface_language, date_style, hour_cycle) "
    "VALUES (1, :interface_language, :date_style, :hour_cycle) "
    "ON CONFLICT (id) DO UPDATE SET "
    "interface_language = EXCLUDED.interface_language, "
    "date_style = EXCLUDED.date_style, "
    "hour_cycle = EXCLUDED.hour_cycle"
)


#: The suite migrates a database down to base and up, and deletes from it after every
#: test, so it refuses to start unless that database is the one chosen above (#170).
#: The settings are cached on first use: a module that imports the app before this
#: file has run (a scratch test that imports `tests.oidc_fake`, then this file) leaves
#: the engine and Alembic on the configured database, whatever `DATABASE_URL` says by
#: then. Every refusal is a fixed sentence, and names no URL, option, user or password.
CARRIES_AN_OPTION = (
    "Refused before creating, migrating or deleting anything: the suite's database URL "
    "(TEST_DATABASE_URL, or the configured one with _test) or the configured URL carries a "
    "query option, which can steer a connection to a database other than the one its path "
    "names. Give both without one (#170)."
)
SETTINGS_CACHED_FIRST = (
    "Refused before migrating or deleting anything: the app's engine or Alembic resolves "
    "to a database other than the one tests/conftest.py chose. Something read the app's "
    "settings before tests/conftest.py set them, or rebuilt the engine since: load "
    "tests/conftest.py before anything imports the app (#170)."
)
NAMES_THE_CONFIGURED = (
    "Refused before migrating or deleting anything: the suite's database (TEST_DATABASE_URL, "
    "or the configured name with _test) is the database the app's settings configure, as "
    "Postgres reads a name, by its first 63 bytes. Give the suite a database of its own "
    "(#170)."
)
ENGINE_MOVED_SINCE = (
    "Refused before this test's cleanup deleted anything: the app's engine now resolves to a "
    "database other than the one tests/conftest.py chose, and migrated when the session "
    "started. Something rebuilt the engine during the test (#170)."
)
CONNECTS_ELSEWHERE = (
    "Refused before migrating or deleting anything: a connection the app's engine, its "
    "sessions or Alembic opened is to a database other than the one tests/conftest.py "
    "chose, though the URL it was made from names that one. Something gave it connection "
    "arguments or a connection factory of its own (#170)."
)
CLEANUP_CONNECTS_ELSEWHERE = (
    "Refused before this test's cleanup deleted anything: the session the cleanup deletes "
    "through is connected to a database other than the one tests/conftest.py chose, "
    "whatever URL its engine shows. Something rebuilt the sessions during the test (#170)."
)
#: `pytest.exit`'s code for each: the session was started wrongly, as a usage error is.
REFUSED = pytest.ExitCode.USAGE_ERROR


#: The bytes of a name Postgres keeps: `NAMEDATALEN` less one, its default. A longer
#: name is cut to them, at a character's boundary, everywhere it is used, `CREATE` and
#: `DROP` included, so two names that differ only past them name one database.
_NAME_BYTES = 63


def as_postgres_reads(name: str) -> str:
    """The database a name reaches: its first 63 bytes, less a character they split."""
    return name.encode()[:_NAME_BYTES].decode(errors="ignore")


def _alembic_url():
    """The URL Alembic's own `env.py` resolves, read by running it offline with no
    migration to apply: nothing connects, and the SQL it renders goes to a buffer."""
    cfg = Config("alembic.ini", output_buffer=io.StringIO())
    script = ScriptDirectory.from_config(cfg)
    with EnvironmentContext(cfg, script, fn=lambda revision, context: [], as_sql=True):
        script.run_env()
    return make_url(cfg.get_main_option("sqlalchemy.url"))


def _engine_urls():
    """The URLs of the engine the app hands out and the one its sessions write through."""
    return {get_engine().url, get_sessionmaker().kw["bind"].url}


def refuse_another_database() -> None:
    """End the session, before anything is created, unless the database it would migrate
    and empty is the one chosen above.

    A query option on either URL is refused first: SQLAlchemy hands the query to the
    driver's connect, where `?database=`, `?host=` and their like override what the
    path names, so a name compared here could be a decoy. No run this repository
    describes sets one.

    The name is compared with the configured database's as Postgres reads both, wherever
    it is served: `localhost` and `127.0.0.1` are one server spelled twice, so a host
    compared as text would let the configured database through under its other spelling,
    and a 63-byte configured name with `_test` after it is that name to Postgres. The
    engine and Alembic are compared with the chosen URL whole."""
    if _CHOSEN_URL.query or _configured_url.query:
        pytest.exit(CARRIES_AN_OPTION, returncode=REFUSED)
    if as_postgres_reads(_CHOSEN_URL.database) == as_postgres_reads(_configured_url.database):
        pytest.exit(NAMES_THE_CONFIGURED, returncode=REFUSED)
    resolved = _engine_urls()
    resolved.add(_alembic_url())
    if resolved != {_CHOSEN_URL}:
        pytest.exit(SETTINGS_CACHED_FIRST, returncode=REFUSED)


def refuse_a_moved_engine() -> None:
    """End the session before a test's cleanup deletes anything, unless the engine still
    resolves to the database chosen above. Alembic is not run again here: its `env.py`
    reconfigures logging each time it runs, and the cleanup writes only through the
    sessions."""
    if _engine_urls() != {_CHOSEN_URL}:
        pytest.exit(ENGINE_MOVED_SINCE, returncode=REFUSED)


#: What each connection is asked before anything is migrated or deleted through it: the
#: database it reached, whatever its URL, its connection arguments or its factory said.
#: SQLAlchemy lays a URL's query, `connect_args` and a `creator` over the URL's path, and
#: none of them shows in `engine.url`, so a URL compared above can name the chosen
#: database while the connection made from it is elsewhere. The function is named in
#: `pg_catalog`, where Postgres keeps it: unqualified, it is looked up on the
#: connection's `search_path`, which a connection argument sets, and a function of that
#: name in a schema ahead of `pg_catalog` would answer instead.
_CONNECTED_TO = "SELECT pg_catalog.current_database()"


def _reaches_the_chosen(name: str) -> bool:
    """Postgres answers with the name as it keeps it: compared as it reads the chosen."""
    return name == as_postgres_reads(_CHOSEN_URL.database)


async def refuse_a_steered_connection() -> None:
    """End the session before anything is migrated unless a connection from the app's
    engine, and one from a session as the cleanup opens it, each reached the chosen
    database."""
    async with get_engine().connect() as connection:
        engine_reaches = await connection.scalar(text(_CONNECTED_TO))
    async with get_sessionmaker()() as session:
        session_reaches = await session.scalar(text(_CONNECTED_TO))
    if not _reaches_the_chosen(engine_reaches):
        pytest.exit(CONNECTS_ELSEWHERE, returncode=REFUSED)
    if not _reaches_the_chosen(session_reaches):
        pytest.exit(CONNECTS_ELSEWHERE, returncode=REFUSED)


def _refuse_where_alembic_connects(dbapi_connection, _record) -> None:
    """A pool `connect` listener, held while Alembic migrates: every connection its
    `env.py` opens is asked where it is before a statement of the migration runs on it.
    Alembic's engine is its own, built inside `env.py`, so it is asked here, as it
    connects, rather than through an engine this file can reach."""
    cursor = dbapi_connection.cursor()
    cursor.execute(_CONNECTED_TO)
    (name,) = cursor.fetchone()
    cursor.close()
    if not _reaches_the_chosen(name):
        pytest.exit(CONNECTS_ELSEWHERE, returncode=REFUSED)


async def _ensure_test_database() -> None:
    """Create the test database chosen above if it is missing: the one the guard
    compared, never the environment as it reads by now (#170)."""
    url = _CHOSEN_URL
    admin = create_async_engine(
        url.set(database="postgres"), isolation_level="AUTOCOMMIT", poolclass=NullPool
    )
    async with admin.connect() as conn:
        exists = await conn.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": url.database}
        )
        if not exists:
            await conn.execute(text(f'CREATE DATABASE "{url.database}"'))
    await admin.dispose()


@pytest.fixture(scope="session", autouse=True)
def apply_migrations():
    """Exercise the real migrations (both directions) on every test run, on the
    database this file chose and no other (#170)."""
    refuse_another_database()
    asyncio.run(_ensure_test_database())
    asyncio.run(refuse_a_steered_connection())
    cfg = Config("alembic.ini")
    event.listen(Pool, "connect", _refuse_where_alembic_connects)
    try:
        # An interrupted test can leave committed rows that rightly stop a
        # downgrade (002, 003, 004). Bring even a fresh database to the schema
        # the guarded cleanup expects. Still exercise both directions in full.
        command.upgrade(cfg, "head")
        asyncio.run(_clean_tables())
        command.downgrade(cfg, "base")
        command.upgrade(cfg, "head")
    finally:
        event.remove(Pool, "connect", _refuse_where_alembic_connects)


@pytest.fixture(autouse=True)
async def clean_tables(apply_migrations):
    yield
    await _clean_tables()


async def _clean_tables():
    refuse_a_moved_engine()
    async with get_sessionmaker()() as session:
        if not _reaches_the_chosen(await session.scalar(text(_CONNECTED_TO))):
            pytest.exit(CLEANUP_CONNECTS_ELSEWHERE, returncode=REFUSED)
        for statement in _CLEANUP:
            await session.execute(text(statement))
        await session.execute(text(_DROP_OTHER_SETTINGS))
        await session.execute(text(_DROP_OTHER_TENANTS))
        await session.execute(text(_RESET_CURRENCY))
        await session.execute(text(_RESET_SETTINGS), _SETTINGS_DEFAULTS)
        await session.commit()


# The shipped `app` is default-deny. The suite drives it with an injected
# **administrator** principal by default (the in-process seam the shipped image
# never sets), so a test about a route keeps exercising it without a real login;
# an injected principal is not cookie-borne, so the CSRF controls do not apply to
# it. The default injection names no principal record — the instance stays
# unclaimed — so a test that needs one (minting a token) asks for `admin`, which
# claims a real principal and injects it. Tests about authentication itself use
# `anon_client` (no principal) or build a real session; `test_authorization.py`
# manages injection per request on its own app.
from app.auth import administrator  # noqa: E402
from app.auth.budget import FailureBudgets  # noqa: E402
from app.auth.mcp_auth import INJECTED_MCP_PRINCIPAL_ATTR  # noqa: E402
from app.auth.resolver import INJECTED_PRINCIPAL_ATTR  # noqa: E402
from app.auth.setup_token import setup_token_state  # noqa: E402
from app.mcp import mcp as mcp_server  # noqa: E402
from app.routers.auth import BUDGET_ATTR  # noqa: E402


@pytest.fixture(autouse=True)
def _inject_administrator():
    """Every test starts with an injected administrator on the shipped app, cleared after
    so a test that removes it (the auth-flow tests) cannot leak anonymity into
    the next test. The process-level auth state that also lives on `app.state` —
    the login/setup failure budget and the announced setup token — is reset too,
    so one test's throttle or issued token cannot reach the next (both persist on
    the module app otherwise). The MCP server gets the same principal for in-memory
    tool calls (`Client(mcp)`), which carry no bearer — the seam the tool-scope
    middleware reads only when no HTTP request is in flight (upstream #189)."""
    setattr(app.state, INJECTED_PRINCIPAL_ATTR, administrator())
    setattr(mcp_server, INJECTED_MCP_PRINCIPAL_ATTR, administrator())
    setattr(app.state, BUDGET_ATTR, FailureBudgets())
    setup_token_state(app).consume()
    yield
    if hasattr(app.state, INJECTED_PRINCIPAL_ATTR):
        delattr(app.state, INJECTED_PRINCIPAL_ATTR)
    if hasattr(mcp_server, INJECTED_MCP_PRINCIPAL_ATTR):
        delattr(mcp_server, INJECTED_MCP_PRINCIPAL_ATTR)


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.fixture
async def http_client():
    """`client`, but an unhandled exception comes back as a 500 response instead of
    being re-raised into the test.

    The default transport re-raises, so a test asserting `== 422` against a route
    that actually 500s fails as an *error* naming some internal exception. That
    still goes red, but it pins nothing about the status contract, and the next
    person to read it can't tell whether 500 or 422 is the agreed answer. Use this
    wherever the point of the test is which status a bad upload earns (rule 6).
    """
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.fixture
async def anon_client():
    """The shipped app with **no** injected principal — a real anonymous caller.
    Used by the auth-flow tests, which then present real cookies. Clears the
    autouse administrator injection for the duration."""
    had = hasattr(app.state, INJECTED_PRINCIPAL_ATTR)
    if had:
        delattr(app.state, INJECTED_PRINCIPAL_ATTR)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


#: The reference currency the suite's claims choose, unless a test is about the choice.
REFERENCE_CURRENCY = "AUD"

_GIVE_CURRENCY = (
    "INSERT INTO tenant_settings (tenant_id, reference_currency) VALUES (:tenant, :code) "
    "ON CONFLICT (tenant_id) DO UPDATE SET reference_currency = EXCLUDED.reference_currency "
    "WHERE tenant_settings.reference_currency IS NULL"
)


async def give_reference_currency(session, tenant_id) -> None:
    """Give `tenant_id` a reference currency where it has none, in the caller's
    transaction: what a claim would have chosen, for a test that creates an
    administrator through the tenancy service without driving a claim (invariant
    S17; #58)."""
    await session.execute(text(_GIVE_CURRENCY), {"tenant": tenant_id, "code": REFERENCE_CURRENCY})


#: A person outlives the sign-in it was linked to: the link is cleared, never the
#: person (rule 4; `people.membership_id`, null: the person has no sign-in).
_UNLINK_PERSON = (
    "UPDATE people SET membership_id = NULL "
    "WHERE membership_id IN (SELECT id FROM membership WHERE principal_id = :principal)"
)
_DROP_MEMBERSHIP = "DELETE FROM membership WHERE principal_id = :principal"


async def drop_membership(session, principal_id) -> int:
    """The state a later operation that removes a membership leaves, which no M0
    operation does: the principal's membership gone, and its person (#26) kept with no
    sign-in. In the caller's transaction. Returns how many memberships went."""
    await session.execute(text(_UNLINK_PERSON), {"principal": principal_id})
    result = await session.execute(text(_DROP_MEMBERSHIP), {"principal": principal_id})
    return result.rowcount


async def claim_principal(
    *, login_name: str = "admin", tenant_id=None, role=None, oidc: tuple[str, str] | None = None
):
    """A real principal, its membership and its person — in the default tenant unless
    `tenant_id` names another — committed, through the tenancy service. Returns
    `(principal_id, tenant_id)`. The tenant is given a reference currency first when
    it has none, as a claim would have chosen one: the tenancy service gives no
    tenant an administrator without it (invariant S17; #58). The claim paths
    themselves are driven by the tests about them, not by this helper."""
    from app.models import Role, Tenant
    from app.services import tenancy

    async with get_sessionmaker()() as session:
        tenant = (
            await session.get(Tenant, tenant_id)
            if tenant_id is not None
            else await tenancy.default_tenant(session)
        )
        await give_reference_currency(session, tenant.id)
        created = await tenancy.create_principal(
            session,
            tenant=tenant,
            role=role or Role.ADMINISTRATOR,
            login_name=login_name,
            oidc_issuer=oidc[0] if oidc else None,
            oidc_subject=oidc[1] if oidc else None,
        )
        await session.commit()
        return created.principal.id, tenant.id


async def second_tenant(name: str = "Second") -> object:
    """A tenant beside the default one — the second-tenant fixture's seed. The
    teardown deletes every tenant but the default."""
    from app.models import Tenant

    async with get_sessionmaker()() as session:
        tenant = Tenant(name=name, is_default=False)
        session.add(tenant)
        await session.commit()
        return tenant.id


async def mint_bearer(scopes=None, *, name: str = "test", principal=None) -> tuple[str, object]:
    """A real personal access token, minted through the service for `principal`
    — or for a fresh administrator in the default tenant. Returns `(raw, row)`."""
    import uuid as _uuid

    from app.auth.principal import Scope
    from app.services import tokens as token_service

    if principal is None:
        principal_id, tenant_id = await claim_principal(
            login_name=f"holder-{_uuid.uuid4().hex[:8]}"
        )
        principal = administrator(principal_id=principal_id, tenant_id=tenant_id)
    async with get_sessionmaker()() as session:
        return await token_service.mint_token(
            session,
            name=name,
            scopes=set(scopes) if scopes is not None else {Scope.WRITE},
            principal=principal,
        )


@pytest.fixture
async def admin():
    """A claimed instance: a real administrator principal in the default tenant,
    injected as the shipped app's caller (and the in-memory MCP caller) with its
    ids, so a write that needs a principal behind it — minting a token — has
    one. Returns the injected `Principal`."""
    principal_id, tenant_id = await claim_principal()
    principal = administrator(principal_id=principal_id, tenant_id=tenant_id)
    setattr(app.state, INJECTED_PRINCIPAL_ATTR, principal)
    setattr(mcp_server, INJECTED_MCP_PRINCIPAL_ATTR, principal)
    return principal
