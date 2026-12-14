"""Request DTOs for mushroom CRUD."""

from datetime import datetime

from pydantic import BaseModel, Field, model_validator

from app.schemas.enums import MushroomStage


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
