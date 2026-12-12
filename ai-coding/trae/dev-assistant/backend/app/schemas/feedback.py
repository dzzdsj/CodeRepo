from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class FeedbackRequest(BaseModel):
    message_id: int
    type: Literal["up", "down", "correction"]
    reason: str | None = Field(default=None, max_length=64)
    text: str | None = None


class FeedbackResponse(BaseModel):
    id: int
    message_id: int
    type: str
    reason: str | None
    text: str | None
    created_at: datetime

    model_config = {"from_attributes": True}


UnanswerableStatus = Literal["pending", "handling", "resolved"]


class UnanswerableUpdateRequest(BaseModel):
    status: UnanswerableStatus
    resolved_source_id: int | None = None


class UnanswerableItemResponse(BaseModel):
    id: int
    question: str
    message_id: int | None
    status: str
    handled_by: int | None
    handled_by_name: str | None
    resolved_source_id: int | None
    resolved_source_name: str | None
    handled_at: datetime | None
    created_at: datetime


class UnanswerableListResponse(BaseModel):
    items: list[UnanswerableItemResponse]
    total: int
    page: int
    page_size: int


class FeedbackReasonStat(BaseModel):
    reason: str
    count: int


class FeedbackStatsResponse(BaseModel):
    total: int
    by_type: dict[str, int]
    by_reason: list[FeedbackReasonStat]
    corrections: int


class FeedbackCorrectionItem(BaseModel):
    id: int
    message_id: int
    question: str | None
    answer: str
    reason: str | None
    text: str | None
    username: str | None
    session_title: str | None
    needs_improvement: bool
    created_at: datetime


class FeedbackCorrectionListResponse(BaseModel):
    items: list[FeedbackCorrectionItem]
    total: int
    page: int
    page_size: int
