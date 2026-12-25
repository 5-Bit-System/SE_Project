"""The whole v3 graph with a scripted model: greeting, normal answers, and every way the model can fail."""

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver

from app.hus.rag_loader import HUSRAGData
from app.schemas.hus import HUSQuestion
from app.services.hus_service import HUSRAGRuntime


class Model:
    def __init__(self):
        self.replies = []

    def bind_tools(self, *_args, **_options):
        return self

    def invoke(self, _messages):
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def call(*calls):
    return AIMessage("", tool_calls=[{"name": n, "args": a, "id": str(i)} for i, (n, a) in enumerate(calls)])


CREDITS = ("thong_tin_mon", {"mon": ["MAT3533"]})
CONTENT = ("noi_dung_mon", {"mon": ["MAT3533"]})
AI_CONTENT = ("noi_dung_mon", {"mon": ["HUS1012"]})


@pytest.fixture(scope="module")
def data():
    return HUSRAGData.load_current()


@pytest.fixture
def ask(data):
    model = Model()
    runtime = HUSRAGRuntime(data, chat_model=model, structured_model=model, checkpointer=MemorySaver(), pipeline="v3")
    version = dict(data.program_scopes().values())["computer_science"]

    def run(question, *replies, allow=True):
        model.replies = list(replies)
        answer = runtime.chat(HUSQuestion(question=question, major="computer_science", version=version,
                                          allow_generated_reference=allow), account_id="a")
        assert not model.replies
        return answer

    run.history = lambda: runtime.get_history("a", major="computer_science")
    return run


def test_greeting_needs_no_model(ask):
    assert "Chào bạn" in ask("chào bạn").reply


def test_two_part_question_labels_the_ai_written_part(ask):
    answer = ask("học máy mấy tín, kỹ năng bổ trợ học gì", call(CREDITS, AI_CONTENT),
                 AIMessage("Môn **Học máy** có 3 tín chỉ [KQ1.1].\n\nMôn Kỹ năng bổ trợ thường gồm giao tiếp."))
    assert answer.hus_answer.status == "answered"
    assert answer.reply.index("3 tín chỉ. [1]") < answer.reply.index("thường gồm") < answer.reply.index("tham khảo từ AI")
    assert len(ask.history()) == 2


def test_syllabus_is_an_official_source(ask):
    answer = ask("học máy tính điểm thế nào", call(CONTENT), AIMessage("Thi cuối kỳ chiếm 60% [KQ1.1]."), allow=False)
    assert answer.hus_answer.status == "answered" and "60%" in answer.reply and "Nguồn [1]" in answer.reply
    assert "tham khảo từ AI" not in answer.reply and answer.hus_answer.facts["course_source"] == "official"


def test_ai_content_is_not_read_without_consent(ask):
    answer = ask("kỹ năng bổ trợ học gì", call(AI_CONTENT), AIMessage("Bạn bật kiến thức AI tham khảo để xem phần này nhé."), allow=False)
    assert answer.hus_answer.status == "no_information" and "tham khảo từ AI" not in answer.reply


def test_verdict_of_code_opens_the_answer(ask):
    answer = ask("trượt giải tích 1 thì học giải tích 2 được không",
                 call(("kiem_tra_hoc_truoc", {"mon_muon_hoc": ["MAT2502"], "chua_hoc": ["MAT2501"]})),
                 AIMessage("Bạn nên học lại Giải tích 1 trước nhé."))
    assert answer.reply.startswith("Chưa được.") and "học lại Giải tích 1" in answer.reply


def test_wrong_number_is_replaced_by_the_data(ask):
    answer = ask("học máy mấy tín", call(CREDITS), AIMessage("Học máy có 7 tín chỉ."))
    assert "7 tín chỉ" not in answer.reply and "3 tín chỉ" in answer.reply


@pytest.mark.parametrize("replies", [[RuntimeError("x")], [call(CREDITS), RuntimeError("x")]])
def test_failed_model_still_gives_the_number(ask, replies):
    assert "3 tín chỉ" in ask("học máy mấy tín", *replies).reply


def test_refusal_and_question_back(ask):
    assert ask("học phí bao nhiêu", AIMessage("Mình chưa có dữ liệu về học phí.")).hus_answer.status == "no_information"
    assert ask("môn đó khó không", AIMessage("Bạn đang hỏi môn nào?")).hus_answer.status == "needs_clarification"


