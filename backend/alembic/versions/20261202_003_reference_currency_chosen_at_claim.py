"""Revision 003: the reference currency is nobody's until the first claim chooses it

What `docs/schema.md` gained with #58, on top of revision 002. It adds no table and
writes no row:

- **`tenant_settings.reference_currency` may be null.** Null says nobody has chosen
  one, because the tenant has no administrator yet (rule 6). The first claim writes
  the one somebody chose. Revision 001, as #58 edited it, already creates the column
  nullable and seeds no currency, so on a database that revision built this statement
  changes nothing. It exists for a database an earlier revision 001 built, where the
  column is `NOT NULL` and holds what was seeded from the environment: there it drops
  the `NOT NULL` and **leaves the stored currency as it is**. No revision rewrites a
  stored currency (`tests/test_schema_seeds.py`).
- **`oidc_login.reference_currency`,** nullable, with the same three-letter check as
  every currency column. In OIDC mode the first claim is a sign-in at the provider, so
  the choice made on the setup screen rides on the sign-in's row to the callback.
- **`host`, a fifth source of an audited write** (rule 17, rule 19):
  `ck_audit_log_source` with the longer list, and
  `ck_audit_log_host_has_no_principal`. The recovery command writes a tenant-owned
  record when it claims an unclaimed instance, and no principal runs it. A changeset's
  source keeps its four.

**Downgrade** restores revision 002's shape as revision 001 now builds it, so it does
not put the `NOT NULL` back. It drops what this revision created with `IF EXISTS`, so
a database whose upgrade ran with one of them missing still migrates down (the
mutation harness removes them one at a time). It stops, on purpose, where a row says
something revision 002 cannot: an audit row whose source is `host`.

Revision ID: 003
Revises: 002
Create Date: 2026-12-02 09:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "003"
down_revision: str | None = "002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _stop_if(question: str, why: str) -> None:
    """Stop the migration when `question` finds a row. Nothing is written first. Offline
    (`alembic downgrade --sql`) there is no database to ask, so the script that comes out
    carries no such stop: whoever runs it answers the question first."""
    if op.get_context().as_sql:
        return
    if op.get_bind().execute(sa.text(f"SELECT EXISTS ({question})")).scalar():
        raise RuntimeError(f"revision 003 stops: {why}")


def upgrade() -> None:
    # --- the reference currency may be nobody's. No value is written or changed.
    op.alter_column("tenant_settings", "reference_currency", existing_type=sa.Text(), nullable=True)

    # --- the choice a first claim in OIDC mode carries through the provider
    op.add_column("oidc_login", sa.Column("reference_currency", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f("ck_oidc_login_reference_currency_code"),
        "oidc_login",
        "reference_currency ~ '^[A-Z]{3}$'",
    )

    # --- a command run on the host is a source of an audited write (rule 19)
    op.drop_constraint(op.f("ck_audit_log_source"), "audit_log", type_="check")
    op.create_check_constraint(
        op.f("ck_audit_log_source"),
        "audit_log",
        "source IN ('ui', 'api', 'mcp', 'import', 'host')",
    )
    op.create_check_constraint(
        op.f("ck_audit_log_host_has_no_principal"),
        "audit_log",
        "source <> 'host' OR principal_id IS NULL",
    )


def downgrade() -> None:
    # What revision 002 has no value for is refused, not dropped unseen: the audit log
    # is append-only, and a row is never rewritten to fit an older check.
    _stop_if(
        "SELECT 1 FROM audit_log WHERE source = 'host'",
        "an audit row was written by a host-side command, a source revision 002 cannot "
        "hold. The audit log is never rewritten: restore from a backup taken before the "
        "upgrade instead.",
    )

    # Raw statements, each tolerant of a constraint this revision's upgrade should have
    # created and did not (the mutation harness removes them one at a time).
    op.execute("ALTER TABLE audit_log DROP CONSTRAINT IF EXISTS ck_audit_log_host_has_no_principal")
    op.execute("ALTER TABLE audit_log DROP CONSTRAINT IF EXISTS ck_audit_log_source")
    op.execute(
        "ALTER TABLE audit_log ADD CONSTRAINT ck_audit_log_source "
        "CHECK (source IN ('ui', 'api', 'mcp', 'import'))"
    )
    # Dropping the column drops its check.
    op.execute("ALTER TABLE oidc_login DROP COLUMN IF EXISTS reference_currency")
    # `tenant_settings.reference_currency` stays nullable: revision 001 creates it so.
