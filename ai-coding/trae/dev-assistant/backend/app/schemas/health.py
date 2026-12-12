from typing import Literal

from pydantic import BaseModel


class HealthData(BaseModel):
    status: Literal["ok"] = "ok"
    service: str
    version: str


class ChromaHealthData(BaseModel):
    status: Literal["ok", "error"]
    backend: str
    mode: str | None = None
    collection: str
    detail: str | None = None
