"""Workspace API uses LangGraph LLM-first runtime with mandatory auth and extractive fallback."""

from __future__ import annotations

from contextlib import closing

from fastapi.testclient import TestClient

from app.hus import router as hus_router_mod
from app.hus.rag_loader import HUSRAGData
from app.main import app
from tests.hus.conftest import FakeHUSChatModel, auth_patch, make_test_runtime


def test_workspace_authenticated_langgraph_chat_and_fallback(monkeypatch):
    monkeypatch.setenv("STORAGE_BACKEND", "json")
    from app.config import get_settings

    get_settings.cache_clear()
    data = HUSRAGData.load_current()
    rt = make_test_runtime(data, chat_model=FakeHUSChatModel(reply_override="Học phần MAT3533 có 3 tín chỉ [1]."))
    monkeypatch.setattr(hus_router_mod, "get_hus_runtime", lambda: rt)

    headers = {"Origin": "http://127.0.0.1:8000"}
    fast_payload = {"question": "MAT3533 có bao nhiêu tín chỉ?", "major": "data_science", "version": "QD3569-2023"}
    llm_payload = {"question": "Cho mình thông tin về học phần MAT3533?", "major": "data_science", "version": "QD3569-2023"}
    try:
        with auth_patch("ws-user"), closing(TestClient(app, base_url="http://127.0.0.1:8000")) as client:
            cfg = client.get("/hus/config")
            assert cfg.status_code == 200
            assert "llm_rewrite_available" not in cfg.json()
            assert cfg.json()["release_id"] == "hus-data-20261111-v4"

            # Removed allow_llm_rewrite field is strictly rejected
            assert client.post("/hus/chat", headers=headers, json={**fast_payload, "allow_llm_rewrite": True}).status_code == 422

            fast = client.post("/hus/chat", headers=headers, json=fast_payload)
            assert fast.status_code == 200
            assert fast.json()["generation_mode"] == "extractive"
            assert "3 tín chỉ" in fast.json()["reply"] and fast.json()["hus_answer"]["citations"]

            res = client.post("/hus/chat", headers=headers, json=llm_payload)
            assert res.status_code == 200
            body = res.json()
            assert body["generation_mode"] == "grounded_llm"
            assert "MAT3533" in body["reply"] and body["hus_answer"]["citations"]

            # Transient LLM error falls back gracefully to extractive F2 answer
            rt_fail = make_test_runtime(data, chat_model=FakeHUSChatModel(reply_override=RuntimeError("503")))
            monkeypatch.setattr(hus_router_mod, "get_hus_runtime", lambda: rt_fail)
            fb = client.post("/hus/chat", headers=headers, json=llm_payload).json()
            assert fb["generation_mode"] == "extractive"
            assert "3 tín chỉ" in fb["reply"] and fb["hus_answer"]["citations"]
    finally:
        get_settings.cache_clear()
