"""Composition root for route dependencies."""

from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.ai.inference import MushroomDetector
from app.core.config import get_settings
from app.core.storage import MinioStorage
from app.db.session import get_db
from app.services.analysis_service import AnalysisService
from app.services.mushroom_service import MushroomService


def get_mushroom_service(db: Annotated[Session, Depends(get_db)]) -> MushroomService:
    return MushroomService(db)


def get_detector(request: Request) -> MushroomDetector:
    detector = getattr(request.app.state, "detector", None)
    if detector is None:
        settings = get_settings()
        detector = MushroomDetector(
            weights_path=settings.model_weights_path,
            conf_threshold=settings.model_conf_threshold,
            device=settings.model_device,
            qr_size_cm=settings.qr_size_cm,
            qr_mushroom_direction=settings.qr_mushroom_direction,
            qr_depth_scale_factor=settings.qr_depth_scale_factor,
            harvest_target_diameter_cm=settings.harvest_target_diameter_cm,
        )
        request.app.state.detector = detector
    return detector


def get_storage(request: Request) -> MinioStorage | None:
    settings = get_settings()
    if not settings.save_analysis_images:
        return None
    storage = getattr(request.app.state, "storage", None)
    if storage is None:
        storage = MinioStorage(
            endpoint=settings.minio_endpoint,
            access_key=settings.minio_access_key,
            secret_key=settings.minio_secret_key,
            bucket=settings.minio_bucket,
            secure=settings.minio_secure,
            public_url=settings.minio_public_url,
        )
        request.app.state.storage = storage
    return storage


def get_analysis_service(
    db: Annotated[Session, Depends(get_db)],
    detector: Annotated[MushroomDetector, Depends(get_detector)],
    storage: Annotated[MinioStorage | None, Depends(get_storage)],
) -> AnalysisService:
    return AnalysisService(db=db, detector=detector, storage=storage)