def test_code_of_a_course_named_in_the_question_is_known(ask):
    answer = ask("trượt giải tích 1 thì bị chặn môn nào",
                 call(("kiem_tra_hoc_truoc", {"chua_hoc": ["MAT2501"]})),
                 AIMessage("Bạn nên học lại Giải tích 1 (MAT2501) sớm nhé."))
    assert "(MAT2501) sớm" in answer.reply


def test_counting_the_electives_of_a_shown_list_is_allowed(ask):
    answer = ask("có môn tự chọn nào về thống kê không",
                 call(("tra_chuong_trinh", {"kieu": "danh_sach", "chu_de": "thống kê"})),
                 AIMessage("Có 2 môn tự chọn về thống kê.\n\n{{KQ1}}"))
    assert answer.reply.startswith("Có 2 môn tự chọn")


def test_refusal_with_an_offer_is_not_a_question_back(ask):
    answer = ask("thời tiết hôm nay", AIMessage("Mình không có thông tin thời tiết. Bạn cần tra môn nào không?"))
    assert answer.hus_answer.status == "no_information"


@pytest.mark.parametrize("question, opening", [
    ("trượt giải tích 1 thì còn học được môn nào kỳ sau", "Chưa qua Giải tích 1, bạn vẫn học được"),
    ("trượt giải tích 1 thì bị chặn môn nào", "Chưa học Giải tích 1 thì bạn chưa học được")])
def test_failing_a_course_lists_what_was_asked(ask, question, opening):
    answer = ask(question, call(("kiem_tra_hoc_truoc", {"chua_hoc": ["MAT2501"]})), AIMessage("Bạn xem danh sách nhé."))
    assert answer.reply.startswith(f"**{opening}")


STATISTICS = ("tra_chuong_trinh", {"kieu": "danh_sach", "chu_de": "thống kê"})


@pytest.mark.parametrize("question, tool, text, shown", [
    ("toán rời rạc mã gì", ("tra_chuong_trinh", {"kieu": "danh_sach", "chu_de": "toán rời rạc"}),
     "Mã của Toán rời rạc là MAT3500.", False),
    ("môn tự chọn về thống kê", STATISTICS, "Có MAT3452 và MAT3453.\n\nChi tiết như sau:\n{{KQ1}}", False),
    ("có nấu ăn không", ("tra_chuong_trinh", {"kieu": "danh_sach", "chu_de": "nấu ăn"}),
     "Chương trình không có môn nào về nấu ăn.", False),
    ("gt3 mã gì", ("tra_chuong_trinh", {"kieu": "danh_sach", "chu_de": "giải tích"}), "Giải tích 3 có mã MAT2503.", False),
    ("gt3 mã gì", ("tra_chuong_trinh", {"kieu": "danh_sach", "chu_de": "gt3"}), "Giải tích 3 có mã MAT2503.", False),
    ("môn tự chọn về thống kê", STATISTICS,
     "Gồm Phân tích thống kê nhiều chiều và Phương pháp chọn mẫu dữ liệu.", False),
    ("khối III có môn nào", ("tra_chuong_trinh", {"kieu": "danh_sach", "khoi": ["III"]}),
     "Khối III gồm môn Lập trình cơ bản (3 TC, bắt buộc).", False),
    ("khối III có môn nào", ("tra_chuong_trinh", {"kieu": "danh_sach", "khoi": ["III"]}), "Khối III gồm:", True),
    # One of three, or only the topic: the list still says more than the text.
    ("môn về thống kê", STATISTICS, "Có 3 môn, ví dụ MAT3452.", True),
    ("môn về thống kê", STATISTICS, "Các môn về Xác suất - Thống kê gồm:\n{{KQ1}}", True),
    ("môn khối V.1", ("tra_chuong_trinh", {"kieu": "danh_sach", "khoi": ["V.1"]}), "Có MAT3500, MAT3533 và các môn khác.", True)])
def test_short_list_is_not_repeated_under_the_answer(ask, question, tool, text, shown):
    answer = ask(question, call(tool), AIMessage(text))
    body = answer.reply.split("Nguồn [")[0]
    assert ("- **" in body or "tín chỉ" in body) is shown
    assert "như sau" not in body and "Nguồn [1]" in answer.reply


def test_a_comparison_stands_without_the_words_of_the_model(ask):
    answer = ask("có môn nào của toán tin mà khmt không học", call(("tra_chuong_trinh", {
        "nganh": "mathematics_informatics", "so_voi_nganh": "computer_science"})), AIMessage("MAT3525 là môn duy nhất."))
    assert answer.reply.startswith("**Toán tin có 24 môn mà") and "duy nhất" not in answer.reply


