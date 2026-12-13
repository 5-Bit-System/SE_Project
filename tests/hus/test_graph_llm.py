"""Unit tests for Google AI Studio LangChain LLM, 1024d embeddings, and structured schemas."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatResult

from app.hus.graph.llm import (
    ANSWER_PROMPT,
    ROUTER_PROMPT,
    LLMUnavailableError,
    build_chat_model,
    build_embeddings,
    redact_api_key,
)
from app.hus.graph.schemas import RouteDecision


class _AlwaysFailChatModel(BaseChatModel):
    @property
    def _llm_type(self) -> str:
        return "always_fail"

    def _generate(self, messages: Any, stop: Any = None, run_manager: Any = None, **kwargs: Any) -> ChatResult:
        raise RuntimeError("503 UNAVAILABLE")


def _settings(**overrides):
    defaults = {
        "gemini_api_key": "fake-google-key-1234",
        "gemini_base_url": "https://proxy.example.invalid/v1",
        "gemini_model": "gemini-3.5-flash-lite",
        "hus_rag_llm_enabled": True,
        "hus_rag_llm_model": "gemini-3.5-flash-lite",
        "hus_embedding_model": "models/gemini-embedding-001",
        "hus_embedding_dimensions": 1024,
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def test_build_chat_model_requires_key_and_uses_google_directly():
    with pytest.raises(LLMUnavailableError):
        build_chat_model(_settings(gemini_api_key=""))
    with pytest.raises(LLMUnavailableError):
        build_chat_model(_settings(hus_rag_llm_enabled=False))

    model = build_chat_model(_settings())
    # Must be a RunnableWithFallbacks wrapping ChatGoogleGenerativeAI (never OpenAI proxy)
    assert hasattr(model, "runnable") and hasattr(model, "fallbacks")
    assert type(model.runnable).__name__ == "ChatGoogleGenerativeAI"
    assert len(model.fallbacks) >= 1


def test_fallback_chain_switches_when_primary_fails():
    primary = _AlwaysFailChatModel()
    backup = GenericFakeChatModel(messages=iter([AIMessage(content="Trả lời từ model dự phòng [1]")]))
    chained = primary.with_fallbacks([backup])
    reply = chained.invoke("Xin chào")
    assert "dự phòng" in reply.content


def test_redact_api_key_and_embeddings_1024d(monkeypatch):
    from langchain_google_genai import GoogleGenerativeAIEmbeddings

    assert "[REDACTED_API_KEY]" in redact_api_key("Error key=secret-xyz failed", "secret-xyz")
    # Embeddings only need GEMINI_API_KEY, even when chat LLM is disabled
    emb = build_embeddings(_settings(hus_rag_llm_enabled=False))
    assert isinstance(emb, GoogleGenerativeAIEmbeddings)
    assert emb.output_dimensionality == 1024

    seen: list[tuple[str, str | None]] = []
    monkeypatch.setattr(
        GoogleGenerativeAIEmbeddings,
        "embed_documents",
        lambda self, texts, **kw: seen.append(("doc", kw.get("task_type"))) or [[0.0] * 1024],
    )
    monkeypatch.setattr(
        GoogleGenerativeAIEmbeddings,
        "embed_query",
        lambda self, text, **kw: seen.append(("query", kw.get("task_type"))) or [0.0] * 1024,
    )
    emb.embed_documents(["khoa học dữ liệu"])
    emb.embed_query("ngành KHDL")
    assert seen == [("doc", "RETRIEVAL_DOCUMENT"), ("query", "RETRIEVAL_QUERY")]

    det_model = build_chat_model(_settings(), temperature=0.0)
    assert det_model.runnable.temperature == 0.0


def test_structured_schemas_and_prompt_templates():
    rd = RouteDecision(
        route="f2",
        field="credits",
        course_code="MAT3507",
        standalone_query="MAT3507 có bao nhiêu tín chỉ?",
    )
    assert rd.route == "f2" and rd.course_code == "MAT3507"
    for tmpl in (ROUTER_PROMPT, ANSWER_PROMPT):
        assert tmpl.input_variables


def test_answer_prompt_treats_page_labels_as_metadata_not_answer_text():
    system, _ = ANSWER_PROMPT.format_messages(
        major_label="Khoa học máy tính", version="QD3568-2023", history="",
        question="Mục tiêu của chương trình là gì?", context="[1] Mục tiêu đào tạo.",
        format_instruction="Trả lời ngắn gọn.",
    )
    assert "Không chép" in system.content
    assert "`<!-- Page N -->`" in system.content
    assert "`Page N`" in system.content
    assert "trích dẫn dạng [1], [2]" in system.content
