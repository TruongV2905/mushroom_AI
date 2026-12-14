"""Growth stage enum for mushrooms."""

from enum import StrEnum


class MushroomStage(StrEnum):
    UNKNOWN = "UNKNOWN"
    PRIMORDIUM = "PRIMORDIUM"
    FRUITING = "FRUITING"
    MATURING = "MATURING"
    HARVEST_READY = "HARVEST_READY"
