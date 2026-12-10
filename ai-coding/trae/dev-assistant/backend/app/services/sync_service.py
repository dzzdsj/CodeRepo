import hashlib
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import BusinessException
from app.models.document import Document
from app.models.knowledge_source import KnowledgeSource
from app.models.sync_log import SyncLog
from app.services import indexing_service, ingestion_service


def _file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sync_source(db: Session, source_id: int, settings: Settings) -> SyncLog:
    source = db.get(KnowledgeSource, source_id)
    if source is None:
        raise BusinessException("知识源不存在", code=40401, status_code=404)

    started_at = datetime.now(timezone.utc)
    documents = (
        db.execute(
            select(Document)
            .where(Document.source_id == source_id, Document.status != "disabled")
            .order_by(Document.id.asc())
        )
        .scalars()
        .all()
    )

    success_cnt = 0
    fail_cnt = 0
    skipped_cnt = 0
    errors: list[str] = []

    for document in documents:
        file_name = document.file_name
        try:
            path = Path(document.file_path)
            if not path.exists():
                raise FileNotFoundError("源文件不存在")

            digest = _file_digest(path)
            unchanged = digest == document.content_hash

            if unchanged and document.status == "indexed":
                skipped_cnt += 1
                continue

            if unchanged and document.status in {"parsed", "index_failed"}:
                indexing_service.index_document(db, document.id, settings)
                success_cnt += 1
                continue

            document.content_hash = digest
            db.commit()
            ingestion_service.parse_document(db, document.id, settings)
            indexing_service.index_document(db, document.id, settings)
            success_cnt += 1
        except Exception as exc:
            db.rollback()
            fail_cnt += 1
            errors.append(f"{file_name}: {exc}")

    if fail_cnt == 0:
        status = "success"
    elif success_cnt == 0 and skipped_cnt == 0:
        status = "failed"
    else:
        status = "partial"

    log = SyncLog(
        source_id=source_id,
        status=status,
        success_cnt=success_cnt,
        fail_cnt=fail_cnt,
        skipped_cnt=skipped_cnt,
        error_msg="; ".join(errors)[:2000] if errors else None,
        started_at=started_at,
        finished_at=datetime.now(timezone.utc),
    )
    db.add(log)
    db.commit()
    db.refresh(log)
    return log
