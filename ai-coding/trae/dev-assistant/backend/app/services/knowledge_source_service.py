from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import BusinessException
from app.models.knowledge_source import KnowledgeSource
from app.schemas.knowledge_source import SourceCreate, SourceUpdate


def list_sources(
    db: Session, source_type: str | None = None, status: str | None = None
) -> list[KnowledgeSource]:
    stmt = select(KnowledgeSource)
    if source_type:
        stmt = stmt.where(KnowledgeSource.source_type == source_type)
    if status:
        stmt = stmt.where(KnowledgeSource.status == status)
    stmt = stmt.order_by(KnowledgeSource.id.desc())
    return db.execute(stmt).scalars().all()


def get_source(db: Session, source_id: int) -> KnowledgeSource:
    source = db.get(KnowledgeSource, source_id)
    if source is None:
        raise BusinessException("知识源不存在", code=40401, status_code=404)
    return source


def create_source(db: Session, payload: SourceCreate, created_by: int | None) -> KnowledgeSource:
    existing = db.execute(
        select(KnowledgeSource).where(KnowledgeSource.name == payload.name)
    ).scalar_one_or_none()
    if existing is not None:
        raise BusinessException("知识源名称已存在", code=40901, status_code=409)

    source = KnowledgeSource(
        name=payload.name,
        source_type=payload.source_type,
        config=payload.config.model_dump(),
        status=payload.status,
        created_by=created_by,
    )
    db.add(source)
    db.commit()
    db.refresh(source)
    return source


def update_source(
    db: Session, source_id: int, payload: SourceUpdate
) -> KnowledgeSource:
    source = get_source(db, source_id)
    update_data = payload.model_dump(exclude_unset=True)
    if "name" in update_data:
        duplicate = db.execute(
            select(KnowledgeSource).where(
                KnowledgeSource.name == update_data["name"],
                KnowledgeSource.id != source_id,
            )
        ).scalar_one_or_none()
        if duplicate is not None:
            raise BusinessException("知识源名称已存在", code=40901, status_code=409)
    if "config" in update_data and update_data["config"] is not None:
        update_data["config"] = payload.config.model_dump()
    for field, value in update_data.items():
        setattr(source, field, value)
    db.commit()
    db.refresh(source)
    return source


def delete_source(db: Session, source_id: int) -> None:
    source = get_source(db, source_id)
    db.delete(source)
    db.commit()
