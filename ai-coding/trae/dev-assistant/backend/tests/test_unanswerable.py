from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import get_db
from app.core.config import get_settings
from app.core.security import hash_password
from app.db.base import Base
from app.db.session import get_engine
from app.main import app
from app.models.knowledge_source import KnowledgeSource
from app.models.user import User
from app.services import unanswerable_service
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


def add_user(session: Session, username: str = "alice", role: str = "user") -> User:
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


def auth_headers(client: TestClient, username: str = "alice") -> dict[str, str]:
    token = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": "password123"},
    ).json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


def consume_sse(response) -> str:  # noqa: ANN001
    return "\n".join(line for line in response.iter_lines())


def test_fallback_question_enters_pool(client, db_session, monkeypatch):
    add_user(db_session, "admin", "admin")
    headers = auth_headers(client, "admin")
    session_id = client.post("/api/v1/chat/sessions", headers=headers).json()["data"]["id"]

    monkeypatch.setattr(
        "app.services.retrieval_service.retrieve",
        lambda *args, **kwargs: type(
            "Outcome",
            (),
            {"fallback": True, "message": "未找到相关内容", "related": []},
        )(),
    )

    with client.stream(
        "POST",
        f"/api/v1/chat/sessions/{session_id}/messages:stream",
        headers=headers,
        json={"question": "内部报销流程怎么走"},
    ) as response:
        body = consume_sse(response)

    assert "未找到相关内容" in body

    items = client.get("/api/v1/feedback/unanswerable", headers=headers).json()["data"]
    assert items["total"] == 1
    item = items["items"][0]
    assert item["question"] == "内部报销流程怎么走"
    assert item["status"] == "pending"
    assert item["message_id"] is not None
    assert item["handled_by_name"] is None


def test_record_deduplicates_by_message_id(db_session):
    add_user(db_session)
    first = unanswerable_service.record(db_session, "重复问题", message_id=999)
    second = unanswerable_service.record(db_session, "重复问题", message_id=999)
    assert first is not None and second is not None
    assert first.id == second.id


def test_list_filter_update_and_permissions(client, db_session):
    add_user(db_session, "admin", "admin")
    add_user(db_session, "alice", "user")
    source = KnowledgeSource(
        name="报销制度", source_type="upload", config={}, status="active"
    )
    db_session.add(source)
    db_session.commit()
    db_session.refresh(source)

    for question in ["报销流程怎么走", "VPN 无法连接", "报销单在哪里下载"]:
        unanswerable_service.record(db_session, question)

    admin_headers = auth_headers(client, "admin")
    filtered = client.get(
        "/api/v1/feedback/unanswerable",
        headers=admin_headers,
        params={"status": "pending", "keyword": "报销"},
    ).json()["data"]
    assert filtered["total"] == 2

    forbidden = client.get(
        "/api/v1/feedback/unanswerable", headers=auth_headers(client, "alice")
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["code"] == 40301

    target = filtered["items"][0]
    handling = client.put(
        f"/api/v1/feedback/unanswerable/{target['id']}",
        headers=admin_headers,
        json={"status": "handling"},
    )
    assert handling.status_code == 200, handling.text
    handled = handling.json()["data"]
    assert handled["status"] == "handling"
    assert handled["handled_by_name"] == "admin"
    assert handled["handled_at"] is not None

    resolved = client.put(
        f"/api/v1/feedback/unanswerable/{target['id']}",
        headers=admin_headers,
        json={"status": "resolved", "resolved_source_id": source.id},
    )
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["data"]["resolved_source_name"] == "报销制度"

    reopened = client.put(
        f"/api/v1/feedback/unanswerable/{target['id']}",
        headers=admin_headers,
        json={"status": "pending"},
    )
    assert reopened.status_code == 200
    payload = reopened.json()["data"]
    assert payload["status"] == "pending"
    assert payload["handled_by"] is None
    assert payload["resolved_source_id"] is None

    invalid_source = client.put(
        f"/api/v1/feedback/unanswerable/{target['id']}",
        headers=admin_headers,
        json={"status": "resolved", "resolved_source_id": 99999},
    )
    assert invalid_source.status_code == 404
    assert invalid_source.json()["code"] == 40401
