"""Health, readiness, and lifespan tests for the FastAPI service."""

from __future__ import annotations

from fastapi.testclient import TestClient

from ai_service.main import app


def test_health_endpoint_returns_ok():
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "ai-service"


def test_ready_endpoint_handles_unreachable_stores_gracefully(monkeypatch):
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:63999/0")
    monkeypatch.setenv("QDRANT_URL", "http://127.0.0.1:63998")
    monkeypatch.setenv("QDRANT_API_KEY", "")
    monkeypatch.setenv("ELASTICSEARCH_URL", "http://127.0.0.1:63997")

    from ai_service.config import get_settings

    get_settings.cache_clear()
    try:
        with TestClient(app) as client:
            response = client.get("/ready")

        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "degraded"
        assert body["reason"] == "queue unreachable"
        assert body["stores"]["qdrant"] == "degraded"
        assert body["stores"]["elasticsearch"] == "degraded"
    finally:
        get_settings.cache_clear()
