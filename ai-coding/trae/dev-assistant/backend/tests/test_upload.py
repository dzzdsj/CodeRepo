from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.api.deps import get_db
from app.core.config import get_settings
from app.core.security import hash_password
from app.db.base import Base
from app.db.session import get_engine
from app.main import app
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
    monkeypatch.setenv("APP__STORAGE__UPLOAD_DIR", str(tmp_path / "uploads"))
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


def test_upload_valid_file_creates_document_and_file(client, db_session, tmp_path):
    add_admin(db_session)
    headers = auth_headers(client)

    response = client.post(
        "/api/v1/knowledge/upload",
        headers=headers,
        files={"file": ("note.md", b"# hello", "text/markdown")},
    )
    assert response.status_code == 201
    data = response.json()["data"]
    assert data["file_name"] == "note.md"
    assert data["file_type"] == "md"
    assert data["status"] == "pending"
    assert Path(data["file_path"]).exists()


def test_upload_unsupported_type_returns_41501(client, db_session):
    add_admin(db_session)
    response = client.post(
        "/api/v1/knowledge/upload",
        headers=auth_headers(client),
        files={"file": ("bad.zip", b"zip", "application/zip")},
    )
    assert response.status_code == 415
    assert response.json()["code"] == 41501


def test_upload_oversized_file_returns_41301(client, db_session, monkeypatch):
    add_admin(db_session)
    monkeypatch.setenv("APP__STORAGE__MAX_UPLOAD_SIZE_MB", "1")
    get_settings.cache_clear()

    response = client.post(
        "/api/v1/knowledge/upload",
        headers=auth_headers(client),
        files={"file": ("big.md", b"a" * (1024 * 1024 + 1), "text/markdown")},
    )
    assert response.status_code == 413
    assert response.json()["code"] == 41301


def test_upload_requires_admin(client):
    response = client.post(
        "/api/v1/knowledge/upload",
        files={"file": ("note.md", b"# hello", "text/markdown")},
    )
    assert response.status_code == 401
