"""The starter template's tables — provisional (#2)

Every table the starter template needs, in one revision: the tenancy tables
(`tenant`, `principal`, `membership`), the credentials that belong to a principal
(`credential`, `session`, `personal_access_token`), the in-flight browser OIDC
logins (`oidc_login`), the MCP OAuth proxy's encrypted state (`mcp_oauth_state`,
the `py-key-value-aio` PostgreSQL store's own DDL, index name included, so the
store's `CREATE … IF NOT EXISTS` is a no-op), the security-event log
(`audit_event`, carrying the tenant key wherever an event has one) and the
instance-settings singleton.

**Provisional.** The design of the tenancy tables is *Schema design*'s (#3), and
*Migration 001* (#4) folds them into revision 001 in their signed-off form and
removes this revision rather than keeping it. No release exists before then, so
no instance migrates across that change.

The upgrade seeds two rows: the default tenant — the tenant a first claim lands
in, marked `is_default` and found by that mark, never by its id — and the
instance-settings singleton with the defaults `services/instance_settings.py`
states. It seeds no principal: claiming the instance creates the first one.

Enums are text with a CHECK constraint, never native Postgres enums (rule 19).
Every foreign key is `ON DELETE RESTRICT`: a principal, a tenant or a session
that history references is retired, never deleted (rule 4).

Downgrade drops everything, credentials and audit rows included: there is no
release to downgrade from.

Revision ID: 0a1b2c3d4e5f
Revises:
Create Date: 2026-11-21 17:05:14.304130

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0a1b2c3d4e5f"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "instance_settings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("interface_language", sa.String(), nullable=False),
        sa.Column(
            "date_style",
            sa.Enum(
                "locale",
                "short",
                "medium",
                "long",
                "full",
                name="date_style",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column(
            "hour_cycle",
            sa.Enum(
                "locale",
                "h12",
                "h23",
                name="hour_cycle",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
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
        sa.CheckConstraint("id = 1", name=op.f("ck_instance_settings_singleton")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_instance_settings")),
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
        "idx_mcp_oauth_state_expires_at",
        "mcp_oauth_state",
        ["expires_at"],
        unique=False,
        postgresql_where=sa.text("expires_at IS NOT NULL"),
    )
    op.create_table(
        "oidc_login",
        sa.Column("state_hash", sa.String(), nullable=False),
        sa.Column("binding_hash", sa.String(), nullable=False),
        sa.Column("nonce", sa.String(), nullable=False),
        sa.Column("code_verifier", sa.String(), nullable=False),
        sa.Column("claiming", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_oidc_login")),
    )
    op.create_index(op.f("ix_oidc_login_state_hash"), "oidc_login", ["state_hash"], unique=True)
    op.create_table(
        "principal",
        sa.Column("login_name", sa.String(), nullable=True),
        sa.Column("oidc_issuer", sa.String(), nullable=True),
        sa.Column("oidc_subject", sa.String(), nullable=True),
        sa.Column("display_name", sa.String(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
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
        sa.CheckConstraint(
            "(oidc_issuer IS NULL) = (oidc_subject IS NULL)",
            name=op.f("ck_principal_oidc_identity_whole"),
        ),
        sa.CheckConstraint(
            "login_name = lower(login_name)", name=op.f("ck_principal_login_name_lowercase")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_principal")),
        sa.UniqueConstraint("login_name", name=op.f("uq_principal_login_name")),
        sa.UniqueConstraint("oidc_issuer", "oidc_subject", name="uq_principal_oidc_identity"),
    )
    op.create_table(
        "tenant",
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("is_default", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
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
        "uq_tenant_one_default",
        "tenant",
        ["is_default"],
        unique=True,
        postgresql_where=sa.text("is_default"),
    )
    op.create_table(
        "audit_event",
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
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["principal_id"],
            ["principal.id"],
            name=op.f("fk_audit_event_principal_id_principal"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name=op.f("fk_audit_event_tenant_id_tenant"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_event")),
    )
    op.create_index(op.f("ix_audit_event_event_type"), "audit_event", ["event_type"], unique=False)
    op.create_index(
        op.f("ix_audit_event_occurred_at"), "audit_event", ["occurred_at"], unique=False
    )
    op.create_index(op.f("ix_audit_event_tenant_id"), "audit_event", ["tenant_id"], unique=False)
    op.create_table(
        "credential",
        sa.Column("principal_id", sa.Uuid(), nullable=False),
        sa.Column("secret_hash", sa.String(), nullable=False),
        sa.Column("algorithm", sa.String(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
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
        sa.ForeignKeyConstraint(
            ["principal_id"],
            ["principal.id"],
            name=op.f("fk_credential_principal_id_principal"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_credential")),
        sa.UniqueConstraint("principal_id", name=op.f("uq_credential_principal_id")),
    )
    op.create_table(
        "membership",
        sa.Column("principal_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column(
            "role",
            sa.Enum(
                "administrator",
                "user",
                name="role",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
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
        sa.ForeignKeyConstraint(
            ["principal_id"],
            ["principal.id"],
            name=op.f("fk_membership_principal_id_principal"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name=op.f("fk_membership_tenant_id_tenant"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_membership")),
        sa.UniqueConstraint("principal_id", name=op.f("uq_membership_principal_id")),
    )
    op.create_index(op.f("ix_membership_tenant_id"), "membership", ["tenant_id"], unique=False)
    op.create_table(
        "personal_access_token",
        sa.Column("principal_id", sa.Uuid(), nullable=False),
        sa.Column("token_prefix", sa.String(), nullable=False),
        sa.Column("secret_hash", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("scopes", sa.String(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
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
        sa.ForeignKeyConstraint(
            ["principal_id"],
            ["principal.id"],
            name=op.f("fk_personal_access_token_principal_id_principal"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_personal_access_token")),
    )
    op.create_index(
        op.f("ix_personal_access_token_principal_id"),
        "personal_access_token",
        ["principal_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_personal_access_token_token_prefix"),
        "personal_access_token",
        ["token_prefix"],
        unique=True,
    )
    op.create_table(
        "session",
        sa.Column("principal_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(), nullable=False),
        sa.Column(
            "auth_mode",
            sa.Enum(
                "local",
                "oidc",
                name="auth_mode",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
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
        sa.ForeignKeyConstraint(
            ["principal_id"],
            ["principal.id"],
            name=op.f("fk_session_principal_id_principal"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_session")),
    )
    op.create_index(op.f("ix_session_principal_id"), "session", ["principal_id"], unique=False)
    op.create_index(op.f("ix_session_token_hash"), "session", ["token_hash"], unique=True)

    # The default tenant: what a first claim lands in, found by `is_default`.
    op.execute(
        "INSERT INTO tenant (id, name, is_default) VALUES (gen_random_uuid(), 'Default', true)"
    )
    # The instance-settings singleton, with `services/instance_settings.DEFAULTS`.
    op.execute(
        "INSERT INTO instance_settings (id, interface_language, date_style, hour_cycle) "
        "VALUES (1, 'en-AU', 'locale', 'locale')"
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_session_token_hash"), table_name="session")
    op.drop_index(op.f("ix_session_principal_id"), table_name="session")
    op.drop_table("session")
    op.drop_index(op.f("ix_personal_access_token_token_prefix"), table_name="personal_access_token")
    op.drop_index(op.f("ix_personal_access_token_principal_id"), table_name="personal_access_token")
    op.drop_table("personal_access_token")
    op.drop_index(op.f("ix_membership_tenant_id"), table_name="membership")
    op.drop_table("membership")
    op.drop_table("credential")
    op.drop_index(op.f("ix_audit_event_tenant_id"), table_name="audit_event")
    op.drop_index(op.f("ix_audit_event_occurred_at"), table_name="audit_event")
    op.drop_index(op.f("ix_audit_event_event_type"), table_name="audit_event")
    op.drop_table("audit_event")
    op.drop_index(
        "uq_tenant_one_default", table_name="tenant", postgresql_where=sa.text("is_default")
    )
    op.drop_table("tenant")
    op.drop_table("principal")
    op.drop_index(op.f("ix_oidc_login_state_hash"), table_name="oidc_login")
    op.drop_table("oidc_login")
    op.drop_index(
        "idx_mcp_oauth_state_expires_at",
        table_name="mcp_oauth_state",
        postgresql_where=sa.text("expires_at IS NOT NULL"),
    )
    op.drop_table("mcp_oauth_state")
    op.drop_table("instance_settings")
