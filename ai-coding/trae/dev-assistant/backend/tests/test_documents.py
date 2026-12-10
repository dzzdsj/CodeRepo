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


def add_document(session, *, file_name="doc.md", status="indexed", chunk_count=2) -> Document:
    document = Document(
        source_id=1,
        file_name=file_name,
        file_path=f"/data/{file_name}",
        file_type=file_name.rsplit(".", 1)[-1],
        content_hash=file_name,
        status=status,
        chunk_count=chunk_count,
    )
    session.add(document)
    session.commit()
    session.refresh(document)
    return document


def add_chunk(session, document_id: int, index: int, hit_count: int = 0) -> Chunk:
    chunk = Chunk(
        document_id=document_id,
        chunk_index=index,
        content=f"chunk-{index}",
        source_type="upload",
        source_name="upload-dir",
        system_name="dev-assistant",
        meta={"page": index},
        hit_count=hit_count,
    )
    session.add(chunk)
    session.commit()
    session.refresh(chunk)
    return chunk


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


def login(client):
    return client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "password123"},
    )


def auth_headers(client):
    return {"Authorization": f"Bearer {login(client).json()['data']['access_token']}"}


def test_list_documents_requires_admin(client):
    assert client.get("/api/v1/knowledge/documents").status_code == 401


def test_admin_can_list_and_get_documents(client, db_session):
    add_admin(db_session)
    document = add_document(db_session)
    headers = auth_headers(client)

    listed = client.get("/api/v1/knowledge/documents", headers=headers)
    assert listed.status_code == 200
    assert listed.json()["data"]["total"] == 1
    assert listed.json()["data"]["items"][0]["file_name"] == document.file_name

    detail = client.get(f"/api/v1/knowledge/documents/{document.id}", headers=headers)
    assert detail.json()["data"]["file_path"] == document.file_path


def test_admin_can_list_chunks_and_view_chunk_detail(client, db_session):
    add_admin(db_session)
    document = add_document(db_session)
    chunk = add_chunk(db_session, document.id, 0, hit_count=3)
    headers = auth_headers(client)

    chunks = client.get(f"/api/v1/knowledge/documents/{document.id}/chunks", headers=headers)
    assert chunks.status_code == 200
    assert chunks.json()["data"]["total"] == 1
    assert chunks.json()["data"]["items"][0]["hit_count"] == 3

    detail = client.get(f"/api/v1/knowledge/chunks/{chunk.id}", headers=headers)
    assert detail.json()["data"]["content"] == "chunk-0"
    assert detail.json()["data"]["metadata"]["page"] == 0


def test_missing_document_and_chunk_return_404(client, db_session):
    add_admin(db_session)
    headers = auth_headers(client)
    assert client.get("/api/v1/knowledge/documents/999", headers=headers).status_code == 404
    assert client.get("/api/v1/knowledge/documents/999/chunks", headers=headers).status_code == 404
    assert client.get("/api/v1/knowledge/chunks/999", headers=headers).status_code == 404
