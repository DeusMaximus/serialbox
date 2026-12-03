"""Tenancy, authentication and the security-event log — the starter template's ten
tables (#2), in the form `docs/schema.md` signs off (→ *Tenancy and sign-in*,
*The starter template's tables*) and revision 001 creates.

They are as the template built them, plus what a rule requires: the composite-key
target on `membership` (rule 15), the vocabulary checks on `credential.algorithm`,
`personal_access_token.scopes` and `security_event.principal_kind`, the format check
on `security_event.event_type` (rule 19), and the rename of `audit_event` to
`security_event`, because rule 17's audit log of record is `audit_log`
(`app/models/audit_log.py`) and a pruned table called `audit_event` beside it is a
trap. In outline:

- **`tenant`** — one row, the default tenant, created by the migration. Nothing
  outside the service layer reads it (`app/services/tenancy.py`), and nothing in
  the UI, API or MCP exposes its key (rule 15).
- **`principal`** — a sign-in, an *instance* record: it belongs to no tenant. Its
  OIDC identity `(issuer, subject)` is unique across the instance.
- **`membership`** — the principal's role (administrator or user) in a tenant.
  Exactly one per principal for now (unique on `principal_id`); an MSP
  technician in several tenants later is the unique constraint dropped, not a
  new table. There is no singleton row, no `owner_id = 1`, and no "get the
  administrator" helper: claiming the instance creates a principal and its
  administrator membership in the default tenant.
- **`credential`**, **`session`**, **`personal_access_token`** — each belongs to
  exactly one principal. An MCP OAuth grant belongs to one principal too: its
  binding carries the principal id (`app/auth/mcp_oauth.py`).
- **`security_event`** — the security-event log, carrying the tenant key wherever an
  event has a tenant, and the principal wherever one acted (rules 15 and 17).

These tables are **never** portable (rule 21): an export cannot become a
credential dump and an import cannot forge a session or token.

Secrets are stored as digests, never in the clear: `credential.secret_hash` is an
Argon2id verifier, `session.token_hash` and `personal_access_token.secret_hash`
are digests of opaque values shown once. No column here holds a recoverable
secret.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Double,
    ForeignKey,
    Index,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import AuthMode, Role, TextEnum
from app.models.vocabularies import one_of


class Tenant(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A tenant: the owner of every tenant-owned record (rule 15).

    The migration creates exactly one, the default tenant, marked `is_default`. A
    partial unique index allows at most one default, so "the tenant a first claim
    lands in" is a fact the database holds rather than a fixed id the code
    assumes. `name` is for the operator and the tests; no surface shows it.
    """

    __tablename__ = "tenant"

    name: Mapped[str]
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))

    __table_args__ = (
        Index(
            "uq_tenant_one_default",
            "is_default",
            unique=True,
            postgresql_where=text("is_default"),
        ),
    )


class PrincipalRecord(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A principal — something that signs in. An instance record, not a tenant
    one: its role lives in a tenant through its `Membership`.

    `login_name` is what local password sign-in names the principal by — stored
    lowercased, unique across the instance, null for a principal that signs in
    only at the provider. The OIDC binding is the stable `(issuer, subject)` an
    upstream identity must equal to sign in as this principal in OIDC mode; null
    in local mode, or after `recovery rebind-oidc` cleared it. `display_name` is
    the email or name shown in the UI and is never used for authorization.

    Named `PrincipalRecord` because `app.auth.principal.Principal` is the
    per-request resolution of a caller — a credential kind and its scopes — of
    which this row is one input.
    """

    __tablename__ = "principal"

    login_name: Mapped[str | None] = mapped_column(unique=True)
    oidc_issuer: Mapped[str | None]
    oidc_subject: Mapped[str | None]
    #: Display only — the principal's email or name. Never an authorization input.
    display_name: Mapped[str | None]

    __table_args__ = (
        UniqueConstraint("oidc_issuer", "oidc_subject", name="uq_principal_oidc_identity"),
        CheckConstraint(
            "(oidc_issuer IS NULL) = (oidc_subject IS NULL)", name="oidc_identity_whole"
        ),
        CheckConstraint("login_name = lower(login_name)", name="login_name_lowercase"),
    )


class Membership(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A principal's role in a tenant (brief → *Users and permissions*). Exactly
    one per principal for now: `principal_id` is unique."""

    __tablename__ = "membership"

    principal_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("principal.id", ondelete="RESTRICT"), unique=True
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenant.id", ondelete="RESTRICT"), index=True
    )
    role: Mapped[Role] = mapped_column(TextEnum(Role))

    __table_args__ = (
        one_of("role", "membership_role"),
        # The target of the composite foreign key from `people` (rule 15): a person
        # names a membership of their own tenant.
        UniqueConstraint("tenant_id", "id", name="uq_membership_tenant_id_id"),
    )


