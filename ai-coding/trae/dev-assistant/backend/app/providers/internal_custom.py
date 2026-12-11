import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.core.config import Settings
from app.providers.base import ChatProvider, EmbeddingProvider, LLMProvider


def _extract_path(data: Any, path: str) -> Any:
    """按点分路径从 JSON 对象中取值，例如 'data.content[0].text'。"""
    current: Any = data
    for part in path.split("."):
        if not part:
            continue
        if "[" in part and part.endswith("]"):
            name, idx_str = part[:-1].split("[")
            if name:
                current = current[name]
            current = current[int(idx_str)]
        else:
            current = current[part]
    return current


def _render_template(template: str, messages: list[dict]) -> dict:
    """用简单模板渲染请求体，支持 {messages} 与 {system}/{user} 变量。"""
    rendered = template
    rendered = rendered.replace("{messages}", json.dumps(messages, ensure_ascii=False))
    system = next(
        (m["content"] for m in messages if m.get("role") == "system"), ""
    )
    user = next(
        (m["content"] for m in messages if m.get("role") == "user"), ""
    )
    rendered = rendered.replace("{system}", system).replace("{user}", user)
    return json.loads(rendered)


class InternalCustomChatProvider(ChatProvider):
    """适配内网自定义 HTTP 协议的聊天接口。

    通过以下配置项驱动：
    - internal_chat_url: 接口地址
    - internal_chat_method: HTTP 方法，默认 POST
    - internal_request_template: 请求体 JSON 模板，可用 {messages} / {system} / {user}
    - internal_response_path: 响应体中答案文本的点分路径，如 data.answer
    - internal_stream: 是否流式（SSE 格式），默认 False
    - internal_stream_path: 流式事件中内容字段路径，如 delta.content
    """

    def __init__(self, settings: Settings):
        p = settings.provider
        if not p.internal_chat_url:
            raise ValueError("internal_custom chat provider 必须配置 internal_chat_url")
        self._url = p.internal_chat_url
        self._method = (p.internal_chat_method or "POST").upper()
        self._template = p.internal_request_template or '{"messages": {messages}}'
        self._response_path = p.internal_response_path or "data.content"
        self._stream = p.internal_stream
        self._stream_path = p.internal_stream_path or "delta.content"
        self._headers = {"Content-Type": "application/json", **(p.headers or {})}
        if p.api_key:
            self._headers["Authorization"] = f"Bearer {p.api_key}"
        self._timeout = p.timeout

    async def chat(self, messages: list[dict], **opts) -> str:
        payload = _render_template(self._template, messages)
        async with httpx.AsyncClient(timeout=self._timeout, headers=self._headers) as client:
            response = await client.request(self._method, self._url, json=payload)
            response.raise_for_status()
            data = response.json()
        try:
            return str(_extract_path(data, self._response_path))
        except (KeyError, IndexError, TypeError) as exc:
            raise ValueError(f"内网聊天接口返回格式异常: {data}") from exc

    async def chat_stream(self, messages: list[dict], **opts) -> AsyncIterator[str]:
        payload = _render_template(self._template, messages)
        async with httpx.AsyncClient(timeout=self._timeout, headers=self._headers) as client:
            async with client.stream(self._method, self._url, json=payload) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line:
                        continue
                    if self._stream and line.startswith("data: "):
                        line = line[6:]
                        if line == "[DONE]":
                            break
                    try:
                        data = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    try:
                        chunk = _extract_path(data, self._stream_path)
                    except (KeyError, IndexError, TypeError):
                        continue
                    if chunk:
                        yield str(chunk)


class InternalCustomEmbeddingProvider(EmbeddingProvider):
    """适配内网自定义 HTTP 协议的向量接口。

    配置项：
    - internal_embedding_url: 接口地址
    - internal_embedding_request_template: 请求体模板，可用 {texts}
    - internal_embedding_response_path: 响应中向量数组路径，如 data.embeddings
    """

    def __init__(self, settings: Settings):
        p = settings.provider
        if not p.internal_embedding_url:
            raise ValueError("internal_custom embedding provider 必须配置 internal_embedding_url")
        self._url = p.internal_embedding_url
        self._template = p.internal_embedding_request_template or '{"input": {texts}}'
        self._response_path = p.internal_embedding_response_path or "data.embeddings"
        self._headers = {"Content-Type": "application/json", **(p.headers or {})}
        if p.api_key:
            self._headers["Authorization"] = f"Bearer {p.api_key}"
        self._timeout = p.timeout
        self._dimension = p.embedding_dim

    @property
    def dimension(self) -> int:
        return self._dimension

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        rendered = self._template.replace("{texts}", json.dumps(texts, ensure_ascii=False))
        payload = json.loads(rendered)
        with httpx.Client(timeout=self._timeout, headers=self._headers) as client:
            response = client.post(self._url, json=payload)
            response.raise_for_status()
            data = response.json()
        try:
            vectors = _extract_path(data, self._response_path)
            return [list(map(float, vec)) for vec in vectors]
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ValueError(f"内网向量接口返回格式异常: {data}") from exc


class InternalCustomProvider(LLMProvider):
    """统一内网自定义适配器：chat / embedding / rerank。"""

    def __init__(self, settings: Settings):
        self._chat = InternalCustomChatProvider(settings)
        self._embedding = InternalCustomEmbeddingProvider(settings)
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
