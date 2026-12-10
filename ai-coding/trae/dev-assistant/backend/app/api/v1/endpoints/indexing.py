from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import require_admin
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.user import User
from app.schemas.common import ApiResponse
from app.schemas.document import DocumentResponse
from app.services.indexing_service import index_document

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


@router.post("/documents/{document_id}/index", response_model=ApiResponse[DocumentResponse])
def index_document_endpoint(
    document_id: int,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[DocumentResponse]:
    document = index_document(db, document_id, settings)
    return ApiResponse(data=DocumentResponse.model_validate(document))
