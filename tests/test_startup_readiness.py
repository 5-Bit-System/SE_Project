import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.config import get_settings
from app.hus.rag_loader import RAGDataError


def test_health_endpoint_exact_response():
    with TestClient(main_module.app) as client:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}


def test_ready_endpoint_backward_compatible_response(monkeypatch):
    monkeypatch.setenv("HUS_WARMUP_ON_STARTUP", "false")
    monkeypatch.setenv("STORAGE_BACKEND", "json")
    get_settings.cache_clear()

    with TestClient(main_module.app) as client:
        response = client.get("/ready")
        assert response.status_code == 200
        assert response.json() == {"status": "ok", "storage": "json"}


def test_ready_when_warmup_skipped_by_config(monkeypatch):
    monkeypatch.setenv("HUS_WARMUP_ON_STARTUP", "false")
    get_settings.cache_clear()

    with TestClient(main_module.app) as client:
        response = client.get("/ready/details")
        assert response.status_code == 200
        assert response.headers.get("cache-control") == "no-store"
        body = response.json()
        assert body["status"] == "ready"
        assert body["ready"] is True
        assert body["degraded"] is False
        assert isinstance(body["startup_ms"], (int, float))
        assert body["subsystems"]["storage"]["ready"] is True
        assert body["subsystems"]["auth"]["ready"] is True
        assert body["subsystems"]["hus_rag"] == {
            "ready": True,
            "warmed": False,
            "skipped": True,
            "warmup_ms": 0.0,
            "release_id": None,
            "detail": "skipped_by_config",
        }
        assert body["subsystems"]["llm"]["ready"] is True
        assert "provider" in body["subsystems"]["llm"]
        assert "answer_policy" in body["subsystems"]["llm"]
        assert "llm_auto" in body["subsystems"]["llm"]


def test_ready_when_warmup_enabled_and_mocked(monkeypatch):
    monkeypatch.setenv("HUS_WARMUP_ON_STARTUP", "true")
    get_settings.cache_clear()

    called = {"count": 0}

    def fake_warmup():
        called["count"] += 1
        return {
            "ready": True,
            "warmed": True,
            "skipped": False,
            "warmup_ms": 12.34,
            "release_id": "hus-data-test-v4",
            "detail": None,
        }

    monkeypatch.setattr(main_module, "warmup_hus_rag", fake_warmup)

    with TestClient(main_module.app) as client:
        assert called["count"] == 1
        response = client.get("/ready/details")
        assert response.status_code == 200
        assert response.headers.get("cache-control") == "no-store"
        body = response.json()
        assert body["status"] == "ready"
        assert body["ready"] is True
        assert body["subsystems"]["hus_rag"] == {
            "ready": True,
            "warmed": True,
            "skipped": False,
            "warmup_ms": 12.34,
            "release_id": "hus-data-test-v4",
            "detail": None,
        }


def test_ready_returns_503_when_not_ready(monkeypatch):
    monkeypatch.setenv("HUS_WARMUP_ON_STARTUP", "false")
    get_settings.cache_clear()

    with TestClient(main_module.app) as client:
        main_module._readiness_state["ready"] = False
        response = client.get("/ready/details")
        assert response.status_code == 503
        assert response.headers.get("cache-control") == "no-store"
        body = response.json()
        assert body["status"] == "not_ready"
        assert body["ready"] is False


def test_lifespan_survives_warmup_rag_data_error(monkeypatch):
    monkeypatch.setenv("HUS_WARMUP_ON_STARTUP", "true")
    get_settings.cache_clear()

    def broken_warmup():
        raise RAGDataError("corrupted manifest secret-path")

    monkeypatch.setattr(main_module, "warmup_hus_rag", broken_warmup)

    with TestClient(main_module.app) as client:
        response = client.get("/ready/details")
        assert response.status_code == 200
        body = response.json()
        assert body["ready"] is True
        assert body["status"] == "degraded"
        assert body["degraded"] is True
        assert body["subsystems"]["storage"]["ready"] is True
        assert body["subsystems"]["auth"]["ready"] is True
        assert body["subsystems"]["hus_rag"]["ready"] is False
        assert body["subsystems"]["hus_rag"]["detail"] == "RAGDataError"
        assert "secret-path" not in response.text


@pytest.mark.parametrize("check", ["check_storage_ready", "check_auth_ready"])
def test_lifespan_still_fails_on_core_check(monkeypatch, check):
    def broken():
        raise RuntimeError("core down")

    monkeypatch.setattr(main_module, check, broken)
    with pytest.raises(RuntimeError, match="core down"):
        with TestClient(main_module.app):
            pass


def test_invalid_hus_warmup_env_raises_value_error(monkeypatch):
    monkeypatch.delenv("HUS_WARMUP_ON_STARTUP", raising=False)
    get_settings.cache_clear()
    assert get_settings().hus_warmup_on_startup is True

    monkeypatch.setenv("HUS_WARMUP_ON_STARTUP", "maybe")
    get_settings.cache_clear()
    with pytest.raises(ValueError, match="HUS_WARMUP_ON_STARTUP"):
        get_settings()


def test_ready_does_not_leak_secrets(monkeypatch):
    monkeypatch.setenv("HUS_WARMUP_ON_STARTUP", "false")
    monkeypatch.setenv("GEMINI_API_KEY", "secret-gemini-key-12345")
    monkeypatch.setenv("HUS_LLM_API_KEY", "secret-hus-llm-token-67890")
    get_settings.cache_clear()

    with TestClient(main_module.app) as client:
        response = client.get("/ready/details")
        assert response.status_code == 200
        text = response.text
        assert "secret-gemini-key-12345" not in text
        assert "secret-hus-llm-token-67890" not in text
