"""ASGI entry point: `python -m uvicorn app.main:app --reload`."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.ai.inference import MushroomDetector
from app.core.config import get_settings
from app.core.exceptions import AppError, app_error_handler
from app.core.logging import configure_logging
from app.core.storage import MinioStorage
from app.routers.router import api_router

settings = get_settings()
configure_logging(settings.log_level)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    cfg = get_settings()
    application.state.detector = MushroomDetector(
        weights_path=cfg.model_weights_path,
        conf_threshold=cfg.model_conf_threshold,
        device=cfg.model_device,
        qr_size_cm=cfg.qr_size_cm,
        qr_mushroom_direction=cfg.qr_mushroom_direction,
        qr_depth_scale_factor=cfg.qr_depth_scale_factor,
        harvest_target_diameter_cm=cfg.harvest_target_diameter_cm,
    )
    if cfg.save_analysis_images:
        application.state.storage = MinioStorage(
            endpoint=cfg.minio_endpoint,
            access_key=cfg.minio_access_key,
            secret_key=cfg.minio_secret_key,
            bucket=cfg.minio_bucket,
            secure=cfg.minio_secure,
            public_url=cfg.minio_public_url,
        )
    else:
        application.state.storage = None
    yield


app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description="Mushroom AI starter API",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["*"],
)
app.add_exception_handler(AppError, app_error_handler)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    issues = [
        {
            "field": ".".join(map(str, error["loc"])),
            "code": error["type"],
            "detail": error["msg"],
        }
        for error in exc.errors()
    ]
    return JSONResponse(
        status_code=422,
        content={
            "error": {"code": "VALIDATION_ERROR", "details": issues},
            "request_id": getattr(request.state, "request_id", None),
        },
    )


@app.middleware("http")
async def request_logging(request: Request, call_next):
    request_id = uuid4().hex
    request.state.request_id = request_id
    start = perf_counter()
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    logger.info(
        "method=%s path=%s status=%s duration_ms=%.2f request_id=%s",
        request.method,
        request.url.path,
        response.status_code,
        (perf_counter() - start) * 1000,
        request_id,
    )
    return response


app.include_router(api_router, prefix="/api/v1")


@app.get("/", tags=["Root"])
def root() -> dict[str, str]:
    return {"message": "Mushroom AI API", "docs": "/docs", "health": "/api/v1/health"}
