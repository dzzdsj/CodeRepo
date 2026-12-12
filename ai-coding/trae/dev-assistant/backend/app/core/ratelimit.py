"""令牌桶限流：按用户 + 全局，分别对 chat / proxy 两类接口生效。"""

from __future__ import annotations

import threading
import time
from typing import Callable

import jwt
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.core.config import Settings


class TokenBucket:
    __slots__ = ("capacity", "rate", "tokens", "last_refill")

    def __init__(self, capacity: int, rate_per_minute: float) -> None:
        self.capacity = float(capacity)
        self.rate = rate_per_minute / 60.0
        self.tokens = float(capacity)
        self.last_refill = time.monotonic()

    def consume(self) -> bool:
        now = time.monotonic()
        elapsed = now - self.last_refill
        self.tokens = min(self.capacity, self.tokens + elapsed * self.rate)
        self.last_refill = now
        if self.tokens >= 1.0:
            self.tokens -= 1.0
            return True
        return False


class RateLimiter:
    def __init__(self) -> None:
        self._buckets: dict[str, TokenBucket] = {}
        self._lock = threading.Lock()

    def consume(self, key: str, capacity: int, rate_per_minute: float) -> bool:
        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None:
                bucket = TokenBucket(capacity, rate_per_minute)
                self._buckets[key] = bucket
            return bucket.consume()

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


def _category(path: str) -> str | None:
    if path.startswith("/api/v1/chat"):
        return "chat"
    if path.startswith("/api/v1/proxy"):
        return "proxy"
    return None


def _user_key(request: Request, settings: Settings) -> str:
    auth = request.headers.get("authorization")
    if auth:
        parts = auth.split(None, 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            try:
                payload = jwt.decode(
                    parts[1],
                    settings.security.secret_key,
                    algorithms=[settings.security.algorithm],
                )
                sub = payload.get("sub")
                if sub:
                    return f"user:{sub}"
            except jwt.PyJWTError:
                pass
    client = request.client
    host = client.host if client else "unknown"
    return f"ip:{host}"


def _rate_limited_response() -> JSONResponse:
    return JSONResponse(
        status_code=429,
        content={"code": 42901, "msg": "请求过于频繁，请稍后再试", "data": None},
    )


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, settings: Settings) -> None:  # type: ignore[no-untyped-def]
        super().__init__(app)
        self.settings = settings
        self.limiter = RateLimiter()

    async def dispatch(self, request: Request, call_next: Callable):  # type: ignore[no-untyped-def]
        rl = self.settings.ratelimit
        if not rl.enabled:
            return await call_next(request)

        category = _category(request.url.path)
        if category is None:
            return await call_next(request)

        if category == "chat":
            per_user = rl.chat_per_user_per_minute
            global_limit = rl.chat_global_per_minute
        else:
            per_user = rl.proxy_per_user_per_minute
            global_limit = rl.proxy_global_per_minute

        if not self.limiter.consume(f"{category}:global", global_limit, global_limit):
            return _rate_limited_response()

        user_key = _user_key(request, self.settings)
        if not self.limiter.consume(f"{category}:{user_key}", per_user, per_user):
            return _rate_limited_response()

        response: Response = await call_next(request)
        return response
