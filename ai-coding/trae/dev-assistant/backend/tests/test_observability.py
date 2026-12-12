import io
import json
import logging
from collections.abc import Iterator

import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.core.logging import JsonFormatter, TraceIdFilter, setup_logging
from app.core.ratelimit import RateLimitMiddleware, RateLimiter, TokenBucket
from app.core.trace import TraceIdMiddleware, get_trace_id
from app.main import create_app
from app.services.vector_store import reset_vector_stores


@pytest.fixture(autouse=True)
def clean_state():
    reset_vector_stores()
    yield
    reset_vector_stores()
    get_settings.cache_clear()


# ---------------- trace id ----------------

def test_trace_id_passthrough_and_generation():
    app = create_app()
    with TestClient(app) as client:
        # 透传
        resp = client.get("/api/v1/health", headers={"X-Trace-Id": "abc-123"})
        assert resp.headers["X-Trace-Id"] == "abc-123"

        # 未提供时生成
        resp2 = client.get("/api/v1/health")
        generated = resp2.headers["X-Trace-Id"]
        assert generated and generated != "abc-123"
        assert len(generated) == 32  # uuid4 hex


def test_trace_id_available_to_logger_via_contextvar():
    from app.core.trace import set_trace_id

    set_trace_id("trace-xyz")
    try:
        assert get_trace_id() == "trace-xyz"
    finally:
        set_trace_id("-")


# ---------------- JSON logging ----------------

def test_json_formatter_outputs_expected_fields():
    record = logging.LogRecord(
        name="app.demo",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="hello %s",
        args=("world",),
        exc_info=None,
    )
    record.trace_id = "tid-1"  # type: ignore[attr-defined]
    out = JsonFormatter().format(record)
    data = json.loads(out)
    assert data["level"] == "INFO"
    assert data["logger"] == "app.demo"
    assert data["msg"] == "hello world"
    assert data["trace_id"] == "tid-1"
    assert "ts" in data


def test_setup_logging_idempotent_and_attaches_json_handler():
    root = logging.getLogger()
    setup_logging()
    setup_logging()  # 幂等：不重复加 handler

    json_handlers = [
        h for h in root.handlers if isinstance(h.formatter, JsonFormatter)
    ]
    # 无论调用多少次，根 logger 上始终只有一个 JSON handler
    assert len(json_handlers) == 1
    assert any(isinstance(f, TraceIdFilter) for f in json_handlers[0].filters)


def test_trace_id_filter_injects_contextvar():
    from app.core.trace import set_trace_id

    f = TraceIdFilter()
    record = logging.LogRecord("x", logging.INFO, __file__, 1, "m", (), None)
    set_trace_id("ctx-trace")
    try:
        assert f.filter(record)
        assert record.trace_id == "ctx-trace"  # type: ignore[attr-defined]
    finally:
        set_trace_id("-")


# ---------------- token bucket ----------------

def test_token_bucket_consumes_until_empty():
    bucket = TokenBucket(capacity=2, rate_per_minute=0)  # 不补充
    assert bucket.consume() is True
    assert bucket.consume() is True
    assert bucket.consume() is False


def test_token_bucket_refills_over_time(monkeypatch):
    bucket = TokenBucket(capacity=2, rate_per_minute=60)  # 1 token/sec
    assert bucket.consume()
    assert bucket.consume()
    assert not bucket.consume()
    # 推进 1 秒，应补充 1 个 token
    import app.core.ratelimit as rl

    base = bucket.last_refill
    monkeypatch.setattr(rl.time, "monotonic", lambda: base + 1.0)
    assert bucket.consume()


def test_rate_limiter_isolated_keys():
    limiter = RateLimiter()
    # 每个 key 独立桶
    assert limiter.consume("a", 1, 0)
    assert not limiter.consume("a", 1, 0)
    assert limiter.consume("b", 1, 0)


# ---------------- rate limit middleware ----------------

def _make_limited_app(chat_per_user: int = 1) -> FastAPI:
    settings = Settings(
        ratelimit={
            "enabled": True,
            "chat_per_user_per_minute": chat_per_user,
            "chat_global_per_minute": 10000,
            "proxy_per_user_per_minute": 10000,
            "proxy_global_per_minute": 10000,
        }
    )
    inner = FastAPI()

    @inner.get("/api/v1/chat/ok")
    async def ok():
        return {"code": 0, "msg": "ok", "data": None}

    @inner.get("/api/v1/health")
    async def health():
        return {"code": 0, "msg": "ok", "data": None}

    inner.add_middleware(RateLimitMiddleware, settings=settings)
    inner.add_middleware(TraceIdMiddleware)
    return inner


def _token(user_id: str, settings: Settings) -> str:
    return jwt.encode(
        {"sub": user_id, "username": user_id, "role": "user"},
        settings.security.secret_key,
        algorithm=settings.security.algorithm,
    )


def test_rate_limit_returns_42901_after_quota():
    app = _make_limited_app(chat_per_user=1)
    settings = get_settings()
    headers = {"Authorization": f"Bearer {_token('u1', settings)}"}
    with TestClient(app) as client:
        r1 = client.get("/api/v1/chat/ok", headers=headers)
        assert r1.status_code == 200
        r2 = client.get("/api/v1/chat/ok", headers=headers)
        assert r2.status_code == 429
        assert r2.json()["code"] == 42901


def test_rate_limit_isolated_per_user():
    app = _make_limited_app(chat_per_user=1)
    settings = get_settings()
    h1 = {"Authorization": f"Bearer {_token('u1', settings)}"}
    h2 = {"Authorization": f"Bearer {_token('u2', settings)}"}
    with TestClient(app) as client:
        assert client.get("/api/v1/chat/ok", headers=h1).status_code == 200
        # u1 超限，但 u2 不受影响
        assert client.get("/api/v1/chat/ok", headers=h1).status_code == 429
        assert client.get("/api/v1/chat/ok", headers=h2).status_code == 200


def test_rate_limit_skips_non_chat_proxy_routes():
    app = _make_limited_app(chat_per_user=1)
    settings = get_settings()
    headers = {"Authorization": f"Bearer {_token('u1', settings)}"}
    with TestClient(app) as client:
        # health 不受限
        assert client.get("/api/v1/health", headers=headers).status_code == 200
        assert client.get("/api/v1/health", headers=headers).status_code == 200
