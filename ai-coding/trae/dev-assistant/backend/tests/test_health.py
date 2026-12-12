from fastapi.testclient import TestClient

from app.main import create_app


def test_health() -> None:
    with TestClient(create_app()) as client:
        response = client.get("/api/v1/health")

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"code", "msg", "data"}
    assert body["code"] == 0
    assert body["msg"] == "ok"
    assert body["data"] == {
        "status": "ok",
        "service": "dev-assistant",
        "version": "0.1.0",
    }


def test_chroma_health_memory_backend(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("APP__DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("APP__VECTOR_STORE__BACKEND", "memory")
    from app.core.config import get_settings

    get_settings.cache_clear()
    try:
        with TestClient(create_app()) as client:
            response = client.get("/api/v1/health/chroma")
        assert response.status_code == 200
        data = response.json()["data"]
        assert data["status"] == "ok"
        assert data["backend"] == "memory"
    finally:
        get_settings.cache_clear()


def test_chroma_health_chroma_backend_persistent(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("APP__DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("APP__VECTOR_STORE__BACKEND", "chroma")
    monkeypatch.setenv("APP__VECTOR_STORE__CHROMA_PATH", str(tmp_path / "chroma"))
    from app.core.config import get_settings
    from app.services.vector_store import reset_vector_stores

    get_settings.cache_clear()
    reset_vector_stores()
    try:
        with TestClient(create_app()) as client:
            response = client.get("/api/v1/health/chroma")
        assert response.status_code == 200
        data = response.json()["data"]
        assert data["status"] == "ok"
        assert data["backend"] == "chroma"
        assert data["mode"] == "persistent"
    finally:
        get_settings.cache_clear()
        reset_vector_stores()
