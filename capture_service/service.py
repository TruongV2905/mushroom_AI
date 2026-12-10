"""gRPC servicer implementing CaptureAndUpload (Camera -> MinIO) and HealthCheck."""

from __future__ import annotations

import logging
import time

import grpc

from capture_service.camera import CameraStream, CameraStreamError
from capture_service.generated import capture_pb2, capture_pb2_grpc
from capture_service.storage import ObjectStorage, StorageUploadError

logger = logging.getLogger(__name__)


class CaptureServiceServicer(capture_pb2_grpc.CaptureServiceServicer):
    """Handles gRPC requests: grabs frame, uploads to MinIO, then returns success=True/False."""

    def __init__(
        self,
        camera: CameraStream,
        storage: ObjectStorage,
        default_bucket: str = "mushroom-images",
    ) -> None:
        self.camera = camera
        self.storage = storage
        self.default_bucket = default_bucket

    def CaptureAndUpload(
        self,
        request: capture_pb2.CaptureRequest,
        context: grpc.ServicerContext | None,
    ) -> capture_pb2.CaptureResponse:
        bucket = request.bucket.strip() or self.default_bucket
        object_key = request.object_key.strip() or (
            f"{request.scan_id}/step{request.step_index:02d}_r{request.row}_c{request.col}.jpg"
        )
        label = f"{request.scan_id} | step {request.step_index} (r{request.row}, c{request.col})"

        started = time.perf_counter()
        try:
            jpeg_bytes = self.camera.grab_jpeg(label=label)
            uploaded = self.storage.upload_jpeg(
                bucket=bucket,
                object_key=object_key,
                data=jpeg_bytes,
            )
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            logger.info(
                "Captured & uploaded %s/%s (%d bytes) in %.1fms",
                uploaded.bucket,
                uploaded.object_key,
                uploaded.size_bytes,
                elapsed_ms,
            )
            return capture_pb2.CaptureResponse(
                success=True,
                bucket=uploaded.bucket,
                object_key=uploaded.object_key,
                size_bytes=uploaded.size_bytes,
                etag=uploaded.etag,
                error_message="",
            )
        except (CameraStreamError, StorageUploadError, Exception) as exc:
            logger.error(
                "CaptureAndUpload failed for %s/%s: %s",
                bucket,
                object_key,
                exc,
            )
            return capture_pb2.CaptureResponse(
                success=False,
                bucket=bucket,
                object_key=object_key,
                size_bytes=0,
                etag="",
                error_message=str(exc),
            )

    def HealthCheck(
        self,
        request: capture_pb2.HealthCheckRequest,
        context: grpc.ServicerContext | None,
    ) -> capture_pb2.HealthCheckResponse:
        camera_ready = self.camera.is_ready()
        minio_ready = self.storage.is_ready(self.default_bucket)
        healthy = camera_ready and minio_ready
        if healthy:
            msg = "Camera stream and MinIO storage are ready"
        elif not camera_ready and not minio_ready:
            msg = "Both camera stream and MinIO storage are not ready"
        elif not camera_ready:
            msg = "Camera stream is not ready"
        else:
            msg = "MinIO storage is not ready"
        return capture_pb2.HealthCheckResponse(
            healthy=healthy,
            camera_ready=camera_ready,
            minio_ready=minio_ready,
            message=msg,
        )
