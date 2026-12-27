"""The suite migrates and empties the database `tests/conftest.py` chose, and no other
(#170).

The session fixture migrates a database down to base and up, and `clean_tables`
deletes from it after every test. Both act on whatever the app's engine and Alembic's
`env.py` resolve, and those read the app's settings, which are cached on first use.
A module that imports the app before `tests/conftest.py` has set `DATABASE_URL` (a
scratch test outside `tests/` that imports `tests.oidc_fake` and then the conftest's
fixtures) leaves both on the configured database: on 2026-12-10 that rebuilt a dev
database. The conftest now refuses, in a fixed sentence, before anything is created,
migrated or deleted. It refuses the same when a query option on either URL could steer a
connection away from the name it compares, and its cleanup refuses when a test moved the
engine. A URL can name the chosen database while `connect_args` sends the connections
made from it elsewhere, so the conftest asks each connection which database it reached:
the engine's and a session's before migrating, each of Alembic's as it opens, and the
cleanup's session before its first delete.

Each case runs a pytest session of its own in a subprocess, configured as the app is
for development (`DATABASE_URL` and `POSTGRES_DB`) but on a **stand-in**: a throwaway
database, made here from a migrated template and seeded with a row in every table the
cleanup empties. The stand-in plays the dev database, which no test here names or
touches. A refused session leaves the stand-in as it was, row for row and table for
table, and creates no test database. The ordinary session, with and without
`TEST_DATABASE_URL`, runs and passes on the database chosen for it, and leaves the
stand-in as it was too. Every database made here is dropped after its test.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import pathlib
import subprocess
import sys
import textwrap
from typing import NamedTuple

import pytest
from sqlalchemy import text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.db import get_engine, get_sessionmaker
from tests.child_database import CONFIGURED
from tests.conftest import as_postgres_reads
from tests.db_rows import Rows

BACKEND = pathlib.Path(__file__).resolve().parents[1]

#: The refusals, as literals: a test sized off the fix's own constant would pass
#: whatever the constant came to say.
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
#: `pytest.ExitCode.USAGE_ERROR`, as a literal.
REFUSED = 4

#: This session's own database, as the conftest chose it. The throwaway databases are
#: named by a digest of its name, so two lanes on one server never share one, and each
#: name stays short: Postgres reads only a name's first 63 bytes, so a suffix after a
#: long name could reach this session's own database.
_OURS = make_url(os.environ["DATABASE_URL"])
_DIGEST = hashlib.sha256(_OURS.database.encode()).hexdigest()[:12]
STANDIN = _OURS.set(database=f"standin170_{_DIGEST}")
TEMPLATE = _OURS.set(database=f"standin170_{_DIGEST}_template")
#: The test database a refused session was given by `TEST_DATABASE_URL`.
INNER = _OURS.set(database=f"inner170_{_DIGEST}")
#: The one it would choose with no `TEST_DATABASE_URL`: the configured name, `_test`.
STANDIN_TEST = STANDIN.set(database=f"{STANDIN.database}_test")
#: A stand-in whose name is 63 bytes, all Postgres keeps: the same name with anything
#: after it, `_test` included, is this database to Postgres.
LONG = _OURS.set(database=f"standin170_{_DIGEST}_long_".ljust(63, "x"))
#: A database a module names by changing `DATABASE_URL` after the conftest chose.
EXTRA = _OURS.set(database=f"extra170_{_DIGEST}")
#: The name a configured URL's path gives while its query steers to the stand-in.
DECOY = _OURS.set(database=f"decoy170_{_DIGEST}")
THROWAWAY = (STANDIN, INNER, STANDIN_TEST, LONG, EXTRA, DECOY)
_NAMES = [url.database for url in (*THROWAWAY, TEMPLATE)]
assert len(set(_NAMES)) == len(_NAMES) and _OURS.database not in _NAMES
# Each is the configured database of a process of its own here (Alembic, a session), so
# none is a name the configured database goes by, as Postgres reads a name (#178).
assert not CONFIGURED & {as_postgres_reads(name) for name in _NAMES}
assert all(len(name.encode()) <= 63 for name in _NAMES)
assert len(LONG.database.encode()) == 63

#: The node an ordinary session runs: `tests/conftest.py` loaded by pytest, first.
ORDINARY = "tests/test_suite_database.py::test_this_session_writes_to_the_database_it_chose"


def _url(url: URL) -> str:
    return url.render_as_string(hide_password=False)


def _quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


async def _admin(*statements: str) -> None:
    engine = create_async_engine(
        _OURS.set(database="postgres"), isolation_level="AUTOCOMMIT", poolclass=NullPool
    )
    try:
        async with engine.connect() as conn:
            for statement in statements:
                await conn.exec_driver_sql(statement)
    finally:
        await engine.dispose()


async def _admin_on(url: URL, *statements: str) -> None:
    """Statements run on one of this file's throwaway databases, outside `public`."""
    engine = create_async_engine(url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            for statement in statements:
                await conn.exec_driver_sql(statement)
    finally:
        await engine.dispose()


def _literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


async def _drop(*urls: URL) -> None:
    await _admin(*(f"DROP DATABASE IF EXISTS {_quoted(url.database)} WITH (FORCE)" for url in urls))


async def _exists(url: URL) -> bool:
    engine = create_async_engine(_OURS.set(database="postgres"), poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            found = await conn.scalar(
                text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": url.database}
            )
    finally:
        await engine.dispose()
    return found is not None


async def _migrated(url: URL) -> bool:
    """Whether Alembic has run on the database: its version table is there."""
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            found = await conn.scalar(
                text("SELECT to_regclass('public.alembic_version') IS NOT NULL")
            )
    finally:
        await engine.dispose()
    return found


async def _seed(url: URL) -> None:
    """A row in every table the cleanup deletes from, a second tenant, and a currency
    the cleanup would set back to none: a cleanup that reached this database changes
    each of them."""
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            rows = await Rows.default(conn)
            principal = (await rows.add("principal"))["id"]
            for table in ("membership", "credential", "session", "personal_access_token"):
                await rows.add(table, principal_id=principal)
            await rows.add("security_event")
            await rows.add("oidc_login")
            await conn.execute(
                text("UPDATE tenant_settings SET reference_currency = 'EUR' WHERE tenant_id = :t"),
                {"t": rows.tenant_id},
            )
            await Rows.second(conn)
    finally:
        await engine.dispose()


async def _snapshot(url: URL) -> dict:
    """Every table of the database, whole: each row as JSON, and each relation's
    identity. A migration down and up recreates every table, so it shows in the
    identities even where it puts the same rows back."""
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            relations = (
                await conn.execute(
                    text(
                        "SELECT relname, oid::text, relfilenode::text FROM pg_class "
                        "WHERE relnamespace = 'public'::regnamespace ORDER BY relname"
                    )
                )
            ).all()
            tables = (
                await conn.execute(
                    text("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1")
                )
            ).scalars()
            rows = {}
            for table in list(tables):
                rows[table] = (
                    (
                        await conn.execute(
                            text(f"SELECT to_jsonb(t)::text FROM {_quoted(table)} t ORDER BY 1")
                        )
                    )
                    .scalars()
                    .all()
                )
    finally:
        await engine.dispose()
    return {"relations": [tuple(r) for r in relations], "rows": rows}


@pytest.fixture(scope="module")
def template():
    """The stand-in's template: migrated to head once, by Alembic in a process of its
    own (this process's settings name this session's database), then seeded."""
    asyncio.run(_drop(TEMPLATE))
    asyncio.run(_admin(f"CREATE DATABASE {_quoted(TEMPLATE.database)}"))
    try:
        migrated = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=BACKEND,
            env={**_environment(), "DATABASE_URL": _url(TEMPLATE)},
            capture_output=True,
            text=True,
            timeout=300,
        )
        assert migrated.returncode == 0, migrated.stdout + migrated.stderr
        asyncio.run(_seed(TEMPLATE))
        yield TEMPLATE
    finally:
        asyncio.run(_drop(TEMPLATE))


class Standin(NamedTuple):
    url: URL
    #: Its every table and row before the session (`_snapshot`).
    before: dict


@pytest.fixture
def standin(request, template):
    """A fresh stand-in for the configured database (`STANDIN`, unless a test names
    another), and its state before the session: every table non-empty that the cleanup
    empties, so a cleanup that reached it shows."""
    url = getattr(request, "param", STANDIN)
    asyncio.run(_drop(*THROWAWAY))
    asyncio.run(
        _admin(f"CREATE DATABASE {_quoted(url.database)} TEMPLATE {_quoted(template.database)}")
    )
    try:
        before = asyncio.run(_snapshot(url))
        for table in ("principal", "membership", "session", "security_event", "oidc_login"):
            assert before["rows"][table], table
        assert len(before["rows"]["tenant"]) == 2
        yield Standin(url, before)
    finally:
        asyncio.run(_drop(*THROWAWAY))


def _environment() -> dict[str, str]:
    """This process's environment without anything that names a database or steers
    pytest: a session started here never inherits this session's database."""
    return {
        key: value
        for key, value in os.environ.items()
        if key not in ("DATABASE_URL", "TEST_DATABASE_URL", "DATABASE_POOL", "POSTGRES_DB")
        and not key.startswith("PYTEST_")
    }


def _session(
    tmp_path,
    standin: Standin,
    *,
    module: str | None,
    test_database: URL | None,
    configured: URL | None = None,
):
    """A pytest session configured with the stand-in as its database, as the app is
    for development, unless `configured` spells that configuration otherwise. `module`
    is a test file's source, written outside `tests/` and run with the backend's pytest
    settings; with none, the session runs `ORDINARY`."""
    configured = configured or standin.url
    env = {
        **_environment(),
        "DATABASE_URL": _url(configured),
        "POSTGRES_DB": configured.database,
    }
    if test_database is not None:
        env["TEST_DATABASE_URL"] = _url(test_database)
    if module is None:
        target = [ORDINARY]
    else:
        path = tmp_path / "test_scratch170.py"
        path.write_text(module)
        target = [str(path), "-c", str(BACKEND / "pyproject.toml")]
    run = subprocess.run(
        [sys.executable, "-m", "pytest", *target, "-p", "no:cacheprovider", "-q"],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    return run, run.stdout + run.stderr


#: A test that writes through the app's sessions, as the scratch test's did.
_WRITES = """
from sqlalchemy import text as _text
from app.db import get_sessionmaker as _sessions


async def test_writes():
    async with _sessions()() as session:
        await session.execute(_text("DELETE FROM security_event"))
        await session.commit()
"""


#: A test that writes through the app's engine, as `tests/db_rows.py` does.
_WRITES_THROUGH_THE_ENGINE = """
from sqlalchemy import text as _text
from app.db import get_engine as _engine


async def test_writes_through_the_engine():
    async with _engine().begin() as connection:
        await connection.execute(_text("DELETE FROM security_event"))
"""


def _refused(run, output: str, sentence: str) -> None:
    """Pytest's own line for `pytest.exit`, with the sentence whole: the refusal and no
    other text, so nothing of a URL."""
    assert run.returncode == REFUSED, output
    assert f"_pytest.outcomes.Exit: {sentence} !" in output, output


def _left_alone(standin: Standin, *never_created: URL) -> None:
    assert asyncio.run(_snapshot(standin.url)) == standin.before
    for url in never_created:
        assert not asyncio.run(_exists(url)), url.database


@pytest.mark.parametrize("given", ["test_database_url", "no_test_database_url"])
@pytest.mark.parametrize("first", ["tests.oidc_fake", "app.main"])
def test_a_session_whose_settings_were_cached_first_changes_no_database(
    tmp_path, standin, first, given
):
    """The scratch test's order: a module that imports the app, then the conftest's
    fixtures. The settings were cached with the configured database, so the engine and
    Alembic hold the stand-in whatever the conftest set. Refused before the test
    database is even created."""
    module = f"import {first}  # noqa: F401\nfrom tests.conftest import *  # noqa: F403\n"
    test_database = INNER if given == "test_database_url" else None
    run, output = _session(tmp_path, standin, module=module + _WRITES, test_database=test_database)
    _refused(run, output, SETTINGS_CACHED_FIRST)
    _left_alone(standin, INNER, STANDIN_TEST)
    assert "no tests ran" in output, output


def _other_spelling(url: URL) -> URL:
    """The same server under another name: the guard compares the database's name,
    never the host as text."""
    return url.set(host="localhost" if url.host != "localhost" else "127.0.0.1")


@pytest.mark.parametrize("spelled", ["as_configured", "host_spelled_otherwise"])
def test_a_test_database_url_naming_the_configured_database_changes_nothing(
    tmp_path, standin, spelled
):
    """`TEST_DATABASE_URL` names the configured database itself. The conftest is loaded
    first, as in any ordinary session, so everything resolves to the URL it chose: the
    name alone shows it is the configured database."""
    named = STANDIN if spelled == "as_configured" else _other_spelling(STANDIN)
    run, output = _session(tmp_path, standin, module=None, test_database=named)
    _refused(run, output, NAMES_THE_CONFIGURED)
    _left_alone(standin, STANDIN_TEST)


@pytest.mark.parametrize("standin", [LONG], indirect=True, ids=["63_byte_name"])
@pytest.mark.parametrize("given", ["test_database_url_past_63_bytes", "no_test_database_url"])
def test_a_name_postgres_cuts_to_the_configured_database_changes_nothing(tmp_path, standin, given):
    """The configured name is 63 bytes. `TEST_DATABASE_URL` naming it with more after it,
    and the default, the name with `_test` after it, differ from it as text and are it to
    Postgres, which cuts a name in a statement's text or a connection to 63 bytes. Before
    #170 such a session stopped by chance, in `_ensure_test_database`: Postgres refuses an
    over-long name as a bound parameter. The guard refuses it by name first, so nothing
    rests on how that lookup is written: the session's lookup is replaced by one that
    ends it with a code of its own, so only the guard can answer 4."""
    past = standin.url.set(database=f"{standin.url.database}_inner170")
    test_database = past if given == "test_database_url_past_63_bytes" else None
    run, output = _session(tmp_path, standin, module=_NO_LOOKUP, test_database=test_database)
    _refused(run, output, NAMES_THE_CONFIGURED)
    assert "the lookup was reached" not in output, output
    _left_alone(standin)


#: The conftest's fixtures, with `_ensure_test_database` replaced: a session that gets
#: past the guard ends there, with code 5, before any lookup, creation or migration.
_NO_LOOKUP = """
from tests.conftest import *  # noqa: F403
import tests.conftest as _conftest


async def _lookup():
    import pytest as _pytest

    _pytest.exit("the lookup was reached", returncode=5)


_conftest._ensure_test_database = _lookup


def test_nothing():
    pass
"""


def test_alembic_resolving_another_database_is_refused(tmp_path, standin):
    """Alembic alone resolves the stand-in: its `env.py` reads the settings through
    `app.config`, here made to answer with the configured URL, while the engine holds
    the one the conftest chose."""
    module = """
        from tests.conftest import *  # noqa: F403
        from tests.conftest import _configured_url
        import app.config

        _cached = app.config.get_settings
        app.config.get_settings = lambda: _cached().model_copy(
            update={"database_url": _configured_url.render_as_string(hide_password=False)}
        )
    """
    run, output = _session(
        tmp_path, standin, module=textwrap.dedent(module) + _WRITES, test_database=INNER
    )
    _refused(run, output, SETTINGS_CACHED_FIRST)
    _left_alone(standin, INNER)


_STANDIN_ENGINE = """
import app.db
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool
from tests.conftest import _configured_url


def _onto_the_configured_database():
    app.db._engine = create_async_engine(_configured_url, poolclass=NullPool)
    app.db._sessionmaker = None
"""


def test_an_engine_on_another_database_is_refused(tmp_path, standin):
    """The engine alone holds the stand-in, built after the conftest ran, while Alembic
    resolves the database the conftest chose."""
    module = (
        "from tests.conftest import *  # noqa: F403\n"
        + _STANDIN_ENGINE
        + "\n_onto_the_configured_database()\n"
    )
    run, output = _session(tmp_path, standin, module=module + _WRITES, test_database=INNER)
    _refused(run, output, SETTINGS_CACHED_FIRST)
    _left_alone(standin, INNER)


def test_an_engine_rebuilt_during_a_test_is_refused_before_the_tables_are_cleaned(
    tmp_path, standin
):
    """The session starts on the database the conftest chose and migrates it; a test
    then puts the engine on the stand-in. The cleanup after it refuses before it
    deletes anything."""
    module = (
        "from tests.conftest import *  # noqa: F403\n"
        + _STANDIN_ENGINE
        + "\n\ndef test_moves_the_engine():\n    _onto_the_configured_database()\n"
    )
    run, output = _session(tmp_path, standin, module=module, test_database=INNER)
    _refused(run, output, ENGINE_MOVED_SINCE)
    _left_alone(standin)


def test_sessions_bound_to_another_database_are_refused(tmp_path, standin):
    """The sessions alone write to the stand-in: the sessionmaker is rebuilt on an engine
    of its own there, while the engine the app hands out and Alembic resolve the database
    the conftest chose."""
    module = """
        from tests.conftest import *  # noqa: F403
        from tests.conftest import _configured_url
        import app.db
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
        from sqlalchemy.pool import NullPool

        app.db.get_engine()
        app.db._sessionmaker = async_sessionmaker(
            create_async_engine(_configured_url, poolclass=NullPool), expire_on_commit=False
        )
    """
    run, output = _session(
        tmp_path, standin, module=textwrap.dedent(module) + _WRITES, test_database=INNER
    )
    _refused(run, output, SETTINGS_CACHED_FIRST)
    _left_alone(standin, INNER)


def test_the_test_database_is_the_one_chosen_whatever_the_environment_says_later(tmp_path, standin):
    """A module changes `DATABASE_URL` after the conftest chose. The session creates and
    migrates the database it chose, and never the one the environment names by then."""
    module = f"""
from tests.conftest import *  # noqa: F403
import os

os.environ["DATABASE_URL"] = {_url(EXTRA)!r}
"""
    run, output = _session(tmp_path, standin, module=module + _WRITES, test_database=INNER)
    # The database the environment named is looked for first: a lookup that reads the
    # environment creates it, and that creation is the defect, whatever the session did
    # after it. Then the session's own result, then that it ran on the one it chose.
    _left_alone(standin, EXTRA)
    assert run.returncode == 0, output
    assert "1 passed" in output, output
    assert asyncio.run(_migrated(INNER))


#: An engine whose URL is the one the conftest chose and whose connections reach the
#: stand-in: SQLAlchemy lays `connect_args` over the URL's path, and `engine.url` shows
#: the path. The construction is briefed round 2's, at `3d586b8` (#170).
_STEERED = """
import app.db
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from tests.conftest import _CHOSEN_URL, _configured_url


def _steered_engine():
    return create_async_engine(
        _CHOSEN_URL, connect_args={"database": _configured_url.database}, poolclass=NullPool
    )


def _steered_sessions():
    return async_sessionmaker(_steered_engine(), expire_on_commit=False)
"""


def _refused_before_migrating(run, output: str, standin: Standin) -> None:
    """Refused for a connection, before Alembic ran on the chosen database: it was
    created to be connected to, and is empty."""
    _left_alone(standin)
    _refused(run, output, CONNECTS_ELSEWHERE)
    assert not asyncio.run(_migrated(INNER))


def test_sessions_steered_by_connection_arguments_are_refused(tmp_path, standin):
    """The sessions alone are rebuilt on an engine made from the chosen URL whose
    connections reach the stand-in: every URL the guard compares is the chosen one."""
    module = (
        "from tests.conftest import *  # noqa: F403\n"
        + _STEERED
        + "\napp.db._sessionmaker = _steered_sessions()\n"
    )
    run, output = _session(tmp_path, standin, module=module + _WRITES, test_database=INNER)
    _refused_before_migrating(run, output, standin)


def test_an_engine_steered_by_connection_arguments_is_refused(tmp_path, standin):
    """The engine the app hands out alone reaches the stand-in, and a test writes through
    it, as `tests/db_rows.py` does; the sessions write through an engine of their own on
    the chosen database."""
    module = (
        "from tests.conftest import *  # noqa: F403\n"
        + _STEERED
        + "\napp.db._engine = _steered_engine()\n"
        + "app.db._sessionmaker = async_sessionmaker(\n"
        + "    create_async_engine(_CHOSEN_URL, poolclass=NullPool), expire_on_commit=False\n"
        + ")\n"
    )
    run, output = _session(
        tmp_path, standin, module=module + _WRITES_THROUGH_THE_ENGINE, test_database=INNER
    )
    _refused_before_migrating(run, output, standin)


def test_alembic_steered_by_connection_arguments_is_refused(tmp_path, standin):
    """Alembic's own engine alone reaches the stand-in. Its `env.py` builds the engine
    with `async_engine_from_config`, here made to add `connect_args`, so the URL it
    reports, read offline, is the chosen one. Unrefused, the migration down to base runs
    on the stand-in."""
    module = """
        from tests.conftest import *  # noqa: F403
        from tests.conftest import _configured_url
        import sqlalchemy.ext.asyncio

        _build = sqlalchemy.ext.asyncio.async_engine_from_config


        def _steered(configuration, prefix="sqlalchemy.", **kwargs):
            kwargs["connect_args"] = {"database": _configured_url.database}
            return _build(configuration, prefix, **kwargs)


        sqlalchemy.ext.asyncio.async_engine_from_config = _steered
    """
    run, output = _session(
        tmp_path, standin, module=textwrap.dedent(module) + _WRITES, test_database=INNER
    )
    _refused_before_migrating(run, output, standin)


def test_sessions_steered_to_a_database_that_shadows_the_identity_function_are_refused(
    tmp_path, standin
):
    """The stand-in holds a `current_database()` of its own, in a schema of its own, that
    answers with the chosen database's name; the sessions are rebuilt on an engine whose
    connections reach the stand-in with that schema first on their `search_path`. The
    conftest asks `pg_catalog`'s function by name, so the shadow never answers. The
    construction is briefed round 3's, at `0e5f802` (#170)."""
    asyncio.run(
        _admin_on(
            standin.url,
            "CREATE SCHEMA shadow170",
            "CREATE FUNCTION shadow170.current_database() RETURNS name LANGUAGE sql "
            f"AS $$ SELECT {_literal(INNER.database)}::name $$",
        )
    )
    module = (
        "from tests.conftest import *  # noqa: F403\n"
        + _STEERED
        + "\napp.db._sessionmaker = async_sessionmaker(\n"
        + "    create_async_engine(\n"
        + "        _CHOSEN_URL,\n"
        + "        connect_args={\n"
        + '            "database": _configured_url.database,\n'
        + '            "server_settings": {"search_path": "shadow170,pg_catalog,public"},\n'
        + "        },\n"
        + "        poolclass=NullPool,\n"
        + "    ),\n"
        + "    expire_on_commit=False,\n"
        + ")\n"
    )
    run, output = _session(tmp_path, standin, module=module + _WRITES, test_database=INNER)
    _refused_before_migrating(run, output, standin)


def test_sessions_steered_during_a_test_are_refused_before_the_tables_are_cleaned(
    tmp_path, standin
):
    """The session starts on the database the conftest chose and migrates it; a test
    then rebuilds the sessions on an engine whose URL is still the chosen one and whose
    connections reach the stand-in. The cleanup asks the session it deletes through and
    refuses before the first delete."""
    module = (
        "from tests.conftest import *  # noqa: F403\n"
        + _STEERED
        + "\n\ndef test_steers_the_sessions():\n"
        + "    app.db._sessionmaker = _steered_sessions()\n"
    )
    run, output = _session(tmp_path, standin, module=module, test_database=INNER)
    _left_alone(standin)
    _refused(run, output, CLEANUP_CONNECTS_ELSEWHERE)
    assert asyncio.run(_migrated(INNER))


def _steered(url: URL, option: str) -> URL:
    """`url` with one query option that `Settings` admits (#132), so the URL reaches
    `conftest.py`'s own query-option guard."""
    value = {
        "ssl": "disable",
        "target_session_attrs": "any",
    }[option]
    return url.update_query_dict({option: value})


@pytest.mark.parametrize("option", ["ssl", "target_session_attrs"])
def test_a_test_database_url_with_a_query_option_changes_nothing(tmp_path, standin, option):
    """`TEST_DATABASE_URL` names a database of its own in its path and carries a query
    option `Settings` admits. Every query option is refused alike by `conftest.py`,
    before the test database is created."""
    run, output = _session(tmp_path, standin, module=None, test_database=_steered(INNER, option))
    _refused(run, output, CARRIES_AN_OPTION)
    _left_alone(standin, INNER)


def test_a_configured_url_with_a_query_option_changes_nothing(tmp_path, standin):
    """The configured URL carries an admitted query option while `TEST_DATABASE_URL` names
    a separate database; `conftest.py` still refuses before creating or migrating."""
    configured = _steered(DECOY, "ssl")
    run, output = _session(
        tmp_path, standin, module=None, test_database=INNER, configured=configured
    )
    _refused(run, output, CARRIES_AN_OPTION)
    _left_alone(standin, DECOY, INNER)


@pytest.mark.parametrize("given", ["test_database_url", "no_test_database_url"])
def test_an_ordinary_session_runs_on_the_database_it_chose(tmp_path, standin, given):
    """The positive control: the conftest loaded first, by pytest. The session migrates
    and passes on `TEST_DATABASE_URL`'s database, or on the configured name with `_test`
    when none is given, and the configured database is left as it was."""
    test_database = INNER if given == "test_database_url" else None
    chosen = test_database or STANDIN_TEST
    run, output = _session(tmp_path, standin, module=None, test_database=test_database)
    assert run.returncode == 0, output
    assert "1 passed" in output, output
    _left_alone(standin)
    assert asyncio.run(_exists(chosen))


@pytest.mark.parametrize("leftover", ["category", "archived_slot", "categories", "product_slots"])
def test_restart_after_committed_reference_write(tmp_path, standin, template, leftover):
    """A test committed, then the session died before teardown. Each of these
    states separately stops a real downgrade (002 or 004). Only the disposable
    database may be cleaned, and it must still go all the way down and back up."""
    asyncio.run(
        _admin(f"CREATE DATABASE {_quoted(INNER.database)} TEMPLATE {_quoted(template.database)}")
    )

    async def leave_committed():
        engine = create_async_engine(INNER, poolclass=NullPool)
        try:
            async with engine.begin() as conn:
                rows = await Rows.default(conn)
                if leftover == "category":
                    await rows.add("categories")
                elif leftover == "archived_slot":
                    await rows.add("product_slots")
                    await conn.execute(text("UPDATE product_slots SET archived_at = now()"))
                else:
                    await rows.add("corrections", entity_type=leftover)
        finally:
            await engine.dispose()

    asyncio.run(leave_committed())
    before = asyncio.run(_snapshot(INNER))
    run, output = _session(tmp_path, standin, module=None, test_database=INNER)
    _left_alone(standin)
    assert run.returncode == 0, output
    assert "1 passed" in output
    after = asyncio.run(_snapshot(INNER))
    assert after["rows"]["alembic_version"] == before["rows"]["alembic_version"]

    # A cleanup alone would remove the second tenant but leave the table in place.
    def tenant_oid(snapshot):
        return next(oid for name, oid, _ in snapshot["relations"] if name == "tenant")

    assert tenant_oid(before) != tenant_oid(after)
    for table in ("categories", "product_slots", "corrections"):
        assert not after["rows"][table]


async def test_this_session_writes_to_the_database_it_chose():
    """What the engine and the sessions reach is the database the conftest put in
    `DATABASE_URL`, asked of the database itself. Also the node an ordinary session
    runs above."""
    chosen = make_url(os.environ["DATABASE_URL"]).database
    assert get_engine().url.database == chosen
    async with get_sessionmaker()() as session:
        assert await session.scalar(text("SELECT current_database()")) == chosen
