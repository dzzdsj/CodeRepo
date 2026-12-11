import asyncio
import json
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
from app.models.chunk import Chunk
from app.models.document import Document
from app.models.message import Message
from app.models.message_citation import MessageCitation
from app.models.session import ChatSession
from app.models.user import User
from app.services import indexing_service
from app.services.vector_store import reset_vector_stores


def add_user(session, username="alice", role="user") -> User:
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


def add_indexed_document(session, settings, file_name="doc.md", chunks=None, system="dev"):
    chunks = chunks or ["用户登录接口使用 JWT 鉴权，请求头携带 Authorization"]
    document = Document(
        source_id=None,
        file_name=file_name,
        file_path=f"/tmp/{file_name}",
        file_type="md",
        content_hash=f"hash-{file_name}",
        status="parsed",
        chunk_count=len(chunks),
    )
    session.add(document)
    session.commit()
    session.refresh(document)
    for index, content in enumerate(chunks):
        session.add(
            Chunk(
                document_id=document.id,
                chunk_index=index,
                content=content,
                source_type="upload",
                source_name=file_name,
                system_name=system,
                meta={
                    "document_id": document.id,
                    "doc_type": "md",
                    "system": system,
                    "file_name": file_name,
                },
            )
        )
    session.commit()
    indexing_service.index_document(session, document.id, settings)
    return document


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


def consume_sse(response) -> str:
    chunks = []
    for line in response.iter_lines():
        chunks.append(line)
    return "\n".join(chunks)


def test_stream_returns_tokens_and_persists_messages(client, db_session):
    user = add_user(db_session)
    add_indexed_document(db_session, get_settings(), chunks=["登录接口使用 JWT 鉴权"])
    session_id = client.post("/api/v1/chat/sessions", headers=auth_headers(client)).json()["data"]["id"]

    with client.stream(
        "POST",
        f"/api/v1/chat/sessions/{session_id}/messages:stream",
        headers=auth_headers(client),
        json={"question": "登录接口"},
    ) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        body = consume_sse(response)

    assert "data:" in body
    events = [
        json.loads(line[6:])
        for line in body.splitlines()
        if line.startswith("data: ")
    ]
    assert any("token" in event for event in events)
    assert events[-1].get("done") is True

    messages = db_session.query(Message).filter(Message.session_id == session_id).all()
    assert len(messages) == 2
    assert messages[0].role == "user"
    assert messages[1].role == "assistant"


def test_stream_fallback_when_no_relevant_results(client, db_session, monkeypatch):
    add_user(db_session)
    session_id = client.post("/api/v1/chat/sessions", headers=auth_headers(client)).json()["data"]["id"]

    monkeypatch.setattr(
        "app.services.retrieval_service.retrieve",
        lambda *args, **kwargs: type("O", (), {"fallback": True, "message": "未找到相关内容", "related": []})(),
    )

    with client.stream(
        "POST",
        f"/api/v1/chat/sessions/{session_id}/messages:stream",
        headers=auth_headers(client),
        json={"question": "完全不相关的问题"},
    ) as response:
        body = consume_sse(response)

    assert "未找到相关内容" in body


def test_stream_extracts_citations(client, db_session, monkeypatch):
    from app.providers.base import MockChatProvider
    from app.services import chat_service

    add_user(db_session)
    add_indexed_document(db_session, get_settings(), chunks=["登录接口使用 JWT 鉴权"])
    session_id = client.post("/api/v1/chat/sessions", headers=auth_headers(client)).json()["data"]["id"]

    monkeypatch.setattr(
        chat_service,
        "get_chat_provider",
        lambda settings: MockChatProvider(response="根据 [1] 的内容，登录需要 JWT 鉴权。"),
    )

    with client.stream(
        "POST",
        f"/api/v1/chat/sessions/{session_id}/messages:stream",
        headers=auth_headers(client),
        json={"question": "登录接口"},
    ) as response:
        body = consume_sse(response)

    events = [
        json.loads(line[6:])
        for line in body.splitlines()
        if line.startswith("data: ")
    ]
    citation_events = [event for event in events if "citations" in event]
    assert citation_events
    assert citation_events[-1]["citations"][0]["ref_no"] == 1


