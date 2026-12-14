"""Real YOLO mushroom detection + QR directional matching + harvest estimation."""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from app.ai.postprocessing import (
    GrowthSample,
    RawDetection,
    clamp_confidence,
    estimate_harvest,
    map_label_to_stage,
    measure_diameter_cm,
    measure_white_rim_ratio,
)
from app.ai.qr_locator import (
    QRDirection,
    QRInfo,
    detect_qr,
    select_detection_relative_to_qr,
)
from app.schemas.response import AnalysisResult, DetectionBox, ImageInfo

logger = logging.getLogger(__name__)


def decode_image_bgr(data: bytes) -> np.ndarray | None:
    """Decode raw JPEG/PNG bytes into an OpenCV BGR array."""
    buffer = np.frombuffer(data, dtype=np.uint8)
    return cv2.imdecode(buffer, cv2.IMREAD_COLOR)


class MushroomDetector:
    """Wraps a YOLO detector and QR spatial calibration for mushroom stage analysis."""

    def __init__(
        self,
        weights_path: str = "",
        conf_threshold: float = 0.25,
        device: str = "auto",
        qr_size_cm: float = 5.0,
        qr_mushroom_direction: QRDirection = "below",
        qr_depth_scale_factor: float = 1.0,
        harvest_target_diameter_cm: float = 11.0,
    ) -> None:
        self.weights_path = weights_path.strip()
        self.conf_threshold = conf_threshold
        self.device = device
        self.qr_size_cm = qr_size_cm
        self.qr_mushroom_direction: QRDirection = qr_mushroom_direction
        self.qr_depth_scale_factor = qr_depth_scale_factor
        self.harvest_target_diameter_cm = harvest_target_diameter_cm
        self._model = None
        self._model_version: str | None = None

        if self.weights_path:
            self._load_model(Path(self.weights_path))

    def _load_model(self, path: Path) -> None:
        if not path.is_file():
            logger.warning("Configured MODEL_WEIGHTS_PATH does not exist: %s", path)
            return
        try:
            from ultralytics import YOLO
        except ImportError:
            logger.warning(
                "Ultralytics is not installed; cannot load model weights at %s", path
            )
            return
        self._model = YOLO(str(path))
        self._model_version = path.stem
        logger.info("Loaded YOLO model weights: %s", path)

    @property
    def is_configured(self) -> bool:
        return self._model is not None

    @property
    def model_version(self) -> str | None:
        return self._model_version

    def detect_qr_from_bytes(self, image_bytes: bytes) -> QRInfo | None:
        image_bgr = decode_image_bgr(image_bytes)
        if image_bgr is None:
            return None
        return detect_qr(
            image_bgr,
            qr_size_cm=self.qr_size_cm,
            depth_scale_factor=self.qr_depth_scale_factor,
        )

    def detect_raw(self, image_bgr: np.ndarray) -> list[RawDetection]:
        """Run YOLO inference on a BGR image. Overridden in tests for deterministic mocking."""
        if self._model is None:
            return []
        device_arg = None if self.device == "auto" else self.device
        results = self._model.predict(
            source=image_bgr,
            conf=self.conf_threshold,
            device=device_arg,
            verbose=False,
        )
        detections: list[RawDetection] = []
        if not results:
            return detections
        first = results[0]
        names = getattr(first, "names", getattr(self._model, "names", {}))
        boxes = getattr(first, "boxes", None)
        if boxes is None:
            return detections

        xyxy_list = boxes.xyxy.cpu().tolist()
        conf_list = boxes.conf.cpu().tolist()
        cls_list = boxes.cls.cpu().tolist()
        for coords, conf, cls_id in zip(xyxy_list, conf_list, cls_list, strict=False):
            label = str(names.get(int(cls_id), str(int(cls_id))))
            detections.append(
                RawDetection(
                    label=label,
                    confidence=clamp_confidence(float(conf)),
                    bbox_xyxy=(
                        round(float(coords[0]), 2),
                        round(float(coords[1]), 2),
                        round(float(coords[2]), 2),
                        round(float(coords[3]), 2),
                    ),
                )
            )
        return detections

    def predict(
        self,
        mushroom_id: int,
        image_bytes: bytes,
        image: ImageInfo,
        fruiting_started_at: datetime | None = None,
        history: list[GrowthSample] | None = None,
        predetected_qr: QRInfo | None = None,
    ) -> AnalysisResult:
        if not self.is_configured:
            return AnalysisResult(mushroom_id=mushroom_id, image=image)

        image_bgr = decode_image_bgr(image_bytes)
        if image_bgr is None:
            return AnalysisResult(
                mushroom_id=mushroom_id,
                image=image,
                analysis_status="NO_MUSHROOM_DETECTED",
                model_version=self.model_version,
                reason="Image could not be decoded for inference.",
            )

        qr_info = predetected_qr or detect_qr(
            image_bgr,
            qr_size_cm=self.qr_size_cm,
            depth_scale_factor=self.qr_depth_scale_factor,
        )
        raw_detections = self.detect_raw(image_bgr)

        if not raw_detections:
            return AnalysisResult(
                mushroom_id=mushroom_id,
                image=image,
                analysis_status="NO_MUSHROOM_DETECTED",
                qr_detected=qr_info is not None,
                qr_code=qr_info.code if qr_info else None,
                qr_tilt_warning=qr_info.tilt_warning if qr_info else None,
                model_version=self.model_version,
                reason="No mushroom detected above confidence threshold.",
            )

        target_idx: int | None = None
        selection_note = ""
        if qr_info is not None:
            target_idx = select_detection_relative_to_qr(
                [(d.bbox_xyxy, d.confidence) for d in raw_detections],
                qr_info,
                direction=self.qr_mushroom_direction,
            )
            if target_idx is None:
                return AnalysisResult(
                    mushroom_id=mushroom_id,
                    image=image,
                    analysis_status="NO_MUSHROOM_DETECTED",
                    qr_detected=True,
                    qr_code=qr_info.code,
                    qr_tilt_warning=qr_info.tilt_warning,
                    detections=[
                        DetectionBox(
                            label=d.label,
                            mapped_stage=map_label_to_stage(d.label),
                            confidence=d.confidence,
                            bbox_xyxy=d.bbox_xyxy,
                            is_target=False,
                        )
                        for d in raw_detections
                    ],
                    model_version=self.model_version,
                    reason=(
                        f"QR '{qr_info.code}' detected, but no mushroom was found "
                        f"in direction '{self.qr_mushroom_direction}' of the QR code."
                    ),
                )
            selection_note = (
                f" Selected target ({self.qr_mushroom_direction} of QR '{qr_info.code}')."
            )
        else:
            target_idx = max(range(len(raw_detections)), key=lambda i: raw_detections[i].confidence)

        target = raw_detections[target_idx]
        stage = map_label_to_stage(target.label)
        cm_per_pixel = qr_info.cm_per_pixel if qr_info else None
        diameter_cm = measure_diameter_cm(target.bbox_xyxy, cm_per_pixel)
        white_rim_ratio = measure_white_rim_ratio(image_bgr, target.bbox_xyxy)

        harvest = estimate_harvest(
            stage=stage,
            diameter_cm=diameter_cm,
            white_rim_ratio=white_rim_ratio,
            fruiting_started_at=fruiting_started_at,
            history=history,
            target_diameter_cm=self.harvest_target_diameter_cm,
        )

        detection_boxes = [
            DetectionBox(
                label=d.label,
                mapped_stage=map_label_to_stage(d.label),
                confidence=d.confidence,
                bbox_xyxy=d.bbox_xyxy,
                is_target=(idx == target_idx),
            )
            for idx, d in enumerate(raw_detections)
        ]

        return AnalysisResult(
            mushroom_id=mushroom_id,
            image=image,
            analysis_status="COMPLETED",
            qr_detected=qr_info is not None,
            qr_code=qr_info.code if qr_info else None,
            qr_tilt_warning=qr_info.tilt_warning if qr_info else None,
            stage=stage,
            confidence=target.confidence,
            diameter_cm=diameter_cm,
            white_rim_ratio=white_rim_ratio,
            growth_rate_cm_per_day=harvest.growth_rate_cm_per_day,
            harvest_ready=harvest.harvest_ready,
            days_until_harvest=harvest.days_until_harvest,
            harvest_window_days=harvest.harvest_window_days,
            estimation_method=harvest.estimation_method,
            detections=detection_boxes,
            model_version=self.model_version,
            reason=f"{harvest.reason}{selection_note}",
        )


def predict_harvest(mushroom_id: int, image: ImageInfo) -> AnalysisResult:
    """Legacy placeholder entry point kept for backwards compatibility."""
    return AnalysisResult(mushroom_id=mushroom_id, image=image)
