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
