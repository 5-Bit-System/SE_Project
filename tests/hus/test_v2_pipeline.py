"""v2 Lookup: flag checks and graph wiring, offline."""

import pytest
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.memory import MemorySaver

from app.hus.rag_loader import HUSRAGData
from app.hus.v2.contracts import EvidenceAnswer, FlagPart, KnowledgeAnswer, QuestionFlag
from app.hus.v2.flagging import flag_question, keyword_flag
from app.hus.v2.series import find_series, settled_course
from app.schemas.hus import HUSQuestion
from app.services.hus_service import HUSRAGRuntime

MAJOR, VERSION = "computer_science", "QD3568-2023"


class FakeModel:
    def __init__(self, **outputs):
        self.outputs, self.calls, self.prompts = outputs, [], []

    def with_structured_output(self, schema):
        def call(prompt):
            self.calls.append(schema.__name__)
            self.prompts.append(prompt.to_string())
            out = self.outputs[schema.__name__]
            if isinstance(out, Exception):
                raise out
            return out
        return RunnableLambda(call)


@pytest.fixture(scope="module")
def data():
    return HUSRAGData.load_current()


def flag(dataset, intent, **kw):
    return QuestionFlag(dataset=dataset, intent=intent, standalone_question=kw.pop("q", "câu hỏi"), **kw)


def ask(data, model, *questions):
    runtime = HUSRAGRuntime(data, chat_model=model, structured_model=model, checkpointer=MemorySaver(), pipeline="v2")
    return [runtime.chat(HUSQuestion(question=q, major=MAJOR, allow_generated_reference=True), account_id="a")
            for q in questions][-1]


def run_flag(data, out, question="câu hỏi"):
    return flag_question(FakeModel(QuestionFlag=out), question=question, major=MAJOR, version=VERSION, history=[],
                         courses=data.f2_courses(major=MAJOR, version=VERSION),
                         groups=data.f2_group_rules(major=MAJOR, version=VERSION))


def test_intent_decides_the_dataset():
    assert flag("f2", "how_to_study").dataset == "f3"
    assert flag("clarify", "credits").intent == "none"
    with pytest.raises(ValueError):
        flag("f1", "none")


def test_made_up_codes_and_groups_are_dropped(data):
    got = run_flag(data, flag("f2", "course_list", group_key="IX"))
    assert (got.dataset, got.group_key) == ("f2", None)
    got = run_flag(data, flag("f3", "course_content", course_codes=["MAT9999"]))
    assert got.dataset == "clarify" and got.reason
    typed = run_flag(data, flag("f3", "course_content", course_codes=["MAT9999"]), "MAT9999 học gì")
    assert typed.course_codes == ["MAT9999"]  # the answer step says it does not exist


def test_required_list_costs_one_call(data):
    model = FakeModel(QuestionFlag=flag("f2", "course_list", course_type="required"))
    reply = ask(data, model, "kiến thức bắt buộc gồm những môn gì")
    assert model.calls == ["QuestionFlag"]
    assert reply.hus_answer.status == "answered" and reply.hus_answer.dataset == "f2"
    required = {c.course_code for c in data.f2_courses(major=MAJOR, version=VERSION)
                if c.membership["course_type"] == "required"}
    optional = {c.course_code for c in data.f2_courses(major=MAJOR, version=VERSION)
                if c.membership["course_type"] == "elective" and c.membership["course_group"] != "V.3.2"}
    assert all(code in reply.reply for code in required) and not any(code in reply.reply for code in optional)


def test_greeting_and_other_major_need_no_call(data):
    model = FakeModel()
    assert ask(data, model, "chào").mode == "basic_chat"
    assert ask(data, model, "ngành khoa học dữ liệu có mấy tín chỉ").hus_answer.diagnostic.code == "scope_conflict"
    assert model.calls == []


def test_f3_uses_ai_knowledge_only_without_data(data):
    chosen = flag("f3", "course_content", course_codes=["MAT4080"])
    model = FakeModel(QuestionFlag=chosen, EvidenceAnswer=EvidenceAnswer(verdict="enough", summary="Đọc", summary_sources=[1]))
    assert ask(data, model, "khóa luận học những gì").generation_mode == "grounded_llm"
    assert model.calls == ["QuestionFlag", "EvidenceAnswer"]
    model = FakeModel(QuestionFlag=chosen, EvidenceAnswer=EvidenceAnswer(verdict="none"),
                      KnowledgeAnswer=KnowledgeAnswer(can_answer=True, summary="Chọn đề tài sớm."))
    reply = ask(data, model, "khóa luận học những gì")
    assert reply.generation_mode == "ai_knowledge" and "kiến thức chung của AI" in reply.reply
    assert reply.hus_answer.citations == []


def test_history_reaches_the_flag_step(data):
    model = FakeModel(QuestionFlag=flag("f2", "course_info", course_codes=["MAT3533"]))
    ask(data, model, "học máy", "nó mấy tín")
    assert "môn đang nói tới: MAT3533" in model.prompts[-1]


