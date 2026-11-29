"""Forms, and what revision 002 holds about them beyond one refused row (#38).

`docs/schema.md` → *What may go in what* gives each form's cells. The refusals are
probes in `test_schema_constraints.py` (the four checks) and `test_schema_tenancy.py`
(a repeated form that is not its item's). This file holds what a single refused insert
cannot show:

- a form recorded wrongly is corrected on the same row: the copies on installations,
  links and role periods follow it, open and closed alike, and the correction is
  refused, by the check that holds the cell, while any row is one the new form could
  not have;
- a detached expansion is still an expansion, with its contents, and can be attached
  again, to another system;
- a correction pins the item it is about, as in revision 001;
- a section and a category say nothing about asset tags until someone decides they
  should.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text

from tests.db_rows import CHECK, FOREIGN_KEY, Rows, database, refused

pytestmark = pytest.mark.anyio

CORRECT = "UPDATE items SET form = :form WHERE id = :id"


async def _closed(rows: Rows, table: str, column: str, row: dict) -> None:
    """Close an interval row with a second event of its item."""
    event = await rows.event(row[column])
    await rows.conn.execute(
        text(f"UPDATE {table} SET closed_event_id = :event WHERE id = :id"),
        {"event": event["id"], "id": row["id"]},
    )


async def _column(rows: Rows, table: str, column: str, row_id) -> str:
    found = await rows.conn.execute(
        text(f"SELECT {column} FROM {table} WHERE id = :id"), {"id": row_id}
    )
    return found.scalar_one()


async def test_a_corrected_form_is_followed_by_every_row_that_repeats_it():
    """ATLAS recorded as a device, where it is an assembly. Its parts stay installed,
    its accessory stays used with it, its closed attachment and its role stay as
    history, and each row's copy of the form follows the item's in the one statement."""
    async with database() as conn:
        rows = await Rows.default(conn)
        atlas = await rows.add("items", form="device", name="ATLAS")
        open_install = await rows.add("installations", parent_item_id=atlas["id"])
        closed_install = await rows.add("installations", parent_item_id=atlas["id"])
        await _closed(rows, "installations", "item_id", closed_install)
        used = await rows.add("links", type="used_with", to_item_id=atlas["id"])
        attached = await rows.add("links", type="attached_to", to_item_id=atlas["id"])
        await _closed(rows, "links", "from_item_id", attached)
        old_role = await rows.add("role_periods", item_id=atlas["id"], role="server")
        await _closed(rows, "role_periods", "item_id", old_role)
        role = await rows.add("role_periods", item_id=atlas["id"], role="desktop")

        await conn.execute(text(CORRECT), {"form": "assembly", "id": atlas["id"]})

        copies = [
            ("installations", "parent_form", open_install),
            ("installations", "parent_form", closed_install),
            ("links", "to_form", used),
            ("links", "to_form", attached),
            ("role_periods", "item_form", role),
            ("role_periods", "item_form", old_role),
        ]
        for table, column, row in copies:
            assert await _column(rows, table, column, row["id"]) == "assembly", (table, column)
        # The other end of each row is untouched.
        assert await _column(rows, "installations", "item_form", open_install["id"]) == "part"
        assert await _column(rows, "links", "from_form", used["id"]) == "accessory"


async def _installed_once(rows: Rows, item: dict) -> None:
    row = await rows.add("installations", item_id=item["id"])
    await _closed(rows, "installations", "item_id", row)


async def _holds_a_part(rows: Rows, item: dict) -> None:
    await rows.add("installations", parent_item_id=item["id"])


async def _held_a_part(rows: Rows, item: dict) -> None:
    row = await rows.add("installations", parent_item_id=item["id"])
    await _closed(rows, "installations", "item_id", row)


async def _used_with_a_system(rows: Rows, item: dict) -> None:
    await rows.add("links", type="used_with", from_item_id=item["id"])


async def _was_attached(rows: Rows, item: dict) -> None:
    row = await rows.add("links", type="attached_to", from_item_id=item["id"])
    await _closed(rows, "links", "from_item_id", row)


async def _has_an_accessory(rows: Rows, item: dict) -> None:
    await rows.add("links", type="used_with", to_item_id=item["id"])


async def _has_a_role(rows: Rows, item: dict) -> None:
    await rows.add("role_periods", item_id=item["id"])


async def _had_a_role(rows: Rows, item: dict) -> None:
    row = await rows.add("role_periods", item_id=item["id"])
    await _closed(rows, "role_periods", "item_id", row)


#: A correction the new form cannot take, and the check that says so: the form the
#: item was recorded under, the row that depends on it, the form it is corrected to.
#: Open and closed rows both: a closed row the new form could not have had describes
#: something that cannot have happened, and is corrected first.
REFUSED = [
    ("part", _installed_once, "accessory", "ck_installations_only_a_part_is_installed"),
    ("part", _installed_once, "device", "ck_installations_only_a_part_is_installed"),
    ("device", _holds_a_part, "accessory", "ck_installations_nothing_in_an_accessory"),
    ("device", _held_a_part, "accessory", "ck_installations_nothing_in_an_accessory"),
    ("accessory", _used_with_a_system, "part", "ck_links_ends_by_type"),
    ("expansion", _was_attached, "part", "ck_links_ends_by_type"),
    ("device", _has_an_accessory, "part", "ck_links_ends_by_type"),
    ("device", _has_a_role, "accessory", "ck_role_periods_role_is_for_a_system"),
    ("device", _had_a_role, "expansion", "ck_role_periods_role_is_for_a_system"),
]


@pytest.mark.parametrize(
    ("recorded", "depends", "corrected", "check"),
    REFUSED,
    ids=[f"{r}-{d.__name__.strip('_')}-to-{c}" for r, d, c, _ in REFUSED],
)
async def test_a_correction_is_refused_while_a_row_depends_on_the_old_form(
    recorded, depends, corrected, check
):
    async with database() as conn:
        rows = await Rows.default(conn)
        item = await rows.add("items", form=recorded)
        await depends(rows, item)
        error = await refused(conn, CORRECT, {"form": corrected, "id": item["id"]})
        assert (error.sqlstate, error.constraint_name) == (CHECK, check)
        # The control: the same correction on an item nothing depends on goes through.
        loose = await rows.add("items", form=recorded)
        await conn.execute(text(CORRECT), {"form": corrected, "id": loose["id"]})


async def test_a_detached_expansion_is_still_an_expansion_with_its_contents():
    """VEGA's enclosure, unplugged: its form and its drive stay as they were, no open
    link puts it on any system, and it attaches to NOVA like any expansion."""
    async with database() as conn:
        rows = await Rows.default(conn)
        vega = await rows.add("items", form="device", name="VEGA")
        nova = await rows.add("items", form="device", name="NOVA")
        enclosure = await rows.add("items", form="expansion")
        drive = await rows.add("items", form="part")
        await rows.add("installations", item_id=drive["id"], parent_item_id=enclosure["id"])
        link = await rows.add(
            "links", type="attached_to", from_item_id=enclosure["id"], to_item_id=vega["id"]
        )
        await _closed(rows, "links", "from_item_id", link)

        assert await _column(rows, "items", "form", enclosure["id"]) == "expansion"
        contents = await conn.execute(
            text(
                "SELECT item_id FROM installations "
                "WHERE parent_item_id = :id AND closed_event_id IS NULL"
            ),
            {"id": enclosure["id"]},
        )
        assert contents.scalars().all() == [drive["id"]]
        hosts = await conn.execute(
            text(
                "SELECT count(*) FROM links WHERE from_item_id = :id "
                "AND type = 'attached_to' AND closed_event_id IS NULL"
            ),
            {"id": enclosure["id"]},
        )
        assert hosts.scalar_one() == 0
        # Detached, it takes another part, and then another host.
        await rows.add("installations", parent_item_id=enclosure["id"])
        await rows.add(
            "links", type="attached_to", from_item_id=enclosure["id"], to_item_id=nova["id"]
        )


async def test_a_correction_pins_the_item_it_is_about():
    """A corrected form is a correction of the item's own row, which stays. So the key
    from `corrections` to `items` is as revision 001 made it: the item cannot be deleted."""
    async with database() as conn:
        rows = await Rows.default(conn)
        item = await rows.add("items", form="device")
        await rows.add(
            "corrections",
            entity_type="items",
            entity_id=item["id"],
            item_id=item["id"],
            before={"form": "device"},
            after={"form": "accessory"},
        )
        error = await refused(conn, "DELETE FROM items WHERE id = :id", {"id": item["id"]})
        assert (error.sqlstate, error.constraint_name) == (
            FOREIGN_KEY,
            "fk_corrections_item_id_items",
        )


@pytest.mark.parametrize("table", ["sections", "categories"])
async def test_a_section_and_a_category_say_nothing_about_tags_until_told_to(table):
    """`asset_tags_in_use` is null by default, which leaves the answer to the level
    above. Yes and no are both stored as given: unknown is not no (rule 6)."""
    async with database() as conn:
        rows = await Rows.default(conn)
        unset = await rows.add(table)
        on = await rows.add(table, asset_tags_in_use=True)
        off = await rows.add(table, asset_tags_in_use=False)
        stored = await conn.execute(
            text(f"SELECT id, asset_tags_in_use FROM {table} WHERE id = ANY(:ids)"),
            {"ids": [unset["id"], on["id"], off["id"]]},
        )
        assert dict(stored.all()) == {unset["id"]: None, on["id"]: True, off["id"]: False}


async def test_the_seeded_devices_section_leaves_tags_to_the_form():
    async with database() as conn:
        seeded = await conn.execute(
            text("SELECT asset_tags_in_use FROM sections WHERE key = 'devices'")
        )
        assert seeded.scalars().all() == [None]
