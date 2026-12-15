"""Configuration for the standalone gRPC Capture Service."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.grpc.server.detector import RoiBox
from app.grpc.server.ptz import PtzMode, parse_rtsp_credentials


class CaptureServiceSettings(BaseSettings):
    log_level: str = "INFO"
    capture_log_file: str = "logs/capture_service.log"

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

    # YOLO mushroom detection gating inside CaptureService
    capture_yolo_enabled: bool = True
    model_weights_path: str = "model_weights/reishi_4stages_v3_best.pt"
    model_conf_threshold: float = Field(default=0.62, ge=0.01, le=1.0)
    model_device: str = "auto"
    capture_edge_margin_px: int = Field(default=0, ge=0, le=300)
    capture_min_box_size_px: int = Field(default=50, ge=0, le=2000)
    capture_min_box_size_ratio: float = Field(default=0.07, ge=0.0, le=0.5)
    capture_roi_x_min: float = Field(default=0.20, ge=0.0, le=1.0)
    capture_roi_x_max: float = Field(default=0.80, ge=0.0, le=1.0)
    capture_roi_y_min: float = Field(default=0.05, ge=0.0, le=1.0)
    capture_roi_y_max: float = Field(default=0.68, ge=0.0, le=1.0)
    capture_draw_bbox: bool = True
    capture_draw_roi: bool = True

    # Tapo C222 ONVIF PTZ (4-position shortest-path search, no timeout)
    capture_ptz_enabled: bool = True
    capture_ptz_mode: PtzMode = "preset"
    capture_ptz_positions: int = Field(default=4, ge=2, le=10)
    capture_ptz_preset_tokens: str = ""
    capture_ptz_host: str = ""
    capture_ptz_port: int = Field(default=2020, ge=1, le=65535)
    capture_ptz_username: str = ""
    capture_ptz_password: str = ""
    capture_ptz_profile_token: str = ""
    capture_ptz_tilt_speed: float = Field(default=0.8, gt=0.05, le=1.0)
    capture_ptz_move_duration_seconds: float = Field(default=0.35, gt=0.05, le=3.0)
    capture_ptz_reset_down_duration_seconds: float = Field(default=1.6, gt=0.1, le=10.0)
    capture_ptz_settle_seconds: float = Field(default=1.2, ge=0.0, le=5.0)
    capture_ptz_http_timeout_seconds: float = Field(default=1.5, gt=0.1, le=10.0)

    minio_endpoint: str = "localhost:9000"
    minio_access_key: str = "minioadmin"
    minio_secret_key: str = "minioadmin"
    minio_secure: bool = False
    minio_bucket: str = "mushroom-images"

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @property
    def resolved_camera_source(self) -> str:
        return self.capture_camera_source.strip() or self.scan_camera_source.strip() or "0"

    @property
    def resolved_ptz_credentials(self) -> tuple[str, str, str]:
        """Return (host, username, password), auto-falling back to RTSP URL credentials."""
        rtsp_host, rtsp_user, rtsp_pass = parse_rtsp_credentials(self.resolved_camera_source)
        host = self.capture_ptz_host.strip() or rtsp_host
        username = self.capture_ptz_username.strip() or rtsp_user
        password = self.capture_ptz_password or rtsp_pass
        return host, username, password

    @property
    def resolved_preset_tokens(self) -> tuple[str, ...]:
        """Parse comma-separated CAPTURE_PTZ_PRESET_TOKENS (blank = auto-discover via GetPresets)."""
        return tuple(t.strip() for t in self.capture_ptz_preset_tokens.split(",") if t.strip())

    @property
    def resolved_roi(self) -> RoiBox:
        x_min = min(self.capture_roi_x_min, self.capture_roi_x_max)
        x_max = max(self.capture_roi_x_min, self.capture_roi_x_max)
        y_min = min(self.capture_roi_y_min, self.capture_roi_y_max)
        y_max = max(self.capture_roi_y_min, self.capture_roi_y_max)
        return RoiBox(x_min=x_min, x_max=x_max, y_min=y_min, y_max=y_max)


@lru_cache
def get_capture_settings() -> CaptureServiceSettings:
    return CaptureServiceSettings()
