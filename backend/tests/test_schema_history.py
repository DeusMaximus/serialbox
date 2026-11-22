"""Rule 4 in the database: history is fact, and a draft can go completely (#4).

`docs/schema.md` → *Deletion*, *Changesets* and *The audit log*, as the rule map's
"001" column lists them:

- a row that history refers to cannot be deleted: an item an event names, a party an
  acquisition names, a product an item uses, an acquisition with lines;
- deleting a draft changeset takes its reserved tags and staged files with it, and
  nothing else, and its audit rows (which name it by id only) do not hold it back;
- an audit row can name a confirmed changeset and never a draft: the key is checked at
  commit, so a confirm may write its audit rows first, and a changeset that audit rows
  name can then be neither deleted nor made a draft again;
- an alert's deliveries go with the alert or with the target.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.db import get_engine
from tests.db_rows import FOREIGN_KEY, Rows, database, refused

pytestmark = pytest.mark.anyio

NOW = datetime(2026, 11, 22, 3, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("label", "target", "referrer", "column", "key"),
    [
        ("an-item-an-event-names", "items", "events", "item_id", "fk_events_item_id_items"),
        (
            "a-party-an-acquisition-names",
            "parties",
            "acquisitions",
            "seller_party_id",
            "fk_acquisitions_seller_party_id_parties",
        ),
        (
            "a-product-an-item-uses",
            "products",
            "items",
            "product_id",
            "fk_items_product_id_products",
        ),
        (
            "an-acquisition-with-lines",
            "acquisitions",
            "acquisition_lines",
            "acquisition_id",
            "fk_acquisition_lines_acquisition_id_acquisitions",
        ),
        (
            "a-person-who-owns-something",
            "people",
            "ownerships",
            "person_id",
            "fk_ownerships_person_id_people",
        ),
        (
            "a-place-something-is-in",
            "places",
            "placements",
            "place_id",
            "fk_placements_place_id_places",
        ),
        ("a-section-with-items", "sections", "items", "section_id", "fk_items_section_id_sections"),
    ],
    ids=lambda v: v if isinstance(v, str) and "-" in v else None,
)
async def test_a_row_history_refers_to_cannot_be_deleted(label, target, referrer, column, key):
    async with database() as conn:
        rows = await Rows.default(conn)
        row = await rows.add(target)
        await rows.add(referrer, **{column: row["id"]})
        error = await refused(conn, f"DELETE FROM {target} WHERE id = :id", {"id": row["id"]})
        assert (error.sqlstate, error.constraint_name) == (FOREIGN_KEY, key)
        # The control: with nothing pointing at it, the same kind of row can go.
        spare = await rows.add(target)
        await conn.execute(text(f"DELETE FROM {target} WHERE id = :id"), {"id": spare["id"]})


async def _count(conn, table: str, where: str = "true", **params) -> int:
    return (
        await conn.execute(text(f"SELECT count(*) FROM {table} WHERE {where}"), params)
    ).scalar_one()


async def test_discarding_a_draft_takes_its_tags_and_files_and_nothing_else():
    async with database() as conn:
        rows = await Rows.default(conn)
        draft = await rows.add("changesets")
        other = await rows.add("changesets")
        for changeset, local in ((draft, "t1"), (draft, "t2"), (other, "t1")):
            await rows.add(
                "asset_tags",
                state="reserved",
                item_id=None,
                changeset_id=changeset["id"],
                changeset_local_id=local,
            )
            await rows.add("changeset_files", changeset_id=changeset["id"], local_id=local)
        live = await rows.add("asset_tags")
        # Who opened and edited the draft: rows about it, naming it by id alone.
        for action in ("create", "update"):
            await rows.add(
                "audit_log",
                entity_type="changesets",
                entity_id=draft["id"],
                action=action,
                after=None,
            )
        before = {
            t: await _count(conn, t)
            for t in ("asset_tags", "changeset_files", "changesets", "audit_log")
        }
        await conn.execute(text("DELETE FROM changesets WHERE id = :id"), {"id": draft["id"]})
        await conn.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
        assert await _count(conn, "asset_tags", "changeset_id = :c", c=draft["id"]) == 0
        assert await _count(conn, "changeset_files", "changeset_id = :c", c=draft["id"]) == 0
        assert await _count(conn, "asset_tags") == before["asset_tags"] - 2
        assert await _count(conn, "changeset_files") == before["changeset_files"] - 2
        assert await _count(conn, "changesets") == before["changesets"] - 1
        assert await _count(conn, "audit_log") == before["audit_log"]
        assert await _count(conn, "asset_tags", "id = :id", id=live["id"]) == 1
        assert await _count(conn, "asset_tags", "changeset_id = :c", c=other["id"]) == 1


async def _confirmed_changeset(rows: Rows) -> dict:
    principal = (await rows.add("principal"))["id"]
    return await rows.add(
        "changesets",
        status="confirmed",
        confirmed_at=NOW,
        result={"t1": str(uuid.uuid4())},
        confirmed_by_principal_id=principal,
    )


def _naming(changeset_id: uuid.UUID) -> dict:
    return {"changeset_id": changeset_id, "changeset_status": "confirmed"}


async def test_an_audit_row_naming_a_draft_is_refused_at_commit():
    """Committed for real: the key is deferred, so the statement is accepted and the
    commit is what refuses it."""
    async with get_engine().connect() as conn:
        await conn.begin()
        rows = await Rows.default(conn)
        draft = await rows.add("changesets")
        await rows.add("audit_log", **_naming(draft["id"]))
        with pytest.raises(DBAPIError) as caught:
            await conn.commit()
        error = caught.value.orig.__cause__
        assert (error.sqlstate, error.constraint_name) == (
            FOREIGN_KEY,
            "fk_audit_log_changeset_id_changesets",
        )
    async with database() as conn:
        assert await _count(conn, "changesets", "id = :id", id=draft["id"]) == 0


async def test_a_confirm_may_write_its_audit_rows_before_it_marks_the_changeset_confirmed():
    async with database() as conn:
        rows = await Rows.default(conn)
        draft = await rows.add("changesets")
        await rows.add("audit_log", **_naming(draft["id"]))
        principal = (await rows.add("principal"))["id"]
        await conn.execute(
            text(
                "UPDATE changesets SET status = 'confirmed', confirmed_at = now(), "
                "result = '{}'::jsonb, confirmed_by_principal_id = :p WHERE id = :id"
            ),
            {"p": principal, "id": draft["id"]},
        )
        # What a commit checks, checked now.
        await conn.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))


async def test_a_confirmed_changeset_audit_rows_name_cannot_be_deleted_or_made_a_draft():
    async with database() as conn:
        rows = await Rows.default(conn)
        changeset = await _confirmed_changeset(rows)
        await rows.add("audit_log", **_naming(changeset["id"]))
        await conn.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
        error = await refused(
            conn, "DELETE FROM changesets WHERE id = :id", {"id": changeset["id"]}
        )
        assert (error.sqlstate, error.constraint_name) == (
            FOREIGN_KEY,
            "fk_audit_log_changeset_id_changesets",
        )
        error = await refused(
            conn,
            "UPDATE changesets SET status = 'draft', confirmed_at = NULL, result = NULL, "
            "confirmed_by_principal_id = NULL WHERE id = :id",
            {"id": changeset["id"]},
        )
        assert (error.sqlstate, error.constraint_name) == (
            FOREIGN_KEY,
            "fk_audit_log_changeset_id_changesets",
        )
        # A confirmed changeset nothing names can still be deleted: the key is what holds.
        spare = await _confirmed_changeset(rows)
        await conn.execute(text("DELETE FROM changesets WHERE id = :id"), {"id": spare["id"]})


async def test_an_alerts_deliveries_go_with_the_alert_or_with_the_target():
    """Appendix B → *Cascades*: disposable state cascades, and nothing else does."""
    async with database() as conn:
        rows = await Rows.default(conn)
        first = await rows.add("alert_deliveries")
        second = await rows.add("alert_deliveries")
        await conn.execute(
            text("DELETE FROM alert_states WHERE id = :id"), {"id": first["alert_state_id"]}
        )
        assert await _count(conn, "alert_deliveries", "id = :id", id=first["id"]) == 0
        await conn.execute(
            text("DELETE FROM notification_targets WHERE id = :id"), {"id": second["target_id"]}
        )
        assert await _count(conn, "alert_deliveries", "id = :id", id=second["id"]) == 0
