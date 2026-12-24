"""No request of a question is lost, the "more" note is true, and keywords cover what the AI cannot."""

import pytest
from langgraph.checkpoint.memory import MemorySaver

from app.hus.rag_loader import HUSRAGData
from app.hus.v2.compose import MORE, compose
from app.hus.v2.contracts import FlagPart, PipelineAnswer, QuestionFlag
from app.hus.v2.flagging import check_flag, keyword_flag, same_question_next_course
from app.schemas.hus import HUSQuestion
from app.services.hus_service import HUSRAGRuntime
from tests.hus.test_v2_pipeline import FakeModel

MAJOR, VERSION, ML = "data_science", "QD3569-2023", "MAT3533"
THREE = "Học máy mấy tín, có cần học xác suất trước không và học thế nào?"
BRIEF = "## Nội dung môn học"


@pytest.fixture(scope="module")
def data():
    return HUSRAGData.load_current()


@pytest.fixture(scope="module")
def courses(data):
    return data.f2_courses(major=MAJOR, version=VERSION)


def part(intent, codes=(ML,), **kw):
    return FlagPart(dataset="f2", intent=intent, course_codes=list(codes),
                    standalone_question=kw.pop("q", intent), **kw)


def flag(intent, second=None, codes=(ML,), **kw):
    return QuestionFlag(**part(intent, codes, **kw).model_dump(), second=second)


def ask(data, model, *questions, major=MAJOR):
    runtime = HUSRAGRuntime(data, chat_model=model, structured_model=model, checkpointer=MemorySaver(), pipeline="v2")
    return [runtime.chat(HUSQuestion(question=q, major=major, allow_generated_reference=True), account_id="a")
            for q in questions][-1]


def checked(courses, given, question):
    return check_flag(given, question=question, courses=courses, groups=[])


def intents(got):
    return [p.intent for p in got.parts()]


AI_FLAGS = {
    "down": TimeoutError(),
    "prerequisites_lost_content": flag("credits", part("prerequisites")).model_copy(update={"has_more": True}),
    "prerequisites_silent": flag("credits", part("prerequisites")),
    "middle_lost": flag("credits", part("how_to_study")).model_copy(update={"has_more": True}),
    "one_request": flag("credits"),
    "read_as_verdict": flag("prerequisites", codes=(ML, "MAT2323")),
}


@pytest.mark.parametrize("given", AI_FLAGS.values(), ids=AI_FLAGS)
def test_all_three_requests_are_answered(data, given):
    reply = ask(data, FakeModel(QuestionFlag=given), THREE)
    assert "**Số tín chỉ:** 3" in reply.reply and "**Tiên quyết:**" in reply.reply and BRIEF in reply.reply
    assert MORE not in reply.reply
    assert [p["intent"] for p in reply.hus_answer.facts["parts"]] in (
        ["course_info", "course_content"], ["course_info", "how_to_study"])


@pytest.mark.parametrize("given", [TimeoutError(), flag("credits")], ids=["down", "one_request"])
def test_credits_and_tips_about_the_open_course(data, given):
    reply = ask(data, FakeModel(QuestionFlag=given), "học máy mấy tín", "môn đó mấy tín và nên ôn gì?")
    assert [p["intent"] for p in reply.hus_answer.facts["parts"]] == ["credits", "how_to_study"]


@pytest.mark.parametrize(("question", "given", "expected"), [
    ("học máy mấy tín", flag("credits"), ["credits"]),
    ("học máy cần học gì trước", flag("prerequisites"), ["prerequisites"]),
    ("học máy cần chuẩn bị gì trước", flag("how_to_study"), ["how_to_study"]),
    ("học máy có cần học xác suất trước không", flag("table_question"), ["table_question"]),
    ("môn nào cần học máy trước", flag("dependents"), ["dependents"]),
    ("chưa học xác suất thì học máy mấy tín, học thế nào", flag("table_question"), ["table_question"]),
    ("học máy và xác suất thống kê mấy tín, học gì", flag("credits", codes=(ML, "MAT2323")), ["credits"]),
    ("học máy mấy tín, ngành ra làm gì", flag("credits", part("careers", ())), ["credits", "careers"]),
])
def test_no_part_is_added_that_was_not_asked(courses, question, given, expected):
    got = checked(courses, given, question)
    assert intents(got) == expected and not got.has_more


