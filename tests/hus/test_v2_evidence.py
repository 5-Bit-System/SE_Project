"""Offline tests of AI calls 2 and 3 of the v2 Lookup pipeline."""

from __future__ import annotations

import re

import pytest
from langchain_core.runnables import RunnableLambda

from app.hus.citations import CitationResolver
from app.hus.rag_loader import HUSRAGData
from app.hus.retrieval import _body
from app.hus.v2 import evidence as evidence_module
from app.hus.v2.contracts import (
    AI_KNOWLEDGE_NOTICE,
    F3_NOTICE,
    F3_UNREVIEWED_NOTICE,
    EvidenceAnswer,
    KnowledgeAnswer,
    Point,
    QuestionFlag,
)
from app.hus.v2.course_briefs import CourseBrief
from app.hus.v2.evidence import answer_from_evidence
from app.schemas.hus import HUSQuestion

NONE = EvidenceAnswer(verdict="none")
MARKER = re.compile(r"\[\d+\]")


def brief(code, **changes):
    return CourseBrief(
        **changes, codes=[code], name="Môn mẫu", about="Môn này giới thiệu cách học từ dữ liệu.",
        topics=[{"title": f"Chủ đề {i}", "text": f"Nội dung số {i} của môn."} for i in (1, 2, 3)],
        tips=["Làm bài tập đều tay."])


@pytest.fixture(autouse=True)
def no_briefs(monkeypatch):
    # The tests below the brief ones must not change when course_briefs.json appears.
    monkeypatch.setattr(evidence_module, "brief_for", lambda code: None)


@pytest.fixture
def briefs(monkeypatch):
    monkeypatch.setattr(evidence_module, "brief_for", brief)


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


def ask(loaded, model, intent, *, codes=(), text="Câu hỏi", allow=True, **flags):
    question = HUSQuestion(question=text, major="computer_science", allow_generated_reference=allow)
    flag = QuestionFlag(dataset="f1", intent=intent, course_codes=list(codes), standalone_question=text, **flags)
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
    assert result.citations == [] and result.warnings == [] and not MARKER.search(result.reply)
    assert result.reply.count(F3_NOTICE) == 1
    assert result.facts == {"field": "content", "course_code": "MAT4080", "ai_calls": 1}
    course_chunks = loaded[0].chunks("f3", major="computer_science", course_code="MAT4080",
                                     allow_generated=True)
    assert model.prompts[0].count("] (") == len(course_chunks)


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
    assert result.reply.startswith(F3_NOTICE) and not MARKER.search(result.reply)
    assert result.citations == [] and result.warnings == []
    content = [c for c in loaded[0].chunks("f3", major="computer_science", course_code="MAT4080",
                                           allow_generated=True) if c.metadata["field"] == "content"]
    assert all(evidence_module._text(c) in result.reply for c in content[:3])
    assert model.calls == ["EvidenceAnswer"]
    assert "secret-key" not in caplog.text + result.reply


def test_no_model_is_extractive(loaded):
    result = ask(loaded, None, "introduction")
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


def candidates(loaded, dataset, field, codes=()):
    data = loaded[0]
    question = HUSQuestion(question="x", major="computer_science", allow_generated_reference=True)
    version = next(v for m, v in data.program_scopes().values() if m == "computer_science")
    return evidence_module._candidates(data, question, dataset=dataset, field=field, version=version,
                                       codes=list(codes))


def test_f3_candidates_are_every_passage_with_the_asked_field_first(loaded):
    source = loaded[0].chunks("f3", major="computer_science", course_code="MAT4080", allow_generated=True)
    found = candidates(loaded, "f3", "objectives", ["MAT4080"])
    expected = sorted(source, key=lambda c: c.metadata["field"] != "objectives")  # stable: source order
    assert [c.chunk_id for c in found] == [c.chunk_id for c in expected]


def test_f1_candidates_are_every_passage_of_the_programme(loaded):
    source = loaded[0].chunks("f1", major="computer_science")
    found = candidates(loaded, "f1", "careers")
    assert {_body(c) for c in found} == {_body(c) for c in source}
    assert len({c.chunk_id for c in found}) == len(found)
    assert not hasattr(evidence_module, "HUSHybridRetriever")


def test_the_length_cap_is_shared_between_the_asked_courses(loaded, monkeypatch):
    monkeypatch.setattr(evidence_module, "MAX_CONTEXT_CHARS", 3000)
    model = FakeModel(enough("Hai môn.", (1, 2)))
    ask(loaded, model, "course_content", codes=["MAT4080", "MAT2400"])
    assert " - MAT4080 " in model.prompts[0] and " - MAT2400 " in model.prompts[0]


