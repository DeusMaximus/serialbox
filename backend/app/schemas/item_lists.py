"""The five menu views of the same item collection."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.schemas.money import Cost

Entry = Literal["systems", "phones_tablets", "parts", "accessories", "expansions"]
Parts = Literal["spare", "installed", "all"]


class Counts(BaseModel):
    systems: int = 0
    phones_tablets: int = 0
    parts: int = 0
    accessories: int = 0
    expansions: int = 0


class Parent(BaseModel):
    item_id: UUID
    name: str | None
    slot_id: UUID | None
    slot: str | None


class Row(BaseModel):
    id: UUID
    section_id: UUID
    form: str
    role: str | None
    name: str | None
    serial: str | None
    asset_tag: str | None = None
    product_id: UUID | None
    product_name: str | None
    stage: str
    disposition: str | None
    cost: Cost | None = None
    path: list[Parent] | None
    root_id: UUID | None
    place_id: UUID | None
    place_name: str | None
    position: str | None
