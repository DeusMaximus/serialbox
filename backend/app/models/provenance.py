"""External references and attachments (`docs/schema.md` → *External references*,
*Attachments*): one nullable composite key per kind of target, and exactly one set (rule
14).
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDPrimaryKeyMixin
from app.models.vocabularies import one_of


class ExternalReference(UUIDPrimaryKeyMixin, Base):
    """Where a record came from: a (source, external id) pair pointing at exactly one item, product,
    place, person or acquisition."""

    __tablename__ = "external_references"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The source system's key, such as `oldtool`, `unifi` or `action1`.
    source: Mapped[str] = mapped_column(Text)
    #: The record's id in that source, such as `asset/27`.
    external_id: Mapped[str] = mapped_column(Text)
    #: Set when the reference points at an item.
    item_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: Set when it points at a product.
    product_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: Set when it points at a place.
    place_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: Set when it points at a person.
    person_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: Set when it points at an acquisition.
    acquisition_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: How the reference was established: carried by an import, confirmed from a serial or MAC
    #: match, or entered by hand.
    matched_by: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )

    __table_args__ = (
        one_of("matched_by", "external_reference_match"),
        UniqueConstraint("tenant_id", "id", name="uq_external_references_tenant_id_id"),
        UniqueConstraint("tenant_id", "source", "external_id", name="uq_external_references_pair"),
        CheckConstraint(
            "num_nonnulls(item_id, product_id, place_id, person_id, acquisition_id) = 1",
            name="one_target",
        ),
        CheckConstraint("source ~ '^[a-z0-9][a-z0-9_.-]*$'", name="source_shape"),
        CheckConstraint("btrim(external_id) <> ''", name="external_id_not_blank"),
        ForeignKeyConstraint(
            ["tenant_id", "item_id"],
            ["items.tenant_id", "items.id"],
            name="fk_external_references_item_id_items",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["products.tenant_id", "products.id"],
            name="fk_external_references_product_id_products",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "place_id"],
            ["places.tenant_id", "places.id"],
            name="fk_external_references_place_id_places",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "person_id"],
            ["people.tenant_id", "people.id"],
            name="fk_external_references_person_id_people",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "acquisition_id"],
            ["acquisitions.tenant_id", "acquisitions.id"],
            name="fk_external_references_acquisition_id_acquisitions",
            ondelete="RESTRICT",
        ),
        Index("ix_external_references_item", "tenant_id", "item_id"),
        Index("ix_external_references_product", "tenant_id", "product_id"),
        Index("ix_external_references_place", "tenant_id", "place_id"),
        Index("ix_external_references_person", "tenant_id", "person_id"),
        Index("ix_external_references_acquisition", "tenant_id", "acquisition_id"),
    )


class Attachment(UUIDPrimaryKeyMixin, Base):
    """A file record: a photo, a manual, or evidence such as a receipt. The row points into the
    instance's attachment store by key, or out to a document held in another system. It never holds
    the bytes."""

    __tablename__ = "attachments"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: What it is. `evidence` is what the visibility rule hides from users and puts behind the
    #: sensitive scope.
    kind: Mapped[str] = mapped_column(Text)
    #: `stored`: in the instance's attachment store. `linked`: held elsewhere and referred to.
    storage: Mapped[str] = mapped_column(Text)
    #: The original file name. Null: a linked document with no name recorded.
    filename: Mapped[str | None] = mapped_column(Text)
    #: The MIME type. Null: not known for a linked document.
    media_type: Mapped[str | None] = mapped_column(Text)
    #: The size. Null: a linked document.
    byte_size: Mapped[int | None] = mapped_column(BigInteger)
    #: The content digest. Null: a linked document.
    sha256: Mapped[str | None] = mapped_column(Text)
    #: The system that holds a linked document, such as `paperless`. Null: stored here.
    external_source: Mapped[str | None] = mapped_column(Text)
    #: The document's id there. Null: stored here.
    external_id: Mapped[str | None] = mapped_column(Text)
    #: A link to it. Null: none recorded.
    external_url: Mapped[str | None] = mapped_column(Text)
    #: Null: none.
    description: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )

    __table_args__ = (
        one_of("kind", "attachment_kind"),
        one_of("storage", "attachment_storage"),
        UniqueConstraint("tenant_id", "id", name="uq_attachments_tenant_id_id"),
        CheckConstraint(
            (
                "(storage = 'stored') = (sha256 IS NOT NULL) AND (storage = 'stored') = (byte_size "
                "IS NOT NULL)"
            ),
            name="stored_shape",
        ),
        CheckConstraint(
            "storage <> 'stored' OR (filename IS NOT NULL AND media_type IS NOT NULL)",
            name="stored_has_name",
        ),
        CheckConstraint("byte_size >= 0", name="byte_size_non_negative"),
        CheckConstraint(
            (
                "(storage = 'linked') = (external_source IS NOT NULL) AND (storage = 'linked') = "
                "(external_id IS NOT NULL)"
            ),
            name="linked_shape",
        ),
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256_shape"),
        Index("ix_attachments_sha256", "tenant_id", "sha256"),
    )


class AttachmentLink(UUIDPrimaryKeyMixin, Base):
    """What an attachment is attached to: exactly one item, product, acquisition, coverage, case or
    case entry. Every read reaches an attachment through this table, which is where the visibility
    rule applies."""

    __tablename__ = "attachment_links"

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("tenant.id", ondelete="RESTRICT"))
    #: The file.
    attachment_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    #: Set when it is attached to an item.
    item_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: Set when it is attached to a product.
    product_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: Set when it is attached to an acquisition.
    acquisition_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: Set when it is attached to a coverage.
    coverage_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: Set when it is attached to a case.
    case_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: Set when it is attached to a case entry.
    case_entry_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    #: What the file shows. Null: none.
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_attachment_links_tenant_id_id"),
        CheckConstraint(
            (
                "num_nonnulls(item_id, product_id, acquisition_id, coverage_id, case_id, "
                "case_entry_id) = 1"
            ),
            name="one_target",
        ),
        UniqueConstraint(
            "tenant_id",
            "attachment_id",
            "item_id",
            "product_id",
            "acquisition_id",
            "coverage_id",
            "case_id",
            "case_entry_id",
            name="uq_attachment_links_once",
            postgresql_nulls_not_distinct=True,
        ),
        ForeignKeyConstraint(
            ["tenant_id", "attachment_id"],
            ["attachments.tenant_id", "attachments.id"],
            name="fk_attachment_links_attachment_id_attachments",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "item_id"],
            ["items.tenant_id", "items.id"],
            name="fk_attachment_links_item_id_items",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["products.tenant_id", "products.id"],
            name="fk_attachment_links_product_id_products",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "acquisition_id"],
            ["acquisitions.tenant_id", "acquisitions.id"],
            name="fk_attachment_links_acquisition_id_acquisitions",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "coverage_id"],
            ["coverages.tenant_id", "coverages.id"],
            name="fk_attachment_links_coverage_id_coverages",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "case_id"],
            ["cases.tenant_id", "cases.id"],
            name="fk_attachment_links_case_id_cases",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "case_entry_id"],
            ["case_entries.tenant_id", "case_entries.id"],
            name="fk_attachment_links_case_entry_id_case_entries",
            ondelete="RESTRICT",
        ),
        Index("ix_attachment_links_item", "tenant_id", "item_id"),
        Index("ix_attachment_links_acquisition", "tenant_id", "acquisition_id"),
        Index("ix_attachment_links_coverage", "tenant_id", "coverage_id"),
        Index("ix_attachment_links_case", "tenant_id", "case_id"),
    )
