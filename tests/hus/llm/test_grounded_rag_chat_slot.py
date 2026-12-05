"""Regression tests for llm_call_slot() invocation in grounded_rag chat()."""

from contextlib import contextmanager

from app.hus.chat import HUSChatReply, chat
from app.hus.llm import capacity as llm_capacity
from app.hus.llm import client as llm_client
from app.hus.llm import config as llm_config
from app.hus.llm import grounded_rag as llm_grounded_rag
from app.schemas.hus import HUSAnswer, HUSQuestion


class _FakeGroundedAnswerer:
    answer_policy = "grounded_rag"

    def __init__(self) -> None:
        self.answer_calls: list[HUSQuestion] = []

    def answer(self, request: HUSQuestion) -> HUSAnswer:
        self.answer_calls.append(request)
        return HUSAnswer(
            status="answered",
            major=request.major,
            dataset="f2",
            reply="Fallback deterministic answer.",
            citations=[],
        )


def test_grounded_rag_chat_acquires_slot_without_type_error(monkeypatch) -> None:
    request = HUSQuestion(
        question="MAT1093 co bao nhieu tin chi?",
        major="computer_science",
        allow_llm_rewrite=True,
    )
    answerer = _FakeGroundedAnswerer()
    expected = HUSChatReply(mode="hus_rag", reply="Grounded RAG reply.")
    called: list[tuple[HUSQuestion, object, object]] = []

    monkeypatch.setattr(llm_config, "llm_rewrite_available", lambda: True)
    monkeypatch.setattr(llm_config.HUSLLMSettings, "from_env", classmethod(lambda cls: object()))
    monkeypatch.setattr(llm_client, "HUSLLMClient", lambda settings: ("client", settings))

    def fake_grounded_rag_reply(req, ans, client):
        called.append((req, ans, client))
        return expected

    monkeypatch.setattr(llm_grounded_rag, "grounded_rag_reply", fake_grounded_rag_reply)

    result = chat(request, answerer, rewriter=None)

    assert result is expected
    assert len(called) == 1
    assert called[0][0] == request
    assert called[0][1] is answerer
    assert answerer.answer_calls == []


def test_grounded_rag_chat_falls_back_cleanly_when_slot_busy(monkeypatch) -> None:
    request = HUSQuestion(
        question="MAT1093 co bao nhieu tin chi?",
        major="computer_science",
        allow_llm_rewrite=True,
    )
    answerer = _FakeGroundedAnswerer()

    monkeypatch.setattr(llm_config, "llm_rewrite_available", lambda: True)

    @contextmanager
    def busy_slot():
        raise llm_client.HUSLLMError("busy")
        yield

    monkeypatch.setattr(llm_capacity, "llm_call_slot", busy_slot)

    result = chat(request, answerer, rewriter=None)

    assert len(answerer.answer_calls) == 1
    assert answerer.answer_calls[0] == request
    assert result.mode == "hus_rag"
    assert result.reply == "Fallback deterministic answer."
    assert result.hus_answer is not None
    assert result.generation is not None
    assert result.generation.used is False
    assert result.generation.fallback_reason == "busy"