@pytest.mark.parametrize("intent", ["course_content", "course_objectives", "how_to_study"])
def test_a_general_question_is_answered_by_the_brief_without_ai(loaded, briefs, intent):
    model = FakeModel()
    result = ask(loaded, model, intent, codes=["MAT4080"], overview=True)
    assert model.calls == []
    assert (result.status, result.generation_mode, result.facts["ai_calls"]) == ("answered", "extractive", 0)
    assert (result.citations, result.warnings) == ([], [])
    head = re.escape(F3_UNREVIEWED_NOTICE) + r"\n\n\*\*[^*\n]+ \(MAT4080\)\*\* là một học phần \d+ tín chỉ\. Môn này giới thiệu"
    assert re.match(head, result.reply)
    assert "- **Chủ đề 1:** Nội dung số 1 của môn." in result.reply and "- Làm bài tập đều tay." in result.reply
    assert result.reply.count(F3_UNREVIEWED_NOTICE) == 1 and not MARKER.search(result.reply)
    tips, topics = result.reply.index("**Khi học nên lưu ý:**"), result.reply.index("**Các chủ đề thường gặp:**")
    assert (tips < topics) == (intent == "how_to_study")


def test_several_briefs_share_one_notice(loaded, briefs):
    result = ask(loaded, FakeModel(), "course_content", codes=["MAT4080", "MAT2400"], overview=True)
    assert result.reply.count(F3_UNREVIEWED_NOTICE) == 1 and result.reply.count("là một học phần") == 2
    assert result.reply.index("(MAT4080)") < result.reply.index("(MAT2400)")


def test_brief_without_known_credits_drops_them(loaded, briefs):
    blocks = evidence_module._brief_blocks({"course_name": "Môn A", "credits": None}, "ABC1000",
                                           brief("ABC1000"), tips_first=False)
    assert blocks[0] == "**Môn A (ABC1000)** là một học phần. Môn này giới thiệu cách học từ dữ liệu."


@pytest.mark.parametrize("flags", [{}, {"overview": True, "detail": "full"}])
def test_a_specific_or_full_question_still_asks_the_model(loaded, briefs, flags):
    model = FakeModel(enough("Học theo nội dung.", (1,)))
    result = ask(loaded, model, "course_content", codes=["MAT4080"], **flags)
    assert model.calls == ["EvidenceAnswer"] and result.generation_mode == "grounded_llm"


def test_a_missing_brief_for_one_course_answers_with_the_model(loaded, monkeypatch):
    monkeypatch.setattr(evidence_module, "brief_for", lambda code: brief(code) if code == "MAT4080" else None)
    model = FakeModel(enough("Hai môn.", (1, 2)))
    ask(loaded, model, "course_content", codes=["MAT4080", "MAT2400"], overview=True)
    assert model.calls == ["EvidenceAnswer"]


def test_more_than_three_courses_are_not_answered_by_briefs(loaded, briefs):
    model = FakeModel(enough("Bốn môn.", (1,)))
    chunks = loaded[0].chunks("f3", major="computer_science", allow_generated=True)
    codes = list(dict.fromkeys(c.metadata["course_code"] for c in chunks))[:4]
    ask(loaded, model, "course_content", codes=codes, overview=True)
    assert model.calls == ["EvidenceAnswer"]


def test_difficulty_says_there_is_no_rating_then_shows_the_brief(loaded, briefs):
    result = ask(loaded, FakeModel(), "course_content", codes=["MAT4080"], overview=True, text="MAT4080 có khó không?")
    assert result.reply.startswith(f"{F3_UNREVIEWED_NOTICE}\n\n{evidence_module._NO_RATING}\n\n**")


def test_refusals_and_permission_come_before_the_brief(loaded, briefs):
    for text in ("Đề thi MAT4080 ra dạng gì?", "Thi MAT4080 có khó không?"):
        result = ask(loaded, FakeModel(), "course_content", codes=["MAT4080"], overview=True, text=text)
        assert result.diagnostic == "evidence_unavailable" and "Chủ đề" not in result.reply
    result = ask(loaded, FakeModel(), "course_content", codes=["MAT4080"], overview=True, allow=False)
    assert result.diagnostic == "permission_required" and "Chủ đề" not in result.reply


@pytest.mark.parametrize("model", [None, FakeModel(RuntimeError("secret-key"))])
@pytest.mark.parametrize("intent", ["course_content", "course_objectives"])
def test_failed_call_2_falls_back_to_the_brief(loaded, briefs, model, intent):
    result = ask(loaded, model, intent, codes=["MAT4080"])
    assert (result.status, result.generation_mode, result.citations) == ("answered", "extractive", [])
    assert "**Các chủ đề thường gặp:**" in result.reply and "secret-key" not in result.reply


