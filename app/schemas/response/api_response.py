"""Standard API response envelope."""

from __future__ import annotations

from typing import Generic, TypeVar

from app.schemas.base import CamelModel

T = TypeVar("T")


class APIResponse(CamelModel, Generic[T]):
    code: int = 200
    message: str = "Success"
    result: T | None = None
    success: bool = True

    @classmethod
    def response(
        cls,
        code: int,
        message: str,
        result: T | None = None,
        success: bool = True,
    ) -> APIResponse[T]:
        return cls(
            code=code,
            message=message,
            result=result,
            success=success,
        )
