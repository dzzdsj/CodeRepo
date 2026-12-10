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


def add_user(session, username="normal") -> User:
    user = User(
        username=username,
        password_hash=hash_password("password123"),
        role="user",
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


def login(client, username="admin", password="password123"):
    return client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
    )


def auth_headers(client, username="admin"):
    return {"Authorization": f"Bearer {login(client, username).json()['data']['access_token']}"}


def test_list_sources_requires_token(client):
    response = client.get("/api/v1/knowledge/sources")
    assert response.status_code == 401
    assert response.json()["code"] == 40101


def test_normal_user_cannot_list_sources(client, db_session):
    add_user(db_session)
    response = client.get("/api/v1/knowledge/sources", headers=auth_headers(client, "normal"))
    assert response.status_code == 403
    assert response.json()["code"] == 40301


def test_admin_can_create_four_source_types_and_mask_token(client, db_session):
    add_admin(db_session)
    headers = auth_headers(client)

    payloads = [
        {
            "name": "github-repo",
            "source_type": "github",
            "config": {
                "source_type": "github",
                "repo_url": "https://github.com/org/repo",
                "branch": "main",
                "token": "ghp-secret",
            },
        },
        {
            "name": "gitee-repo",
            "source_type": "gitee",
            "config": {
                "source_type": "gitee",
                "repo_url": "https://gitee.com/org/repo",
                "token": "gitee-secret",
            },
        },
        {
            "name": "local-dir",
            "source_type": "dir",
            "config": {"source_type": "dir", "local_dir": "/data/docs"},
        },
        {
            "name": "upload-dir",
            "source_type": "upload",
            "config": {"source_type": "upload", "upload_dir": "./uploads"},
        },
    ]

    for payload in payloads:
        response = client.post("/api/v1/knowledge/sources", headers=headers, json=payload)
        assert response.status_code == 201, response.text
        data = response.json()["data"]
        assert data["source_type"] == payload["source_type"]
        if payload["source_type"] in {"github", "gitee"}:
            assert data["config"]["token"] == "***"

    listed = client.get("/api/v1/knowledge/sources", headers=headers)
    names = {item["name"] for item in listed.json()["data"]}
    assert names == {p["name"] for p in payloads}
    for item in listed.json()["data"]:
        if item["source_type"] in {"github", "gitee"}:
            assert item["config"]["token"] == "***"


def test_admin_can_update_and_delete_source(client, db_session):
    add_admin(db_session)
    headers = auth_headers(client)
    created = client.post(
        "/api/v1/knowledge/sources",
        headers=headers,
        json={
            "name": "old-name",
            "source_type": "dir",
            "config": {"source_type": "dir", "local_dir": "/data/old"},
        },
    )
    source_id = created.json()["data"]["id"]

    updated = client.put(
        f"/api/v1/knowledge/sources/{source_id}",
        headers=headers,
        json={"name": "new-name", "status": "inactive"},
    )
    assert updated.json()["data"]["name"] == "new-name"
    assert updated.json()["data"]["status"] == "inactive"

    deleted = client.delete(f"/api/v1/knowledge/sources/{source_id}", headers=headers)
    assert deleted.status_code == 200
    assert client.get(f"/api/v1/knowledge/sources/{source_id}", headers=headers).status_code == 404


def test_invalid_source_config_returns_validation_error(client, db_session):
    add_admin(db_session)
    headers = auth_headers(client)
    response = client.post(
        "/api/v1/knowledge/sources",
        headers=headers,
        json={
            "name": "bad-github",
            "source_type": "github",
            "config": {"source_type": "github", "branch": "main"},
        },
    )
    assert response.status_code == 400
    assert response.json()["code"] == 40001
