"""Database entity storing historical AI stage & growth measurements per mushroom bag."""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mushroom import utc_now


class AnalysisRecord(Base):
    __tablename__ = "analysis_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    mushroom_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("mushrooms.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    analysis_status: Mapped[str] = mapped_column(String(30), nullable=False)
    stage: Mapped[str | None] = mapped_column(String(30), nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    qr_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    diameter_cm: Mapped[float | None] = mapped_column(Float, nullable=True)
    white_rim_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    growth_rate_cm_per_day: Mapped[float | None] = mapped_column(Float, nullable=True)
    harvest_ready: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    days_until_harvest: Mapped[int | None] = mapped_column(Integer, nullable=True)
    estimation_method: Mapped[str | None] = mapped_column(String(40), nullable=True)
    detections_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    image_width: Mapped[int] = mapped_column(Integer, nullable=False)
    image_height: Mapped[int] = mapped_column(Integer, nullable=False)
    image_format: Mapped[str] = mapped_column(String(10), nullable=False)
    original_image_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    annotated_image_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    model_version: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
