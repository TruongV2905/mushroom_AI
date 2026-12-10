"""Standalone gRPC server entry point: `python -m capture_service.server`."""

from __future__ import annotations

import logging
import signal
import sys
from concurrent.futures import ThreadPoolExecutor

import grpc

from capture_service.camera import CameraStream, DryRunCaptureCamera, RtspOpenCVCamera
from capture_service.config import CaptureServiceSettings, get_capture_settings
from capture_service.generated import capture_pb2_grpc
from capture_service.service import CaptureServiceServicer
from capture_service.storage import InMemoryObjectStorage, MinioObjectStorage, ObjectStorage

logger = logging.getLogger(__name__)


def build_runtime(
    settings: CaptureServiceSettings,
) -> tuple[CameraStream, ObjectStorage, CaptureServiceServicer]:
    if settings.capture_dry_run:
        camera: CameraStream = DryRunCaptureCamera()
        storage: ObjectStorage = InMemoryObjectStorage()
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

    camera.start()
    try:
        storage.ensure_bucket(settings.minio_bucket)
    except Exception as exc:
        logger.warning("MinIO not reachable on startup (will retry on request): %s", exc)

    servicer = CaptureServiceServicer(
        camera=camera,
        storage=storage,
        default_bucket=settings.minio_bucket,
    )
    return camera, storage, servicer


def serve(settings: CaptureServiceSettings | None = None) -> None:
    cfg = settings or get_capture_settings()
    logging.basicConfig(
        level=cfg.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    camera, _, servicer = build_runtime(cfg)
    server = grpc.server(ThreadPoolExecutor(max_workers=cfg.capture_grpc_workers))
    capture_pb2_grpc.add_CaptureServiceServicer_to_server(servicer, server)

    bind_addr = f"{cfg.capture_grpc_host}:{cfg.capture_grpc_port}"
    server.add_insecure_port(bind_addr)
    server.start()
    logger.info(
        "Capture Service gRPC listening on %s (camera=%s, minio=%s, bucket=%s, dry_run=%s)",
        bind_addr,
        cfg.resolved_camera_source,
        cfg.minio_endpoint,
        cfg.minio_bucket,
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
        camera.stop()
        logger.info("Capture Service stopped.")


if __name__ == "__main__":
    try:
        serve()
    except KeyboardInterrupt:
        sys.exit(0)
