"""Reusable pagination and sorting query request schema."""

from pydantic import Field

from app.schemas.base import CamelModel
from app.schemas.enums import SortDirection


class PageRequest(CamelModel):
    page: int = Field(default=1, ge=1)
    size: int = Field(default=10, ge=1, le=100)
    sort_by: str = Field(default="createdAt")
    direction: SortDirection = SortDirection.DESC
    search: str | None = None

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.size