@pytest.mark.parametrize("model", [None, FakeModel(knowledge=RuntimeError("secret-key"))])
@pytest.mark.parametrize("intent", ["how_to_study", "suggested_assessment"])
def test_failed_advice_falls_back_to_the_brief_with_tips_first(loaded, briefs, model, intent):
    result = ask(loaded, model, intent, codes=["MAT4080"])
    assert (result.status, result.generation_mode) == ("answered", "extractive")
    assert result.reply.startswith(F3_UNREVIEWED_NOTICE) and AI_KNOWLEDGE_NOTICE not in result.reply
    assert result.reply.index("**Khi học nên lưu ý:**") < result.reply.index("**Các chủ đề thường gặp:**")


@pytest.mark.parametrize("intent", ["how_to_study", "suggested_assessment"])
def test_specific_advice_is_ai_knowledge(loaded, briefs, intent):
    model = FakeModel(knowledge=KnowledgeAnswer(can_answer=True, summary="Nên luyện bài tập."))
    result = ask(loaded, model, intent, codes=["MAT4080"])
    assert model.calls == ["KnowledgeAnswer"] and result.reply.startswith(AI_KNOWLEDGE_NOTICE)
    assert result.citations == [] and result.reply.count(AI_KNOWLEDGE_NOTICE) == 1


@pytest.mark.parametrize("intent", ["how_to_study", "course_content"])
def test_no_ai_knowledge_without_a_course_of_the_programme(loaded, briefs, intent):
    data = loaded[0]
    codes = {major: {c.course_code for c in data.f2_courses(major=major, version=version)}
             for major, version in data.program_scopes().values()}
    other = sorted(set().union(*codes.values()) - codes["computer_science"])[0]
    for asked in ([], [other], ["MAT4080", other]):
        model = FakeModel(NONE, KnowledgeAnswer(can_answer=True, summary="Nên luyện bài tập."))
        result = ask(loaded, model, intent, codes=asked, overview=True)
        assert model.calls == [] and result.generation_mode is None
        assert AI_KNOWLEDGE_NOTICE not in result.reply


def test_the_brief_never_passes_for_the_answer_to_a_specific_question(loaded, briefs):
    failing = FakeModel(RuntimeError("down"), RuntimeError("down"))
    for intent in ("course_content", "how_to_study"):
        specific = ask(loaded, failing, intent, codes=["MAT4080"], text="Có học chuỗi Fourier không?")
        general = ask(loaded, failing, intent, codes=["MAT4080"], overview=True)
        assert evidence_module._GENERAL_ONLY in specific.reply
        assert evidence_module._GENERAL_ONLY not in general.reply


def test_reviewed_briefs_keep_the_plain_notice(loaded, monkeypatch):
    monkeypatch.setattr(evidence_module, "brief_for", lambda code: brief(code, reviewed=True))
    result = ask(loaded, FakeModel(), "course_content", codes=["MAT4080"], overview=True)
    assert result.reply.startswith(F3_NOTICE) and F3_UNREVIEWED_NOTICE not in result.reply
    monkeypatch.setattr(evidence_module, "brief_for", lambda code: brief(code, reviewed=code == "MAT4080"))
    mixed = ask(loaded, FakeModel(), "course_content", codes=["MAT4080", "MAT2400"], overview=True)
    assert mixed.reply.startswith(F3_UNREVIEWED_NOTICE) and F3_NOTICE not in mixed.reply


COMPARE = "So sánh nội dung MAT4080 và MAT2400"


def test_a_comparison_tells_the_model_what_to_say(loaded, briefs):
    model = FakeModel(enough("Khác nhau ở trọng tâm.", (1, 2)))
    result = ask(loaded, model, "course_content", codes=["MAT4080", "MAT2400"], text=COMPARE)
    assert model.calls == ["EvidenceAnswer"] and evidence_module._COMPARE_TASK in model.prompts[0]
    assert result.reply.startswith(F3_NOTICE)


@pytest.mark.parametrize("model", [None, FakeModel(TimeoutError()), FakeModel(NONE, TimeoutError())])
def test_a_failed_comparison_shows_both_courses_alike(loaded, briefs, model):
    result = ask(loaded, model, "course_content", codes=["MAT4080", "MAT2400"], text=COMPARE)
    assert result.reply.startswith(f"{F3_UNREVIEWED_NOTICE}\n\n{evidence_module._COMPARE_BUSY}\n\n**")
    assert result.reply.count("**Các chủ đề thường gặp:**") == 2 and "Khi học nên lưu ý" not in result.reply
    assert result.reply.index("(MAT4080)**") < result.reply.index("(MAT2400)**")