def test_client_disconnect_does_not_crash(client, db_session):
    add_user(db_session)
    add_indexed_document(db_session, get_settings(), chunks=["登录接口使用 JWT 鉴权"])
    session_id = client.post("/api/v1/chat/sessions", headers=auth_headers(client)).json()["data"]["id"]

    with client.stream(
        "POST",
        f"/api/v1/chat/sessions/{session_id}/messages:stream",
        headers=auth_headers(client),
        json={"question": "登录接口"},
    ) as response:
        assert response.status_code == 200


def test_stream_dedupes_repeated_citation_refs(client, db_session, monkeypatch):
    from app.providers.base import MockChatProvider
    from app.services import chat_service

    add_user(db_session)
    add_indexed_document(db_session, get_settings(), chunks=["登录接口使用 JWT 鉴权"])
    session_id = client.post("/api/v1/chat/sessions", headers=auth_headers(client)).json()["data"]["id"]

    monkeypatch.setattr(
        chat_service,
        "get_chat_provider",
        lambda settings: MockChatProvider(response="根据 [1] 与 [1] 以及 [9] 的内容作答。"),
    )

    with client.stream(
        "POST",
        f"/api/v1/chat/sessions/{session_id}/messages:stream",
        headers=auth_headers(client),
        json={"question": "登录接口"},
    ) as response:
        body = consume_sse(response)

    events = [
        json.loads(line[6:])
        for line in body.splitlines()
        if line.startswith("data: ")
    ]
    citation_events = [event for event in events if "citations" in event]
    assert len(citation_events[-1]["citations"]) == 1
    assert citation_events[-1]["citations"][0]["ref_no"] == 1


def test_history_messages_include_citation_sources(client, db_session, monkeypatch):
    from app.providers.base import MockChatProvider
    from app.services import chat_service

    add_user(db_session)
    add_indexed_document(db_session, get_settings(), chunks=["登录接口使用 JWT 鉴权"])
    session_id = client.post("/api/v1/chat/sessions", headers=auth_headers(client)).json()["data"]["id"]

    monkeypatch.setattr(
        chat_service,
        "get_chat_provider",
        lambda settings: MockChatProvider(response="根据 [1] 的内容作答。"),
    )
    with client.stream(
        "POST",
        f"/api/v1/chat/sessions/{session_id}/messages:stream",
        headers=auth_headers(client),
        json={"question": "登录接口"},
    ) as response:
        consume_sse(response)

    response = client.get(
        f"/api/v1/chat/sessions/{session_id}/messages", headers=auth_headers(client)
    )
    assert response.status_code == 200
    items = response.json()["data"]["items"]
    assistant = [item for item in items if item["role"] == "assistant"][-1]
    assert assistant["citations"]
    citation = assistant["citations"][0]
    assert citation["ref_no"] == 1
    assert citation["chunk_id"] > 0
    assert citation["title"] == "doc.md"
    assert citation["path"] == "/tmp/doc.md"


def test_regular_user_can_read_citation_chunk(client, db_session):
    add_user(db_session)
    add_indexed_document(db_session, get_settings(), chunks=["登录接口使用 JWT 鉴权"])
    chunk = db_session.query(Chunk).first()

    response = client.get(f"/api/v1/knowledge/chunks/{chunk.id}", headers=auth_headers(client))

    assert response.status_code == 200
    assert response.json()["data"]["content"] == "登录接口使用 JWT 鉴权"


HISTORY = [
    {"role": "user", "content": "介绍一下登录接口"},
    {"role": "assistant", "content": "登录接口使用 JWT 鉴权。"},
]


