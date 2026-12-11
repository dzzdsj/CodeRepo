import hashlib
import math
import re
from abc import ABC, abstractmethod

_TOKEN_RE = re.compile(r"[\w\u4e00-\u9fff]+")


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
