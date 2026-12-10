from pydantic import BaseModel


class ReconcileResponse(BaseModel):
    retried_cnt: int
    recovered_cnt: int
    fail_cnt: int
    orphan_removed: int
    error_msg: str | None