def test_rewrite_question_uses_history(monkeypatch):
    from app.providers.base import MockChatProvider
    from app.services import chat_service

    monkeypatch.setattr(
        chat_service,
        "get_chat_provider",
        lambda settings: MockChatProvider(response="登录接口如何调用？"),
    )

    result = asyncio.run(
        chat_service.rewrite_question(get_settings(), "它怎么调用？", HISTORY)
    )

    assert result == "登录接口如何调用？"


def test_rewrite_question_without_history_returns_original(monkeypatch):
    from app.services import chat_service

    class ExplodingProvider:
        async def chat(self, *args, **kwargs):
            raise AssertionError("无历史时不应调用模型")

    monkeypatch.setattr(chat_service, "get_chat_provider", lambda settings: ExplodingProvider())

    assert asyncio.run(chat_service.rewrite_question(get_settings(), "登录接口", [])) == "登录接口"


def test_rewrite_question_falls_back_on_provider_error(monkeypatch):
    from app.services import chat_service

    class BrokenProvider:
        async def chat(self, *args, **kwargs):
            raise RuntimeError("model down")

    monkeypatch.setattr(chat_service, "get_chat_provider", lambda settings: BrokenProvider())

    result = asyncio.run(chat_service.rewrite_question(get_settings(), "它怎么调用？", HISTORY))

    assert result == "它怎么调用？"


def test_rewrite_question_strips_quotes_and_falls_back_on_empty(monkeypatch):
    from app.providers.base import MockChatProvider
    from app.services import chat_service

    monkeypatch.setattr(
        chat_service,
        "get_chat_provider",
        lambda settings: MockChatProvider(response='“登录接口如何调用？”'),
    )
    assert (
        asyncio.run(chat_service.rewrite_question(get_settings(), "它怎么调用？", HISTORY))
        == "登录接口如何调用？"
    )

    monkeypatch.setattr(
        chat_service,
        "get_chat_provider",
        lambda settings: MockChatProvider(response="   "),
    )
    assert (
        asyncio.run(chat_service.rewrite_question(get_settings(), "它怎么调用？", HISTORY))
        == "它怎么调用？"
    )


def test_stream_uses_rewritten_question_for_retrieval(client, db_session, monkeypatch):
    from app.providers.base import MockChatProvider
    from app.services import chat_service, retrieval_service

    add_user(db_session)
    session_id = client.post(
        "/api/v1/chat/sessions", headers=auth_headers(client)
    ).json()["data"]["id"]
    db_session.add_all(
        [
            Message(session_id=session_id, role="user", content="介绍一下登录接口"),
            Message(session_id=session_id, role="assistant", content="登录接口使用 JWT 鉴权。"),
        ]
    )
    db_session.commit()

    captured: dict[str, str] = {}

    def fake_retrieve(db, settings, query, top_k=None, filters=None):
        captured["query"] = query
        return type(
            "Outcome", (), {"fallback": True, "message": "未找到相关内容", "related": []}
        )()

    monkeypatch.setattr(retrieval_service, "retrieve", fake_retrieve)
    monkeypatch.setattr(
        chat_service,
        "get_chat_provider",
        lambda settings: MockChatProvider(response="登录接口如何调用？"),
    )

    with client.stream(
        "POST",
        f"/api/v1/chat/sessions/{session_id}/messages:stream",
        headers=auth_headers(client),
        json={"question": "它怎么调用？"},
    ) as response:
        consume_sse(response)

    assert captured["query"] == "登录接口如何调用？"


class BrokenStreamProvider:
    async def chat(self, *args, **kwargs):
        return "unused"

    async def chat_stream(self, *args, **kwargs):
        raise RuntimeError("model down")
        yield ""


class HangingStreamProvider:
    async def chat(self, *args, **kwargs):
        return "unused"

    async def chat_stream(self, *args, **kwargs):
        await asyncio.sleep(1)
        yield "late"


