from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import BusinessException
from app.models.api_endpoint import ApiEndpoint
from app.models.chunk import Chunk
from app.models.document import Document


def list_documents(
    db: Session,
    *,
    source_id: int | None,
    status: str | None,
    page: int,
    page_size: int,
) -> tuple[list[Document], int]:
    stmt = select(Document)
    if source_id is not None:
        stmt = stmt.where(Document.source_id == source_id)
    if status:
        stmt = stmt.where(Document.status == status)

    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    items = db.execute(
        stmt.order_by(Document.id.desc()).offset((page - 1) * page_size).limit(page_size)
    ).scalars().all()
    return items, total


def get_document(db: Session, document_id: int) -> Document:
    document = db.get(Document, document_id)
    if document is None:
        raise BusinessException("文档不存在", code=40401, status_code=404)
    return document


def list_chunks(
    db: Session,
    *,
    document_id: int,
    page: int,
    page_size: int,
) -> tuple[list[Chunk], int]:
    get_document(db, document_id)
    stmt = select(Chunk).where(Chunk.document_id == document_id)
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    items = db.execute(
        stmt.order_by(Chunk.chunk_index.asc()).offset((page - 1) * page_size).limit(page_size)
    ).scalars().all()
    return items, total


def get_chunk(db: Session, chunk_id: int) -> Chunk:
    chunk = db.get(Chunk, chunk_id)
    if chunk is None:
        raise BusinessException("切片不存在", code=40401, status_code=404)
    return chunk


def list_api_endpoints(db: Session, document_id: int) -> tuple[list[ApiEndpoint], int]:
    get_document(db, document_id)
    stmt = select(ApiEndpoint).where(ApiEndpoint.document_id == document_id)
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    items = db.execute(stmt.order_by(ApiEndpoint.id.asc())).scalars().all()
    return items, total
