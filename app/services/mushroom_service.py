"""Business rules + transaction boundary for mushroom CRUD."""
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.models.mushroom import Mushroom
from app.repositories.mushroom_repository import MushroomRepository
from app.schemas.request import MushroomCreate, MushroomUpdate
from app.schemas.response import MushroomPage


class MushroomService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.repository = MushroomRepository(db)

    def get(self, mushroom_id: int) -> Mushroom:
        result = self.repository.get(mushroom_id)
        if result is None:
            raise AppError(404, "MUSHROOM_NOT_FOUND", "Mushroom does not exist")
        return result

    def list_page(self, page: int, size: int) -> MushroomPage:
        items, total = self.repository.list_page(page, size)
        return MushroomPage(items=items, total=total, page=page, size=size)

    def create(self, payload: MushroomCreate) -> Mushroom:
        if self.repository.get_by_code(payload.code) is not None:
            raise AppError(409, "DUPLICATE_CODE", "Mushroom code already exists")
        mushroom = Mushroom(**payload.model_dump())
        self.repository.add(mushroom)
        self._commit()
        self.db.refresh(mushroom)
        return mushroom

    def update(self, mushroom_id: int, payload: MushroomUpdate) -> Mushroom:
        mushroom = self.get(mushroom_id)
        for field, value in payload.model_dump(exclude_unset=True).items():
            setattr(mushroom, field, value)
        self._commit()
        self.db.refresh(mushroom)
        return mushroom

    def delete(self, mushroom_id: int) -> None:
        mushroom = self.get(mushroom_id)
        self.repository.delete(mushroom)
        self._commit()

    def _commit(self) -> None:
        try:
            self.db.commit()
        except IntegrityError as exc:
            self.db.rollback()
            raise AppError(409, "DATABASE_CONFLICT", "Database constraint conflict") from exc