def _stream_events(client, session_id: int, question: str) -> list[dict]:
    with client.stream(
        "POST",
        f"/api/v1/chat/sessions/{session_id}/messages:stream",
        headers=auth_headers(client),
        json={"question": question},
    ) as response:
        body = consume_sse(response)
    return [
        json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")
    ]


def test_rewrite_question_timeout_falls_back(monkeypatch):
    from app.services import chat_service

    class SlowProvider:
        async def chat(self, *args, **kwargs):
            await asyncio.sleep(0.5)

    monkeypatch.setattr(chat_service, "get_chat_provider", lambda settings: SlowProvider())
    settings = get_settings()
    original = settings.provider.timeout
    settings.provider.timeout = 0.02
    try:
        result = asyncio.run(
            chat_service.rewrite_question(settings, "它怎么调用？", HISTORY)
        )
    finally:
        settings.provider.timeout = original
    assert result == "它怎么调用？"


def test_stream_degrades_when_model_raises(client, db_session, monkeypatch):
    from app.services import chat_service

    add_user(db_session)
    add_indexed_document(db_session, get_settings(), chunks=["登录接口使用 JWT 鉴权"])
    session_id = client.post(
        "/api/v1/chat/sessions", headers=auth_headers(client)
    ).json()["data"]["id"]
    monkeypatch.setattr(
        chat_service, "get_chat_provider", lambda settings: BrokenStreamProvider()
    )

    events = _stream_events(client, session_id, "登录接口")

    assert any(event.get("degraded") for event in events)
    token_text = "".join(event.get("token", "") for event in events)
    assert chat_service.DEGRADED_NOTICE in token_text
    assert "登录接口使用 JWT 鉴权" in token_text

    history = client.get(
        f"/api/v1/chat/sessions/{session_id}/messages", headers=auth_headers(client)
    ).json()["data"]["items"]
    assistant = [item for item in history if item["role"] == "assistant"][-1]
    assert assistant["content"].startswith(chat_service.DEGRADED_NOTICE)
    assert assistant["citations"]


def test_stream_degrades_on_idle_timeout(client, db_session, monkeypatch):
    from app.services import chat_service

    add_user(db_session)
    add_indexed_document(db_session, get_settings(), chunks=["登录接口使用 JWT 鉴权"])
    session_id = client.post(
        "/api/v1/chat/sessions", headers=auth_headers(client)
    ).json()["data"]["id"]
    monkeypatch.setattr(
        chat_service, "get_chat_provider", lambda settings: HangingStreamProvider()
    )
    settings = get_settings()
    original = settings.provider.timeout
    settings.provider.timeout = 0.05
    try:
        events = _stream_events(client, session_id, "登录接口")
    finally:
        settings.provider.timeout = original

    assert any(event.get("degraded") for event in events)
    token_text = "".join(event.get("token", "") for event in events)
    assert chat_service.DEGRADED_NOTICE in token_text


def _seed_messages(session, session_id: int, contents: list[tuple[str, str]]) -> list[Message]:
    messages = [
        Message(session_id=session_id, role=role, content=content)
        for role, content in contents
    ]
    session.add_all(messages)
    session.commit()
    for message in messages:
        session.refresh(message)
    return messages


def _retry_events(client, message_id: int) -> tuple[int, list[dict]]:
    with client.stream(
        "POST",
        f"/api/v1/chat/messages/{message_id}:retry",
        headers=auth_headers(client),
    ) as response:
        status_code = response.status_code
        body = consume_sse(response)
    events = [
        json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")
    ]
    return status_code, events


