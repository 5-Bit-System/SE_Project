"""Whole conversations that code answers without any AI call."""

from __future__ import annotations

import re

import pytest
from langgraph.checkpoint.memory import MemorySaver

from app.hus.rag_loader import HUSRAGData
from app.hus.v2.direct import plain_course_question
from app.hus.v2.mentions import named_courses, plain
from app.schemas.hus import HUSQuestion
from app.services.hus_service import HUSRAGRuntime

CS, DS, MA, MI = "computer_science", "data_science", "mathematics", "mathematics_informatics"
LISTED = re.compile(r"^(?:- |\d+\. )\*\*([A-Z]{3}\d{4}[A-Z]?)\*\*", re.MULTILINE)


class NoModel:
    """Fails the test when a question that code should settle reaches the model."""

    def with_structured_output(self, schema):
        raise AssertionError(f"asked the model for {schema.__name__}")


@pytest.fixture(scope="module")
def data():
    return HUSRAGData.load_current()


def talk(data, major, *questions):
    runtime = HUSRAGRuntime(data, chat_model=NoModel(), structured_model=NoModel(), checkpointer=MemorySaver(), pipeline="v2")
    return [runtime.chat(HUSQuestion(question=q, major=major, allow_generated_reference=True), account_id="t") for q in questions]


def codes(answer):
    return set(LISTED.findall(answer.reply))


@pytest.fixture(autouse=True)
def no_keyword_fallback(monkeypatch):
    """The workflow falls back to keywords when the model fails; here that would hide a missed question."""
    def fail(*args, **kwargs):
        raise AssertionError("fell through to the keyword flag")
    monkeypatch.setattr("app.hus.v2.workflow.keyword_flag", fail)


@pytest.mark.parametrize("major,text,expected", [
    (CS, "trong đó môn nào phải học triết trước", ["PHI1006"]),
    (MA, "python voi c++ cai nao nhieu tin hon", ["MAT2318", "MAT2316"]),
    (MA, "đại số tuyến tính 1 với 2 môn nào nhiều tc hơn", ["MAT2300", "MAT2301"]),
    (MA, "giải tích số 1 cần gì", ["MAT2307"]),
    (MI, "trừ đstt với gt ra", ["MAT2300", "MAT2301", "MAT2302", "MAT2303", "MAT2304"]),
    (MI, "giải tích số nâng cao", ["MAT3369"]),
    (DS, "gdtc, quốc phòng, tiếng anh", ["PES1000", "CME1000", "FLF1107"]),
    (DS, "mình học oop rồi", ["MAT1202"]),
    (DS, "ngành này là gì", []),
])
def test_course_names_students_type(data, major, text, expected):
    version = next(v for m, v in data.program_scopes().values() if m == major)
    found = named_courses(text, data.f2_courses(major=major, version=version))
    assert sorted(found) == sorted(expected)


def test_chat_spelling_keeps_block_numbers():
    assert plain("khối V.2.1 ko cần tq j") == "khoi v 2 1 khong can tien quyet gi"


def test_filters_follow_the_list_just_shown(data):
    first, second, third = talk(data, CS, "cho mình xem mấy môn 2 tín chỉ bắt buộc của ngành", "trong đó môn nào phải học triết trước",
                                "thế còn lại cộng là bao nhiêu tín")
    assert len(codes(first)) == 8 and codes(second) == {"PEC1008", "PHI1002"}
    assert codes(third) == codes(first) - codes(second) and "tổng 12 tín chỉ" in third.reply


def test_taking_courses_off_a_list(data):
    replies = talk(data, MI, "nganh toan tin co mon nao 4 tin bat buoc", "trừ đại số tuyến tính với giải tích ra",
                   "trong do mon nao ko co tien quyet", "tong tin cac mon con lai", "cho 2 môn thôi")
    assert codes(replies[1]) == {"MAT2314", "MAT2404", "MAT2406", "MAT3500", "MAT3507", "MAT3514", "PES1000"}
    assert codes(replies[2]) == {"MAT3500", "PES1000"}
    assert len(codes(replies[3])) == 5 and "tổng 20 tín chỉ" in replies[3].reply
    assert len(codes(replies[4])) == 2


