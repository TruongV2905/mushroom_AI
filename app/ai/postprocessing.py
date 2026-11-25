"""Stage mapping, visual feature extraction (cm + HSV white rim), and harvest estimation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

import cv2
import numpy as np

from app.schemas.mushroom import MushroomStage

# Biological baseline remaining-days windows for Ganoderma lucidum (total cycle ~35 days).
STAGE_WINDOWS_DAYS: dict[MushroomStage, tuple[int, int]] = {
    MushroomStage.PRIMORDIUM: (25, 35),
    MushroomStage.FRUITING: (15, 25),
    MushroomStage.MATURING: (5, 14),
    MushroomStage.HARVEST_READY: (0, 3),
}

DEFAULT_CYCLE_DAYS = 35
MIN_GROWTH_RATE_CM_PER_DAY = 0.05
MAX_GROWTH_RATE_CM_PER_DAY = 3.0


@dataclass(frozen=True)
class RawDetection:
    label: str
    confidence: float
    bbox_xyxy: tuple[float, float, float, float]


@dataclass(frozen=True)
class GrowthSample:
    recorded_at: datetime
    diameter_cm: float | None
    white_rim_ratio: float | None = None
    stage: str | None = None


@dataclass(frozen=True)
class HarvestEstimate:
    harvest_ready: bool | None
    days_until_harvest: int | None
    harvest_window_days: tuple[int, int] | None
    estimation_method: str | None
    growth_rate_cm_per_day: float | None
    reason: str


def clamp_confidence(value: float) -> float:
    """Bound any real-valued confidence score to the interval [0.0, 1.0]."""
    return max(0.0, min(1.0, float(value)))


def map_label_to_stage(label: str) -> MushroomStage:
    """Normalize YOLO class names into canonical MushroomStage values."""
    key = label.strip().lower().replace("-", "_").replace(" ", "_")
    mapping = {
        "primordium": MushroomStage.PRIMORDIUM,
        "pinning": MushroomStage.PRIMORDIUM,
        "bud": MushroomStage.PRIMORDIUM,
        "1": MushroomStage.PRIMORDIUM,
        "fruiting": MushroomStage.FRUITING,
        "young": MushroomStage.FRUITING,
        "developing": MushroomStage.FRUITING,
        "stalk": MushroomStage.FRUITING,
        "maturing": MushroomStage.MATURING,
        "mature": MushroomStage.MATURING,
        "ganoderma": MushroomStage.MATURING,
        "0": MushroomStage.MATURING,
        "harvest_ready": MushroomStage.HARVEST_READY,
        "ready": MushroomStage.HARVEST_READY,
        "harvest": MushroomStage.HARVEST_READY,
        "spore": MushroomStage.HARVEST_READY,
    }
    return mapping.get(key, MushroomStage.UNKNOWN)


def measure_diameter_cm(
    bbox_xyxy: tuple[float, float, float, float],
    cm_per_pixel: float | None,
) -> float | None:
    """Convert detected cap span in pixels into physical centimeters using QR scale."""
    if cm_per_pixel is None or cm_per_pixel <= 0:
        return None
    x1, y1, x2, y2 = bbox_xyxy
    span_px = max(0.0, max(x2 - x1, y2 - y1))
    if span_px <= 0:
        return None
    return round(span_px * cm_per_pixel, 2)


def measure_white_rim_ratio(
    image_bgr: np.ndarray | None,
    bbox_xyxy: tuple[float, float, float, float],
) -> float | None:
    """Estimate fraction of white growing margin on the mushroom cap using HSV thresholds."""
    if image_bgr is None or image_bgr.size == 0:
        return None
    h, w = image_bgr.shape[:2]
    x1 = max(0, min(w - 1, int(round(bbox_xyxy[0]))))
    y1 = max(0, min(h - 1, int(round(bbox_xyxy[1]))))
    x2 = max(x1 + 1, min(w, int(round(bbox_xyxy[2]))))
    y2 = max(y1 + 1, min(h, int(round(bbox_xyxy[3]))))

    crop = image_bgr[y1:y2, x1:x2]
    if crop.size == 0:
        return None

    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    hue = hsv[:, :, 0]
    sat = hsv[:, :, 1]
    val = hsv[:, :, 2]

    # Exclude very dark background pixels inside the box corners.
    foreground_mask = val >= 35
    fg_count = int(np.count_nonzero(foreground_mask))
    if fg_count == 0:
        return 0.0

    # Match both pure white and pale cream/yellowish growth rims seen on Ganoderma lucidum.
    white_rim = (sat <= 65) & (val >= 175)
    cream_rim = (hue >= 15) & (hue <= 40) & (sat <= 125) & (val >= 170)
    rim_mask = foreground_mask & (white_rim | cream_rim)
    white_count = int(np.count_nonzero(rim_mask))
    return round(clamp_confidence(white_count / fg_count), 4)


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def compute_growth_rate_cm_per_day(
    history: list[GrowthSample],
    current_diameter_cm: float | None,
    now: datetime,
) -> float | None:
    """Compute positive growth velocity (cm/day) from prior QR-linked diameter measurements."""
    if current_diameter_cm is None or current_diameter_cm <= 0 or not history:
        return None
    now_utc = _as_utc(now)
    valid_points: list[tuple[float, float]] = []
    for sample in history:
        if sample.diameter_cm is None or sample.diameter_cm <= 0:
            continue
        elapsed_days = (now_utc - _as_utc(sample.recorded_at)).total_seconds() / 86400.0
        if elapsed_days >= 0.5:
            valid_points.append((elapsed_days, sample.diameter_cm))

    if not valid_points:
        return None

    # Use oldest valid point for stable multi-day average growth velocity.
    elapsed_days, earliest_diam = max(valid_points, key=lambda item: item[0])
    rate = (current_diameter_cm - earliest_diam) / elapsed_days
    if MIN_GROWTH_RATE_CM_PER_DAY <= rate <= MAX_GROWTH_RATE_CM_PER_DAY:
        return round(rate, 3)
    return None


def estimate_harvest(
    stage: MushroomStage,
    diameter_cm: float | None = None,
    white_rim_ratio: float | None = None,
    fruiting_started_at: datetime | None = None,
    history: list[GrowthSample] | None = None,
    target_diameter_cm: float = 11.0,
    now: datetime | None = None,
) -> HarvestEstimate:
    """Estimate days until harvest transparently from stage, visuals, age, and growth history."""
    now_utc = _as_utc(now or datetime.now(UTC))

    if stage == MushroomStage.UNKNOWN:
        return HarvestEstimate(
            harvest_ready=None,
            days_until_harvest=None,
            harvest_window_days=None,
            estimation_method=None,
            growth_rate_cm_per_day=None,
            reason="Detected stage is UNKNOWN; cannot estimate harvest time.",
        )

    low, high = STAGE_WINDOWS_DAYS[stage]
    growth_rate = compute_growth_rate_cm_per_day(history or [], diameter_cm, now_utc)

    if stage == MushroomStage.HARVEST_READY:
        return HarvestEstimate(
            harvest_ready=True,
            days_until_harvest=0,
            harvest_window_days=(low, high),
            estimation_method="STAGE_READY",
            growth_rate_cm_per_day=growth_rate,
            reason="Mushroom reached HARVEST_READY stage.",
        )

    # Level 2: Personalized growth trend from multi-day QR diameter history.
    if (
        growth_rate is not None
        and diameter_cm is not None
        and diameter_cm < target_diameter_cm
    ):
        projected = round((target_diameter_cm - diameter_cm) / growth_rate)
        clamped = max(max(1, low - 3), min(high + 3, projected))
        return HarvestEstimate(
            harvest_ready=False,
            days_until_harvest=clamped,
            harvest_window_days=(low, high),
            estimation_method="GROWTH_TREND",
            growth_rate_cm_per_day=growth_rate,
            reason=(
                f"Estimated from measured growth rate ({growth_rate:.2f} cm/day) "
                f"and current diameter ({diameter_cm:.2f} cm toward {target_diameter_cm:.1f} cm)."
            ),
        )

    # Level 1: Single-frame biological baseline refined by white-rim ratio and bag age.
    midpoint = (low + high) / 2.0
    estimate = midpoint
    methods: list[str] = []

    if white_rim_ratio is not None:
        # Thicker white rim (~0.40) => earlier in stage (closer to high); <0.05 => closer to low.
        rim_progress = clamp_confidence(white_rim_ratio / 0.40)
        visual_days = low + rim_progress * (high - low)
        estimate = visual_days
        methods.append("VISUAL")

    if fruiting_started_at is not None:
        elapsed_days = max(
            0.0, (now_utc - _as_utc(fruiting_started_at)).total_seconds() / 86400.0
        )
        age_remaining = max(0.0, DEFAULT_CYCLE_DAYS - elapsed_days)
        clamped_age = max(float(low), min(float(high), age_remaining))
        estimate = (estimate + clamped_age) / 2.0 if methods else clamped_age
        methods.append("AGE")

    days_left = max(1, round(estimate))
    if "VISUAL" in methods and "AGE" in methods:
        method_name = "STAGE_VISUAL_AND_AGE"
        reason = "Estimated from detected stage, HSV white-rim ratio, and bag fruiting age."
    elif "VISUAL" in methods:
        method_name = "STAGE_AND_VISUAL"
        reason = "Estimated from detected stage and HSV white-rim ratio."
    elif "AGE" in methods:
        method_name = "STAGE_AND_AGE"
        reason = "Estimated from detected stage and bag fruiting age."
    else:
        method_name = "STAGE_BASELINE"
        reason = "Estimated from biological stage baseline."

    return HarvestEstimate(
        harvest_ready=False,
        days_until_harvest=days_left,
        harvest_window_days=(low, high),
        estimation_method=method_name,
        growth_rate_cm_per_day=growth_rate,
        reason=reason,
    )
