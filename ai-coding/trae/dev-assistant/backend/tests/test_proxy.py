import hashlib
import json
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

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
from app.models.api_endpoint import ApiEndpoint
from app.models.chunk import Chunk
from app.models.document import Document
from app.models.environment import Environment
from app.models.proxy_audit import ProxyAudit
from app.models.user import User


class _Handler(BaseHTTPRequestHandler):
    calls: list[dict] = []

    def log_message(self, *args) -> None:  # noqa: ANN002
        return

    def _send(self, status: int, payload: bytes, content_type: str, extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        _Handler.calls.append({"method": "GET", "path": parsed.path, "headers": dict(self.headers)})
        if parsed.path.startswith("/slow"):
            time.sleep(2.5)
        if parsed.path.startswith("/large"):
            self._send(200, b"x" * 4096, "text/plain")
            return
        body = json.dumps(
            {
                "id": 1,
                "owner_phone": "13800138000",
                "id_card": "110101199001011234",
                "token": "abc-token",
                "email": "alice@example.com",
            }
        )
        self._send(200, body.encode("utf-8"), "application/json", {"Set-Cookie": "sid=secret"})

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length).decode("utf-8")
        _Handler.calls.append(
            {"method": "POST", "path": self.path, "headers": dict(self.headers), "body": raw}
        )
        body = json.dumps({"received": json.loads(raw or "{}")})
        self._send(201, body.encode("utf-8"), "application/json")


@pytest.fixture(autouse=True)
def reset_server_calls() -> Iterator[None]:
    _Handler.calls = []
    yield


@pytest.fixture
def http_server() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def client(tmp_path, monkeypatch) -> Iterator[TestClient]:
    monkeypatch.setenv("APP__DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("APP__SECURITY__SECRET_KEY", "test-secret-key-at-least-32-bytes-long")
    monkeypatch.setenv("APP__SECURITY__ENCRYPTION_KEY", "test-encryption-key")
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
    get_settings.cache_clear()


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


def auth_headers(client: TestClient, username: str = "admin") -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/login", json={"username": username, "password": "password123"}
    )
    return {"Authorization": f"Bearer {response.json()['data']['access_token']}"}


def seed_endpoint(
    session: Session,
    *,
    method: str = "GET",
    path: str = "/pets/{petId}",
    summary: str = "查询宠物详情",
    parameters: list[dict] | None = None,
) -> ApiEndpoint:
    document = session.execute(select(Document)).scalars().first()
    if document is None:
        document = Document(
            source_id=None,
            file_name="petstore.yaml",
            file_path="/tmp/petstore.yaml",
            file_type="yaml",
            content_hash="hash-petstore",
            status="indexed",
        )
        session.add(document)
        session.commit()
        session.refresh(document)
    endpoint = ApiEndpoint(
        document_id=document.id,
        system="petstore",
        method=method,
        path=path,
        summary=summary,
        description="返回宠物信息",
        parameters=parameters
        if parameters is not None
        else [
            {"name": "petId", "in": "path", "required": True, "type": "integer"},
            {"name": "verbose", "in": "query", "required": False, "type": "boolean"},
        ],
        responses={"200": "ok"},
        errors=[{"code": "404", "description": "not found"}],
        examples={},
    )
    session.add(endpoint)
    session.commit()
    session.refresh(endpoint)
    return endpoint


