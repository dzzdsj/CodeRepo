from app.core.config import Settings
from app.providers.base import (
    EmbeddingProvider,
    LLMProvider,
    MockEmbeddingProvider,
    MockProvider,
    MockRerankProvider,
    RerankProvider,
)
from app.providers.openai_compatible import (
    OpenAICompatibleEmbeddingProvider,
    OpenAICompatibleProvider,
    build_chat_provider,
    build_embedding_provider,
)


def get_embedding_provider(settings: Settings) -> EmbeddingProvider:
    return build_embedding_provider(settings)


def get_rerank_provider(settings: Settings) -> RerankProvider:
    name = settings.provider.rerank_provider.lower()
    if name == "mock":
        return MockRerankProvider(
            MockEmbeddingProvider(dimension=settings.provider.embedding_dim)
        )
    raise ValueError(f"未支持的 rerank provider: {name}")


def get_chat_provider(settings: Settings):
    return build_chat_provider(settings)


def get_llm_provider(settings: Settings) -> LLMProvider:
    """统一工厂：根据配置返回同时支持 chat / embedding / rerank 的 LLMProvider。"""
    chat_name = settings.provider.chat_provider.lower()
    embedding_name = settings.provider.embedding_provider.lower()

    # 统一 mock
    if chat_name == "mock" and embedding_name == "mock":
        return MockProvider(embedding_dim=settings.provider.embedding_dim)

    # 统一 OpenAI 兼容
    if chat_name == "openai_compatible" and embedding_name == "openai_compatible":
        if not settings.provider.base_url:
            raise ValueError("openai_compatible provider 必须配置 base_url")
        return OpenAICompatibleProvider(
            base_url=settings.provider.base_url,
            api_key=settings.provider.api_key,
            chat_model=settings.provider.chat_model,
            embedding_model=settings.provider.embedding_model,
            headers=settings.provider.headers,
            timeout=settings.provider.timeout,
            embedding_dim=settings.provider.embedding_dim,
        )

    # 统一内网自定义
    if chat_name == "internal_custom" and embedding_name == "internal_custom":
        from app.providers.internal_custom import InternalCustomProvider

        return InternalCustomProvider(settings)

    # 混合：chat 与 embedding 走不同 provider，使用组合适配器
    return _CompositeLLMProvider(settings)


class _CompositeLLMProvider(LLMProvider):
    """当 chat 与 embedding 配置不同 provider 时的组合适配器。"""

    def __init__(self, settings: Settings):
        self._chat = build_chat_provider(settings)
        self._embedding = build_embedding_provider(settings)
        self.dimension = self._embedding.dimension if hasattr(self._embedding, "dimension") else 0

    async def chat(self, messages: list[dict], **opts) -> str:
        return await self._chat.chat(messages, **opts)

    async def chat_stream(self, messages: list[dict], **opts):
        async for chunk in self._chat.chat_stream(messages, **opts):
            yield chunk

    def embed(self, texts: list[str]) -> list[list[float]]:
        return self._embedding.embed(texts)

    def rerank(self, query: str, documents: list[str]) -> list[float]:
        if not documents:
            return []
        query_vector = self._embedding.embed([query])[0]
        document_vectors = self._embedding.embed(documents)
        return [
            max(
                0.0,
                sum(a * b for a, b in zip(query_vector, doc))
                / (
                    (sum(a * a for a in query_vector) ** 0.5)
                    * (sum(b * b for b in doc) ** 0.5)
                    or 1.0
                ),
            )
            for doc in document_vectors
        ]
