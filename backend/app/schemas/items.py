"""Direct item entry. Dates take bounds, never a client-supplied recording time."""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StringConstraints

from app.schemas.money import Cost
from app.schemas.records import Day, Input, Name

Precision = Literal["unknown", "exact", "approximate"]
# Preserve controls and non-ASCII whitespace for the service's label check.
Label = Annotated[str, StringConstraints(strip_whitespace=False, max_length=200)]
Prefix = Annotated[str, StringConstraints(strip_whitespace=False, max_length=180)]


class Details(Input):
    category_id: UUID | None = None
    product_id: UUID | None = None
    name: Name | None = None
    serial: Name | None = None
    unit_count: StrictInt | None = None
    stage: str | None = None
    disposition: str | None = None
    condition: str | None = None
    last_verified_on: Day | None = None
    original_purchase_on: Day | None = None
    original_purchase_on_latest: Day | None = None
    manufactured_on: Day | None = None
    manufactured_on_latest: Day | None = None
    notes: str | None = None
    asset_tag: Label | None = None
    place_id: UUID | None = None
    position: str | None = None
    occurred_at: Day | None = None
    occurred_at_latest: Day | None = None


class NewItem(Details):
    form: str
    stage: str
    section_id: UUID | None = None
    owner_id: UUID | None = None
    assignee_person_id: UUID | None = None
    assignee_place_id: UUID | None = None


class EditItem(Details):
    rename: Name | None = None
    reason: str | None = None


class Item(BaseModel):
    cost: Cost | None = None
    id: UUID
    section_id: UUID
    category_id: UUID | None
    product_id: UUID | None
    form: str
    name: str | None
    serial: str | None
    unit_count: int
    stage: str
    disposition: str | None
    condition: str
    last_verified_on: date | None
    original_purchase_on: date | None
    original_purchase_on_latest: date | None
    original_purchase_precision: Precision
    manufactured_on: date | None
    manufactured_on_latest: date | None
    manufactured_precision: Precision
    notes: str | None
    owner_id: UUID
    assignee_person_id: UUID | None
    assignee_place_id: UUID | None
    root_id: UUID
    place_id: UUID | None
    position: str | None
    asset_tag: str | None = None
    created_at: datetime
    updated_at: datetime


class SectionTags(Input):
    section_id: UUID
    asset_tags_in_use: StrictBool | None


class EditTags(Input):
    asset_tag_auto: StrictBool | None = None
    asset_tag_digits: Annotated[int, Field(strict=True, ge=1, le=12)] | None = None
    asset_tag_next: Annotated[int, Field(strict=True, ge=1, le=2**63 - 1)] | None = None
    asset_tag_prefix: Prefix | None = None
    asset_tags_systems: StrictBool | None = None
    asset_tags_parts: StrictBool | None = None
    asset_tags_accessories: StrictBool | None = None
    asset_tags_expansions: StrictBool | None = None
    section: SectionTags | None = None


class TagSettings(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    asset_tag_auto: bool
    asset_tag_digits: int
    asset_tag_next: int
    asset_tag_prefix: str
    asset_tags_systems: bool
    asset_tags_parts: bool
    asset_tags_accessories: bool
    asset_tags_expansions: bool
    sections: list[SectionTags]
