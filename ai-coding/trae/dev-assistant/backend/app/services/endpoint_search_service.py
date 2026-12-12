import re
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import BusinessException
from app.models.api_endpoint import ApiEndpoint
from app.models.chunk import Chunk
from app.models.document import Document
from app.services.retrieval_service import (
    combine_score,
    tokenize_keyword_query,
    vector_search,
)

_ENDPOINT_LINE_RE = re.compile(r"^\s*([A-Za-z]+)\s+(\S+)")
_CANDIDATE_LIMIT = 2000
_SEMANTIC_TOP_K = 60


def endpoint_reference(content: str) -> tuple[str, str] | None:
    """从切片首行解析 “METHOD /path”，用于把切片映射回接口记录。"""
    first_line = (content or "").strip().splitlines()[0] if content.strip() else ""
    matched = _ENDPOINT_LINE_RE.match(first_line)
    if not matched:
        return None
    return matched.group(1).upper(), matched.group(2)


def _endpoint_text(endpoint: ApiEndpoint) -> str:
    parts = [endpoint.method, endpoint.path, endpoint.summary or "", endpoint.description or ""]
    for param in endpoint.parameters or []:
        parts.extend(
            str(param.get(key) or "")
            for key in ("name", "in", "type", "description")
        )
    return " ".join(part for part in parts if part)


def _semantic_scores(
    db: Session, settings: Settings, query: str
) -> dict[tuple[int, str, str], float]:
    """对 Swagger 切片做向量检索，再按切片首行归并到接口维度。"""
    try:
        chunk_hits = vector_search(
            db, settings, query, _SEMANTIC_TOP_K, filters={"doc_type": "swagger"}
        )
    except Exception:
        return {}
    if not chunk_hits:
        return {}

    chunk_ids = [chunk_id for chunk_id, _score in chunk_hits]
    rows = db.execute(
        select(Chunk.id, Chunk.document_id, Chunk.content)
        .join(Document, Document.id == Chunk.document_id)
        .where(Chunk.id.in_(chunk_ids), Document.status != "disabled")
    ).all()
    content_map = {row.id: row for row in rows}

    scores: dict[tuple[int, str, str], float] = {}
    for chunk_id, score in chunk_hits:
        row = content_map.get(chunk_id)
        if row is None:
            continue
        reference = endpoint_reference(row.content)
        if reference is None:
            continue
        key = (row.document_id, reference[0], reference[1])
        scores[key] = max(scores.get(key, 0.0), score)
    return scores


def _keyword_score(text: str, tokens: list[str]) -> float:
    if not tokens:
        return 0.0
    lowered = text.lower()
    matched = sum(1 for token in tokens if token in lowered)
    return matched / len(tokens)


def search(
    db: Session,
    settings: Settings,
    query: str | None,
    *,
    system: str | None = None,
    method: str | None = None,
    path: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[tuple[ApiEndpoint, float]], int]:
    normalized_query = (query or "").strip()
    stmt = select(ApiEndpoint)
    if system:
        stmt = stmt.where(ApiEndpoint.system == system)
    if method:
        stmt = stmt.where(ApiEndpoint.method == method.upper())
    if path:
        stmt = stmt.where(ApiEndpoint.path.ilike(f"%{path}%"))

    rows = (
        db.execute(stmt.order_by(ApiEndpoint.id.desc()).limit(_CANDIDATE_LIMIT))
        .scalars()
        .all()
    )

    if not normalized_query:
        start = (page - 1) * page_size
        return [(endpoint, 0.0) for endpoint in rows[start : start + page_size]], len(rows)

    tokens = tokenize_keyword_query(normalized_query) or [normalized_query.lower()]
    semantic = _semantic_scores(db, settings, normalized_query)

    scored: list[tuple[ApiEndpoint, float]] = []
    for endpoint in rows:
        keyword = _keyword_score(_endpoint_text(endpoint), tokens)
        vector = semantic.get((endpoint.document_id, endpoint.method, endpoint.path), 0.0)
        if vector <= 0 and keyword <= 0:
            continue
        scored.append((endpoint, combine_score(vector, keyword, settings)))

    scored.sort(key=lambda item: (item[1], item[0].id), reverse=True)
    total = len(scored)
    start = (page - 1) * page_size
    return scored[start : start + page_size], total


def get_endpoint(db: Session, endpoint_id: int) -> tuple[ApiEndpoint, Document | None]:
    endpoint = db.get(ApiEndpoint, endpoint_id)
    if endpoint is None:
        raise BusinessException("接口不存在", code=40401, status_code=404)
    document = db.get(Document, endpoint.document_id)
    return endpoint, document


def resolve_by_chunk(db: Session, chunk_id: int) -> ApiEndpoint:
    chunk = db.get(Chunk, chunk_id)
    if chunk is None:
        raise BusinessException("切片不存在", code=40401, status_code=404)
    reference = endpoint_reference(chunk.content)
    if reference is None:
        raise BusinessException("该切片不是接口定义", code=40401, status_code=404)
    endpoint = (
        db.execute(
            select(ApiEndpoint).where(
                ApiEndpoint.document_id == chunk.document_id,
                ApiEndpoint.method == reference[0],
                ApiEndpoint.path == reference[1],
            )
        )
        .scalars()
        .first()
    )
    if endpoint is None:
        raise BusinessException("未找到对应接口", code=40401, status_code=404)
    return endpoint


def endpoint_payload(endpoint: ApiEndpoint, document: Document | None) -> dict[str, Any]:
    return {
        "id": endpoint.id,
        "document_id": endpoint.document_id,
        "system": endpoint.system,
        "method": endpoint.method,
        "path": endpoint.path,
        "summary": endpoint.summary,
        "description": endpoint.description,
        "parameters": endpoint.parameters or [],
        "responses": endpoint.responses or {},
        "errors": endpoint.errors or [],
        "examples": endpoint.examples or {},
        "file_name": document.file_name if document else None,
        "file_path": document.file_path if document else None,
    }
