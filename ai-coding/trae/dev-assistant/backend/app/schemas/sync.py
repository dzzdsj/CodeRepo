from datetime import datetime

from pydantic import BaseModel, ConfigDict


class SyncLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source_id: int
    status: str
    success_cnt: int
    fail_cnt: int
    skipped_cnt: int
    error_msg: str | None
    started_at: datetime
    finished_at: datetime
