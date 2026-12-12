from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, require_admin
from app.db.session import get_db
from app.models.knowledge_source import KnowledgeSource
from app.models.unanswerable import UnanswerablePool
from app.models.user import User
from app.schemas.common import ApiResponse
from app.schemas.feedback import (
    FeedbackCorrectionListResponse,
    FeedbackRequest,
    FeedbackResponse,
    FeedbackStatsResponse,
    UnanswerableItemResponse,
    UnanswerableListResponse,
    UnanswerableStatus,
    UnanswerableUpdateRequest,
)
from app.services import feedback_service, unanswerable_service

router = APIRouter(prefix="/feedback", tags=["feedback"])


def unanswerable_payload(
    item: UnanswerablePool,
    handled_by_name: str | None = None,
    resolved_source_name: str | None = None,
) -> UnanswerableItemResponse:
    return UnanswerableItemResponse(
        id=item.id,
        question=item.question,
        message_id=item.message_id,
        status=item.status,
        handled_by=item.handled_by,
        handled_by_name=handled_by_name,
        resolved_source_id=item.resolved_source_id,
        resolved_source_name=resolved_source_name,
        handled_at=item.handled_at,
        created_at=item.created_at,
    )


@router.post("", response_model=ApiResponse[FeedbackResponse])
def submit_feedback(
    payload: FeedbackRequest,
    current_user: CurrentUser,
    db: Session = Depends(get_db),
) -> ApiResponse[FeedbackResponse]:
    feedback = feedback_service.upsert_feedback(db, current_user, payload)
    return ApiResponse(data=FeedbackResponse.model_validate(feedback))


@router.get("/stats", response_model=ApiResponse[FeedbackStatsResponse])
def feedback_stats(
    admin: Annotated[User, Depends(require_admin)],
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    db: Session = Depends(get_db),
) -> ApiResponse[FeedbackStatsResponse]:
    data = feedback_service.stats(db, start_date=start_date, end_date=end_date)
    return ApiResponse(data=FeedbackStatsResponse(**data))


@router.get(
    "/corrections", response_model=ApiResponse[FeedbackCorrectionListResponse]
)
def list_corrections(
    admin: Annotated[User, Depends(require_admin)],
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> ApiResponse[FeedbackCorrectionListResponse]:
    items, total = feedback_service.list_corrections(
        db,
        start_date=start_date,
        end_date=end_date,
        page=page,
        page_size=page_size,
    )
    return ApiResponse(
        data=FeedbackCorrectionListResponse(
            items=items, total=total, page=page, page_size=page_size
        )
    )


@router.get("/unanswerable", response_model=ApiResponse[UnanswerableListResponse])
def list_unanswerable(
    admin: Annotated[User, Depends(require_admin)],
    status: UnanswerableStatus | None = Query(default=None),
    keyword: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> ApiResponse[UnanswerableListResponse]:
    rows, total = unanswerable_service.list_items(
        db, status=status, keyword=keyword, page=page, page_size=page_size
    )
    items = [
        unanswerable_payload(item, handler_name, source_name)
        for item, handler_name, source_name in rows
    ]
    return ApiResponse(
        data=UnanswerableListResponse(
            items=items, total=total, page=page, page_size=page_size
        )
    )


@router.put(
    "/unanswerable/{item_id}", response_model=ApiResponse[UnanswerableItemResponse]
)
def handle_unanswerable(
    item_id: int,
    payload: UnanswerableUpdateRequest,
    admin: Annotated[User, Depends(require_admin)],
    db: Session = Depends(get_db),
) -> ApiResponse[UnanswerableItemResponse]:
    item = unanswerable_service.update_item(
        db,
        item_id,
        status=payload.status,
        resolved_source_id=payload.resolved_source_id,
        handler_id=admin.id,
    )
    handler = db.get(User, item.handled_by) if item.handled_by else None
    source = (
        db.get(KnowledgeSource, item.resolved_source_id)
        if item.resolved_source_id
        else None
    )
    return ApiResponse(
        data=unanswerable_payload(
            item,
            handler.username if handler else None,
            source.name if source else None,
        )
    )
