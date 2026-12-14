"""Tests for standalone gRPC Capture Service (camera grab + MinIO upload + health check)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from io import BytesIO

import grpc
from PIL import Image

from capture_service.camera import CameraStreamError, DryRunCaptureCamera
from capture_service.generated import capture_pb2, capture_pb2_grpc
from capture_service.service import CaptureServiceServicer
from capture_service.storage import InMemoryObjectStorage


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
