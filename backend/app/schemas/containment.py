"""Containment actions and flat tree results. Depth is independent of JSON nesting."""

from datetime import date
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints

from app.schemas.records import Day, Input


class Occurrence(Input):
    occurred_at: Day | None = None
    occurred_at_latest: Day | None = None


class Destination(Occurrence):
    # As on the item path, even whitespace is part of the reference.
    parent_item_id: Annotated[str, StringConstraints(strip_whitespace=False)]
    slot_id: UUID | None = None
    purpose: str | None = None


class Removal(Occurrence):
    place_id: UUID | None = None
    position: str | None = None
    stage: str | None = None


class Amendment(Input):
    slot_id: UUID | None = None
    opened_at: Day | None = None
    opened_at_latest: Day | None = None
    closed_at: Day | None = None
    closed_at_latest: Day | None = None
    reason: str | None = None


class Slot(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    product_slot_id: UUID | None
    name: str
    slot_type: str | None
    sort_order: int


class Stay(BaseModel):
    id: UUID
    item_id: UUID
    parent_item_id: UUID
    slot_id: UUID | None
    purpose: str | None
    opened_event_id: UUID
    opened_at: date | None
    opened_at_latest: date | None
    closed_event_id: UUID | None
    closed_at: date | None
    closed_at_latest: date | None


class Node(BaseModel):
    item_id: UUID
    name: str | None
    form: str
    parent_item_id: UUID | None
    installation_id: UUID | None
    slot_id: UUID | None
    slot: str | None
    purpose: str | None
    depth: int
