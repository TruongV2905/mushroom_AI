"""Only persistence operations: no HTTP or business decisions here."""
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.mushroom import Mushroom


class MushroomRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get(self, mushroom_id: int) -> Mushroom | None:
        return self.db.get(Mushroom, mushroom_id)

    def get_by_code(self, code: str) -> Mushroom | None:
        return self.db.scalar(select(Mushroom).where(Mushroom.code == code))

    def list_page(self, page: int, size: int) -> tuple[list[Mushroom], int]:
        total = self.db.scalar(select(func.count()).select_from(Mushroom)) or 0
        query = select(Mushroom).order_by(Mushroom.id).offset((page - 1) * size).limit(size)
        return list(self.db.scalars(query).all()), total

    def add(self, mushroom: Mushroom) -> None:
        self.db.add(mushroom)

    def delete(self, mushroom: Mushroom) -> None:
        self.db.delete(mushroom)