def test_a_comparison_with_one_brief_says_which_is_missing(loaded, monkeypatch):
    monkeypatch.setattr(evidence_module, "brief_for", lambda code: brief(code) if code == "MAT4080" else None)
    result = ask(loaded, FakeModel(TimeoutError()), "course_content", codes=["MAT4080", "MAT2400"], text=COMPARE)
    assert "(MAT2400)**\n\nMôn này chưa có phần giới thiệu" in result.reply
    assert result.reply.count("**Các chủ đề thường gặp:**") == 1


@pytest.mark.parametrize("major", ["computer_science", "data_science", "mathematics", "mathematics_informatics"])
@pytest.mark.parametrize("intent", ["careers", "further_study"])
def test_a_short_section_is_shown_whole_by_code(loaded, major, intent):
    question = HUSQuestion(question="x", major=major)
    flag = QuestionFlag(dataset="f1", intent=intent, standalone_question="x", overview=True)
    result = answer_from_evidence(*loaded, question=question, flag=flag, history=[], structured_model=FakeModel())
    assert (result.generation_mode, result.facts["ai_calls"]) == ("extractive", 0)
    assert len(result.citations) == len(set(MARKER.findall(result.reply))) >= 1
    passages = [c for c in loaded[0].chunks("f1", major=major) if c.metadata["field"] == intent]
    cited = {c.chunk_id for c in passages}
    assert all(c.metadata["chunk_id"] in cited for c in result.citations)


def test_jobs_listed_in_one_passage_are_shown_as_bullets(loaded):
    reply = ask(loaded, FakeModel(), "careers", overview=True).reply
    assert "có thể:\n- Làm chuyên gia" in reply and reply.count("\n- ") == 4 and ";" not in reply


def test_the_introduction_is_not_shown_alone(loaded):
    # The passage only says when the programme began.
    model = FakeModel(enough("Ngành học về máy tính.", (1,)))
    assert ask(loaded, model, "introduction", overview=True).generation_mode == "grounded_llm"


def test_a_long_section_still_asks_the_model(loaded):
    model = FakeModel(enough("Mục tiêu.", (1,)))
    result = ask(loaded, model, "program_objectives", overview=True)
    assert model.calls == ["EvidenceAnswer"] and result.generation_mode == "grounded_llm"


@pytest.mark.parametrize(("model", "overview"), [(FakeModel(), True), (FakeModel(TimeoutError()), False)])
def test_a_missing_section_is_not_replaced_by_another(loaded, monkeypatch, model, overview):
    real = evidence_module._candidates
    monkeypatch.setattr(evidence_module, "_candidates", lambda *a, **kw: [
        c for c in real(*a, **kw) if c.metadata["field"] != "careers"])
    result = ask(loaded, model, "careers", overview=overview)
    assert result.diagnostic == "retrieval_empty" and "chưa có phần việc làm" in result.reply


def test_a_failed_f1_call_shows_only_the_asked_field(loaded):
    result = ask(loaded, FakeModel(TimeoutError()), "further_study")
    fields = {c.chunk_id: c.metadata["field"] for c in loaded[0].chunks("f1", major="computer_science")}
    assert result.citations and {fields[c.metadata["chunk_id"]] for c in result.citations} == {"further_study"}


@pytest.mark.parametrize("text", [
    "Môn này có dạy mạng nơ ron không?", "MAT4080 có học đồ án ko", "Môn này có được thực hành trên máy không?"])
def test_not_mentioned_is_never_not_taught(loaded, briefs, text):
    note = evidence_module._NOT_CONFIRMED
    said = ask(loaded, FakeModel(enough("Các đoạn chưa thấy nhắc đến.", (1,))), "course_content", codes=["MAT4080"], text=text)
    assert said.generation_mode == "grounded_llm" and said.reply.index(note) < said.reply.index("chưa thấy nhắc")
    denied = ask(loaded, FakeModel(enough("Môn này không dạy phần đó.", (1,))), "course_content", codes=["MAT4080"], text=text)
    assert denied.generation_mode == "extractive" and "không dạy" not in denied.reply and note in denied.reply
    model = FakeModel(NONE, KnowledgeAnswer(can_answer=True, summary="Phần đó thường gặp."))
    general = ask(loaded, model, "course_content", codes=["MAT4080"], text=text)
    assert general.generation_mode == "ai_knowledge" and general.reply.index(note) < general.reply.index("thường gặp.")
    assert "tuyệt đối không kết luận" in model.prompts[0]


@pytest.mark.parametrize("text", ["MAT4080 có khó không?", "Học máy học những gì", "Môn này có cần học trước gì không"])
def test_other_questions_get_no_teaching_note(loaded, briefs, text):
    result = ask(loaded, FakeModel(), "course_content", codes=["MAT4080"], overview=True, text=text)
    assert evidence_module._NOT_CONFIRMED not in result.reply
