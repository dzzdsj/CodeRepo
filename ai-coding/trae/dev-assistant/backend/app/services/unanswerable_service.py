from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import BusinessException
from app.models.knowledge_source import KnowledgeSource
from app.models.unanswerable import UnanswerablePool
from app.models.user import User

VALID_STATUSES = {"pending", "handling", "resolved"}


def record(
    db: Session, question: str, message_id: int | None = None
) -> UnanswerablePool | None:
    """未命中自动入池；同一消息重复记录时复用既有条目。"""
    normalized = (question or "").strip()
    if not normalized:
        return None
    if message_id is not None:
        existing = db.execute(
            select(UnanswerablePool).where(UnanswerablePool.message_id == message_id)
        ).scalar_one_or_none()
        if existing is not None:
            return existing
    item = UnanswerablePool(question=normalized, message_id=message_id)
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


def get_item(db: Session, item_id: int) -> UnanswerablePool:
    item = db.get(UnanswerablePool, item_id)
    if item is None:
        raise BusinessException("未命中记录不存在", code=40401, status_code=404)
    return item


def list_items(
    db: Session,
    *,
    status: str | None = None,
    keyword: str | None = None,
    page: int,
    page_size: int,
) -> tuple[list[tuple[UnanswerablePool, str | None, str | None]], int]:
    conditions = []
    if status:
        conditions.append(UnanswerablePool.status == status)
    if keyword:
        conditions.append(UnanswerablePool.question.ilike(f"%{keyword}%"))

    stmt = (
        select(UnanswerablePool, User.username, KnowledgeSource.name)
        .outerjoin(User, User.id == UnanswerablePool.handled_by)
        .outerjoin(KnowledgeSource, KnowledgeSource.id == UnanswerablePool.resolved_source_id)
        .where(*conditions)
        .order_by(UnanswerablePool.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    rows = db.execute(stmt).all()

    total = db.execute(
        select(func.count()).select_from(UnanswerablePool).where(*conditions)
    ).scalar_one()
    return [(row[0], row[1], row[2]) for row in rows], total


def update_item(
    db: Session,
    item_id: int,
    *,
    status: str,
    resolved_source_id: int | None,
    handler_id: int,
) -> UnanswerablePool:
    if status not in VALID_STATUSES:
        raise BusinessException(
            f"状态需为 {', '.join(sorted(VALID_STATUSES))}", code=40001, status_code=400
        )
    item = get_item(db, item_id)

    if resolved_source_id is not None:
        source = db.get(KnowledgeSource, resolved_source_id)
        if source is None:
            raise BusinessException("关联知识源不存在", code=40401, status_code=404)

    item.status = status
    if status == "pending":
        item.handled_by = None
        item.handled_at = None
        item.resolved_source_id = None
    else:
        item.handled_by = handler_id
        item.handled_at = datetime.now(UTC)
        item.resolved_source_id = resolved_source_id

    db.commit()
    db.refresh(item)
    return item
