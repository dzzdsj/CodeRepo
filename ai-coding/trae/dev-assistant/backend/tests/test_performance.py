import time

import pytest

from app.core.config import get_settings
from app.db.session import get_engine
from app.services import retrieval_service
from app.services.hot_cache import TTLCache, clear_embedding_cache


@pytest.fixture(autouse=True)
def reset_state():
    clear_embedding_cache()
    yield
    clear_embedding_cache()
    get_settings.cache_clear()


def test_engine_is_reused_across_calls():
    assert get_engine() is get_engine()


def test_ttl_cache_expires_and_evicts_lru():
    cache = TTLCache()
    cache.set("a", 1, ttl_seconds=60, max_entries=2)
    cache.set("b", 2, ttl_seconds=60, max_entries=2)
    assert cache.get("a") == 1
    cache.set("c", 3, ttl_seconds=60, max_entries=2)
    assert cache.get("b") is None
    assert cache.get("a") == 1
    assert cache.get("c") == 3

    cache.set("d", 4, ttl_seconds=0, max_entries=2)
    assert cache.get("d") is None

    cache.set("e", 5, ttl_seconds=0.01, max_entries=2)
    time.sleep(0.02)
    assert cache.get("e") is None


def test_query_embedding_is_cached(monkeypatch):
    calls = {"count": 0}

    class FakeEmbedding:
        def embed(self, texts):
            calls["count"] += 1
            return [[0.1, 0.2]]

    monkeypatch.setattr(
        retrieval_service, "get_embedding_provider", lambda settings: FakeEmbedding()
    )
    settings = get_settings()

    first = retrieval_service._embed_query(settings, "热点缓存唯一查询")
    second = retrieval_service._embed_query(settings, "热点缓存唯一查询")

    assert first == second == [0.1, 0.2]
    assert calls["count"] == 1


def test_search_uses_candidate_multiplier(monkeypatch):
    captured: dict[str, int] = {}

    def fake_vector(db, settings, query, top_k, filters=None):
        captured["vector"] = top_k
        return []

    def fake_keyword(db, settings, query, top_k, filters=None):
        captured["keyword"] = top_k
        return []

    monkeypatch.setattr(retrieval_service, "vector_search", fake_vector)
    monkeypatch.setattr(retrieval_service, "keyword_search", fake_keyword)
    monkeypatch.setattr(retrieval_service, "_hydrate", lambda *args, **kwargs: [])

    settings = get_settings()
    retrieval_service.search(None, settings, "调参查询", top_k=10)

    assert captured == {"vector": 30, "keyword": 30}
