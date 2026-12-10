from typing import Any, Literal, Union

from pydantic import BaseModel, Field

SENSITIVE_KEYS = {"token", "password", "secret", "access_key", "secret_key", "api_key"}


class GitHubSourceConfig(BaseModel):
    source_type: Literal["github"] = "github"
    repo_url: str = Field(min_length=1)
    branch: str = "main"
    token: str | None = None
    path_prefix: str | None = None


class GiteeSourceConfig(BaseModel):
    source_type: Literal["gitee"] = "gitee"
    repo_url: str = Field(min_length=1)
    branch: str = "main"
    token: str | None = None
    path_prefix: str | None = None


class DirSourceConfig(BaseModel):
    source_type: Literal["dir"] = "dir"
    local_dir: str = Field(min_length=1)


class UploadSourceConfig(BaseModel):
    source_type: Literal["upload"] = "upload"
    upload_dir: str = "./uploads"


SourceConfig = Union[
    GitHubSourceConfig,
    GiteeSourceConfig,
    DirSourceConfig,
    UploadSourceConfig,
]
SourceConfigField = Field(discriminator="source_type")


class SourceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    source_type: Literal["github", "gitee", "dir", "upload"]
    config: SourceConfig = SourceConfigField
    status: Literal["active", "inactive"] = "active"


class SourceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    config: SourceConfig | None = Field(default=None)
    status: Literal["active", "inactive"] | None = None


class SourceResponse(BaseModel):
    id: int
    name: str
    source_type: str
    config: dict[str, Any]
    status: str
    created_by: int | None


def mask_sensitive(data: Any) -> Any:
    if isinstance(data, dict):
        masked: dict[str, Any] = {}
        for key, value in data.items():
            if key.lower() in SENSITIVE_KEYS and value is not None:
                masked[key] = "***"
            else:
                masked[key] = mask_sensitive(value)
        return masked
    if isinstance(data, list):
        return [mask_sensitive(item) for item in data]
    return data