def test_model_failure_falls_back_to_keywords(data):
    model = FakeModel(QuestionFlag=RuntimeError("quota"))
    reply = ask(data, model, "MAT3533 có bao nhiêu tín chỉ")
    assert reply.hus_answer.status == "answered" and reply.hus_answer.dataset == "f2"
    assert keyword_flag({"route": "f2", "field": "credits", "course_code": "MAT3533"}, "x").intent == "credits"


# --- Course series ---------------------------------------------------------------------------


@pytest.mark.parametrize(("major", "question", "name"), [
    ("computer_science", "giải tích mấy tín chỉ", "Giải tích"),
    ("computer_science", "giai tich hoc ra sao", "Giải tích"),
    ("computer_science", "giải tích 3 học ra sao", None),
    ("computer_science", "giải tích 1 và 2 khác nhau thế nào", None),
    ("computer_science", "giải tích số học gì", None),
    ("mathematics", "giải tích số học gì", "Giải tích số"),
    ("mathematics", "giải tích hàm học gì", None),
    ("mathematics", "ĐSTT cần học trước gì", "Đại số tuyến tính"),
    ("computer_science", "ĐSTT cần học trước gì", None),
    ("mathematics", "xác suất học thế nào", "Xác suất"),
    ("computer_science", "học máy khó không", None),
])
def test_a_series_is_a_name_typed_without_its_number(data, major, question, name):
    from app.hus.course_aliases import DEFAULT_MAJOR_ALIASES, resolve_course_details
    from app.hus.text_utils import COURSE_FIELD_TERMS

    version = next(v for m, v in data.program_scopes().values() if m == major)
    courses = data.f2_courses(major=major, version=version)
    hints = resolve_course_details(
        question, courses, major_aliases=DEFAULT_MAJOR_ALIASES, field_terms=COURSE_FIELD_TERMS)
    found = find_series(question, courses, hints)
    assert (found.name if found else None) == name


def test_the_conversation_settles_a_series(data):
    series = find_series("giải tích", data.f2_courses(major=MAJOR, version=VERSION))
    assert series.codes == ["MAT2501", "MAT2502", "MAT2503"]
    assert settled_course(series, [("user", "giải tích 3 mấy tín")], None) == "MAT2503"
    assert settled_course(series, [("assistant", "(môn đang nói tới: MAT2502) cần Giải tích 1")], None) == "MAT2502"
    assert settled_course(series, [("assistant", "Có Giải tích 1, Giải tích 2, Giải tích 3")], None) is None
    assert settled_course(series, [], "MAT2501") == "MAT2501"


def test_a_series_shows_every_course_instead_of_picking_one(data):
    model = FakeModel(QuestionFlag=flag("f2", "credits", course_codes=["MAT2501"]))
    reply = ask(data, model, "giải tích mấy tín chỉ")
    assert all(code in reply.reply for code in ("MAT2501", "MAT2502", "MAT2503"))
    model = FakeModel(QuestionFlag=flag("f3", "how_to_study", course_codes=["MAT2501"]))
    reply = ask(data, model, "giải tích học ra sao")
    assert reply.hus_answer.status == "needs_clarification" and model.calls == ["QuestionFlag"]
    assert "Giải tích 3" in reply.reply and "cách học môn nào" in reply.reply


# --- Two requests in one question ------------------------------------------------------------


def second(dataset, intent, **kw):
    return FlagPart(dataset=dataset, intent=intent, standalone_question=kw.pop("q", "ý hai"), **kw)


def test_two_requests_are_both_answered(data):
    model = FakeModel(
        QuestionFlag=flag("f2", "prerequisites", course_codes=["MAT2503"],
                          second=second("f3", "how_to_study", course_codes=["MAT2503"])),
        KnowledgeAnswer=KnowledgeAnswer(can_answer=True, summary="Luyện xét hội tụ."))
    reply = ask(data, model, "giải tích 3 cần học trước môn gì, học ra sao")
    assert reply.reply.index("## Môn cần học trước") < reply.reply.index("## Cách học")
    assert "MAT2502" in reply.reply and "Luyện xét hội tụ" in reply.reply
    assert sorted(model.calls) == ["KnowledgeAnswer", "QuestionFlag"]
    assert reply.hus_answer.status == "answered" and reply.generation_mode == "ai_knowledge"
    assert reply.hus_answer.facts["course_code"] == "MAT2503"


def test_citations_of_the_second_request_are_renumbered(data):
    model = FakeModel(QuestionFlag=flag("f2", "program_credits",
                                        second=second("f2", "credits", course_codes=["MAT3533"])))
    reply = ask(data, model, "ngành bao nhiêu tín, học máy mấy tín")
    assert [c.citation_id for c in reply.hus_answer.citations] == ["1", "2"]
    assert "tín chỉ [2]" in reply.reply and "Nguồn [2]" in reply.reply


@pytest.mark.parametrize("first_out", [True, False])
def test_a_request_out_of_scope_does_not_block_the_other(data, first_out):
    good, bad = ("f2", "credits", ["MAT3533"]), ("out_of_scope", "none", [])
    a, b = (bad, good) if first_out else (good, bad)
    model = FakeModel(QuestionFlag=flag(a[0], a[1], course_codes=a[2],
                                        second=second(b[0], b[1], course_codes=b[2])))
    reply = ask(data, model, "học máy mấy tín, học phí bao nhiêu")
    assert reply.hus_answer.status == "answered" and reply.hus_answer.dataset == "f2"
    assert reply.reply.index("3 tín chỉ") < reply.reply.index("ngoài phạm vi")


