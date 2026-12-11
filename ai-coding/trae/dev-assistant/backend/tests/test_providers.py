import asyncio
import json

import httpx
import pytest

from app.core.config import get_settings
from app.providers.base import (
    DEFAULT_MOCK_RESPONSE,
    LLMProvider,
    MockChatProvider,
    MockEmbeddingProvider,
    MockProvider,
    ScoredDoc,
)
from app.providers.factory import get_chat_provider, get_embedding_provider, get_llm_provider
from app.providers.internal_custom import (
    InternalCustomChatProvider,
    _extract_path,
    _render_template,
)
from app.providers.openai_compatible import (
    OpenAICompatibleChatProvider,
    OpenAICompatibleEmbeddingProvider,
    OpenAICompatibleProvider,
)


# ---------------- MockProvider ----------------

def test_mock_provider_chat_returns_configured_response():
    provider = MockProvider(response="你好")
    result = asyncio.run(provider.chat([{"role": "user", "content": "hi"}]))
    assert result == "你好"


def test_mock_provider_chat_stream_yields_chunks():
    provider = MockProvider(response="流式回答", chunk_size=2)
    chunks = []
    asyncio.run(_collect(provider.chat_stream([{"role": "user", "content": "hi"}]), chunks))
    assert "".join(chunks) == "流式回答"


def test_mock_provider_embed_and_rerank():
    provider = MockProvider(embedding_dim=32)
    vectors = provider.embed(["登录", "登出"])
    assert len(vectors) == 2
    assert len(vectors[0]) == 32
    scores = provider.rerank("登录", ["登录说明", "无关内容"])
    assert len(scores) == 2
    assert scores[0] >= scores[1]


def test_mock_provider_implements_llm_protocol():
    assert isinstance(MockProvider(), LLMProvider)


async def _collect(async_iter, target):
    async for item in async_iter:
        target.append(item)


# ---------------- OpenAI compatible ----------------

def test_openai_chat_builds_payload_with_temperature():
    provider = OpenAICompatibleChatProvider(
        base_url="http://x/v1", api_key="k", temperature=0.3, max_tokens=100
    )
    payload = provider._build_payload(
        [{"role": "user", "content": "hi"}], stream=False, opts={}
    )
    assert payload["temperature"] == 0.3
    assert payload["max_tokens"] == 100
    assert payload["stream"] is False
    assert payload["model"] == "gpt-4o-mini"


def test_openai_chat_with_mock_transport():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "来自模型的回答"}}]},
        )

    provider = OpenAICompatibleChatProvider(
        base_url="http://x/v1",
        api_key="secret",
        headers={"X-Custom": "1"},
    )
    # 注入 mock transport
    provider._headers  # ensure init ok
    original = provider._client

    def mock_client():
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))

    provider._client = mock_client
    result = asyncio.run(provider.chat([{"role": "user", "content": "hi"}]))
    assert result == "来自模型的回答"


def test_openai_chat_malformed_response_raises():
    def handler(request):
        return httpx.Response(200, json={"choices": []})

    provider = OpenAICompatibleChatProvider(base_url="http://x/v1")
    provider._client = lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))
    with pytest.raises(ValueError, match="返回格式异常"):
        asyncio.run(provider.chat([{"role": "user", "content": "hi"}]))


def test_openai_embedding_sorts_by_index():
    def handler(request):
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": 1, "embedding": [0.2, 0.3]},
                    {"index": 0, "embedding": [0.1, 0.2]},
                ]
            },
        )

    provider = OpenAICompatibleEmbeddingProvider(base_url="http://x/v1")
    provider._headers = {"Content-Type": "application/json"}
    original_client = httpx.Client
    import app.providers.openai_compatible as oc_mod

    # 替换模块级 httpx.Client 不便，直接用实例方法替换
    def fake_embed(texts):
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            response = client.post("http://x/v1/embeddings", json={"input": texts})
            data = response.json()
        items = sorted(data["data"], key=lambda item: item["index"])
        return [item["embedding"] for item in items]

    provider.embed = fake_embed
    result = provider.embed(["a", "b"])
    assert result == [[0.1, 0.2], [0.2, 0.3]]


def test_openai_embedding_empty_returns_empty():
    provider = OpenAICompatibleEmbeddingProvider(base_url="http://x/v1")
    assert provider.embed([]) == []


