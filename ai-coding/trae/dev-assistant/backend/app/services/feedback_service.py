from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import BusinessException
from app.models.feedback import Feedback
from app.models.message import Message
from app.models.session import ChatSession
from app.models.user import User
from app.schemas.feedback import FeedbackRequest


def upsert_feedback(db: Session, user: User, payload: FeedbackRequest) -> Feedback:
    message = db.get(Message, payload.message_id)
    if message is None:
        raise BusinessException("消息不存在", code=40401, status_code=404)
    session = db.get(ChatSession, message.session_id)
    if session is None or (session.user_id != user.id and user.role != "admin"):
        raise BusinessException("无权限", code=40301, status_code=403)

    feedback = db.execute(
        select(Feedback).where(
            Feedback.message_id == payload.message_id,
            Feedback.user_id == user.id,
        )
    ).scalar_one_or_none()

    if feedback is None:
        feedback = Feedback(
            message_id=payload.message_id,
            user_id=user.id,
            type=payload.type,
            reason=payload.reason,
            text=payload.text,
        )
        db.add(feedback)
    else:
        feedback.type = payload.type
        feedback.reason = payload.reason
        feedback.text = payload.text
    db.commit()
    db.refresh(feedback)
    return feedback
