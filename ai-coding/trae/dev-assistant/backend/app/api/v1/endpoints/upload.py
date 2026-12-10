from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy.orm import Session

from app.api.deps import require_admin
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.user import User
from app.schemas.common import ApiResponse
from app.schemas.document import DocumentResponse
from app.services import knowledge_source_service
from app.services.upload_service import upload_file

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


@router.post("/upload", response_model=ApiResponse[DocumentResponse], status_code=201)
async def upload_document(
    file: UploadFile = File(...),
    source_id: int | None = Form(default=None),
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[DocumentResponse]:
    if source_id is not None:
        knowledge_source_service.get_source(db, source_id)
    document = await upload_file(db, file, settings, current_user.id, source_id=source_id)
    return ApiResponse(data=DocumentResponse.model_validate(document))
