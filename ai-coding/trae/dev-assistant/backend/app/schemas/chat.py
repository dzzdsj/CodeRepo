from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.feedback import FeedbackResponse


class SessionCreateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=255)


class SessionResponse(BaseModel):
    id: int
    title: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class SessionListResponse(BaseModel):
    items: list[SessionResponse]
    total: int
    page: int
    page_size: int


class MessageStreamRequest(BaseModel):
    question: str = Field(min_length=1)


class CitationResponse(BaseModel):
    ref_no: int
    chunk_id: int
    title: str | None = None
    path: str | None = None


class MessageResponse(BaseModel):
    id: int
    session_id: int
    role: str
    content: str
    created_at: datetime
    citations: list[CitationResponse] = Field(default_factory=list)
    feedback: FeedbackResponse | None = None

    model_config = {"from_attributes": True}


class MessageListResponse(BaseModel):
    items: list[MessageResponse]
