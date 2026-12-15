"""Standalone gRPC server entry point: `python -m app.grpc.server`."""

from __future__ import annotations

import logging
import signal
import sys
from concurrent.futures import ThreadPoolExecutor
from logging.handlers import RotatingFileHandler
from pathlib import Path

import grpc

from app.grpc.generated import capture_pb2_grpc
from app.grpc.server.camera import CameraStream, DryRunCaptureCamera, RtspOpenCVCamera
from app.grpc.server.config import CaptureServiceSettings, get_capture_settings
from app.grpc.server.detector import (
    AlwaysDetectFrameDetector,
    FrameMushroomDetector,
    YoloFrameDetector,
)
from app.grpc.server.ptz import CameraTiltController, NoOpTiltController, OnvifTiltController
from app.grpc.server.service import CaptureServiceServicer
from app.grpc.server.storage import InMemoryObjectStorage, MinioObjectStorage, ObjectStorage

logger = logging.getLogger(__name__)


def build_runtime(
    settings: CaptureServiceSettings,
) -> tuple[CameraStream, ObjectStorage, CaptureServiceServicer]:
    if settings.capture_dry_run:
        camera: CameraStream = DryRunCaptureCamera()
        storage: ObjectStorage = InMemoryObjectStorage()
        detector: FrameMushroomDetector | None = (
            AlwaysDetectFrameDetector() if settings.capture_yolo_enabled else None
        )
        tilt_controller: CameraTiltController = NoOpTiltController()
    else:
        camera = RtspOpenCVCamera(
            source=settings.resolved_camera_source,
            jpeg_quality=settings.capture_jpeg_quality,
            rtsp_transport=settings.capture_rtsp_transport,
            max_frame_age_seconds=settings.capture_max_frame_age_seconds,
            reconnect_delay_seconds=settings.capture_reconnect_delay_seconds,
        )
        storage = MinioObjectStorage(
            endpoint=settings.minio_endpoint,
            access_key=settings.minio_access_key,
            secret_key=settings.minio_secret_key,
            secure=settings.minio_secure,
        )
        if settings.capture_yolo_enabled:
            detector = YoloFrameDetector(
                weights_path=settings.model_weights_path,
                conf_threshold=settings.model_conf_threshold,
                device=settings.model_device,
                edge_margin_px=settings.capture_edge_margin_px,
                min_box_size_px=settings.capture_min_box_size_px,
                min_box_size_ratio=settings.capture_min_box_size_ratio,
                roi=settings.resolved_roi,
                draw_roi=settings.capture_draw_roi,
                jpeg_quality=settings.capture_jpeg_quality,
            )
            if not detector.is_ready:
                logger.warning(
                    "YOLO detector enabled but weights failed to load (%s); "
                    "falling back to direct capture without YOLO gating.",
                    settings.model_weights_path,
                )
        else:
            detector = None

        if settings.capture_ptz_enabled:
            ptz_host, ptz_user, ptz_pass = settings.resolved_ptz_credentials
            if ptz_host:
                tilt_controller = OnvifTiltController(
                    host=ptz_host,
                    port=settings.capture_ptz_port,
                    username=ptz_user,
                    password=ptz_pass,
                    profile_token=settings.capture_ptz_profile_token,
                    mode=settings.capture_ptz_mode,
                    preset_tokens=settings.resolved_preset_tokens,
                    tilt_speed=settings.capture_ptz_tilt_speed,
                    move_duration_seconds=settings.capture_ptz_move_duration_seconds,
                    reset_down_duration_seconds=settings.capture_ptz_reset_down_duration_seconds,
                    http_timeout_seconds=settings.capture_ptz_http_timeout_seconds,
                )
            else:
                logger.warning(
                    "CAPTURE_PTZ_ENABLED=true but no PTZ host found (set CAPTURE_PTZ_HOST or "
                    "an rtsp:// CAPTURE_CAMERA_SOURCE); PTZ tilt disabled."
                )
                tilt_controller = NoOpTiltController()
        else:
            tilt_controller = NoOpTiltController()

    camera.start()
    try:
        storage.ensure_bucket(settings.minio_bucket)
    except Exception as exc:
        logger.warning("MinIO not reachable on startup (will retry on request): %s", exc)

    servicer = CaptureServiceServicer(
        camera=camera,
        storage=storage,
        default_bucket=settings.minio_bucket,
        detector=detector,
        tilt_controller=tilt_controller,
        num_positions=settings.capture_ptz_positions,
        tilt_settle_seconds=settings.capture_ptz_settle_seconds,
        draw_bbox=settings.capture_draw_bbox,
    )
    return camera, storage, servicer


def _configure_logging(log_level: str, log_file: str) -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    log_path_str = log_file.strip()
    if log_path_str:
        log_path = Path(log_path_str)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(
            RotatingFileHandler(
                log_path,
                maxBytes=5 * 1024 * 1024,
                backupCount=3,
                encoding="utf-8",
            )
        )
    logging.basicConfig(
        level=log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=handlers,
        force=True,
    )


def serve(settings: CaptureServiceSettings | None = None) -> None:
    cfg = settings or get_capture_settings()
    _configure_logging(cfg.log_level, cfg.capture_log_file)

    camera, _, servicer = build_runtime(cfg)
    server = grpc.server(ThreadPoolExecutor(max_workers=cfg.capture_grpc_workers))
    capture_pb2_grpc.add_CaptureServiceServicer_to_server(servicer, server)

    bind_addr = f"{cfg.capture_grpc_host}:{cfg.capture_grpc_port}"
    server.add_insecure_port(bind_addr)
    server.start()
    logger.info(
        "Capture Service gRPC listening on %s "
        "(camera=%s, minio=%s, bucket=%s, yolo_ready=%s, ptz=%s, mode=%s, positions=%d, dry_run=%s)",
        bind_addr,
        cfg.resolved_camera_source,
        cfg.minio_endpoint,
        cfg.minio_bucket,
        servicer.detector.is_ready if servicer.detector else False,
        servicer.tilt_controller.is_enabled,
        cfg.capture_ptz_mode,
        cfg.capture_ptz_positions,
        cfg.capture_dry_run,
    )

    def _handle_shutdown(signum: int, frame: object) -> None:
        logger.info("Received signal %s; shutting down Capture Service...", signum)
        server.stop(grace=3.0)

    signal.signal(signal.SIGINT, _handle_shutdown)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_shutdown)

    try:
        server.wait_for_termination()
    finally:
        servicer.tilt_controller.close()
        camera.stop()
        logger.info("Capture Service stopped.")


if __name__ == "__main__":
    try:
        serve()
    except KeyboardInterrupt:
        sys.exit(0)
