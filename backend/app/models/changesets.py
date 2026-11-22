"""Changesets: a draft is one row whose records exist only in its manifest
(`docs/schema.md` → *Changesets*). There is no `is_draft` column anywhere.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDPrimaryKeyMixin
from app.models.vocabularies import one_of


class Changeset(UUIDPrimaryKeyMixin, Base):
    """A draft changeset and, once confirmed, the record of what it created. The draft's records
    exist only inside `manifest`. No other table holds a draft row, apart from the tags and files
    the draft holds for itself."""

    __tablename__ = "changesets"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: Draft or confirmed. A discarded changeset is deleted, not marked.
    status: Mapped[str] = mapped_column(Text, server_default=text("'draft'"))
    #: What wrote it.
    source: Mapped[str] = mapped_column(Text)
    #: A label for the review list. Null: none.
    title: Mapped[str | None] = mapped_column(Text)
    #: The agent's or importer's notes on where the data came from. Null: none.
    source_notes: Mapped[str | None] = mapped_column(Text)
    #: The ordered operations with their temporary local ids, and the rows an import skipped
    #: (Changesets -> The manifest).
    manifest: Mapped[Any] = mapped_column(JSONB)
    #: Bumped on every edit to the draft, so two editors cannot overwrite each other.
    revision: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    #: Written at confirm: each local id and the record it became. Null: still a draft.
    result: Mapped[Any | None] = mapped_column(JSONB)
    #: Who opened it. Null: scheduled work with no signed-in caller.
    created_by_principal_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("principal.id", ondelete="RESTRICT")
    )
    #: Null: still a draft.
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: Who confirmed it. Null: still a draft.
    confirmed_by_principal_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("principal.id", ondelete="RESTRICT")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), onupdate=func.now()
    )

    __table_args__ = (
        one_of("status", "changeset_status"),
        one_of("source", "write_source"),
        UniqueConstraint("tenant_id", "id", name="uq_changesets_tenant_id_id"),
        UniqueConstraint("tenant_id", "id", "status", name="uq_changesets_tenant_id_id_status"),
        CheckConstraint(
            (
                "(status = 'confirmed') = (confirmed_at IS NOT NULL) AND (status = 'confirmed') = "
                "(result IS NOT NULL) AND (status = 'confirmed') = (confirmed_by_principal_id IS "
                "NOT NULL)"
            ),
            name="confirmed_fields",
        ),
        CheckConstraint(
            (
                "CASE WHEN jsonb_typeof(manifest -> 'version') = 'number' THEN (manifest ->> "
                "'version')::numeric >= 1 AND (manifest ->> 'version')::numeric = trunc((manifest "
                "->> 'version')::numeric) ELSE false END"
            ),
            name="manifest_has_version",
        ),
        CheckConstraint("revision >= 0", name="revision_non_negative"),
        Index("ix_changesets_status", "tenant_id", "status", "created_at"),
    )


class ChangesetFile(UUIDPrimaryKeyMixin, Base):
    """A file uploaded for a draft, such as the receipt an agent read. It becomes an `attachments`
    row at confirm, pointing at the same stored bytes. Until then nothing outside the draft can see
    it."""

    __tablename__ = "changeset_files"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The draft. Discarding it deletes the row.
    changeset_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: The temporary id the manifest uses for the file.
    local_id: Mapped[str] = mapped_column(Text)
    #: The original file name.
    filename: Mapped[str] = mapped_column(Text)
    #: The MIME type.
    media_type: Mapped[str] = mapped_column(Text)
    #: The size.
    byte_size: Mapped[int] = mapped_column(BigInteger)
    #: The content digest.
    sha256: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_changeset_files_tenant_id_id"),
        UniqueConstraint(
            "tenant_id", "changeset_id", "local_id", name="uq_changeset_files_local_id"
        ),
        CheckConstraint("byte_size >= 0", name="byte_size_non_negative"),
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256_shape"),
        ForeignKeyConstraint(
            ["tenant_id", "changeset_id"],
            ["changesets.tenant_id", "changesets.id"],
            name="fk_changeset_files_changeset_id_changesets",
            ondelete="CASCADE",
        ),
    )
