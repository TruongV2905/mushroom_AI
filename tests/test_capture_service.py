"""Tests for standalone gRPC Capture Service (4-position shortest-path PTZ + YOLO + MinIO)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from io import BytesIO

import cv2
import grpc
import numpy as np
from PIL import Image

from app.ai.postprocessing import RawDetection
from app.grpc.generated import capture_pb2, capture_pb2_grpc
from app.grpc.server.camera import CameraStreamError, DryRunCaptureCamera
from app.grpc.server.detector import (
    FrameDetectionResult,
    FrameMushroomDetector,
    RoiBox,
    draw_detections_on_bgr,
    filter_detections,
    filter_edge_detections,
)
from app.grpc.server.ptz import (
    CameraTiltController,
    TiltDirection,
    build_wsse_header,
    parse_rtsp_credentials,
)
from app.grpc.server.service import CaptureServiceServicer, build_shortest_visit_order
from app.grpc.server.storage import InMemoryObjectStorage


class _SequenceDetector(FrameMushroomDetector):
    """Deterministic stub detector returning preconfigured counts per frame."""

    def __init__(self, counts: list[int]) -> None:
        self._counts = counts
        self.calls = 0

    @property
    def is_ready(self) -> bool:
        return True

    def count_mushrooms(self, jpeg_bytes: bytes) -> int:
        idx = min(self.calls, len(self._counts) - 1)
        self.calls += 1
        return self._counts[idx]


class _RecordingPositionController(CameraTiltController):
    """Records every (target_pos, current_pos) move issued during 4-position search."""

    def __init__(self) -> None:
        self.moves: list[tuple[int, int | None]] = []

    @property
    def is_enabled(self) -> bool:
        return True

    def tilt(
        self,
        direction: TiltDirection,
        duration_seconds: float | None = None,
    ) -> bool:
        return True

    def move_to_position(
        self,
        target_pos: int,
        current_pos: int | None = None,
    ) -> bool:
        self.moves.append((target_pos, current_pos))
        return True

    def stop(self) -> None:
        return None


def test_shortest_visit_order_for_all_four_positions() -> None:
    assert build_shortest_visit_order(1, 4) == [1, 2, 3, 4]
    assert build_shortest_visit_order(2, 4) == [2, 1, 3, 4]
    assert build_shortest_visit_order(3, 4) == [3, 4, 2, 1]
    assert build_shortest_visit_order(4, 4) == [4, 3, 2, 1]


def test_capture_service_grpc_upload_and_health_check() -> None:
    camera = DryRunCaptureCamera()
    camera.start()
    storage = InMemoryObjectStorage()
    servicer = CaptureServiceServicer(
        camera=camera,
        storage=storage,
        default_bucket="mushroom-images",
    )

    server = grpc.server(ThreadPoolExecutor(max_workers=2))
    capture_pb2_grpc.add_CaptureServiceServicer_to_server(servicer, server)
    port = server.add_insecure_port("127.0.0.1:0")
    server.start()

    channel = grpc.insecure_channel(f"127.0.0.1:{port}")
    try:
        stub = capture_pb2_grpc.CaptureServiceStub(channel)

        health = stub.HealthCheck(capture_pb2.HealthCheckRequest(), timeout=5.0)
        assert health.healthy is True
        assert health.camera_ready is True
        assert health.minio_ready is True

        res = stub.CaptureAndUpload(
            capture_pb2.CaptureRequest(
                scan_id="scan_test_001",
                step_index=1,
                row=1,
                col=1,
            ),
            timeout=5.0,
        )
        assert res.success is True
        assert res.bucket == "mushroom-images"
        assert res.object_key == "scan_test_001/step01_r1_c1.jpg"
        assert res.size_bytes > 0
        assert res.etag != ""

        uploaded_bytes = storage.objects[("mushroom-images", res.object_key)]
        with Image.open(BytesIO(uploaded_bytes)) as img:
            assert img.format == "JPEG"
    finally:
        channel.close()
        server.stop(grace=1.0)
        camera.stop()


def test_capture_service_returns_false_on_camera_error() -> None:
    class FailingCamera(DryRunCaptureCamera):
        def grab_jpeg(self, label: str = "") -> bytes:
            raise CameraStreamError("RTSP stream offline")

    camera = FailingCamera()
    camera.start()
    storage = InMemoryObjectStorage()
    servicer = CaptureServiceServicer(camera=camera, storage=storage, default_bucket="bkt")

    res = servicer.CaptureAndUpload(
        capture_pb2.CaptureRequest(scan_id="s1", step_index=2, row=1, col=2),
        context=None,
    )
    assert res.success is False
    assert "RTSP stream offline" in res.error_message
    assert len(storage.objects) == 0
    camera.stop()


def test_capture_service_reset_and_shortest_path_across_steps() -> None:
    camera = DryRunCaptureCamera()
    camera.start()
    storage = InMemoryObjectStorage()
    # Step 1 (from reset pos 1): [1=0, 2=2] -> detects at pos 2, stops early!
    # Step 2 (from pos 2 -> [2, 1, 3, 4]): [2=0, 1=0, 3=1] -> detects at pos 3!
    # Step 3 (from pos 3 -> [3, 4, 2, 1]): [3=0, 4=0, 2=0, 1=0] -> all 4 checked, detected=False!
    detector = _SequenceDetector([0, 2, 0, 0, 1, 0, 0, 0, 0])
    ptz = _RecordingPositionController()

    servicer = CaptureServiceServicer(
        camera=camera,
        storage=storage,
        default_bucket="mushroom-images",
        detector=detector,
        tilt_controller=ptz,
        num_positions=4,
        tilt_settle_seconds=0.0,
    )

    # Step 1: resets to 1, moves 1 -> 2, detects!
    r1 = servicer.CaptureAndUpload(
        capture_pb2.CaptureRequest(scan_id="scan_p", step_index=1, row=1, col=1),
        context=None,
    )
    assert r1.success is True
    assert r1.mushroom_detected is True
    assert r1.detection_count == 2
    assert r1.timed_out is False
    assert servicer.current_pos == 2
    assert ptz.moves == [(1, None), (2, 1)]

    # Step 2: starts from pos 2 -> visits [2, 1, 3], detects at pos 3!
    ptz.moves.clear()
    r2 = servicer.CaptureAndUpload(
        capture_pb2.CaptureRequest(scan_id="scan_p", step_index=2, row=1, col=2),
        context=None,
    )
    assert r2.success is True
    assert r2.mushroom_detected is True
    assert r2.detection_count == 1
    assert servicer.current_pos == 3
    assert ptz.moves == [(1, 2), (3, 1)]

    # Step 3: starts from pos 3 -> visits [3, 4, 2, 1], misses all 4 -> detected=False, uploads last!
    ptz.moves.clear()
    r3 = servicer.CaptureAndUpload(
        capture_pb2.CaptureRequest(scan_id="scan_p", step_index=3, row=1, col=3),
        context=None,
    )
    assert r3.success is True
    assert r3.mushroom_detected is False
    assert r3.detection_count == 0
    assert r3.timed_out is False
    assert servicer.current_pos == 1
    assert ptz.moves == [(4, 3), (2, 4), (1, 2)]
    assert ("mushroom-images", "scan_p/step03_r1_c3.jpg") in storage.objects
    camera.stop()


def test_ptz_rtsp_credential_parsing_and_wsse_header() -> None:
    host, user, pwd = parse_rtsp_credentials(
        "rtsp://Linhchi:linhchi%40123@192.168.10.162:554/stream1"
    )
    assert host == "192.168.10.162"
    assert user == "Linhchi"
    assert pwd == "linhchi@123"

    assert parse_rtsp_credentials("0") == ("", "", "")

    header = build_wsse_header("Linhchi", "linhchi@123")
    assert "<wsse:Username>Linhchi</wsse:Username>" in header
    assert "PasswordDigest" in header


def test_filter_edge_detections_and_annotated_upload() -> None:
    edge_det = RawDetection(label="harvest_ready", confidence=0.80, bbox_xyxy=(2.0, 100.0, 90.0, 220.0))
    center_det = RawDetection(label="fruiting", confidence=0.88, bbox_xyxy=(200.0, 120.0, 420.0, 340.0))

    kept, skipped = filter_edge_detections([edge_det, center_det], width=640, height=480, edge_margin_px=15)
    assert kept == [center_det]
    assert skipped == [edge_det]

    class _AnnotatingDetector(FrameMushroomDetector):
        @property
        def is_ready(self) -> bool:
            return True

        def count_mushrooms(self, jpeg_bytes: bytes) -> int:
            return 1

        def detect(self, jpeg_bytes: bytes, draw_bbox: bool = False) -> FrameDetectionResult:
            arr = np.frombuffer(jpeg_bytes, dtype=np.uint8)
            img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            annotated = draw_detections_on_bgr(img, [center_det])
            ok, buf = cv2.imencode(".jpg", annotated)
            assert ok
            return FrameDetectionResult(
                detections=[center_det],
                annotated_jpeg=buf.tobytes() if draw_bbox else None,
            )

    camera = DryRunCaptureCamera()
    camera.start()
    storage = InMemoryObjectStorage()
    servicer = CaptureServiceServicer(
        camera=camera,
        storage=storage,
        default_bucket="mushroom-images",
        detector=_AnnotatingDetector(),
        draw_bbox=True,
    )
    res = servicer.CaptureAndUpload(
        capture_pb2.CaptureRequest(scan_id="scan_bbox", step_index=1, row=1, col=1),
        context=None,
    )
    assert res.success is True
    assert res.mushroom_detected is True
    uploaded = storage.objects[("mushroom-images", "scan_bbox/step01_r1_c1.jpg")]
    with Image.open(BytesIO(uploaded)) as img:
        assert img.format == "JPEG"
    camera.stop()


def test_filter_detections_rejects_lower_shelf_and_tiny_rack_holes() -> None:
    roi = RoiBox(x_min=0.20, x_max=0.80, y_min=0.05, y_max=0.68)
    tiny_hole = RawDetection(label="primordium", confidence=0.51, bbox_xyxy=(560.0, 470.0, 598.0, 495.0))
    lower_shelf = RawDetection(label="harvest_ready", confidence=0.78, bbox_xyxy=(780.0, 395.0, 945.0, 535.0))
    target_bag = RawDetection(label="harvest_ready", confidence=0.86, bbox_xyxy=(380.0, 140.0, 580.0, 340.0))

    kept, skipped = filter_detections(
        [tiny_hole, lower_shelf, target_bag],
        width=1024,
        height=576,
        edge_margin_px=15,
        min_box_size_px=50,
        roi=roi,
    )
    assert kept == [target_bag]
    assert len(skipped) == 2
    assert "too_small" in skipped[0][1]
    assert "outside_roi" in skipped[1][1]
