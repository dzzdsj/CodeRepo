"""进程内 TTL + LRU 热点缓存，用于查询向量等可复用计算结果。"""

from collections import OrderedDict
from threading import Lock
from time import monotonic
from typing import Any


class TTLCache:
    def __init__(self) -> None:
        self._entries: OrderedDict[Any, tuple[float, Any]] = OrderedDict()
        self._lock = Lock()

    def get(self, key: Any) -> Any | None:
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            expires_at, value = entry
            if expires_at <= monotonic():
                self._entries.pop(key, None)
                return None
            self._entries.move_to_end(key)
            return value

    def set(
        self, key: Any, value: Any, *, ttl_seconds: float, max_entries: int
    ) -> None:
        if ttl_seconds <= 0 or max_entries <= 0:
            return
        with self._lock:
            self._entries[key] = (monotonic() + ttl_seconds, value)
            self._entries.move_to_end(key)
            while len(self._entries) > max_entries:
                self._entries.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def __len__(self) -> int:
        return len(self._entries)


_embedding_cache = TTLCache()


def get_cached_embedding(key: tuple) -> Any | None:
    return _embedding_cache.get(key)


def cache_embedding(
    key: tuple, value: Any, *, ttl_seconds: float, max_entries: int
) -> None:
    _embedding_cache.set(
        key, value, ttl_seconds=ttl_seconds, max_entries=max_entries
    )


def clear_embedding_cache() -> None:
    _embedding_cache.clear()
