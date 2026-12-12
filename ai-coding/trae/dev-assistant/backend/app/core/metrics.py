"""轻量指标采集：进程内按路由聚合 QPS / 延迟 / 错误率，供监控服务抓取。"""

from dataclasses import dataclass, field
from threading import Lock


@dataclass
class RouteStats:
    count: int = 0
    errors: int = 0
    duration_sum: float = 0.0


@dataclass
class MetricsRegistry:
    _routes: dict[tuple[str, str, int], RouteStats] = field(default_factory=dict)
    _lock: Lock = field(default_factory=Lock)

    def observe(self, method: str, path: str, status: int, duration: float) -> None:
        key = (method, path, status)
        with self._lock:
            stats = self._routes.setdefault(key, RouteStats())
            stats.count += 1
            stats.duration_sum += max(duration, 0.0)
            if status >= 500:
                stats.errors += 1

    def reset(self) -> None:
        with self._lock:
            self._routes.clear()

    def render(self) -> str:
        """输出 Prometheus text exposition 格式。"""
        with self._lock:
            snapshot = {
                key: RouteStats(value.count, value.errors, value.duration_sum)
                for key, value in self._routes.items()
            }

        # 同一 method+path 的错误数需跨 status 汇总
        errors: dict[tuple[str, str], int] = {}
        for (method, path, _status), stats in snapshot.items():
            errors[(method, path)] = errors.get((method, path), 0) + stats.errors

        lines = [
            "# HELP dev_assistant_up Service liveness, always 1 when scraped.",
            "# TYPE dev_assistant_up gauge",
            "dev_assistant_up 1",
            "# HELP dev_assistant_http_requests_total Total HTTP requests handled.",
            "# TYPE dev_assistant_http_requests_total counter",
        ]
        for (method, path, status), stats in sorted(snapshot.items()):
            lines.append(
                "dev_assistant_http_requests_total"
                f'{{method="{method}",path="{path}",status="{status}"}} {stats.count}'
            )

        lines += [
            "# HELP dev_assistant_http_errors_total Total HTTP responses with status >= 500.",
            "# TYPE dev_assistant_http_errors_total counter",
        ]
        for (method, path), count in sorted(errors.items()):
            lines.append(
                "dev_assistant_http_errors_total"
                f'{{method="{method}",path="{path}"}} {count}'
            )

        lines += [
            "# HELP dev_assistant_http_request_duration_seconds HTTP request latency in seconds.",
            "# TYPE dev_assistant_http_request_duration_seconds summary",
        ]
        for (method, path, status), stats in sorted(snapshot.items()):
            labels = f'method="{method}",path="{path}",status="{status}"'
            lines.append(
                f"dev_assistant_http_request_duration_seconds_sum{{{labels}}} "
                f"{stats.duration_sum:.6f}"
            )
            lines.append(
                f"dev_assistant_http_request_duration_seconds_count{{{labels}}} "
                f"{stats.count}"
            )
        return "\n".join(lines) + "\n"


metrics_registry = MetricsRegistry()
