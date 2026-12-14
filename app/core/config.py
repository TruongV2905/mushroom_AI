"""Application configuration. Values may be overridden by environment variables."""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Mushroom AI API"
    app_env: Literal["development", "testing", "production"] = "development"
    database_url: str = (
        "postgresql+psycopg://mushroom:mushroom_dev_password@localhost:5432/mushroom_db"
    )
    log_level: str = "INFO"
    api_key: str = ""  # Optional demo write protection, not a replacement for real authentication.
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])
    max_upload_mb: int = Field(default=10, ge=1, le=50)

    # AI model & QR spatial calibration settings
    model_weights_path: str = ""
    model_conf_threshold: float = Field(default=0.25, ge=0.05, le=0.95)
    model_device: str = "auto"
    qr_size_cm: float = Field(default=5.0, gt=0.5, le=30.0)
    qr_mushroom_direction: Literal["below", "left", "right", "above"] = "below"
    qr_depth_scale_factor: float = Field(default=1.0, gt=0.2, le=2.0)
    harvest_target_diameter_cm: float = Field(default=11.0, gt=2.0, le=40.0)
    save_analysis_images: bool = True

    # MinIO object storage for analysis & detected images
    minio_endpoint: str = "localhost:9000"
    minio_access_key: str = "minioadmin"
    minio_secret_key: str = "minioadmin"
    minio_secure: bool = False
    minio_bucket: str = "mushroom-images"
    minio_public_url: str = ""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()