def test_retry_regenerates_answer_and_citations(client, db_session, monkeypatch):
    from app.providers.base import MockChatProvider
    from app.services import chat_service

    add_user(db_session)
    add_indexed_document(db_session, get_settings(), chunks=["登录接口使用 JWT 鉴权"])
    session_id = client.post(
        "/api/v1/chat/sessions", headers=auth_headers(client)
    ).json()["data"]["id"]
    _, assistant = _seed_messages(
        db_session,
        session_id,
        [("user", "登录接口"), ("assistant", chat_service.DEGRADED_NOTICE)],
    )
    chunk = db_session.query(Chunk).first()
    db_session.add(
        MessageCitation(message_id=assistant.id, chunk_id=chunk.id, ref_no=9)
    )
    db_session.commit()

    monkeypatch.setattr(
        chat_service,
        "get_chat_provider",
        lambda settings: MockChatProvider(response="根据 [1] 的内容，登录需要 JWT 鉴权。"),
    )

    status_code, events = _retry_events(client, assistant.id)

    assert status_code == 200
    assert any("token" in event for event in events)
    assert events[-1].get("done") is True

    db_session.expire_all()
    messages = (
        db_session.query(Message)
        .filter(Message.session_id == session_id)
        .order_by(Message.id.asc())
        .all()
    )
    assert [message.role for message in messages] == ["user", "assistant"]
    assert messages[1].id == assistant.id
    assert messages[1].content == "根据 [1] 的内容，登录需要 JWT 鉴权。"

    citations = (
        db_session.query(MessageCitation)
        .filter(MessageCitation.message_id == assistant.id)
        .all()
    )
    assert [(item.ref_no, item.chunk_id) for item in citations] == [(1, chunk.id)]


def test_retry_uses_preceding_question_and_history(client, db_session, monkeypatch):
    from app.providers.base import MockChatProvider
    from app.services import chat_service, retrieval_service

    add_user(db_session)
    session_id = client.post(
        "/api/v1/chat/sessions", headers=auth_headers(client)
    ).json()["data"]["id"]
    messages = _seed_messages(
        db_session,
        session_id,
        [
            ("user", "介绍一下登录接口"),
            ("assistant", "登录接口使用 JWT 鉴权。"),
            ("user", "它怎么调用？"),
            ("assistant", "使用 POST 调用。"),
        ],
    )
    captured: dict[str, object] = {}

    async def fake_rewrite(settings, question, history):
        captured["question"] = question
        captured["history"] = history
        return question

    def fake_retrieve(db, settings, query, top_k=None, filters=None):
        captured["query"] = query
        return type(
            "Outcome", (), {"fallback": True, "message": "未找到相关内容", "related": []}
        )()

    monkeypatch.setattr(chat_service, "rewrite_question", fake_rewrite)
    monkeypatch.setattr(retrieval_service, "retrieve", fake_retrieve)
    monkeypatch.setattr(
        chat_service,
        "get_chat_provider",
        lambda settings: MockChatProvider(response="unused"),
    )

    _retry_events(client, messages[-1].id)

    assert captured["question"] == "它怎么调用？"
    assert captured["query"] == "它怎么调用？"
    assert captured["history"] == [
        {"role": "user", "content": "介绍一下登录接口"},
        {"role": "assistant", "content": "登录接口使用 JWT 鉴权。"},
    ]


def test_retry_rejects_user_message(client, db_session):
    add_user(db_session)
    session_id = client.post(
        "/api/v1/chat/sessions", headers=auth_headers(client)
    ).json()["data"]["id"]
    user_message, _ = _seed_messages(
        db_session, session_id, [("user", "登录接口"), ("assistant", "回答")]
    )

    response = client.post(
        f"/api/v1/chat/messages/{user_message.id}:retry", headers=auth_headers(client)
    )

    assert response.status_code == 400
    assert response.json()["code"] == 40002


def test_retry_missing_message_returns_404(client, db_session):
    add_user(db_session)

    response = client.post(
        "/api/v1/chat/messages/99999:retry", headers=auth_headers(client)
    )

    assert response.status_code == 404
    assert response.json()["code"] == 40401