@pytest.mark.parametrize(("question", "expected", "more"), [
    ("mon hoc may may tin, co can hoc xstk truoc ko, hoc ntn", ["course_info", "course_content"], False),
    ("học máy mã gì, bắt buộc hay tự chọn và nội dung", ["course_info", "course_content"], False),
    ("học máy bao nhiêu tín chỉ, học sao cho tốt", ["credits", "how_to_study"], False),
    ("học máy mấy tín, mấy tiết, học thế nào", ["credits", "course_content"], True),
    ("học máy mấy tín, mấy tiết", ["credits", "hours"], False),
    ("môn nào cần học máy trước, học máy mấy tín", ["credits", "dependents"], False),
])
def test_wording_decides_what_must_be_covered(courses, question, expected, more):
    got = checked(courses, flag("credits"), question)
    assert (intents(got), got.has_more) == (expected, more)


def test_a_third_request_about_something_else_is_still_mentioned(courses):
    given = flag("credits", part("how_to_study")).model_copy(update={"has_more": True})
    assert checked(courses, given, "học máy mấy tín, cần gì trước, học phí bao nhiêu, học ra sao").has_more


def answer(status="answered"):
    return PipelineAnswer("Trả lời.\n\nNguồn [1]: x", status=status)


def test_the_more_note_names_what_was_answered():
    one = compose([(flag("credits"), answer())], has_more=True).reply
    assert one == f"Trả lời.\n\nMình mới trả lời phần: số tín chỉ. {MORE}\n\nNguồn [1]: x"
    two = [(flag("credits"), answer()), (flag("how_to_study"), answer())]
    assert f"phần: số tín chỉ, cách học. {MORE}\n\nNguồn" in compose(two, has_more=True).reply
    two = [(flag("credits"), answer()), (flag("how_to_study"), answer("no_information"))]
    assert f"phần: số tín chỉ. {MORE}" in compose(two, has_more=True).reply
    failed = compose([(flag("credits"), answer("no_information"))], has_more=True).reply
    assert MORE in failed and "mới trả lời" not in failed


@pytest.mark.parametrize("question", ["còn 1?", "còn 1 thì sao", "thế còn 3"])
def test_the_next_number_repeats_the_question_without_the_model(data, question):
    model = FakeModel()
    reply = ask(data, model, "giải tích 2 mấy tín", question, major="mathematics")
    assert f"Giải tích {question.split()[2 if question.startswith('thế') else 1][0]}" in reply.reply
    assert reply.hus_answer.facts["field"] == "credits" and model.calls == []


@pytest.mark.parametrize("last", [
    {"dataset": "f2", "intent": "credits", "course_codes": ["MAT2302", "MAT2303"]},
    {"dataset": "f2", "intent": "dependents", "course_codes": ["MAT2303"]},
    {"dataset": "f2", "intent": "credits", "course_codes": []},
])
def test_a_number_after_a_list_is_left_to_the_model(data, last):
    courses = next(data.f2_courses(major=m, version=v) for m, v in data.program_scopes().values() if m == "mathematics")
    assert same_question_next_course("còn 1", last, courses) is None


@pytest.mark.parametrize(("question", "intent", "overview"), [
    ("ngành này ra làm gì", "careers", True),
    ("ngành này ra trường làm gì", "careers", True),
    ("học tiếp được không", "further_study", True),
    ("chuẩn đầu ra của ngành là gì", "program_objectives", True),
    ("giới thiệu ngành", "introduction", True),
    ("ngành này ra trường làm ngân hàng được không", "careers", False),
    ("học thạc sĩ ở nước ngoài được không", "further_study", False),
])
def test_keywords_pick_the_programme_section(question, intent, overview):
    got = keyword_flag({}, question)
    assert (got.dataset, got.intent, got.overview) == ("f1", intent, overview)


def test_a_referred_course_keeps_both_requests(data):
    reply = ask(data, FakeModel(QuestionFlag=flag("credits", part("how_to_study"), codes=())),
                "học máy với xác suất thống kê mấy tín", "môn đầu tiên đó mấy tín và nên ôn gì")
    assert BRIEF in reply.reply or "## Cách học" in reply.reply
