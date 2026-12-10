from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import SessionLocal, get_engine
from app.models.chunk import Chunk
from app.models.document import Document
from app.services import indexing_service, ingestion_service
from app.services.vector_store import get_vector_store


@dataclass
class ReconcileResult:
    retried_cnt: int = 0
    recovered_cnt: int = 0
    fail_cnt: int = 0
    orphan_removed: int = 0
    error_msg: str | None = None


def _retry_index_failed(db: Session, settings: Settings, result: ReconcileResult) -> list[str]:
    errors: list[str] = []
    documents = (
        db.execute(
            select(Document)
            .where(Document.status == "index_failed")
            .order_by(Document.id.asc())
        )
        .scalars()
        .all()
    )

    for document in documents:
        file_name = document.file_name
        result.retried_cnt += 1
        try:
            has_chunks = db.execute(
                select(Chunk.id).where(Chunk.document_id == document.id).limit(1)
            ).first()
            if has_chunks is None:
                ingestion_service.parse_document(db, document.id, settings)
            indexing_service.index_document(db, document.id, settings)
            result.recovered_cnt += 1
        except Exception as exc:
            db.rollback()
            result.fail_cnt += 1
            errors.append(f"{file_name}: {exc}")

    return errors


def _clean_orphan_vectors(db: Session, settings: Settings, result: ReconcileResult) -> list[str]:
    errors: list[str] = []
    try:
        store = get_vector_store(settings)
        vector_ids = store.ids()
        if not vector_ids:
            return errors

        numeric_ids: list[int] = []
        orphan_ids: list[str] = []
        for vector_id in vector_ids:
            try:
                numeric_ids.append(int(vector_id))
            except (TypeError, ValueError):
                orphan_ids.append(vector_id)

        if numeric_ids:
            existing_ids = set(
                db.execute(select(Chunk.id).where(Chunk.id.in_(numeric_ids)))
                .scalars()
                .all()
            )
            orphan_ids.extend(
                str(chunk_id) for chunk_id in numeric_ids if chunk_id not in existing_ids
            )

        if orphan_ids:
            store.delete(ids=orphan_ids)
            result.orphan_removed = len(orphan_ids)
    except Exception as exc:
        result.fail_cnt += 1
        errors.append(f"向量库对账失败: {exc}")

    return errors


def reconcile_vectors(db: Session, settings: Settings) -> ReconcileResult:
    result = ReconcileResult()
    errors = _retry_index_failed(db, settings, result)
    errors.extend(_clean_orphan_vectors(db, settings, result))
    result.error_msg = "; ".join(errors)[:2000] if errors else None
    return result


def reconcile_all() -> ReconcileResult:
    settings = get_settings()
    db = SessionLocal(bind=get_engine())
    try:
        return reconcile_vectors(db, settings)
    finally:
        db.close()
