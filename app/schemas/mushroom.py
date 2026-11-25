"""Request / response DTOs; separate from ORM database models."""
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class MushroomStage(StrEnum):
    UNKNOWN = "UNKNOWN"
    PRIMORDIUM = "PRIMORDIUM"
    FRUITING = "FRUITING"
    MATURING = "MATURING"
    HARVEST_READY = "HARVEST_READY"


class MushroomCreate(BaseModel):
    code: str = Field(min_length=1, max_length=30, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=100)
    stage: MushroomStage = MushroomStage.UNKNOWN
    description: str | None = Field(default=None, max_length=2000)
    fruiting_started_at: datetime | None = None


class MushroomUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    stage: MushroomStage | None = None
    description: str | None = Field(default=None, max_length=2000)
    fruiting_started_at: datetime | None = None

    @model_validator(mode="after")
    def required_properties_cannot_be_null(self) -> "MushroomUpdate":
        for field in ("name", "stage"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class MushroomRead(BaseModel):
    id: int
    code: str
    name: str
    stage: MushroomStage
    description: str | None
    fruiting_started_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class MushroomPage(BaseModel):
    items: list[MushroomRead]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    size: int = Field(ge=1)
