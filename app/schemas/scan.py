"""Request / response DTOs for automated gantry scan endpoints."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.scan import ScanStatus, ScanStepStatus


class ScanStartRequest(BaseModel):
    """Optional per-run overrides; omitted fields inherit defaults from Settings (.env)."""

    rows: int | None = Field(default=None, ge=1, le=20)
    cols: int | None = Field(default=None, ge=1, le=30)
    step_x_cm: float | None = Field(default=None, gt=0.1, le=200.0)
    step_y_cm: float | None = Field(default=None, gt=0.1, le=200.0)
    settle_seconds: float | None = Field(default=None, ge=0.0, le=30.0)
    use_esp32_speed: bool | None = None
    feed_rate_mm_min: int | None = Field(default=None, ge=100, le=300000)
    feed_x_mm_min: int | None = Field(default=None, ge=100, le=300000)
    feed_y_mm_min: int | None = Field(default=None, ge=100, le=300000)
    esp32_base_url: str | None = Field(default=None, min_length=1, max_length=255)
    camera_source: str | None = Field(default=None, min_length=1, max_length=255)
    output_dir: str | None = Field(default=None, min_length=1, max_length=500)
    dry_run: bool | None = None


class ScanStepRead(BaseModel):
    step_index: int
    row: int
    col: int
    x_cm: float
    y_cm: float
    status: ScanStepStatus
    image_path: str | None
    captured_at: datetime
    error: str | None = None

    model_config = ConfigDict(from_attributes=True)


class ScanJobRead(BaseModel):
    scan_id: str
    status: ScanStatus
    dry_run: bool
    rows: int
    cols: int
    step_x_cm: float
    step_y_cm: float
    settle_seconds: float
    feed_rate_mm_min: int
    output_dir: str
    total_steps: int
    current_step: int
    started_at: datetime
    finished_at: datetime | None = None
    error: str | None = None
    steps: list[ScanStepRead] = Field(default_factory=list)
    commands_sent: list[str] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class ScanJobPage(BaseModel):
    items: list[ScanJobRead]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    size: int = Field(ge=1)


class Esp32SettingsRead(BaseModel):
    esp32_base_url: str
    dry_run: bool
    x_steps_per_mm: float | None = None
    y_steps_per_mm: float | None = None
    x_max_rate_mm_min: float | None = None
    y_max_rate_mm_min: float | None = None
    x_accel_mm_s2: float | None = None
    y_accel_mm_s2: float | None = None
    x_max_travel_mm: float | None = None
    y_max_travel_mm: float | None = None
    hard_limits_enabled: bool | None = None
    homing_enabled: bool | None = None
    homing_dir_mask: int | None = None
    homing_pull_off_mm: float | None = None
    pull_off_position_mm: dict[str, float] | None = None
    raw: dict[int, float] = Field(default_factory=dict)

    model_config = ConfigDict(from_attributes=True)
