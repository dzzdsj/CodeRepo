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
from app.models.message import Message
from app.models.session import ChatSession
from app.models.user import User
from app.services import session_service


def add_user(session, username: str, role: str = "user") -> User:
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


def auth_headers(client, username: str) -> dict[str, str]:
    token = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": "password123"},
    ).json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_create_session_uses_default_title(client, db_session):
    add_user(db_session, "alice")
    headers = auth_headers(client, "alice")

    response = client.post("/api/v1/chat/sessions", headers=headers)
    assert response.status_code == 201
    data = response.json()["data"]
    assert data["title"] == "新会话"
    assert data["id"] > 0


def test_create_session_accepts_custom_title(client, db_session):
    add_user(db_session, "alice")
    headers = auth_headers(client, "alice")

    response = client.post(
        "/api/v1/chat/sessions", headers=headers, json={"title": "  接口联调  "}
    )
    assert response.status_code == 201
    assert response.json()["data"]["title"] == "接口联调"


def test_list_sessions_orders_by_updated_at_desc(client, db_session):
    user = add_user(db_session, "alice")
    old = ChatSession(user_id=user.id, title="旧会话")
    new = ChatSession(user_id=user.id, title="新会话2")
    db_session.add_all([old, new])
    db_session.commit()
    old.updated_at = old.updated_at.replace(year=2020)
    db_session.commit()

    headers = auth_headers(client, "alice")
    response = client.get("/api/v1/chat/sessions", headers=headers)
    assert response.status_code == 200
    items = response.json()["data"]["items"]
    assert [item["title"] for item in items] == ["新会话2", "旧会话"]
    assert response.json()["data"]["total"] == 2


def test_list_sessions_only_returns_current_user(client, db_session):
    alice = add_user(db_session, "alice")
    bob = add_user(db_session, "bob")
    db_session.add_all(
        [
            ChatSession(user_id=alice.id, title="alice 会话"),
            ChatSession(user_id=bob.id, title="bob 会话"),
        ]
    )
    db_session.commit()

    headers = auth_headers(client, "alice")
    items = client.get("/api/v1/chat/sessions", headers=headers).json()["data"]["items"]
    assert [item["title"] for item in items] == ["alice 会话"]


def test_delete_session_cascades_messages(client, db_session):
    user = add_user(db_session, "alice")
    session = ChatSession(user_id=user.id, title="待删除")
    db_session.add(session)
    db_session.commit()
    db_session.refresh(session)
    db_session.add_all(
        [
            Message(session_id=session.id, role="user", content="问题"),
            Message(session_id=session.id, role="assistant", content="回答"),
        ]
    )
    db_session.commit()

    headers = auth_headers(client, "alice")
    session_id = session.id
    response = client.delete(f"/api/v1/chat/sessions/{session_id}", headers=headers)
    assert response.status_code == 200
    assert response.json()["code"] == 0
    db_session.expire_all()
    assert db_session.get(ChatSession, session_id) is None
    assert db_session.query(Message).filter_by(session_id=session_id).count() == 0


def test_delete_other_user_session_forbidden(client, db_session):
    alice = add_user(db_session, "alice")
    bob = add_user(db_session, "bob")
    session = ChatSession(user_id=bob.id, title="bob 会话")
    db_session.add(session)
    db_session.commit()
    db_session.refresh(session)

    headers = auth_headers(client, "alice")
    response = client.delete(f"/api/v1/chat/sessions/{session.id}", headers=headers)
    assert response.status_code == 403
    assert response.json()["code"] == 40301
    assert db_session.get(ChatSession, session.id) is not None


def test_admin_can_delete_other_user_session(client, db_session):
    admin = add_user(db_session, "admin", role="admin")
    bob = add_user(db_session, "bob")
    assert admin.id != bob.id
    session = ChatSession(user_id=bob.id, title="bob 会话")
    db_session.add(session)
    db_session.commit()
    db_session.refresh(session)

    headers = auth_headers(client, "admin")
    session_id = session.id
    response = client.delete(f"/api/v1/chat/sessions/{session_id}", headers=headers)
    assert response.status_code == 200
    db_session.expire_all()
    assert db_session.get(ChatSession, session_id) is None


def test_delete_missing_session_returns_not_found(client, db_session):
    add_user(db_session, "alice")
    headers = auth_headers(client, "alice")

    response = client.delete("/api/v1/chat/sessions/9999", headers=headers)
    assert response.status_code == 404
    assert response.json()["code"] == 40401


def test_generate_title_collapses_whitespace_and_truncates():
    assert session_service.generate_title("  如何\n调用   登录接口？ ") == "如何 调用 登录接口？"
    assert session_service.generate_title("") == session_service.DEFAULT_SESSION_TITLE
    title = session_service.generate_title("问题" * 30)
    assert title.endswith("…")
    assert len(title) == session_service.TITLE_MAX_LENGTH + 1


def test_update_title_from_question_only_for_default_title(db_session):
    user = add_user(db_session, "alice")
    default_session = ChatSession(user_id=user.id, title=session_service.DEFAULT_SESSION_TITLE)
    custom_session = ChatSession(user_id=user.id, title="已命名会话")
    db_session.add_all([default_session, custom_session])
    db_session.commit()

    session_service.update_title_from_question(db_session, default_session, "登录接口怎么调？")
    session_service.update_title_from_question(db_session, custom_session, "另一个问题")
    db_session.refresh(default_session)
    db_session.refresh(custom_session)
    assert default_session.title == "登录接口怎么调？"
    assert custom_session.title == "已命名会话"
