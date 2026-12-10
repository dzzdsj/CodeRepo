from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import BusinessException
from app.models.chunk import Chunk
from app.models.document import Document
from app.providers.factory import get_embedding_provider
from app.services.vector_store import get_vector_store


def _chunk_metadata(chunk: Chunk) -> dict[str, Any]:
    meta = chunk.meta or {}
    metadata = {
        "source_id": meta.get("source_id"),
        "document_id": chunk.document_id,
        "doc_type": meta.get("doc_type"),
        "system": meta.get("system") or chunk.system_name,
        "file_name": meta.get("file_name"),
        "chunk_index": chunk.chunk_index,
    }
    if meta.get("table_name"):
        metadata["table_name"] = meta["table_name"]
    return metadata


def index_document(db: Session, document_id: int, settings: Settings) -> Document:
    document = db.get(Document, document_id)
    if document is None:
        raise BusinessException("文档不存在", code=40401, status_code=404)

    chunks = (
        db.execute(
            select(Chunk)
            .where(Chunk.document_id == document.id)
            .order_by(Chunk.chunk_index.asc())
        )
        .scalars()
        .all()
    )
    if not chunks:
        raise BusinessException("文档尚未解析，没有可索引的切片", code=40002, status_code=400)

    batch_size = max(settings.provider.embedding_batch_size, 1)

    try:
        provider = get_embedding_provider(settings)
        store = get_vector_store(settings)
        embeddings: list[list[float]] = []
        for start in range(0, len(chunks), batch_size):
            batch = chunks[start : start + batch_size]
            embeddings.extend(provider.embed([chunk.content for chunk in batch]))

        store.delete(where={"document_id": document.id})
        store.upsert(
            ids=[str(chunk.id) for chunk in chunks],
            embeddings=embeddings,
            documents=[chunk.content for chunk in chunks],
            metadatas=[_chunk_metadata(chunk) for chunk in chunks],
        )
    except Exception as exc:
        document.status = "index_failed"
        db.commit()
        raise BusinessException(f"向量入库失败: {exc}", code=50002, status_code=500) from exc

    document.status = "indexed"
    db.commit()
    db.refresh(document)
    return document
