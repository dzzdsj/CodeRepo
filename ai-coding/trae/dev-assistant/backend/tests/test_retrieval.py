from collections.abc import Iterator

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.db.base import Base
from app.db.session import get_engine
from app.models.chunk import Chunk
from app.models.document import Document
from app.services import indexing_service, retrieval_service
from app.services.vector_store import reset_vector_stores


@pytest.fixture(autouse=True)
def clean_vector_store() -> Iterator[None]:
    reset_vector_stores()
    yield
    reset_vector_stores()
    get_settings.cache_clear()


@pytest.fixture
def settings(tmp_path, monkeypatch):
    monkeypatch.setenv("APP__DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("APP__VECTOR_STORE__BACKEND", "memory")
    get_settings.cache_clear()
    return get_settings()


@pytest.fixture
def db_session(settings) -> Iterator[Session]:
    engine = get_engine()
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()


def add_indexed_document(
    session: Session,
    settings,
    file_name: str,
    chunks: list[str],
    system: str = "dev-assistant",
    doc_type: str = "md",
    status: str = "indexed",
) -> Document:
    document = Document(
        source_id=None,
        file_name=file_name,
        file_path=f"/tmp/{file_name}",
        file_type="md",
        content_hash=f"hash-{file_name}",
        status="parsed",
        chunk_count=len(chunks),
    )
    session.add(document)
    session.commit()
    session.refresh(document)
    for index, content in enumerate(chunks):
        session.add(
            Chunk(
                document_id=document.id,
                chunk_index=index,
                content=content,
                source_type="upload",
                source_name=file_name,
                system_name=system,
                meta={
                    "document_id": document.id,
                    "doc_type": doc_type,
                    "system": system,
                    "file_name": file_name,
                },
            )
        )
    session.commit()
    indexing_service.index_document(session, document.id, settings)
    if status == "disabled":
        document.status = "disabled"
        session.commit()
    return document


def test_search_returns_fused_topk(db_session, settings):
    add_indexed_document(db_session, settings, "auth.md", ["用户登录接口使用 JWT 鉴权", "登录失败返回 401"])
    add_indexed_document(db_session, settings, "order.md", ["订单创建接口参数说明"])

    hits = retrieval_service.search(db_session, settings, "登录接口怎么调用")

    assert hits
    assert len(hits) <= settings.retrieval.top_k
    assert "登录" in hits[0].content
    assert hits[0].score > 0


def test_fusion_dedupes_and_applies_weights(db_session, settings, monkeypatch):
    add_indexed_document(db_session, settings, "a.md", ["切片一", "切片二"])
    chunk_ids = [
        chunk.id
        for chunk in db_session.execute(select(Chunk).order_by(Chunk.id)).scalars().all()
    ]
    first, second = chunk_ids[0], chunk_ids[1]

    monkeypatch.setattr(retrieval_service, "vector_search", lambda *args, **kwargs: [(first, 0.8)])
    monkeypatch.setattr(
        retrieval_service, "keyword_search", lambda *args, **kwargs: [(first, 0.5), (second, 1.0)]
    )

    hits = retrieval_service.search(db_session, settings, "任意问题", top_k=5)

    scores = {hit.chunk_id: hit.score for hit in hits}
    weights = settings.retrieval
    assert len(hits) == 2
    assert scores[first] == pytest.approx(
        weights.vector_weight * 0.8 + weights.keyword_weight * 0.5
    )
    assert scores[second] == pytest.approx(weights.keyword_weight * 1.0)


def test_combined_score_uses_configured_weights(settings):
    weights = settings.retrieval
    assert retrieval_service.combine_score(1.0, 0.0, settings) == pytest.approx(
        weights.vector_weight
    )
    assert retrieval_service.combine_score(0.0, 1.0, settings) == pytest.approx(
        weights.keyword_weight
    )


def test_weights_overridable_by_env(tmp_path, monkeypatch):
    monkeypatch.setenv("APP__DATABASE_URL", f"sqlite:///{tmp_path / 'other.db'}")
    monkeypatch.setenv("APP__RETRIEVAL__VECTOR_WEIGHT", "0.2")
    monkeypatch.setenv("APP__RETRIEVAL__KEYWORD_WEIGHT", "0.8")
    get_settings.cache_clear()

    settings = get_settings()
    assert settings.retrieval.vector_weight == pytest.approx(0.2)
    assert settings.retrieval.keyword_weight == pytest.approx(0.8)


def test_disabled_document_not_retrieved(db_session, settings):
    disabled = add_indexed_document(
        db_session, settings, "disabled.md", ["停用文档唯一关键词 Zebra"], status="disabled"
    )
    add_indexed_document(db_session, settings, "active.md", ["正常文档内容"])

    hits = retrieval_service.search(db_session, settings, "Zebra")

    assert all(hit.document_id != disabled.id for hit in hits)
    assert all("Zebra" not in hit.content for hit in hits)


def test_keyword_fallback_matches_literal_term(db_session, settings):
    add_indexed_document(db_session, settings, "api.md", ["接口调用示例使用 api_key 鉴权"])

    hits = retrieval_service.search(db_session, settings, "api_key")

    assert hits
    assert hits[0].keyword_score > 0


def test_filters_by_system(db_session, settings):
    add_indexed_document(db_session, settings, "pay.md", ["支付回调说明"], system="pay")
    add_indexed_document(db_session, settings, "order.md", ["支付回调说明"], system="order")

    hits = retrieval_service.search(db_session, settings, "支付回调", filters={"system": "pay"})

    assert hits
    assert all(hit.system_name == "pay" for hit in hits)


def test_empty_query_returns_empty(db_session, settings):
    assert retrieval_service.search(db_session, settings, "   ") == []


def test_top_k_limits_results(db_session, settings):
    add_indexed_document(
        db_session,
        settings,
        "multi.md",
        [f"登录接口说明第 {index} 段" for index in range(1, 6)],
    )

    hits = retrieval_service.search(db_session, settings, "登录接口", top_k=2)

    assert len(hits) == 2


def test_rerank_reorders_by_relevance(db_session, settings):
    add_indexed_document(
        db_session,
        settings,
        "mixed.md",
        ["用户登录接口使用 JWT 鉴权", "订单创建接口参数说明"],
    )
    hits = retrieval_service.search(db_session, settings, "订单创建接口")

    assert hits
    reranked = retrieval_service.rerank(settings, "订单创建接口", hits)

    assert "订单" in reranked[0].content
    assert reranked[0].rerank_score is not None


def test_retrieve_returns_answer_above_threshold(db_session, settings):
    add_indexed_document(db_session, settings, "auth.md", ["用户登录接口使用 JWT 鉴权"])
    settings.retrieval.threshold = 0.0

    outcome = retrieval_service.retrieve(db_session, settings, "登录接口")

    assert outcome.fallback is False
    assert outcome.hits


def test_retrieve_falls_back_below_threshold(db_session, settings):
    add_indexed_document(db_session, settings, "pay.md", ["支付回调需要验签"])
    settings.retrieval.threshold = 1.0

    outcome = retrieval_service.retrieve(db_session, settings, "支付回调")

    assert outcome.fallback is True
    assert outcome.hits == []
    assert outcome.message
    assert outcome.related


def test_recommend_similar_returns_keyword_top5(db_session, settings):
    add_indexed_document(
        db_session,
        settings,
        "pay.md",
        [f"支付回调说明第 {index} 段" for index in range(6)],
    )

    related = retrieval_service.recommend_similar(db_session, settings, "支付回调")

    assert len(related) == 5


def test_retrieve_empty_fallback_when_no_related(db_session, settings):
    settings.retrieval.threshold = 1.0

    outcome = retrieval_service.retrieve(db_session, settings, "完全不存在的问题xyz")

    assert outcome.fallback is True
    assert outcome.related == []
    assert outcome.message == retrieval_service.EMPTY_FALLBACK_MESSAGE
