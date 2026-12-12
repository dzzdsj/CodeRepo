from datetime import date, datetime

from pydantic import BaseModel


class StatsAggregateResponse(BaseModel):
    stat_date: date
    qa_count: int
    active_users: int
    satisfaction: float | None
    unanswerable_cnt: int
    invoke_count: int
    invoke_success_rate: float | None
    created_at: datetime

    model_config = {"from_attributes": True}


class StatsTotals(BaseModel):
    qa_count: int
    active_users: int
    satisfaction: float | None
    unanswerable_cnt: int
    invoke_count: int
    invoke_success_rate: float | None


class StatsTrendPoint(BaseModel):
    stat_date: date
    qa_count: int
    active_users: int
    unanswerable_cnt: int
    invoke_count: int
    satisfaction: float | None


class StatsTopQuestion(BaseModel):
    question: str
    count: int


class StatsFailedEndpoint(BaseModel):
    method: str
    path: str
    count: int
    last_status: int | None


class StatsOverviewResponse(BaseModel):
    start_date: date
    end_date: date
    totals: StatsTotals
    trend: list[StatsTrendPoint]
    unanswerable_top: list[StatsTopQuestion]
    failed_endpoints: list[StatsFailedEndpoint]
