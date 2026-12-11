"""评测命令入口：uv run python -m evaluation [--top-k 5] [--report 路径] [--baseline 路径]"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

from app.core.config import get_settings
from app.services.vector_store import reset_vector_stores

from evaluation.runner import (
    DEFAULT_DATASET,
    create_eval_session,
    evaluate_dataset,
    render_markdown,
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="evaluation", description="问答检索评测与回归")
    parser.add_argument("--dataset", default=str(DEFAULT_DATASET), help="评测数据集 JSON 路径")
    parser.add_argument("--corpus-dir", default=None, help="语料目录，默认取数据集同级 corpus")
    parser.add_argument("--top-k", type=int, default=None, help="评测 TopK，默认取数据集配置")
    parser.add_argument(
        "--skip-citations", action="store_true", help="跳过引用准确率评测（不跑完整问答）"
    )
    parser.add_argument("--report", default=None, help="把 JSON 报告写入该路径")
    parser.add_argument("--baseline", default=None, help="与该基线 JSON 报告对比")
    parser.add_argument(
        "--min-hit-at-3", type=float, default=None, help="命中率@3 低于该值时退出码为 1"
    )
    parser.add_argument(
        "--min-citation-precision",
        type=float,
        default=None,
        help="引用准确率低于该值时退出码为 1（无引用时不做判定）",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    baseline = None
    if args.baseline:
        baseline = json.loads(Path(args.baseline).read_text(encoding="utf-8"))

    # 评测始终使用临时库与内存向量库，避免污染开发数据；模型与阈值可通过环境变量覆盖
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["APP__DATABASE_URL"] = f"sqlite:///{Path(tmp) / 'evaluation.db'}"
        os.environ.setdefault("APP__VECTOR_STORE__BACKEND", "memory")
        os.environ.setdefault("APP__RETRIEVAL__THRESHOLD", "0")
        get_settings.cache_clear()
        settings = get_settings()
        db = create_eval_session(settings)
        try:
            report = evaluate_dataset(
                settings,
                db,
                dataset_path=args.dataset,
                top_k=args.top_k,
                with_citations=not args.skip_citations,
                corpus_dir=args.corpus_dir,
            )
        finally:
            db.close()
            reset_vector_stores()

    print(render_markdown(report, baseline))

    if args.report:
        report_path = Path(args.report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"\nJSON 报告已写入 {report_path}")

    metrics = report["metrics"]
    exit_code = 0
    if args.min_hit_at_3 is not None and metrics["hit_at_3"] < args.min_hit_at_3:
        print(
            f"命中率@3 {metrics['hit_at_3']:.4f} 低于阈值 {args.min_hit_at_3}",
            file=sys.stderr,
        )
        exit_code = 1
    if args.min_citation_precision is not None:
        precision = metrics["citation_precision"]
        if precision is not None and precision < args.min_citation_precision:
            print(
                f"引用准确率 {precision:.4f} 低于阈值 {args.min_citation_precision}",
                file=sys.stderr,
            )
            exit_code = 1
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
