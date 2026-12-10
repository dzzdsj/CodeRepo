from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class DocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source_id: int | None
    file_name: str
    file_path: str
    file_type: str
    content_hash: str
    status: str
    chunk_count: int
    created_at: datetime
    updated_at: datetime


class ChunkResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    document_id: int
    chunk_index: int
    content: str
    source_type: str | None
    source_name: str | None
    system_name: str | None
    metadata: dict[str, Any]
    hit_count: int
    created_at: datetime
    updated_at: datetime


class DocumentListResponse(BaseModel):
    items: list[DocumentResponse]
    total: int
    page: int
    page_size: int


class ChunkListResponse(BaseModel):
    items: list[ChunkResponse]
    total: int
    page: int
    page_size: int


class ApiEndpointResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    document_id: int
    system: str | None
    method: str
    path: str
    summary: str | None
    description: str | None
    parameters: list[Any]
    responses: dict[str, Any]
    errors: list[Any]
    examples: dict[str, Any]


class ApiEndpointListResponse(BaseModel):
    items: list[ApiEndpointResponse]
    total: int


class RebuildResponse(BaseModel):
    source_id: int
    rebuilt_cnt: int
    skipped_cnt: int
    fail_cnt: int
    error_msg: str | None
