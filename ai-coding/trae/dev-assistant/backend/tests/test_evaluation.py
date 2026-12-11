import json

import pytest

from app.core.config import get_settings
from app.services.retrieval_service import RetrievalHit
from app.services.vector_store import reset_vector_stores
from evaluation.runner import (
    CaseResult,
    EvalCase,
    create_eval_session,
    evaluate_dataset,
    load_dataset,
    match_case,
    render_markdown,
    summarize,
)


def _hit(file_name: str, content: str) -> RetrievalHit:
    return RetrievalHit(
        chunk_id=1,
        document_id=1,
        chunk_index=0,
        content=content,
        score=0.9,
        vector_score=0.9,
        keyword_score=0.0,
        source_type="upload",
        source_name=file_name,
        system_name="dev-assistant",
        file_name=file_name,
        file_path=f"/tmp/{file_name}",
    )


@pytest.fixture
def eval_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("APP__DATABASE_URL", f"sqlite:///{tmp_path / 'eval.db'}")
    monkeypatch.setenv("APP__VECTOR_STORE__BACKEND", "memory")
    monkeypatch.setenv("APP__PROVIDER__EMBEDDING_PROVIDER", "mock")
    monkeypatch.setenv("APP__PROVIDER__RERANK_PROVIDER", "mock")
    monkeypatch.setenv("APP__PROVIDER__CHAT_PROVIDER", "mock")
    get_settings.cache_clear()
    settings = get_settings()
    settings.retrieval.threshold = 0.0
    reset_vector_stores()
    try:
        yield settings
    finally:
        reset_vector_stores()
        get_settings.cache_clear()


def _write_corpus(tmp_path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "alpha.md").write_text(
        "# Alpha 模块\n\n## ZEBRA 配置\nZEBRA 参数用于控制 quark 分组，默认值为 42。\n",
        encoding="utf-8",
    )
    (corpus / "beta.md").write_text(
        "# Beta 模块\n\n## ORION 配置\nORION 参数用于控制 nebula 超时，默认值为 99。\n",
        encoding="utf-8",
    )
    dataset = {
        "version": "test",
        "corpus_dir": "corpus",
        "top_k": 5,
        "cases": [
            {
                "id": "t1",
                "question": "ZEBRA 参数的默认值是多少？",
                "expected_files": ["alpha.md"],
                "expected_keywords": ["42"],
            },
            {
                "id": "t2",
                "question": "ORION 参数用于控制什么？",
                "expected_files": ["beta.md"],
            },
            {
                "id": "t3",
                "question": "NEBULA 超时默认值是多少？",
                "expected_files": ["beta.md"],
                "expected_keywords": ["99"],
            },
        ],
    }
    dataset_path = tmp_path / "dataset.json"
    dataset_path.write_text(json.dumps(dataset, ensure_ascii=False), encoding="utf-8")
    return dataset_path


def test_match_case_requires_expected_file_and_keyword():
    case = EvalCase(
        case_id="c1",
        question="默认值",
        expected_files=["alpha.md"],
        expected_keywords=["42"],
    )
    hits = [
        _hit("beta.md", "无关内容"),
        _hit("alpha.md", "默认值为 7"),
        _hit("alpha.md", "默认值为 42"),
    ]

    assert match_case(hits, case) == (3, "alpha.md")
    assert match_case(hits[:2], case) == (None, None)


def test_match_case_without_keywords_matches_file_only():
    case = EvalCase(case_id="c2", question="问题", expected_files=["beta.md"])

    assert match_case([_hit("alpha.md", "x"), _hit("beta.md", "y")], case) == (2, "beta.md")


def test_summarize_computes_hit_rates_mrr_and_citations():
    results = [
        CaseResult("a", "q", ["a.md"], rank=1, citations=2, citation_hits=2),
        CaseResult("b", "q", ["b.md"], rank=2, citations=2, citation_hits=1),
        CaseResult("c", "q", ["c.md"], rank=None),
        CaseResult("d", "q", ["d.md"], rank=4),
    ]

    metrics = summarize(results, 5)

    assert metrics["cases"] == 4
    assert metrics["hit_at_1"] == 0.25
    assert metrics["hit_at_3"] == 0.5
    assert metrics["hit_at_5"] == 0.75
    assert metrics["mrr"] == 0.4375
    assert metrics["citation_precision"] == 0.75
    assert metrics["citation_hit_rate"] == 1.0


def test_summarize_returns_none_citation_metrics_without_citations():
    metrics = summarize([CaseResult("a", "q", ["a.md"], rank=1)], 5)

    assert metrics["citation_precision"] is None
    assert metrics["citation_hit_rate"] is None


def test_load_dataset_rejects_empty_cases(tmp_path):
    path = tmp_path / "empty.json"
    path.write_text(json.dumps({"cases": []}), encoding="utf-8")

    with pytest.raises(ValueError):
        load_dataset(path)


def test_evaluate_dataset_builds_index_and_reports(eval_settings, tmp_path):
    dataset_path = _write_corpus(tmp_path)
    db = create_eval_session(eval_settings)
    try:
        report = evaluate_dataset(
            eval_settings,
            db,
            dataset_path=dataset_path,
            with_citations=False,
        )
    finally:
        db.close()

    assert report["dataset"]["cases"] == 3
    assert report["dataset"]["documents"] == 2
    assert report["parameters"]["with_citations"] is False
    assert report["metrics"]["hit_at_5"] == 1.0
    assert report["metrics"]["citation_precision"] is None
    assert all(case["rank"] is not None for case in report["cases"])


def test_evaluate_dataset_skips_citation_metrics_for_mock_provider(eval_settings, tmp_path):
    dataset_path = _write_corpus(tmp_path)
    db = create_eval_session(eval_settings)
    try:
        report = evaluate_dataset(
            eval_settings,
            db,
            dataset_path=dataset_path,
            with_citations=True,
        )
    finally:
        db.close()

    assert report["parameters"]["with_citations"] is True
    assert report["metrics"]["citation_precision"] is None
    assert report["metrics"]["citation_hit_rate"] is None


def test_render_markdown_contains_metrics_and_baseline_delta(eval_settings, tmp_path):
    dataset_path = _write_corpus(tmp_path)
    db = create_eval_session(eval_settings)
    try:
        report = evaluate_dataset(eval_settings, db, dataset_path=dataset_path)
    finally:
        db.close()

    baseline = json.loads(json.dumps(report))
    baseline["metrics"]["hit_at_1"] = 0.0
    baseline["metrics"]["mrr"] = 0.1

    output = render_markdown(report, baseline)

    assert "# 问答评测报告" in output
    assert "命中率@1" in output
    assert "版本对比（基线 → 当前）" in output
    assert "| 命中率@1 | 0.0000 |" in output
    assert "| MRR | 0.1000 |" in output
    assert "引用准确率 | 跳过" in output
