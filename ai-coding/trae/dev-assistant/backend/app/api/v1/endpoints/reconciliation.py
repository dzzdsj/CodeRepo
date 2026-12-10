from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import require_admin
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.user import User
from app.schemas.common import ApiResponse
from app.schemas.reconciliation import ReconcileResponse
from app.services.vector_reconcile_service import reconcile_vectors

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


@router.post("/reconciliation", response_model=ApiResponse[ReconcileResponse])
def run_reconciliation(
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ReconcileResponse]:
    result = reconcile_vectors(db, settings)
    return ApiResponse(
        data=ReconcileResponse(
            retried_cnt=result.retried_cnt,
            recovered_cnt=result.recovered_cnt,
            fail_cnt=result.fail_cnt,
            orphan_removed=result.orphan_removed,
            error_msg=result.error_msg,
        )
    )
