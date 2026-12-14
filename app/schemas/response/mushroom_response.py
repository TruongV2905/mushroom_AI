"""Response DTOs for mushroom CRUD."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.enums import MushroomStage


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
