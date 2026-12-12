from datetime import date, datetime, time

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import BusinessException
from app.models.feedback import Feedback
from app.models.message import Message
from app.models.session import ChatSession
from app.models.user import User
from app.schemas.feedback import FeedbackRequest

FEEDBACK_TYPES = ("up", "down", "correction")


def _date_conditions(start_date: date | None, end_date: date | None) -> list:
    conditions = []
    if start_date is not None:
        conditions.append(Feedback.created_at >= datetime.combine(start_date, time.min))
    if end_date is not None:
        conditions.append(Feedback.created_at <= datetime.combine(end_date, time.max))
    return conditions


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


def stats(
    db: Session, *, start_date: date | None = None, end_date: date | None = None
) -> dict:
    conditions = _date_conditions(start_date, end_date)
    type_rows = db.execute(
        select(Feedback.type, func.count())
        .where(*conditions)
        .group_by(Feedback.type)
    ).all()
    by_type = {feedback_type: 0 for feedback_type in FEEDBACK_TYPES}
    for feedback_type, count in type_rows:
        by_type[feedback_type] = count

    reason_rows = db.execute(
        select(Feedback.reason, func.count())
        .where(*conditions, Feedback.reason.is_not(None), Feedback.reason != "")
        .group_by(Feedback.reason)
        .order_by(func.count().desc())
    ).all()

    return {
        "total": sum(by_type.values()),
        "by_type": by_type,
        "by_reason": [
            {"reason": reason, "count": count} for reason, count in reason_rows
        ],
        "corrections": by_type.get("correction", 0),
    }


def _question_before(db: Session, message: Message) -> str | None:
    return db.execute(
        select(Message.content)
        .where(
            Message.session_id == message.session_id,
            Message.role == "user",
            Message.id < message.id,
        )
        .order_by(Message.id.desc())
        .limit(1)
    ).scalar_one_or_none()


def list_corrections(
    db: Session,
    *,
    start_date: date | None,
    end_date: date | None,
    page: int,
    page_size: int,
) -> tuple[list[dict], int]:
    """纠错反馈明细：带出原问题、答案、纠错原因与补充说明，供知识补充参考。"""
    conditions = [Feedback.type == "correction", *_date_conditions(start_date, end_date)]

    total = db.execute(
        select(func.count()).select_from(Feedback).where(*conditions)
    ).scalar_one()

    rows = db.execute(
        select(Feedback, Message, User.username, ChatSession.title)
        .join(Message, Message.id == Feedback.message_id)
        .join(User, User.id == Feedback.user_id)
        .join(ChatSession, ChatSession.id == Message.session_id)
        .where(*conditions)
        .order_by(Feedback.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    items = [
        {
            "id": feedback.id,
            "message_id": feedback.message_id,
            "question": _question_before(db, message),
            "answer": message.content,
            "reason": feedback.reason,
            "text": feedback.text,
            "username": username,
            "session_title": session_title,
            "needs_improvement": True,
            "created_at": feedback.created_at,
        }
        for feedback, message, username, session_title in rows
    ]
    return items, total
