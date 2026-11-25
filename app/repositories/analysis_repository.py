"""Persistence operations for historical mushroom AI analyses."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.analysis_record import AnalysisRecord


class AnalysisRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def add(self, record: AnalysisRecord) -> None:
        self.db.add(record)

    def list_recent_for_mushroom(
        self, mushroom_id: int, limit: int = 50
    ) -> list[AnalysisRecord]:
        query = (
            select(AnalysisRecord)
            .where(AnalysisRecord.mushroom_id == mushroom_id)
            .order_by(AnalysisRecord.created_at.desc(), AnalysisRecord.id.desc())
            .limit(limit)
        )
        return list(self.db.scalars(query).all())

    def list_page_for_mushroom(
        self, mushroom_id: int, page: int, size: int
    ) -> tuple[list[AnalysisRecord], int]:
        total = (
            self.db.scalar(
                select(func.count())
                .select_from(AnalysisRecord)
                .where(AnalysisRecord.mushroom_id == mushroom_id)
            )
            or 0
        )
        query = (
            select(AnalysisRecord)
            .where(AnalysisRecord.mushroom_id == mushroom_id)
            .order_by(AnalysisRecord.created_at.desc(), AnalysisRecord.id.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
        return list(self.db.scalars(query).all()), total
