"""gRPC servicer implementing CaptureAndUpload (4-position shortest-path PTZ + YOLO -> MinIO)."""

from __future__ import annotations

import logging
import time
from threading import Lock

import grpc

from app.grpc.generated import capture_pb2, capture_pb2_grpc
from app.grpc.server.camera import CameraStream, CameraStreamError
from app.grpc.server.detector import FrameMushroomDetector
from app.grpc.server.ptz import CameraTiltController, NoOpTiltController
from app.grpc.server.storage import ObjectStorage, StorageUploadError

logger = logging.getLogger(__name__)


def build_shortest_visit_order(current_pos: int, num_positions: int = 4) -> list[int]:
    """Return the shortest-travel order visiting all positions 1..N starting at `current_pos`.

    For N=4:
      - pos=1 -> [1, 2, 3, 4] (3 steps up)
      - pos=2 -> [2, 1, 3, 4] (down 1 to 1, then up to 3, 4; 4 steps continuous / 3 jumps preset)
      - pos=3 -> [3, 4, 2, 1] (up 1 to 4, then down to 2, 1; 4 steps continuous / 3 jumps preset)
      - pos=4 -> [4, 3, 2, 1] (3 steps down)
    """
    n = max(1, num_positions)
    pos = max(1, min(n, current_pos))
    dist_low = pos - 1
    dist_high = n - pos

    if dist_low <= dist_high:
        return list(range(pos, 0, -1)) + list(range(pos + 1, n + 1))
    return list(range(pos, n + 1)) + list(range(pos - 1, 0, -1))


class CaptureServiceServicer(capture_pb2_grpc.CaptureServiceServicer):
    """Handles gRPC CaptureAndUpload: YOLO-gated 4-position shortest-path PTZ -> MinIO."""

    def __init__(
        self,
        camera: CameraStream,
        storage: ObjectStorage,
        default_bucket: str = "mushroom-images",
        detector: FrameMushroomDetector | None = None,
        tilt_controller: CameraTiltController | None = None,
        num_positions: int = 4,
        tilt_settle_seconds: float = 1.2,
        draw_bbox: bool = True,
    ) -> None:
        self.camera = camera
        self.storage = storage
        self.default_bucket = default_bucket
        self.detector = detector
        self.tilt_controller: CameraTiltController = tilt_controller or NoOpTiltController()
        self.num_positions = max(1, num_positions)
        self.tilt_settle_seconds = max(0.0, tilt_settle_seconds)
        self.draw_bbox = draw_bbox

        self._pos_lock = Lock()
        self._current_pos: int = 1
        self._position_initialized: bool = False

    @property
    def current_pos(self) -> int:
        with self._pos_lock:
            return self._current_pos

    def _capture_with_yolo_and_positions(
        self, label: str, step_index: int
    ) -> tuple[bytes, bool, int, int, int]:
        """Search all `num_positions` along shortest path from current position (no timeout).

        Resets camera to position 1 at the beginning of each scan (`step_index == 1`) or on first use.

        Returns:
            (jpeg_bytes, mushroom_detected, detection_count, tilt_moves, final_pos)
        """
        assert self.detector is not None

        if not self.tilt_controller.is_enabled:
            jpeg_bytes = self.camera.grab_jpeg(label=label)
            det_result = self.detector.detect(jpeg_bytes, draw_bbox=self.draw_bbox)
            if det_result.count > 0:
                return det_result.annotated_jpeg or jpeg_bytes, True, det_result.count, 0, 1
            return self.detector.annotate_timeout_frame(jpeg_bytes), False, 0, 0, 1

        with self._pos_lock:
            tilt_moves = 0
            # Reset to position 1 at the start of every new scan session (step_index == 1)
            if step_index == 1 or not self._position_initialized:
                logger.info(
                    "Resetting camera to position 1 before step %d (%s)",
                    step_index,
                    label,
                )
                self.tilt_controller.move_to_position(1, current_pos=None)
                self._current_pos = 1
                self._position_initialized = True
                if self.tilt_settle_seconds > 0:
                    # Full reset may traverse the entire vertical range; allow extra settle time.
                    time.sleep(self.tilt_settle_seconds + 0.5)

            visit_order = build_shortest_visit_order(self._current_pos, self.num_positions)
            logger.info(
                "Step %d search plan from pos=%d -> %s",
                step_index,
                self._current_pos,
                visit_order,
            )

            last_jpeg: bytes | None = None
            for target_pos in visit_order:
                if target_pos != self._current_pos:
                    prev_pos = self._current_pos
                    self.tilt_controller.move_to_position(
                        target_pos,
                        current_pos=prev_pos,
                    )
                    self._current_pos = target_pos
                    tilt_moves += 1
                    if self.tilt_settle_seconds > 0:
                        jump_steps = abs(target_pos - prev_pos)
                        extra_s = 0.4 * max(0, jump_steps - 1)
                        time.sleep(self.tilt_settle_seconds + extra_s)

                jpeg_bytes = self.camera.grab_jpeg(label=label)
                last_jpeg = jpeg_bytes

                det_result = self.detector.detect(jpeg_bytes, draw_bbox=self.draw_bbox)
                if det_result.count > 0:
                    upload_bytes = det_result.annotated_jpeg or jpeg_bytes
                    return (
                        upload_bytes,
                        True,
                        det_result.count,
                        tilt_moves,
                        self._current_pos,
                    )

            assert last_jpeg is not None
            return (
                self.detector.annotate_timeout_frame(last_jpeg),
                False,
                0,
                tilt_moves,
                self._current_pos,
            )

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
                    tilt_moves,
                    final_pos,
                ) = self._capture_with_yolo_and_positions(
                    label=label,
                    step_index=request.step_index,
                )
            else:
                jpeg_bytes = self.camera.grab_jpeg(label=label)
                mushroom_detected = False
                detection_count = 0
                tilt_moves = 0
                final_pos = self.current_pos

            uploaded = self.storage.upload_jpeg(
                bucket=bucket,
                object_key=object_key,
                data=jpeg_bytes,
            )
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            logger.info(
                "Captured & uploaded %s/%s (%d bytes) in %.1fms "
                "[detected=%s count=%d pos=%d/%d moves=%d]",
                uploaded.bucket,
                uploaded.object_key,
                uploaded.size_bytes,
                elapsed_ms,
                mushroom_detected,
                detection_count,
                final_pos,
                self.num_positions,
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
                timed_out=False,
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
                f"positions={self.num_positions}, current_pos={self.current_pos})"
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
