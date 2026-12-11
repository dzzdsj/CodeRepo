from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser
from app.db.session import get_db
from app.schemas.chat import (
    SessionCreateRequest,
    SessionListResponse,
    SessionResponse,
)
from app.schemas.common import ApiResponse
from app.services import session_service

router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("/sessions", response_model=ApiResponse[SessionResponse], status_code=201)
def create_session(
    current_user: CurrentUser,
    payload: SessionCreateRequest | None = None,
    db: Session = Depends(get_db),
) -> ApiResponse[SessionResponse]:
    session = session_service.create_session(
        db, current_user.id, payload.title if payload else None
    )
    return ApiResponse(data=SessionResponse.model_validate(session))


@router.get("/sessions", response_model=ApiResponse[SessionListResponse])
def list_sessions(
    current_user: CurrentUser,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> ApiResponse[SessionListResponse]:
    items, total = session_service.list_sessions(db, current_user, page=page, page_size=page_size)
    return ApiResponse(
        data=SessionListResponse(
            items=[SessionResponse.model_validate(item) for item in items],
            total=total,
            page=page,
            page_size=page_size,
        )
    )


@router.delete("/sessions/{session_id}", response_model=ApiResponse[None])
def delete_session(
    session_id: int,
    current_user: CurrentUser,
    db: Session = Depends(get_db),
) -> ApiResponse[None]:
    session_service.delete_session(db, session_id, current_user)
    return ApiResponse(data=None)