def test_retry_forbidden_for_other_user(client, db_session):
    owner = add_user(db_session)
    add_user(db_session, username="bob", role="user")
    session_id = client.post(
        "/api/v1/chat/sessions", headers=auth_headers(client, username=owner.username)
    ).json()["data"]["id"]
    _, assistant = _seed_messages(
        db_session, session_id, [("user", "登录接口"), ("assistant", "回答")]
    )

    with client.stream(
        "POST",
        f"/api/v1/chat/messages/{assistant.id}:retry",
        headers=auth_headers(client, username="bob"),
    ) as response:
        assert response.status_code == 403


class CapturingStreamProvider:
    def __init__(self, response: str = "答案 [1]"):
        self.response = response
        self.messages: list[dict] | None = None

    async def chat(self, messages, **opts) -> str:
        return "unused"

    async def chat_stream(self, messages, **opts):
        self.messages = messages
        yield self.response


def test_stream_prompt_contains_retrieved_context(client, db_session, monkeypatch):
    from app.services import chat_service

    add_user(db_session)
    add_indexed_document(db_session, get_settings(), chunks=["登录接口使用 JWT 鉴权"])
    session_id = client.post(
        "/api/v1/chat/sessions", headers=auth_headers(client)
    ).json()["data"]["id"]
    provider = CapturingStreamProvider()
    monkeypatch.setattr(chat_service, "get_chat_provider", lambda settings: provider)

    _stream_events(client, session_id, "登录接口")

    assert provider.messages is not None
    prompt = provider.messages[-1]["content"]
    assert "资料上下文" in prompt
    assert "登录接口使用 JWT 鉴权" in prompt


def test_partial_answer_persisted_when_client_stops(client, db_session, monkeypatch):
    from app.providers.base import MockChatProvider
    from app.services import chat_service, session_service

    user = add_user(db_session)
    add_indexed_document(db_session, get_settings(), chunks=["登录接口使用 JWT 鉴权"])
    chat_session = session_service.create_session(db_session, user.id)
    monkeypatch.setattr(
        chat_service,
        "get_chat_provider",
        lambda settings: MockChatProvider(response="根据 [1] 的内容作答。"),
    )

    async def first_token_then_close() -> dict:
        generator = chat_service.stream_answer(
            db_session, get_settings(), chat_session, user, "登录接口"
        )
        first = await generator.__anext__()
        await generator.aclose()
        return first

    first = asyncio.run(first_token_then_close())
    assert "token" in first

    db_session.expire_all()
    messages = (
        db_session.query(Message)
        .filter(Message.session_id == chat_session.id)
        .order_by(Message.id.asc())
        .all()
    )
    assert [message.role for message in messages] == ["user", "assistant"]
    answer = messages[1].content
    assert answer.endswith(chat_service.INTERRUPTED_SUFFIX)
    assert answer.startswith("根据")


def test_retry_partial_answer_replaces_interrupted_content(client, db_session, monkeypatch):
    from app.providers.base import MockChatProvider
    from app.services import chat_service

    add_user(db_session)
    add_indexed_document(db_session, get_settings(), chunks=["登录接口使用 JWT 鉴权"])
    session_id = client.post(
        "/api/v1/chat/sessions", headers=auth_headers(client)
    ).json()["data"]["id"]
    _, assistant = _seed_messages(
        db_session,
        session_id,
        [("user", "登录接口"), ("assistant", f"根据 [1]{chat_service.INTERRUPTED_SUFFIX}")],
    )
    monkeypatch.setattr(
        chat_service,
        "get_chat_provider",
        lambda settings: MockChatProvider(response="完整回答 [1]"),
    )

    status_code, events = _retry_events(client, assistant.id)

    assert status_code == 200
    assert any("token" in event for event in events)
    db_session.expire_all()
    updated = db_session.get(Message, assistant.id)
    assert updated is not None
    assert updated.content == "完整回答 [1]"
