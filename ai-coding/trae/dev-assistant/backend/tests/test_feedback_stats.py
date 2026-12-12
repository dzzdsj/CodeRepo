from collections.abc import Iterator
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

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
from app.services.vector_store import reset_vector_stores


@pytest.fixture(autouse=True)
def clean_vector_store():
    reset_vector_stores()
    yield
    reset_vector_stores()
    get_settings.cache_clear()


@pytest.fixture
def client(tmp_path, monkeypatch) -> Iterator[TestClient]:
    monkeypatch.setenv("APP__DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("APP__VECTOR_STORE__BACKEND", "memory")
    monkeypatch.setenv("APP__PROVIDER__CHAT_PROVIDER", "mock")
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
def db_session(client) -> Iterator[Session]:
    session = sessionmaker(bind=get_engine())()
    try:
        yield session
    finally:
        session.close()


def add_user(session: Session, username: str, role: str = "user") -> User:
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


def auth_headers(client: TestClient, username: str) -> dict[str, str]:
    token = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": "password123"},
    ).json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


def seed_feedback(
    session: Session,
    user: User,
    *,
    question: str,
    answer: str,
    feedback_type: str,
    reason: str | None = None,
    text: str | None = None,
) -> int:
    chat_session = ChatSession(user_id=user.id, title=question)
    session.add(chat_session)
    session.commit()
    session.refresh(chat_session)
    session.add(Message(session_id=chat_session.id, role="user", content=question))
    assistant = Message(session_id=chat_session.id, role="assistant", content=answer)
    session.add(assistant)
    session.commit()
    session.refresh(assistant)
    session.add(
        Feedback(
            message_id=assistant.id,
            user_id=user.id,
            type=feedback_type,
            reason=reason,
            text=text,
        )
    )
    session.commit()
    return assistant.id


def test_feedback_stats_and_corrections(client, db_session):
    add_user(db_session, "admin", "admin")
    alice = add_user(db_session, "alice")
    bob = add_user(db_session, "bob")
    carol = add_user(db_session, "carol")

    seed_feedback(
        db_session,
        alice,
        question="VPN 怎么连",
        answer="使用客户端连接即可。",
        feedback_type="correction",
        reason="incomplete",
        text="应补充客户端下载地址与审批节点",
    )
    seed_feedback(
        db_session,
        bob,
        question="怎么申请报销",
        answer="请联系财务。",
        feedback_type="up",
    )
    seed_feedback(
        db_session,
        carol,
        question="密码忘了怎么办",
        answer="请重置密码。",
        feedback_type="down",
        reason="inaccurate",
    )

    admin_headers = auth_headers(client, "admin")
    stats = client.get("/api/v1/feedback/stats", headers=admin_headers)
    assert stats.status_code == 200, stats.text
    data = stats.json()["data"]
    assert data["total"] == 3
    assert data["by_type"] == {"up": 1, "down": 1, "correction": 1}
    assert data["corrections"] == 1
    reasons = {item["reason"]: item["count"] for item in data["by_reason"]}
    assert reasons == {"incomplete": 1, "inaccurate": 1}

    corrections = client.get(
        "/api/v1/feedback/corrections", headers=admin_headers
    ).json()["data"]
    assert corrections["total"] == 1
    item = corrections["items"][0]
    assert item["question"] == "VPN 怎么连"
    assert item["answer"] == "使用客户端连接即可。"
    assert item["reason"] == "incomplete"
    assert item["text"] == "应补充客户端下载地址与审批节点"
    assert item["username"] == "alice"
    assert item["needs_improvement"] is True

    future = (date.today() + timedelta(days=1)).isoformat()
    empty = client.get(
        "/api/v1/feedback/stats",
        headers=admin_headers,
        params={"start_date": future},
    ).json()["data"]
    assert empty["total"] == 0

    past = (date.today() - timedelta(days=2)).isoformat()
    ranged = client.get(
        "/api/v1/feedback/stats",
        headers=admin_headers,
        params={"start_date": past, "end_date": date.today().isoformat()},
    ).json()["data"]
    assert ranged["total"] == 3

    forbidden = client.get(
        "/api/v1/feedback/stats", headers=auth_headers(client, "alice")
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["code"] == 40301
