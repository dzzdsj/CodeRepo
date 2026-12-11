import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.chunk import Chunk
from app.models.document import Document
from app.providers.factory import get_embedding_provider
from app.services.vector_store import get_vector_store

_KEYWORD_PART_RE = re.compile(r"[a-z0-9_]+|[\u4e00-\u9fff]+")
_LIKE_CANDIDATE_LIMIT = 1000


@dataclass
class RetrievalHit:
    chunk_id: int
    document_id: int
    chunk_index: int
    content: str
    score: float
    vector_score: float
    keyword_score: float
    source_type: str | None
    source_name: str | None
    system_name: str | None
    file_name: str | None
    file_path: str | None
    metadata: dict[str, Any] = field(default_factory=dict)


def tokenize_keyword_query(query: str) -> list[str]:
    """把查询拆成英文单词与中文 2-gram，用于无全文索引时的 LIKE 兜底。"""
    tokens: list[str] = []
    for part in _KEYWORD_PART_RE.findall(query.lower()):
        if part[0].isascii():
            tokens.append(part)
        elif len(part) <= 2:
            tokens.append(part)
        else:
            tokens.extend(part[index : index + 2] for index in range(len(part) - 1))
    return list(dict.fromkeys(tokens))


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def vector_search(
    db: Session,
    settings: Settings,
    query: str,
    top_k: int,
    filters: dict[str, Any] | None = None,
) -> list[tuple[int, float]]:
    provider = get_embedding_provider(settings)
    embedding = provider.embed([query])[0]
    raw = get_vector_store(settings).query(embedding, top_k=top_k, where=filters or None)
    hits: list[tuple[int, float]] = []
    for item in raw:
        try:
            chunk_id = int(item["id"])
        except (KeyError, TypeError, ValueError):
            continue
        score = max(0.0, min(1.0, float(item.get("score") or 0.0)))
        hits.append((chunk_id, score))
    return hits


def _mysql_keyword_search(
    db: Session, query: str, top_k: int
) -> list[tuple[int, float]]:
    sql = text(
        "SELECT c.id AS id, MATCH(c.content) AGAINST (:query IN NATURAL LANGUAGE MODE) AS score "
        "FROM chunks c JOIN documents d ON d.id = c.document_id "
        "WHERE d.status != 'disabled' "
        "AND MATCH(c.content) AGAINST (:query IN NATURAL LANGUAGE MODE) "
        "ORDER BY score DESC LIMIT :limit"
    )
    rows = db.execute(sql, {"query": query, "limit": top_k}).all()
    max_score = max((float(row.score) for row in rows), default=0.0)
    if max_score <= 0:
        return []
    return [(int(row.id), float(row.score) / max_score) for row in rows]


def _like_keyword_search(db: Session, query: str, top_k: int) -> list[tuple[int, float]]:
    tokens = tokenize_keyword_query(query)
    if not tokens:
        return []
    conditions = [
        Chunk.content.ilike(f"%{_escape_like(token)}%", escape="\\") for token in tokens
    ]
    rows = db.execute(
        select(Chunk.id, Chunk.content)
        .join(Document, Document.id == Chunk.document_id)
        .where(Document.status != "disabled", or_(*conditions))
        .limit(min(top_k * 20, _LIKE_CANDIDATE_LIMIT))
    ).all()
    scored: list[tuple[int, float]] = []
    for row in rows:
        content = (row.content or "").lower()
        matched = sum(1 for token in tokens if token in content)
        if matched:
            scored.append((int(row.id), matched / len(tokens)))
    scored.sort(key=lambda item: item[1], reverse=True)
    return scored[:top_k]


def keyword_search(
    db: Session,
    settings: Settings,
    query: str,
    top_k: int,
    filters: dict[str, Any] | None = None,
) -> list[tuple[int, float]]:
    if db.get_bind().dialect.name == "mysql":
        return _mysql_keyword_search(db, query, top_k)
    if settings.retrieval.keyword_like_fallback:
        return _like_keyword_search(db, query, top_k)
    return []


def combine_score(vector_score: float, keyword_score: float, settings: Settings) -> float:
    return (
        settings.retrieval.vector_weight * vector_score
        + settings.retrieval.keyword_weight * keyword_score
    )


def _match_filters(chunk: Chunk, filters: dict[str, Any] | None) -> bool:
    if not filters:
        return True
    metadata = chunk.meta or {}
    for key, expected in filters.items():
        if key == "document_id":
            actual = chunk.document_id
        elif key == "system":
            actual = metadata.get("system") or chunk.system_name
        elif key == "source_id":
            actual = metadata.get("source_id")
        else:
            actual = metadata.get(key)
        if str(actual) != str(expected):
            return False
    return True


def search(
    db: Session,
    settings: Settings,
    query: str,
    top_k: int | None = None,
    filters: dict[str, Any] | None = None,
) -> list[RetrievalHit]:
    """混合检索：向量 + 关键词，按 chunk_id 去重后加权融合。"""
    normalized_query = (query or "").strip()
    if not normalized_query:
        return []
    limit = top_k or settings.retrieval.top_k

    scores: dict[int, dict[str, float]] = {}

    def record(chunk_id: int, key: str, score: float) -> None:
        entry = scores.setdefault(chunk_id, {"vector": 0.0, "keyword": 0.0})
        entry[key] = max(entry[key], score)

    for chunk_id, score in vector_search(db, settings, normalized_query, limit, filters):
        record(chunk_id, "vector", score)
    for chunk_id, score in keyword_search(db, settings, normalized_query, limit, filters):
        record(chunk_id, "keyword", score)

    if not scores:
        return []

    rows = db.execute(
        select(Chunk, Document.file_name, Document.file_path)
        .join(Document, Document.id == Chunk.document_id)
        .where(Chunk.id.in_(list(scores)), Document.status != "disabled")
    ).all()

    hits: list[RetrievalHit] = []
    for chunk, file_name, file_path in rows:
        if not _match_filters(chunk, filters):
            continue
        entry = scores[chunk.id]
        hits.append(
            RetrievalHit(
                chunk_id=chunk.id,
                document_id=chunk.document_id,
                chunk_index=chunk.chunk_index,
                content=chunk.content,
                score=combine_score(entry["vector"], entry["keyword"], settings),
                vector_score=entry["vector"],
                keyword_score=entry["keyword"],
                source_type=chunk.source_type,
                source_name=chunk.source_name,
                system_name=chunk.system_name,
                file_name=file_name,
                file_path=file_path,
                metadata=chunk.meta or {},
            )
        )
    hits.sort(key=lambda item: item.score, reverse=True)
    return hits[:limit]
