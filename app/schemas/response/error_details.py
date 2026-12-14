"""Structured error details payload."""

from typing import Any

from app.schemas.base import CamelModel


class ErrorDetails(CamelModel):
    error_code: str | None = None
    protocol: str | None = None
    grpc_status: str | None = None
    upstream_service: str | None = None
    operation: str | None = None
    trace_id: str | None = None
    details: Any | None = None
