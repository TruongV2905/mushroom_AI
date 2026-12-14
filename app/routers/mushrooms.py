"""HTTP adapter for mushroom CRUD."""
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.core.security import require_write_api_key
from app.dependencies import get_mushroom_service
from app.schemas.request import MushroomCreate, MushroomUpdate
from app.schemas.response import MushroomPage, MushroomRead
from app.services.mushroom_service import MushroomService

router = APIRouter(prefix="/mushrooms", tags=["Mushrooms"])
Service = Annotated[MushroomService, Depends(get_mushroom_service)]


@router.get("", response_model=MushroomPage)
def list_mushrooms(
    service: Service,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 10,
) -> MushroomPage:
    return service.list_page(page, size)


@router.get("/{mushroom_id}", response_model=MushroomRead)
def get_mushroom(mushroom_id: int, service: Service) -> MushroomRead:
    return MushroomRead.model_validate(service.get(mushroom_id))


@router.post(
    "",
    response_model=MushroomRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_write_api_key)],
)
def create_mushroom(payload: MushroomCreate, service: Service) -> MushroomRead:
    return MushroomRead.model_validate(service.create(payload))


@router.patch(
    "/{mushroom_id}",
    response_model=MushroomRead,
    dependencies=[Depends(require_write_api_key)],
)
def update_mushroom(mushroom_id: int, payload: MushroomUpdate, service: Service) -> MushroomRead:
    return MushroomRead.model_validate(service.update(mushroom_id, payload))


@router.delete(
    "/{mushroom_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_write_api_key)],
)
def delete_mushroom(mushroom_id: int, service: Service) -> Response:
    service.delete(mushroom_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