def test_failing_a_course_and_the_courses_just_listed(data):
    replies = talk(data, CS, "mon nao can csdl", "vay rot csdl thi nhung mon do sao", "con rot oop", "thế học máy")
    assert "chưa học được cả 5 môn này" in replies[1].reply
    assert {"MAT3541E", "MAT1208", "MAT3374"} <= codes(replies[2])
    assert "Học máy" in replies[3].reply and "MAT3562E" in codes(replies[3])


def test_what_can_still_be_taken_after_failing(data):
    reply, = talk(data, DS, "e rớt lập trình cơ bản thì kỳ sau còn đăng ký đc môn chuyên ngành nào ko")
    assert "MAT3533" in codes(reply) and "MAT3378" not in codes(reply) and "vẫn học được" in reply.reply


def test_passing_a_course_and_the_courses_just_listed(data):
    reply = talk(data, DS, "mấy môn bắt buộc ngành cần xstk trước", "học xong xstk rồi thì đăng ký đc hết mấy môn đó luôn chưa")[1]
    assert "1 trong 2 môn này" in reply.reply and "còn thiếu Đại số tuyến tính và Lập trình cơ bản" in reply.reply


def test_what_a_course_opens_starts_with_the_courses_that_need_it(data):
    reply, = talk(data, CS, "học xong cấu trúc dữ liệu thì mở ra những môn nào")
    assert codes(reply) == {"MAT3148", "MAT3552E"}
    assert all(f"- {c} " in reply.reply for c in ("MAT1204", "MAT3535", "MAT3538")) and "không cần môn này" in reply.reply


def test_adding_a_finished_course_keeps_the_earlier_ones(data):
    first, second = talk(data, MI, "e xong đstt1, gt1, lập trình cơ bản rồi thì kỳ tới học đc gì", "còn nếu thêm toán rời rạc")
    assert codes(first) | {"MAT3456", "MAT3509"} <= codes(second)


def test_two_courses_asked_one_after_the_other(data):
    replies = talk(data, CS, "hoc xong ctdl vs xstk thi dk dc khai pha du lieu chua", "gt1 với đstt môn nào khó hơn",
                   "cả 2 môn đó mở ra môn gì chung ko")
    assert replies[0].reply.startswith("Chưa đủ.") and "không có đánh giá" in replies[1].reply
    assert codes(replies[2]) == {"MAT2403"}
    assert "Không có học phần nào" in talk(data, MI, "mon nao can ctdl", "con mon nao can oop", "mon nao can ca hai")[2].reply


@pytest.mark.parametrize("major,question,start", [
    (MA, "python voi c++ cai nao nhieu tin hon", "Bằng nhau"),
    (CS, "gt1 với đstt môn nào nhiều tín hơn", "Đại số tuyến tính nhiều tín chỉ hơn: 5"),
    (DS, "csdl với ctdl môn nào mở ra nhiều môn hơn", "Cơ sở dữ liệu mở ra nhiều"),
    (MI, "giải tích số với giải tích số nâng cao cái nào học trước", "Giải tích số phải học trước"),
    (DS, "học máy với khai phá dữ liệu nên học cái nào trước", "Học máy và Khai phá dữ liệu không cần"),
    (DS, "à ngành mình chỉ có 1 môn đstt thôi đúng k", "Ngành này chỉ có 1 môn"),
    (CS, "đstt với gt1 thì môn nào là tiên quyết chung của môn khác", "Có 1 học phần"),
    (CS, "chao ban, ban la ai vay", "Mình là trợ lý"),
])
def test_one_question_one_direct_answer(data, major, question, start):
    reply, = talk(data, major, question)
    assert reply.reply.replace("**", "").startswith(start)


def test_a_course_checked_against_the_last_filter(data):
    reply = talk(data, MI, "nhóm V.2.2 có môn nào ko cần học máy với ko cần xác suất", "thị giác máy tính thì sao")
    assert codes(reply[0]) == {"MAT3148", "MAT3323", "MAT3369"} and reply[1].reply.startswith("Không, Thị giác máy tính")


