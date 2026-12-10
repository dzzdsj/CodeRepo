from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.api.deps import get_db
from app.core.config import get_settings
from app.core.security import hash_password
from app.db.base import Base
from app.db.session import get_engine
from app.main import app
from app.models.chunk import Chunk
from app.models.document import Document
from app.models.knowledge_source import KnowledgeSource
from app.models.user import User
from app.services.vector_store import get_vector_store, reset_vector_stores


def add_user(session, username="admin", role="admin") -> User:
    user = User(
        username=username,
        password_hash=hash_password("password123"),
        role=role,
        status="active",
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def add_source(session) -> KnowledgeSource:
    source = KnowledgeSource(
        name="upload-src",
        source_type="upload",
        config={"source_type": "upload", "upload_dir": "./uploads"},
        status="active",
    )
    session.add(source)
    session.commit()
    session.refresh(source)
    return source


def auth_headers(client) -> dict[str, str]:
    token = client.post(
        "/api/v1/auth/login", json={"username": "admin", "password": "password123"}
    ).json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def clean_vector_store():
    reset_vector_stores()
    yield
    reset_vector_stores()


@pytest.fixture
def client(tmp_path, monkeypatch) -> Iterator[TestClient]:
    monkeypatch.setenv("APP__DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("APP__SECURITY__SECRET_KEY", "test-secret-key-at-least-32-bytes-long")
    monkeypatch.setenv("APP__VECTOR_STORE__BACKEND", "memory")
    monkeypatch.setenv("APP__STORAGE__UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("APP__SCHEDULER__ENABLED", "false")
    get_settings.cache_clear()

    engine = get_engine()
    Base.metadata.create_all(bind=engine)
    test_session_factory = sessionmaker(bind=engine)

    def override_get_db():
        db = test_session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def db_session(client):
    session = sessionmaker(bind=get_engine())()
    try:
        yield session
    finally:
        session.close()


def upload_and_index(client, headers, source, name: str, content: str) -> int:
    response = client.post(
        "/api/v1/knowledge/upload",
        headers=headers,
        data={"source_id": str(source.id)},
        files={"file": (name, content.encode("utf-8"), "text/markdown")},
    )
    assert response.status_code == 201
    document_id = response.json()["data"]["id"]

    sync = client.post(f"/api/v1/knowledge/sources/{source.id}/sync", headers=headers)
    assert sync.json()["data"]["success_cnt"] == 1
    return document_id


def test_disable_cleans_vectors_and_sync_skips(client, db_session):
    add_user(db_session)
    source = add_source(db_session)
    headers = auth_headers(client)
    document_id = upload_and_index(client, headers, source, "note.md", "# 标题\n\n正文")

    store = get_vector_store(get_settings())
    assert store.count() > 0

    disabled = client.post(
        f"/api/v1/knowledge/documents/{document_id}/disable", headers=headers
    )
    assert disabled.status_code == 200
    assert disabled.json()["data"]["status"] == "disabled"
    assert store.count() == 0

    sync = client.post(f"/api/v1/knowledge/sources/{source.id}/sync", headers=headers)
    assert sync.json()["data"]["success_cnt"] == 0
    assert sync.json()["data"]["skipped_cnt"] == 0
    assert store.count() == 0

    detail = client.get(f"/api/v1/knowledge/documents/{document_id}", headers=headers)
    assert detail.json()["data"]["status"] == "disabled"


def test_enable_reindexes_disabled_document(client, db_session):
    add_user(db_session)
    source = add_source(db_session)
    headers = auth_headers(client)
    document_id = upload_and_index(client, headers, source, "note.md", "# 标题\n\n正文")

    detail = client.get(f"/api/v1/knowledge/documents/{document_id}", headers=headers)
    chunk_count = detail.json()["data"]["chunk_count"]
    client.post(f"/api/v1/knowledge/documents/{document_id}/disable", headers=headers)

    enabled = client.post(
        f"/api/v1/knowledge/documents/{document_id}/enable", headers=headers
    )
    assert enabled.status_code == 200
    assert enabled.json()["data"]["status"] == "indexed"
    assert get_vector_store(get_settings()).count() == chunk_count


def test_delete_document_cleans_chunks_and_vectors(client, db_session):
    add_user(db_session)
    source = add_source(db_session)
    headers = auth_headers(client)
    document_id = upload_and_index(client, headers, source, "note.md", "# 标题\n\n正文")
    store = get_vector_store(get_settings())
    assert store.count() > 0

    deleted = client.delete(f"/api/v1/knowledge/documents/{document_id}", headers=headers)
    assert deleted.status_code == 200

    assert client.get(f"/api/v1/knowledge/documents/{document_id}", headers=headers).status_code == 404
    assert (
        client.get(
            f"/api/v1/knowledge/documents/{document_id}/chunks", headers=headers
        ).status_code
        == 404
    )
    assert store.count() == 0
    assert db_session.execute(select(func.count()).select_from(Chunk)).scalar_one() == 0


def test_rebuild_source_reindexes_and_removes_orphans(client, db_session):
    add_user(db_session)
    source = add_source(db_session)
    headers = auth_headers(client)
    first_id = upload_and_index(client, headers, source, "first.md", "# 旧标题\n\n旧内容")
    upload_and_index(client, headers, source, "second.md", "# 第二篇\n\n另一份内容")

    store = get_vector_store(get_settings())
    settings = get_settings()
    chunk_total = store.count()
    store.upsert(
        ids=["orphan-1"],
        embeddings=[[0.0] * settings.provider.embedding_dim],
        documents=["孤儿切片"],
        metadatas=[{"source_id": source.id, "document_id": 999}],
    )
    assert store.count() == chunk_total + 1

    document = db_session.get(Document, first_id)
    assert document is not None
    Path(document.file_path).write_text("# 新标题\n\n新内容", encoding="utf-8")

    response = client.post(
        f"/api/v1/knowledge/sources/{source.id}/rebuild", headers=headers
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["rebuilt_cnt"] == 2
    assert data["skipped_cnt"] == 0
    assert data["fail_cnt"] == 0
    assert store.count() == chunk_total

    results = store.query(
        embedding=[0.0] * settings.provider.embedding_dim, top_k=100
    )
    texts = [item["document"] for item in results]
    assert any("新内容" in text for text in texts)
    assert all("旧内容" not in text for text in texts)
    assert all(item["metadata"].get("document_id") != 999 for item in results)


def test_rebuild_skips_disabled_documents(client, db_session):
    add_user(db_session)
    source = add_source(db_session)
    headers = auth_headers(client)
    upload_and_index(client, headers, source, "keep.md", "# 保留\n\n保留内容")
    disabled_id = upload_and_index(client, headers, source, "disabled.md", "# 停用\n\n停用内容")
    client.post(f"/api/v1/knowledge/documents/{disabled_id}/disable", headers=headers)

    store = get_vector_store(get_settings())
    remaining = store.count()

    response = client.post(
        f"/api/v1/knowledge/sources/{source.id}/rebuild", headers=headers
    )
    data = response.json()["data"]
    assert data["rebuilt_cnt"] == 1
    assert data["skipped_cnt"] == 1
    assert data["fail_cnt"] == 0
    assert store.count() == remaining

    results = store.query(
        embedding=[0.0] * get_settings().provider.embedding_dim, top_k=100
    )
    assert all(item["metadata"].get("document_id") != disabled_id for item in results)


def test_rebuild_missing_source_returns_404(client, db_session):
    add_user(db_session)
    headers = auth_headers(client)
    response = client.post("/api/v1/knowledge/sources/999/rebuild", headers=headers)
    assert response.status_code == 404
    assert response.json()["code"] == 40401


def test_document_management_requires_admin(client, db_session):
    add_user(db_session)
    add_user(db_session, username="normal", role="user")
    source = add_source(db_session)
    headers = auth_headers(client)
    document_id = upload_and_index(client, headers, source, "note.md", "# 标题\n\n正文")

    token = client.post(
        "/api/v1/auth/login", json={"username": "normal", "password": "password123"}
    ).json()["data"]["access_token"]
    normal_headers = {"Authorization": f"Bearer {token}"}

    assert (
        client.post(
            f"/api/v1/knowledge/sources/{source.id}/rebuild", headers=normal_headers
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/knowledge/documents/{document_id}/disable", headers=normal_headers
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/api/v1/knowledge/documents/{document_id}", headers=normal_headers
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/knowledge/sources/{source.id}/rebuild", headers=normal_headers
        ).json()["code"]
        == 40301
    )
