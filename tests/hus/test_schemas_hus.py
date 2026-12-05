"""Contract tests for cleaned HUS LangGraph schemas."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.schemas import hus as hus_schemas


def test_hus_question_rejects_removed_allow_llm_rewrite():
    with pytest.raises(ValidationError):
        hus_schemas.HUSQuestion(
            question="Giới thiệu ngành Khoa học dữ liệu",
            major="data_science",
            allow_llm_rewrite=True,
        )


def test_hus_chat_reply_and_cleaned_models():
    assert hasattr(hus_schemas, "HUSChatReply")
    reply = hus_schemas.HUSChatReply(mode="basic_chat", reply="Chào bạn!")
    assert reply.model_dump() == {"mode": "basic_chat", "reply": "Chào bạn!", "hus_answer": None}

    assert not hasattr(hus_schemas, "HUSChatHistoryAppend")
    assert "_retrieved_hits" not in hus_schemas.HUSAnswer.__private_attributes__
    assert "_retrieved_dataset" not in hus_schemas.HUSAnswer.__private_attributes__
    assert "passed_support_gate" not in hus_schemas.HUSRetrievedChunk.model_fields


def test_hus_retrieval_bundle_intent_source_contract():
    bundle = hus_schemas.HUSRetrievalBundle(
        question="CSDL",
        normalized_question="csdl",
        major="computer_science",
        version="QD3568-2023",
        dataset="f1",
        intent_source="hybrid",
        top_k=5,
    )
    assert bundle.intent_source == "hybrid"

    with pytest.raises(ValidationError):
        hus_schemas.HUSRetrievalBundle(
            question="CSDL",
            normalized_question="csdl",
            major="computer_science",
            intent_source="semantic",
            top_k=5,
        )
