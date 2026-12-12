from collections.abc import Iterator
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import get_db
from app.core.config import get_settings
from app.core.security import hash_password
from app.db.base import Base
from app.db.session import get_engine
from app.main import app
from app.models.feedback import Feedback
from app.models.message import Message
from app.models.proxy_audit import ProxyAudit
from app.models.session import ChatSession
from app.models.stats_daily import StatsDaily
from app.models.unanswerable import UnanswerablePool
from app.models.user import User
from app.services import stats_service
from app.services.vector_store import reset_vector_stores

STAT_DATE = date(2026, 12, 10)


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


def seed_day_data(session: Session) -> None:
    alice = add_user(session, "alice")
    bob = add_user(session, "bob")

    session_one = ChatSession(user_id=alice.id, title="会话一")
    session_two = ChatSession(user_id=bob.id, title="会话二")
    session.add_all([session_one, session_two])
    session.commit()
    session.refresh(session_one)
    session.refresh(session_two)

    morning = datetime(2026, 12, 10, 2, 0)
    session.add_all(
        [
            Message(
                session_id=session_one.id,
                role="user",
                content="问题一",
                created_at=morning,
            ),
            Message(
                session_id=session_one.id,
                role="assistant",
                content="回答一",
                created_at=morning,
            ),
            Message(
                session_id=session_two.id,
                role="user",
                content="问题二",
                created_at=morning,
            ),
            Message(
                session_id=session_two.id,
                role="assistant",
                content="回答二",
                created_at=morning,
            ),
            # 窗口外数据，不应计入 2026-12-10
            Message(
                session_id=session_one.id,
                role="user",
                content="次日问题",
                created_at=datetime(2026, 12, 11, 2, 0),
            ),
        ]
    )
    session.commit()

    assistant_messages = (
        session.execute(
            select(Message).where(Message.role == "assistant").order_by(Message.id.asc())
        )
        .scalars()
        .all()
    )
    session.add_all(
        [
            Feedback(
                message_id=assistant_messages[0].id,
                user_id=alice.id,
                type="up",
                created_at=morning,
            ),
            Feedback(
                message_id=assistant_messages[1].id,
                user_id=bob.id,
                type="down",
                reason="inaccurate",
                created_at=morning,
            ),
            UnanswerablePool(question="未命中问题", created_at=morning),
        ]
    )
    session.add_all(
        [
            ProxyAudit(
                user_id=alice.id,
                env_id=1,
                endpoint_id=1,
                method="GET",
                path="/pets",
                req_param_keys=[],
                resp_status=200,
                latency_ms=12,
                created_at=morning,
            ),
            ProxyAudit(
                user_id=bob.id,
                env_id=1,
                endpoint_id=1,
                method="POST",
                path="/pets",
                req_param_keys=[],
                resp_status=201,
                latency_ms=18,
                created_at=morning,
            ),
            ProxyAudit(
                user_id=alice.id,
                env_id=1,
                endpoint_id=2,
                method="GET",
                path="/missing",
                req_param_keys=[],
                resp_status=500,
                latency_ms=30,
                created_at=morning,
            ),
        ]
    )
    session.commit()


def test_aggregate_day_matches_detail_tables(client, db_session):
    seed_day_data(db_session)
    settings = get_settings()

    item = stats_service.aggregate_day(db_session, settings, STAT_DATE)
    assert item.qa_count == 2
    assert item.active_users == 2
    assert item.satisfaction == 0.5
    assert item.unanswerable_cnt == 1
    assert item.invoke_count == 3
    assert item.invoke_success_rate == 0.6667

    # 与明细表对账
    detail_count = len(
        db_session.execute(
            select(Message).where(
                Message.role == "user",
                Message.created_at >= datetime(2026, 12, 9, 16, 0),
                Message.created_at <= datetime(2026, 12, 10, 15, 59, 59, 999999),
            )
        ).all()
    )
    assert detail_count == item.qa_count

    # 重复聚合幂等更新同一条日统计
    again = stats_service.aggregate_and_store(db_session, settings, STAT_DATE)
    assert again.id == item.id
    rows = db_session.execute(select(StatsDaily)).scalars().all()
    assert len(rows) == 1


def test_overview_endpoint(client, db_session):
    add_user(db_session, "admin", "admin")
    seed_day_data(db_session)
    stats_service.aggregate_day(db_session, get_settings(), STAT_DATE)
    headers = auth_headers(client, "admin")

    response = client.get(
        "/api/v1/stats/overview",
        headers=headers,
        params={
            "start_date": STAT_DATE.isoformat(),
            "end_date": STAT_DATE.isoformat(),
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["start_date"] == STAT_DATE.isoformat()
    assert data["totals"]["qa_count"] == 2
    assert data["totals"]["active_users"] == 2
    assert data["totals"]["satisfaction"] == 0.5
    assert data["totals"]["unanswerable_cnt"] == 1
    assert data["totals"]["invoke_count"] == 3
    assert data["totals"]["invoke_success_rate"] == 0.6667

    assert len(data["trend"]) == 1
    assert data["trend"][0]["stat_date"] == STAT_DATE.isoformat()
    assert data["unanswerable_top"] == [{"question": "未命中问题", "count": 1}]
    assert data["failed_endpoints"] == [
        {"method": "GET", "path": "/missing", "count": 1, "last_status": 500}
    ]

    invalid = client.get(
        "/api/v1/stats/overview",
        headers=headers,
        params={"start_date": "2026-12-11", "end_date": "2026-12-10"},
    )
    assert invalid.status_code == 400
    assert invalid.json()["code"] == 40001


def test_manual_aggregate_endpoint_and_permissions(client, db_session):
    add_user(db_session, "admin", "admin")
    alice = add_user(db_session, "alice")
    chat_session = ChatSession(user_id=alice.id, title="会话")
    db_session.add(chat_session)
    db_session.commit()
    db_session.refresh(chat_session)
    db_session.add(
        Message(
            session_id=chat_session.id,
            role="user",
            content="问题",
            created_at=datetime(2026, 12, 10, 2, 0),
        )
    )
    db_session.commit()

    admin_headers = auth_headers(client, "admin")
    response = client.post(
        "/api/v1/stats/aggregate",
        headers=admin_headers,
        params={"stat_date": STAT_DATE.isoformat()},
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["stat_date"] == STAT_DATE.isoformat()
    assert data["qa_count"] == 1
    assert data["invoke_count"] == 0
    assert data["satisfaction"] is None
    assert data["invoke_success_rate"] is None

    forbidden = client.post(
        "/api/v1/stats/aggregate", headers=auth_headers(client, "alice")
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["code"] == 40301
