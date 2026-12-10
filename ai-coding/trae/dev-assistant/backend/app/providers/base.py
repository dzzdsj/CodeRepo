import hashlib
import math
import re
from abc import ABC, abstractmethod

_TOKEN_RE = re.compile(r"[\w\u4e00-\u9fff]+")


class EmbeddingProvider(ABC):
    dimension: int

    @abstractmethod
    def embed(self, texts: list[str]) -> list[list[float]]:
        """把文本批量转为向量。"""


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
