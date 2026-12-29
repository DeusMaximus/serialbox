"""The writable surface of reference records (#258). No client timestamps or tenant keys."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_serializer

from app.schemas.base import RequestModel

Offset = Annotated[int, Field(ge=0, le=2**31 - 1)]
Limit = Annotated[int, Field(ge=1, le=100)]
Name = Annotated[str, Field(max_length=200)]
PlaceKind = Literal["site", "room", "rack", "shelf", "box", "other"]
Order = Annotated[int, Field(strict=True, ge=-(2**31), le=2**31 - 1)]
Day = Annotated[str, Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")]
FieldType = Literal["text", "number", "yes_no", "date", "select"]


class Input(RequestModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class New(Input):
    name: Name


class Edit(Input):
    name: Name | None = None
    rename: Name | None = None
    reason: str | None = None
    archived: StrictBool | None = None


class Record(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime


class Page[T](BaseModel):
    items: list[T]
    offset: int
    limit: int
    has_more: bool


class NewPerson(New):
    notes: str | None = None


class EditPerson(Edit):
    notes: str | None = None
    # The only membership assignment is the claim. An attempted unlink runs S12.
    membership_id: None = None


class Person(Record):
    name: str
    membership_id: UUID | None
    notes: str | None


class NewPlace(New):
    kind: PlaceKind
    parent_id: UUID | None = None
    notes: str | None = None


class EditPlace(Edit):
    kind: PlaceKind | None = None
    parent_id: UUID | None = None
    notes: str | None = None


class Place(Record):
    name: str
    kind: PlaceKind
    parent_id: UUID | None
    notes: str | None


class NewParty(New):
    url: str | None = None
    notes: str | None = None


class EditParty(Edit):
    url: str | None = None
    notes: str | None = None


class Party(Record):
    name: str
    url: str | None
    notes: str | None


class NewCategory(New):
    section_id: UUID | None = None
    asset_tags_in_use: StrictBool | None = None


class EditCategory(Edit):
    asset_tags_in_use: StrictBool | None = None


class Category(Record):
    name: str
    section_id: UUID
    asset_tags_in_use: bool | None


class NewSlot(New):
    product_id: UUID
    slot_type: str | None = None
    sort_order: Order = 0


class EditSlot(Edit):
    slot_type: str | None = None
    sort_order: Order | None = None


class Slot(Record):
    name: str
    product_id: UUID
    slot_type: str | None
    sort_order: int


class NewField(Input):
    key: Name
    label: str
    description: str
    data_type: FieldType
    unit: str | None = None
    options: list[str] | None = None


class ProductField(Record):
    key: str
    label: str
    description: str
    data_type: FieldType
    unit: str | None
    options: list[str] | None


class Specification(Input):
    field_id: UUID
    value_text: str | None = None
    # Plain decimal text keeps the digits the client entered, even in a browser.
    value_number: Annotated[str, Field(pattern=r"^-?[0-9]{1,36}(\.[0-9]{1,18})?$")] | None = None
    value_unit: str | None = None
    value_bool: StrictBool | None = None
    value_date: Day | None = None


class StoredSpecification(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    field_id: UUID
    data_type: FieldType
    value_text: str | None
    value_number: Decimal | None
    value_unit: str | None
    value_bool: bool | None
    value_date: date | None

    @field_serializer("value_number")
    def plain_decimal(self, value: Decimal | None) -> str | None:
        # Decimal's str() can use exponents that the input grammar does not accept.
        return format(value, "f") if value is not None else None


class ProductDetails(Input):
    model_number: Name | None = None
    manufacturer_party_id: UUID | None = None
    default_category_id: UUID | None = None
    end_of_life_on: Day | None = None
    end_of_life_on_latest: Day | None = None
    notes: str | None = None
    specifications: list[Specification] = Field(default_factory=list, max_length=100)


class NewProduct(New, ProductDetails):
    pass


class EditProduct(Edit, ProductDetails):
    pass


class Product(Record):
    name: str
    model_number: str | None
    manufacturer_party_id: UUID | None
    default_category_id: UUID | None
    end_of_life_on: date | None
    end_of_life_on_latest: date | None
    end_of_life_precision: Literal["unknown", "approximate", "exact"]
    notes: str | None
    specifications: list[StoredSpecification]
