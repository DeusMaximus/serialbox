"""Archive product slots and correct category and slot identities (#258)."""

import sqlalchemy as sa

from alembic import op

revision = "004"
down_revision = "003"
branch_labels = None
depends_on = None

# Frozen here so a future vocabulary change cannot change an older migration.
_OLD = (
    "'items', 'item_slots', 'asset_tags', 'events', 'installations', 'placements', "
    "'links', 'lineage', 'ownerships', 'assignments', 'support_periods', 'role_periods', "
    "'disposals', 'acquisitions', 'acquisition_lines', 'acquisition_line_items', "
    "'coverages', 'coverage_items', 'coverage_usage_limits', 'cases', 'claims', "
    "'case_entries', 'case_costs', 'external_references', 'people', 'places', 'parties', "
    "'products'"
)


def upgrade() -> None:
    op.add_column("product_slots", sa.Column("archived_at", sa.DateTime(timezone=True)))
    op.drop_constraint(op.f("ck_corrections_entity_type"), "corrections", type_="check")
    op.create_check_constraint(
        op.f("ck_corrections_entity_type"),
        "corrections",
        f"entity_type IN ({_OLD}, 'categories', 'product_slots')",
    )


def downgrade() -> None:
    # Keep the guard in offline SQL too. No concurrent archive can slip past it.
    op.execute("LOCK TABLE product_slots, corrections IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM product_slots WHERE archived_at IS NOT NULL) THEN
                RAISE EXCEPTION 'revision 004 stops: a product slot is archived';
            END IF;
            IF EXISTS (SELECT FROM corrections
                       WHERE entity_type IN ('categories', 'product_slots')) THEN
                RAISE EXCEPTION 'revision 004 stops: a category or product slot has a correction';
            END IF;
        END $$""")
    op.execute("ALTER TABLE corrections DROP CONSTRAINT IF EXISTS ck_corrections_entity_type")
    op.execute(
        "ALTER TABLE corrections ADD CONSTRAINT ck_corrections_entity_type "
        f"CHECK (entity_type IN ({_OLD}))"
    )
    op.drop_column("product_slots", "archived_at")
