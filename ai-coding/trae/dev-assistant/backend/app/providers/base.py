import hashlib
import math
import re
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass

_TOKEN_RE = re.compile(r"[\w\u4e00-\u9fff]+")


@dataclass
class ScoredDoc:
    document: str
    score: float


def _cosine(left: list[float], right: list[float]) -> float:
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return dot / (left_norm * right_norm)


class EmbeddingProvider(ABC):
    dimension: int

    @abstractmethod
    def embed(self, texts: list[str]) -> list[list[float]]:
        """把文本批量转为向量。"""


class RerankProvider(ABC):
    @abstractmethod
    def rerank(self, query: str, documents: list[str]) -> list[float]:
        """返回与 documents 对齐的相关性分数，取值 0~1。"""


class ChatMessage(dict):
    """轻量聊天消息：{"role": "system"|"user"|"assistant", "content": str}。"""


class ChatProvider(ABC):
    @abstractmethod
    async def chat(self, messages: list[dict], **opts) -> str:
        """非流式聊天，返回完整文本。"""

    @abstractmethod
    def chat_stream(self, messages: list[dict], **opts) -> AsyncIterator[str]:
        """流式聊天，逐 token/字符 yield 文本片段。"""


class LLMProvider(ChatProvider, EmbeddingProvider, RerankProvider, ABC):
    """统一 LLM 适配接口，覆盖 chat / chat_stream / embedding / rerank。"""

    async def embedding(self, texts: list[str]) -> list[list[float]]:
        return self.embed(texts)

    async def rerank_docs(self, query: str, documents: list[str]) -> list[ScoredDoc]:
        scores = self.rerank(query, documents)
        return [ScoredDoc(document=doc, score=score) for doc, score in zip(documents, scores)]


class MockEmbeddingProvider(EmbeddingProvider):
    """确定性本地向量：字符 2-gram 哈希 + L2 归一化，用于无外部模型时的开发与回归。"""

    def __init__(self, dimension: int = 64):
        self.dimension = dimension

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]

    def _vector(self, text: str) -> list[float]:
        vector = [0.0] * self.dimension
        for token in _TOKEN_RE.findall(text.lower()):
            for index in range(len(token)):
                gram = token[index : index + 2]
                bucket = int(hashlib.md5(gram.encode("utf-8")).hexdigest(), 16) % self.dimension
                vector[bucket] += 1.0
        norm = math.sqrt(sum(value * value for value in vector))
        if norm == 0:
            return vector
        return [value / norm for value in vector]


class MockRerankProvider(RerankProvider):
    """用向量余弦相似度模拟重排，便于无外部 rerank 服务时回归。"""

    def __init__(self, embedder: EmbeddingProvider):
        self._embedder = embedder

    def rerank(self, query: str, documents: list[str]) -> list[float]:
        if not documents:
            return []
        query_vector = self._embedder.embed([query])[0]
        document_vectors = self._embedder.embed(documents)
        return [max(0.0, _cosine(query_vector, vector)) for vector in document_vectors]


DEFAULT_MOCK_RESPONSE = "已根据提供的资料上下文整理出上述信息。如仍有疑问，请补充说明。"


class MockChatProvider(ChatProvider):
    """开发/测试用聊天适配器：返回固定内容，不依赖外部服务。"""

    def __init__(self, response: str | None = None, chunk_size: int = 2):
        self._response = response or DEFAULT_MOCK_RESPONSE
        self._chunk_size = max(1, chunk_size)

    async def chat(self, messages: list[dict], **opts) -> str:
        return self._response

    async def chat_stream(self, messages: list[dict], **opts) -> AsyncIterator[str]:
        text = self._response
        for index in range(0, len(text), self._chunk_size):
            yield text[index : index + self._chunk_size]


class MockProvider(LLMProvider):
    """统一 Mock 适配器：覆盖 chat / chat_stream / embedding / rerank，便于离线开发与回归。"""

    def __init__(
        self,
        response: str | None = None,
        chunk_size: int = 2,
        embedding_dim: int = 64,
    ):
        self.dimension = embedding_dim
        self._embedder = MockEmbeddingProvider(dimension=embedding_dim)
        self._chat = MockChatProvider(response=response, chunk_size=chunk_size)

    async def chat(self, messages: list[dict], **opts) -> str:
        return await self._chat.chat(messages, **opts)

    async def chat_stream(self, messages: list[dict], **opts) -> AsyncIterator[str]:
        async for chunk in self._chat.chat_stream(messages, **opts):
            yield chunk

    def embed(self, texts: list[str]) -> list[list[float]]:
        return self._embedder.embed(texts)

    def rerank(self, query: str, documents: list[str]) -> list[float]:
        if not documents:
            return []
        query_vector = self._embedder.embed([query])[0]
        document_vectors = self._embedder.embed(documents)
        return [max(0.0, _cosine(query_vector, vector)) for vector in document_vectors]
