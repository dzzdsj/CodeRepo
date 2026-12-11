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
from app.models.feedback import Feedback
from app.models.message import Message
from app.models.session import ChatSession
from app.models.user import User


def add_user(session, username="alice") -> User:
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


def auth_headers(client, username="alice") -> dict:
    token = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": "password123"},
    ).json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


def add_session_with_message(session, user, content="回答内容") -> tuple[ChatSession, Message]:
    chat_session = ChatSession(user_id=user.id, title="会话")
    session.add(chat_session)
    session.commit()
    session.refresh(chat_session)
    message = Message(session_id=chat_session.id, role="assistant", content=content)
    session.add(message)
    session.commit()
    session.refresh(message)
    return chat_session, message


def test_submit_feedback_creates_record(client, db_session):
    add_user(db_session)
    _, message = add_session_with_message(db_session, db_session.query(User).first())
    headers = auth_headers(client)

    response = client.post(
        "/api/v1/feedback",
        headers=headers,
        json={"message_id": message.id, "type": "up"},
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["message_id"] == message.id
    assert data["type"] == "up"
    assert data["id"] > 0


def test_submit_feedback_updates_same_message(client, db_session):
    add_user(db_session)
    _, message = add_session_with_message(db_session, db_session.query(User).first())
    headers = auth_headers(client)

    first = client.post(
        "/api/v1/feedback",
        headers=headers,
        json={"message_id": message.id, "type": "up"},
    ).json()["data"]
    second = client.post(
        "/api/v1/feedback",
        headers=headers,
        json={
            "message_id": message.id,
            "type": "down",
            "reason": "inaccurate",
            "text": "答案与文档不符",
        },
    ).json()["data"]

    assert second["id"] == first["id"]
    assert second["type"] == "down"
    assert second["reason"] == "inaccurate"
    assert second["text"] == "答案与文档不符"
    assert db_session.query(Feedback).filter_by(message_id=message.id).count() == 1


def test_history_messages_include_user_feedback(client, db_session):
    user = add_user(db_session)
    chat_session, message = add_session_with_message(db_session, user)
    headers = auth_headers(client)
    client.post(
        "/api/v1/feedback",
        headers=headers,
        json={"message_id": message.id, "type": "correction", "text": "应返回 401"},
    )

    response = client.get(
        f"/api/v1/chat/sessions/{chat_session.id}/messages", headers=headers
    )

    assert response.status_code == 200
    items = response.json()["data"]["items"]
    assert items[0]["feedback"]["type"] == "correction"
    assert items[0]["feedback"]["text"] == "应返回 401"


def test_feedback_on_other_user_message_forbidden(client, db_session):
    alice = add_user(db_session, "alice")
    bob = add_user(db_session, "bob")
    _, bob_message = add_session_with_message(db_session, bob)

    response = client.post(
        "/api/v1/feedback",
        headers=auth_headers(client, "alice"),
        json={"message_id": bob_message.id, "type": "up"},
    )

    assert alice.id != bob.id
    assert response.status_code == 403
    assert response.json()["code"] == 40301


def test_feedback_missing_message_returns_not_found(client, db_session):
    add_user(db_session)

    response = client.post(
        "/api/v1/feedback",
        headers=auth_headers(client),
        json={"message_id": 9999, "type": "up"},
    )

    assert response.status_code == 404
    assert response.json()["code"] == 40401


def test_feedback_invalid_type_returns_400(client, db_session):
    add_user(db_session)
    _, message = add_session_with_message(db_session, db_session.query(User).first())

    response = client.post(
        "/api/v1/feedback",
        headers=auth_headers(client),
        json={"message_id": message.id, "type": "unknown"},
    )

    assert response.status_code == 400
    assert response.json()["code"] == 40001
