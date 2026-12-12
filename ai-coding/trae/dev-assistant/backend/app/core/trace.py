"""请求级 trace id：透传 X-Trace-Id，未提供时生成，并挂到上下文供日志注入。"""

from __future__ import annotations

import uuid
from contextvars import ContextVar

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

TRACE_ID_HEADER = "X-Trace-Id"
_TRACE_ID: ContextVar[str] = ContextVar("trace_id", default="-")


def get_trace_id() -> str:
    return _TRACE_ID.get()


def set_trace_id(trace_id: str) -> None:
    _TRACE_ID.set(trace_id)


class TraceIdMiddleware(BaseHTTPMiddleware):
    """透传或生成 trace id，写入 request.state 与响应头。"""

    async def dispatch(self, request: Request, call_next):  # type: ignore[no-untyped-def]
        trace_id = request.headers.get(TRACE_ID_HEADER) or uuid.uuid4().hex
        token = _TRACE_ID.set(trace_id)
        request.state.trace_id = trace_id
        try:
            response: Response = await call_next(request)
        finally:
            _TRACE_ID.reset(token)
        response.headers[TRACE_ID_HEADER] = trace_id
        return response