class Credential(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A principal's local password verifier (local mode).

    `secret_hash` is an Argon2id encoded string — it carries its own salt and
    parameters, so verification needs no other column and a parameter bump is a
    re-hash on next login. `algorithm` records the scheme for a future rotation.
    One per principal; a credential change replaces the row and revokes every
    session of that principal.
    """

    __tablename__ = "credential"

    principal_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("principal.id", ondelete="RESTRICT"), unique=True
    )
    secret_hash: Mapped[str]
    algorithm: Mapped[str] = mapped_column(default="argon2id")

    __table_args__ = (one_of("algorithm", "credential_algorithm"),)


class Session(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A principal's browser session.

    The opaque session id lives only in the cookie; `token_hash` is its digest,
    so a database read cannot reconstruct a live session. Rotated on login,
    bounded by idle (`last_used_at`) and absolute (`expires_at`) expiry, and
    revoked — `revoked_at` set — on logout, credential change, OIDC rebind and a
    start in the other authentication mode. `auth_mode` is the mode that minted
    it: a session is authority only there.
    """

    __tablename__ = "session"

    principal_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("principal.id", ondelete="RESTRICT"), index=True
    )
    token_hash: Mapped[str] = mapped_column(unique=True, index=True)
    auth_mode: Mapped[AuthMode] = mapped_column(TextEnum(AuthMode))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (one_of("auth_mode", "auth_mode"),)


