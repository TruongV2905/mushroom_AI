"""Domain entities for automated mushroom rack scanning (decoupled from HTTP schemas)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum


def utc_now() -> datetime:
    return datetime.now(UTC)


class ScanStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"
    FAILED = "FAILED"


class ScanStepStatus(StrEnum):
    CAPTURED = "CAPTURED"
    FAILED = "FAILED"


@dataclass
class ScanStep:
    step_index: int
    row: int
    col: int
    x_cm: float
    y_cm: float
    status: ScanStepStatus
    image_path: str | None = None
    captured_at: datetime = field(default_factory=utc_now)
    error: str | None = None

    def to_manifest_dict(self) -> dict[str, object]:
        return {
            "step_index": self.step_index,
            "row": self.row,
            "col": self.col,
            "x_cm": self.x_cm,
            "y_cm": self.y_cm,
            "status": self.status.value,
            "image_path": self.image_path,
            "captured_at": self.captured_at.isoformat(),
            "error": self.error,
        }


@dataclass
class ScanSession:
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
    current_step: int = 0
    started_at: datetime = field(default_factory=utc_now)
    finished_at: datetime | None = None
    error: str | None = None
    steps: list[ScanStep] = field(default_factory=list)
    commands_sent: list[str] = field(default_factory=list)

    def to_manifest_dict(self) -> dict[str, object]:
        return {
            "scan_id": self.scan_id,
            "status": self.status.value,
            "dry_run": self.dry_run,
            "rows": self.rows,
            "cols": self.cols,
            "step_x_cm": self.step_x_cm,
            "step_y_cm": self.step_y_cm,
            "settle_seconds": self.settle_seconds,
            "feed_rate_mm_min": self.feed_rate_mm_min,
            "output_dir": self.output_dir,
            "total_steps": self.total_steps,
            "current_step": self.current_step,
            "started_at": self.started_at.isoformat(),
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "error": self.error,
            "steps": [step.to_manifest_dict() for step in self.steps],
            "commands_sent": list(self.commands_sent),
        }
