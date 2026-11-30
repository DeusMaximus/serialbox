"""Revision 002 stops on rows it would have to guess about, going up and going down
(#38, #41).

`docs/schema.md` → *What revision 002 changes*: the revision converts no row. Where a
row would make it write a value no principal chose (rule 17) or drop one somebody set,
it stops before it writes anything. Going down it stops on any category at all, whether
or not its `asset_tags_in_use` is set, because revision 001's `tags_by_default` would
otherwise give each surviving category a value (#41, finding 3). It also stops on a
section that says whether it uses tags and on a tenant whose four tag settings are not
the defaults. An item of a new form and a role period of the new role are refused by
revision 001's own checks as the downgrade puts them back.

The suite's session start runs the whole revision down and up on an empty database
(`conftest.py`), which proves that nothing stops there. These tests run the
revision's own `upgrade()` and `downgrade()` on one connection, inside a transaction
that is always rolled back (`tests.db_rows.database`), so the schema every other test
sees is never moved: a stop is asserted by its own message, and a downgrade that
should go through is driven to the end and undone.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import pytest
from alembic.config import Config
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection

from tests.db_rows import CHECK, Rows, database

pytestmark = pytest.mark.anyio

_REVISION = ScriptDirectory.from_config(Config("alembic.ini")).get_revision("002").module

#: How each stop begins. The text after it is the revision's own, so a test names which
#: stop spoke and not merely that something refused.
_CATEGORY = "revision 002 stops: a category exists"
_SECTION = "revision 002 stops: a section says whether it uses asset tags"
_SETTINGS = "revision 002 stops: a tenant's settings for which kinds use asset tags"
_UPGRADE_CATEGORY = "revision 002 stops: categories holds rows"


async def _run(conn: AsyncConnection, step: Callable[[], None]) -> None:
    """Run one of the revision's functions on this connection, in its transaction."""

    def go(sync_conn) -> None:
        with Operations.context(MigrationContext.configure(sync_conn)):
            step()

    await conn.run_sync(go)


async def _columns(conn: AsyncConnection, table: str) -> set[str]:
    found = await conn.execute(
        text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = :t"
        ),
        {"t": table},
    )
    return set(found.scalars())


async def _stops(conn: AsyncConnection, step: Callable[[], None], expected: str) -> None:
    """The step stops with `expected`, and has changed no column first."""
    before = await _columns(conn, "categories"), await _columns(conn, "tenant_settings")
    with pytest.raises(RuntimeError) as stopped:
        await _run(conn, step)
    assert str(stopped.value).startswith(expected), str(stopped.value)
    assert (await _columns(conn, "categories"), await _columns(conn, "tenant_settings")) == before


# --- going down ----------------------------------------------------------------------


async def _category_null(rows: Rows) -> None:
    await rows.add("categories")


async def _category_true(rows: Rows) -> None:
    await rows.add("categories", asset_tags_in_use=True)


async def _category_false(rows: Rows) -> None:
    await rows.add("categories", asset_tags_in_use=False)


async def _category_of_a_second_tenant(rows: Rows) -> None:
    await (await Rows.second(rows.conn)).add("categories")


async def _category_in_a_new_section(rows: Rows) -> None:
    section = await rows.add("sections")
    await rows.add("categories", section_id=section["id"])


async def _section_true(rows: Rows) -> None:
    await rows.add("sections", asset_tags_in_use=True)


async def _seeded_section_false(rows: Rows) -> None:
    await rows.conn.execute(
        text("UPDATE sections SET asset_tags_in_use = false WHERE key = 'devices'")
    )


def _setting(column: str, value: bool) -> Callable[[Rows], Awaitable[None]]:
    async def write(rows: Rows) -> None:
        await rows.conn.execute(
            text(f"UPDATE tenant_settings SET {column} = :v WHERE tenant_id = :t"),
            {"v": value, "t": rows.tenant_id},
        )

    return write


