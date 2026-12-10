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
from app.models.user import User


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


@pytest.fixture
def client(tmp_path, monkeypatch) -> Iterator[TestClient]:
    monkeypatch.setenv("APP__DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("APP__SECURITY__SECRET_KEY", "test-secret-key-at-least-32-bytes-long")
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
        "/api/v1/auth/login",
        json={"username": "admin", "password": "password123"},
    ).json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_parse_markdown_creates_chunks_and_updates_status(client, db_session, tmp_path):
    add_admin(db_session)
    file_path = tmp_path / "note.md"
    file_path.write_text("# Title\n\nintro\n\n## Section\n\ncontent", encoding="utf-8")
    document = Document(
        source_id=None,
        file_name="note.md",
        file_path=str(file_path),
        file_type="md",
        content_hash="hash",
        status="pending",
        chunk_count=0,
    )
    db_session.add(document)
    db_session.commit()
    db_session.refresh(document)

    response = client.post(
        f"/api/v1/knowledge/documents/{document.id}/parse",
        headers=auth_headers(client),
    )
    assert response.status_code == 200
    assert response.json()["data"]["status"] == "parsed"
    assert response.json()["data"]["chunk_count"] > 0

    chunks = client.get(
        f"/api/v1/knowledge/documents/{document.id}/chunks",
        headers=auth_headers(client),
    )
    assert chunks.json()["data"]["total"] > 0
    meta = chunks.json()["data"]["items"][0]["metadata"]
    assert meta["file_type"] == "md"
    assert meta["doc_type"] == "md"
    assert meta["source_id"] is None
    assert meta["document_id"] == document.id
    assert meta["system"]
    assert meta["file_name"] == "note.md"
    assert meta["chunk_index"] == 0
    assert chunks.json()["data"]["items"][0]["updated_at"]


def test_parse_unsupported_type_marks_parse_failed(client, db_session, tmp_path):
    add_admin(db_session)
    file_path = tmp_path / "weird.unknown"
    file_path.write_text("data", encoding="utf-8")
    document = Document(
        source_id=None,
        file_name="weird.unknown",
        file_path=str(file_path),
        file_type="unknown",
        content_hash="hash",
        status="pending",
        chunk_count=0,
    )
    db_session.add(document)
    db_session.commit()
    db_session.refresh(document)

    response = client.post(
        f"/api/v1/knowledge/documents/{document.id}/parse",
        headers=auth_headers(client),
    )
    assert response.status_code == 500
    assert response.json()["code"] == 50001

    detail = client.get(
        f"/api/v1/knowledge/documents/{document.id}",
        headers=auth_headers(client),
    )
    assert detail.json()["data"]["status"] == "parse_failed"


def test_parse_swagger_writes_endpoints_and_chunks(client, db_session, tmp_path):
    import json

    add_admin(db_session)
    spec = {
        "openapi": "3.0.0",
        "info": {"title": "Demo API", "version": "1.0"},
        "paths": {
            "/users/{id}": {
                "get": {
                    "summary": "查询用户",
                    "parameters": [
                        {
                            "name": "id",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "string"},
                        }
                    ],
                    "responses": {
                        "200": {"description": "成功"},
                        "404": {"description": "用户不存在"},
                    },
                }
            },
            "/users": {
                "post": {
                    "summary": "创建用户",
                    "responses": {"201": {"description": "创建成功"}},
                }
            },
        },
    }
    file_path = tmp_path / "openapi.json"
    file_path.write_text(json.dumps(spec), encoding="utf-8")
    document = Document(
        source_id=None,
        file_name="openapi.json",
        file_path=str(file_path),
        file_type="json",
        content_hash="hash",
        status="pending",
        chunk_count=0,
    )
    db_session.add(document)
    db_session.commit()
    db_session.refresh(document)

    response = client.post(
        f"/api/v1/knowledge/documents/{document.id}/parse",
        headers=auth_headers(client),
    )
    assert response.status_code == 200
    assert response.json()["data"]["status"] == "parsed"

    endpoints = client.get(
        f"/api/v1/knowledge/documents/{document.id}/api-endpoints",
        headers=auth_headers(client),
    )
    assert endpoints.status_code == 200
    payload = endpoints.json()["data"]
    assert payload["total"] == 2
    get_user = next(item for item in payload["items"] if item["method"] == "GET")
    assert get_user["path"] == "/users/{id}"
    assert get_user["system"] == "Demo API"
    assert get_user["parameters"][0]["name"] == "id"
    assert get_user["responses"]["200"] == "成功"
    assert get_user["errors"] == [{"code": "404", "description": "用户不存在"}]

    chunks = client.get(
        f"/api/v1/knowledge/documents/{document.id}/chunks",
        headers=auth_headers(client),
    )
    assert chunks.json()["data"]["total"] > 0
    assert chunks.json()["data"]["items"][0]["metadata"]["doc_type"] == "swagger"
