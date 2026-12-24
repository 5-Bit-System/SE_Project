"""Whole conversations that code answers without any AI call."""

from __future__ import annotations

import re

import pytest
from langgraph.checkpoint.memory import MemorySaver

from app.hus.rag_loader import HUSRAGData
from app.hus.v2.direct import plain_compare_question, plain_course_question, plain_program_question
from app.hus.v2.flagging import keyword_flag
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


def cs_courses(data):
    return list(data.f2_courses(major=CS, version=next(v for m, v in data.program_scopes().values() if m == CS)))


@pytest.mark.parametrize("question,intent,code", [
    ("mã học phần của giải tích 3 là gì", "course_code", "MAT2503"), ("gt3 mã gì", "course_code", "MAT2503"),
    ("cho mình xin mã môn giải tích 3 với", "course_code", "MAT2503"), ("ma hp csdl la gi", "course_code", "MAT3507"),
    ("bạn cho tôi biết về ngành giải tích 3 đi", "course_content", "MAT2503"),
    ("giới thiệu môn csdl", "course_content", "MAT3507"), ("gt3 là gì", "course_content", "MAT2503"),
    ("nói qua về môn cơ sở dữ liệu", "course_content", "MAT3507"), ("noi ve mon giai tich 3", "course_content", "MAT2503"),
    ("giai tich 3 hoc nhu nao", "course_content", "MAT2503"), ("gt3 học thế nào", "course_content", "MAT2503"),
    ("gt3 học ra sao", "course_content", "MAT2503"), ("gt3 học làm sao", "course_content", "MAT2503"),
    ("môn này học như nào", "course_content", "MAT3500"), ("gt3 học gì", "course_content", "MAT2503"),
    ("tiếng anh chuyên ngành học như nào", "course_content", "MAT1205E"),
    ("tieng anh chuyen nganh hoc ntn", "course_content", "MAT1205E"),
    ("học gt3 sao cho tốt", "how_to_study", "MAT2503"), ("học gt3 như thế nào cho hiệu quả", "how_to_study", "MAT2503"),
    ("làm sao để học tốt gt3", "how_to_study", "MAT2503"), ("cách học csdl", "how_to_study", "MAT3507"),
    ("meo hoc ctdl", "how_to_study", "MAT3514"), ("ôn gt3 thế nào", "how_to_study", "MAT2503"),
])
def test_parts_of_a_question_about_one_course(data, question, intent, code):
    flag = plain_course_question(question, cs_courses(data), "MAT3500")
    assert flag and (flag.intent, flag.course_codes, flag.second) == (intent, [code], None)
    assert flag.overview is (intent != "course_code")


@pytest.mark.parametrize("question", [
    "gt3 có được thay thế bằng môn nào không", "ngoài giải tích 3 còn môn nào", "chưa học gt2 học gt3 như nào được",
    "ngành này học như nào", "ngành này học gì", "giới thiệu ngành khoa học dữ liệu", "ngành khoa học máy tính là gì",
    "chương trình giải tích 3 là gì", "giải tích học ra sao", "gt3 với gt2 học như nào", "học gt3 như nào khi mất gốc",
    "ôn gt3 trong 2 tuần thế nào", "không muốn học gt3 thì sao", "gt3 không học như nào", "miễn gt3 thế nào",
    "nếu rớt gt3 thì học như nào", "gt3 học lại như nào", "gt3 thi như nào", "gt3 học kỳ mấy", "gt3 học ở đâu",
    "mã lớp gt3 là gì", "mã ngành là gì", "điểm gt3 tính như nào", "đăng ký gt3 thế nào", "gt3 học online như nào",
    "gt3 dùng để làm gì", "trong gt3 chuỗi fourier là gì", "gt3 khác gì", "gt3 có khó không", "thầy nào dạy gt3 hay",
    "gt3 tiếng anh là gì", "học phí gt3 là gì", "mật mã là gì", "hôm nay nên ăn gì", "kể chuyện cười đi",
])
def test_a_word_that_changes_the_meaning_goes_to_the_model(data, question):
    assert plain_course_question(question, cs_courses(data), "MAT3500") is None


BRIEF_TURN = {"intent": "program_structure", "group_key": None}


