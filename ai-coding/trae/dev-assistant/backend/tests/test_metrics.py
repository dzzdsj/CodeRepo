from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.metrics import MetricsRegistry, metrics_registry
from app.db.base import Base
from app.db.session import get_engine
from app.main import app
from app.services.vector_store import reset_vector_stores


@pytest.fixture(autouse=True)
def clean_state():
    reset_vector_stores()
    metrics_registry.reset()
    yield
    reset_vector_stores()
    metrics_registry.reset()
    get_settings.cache_clear()


@pytest.fixture
def client(tmp_path, monkeypatch) -> Iterator[TestClient]:
    monkeypatch.setenv("APP__DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("APP__VECTOR_STORE__BACKEND", "memory")
    get_settings.cache_clear()
    Base.metadata.create_all(bind=get_engine())
    with TestClient(app) as test_client:
        yield test_client


def test_metrics_endpoint_exposes_prometheus_text(client):
    client.get("/api/v1/health")
    response = client.get("/api/v1/metrics")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    text = response.text
    assert "dev_assistant_up 1" in text
    assert (
        'dev_assistant_http_requests_total'
        '{method="GET",path="/health",status="200"} 1'
    ) in text
    assert (
        'dev_assistant_http_request_duration_seconds_count'
        '{method="GET",path="/health",status="200"} 1'
    ) in text


def test_metrics_registry_records_errors_and_latency():
    registry = MetricsRegistry()
    registry.observe("POST", "/api/v1/demo", 200, 0.1)
    registry.observe("POST", "/api/v1/demo", 500, 0.3)
    registry.observe("POST", "/api/v1/demo", 502, 0.2)

    text = registry.render()
    assert (
        'dev_assistant_http_requests_total'
        '{method="POST",path="/api/v1/demo",status="200"} 1'
    ) in text
    assert (
        'dev_assistant_http_requests_total'
        '{method="POST",path="/api/v1/demo",status="500"} 1'
    ) in text
    assert 'dev_assistant_http_errors_total{method="POST",path="/api/v1/demo"} 2' in text
    assert (
        'dev_assistant_http_request_duration_seconds_sum'
        '{method="POST",path="/api/v1/demo",status="500"} 0.300000'
    ) in text
    assert (
        'dev_assistant_http_request_duration_seconds_count'
        '{method="POST",path="/api/v1/demo",status="502"} 1'
    ) in text
