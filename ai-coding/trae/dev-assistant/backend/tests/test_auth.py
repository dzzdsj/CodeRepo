from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.api.deps import get_db
from app.core.config import get_settings
from app.db.base import Base
from app.db.session import get_engine
from app.main import app
from app.models.user import User
from app.core.security import hash_password


def add_user(session, username: str, password: str = "password123", role: str = "user") -> User:
    user = User(
        username=username,
        password_hash=hash_password(password),
        role=role,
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
    engine = get_engine()
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()


def auth_headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def login(client, username, password="password123"):
    return client.post("/api/v1/auth/login", json={"username": username, "password": password})


def test_login_invalid_credentials_returns_40101(client):
    response = login(client, "nobody")
    assert response.status_code == 401
    assert response.json()["code"] == 40101


def test_login_success_returns_token_and_me(client, db_session):
    add_user(db_session, "alice")
    response = login(client, "alice")
    assert response.status_code == 200
    token = response.json()["data"]["access_token"]

    me = client.get("/api/v1/auth/me", headers=auth_headers(token))
    assert me.status_code == 200
    assert me.json()["data"]["username"] == "alice"


def test_normal_user_cannot_access_user_management(client, db_session):
    add_user(db_session, "bob")
    token = login(client, "bob").json()["data"]["access_token"]

    response = client.get("/api/v1/auth/users", headers=auth_headers(token))
    assert response.status_code == 403
    assert response.json()["code"] == 40301


def test_admin_can_create_disable_and_reset_user(client, db_session):
    add_user(db_session, "root", role="admin")
    token = login(client, "root").json()["data"]["access_token"]
    headers = auth_headers(token)

    created = client.post(
        "/api/v1/auth/users",
        headers=headers,
        json={"username": "carol", "password": "password123", "role": "user"},
    )
    assert created.status_code == 201
    user_id = created.json()["data"]["id"]

    listed = client.get("/api/v1/auth/users", headers=headers)
    assert any(u["id"] == user_id for u in listed.json()["data"])

    disabled = client.patch(
        f"/api/v1/auth/users/{user_id}/status",
        headers=headers,
        json={"status": "disabled"},
    )
    assert disabled.json()["data"]["status"] == "disabled"
    assert login(client, "carol").json()["code"] == 40101

    reset = client.post(
        f"/api/v1/auth/users/{user_id}/reset-password",
        headers=headers,
        json={"password": "newpassword123"},
    )
    assert reset.json()["data"]["password"] == "newpassword123"

    client.patch(
        f"/api/v1/auth/users/{user_id}/status",
        headers=headers,
        json={"status": "active"},
    )
    assert login(client, "carol", "newpassword123").status_code == 200