def test_marker_without_a_source_is_removed(ask):
    answer = ask("MAT2321 là môn gì", call(("thong_tin_mon", {"mon": ["MAT2321"]})), AIMessage("Không có môn MAT2321 [KQ1]."))
    assert answer.reply == "Không có môn MAT2321."


def test_two_whole_curricula_become_their_difference(ask):
    lists = [("tra_chuong_trinh", {"kieu": "danh_sach", "nganh": m}) for m in ("mathematics_informatics", "computer_science")]
    answer = ask("có môn nào của toán tin mà khmt không học", call(*lists), AIMessage("Ví dụ như:\n{{KQ1}}\n{{KQ2}}"))
    assert "Toán tin có 24 môn mà" in answer.reply and "Triết học" not in answer.reply
    assert "Toàn chương trình:" not in answer.reply and "Ví dụ như" not in answer.reply and answer.reply.count("Nguồn [") == 2


def test_no_source_number_is_left_alone_on_a_line(ask):
    answer = ask("môn khối V.1", call(("tra_chuong_trinh", {"kieu": "danh_sach", "khoi": ["V.1"]})),
                 AIMessage("Khối V.1 gồm:\n\n{{KQ1}} [KQ1.1]"))
    assert not [line for line in answer.reply.split("\n") if line.strip() == "[1]"]


@pytest.mark.parametrize("question, shown, ai", [
    ("Học máy học như nào ?", "Các chương chính", True), ("học máy học gì", "Các chương chính", False),
    ("học máy tính điểm thế nào", "Cuối kỳ", False), ("giáo trình môn học máy", "Murphy", False)])
def test_without_the_model_the_syllabus_still_answers(ask, question, shown, ai):
    answer = ask(question, TimeoutError(), allow=True)
    assert shown in answer.reply and "Nguồn [1]" in answer.reply and ("tham khảo từ AI" in answer.reply) is ai
    assert answer.hus_answer.status == "answered" and "Các chủ đề thường gặp" not in answer.reply


def test_without_the_model_a_course_without_a_document_is_told_by_ai(ask):
    assert "Kiến thức tham khảo từ AI." in ask("kỹ năng bổ trợ học gì", TimeoutError()).reply


FOLLOW_UP = "(môn đang nói tới: MAT3533) Thi cuối kỳ chiếm 60% [KQ1.1]."


def test_internal_history_note_is_not_shown(ask):
    reply = ask("môn đó tính điểm thế nào", call(CONTENT), AIMessage(FOLLOW_UP)).reply
    assert "đang nói tới" not in reply and "60%" in reply


@pytest.mark.parametrize("offer", ["Bạn có thể giúp gì thêm cho bạn không?", "Bạn cần tìm hiểu thêm thông tin gì khác không?",
                                   "Bạn cần mình giúp gì nữa không?",
                                   "Bạn có cần tra cứu thông tin gì về chương trình đào tạo hoặc các môn học không?"])
@pytest.mark.parametrize("end", [".", " [KQ1.1]."])
def test_closing_offer_is_dropped_from_an_answer(ask, offer, end):
    reply = ask("học máy mấy tín", call(CREDITS), AIMessage(f"Học máy (MAT3533) có 3 tín chỉ{end} {offer}")).reply
    assert "không?" not in reply and "3 tín chỉ" in reply


def test_a_question_about_what_was_meant_stays(ask):
    answer = ask("môn đó mấy tín", AIMessage("Bạn muốn hỏi thêm về môn nào?"))
    assert answer.hus_answer.status == "needs_clarification" and answer.reply.endswith("môn nào?")


@pytest.mark.parametrize("question, text, told", [
    ("điểm chuẩn năm nay bao nhiêu", "Mình chưa có dữ liệu về điểm chuẩn. Bạn cần thông tin nào khác không?", True),
    ("học phí bao nhiêu", "Trường chưa công bố học phí.", True),
    ("lương ra trường bao nhiêu", "Mình không có dữ liệu về lương.", False),
])
def test_where_to_look_for_what_the_school_announces(ask, question, text, told):
    answer = ask(question, AIMessage(text))
    assert ("hus.vnu.edu.vn" in answer.reply) == told and "không?" not in answer.reply
    assert answer.hus_answer.status == "no_information"


@pytest.mark.parametrize("question, content", [("Môn triết học gì?", True), ("môn triết mấy tín chỉ", False),
                                               ("có môn triết không", False)])
