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
