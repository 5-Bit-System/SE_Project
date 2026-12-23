"""v2 Lookup: flag checks and graph wiring, offline."""

import pytest
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.memory import MemorySaver

from app.hus.rag_loader import HUSRAGData
from app.hus.v2.contracts import EvidenceAnswer, KnowledgeAnswer, QuestionFlag
from app.hus.v2.flagging import flag_question, keyword_flag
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
    chosen = flag("f3", "how_to_study", course_codes=["MAT4080"])
    model = FakeModel(QuestionFlag=chosen, EvidenceAnswer=EvidenceAnswer(verdict="enough", summary="Đọc", summary_sources=[1]))
    assert ask(data, model, "khóa luận học như thế nào").generation_mode == "grounded_llm"
    assert model.calls == ["QuestionFlag", "EvidenceAnswer"]
    model = FakeModel(QuestionFlag=chosen, EvidenceAnswer=EvidenceAnswer(verdict="none"),
                      KnowledgeAnswer=KnowledgeAnswer(can_answer=True, summary="Chọn đề tài sớm."))
    reply = ask(data, model, "khóa luận học như thế nào")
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
