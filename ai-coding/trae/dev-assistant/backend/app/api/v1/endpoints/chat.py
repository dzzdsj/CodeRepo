import json

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.feedback import Feedback
from app.models.message import Message
from app.schemas.chat import (
    CitationResponse,
    MessageListResponse,
    MessageResponse,
    MessageStreamRequest,
    SessionCreateRequest,
    SessionListResponse,
    SessionResponse,
)
from app.schemas.common import ApiResponse
from app.schemas.feedback import FeedbackResponse
from app.services import chat_service, session_service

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


@router.get("/sessions/{session_id}/messages", response_model=ApiResponse[MessageListResponse])
def list_messages(
    session_id: int,
    current_user: CurrentUser,
    db: Session = Depends(get_db),
) -> ApiResponse[MessageListResponse]:
    session_service.get_session_for_user(db, session_id, current_user)
    items = (
        db.execute(
            select(Message)
            .where(Message.session_id == session_id)
            .order_by(Message.created_at.asc(), Message.id.asc())
        )
        .scalars()
        .all()
    )
    message_ids = [item.id for item in items]
    citation_map = chat_service.load_message_citations(db, message_ids)
    feedback_map: dict[int, Feedback] = {}
    if message_ids:
        rows = (
            db.execute(
                select(Feedback).where(
                    Feedback.user_id == current_user.id,
                    Feedback.message_id.in_(message_ids),
                )
            )
            .scalars()
            .all()
        )
        feedback_map = {row.message_id: row for row in rows}
    return ApiResponse(
        data=MessageListResponse(
            items=[
                MessageResponse(
                    id=item.id,
                    session_id=item.session_id,
                    role=item.role,
                    content=item.content,
                    created_at=item.created_at,
                    citations=[
                        CitationResponse(**citation)
                        for citation in citation_map.get(item.id, [])
                    ],
                    feedback=(
                        FeedbackResponse.model_validate(feedback_map[item.id])
                        if item.id in feedback_map
                        else None
                    ),
                )
                for item in items
            ]
        )
    )


@router.post("/sessions/{session_id}/messages:stream")
async def stream_messages(
    session_id: int,
    payload: MessageStreamRequest,
    current_user: CurrentUser,
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    chat_session = session_service.get_session_for_user(db, session_id, current_user)

    async def event_generator():
        try:
            async for event in chat_service.stream_answer(
                db, settings, chat_session, current_user, payload.question
            ):
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        except Exception as exc:
            yield f"data: {json.dumps({'error': str(exc)}, ensure_ascii=False)}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@router.post("/messages/{message_id}:retry")
async def retry_message(
    message_id: int,
    current_user: CurrentUser,
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    message = chat_service.get_retry_message(db, message_id, current_user)
    chat_session = session_service.get_session_for_user(db, message.session_id, current_user)

    async def event_generator():
        try:
            async for event in chat_service.retry_answer(db, settings, chat_session, message):
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        except Exception as exc:
            yield f"data: {json.dumps({'error': str(exc)}, ensure_ascii=False)}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")