def create_environment(
    client: TestClient,
    headers: dict[str, str],
    base_url: str,
    *,
    name: str = "test-env",
    allow_methods: list[str] | None = None,
    credential: dict | None = None,
) -> int:
    response = client.post(
        "/api/v1/proxy/environments",
        headers=headers,
        json={
            "name": name,
            "base_url": base_url,
            "allow_methods": allow_methods or ["GET"],
            "credential": credential or {"headers": {"X-Test-Token": "super-secret-token"}},
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]["id"]


def add_whitelist(
    client: TestClient, headers: dict[str, str], env_id: int, path_pattern: str, methods: list[str]
) -> None:
    response = client.post(
        f"/api/v1/proxy/environments/{env_id}/whitelist",
        headers=headers,
        json={"domain": "127.0.0.1", "path_pattern": path_pattern, "methods": methods},
    )
    assert response.status_code == 201, response.text


def test_environment_credential_is_encrypted_and_masked(client, db_session):
    add_user(db_session, "admin", "admin")
    add_user(db_session, "normal", "user")
    headers = auth_headers(client)

    response = client.post(
        "/api/v1/proxy/environments",
        headers=headers,
        json={
            "name": "dev",
            "base_url": "http://127.0.0.1:9000",
            "allow_methods": ["GET", "POST"],
            "credential": {
                "headers": {"X-Test-Token": "super-secret-token"},
                "query": {"api_key": "secret-key"},
            },
        },
    )
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["credential_masked"] == "******"
    assert data["credential_configured"] is True
    assert "credential" not in data

    environment = db_session.execute(select(Environment)).scalars().one()
    assert "super-secret-token" not in environment.credential_encrypted
    assert "secret-key" not in environment.credential_encrypted
    assert environment.credential_nonce

    listed = client.get("/api/v1/proxy/environments", headers=headers).json()["data"]
    assert listed[0]["credential_masked"] == "******"
    assert "super-secret-token" not in json.dumps(listed)

    forbidden = client.post(
        "/api/v1/proxy/environments",
        headers=auth_headers(client, "normal"),
        json={"name": "x", "base_url": "http://127.0.0.1:9000"},
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["code"] == 40301


def test_whitelist_denies_unlisted_target(client, db_session, http_server):
    add_user(db_session, "admin", "admin")
    headers = auth_headers(client)
    endpoint = seed_endpoint(db_session)
    env_id = create_environment(client, headers, http_server)

    response = client.post(
        f"/api/v1/proxy/endpoints/{endpoint.id}/invoke",
        headers=headers,
        json={"env_id": env_id, "params": {"path": {"petId": 1}}},
    )
    assert response.status_code == 403, response.text
    assert response.json()["code"] == 40310


def test_invoke_injects_credential_and_desensitizes(client, db_session, http_server):
    add_user(db_session, "admin", "admin")
    headers = auth_headers(client)
    endpoint = seed_endpoint(db_session)
    env_id = create_environment(client, headers, http_server)
    add_whitelist(client, headers, env_id, "/pets", ["GET"])

    response = client.post(
        f"/api/v1/proxy/endpoints/{endpoint.id}/invoke",
        headers=headers,
        json={
            "env_id": env_id,
            "params": {"path": {"petId": 7}, "query": {"verbose": True}},
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["status_code"] == 200
    assert data["latency_ms"] >= 0
    assert data["headers"]["set-cookie"] == "***"

    body = json.loads(data["body"])
    assert body["owner_phone"] == "138****8000"
    assert body["id_card"] == "***"
    assert body["token"] == "***"
    assert body["email"] == "a***@example.com"

    # 凭证注入：服务端收到了环境配置的请求头
    assert _Handler.calls[-1]["headers"].get("X-Test-Token") == "super-secret-token"

    # 审计只记录参数键与 hash，不落参数值
    audit = db_session.execute(select(ProxyAudit)).scalars().one()
    assert "path:petId" in audit.req_param_keys
    assert "query:verbose" in audit.req_param_keys
    assert "super-secret-token" not in json.dumps(audit.req_param_keys)
    assert audit.req_hash == hashlib.sha256(
        json.dumps(
            {"path": {"petId": 7}, "query": {"verbose": True}, "headers": {}, "body": None},
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()

    audits = client.get("/api/v1/proxy/audits", headers=headers).json()["data"]
    assert audits["total"] == 1
    item = audits["items"][0]
    assert item["username"] == "admin"
    assert item["env_name"] == "test-env"
    assert item["resp_status"] == 200
    assert "super-secret-token" not in json.dumps(audits)


def test_write_method_confirm_and_allow_methods(client, db_session, http_server):
    add_user(db_session, "admin", "admin")
    headers = auth_headers(client)
    endpoint = seed_endpoint(
        db_session,
        method="POST",
        path="/pets",
        summary="创建宠物",
        parameters=[{"name": "body", "in": "body", "required": True, "type": "object"}],
    )

    read_only_env = create_environment(client, headers, http_server, name="read-only", allow_methods=["GET"])
    add_whitelist(client, headers, read_only_env, "/pets", ["GET", "POST"])
    response = client.post(
        f"/api/v1/proxy/endpoints/{endpoint.id}/invoke",
        headers=headers,
        json={"env_id": read_only_env, "params": {"body": {"name": "Tom"}}, "confirm": True},
    )
    assert response.status_code == 403
    assert response.json()["code"] == 40311

    write_env = create_environment(
        client, headers, http_server, name="writable", allow_methods=["GET", "POST"]
    )
    add_whitelist(client, headers, write_env, "/pets", ["GET", "POST"])
    unconfirmed = client.post(
        f"/api/v1/proxy/endpoints/{endpoint.id}/invoke",
        headers=headers,
        json={"env_id": write_env, "params": {"body": {"name": "Tom"}}, "confirm": False},
    )
    assert unconfirmed.status_code == 400
    assert unconfirmed.json()["code"] == 40002

    confirmed = client.post(
        f"/api/v1/proxy/endpoints/{endpoint.id}/invoke",
        headers=headers,
        json={"env_id": write_env, "params": {"body": {"name": "Tom"}}, "confirm": True},
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["data"]["status_code"] == 201
    assert json.loads(_Handler.calls[-1]["body"]) == {"name": "Tom"}


def test_timeout_and_large_response(client, db_session, http_server, monkeypatch):
    add_user(db_session, "admin", "admin")
    headers = auth_headers(client)
    env_id = create_environment(client, headers, http_server)
    add_whitelist(client, headers, env_id, "/", ["GET"])

    slow = seed_endpoint(db_session, method="GET", path="/slow", summary="慢接口", parameters=[])
    monkeypatch.setenv("APP__PROXY__TIMEOUT", "1")
    get_settings.cache_clear()
    timed_out = client.post(
        f"/api/v1/proxy/endpoints/{slow.id}/invoke",
        headers=headers,
        json={"env_id": env_id},
    )
    assert timed_out.status_code == 504, timed_out.text
    assert timed_out.json()["code"] == 50402

    large = seed_endpoint(db_session, method="GET", path="/large", summary="大响应", parameters=[])
    monkeypatch.setenv("APP__PROXY__MAX_RESPONSE_BYTES", "1024")
    get_settings.cache_clear()
    too_large = client.post(
        f"/api/v1/proxy/endpoints/{large.id}/invoke",
        headers=headers,
        json={"env_id": env_id},
    )
    assert too_large.status_code == 413, too_large.text
    assert too_large.json()["code"] == 41302


def test_endpoint_search_detail_chunk_resolution_and_examples(client, db_session):
    add_user(db_session, "admin", "admin")
    headers = auth_headers(client)
    endpoint = seed_endpoint(db_session, summary="查询宠物详情")

    searched = client.get(
        "/api/v1/proxy/endpoints",
        headers=headers,
        params={"q": "宠物详情", "method": "get", "system": "petstore"},
    )
    assert searched.status_code == 200, searched.text
    items = searched.json()["data"]["items"]
    assert items and items[0]["id"] == endpoint.id
    assert items[0]["system"] == "petstore"

    detail = client.get(f"/api/v1/proxy/endpoints/{endpoint.id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["data"]["parameters"][0]["name"] == "petId"
    assert detail.json()["data"]["file_name"] == "petstore.yaml"

    chunk = Chunk(
        document_id=endpoint.document_id,
        chunk_index=0,
        content=f"{endpoint.method} {endpoint.path}\n摘要: {endpoint.summary}",
        meta={"doc_type": "swagger"},
    )
    db_session.add(chunk)
    db_session.commit()
    db_session.refresh(chunk)
    resolved = client.get(f"/api/v1/proxy/endpoints/by-chunk/{chunk.id}", headers=headers)
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["data"]["id"] == endpoint.id

    for lang, marker in [
        ("curl", "curl -X GET"),
        ("postman", "schema.getpostman.com"),
        ("java", "OkHttpClient"),
        ("python", "import requests"),
    ]:
        example = client.post(
            f"/api/v1/proxy/endpoints/{endpoint.id}/examples",
            headers=headers,
            json={"lang": lang},
        )
        assert example.status_code == 200, example.text
        code = example.json()["data"]["code"]
        assert marker in code
        assert "Bearer <YOUR_TOKEN>" in code or lang == "postman"
