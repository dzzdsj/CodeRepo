from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class EndpointSummary(BaseModel):
    id: int
    document_id: int
    system: str | None = None
    method: str
    path: str
    summary: str | None = None
    score: float = 0.0


class EndpointSearchResponse(BaseModel):
    items: list[EndpointSummary]
    total: int
    page: int
    page_size: int


class EndpointDetailResponse(BaseModel):
    id: int
    document_id: int
    system: str | None = None
    method: str
    path: str
    summary: str | None = None
    description: str | None = None
    parameters: list[dict[str, Any]] = Field(default_factory=list)
    responses: dict[str, Any] = Field(default_factory=dict)
    errors: list[Any] = Field(default_factory=list)
    examples: dict[str, Any] = Field(default_factory=dict)
    file_name: str | None = None
    file_path: str | None = None


class ExampleRequest(BaseModel):
    lang: Literal["curl", "postman", "java", "python"]
    env_id: int | None = None


class ExampleResponse(BaseModel):
    lang: str
    code: str


class CredentialPayload(BaseModel):
    headers: dict[str, str] = Field(default_factory=dict)
    query: dict[str, str] = Field(default_factory=dict)


class EnvironmentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    base_url: str = Field(min_length=1, max_length=512)
    credential: CredentialPayload | None = None
    allow_methods: list[str] = Field(default_factory=lambda: ["GET"])
    status: Literal["active", "inactive"] = "active"


class EnvironmentUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    base_url: str | None = Field(default=None, min_length=1, max_length=512)
    credential: CredentialPayload | None = None
    allow_methods: list[str] | None = None
    status: Literal["active", "inactive"] | None = None


class EnvironmentResponse(BaseModel):
    id: int
    name: str
    base_url: str
    allow_methods: list[str]
    status: str
    credential_configured: bool
    credential_masked: str


class WhitelistCreate(BaseModel):
    domain: str = Field(min_length=1, max_length=255)
    path_pattern: str = Field(default="/", max_length=512)
    methods: list[str] = Field(default_factory=lambda: ["GET"])


class WhitelistUpdate(BaseModel):
    domain: str | None = Field(default=None, min_length=1, max_length=255)
    path_pattern: str | None = Field(default=None, max_length=512)
    methods: list[str] | None = None


class WhitelistResponse(BaseModel):
    id: int
    env_id: int
    domain: str
    path_pattern: str
    methods: list[str]


class InvokeParams(BaseModel):
    path: dict[str, Any] = Field(default_factory=dict)
    query: dict[str, Any] = Field(default_factory=dict)
    headers: dict[str, Any] = Field(default_factory=dict)
    body: Any = None


class InvokeRequest(BaseModel):
    env_id: int
    params: InvokeParams = Field(default_factory=InvokeParams)
    confirm: bool = False


class InvokeResponse(BaseModel):
    status_code: int
    latency_ms: int
    headers: dict[str, str]
    body: str
    content_type: str | None = None
    audit_id: int


class AuditResponse(BaseModel):
    id: int
    user_id: int
    username: str | None = None
    env_id: int
    env_name: str | None = None
    endpoint_id: int | None = None
    method: str
    path: str
    req_param_keys: list[str]
    req_hash: str | None = None
    resp_status: int | None = None
    latency_ms: int | None = None
    created_at: datetime


class AuditListResponse(BaseModel):
    items: list[AuditResponse]
    total: int
    page: int
    page_size: int