class PersonalAccessToken(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A personal access token — `ptk_<id>_<secret>` — belonging to one principal.

    Shown once. `token_prefix` is the public id looked up on presentation;
    `secret_hash` is the digest the presented secret is compared against with
    `hmac.compare_digest`. `scopes` is the granted set as canonical identifiers
    (`read`, `read,write`, `read,sensitive` …), validated by the service. A
    token's scopes narrow its principal and never widen it: what a request holds
    is the intersection with what the principal's role holds
    (`app.auth.principal.effective_scopes`). `expires_at` optional, `revoked_at`
    set on revocation, `last_used_at` updated on use.
    """

    __tablename__ = "personal_access_token"

    principal_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("principal.id", ondelete="RESTRICT"), index=True
    )
    token_prefix: Mapped[str] = mapped_column(unique=True, index=True)
    secret_hash: Mapped[str]
    name: Mapped[str]
    #: Canonical scope identifiers, comma-separated, validated by the service. The
    #: check holds the stored form to the `token_scope` vocabulary (rule 19).
    scopes: Mapped[str]
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(
            "scopes ~ '^(read|write|admin|sensitive)(,(read|write|admin|sensitive))*$'",
            name="scopes",
        ),
    )


class SecurityEvent(UUIDPrimaryKeyMixin, Base):
    """One security-relevant event (rule 17's security half).

    Each row carries the principal kind, the credential subject, the client
    address and the route or tool — **never a secret, never a request body**.
    `tenant_id` is the tenant the event happened in wherever it has one (a
    sign-in, a token minted, a claim), and null for an event that has none (a
    rejected Host, an anonymous failure, a start-up sweep); `principal_id` is the
    principal that acted, where one did, or the one a refused token belongs to
    (#32). `event_type` is a free-text vocabulary
    that grows with the features that emit it. Retention is a documented prune.
    No `updated_at`: audit rows are append-only.

    This is the security-event log the template copies, built there as
    `audit_event`. Rule 17's audit log of every write to a tenant-owned record —
    who wrote, through what, and the changeset — is `audit_log`; writes to the
    sign-in tables and to instance settings are recorded here, permanently
    (`docs/schema.md` → *The audit log*).
    """

    __tablename__ = "security_event"

    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        index=True,
    )
    event_type: Mapped[str] = mapped_column(index=True)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("tenant.id", ondelete="RESTRICT"), index=True
    )
    principal_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("principal.id", ondelete="RESTRICT")
    )
    #: The principal kind label (`session`, `pat:write`, `anon`, …) and its
    #: credential subject (session id, token id) — an id, never the secret.
    principal_kind: Mapped[str | None]
    principal_subject: Mapped[str | None]
    #: The client address as resolved for audit (behind TRUSTED_PROXIES) — the
    #: raw peer otherwise.
    client_address: Mapped[str | None]
    #: The route path or MCP tool name the event concerns.
    target: Mapped[str | None]
    #: A short structured note the event carries — never a body or a secret.
    detail: Mapped[str | None] = mapped_column(String(500))

    __table_args__ = (
        one_of("principal_kind", "principal_kind"),
        # An open vocabulary owned by the code: a format, not a list.
        CheckConstraint("event_type ~ '^[a-z]+(\\.[a-z_]+)+$'", name="event_type_shape"),
    )


class OidcLogin(UUIDPrimaryKeyMixin, Base):
    """One in-flight browser login at the OpenID Connect provider (OIDC mode).

    Created by `POST /auth/oidc/start`, consumed by `GET /auth/oidc/callback`,
    single-use and short-lived (`expires_at`, ten minutes). Two values bind the
    round trip to the browser that began it, both stored as digests: `state`
    travels through the provider and back in the URL, the **binding** value only
    in an `HttpOnly` cookie on this host — so a callback URL pasted into another
    browser, or forced onto a signed-in one by a hostile page, names no
    transaction. `nonce` is echoed inside the signed id_token and compared on
    return; the PKCE `code_verifier` is sent with the code exchange. `claiming`
    records that the setup token matched at start, so the callback may bind an
    identity. `reference_currency` carries the choice made on the setup screen to
    the callback that creates the first administrator (#58): set only when the
    start is a first claim, and never the setting itself. Never portable; expired
    rows are pruned when a new login starts.
    """

    __tablename__ = "oidc_login"

    state_hash: Mapped[str] = mapped_column(unique=True, index=True)
    binding_hash: Mapped[str]
    nonce: Mapped[str]
    code_verifier: Mapped[str]
    claiming: Mapped[bool] = mapped_column(default=False)
    #: ISO 4217 code: the reference currency chosen on the setup screen. Null: this
    #: sign-in is not a first claim, so it chooses nothing.
    reference_currency: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("reference_currency ~ '^[A-Z]{3}$'", name="reference_currency_code"),
    )


#: The MCP OAuth proxy's state store: one key-value table FastMCP's proxy reads
#: and writes through the `py-key-value-aio` PostgreSQL adapter — its dynamically
#: registered clients, consent transactions, authorization codes, the provider's
#: upstream tokens, the issued-token id mapping and refresh-token metadata, one
#: `collection` each (the adapter's word for a namespace). Every `value` is
#: Fernet-encrypted by the app before it reaches the row (`app/auth/mcp_oauth.py`),
#: so the database never holds an upstream token in clear. A `Table`, not a
#: mapped class: no service reads it by column — the store owns the row semantics
#: — but the schema has one owner (Alembic), whose DDL is the store's own so its
#: `CREATE TABLE IF NOT EXISTS` is a no-op. Never portable. Instance-level: a
#: grant's principal is carried inside its encrypted record, and the principal's
#: membership names its tenant.
MCP_OAUTH_STATE_TABLE = "mcp_oauth_state"

mcp_oauth_state = Table(
    MCP_OAUTH_STATE_TABLE,
    Base.metadata,
    Column("collection", Text, primary_key=True),
    Column("key", Text, primary_key=True),
    Column("value", JSONB, nullable=False),
    Column("ttl", Double),
    Column("created_at", DateTime(timezone=True)),
    Column("expires_at", DateTime(timezone=True)),
    Index(
        "idx_mcp_oauth_state_expires_at",
        "expires_at",
        postgresql_where=text("expires_at IS NOT NULL"),
    ),
)
