from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import require_admin
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.user import User
from app.schemas.common import ApiResponse
from app.schemas.sync import SyncLogResponse
from app.services.sync_service import sync_source

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


@router.post("/sources/{source_id}/sync", response_model=ApiResponse[SyncLogResponse])
def trigger_sync(
    source_id: int,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[SyncLogResponse]:
    log = sync_source(db, source_id, settings)
    return ApiResponse(data=SyncLogResponse.model_validate(log))
