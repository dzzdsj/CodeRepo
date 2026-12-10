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
from app.models.document import Document
from app.models.user import User
from app.providers.factory import get_embedding_provider
from app.services import table_design_parser
from app.services.vector_store import get_vector_store, reset_vector_stores

DDL_DOC = """
-- 用户表
CREATE TABLE users (
    id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,  -- 主键
    username      VARCHAR(64) NOT NULL,                    -- 用户名
    role          VARCHAR(16) NOT NULL DEFAULT 'user' COMMENT '角色',
    PRIMARY KEY (id),
    UNIQUE KEY uk_users_username (username)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ===== 订单 =====
CREATE TABLE orders (
    id          BIGINT UNSIGNED NOT NULL,
    user_id     BIGINT UNSIGNED NOT NULL COMMENT '用户 ID',
    amount      DECIMAL(10,2) NOT NULL COMMENT '金额',
    PRIMARY KEY (id)
) ENGINE=InnoDB COMMENT='订单表';
"""

MARKDOWN_DOC = """
### users 用户表

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | BIGINT | 主键 |
| username | VARCHAR(64) | 用户名 |

### orders（订单表）

| 字段名 | 数据类型 | 备注 |
| --- | --- | --- |
| id | BIGINT | 主键 |
| user_id | BIGINT | 用户 ID |
"""


def test_parse_sql_tables_keeps_fields_and_comments():
    tables = table_design_parser.parse_tables(DDL_DOC)

    assert [table.name for table in tables] == ["users", "orders"]
    users = tables[0]
    assert users.comment == "用户表"
    assert [field.name for field in users.fields] == ["id", "username", "role"]
    assert users.fields[0].comment == "主键"
    assert users.fields[1].type == "VARCHAR(64)"
    assert users.fields[2].comment == "角色"

    orders = tables[1]
    assert orders.comment == "订单表"
    assert orders.fields[2].name == "amount"
    assert orders.fields[2].type == "DECIMAL(10,2)"
    assert orders.fields[2].comment == "金额"


def test_parse_markdown_tables_uses_heading_as_table_name():
    tables = table_design_parser.parse_tables(MARKDOWN_DOC)

    assert [table.name for table in tables] == ["users", "orders"]
    assert [field.name for field in tables[0].fields] == ["id", "username"]
    assert tables[0].fields[1].comment == "用户名"
    assert tables[1].fields[1].comment == "用户 ID"


def test_plain_markdown_is_not_treated_as_table_design():
    text = "# 说明\n\n| 参数 | 说明 |\n| --- | --- |\n| a | b |\n\n普通段落内容"

    assert table_design_parser.parse_tables(text) == []


def test_render_table_contains_name_fields_and_comments():
    table = table_design_parser.parse_tables(DDL_DOC)[0]

    rendered = table_design_parser.render_table(table)

    assert "表名：users" in rendered
    assert "表注释：用户表" in rendered
    assert "- username（VARCHAR(64)）：用户名" in rendered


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


@pytest.fixture(autouse=True)
def clean_vector_store():
    reset_vector_stores()
    yield
    reset_vector_stores()


@pytest.fixture
def client(tmp_path, monkeypatch) -> Iterator[TestClient]:
    monkeypatch.setenv("APP__DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("APP__SECURITY__SECRET_KEY", "test-secret-key-at-least-32-bytes-long")
    monkeypatch.setenv("APP__VECTOR_STORE__BACKEND", "memory")
    monkeypatch.setenv("APP__SCHEDULER__ENABLED", "false")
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


def auth_headers(client) -> dict[str, str]:
    token = client.post(
        "/api/v1/auth/login", json={"username": "admin", "password": "password123"}
    ).json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_parse_table_design_document_creates_one_chunk_per_table(
    client, db_session, tmp_path
):
    add_admin(db_session)
    file_path = tmp_path / "schema.md"
    file_path.write_text(DDL_DOC, encoding="utf-8")
    document = Document(
        source_id=None,
        file_name="schema.md",
        file_path=str(file_path),
        file_type="md",
        content_hash="hash",
        status="pending",
        chunk_count=0,
    )
    db_session.add(document)
    db_session.commit()
    db_session.refresh(document)

    response = client.post(
        f"/api/v1/knowledge/documents/{document.id}/parse",
        headers=auth_headers(client),
    )
    assert response.status_code == 200
    assert response.json()["data"]["status"] == "parsed"
    assert response.json()["data"]["chunk_count"] == 2

    chunks = client.get(
        f"/api/v1/knowledge/documents/{document.id}/chunks",
        headers=auth_headers(client),
    ).json()["data"]["items"]
    assert len(chunks) == 2
    assert [chunk["metadata"]["table_name"] for chunk in chunks] == ["users", "orders"]
    assert all(chunk["metadata"]["doc_type"] == "table" for chunk in chunks)
    assert chunks[0]["metadata"]["field_count"] == 3

    users_content = chunks[0]["content"]
    assert "表名：users" in users_content
    assert "username" in users_content
    assert "用户名" in users_content


def test_table_chunks_are_searchable_by_table_name(client, db_session, tmp_path):
    add_admin(db_session)
    file_path = tmp_path / "schema.md"
    file_path.write_text(DDL_DOC, encoding="utf-8")
    document = Document(
        source_id=None,
        file_name="schema.md",
        file_path=str(file_path),
        file_type="md",
        content_hash="hash",
        status="pending",
        chunk_count=0,
    )
    db_session.add(document)
    db_session.commit()
    db_session.refresh(document)

    headers = auth_headers(client)
    client.post(f"/api/v1/knowledge/documents/{document.id}/parse", headers=headers)
    indexed = client.post(f"/api/v1/knowledge/documents/{document.id}/index", headers=headers)
    assert indexed.status_code == 200
    assert indexed.json()["data"]["status"] == "indexed"

    settings = get_settings()
    embedding = get_embedding_provider(settings).embed(["users 用户名"])[0]
    results = get_vector_store(settings).query(embedding=embedding, top_k=1)

    assert results
    assert results[0]["metadata"]["table_name"] == "users"
    assert "用户名" in results[0]["document"]
