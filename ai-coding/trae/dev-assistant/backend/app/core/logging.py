"""结构化 JSON 日志：统一输出格式，自动注入 trace id。"""

from __future__ import annotations

import json
import logging
import sys
import time
from typing import Any

from app.core.trace import get_trace_id

_DEFAULT_FIELDS = ("ts", "level", "logger", "msg", "trace_id")


class TraceIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.trace_id = get_trace_id()  # type: ignore[attr-defined]
        return True


class JsonFormatter(logging.Formatter):
    """把日志记录序列化为单行 JSON。"""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created))
            + f".{int(record.msecs):03d}Z",
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "trace_id": getattr(record, "trace_id", "-"),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        # 允许通过 extra 传入的自定义字段透出
        for key, value in record.__dict__.items():
            if key.startswith("_") or key in _DEFAULT_FIELDS:
                continue
            if key in {"args", "exc_info", "exc_text", "stack_info", "funcName",
                       "levelno", "lineno", "module", "msecs", "pathname",
                       "process", "processName", "relativeCreated", "thread",
                       "threadName", "created", "filename", "name", "levelname",
                       "msg", "getMessage"}:
                continue
            if isinstance(value, (str, int, float, bool)) or value is None:
                payload[key] = value
        return json.dumps(payload, ensure_ascii=False, default=str)


def setup_logging(level: int | str = logging.INFO) -> None:
    """配置根 logger：JSON 输出 + trace id 注入。重复调用幂等。"""
    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, "_dev_assistant_json", False):
            return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(TraceIdFilter())
    handler._dev_assistant_json = True  # type: ignore[attr-defined]
    root.addHandler(handler)
    root.setLevel(level)
