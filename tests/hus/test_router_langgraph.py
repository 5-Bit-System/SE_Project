"""Router, authentication, CSRF/Origin boundary, and checkpointer history integration tests."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.memory import MemorySaver

from app.hus import router as hus_router_mod
from app.hus.graph.schemas import GradeDecision, RouteDecision
from app.hus.rag_loader import HUSRAGData
from app.services.hus_service import build_hus_runtime


class _FakeModel:
    def with_structured_output(self, schema: type[Any]) -> RunnableLambda:
        def _call(_val: Any) -> Any:
            if schema is RouteDecision:
                return RouteDecision(
                    route="f2",
                    field="credits",
                    course_code="MAT3507",
                    standalone_query="MAT3507 có bao nhiêu tín chỉ?",
                )
            return GradeDecision(relevant_indices=[1], sufficient=True, reason="ok")

        return RunnableLambda(_call)

    def invoke(self, _val: Any, *_args: Any, **_kwargs: Any) -> AIMessage:
        return AIMessage(content="MAT3507 (Cơ sở dữ liệu) có 4 tín chỉ [1].")


@pytest.fixture(scope="module")
def rag_data() -> HUSRAGData:
    return HUSRAGData.load_current()


def _test_app_with_runtime(runtime):
    app = FastAPI()
    app.include_router(hus_router_mod.router)
    return app


def test_hus_chat_requires_auth_and_drops_legacy_fields(rag_data: HUSRAGData, monkeypatch):
    runtime = build_hus_runtime(data=rag_data, chat_model=_FakeModel(), checkpointer=MemorySaver())
    monkeypatch.setattr(hus_router_mod, "get_hus_runtime", lambda: runtime)
    app = _test_app_with_runtime(runtime)

    with TestClient(app) as client:
        cfg = client.get("/hus/config")
        assert cfg.status_code == 200
        assert "llm_rewrite_available" not in cfg.json()

        # Unauthenticated calls must return 401
        assert client.post("/hus/chat", json={"question": "Xin chào", "major": "data_science"}).status_code == 401
        assert client.post("/hus/retrieve", json={"question": "CSDL", "major": "computer_science"}).status_code == 401
        assert client.get("/hus/chat/history", params={"major": "data_science"}).status_code == 401
        assert client.delete("/hus/chat/history", params={"major": "data_science"}).status_code == 401
        # Deleted POST /hus/chat/history returns 405
        assert client.post("/hus/chat/history", json={"major": "data_science", "role": "user", "reply": "hi"}).status_code == 405


def test_authenticated_chat_persists_and_clears_via_checkpointer(rag_data: HUSRAGData, monkeypatch):
    runtime = build_hus_runtime(data=rag_data, chat_model=_FakeModel(), checkpointer=MemorySaver())
    monkeypatch.setattr(hus_router_mod, "get_hus_runtime", lambda: runtime)
    app = _test_app_with_runtime(runtime)

    mock_auth = MagicMock()
    mock_auth.require_account = AsyncMock(return_value={"account_id": "acc-42", "role": "student"})
    with patch.dict("sys.modules", {"app.auth.dependencies": mock_auth}):
        with TestClient(app) as client:
            res = client.post(
                "/hus/chat",
                json={"question": "MAT3507 mấy tín?", "major": "computer_science", "version": "QD3568-2023"},
            )
            assert res.status_code == 200
            body = res.json()
            assert body["generation_mode"] == "grounded_llm"
            assert "4 tín chỉ" in body["reply"]

            hist = client.get("/hus/chat/history", params={"major": "computer_science"})
            assert hist.status_code == 200
            assert len(hist.json()["messages"]) == 2

            ret = client.post(
                "/hus/retrieve",
                json={"question": "CSDL mấy tín?", "major": "computer_science", "version": "QD3568-2023"},
            )
            assert ret.status_code == 200
            assert ret.json()["resolved_course_code"] == "MAT3507"

            cleared = client.delete("/hus/chat/history", params={"major": "computer_science"})
            assert cleared.status_code == 200
            assert client.get("/hus/chat/history", params={"major": "computer_science"}).json()["messages"] == []


def test_hus_chat_503_when_api_key_missing_and_403_on_foreign_origin(rag_data: HUSRAGData, monkeypatch):
    runtime_no_llm = build_hus_runtime(data=rag_data, chat_model=None, checkpointer=MemorySaver())
    monkeypatch.setattr(hus_router_mod, "get_hus_runtime", lambda: runtime_no_llm)
    app = _test_app_with_runtime(runtime_no_llm)

    mock_auth = MagicMock()
    mock_auth.require_account = AsyncMock(return_value={"account_id": "acc-503", "role": "student"})
    with patch.dict("sys.modules", {"app.auth.dependencies": mock_auth}):
        with TestClient(app) as client:
            res = client.post("/hus/chat", json={"question": "MAT3507 mấy tín?", "major": "computer_science"})
            assert res.status_code == 503

    # Foreign Origin rejected by portal_boundary middleware in app.main.app
    monkeypatch.setenv("STORAGE_BACKEND", "json")
    from app.config import get_settings
    from app.main import app as main_app

    get_settings.cache_clear()
    try:
        with TestClient(main_app) as client:
            resp = client.post(
                "/hus/chat",
                headers={"Origin": "https://evil.example"},
                json={"question": "Xin chào", "major": "data_science"},
            )
            assert resp.status_code == 403
            assert resp.json()["detail"] == "origin_rejected"
    finally:
        get_settings.cache_clear()
