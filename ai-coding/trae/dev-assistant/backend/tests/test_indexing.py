from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.api.deps import get_db
from app.core.config import get_settings
from app.core.security import hash_password
from app.db.base import Base
from app.db.session import get_engine
from app.main import app
from app.models.chunk import Chunk
from app.models.document import Document
from app.models.user import User
from app.providers.factory import get_embedding_provider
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


def add_document(session, chunks: list[str]) -> Document:
    document = Document(
        source_id=None,
        file_name="doc.md",
        file_path="/tmp/doc.md",
        file_type="md",
        content_hash="hash",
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
                source_name=document.file_name,
                system_name="dev-assistant",
                meta={
                    "source_id": None,
                    "document_id": document.id,
                    "doc_type": "md",
                    "system": "dev-assistant",
                    "file_name": document.file_name,
                    "file_type": "md",
                    "chunk_index": index,
                },
                hit_count=0,
            )
        )
    session.commit()
    return document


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


def auth_headers(client, username="admin"):
    token = client.post(
        "/api/v1/auth/login", json={"username": username, "password": "password123"}
    ).json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_mock_embedding_is_deterministic_and_normalized():
    settings = get_settings()
    provider = get_embedding_provider(settings)

    first = provider.embed(["查询用户信息"])[0]
    second = provider.embed(["查询用户信息"])[0]

    assert first == second
    assert len(first) == settings.provider.embedding_dim
    assert abs(sum(value * value for value in first) - 1.0) < 1e-6


def test_index_document_marks_indexed_and_retrievable(client, db_session):
    add_user(db_session)
    document = add_document(
        db_session,
        ["查询用户详情 GET /users/{id}", "创建订单 POST /orders"],
    )

    response = client.post(
        f"/api/v1/knowledge/documents/{document.id}/index", headers=auth_headers(client)
    )
    assert response.status_code == 200
    assert response.json()["data"]["status"] == "indexed"

    settings = get_settings()
    embedding = get_embedding_provider(settings).embed(["查询用户"])[0]
    results = get_vector_store(settings).query(embedding, top_k=1)

    assert results
    assert "查询用户详情" in results[0]["document"]
    assert results[0]["metadata"]["document_id"] == document.id


def test_reindex_is_idempotent(client, db_session):
    add_user(db_session)
    document = add_document(db_session, ["查询用户详情", "创建订单"])
    headers = auth_headers(client)

    first = client.post(f"/api/v1/knowledge/documents/{document.id}/index", headers=headers)
    second = client.post(f"/api/v1/knowledge/documents/{document.id}/index", headers=headers)

    assert first.status_code == 200
    assert second.status_code == 200
    store = get_vector_store(get_settings())
    assert store.count() == 2


def test_reindex_cleans_stale_vectors(client, db_session):
    from sqlalchemy import delete

    add_user(db_session)
    document = add_document(db_session, ["旧版查询用户说明"])
    headers = auth_headers(client)
    client.post(f"/api/v1/knowledge/documents/{document.id}/index", headers=headers)

    db_session.execute(delete(Chunk).where(Chunk.document_id == document.id))
    db_session.add(
        Chunk(
            document_id=document.id,
            chunk_index=0,
            content="新版创建订单说明",
            source_type="upload",
            source_name=document.file_name,
            system_name="dev-assistant",
            meta={"document_id": document.id, "doc_type": "md"},
            hit_count=0,
        )
    )
    db_session.commit()

    response = client.post(f"/api/v1/knowledge/documents/{document.id}/index", headers=headers)
    assert response.status_code == 200

    store = get_vector_store(get_settings())
    assert store.count() == 1
    embedding = get_embedding_provider(get_settings()).embed(["创建订单"])[0]
    results = store.query(embedding, top_k=5)
    assert len(results) == 1
    assert "新版创建订单说明" in results[0]["document"]


def test_index_without_chunks_returns_40002(client, db_session):
    add_user(db_session)
    document = add_document(db_session, [])

    response = client.post(
        f"/api/v1/knowledge/documents/{document.id}/index", headers=auth_headers(client)
    )
    assert response.status_code == 400
    assert response.json()["code"] == 40002


def test_vector_store_failure_marks_index_failed(client, db_session, monkeypatch):
    add_user(db_session)
    document = add_document(db_session, ["一段用于索引的文本"])

    class FailingStore:
        def upsert(self, **kwargs):
            raise RuntimeError("chroma unavailable")

        def delete(self, where=None, ids=None):
            return None

    monkeypatch.setattr(
        "app.services.indexing_service.get_vector_store", lambda settings: FailingStore()
    )

    response = client.post(
        f"/api/v1/knowledge/documents/{document.id}/index", headers=auth_headers(client)
    )
    assert response.status_code == 500
    assert response.json()["code"] == 50002

    detail = client.get(
        f"/api/v1/knowledge/documents/{document.id}", headers=auth_headers(client)
    )
    assert detail.json()["data"]["status"] == "index_failed"


def test_store_init_failure_marks_index_failed(client, db_session, monkeypatch):
    add_user(db_session)
    document = add_document(db_session, ["初始化失败场景"])

    def broken_store(settings):
        raise RuntimeError("No module named 'chromadb'")

    monkeypatch.setattr("app.services.indexing_service.get_vector_store", broken_store)

    response = client.post(
        f"/api/v1/knowledge/documents/{document.id}/index", headers=auth_headers(client)
    )
    assert response.status_code == 500
    assert response.json()["code"] == 50002

    detail = client.get(
        f"/api/v1/knowledge/documents/{document.id}", headers=auth_headers(client)
    )
    assert detail.json()["data"]["status"] == "index_failed"


def test_index_requires_admin(client, db_session):
    add_user(db_session, username="normal", role="user")
    document = add_document(db_session, ["文本"])

    response = client.post(
        f"/api/v1/knowledge/documents/{document.id}/index",
        headers=auth_headers(client, "normal"),
    )
    assert response.status_code == 403
    assert response.json()["code"] == 40301
