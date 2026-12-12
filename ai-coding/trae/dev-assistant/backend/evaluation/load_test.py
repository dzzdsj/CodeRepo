"""UAT 冒烟与并发压测脚本。

用法（服务已启动）：
    python -m evaluation.load_test --base-url http://127.0.0.1:8899 \
        --username admin --password admin12345 --concurrency 10 --duration 45
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from pathlib import Path
from typing import Any

import httpx

QUESTIONS = [
    "登录接口返回的 access_token 有效期是多久？",
    "上传接口允许哪些文件扩展名？",
    "混合检索中向量权重和关键词权重默认是多少？",
    "同步任务每天什么时候自动执行？",
    "流式问答接口会下发哪些 SSE 事件？",
]


def percentile(values: list[float], percent: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(percent / 100 * (len(ordered) - 1))))
    return round(ordered[index], 4)


async def login(
    client: httpx.AsyncClient, base_url: str, username: str, password: str
) -> str:
    response = await client.post(
        f"{base_url}/api/v1/auth/login",
        json={"username": username, "password": password},
    )
    response.raise_for_status()
    return response.json()["data"]["access_token"]


async def ask(
    client: httpx.AsyncClient,
    base_url: str,
    headers: dict[str, str],
    question: str,
) -> tuple[float, float]:
    created = await client.post(f"{base_url}/api/v1/chat/sessions", headers=headers)
    created.raise_for_status()
    session_id = created.json()["data"]["id"]

    started = time.perf_counter()
    first_token: float | None = None
    async with client.stream(
        "POST",
        f"{base_url}/api/v1/chat/sessions/{session_id}/messages:stream",
        headers=headers,
        json={"question": question},
    ) as response:
        response.raise_for_status()
        async for line in response.aiter_lines():
            if line.startswith("data:") and first_token is None:
                first_token = time.perf_counter() - started
    total = time.perf_counter() - started
    return first_token if first_token is not None else total, total


async def run_uat(
    client: httpx.AsyncClient, base_url: str, headers: dict[str, str]
) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []

    async def check(name: str, path: str) -> None:
        try:
            response = await client.get(f"{base_url}{path}", headers=headers)
            checks.append(
                {
                    "case": name,
                    "status": "PASS" if response.status_code < 400 else "FAIL",
                    "detail": f"HTTP {response.status_code}",
                }
            )
        except Exception as exc:  # noqa: BLE001
            checks.append({"case": name, "status": "FAIL", "detail": str(exc)})

    checks.append({"case": "健康检查", "status": "PASS", "detail": "服务可访问"})
    await check("指标输出", "/api/v1/metrics")
    await check("统计概览", "/api/v1/stats/overview")
    await check("未命中池", "/api/v1/feedback/unanswerable")
    await check("知识源列表", "/api/v1/knowledge/sources")

    try:
        first_token, total = await ask(
            client, base_url, headers, "登录接口返回的 access_token 有效期是多久？"
        )
        checks.append(
            {
                "case": "SSE 流式问答",
                "status": "PASS",
                "detail": f"首字 {first_token:.3f}s，完整 {total:.3f}s",
            }
        )
    except Exception as exc:  # noqa: BLE001
        checks.append({"case": "SSE 流式问答", "status": "FAIL", "detail": str(exc)})
    return checks


async def run_load(
    client: httpx.AsyncClient,
    base_url: str,
    headers: dict[str, str],
    concurrency: int,
    duration: int,
) -> dict[str, Any]:
    deadline = time.monotonic() + duration
    first_tokens: list[float] = []
    totals: list[float] = []
    errors: list[str] = []
    attempts = 0

    async def worker(worker_id: int) -> None:
        nonlocal attempts
        index = worker_id
        while time.monotonic() < deadline:
            attempts += 1
            try:
                first_token, total = await ask(
                    client, base_url, headers, QUESTIONS[index % len(QUESTIONS)]
                )
                index += 1
                first_tokens.append(first_token)
                totals.append(total)
            except Exception as exc:  # noqa: BLE001
                errors.append(str(exc)[:200])

    started = time.monotonic()
    await asyncio.gather(*(worker(index) for index in range(concurrency)))
    elapsed = time.monotonic() - started
    succeeded = len(totals)

    return {
        "concurrency": concurrency,
        "duration_seconds": round(elapsed, 2),
        "requests": attempts,
        "succeeded": succeeded,
        "failed": len(errors),
        "qps": round(succeeded / elapsed, 2) if elapsed else 0.0,
        "error_rate": round(len(errors) / attempts, 4) if attempts else None,
        "first_token_p50": percentile(first_tokens, 50),
        "first_token_p95": percentile(first_tokens, 95),
        "total_p50": percentile(totals, 50),
        "total_p95": percentile(totals, 95),
        "errors_sample": errors[:3],
    }


async def main_async(args: argparse.Namespace) -> dict[str, Any]:
    base_url = args.base_url.rstrip("/")
    limits = httpx.Limits(max_connections=args.concurrency + 8)
    async with httpx.AsyncClient(
        timeout=args.timeout, limits=limits, follow_redirects=True
    ) as client:
        token = await login(client, base_url, args.username, args.password)
        headers = {"Authorization": f"Bearer {token}"}
        uat = await run_uat(client, base_url, headers)
        load = await run_load(
            client, base_url, headers, args.concurrency, args.duration
        )
    return {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "base_url": base_url,
        "uat": uat,
        "load": load,
    }


def render(report: dict[str, Any]) -> str:
    lines = ["# UAT 与压测结果", "", f"- 目标：{report['base_url']}", ""]
    lines += ["| UAT 用例 | 结果 | 说明 |", "| --- | --- | --- |"]
    for item in report["uat"]:
        lines.append(f"| {item['case']} | {item['status']} | {item['detail']} |")
    load = report["load"]
    lines += [
        "",
        "| 指标 | 数值 |",
        "| --- | --- |",
        f"| 并发 | {load['concurrency']} |",
        f"| QPS | {load['qps']} |",
        f"| 请求数 / 成功 / 失败 | {load['requests']} / {load['succeeded']} / {load['failed']} |",
        f"| 错误率 | {load['error_rate']} |",
        f"| 首字延迟 P50 / P95 (s) | {load['first_token_p50']} / {load['first_token_p95']} |",
        f"| 端到端 P50 / P95 (s) | {load['total_p50']} / {load['total_p95']} |",
    ]
    return "\n".join(lines)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="UAT 冒烟与并发压测")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--username", default="admin")
    parser.add_argument("--password", default="admin12345")
    parser.add_argument("--concurrency", type=int, default=10)
    parser.add_argument("--duration", type=int, default=45)
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--report", default=None, help="JSON 报告输出路径")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    report = asyncio.run(main_async(args))
    print(render(report))
    if args.report:
        path = Path(args.report)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nJSON 报告已写入 {path}")
    failures = [item for item in report["uat"] if item["status"] != "PASS"]
    raise SystemExit(1 if failures else 0)


if __name__ == "__main__":
    main()
