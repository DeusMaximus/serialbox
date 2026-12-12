"""The first-claim e2e spec's own database is never the configured one (#176).

`frontend/e2e/first-claim.spec.ts` runs `scripts/first_claim_database.py` to drop,
create and later drop a database of its own, named after the configured database with
`_first_claim` after it. Postgres reads a name by its first 63 bytes, so before #176 a
configured name of 63 bytes made that name the configured database, and the helper
dropped it. These tests hold the helper to:

- a name that fits is the configured name with `_first_claim` after it, as before;
- a name that would not fit is cut to leave room for `_first_claim_` and a digest of the
  configured name as Postgres reads it, and Postgres keeps it whole and reads it apart
  from the configured name (asked of Postgres itself, multibyte names included);
- run as the spec runs it, against a configured database of 63 bytes and one spelled
  past them, the helper leaves that database's OID and rows as they were and gives the
  spec a database of its own;
- a configured URL that names no database or carries a query option, and a name that
  would read as the configured database's, are refused in a fixed sentence before
  anything is dropped, created or read.

The configured database is a **stand-in**: a throwaway made here, named by a digest of
this session's own database, so two lanes on one server never share one, and dropped
after its test. No test here names or touches the database the developer's settings
configure.
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import NullPool, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import create_async_engine

from tests.conftest import as_postgres_reads as conftest_reads

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "first_claim_database.py"

# The helper's refusals, as literals: a test never takes its expectation from the code
# under test.
NAMES_THE_CONFIGURED = (
    "Refused before dropping or creating anything: the first-claim spec's database would "
    "be the database the app's settings configure, as Postgres reads a name, by its first "
    "63 bytes. Give the configured database a name of its own (#176)."
)
URL_UNUSABLE = (
    "Refused before dropping or creating anything: the configured database URL "
    "(DATABASE_URL, or the one the POSTGRES_* values assemble) names no database or "
    "carries a query option, which can steer a connection to a database other than the "
    "one its path names. Give it a database name and no query option (#176)."
)
REFUSED = 2

#: This session's own database, as the conftest chose it.
_OURS = make_url(os.environ["DATABASE_URL"])
_DIGEST = hashlib.sha256(_OURS.database.encode()).hexdigest()[:12]
#: Every throwaway here starts with one of these, so cleanup finds whatever a run left.
_PREFIXES = (f"standin176_{_DIGEST}", f"decoy176_{_DIGEST}")
#: A configured database with a short name: the spec's is that name, `_first_claim`.
SHORT = _OURS.set(database=f"standin176_{_DIGEST}_short")
#: A configured database whose name is 63 bytes, all Postgres keeps.
LONG = _OURS.set(database=f"standin176_{_DIGEST}_long_".ljust(63, "x"))
#: The path of a configured URL whose query sends its connections to `SHORT`.
DECOY = _OURS.set(database=f"decoy176_{_DIGEST}")
assert len(LONG.database.encode()) == 63
assert len(SHORT.database.encode()) + len(b"_first_claim") <= 63
assert _OURS.database not in (SHORT.database, LONG.database, DECOY.database)


def _helper():
    """The helper as a module, loaded from its file as the spec runs it."""
    spec = importlib.util.spec_from_file_location("first_claim_database", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _maintenance():
    return create_async_engine(
        _OURS.set(database="postgres"), isolation_level="AUTOCOMMIT", poolclass=NullPool
    )


async def _oid(name: str) -> int | None:
    engine = _maintenance()
    try:
        async with engine.connect() as conn:
            return await conn.scalar(
                text("SELECT oid FROM pg_database WHERE datname = :name"), {"name": name}
            )
    finally:
        await engine.dispose()


async def _drop_throwaways() -> None:
    engine = _maintenance()
    try:
        async with engine.connect() as conn:
            names = (await conn.execute(text("SELECT datname FROM pg_database"))).scalars()
            for name in [n for n in names if n.startswith(_PREFIXES)]:
                await conn.exec_driver_sql(f"DROP DATABASE IF EXISTS {_quoted(name)} WITH (FORCE)")
    finally:
        await engine.dispose()


async def _tables(url: URL) -> dict[str, list[str]]:
    """Every table in `public` and its rows, as text, in order."""
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            names = (
                await conn.execute(
                    text(
                        "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                        "ORDER BY tablename"
                    )
                )
            ).scalars()
            tables = {}
            for name in list(names):
                rows = await conn.execute(text(f"SELECT t::text FROM {_quoted(name)} t"))
                tables[name] = sorted(rows.scalars())
            return tables
    finally:
        await engine.dispose()


async def _standin(url: URL) -> tuple[int, dict[str, list[str]]]:
    """A configured database made for one test, with rows a drop would take, and what
    it holds: its OID and every row."""
    engine = _maintenance()
    try:
        async with engine.connect() as conn:
            await conn.exec_driver_sql(f"CREATE DATABASE {_quoted(url.database)}")
    finally:
        await engine.dispose()
    engine = create_async_engine(url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            await conn.exec_driver_sql("CREATE TABLE marker176 (note text)")
            await conn.exec_driver_sql(
                "INSERT INTO marker176 VALUES ('the configured database'), ('#176')"
            )
    finally:
        await engine.dispose()
    return await _held(url)


async def _held(url: URL) -> tuple[int | None, dict[str, list[str]]]:
    return await _oid(url.database), await _tables(url)


@pytest.fixture
def throwaways():
    asyncio.run(_drop_throwaways())
    yield
    asyncio.run(_drop_throwaways())


def _run(configured: str, action: str) -> subprocess.CompletedProcess[str]:
    """The helper in a process of its own, as the spec runs it, configured with
    `DATABASE_URL`."""
    return subprocess.run(
        [sys.executable, str(SCRIPT.relative_to(ROOT)), action],
        cwd=ROOT,
        env={**os.environ, "DATABASE_URL": configured},
        capture_output=True,
        text=True,
        timeout=120,
    )


def _render(url: URL) -> str:
    return url.render_as_string(hide_password=False)


# --- The name, by itself.


@pytest.mark.parametrize(
    ("configured", "own"),
    [
        ("serialbox", "serialbox_first_claim"),
        ("serialbox_e2e_176", "serialbox_e2e_176_first_claim"),
        ("b" * 51, "b" * 51 + "_first_claim"),
        ("ü" * 25, "ü" * 25 + "_first_claim"),
    ],
    ids=["default", "lane", "51_bytes", "50_bytes_of_two_byte_characters"],
)
def test_a_name_that_fits_is_the_configured_name_with_first_claim_after_it(configured, own):
    assert _helper().own_name(configured) == own


@pytest.mark.parametrize(
    ("configured", "own"),
    [
        ("a" * 52, "a" * 38 + "_first_claim_6c1b3dc7a706"),
        ("a" * 63, "a" * 38 + "_first_claim_7d3e74a05d7d"),
        # Postgres reads it as the 63-byte name: the same database, the same name.
        ("a" * 70, "a" * 38 + "_first_claim_7d3e74a05d7d"),
    ],
    ids=["52_bytes", "63_bytes", "70_bytes"],
)
def test_a_name_too_long_for_first_claim_is_cut_and_ends_with_a_digest(configured, own):
    assert _helper().own_name(configured) == own


def test_names_postgres_reads_apart_past_the_cut_get_databases_apart():
    helper = _helper()
    first, second = "a" * 50 + "x" * 13, "a" * 50 + "y" * 13
    assert helper.own_name(first) != helper.own_name(second)


#: Configured names around the bound, in one- and two-byte characters, where the cut
#: falls inside a character.
_NAMES = [
    "serialbox",
    "b" * 51,
    "b" * 52,
    "a" * 63,
    "a" * 70,
    "ü" * 25,
    "ü" * 26,
    "é" * 31 + "a",
    "a" + "é" * 31,
    "é" * 40,
    LONG.database,
]


#: A name as Postgres reads one: sent as text and cast, as the server casts a name it is
#: given (`text_name`, which cuts at a character's boundary). A parameter typed `name`
#: would be refused past 63 bytes instead of cut.
_AS_NAME = "SELECT CAST(CAST(:value AS text) AS name)::text"


async def test_postgres_keeps_every_name_whole_and_reads_it_apart_from_the_configured():
    """Asked of Postgres, which reads a name by casting it to its `name` type: the spec's
    name is kept whole, so the name the helper compares is the name it drops, and it is
    not the configured name as Postgres reads that. The helper's reading and the
    conftest's agree with Postgres's."""
    helper = _helper()
    engine = create_async_engine(_OURS, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            for configured in _NAMES:
                own = helper.own_name(configured)
                read = {
                    key: await conn.scalar(text(_AS_NAME), {"value": v})
                    for key, v in (("own", own), ("configured", configured))
                }
                assert read["own"] == own, configured
                assert read["own"] != read["configured"], configured
                assert helper.as_postgres_reads(configured) == read["configured"], configured
                assert conftest_reads(configured) == read["configured"], configured
    finally:
        await engine.dispose()


# --- The helper, run as the spec runs it, against a stand-in for the configured database.


@pytest.mark.parametrize(
    "spelled",
    [LONG.database, LONG.database + "_past"],
    ids=["63_bytes", "past_63_bytes"],
)
def test_a_configured_name_of_63_bytes_keeps_its_database_and_the_spec_gets_its_own(
    throwaways, spelled
):
    before = asyncio.run(_standin(LONG))
    configured = _render(LONG.set(database=spelled))

    created = _run(configured, "create")
    assert (created.returncode, created.stderr) == (0, "")
    own = make_url(created.stdout.strip())
    assert asyncio.run(_held(LONG)) == before
    assert len(own.database.encode()) <= 63
    assert conftest_reads(own.database) != conftest_reads(LONG.database)
    first = asyncio.run(_held(own))
    assert first[0] is not None and first[0] != before[0]
    assert first[1] == {}

    # A second run drops the first's and creates it again, empty.
    again = _run(configured, "create")
    assert (again.returncode, again.stderr, make_url(again.stdout.strip())) == (0, "", own)
    second = asyncio.run(_held(own))
    assert second[0] is not None and second[0] != first[0]
    assert asyncio.run(_held(LONG)) == before

    dropped = _run(configured, "drop")
    assert (dropped.returncode, dropped.stdout, dropped.stderr) == (0, "", "")
    assert asyncio.run(_oid(own.database)) is None
    assert asyncio.run(_held(LONG)) == before


def test_a_short_configured_name_gives_the_spec_that_name_with_first_claim(throwaways):
    before = asyncio.run(_standin(SHORT))
    created = _run(_render(SHORT), "create")
    assert (created.returncode, created.stderr) == (0, "")
    own = make_url(created.stdout.strip())
    assert own == SHORT.set(database=f"standin176_{_DIGEST}_short_first_claim")
    assert asyncio.run(_oid(own.database)) is not None
    assert asyncio.run(_held(SHORT)) == before

    dropped = _run(_render(SHORT), "drop")
    assert dropped.returncode == 0
    assert asyncio.run(_oid(own.database)) is None
    assert asyncio.run(_held(SHORT)) == before


@pytest.mark.parametrize("action", ["create", "read", "drop"])
@pytest.mark.parametrize(
    "configured",
    [
        _render(DECOY.set(query={"database": SHORT.database})),
        _render(DECOY._replace(database=None)),
    ],
    ids=["query_option", "no_database"],
)
def test_a_configured_url_that_could_steer_elsewhere_is_refused_before_anything(
    throwaways, configured, action
):
    before = asyncio.run(_standin(SHORT))
    run = _run(configured, action)
    assert (run.returncode, run.stdout, run.stderr) == (REFUSED, "", URL_UNUSABLE + "\n")
    assert asyncio.run(_held(SHORT)) == before
    assert asyncio.run(_oid(f"{DECOY.database}_first_claim")) is None
    assert asyncio.run(_oid(f"{SHORT.database}_first_claim")) is None


# --- The refusal itself: a name the derivation could only give by a defect.


@pytest.mark.parametrize("action", ["create", "read", "drop"])
@pytest.mark.parametrize(
    ("configured", "derived"),
    [
        # The derivation before #176: `_first_claim` after a 63-byte name.
        (LONG, lambda name: name + "_first_claim"),
        (SHORT, lambda name: name),
        # Spelled otherwise past 63 bytes, read alike.
        (LONG, lambda name: name + "_other"),
    ],
    ids=["appended_past_63_bytes", "the_same_name", "another_suffix_past_63_bytes"],
)
def test_a_spec_database_that_reads_as_the_configured_is_refused_before_connecting(
    monkeypatch, capsys, configured, derived, action
):
    helper = _helper()

    def connects(*args, **kwargs):
        raise AssertionError("the helper connected to a database")

    monkeypatch.setattr(helper, "configured_url", lambda: configured)
    monkeypatch.setattr(helper, "own_name", derived)
    monkeypatch.setattr(helper, "create_async_engine", connects)
    assert helper.main([action]) == REFUSED
    assert capsys.readouterr() == (
        "",
        NAMES_THE_CONFIGURED + "\n",
    )
