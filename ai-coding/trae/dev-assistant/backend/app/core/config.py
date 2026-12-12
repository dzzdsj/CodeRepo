import os
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    YamlConfigSettingsSource,
)

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_FILE = BACKEND_DIR / "config.yaml"


class ServerSettings(BaseModel):
    host: str = "0.0.0.0"
    port: int = 8000


class SecuritySettings(BaseModel):
    secret_key: str = "dev-secret-change-me-please-use-32-bytes-at-least-2026"
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 120
    # 联调环境凭证加密密钥，生产环境通过 APP__SECURITY__ENCRYPTION_KEY 注入
    encryption_key: str = "dev-encryption-key-change-me-2026"


class StorageSettings(BaseModel):
    upload_dir: str = "./uploads"
    max_upload_size_mb: int = 50
    allowed_extensions: list[str] = [
        ".md",
        ".markdown",
        ".txt",
        ".pdf",
        ".docx",
        ".xlsx",
        ".json",
        ".yaml",
        ".yml",
    ]


class ParserSettings(BaseModel):
    chunk_size: int = 1000
    chunk_overlap: int = 200


class ProviderSettings(BaseModel):
    embedding_provider: str = "mock"
    embedding_model: str = "mock-embedding"
    embedding_dim: int = 64
    embedding_batch_size: int = 32
    rerank_provider: str = "mock"
    chat_provider: str = "mock"
    chat_model: str = "mock-chat"
    base_url: str | None = None
    api_key: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)
    timeout: float = 60.0
    # 内网自定义协议配置（chat_provider / embedding_provider = internal_custom 时生效）
    internal_chat_url: str | None = None
    internal_chat_method: str = "POST"
    internal_request_template: str | None = None
    internal_response_path: str = "data.content"
    internal_stream: bool = False
    internal_stream_path: str = "delta.content"
    internal_embedding_url: str | None = None
    internal_embedding_request_template: str | None = None
    internal_embedding_response_path: str = "data.embeddings"


class VectorStoreSettings(BaseModel):
    backend: str = "memory"
    chroma_path: str = "./.chroma"
    collection: str = "dev_assistant_chunks"
    # HTTP 模式：设置 chroma_host 后走远程服务，否则用本地 PersistentClient
    chroma_host: str | None = None
    chroma_port: int = Field(default=8001, ge=1, le=65535)
    chroma_ssl: bool = False


class SchedulerSettings(BaseModel):
    enabled: bool = False
    hour: int = Field(default=2, ge=0, le=23)
    minute: int = Field(default=0, ge=0, le=59)
    timezone: str = "Asia/Shanghai"


class RetrievalSettings(BaseModel):
    top_k: int = Field(default=10, ge=1, le=100)
    threshold: float = Field(default=0.3, ge=0.0, le=1.0)
    vector_weight: float = Field(default=0.2, ge=0.0, le=1.0)
    keyword_weight: float = Field(default=0.8, ge=0.0, le=1.0)
    rerank_top_n: int = Field(default=6, ge=1, le=100)
    # 重排分与融合分加权系数：score = 融合分*(1-w) + 重排分*w
    rerank_weight: float = Field(default=0.3, ge=0.0, le=1.0)
    keyword_like_fallback: bool = True
    # 向量/关键词各路候选召回倍数，融合后仍按 top_k 截断
    candidate_multiplier: int = Field(default=3, ge=1, le=10)
    # 查询向量热点缓存，0 表示关闭
    cache_ttl_seconds: int = Field(default=60, ge=0, le=3600)
    cache_max_entries: int = Field(default=512, ge=0, le=10000)


class ChatSettings(BaseModel):
    max_context_tokens: int = Field(default=8000, ge=100, le=100000)
    history_turns: int = Field(default=10, ge=1, le=50)


class ProxySettings(BaseModel):
    timeout: float = Field(default=30.0, ge=1.0, le=120.0)
    max_response_bytes: int = Field(default=10 * 1024 * 1024, ge=1024)
    # 写操作需前端二次确认，默认开启
    require_write_confirm: bool = True


class DatabaseSettings(BaseModel):
    pool_size: int = Field(default=10, ge=1, le=100)
    max_overflow: int = Field(default=20, ge=0, le=100)
    pool_timeout: float = Field(default=30.0, ge=1.0, le=120.0)
    pool_recycle: int = Field(default=1800, ge=60)
    pool_pre_ping: bool = True


class RateLimitSettings(BaseModel):
    enabled: bool = True
    # 问答：用户 60 次/分钟，全局 200 次/分钟
    chat_per_user_per_minute: int = Field(default=60, ge=1, le=10000)
    chat_global_per_minute: int = Field(default=200, ge=1, le=100000)
    # 试调用：用户 30 次/分钟，全局 100 次/分钟
    proxy_per_user_per_minute: int = Field(default=30, ge=1, le=10000)
    proxy_global_per_minute: int = Field(default=100, ge=1, le=100000)


class Settings(BaseSettings):
    name: str = "dev-assistant"
    version: str = "0.1.0"
    environment: str = "development"
    server: ServerSettings = Field(default_factory=ServerSettings)
    database_url: str = "sqlite:///./dev_assistant.db"
    database: DatabaseSettings = Field(default_factory=DatabaseSettings)
    security: SecuritySettings = Field(default_factory=SecuritySettings)
    storage: StorageSettings = Field(default_factory=StorageSettings)
    parser: ParserSettings = Field(default_factory=ParserSettings)
    provider: ProviderSettings = Field(default_factory=ProviderSettings)
    vector_store: VectorStoreSettings = Field(default_factory=VectorStoreSettings)
    scheduler: SchedulerSettings = Field(default_factory=SchedulerSettings)
    retrieval: RetrievalSettings = Field(default_factory=RetrievalSettings)
    chat: ChatSettings = Field(default_factory=ChatSettings)
    proxy: ProxySettings = Field(default_factory=ProxySettings)
    ratelimit: RateLimitSettings = Field(default_factory=RateLimitSettings)
    initial_admin_username: str | None = None
    initial_admin_password: str | None = None

    model_config = SettingsConfigDict(
        env_prefix="APP__",
        env_nested_delimiter="__",
        extra="ignore",
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        config_file = Path(os.getenv("APP_CONFIG_FILE", DEFAULT_CONFIG_FILE))
        yaml_settings = YamlConfigSettingsSource(settings_cls, yaml_file=config_file)
        return (
            init_settings,
            env_settings,
            dotenv_settings,
            yaml_settings,
            file_secret_settings,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
