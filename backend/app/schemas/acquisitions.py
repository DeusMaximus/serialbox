"""A receipt enters as one operation. Amendments address existing rows by id."""

from datetime import date, datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.items import NewItem, Precision
from app.schemas.money import Amount
from app.schemas.records import Day, Input


class Snapshot(Input):
    currency: str
    amount: str


class ShareFields(Input):
    item_id: Annotated[str, StringConstraints(strip_whitespace=False)] | None = None
    allocated: str | None = None


class NewShare(ShareFields):
    new_item: NewItem | None = None


class EditShare(ShareFields):
    id: UUID


class LineFields(Input):
    description: str | None = None
    amount: str | None = None
    snapshot: Snapshot | None = None


class NewLine(LineFields):
    kind: str
    shares: list[NewShare] = Field(default_factory=list, max_length=100)


class EditLine(LineFields):
    id: UUID
    kind: str | None = None
    shares: list[EditShare] = Field(default_factory=list, max_length=100)


class Details(Input):
    acquired_on: Day | None = None
    acquired_on_latest: Day | None = None
    seller_party_id: UUID | None = None
    marketplace_party_id: UUID | None = None
    seller_type: str | None = None
    condition: str | None = None
    order_reference: str | None = None
    notes: str | None = None


class NewAcquisition(Details):
    kind: str
    currency: str
    lines: list[NewLine] = Field(min_length=1, max_length=100)


class EditAcquisition(Details):
    reason: str | None = None
    kind: str | None = None
    currency: str | None = None
    lines: list[EditLine] = Field(default_factory=list, max_length=100)
    add_lines: list[NewLine] = Field(default_factory=list, max_length=100)


class Share(BaseModel):
    id: UUID
    item_id: UUID
    allocated_minor: int | None
    allocated: str | None


class Line(BaseModel):
    id: UUID
    position: int
    kind: str
    description: str | None
    amount_minor: int | None
    amount: str | None
    snapshot: Amount | None
    shares: list[Share]
    unallocated_minor: int | None
    unallocated: str | None


class Header(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    kind: str
    currency: str
    acquired_on: date | None
    acquired_on_latest: date | None
    acquired_precision: Precision
    seller_party_id: UUID | None
    marketplace_party_id: UUID | None
    seller_type: str
    condition: str
    order_reference: str | None
    notes: str | None
    created_at: datetime
    updated_at: datetime


class Acquisition(Header):
    lines: list[Line]


class ReferenceCurrency(BaseModel):
    """What a receipt's conversion is into. Null: nobody has chosen one yet.
    `supported` is false for a null code and for a code with no entry in the
    scale table, which no snapshot can be entered in."""

    reference_currency: str | None
    supported: bool
