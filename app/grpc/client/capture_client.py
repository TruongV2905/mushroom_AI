"""gRPC client wrapper for calling the standalone CaptureService."""

from __future__ import annotations

from types import TracebackType

import grpc

from app.grpc.generated import capture_pb2, capture_pb2_grpc


class CaptureServiceClient:
    """Thin client wrapper around CaptureServiceStub with channel lifecycle helpers."""

    def __init__(self, target: str = "localhost:50051", timeout: float = 10.0) -> None:
        self.target = target
        self.timeout = timeout
        self._channel = grpc.insecure_channel(target)
        self._stub = capture_pb2_grpc.CaptureServiceStub(self._channel)

    def capture_and_upload(
        self,
        scan_id: str,
        step_index: int,
        row: int,
        col: int,
        bucket: str = "",
        object_key: str = "",
        timeout: float | None = None,
    ) -> capture_pb2.CaptureResponse:
        request = capture_pb2.CaptureRequest(
            scan_id=scan_id,
            step_index=step_index,
            row=row,
            col=col,
            bucket=bucket,
            object_key=object_key,
        )
        return self._stub.CaptureAndUpload(
            request,
            timeout=self.timeout if timeout is None else timeout,
        )

    def health_check(self, timeout: float | None = None) -> capture_pb2.HealthCheckResponse:
        return self._stub.HealthCheck(
            capture_pb2.HealthCheckRequest(),
            timeout=self.timeout if timeout is None else timeout,
        )

    def close(self) -> None:
        self._channel.close()

    def __enter__(self) -> CaptureServiceClient:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()
