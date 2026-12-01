"""What revision 001 seeds, and the defaults and combinations the rule map's "001"
column asks for that are not a single refusal (#4).

- The seed rows (`AGENTS.md` rule 17 declares them): the default tenant, the
  instance-settings singleton, the default tenant's settings row with the reference
  currency the environment gives, and its Devices section. No principal.
- That reference currency is read once (#19): no later revision rewrites a stored one.
- Rule 3: a drive that is failed, installed, and waiting on a claim is three ordinary
  rows, and is accepted.
- Rule 5: a recorded time is never null and defaults to the database clock.
- Rule 6: what nobody recorded is `unknown`, and no amount has a default.
- Rule 9: a calculated coverage end is the start plus the term at both ends of the
  start's range, and its precision is what those two results make it.
- Rule 12: an item has a section.
"""

from __future__ import annotations

from datetime import date, time

import pytest
from alembic.config import Config
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import text

from app.config import get_settings
from tests.db_rows import CHECK, NOT_NULL, Rows, database, refused

pytestmark = pytest.mark.anyio


async def _one(conn, sql: str, **params):
    return (await conn.execute(text(sql), params)).one()


async def test_the_default_tenant_has_its_settings_row_and_its_devices_section():
    async with database() as conn:
        assert (await _one(conn, "SELECT count(*) FROM tenant"))[0] == 1
        tenant_id = (await _one(conn, "SELECT id FROM tenant WHERE is_default"))[0]
        settings = (await conn.execute(text("SELECT * FROM tenant_settings"))).mappings().all()
        assert len(settings) == 1
        row = settings[0]
        assert row["tenant_id"] == tenant_id
        assert (row["formatting_locale"], row["time_zone"]) == ("en-AU", "UTC")
        assert row["reference_currency"] == get_settings().reference_currency
        assert (row["asset_tag_auto"], row["asset_tag_prefix"], row["asset_tag_digits"]) == (
            True,
            "",
            5,
        )
        assert (row["asset_tag_next"], row["digest_frequency"], row["digest_weekday"]) == (
            1,
            "weekly",
            1,
        )
        assert (row["digest_time"], row["coverage_window_days"]) == (time(8, 0), 90)
        # Which kinds use asset tags (#38): on for systems, off for the other three.
        assert (
            row["asset_tags_systems"],
            row["asset_tags_parts"],
            row["asset_tags_accessories"],
            row["asset_tags_expansions"],
        ) == (True, False, False, False)
        sections = (await conn.execute(text("SELECT * FROM sections"))).mappings().all()
        assert [
            (
                s["tenant_id"],
                s["key"],
                s["name"],
                s["system_features"],
                s["default_primary_assignee"],
            )
            for s in sections
        ] == [(tenant_id, "devices", "Devices", True, "person")]


def _later_revisions() -> list:
    """Every revision after 001, newest first: the ones an existing installation runs."""
    scripts = ScriptDirectory.from_config(Config("alembic.ini"))
    later = [r for r in scripts.walk_revisions("base", "heads") if r.revision != "001"]
    assert "002" in {r.revision for r in later}
    return later


async def _run(conn, step) -> None:
    def go(sync_conn) -> None:
        with Operations.context(MigrationContext.configure(sync_conn)):
            step()

    await conn.run_sync(go)


async def _currencies(conn) -> dict:
    found = await conn.execute(text("SELECT tenant_id, reference_currency FROM tenant_settings"))
    return dict(found.all())


@pytest.mark.parametrize(
    ("stored", "environment"),
    [
        ("EUR", None),  # REFERENCE_CURRENCY unset: the application's default
        ("EUR", "AUD"),  # set to that default
        ("EUR", "usd"),  # set to another currency, as an operator might type it
        ("AUD", "USD"),  # the row holds the default, and the setting differs
    ],
)
async def test_no_later_revision_rewrites_a_stored_reference_currency(
    monkeypatch, stored, environment
):
    """Revision 001 reads `REFERENCE_CURRENCY` once (#19): from then on the stored row is
    the setting. Every later revision, run down to 001's shape and up again with the
    setting changed, leaves each tenant's row as it was: the default tenant's, and a
    second tenant's that differs from it and from the setting. A row that holds the
    application's default is a choice like any other. The revisions run on one connection,
    in a transaction that is rolled back (`tests.db_rows.database`)."""
    later = _later_revisions()
    try:
        if environment is None:
            monkeypatch.delenv("REFERENCE_CURRENCY", raising=False)
        else:
            monkeypatch.setenv("REFERENCE_CURRENCY", environment)
        get_settings.cache_clear()
        assert get_settings().reference_currency != stored
        async with database() as conn:
            rows = await Rows.default(conn)
            second = await Rows.second(conn)
            for tenant, currency in ((rows.tenant_id, stored), (second.tenant_id, "JPY")):
                await conn.execute(
                    text("UPDATE tenant_settings SET reference_currency = :c WHERE tenant_id = :t"),
                    {"c": currency, "t": tenant},
                )
            expected = {rows.tenant_id: stored, second.tenant_id: "JPY"}

            for revision in later:
                await _run(conn, revision.module.downgrade)
            # The walk reached revision 001's shape: 002's tag settings are gone.
            assert "asset_tags_systems" not in await _columns(conn, "tenant_settings")
            assert await _currencies(conn) == expected
            for revision in reversed(later):
                await _run(conn, revision.module.upgrade)
            assert "asset_tags_systems" in await _columns(conn, "tenant_settings")
            assert await _currencies(conn) == expected
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


async def _columns(conn, table: str) -> set[str]:
    found = await conn.execute(
        text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = :t"
        ),
        {"t": table},
    )
    return set(found.scalars())


