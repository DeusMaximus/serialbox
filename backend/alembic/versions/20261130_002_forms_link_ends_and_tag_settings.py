"""Revision 002: two forms, a role, what may go in what, and which kinds use tags

What `docs/schema.md` gained with #38, on top of revision 001:

- **Two vocabularies** (rule 19): `item_form` gains `accessory` and `expansion`, and
  `system_role` gains `smartphone`. Each is the same check, dropped and created again
  with the longer list.
- **What may go in what, as keys** (rule 1). `installations`, `links` and
  `role_periods` each repeat the form of the item they name (`item_form`,
  `parent_form`, `from_form`, `to_form`), and their keys to `items` gain it as a
  third column, with `uq_items_tenant_id_id_form` as the target. A repeated form
  therefore cannot disagree with the item, and four checks read it: only a part is
  installed, nothing is installed in an accessory, a *used with*, *attached to* or
  *reserved for* link runs between the forms its type names and an accessory is an
  end of no other link, and a role is for a device or an assembly.
- **The five keys are `ON UPDATE CASCADE`,** the only ones in the schema. A form is
  never changed as something that happened, but one recorded wrongly is corrected on
  the same row. The copies then follow in the same statement, and the four checks
  refuse the correction while any row, open or closed, is one the new form could not
  have.
- **Which kinds use asset tags.** Four settings on `tenant_settings`, on for devices
  and assemblies and off for parts, accessories and expansions.
  `sections.asset_tags_in_use` says so for one section, and
  `categories.asset_tags_in_use` for one category. Each is null where it leaves the
  answer to the level above. The category's replaces `categories.tags_by_default`.

**No row is converted.** The five form columns are added `NOT NULL` with no default
and nothing fills them in, and `tags_by_default` is dropped, not carried over. No
service writes `installations`, `links`, `role_periods` or `categories` yet, so they
are empty on every instance, and a database where one is not was written by hand:
there this revision stops rather than guess (rule 17: a migration that derived rows
would be a write with no audit row). The first three stop on their `NOT NULL`
columns, and `categories` on a check of its own, below.

**Downgrade** restores revision 001's shape. It drops what this revision created with
`IF EXISTS`, so a database whose upgrade ran with one of them missing still migrates
down (the mutation harness removes them one at a time). It stops, on purpose, where a
row says something revision 001 cannot: an item of a new form or a role period of the
new role (the old checks refuse them), any category at all (#41: revision 001's
`tags_by_default` is `NOT NULL`, and adding it back would give each category a value
nobody chose, a write with no audit row), a section that says whether it uses tags, or
a tenant whose four settings are not the defaults.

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


def _stop_if(question: str, why: str) -> None:
    """Stop the migration when `question` finds a row. Nothing is written first. Offline
    (`alembic upgrade --sql`) there is no database to ask, so the script that comes out
    carries no such stop: whoever runs it answers the question first."""
    if op.get_context().as_sql:
        return
    if op.get_bind().execute(sa.text(f"SELECT EXISTS ({question})")).scalar():
        raise RuntimeError(f"revision 002 stops: {why}")


#: `ON UPDATE CASCADE` on the five keys that repeat an item's form.
_FOLLOWS = {"ondelete": "RESTRICT", "onupdate": "CASCADE"}


def upgrade() -> None:
    _stop_if(
        "SELECT 1 FROM categories",
        "categories holds rows, and tags_by_default cannot be carried into "
        "asset_tags_in_use without deciding what each row meant. No service writes "
        "categories before M1, so these were written by hand.",
    )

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
        **_FOLLOWS,
    )
    op.create_foreign_key(
        op.f("fk_installations_parent_item_id_items"),
        "installations",
        "items",
        ["tenant_id", "parent_item_id", "parent_form"],
        ["tenant_id", "id", "form"],
        **_FOLLOWS,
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
        **_FOLLOWS,
    )
    op.create_foreign_key(
        op.f("fk_links_to_item_id_items"),
        "links",
        "items",
        ["tenant_id", "to_item_id", "to_form"],
        ["tenant_id", "id", "form"],
        **_FOLLOWS,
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

    # --- role periods: a role is for a device or an assembly
    op.add_column("role_periods", sa.Column("item_form", sa.Text(), nullable=False))
    op.drop_constraint(op.f("fk_role_periods_item_id_items"), "role_periods", type_="foreignkey")
    op.create_foreign_key(
        op.f("fk_role_periods_item_id_items"),
        "role_periods",
        "items",
        ["tenant_id", "item_id", "item_form"],
        ["tenant_id", "id", "form"],
        **_FOLLOWS,
    )
    op.create_check_constraint(
        op.f("ck_role_periods_role_is_for_a_system"),
        "role_periods",
        "item_form IN ('device', 'assembly')",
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
    op.add_column("sections", sa.Column("asset_tags_in_use", sa.Boolean(), nullable=True))
    op.drop_column("categories", "tags_by_default")
    op.add_column("categories", sa.Column("asset_tags_in_use", sa.Boolean(), nullable=True))


def downgrade() -> None:
    # What revision 001 has no column for is refused, not dropped unseen. A category
    # stops it whatever it says (#41): revision 001's tags_by_default is NOT NULL, so
    # re-adding it would give every surviving category a value no principal chose, a
    # write rule 17's exception does not name.
    _stop_if(
        "SELECT 1 FROM categories",
        "a category exists, and revision 001's tags_by_default would give it a value "
        "nobody chose. No service writes categories before M1, so it was written by "
        "hand: remove it first.",
    )
    _stop_if(
        "SELECT 1 FROM sections WHERE asset_tags_in_use IS NOT NULL",
        "a section says whether it uses asset tags, which revision 001 cannot hold. "
        "Clear the value first.",
    )
    _stop_if(
        "SELECT 1 FROM tenant_settings WHERE NOT asset_tags_systems OR asset_tags_parts "
        "OR asset_tags_accessories OR asset_tags_expansions",
        "a tenant's settings for which kinds use asset tags are not the defaults, which "
        "revision 001 cannot hold. Set them back first.",
    )

    # Raw statements, each tolerant of a constraint this revision's upgrade should have
    # created and did not (the mutation harness removes them one at a time).
    op.execute("ALTER TABLE categories DROP COLUMN asset_tags_in_use")
    op.execute("ALTER TABLE categories ADD COLUMN tags_by_default boolean NOT NULL DEFAULT false")
    op.execute("ALTER TABLE sections DROP COLUMN asset_tags_in_use")
    op.execute(
        "ALTER TABLE tenant_settings DROP COLUMN asset_tags_systems, "
        "DROP COLUMN asset_tags_parts, DROP COLUMN asset_tags_accessories, "
        "DROP COLUMN asset_tags_expansions"
    )

    # Dropping a column drops the keys and checks that read it.
    op.execute("ALTER TABLE role_periods DROP COLUMN item_form")
    op.execute(
        "ALTER TABLE role_periods ADD CONSTRAINT fk_role_periods_item_id_items "
        "FOREIGN KEY (tenant_id, item_id) REFERENCES items (tenant_id, id) ON DELETE RESTRICT"
    )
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
