"""An item's history as rows of what happened (#264). Read only: M1c corrects events.

A link names a related record by id and name, and an item by its tag and
product too, which is what an unnamed item is called by. Absent (null) means the event has
no such link. A link whose record the caller cannot see keeps its place with a
null id and name, so a masked record is never mistaken for none (rule 11).
"""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

Precision = Literal["unknown", "exact", "approximate"]


class ItemLink(BaseModel):
    item_id: UUID | None
    name: str | None
    form: str | None
    #: Its assigned asset tag and its product's name, for an item with no name.
    asset_tag: str | None
    product: str | None


class Stay(BaseModel):
    """An installation this event opened or closed: its parent and slot."""

    item_id: UUID | None
    name: str | None
    asset_tag: str | None
    product: str | None
    slot_id: UUID | None
    slot: str | None


class PlaceLink(BaseModel):
    place_id: UUID | None
    name: str | None
    position: str | None


class PersonLink(BaseModel):
    person_id: UUID | None
    name: str | None


class Assignee(BaseModel):
    person_id: UUID | None
    place_id: UUID | None
    name: str | None


class Event(BaseModel):
    id: UUID
    type: str
    #: The item it happened to: the requested item, or a part recorded with it as the system.
    item: ItemLink
    occurred_at: date | None
    occurred_at_latest: date | None
    occurred_precision: Precision
    recorded_at: datetime
    #: The root the item was under when the event was entered. Null: none was recorded.
    system: ItemLink | None
    from_stage: str | None
    to_stage: str | None
    to_disposition: str | None
    from_condition: str | None
    to_condition: str | None
    notes: str | None
    installed_in: Stay | None
    removed_from: Stay | None
    placed_at: PlaceLink | None
    left_place: PlaceLink | None
    owner: PersonLink | None
    assignee: Assignee | None