@pytest.mark.parametrize("question,last,intent,detail", [
    ("khung chương trình của ngành này là gì", None, "program_structure", "brief"),
    ("chương trình đào tạo gồm những khối nào", {}, "program_structure", "brief"),
    ("cho mình xem khung chương trình", None, "program_structure", "brief"),
    ("cho toi khung chuong trinh di", None, "program_structure", "brief"),
    ("ctdt", None, "program_structure", "brief"),
    ("ngành này tổng bao nhiêu tín chỉ", None, "program_credits", "brief"),
    ("khung chương trình chi tiết từng khối", None, "program_structure", "full"),
    ("chi tiết hơn đi, từng khối ngành có những cái gì", BRIEF_TURN, "program_structure", "full"),
    ("chi tiết hơn", BRIEF_TURN, "program_structure", "full"),
    ("nói rõ từng khối", BRIEF_TURN, "program_structure", "full"),
    ("đầy đủ đi", BRIEF_TURN, "program_structure", "full"),
    ("trả lời chi tiết hơn xem nào", BRIEF_TURN, "program_structure", "full"),
])
def test_plain_programme_questions(question, last, intent, detail):
    flag = plain_program_question(question, last)
    assert flag and (flag.intent, flag.detail, flag.course_codes) == (intent, detail, [])


def test_more_detail_stays_on_the_same_block():
    assert plain_program_question("chi tiết hơn", BRIEF_TURN | {"group_key": "V.2"}).group_key == "V.2"


@pytest.mark.parametrize("question,last", [
    ("chi tiết hơn", None), ("chi tiết hơn", {"intent": "careers"}), ("chi tiết hơn về csdl", BRIEF_TURN),
    ("chi tiết khối V.1", BRIEF_TURN), ("khối V gồm gì", BRIEF_TURN), ("khối ngành có những gì", BRIEF_TURN),
    ("ngành này học gì", None), ("ngành này học như nào", None), ("ngành này mấy năm", None),
    ("khung chương trình ngành toán học", None), ("chương trình này có những môn nào", None),
    ("mục tiêu chương trình đào tạo", None), ("chương trình tài năng là gì", None),
    ("khung chương trình không có thể dục", None), ("chương trình đào tạo khác gì ngành toán", None),
    ("bao nhiêu tín", None), ("ngành này tự chọn bao nhiêu tín", None),
])
def test_other_programme_questions_are_left_to_the_model(question, last):
    assert plain_program_question(question, last) is None


@pytest.mark.parametrize("question,code", [
    ("môn học máy học ntn", "MAT3533"), ("môn học toán rời rạc là gì", "MAT3500"),
    ("gt3 học gì và học như nào", "MAT2503"),
])
def test_course_names_that_start_like_common_words(data, question, code):
    flag = plain_course_question(question, cs_courses(data), None)
    assert flag and (flag.intent, flag.course_codes, flag.overview) == ("course_content", [code], True)


@pytest.mark.parametrize("question", [
    "gt3 có được thay thế bằng môn nào không", "chưa học gt2 học gt3 như nào được", "học lại giải tích 3 như nào",
    "ngành khoa học dữ liệu học như nào", "ngành học máy tính là gì", "giải tích học như nào",
    "học máy khác trí tuệ nhân tạo thế nào", "miễn tiếng anh chuyên ngành như nào", "mã đề thi giải tích 3",
])
def test_questions_that_only_look_general_go_to_the_model(data, question):
    assert plain_course_question(question, cs_courses(data), None) is None
    assert plain_program_question(question, None) is None


@pytest.mark.parametrize("question", ["giải tích 3 có học chuỗi fourier không", "gt3 học về chuỗi hàm à"])
def test_a_series_in_mathematics_is_not_a_path_of_courses(data, question):
    with pytest.raises(AssertionError, match="fell through"):  # not settled by code: the model is asked
        talk(data, "computer_science", question)


@pytest.mark.parametrize("question,note", [
    ("giải tích 3 có học chuỗi fourier không", "chưa trả lời được đúng câu này"),
    ("csdl có dạy sql không", "chưa trả lời được đúng câu này"),
    ("gt3 khó ko", "không có đánh giá môn này khó hay dễ"),
])
def test_content_questions_never_get_a_row_of_credits_without_the_model(data, monkeypatch, question, note):
    monkeypatch.setattr("app.hus.v2.workflow.keyword_flag", keyword_flag)
    reply = talk(data, "computer_science", question)[0].reply
    assert note in reply and "Số tín chỉ" not in reply


