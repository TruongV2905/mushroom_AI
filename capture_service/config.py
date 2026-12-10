"""Configuration for the standalone gRPC Capture Service."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class CaptureServiceSettings(BaseSettings):
    log_level: str = "INFO"

    capture_grpc_host: str = "0.0.0.0"
    capture_grpc_port: int = Field(default=50051, ge=1, le=65535)
    capture_grpc_workers: int = Field(default=4, ge=1, le=32)

    # If CAPTURE_CAMERA_SOURCE is left blank, falls back to SCAN_CAMERA_SOURCE from .env.
    capture_camera_source: str = ""
    scan_camera_source: str = "0"
    capture_jpeg_quality: int = Field(default=92, ge=30, le=100)
    capture_rtsp_transport: str = "tcp"
    capture_max_frame_age_seconds: float = Field(default=3.0, gt=0.2, le=30.0)
    capture_reconnect_delay_seconds: float = Field(default=1.0, gt=0.1, le=30.0)
    capture_dry_run: bool = False

    minio_endpoint: str = "localhost:9000"
    minio_access_key: str = "minioadmin"
    minio_secret_key: str = "minioadmin"
    minio_secure: bool = False
    minio_bucket: str = "mushroom-images"

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @property
    def resolved_camera_source(self) -> str:
        return self.capture_camera_source.strip() or self.scan_camera_source.strip() or "0"


@lru_cache
def get_capture_settings() -> CaptureServiceSettings:
    return CaptureServiceSettings()
