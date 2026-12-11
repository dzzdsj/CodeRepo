"""评测核心逻辑：加载数据集、构建隔离索引、计算指标并生成报告。

数据集格式（见 dataset.json）：
    {
      "version": "v1",
      "corpus_dir": "corpus",
      "top_k": 5,
      "cases": [
        {"id": "q01", "question": "...", "expected_files": ["auth.md"],
         "expected_keywords": ["JWT"]}
      ]
    }
命中判定：TopK 中首个「文件名属于 expected_files 且内容包含任一 expected_keywords」的切片。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

import app.models  # noqa: F401  确保所有表注册到 Base.metadata
from app.core.config import Settings
from app.db.base import Base
from app.models.document import Document
from app.models.user import User
from app.services import (
    chat_service,
    ingestion_service,
    indexing_service,
    retrieval_service,
    session_service,
)
from app.services.retrieval_service import RetrievalHit

EVALUATION_DIR = Path(__file__).resolve().parent
DEFAULT_DATASET = EVALUATION_DIR / "dataset.json"

METRIC_LABELS = {
    "hit_at_1": "命中率@1",
    "hit_at_3": "命中率@3",
    "mrr": "MRR",
    "citation_precision": "引用准确率",
    "citation_hit_rate": "引用命中率",
}


@dataclass
class EvalCase:
    case_id: str
    question: str
    expected_files: list[str]
    expected_keywords: list[str] = field(default_factory=list)


@dataclass
class CaseResult:
    case_id: str
    question: str
    expected_files: list[str]
    rank: int | None = None
    matched_file: str | None = None
    top_files: list[str] = field(default_factory=list)
    citations: int = 0
    citation_hits: int = 0


def load_dataset(path: str | Path = DEFAULT_DATASET) -> dict[str, Any]:
    """读取评测数据集，用例为空时直接报错，避免产出无意义报告。"""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    cases = [
        EvalCase(
            case_id=str(item["id"]),
            question=item["question"].strip(),
            expected_files=list(item["expected_files"]),
            expected_keywords=list(item.get("expected_keywords", [])),
        )
        for item in data.get("cases", [])
    ]
    if not cases:
        raise ValueError(f"评测数据集没有用例: {path}")
    return {
        "version": data.get("version", "unknown"),
        "corpus_dir": data.get("corpus_dir", "corpus"),
        "top_k": data.get("top_k"),
        "cases": cases,
    }


def build_index(db: Session, settings: Settings, corpus_dir: Path) -> list[Document]:
    """把语料目录下的 Markdown 逐篇走真实解析与索引链路，保证评测与线上一致。"""
    paths = sorted(corpus_dir.glob("*.md"))
    if not paths:
        raise ValueError(f"语料目录为空: {corpus_dir}")
    documents: list[Document] = []
    for path in paths:
        content = path.read_text(encoding="utf-8")
        document = Document(
            source_id=None,
            file_name=path.name,
            file_path=str(path),
            file_type="md",
            content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(),
            status="uploaded",
            chunk_count=0,
        )
        db.add(document)
        db.commit()
        db.refresh(document)
        ingestion_service.parse_document(db, document.id, settings)
        indexing_service.index_document(db, document.id, settings)
        documents.append(document)
    return documents


def match_case(hits: list[RetrievalHit], case: EvalCase) -> tuple[int | None, str | None]:
    """返回首个命中期望来源的名次（从 1 开始）与文件名，未命中返回 (None, None)。"""
    for rank, hit in enumerate(hits, start=1):
        file_name = hit.file_name or ""
        if file_name not in case.expected_files:
            continue
        if case.expected_keywords and not any(
            keyword in hit.content for keyword in case.expected_keywords
        ):
            continue
        return rank, file_name
    return None, None


def attach_citations(
    db: Session, settings: Settings, cases: list[EvalCase], results: list[CaseResult]
) -> None:
    """逐用例跑完整问答链路，统计答案引用中属于期望来源的比例。"""
    user = User(username="evaluation", password_hash="", role="user", status="active")
    db.add(user)
    db.commit()
    db.refresh(user)

    async def run() -> None:
        for case, result in zip(cases, results):
            chat_session = session_service.create_session(
                db, user.id, title=f"eval-{case.case_id}"
            )
            async for event in chat_service.stream_answer(
                db, settings, chat_session, user, case.question
            ):
                citations = event.get("citations")
                if not isinstance(citations, list):
                    continue
                result.citations = len(citations)
                result.citation_hits = sum(
                    1
                    for citation in citations
                    if (citation.get("title") or "") in case.expected_files
                )

    asyncio.run(run())


def evaluate_dataset(
    settings: Settings,
    db: Session,
    dataset_path: str | Path = DEFAULT_DATASET,
    top_k: int | None = None,
    with_citations: bool = False,
    corpus_dir: str | Path | None = None,
) -> dict[str, Any]:
    """执行一次完整评测并返回可序列化报告。"""
    dataset_path = Path(dataset_path)
    dataset = load_dataset(dataset_path)
    limit = top_k or dataset["top_k"] or settings.retrieval.top_k
    corpus = Path(corpus_dir) if corpus_dir else dataset_path.parent / dataset["corpus_dir"]
    documents = build_index(db, settings, corpus)

    results: list[CaseResult] = []
    for case in dataset["cases"]:
        outcome = retrieval_service.retrieve(db, settings, case.question, top_k=limit)
        hits = [] if outcome.fallback else outcome.hits[:limit]
        rank, matched_file = match_case(hits, case)
        results.append(
            CaseResult(
                case_id=case.case_id,
                question=case.question,
                expected_files=case.expected_files,
                rank=rank,
                matched_file=matched_file,
                top_files=[hit.file_name or "" for hit in hits],
            )
        )

    if with_citations:
        attach_citations(db, settings, dataset["cases"], results)

    return {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "dataset": {
            "path": str(dataset_path),
            "version": dataset["version"],
            "cases": len(results),
            "documents": len(documents),
        },
        "parameters": {
            "top_k": limit,
            "threshold": settings.retrieval.threshold,
            "vector_weight": settings.retrieval.vector_weight,
            "keyword_weight": settings.retrieval.keyword_weight,
            "embedding_provider": settings.provider.embedding_provider,
            "rerank_provider": settings.provider.rerank_provider,
            "chat_provider": settings.provider.chat_provider,
            "with_citations": with_citations,
        },
        "metrics": summarize(results, limit),
        "cases": [asdict(result) for result in results],
    }


def summarize(results: list[CaseResult], top_k: int) -> dict[str, Any]:
    """计算命中率、MRR 与引用指标；无引用时引用指标返回 None（报告中显示为跳过）。"""
    total = len(results)
    if total == 0:
        return {
            "cases": 0,
            "hit_at_1": 0.0,
            "hit_at_3": 0.0,
            f"hit_at_{top_k}": 0.0,
            "mrr": 0.0,
            "citation_precision": None,
            "citation_hit_rate": None,
        }
    hit_at_1 = sum(1 for item in results if item.rank == 1)
    hit_at_3 = sum(1 for item in results if item.rank is not None and item.rank <= 3)
    hit_at_k = sum(1 for item in results if item.rank is not None and item.rank <= top_k)
    mrr = sum(1.0 / item.rank if item.rank else 0.0 for item in results) / total

    cited = [item for item in results if item.citations > 0]
    citation_precision = None
    citation_hit_rate = None
    if cited:
        total_citations = sum(item.citations for item in cited)
        citation_precision = sum(item.citation_hits for item in cited) / total_citations
        citation_hit_rate = sum(1 for item in cited if item.citation_hits > 0) / len(cited)

    return {
        "cases": total,
        "hit_at_1": round(hit_at_1 / total, 4),
        "hit_at_3": round(hit_at_3 / total, 4),
        f"hit_at_{top_k}": round(hit_at_k / total, 4),
        "mrr": round(mrr, 4),
        "citation_precision": (
            round(citation_precision, 4) if citation_precision is not None else None
        ),
        "citation_hit_rate": (
            round(citation_hit_rate, 4) if citation_hit_rate is not None else None
        ),
    }


def _metric_label(key: str, top_k: int) -> str:
    if key == f"hit_at_{top_k}":
        return f"命中率@K({top_k})"
    return METRIC_LABELS.get(key, key)


def _format_metric(value: float | None) -> str:
    if value is None:
        return "跳过"
    return f"{value:.4f}"


def render_markdown(report: dict[str, Any], baseline: dict[str, Any] | None = None) -> str:
    """渲染人读报告：指标表 + 未命中用例 + 可选基线对比。"""
    metrics = report["metrics"]
    params = report["parameters"]
    cases = report["cases"]
    total = max(len(cases), 1)
    top_k = params["top_k"]
    lines = [
        "# 问答评测报告",
        "",
        f"- 生成时间：{report['generated_at']}",
        (
            f"- 数据集：{report['dataset']['path']}（版本 {report['dataset']['version']}，"
            f"{report['dataset']['cases']} 条用例，{report['dataset']['documents']} 篇语料）"
        ),
        (
            f"- 评测参数：top_k={top_k}，threshold={params['threshold']}，"
            f"embedding={params['embedding_provider']}，rerank={params['rerank_provider']}，"
            f"chat={params['chat_provider']}"
        ),
        "",
        "| 指标 | 数值 |",
        "| --- | --- |",
    ]

    hit_at_1 = sum(1 for item in cases if item["rank"] == 1)
    hit_at_3 = sum(1 for item in cases if item["rank"] is not None and item["rank"] <= 3)
    hit_at_k = sum(
        1 for item in cases if item["rank"] is not None and item["rank"] <= top_k
    )
    lines.append(
        f"| 命中率@1 | {metrics['hit_at_1'] * 100:.2f}%（{hit_at_1}/{total}） |"
    )
    lines.append(
        f"| 命中率@3 | {metrics['hit_at_3'] * 100:.2f}%（{hit_at_3}/{total}） |"
    )
    lines.append(
        f"| 命中率@K({top_k}) | {metrics[f'hit_at_{top_k}'] * 100:.2f}%（{hit_at_k}/{total}） |"
    )
    lines.append(f"| MRR | {metrics['mrr']:.4f} |")

    if metrics["citation_precision"] is None:
        if params["with_citations"]:
            reason = "模型未产生引用，建议配置真实 chat_provider 后重跑"
        else:
            reason = "本次使用 --skip-citations 跳过"
        lines.append(f"| 引用准确率 | 跳过（{reason}） |")
        lines.append("| 引用命中率 | 跳过 |")
    else:
        cited = sum(1 for item in cases if item["citations"] > 0)
        lines.append(
            f"| 引用准确率 | {metrics['citation_precision'] * 100:.2f}%"
            f"（{sum(item['citation_hits'] for item in cases)}/"
            f"{sum(item['citations'] for item in cases)} 条引用） |"
        )
        lines.append(
            f"| 引用命中率 | {metrics['citation_hit_rate'] * 100:.2f}%（{cited} 条有引用） |"
        )

    misses = [item for item in cases if item["rank"] != 1]
    if misses:
        lines.extend(
            [
                "",
                "### 未在首位命中的用例",
                "",
                "| 用例 | 问题 | 期望来源 | 实际名次 | Top1 |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        for item in misses:
            rank = "未命中" if item["rank"] is None else str(item["rank"])
            top1 = item["top_files"][0] if item["top_files"] else "-"
            lines.append(
                f"| {item['case_id']} | {item['question']} | "
                f"{'、'.join(item['expected_files'])} | {rank} | {top1} |"
            )

    if baseline is not None:
        lines.extend(
            [
                "",
                "### 版本对比（基线 → 当前）",
                "",
                "| 指标 | 基线 | 当前 | 变化 |",
                "| --- | --- | --- | --- |",
            ]
        )
        baseline_metrics = baseline.get("metrics", {})
        for key, value in metrics.items():
            if key == "cases":
                continue
            previous = baseline_metrics.get(key)
            if value is None or previous is None:
                delta = "跳过"
            else:
                delta = f"{value - previous:+.4f}"
            lines.append(
                f"| {_metric_label(key, top_k)} | {_format_metric(previous)} | "
                f"{_format_metric(value)} | {delta} |"
            )

    return "\n".join(lines)


def create_eval_session(settings: Settings) -> Session:
    """创建评测专用数据库会话（调用方负责使用临时库）。"""
    connect_args = (
        {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
    )
    engine = create_engine(
        settings.database_url, pool_pre_ping=True, connect_args=connect_args
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine)()
