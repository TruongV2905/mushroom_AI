"""Lightweight YOLO mushroom presence detector + ROI/size filtering + bbox renderer."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

import cv2
import numpy as np

from app.ai.inference import MushroomDetector, decode_image_bgr
from app.ai.postprocessing import RawDetection

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RoiBox:
    """Normalized [0.0, 1.0] Region of Interest for filtering out lower-shelf / side-column bags."""

    x_min: float = 0.0
    x_max: float = 1.0
    y_min: float = 0.0
    y_max: float = 1.0

    @property
    def is_full_frame(self) -> bool:
        return (
            self.x_min <= 0.0
            and self.x_max >= 1.0
            and self.y_min <= 0.0
            and self.y_max >= 1.0
        )

    def to_pixel_rect(self, width: int, height: int) -> tuple[int, int, int, int]:
        x1 = max(0, min(width, int(round(self.x_min * width))))
        y1 = max(0, min(height, int(round(self.y_min * height))))
        x2 = max(x1, min(width, int(round(self.x_max * width))))
        y2 = max(y1, min(height, int(round(self.y_max * height))))
        return x1, y1, x2, y2


@dataclass(frozen=True)
class FrameDetectionResult:
    """Output of running YOLO presence check on a single captured JPEG frame."""

    detections: list[RawDetection] = field(default_factory=list)
    annotated_jpeg: bytes | None = None

    @property
    def count(self) -> int:
        return len(self.detections)


def filter_edge_detections(
    detections: list[RawDetection],
    width: int,
    height: int,
    edge_margin_px: int,
) -> tuple[list[RawDetection], list[RawDetection]]:
    """Split detections into (kept, skipped_edge) based on border proximity."""
    if edge_margin_px <= 0 or not detections:
        return list(detections), []

    kept: list[RawDetection] = []
    skipped: list[RawDetection] = []
    for det in detections:
        x1, y1, x2, y2 = det.bbox_xyxy
        touches_edge = (
            x1 <= edge_margin_px
            or y1 <= edge_margin_px
            or x2 >= (width - edge_margin_px)
            or y2 >= (height - edge_margin_px)
        )
        if touches_edge:
            skipped.append(det)
        else:
            kept.append(det)
    return kept, skipped


def filter_detections(
    detections: list[RawDetection],
    width: int,
    height: int,
    edge_margin_px: int = 0,
    min_box_size_px: int = 0,
    min_box_size_ratio: float = 0.0,
    roi: RoiBox | None = None,
) -> tuple[list[RawDetection], list[tuple[RawDetection, str]]]:
    """Filter detections by ROI, minimum box size (px & ratio), and edge margin.

    Returns:
        (kept_detections, list_of_(skipped_detection, reason))
    """
    if not detections:
        return [], []

    roi_rect = (
        roi.to_pixel_rect(width, height)
        if roi is not None and not roi.is_full_frame
        else None
    )
    min_w_px = max(float(min_box_size_px), min_box_size_ratio * width)
    min_h_px = max(float(min_box_size_px), min_box_size_ratio * height)

    kept: list[RawDetection] = []
    skipped: list[tuple[RawDetection, str]] = []
    for det in detections:
        x1, y1, x2, y2 = det.bbox_xyxy
        box_w = x2 - x1
        box_h = y2 - y1
        cx = (x1 + x2) * 0.5
        cy = (y1 + y2) * 0.5

        if (min_w_px > 0 and box_w < min_w_px) or (min_h_px > 0 and box_h < min_h_px):
            skipped.append(
                (det, f"too_small({int(box_w)}x{int(box_h)}<{int(min_w_px)}x{int(min_h_px)}px)")
            )
            continue

        if roi_rect is not None:
            rx1, ry1, rx2, ry2 = roi_rect
            if not (rx1 <= cx <= rx2 and ry1 <= cy <= ry2):
                skipped.append((det, f"outside_roi(center={int(cx)},{int(cy)})"))
                continue

        if edge_margin_px > 0 and (
            x1 <= edge_margin_px
            or y1 <= edge_margin_px
            or x2 >= (width - edge_margin_px)
            or y2 >= (height - edge_margin_px)
        ):
            skipped.append((det, f"edge_cropped(margin={edge_margin_px}px)"))
            continue

        kept.append(det)

    return kept, skipped


def draw_detections_on_bgr(
    image_bgr: np.ndarray,
    detections: list[RawDetection],
    roi: RoiBox | None = None,
    draw_roi: bool = False,
) -> np.ndarray:
    """Draw optional ROI guide box + YOLO bounding boxes and confidence labels."""
    canvas = image_bgr.copy()
    h, w = canvas.shape[:2]
    scale = max(0.6, min(2.2, w / 900.0))
    thickness = max(2, int(round(3 * scale)))
    font = cv2.FONT_HERSHEY_SIMPLEX

    if draw_roi and roi is not None and not roi.is_full_frame:
        rx1, ry1, rx2, ry2 = roi.to_pixel_rect(w, h)
        roi_color = (255, 220, 0)
        cv2.rectangle(canvas, (rx1, ry1), (rx2, ry2), roi_color, max(1, thickness - 1))
        cv2.putText(
            canvas,
            "ROI",
            (rx1 + 6, min(h - 8, ry1 + int(22 * scale))),
            font,
            0.55 * scale,
            roi_color,
            max(1, int(round(1.5 * scale))),
        )

    color = (0, 220, 0)
    for det in detections:
        x1, y1, x2, y2 = [int(round(v)) for v in det.bbox_xyxy]
        cv2.rectangle(canvas, (x1, y1), (x2, y2), color, thickness)

        label = f"{det.label} {det.confidence * 100:.1f}%"
        font_scale = 0.65 * scale
        text_thick = max(1, int(round(2 * scale)))
        (tw, th), baseline = cv2.getTextSize(label, font, font_scale, text_thick)
        pad = int(6 * scale)
        bg_y1 = max(0, y1 - th - 2 * pad)
        bg_y2 = max(th + 2 * pad, y1)
        bg_x2 = min(w, x1 + tw + 2 * pad)
        cv2.rectangle(canvas, (x1, bg_y1), (bg_x2, bg_y2), color, -1)
        cv2.putText(
            canvas,
            label,
            (x1 + pad, bg_y2 - pad - baseline // 2),
            font,
            font_scale,
            (0, 0, 0),
            text_thick,
        )

    return canvas


def format_detections_summary(detections: list[RawDetection]) -> str:
    """Compact human-readable summary of detections for INFO logs."""
    return ", ".join(
        f"{d.label}({d.confidence:.2f} @{tuple(int(round(v)) for v in d.bbox_xyxy)})"
        for d in detections
    )


class FrameMushroomDetector(ABC):
    """Minimal detector interface for checking if a captured JPEG frame contains a mushroom."""

    @property
    @abstractmethod
    def is_ready(self) -> bool:
        """Whether the underlying YOLO model is loaded and ready for inference."""

    @abstractmethod
    def count_mushrooms(self, jpeg_bytes: bytes) -> int:
        """Return the number of mushrooms detected in the JPEG frame."""

    def detect(self, jpeg_bytes: bytes, draw_bbox: bool = False) -> FrameDetectionResult:
        """Return detailed detections and optional annotated JPEG bytes."""
        count = self.count_mushrooms(jpeg_bytes)
        if count <= 0:
            return FrameDetectionResult()
        stub_dets = [
            RawDetection(label="mushroom", confidence=1.0, bbox_xyxy=(0.0, 0.0, 0.0, 0.0))
            for _ in range(count)
        ]
        return FrameDetectionResult(detections=stub_dets, annotated_jpeg=None)

    def annotate_timeout_frame(self, jpeg_bytes: bytes) -> bytes:
        """Optionally overlay ROI guide on a timed-out frame; default returns original bytes."""
        return jpeg_bytes


class YoloFrameDetector(FrameMushroomDetector):
    """Reuses MushroomDetector weights to check mushroom presence and draw bboxes/ROI."""

    def __init__(
        self,
        weights_path: str,
        conf_threshold: float = 0.62,
        device: str = "auto",
        edge_margin_px: int = 0,
        min_box_size_px: int = 50,
        min_box_size_ratio: float = 0.07,
        roi: RoiBox | None = None,
        draw_roi: bool = True,
        jpeg_quality: int = 92,
    ) -> None:
        self._detector = MushroomDetector(
            weights_path=weights_path,
            conf_threshold=conf_threshold,
            device=device,
        )
        self.edge_margin_px = max(0, edge_margin_px)
        self.min_box_size_px = max(0, min_box_size_px)
        self.min_box_size_ratio = max(0.0, min_box_size_ratio)
        self.roi = roi
        self.draw_roi = draw_roi
        self.jpeg_quality = jpeg_quality

    @property
    def is_ready(self) -> bool:
        return self._detector.is_configured

    def detect(self, jpeg_bytes: bytes, draw_bbox: bool = False) -> FrameDetectionResult:
        if not self._detector.is_configured:
            return FrameDetectionResult()
        image_bgr = decode_image_bgr(jpeg_bytes)
        if image_bgr is None:
            return FrameDetectionResult()

        h, w = image_bgr.shape[:2]
        raw_detections = self._detector.detect_raw(image_bgr)
        kept, skipped = filter_detections(
            raw_detections,
            width=w,
            height=h,
            edge_margin_px=self.edge_margin_px,
            min_box_size_px=self.min_box_size_px,
            min_box_size_ratio=self.min_box_size_ratio,
            roi=self.roi,
        )
        if skipped:
            skipped_str = ", ".join(
                f"{d.label}({d.confidence:.2f})[{reason}]" for d, reason in skipped
            )
            logger.info("Skipped %d detection(s): %s", len(skipped), skipped_str)
        if not kept:
            return FrameDetectionResult()

        logger.info(
            "YOLO detected %d valid mushroom(s): %s",
            len(kept),
            format_detections_summary(kept),
        )
        annotated_jpeg: bytes | None = None
        if draw_bbox:
            annotated_bgr = draw_detections_on_bgr(
                image_bgr,
                kept,
                roi=self.roi,
                draw_roi=self.draw_roi,
            )
            ok, buf = cv2.imencode(
                ".jpg",
                annotated_bgr,
                [int(cv2.IMWRITE_JPEG_QUALITY), self.jpeg_quality],
            )
            if ok:
                annotated_jpeg = buf.tobytes()

        return FrameDetectionResult(detections=kept, annotated_jpeg=annotated_jpeg)

    def annotate_timeout_frame(self, jpeg_bytes: bytes) -> bytes:
        if not self.draw_roi or self.roi is None or self.roi.is_full_frame:
            return jpeg_bytes
        image_bgr = decode_image_bgr(jpeg_bytes)
        if image_bgr is None:
            return jpeg_bytes
        annotated_bgr = draw_detections_on_bgr(
            image_bgr,
            [],
            roi=self.roi,
            draw_roi=True,
        )
        ok, buf = cv2.imencode(
            ".jpg",
            annotated_bgr,
            [int(cv2.IMWRITE_JPEG_QUALITY), self.jpeg_quality],
        )
        return buf.tobytes() if ok else jpeg_bytes

    def count_mushrooms(self, jpeg_bytes: bytes) -> int:
        return self.detect(jpeg_bytes, draw_bbox=False).count


class AlwaysDetectFrameDetector(FrameMushroomDetector):
    """Stub detector for dry-run mode or when YOLO gating is explicitly disabled."""

    @property
    def is_ready(self) -> bool:
        return True

    def count_mushrooms(self, jpeg_bytes: bytes) -> int:
        return 1