def test_a_course_of_another_programme_is_named_with_its_programme(data):
    reply = talk(data, "data_science", "tiếng anh chuyên ngành học như nào")[0]
    assert "không có môn này" in reply.reply and "MAT1205E" in reply.reply
    assert "Khoa học máy tính và thông tin" in reply.reply


@pytest.mark.parametrize("question", ["giải tích số 1 là gì", "thống kê là gì"])
def test_a_near_name_in_this_programme_is_left_to_the_model(data, question):
    with pytest.raises(AssertionError, match="fell through"):
        talk(data, "data_science", question)


@pytest.mark.parametrize("question,intent", [
    ("ngành này ra làm gì", "careers"), ("ra trường làm gì", "careers"), ("nganh nay ra lam j", "careers"),
    ("học ngành này sau này làm nghề gì", "careers"), ("cơ hội việc làm của ngành", "careers"),
    ("học tiếp thạc sĩ được không", "further_study"), ("tốt nghiệp xong học lên được không", "further_study"),
    ("học lên cao thế nào", "further_study"), ("mục tiêu đào tạo của ngành là gì", "program_objectives"),
    ("giới thiệu ngành này", "introduction"), ("ngành này là gì", "introduction"),
    ("ngành này học về cái gì", "introduction"),
])
def test_general_questions_about_a_section_of_the_programme(question, intent):
    flag = plain_program_question(question, None)
    assert flag and (flag.dataset, flag.intent, flag.overview) == ("f1", intent, True)


@pytest.mark.parametrize("question", [
    "ra trường làm gì ở đâu", "làm ở công ty nào", "ngành này ra trường lương bao nhiêu", "ngành này khác toán tin chỗ nào",
    "ngành khoa học dữ liệu ra làm gì", "ngành này ra đời từ bao giờ", "chuẩn đầu ra của ngành là gì", "ngành này ra",
    "làm gì", "học tiếp được không", "môn này ra làm gì", "giới thiệu", "mục tiêu là gì",
])
def test_a_narrower_or_unfinished_programme_question_is_left_to_the_model(question):
    assert plain_program_question(question, None) is None


PAIR = ["MAT3533", "MAT3534"]


def ds_courses(data):
    return list(data.f2_courses(major=DS, version=next(v for m, v in data.program_scopes().values() if m == DS)))


@pytest.mark.parametrize("question", [
    "so sánh nội dung 2 môn đó", "so sánh nội dung học máy và khai phá dữ liệu", "so sánh học máy với khai phá dữ liệu",
    "học máy khác khai phá dữ liệu chỗ nào", "hai môn này khác nhau thế nào về nội dung", "2 môn đó khác gì nhau",
])
def test_comparing_the_content_of_two_courses(data, question):
    flag = plain_compare_question(question, ds_courses(data), [], PAIR)
    assert flag and (flag.intent, flag.course_codes, flag.overview) == ("course_content", PAIR, False)
    assert "Học máy" in flag.standalone_question and "Khai phá dữ liệu" in flag.standalone_question


def test_named_courses_win_over_pointed_ones_and_keep_their_order(data):
    flag = plain_compare_question("so sánh khai phá dữ liệu với học máy", ds_courses(data), ["MAT3500", "MAT3533"], [])
    assert flag.course_codes == ["MAT3534", "MAT3533"]
    assert plain_compare_question("so sánh 2 môn đó", ds_courses(data), PAIR, ["MAT3500", "MAT3533"]).course_codes == PAIR


@pytest.mark.parametrize("question", [
    "so sánh", "còn 2 môn khác", "so sánh số tín chỉ 2 môn đó", "so sánh tiên quyết 2 môn đó", "2 môn đó môn nào khó hơn",
    "nên học học máy hay khai phá dữ liệu trước", "so sánh 3 môn đó", "so sánh ngành này với toán học", "so sánh học máy",
    "so sánh khối V.1 với khối V.2", "2 môn đó dạy bằng tiếng gì",
])
def test_other_comparisons_are_left_to_the_model(data, question):
    assert plain_compare_question(question, ds_courses(data), [], PAIR) is None


@pytest.mark.parametrize("major", [CS, DS, MA, MI])
def test_careers_are_shown_from_the_documents_without_ai(data, major):
    reply, = talk(data, major, "ngành này ra làm gì")
    assert reply.generation_mode == "extractive" and reply.hus_answer.citations
    assert reply.reply.startswith("**Việc làm sau tốt nghiệp ngành ")

