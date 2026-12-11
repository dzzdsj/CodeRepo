import json
from collections.abc import AsyncIterator

import httpx

from app.core.config import Settings
from app.providers.base import (
    ChatProvider,
    EmbeddingProvider,
    LLMProvider,
    RerankProvider,
)


class OpenAICompatibleChatProvider(ChatProvider):
    """适配 OpenAI 兼容协议的 /v1/chat/completions 接口。"""

    def __init__(
        self,
        base_url: str,
        api_key: str | None = None,
        model: str = "gpt-4o-mini",
        headers: dict[str, str] | None = None,
        timeout: float = 60.0,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ):
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout = timeout
        self._temperature = temperature
        self._max_tokens = max_tokens
        self._headers = {"Content-Type": "application/json", **(headers or {})}
        if api_key:
            self._headers["Authorization"] = f"Bearer {api_key}"

    def _build_payload(self, messages: list[dict], stream: bool, opts: dict) -> dict:
        payload: dict = {"model": self._model, "messages": messages, "stream": stream}
        if self._temperature is not None:
            payload.setdefault("temperature", self._temperature)
        if self._max_tokens is not None:
            payload.setdefault("max_tokens", self._max_tokens)
        payload.update(opts)
        return payload

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self._timeout, headers=self._headers)

    async def chat(self, messages: list[dict], **opts) -> str:
        payload = self._build_payload(messages, stream=False, opts=opts)
        async with self._client() as client:
            response = await client.post(f"{self._base_url}/chat/completions", json=payload)
            response.raise_for_status()
            data = response.json()
        try:
            return data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ValueError(f"OpenAI 兼容接口返回格式异常: {data}") from exc

    async def chat_stream(self, messages: list[dict], **opts) -> AsyncIterator[str]:
        payload = self._build_payload(messages, stream=True, opts=opts)
        async with self._client() as client:
            async with client.stream(
                "POST", f"{self._base_url}/chat/completions", json=payload
            ) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    payload_text = line[6:]
                    if payload_text == "[DONE]":
                        break
                    try:
                        data = json.loads(payload_text)
                    except json.JSONDecodeError:
                        continue
                    try:
                        delta = data["choices"][0].get("delta", {})
                    except (KeyError, IndexError, TypeError):
                        continue
                    chunk = delta.get("content")
                    if chunk:
                        yield chunk


class OpenAICompatibleEmbeddingProvider(EmbeddingProvider):
    """适配 OpenAI 兼容协议的 /v1/embeddings 接口。"""

    def __init__(
        self,
        base_url: str,
        api_key: str | None = None,
        model: str = "text-embedding-3-small",
        headers: dict[str, str] | None = None,
        timeout: float = 60.0,
        dimension: int | None = None,
    ):
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout = timeout
        self._dimension = dimension
        self._headers = {"Content-Type": "application/json", **(headers or {})}
        if api_key:
            self._headers["Authorization"] = f"Bearer {api_key}"

    @property
    def dimension(self) -> int:
        return self._dimension or 0

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        payload: dict = {"model": self._model, "input": texts}
        if self._dimension:
            payload["dimensions"] = self._dimension
        with httpx.Client(timeout=self._timeout, headers=self._headers) as client:
            response = client.post(f"{self._base_url}/embeddings", json=payload)
            response.raise_for_status()
            data = response.json()
        try:
            items = sorted(data["data"], key=lambda item: item["index"])
            return [item["embedding"] for item in items]
        except (KeyError, TypeError) as exc:
            raise ValueError(f"embeddings 接口返回格式异常: {data}") from exc


class OpenAICompatibleProvider(LLMProvider):
    """统一 OpenAI 兼容适配器：同时提供 chat / embedding / rerank。"""

    def __init__(
        self,
        base_url: str,
        api_key: str | None = None,
        chat_model: str = "gpt-4o-mini",
        embedding_model: str = "text-embedding-3-small",
        headers: dict[str, str] | None = None,
        timeout: float = 60.0,
        embedding_dim: int | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ):
        self._chat = OpenAICompatibleChatProvider(
            base_url=base_url,
            api_key=api_key,
            model=chat_model,
            headers=headers,
            timeout=timeout,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        self._embedding = OpenAICompatibleEmbeddingProvider(
            base_url=base_url,
            api_key=api_key,
            model=embedding_model,
            headers=headers,
            timeout=timeout,
            dimension=embedding_dim,
        )
        self.dimension = self._embedding.dimension

    async def chat(self, messages: list[dict], **opts) -> str:
        return await self._chat.chat(messages, **opts)

    async def chat_stream(self, messages: list[dict], **opts) -> AsyncIterator[str]:
        async for chunk in self._chat.chat_stream(messages, **opts):
            yield chunk

    def embed(self, texts: list[str]) -> list[list[float]]:
        return self._embedding.embed(texts)

    def rerank(self, query: str, documents: list[str]) -> list[float]:
        if not documents:
            return []
        # OpenAI 兼容协议无原生 rerank，使用 embedding 余弦相似度兜底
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


def build_chat_provider(settings: Settings) -> ChatProvider:
    name = settings.provider.chat_provider.lower()
    if name == "mock":
        from app.providers.base import MockChatProvider

        return MockChatProvider()
    if name == "openai_compatible":
        if not settings.provider.base_url:
            raise ValueError("openai_compatible chat provider 必须配置 base_url")
        return OpenAICompatibleChatProvider(
            base_url=settings.provider.base_url,
            api_key=settings.provider.api_key,
            model=settings.provider.chat_model,
            headers=settings.provider.headers,
            timeout=settings.provider.timeout,
        )
    if name == "internal_custom":
        from app.providers.internal_custom import InternalCustomChatProvider

        return InternalCustomChatProvider(settings)
    raise ValueError(f"未支持的 chat provider: {name}")


def build_embedding_provider(settings: Settings) -> EmbeddingProvider:
    name = settings.provider.embedding_provider.lower()
    if name == "mock":
        from app.providers.base import MockEmbeddingProvider

        return MockEmbeddingProvider(dimension=settings.provider.embedding_dim)
    if name == "openai_compatible":
        if not settings.provider.base_url:
            raise ValueError("openai_compatible embedding provider 必须配置 base_url")
        return OpenAICompatibleEmbeddingProvider(
            base_url=settings.provider.base_url,
            api_key=settings.provider.api_key,
            model=settings.provider.embedding_model,
            headers=settings.provider.headers,
            timeout=settings.provider.timeout,
            dimension=settings.provider.embedding_dim,
        )
    raise ValueError(f"未支持的 embedding provider: {name}")
