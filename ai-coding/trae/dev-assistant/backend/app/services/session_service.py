from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.errors import BusinessException
from app.models.message import Message
from app.models.session import ChatSession
from app.models.user import User

DEFAULT_SESSION_TITLE = "新会话"
TITLE_MAX_LENGTH = 30


def create_session(db: Session, user_id: int, title: str | None = None) -> ChatSession:
    session = ChatSession(user_id=user_id, title=(title or "").strip() or DEFAULT_SESSION_TITLE)
    db.add(session)
    db.commit()
    db.refresh(session)
    return session


def get_session_for_user(db: Session, session_id: int, user: User) -> ChatSession:
    session = db.get(ChatSession, session_id)
    if session is None:
        raise BusinessException("会话不存在", code=40401, status_code=404)
    if session.user_id != user.id and user.role != "admin":
        raise BusinessException("无权限", code=40301, status_code=403)
    return session


def list_sessions(
    db: Session, user: User, page: int = 1, page_size: int = 20
) -> tuple[list[ChatSession], int]:
    total = db.execute(
        select(func.count()).select_from(ChatSession).where(ChatSession.user_id == user.id)
    ).scalar_one()
    items = (
        db.execute(
            select(ChatSession)
            .where(ChatSession.user_id == user.id)
            .order_by(ChatSession.updated_at.desc(), ChatSession.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    return list(items), total


def delete_session(db: Session, session_id: int, user: User) -> None:
    session = get_session_for_user(db, session_id, user)
    # SQLite 默认不开启外键约束，显式清理消息，保证级联删除语义一致
    db.execute(delete(Message).where(Message.session_id == session.id))
    db.delete(session)
    db.commit()


def generate_title(question: str, max_length: int = TITLE_MAX_LENGTH) -> str:
    text = " ".join(question.split())
    if not text:
        return DEFAULT_SESSION_TITLE
    if len(text) <= max_length:
        return text
    return text[:max_length].rstrip() + "…"


def update_title_from_question(db: Session, session: ChatSession, question: str) -> ChatSession:
    if session.title and session.title != DEFAULT_SESSION_TITLE:
        return session
    session.title = generate_title(question)
    db.commit()
    db.refresh(session)
    return session
