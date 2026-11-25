"""Business orchestration for mushroom image analysis and growth history persistence."""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.ai.inference import MushroomDetector
from app.ai.postprocessing import GrowthSample
from app.ai.qr_locator import QRInfo
from app.core.exceptions import AppError
from app.models.analysis_record import AnalysisRecord
from app.models.mushroom import Mushroom, utc_now
from app.repositories.analysis_repository import AnalysisRepository
from app.repositories.mushroom_repository import MushroomRepository
from app.schemas.analysis import AnalysisRecordPage, AnalysisResult, ImageInfo
from app.schemas.mushroom import MushroomStage


class AnalysisService:
    def __init__(self, db: Session, detector: MushroomDetector) -> None:
        self.db = db
        self.detector = detector
        self.mushroom_repo = MushroomRepository(db)
        self.analysis_repo = AnalysisRepository(db)

    def analyze_for_mushroom(
        self,
        mushroom_id: int,
        image_bytes: bytes,
        image_info: ImageInfo,
    ) -> AnalysisResult:
        mushroom = self.mushroom_repo.get(mushroom_id)
        if mushroom is None:
            raise AppError(404, "MUSHROOM_NOT_FOUND", "Mushroom does not exist")
        return self._run_and_persist(mushroom, image_bytes, image_info, predetected_qr=None)

    def analyze_by_qr(
        self,
        image_bytes: bytes,
        image_info: ImageInfo,
    ) -> AnalysisResult:
        qr_info = self.detector.detect_qr_from_bytes(image_bytes)
        if qr_info is None:
            raise AppError(
                422,
                "QR_NOT_DETECTED",
                "No readable QR code was found in the uploaded image",
            )
        mushroom = self.mushroom_repo.get_by_code(qr_info.code)
        if mushroom is None:
            raise AppError(
                404,
                "MUSHROOM_NOT_FOUND",
                f"No mushroom registered with QR code '{qr_info.code}'",
            )
        return self._run_and_persist(mushroom, image_bytes, image_info, predetected_qr=qr_info)

    def list_history(
        self,
        mushroom_id: int,
        page: int = 1,
        size: int = 20,
    ) -> AnalysisRecordPage:
        if self.mushroom_repo.get(mushroom_id) is None:
            raise AppError(404, "MUSHROOM_NOT_FOUND", "Mushroom does not exist")
        items, total = self.analysis_repo.list_page_for_mushroom(mushroom_id, page, size)
        return AnalysisRecordPage(items=items, total=total, page=page, size=size)

    def _run_and_persist(
        self,
        mushroom: Mushroom,
        image_bytes: bytes,
        image_info: ImageInfo,
        predetected_qr: QRInfo | None,
    ) -> AnalysisResult:
        if not self.detector.is_configured:
            return AnalysisResult(
                mushroom_id=mushroom.id,
                image=image_info,
                qr_detected=predetected_qr is not None,
                qr_code=predetected_qr.code if predetected_qr else None,
                qr_tilt_warning=predetected_qr.tilt_warning if predetected_qr else None,
            )

        prior_records = self.analysis_repo.list_recent_for_mushroom(mushroom.id, limit=50)
        history = [
            GrowthSample(
                recorded_at=rec.created_at,
                diameter_cm=rec.diameter_cm,
                white_rim_ratio=rec.white_rim_ratio,
                stage=rec.stage,
            )
            for rec in prior_records
        ]

        result = self.detector.predict(
            mushroom_id=mushroom.id,
            image_bytes=image_bytes,
            image=image_info,
            fruiting_started_at=mushroom.fruiting_started_at,
            history=history,
            predetected_qr=predetected_qr,
        )

        record = AnalysisRecord(
            mushroom_id=mushroom.id,
            analysis_status=result.analysis_status,
            stage=result.stage.value if result.stage is not None else None,
            confidence=result.confidence,
            qr_code=result.qr_code,
            diameter_cm=result.diameter_cm,
            white_rim_ratio=result.white_rim_ratio,
            growth_rate_cm_per_day=result.growth_rate_cm_per_day,
            harvest_ready=result.harvest_ready,
            days_until_harvest=result.days_until_harvest,
            estimation_method=result.estimation_method,
            detections_json=json.dumps([d.model_dump() for d in result.detections]),
            image_width=image_info.width,
            image_height=image_info.height,
            image_format=image_info.format,
            model_version=result.model_version,
        )
        self.analysis_repo.add(record)

        if (
            result.analysis_status == "COMPLETED"
            and result.stage is not None
            and result.stage != MushroomStage.UNKNOWN
        ):
            mushroom.stage = result.stage.value
            if mushroom.fruiting_started_at is None:
                mushroom.fruiting_started_at = utc_now()

        self.db.commit()
        return result