def test_a_second_request_that_is_not_one_is_dropped(data):
    same = dict(course_codes=["MAT3533"])
    got = run_flag(data, flag("f3", "course_content", second=second("f3", "course_objectives", **same), **same))
    assert (got.intent, got.second) == ("course_content", None)
    got = run_flag(data, flag("f2", "credits", second=second("f2", "prerequisites", **same), **same))
    assert (got.intent, got.second) == ("course_info", None)
    got = run_flag(data, flag("f2", "credits", second=second("f2", "credits", **same), **same))
    assert got.second is None
    broken = QuestionFlag.model_validate({"dataset": "f2", "intent": "credits", "standalone_question": "x",
                                          "second": {"dataset": "f3", "intent": "none", "standalone_question": "y"}})
    assert broken.second is None and broken.intent == "credits"


def test_a_third_request_is_mentioned(data):
    model = FakeModel(QuestionFlag=flag("f2", "program_credits", has_more=True))
    assert "hỏi tiếp phần còn lại" in ask(data, model, "x").reply


def test_course_info_names_credits_block_and_prerequisites(data):
    model = FakeModel(QuestionFlag=flag("f2", "course_info", course_codes=["MAT2503"]))
    reply = ask(data, model, "thông tin giải tích 3").reply
    assert "**Số tín chỉ:** 2" in reply and "**Thuộc khối:**" in reply and "MAT2502" in reply


def test_a_full_house_asks_to_send_again(data, monkeypatch):
    from app.services import hus_service

    monkeypatch.setattr(hus_service, "TURN_WAIT_SECONDS", 0.01)
    model = FakeModel(QuestionFlag=flag("f2", "program_credits"))
    runtime = HUSRAGRuntime(data, chat_model=model, structured_model=model, checkpointer=MemorySaver(), pipeline="v2")
    for _ in range(hus_service.MAX_TURNS_AT_ONCE):
        runtime._turns.acquire()
    reply = runtime.chat(HUSQuestion(question="x", major=MAJOR), account_id="a")
    assert reply.hus_answer.diagnostic.code == "busy" and model.calls == []
    runtime._turns.release()
    assert runtime.chat(HUSQuestion(question="x", major=MAJOR), account_id="a").hus_answer.status == "answered"
    assert runtime._turns.acquire(blocking=False)  # the turn was given back


def flag_prompt(model):
    return next(p for p in reversed(model.prompts) if "Câu hỏi cần gắn cờ" in p)


def test_a_short_reply_completes_the_question_we_asked_back(data):
    model = FakeModel(QuestionFlag=flag("f3", "course_content", course_codes=["MAT2501"]))
    ask(data, model, "giải tích học những gì", "số 2")
    assert "giải tích học những gì (ý là môn Giải tích 2)" in flag_prompt(model)
    model = FakeModel(QuestionFlag=flag("f3", "how_to_study"))
    ask(data, model, "học thế nào cho tốt", "học máy")
    assert "học thế nào cho tốt (ý là môn Học máy)" in flag_prompt(model)
    ask(data, model, "học thế nào cho tốt", "khung chương trình")
    assert "ý là môn" not in flag_prompt(model)


def test_source_lines_come_last_so_the_page_can_hide_them(data):
    model = FakeModel(QuestionFlag=flag("f2", "credits", course_codes=["MAT3533"], has_more=True,
                                        second=second("out_of_scope", "none", q="Học phí bao nhiêu?")))
    reply = ask(data, model, "học máy mấy tín, học phí").reply
    assert "“Học phí bao nhiêu?” nằm ngoài phạm vi" in reply
    assert reply.split("\n\n")[-1].startswith("Nguồn [1]:") and "xét tiên quyết" not in reply


def test_credits_of_a_series_are_one_line_each(data):
    model = FakeModel(QuestionFlag=flag("f2", "credits"))
    reply = ask(data, model, "giải tích mấy tín chỉ").reply
    assert reply.startswith("Giải tích gồm 3 môn:\n\n- **MAT2501 — Giải tích 1:** 4 tín chỉ [1]\n")
    assert "[3]" in reply and "###" not in reply


@pytest.mark.parametrize("question", ["bạn làm được gì", "bạn có thể giúp gì cho mình", "bot trả lời được những câu hỏi nào"])
def test_asking_what_the_bot_does_needs_no_call(data, question):
    model = FakeModel()
    reply = ask(data, model, question)
    assert reply.mode == "basic_chat" and "môn cần học trước" in reply.reply and model.calls == []


def test_course_questions_are_not_about_the_bot(data):
    model = FakeModel(QuestionFlag=flag("f3", "course_content", course_codes=["MAT3533"]))
    ask(data, model, "học máy làm được gì")
    assert model.calls[0] == "QuestionFlag"
