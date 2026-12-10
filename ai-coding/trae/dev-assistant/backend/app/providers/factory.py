from app.core.config import Settings
from app.providers.base import EmbeddingProvider, MockEmbeddingProvider


def get_embedding_provider(settings: Settings) -> EmbeddingProvider:
    name = settings.provider.embedding_provider.lower()
    if name == "mock":
        return MockEmbeddingProvider(dimension=settings.provider.embedding_dim)
    raise ValueError(f"未支持的 embedding provider: {name}")