_DOWNGRADE_STOPS = {
    # Finding 3 of #41: a category stops it whatever it says, null included.
    "a category with asset_tags_in_use null": (_category_null, _CATEGORY),
    "a category with asset_tags_in_use true": (_category_true, _CATEGORY),
    "a category with asset_tags_in_use false": (_category_false, _CATEGORY),
    "a category of a second tenant only": (_category_of_a_second_tenant, _CATEGORY),
    "a category in a section that leaves tags to the form": (
        _category_in_a_new_section,
        _CATEGORY,
    ),
    "a section with asset_tags_in_use true": (_section_true, _SECTION),
    "the seeded section with asset_tags_in_use false": (_seeded_section_false, _SECTION),
    "asset_tags_systems off": (_setting("asset_tags_systems", False), _SETTINGS),
    "asset_tags_parts on": (_setting("asset_tags_parts", True), _SETTINGS),
    "asset_tags_accessories on": (_setting("asset_tags_accessories", True), _SETTINGS),
    "asset_tags_expansions on": (_setting("asset_tags_expansions", True), _SETTINGS),
}


@pytest.mark.parametrize("case", list(_DOWNGRADE_STOPS))
async def test_the_downgrade_stops_before_it_writes(case):
    write, expected = _DOWNGRADE_STOPS[case]
    async with database() as conn:
        rows = await Rows.default(conn)
        await write(rows)
        await _stops(conn, _REVISION.downgrade, expected)


@pytest.mark.parametrize(
    ("form", "role"),
    [("accessory", None), ("expansion", None), ("device", "smartphone")],
)
async def test_the_downgrade_is_refused_by_revision_001s_checks(form, role):
    """An item of a new form, and a role period of the new role, are refused by the
    vocabulary check the downgrade puts back, not dropped unseen."""
    async with database() as conn:
        rows = await Rows.default(conn)
        item = await rows.add("items", form=form)
        if role is not None:
            await rows.add("role_periods", item_id=item["id"], role=role)
        with pytest.raises(DBAPIError) as refused:
            await _run(conn, _REVISION.downgrade)
        cause = refused.value.orig.__cause__
        assert cause.sqlstate == CHECK
        check = "ck_items_form" if role is None else "ck_role_periods_role"
        assert cause.constraint_name == check


async def test_the_downgrade_goes_through_with_compatible_rows_and_no_category():
    """The control: the default tenant's seeds, a second tenant's, and rows of revision
    001's forms and roles, open and closed, take the downgrade to the end. So each stop
    above spoke for its own row, and the null case was not stopped by something else."""
    async with database() as conn:
        rows = await Rows.default(conn)
        await Rows.second(conn)
        system = await rows.add("items", form="device")
        await rows.add("items", form="assembly")
        await rows.add("installations", parent_item_id=system["id"])
        await rows.add("role_periods", item_id=system["id"], role="server")
        await rows.add("sections")  # asset_tags_in_use left null

        await _run(conn, _REVISION.downgrade)

        categories = await _columns(conn, "categories")
        assert "tags_by_default" in categories
        assert "asset_tags_in_use" not in categories
        assert not {c for c in await _columns(conn, "tenant_settings") if "asset_tags" in c}


# --- going up ------------------------------------------------------------------------


async def test_the_upgrade_stops_on_a_category():
    """Revision 001's `tags_by_default` is not carried into `asset_tags_in_use`: the
    upgrade stops on any category rather than decide what each row meant. Driven from
    revision 001's shape, reached by the downgrade inside the same transaction."""
    async with database() as conn:
        rows = await Rows.default(conn)
        await _run(conn, _REVISION.downgrade)
        await rows.add("categories", tags_by_default=True)
        await _stops(conn, _REVISION.upgrade, _UPGRADE_CATEGORY)


async def test_the_upgrade_goes_through_with_no_category():
    async with database() as conn:
        await _run(conn, _REVISION.downgrade)
        await _run(conn, _REVISION.upgrade)
        assert "asset_tags_in_use" in await _columns(conn, "categories")
