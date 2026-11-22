"""Every table revision 001 creates (`docs/schema.md`; the literal lists are its
appendices). Importing this package registers all of them on `Base.metadata`, which
is what Alembic compares the database with."""

from app.models.acquisitions import (
    Acquisition,
    AcquisitionLine,
    AcquisitionLineItem,
)
from app.models.attention import (
    AlertDelivery,
    AlertState,
    NotificationTarget,
)
from app.models.audit_log import (
    AuditLog,
)
from app.models.auth import (
    MCP_OAUTH_STATE_TABLE,
    Credential,
    Membership,
    OidcLogin,
    PersonalAccessToken,
    PrincipalRecord,
    SecurityEvent,
    Session,
    Tenant,
    mcp_oauth_state,
)
from app.models.base import Base
from app.models.cases import (
    Case,
    CaseCost,
    CaseEntry,
    Claim,
)
from app.models.changesets import (
    Changeset,
    ChangesetFile,
)
from app.models.coverage import (
    Coverage,
    CoverageItem,
    CoverageTemplate,
    CoverageUsageLimit,
)
from app.models.enums import Role
from app.models.history import (
    Correction,
    Event,
)
from app.models.items import (
    AssetTag,
    Item,
    ItemSlot,
)
from app.models.provenance import (
    Attachment,
    AttachmentLink,
    ExternalReference,
)
from app.models.records import (
    Category,
    Field,
    Party,
    Person,
    Place,
    Product,
    ProductFieldValue,
    ProductSlot,
    Section,
)
from app.models.relationships import (
    Assignment,
    Disposal,
    Installation,
    Lineage,
    Link,
    Ownership,
    Placement,
    RolePeriod,
    SupportPeriod,
)
from app.models.settings import (
    BackupRun,
    InstanceSettings,
    TenantSettings,
)
from app.models.vocabularies import VOCABULARIES

__all__ = [
    "Acquisition",
    "AcquisitionLine",
    "AcquisitionLineItem",
    "AlertDelivery",
    "AlertState",
    "AssetTag",
    "Assignment",
    "Attachment",
    "AttachmentLink",
    "AuditLog",
    "BackupRun",
    "Base",
    "Case",
    "CaseCost",
    "CaseEntry",
    "Category",
    "Changeset",
    "ChangesetFile",
    "Claim",
    "Correction",
    "Coverage",
    "CoverageItem",
    "CoverageTemplate",
    "CoverageUsageLimit",
    "Credential",
    "Disposal",
    "Event",
    "ExternalReference",
    "Field",
    "Installation",
    "InstanceSettings",
    "Item",
    "ItemSlot",
    "Lineage",
    "Link",
    "mcp_oauth_state",
    "MCP_OAUTH_STATE_TABLE",
    "Membership",
    "NotificationTarget",
    "OidcLogin",
    "Ownership",
    "Party",
    "Person",
    "PersonalAccessToken",
    "Place",
    "Placement",
    "PrincipalRecord",
    "Product",
    "ProductFieldValue",
    "ProductSlot",
    "Role",
    "RolePeriod",
    "Section",
    "SecurityEvent",
    "Session",
    "SupportPeriod",
    "Tenant",
    "TenantSettings",
    "VOCABULARIES",
]
