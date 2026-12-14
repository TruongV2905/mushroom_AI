"""Paginated response wrapper and metadata."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Generic, TypeVar

from pydantic import Field

from app.schemas.base import CamelModel

T = TypeVar("T")


class Metadata(CamelModel):
    page: int = Field(ge=1)
    size: int = Field(ge=1)
    current_elements: int = Field(ge=0)
    total_elements: int = Field(ge=0)
    total_pages: int = Field(ge=0)
    has_next: bool
    has_previous: bool


class PageResponse(CamelModel, Generic[T]):
    data: list[T]
    metadata: Metadata

    @classmethod
    def from_page(
        cls,
        data: Sequence[T],
        page: int,
        size: int,
        total_elements: int,
    ) -> PageResponse[T]:
        items = list(data)
        total_pages = math.ceil(total_elements / size) if total_elements > 0 else 0
        return cls(
            data=items,
            metadata=Metadata(
                page=page,
                size=size,
                current_elements=len(items),
                total_elements=total_elements,
                total_pages=total_pages,
                has_next=page < total_pages,
                has_previous=page > 1,
            ),
        )
