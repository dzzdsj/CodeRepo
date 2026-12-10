from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import BusinessException
from app.models.api_endpoint import ApiEndpoint
from app.models.chunk import Chunk
from app.models.document import Document
from app.services import indexing_service, ingestion_service
from app.services.vector_store import get_vector_store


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


def _delete_vectors(settings: Settings, document_id: int) -> None:
    try:
        get_vector_store(settings).delete(where={"document_id": document_id})
    except Exception as exc:
        raise BusinessException(f"向量清理失败: {exc}", code=50002, status_code=500) from exc


def disable_document(db: Session, document_id: int, settings: Settings) -> Document:
    document = get_document(db, document_id)
    if document.status == "disabled":
        return document

    _delete_vectors(settings, document.id)
    document.status = "disabled"
    db.commit()
    db.refresh(document)
    return document


def enable_document(db: Session, document_id: int, settings: Settings) -> Document:
    document = get_document(db, document_id)
    if document.status != "disabled":
        return document

    has_chunks = db.execute(
        select(Chunk.id).where(Chunk.document_id == document.id).limit(1)
    ).first()
    if has_chunks is None:
        ingestion_service.parse_document(db, document.id, settings)
    return indexing_service.index_document(db, document.id, settings)


def delete_document(db: Session, document_id: int, settings: Settings) -> None:
    document = get_document(db, document_id)

    _delete_vectors(settings, document.id)
    db.execute(delete(Chunk).where(Chunk.document_id == document.id))
    db.execute(delete(ApiEndpoint).where(ApiEndpoint.document_id == document.id))
    db.delete(document)
    db.commit()


def list_api_endpoints(db: Session, document_id: int) -> tuple[list[ApiEndpoint], int]:
    get_document(db, document_id)
    stmt = select(ApiEndpoint).where(ApiEndpoint.document_id == document_id)
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    items = db.execute(stmt.order_by(ApiEndpoint.id.asc())).scalars().all()
    return items, total
