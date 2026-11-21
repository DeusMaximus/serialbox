from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.enums import DateStyle, HourCycle
from app.schemas.base import RequestModel


class InstanceSettingsRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    interface_language: str
    date_style: DateStyle
    hour_cycle: HourCycle
    updated_at: datetime


class InstanceSettingsUpdate(RequestModel):
    """PATCH payload — only supplied fields change.

    Every field is optional-to-omit but none is nullable on the row: the service
    reads `model_fields_set`, so an explicit null is a refused instruction rather
    than "leave it alone". String fields stay plain strings here — canonical
    casing and membership (a supported language) live in
    services/instance_settings.py, where the CSV importer can share the same
    predicates (rule 16: the guards are shared, never the mutation path).
    """

    model_config = ConfigDict(extra="forbid")

    interface_language: str | None = None
    date_style: DateStyle | None = None
    hour_cycle: HourCycle | None = None
