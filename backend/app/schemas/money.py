"""Exact decimal text for display alongside the integer minor units."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel


class Amount(BaseModel):
    currency: str
    amount_minor: int
    amount: str


class Cost(BaseModel):
    acquisition_id: UUID | None = None
    line_id: UUID | None = None
    currency: str | None = None
    amount_minor: int | None = None
    amount: str | None = None
    snapshot: Amount | None = None
    reason: Literal["assembly", "no_acquisition", "unknown_line", "unknown_share"] | None = None
