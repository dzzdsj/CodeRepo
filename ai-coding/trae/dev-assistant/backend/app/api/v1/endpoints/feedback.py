from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser
from app.db.session import get_db
from app.schemas.common import ApiResponse
from app.schemas.feedback import FeedbackRequest, FeedbackResponse
from app.services import feedback_service

router = APIRouter(prefix="/feedback", tags=["feedback"])


@router.post("", response_model=ApiResponse[FeedbackResponse])
def submit_feedback(
    payload: FeedbackRequest,
    current_user: CurrentUser,
    db: Session = Depends(get_db),
) -> ApiResponse[FeedbackResponse]:
    feedback = feedback_service.upsert_feedback(db, current_user, payload)
    return ApiResponse(data=FeedbackResponse.model_validate(feedback))
