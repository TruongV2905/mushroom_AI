"""Sort direction enum for pagination requests."""

from enum import StrEnum


class SortDirection(StrEnum):
    ASC = "ASC"
    DESC = "DESC"
