"""Offline tests of AI calls 2 and 3 of the v2 Lookup pipeline."""

from __future__ import annotations

import pytest
from langchain_core.runnables import RunnableLambda

from app.hus.citations import CitationResolver
from app.hus.rag_loader import HUSRAGData
from app.hus.v2.contracts import (
    AI_KNOWLEDGE_NOTICE,
    F3_NOTICE,
    EvidenceAnswer,
    KnowledgeAnswer,
    Point,
    QuestionFlag,
)
from app.hus.v2.evidence import MAX_CANDIDATES, answer_from_evidence
from app.schemas.hus import HUSQuestion

NONE = EvidenceAnswer(verdict="none")


class FakeModel:
    """Returns the prepared result for each schema; an exception instance is raised."""

    def __init__(self, evidence=None, knowledge=None):
        self.results = {EvidenceAnswer: evidence, KnowledgeAnswer: knowledge}
        self.calls: list[str] = []
        self.prompts: list[str] = []

    def with_structured_output(self, schema):
        def _call(prompt_value):
            self.calls.append(schema.__name__)
            self.prompts.append(prompt_value.to_string())
            result = self.results[schema]
            if isinstance(result, Exception):
                raise result
            return result

        return RunnableLambda(_call)


@pytest.fixture(scope="module")
def loaded():
    data = HUSRAGData.load_current()
    return data, CitationResolver(data)


def ask(loaded, model, intent, *, codes=(), text="Câu hỏi", allow=True):
    question = HUSQuestion(question=text, major="computer_science", allow_generated_reference=allow)
    flag = QuestionFlag(dataset="f1", intent=intent, course_codes=list(codes), standalone_question=text)
    return answer_from_evidence(*loaded, question=question, flag=flag,
                                history=[("user", "xin chào")], structured_model=model)


def enough(summary="Trả lời.", used=(3,), points=()):
    return EvidenceAnswer(verdict="enough", summary=summary, summary_sources=list(used), points=list(points))


def test_f1_answered_renumbers_to_used_candidates(loaded):
    model = FakeModel(enough(points=[Point(title="Nghề", text="Lập trình.", sources=[1, 3])]))
    result = ask(loaded, model, "careers", text="Ra trường làm gì?")
    assert result.reply == "Trả lời. [1]\n\n- **Nghề:** Lập trình. [1][2]"
    assert result.generation_mode == "grounded_llm"
    assert [c.citation_id for c in result.citations] == ["1", "2"]
    assert {c.dataset for c in result.citations} == {"f1"}
    assert result.facts == {"field": "careers", "ai_calls": 1}
    assert "Chương trình chuẩn" in model.prompts[0]


def test_f1_none_never_uses_call_3(loaded):
    model = FakeModel(NONE)
    result = ask(loaded, model, "introduction")
    assert (result.status, result.diagnostic, result.citations) == ("no_information", "retrieval_empty", [])
    assert model.calls == ["EvidenceAnswer"]


def test_mat4080_content_has_candidates_and_notice(loaded):
    model = FakeModel(enough("Học theo nội dung.", (1, 2)))
    result = ask(loaded, model, "course_content", codes=["MAT4080"], text="MAT4080 học gì?")
    assert result.reply.startswith(F3_NOTICE)
    assert "**MAT4080 — " in result.reply and "tín chỉ" in result.reply
    assert {c.metadata["course_code"] for c in result.citations} == {"MAT4080"}
    assert result.facts == {"field": "content", "course_code": "MAT4080", "ai_calls": 1}
    course_chunks = loaded[0].chunks("f3", major="computer_science", course_code="MAT4080",
                                     allow_generated=True)
    assert model.prompts[0].count("] (") == len(course_chunks) <= MAX_CANDIDATES


def test_advice_skips_the_evidence_call(loaded):
    model = FakeModel(knowledge=KnowledgeAnswer(can_answer=True, summary="Nên luyện bài tập.", points=[
        Point(title="Luyện đều", text="Làm bài sau mỗi buổi."), Point(title="Đoán đề", text="Đề thi thường có 5 câu.")]))
    result = ask(loaded, model, "how_to_study", codes=["MAT4080"])
    assert model.calls == ["KnowledgeAnswer"] and "Luyện đều" in result.reply
    assert "Đề thi" not in result.reply  # the claim is dropped, the rest of the answer stays


