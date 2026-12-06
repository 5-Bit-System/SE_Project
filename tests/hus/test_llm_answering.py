"""Tests for LangGraph LLM answering, redaction, fallback, and single-pass retrieval."""

from __future__ import annotations

import pytest

from app.hus.graph.llm import redact_api_key
from app.hus.rag_loader import HUSRAGData
from app.schemas.hus import HUSQuestion
from tests.hus.conftest import FakeHUSChatModel, make_test_runtime


@pytest.fixture(scope="module")
def rag_data() -> HUSRAGData:
    return HUSRAGData.load_current()


def test_redact_api_key_scrubs_secrets():
    assert redact_api_key("Error key=AIzaFakeSecret123", "AIzaFakeSecret123") == "Error key=[REDACTED_API_KEY]"
    assert redact_api_key("Clean message", "") == "Clean message"


def test_grounded_llm_generation_and_extractive_fallback(rag_data: HUSRAGData):
    rt_ok = make_test_runtime(rag_data, chat_model=FakeHUSChatModel(reply_override="MAT3507 có 4 tín chỉ [1]."))
    req = HUSQuestion(question="Cho mình thông tin về học phần MAT3507?", major="computer_science", version="QD3568-2023")
    res_ok = rt_ok.chat(req, account_id="u-llm")
    assert res_ok.generation_mode == "grounded_llm"
    assert "4 tín chỉ" in res_ok.reply and res_ok.hus_answer.citations

    rt_fail = make_test_runtime(rag_data, chat_model=FakeHUSChatModel(reply_override=RuntimeError("503")))
    res_fb = rt_fail.chat(req, account_id="u-llm")
    assert res_fb.generation_mode == "extractive"
    assert "4 tín chỉ" in res_fb.reply and res_fb.hus_answer.citations


def test_f2_course_query_uses_zero_text_retrievals_and_zero_llm_calls(rag_data: HUSRAGData, monkeypatch):
    from app.hus.graph import retriever as ret_mod

    calls = 0
    orig = ret_mod.HUSHybridRetriever._get_relevant_documents

    def counted(self, query, *, run_manager):
        nonlocal calls
        calls += 1
        return orig(self, query, run_manager=run_manager)

    monkeypatch.setattr(ret_mod.HUSHybridRetriever, "_get_relevant_documents", counted)
    fake_llm = FakeHUSChatModel()
    rt = make_test_runtime(rag_data, chat_model=fake_llm)
    res = rt.chat(
        HUSQuestion(question="MAT3507 có bao nhiêu tín chỉ?", major="computer_science", version="QD3568-2023"),
        account_id="u-count",
    )
    assert res.generation_mode == "extractive"
    assert calls == 0
    assert fake_llm.calls == []
