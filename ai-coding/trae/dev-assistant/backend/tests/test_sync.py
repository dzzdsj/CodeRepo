import hashlib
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


def add_admin(session) -> User:
    user = User(
        username="admin",
        password_hash=hash_password("password123"),
        role="admin",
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


def add_document(session, source_id: int, path, status="pending") -> Document:
    content = path.read_bytes()
    document = Document(
        source_id=source_id,
        file_name=path.name,
        file_path=str(path),
        file_type=path.suffix.lstrip("."),
        content_hash=hashlib.sha256(content).hexdigest(),
        status=status,
        chunk_count=0,
    )
    session.add(document)
    session.commit()
    session.refresh(document)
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


def auth_headers(client):
    token = client.post(
        "/api/v1/auth/login", json={"username": "admin", "password": "password123"}
    ).json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_first_sync_parses_and_indexes(client, db_session, tmp_path):
    add_admin(db_session)
    source = add_source(db_session)
    first = tmp_path / "a.md"
    first.write_text("# A\n\n内容 A", encoding="utf-8")
    second = tmp_path / "b.md"
    second.write_text("# B\n\n内容 B", encoding="utf-8")
    add_document(db_session, source.id, first)
    add_document(db_session, source.id, second)

    response = client.post(f"/api/v1/knowledge/sources/{source.id}/sync", headers=auth_headers(client))
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "success"
    assert data["success_cnt"] == 2
    assert data["fail_cnt"] == 0
    assert data["skipped_cnt"] == 0

    store = get_vector_store(get_settings())
    assert store.count() == 2


def test_second_sync_skips_unchanged(client, db_session, tmp_path):
    add_admin(db_session)
    source = add_source(db_session)
    path = tmp_path / "a.md"
    path.write_text("# A\n\n内容 A", encoding="utf-8")
    add_document(db_session, source.id, path)
    headers = auth_headers(client)

    client.post(f"/api/v1/knowledge/sources/{source.id}/sync", headers=headers)
    second = client.post(f"/api/v1/knowledge/sources/{source.id}/sync", headers=headers)

    data = second.json()["data"]
    assert data["skipped_cnt"] == 1
    assert data["success_cnt"] == 0
    assert data["fail_cnt"] == 0
    assert get_vector_store(get_settings()).count() == 1


def test_changed_file_is_reparsed(client, db_session, tmp_path):
    add_admin(db_session)
    source = add_source(db_session)
    path = tmp_path / "a.md"
    path.write_text("# 旧标题\n\n旧内容", encoding="utf-8")
    document = add_document(db_session, source.id, path)
    headers = auth_headers(client)

    client.post(f"/api/v1/knowledge/sources/{source.id}/sync", headers=headers)
    path.write_text("# 新标题\n\n新内容", encoding="utf-8")

    response = client.post(f"/api/v1/knowledge/sources/{source.id}/sync", headers=headers)
    assert response.json()["data"]["success_cnt"] == 1

    chunks = client.get(
        f"/api/v1/knowledge/documents/{document.id}/chunks", headers=headers
    ).json()["data"]["items"]
    assert any("新内容" in chunk["content"] for chunk in chunks)
    assert all("旧内容" not in chunk["content"] for chunk in chunks)


def test_failure_isolation_keeps_other_documents(client, db_session, tmp_path):
    add_admin(db_session)
    source = add_source(db_session)
    good = tmp_path / "good.md"
    good.write_text("# Good\n\n有效内容", encoding="utf-8")
    missing = tmp_path / "missing.md"
    missing.write_text("# Missing\n\n待删除内容", encoding="utf-8")
    add_document(db_session, source.id, good)
    orphan = add_document(db_session, source.id, missing)
    missing.unlink()

    response = client.post(f"/api/v1/knowledge/sources/{source.id}/sync", headers=auth_headers(client))
    data = response.json()["data"]
    assert data["status"] == "partial"
    assert data["success_cnt"] == 1
    assert data["fail_cnt"] == 1
    assert "missing.md" in data["error_msg"]

    good_doc = client.get("/api/v1/knowledge/documents", headers=auth_headers(client)).json()["data"]["items"]
    statuses = {item["file_name"]: item["status"] for item in good_doc}
    assert statuses["good.md"] == "indexed"
    assert statuses["missing.md"] != "indexed"
    assert orphan.id in {item["id"] for item in good_doc}


def test_sync_missing_source_returns_404(client, db_session):
    add_admin(db_session)
    response = client.post("/api/v1/knowledge/sources/999/sync", headers=auth_headers(client))
    assert response.status_code == 404
    assert response.json()["code"] == 40401


def test_upload_can_attach_source(client, db_session, tmp_path):
    add_admin(db_session)
    source = add_source(db_session)
    headers = auth_headers(client)

    response = client.post(
        "/api/v1/knowledge/upload",
        headers=headers,
        data={"source_id": str(source.id)},
        files={"file": ("note.md", b"# note", "text/markdown")},
    )
    assert response.status_code == 201
    assert response.json()["data"]["source_id"] == source.id

    invalid = client.post(
        "/api/v1/knowledge/upload",
        headers=headers,
        data={"source_id": "999"},
        files={"file": ("note2.md", b"# note", "text/markdown")},
    )
    assert invalid.status_code == 404
    assert invalid.json()["code"] == 40401


def test_sync_logs_are_listed_newest_first(client, db_session, tmp_path):
    add_admin(db_session)
    source = add_source(db_session)
    path = tmp_path / "a.md"
    path.write_text("# A\n\n内容 A", encoding="utf-8")
    add_document(db_session, source.id, path)
    headers = auth_headers(client)

    client.post(f"/api/v1/knowledge/sources/{source.id}/sync", headers=headers)
    client.post(f"/api/v1/knowledge/sources/{source.id}/sync", headers=headers)

    response = client.get(
        f"/api/v1/knowledge/sources/{source.id}/sync-logs", headers=headers
    )
    assert response.status_code == 200
    logs = response.json()["data"]
    assert len(logs) == 2
    assert logs[0]["id"] > logs[1]["id"]
    assert logs[0]["skipped_cnt"] == 1
    assert logs[0]["success_cnt"] == 0
    assert logs[1]["success_cnt"] == 1
    assert logs[0]["status"] == "success"

    limited = client.get(
        f"/api/v1/knowledge/sources/{source.id}/sync-logs?limit=1", headers=headers
    )
    assert len(limited.json()["data"]) == 1


def test_sync_logs_missing_source_returns_404(client, db_session):
    add_admin(db_session)
    response = client.get(
        "/api/v1/knowledge/sources/999/sync-logs", headers=auth_headers(client)
    )
    assert response.status_code == 404
    assert response.json()["code"] == 40401


def test_sync_logs_require_admin(client, db_session):
    add_admin(db_session)
    source = add_source(db_session)
    normal_user = User(
        username="normal",
        password_hash=hash_password("password123"),
        role="user",
        status="active",
    )
    db_session.add(normal_user)
    db_session.commit()

    token = client.post(
        "/api/v1/auth/login", json={"username": "normal", "password": "password123"}
    ).json()["data"]["access_token"]
    response = client.get(
        f"/api/v1/knowledge/sources/{source.id}/sync-logs",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 403
    assert response.json()["code"] == 40301
