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


def upload_and_parse(client, headers, source_id: int, name: str, content: str) -> int:
    response = client.post(
        "/api/v1/knowledge/upload",
        headers=headers,
        data={"source_id": str(source_id)},
        files={"file": (name, content.encode("utf-8"), "text/markdown")},
    )
    assert response.status_code == 201
    document_id = response.json()["data"]["id"]

    parsed = client.post(
        f"/api/v1/knowledge/documents/{document_id}/parse", headers=headers
    )
    assert parsed.status_code == 200
    return document_id


def mark_index_failed(session, document_id: int) -> None:
    document = session.get(Document, document_id)
    assert document is not None
    document.status = "index_failed"
    session.commit()


def test_reconciliation_retries_failed_index_and_removes_orphans(client, db_session):
    add_user(db_session)
    source = add_source(db_session)
    headers = auth_headers(client)
    document_id = upload_and_parse(
        client, headers, source.id, "note.md", "# 标题\n\n对账补偿内容"
    )
    mark_index_failed(db_session, document_id)

    detail = client.get(f"/api/v1/knowledge/documents/{document_id}", headers=headers)
    chunk_count = detail.json()["data"]["chunk_count"]

    store = get_vector_store(get_settings())
    store.upsert(
        ids=["999999"],
        embeddings=[[0.0] * get_settings().provider.embedding_dim],
        documents=["孤儿切片"],
        metadatas=[{"document_id": 999999}],
    )
    assert store.count() == 1

    response = client.post("/api/v1/knowledge/reconciliation", headers=headers)
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["retried_cnt"] == 1
    assert data["recovered_cnt"] == 1
    assert data["fail_cnt"] == 0
    assert data["orphan_removed"] == 1
    assert data["error_msg"] is None

    detail = client.get(f"/api/v1/knowledge/documents/{document_id}", headers=headers)
    assert detail.json()["data"]["status"] == "indexed"
    assert store.count() == chunk_count
    assert "999999" not in store.ids()


def test_reconciliation_isolates_failed_retry(client, db_session, tmp_path):
    add_user(db_session)
    source = add_source(db_session)
    headers = auth_headers(client)
    good_id = upload_and_parse(client, headers, source.id, "good.md", "# Good\n\n有效内容")
    mark_index_failed(db_session, good_id)

    missing = Document(
        source_id=source.id,
        file_name="missing.md",
        file_path=str(tmp_path / "missing.md"),
        file_type="md",
        content_hash="missing",
        status="index_failed",
        chunk_count=0,
    )
    db_session.add(missing)
    db_session.commit()

    response = client.post("/api/v1/knowledge/reconciliation", headers=headers)
    data = response.json()["data"]
    assert data["retried_cnt"] == 2
    assert data["recovered_cnt"] == 1
    assert data["fail_cnt"] == 1
    assert "missing.md" in data["error_msg"]

    detail = client.get(f"/api/v1/knowledge/documents/{good_id}", headers=headers)
    assert detail.json()["data"]["status"] == "indexed"


def test_reconciliation_requires_admin(client, db_session):
    add_user(db_session)
    add_user(db_session, username="normal", role="user")
    token = client.post(
        "/api/v1/auth/login", json={"username": "normal", "password": "password123"}
    ).json()["data"]["access_token"]

    response = client.post(
        "/api/v1/knowledge/reconciliation",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 403
    assert response.json()["code"] == 40301
