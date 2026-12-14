"""Image upload, QR-based camera analysis, and historical growth endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, File, Query, UploadFile

from app.ai.preprocessing import InvalidImageError, inspect_image
from app.core.config import Settings, get_settings
from app.core.exceptions import AppError
from app.core.security import require_write_api_key
from app.dependencies import get_analysis_service
from app.schemas.response import AnalysisRecordPage, AnalysisResult, ImageInfo
from app.services.analysis_service import AnalysisService

router = APIRouter(prefix="/mushrooms", tags=["AI Analysis"])
Service = Annotated[AnalysisService, Depends(get_analysis_service)]


def _read_and_validate_upload(file: UploadFile, settings: Settings) -> tuple[bytes, ImageInfo]:
    if file.content_type not in ("image/jpeg", "image/png"):
        raise AppError(415, "UNSUPPORTED_MEDIA_TYPE", "Please upload a JPEG or PNG image")
    max_size = settings.max_upload_mb * 1024 * 1024
    try:
        data = file.file.read(max_size + 1)
        if len(data) > max_size:
            raise AppError(413, "FILE_TOO_LARGE", "Uploaded image exceeds the size limit")
        try:
            image = inspect_image(data)
        except InvalidImageError as exc:
            raise AppError(422, "INVALID_IMAGE", str(exc)) from exc
        return data, image
    finally:
        file.file.close()


@router.post(
    "/analyze-by-qr",
    response_model=AnalysisResult,
    dependencies=[Depends(require_write_api_key)],
)
def analyze_image_by_qr(
    file: Annotated[UploadFile, File(description="Camera image containing QR tag above mushroom")],
    service: Service,
    settings: Annotated[Settings, Depends(get_settings)],
) -> AnalysisResult:
    data, image = _read_and_validate_upload(file, settings)
    return service.analyze_by_qr(image_bytes=data, image_info=image)


@router.post(
    "/{mushroom_id}/analyze-image",
    response_model=AnalysisResult,
    dependencies=[Depends(require_write_api_key)],
)
def analyze_image(
    mushroom_id: int,
    file: Annotated[UploadFile, File(description="JPEG or PNG (10 MB by default)")],
    service: Service,
    settings: Annotated[Settings, Depends(get_settings)],
) -> AnalysisResult:
    # Check existence before reading file bytes when possible; service re-verifies cleanly.
    data, image = _read_and_validate_upload(file, settings)
    return service.analyze_for_mushroom(
        mushroom_id=mushroom_id,
        image_bytes=data,
        image_info=image,
    )


@router.get(
    "/{mushroom_id}/analyses",
    response_model=AnalysisRecordPage,
)
def list_mushroom_analyses(
    mushroom_id: int,
    service: Service,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> AnalysisRecordPage:
    return service.list_history(mushroom_id=mushroom_id, page=page, size=size)