def test_the_model_is_still_asked_when_a_word_is_not_understood(data, monkeypatch):
    with pytest.raises(AssertionError, match="keyword flag"):
        talk(data, CS, "môn nào cần csdl mà thầy dạy dễ hiểu")


@pytest.mark.parametrize("question,intent,second", [
    ("csdl mấy tín", "credits", None), ("MAT2505 la tien quyet cua nhung mon nao", "dependents", None),
    ("mạng máy tính cần học gì trước", "prerequisites", None), ("oop mấy tín và có bắt buộc ko", "course_info", None),
    ("học máy mấy tín chỉ, cần gì trước, học gì", "course_info", "course_content"), ("nó mở ra mấy môn", "dependents", None),
    ("mat3507", "course_info", None), ("học máy học những gì", "course_content", None),
])
def test_plain_course_questions_need_no_flagging_call(data, question, intent, second):
    courses = list(data.f2_courses(major=CS, version=next(v for m, v in data.program_scopes().values() if m == CS)))
    flag = plain_course_question(question, courses, "MAT3500")
    assert flag.intent == intent and (flag.second.intent if flag.second else None) == second
    assert flag.course_codes == (["MAT3500"] if question.startswith("nó") else flag.course_codes)


@pytest.mark.parametrize("question", [
    "mat9999 là môn gì", "môn kia cần học gì trước", "trong đó môn nào ko có tiên quyết", "nó khó ko", "giải tích mấy tín",
    "cơ sở dữ liệu với mạng máy tính khác gì nhau", "rớt csdl thì sao", "ngành này mấy tín", "học máy mấy tín, học phí bao nhiêu", "ngành bao nhiêu tín, học máy mấy tín",
])
def test_other_questions_are_left_to_the_model(data, question):
    courses = list(data.f2_courses(major=CS, version=next(v for m, v in data.program_scopes().values() if m == CS)))
    assert plain_course_question(question, courses, "MAT3500") is None


def test_one_course_over_several_turns(data):
    replies = talk(data, CS, "ctdl bao nhieu tc v", "nó cần học gì trước", "hoc xong no thi mo dc nhung mon nao",
                   "còn oop mấy tín")
    assert "MAT3514" in replies[0].reply and "Lập trình cơ bản" in replies[1].reply
    assert codes(replies[2]) == {"MAT3148", "MAT3552E"} and "MAT1202" in replies[3].reply


def test_the_whole_path_and_questions_about_it(data):
    replies = talk(data, CS, "e muốn lấy xử lý ngôn ngữ tự nhiên thì phải qua những môn nào, kể cả chuỗi",
                   "cái nào trong chuỗi đó học đầu tiên", "tổng mấy tín cả chuỗi", "còn thị giác máy tính")
    assert codes(replies[0]) == {"MAT2501", "MAT2502", "MAT2323", "MAT3533", "MAT3561E"}
    assert "Giải tích 1" in replies[1].reply and "tổng 15 tín chỉ" in replies[2].reply and "là 18 tín chỉ" in replies[2].reply
    assert "MAT3562E" in codes(replies[3])


def test_two_paths_and_what_they_share(data):
    replies = talk(data, MA, "muốn học cơ học chất lỏng thì phải qua những môn nào từ đầu", "còn lý thuyết đàn hồi",
                   "2 môn đó có chung tiên quyết nào")
    assert codes(replies[2]) == {"MAT2306", "MAT3423"}


def test_needed_before_the_course_being_discussed(data):
    reply = talk(data, DS, "môn tin sinh học thuộc khối nào", "mình học toán rời rạc có cần trước ko")[1]
    assert reply.reply.startswith("Không. Nhập môn Tin sinh học không cần học trước Toán rời rạc")


def test_the_first_course_of_the_list(data):
    replies = talk(data, CS, "mon nao can csdl", "môn đầu tiên đó cần học gì trước")
    assert "MAT1204" in replies[1].reply and "MAT3514" in replies[1].reply and "MAT3534" not in replies[1].reply


def test_nothing_says_which_language_a_course_is_taught_in(data):
    assert "không ghi môn" in talk(data, CS, "môn an toàn máy tính mấy tín", "nó có phải tiếng anh ko")[1].reply
