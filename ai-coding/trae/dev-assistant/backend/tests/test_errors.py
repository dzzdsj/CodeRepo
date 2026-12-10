import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.errors import BusinessException
from app.main import create_app


@pytest.fixture
def app() -> FastAPI:
    application = create_app()

    @application.get("/_test/validation")
    def validation(q: int) -> dict[str, int]:
        return {"q": q}

    @application.get("/_test/business")
    def business() -> None:
        raise BusinessException("资源已存在", code=40901, status_code=409)

    @application.get("/_test/internal")
    def internal() -> None:
        raise RuntimeError("sensitive internal detail")

    return application


def test_business_exception(app: FastAPI) -> None:
    with TestClient(app) as client:
        response = client.get("/_test/business")

    assert response.status_code == 409
    assert response.json() == {
        "code": 40901,
        "msg": "资源已存在",
        "data": None,
    }


def test_validation_exception(app: FastAPI) -> None:
    with TestClient(app) as client:
        response = client.get("/_test/validation", params={"q": "invalid"})

    assert response.status_code == 400
    body = response.json()
    assert set(body) == {"code", "msg", "data"}
    assert body["code"] == 40001
    assert body["msg"] == "参数校验失败"
    assert body["data"]["errors"][0]["loc"] == ["query", "q"]


def test_http_404(app: FastAPI) -> None:
    with TestClient(app) as client:
        response = client.get("/api/v1/not-found")

    assert response.status_code == 404
    assert response.json() == {
        "code": 40401,
        "msg": "资源不存在",
        "data": None,
    }


def test_unhandled_exception_does_not_leak_details(app: FastAPI) -> None:
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/_test/internal")

    assert response.status_code == 500
    assert response.json() == {
        "code": 50001,
        "msg": "服务内部错误",
        "data": None,
    }
    assert "sensitive internal detail" not in response.text
