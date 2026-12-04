"""Workspace API uses unified llm_answerer with explicit opt-out and graceful fallback."""

from contextlib import closing
from types import SimpleNamespace

import httpx
from fastapi.testclient import TestClient

from app.main import app
from app.services.hus_service import get_hus_answerer


def _settings(*, enabled: bool, api_key: str = "synthetic-workspace-key"):
    return SimpleNamespace(
        hus_rag_llm_enabled=enabled,
        gemini_api_key=api_key,
        gemini_base_url="",
        gemini_model="gemini-3.5-flash-lite",
        hus_rag_llm_model="gemini-3.5-flash-lite",
        recommendation_llm_enabled=enabled,
    )


def test_workspace_opt_in_runs_unified_llm_answerer_and_preserves_sources(monkeypatch):
    monkeypatch.setenv("HUS_RETRIEVAL_MODE", "lexical")
    monkeypatch.setenv("HUS_ANSWER_POLICY", "legacy")
    monkeypatch.delenv("HUS_RAG_ROOT", raising=False)
    monkeypatch.setattr("app.hus.llm_answerer.get_settings", lambda: _settings(enabled=True))

    calls: list[str] = []

    class _MockClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, *args, **kwargs):
            calls.append(str(url))
            req = httpx.Request("POST", str(url))
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [{"text": "Học phần MAT3533 có 3 tín chỉ [1]."}],
                                "role": "model",
                            },
                            "finishReason": "STOP",
                        }
                    ]
                },
                request=req,
            )

    monkeypatch.setattr("app.hus.llm_answerer.httpx.Client", _MockClient)
    payload = {
        "question": "MAT3533 có bao nhiêu tín chỉ?",
        "major": "data_science",
        "version": "QD3569-2023",
    }
    get_hus_answerer.cache_clear()
    try:
        with closing(TestClient(app)) as client:
            config = client.get("/hus/config")
            assert config.status_code == 200
            assert config.json()["llm_rewrite_available"] is True
            assert config.json()["release_id"] == "hus-data-20261111-v4"
            assert "synthetic-workspace-key" not in config.text

            original = client.post("/hus/chat", json={**payload, "allow_llm_rewrite": False}).json()
            assert original["hus_answer"]["status"] == "answered"
            assert original["hus_answer"]["citations"]
            assert original["generation_mode"] == "extractive"
            assert calls == []

            identity = client.post(
                "/hus/chat",
                json={**payload, "question": "bạn là gemini à", "allow_llm_rewrite": True},
            ).json()
            assert identity["mode"] == "basic_chat" and "Trợ lý HUS" in identity["reply"]
            assert "generation_mode" not in identity and calls == []

            rewritten = client.post("/hus/chat", json={**payload, "allow_llm_rewrite": True}).json()
            assert rewritten["generation_mode"] == "grounded_llm"
            assert "MAT3533" in rewritten["reply"]
            assert rewritten["hus_answer"]["citations"]
            assert len(calls) == 1
            assert "generativelanguage.googleapis.com" in calls[0]

            fail_calls: list[str] = []

            class _FailClient(_MockClient):
                def post(self, url, *args, **kwargs):
                    fail_calls.append(str(url))
                    req = httpx.Request("POST", str(url))
                    return httpx.Response(429, text="private-provider-error", request=req)

            monkeypatch.setattr("app.hus.llm_answerer.httpx.Client", _FailClient)
            response = client.post("/hus/chat", json={**payload, "allow_llm_rewrite": True})
            assert response.status_code == 200
            fallback = response.json()
            assert fallback["generation_mode"] == "extractive" and fail_calls
            assert fallback["reply"] == original["reply"]
            assert fallback["hus_answer"] == original["hus_answer"]
            assert "private-provider-error" not in response.text

            monkeypatch.setattr(
                "app.hus.llm_answerer.get_settings", lambda: _settings(enabled=False)
            )
            assert client.get("/hus/config").json()["llm_rewrite_available"] is False
            fail_count = len(fail_calls)
            assert client.post("/hus/chat", json={**payload, "allow_llm_rewrite": True}).json() == original
            assert len(fail_calls) == fail_count
    finally:
        get_hus_answerer.cache_clear()


def test_course_guidance_uses_scoped_evidence_or_asks_for_course(monkeypatch):
    monkeypatch.setenv("HUS_RETRIEVAL_MODE", "lexical")
    monkeypatch.setenv("HUS_ANSWER_POLICY", "legacy")
    monkeypatch.delenv("HUS_RAG_ROOT", raising=False)
    monkeypatch.setattr("app.hus.llm_answerer.get_settings", lambda: _settings(enabled=False))
    followup = {
        "question": "môn này có khó k",
        "major": "data_science",
        "version": "QD3569-2023",
        "allow_generated_reference": True,
        "allow_llm_rewrite": False,
    }
    get_hus_answerer.cache_clear()
    try:
        with closing(TestClient(app)) as client:
            missing = client.post("/hus/chat", json=followup).json()["hus_answer"]
            assert missing["status"] == "needs_clarification" and "mã học phần" in missing["reply"]

            payload = {**followup, "course_code": "MAT3533"}
            result = client.post("/hus/chat", json=payload).json()
            answer = result["hus_answer"]
            assert answer["status"] == "answered" and answer["dataset"] == "f3"
            assert {c["metadata"]["course_code"] for c in answer["citations"]} == {"MAT3533"}
            assert "Độ khó tùy vào nền tảng" in result["reply"]

            study_question = "tôi có thể học môn này như thế nào"
            study = client.post("/hus/chat", json={**payload, "question": study_question}).json()
            assert study["hus_answer"]["status"] == "answered"
            assert {c["metadata"]["course_code"] for c in study["hus_answer"]["citations"]} == {
                "MAT3533"
            }
            assert "thử làm lại ví dụ" in study["reply"]

            study_without_subject = client.post(
                "/hus/chat",
                json={**followup, "question": study_question},
            ).json()
            assert study_without_subject["hus_answer"]["status"] == "needs_clarification"

            named = client.post(
                "/hus/chat",
                json={**followup, "question": "Giải tích 1 có khó không?"},
            ).json()["hus_answer"]
            assert named["status"] == "answered"
            assert {c["metadata"]["course_code"] for c in named["citations"]} == {"MAT2501"}

            catalog = client.post(
                "/hus/chat",
                json={**payload, "allow_generated_reference": False},
            ).json()
            assert catalog["hus_answer"]["facts"]["course_code"] == "MAT3533"
            assert catalog["hus_answer"]["dataset"] == "f2" and catalog["hus_answer"]["citations"]
            assert "chưa thể kết luận môn dễ hay khó" in catalog["reply"]
    finally:
        get_hus_answerer.cache_clear()
