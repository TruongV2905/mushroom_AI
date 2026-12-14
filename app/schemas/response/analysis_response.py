"""Response DTOs for AI inference and growth history."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.enums import MushroomStage


class ImageInfo(BaseModel):
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    format: Literal["JPEG", "PNG"]


class DetectionBox(BaseModel):
    label: str
    mapped_stage: MushroomStage
    confidence: float = Field(ge=0.0, le=1.0)
    bbox_xyxy: tuple[float, float, float, float]
    is_target: bool = False


class AnalysisResult(BaseModel):
    mushroom_id: int
    image: ImageInfo
    analysis_status: Literal[
        "MODEL_NOT_CONFIGURED",
        "COMPLETED",
        "NO_MUSHROOM_DETECTED",
    ] = "MODEL_NOT_CONFIGURED"
    qr_detected: bool = False
    qr_code: str | None = None
    qr_tilt_warning: str | None = None
    stage: MushroomStage | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    diameter_cm: float | None = Field(default=None, ge=0.0)
    white_rim_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    growth_rate_cm_per_day: float | None = None
    harvest_ready: bool | None = None
    days_until_harvest: int | None = Field(default=None, ge=0)
    harvest_window_days: tuple[int, int] | None = None
    estimation_method: str | None = None
    detections: list[DetectionBox] = Field(default_factory=list)
    original_image_url: str | None = None
    annotated_image_url: str | None = None
    model_version: str | None = None
    reason: str = "No validated AI model has been configured yet."


class AnalysisRecordRead(BaseModel):
    id: int
    mushroom_id: int
    analysis_status: str
    stage: MushroomStage | None
    confidence: float | None
    qr_code: str | None
    diameter_cm: float | None
    white_rim_ratio: float | None
    growth_rate_cm_per_day: float | None
    harvest_ready: bool | None
    days_until_harvest: int | None
    estimation_method: str | None
    original_image_url: str | None = None
    annotated_image_url: str | None = None
    model_version: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AnalysisRecordPage(BaseModel):
    items: list[AnalysisRecordRead]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    size: int = Field(ge=1)
