"""Revision 001: every table in docs/schema.md

The first revision any instance runs. It creates the 55 tables `docs/schema.md`
signs off (45 tenant-owned, 10 instance-scoped; the literal lists are its Appendix
B), the starter template's ten among them in their signed-off form, and replaces
the template's provisional revision, which is removed: no release ran it.

**Order.** Every table is created with its primary key, its unique constraints and
its checks; then its other indexes; then every foreign key, after the last table,
because the foreign keys between `acquisitions`, `claims`, `coverages` and
`acquisition_lines` form a cycle. A foreign key between two tenant-owned tables
carries the tenant key on both sides (rule 15). Every one is `ON DELETE RESTRICT`
except the four cascades from disposable rows (Appendix B → *Cascades*), and
`fk_audit_log_changeset_id_changesets` is the one deferred to commit.

**Names** are the document's, given in full with `op.f()` so no naming convention
can rewrite them: `pk_<table>`, `uq_<table>_<what>`, `ck_<table>_<what>`, a
vocabulary check `ck_<table>_<column>`, `fk_<table>_<column>_<target>`,
`ix_<table>_<what>`. Vocabularies are text with a check, never a native enum (rule
19). There are no triggers and no stored functions.

**Seed rows,** written by the migration before any request can be made, and the
same on every instance (`AGENTS.md` rule 17 declares them): the default tenant,
found by `is_default` and never by its id; the instance-settings singleton; the
default tenant's settings row, with `en-AU`, `UTC` and no reference currency; and its
Devices section. No principal: claiming the instance creates the first one, and
chooses the reference currency.

**Edited in place once, by #58,** with the owner's word: until then this revision
created `tenant_settings.reference_currency` `NOT NULL` and seeded it from a
`REFERENCE_CURRENCY` setting that defaulted to `AUD`, a currency nobody chose (rule
6). Revision 003 brings a database that earlier form built to this shape, and leaves
what it stored.

Downgrade drops everything: there is no release to downgrade from.

Revision ID: 001
Revises:
Create Date: 2026-11-22 09:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # --- tables, with their keys, checks and indexes
    op.create_table(
        "tenant",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("is_default", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tenant")),
    )
    op.create_index(
        op.f("uq_tenant_one_default"),
        "tenant",
        ["is_default"],
        unique=True,
        postgresql_where=sa.text("is_default"),
    )
    op.create_table(
        "principal",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("login_name", sa.String(), nullable=True),
        sa.Column("oidc_issuer", sa.String(), nullable=True),
        sa.Column("oidc_subject", sa.String(), nullable=True),
        sa.Column("display_name", sa.String(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_principal")),
        sa.UniqueConstraint("login_name", name=op.f("uq_principal_login_name")),
        sa.UniqueConstraint("oidc_issuer", "oidc_subject", name=op.f("uq_principal_oidc_identity")),
        sa.CheckConstraint(
            "(oidc_issuer IS NULL) = (oidc_subject IS NULL)",
            name=op.f("ck_principal_oidc_identity_whole"),
        ),
        sa.CheckConstraint(
            "login_name = lower(login_name)", name=op.f("ck_principal_login_name_lowercase")
        ),
    )
    op.create_table(
        "membership",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("principal_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_membership")),
        sa.CheckConstraint("role IN ('administrator', 'user')", name=op.f("ck_membership_role")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_membership_tenant_id_id")),
        sa.UniqueConstraint("principal_id", name=op.f("uq_membership_principal_id")),
    )
    op.create_index(
        op.f("ix_membership_tenant_id"),
        "membership",
        ["tenant_id"],
        unique=False,
    )
    op.create_table(
        "credential",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("principal_id", sa.Uuid(), nullable=False),
        sa.Column("secret_hash", sa.String(), nullable=False),
        sa.Column("algorithm", sa.String(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_credential")),
        sa.CheckConstraint("algorithm IN ('argon2id')", name=op.f("ck_credential_algorithm")),
        sa.UniqueConstraint("principal_id", name=op.f("uq_credential_principal_id")),
    )
    op.create_table(
        "session",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("principal_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(), nullable=False),
        sa.Column("auth_mode", sa.Text(), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_session")),
        sa.CheckConstraint("auth_mode IN ('local', 'oidc')", name=op.f("ck_session_auth_mode")),
    )
    op.create_index(
        op.f("ix_session_token_hash"),
        "session",
        ["token_hash"],
        unique=True,
    )
    op.create_index(
        op.f("ix_session_principal_id"),
        "session",
        ["principal_id"],
        unique=False,
    )
    op.create_table(
        "personal_access_token",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("principal_id", sa.Uuid(), nullable=False),
        sa.Column("token_prefix", sa.String(), nullable=False),
        sa.Column("secret_hash", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("scopes", sa.String(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_personal_access_token")),
        sa.CheckConstraint(
            "scopes ~ '^(read|write|admin|sensitive)(,(read|write|admin|sensitive))*$'",
            name=op.f("ck_personal_access_token_scopes"),
        ),
    )
    op.create_index(
        op.f("ix_personal_access_token_token_prefix"),
        "personal_access_token",
        ["token_prefix"],
        unique=True,
    )
    op.create_index(
        op.f("ix_personal_access_token_principal_id"),
        "personal_access_token",
        ["principal_id"],
        unique=False,
    )
    op.create_table(
        "oidc_login",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("state_hash", sa.String(), nullable=False),
        sa.Column("binding_hash", sa.String(), nullable=False),
        sa.Column("nonce", sa.String(), nullable=False),
        sa.Column("code_verifier", sa.String(), nullable=False),
        sa.Column("claiming", sa.Boolean(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_oidc_login")),
    )
    op.create_index(
        op.f("ix_oidc_login_state_hash"),
        "oidc_login",
        ["state_hash"],
        unique=True,
    )
    op.create_table(
        "mcp_oauth_state",
        sa.Column("collection", sa.Text(), nullable=False),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("value", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("ttl", sa.Double(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("collection", "key", name=op.f("pk_mcp_oauth_state")),
    )
    op.create_index(
        op.f("idx_mcp_oauth_state_expires_at"),
        "mcp_oauth_state",
        ["expires_at"],
        unique=False,
        postgresql_where=sa.text("expires_at IS NOT NULL"),
    )
    op.create_table(
        "security_event",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("event_type", sa.String(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=True),
        sa.Column("principal_id", sa.Uuid(), nullable=True),
        sa.Column("principal_kind", sa.String(), nullable=True),
        sa.Column("principal_subject", sa.String(), nullable=True),
        sa.Column("client_address", sa.String(), nullable=True),
        sa.Column("target", sa.String(), nullable=True),
        sa.Column("detail", sa.String(length=500), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_security_event")),
        sa.CheckConstraint(
            (
                "principal_kind IN ('anon', 'session', 'internal', 'pat:read', 'pat:write', "
                "'mcp:read', 'mcp:write')"
            ),
            name=op.f("ck_security_event_principal_kind"),
        ),
        sa.CheckConstraint(
            "event_type ~ '^[a-z]+(\\.[a-z_]+)+$'", name=op.f("ck_security_event_event_type_shape")
        ),
    )
    op.create_index(
        op.f("ix_security_event_occurred_at"),
        "security_event",
        ["occurred_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_security_event_event_type"),
        "security_event",
        ["event_type"],
        unique=False,
    )
    op.create_index(
        op.f("ix_security_event_tenant_id"),
        "security_event",
        ["tenant_id"],
        unique=False,
    )
    op.create_table(
        "instance_settings",
        # The singleton's key is always 1: no sequence behind it.
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("interface_language", sa.String(), nullable=False),
        sa.Column("date_style", sa.Text(), nullable=False),
        sa.Column("hour_cycle", sa.Text(), nullable=False),
        sa.Column("backup_frequency", sa.Text(), server_default=sa.text("'daily'"), nullable=False),
        sa.Column("backup_time_utc", sa.Time(), server_default=sa.text("'03:00'"), nullable=False),
        sa.Column("backup_keep", sa.Integer(), server_default=sa.text("14"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_instance_settings")),
        sa.CheckConstraint(
            "date_style IN ('locale', 'short', 'medium', 'long', 'full')",
            name=op.f("ck_instance_settings_date_style"),
        ),
        sa.CheckConstraint(
            "hour_cycle IN ('locale', 'h12', 'h23')", name=op.f("ck_instance_settings_hour_cycle")
        ),
        sa.CheckConstraint(
            "backup_frequency IN ('off', 'daily', 'weekly')",
            name=op.f("ck_instance_settings_backup_frequency"),
        ),
        sa.CheckConstraint("id = 1", name=op.f("ck_instance_settings_singleton")),
        sa.CheckConstraint(
            "backup_keep > 0", name=op.f("ck_instance_settings_backup_keep_positive")
        ),
    )
    op.create_table(
        "tenant_settings",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column(
            "formatting_locale", sa.Text(), server_default=sa.text("'en-AU'"), nullable=False
        ),
        sa.Column("time_zone", sa.Text(), server_default=sa.text("'UTC'"), nullable=False),
        sa.Column("reference_currency", sa.Text(), nullable=True),
        sa.Column("asset_tag_auto", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("asset_tag_prefix", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column(
            "asset_tag_digits", sa.SmallInteger(), server_default=sa.text("5"), nullable=False
        ),
        sa.Column("asset_tag_next", sa.BigInteger(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "digest_frequency", sa.Text(), server_default=sa.text("'weekly'"), nullable=False
        ),
        sa.Column("digest_weekday", sa.SmallInteger(), server_default=sa.text("1"), nullable=False),
        sa.Column("digest_time", sa.Time(), server_default=sa.text("'08:00'"), nullable=False),
        sa.Column(
            "coverage_window_days", sa.Integer(), server_default=sa.text("90"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("tenant_id", name=op.f("pk_tenant_settings")),
        sa.CheckConstraint(
            "digest_frequency IN ('off', 'daily', 'weekly')",
            name=op.f("ck_tenant_settings_digest_frequency"),
        ),
        sa.CheckConstraint(
            "reference_currency ~ '^[A-Z]{3}$'",
            name=op.f("ck_tenant_settings_reference_currency_code"),
        ),
        sa.CheckConstraint(
            "asset_tag_digits BETWEEN 1 AND 12",
            name=op.f("ck_tenant_settings_asset_tag_digits_range"),
        ),
        sa.CheckConstraint(
            "asset_tag_next >= 1", name=op.f("ck_tenant_settings_asset_tag_next_positive")
        ),
        sa.CheckConstraint(
            "digest_weekday BETWEEN 1 AND 7", name=op.f("ck_tenant_settings_digest_weekday_range")
        ),
        sa.CheckConstraint(
            "coverage_window_days > 0", name=op.f("ck_tenant_settings_coverage_window_positive")
        ),
    )
    op.create_table(
        "backup_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_backup_runs")),
        sa.CheckConstraint(
            "status IN ('running', 'succeeded', 'failed')", name=op.f("ck_backup_runs_status")
        ),
        sa.CheckConstraint(
            "(status = 'running') = (finished_at IS NULL)",
            name=op.f("ck_backup_runs_finished_when_done"),
        ),
        sa.CheckConstraint(
            "finished_at >= started_at", name=op.f("ck_backup_runs_finished_not_before_started")
        ),
        sa.CheckConstraint(
            "status <> 'succeeded' OR error IS NULL",
            name=op.f("ck_backup_runs_no_error_when_succeeded"),
        ),
        sa.CheckConstraint(
            "size_bytes IS NULL OR status = 'succeeded'",
            name=op.f("ck_backup_runs_size_when_succeeded"),
        ),
        sa.CheckConstraint("size_bytes >= 0", name=op.f("ck_backup_runs_size_non_negative")),
    )
    op.create_index(
        op.f("ix_backup_runs_started_at"),
        "backup_runs",
        ["started_at"],
        unique=False,
    )
    op.create_table(
        "people",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("membership_id", sa.Uuid(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_people")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_people_tenant_id_id")),
        sa.UniqueConstraint(
            "tenant_id", "membership_id", name=op.f("uq_people_tenant_id_membership_id")
        ),
    )
    op.create_table(
        "places",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("parent_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_places")),
        sa.CheckConstraint(
            "kind IN ('site', 'room', 'rack', 'shelf', 'box', 'other')", name=op.f("ck_places_kind")
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_places_tenant_id_id")),
        sa.CheckConstraint("parent_id <> id", name=op.f("ck_places_not_own_parent")),
    )
    op.create_index(
        op.f("uq_places_path"),
        "places",
        ["tenant_id", "parent_id", sa.text("lower(name)")],
        unique=True,
        postgresql_nulls_not_distinct=True,
    )
    op.create_table(
        "sections",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("system_features", sa.Boolean(), nullable=False),
        sa.Column("default_primary_assignee", sa.Text(), nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sections")),
        sa.CheckConstraint(
            "default_primary_assignee IN ('person', 'place')",
            name=op.f("ck_sections_default_primary_assignee"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_sections_tenant_id_id")),
        sa.UniqueConstraint("tenant_id", "key", name=op.f("uq_sections_tenant_id_key")),
    )
    op.create_table(
        "categories",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("section_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("tags_by_default", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_categories")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_categories_tenant_id_id")),
        sa.UniqueConstraint(
            "tenant_id", "section_id", "id", name=op.f("uq_categories_tenant_id_section_id_id")
        ),
    )
    op.create_index(
        op.f("uq_categories_name"),
        "categories",
        ["tenant_id", "section_id", sa.text("lower(name)")],
        unique=True,
    )
    op.create_table(
        "parties",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_parties")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_parties_tenant_id_id")),
    )
    op.create_index(
        op.f("uq_parties_name"),
        "parties",
        ["tenant_id", sa.text("lower(name)")],
        unique=True,
    )
    op.create_table(
        "products",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("manufacturer_party_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("model_number", sa.Text(), nullable=True),
        sa.Column("default_category_id", sa.Uuid(), nullable=True),
        sa.Column("end_of_life_on", sa.Date(), nullable=True),
        sa.Column("end_of_life_on_latest", sa.Date(), nullable=True),
        sa.Column(
            "end_of_life_precision", sa.Text(), server_default=sa.text("'unknown'"), nullable=False
        ),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_products")),
        sa.CheckConstraint(
            "end_of_life_precision IN ('exact', 'approximate', 'unknown')",
            name=op.f("ck_products_end_of_life_precision"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_products_tenant_id_id")),
        sa.CheckConstraint(
            (
                "(end_of_life_precision = 'unknown' AND end_of_life_on IS NULL AND "
                "end_of_life_on_latest IS NULL) OR (end_of_life_precision = 'exact' AND "
                "end_of_life_on IS NOT NULL AND end_of_life_on_latest IS NOT NULL AND "
                "end_of_life_on_latest = end_of_life_on) OR (end_of_life_precision = "
                "'approximate' AND end_of_life_on IS NOT NULL AND end_of_life_on_latest IS NOT "
                "NULL AND end_of_life_on_latest > end_of_life_on)"
            ),
            name=op.f("ck_products_end_of_life_date_shape"),
        ),
    )
    op.create_index(
        op.f("uq_products_identity"),
        "products",
        [
            "tenant_id",
            "manufacturer_party_id",
            sa.text("lower(name)"),
            sa.text("lower(model_number)"),
        ],
        unique=True,
        postgresql_nulls_not_distinct=True,
    )
    op.create_table(
        "product_slots",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("slot_type", sa.Text(), nullable=True),
        sa.Column("sort_order", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_product_slots")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_product_slots_tenant_id_id")),
    )
    op.create_index(
        op.f("uq_product_slots_name"),
        "product_slots",
        ["tenant_id", "product_id", sa.text("lower(name)")],
        unique=True,
    )
    op.create_table(
        "fields",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("target", sa.Text(), nullable=False),
        sa.Column("data_type", sa.Text(), nullable=False),
        sa.Column("unit", sa.Text(), nullable=True),
        sa.Column("options", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fields")),
        sa.CheckConstraint("target IN ('product')", name=op.f("ck_fields_target")),
        sa.CheckConstraint(
            "data_type IN ('text', 'number', 'yes_no', 'date', 'select')",
            name=op.f("ck_fields_data_type"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_fields_tenant_id_id")),
        sa.UniqueConstraint("tenant_id", "target", "key", name=op.f("uq_fields_key")),
        sa.UniqueConstraint(
            "tenant_id", "id", "data_type", name=op.f("uq_fields_tenant_id_id_data_type")
        ),
        sa.CheckConstraint(
            "(data_type = 'select') = (options IS NOT NULL)",
            name=op.f("ck_fields_options_for_select"),
        ),
        sa.CheckConstraint(
            (
                "CASE WHEN options IS NULL THEN true WHEN jsonb_typeof(options) = 'array' THEN "
                "jsonb_array_length(options) > 0 AND NOT jsonb_path_exists(options, 'strict "
                '$[*] ? (@.type() != "string")\') ELSE false END'
            ),
            name=op.f("ck_fields_options_is_a_list"),
        ),
        sa.CheckConstraint(
            "unit IS NULL OR data_type = 'number'", name=op.f("ck_fields_unit_for_number")
        ),
    )
    op.create_table(
        "product_field_values",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("field_id", sa.Uuid(), nullable=False),
        sa.Column("data_type", sa.Text(), nullable=False),
        sa.Column("value_text", sa.Text(), nullable=True),
        sa.Column("value_number", sa.Numeric(), nullable=True),
        sa.Column("value_unit", sa.Text(), nullable=True),
        sa.Column("value_bool", sa.Boolean(), nullable=True),
        sa.Column("value_date", sa.Date(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_product_field_values")),
        sa.CheckConstraint(
            "data_type IN ('text', 'number', 'yes_no', 'date', 'select')",
            name=op.f("ck_product_field_values_data_type"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_product_field_values_tenant_id_id")),
        sa.UniqueConstraint(
            "tenant_id",
            "product_id",
            "field_id",
            name=op.f("uq_product_field_values_product_field"),
        ),
        sa.CheckConstraint(
            "num_nonnulls(value_text, value_number, value_bool, value_date) = 1",
            name=op.f("ck_product_field_values_one_value"),
        ),
        sa.CheckConstraint(
            (
                "(data_type IN ('text', 'select') AND value_text IS NOT NULL) OR (data_type = "
                "'number' AND value_number IS NOT NULL) OR (data_type = 'yes_no' AND "
                "value_bool IS NOT NULL) OR (data_type = 'date' AND value_date IS NOT NULL)"
            ),
            name=op.f("ck_product_field_values_value_matches_type"),
        ),
        sa.CheckConstraint(
            "value_unit IS NULL OR value_number IS NOT NULL",
            name=op.f("ck_product_field_values_unit_with_number"),
        ),
    )
    op.create_table(
        "items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("section_id", sa.Uuid(), nullable=False),
        sa.Column("category_id", sa.Uuid(), nullable=True),
        sa.Column("form", sa.Text(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.Text(), nullable=True),
        sa.Column("serial", sa.Text(), nullable=True),
        sa.Column("unit_count", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("stage", sa.Text(), nullable=False),
        sa.Column("disposition", sa.Text(), nullable=True),
        sa.Column("condition", sa.Text(), server_default=sa.text("'unknown'"), nullable=False),
        sa.Column("visible_early", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("last_verified_on", sa.Date(), nullable=True),
        sa.Column("original_purchase_on", sa.Date(), nullable=True),
        sa.Column("original_purchase_on_latest", sa.Date(), nullable=True),
        sa.Column(
            "original_purchase_precision",
            sa.Text(),
            server_default=sa.text("'unknown'"),
            nullable=False,
        ),
        sa.Column("manufactured_on", sa.Date(), nullable=True),
        sa.Column("manufactured_on_latest", sa.Date(), nullable=True),
        sa.Column(
            "manufactured_precision", sa.Text(), server_default=sa.text("'unknown'"), nullable=False
        ),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_items")),
        sa.CheckConstraint("form IN ('device', 'assembly', 'part')", name=op.f("ck_items_form")),
        sa.CheckConstraint(
            (
                "stage IN ('planned', 'ordered', 'in_transit', 'in_hand', 'building', "
                "'in_service', 'retired', 'disposed')"
            ),
            name=op.f("ck_items_stage"),
        ),
        sa.CheckConstraint(
            "disposition IN ('sold', 'given_away', 'recycled', 'lost', 'returned_in_claim')",
            name=op.f("ck_items_disposition"),
        ),
        sa.CheckConstraint(
            "condition IN ('working', 'degraded', 'failed', 'unknown')",
            name=op.f("ck_items_condition"),
        ),
        sa.CheckConstraint(
            "original_purchase_precision IN ('exact', 'approximate', 'unknown')",
            name=op.f("ck_items_original_purchase_precision"),
        ),
        sa.CheckConstraint(
            "manufactured_precision IN ('exact', 'approximate', 'unknown')",
            name=op.f("ck_items_manufactured_precision"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_items_tenant_id_id")),
        sa.CheckConstraint("unit_count >= 1", name=op.f("ck_items_unit_count_positive")),
        sa.CheckConstraint("unit_count = 1 OR form = 'part'", name=op.f("ck_items_kit_is_a_part")),
        sa.CheckConstraint(
            (
                "form <> 'assembly' OR (serial IS NULL AND product_id IS NULL AND unit_count = "
                "1 AND original_purchase_precision = 'unknown' AND manufactured_precision = "
                "'unknown')"
            ),
            name=op.f("ck_items_assembly_has_no_identity"),
        ),
        sa.CheckConstraint(
            "stage <> 'building' OR form = 'assembly'",
            name=op.f("ck_items_building_is_for_assemblies"),
        ),
        sa.CheckConstraint(
            (
                "(stage = 'disposed' AND disposition IS NOT NULL) OR (stage <> 'disposed' AND "
                "disposition IS NULL)"
            ),
            name=op.f("ck_items_disposition_matches_stage"),
        ),
        sa.CheckConstraint(
            (
                "(original_purchase_precision = 'unknown' AND original_purchase_on IS NULL AND "
                "original_purchase_on_latest IS NULL) OR (original_purchase_precision = "
                "'exact' AND original_purchase_on IS NOT NULL AND original_purchase_on_latest "
                "IS NOT NULL AND original_purchase_on_latest = original_purchase_on) OR "
                "(original_purchase_precision = 'approximate' AND original_purchase_on IS NOT "
                "NULL AND original_purchase_on_latest IS NOT NULL AND "
                "original_purchase_on_latest > original_purchase_on)"
            ),
            name=op.f("ck_items_original_purchase_date_shape"),
        ),
        sa.CheckConstraint(
            (
                "(manufactured_precision = 'unknown' AND manufactured_on IS NULL AND "
                "manufactured_on_latest IS NULL) OR (manufactured_precision = 'exact' AND "
                "manufactured_on IS NOT NULL AND manufactured_on_latest IS NOT NULL AND "
                "manufactured_on_latest = manufactured_on) OR (manufactured_precision = "
                "'approximate' AND manufactured_on IS NOT NULL AND manufactured_on_latest IS "
                "NOT NULL AND manufactured_on_latest > manufactured_on)"
            ),
            name=op.f("ck_items_manufactured_date_shape"),
        ),
    )
    op.create_index(
        op.f("ix_items_section_stage"),
        "items",
        ["tenant_id", "section_id", "stage"],
        unique=False,
    )
    op.create_index(
        op.f("ix_items_serial"),
        "items",
        ["tenant_id", "serial"],
        unique=False,
    )
    op.create_index(
        op.f("ix_items_product_id"),
        "items",
        ["tenant_id", "product_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_items_name"),
        "items",
        ["tenant_id", sa.text("lower(name)")],
        unique=False,
    )
    op.create_table(
        "item_slots",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("product_slot_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("slot_type", sa.Text(), nullable=True),
        sa.Column("sort_order", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_item_slots")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_item_slots_tenant_id_id")),
        sa.UniqueConstraint(
            "tenant_id", "item_id", "id", name=op.f("uq_item_slots_tenant_id_item_id_id")
        ),
    )
    op.create_index(
        op.f("uq_item_slots_name"),
        "item_slots",
        ["tenant_id", "item_id", sa.text("lower(name)")],
        unique=True,
        postgresql_where=sa.text("removed_at IS NULL"),
    )
    op.create_table(
        "asset_tags",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("tag", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("origin", sa.Text(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=True),
        sa.Column("changeset_id", sa.Uuid(), nullable=True),
        sa.Column("changeset_local_id", sa.Text(), nullable=True),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_asset_tags")),
        sa.CheckConstraint(
            "state IN ('reserved', 'assigned', 'retired')", name=op.f("ck_asset_tags_state")
        ),
        sa.CheckConstraint("origin IN ('auto', 'explicit')", name=op.f("ck_asset_tags_origin")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_asset_tags_tenant_id_id")),
        sa.CheckConstraint("btrim(tag) <> ''", name=op.f("ck_asset_tags_tag_not_blank")),
        sa.CheckConstraint(
            "(state = 'reserved') = (changeset_id IS NOT NULL)",
            name=op.f("ck_asset_tags_reserved_by_changeset"),
        ),
        sa.CheckConstraint(
            "(state = 'reserved') = (item_id IS NULL)",
            name=op.f("ck_asset_tags_reserved_has_no_item"),
        ),
        sa.CheckConstraint(
            "(state = 'reserved') = (changeset_local_id IS NOT NULL)",
            name=op.f("ck_asset_tags_reserved_local_id"),
        ),
        sa.CheckConstraint(
            "state <> 'reserved' OR origin = 'explicit'",
            name=op.f("ck_asset_tags_reserved_is_explicit"),
        ),
        sa.CheckConstraint(
            "(state = 'retired') = (retired_at IS NOT NULL)",
            name=op.f("ck_asset_tags_retired_has_time"),
        ),
    )
    op.create_index(
        op.f("uq_asset_tags_tag"),
        "asset_tags",
        ["tenant_id", sa.text("lower(tag)")],
        unique=True,
    )
    op.create_index(
        op.f("uq_asset_tags_current"),
        "asset_tags",
        ["tenant_id", "item_id"],
        unique=True,
        postgresql_where=sa.text("state = 'assigned'"),
    )
    op.create_index(
        op.f("uq_asset_tags_one_per_draft_record"),
        "asset_tags",
        ["tenant_id", "changeset_id", "changeset_local_id"],
        unique=True,
        postgresql_where=sa.text("state = 'reserved'"),
    )
    op.create_index(
        op.f("ix_asset_tags_changeset_id"),
        "asset_tags",
        ["tenant_id", "changeset_id"],
        unique=False,
    )
    op.create_table(
        "events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("occurred_at", sa.Date(), nullable=True),
        sa.Column("occurred_at_latest", sa.Date(), nullable=True),
        sa.Column(
            "occurred_precision", sa.Text(), server_default=sa.text("'unknown'"), nullable=False
        ),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("operation_id", sa.Uuid(), nullable=False),
        sa.Column("seq", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("system_item_id", sa.Uuid(), nullable=True),
        sa.Column("from_stage", sa.Text(), nullable=True),
        sa.Column("to_stage", sa.Text(), nullable=True),
        sa.Column("to_disposition", sa.Text(), nullable=True),
        sa.Column("from_condition", sa.Text(), nullable=True),
        sa.Column("to_condition", sa.Text(), nullable=True),
        sa.Column("from_section_id", sa.Uuid(), nullable=True),
        sa.Column("to_section_id", sa.Uuid(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_events")),
        sa.CheckConstraint(
            (
                "type IN ('installed', 'removed', 'moved', 'linked', 'unlinked', 'placed', "
                "'ownership_changed', 'assignment_changed', 'support_started', "
                "'support_ended', 'role_changed', 'stage_changed', 'condition_changed', "
                "'section_changed', 'verified', 'rebuilt', 'note')"
            ),
            name=op.f("ck_events_type"),
        ),
        sa.CheckConstraint(
            "occurred_precision IN ('exact', 'approximate', 'unknown')",
            name=op.f("ck_events_occurred_precision"),
        ),
        sa.CheckConstraint(
            (
                "from_stage IN ('planned', 'ordered', 'in_transit', 'in_hand', 'building', "
                "'in_service', 'retired', 'disposed')"
            ),
            name=op.f("ck_events_from_stage"),
        ),
        sa.CheckConstraint(
            (
                "to_stage IN ('planned', 'ordered', 'in_transit', 'in_hand', 'building', "
                "'in_service', 'retired', 'disposed')"
            ),
            name=op.f("ck_events_to_stage"),
        ),
        sa.CheckConstraint(
            "to_disposition IN ('sold', 'given_away', 'recycled', 'lost', 'returned_in_claim')",
            name=op.f("ck_events_to_disposition"),
        ),
        sa.CheckConstraint(
            "from_condition IN ('working', 'degraded', 'failed', 'unknown')",
            name=op.f("ck_events_from_condition"),
        ),
        sa.CheckConstraint(
            "to_condition IN ('working', 'degraded', 'failed', 'unknown')",
            name=op.f("ck_events_to_condition"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_events_tenant_id_id")),
        sa.UniqueConstraint(
            "tenant_id", "item_id", "id", name=op.f("uq_events_tenant_id_item_id_id")
        ),
        sa.CheckConstraint(
            (
                "(occurred_precision = 'unknown' AND occurred_at IS NULL AND "
                "occurred_at_latest IS NULL) OR (occurred_precision = 'exact' AND occurred_at "
                "IS NOT NULL AND occurred_at_latest IS NOT NULL AND occurred_at_latest = "
                "occurred_at) OR (occurred_precision = 'approximate' AND occurred_at IS NOT "
                "NULL AND occurred_at_latest IS NOT NULL AND occurred_at_latest > occurred_at)"
            ),
            name=op.f("ck_events_occurred_date_shape"),
        ),
        sa.UniqueConstraint(
            "tenant_id", "operation_id", "seq", name=op.f("uq_events_operation_seq")
        ),
        sa.CheckConstraint("seq >= 0", name=op.f("ck_events_seq_non_negative")),
        sa.CheckConstraint(
            "(type = 'stage_changed') = (to_stage IS NOT NULL)",
            name=op.f("ck_events_stage_change_shape"),
        ),
        sa.CheckConstraint(
            "type = 'stage_changed' OR (from_stage IS NULL AND to_disposition IS NULL)",
            name=op.f("ck_events_stage_fields_only_on_stage_change"),
        ),
        sa.CheckConstraint(
            "(to_stage IS NOT DISTINCT FROM 'disposed') = (to_disposition IS NOT NULL)",
            name=op.f("ck_events_disposition_with_disposal"),
        ),
        sa.CheckConstraint(
            "system_item_id <> item_id", name=op.f("ck_events_system_is_another_item")
        ),
        sa.CheckConstraint(
            "(type = 'condition_changed') = (to_condition IS NOT NULL)",
            name=op.f("ck_events_condition_change_shape"),
        ),
        sa.CheckConstraint(
            "type = 'condition_changed' OR from_condition IS NULL",
            name=op.f("ck_events_condition_fields_only_on_condition_change"),
        ),
        sa.CheckConstraint(
            (
                "(type = 'section_changed') = (to_section_id IS NOT NULL) AND (type = "
                "'section_changed') = (from_section_id IS NOT NULL)"
            ),
            name=op.f("ck_events_section_change_shape"),
        ),
        sa.CheckConstraint(
            "type <> 'note' OR notes IS NOT NULL", name=op.f("ck_events_note_has_text")
        ),
    )
    op.create_index(
        op.f("ix_events_item"),
        "events",
        ["tenant_id", "item_id", "occurred_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_events_system"),
        "events",
        ["tenant_id", "system_item_id", "occurred_at"],
        unique=False,
    )
    op.create_table(
        "corrections",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("entity_type", sa.Text(), nullable=False),
        sa.Column("entity_id", sa.Uuid(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("before", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("after", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("operation_id", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_corrections")),
        sa.CheckConstraint(
            (
                "entity_type IN ('items', 'item_slots', 'asset_tags', 'events', "
                "'installations', 'placements', 'links', 'lineage', 'ownerships', "
                "'assignments', 'support_periods', 'role_periods', 'disposals', "
                "'acquisitions', 'acquisition_lines', 'acquisition_line_items', 'coverages', "
                "'coverage_items', 'coverage_usage_limits', 'cases', 'claims', 'case_entries', "
                "'case_costs', 'external_references', 'people', 'places', 'parties', "
                "'products')"
            ),
            name=op.f("ck_corrections_entity_type"),
        ),
        sa.CheckConstraint("kind IN ('amended', 'removed')", name=op.f("ck_corrections_kind")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_corrections_tenant_id_id")),
        sa.CheckConstraint(
            "(kind = 'removed') = (after IS NULL)", name=op.f("ck_corrections_removed_has_no_after")
        ),
        sa.CheckConstraint(
            "entity_type <> 'items' OR item_id IS NOT DISTINCT FROM entity_id",
            name=op.f("ck_corrections_item_is_itself"),
        ),
    )
    op.create_index(
        op.f("ix_corrections_entity"),
        "corrections",
        ["tenant_id", "entity_type", "entity_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_corrections_item"),
        "corrections",
        ["tenant_id", "item_id"],
        unique=False,
    )
    op.create_table(
        "installations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("parent_item_id", sa.Uuid(), nullable=False),
        sa.Column("slot_id", sa.Uuid(), nullable=True),
        sa.Column("purpose", sa.Text(), nullable=True),
        sa.Column("opened_event_id", sa.Uuid(), nullable=False),
        sa.Column("closed_event_id", sa.Uuid(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_installations")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_installations_tenant_id_id")),
        sa.UniqueConstraint(
            "tenant_id", "item_id", "id", name=op.f("uq_installations_tenant_id_item_id_id")
        ),
        sa.UniqueConstraint(
            "tenant_id", "opened_event_id", name=op.f("uq_installations_opened_event")
        ),
        sa.UniqueConstraint(
            "tenant_id", "closed_event_id", name=op.f("uq_installations_closed_event")
        ),
        sa.CheckConstraint(
            "item_id <> parent_item_id", name=op.f("ck_installations_not_in_itself")
        ),
        sa.CheckConstraint(
            "closed_event_id <> opened_event_id",
            name=op.f("ck_installations_closed_by_another_event"),
        ),
    )
    op.create_index(
        op.f("uq_installations_one_open"),
        "installations",
        ["tenant_id", "item_id"],
        unique=True,
        postgresql_where=sa.text("closed_event_id IS NULL"),
    )
    op.create_index(
        op.f("uq_installations_slot_open"),
        "installations",
        ["tenant_id", "slot_id"],
        unique=True,
        postgresql_where=sa.text("closed_event_id IS NULL AND slot_id IS NOT NULL"),
    )
    op.create_index(
        op.f("ix_installations_parent_open"),
        "installations",
        ["tenant_id", "parent_item_id"],
        unique=False,
        postgresql_where=sa.text("closed_event_id IS NULL"),
    )
    op.create_index(
        op.f("ix_installations_parent"),
        "installations",
        ["tenant_id", "parent_item_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_installations_item"),
        "installations",
        ["tenant_id", "item_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_installations_slot"),
        "installations",
        ["tenant_id", "slot_id"],
        unique=False,
    )
    op.create_table(
        "placements",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("place_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Text(), nullable=True),
        sa.Column("opened_event_id", sa.Uuid(), nullable=False),
        sa.Column("closed_event_id", sa.Uuid(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_placements")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_placements_tenant_id_id")),
        sa.CheckConstraint(
            "closed_event_id <> opened_event_id", name=op.f("ck_placements_closed_by_another_event")
        ),
    )
    op.create_index(
        op.f("uq_placements_one_open"),
        "placements",
        ["tenant_id", "item_id"],
        unique=True,
        postgresql_where=sa.text("closed_event_id IS NULL"),
    )
    op.create_index(
        op.f("ix_placements_place_open"),
        "placements",
        ["tenant_id", "place_id"],
        unique=False,
        postgresql_where=sa.text("closed_event_id IS NULL"),
    )
    op.create_index(
        op.f("ix_placements_item"),
        "placements",
        ["tenant_id", "item_id"],
        unique=False,
    )
    op.create_table(
        "links",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("from_item_id", sa.Uuid(), nullable=False),
        sa.Column("to_item_id", sa.Uuid(), nullable=False),
        sa.Column("from_slot_id", sa.Uuid(), nullable=True),
        sa.Column("to_slot_id", sa.Uuid(), nullable=True),
        sa.Column("opened_event_id", sa.Uuid(), nullable=False),
        sa.Column("closed_event_id", sa.Uuid(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_links")),
        sa.CheckConstraint(
            (
                "type IN ('used_with', 'attached_to', 'connected_to', 'uplinks_to', "
                "'powered_by', 'reserved_for')"
            ),
            name=op.f("ck_links_type"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_links_tenant_id_id")),
        sa.CheckConstraint("from_item_id <> to_item_id", name=op.f("ck_links_not_to_itself")),
        sa.CheckConstraint(
            (
                "(type IN ('attached_to', 'connected_to', 'uplinks_to', 'powered_by') OR "
                "to_slot_id IS NULL) AND (type IN ('attached_to', 'uplinks_to') OR "
                "from_slot_id IS NULL)"
            ),
            name=op.f("ck_links_ports_by_type"),
        ),
        sa.CheckConstraint(
            "closed_event_id <> opened_event_id", name=op.f("ck_links_closed_by_another_event")
        ),
    )
    op.create_index(
        op.f("uq_links_one_open_attachment"),
        "links",
        ["tenant_id", "from_item_id"],
        unique=True,
        postgresql_where=sa.text("type = 'attached_to' AND closed_event_id IS NULL"),
    )
    op.create_index(
        op.f("uq_links_one_open_reservation"),
        "links",
        ["tenant_id", "from_item_id"],
        unique=True,
        postgresql_where=sa.text("type = 'reserved_for' AND closed_event_id IS NULL"),
    )
    op.create_index(
        op.f("uq_links_no_duplicate_open"),
        "links",
        ["tenant_id", "type", "from_item_id", "to_item_id", "from_slot_id", "to_slot_id"],
        unique=True,
        postgresql_nulls_not_distinct=True,
        postgresql_where=sa.text("closed_event_id IS NULL"),
    )
    op.create_index(
        op.f("uq_links_to_slot_open"),
        "links",
        ["tenant_id", "to_slot_id", "type"],
        unique=True,
        postgresql_where=sa.text("closed_event_id IS NULL AND to_slot_id IS NOT NULL"),
    )
    op.create_index(
        op.f("uq_links_from_slot_open"),
        "links",
        ["tenant_id", "from_slot_id", "type"],
        unique=True,
        postgresql_where=sa.text("closed_event_id IS NULL AND from_slot_id IS NOT NULL"),
    )
    op.create_index(
        op.f("ix_links_from_open"),
        "links",
        ["tenant_id", "from_item_id", "type"],
        unique=False,
        postgresql_where=sa.text("closed_event_id IS NULL"),
    )
    op.create_index(
        op.f("ix_links_to_open"),
        "links",
        ["tenant_id", "to_item_id", "type"],
        unique=False,
        postgresql_where=sa.text("closed_event_id IS NULL"),
    )
    op.create_table(
        "lineage",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("predecessor_item_id", sa.Uuid(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_lineage")),
        sa.CheckConstraint(
            "type IN ('replacement_for', 'harvested_from')", name=op.f("ck_lineage_type")
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_lineage_tenant_id_id")),
        sa.UniqueConstraint("tenant_id", "item_id", "type", name=op.f("uq_lineage_item_type")),
        sa.CheckConstraint(
            "item_id <> predecessor_item_id", name=op.f("ck_lineage_not_its_own_predecessor")
        ),
    )
    op.create_index(
        op.f("uq_lineage_one_replacement"),
        "lineage",
        ["tenant_id", "predecessor_item_id"],
        unique=True,
        postgresql_where=sa.text("type = 'replacement_for'"),
    )
    op.create_index(
        op.f("ix_lineage_predecessor"),
        "lineage",
        ["tenant_id", "predecessor_item_id"],
        unique=False,
    )
    op.create_table(
        "ownerships",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("person_id", sa.Uuid(), nullable=False),
        sa.Column("opened_event_id", sa.Uuid(), nullable=False),
        sa.Column("closed_event_id", sa.Uuid(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ownerships")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_ownerships_tenant_id_id")),
        sa.CheckConstraint(
            "closed_event_id <> opened_event_id", name=op.f("ck_ownerships_closed_by_another_event")
        ),
    )
    op.create_index(
        op.f("uq_ownerships_one_open"),
        "ownerships",
        ["tenant_id", "item_id"],
        unique=True,
        postgresql_where=sa.text("closed_event_id IS NULL"),
    )
    op.create_index(
        op.f("ix_ownerships_person_open"),
        "ownerships",
        ["tenant_id", "person_id"],
        unique=False,
        postgresql_where=sa.text("closed_event_id IS NULL"),
    )
    op.create_index(
        op.f("ix_ownerships_item"),
        "ownerships",
        ["tenant_id", "item_id"],
        unique=False,
    )
    op.create_table(
        "assignments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("person_id", sa.Uuid(), nullable=True),
        sa.Column("place_id", sa.Uuid(), nullable=True),
        sa.Column("opened_event_id", sa.Uuid(), nullable=False),
        sa.Column("closed_event_id", sa.Uuid(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_assignments")),
        sa.CheckConstraint("kind IN ('primary', 'secondary')", name=op.f("ck_assignments_kind")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_assignments_tenant_id_id")),
        sa.CheckConstraint(
            "num_nonnulls(person_id, place_id) = 1", name=op.f("ck_assignments_one_assignee")
        ),
        sa.CheckConstraint(
            "kind = 'primary' OR person_id IS NOT NULL",
            name=op.f("ck_assignments_secondary_is_a_person"),
        ),
        sa.CheckConstraint(
            "closed_event_id <> opened_event_id",
            name=op.f("ck_assignments_closed_by_another_event"),
        ),
    )
    op.create_index(
        op.f("uq_assignments_one_primary"),
        "assignments",
        ["tenant_id", "item_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'primary' AND closed_event_id IS NULL"),
    )
    op.create_index(
        op.f("uq_assignments_person_once"),
        "assignments",
        ["tenant_id", "item_id", "person_id"],
        unique=True,
        postgresql_where=sa.text("closed_event_id IS NULL AND person_id IS NOT NULL"),
    )
    op.create_index(
        op.f("ix_assignments_person_open"),
        "assignments",
        ["tenant_id", "person_id"],
        unique=False,
        postgresql_where=sa.text("closed_event_id IS NULL"),
    )
    op.create_index(
        op.f("ix_assignments_place_open"),
        "assignments",
        ["tenant_id", "place_id"],
        unique=False,
        postgresql_where=sa.text("closed_event_id IS NULL"),
    )
    op.create_index(
        op.f("ix_assignments_item"),
        "assignments",
        ["tenant_id", "item_id"],
        unique=False,
    )
    op.create_table(
        "support_periods",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("opened_event_id", sa.Uuid(), nullable=False),
        sa.Column("closed_event_id", sa.Uuid(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_support_periods")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_support_periods_tenant_id_id")),
        sa.CheckConstraint(
            "closed_event_id <> opened_event_id",
            name=op.f("ck_support_periods_closed_by_another_event"),
        ),
    )
    op.create_index(
        op.f("uq_support_periods_one_open"),
        "support_periods",
        ["tenant_id", "item_id"],
        unique=True,
        postgresql_where=sa.text("closed_event_id IS NULL"),
    )
    op.create_index(
        op.f("ix_support_periods_item"),
        "support_periods",
        ["tenant_id", "item_id"],
        unique=False,
    )
    op.create_table(
        "role_periods",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("opened_event_id", sa.Uuid(), nullable=False),
        sa.Column("closed_event_id", sa.Uuid(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_role_periods")),
        sa.CheckConstraint(
            "role IN ('desktop', 'laptop', 'server', 'headless_host', 'handheld', 'tablet')",
            name=op.f("ck_role_periods_role"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_role_periods_tenant_id_id")),
        sa.CheckConstraint(
            "closed_event_id <> opened_event_id",
            name=op.f("ck_role_periods_closed_by_another_event"),
        ),
    )
    op.create_index(
        op.f("uq_role_periods_one_open"),
        "role_periods",
        ["tenant_id", "item_id"],
        unique=True,
        postgresql_where=sa.text("closed_event_id IS NULL"),
    )
    op.create_index(
        op.f("ix_role_periods_item"),
        "role_periods",
        ["tenant_id", "item_id"],
        unique=False,
    )
    op.create_table(
        "disposals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("recipient_party_id", sa.Uuid(), nullable=True),
        sa.Column("proceeds_minor", sa.BigInteger(), nullable=True),
        sa.Column("proceeds_currency", sa.Text(), nullable=True),
        sa.Column("proceeds_ref_minor", sa.BigInteger(), nullable=True),
        sa.Column("proceeds_ref_currency", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_disposals")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_disposals_tenant_id_id")),
        sa.UniqueConstraint("tenant_id", "event_id", name=op.f("uq_disposals_event")),
        sa.CheckConstraint(
            "(proceeds_minor IS NULL) = (proceeds_currency IS NULL)",
            name=op.f("ck_disposals_proceeds_pair"),
        ),
        sa.CheckConstraint(
            "(proceeds_ref_minor IS NULL) = (proceeds_ref_currency IS NULL)",
            name=op.f("ck_disposals_proceeds_ref_pair"),
        ),
        sa.CheckConstraint(
            "proceeds_ref_currency <> proceeds_currency",
            name=op.f("ck_disposals_proceeds_ref_in_another_currency"),
        ),
        sa.CheckConstraint(
            "proceeds_minor <> 0 OR proceeds_ref_minor = 0",
            name=op.f("ck_disposals_proceeds_ref_zero_when_proceeds_zero"),
        ),
        sa.CheckConstraint(
            "proceeds_ref_minor IS NULL OR proceeds_minor IS NOT NULL",
            name=op.f("ck_disposals_proceeds_ref_needs_amount"),
        ),
        sa.CheckConstraint(
            "proceeds_minor >= 0 AND proceeds_ref_minor >= 0",
            name=op.f("ck_disposals_proceeds_non_negative"),
        ),
        sa.CheckConstraint(
            "proceeds_currency ~ '^[A-Z]{3}$' AND proceeds_ref_currency ~ '^[A-Z]{3}$'",
            name=op.f("ck_disposals_proceeds_currency_code"),
        ),
    )
    op.create_index(
        op.f("ix_disposals_item"),
        "disposals",
        ["tenant_id", "item_id"],
        unique=False,
    )
    op.create_table(
        "acquisitions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("acquired_on", sa.Date(), nullable=True),
        sa.Column("acquired_on_latest", sa.Date(), nullable=True),
        sa.Column(
            "acquired_precision", sa.Text(), server_default=sa.text("'unknown'"), nullable=False
        ),
        sa.Column("condition", sa.Text(), server_default=sa.text("'unknown'"), nullable=False),
        sa.Column("seller_party_id", sa.Uuid(), nullable=True),
        sa.Column("seller_type", sa.Text(), server_default=sa.text("'unknown'"), nullable=False),
        sa.Column("marketplace_party_id", sa.Uuid(), nullable=True),
        sa.Column("order_reference", sa.Text(), nullable=True),
        sa.Column("currency", sa.Text(), nullable=False),
        sa.Column("claim_id", sa.Uuid(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_acquisitions")),
        sa.CheckConstraint(
            "kind IN ('purchase', 'gift', 'trade', 'warranty_replacement', 'harvest')",
            name=op.f("ck_acquisitions_kind"),
        ),
        sa.CheckConstraint(
            "acquired_precision IN ('exact', 'approximate', 'unknown')",
            name=op.f("ck_acquisitions_acquired_precision"),
        ),
        sa.CheckConstraint(
            "condition IN ('new', 'used', 'refurbished', 'unknown')",
            name=op.f("ck_acquisitions_condition"),
        ),
        sa.CheckConstraint(
            "seller_type IN ('business', 'private', 'unknown')",
            name=op.f("ck_acquisitions_seller_type"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_acquisitions_tenant_id_id")),
        sa.CheckConstraint(
            (
                "(acquired_precision = 'unknown' AND acquired_on IS NULL AND "
                "acquired_on_latest IS NULL) OR (acquired_precision = 'exact' AND acquired_on "
                "IS NOT NULL AND acquired_on_latest IS NOT NULL AND acquired_on_latest = "
                "acquired_on) OR (acquired_precision = 'approximate' AND acquired_on IS NOT "
                "NULL AND acquired_on_latest IS NOT NULL AND acquired_on_latest > acquired_on)"
            ),
            name=op.f("ck_acquisitions_acquired_date_shape"),
        ),
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name=op.f("ck_acquisitions_currency_code")),
        sa.CheckConstraint(
            "claim_id IS NULL OR kind = 'warranty_replacement'",
            name=op.f("ck_acquisitions_claim_for_replacement"),
        ),
    )
    op.create_index(
        op.f("ix_acquisitions_acquired"),
        "acquisitions",
        ["tenant_id", "acquired_on"],
        unique=False,
    )
    op.create_index(
        op.f("ix_acquisitions_seller"),
        "acquisitions",
        ["tenant_id", "seller_party_id"],
        unique=False,
    )
    op.create_table(
        "acquisition_lines",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("acquisition_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("amount_minor", sa.BigInteger(), nullable=True),
        sa.Column("ref_minor", sa.BigInteger(), nullable=True),
        sa.Column("ref_currency", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_acquisition_lines")),
        sa.CheckConstraint(
            "kind IN ('item', 'coverage', 'shipping', 'discount', 'untracked')",
            name=op.f("ck_acquisition_lines_kind"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_acquisition_lines_tenant_id_id")),
        sa.CheckConstraint(
            "(ref_minor IS NULL) = (ref_currency IS NULL)",
            name=op.f("ck_acquisition_lines_ref_pair"),
        ),
        sa.CheckConstraint(
            "ref_currency ~ '^[A-Z]{3}$'", name=op.f("ck_acquisition_lines_ref_currency_code")
        ),
        sa.UniqueConstraint(
            "tenant_id", "acquisition_id", "position", name=op.f("uq_acquisition_lines_position")
        ),
        sa.CheckConstraint("position >= 1", name=op.f("ck_acquisition_lines_position_positive")),
        sa.CheckConstraint(
            "amount_minor >= 0 AND ref_minor >= 0",
            name=op.f("ck_acquisition_lines_amount_non_negative"),
        ),
        sa.CheckConstraint(
            "kind IN ('item', 'coverage') OR amount_minor IS NOT NULL",
            name=op.f("ck_acquisition_lines_amount_known_unless_item_or_coverage"),
        ),
        sa.CheckConstraint(
            "ref_minor IS NULL OR amount_minor IS NOT NULL",
            name=op.f("ck_acquisition_lines_ref_needs_amount"),
        ),
        sa.CheckConstraint(
            "amount_minor <> 0 OR ref_minor = 0",
            name=op.f("ck_acquisition_lines_ref_zero_when_amount_zero"),
        ),
    )
    op.create_index(
        op.f("uq_acquisition_lines_one_untracked"),
        "acquisition_lines",
        ["tenant_id", "acquisition_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'untracked'"),
    )
    op.create_index(
        op.f("ix_acquisition_lines_acquisition"),
        "acquisition_lines",
        ["tenant_id", "acquisition_id"],
        unique=False,
    )
    op.create_table(
        "acquisition_line_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("line_id", sa.Uuid(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("allocated_minor", sa.BigInteger(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_acquisition_line_items")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_acquisition_line_items_tenant_id_id")),
        sa.UniqueConstraint("tenant_id", "item_id", name=op.f("uq_acquisition_line_items_item")),
        sa.CheckConstraint(
            "allocated_minor >= 0", name=op.f("ck_acquisition_line_items_allocated_non_negative")
        ),
    )
    op.create_index(
        op.f("ix_acquisition_line_items_line"),
        "acquisition_line_items",
        ["tenant_id", "line_id"],
        unique=False,
    )
    op.create_table(
        "coverage_templates",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("provider_party_id", sa.Uuid(), nullable=True),
        sa.Column("product_id", sa.Uuid(), nullable=True),
        sa.Column("duration_months", sa.Integer(), nullable=True),
        sa.Column("terms", sa.Text(), nullable=True),
        sa.Column("claim_instructions", sa.Text(), nullable=True),
        sa.Column("claim_via_party_id", sa.Uuid(), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_coverage_templates")),
        sa.CheckConstraint(
            "type IN ('manufacturer_warranty', 'extended_warranty', 'marketplace_protection')",
            name=op.f("ck_coverage_templates_type"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_coverage_templates_tenant_id_id")),
        sa.CheckConstraint(
            "duration_months > 0", name=op.f("ck_coverage_templates_duration_positive")
        ),
    )
    op.create_index(
        op.f("uq_coverage_templates_name"),
        "coverage_templates",
        ["tenant_id", sa.text("lower(name)")],
        unique=True,
    )
    op.create_table(
        "coverages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=True),
        sa.Column("provider_party_id", sa.Uuid(), nullable=True),
        sa.Column("template_id", sa.Uuid(), nullable=True),
        sa.Column("acquisition_line_id", sa.Uuid(), nullable=True),
        sa.Column("starts_on", sa.Date(), nullable=True),
        sa.Column("starts_on_latest", sa.Date(), nullable=True),
        sa.Column(
            "starts_precision", sa.Text(), server_default=sa.text("'unknown'"), nullable=False
        ),
        sa.Column("duration_months", sa.Integer(), nullable=True),
        sa.Column("ends_on", sa.Date(), nullable=True),
        sa.Column("ends_on_latest", sa.Date(), nullable=True),
        sa.Column("ends_precision", sa.Text(), server_default=sa.text("'unknown'"), nullable=False),
        sa.Column("end_basis", sa.Text(), nullable=True),
        sa.Column("basis_note", sa.Text(), nullable=True),
        sa.Column("open_ended", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("terms", sa.Text(), nullable=True),
        sa.Column("claim_instructions", sa.Text(), nullable=True),
        sa.Column("claim_via_party_id", sa.Uuid(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_coverages")),
        sa.CheckConstraint(
            "type IN ('manufacturer_warranty', 'extended_warranty', 'marketplace_protection')",
            name=op.f("ck_coverages_type"),
        ),
        sa.CheckConstraint(
            "starts_precision IN ('exact', 'approximate', 'unknown')",
            name=op.f("ck_coverages_starts_precision"),
        ),
        sa.CheckConstraint(
            "ends_precision IN ('exact', 'approximate', 'unknown')",
            name=op.f("ck_coverages_ends_precision"),
        ),
        sa.CheckConstraint(
            "end_basis IN ('recorded', 'calculated', 'provider_confirmed')",
            name=op.f("ck_coverages_end_basis"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_coverages_tenant_id_id")),
        sa.CheckConstraint(
            (
                "(starts_precision = 'unknown' AND starts_on IS NULL AND starts_on_latest IS "
                "NULL) OR (starts_precision = 'exact' AND starts_on IS NOT NULL AND "
                "starts_on_latest IS NOT NULL AND starts_on_latest = starts_on) OR "
                "(starts_precision = 'approximate' AND starts_on IS NOT NULL AND "
                "starts_on_latest IS NOT NULL AND starts_on_latest > starts_on)"
            ),
            name=op.f("ck_coverages_starts_date_shape"),
        ),
        sa.CheckConstraint(
            (
                "(ends_precision = 'unknown' AND ends_on IS NULL AND ends_on_latest IS NULL) "
                "OR (ends_precision = 'exact' AND ends_on IS NOT NULL AND ends_on_latest IS "
                "NOT NULL AND ends_on_latest = ends_on) OR (ends_precision = 'approximate' AND "
                "ends_on IS NOT NULL AND ends_on_latest IS NOT NULL AND ends_on_latest > "
                "ends_on)"
            ),
            name=op.f("ck_coverages_ends_date_shape"),
        ),
        sa.UniqueConstraint(
            "tenant_id", "acquisition_line_id", name=op.f("uq_coverages_acquisition_line")
        ),
        sa.CheckConstraint("duration_months > 0", name=op.f("ck_coverages_duration_positive")),
        sa.CheckConstraint(
            "(ends_precision = 'unknown') = (end_basis IS NULL)",
            name=op.f("ck_coverages_basis_when_end_known"),
        ),
        sa.CheckConstraint(
            "NOT open_ended OR ends_precision = 'unknown'",
            name=op.f("ck_coverages_open_ended_has_no_end"),
        ),
        sa.CheckConstraint(
            "ends_on_latest >= starts_on", name=op.f("ck_coverages_ends_not_before_start")
        ),
        sa.CheckConstraint(
            (
                "end_basis IS DISTINCT FROM 'calculated' OR COALESCE(duration_months IS NOT "
                "NULL AND starts_precision <> 'unknown' AND ends_precision <> 'unknown' AND "
                "ends_on = (starts_on + make_interval(months => duration_months))::date AND "
                "ends_on_latest = (starts_on_latest + make_interval(months => "
                "duration_months))::date, false)"
            ),
            name=op.f("ck_coverages_calculated_matches_inputs"),
        ),
        sa.CheckConstraint(
            "end_basis IS DISTINCT FROM 'provider_confirmed' OR basis_note IS NOT NULL",
            name=op.f("ck_coverages_confirmed_has_note"),
        ),
    )
    op.create_index(
        op.f("ix_coverages_ends"),
        "coverages",
        ["tenant_id", "ends_on"],
        unique=False,
    )
    op.create_table(
        "coverage_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("coverage_id", sa.Uuid(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_coverage_items")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_coverage_items_tenant_id_id")),
        sa.UniqueConstraint(
            "tenant_id", "coverage_id", "item_id", name=op.f("uq_coverage_items_pair")
        ),
    )
    op.create_index(
        op.f("ix_coverage_items_item"),
        "coverage_items",
        ["tenant_id", "item_id"],
        unique=False,
    )
    op.create_table(
        "coverage_usage_limits",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("coverage_id", sa.Uuid(), nullable=True),
        sa.Column("template_id", sa.Uuid(), nullable=True),
        sa.Column("metric", sa.Text(), nullable=False),
        sa.Column("limit_value", sa.Numeric(), nullable=False),
        sa.Column("unit", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_coverage_usage_limits")),
        sa.CheckConstraint(
            "metric IN ('data_written', 'power_on_hours', 'page_count', 'distance')",
            name=op.f("ck_coverage_usage_limits_metric"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_coverage_usage_limits_tenant_id_id")),
        sa.CheckConstraint(
            "num_nonnulls(coverage_id, template_id) = 1",
            name=op.f("ck_coverage_usage_limits_one_owner"),
        ),
        sa.CheckConstraint("limit_value > 0", name=op.f("ck_coverage_usage_limits_limit_positive")),
        sa.UniqueConstraint(
            "tenant_id",
            "coverage_id",
            "metric",
            name=op.f("uq_coverage_usage_limits_coverage_metric"),
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "template_id",
            "metric",
            name=op.f("uq_coverage_usage_limits_template_metric"),
        ),
    )
    op.create_table(
        "cases",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default=sa.text("'open'"), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("symptoms", sa.Text(), nullable=True),
        sa.Column("first_symptoms_on", sa.Date(), nullable=True),
        sa.Column("first_symptoms_on_latest", sa.Date(), nullable=True),
        sa.Column(
            "first_symptoms_precision",
            sa.Text(),
            server_default=sa.text("'unknown'"),
            nullable=False,
        ),
        sa.Column("failure_event_id", sa.Uuid(), nullable=True),
        sa.Column("system_item_id", sa.Uuid(), nullable=True),
        sa.Column("installation_id", sa.Uuid(), nullable=True),
        sa.Column("reported_by_person_id", sa.Uuid(), nullable=True),
        sa.Column("outcome", sa.Text(), nullable=True),
        sa.Column("resolved_on", sa.Date(), nullable=True),
        sa.Column("resolved_on_latest", sa.Date(), nullable=True),
        sa.Column(
            "resolved_precision", sa.Text(), server_default=sa.text("'unknown'"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cases")),
        sa.CheckConstraint("kind IN ('failure', 'maintenance')", name=op.f("ck_cases_kind")),
        sa.CheckConstraint("status IN ('open', 'resolved')", name=op.f("ck_cases_status")),
        sa.CheckConstraint(
            "first_symptoms_precision IN ('exact', 'approximate', 'unknown')",
            name=op.f("ck_cases_first_symptoms_precision"),
        ),
        sa.CheckConstraint(
            "resolved_precision IN ('exact', 'approximate', 'unknown')",
            name=op.f("ck_cases_resolved_precision"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_cases_tenant_id_id")),
        sa.CheckConstraint(
            (
                "(first_symptoms_precision = 'unknown' AND first_symptoms_on IS NULL AND "
                "first_symptoms_on_latest IS NULL) OR (first_symptoms_precision = 'exact' AND "
                "first_symptoms_on IS NOT NULL AND first_symptoms_on_latest IS NOT NULL AND "
                "first_symptoms_on_latest = first_symptoms_on) OR (first_symptoms_precision = "
                "'approximate' AND first_symptoms_on IS NOT NULL AND first_symptoms_on_latest "
                "IS NOT NULL AND first_symptoms_on_latest > first_symptoms_on)"
            ),
            name=op.f("ck_cases_first_symptoms_date_shape"),
        ),
        sa.CheckConstraint(
            (
                "(resolved_precision = 'unknown' AND resolved_on IS NULL AND "
                "resolved_on_latest IS NULL) OR (resolved_precision = 'exact' AND resolved_on "
                "IS NOT NULL AND resolved_on_latest IS NOT NULL AND resolved_on_latest = "
                "resolved_on) OR (resolved_precision = 'approximate' AND resolved_on IS NOT "
                "NULL AND resolved_on_latest IS NOT NULL AND resolved_on_latest > resolved_on)"
            ),
            name=op.f("ck_cases_resolved_date_shape"),
        ),
        sa.CheckConstraint(
            "resolved_precision = 'unknown' OR status = 'resolved'",
            name=op.f("ck_cases_resolved_date_needs_status"),
        ),
        sa.CheckConstraint(
            "resolved_on_latest >= first_symptoms_on",
            name=op.f("ck_cases_resolved_not_before_symptoms"),
        ),
        sa.CheckConstraint(
            "failure_event_id IS NULL OR kind = 'failure'",
            name=op.f("ck_cases_failure_event_for_failure"),
        ),
        sa.CheckConstraint(
            "system_item_id <> item_id", name=op.f("ck_cases_system_is_another_item")
        ),
    )
    op.create_index(
        op.f("ix_cases_item"),
        "cases",
        ["tenant_id", "item_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_cases_system"),
        "cases",
        ["tenant_id", "system_item_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_cases_installation"),
        "cases",
        ["tenant_id", "installation_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_cases_open"),
        "cases",
        ["tenant_id", "status"],
        unique=False,
    )
    op.create_table(
        "claims",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("case_id", sa.Uuid(), nullable=False),
        sa.Column("party_id", sa.Uuid(), nullable=True),
        sa.Column("coverage_id", sa.Uuid(), nullable=True),
        sa.Column("reference", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), server_default=sa.text("'open'"), nullable=False),
        sa.Column("follow_up_on", sa.Date(), nullable=True),
        sa.Column("outcome", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_claims")),
        sa.CheckConstraint(
            "status IN ('open', 'waiting_on_supplier', 'resolved')", name=op.f("ck_claims_status")
        ),
        sa.CheckConstraint(
            "outcome IN ('replaced', 'repaired', 'refunded', 'rejected', 'withdrawn')",
            name=op.f("ck_claims_outcome"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_claims_tenant_id_id")),
        sa.UniqueConstraint(
            "tenant_id", "case_id", "id", name=op.f("uq_claims_tenant_id_case_id_id")
        ),
        sa.CheckConstraint(
            "outcome IS NULL OR status = 'resolved'", name=op.f("ck_claims_outcome_when_resolved")
        ),
    )
    op.create_index(
        op.f("ix_claims_follow_up"),
        "claims",
        ["tenant_id", "follow_up_on"],
        unique=False,
        postgresql_where=sa.text("status <> 'resolved'"),
    )
    op.create_table(
        "case_entries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("case_id", sa.Uuid(), nullable=False),
        sa.Column("claim_id", sa.Uuid(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("occurred_at", sa.Date(), nullable=True),
        sa.Column("occurred_at_latest", sa.Date(), nullable=True),
        sa.Column(
            "occurred_precision", sa.Text(), server_default=sa.text("'unknown'"), nullable=False
        ),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("body", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_case_entries")),
        sa.CheckConstraint(
            "kind IN ('note', 'action', 'diagnostic', 'correspondence')",
            name=op.f("ck_case_entries_kind"),
        ),
        sa.CheckConstraint(
            "occurred_precision IN ('exact', 'approximate', 'unknown')",
            name=op.f("ck_case_entries_occurred_precision"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_case_entries_tenant_id_id")),
        sa.CheckConstraint(
            (
                "(occurred_precision = 'unknown' AND occurred_at IS NULL AND "
                "occurred_at_latest IS NULL) OR (occurred_precision = 'exact' AND occurred_at "
                "IS NOT NULL AND occurred_at_latest IS NOT NULL AND occurred_at_latest = "
                "occurred_at) OR (occurred_precision = 'approximate' AND occurred_at IS NOT "
                "NULL AND occurred_at_latest IS NOT NULL AND occurred_at_latest > occurred_at)"
            ),
            name=op.f("ck_case_entries_occurred_date_shape"),
        ),
    )
    op.create_index(
        op.f("ix_case_entries_case"),
        "case_entries",
        ["tenant_id", "case_id", "occurred_at"],
        unique=False,
    )
    op.create_table(
        "case_costs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("case_id", sa.Uuid(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=True),
        sa.Column("currency", sa.Text(), nullable=False),
        sa.Column("ref_minor", sa.BigInteger(), nullable=True),
        sa.Column("ref_currency", sa.Text(), nullable=True),
        sa.Column("incurred_on", sa.Date(), nullable=True),
        sa.Column("incurred_on_latest", sa.Date(), nullable=True),
        sa.Column(
            "incurred_precision", sa.Text(), server_default=sa.text("'unknown'"), nullable=False
        ),
        sa.Column("party_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_case_costs")),
        sa.CheckConstraint(
            "incurred_precision IN ('exact', 'approximate', 'unknown')",
            name=op.f("ck_case_costs_incurred_precision"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_case_costs_tenant_id_id")),
        sa.CheckConstraint(
            (
                "(incurred_precision = 'unknown' AND incurred_on IS NULL AND "
                "incurred_on_latest IS NULL) OR (incurred_precision = 'exact' AND incurred_on "
                "IS NOT NULL AND incurred_on_latest IS NOT NULL AND incurred_on_latest = "
                "incurred_on) OR (incurred_precision = 'approximate' AND incurred_on IS NOT "
                "NULL AND incurred_on_latest IS NOT NULL AND incurred_on_latest > incurred_on)"
            ),
            name=op.f("ck_case_costs_incurred_date_shape"),
        ),
        sa.CheckConstraint(
            "currency ~ '^[A-Z]{3}$' AND ref_currency ~ '^[A-Z]{3}$'",
            name=op.f("ck_case_costs_currency_code"),
        ),
        sa.CheckConstraint(
            "(ref_minor IS NULL) = (ref_currency IS NULL)", name=op.f("ck_case_costs_ref_pair")
        ),
        sa.CheckConstraint(
            "ref_currency <> currency", name=op.f("ck_case_costs_ref_in_another_currency")
        ),
        sa.CheckConstraint(
            "amount_minor <> 0 OR ref_minor = 0",
            name=op.f("ck_case_costs_ref_zero_when_amount_zero"),
        ),
        sa.CheckConstraint(
            "ref_minor IS NULL OR amount_minor IS NOT NULL",
            name=op.f("ck_case_costs_ref_needs_amount"),
        ),
        sa.CheckConstraint(
            "amount_minor >= 0 AND ref_minor >= 0", name=op.f("ck_case_costs_amount_non_negative")
        ),
    )
    op.create_index(
        op.f("ix_case_costs_case"),
        "case_costs",
        ["tenant_id", "case_id"],
        unique=False,
    )
    op.create_table(
        "changesets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.Text(), server_default=sa.text("'draft'"), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("source_notes", sa.Text(), nullable=True),
        sa.Column("manifest", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("revision", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_by_principal_id", sa.Uuid(), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("confirmed_by_principal_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_changesets")),
        sa.CheckConstraint("status IN ('draft', 'confirmed')", name=op.f("ck_changesets_status")),
        sa.CheckConstraint(
            "source IN ('ui', 'api', 'mcp', 'import')", name=op.f("ck_changesets_source")
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_changesets_tenant_id_id")),
        sa.UniqueConstraint(
            "tenant_id", "id", "status", name=op.f("uq_changesets_tenant_id_id_status")
        ),
        sa.CheckConstraint(
            (
                "(status = 'confirmed') = (confirmed_at IS NOT NULL) AND (status = "
                "'confirmed') = (result IS NOT NULL) AND (status = 'confirmed') = "
                "(confirmed_by_principal_id IS NOT NULL)"
            ),
            name=op.f("ck_changesets_confirmed_fields"),
        ),
        sa.CheckConstraint(
            (
                "CASE WHEN jsonb_typeof(manifest -> 'version') = 'number' THEN (manifest ->> "
                "'version')::numeric >= 1 AND (manifest ->> 'version')::numeric = "
                "trunc((manifest ->> 'version')::numeric) ELSE false END"
            ),
            name=op.f("ck_changesets_manifest_has_version"),
        ),
        sa.CheckConstraint("revision >= 0", name=op.f("ck_changesets_revision_non_negative")),
    )
    op.create_index(
        op.f("ix_changesets_status"),
        "changesets",
        ["tenant_id", "status", "created_at"],
        unique=False,
    )
    op.create_table(
        "changeset_files",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("changeset_id", sa.Uuid(), nullable=False),
        sa.Column("local_id", sa.Text(), nullable=False),
        sa.Column("filename", sa.Text(), nullable=False),
        sa.Column("media_type", sa.Text(), nullable=False),
        sa.Column("byte_size", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_changeset_files")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_changeset_files_tenant_id_id")),
        sa.UniqueConstraint(
            "tenant_id", "changeset_id", "local_id", name=op.f("uq_changeset_files_local_id")
        ),
        sa.CheckConstraint(
            "byte_size >= 0", name=op.f("ck_changeset_files_byte_size_non_negative")
        ),
        sa.CheckConstraint(
            "sha256 ~ '^[0-9a-f]{64}$'", name=op.f("ck_changeset_files_sha256_shape")
        ),
    )
    op.create_table(
        "external_references",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=True),
        sa.Column("product_id", sa.Uuid(), nullable=True),
        sa.Column("place_id", sa.Uuid(), nullable=True),
        sa.Column("person_id", sa.Uuid(), nullable=True),
        sa.Column("acquisition_id", sa.Uuid(), nullable=True),
        sa.Column("matched_by", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_external_references")),
        sa.CheckConstraint(
            "matched_by IN ('import', 'serial', 'mac', 'manual')",
            name=op.f("ck_external_references_matched_by"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_external_references_tenant_id_id")),
        sa.UniqueConstraint(
            "tenant_id", "source", "external_id", name=op.f("uq_external_references_pair")
        ),
        sa.CheckConstraint(
            "num_nonnulls(item_id, product_id, place_id, person_id, acquisition_id) = 1",
            name=op.f("ck_external_references_one_target"),
        ),
        sa.CheckConstraint(
            "source ~ '^[a-z0-9][a-z0-9_.-]*$'", name=op.f("ck_external_references_source_shape")
        ),
        sa.CheckConstraint(
            "btrim(external_id) <> ''", name=op.f("ck_external_references_external_id_not_blank")
        ),
    )
    op.create_index(
        op.f("ix_external_references_item"),
        "external_references",
        ["tenant_id", "item_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_external_references_product"),
        "external_references",
        ["tenant_id", "product_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_external_references_place"),
        "external_references",
        ["tenant_id", "place_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_external_references_person"),
        "external_references",
        ["tenant_id", "person_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_external_references_acquisition"),
        "external_references",
        ["tenant_id", "acquisition_id"],
        unique=False,
    )
    op.create_table(
        "attachments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("storage", sa.Text(), nullable=False),
        sa.Column("filename", sa.Text(), nullable=True),
        sa.Column("media_type", sa.Text(), nullable=True),
        sa.Column("byte_size", sa.BigInteger(), nullable=True),
        sa.Column("sha256", sa.Text(), nullable=True),
        sa.Column("external_source", sa.Text(), nullable=True),
        sa.Column("external_id", sa.Text(), nullable=True),
        sa.Column("external_url", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_attachments")),
        sa.CheckConstraint(
            "kind IN ('photo', 'manual', 'evidence', 'other')", name=op.f("ck_attachments_kind")
        ),
        sa.CheckConstraint("storage IN ('stored', 'linked')", name=op.f("ck_attachments_storage")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_attachments_tenant_id_id")),
        sa.CheckConstraint(
            (
                "(storage = 'stored') = (sha256 IS NOT NULL) AND (storage = 'stored') = "
                "(byte_size IS NOT NULL)"
            ),
            name=op.f("ck_attachments_stored_shape"),
        ),
        sa.CheckConstraint(
            "storage <> 'stored' OR (filename IS NOT NULL AND media_type IS NOT NULL)",
            name=op.f("ck_attachments_stored_has_name"),
        ),
        sa.CheckConstraint("byte_size >= 0", name=op.f("ck_attachments_byte_size_non_negative")),
        sa.CheckConstraint(
            (
                "(storage = 'linked') = (external_source IS NOT NULL) AND (storage = 'linked') "
                "= (external_id IS NOT NULL)"
            ),
            name=op.f("ck_attachments_linked_shape"),
        ),
        sa.CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name=op.f("ck_attachments_sha256_shape")),
    )
    op.create_index(
        op.f("ix_attachments_sha256"),
        "attachments",
        ["tenant_id", "sha256"],
        unique=False,
    )
    op.create_table(
        "attachment_links",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("attachment_id", sa.Uuid(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=True),
        sa.Column("product_id", sa.Uuid(), nullable=True),
        sa.Column("acquisition_id", sa.Uuid(), nullable=True),
        sa.Column("coverage_id", sa.Uuid(), nullable=True),
        sa.Column("case_id", sa.Uuid(), nullable=True),
        sa.Column("case_entry_id", sa.Uuid(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_attachment_links")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_attachment_links_tenant_id_id")),
        sa.CheckConstraint(
            (
                "num_nonnulls(item_id, product_id, acquisition_id, coverage_id, case_id, "
                "case_entry_id) = 1"
            ),
            name=op.f("ck_attachment_links_one_target"),
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "attachment_id",
            "item_id",
            "product_id",
            "acquisition_id",
            "coverage_id",
            "case_id",
            "case_entry_id",
            name=op.f("uq_attachment_links_once"),
            postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_index(
        op.f("ix_attachment_links_item"),
        "attachment_links",
        ["tenant_id", "item_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_attachment_links_acquisition"),
        "attachment_links",
        ["tenant_id", "acquisition_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_attachment_links_coverage"),
        "attachment_links",
        ["tenant_id", "coverage_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_attachment_links_case"),
        "attachment_links",
        ["tenant_id", "case_id"],
        unique=False,
    )
    op.create_table(
        "notification_targets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("url_ciphertext", sa.Text(), nullable=False),
        sa.Column("url_hint", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("sends_digest", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notification_targets")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_notification_targets_tenant_id_id")),
        sa.CheckConstraint(
            "url_hint ~ '^[a-z][a-z0-9+.-]*://[^/?#@]+$'",
            name=op.f("ck_notification_targets_url_hint_shape"),
        ),
    )
    op.create_index(
        op.f("uq_notification_targets_name"),
        "notification_targets",
        ["tenant_id", sa.text("lower(name)")],
        unique=True,
    )
    op.create_table(
        "alert_states",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("rule", sa.Text(), nullable=False),
        sa.Column("subject_type", sa.Text(), nullable=True),
        sa.Column("subject_id", sa.Uuid(), nullable=True),
        sa.Column("basis_key", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column(
            "first_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("acknowledged_by_principal_id", sa.Uuid(), nullable=True),
        sa.Column("snoozed_until", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_alert_states")),
        sa.CheckConstraint(
            (
                "rule IN ('failed_without_case', 'case_unresolved', 'claim_follow_up_due', "
                "'coverage_ending', 'data_debt', 'backup_failed', 'backup_overdue', "
                "'changeset_pending')"
            ),
            name=op.f("ck_alert_states_rule"),
        ),
        sa.CheckConstraint(
            "subject_type IN ('item', 'case', 'claim', 'coverage', 'changeset')",
            name=op.f("ck_alert_states_subject_type"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_alert_states_tenant_id_id")),
        sa.UniqueConstraint(
            "tenant_id",
            "rule",
            "subject_type",
            "subject_id",
            "basis_key",
            name=op.f("uq_alert_states_occurrence"),
            postgresql_nulls_not_distinct=True,
        ),
        sa.CheckConstraint(
            "(subject_type IS NULL) = (subject_id IS NULL)",
            name=op.f("ck_alert_states_subject_pair"),
        ),
        sa.CheckConstraint(
            "(acknowledged_at IS NULL) = (acknowledged_by_principal_id IS NULL)",
            name=op.f("ck_alert_states_acknowledged_pair"),
        ),
    )
    op.create_table(
        "alert_deliveries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("alert_state_id", sa.Uuid(), nullable=False),
        sa.Column("target_id", sa.Uuid(), nullable=False),
        sa.Column(
            "delivered_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_alert_deliveries")),
        sa.CheckConstraint(
            "outcome IN ('sent', 'failed')", name=op.f("ck_alert_deliveries_outcome")
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_alert_deliveries_tenant_id_id")),
    )
    op.create_index(
        op.f("ix_alert_deliveries_alert"),
        "alert_deliveries",
        ["tenant_id", "alert_state_id", "target_id"],
        unique=False,
    )
    op.create_table(
        "audit_log",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("principal_id", sa.Uuid(), nullable=True),
        sa.Column("credential_kind", sa.Text(), nullable=True),
        sa.Column("credential_id", sa.Uuid(), nullable=True),
        sa.Column("changeset_id", sa.Uuid(), nullable=True),
        sa.Column("changeset_status", sa.Text(), nullable=True),
        sa.Column("operation_id", sa.Uuid(), nullable=False),
        sa.Column("entity_type", sa.Text(), nullable=False),
        sa.Column("entity_id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("before", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("after", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_log")),
        sa.CheckConstraint(
            "source IN ('ui', 'api', 'mcp', 'import')", name=op.f("ck_audit_log_source")
        ),
        sa.CheckConstraint(
            "credential_kind IN ('session', 'pat', 'mcp')",
            name=op.f("ck_audit_log_credential_kind"),
        ),
        sa.CheckConstraint(
            (
                "entity_type IN ('membership', 'tenant_settings', 'people', 'places', "
                "'sections', 'categories', 'parties', 'products', 'product_slots', 'fields', "
                "'product_field_values', 'items', 'item_slots', 'asset_tags', 'events', "
                "'corrections', 'installations', 'placements', 'links', 'lineage', "
                "'ownerships', 'assignments', 'support_periods', 'role_periods', 'disposals', "
                "'acquisitions', 'acquisition_lines', 'acquisition_line_items', "
                "'coverage_templates', 'coverages', 'coverage_items', 'coverage_usage_limits', "
                "'cases', 'claims', 'case_entries', 'case_costs', 'changesets', "
                "'external_references', 'attachments', 'attachment_links', "
                "'notification_targets', 'alert_states')"
            ),
            name=op.f("ck_audit_log_entity_type"),
        ),
        sa.CheckConstraint(
            "action IN ('create', 'update', 'delete', 'confirm', 'discard')",
            name=op.f("ck_audit_log_action"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_audit_log_tenant_id_id")),
        sa.CheckConstraint(
            "action <> 'create' OR before IS NULL", name=op.f("ck_audit_log_create_has_no_before")
        ),
        sa.CheckConstraint(
            "action <> 'delete' OR after IS NULL", name=op.f("ck_audit_log_delete_has_no_after")
        ),
        sa.CheckConstraint(
            (
                "action <> 'update' OR entity_type = 'changesets' OR (before IS NOT NULL AND "
                "after IS NOT NULL)"
            ),
            name=op.f("ck_audit_log_update_has_both_images"),
        ),
        sa.CheckConstraint(
            "action NOT IN ('confirm', 'discard') OR entity_type = 'changesets'",
            name=op.f("ck_audit_log_changeset_actions"),
        ),
        sa.CheckConstraint(
            "num_nulls(principal_id, credential_kind, credential_id) IN (0, 3)",
            name=op.f("ck_audit_log_who_is_whole"),
        ),
        sa.CheckConstraint(
            (
                "entity_type <> 'changesets' OR (before IS NULL AND after IS NULL AND "
                "changeset_id IS NULL)"
            ),
            name=op.f("ck_audit_log_no_draft_images"),
        ),
        sa.CheckConstraint(
            "changeset_status = 'confirmed'", name=op.f("ck_audit_log_changeset_status_confirmed")
        ),
        sa.CheckConstraint(
            "(changeset_id IS NULL) = (changeset_status IS NULL)",
            name=op.f("ck_audit_log_changeset_status_pair"),
        ),
    )
    op.create_index(
        op.f("ix_audit_log_recorded"),
        "audit_log",
        ["tenant_id", "recorded_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_audit_log_entity"),
        "audit_log",
        ["tenant_id", "entity_type", "entity_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_audit_log_changeset"),
        "audit_log",
        ["tenant_id", "changeset_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_audit_log_operation"),
        "audit_log",
        ["tenant_id", "operation_id"],
        unique=False,
    )

    # --- foreign keys, after every table: four of them form a cycle
    op.create_foreign_key(
        op.f("fk_membership_tenant_id_tenant"),
        "membership",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_membership_principal_id_principal"),
        "membership",
        "principal",
        ["principal_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_credential_principal_id_principal"),
        "credential",
        "principal",
        ["principal_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_session_principal_id_principal"),
        "session",
        "principal",
        ["principal_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_personal_access_token_principal_id_principal"),
        "personal_access_token",
        "principal",
        ["principal_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_security_event_tenant_id_tenant"),
        "security_event",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_security_event_principal_id_principal"),
        "security_event",
        "principal",
        ["principal_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_tenant_settings_tenant_id_tenant"),
        "tenant_settings",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_people_tenant_id_tenant"),
        "people",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_people_membership_id_membership"),
        "people",
        "membership",
        ["tenant_id", "membership_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_places_tenant_id_tenant"),
        "places",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_places_parent_id_places"),
        "places",
        "places",
        ["tenant_id", "parent_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_sections_tenant_id_tenant"),
        "sections",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_categories_tenant_id_tenant"),
        "categories",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_categories_section_id_sections"),
        "categories",
        "sections",
        ["tenant_id", "section_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_parties_tenant_id_tenant"),
        "parties",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_products_tenant_id_tenant"),
        "products",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_products_manufacturer_party_id_parties"),
        "products",
        "parties",
        ["tenant_id", "manufacturer_party_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_products_default_category_id_categories"),
        "products",
        "categories",
        ["tenant_id", "default_category_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_product_slots_tenant_id_tenant"),
        "product_slots",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_product_slots_product_id_products"),
        "product_slots",
        "products",
        ["tenant_id", "product_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_fields_tenant_id_tenant"),
        "fields",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_product_field_values_tenant_id_tenant"),
        "product_field_values",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_product_field_values_product_id_products"),
        "product_field_values",
        "products",
        ["tenant_id", "product_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_product_field_values_field_id_fields"),
        "product_field_values",
        "fields",
        ["tenant_id", "field_id", "data_type"],
        ["tenant_id", "id", "data_type"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_items_tenant_id_tenant"),
        "items",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_items_section_id_sections"),
        "items",
        "sections",
        ["tenant_id", "section_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_items_product_id_products"),
        "items",
        "products",
        ["tenant_id", "product_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_items_category_id_categories"),
        "items",
        "categories",
        ["tenant_id", "section_id", "category_id"],
        ["tenant_id", "section_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_item_slots_tenant_id_tenant"),
        "item_slots",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_item_slots_item_id_items"),
        "item_slots",
        "items",
        ["tenant_id", "item_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_item_slots_product_slot_id_product_slots"),
        "item_slots",
        "product_slots",
        ["tenant_id", "product_slot_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_asset_tags_tenant_id_tenant"),
        "asset_tags",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_asset_tags_item_id_items"),
        "asset_tags",
        "items",
        ["tenant_id", "item_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_asset_tags_changeset_id_changesets"),
        "asset_tags",
        "changesets",
        ["tenant_id", "changeset_id"],
        ["tenant_id", "id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        op.f("fk_events_tenant_id_tenant"),
        "events",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_events_item_id_items"),
        "events",
        "items",
        ["tenant_id", "item_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_events_system_item_id_items"),
        "events",
        "items",
        ["tenant_id", "system_item_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_events_from_section_id_sections"),
        "events",
        "sections",
        ["tenant_id", "from_section_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_events_to_section_id_sections"),
        "events",
        "sections",
        ["tenant_id", "to_section_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_corrections_tenant_id_tenant"),
        "corrections",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_corrections_item_id_items"),
        "corrections",
        "items",
        ["tenant_id", "item_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_installations_tenant_id_tenant"),
        "installations",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_installations_item_id_items"),
        "installations",
        "items",
        ["tenant_id", "item_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_installations_parent_item_id_items"),
        "installations",
        "items",
        ["tenant_id", "parent_item_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_installations_slot_id_item_slots"),
        "installations",
        "item_slots",
        ["tenant_id", "parent_item_id", "slot_id"],
        ["tenant_id", "item_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_installations_opened_event_id_events"),
        "installations",
        "events",
        ["tenant_id", "item_id", "opened_event_id"],
        ["tenant_id", "item_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_installations_closed_event_id_events"),
        "installations",
        "events",
        ["tenant_id", "item_id", "closed_event_id"],
        ["tenant_id", "item_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_placements_tenant_id_tenant"),
        "placements",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_placements_item_id_items"),
        "placements",
        "items",
        ["tenant_id", "item_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_placements_place_id_places"),
        "placements",
        "places",
        ["tenant_id", "place_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_placements_opened_event_id_events"),
        "placements",
        "events",
        ["tenant_id", "item_id", "opened_event_id"],
        ["tenant_id", "item_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_placements_closed_event_id_events"),
        "placements",
        "events",
        ["tenant_id", "item_id", "closed_event_id"],
        ["tenant_id", "item_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_links_tenant_id_tenant"),
        "links",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_links_from_item_id_items"),
        "links",
        "items",
        ["tenant_id", "from_item_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_links_to_item_id_items"),
        "links",
        "items",
        ["tenant_id", "to_item_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_links_from_slot_id_item_slots"),
        "links",
        "item_slots",
        ["tenant_id", "from_item_id", "from_slot_id"],
        ["tenant_id", "item_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_links_to_slot_id_item_slots"),
        "links",
        "item_slots",
        ["tenant_id", "to_item_id", "to_slot_id"],
        ["tenant_id", "item_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_links_opened_event_id_events"),
        "links",
        "events",
        ["tenant_id", "from_item_id", "opened_event_id"],
        ["tenant_id", "item_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_links_closed_event_id_events"),
        "links",
        "events",
        ["tenant_id", "from_item_id", "closed_event_id"],
        ["tenant_id", "item_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_lineage_tenant_id_tenant"),
        "lineage",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_lineage_item_id_items"),
        "lineage",
        "items",
        ["tenant_id", "item_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_lineage_predecessor_item_id_items"),
        "lineage",
        "items",
        ["tenant_id", "predecessor_item_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_ownerships_tenant_id_tenant"),
        "ownerships",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_ownerships_item_id_items"),
        "ownerships",
        "items",
        ["tenant_id", "item_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_ownerships_person_id_people"),
        "ownerships",
        "people",
        ["tenant_id", "person_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_ownerships_opened_event_id_events"),
        "ownerships",
        "events",
        ["tenant_id", "item_id", "opened_event_id"],
        ["tenant_id", "item_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_ownerships_closed_event_id_events"),
        "ownerships",
        "events",
        ["tenant_id", "item_id", "closed_event_id"],
        ["tenant_id", "item_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_assignments_tenant_id_tenant"),
        "assignments",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_assignments_item_id_items"),
        "assignments",
        "items",
        ["tenant_id", "item_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_assignments_person_id_people"),
        "assignments",
        "people",
        ["tenant_id", "person_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_assignments_place_id_places"),
        "assignments",
        "places",
        ["tenant_id", "place_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_assignments_opened_event_id_events"),
        "assignments",
        "events",
        ["tenant_id", "item_id", "opened_event_id"],
        ["tenant_id", "item_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_assignments_closed_event_id_events"),
        "assignments",
        "events",
        ["tenant_id", "item_id", "closed_event_id"],
        ["tenant_id", "item_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_support_periods_tenant_id_tenant"),
        "support_periods",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_support_periods_item_id_items"),
        "support_periods",
        "items",
        ["tenant_id", "item_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_support_periods_opened_event_id_events"),
        "support_periods",
        "events",
        ["tenant_id", "item_id", "opened_event_id"],
        ["tenant_id", "item_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_support_periods_closed_event_id_events"),
        "support_periods",
        "events",
        ["tenant_id", "item_id", "closed_event_id"],
        ["tenant_id", "item_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_role_periods_tenant_id_tenant"),
        "role_periods",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_role_periods_item_id_items"),
        "role_periods",
        "items",
        ["tenant_id", "item_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_role_periods_opened_event_id_events"),
        "role_periods",
        "events",
        ["tenant_id", "item_id", "opened_event_id"],
        ["tenant_id", "item_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_role_periods_closed_event_id_events"),
        "role_periods",
        "events",
        ["tenant_id", "item_id", "closed_event_id"],
        ["tenant_id", "item_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_disposals_tenant_id_tenant"),
        "disposals",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_disposals_item_id_items"),
        "disposals",
        "items",
        ["tenant_id", "item_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_disposals_recipient_party_id_parties"),
        "disposals",
        "parties",
        ["tenant_id", "recipient_party_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_disposals_event_id_events"),
        "disposals",
        "events",
        ["tenant_id", "item_id", "event_id"],
        ["tenant_id", "item_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_acquisitions_tenant_id_tenant"),
        "acquisitions",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_acquisitions_seller_party_id_parties"),
        "acquisitions",
        "parties",
        ["tenant_id", "seller_party_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_acquisitions_marketplace_party_id_parties"),
        "acquisitions",
        "parties",
        ["tenant_id", "marketplace_party_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_acquisitions_claim_id_claims"),
        "acquisitions",
        "claims",
        ["tenant_id", "claim_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_acquisition_lines_tenant_id_tenant"),
        "acquisition_lines",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_acquisition_lines_acquisition_id_acquisitions"),
        "acquisition_lines",
        "acquisitions",
        ["tenant_id", "acquisition_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_acquisition_line_items_tenant_id_tenant"),
        "acquisition_line_items",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_acquisition_line_items_line_id_acquisition_lines"),
        "acquisition_line_items",
        "acquisition_lines",
        ["tenant_id", "line_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_acquisition_line_items_item_id_items"),
        "acquisition_line_items",
        "items",
        ["tenant_id", "item_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_coverage_templates_tenant_id_tenant"),
        "coverage_templates",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_coverage_templates_provider_party_id_parties"),
        "coverage_templates",
        "parties",
        ["tenant_id", "provider_party_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_coverage_templates_product_id_products"),
        "coverage_templates",
        "products",
        ["tenant_id", "product_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_coverage_templates_claim_via_party_id_parties"),
        "coverage_templates",
        "parties",
        ["tenant_id", "claim_via_party_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_coverages_tenant_id_tenant"),
        "coverages",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_coverages_provider_party_id_parties"),
        "coverages",
        "parties",
        ["tenant_id", "provider_party_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_coverages_template_id_coverage_templates"),
        "coverages",
        "coverage_templates",
        ["tenant_id", "template_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_coverages_acquisition_line_id_acquisition_lines"),
        "coverages",
        "acquisition_lines",
        ["tenant_id", "acquisition_line_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_coverages_claim_via_party_id_parties"),
        "coverages",
        "parties",
        ["tenant_id", "claim_via_party_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_coverage_items_tenant_id_tenant"),
        "coverage_items",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_coverage_items_coverage_id_coverages"),
        "coverage_items",
        "coverages",
        ["tenant_id", "coverage_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_coverage_items_item_id_items"),
        "coverage_items",
        "items",
        ["tenant_id", "item_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_coverage_usage_limits_tenant_id_tenant"),
        "coverage_usage_limits",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_coverage_usage_limits_coverage_id_coverages"),
        "coverage_usage_limits",
        "coverages",
        ["tenant_id", "coverage_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_coverage_usage_limits_template_id_coverage_templates"),
        "coverage_usage_limits",
        "coverage_templates",
        ["tenant_id", "template_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_cases_tenant_id_tenant"),
        "cases",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_cases_item_id_items"),
        "cases",
        "items",
        ["tenant_id", "item_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_cases_system_item_id_items"),
        "cases",
        "items",
        ["tenant_id", "system_item_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_cases_reported_by_person_id_people"),
        "cases",
        "people",
        ["tenant_id", "reported_by_person_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_cases_installation_id_installations"),
        "cases",
        "installations",
        ["tenant_id", "item_id", "installation_id"],
        ["tenant_id", "item_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_cases_failure_event_id_events"),
        "cases",
        "events",
        ["tenant_id", "item_id", "failure_event_id"],
        ["tenant_id", "item_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_claims_tenant_id_tenant"),
        "claims",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_claims_case_id_cases"),
        "claims",
        "cases",
        ["tenant_id", "case_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_claims_party_id_parties"),
        "claims",
        "parties",
        ["tenant_id", "party_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_claims_coverage_id_coverages"),
        "claims",
        "coverages",
        ["tenant_id", "coverage_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_case_entries_tenant_id_tenant"),
        "case_entries",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_case_entries_case_id_cases"),
        "case_entries",
        "cases",
        ["tenant_id", "case_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_case_entries_claim_id_claims"),
        "case_entries",
        "claims",
        ["tenant_id", "case_id", "claim_id"],
        ["tenant_id", "case_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_case_costs_tenant_id_tenant"),
        "case_costs",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_case_costs_case_id_cases"),
        "case_costs",
        "cases",
        ["tenant_id", "case_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_case_costs_party_id_parties"),
        "case_costs",
        "parties",
        ["tenant_id", "party_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_changesets_tenant_id_tenant"),
        "changesets",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_changesets_created_by_principal_id_principal"),
        "changesets",
        "principal",
        ["created_by_principal_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_changesets_confirmed_by_principal_id_principal"),
        "changesets",
        "principal",
        ["confirmed_by_principal_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_changeset_files_tenant_id_tenant"),
        "changeset_files",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_changeset_files_changeset_id_changesets"),
        "changeset_files",
        "changesets",
        ["tenant_id", "changeset_id"],
        ["tenant_id", "id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        op.f("fk_external_references_tenant_id_tenant"),
        "external_references",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_external_references_item_id_items"),
        "external_references",
        "items",
        ["tenant_id", "item_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_external_references_product_id_products"),
        "external_references",
        "products",
        ["tenant_id", "product_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_external_references_place_id_places"),
        "external_references",
        "places",
        ["tenant_id", "place_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_external_references_person_id_people"),
        "external_references",
        "people",
        ["tenant_id", "person_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_external_references_acquisition_id_acquisitions"),
        "external_references",
        "acquisitions",
        ["tenant_id", "acquisition_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_attachments_tenant_id_tenant"),
        "attachments",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_attachment_links_tenant_id_tenant"),
        "attachment_links",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_attachment_links_attachment_id_attachments"),
        "attachment_links",
        "attachments",
        ["tenant_id", "attachment_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_attachment_links_item_id_items"),
        "attachment_links",
        "items",
        ["tenant_id", "item_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_attachment_links_product_id_products"),
        "attachment_links",
        "products",
        ["tenant_id", "product_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_attachment_links_acquisition_id_acquisitions"),
        "attachment_links",
        "acquisitions",
        ["tenant_id", "acquisition_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_attachment_links_coverage_id_coverages"),
        "attachment_links",
        "coverages",
        ["tenant_id", "coverage_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_attachment_links_case_id_cases"),
        "attachment_links",
        "cases",
        ["tenant_id", "case_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_attachment_links_case_entry_id_case_entries"),
        "attachment_links",
        "case_entries",
        ["tenant_id", "case_entry_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_notification_targets_tenant_id_tenant"),
        "notification_targets",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_alert_states_tenant_id_tenant"),
        "alert_states",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_alert_states_acknowledged_by_principal_id_principal"),
        "alert_states",
        "principal",
        ["acknowledged_by_principal_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_alert_deliveries_tenant_id_tenant"),
        "alert_deliveries",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_alert_deliveries_alert_state_id_alert_states"),
        "alert_deliveries",
        "alert_states",
        ["tenant_id", "alert_state_id"],
        ["tenant_id", "id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        op.f("fk_alert_deliveries_target_id_notification_targets"),
        "alert_deliveries",
        "notification_targets",
        ["tenant_id", "target_id"],
        ["tenant_id", "id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        op.f("fk_audit_log_tenant_id_tenant"),
        "audit_log",
        "tenant",
        ["tenant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_audit_log_principal_id_principal"),
        "audit_log",
        "principal",
        ["principal_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_audit_log_changeset_id_changesets"),
        "audit_log",
        "changesets",
        ["tenant_id", "changeset_id", "changeset_status"],
        ["tenant_id", "id", "status"],
        ondelete="RESTRICT",
        deferrable=True,
        initially="DEFERRED",
    )

    # --- seed rows -------------------------------------------------------------------
    # The default tenant: what a first claim lands in, found by `is_default`.
    op.execute(
        "INSERT INTO tenant (id, name, is_default) VALUES (gen_random_uuid(), 'Default', true)"
    )
    # The instance-settings singleton, with `services/instance_settings.DEFAULTS`; the
    # backup columns take their defaults.
    op.execute(
        "INSERT INTO instance_settings (id, interface_language, date_style, hour_cycle) "
        "VALUES (1, 'en-AU', 'locale', 'locale')"
    )
    # The default tenant's settings: en-AU and UTC. No reference currency: the first
    # claim writes the one somebody chose (#58). The rest take their defaults.
    op.execute(
        "INSERT INTO tenant_settings (tenant_id, formatting_locale, time_zone) "
        "SELECT id, 'en-AU', 'UTC' FROM tenant WHERE is_default"
    )
    # The default tenant's Devices section: system features on, and a new item's
    # primary assignee is a person.
    op.execute(
        "INSERT INTO sections (id, tenant_id, key, name, system_features, "
        "default_primary_assignee, sort_order) "
        "SELECT gen_random_uuid(), id, 'devices', 'Devices', true, 'person', 0 "
        "FROM tenant WHERE is_default"
    )


def downgrade() -> None:
    # Every table in one statement: the foreign keys between them, a cycle among them,
    # go with them, so the order does not matter and no key is dropped by name.
    op.execute(
        "DROP TABLE "
        "audit_log, alert_deliveries, alert_states, notification_targets, "
        "attachment_links, attachments, external_references, changeset_files, "
        "changesets, case_costs, case_entries, claims, cases, "
        "coverage_usage_limits, coverage_items, coverages, coverage_templates, "
        "acquisition_line_items, acquisition_lines, acquisitions, disposals, "
        "role_periods, support_periods, assignments, ownerships, lineage, "
        "links, placements, installations, corrections, events, asset_tags, "
        "item_slots, items, product_field_values, fields, product_slots, "
        "products, parties, categories, sections, places, people, backup_runs, "
        "tenant_settings, instance_settings, security_event, mcp_oauth_state, "
        "oidc_login, personal_access_token, session, credential, membership, "
        "principal, tenant"
    )
