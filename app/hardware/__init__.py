"""Hardware adapters for ESP32-WEB gantry control and camera capture."""

from app.hardware.camera import CameraCapture, CameraError, MockCameraCapture, OpenCVCameraCapture
from app.hardware.gantry import (
    DryRunGantryClient,
    Esp32WebGantryClient,
    GantryController,
    GantryError,
    GantryStatus,
    GrblSettings,
    compute_pull_off_machine_position,
    derive_ws_url,
    parse_grbl_settings,
    parse_grbl_status,
    resolve_base_url_ipv4,
)

__all__ = [
    "CameraCapture",
    "CameraError",
    "DryRunGantryClient",
    "Esp32WebGantryClient",
    "GantryController",
    "GantryError",
    "GantryStatus",
    "GrblSettings",
    "MockCameraCapture",
    "OpenCVCameraCapture",
    "compute_pull_off_machine_position",
    "derive_ws_url",
    "parse_grbl_settings",
    "parse_grbl_status",
    "resolve_base_url_ipv4",
]
