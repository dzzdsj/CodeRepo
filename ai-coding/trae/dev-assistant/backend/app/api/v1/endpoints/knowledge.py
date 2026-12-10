from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, require_admin
from app.db.session import get_db
from app.models.user import User
from app.schemas.common import ApiResponse
from app.schemas.knowledge_source import (
    SourceCreate,
    SourceResponse,
    SourceUpdate,
    mask_sensitive,
)
from app.services import knowledge_source_service

router = APIRouter(prefix="/knowledge/sources", tags=["knowledge"])


def to_response(source) -> SourceResponse:
    return SourceResponse(
        id=source.id,
        name=source.name,
        source_type=source.source_type,
        config=mask_sensitive(source.config),
        status=source.status,
        created_by=source.created_by,
    )


@router.get("", response_model=ApiResponse[list[SourceResponse]])
def list_sources(
    current_user: Annotated[object, Depends(require_admin)],
    source_type: str | None = Query(default=None),
    status: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> ApiResponse[list[SourceResponse]]:
    sources = knowledge_source_service.list_sources(db, source_type=source_type, status=status)
    return ApiResponse(data=[to_response(source) for source in sources])


@router.post("", response_model=ApiResponse[SourceResponse], status_code=201)
def create_source(
    payload: SourceCreate,
    current_user: Annotated[User, Depends(require_admin)],
    db: Session = Depends(get_db),
) -> ApiResponse[SourceResponse]:
    source = knowledge_source_service.create_source(db, payload, current_user.id)
    return ApiResponse(data=to_response(source))


@router.get("/{source_id}", response_model=ApiResponse[SourceResponse])
def get_source(
    source_id: int,
    current_user: Annotated[object, Depends(require_admin)],
    db: Session = Depends(get_db),
) -> ApiResponse[SourceResponse]:
    source = knowledge_source_service.get_source(db, source_id)
    return ApiResponse(data=to_response(source))


@router.put("/{source_id}", response_model=ApiResponse[SourceResponse])
def update_source(
    source_id: int,
    payload: SourceUpdate,
    current_user: Annotated[object, Depends(require_admin)],
    db: Session = Depends(get_db),
) -> ApiResponse[SourceResponse]:
    source = knowledge_source_service.update_source(db, source_id, payload)
    return ApiResponse(data=to_response(source))


@router.delete("/{source_id}", response_model=ApiResponse[None])
def delete_source(
    source_id: int,
    current_user: Annotated[object, Depends(require_admin)],
    db: Session = Depends(get_db),
) -> ApiResponse[None]:
    knowledge_source_service.delete_source(db, source_id)
    return ApiResponse(data=None)
