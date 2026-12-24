"""What a student reads when the AI cannot flag the question."""

import pytest
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.memory import MemorySaver

from app.hus.rag_loader import HUSRAGData
from app.hus.v2.contracts import QuestionFlag
from app.hus.v2.workflow import KEYWORDS_ONLY
from app.schemas.hus import HUSQuestion
from app.services.hus_service import HUSRAGRuntime


class FakeModel:
    def __init__(self, out):
        self.out = out

    def with_structured_output(self, schema):
        def call(prompt):
            if isinstance(self.out, Exception):
                raise self.out
            return self.out
        return RunnableLambda(call)


@pytest.fixture(scope="module")
def data():
    return HUSRAGData.load_current()


def ask(data, out, *questions):
    model = None if out is None else FakeModel(out)
    runtime = HUSRAGRuntime(data, chat_model=model, structured_model=model, checkpointer=MemorySaver(), pipeline="v2")
    return [runtime.chat(HUSQuestion(question=q, major="computer_science"), account_id="a") for q in questions]


KEYWORD_QUESTION = "học máy mấy tín, thầy nào dạy hay"


@pytest.mark.parametrize("out", [TimeoutError(), None])
def test_a_keyword_answer_says_it_may_be_partial(data, out):
    reply = ask(data, out, KEYWORD_QUESTION)[0]
    assert reply.hus_answer.status == "answered" and reply.reply.count(KEYWORDS_ONLY) == 1
    assert reply.reply.split("\n\n")[-1].startswith("Nguồn [")


def test_the_note_does_not_stay_for_the_next_turn(data):
    first, second = ask(data, TimeoutError(), KEYWORD_QUESTION, "học máy mấy tín")
    assert KEYWORDS_ONLY in first.reply and KEYWORDS_ONLY not in second.reply


def test_an_ai_flag_has_no_note(data):
    out = QuestionFlag(dataset="f2", intent="credits", course_codes=["MAT3533"], standalone_question="x")
    assert KEYWORDS_ONLY not in ask(data, out, KEYWORD_QUESTION)[0].reply


def test_an_unreadable_sentence_is_not_blamed(data):
    reply = ask(data, TimeoutError(), "kể chuyện cười đi")[0].reply
    assert reply.startswith("Trợ lý AI hiện chưa trả lời được") and "chưa hiểu" not in reply
    assert KEYWORDS_ONLY not in reply


OUT = QuestionFlag(dataset="out_of_scope", intent="none", standalone_question="x")


@pytest.mark.parametrize("out", [OUT, TimeoutError(), None])
@pytest.mark.parametrize("question, missing", [
    ("học phí kỳ này", "học phí"), ("hoc bong the nao", "học bổng"), ("điểm chuẩn năm nay", "điểm chuẩn"),
    ("lịch thi khi nào có", "lịch thi"), ("cho xem thời khóa biểu", "thời khóa biểu"),
])
def test_missing_data_is_named(data, out, question, missing):
    reply = ask(data, out, question)[0]
    assert reply.reply.startswith(f"Mình chưa có dữ liệu về {missing}.\n\n")
    assert reply.hus_answer.status == "no_information" and KEYWORDS_ONLY not in reply.reply