def test_f3_none_uses_ai_knowledge(loaded):
    model = FakeModel(NONE, KnowledgeAnswer(can_answer=True, summary="Nên luyện bài tập."))
    result = ask(loaded, model, "course_content", codes=["MAT4080"])
    assert result.reply.startswith(AI_KNOWLEDGE_NOTICE)
    assert result.reply.endswith("Nên luyện bài tập.")
    assert (result.generation_mode, result.citations, result.facts["ai_calls"]) == ("ai_knowledge", [], 2)


@pytest.mark.parametrize(("knowledge", "diagnostic"), [
    (RuntimeError("secret-key"), "provider_error"),
    (KnowledgeAnswer(can_answer=False), "evidence_unavailable"),
    (KnowledgeAnswer(can_answer=True, summary="Môn này có 3 tín chỉ."), "output_rejected"),
])
def test_call_3_without_a_usable_answer(loaded, knowledge, diagnostic):
    result = ask(loaded, FakeModel(NONE, knowledge), "course_content", codes=["MAT4080"])
    assert (result.status, result.diagnostic) == ("no_information", diagnostic)
    assert "secret-key" not in result.reply


@pytest.mark.parametrize("evidence", [
    enough("x", (99,)),
    enough("x", (1,), [Point(text="y", sources=[99])]),
    enough("x", (0,)),
    enough("Môn này 4 tín chỉ", (1,)),
    RuntimeError("secret-key"),
    None,
])
def test_bad_or_failed_call_2_is_extractive_without_call_3(loaded, evidence, caplog):
    model = FakeModel(evidence)
    result = ask(loaded, model, "course_content", codes=["MAT4080"])
    assert (result.status, result.generation_mode) == ("answered", "extractive")
    assert result.reply.startswith(F3_NOTICE) and "[1] " in result.reply
    assert len(result.citations) == 3
    assert model.calls == ["EvidenceAnswer"]
    assert "secret-key" not in caplog.text + result.reply


def test_no_model_is_extractive(loaded):
    result = ask(loaded, None, "careers")
    assert (result.generation_mode, result.facts["ai_calls"]) == ("extractive", 0)
    assert result.reply.startswith("Chương trình chuẩn:") and result.citations


@pytest.mark.parametrize(("intent", "codes", "allow", "status", "diagnostic"), [
    ("course_content", [], True, "needs_clarification", "clarification_required"),
    ("course_content", ["ZZZ9999"], True, "no_information", "evidence_unavailable"),
    ("course_content", ["MAT4080"], False, "needs_clarification", "permission_required"),
    ("official_assessment", ["MAT4080"], True, "no_information", "evidence_unavailable"),
])
def test_stops_without_any_ai_call(loaded, intent, codes, allow, status, diagnostic):
    model = FakeModel()
    result = ask(loaded, model, intent, codes=codes, allow=allow)
    assert (result.status, result.diagnostic, result.facts["ai_calls"]) == (status, diagnostic, 0)
    assert model.calls == []
    if intent == "official_assessment":
        assert "tỷ lệ điểm" in result.reply


def test_the_model_decides_before_it_writes():
    assert next(iter(EvidenceAnswer.model_json_schema()["properties"])) == "verdict"
    assert next(iter(KnowledgeAnswer.model_json_schema()["properties"])) == "can_answer"


def test_answer_without_accents_is_asked_again_once(loaded):
    bad = "Hoc may nghien cuu cach xay dung mo hinh tu du lieu de du doan."
    model = FakeModel(enough(bad, (1,)))
    result = ask(loaded, model, "course_content", codes=["MAT4080"])
    assert model.calls == ["EvidenceAnswer"] * 2 and result.facts["ai_calls"] == 2
    assert result.generation_mode == "extractive" and bad not in result.reply