def test_one_course_asked_what_it_teaches(ask, question, content):
    answer = ask(question, call(("tra_chuong_trinh", {"kieu": "danh_sach", "chu_de": "triết học"})), AIMessage("{{KQ1}}"))
    assert ("Các chương chính" in answer.reply) == content and "PHI1006" in answer.reply


def test_content_is_read_for_the_programme_asked_about(ask):
    reply = ask("môn triết của ngành toán tin học gì", call(("tra_chuong_trinh", {
        "kieu": "danh_sach", "chu_de": "triết học", "nganh": "mathematics_informatics"})), AIMessage("{{KQ1}}")).reply
    assert "Các chương chính" in reply and "Mình chưa có đề cương" not in reply


@pytest.mark.parametrize("text", ["KQ1", "Đây là nội dung:\n\nKQ1", "[KQ1]", "**KQ1**"])
def test_placeholder_without_braces_shows_the_block(ask, text):
    reply = ask("học máy học gì", call(CONTENT), AIMessage(text)).reply
    assert "KQ1" not in reply and "Các chương chính" in reply


def test_word_cut_by_a_line_break_is_joined(ask):
    reply = ask("học máy mấy tín", call(CREDITS), AIMessage("Khác với **Triết học Mác - L\nênin**, môn này có 3 tín chỉ.")).reply
    assert "Mác - Lênin**" in reply


DATABASE = ("thong_tin_mon", {"mon": ["MAT3507"]})
LATER = "Môn này là điều kiện học trước của:\n- Khai phá dữ liệu (MAT3534), cần học trước: MAT3507 và MAT2323 [KQ1.1]"


@pytest.mark.parametrize("question, text, added", [
    ("Cơ sở dữ liệu cần học trước môn nào và mấy tín", LATER, True),
    ("co so du lieu phai hoc mon gi truoc", LATER, True),
    ("môn tiên quyết của cơ sở dữ liệu", LATER, True),
    ("Cơ sở dữ liệu cần học trước môn nào", "Bạn cần học trước Lập trình cơ bản. [KQ1.1]", False),
    ("Cơ sở dữ liệu là môn tiên quyết của môn nào", LATER, False),
    ("học xong cơ sở dữ liệu thì học được môn nào", LATER, False)])
def test_what_to_take_before_is_said_when_the_model_only_tells_the_later_courses(ask, question, text, added):
    reply = ask(question, call(DATABASE), AIMessage(text)).reply
    told = "Để học Cơ sở dữ liệu (MAT3507), bạn cần học trước: MAT2505 (Lập trình cơ bản). [1]"
    assert reply.startswith(told) == added and (told in reply) == added


@pytest.mark.parametrize("question, syllabus", [
    ("môn đó tính điểm ra sao?", True), ("học máy dùng giáo trình nào", True), ("học máy mấy tín chỉ, tính điểm thế nào", False),
    ("nếu rớt thì học máy có phải học lại không", False)])
def test_grading_is_read_from_the_syllabus_whatever_tool_was_chosen(ask, question, syllabus):
    facts = ask(question, call(CREDITS), AIMessage("{{KQ1}}")).hus_answer.facts
    assert (facts["tools"] == ["noi_dung_mon"]) == syllabus


@pytest.mark.parametrize("text, kept", [
    ("Chưa được bạn nhé, vì Giải tích 1 (MAT2501) phải học trước. [KQ1.1] Bạn học lại Giải tích 1 trước nhé.", "Bạn học lại"),
    ("Chưa được bạn nhé, vì phải học xong Giải tích 1 rồi mới đăng ký\nmôn Giải tích 2 (MAT2502). [KQ1.1]", ""),
    ("Nếu trượt Giải tích 1 (MAT2501), bạn chưa thể học Giải tích 2 (MAT2502) vì phải học trước.", ""),
    ("Chưa được bạn nhé, vì cần Giải tích 1.", "")])
def test_verdict_is_said_once(ask, text, kept):
    reply = ask("trượt giải tích 1 thì học giải tích 2 được không",
                call(("kiem_tra_hoc_truoc", {"mon_muon_hoc": ["MAT2502"], "chua_hoc": ["MAT2501"]})), AIMessage(text)).reply
    assert reply.startswith("Chưa được.") and kept in reply and "Chưa được bạn" not in reply and "chưa thể học" not in reply


def test_topic_of_one_syllable_keeps_its_accents(ask):
    reply = ask("có môn nào về ảnh", call(("tra_chuong_trinh", {"kieu": "danh_sach", "chu_de": "Ảnh"})), AIMessage("{{KQ1}}")).reply
    assert "Tiếng Anh" not in reply
