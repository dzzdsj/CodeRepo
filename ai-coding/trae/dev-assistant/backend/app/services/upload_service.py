import hashlib
import uuid
from pathlib import Path

from fastapi import UploadFile
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import BusinessException
from app.models.document import Document


async def upload_file(
    db: Session,
    file: UploadFile,
    settings: Settings,
    created_by: int | None,
    source_id: int | None = None,
) -> Document:
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in settings.storage.allowed_extensions:
        raise BusinessException("不支持的文件类型", code=41501, status_code=415)

    content = await file.read()
    max_bytes = settings.storage.max_upload_size_mb * 1024 * 1024
    if len(content) > max_bytes:
        raise BusinessException("文件大小超出限制", code=41301, status_code=413)

    content_hash = hashlib.sha256(content).hexdigest()
    stored_name = f"{uuid.uuid4().hex}{suffix}"
    upload_dir = Path(settings.storage.upload_dir)
    upload_dir.mkdir(parents=True, exist_ok=True)
    stored_path = upload_dir / stored_name
    stored_path.write_bytes(content)

    document = Document(
        source_id=source_id,
        file_name=file.filename,
        file_path=str(stored_path),
        file_type=suffix.lstrip("."),
        content_hash=content_hash,
        status="pending",
        chunk_count=0,
    )
    db.add(document)
    db.commit()
    db.refresh(document)
    return document
