from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import require_admin
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.sync_log import SyncLog
from app.models.user import User
from app.schemas.common import ApiResponse
from app.schemas.sync import SyncLogResponse
from app.services import knowledge_source_service
from app.services.sync_service import sync_source

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


@router.get(
    "/sources/{source_id}/sync-logs",
    response_model=ApiResponse[list[SyncLogResponse]],
)
def list_sync_logs(
    source_id: int,
    limit: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> ApiResponse[list[SyncLogResponse]]:
    knowledge_source_service.get_source(db, source_id)
    logs = (
        db.execute(
            select(SyncLog)
            .where(SyncLog.source_id == source_id)
            .order_by(SyncLog.id.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    return ApiResponse(data=[SyncLogResponse.model_validate(log) for log in logs])


@router.post("/sources/{source_id}/sync", response_model=ApiResponse[SyncLogResponse])
def trigger_sync(
    source_id: int,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[SyncLogResponse]:
    log = sync_source(db, source_id, settings)
    return ApiResponse(data=SyncLogResponse.model_validate(log))
