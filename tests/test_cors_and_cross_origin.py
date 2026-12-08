"""Tests for cross-origin CORS boundary and cookie policy for separated frontend."""

import pytest
from fastapi.testclient import TestClient

from app.auth.settings import settings as auth_settings
from app.main import app


@pytest.fixture(autouse=True)
def _reset_auth_settings_cache():
    auth_settings.cache_clear()
    yield
    auth_settings.cache_clear()


def test_cors_preflight_allows_configured_frontend_origin(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("AUTH_ALLOWED_ORIGINS", "http://127.0.0.1:8000,http://127.0.0.1:5173")
    auth_settings.cache_clear()

    client = TestClient(app, base_url="http://127.0.0.1:8000")
    resp = client.options(
        "/auth/login",
        headers={
            "Origin": "http://127.0.0.1:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Content-Type, X-CSRF-Token",
        },
    )
    assert resp.status_code == 204
    assert resp.headers["access-control-allow-origin"] == "http://127.0.0.1:5173"
    assert resp.headers["access-control-allow-credentials"] == "true"
    assert "X-CSRF-Token" in resp.headers["access-control-allow-headers"]
    assert resp.headers["vary"] == "Origin"


def test_cors_preflight_rejects_disallowed_origin(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("AUTH_ALLOWED_ORIGINS", "http://127.0.0.1:8000")
    auth_settings.cache_clear()

    client = TestClient(app, base_url="http://127.0.0.1:8000")
    resp = client.options(
        "/auth/login",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert resp.status_code == 403
    assert resp.json() == {"detail": "origin_rejected"}
    assert "access-control-allow-origin" not in resp.headers


def test_cors_headers_added_for_allowed_cross_origin_get(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("AUTH_ALLOWED_ORIGINS", "http://127.0.0.1:8000")
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "http://localhost:5173")
    auth_settings.cache_clear()

    client = TestClient(app, base_url="http://127.0.0.1:8000")
    resp = client.get("/health", headers={"Origin": "http://localhost:5173"})
    assert resp.status_code == 200
    assert resp.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert resp.headers["access-control-allow-credentials"] == "true"
    assert "Origin" in resp.headers["vary"]


def test_cookie_samesite_none_requires_https(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("PUBLIC_BASE_URL", "http://127.0.0.1:8000")
    monkeypatch.setenv("AUTH_COOKIE_SAMESITE", "none")
    auth_settings.cache_clear()

    with pytest.raises(RuntimeError, match="HTTPS"):
        auth_settings()


def test_cookie_samesite_none_valid_with_https(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://api.sohoctap.example")
    monkeypatch.setenv(
        "AUTH_ALLOWED_ORIGINS",
        "https://api.sohoctap.example,https://app.sohoctap.example",
    )
    monkeypatch.setenv("AUTH_COOKIE_SAMESITE", "none")
    auth_settings.cache_clear()

    cfg = auth_settings()
    assert cfg.cookie_samesite == "none"
    assert "https://app.sohoctap.example" in cfg.allowed_origins


def test_hus_endpoints_enforce_cors_preflight_and_cross_origin_headers(
    monkeypatch: pytest.MonkeyPatch,
):
    from unittest.mock import AsyncMock, MagicMock, patch

    from langgraph.checkpoint.memory import MemorySaver

    from app.hus import router as hus_router_mod
    from app.hus.rag_loader import HUSRAGData
    from app.services.hus_service import build_hus_runtime

    monkeypatch.setenv("AUTH_ALLOWED_ORIGINS", "http://127.0.0.1:8000")
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "http://127.0.0.1:5173")
    auth_settings.cache_clear()

    runtime = build_hus_runtime(
        data=HUSRAGData.load_current(),
        chat_model=None,
        checkpointer=MemorySaver(),
    )
    mock_auth = MagicMock()
    mock_auth.require_account = AsyncMock(return_value={"account_id": "cors-stu", "role": "student"})

    with (
        patch.object(hus_router_mod, "get_hus_runtime", lambda: runtime),
        patch.dict("sys.modules", {"app.auth.dependencies": mock_auth}),
    ):
        client = TestClient(app, base_url="http://127.0.0.1:8000")

        preflight = client.options(
            "/hus/chat",
            headers={
                "Origin": "http://127.0.0.1:5173",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Content-Type, X-CSRF-Token",
            },
        )
        assert preflight.status_code == 204
        assert preflight.headers["access-control-allow-origin"] == "http://127.0.0.1:5173"
        assert preflight.headers["access-control-allow-credentials"] == "true"

        blocked = client.post(
            "/hus/chat",
            headers={"Origin": "https://evil.example"},
            json={"question": "Xin chào", "major": "computer_science"},
        )
        assert blocked.status_code == 403
        assert blocked.json() == {"detail": "origin_rejected"}

        chat_resp = client.post(
            "/hus/chat",
            headers={"Origin": "http://127.0.0.1:5173"},
            json={
                "question": "MAT3507 có bao nhiêu tín chỉ?",
                "major": "computer_science",
                "version": "QD3568-2023",
            },
        )
        assert chat_resp.status_code == 200
        assert chat_resp.headers["access-control-allow-origin"] == "http://127.0.0.1:5173"
        assert chat_resp.headers["access-control-allow-credentials"] == "true"
        assert chat_resp.json()["hus_answer"]["facts"]["value"] == 4

        hist_resp = client.get(
            "/hus/chat/history",
            params={"major": "computer_science"},
            headers={"Origin": "http://127.0.0.1:5173"},
        )
        assert hist_resp.status_code == 200
        assert hist_resp.headers["access-control-allow-origin"] == "http://127.0.0.1:5173"
        assert len(hist_resp.json()["messages"]) == 2

        del_resp = client.delete(
            "/hus/chat/history",
            params={"major": "computer_science"},
            headers={"Origin": "http://127.0.0.1:5173"},
        )
        assert del_resp.status_code == 200
        assert del_resp.headers["access-control-allow-origin"] == "http://127.0.0.1:5173"
        assert del_resp.json() == {"status": "cleared"}
