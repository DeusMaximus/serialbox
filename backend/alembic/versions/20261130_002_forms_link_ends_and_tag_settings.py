"""Revision 002: two forms, a role, what may go in what, and which kinds use tags

What `docs/schema.md` gained with #38, on top of revision 001:

- **Two vocabularies** (rule 19): `item_form` gains `accessory` and `expansion`, and
  `system_role` gains `smartphone`. Each is the same check, dropped and created again
  with the longer list.
- **What may go in what, as keys** (rule 1). `installations` and `links` each repeat
  the form of the item at each end (`item_form`, `parent_form`, `from_form`,
  `to_form`), and their keys to `items` gain it as a third column, with
  `uq_items_tenant_id_id_form` as the target. A repeated form therefore cannot
  disagree with the item, and three checks read it: only a part is installed, nothing
  is installed in an accessory, and a *used with*, *attached to* or *reserved for* link
  runs between the forms its type names, and an accessory is an end of no other
  link. The same keys refuse a change of form to an item that any installation or
  link names.
- **Which kinds use asset tags.** Four settings on `tenant_settings`, on for devices
  and assemblies and off for parts, accessories and expansions, and
  `categories.asset_tags_in_use`, which says so for one category or is null and leaves
  it to the form. It replaces `categories.tags_by_default`.
- **A correction outlives the item it is about.** `fk_corrections_item_id_items` goes,
  so `corrections.item_id` is a plain id like `corrections.entity_id`, and an item
  recorded under the wrong form can be removed by a correction that keeps its image.

**No row is converted.** The four form columns are added `NOT NULL` with no default
and nothing fills them in, and `tags_by_default` is dropped, not carried over. No
service writes `installations`, `links` or `categories` yet, so they are empty on
every instance, and a database where one is not was written by hand: there this
revision stops rather than guess (rule 17: a migration that derived rows would be a
write with no audit row).

**Downgrade** restores revision 001's shape. It drops what this revision created with
`IF EXISTS`, so a database whose upgrade ran with one of them missing still migrates
down (the mutation harness removes them one at a time). It fails, on purpose, if an
item has one of the new forms, a role period the new role, or a correction names an
item that is gone: those rows cannot be expressed in revision 001.

Revision ID: 002
Revises: 001
Create Date: 2026-11-30 09:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "002"
down_revision: str | None = "001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # --- the two vocabularies (rule 19)
    op.drop_constraint(op.f("ck_items_form"), "items", type_="check")
    op.create_check_constraint(
        op.f("ck_items_form"),
        "items",
        "form IN ('device', 'assembly', 'part', 'accessory', 'expansion')",
    )
    op.drop_constraint(op.f("ck_role_periods_role"), "role_periods", type_="check")
    op.create_check_constraint(
        op.f("ck_role_periods_role"),
        "role_periods",
        "role IN ('desktop', 'laptop', 'server', 'headless_host', 'handheld', 'tablet', "
        "'smartphone')",
    )

    # --- the target of the keys that carry a form
    op.create_unique_constraint(
        op.f("uq_items_tenant_id_id_form"), "items", ["tenant_id", "id", "form"]
    )

    # --- installations: only a part is installed, and never in an accessory
    op.add_column("installations", sa.Column("item_form", sa.Text(), nullable=False))
    op.add_column("installations", sa.Column("parent_form", sa.Text(), nullable=False))
    op.drop_constraint(op.f("fk_installations_item_id_items"), "installations", type_="foreignkey")
    op.drop_constraint(
        op.f("fk_installations_parent_item_id_items"), "installations", type_="foreignkey"
    )
    op.create_foreign_key(
        op.f("fk_installations_item_id_items"),
        "installations",
        "items",
        ["tenant_id", "item_id", "item_form"],
        ["tenant_id", "id", "form"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_installations_parent_item_id_items"),
        "installations",
        "items",
        ["tenant_id", "parent_item_id", "parent_form"],
        ["tenant_id", "id", "form"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        op.f("ck_installations_only_a_part_is_installed"), "installations", "item_form = 'part'"
    )
    op.create_check_constraint(
        op.f("ck_installations_nothing_in_an_accessory"),
        "installations",
        "parent_form <> 'accessory'",
    )

    # --- links: the forms a type runs between
    op.add_column("links", sa.Column("from_form", sa.Text(), nullable=False))
    op.add_column("links", sa.Column("to_form", sa.Text(), nullable=False))
    op.drop_constraint(op.f("fk_links_from_item_id_items"), "links", type_="foreignkey")
    op.drop_constraint(op.f("fk_links_to_item_id_items"), "links", type_="foreignkey")
    op.create_foreign_key(
        op.f("fk_links_from_item_id_items"),
        "links",
        "items",
        ["tenant_id", "from_item_id", "from_form"],
        ["tenant_id", "id", "form"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_links_to_item_id_items"),
        "links",
        "items",
        ["tenant_id", "to_item_id", "to_form"],
        ["tenant_id", "id", "form"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        op.f("ck_links_ends_by_type"),
        "links",
        "(type <> 'used_with' OR (from_form = 'accessory' AND to_form IN ('device', "
        "'assembly'))) AND (type <> 'attached_to' OR (from_form = 'expansion' AND to_form "
        "IN ('device', 'assembly'))) AND (type <> 'reserved_for' OR (from_form = 'part' "
        "AND to_form = 'assembly')) AND (type = 'used_with' OR (from_form <> 'accessory' "
        "AND to_form <> 'accessory'))",
    )

    # --- which kinds use asset tags
    op.add_column(
        "tenant_settings",
        sa.Column(
            "asset_tags_systems", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
    )
    op.add_column(
        "tenant_settings",
        sa.Column(
            "asset_tags_parts", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )
    op.add_column(
        "tenant_settings",
        sa.Column(
            "asset_tags_accessories", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )
    op.add_column(
        "tenant_settings",
        sa.Column(
            "asset_tags_expansions", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )
    op.drop_column("categories", "tags_by_default")
    op.add_column("categories", sa.Column("asset_tags_in_use", sa.Boolean(), nullable=True))

    # --- a correction outlives the item it is about
    op.drop_constraint(op.f("fk_corrections_item_id_items"), "corrections", type_="foreignkey")


def downgrade() -> None:
    # Raw statements, each tolerant of a constraint this revision's upgrade should have
    # created and did not (the mutation harness removes them one at a time).
    op.execute(
        "ALTER TABLE corrections ADD CONSTRAINT fk_corrections_item_id_items "
        "FOREIGN KEY (tenant_id, item_id) REFERENCES items (tenant_id, id) ON DELETE RESTRICT"
    )

    op.execute("ALTER TABLE categories DROP COLUMN asset_tags_in_use")
    op.execute("ALTER TABLE categories ADD COLUMN tags_by_default boolean NOT NULL DEFAULT false")
    op.execute(
        "ALTER TABLE tenant_settings DROP COLUMN asset_tags_systems, "
        "DROP COLUMN asset_tags_parts, DROP COLUMN asset_tags_accessories, "
        "DROP COLUMN asset_tags_expansions"
    )

    # Dropping a column drops the keys and checks that read it.
    op.execute("ALTER TABLE links DROP COLUMN from_form, DROP COLUMN to_form")
    op.execute(
        "ALTER TABLE links ADD CONSTRAINT fk_links_from_item_id_items "
        "FOREIGN KEY (tenant_id, from_item_id) REFERENCES items (tenant_id, id) "
        "ON DELETE RESTRICT"
    )
    op.execute(
        "ALTER TABLE links ADD CONSTRAINT fk_links_to_item_id_items "
        "FOREIGN KEY (tenant_id, to_item_id) REFERENCES items (tenant_id, id) "
        "ON DELETE RESTRICT"
    )
    op.execute("ALTER TABLE installations DROP COLUMN item_form, DROP COLUMN parent_form")
    op.execute(
        "ALTER TABLE installations ADD CONSTRAINT fk_installations_item_id_items "
        "FOREIGN KEY (tenant_id, item_id) REFERENCES items (tenant_id, id) ON DELETE RESTRICT"
    )
    op.execute(
        "ALTER TABLE installations ADD CONSTRAINT fk_installations_parent_item_id_items "
        "FOREIGN KEY (tenant_id, parent_item_id) REFERENCES items (tenant_id, id) "
        "ON DELETE RESTRICT"
    )
    op.execute("ALTER TABLE items DROP CONSTRAINT IF EXISTS uq_items_tenant_id_id_form")

    op.execute("ALTER TABLE role_periods DROP CONSTRAINT IF EXISTS ck_role_periods_role")
    op.execute(
        "ALTER TABLE role_periods ADD CONSTRAINT ck_role_periods_role CHECK "
        "(role IN ('desktop', 'laptop', 'server', 'headless_host', 'handheld', 'tablet'))"
    )
    op.execute("ALTER TABLE items DROP CONSTRAINT IF EXISTS ck_items_form")
    op.execute(
        "ALTER TABLE items ADD CONSTRAINT ck_items_form CHECK "
        "(form IN ('device', 'assembly', 'part'))"
    )
