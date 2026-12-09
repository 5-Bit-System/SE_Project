"""Contract tests for inline citations [1], [2] and HUSChatReply schema synchronization."""

from __future__ import annotations

import pytest

from app.hus.graph.nodes import basic_reply
from app.hus.rag_loader import HUSRAGData
from app.schemas.hus import HUSChatReply, HUSCitation, HUSQuestion
from tests.hus.conftest import FakeHUSChatModel, make_test_runtime


@pytest.fixture(scope="module")
def rag_data() -> HUSRAGData:
    return HUSRAGData.load_current()


def test_hus_chat_reply_schema_defaults_and_validation():
    reply = HUSChatReply(mode="hus_rag", reply="Extractive text")
    assert set(reply.model_dump()) == {"mode", "reply", "hus_answer"}
    reply_llm = HUSChatReply(mode="hus_rag", reply="Grounded [1]", generation_mode="grounded_llm")
    assert set(reply_llm.model_dump()) == {"mode", "reply", "hus_answer", "generation_mode"}
    with pytest.raises(Exception):
        HUSChatReply(mode="invalid_mode", reply="test")  # type: ignore[arg-type]


def test_basic_chat_and_sequential_citations(rag_data: HUSRAGData):
    rt = make_test_runtime(
        rag_data,
        chat_model=FakeHUSChatModel(
            reply_override="### Thông tin học phần\n- Mã học phần: MAT3507 [1]\nNội dung về CSDL quan hệ [2]."
        ),
    )
    basic = rt.chat(HUSQuestion(question="Xin chào", major="computer_science"), account_id="u-cite")
    assert basic.mode == "basic_chat" and basic.reply == basic_reply("Xin chào")

    res = rt.chat(
        HUSQuestion(
            question="Môn CSDL học gì?",
            major="computer_science",
            version="QD3568-2023",
            allow_generated_reference=True,
        ),
        account_id="u-cite",
    )
    assert res.generation_mode == "grounded_llm"
    assert "[1]" in res.reply
    cits = res.hus_answer.citations
    assert len(cits) >= 1 and all(isinstance(c, HUSCitation) for c in cits)
    assert [c.citation_id for c in cits] == [str(i) for i in range(1, len(cits) + 1)]
