from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import BusinessException
from app.models.document import Document
from app.services import indexing_service, ingestion_service, knowledge_source_service
from app.services.vector_store import get_vector_store


@dataclass
class RebuildResult:
    source_id: int
    rebuilt_cnt: int = 0
    skipped_cnt: int = 0
    fail_cnt: int = 0
    error_msg: str | None = None


def rebuild_source_index(db: Session, source_id: int, settings: Settings) -> RebuildResult:
    source = knowledge_source_service.get_source(db, source_id)

    try:
        get_vector_store(settings).delete(where={"source_id": source.id})
    except Exception as exc:
        raise BusinessException(f"向量库不可用: {exc}", code=50002, status_code=500) from exc

    documents = (
        db.execute(
            select(Document)
            .where(Document.source_id == source.id)
            .order_by(Document.id.asc())
        )
        .scalars()
        .all()
    )

    result = RebuildResult(source_id=source.id)
    errors: list[str] = []

    for document in documents:
        if document.status == "disabled":
            result.skipped_cnt += 1
            continue

        file_name = document.file_name
        try:
            ingestion_service.parse_document(db, document.id, settings)
            indexing_service.index_document(db, document.id, settings)
            result.rebuilt_cnt += 1
        except Exception as exc:
            db.rollback()
            result.fail_cnt += 1
            errors.append(f"{file_name}: {exc}")

    result.error_msg = "; ".join(errors)[:2000] if errors else None
    return result
