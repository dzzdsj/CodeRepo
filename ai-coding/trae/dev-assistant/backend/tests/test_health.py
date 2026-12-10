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
