"""gRPC servicer implementing CaptureAndUpload (Camera + YOLO + ONVIF PTZ -> MinIO)."""

from __future__ import annotations

import logging
import time

import grpc

from app.grpc.generated import capture_pb2, capture_pb2_grpc
from app.grpc.server.camera import CameraStream, CameraStreamError
from app.grpc.server.detector import FrameMushroomDetector
from app.grpc.server.ptz import CameraTiltController, NoOpTiltController, TiltDirection
from app.grpc.server.storage import ObjectStorage, StorageUploadError

logger = logging.getLogger(__name__)

# Sweep both up (2 steps for tall mushrooms/low start) and down (4 steps from high start) within 4s.
_DEFAULT_TILT_PATTERN: tuple[TiltDirection, ...] = (
    "up",
    "up",
    "down",
    "down",
    "down",
    "down",
)


class CaptureServiceServicer(capture_pb2_grpc.CaptureServiceServicer):
    """Handles gRPC requests: YOLO-gated capture with ONVIF tilt & timeout, then uploads to MinIO."""

    def __init__(
        self,
        camera: CameraStream,
        storage: ObjectStorage,
        default_bucket: str = "mushroom-images",
        detector: FrameMushroomDetector | None = None,
        tilt_controller: CameraTiltController | None = None,
        detect_timeout_seconds: float = 4.0,
        detect_poll_interval_seconds: float = 0.15,
        tilt_settle_seconds: float = 0.30,
        tilt_pattern: tuple[TiltDirection, ...] = _DEFAULT_TILT_PATTERN,
        draw_bbox: bool = True,
    ) -> None:
        self.camera = camera
        self.storage = storage
        self.default_bucket = default_bucket
        self.detector = detector
        self.tilt_controller: CameraTiltController = tilt_controller or NoOpTiltController()
        self.detect_timeout_seconds = max(0.1, detect_timeout_seconds)
        self.detect_poll_interval_seconds = max(0.0, detect_poll_interval_seconds)
        self.tilt_settle_seconds = max(0.0, tilt_settle_seconds)
        self.tilt_pattern = tilt_pattern or _DEFAULT_TILT_PATTERN
        self.draw_bbox = draw_bbox

    def _capture_with_yolo_and_tilt(
        self, label: str
    ) -> tuple[bytes, bool, int, bool, int]:
        """Search for a mushroom using YOLO + vertical camera tilt until detected or timeout.

        Returns:
            (jpeg_bytes, mushroom_detected, detection_count, timed_out, tilt_moves)
        """
        assert self.detector is not None
        deadline = time.monotonic() + self.detect_timeout_seconds
        last_jpeg: bytes | None = None
        tilt_moves = 0

        while True:
            jpeg_bytes = self.camera.grab_jpeg(label=label)
            last_jpeg = jpeg_bytes

            det_result = self.detector.detect(jpeg_bytes, draw_bbox=self.draw_bbox)
            if det_result.count > 0:
                upload_bytes = det_result.annotated_jpeg or jpeg_bytes
                return upload_bytes, True, det_result.count, False, tilt_moves

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return self.detector.annotate_timeout_frame(last_jpeg), False, 0, True, tilt_moves

            if self.tilt_controller.is_enabled:
                direction = self.tilt_pattern[tilt_moves % len(self.tilt_pattern)]
                tilt_moves += 1
                self.tilt_controller.tilt(direction)

                settle = min(self.tilt_settle_seconds, max(0.0, deadline - time.monotonic()))
                if settle > 0:
                    time.sleep(settle)

                if time.monotonic() >= deadline:
                    # Inspect the freshly settled frame once before exiting on timeout.
                    try:
                        final_jpeg = self.camera.grab_jpeg(label=label)
                        last_jpeg = final_jpeg
                        final_result = self.detector.detect(final_jpeg, draw_bbox=self.draw_bbox)
                        if final_result.count > 0:
                            upload_bytes = final_result.annotated_jpeg or final_jpeg
                            return upload_bytes, True, final_result.count, False, tilt_moves
                    except CameraStreamError:
                        pass
                    return self.detector.annotate_timeout_frame(last_jpeg), False, 0, True, tilt_moves
            else:
                sleep_s = min(self.detect_poll_interval_seconds, remaining)
                if sleep_s > 0:
                    time.sleep(sleep_s)
                if time.monotonic() >= deadline:
                    return self.detector.annotate_timeout_frame(last_jpeg), False, 0, True, tilt_moves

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
            if self.detector is not None and self.detector.is_ready:
                (
                    jpeg_bytes,
                    mushroom_detected,
                    detection_count,
                    timed_out,
                    tilt_moves,
                ) = self._capture_with_yolo_and_tilt(label=label)
            else:
                jpeg_bytes = self.camera.grab_jpeg(label=label)
                mushroom_detected = False
                detection_count = 0
                timed_out = False
                tilt_moves = 0

            uploaded = self.storage.upload_jpeg(
                bucket=bucket,
                object_key=object_key,
                data=jpeg_bytes,
            )
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            logger.info(
                "Captured & uploaded %s/%s (%d bytes) in %.1fms "
                "[detected=%s count=%d timed_out=%s tilts=%d]",
                uploaded.bucket,
                uploaded.object_key,
                uploaded.size_bytes,
                elapsed_ms,
                mushroom_detected,
                detection_count,
                timed_out,
                tilt_moves,
            )
            return capture_pb2.CaptureResponse(
                success=True,
                bucket=uploaded.bucket,
                object_key=uploaded.object_key,
                size_bytes=uploaded.size_bytes,
                etag=uploaded.etag,
                error_message="",
                mushroom_detected=mushroom_detected,
                detection_count=detection_count,
                timed_out=timed_out,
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
                mushroom_detected=False,
                detection_count=0,
                timed_out=False,
            )

    def HealthCheck(
        self,
        request: capture_pb2.HealthCheckRequest,
        context: grpc.ServicerContext | None,
    ) -> capture_pb2.HealthCheckResponse:
        camera_ready = self.camera.is_ready()
        minio_ready = self.storage.is_ready(self.default_bucket)
        yolo_ready = self.detector.is_ready if self.detector is not None else False
        ptz_enabled = self.tilt_controller.is_enabled
        healthy = camera_ready and minio_ready
        if healthy:
            msg = (
                f"Camera stream and MinIO storage are ready "
                f"(yolo_ready={yolo_ready}, ptz_enabled={ptz_enabled}, "
                f"timeout={self.detect_timeout_seconds:.1f}s)"
            )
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
