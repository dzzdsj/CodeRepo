from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import require_admin
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.user import User
from app.schemas.common import ApiResponse
from app.schemas.stats import StatsAggregateResponse, StatsOverviewResponse
from app.services import stats_service

router = APIRouter(prefix="/stats", tags=["stats"])


@router.get("/overview", response_model=ApiResponse[StatsOverviewResponse])
def stats_overview(
    admin: Annotated[User, Depends(require_admin)],
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[StatsOverviewResponse]:
    """概览指标（管理员），默认最近 7 天截至昨天。"""
    data = stats_service.overview(
        db, settings, start_date=start_date, end_date=end_date
    )
    return ApiResponse(data=StatsOverviewResponse(**data))


@router.post("/aggregate", response_model=ApiResponse[StatsAggregateResponse])
def aggregate_stats(
    admin: Annotated[User, Depends(require_admin)],
    stat_date: date | None = Query(default=None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[StatsAggregateResponse]:
    """手动聚合指定日期（默认昨天）的统计指标，用于回补与对账。"""
    item = stats_service.aggregate_and_store(db, settings, stat_date)
    return ApiResponse(data=StatsAggregateResponse.model_validate(item))
