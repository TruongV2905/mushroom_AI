"""Composition root for route dependencies."""

from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.ai.inference import MushroomDetector
from app.core.config import get_settings
from app.db.session import get_db
from app.repositories.scan_repository import ScanRepository
from app.services.analysis_service import AnalysisService
from app.services.mushroom_service import MushroomService
from app.services.scan_service import ScanService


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


def get_analysis_service(
    db: Annotated[Session, Depends(get_db)],
    detector: Annotated[MushroomDetector, Depends(get_detector)],
) -> AnalysisService:
    return AnalysisService(db=db, detector=detector)


def get_scan_service(request: Request) -> ScanService:
    service = getattr(request.app.state, "scan_service", None)
    if service is None:
        settings = get_settings()
        service = ScanService(repository=ScanRepository(), settings=settings)
        request.app.state.scan_service = service
    return service
