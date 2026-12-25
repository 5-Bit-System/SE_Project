"""Session, ownership, and CSRF regression tests for LangGraph checkpointer history."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth import repository
from app.auth.security import AuthFailure
from app.hus import router as hus_router_mod
from app.hus.rag_loader import HUSRAGData
from app.schemas.hus import HUSQuestion
from tests.hus.conftest import make_test_runtime


@pytest.fixture(scope="module")
def rag_data() -> HUSRAGData:
    return HUSRAGData.load_current()


@pytest.fixture
def env(rag_data: HUSRAGData, monkeypatch):
    runtime = make_test_runtime(rag_data)
    monkeypatch.setattr(hus_router_mod, "get_hus_runtime", lambda: runtime)
    monkeypatch.setattr("app.auth.dependencies.csrf", lambda raw: "test-csrf")

    def session(raw, background=False):
        if raw == "broken":
            raise AuthFailure("storage_unavailable", 503)
        if raw not in {"alice", "bob", "password-change"}:
            return None
        return {"account_id": raw, "must_change_password": raw == "password-change"}

    monkeypatch.setattr(repository, "session_from_token", session)
    runtime.chat(HUSQuestion(question="Xin chào", major="data_science"), account_id="bob")
    app = FastAPI()
    app.include_router(hus_router_mod.router)
    with TestClient(app) as client:
        yield client, runtime


def _send(client: TestClient, method: str, path: str, headers=None):
    kwargs = {"headers": headers or {}}
    if method == "POST":
        kwargs["json"] = {"question": "Xin chào", "major": "data_science"}
    return client.request(method, path, **kwargs)


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/hus/chat/history?major=data_science"),
        ("DELETE", "/hus/chat/history?major=data_science"),
        ("POST", "/hus/chat"),
    ],
)
@pytest.mark.parametrize("token,status", [(None, 401), ("expired", 401), ("broken", 503), ("password-change", 403)])
def test_invalid_identity_cannot_use_header(env, method, path, token, status):
    client, runtime = env
    if token:
        client.cookies.set("study_app_session", token)
    response = _send(client, method, path, {"X-Account-ID": "bob", "X-CSRF-Token": "test-csrf"})
    assert response.status_code == status
    assert len(runtime.get_history("bob", major="data_science")) == 2


@pytest.mark.parametrize("method,path", [("POST", "/hus/chat"), ("DELETE", "/hus/chat/history?major=data_science")])
@pytest.mark.parametrize("token", ["", "wrong"])
def test_mutations_require_csrf(env, method, path, token):
    client, runtime = env
    client.cookies.set("study_app_session", "bob")
    assert _send(client, method, path, {"X-CSRF-Token": token}).status_code == 403
    assert len(runtime.get_history("bob", major="data_science")) == 2


def test_owner_lifecycle_ignores_spoofed_account(env):
    client, runtime = env
    client.cookies.set("study_app_session", "alice")
    headers = {"X-Account-ID": "bob", "X-CSRF-Token": "test-csrf"}
    assert _send(client, "GET", "/hus/chat/history?major=data_science", headers).json()["messages"] == []
    assert _send(client, "POST", "/hus/chat", headers).status_code == 200
    result = _send(client, "GET", "/hus/chat/history?major=data_science", headers).json()
    assert result["account_id"] == "alice"
    assert result["messages"][0]["reply"] == "Xin chào"
    assert _send(client, "DELETE", "/hus/chat/history?major=data_science", headers).status_code == 200
    assert _send(client, "GET", "/hus/chat/history?major=data_science", headers).json()["messages"] == []
    assert len(runtime.get_history("bob", major="data_science")) == 2