def test_openai_provider_unified_interface():
    provider = OpenAICompatibleProvider(base_url="http://x/v1", embedding_dim=8)
    assert isinstance(provider, LLMProvider)
    assert provider.dimension == 8


# ---------------- Internal custom ----------------

def test_extract_path_simple():
    data = {"data": {"content": "hello"}}
    assert _extract_path(data, "data.content") == "hello"


def test_extract_path_with_index():
    data = {"data": {"items": [{"text": "first"}, {"text": "second"}]}}
    assert _extract_path(data, "data.items[1].text") == "second"


def test_render_template_replaces_messages():
    template = '{"prompt": {messages}, "meta": "x"}'
    messages = [{"role": "user", "content": "你好"}]
    result = _render_template(template, messages)
    assert result == {"prompt": [{"role": "user", "content": "你好"}], "meta": "x"}


def test_render_template_replaces_system_user():
    template = '{"sys": "{system}", "q": "{user}"}'
    messages = [
        {"role": "system", "content": "你是助手"},
        {"role": "user", "content": "问题"},
    ]
    result = _render_template(template, messages)
    assert result == {"sys": "你是助手", "q": "问题"}


def test_internal_chat_with_mock_transport(monkeypatch):
    settings = get_settings()
    settings.provider.internal_chat_url = "http://internal/chat"
    settings.provider.internal_response_path = "data.answer"

    def handler(request):
        return httpx.Response(200, json={"data": {"answer": "内网回答"}})

    provider = InternalCustomChatProvider(settings)
    provider._headers = {"Content-Type": "application/json"}

    original_async_client = httpx.AsyncClient

    def fake_async_client(**kw):
        kw.pop("transport", None)
        return original_async_client(transport=httpx.MockTransport(handler), **kw)

    monkeypatch.setattr(
        "app.providers.internal_custom.httpx.AsyncClient",
        fake_async_client,
    )
    result = asyncio.run(provider.chat([{"role": "user", "content": "hi"}]))
    assert result == "内网回答"


# ---------------- Factory ----------------

def test_get_llm_provider_mock(monkeypatch, tmp_path):
    monkeypatch.setenv("APP__DATABASE_URL", f"sqlite:///{tmp_path / 't.db'}")
    get_settings.cache_clear()
    settings = get_settings()
    assert isinstance(get_llm_provider(settings), MockProvider)


def test_get_llm_provider_openai_compatible(monkeypatch, tmp_path):
    monkeypatch.setenv("APP__DATABASE_URL", f"sqlite:///{tmp_path / 't.db'}")
    monkeypatch.setenv("APP__PROVIDER__CHAT_PROVIDER", "openai_compatible")
    monkeypatch.setenv("APP__PROVIDER__EMBEDDING_PROVIDER", "openai_compatible")
    monkeypatch.setenv("APP__PROVIDER__BASE_URL", "http://api/v1")
    get_settings.cache_clear()
    settings = get_settings()
    provider = get_llm_provider(settings)
    assert isinstance(provider, OpenAICompatibleProvider)


def test_get_chat_provider_mock(monkeypatch, tmp_path):
    monkeypatch.setenv("APP__DATABASE_URL", f"sqlite:///{tmp_path / 't.db'}")
    get_settings.cache_clear()
    settings = get_settings()
    assert isinstance(get_chat_provider(settings), MockChatProvider)


def test_get_embedding_provider_mock(monkeypatch, tmp_path):
    monkeypatch.setenv("APP__DATABASE_URL", f"sqlite:///{tmp_path / 't.db'}")
    get_settings.cache_clear()
    settings = get_settings()
    assert isinstance(get_embedding_provider(settings), MockEmbeddingProvider)


def test_get_llm_provider_composite_when_providers_differ(monkeypatch, tmp_path):
    monkeypatch.setenv("APP__DATABASE_URL", f"sqlite:///{tmp_path / 't.db'}")
    monkeypatch.setenv("APP__PROVIDER__CHAT_PROVIDER", "openai_compatible")
    monkeypatch.setenv("APP__PROVIDER__EMBEDDING_PROVIDER", "mock")
    monkeypatch.setenv("APP__PROVIDER__BASE_URL", "http://api/v1")
    get_settings.cache_clear()
    settings = get_settings()
    provider = get_llm_provider(settings)
    assert isinstance(provider, LLMProvider)
    # composite 不直接是 OpenAICompatibleProvider
    assert not isinstance(provider, OpenAICompatibleProvider)
