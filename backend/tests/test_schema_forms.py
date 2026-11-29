"""Forms, and what revision 002 holds about them beyond one refused row (#38).

`docs/schema.md` → *What may go in what* gives each form's cells. The refusals are
probes in `test_schema_constraints.py` (the three checks) and `test_schema_tenancy.py`
(a repeated form that is not its item's). This file holds what a single refused insert
cannot show:

- a form does not change under a row that repeats it, and the refusal is the key's;
- a detached expansion is still an expansion, with its contents, and can be attached
  again, to another system;
- a correction outlives the item it is about, which is what lets a record made under
  the wrong form be removed and recorded again;
- a category says nothing about asset tags until someone decides it should.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text

from tests.db_rows import FOREIGN_KEY, Rows, database, refused

pytestmark = pytest.mark.anyio


async def _installed(rows: Rows) -> dict:
    return await rows.add("installations")


async def _attached(rows: Rows) -> dict:
    return await rows.add("links", type="attached_to")


#: Each key that carries a form: a row that names an item through it, the column that
#: names the item, and a form the item's own checks would accept.
FORM_KEYS = [
    ("fk_installations_item_id_items", _installed, "item_id", "accessory"),
    ("fk_installations_parent_item_id_items", _installed, "parent_item_id", "accessory"),
    ("fk_links_from_item_id_items", _attached, "from_item_id", "part"),
    ("fk_links_to_item_id_items", _attached, "to_item_id", "accessory"),
]


@pytest.mark.parametrize(("key", "make", "column", "new_form"), FORM_KEYS, ids=lambda v: str(v))
async def test_a_form_does_not_change_under_a_row_that_repeats_it(key, make, column, new_form):
    """A form is set when the item is created. Where an installation or a link names the
    item, the database refuses a change too: the row repeats the form as part of its key."""
    async with database() as conn:
        rows = await Rows.default(conn)
        row = await make(rows)
        change = "UPDATE items SET form = :form WHERE id = :id"
        error = await refused(conn, change, {"form": new_form, "id": row[column]})
        assert (error.sqlstate, error.constraint_name) == (FOREIGN_KEY, key)
        # The control: the same statement on an item no row names is not the database's
        # to refuse. That one is the service's rule, which M1 builds.
        loose = await rows.add("items")
        await conn.execute(text(change), {"form": new_form, "id": loose["id"]})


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
        detached = await rows.event(enclosure["id"], type="unlinked")
        await conn.execute(
            text("UPDATE links SET closed_event_id = :event WHERE id = :id"),
            {"event": detached["id"], "id": link["id"]},
        )

        form = await conn.execute(
            text("SELECT form FROM items WHERE id = :id"), {"id": enclosure["id"]}
        )
        assert form.scalar_one() == "expansion"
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


async def test_a_correction_outlives_the_item_it_is_about():
    """An item recorded under the wrong form is removed by a correction that keeps its
    image. The correction names the item by a plain id, so the row can go."""
    async with database() as conn:
        rows = await Rows.default(conn)
        item = await rows.add("items", form="device")
        earlier = await rows.add(
            "corrections", entity_type="items", entity_id=item["id"], item_id=item["id"]
        )
        removal = await rows.add(
            "corrections",
            entity_type="items",
            entity_id=item["id"],
            item_id=item["id"],
            kind="removed",
            before={"form": "device"},
            after=None,
        )
        await conn.execute(text("DELETE FROM items WHERE id = :id"), {"id": item["id"]})
        kept = await conn.execute(
            text("SELECT id FROM corrections WHERE item_id = :id"), {"id": item["id"]}
        )
        assert set(kept.scalars().all()) == {earlier["id"], removal["id"]}


async def test_a_category_says_nothing_about_tags_until_it_is_told_to():
    """`asset_tags_in_use` is null by default, which leaves the answer to the setting for
    the item's form. Yes and no are both stored as given: unknown is not no (rule 6)."""
    async with database() as conn:
        rows = await Rows.default(conn)
        unset = await rows.add("categories")
        on = await rows.add("categories", asset_tags_in_use=True)
        off = await rows.add("categories", asset_tags_in_use=False)
        stored = await conn.execute(
            text("SELECT id, asset_tags_in_use FROM categories WHERE id = ANY(:ids)"),
            {"ids": [unset["id"], on["id"], off["id"]]},
        )
        assert dict(stored.all()) == {unset["id"]: None, on["id"]: True, off["id"]: False}
