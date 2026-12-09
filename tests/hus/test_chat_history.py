"""Tests for checkpointer-backed HUS chat history endpoints and multi-major isolation."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.hus import router as hus_router_mod
from app.hus.rag_loader import HUSRAGData
from app.schemas.hus import HUSChatHistoryResponse, HUSChatMessage, HUSQuestion
from tests.hus.conftest import auth_patch, hus_test_app, make_test_runtime


@pytest.fixture(scope="module")
def rag_data() -> HUSRAGData:
    return HUSRAGData.load_current()


def test_schema_serialization():
    msg = HUSChatMessage(
        role="assistant",
        reply="Câu trả lời mẫu",
        citations=[{"label": "QĐ 3569"}],
        generation_mode="grounded_llm",
    )
    resp = HUSChatHistoryResponse(account_id="acc-123", major="data_science", messages=[msg])
    assert resp.account_id == "acc-123" and len(resp.messages) == 1


def test_history_separated_by_major_and_account(rag_data: HUSRAGData):
    runtime = make_test_runtime(rag_data)
    runtime.chat(HUSQuestion(question="Xin chào", major="data_science"), account_id="acc-A")
    runtime.chat(HUSQuestion(question="Cảm ơn", major="computer_science"), account_id="acc-A")

    ds = runtime.get_history("acc-A", major="data_science")
    cs = runtime.get_history("acc-A", major="computer_science")
    other = runtime.get_history("acc-B", major="data_science")

    assert len(ds) == 2 and ds[0].reply == "Xin chào"
    assert len(cs) == 2 and cs[0].reply == "Cảm ơn"
    assert other == []

    runtime.clear_history("acc-A", major="data_science")
    assert runtime.get_history("acc-A", major="data_science") == []
    assert len(runtime.get_history("acc-A", major="computer_science")) == 2

    runtime.clear_history("acc-A", major=None)
    assert runtime.get_history("acc-A", major="computer_science") == []


def test_api_history_requires_auth_and_rejects_deleted_post(rag_data: HUSRAGData, monkeypatch):
    runtime = make_test_runtime(rag_data)
    monkeypatch.setattr(hus_router_mod, "get_hus_runtime", lambda: runtime)
    with TestClient(hus_test_app()) as client:
        assert client.get("/hus/chat/history", params={"major": "data_science"}).status_code == 401
        assert client.delete("/hus/chat/history", params={"major": "data_science"}).status_code == 401
        assert client.post("/hus/chat/history", json={"major": "data_science"}).status_code == 405
        headers = {"X-Account-ID": "../../etc/passwd"}
        assert client.get("/hus/chat/history", params={"major": "data_science"}, headers=headers).status_code == 401


def test_api_chat_history_lifecycle_with_authenticated_session(rag_data: HUSRAGData, monkeypatch):
    runtime = make_test_runtime(rag_data)
    monkeypatch.setattr(hus_router_mod, "get_hus_runtime", lambda: runtime)
    with auth_patch("auth-user-999"), TestClient(hus_test_app()) as client:
        res = client.post("/hus/chat", json={"question": "Xin chào", "major": "data_science"})
        assert res.status_code == 200

        hist = client.get("/hus/chat/history", params={"major": "data_science"})
        assert hist.status_code == 200
        body = hist.json()
        assert body["account_id"] == "auth-user-999"
        assert len(body["messages"]) == 2
        assert body["messages"][0]["reply"] == "Xin chào"

        cleared = client.delete("/hus/chat/history", params={"major": "data_science"})
        assert cleared.status_code == 200 and cleared.json() == {"status": "cleared"}
        assert client.get("/hus/chat/history", params={"major": "data_science"}).json()["messages"] == []