async def test_the_instance_settings_singleton_carries_the_backup_defaults():
    async with database() as conn:
        rows = (await conn.execute(text("SELECT * FROM instance_settings"))).mappings().all()
        assert len(rows) == 1
        row = rows[0]
        assert (row["id"], row["interface_language"], row["date_style"], row["hour_cycle"]) == (
            1,
            "en-AU",
            "locale",
            "locale",
        )
        assert (row["backup_frequency"], row["backup_time_utc"], row["backup_keep"]) == (
            "daily",
            time(3, 0),
            14,
        )


async def test_nothing_else_is_seeded():
    """Every other table starts empty: claiming creates the first principal, and no
    record of the inventory exists before someone writes one."""
    seeded = {"tenant", "tenant_settings", "sections", "instance_settings", "alembic_version"}
    async with database() as conn:
        tables = [
            r[0]
            for r in await conn.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
        ]
        for table in tables:
            if table in seeded:
                continue
            count = (await _one(conn, f"SELECT count(*) FROM {table}"))[0]
            assert count == 0, table


async def test_a_failed_drive_installed_and_awaiting_a_claim_is_three_ordinary_rows():
    """Rule 3: condition, placement and claim progress are independent."""
    async with database() as conn:
        rows = await Rows.default(conn)
        host = await rows.add("items", name="pve02", form="device")
        drive = await rows.add("items", form="part", condition="failed")
        await rows.add("installations", item_id=drive["id"], parent_item_id=host["id"])
        case = await rows.add("cases", item_id=drive["id"], system_item_id=host["id"])
        await rows.add("claims", case_id=case["id"], status="waiting_on_supplier")
        stored = await _one(
            conn, "SELECT condition, stage FROM items WHERE id = :id", id=drive["id"]
        )
        assert tuple(stored) == ("failed", "in_service")


async def test_what_nobody_recorded_is_unknown():
    """Rule 6: unknown is the default, never "working", "private" or "new"."""
    async with database() as conn:
        rows = await Rows.default(conn)
        item = await rows.add("items")
        acquisition = await rows.add("acquisitions")
        assert tuple(
            await _one(conn, "SELECT condition FROM items WHERE id = :id", id=item["id"])
        ) == ("unknown",)
        assert tuple(
            await _one(
                conn,
                "SELECT seller_type, condition, acquired_precision FROM acquisitions "
                "WHERE id = :id",
                id=acquisition["id"],
            )
        ) == ("unknown", "unknown", "unknown")


async def test_a_recorded_time_is_never_null_and_is_the_database_clock():
    """Rule 5: `recorded_at` defaults to now and cannot be null."""
    async with database() as conn:
        rows = await Rows.default(conn)
        for table in ("events", "case_entries", "corrections", "audit_log"):
            row = await rows.add(table)
            recorded = await _one(
                conn, f"SELECT recorded_at = now() FROM {table} WHERE id = :id", id=row["id"]
            )
            assert recorded[0] is True, table
            values = await rows.values(table, recorded_at=None)
            error = await refused(conn, *rows.sql(table, values))
            assert (error.sqlstate, error.column_name) == (NOT_NULL, "recorded_at"), table


async def test_a_calculated_end_across_a_short_month_is_exact_where_both_ends_meet():
    """Rule 9, the rule map's case: a start between 30 and 31 January with a one-month
    term ends on 29 February either way, so the end is exact; stored as approximate it is
    refused, because it no longer matches its inputs."""
    start = {
        "starts_precision": "approximate",
        "starts_on": date(2028, 1, 30),
        "starts_on_latest": date(2028, 1, 31),
        "duration_months": 1,
        "end_basis": "calculated",
    }
    async with database() as conn:
        rows = await Rows.default(conn)
        await rows.add(
            "coverages",
            **start,
            ends_precision="exact",
            ends_on=date(2028, 2, 29),
            ends_on_latest=date(2028, 2, 29),
        )
        values = await rows.values(
            "coverages",
            **start,
            ends_precision="approximate",
            ends_on=date(2028, 2, 29),
            ends_on_latest=date(2028, 3, 1),
        )
        error = await refused(conn, *rows.sql("coverages", values))
        assert (error.sqlstate, error.constraint_name) == (
            CHECK,
            "ck_coverages_calculated_matches_inputs",
        )


async def test_an_item_has_a_section():
    """Rule 12: `items.section_id` is not null."""
    async with database() as conn:
        rows = await Rows.default(conn)
        values = await rows.values("items", section_id=None)
        error = await refused(conn, *rows.sql("items", values))
        assert (error.sqlstate, error.column_name) == (NOT_NULL, "section_id")


async def test_the_disposition_check_in_each_stage():
    """Rule 10's "001" line: an archived item can say why it is archived. In every stage
    of Appendix A's list, a disposition is accepted exactly when the item is disposed,
    and a disposed item without one is refused."""
    from tests import schema_doc as doc

    stages = doc.vocabularies()["item_stage"]
    assert "disposed" in stages and len(stages) == 8
    async with database() as conn:
        rows = await Rows.default(conn)
        for stage in stages:
            form = "assembly" if stage == "building" else "device"
            good = "sold" if stage == "disposed" else None
            bad = None if stage == "disposed" else "sold"
            await rows.add("items", form=form, stage=stage, disposition=good)
            values = await rows.values("items", form=form, stage=stage, disposition=bad)
            error = await refused(conn, *rows.sql("items", values))
            assert (error.sqlstate, error.constraint_name) == (
                CHECK,
                "ck_items_disposition_matches_stage",
            ), stage
