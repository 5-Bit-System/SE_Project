"""Offline tests of the v3 reply step: what the model may say and what code puts around it."""

from __future__ import annotations

import pytest

from app.hus.citations import CitationResolver
from app.hus.rag_loader import HUSRAGData
from app.hus.v2.contracts import F3_NOTICE
from app.hus.v3.contracts import (
    COURSE_INFO,
    COURSE_TEXT,
    PREREQUISITES,
    PROGRAM,
    Scope,
    ToolResult,
)
from app.hus.v3.reply import build, problems, without_model
from app.schemas.hus import HUSCitation


@pytest.fixture(scope="module")
def data():
    return HUSRAGData.load_current()


@pytest.fixture(scope="module")
def scope(data):
    return Scope(data, CitationResolver(data), "data_science", "QD3569-2023",
                 "Em học K67 (2022), GT3 có cần học Giải tích 2 trước không?")


def cite(label: str) -> HUSCitation:
    return HUSCitation(citation_id="1", dataset="f2", label=label, quote="q", locator={},
                       review_status="verified", content_origin="structured_source_draft", metadata={},
                       evidence_kind="unavailable", display_label=label, availability="unavailable")


def info(**changes) -> ToolResult:
    return ToolResult(
        COURSE_INFO, "MAT2501 | Giải tích 1 | 4 tín chỉ | bắt buộc [1]\nSố giờ: lý thuyết 30, bài tập 30",
        course_codes=["MAT2501"], citations=[cite("Bảng A")], **changes)


def prerequisite(block="Chưa được: bạn cần học **Giải tích 2** (MAT2502) trước. [1]") -> ToolResult:
    return ToolResult(PREREQUISITES, block, block=block, must_show=True, course_codes=["MAT2503"],
                      citations=[cite("Bảng B")])


LIST = "\n".join([
    "- MAT2501 — Giải tích 1 (4 tín chỉ) [1]", "- MAT2502 — Giải tích 2 (4 tín chỉ) [1]",
    "- MAT2503 — Giải tích 3 (2 tín chỉ) [1]", "- MAT2400 — Đại số tuyến tính (5 tín chỉ) [1]",
    "- MAT3500 — Toán rời rạc (4 tín chỉ) [1]",
])


def courses() -> ToolResult:
    return ToolResult(PROGRAM, LIST, block=LIST, must_show=True, citations=[cite("Bảng C")],
                      course_codes=["MAT2501", "MAT2502", "MAT2503", "MAT2400", "MAT3500"])


def content() -> ToolResult:
    return ToolResult(COURSE_TEXT, "Học máy dạy hồi quy, phân loại; 3 chủ đề. Tuần đầu ôn lại trong 2 tuần.",
                      dataset="f3", course_codes=["MAT3533"])


@pytest.mark.parametrize("text", [
    "**Giải tích 1** (MAT2501) có 4 tín chỉ. [KQ1.1]",
    "Giải tích 1 là môn bắt buộc, gồm 30 tiết lý thuyết.",
    "Bạn học K67 (tuyển sinh 2022); GT3 là tên gọi tắt, còn Tiếng Anh B1 là môn ngoại ngữ. Học một môn mỗi lần.",
    "Giải tích 1 môn này bắt buộc, bạn nên ôn trong 2 tuần với 3 chủ đề.",
    "Khối này cần tối thiểu 4 tín chỉ, trong đó có Giải tích 1.",
    "{{KQ1}}\nMôn này 4 TC.",
    "Nhóm tự chọn về Khoa học máy tính: 4 tín chỉ.",
])
def test_good_answers_pass(scope, text):
    assert problems(text, [info()], scope) == []


@pytest.mark.parametrize("text, expected", [
    ("Bạn nên học MAT3533 trước.", "unknown course code"),
    ("Giải tích 1 có 9 tín chỉ.", "number not in the data"),
    ("Môn này chiếm 40% điểm.", "number not in the data"),
    ("- Giải tích 2 có 30 tín chỉ.", "wrong credits"),
    ("Tôi gọi thong_tin_mon để xem.", "leaked internals"),
    ('{"mon": ["MAT2501"]}', "leaked internals"),
    ("{{KQ3}}", "leaked internals"),
    ("Theo kết quả công cụ thì môn này bắt buộc.", "leaked internals"),
    ("Mon hoc nay la mon bat buoc cua chuong trinh dao tao nganh khoa hoc du lieu.", "badly written"),
    ("  ", "empty"),
])
def test_bad_answers_fail(scope, text, expected):
    assert any(expected in p for p in problems(text, [info()], scope))


def test_credits_of_another_course_are_wrong(scope):
    results = [courses()]
    assert problems("Giải tích 3 có 2 tín chỉ.", results, scope) == []
    assert problems("Giải tích 3 có 4 tín chỉ.", results, scope) == ["wrong credits for MAT2503: 4"]


def test_counting_a_shown_list_is_allowed(scope):
    assert problems("Có 5 môn như sau.", [courses()], scope) == []


@pytest.mark.parametrize("text, ok", [
    ("Chưa được, bạn cần học Giải tích 2 trước.", True),
    ("Bạn chưa thể đăng ký Giải tích 3.", True),
    ("Có, bạn cần học Giải tích 2 trước.", True),
    ("Được, bạn đăng ký Giải tích 3 ngay.", False),
    ("Bạn có thể học Giải tích 3.", False),
])
def test_verdict_must_match_the_check(scope, text, ok):
    assert (problems(text, [prerequisite()], scope) == []) is ok


def test_course_content_claims(scope):
    results = [content()]
    assert problems("Môn này dạy hồi quy và phân loại.", results, scope) == []
    assert problems("Hệ thống chưa có thông tin về đề thi của môn này.", results, scope) == []
    assert problems("Môn này không dạy học sâu.", results, scope)
    assert problems("Đề thi theo hình thức tự luận.", results, scope)


def test_build_places_blocks_and_numbers_sources_globally(scope):
    text = "Câu trả lời ngắn về môn học [KQ1.1] [7].\n\n{{KQ2}}"
    answer = build(text, [info(), courses()], scope)
    assert "học [7]" not in answer.reply
    assert "môn học. [1]" in answer.reply
    assert "Giải tích 1 (4 tín chỉ) [2]" in answer.reply
    assert [c.citation_id for c in answer.citations] == ["1", "2"]
    assert [c.label for c in answer.citations] == ["Bảng A", "Bảng C"]
    assert answer.reply.endswith("Nguồn [1]: Bảng A\n\nNguồn [2]: Bảng C")
    assert answer.status == "answered" and answer.generation_mode == "grounded_llm"
    assert answer.facts["program_id"] and "course_code" not in answer.facts


def test_build_puts_a_forgotten_verdict_first_and_lists_after(scope):
    answer = build("Bạn xem thêm bên dưới nhé.", [courses(), prerequisite()], scope)
    reply = answer.reply
    assert reply.index("Chưa được") < reply.index("Bạn xem thêm") < reply.index("MAT2501 — Giải tích 1")
    assert reply.count("Chưa được") == 1


def test_build_removes_a_copied_list_and_an_exact_duplicate_line(scope):
    copied = ("Các môn gồm:\n- Giải tích 1\n- Giải tích 2\n- Giải tích 3\n- Đại số tuyến tính\n\n"
              "Chưa được: bạn cần học **Giải tích 2** (MAT2502) trước.\n\n{{KQ1}}\n{{KQ1}}")
    reply = build(copied, [courses(), prerequisite()], scope).reply
    assert "\n- Giải tích 1\n" not in reply
    assert reply.count("MAT2501 — Giải tích 1") == 1
    assert reply.count("Chưa được") == 1


def test_build_keeps_a_short_list_and_draws_no_table(scope):
    text = "- Giải tích 1 nên học đầu tiên\n\n| Môn | Tín chỉ |\n|---|---|\n| *Giải tích 1* | 4 |"
    reply = build(text, [courses()], scope).reply
    assert "- Giải tích 1 nên học đầu tiên" in reply
    assert "- Giải tích 1 — Tín chỉ: 4" in reply
    assert "|" not in reply


def test_single_course_facts_and_unused_sources(scope):
    answer = build("Môn này bắt buộc.", [info()], scope)
    assert answer.facts == {"tools": [COURSE_INFO], "course_codes": ["MAT2501"], "course_code": "MAT2501"}
    assert [c.citation_id for c in answer.citations] == ["1"]


def test_ai_label_is_one_short_line_at_the_end(scope):
    assert build("Môn này dạy hồi quy.", [content()], scope).reply == f"Môn này dạy hồi quy.\n\n{F3_NOTICE}"
    mixed = build("Môn này bắt buộc.\n\nNội dung gồm hồi quy.", [info(), content()], scope).reply
    assert mixed.split("\n\nNguồn [")[0].endswith("hồi quy.\n\nPhần nội dung môn học là kiến thức tham khảo từ AI.")


def test_the_label_of_the_model_itself_is_dropped(scope):
    text = "Môn này dạy hồi quy.\n\nLưu ý: Nội dung trên do AI tổng hợp, không phải đề cương chính thức."
    assert build(text, [content()], scope).reply == f"Môn này dạy hồi quy.\n\n{F3_NOTICE}"


BRIEF = "**Học máy (MAT3533)** là một học phần.\n\n- **Hồi quy:** Tìm quan hệ.\n- **Phân loại:** Gán nhãn."


@pytest.mark.parametrize("text, others, shown", [
    ("Môn này thường gồm hồi quy và phân loại, hai bài toán nền của học có giám sát.\n\n{{KQ1}}", [], False),
    ("Bạn nên " + "tự cài lại từng thuật toán rồi so với thư viện, " * 6 + "nhé.\n{{KQ1}}", [], False),
    ("Nội dung môn Học máy:\n\n{{KQ1}}", [], True),
    ("Gồm hồi quy, phân loại.", [], True),
    ("Giải tích 1 là môn bắt buộc, " + "bạn nên học sớm vì nhiều môn cần đến, " * 7 + "nhé.\n{{KQ1}}", [1], True),
])
def test_course_content_is_told_once(scope, text, others, shown):
    course = content()
    course.block = BRIEF
    reply = build(text, [course, *(info() for _ in others)], scope).reply
    assert ("- **Hồi quy:**" in reply) is shown


@pytest.mark.parametrize("text, expected", [
    ("Cần Giải tích 1 (MAT2501) hoặc MAT2321.", "hoặc MAT2321 (không có trong chương trình ngành Khoa học dữ liệu)."),
    ("Cần môn A (MAT2321) trước.", "(MAT2321, không có trong chương trình ngành Khoa học dữ liệu)"),
    ("MAT2321 không có trong ngành này.", "MAT2321 không có trong ngành này."),
])
def test_code_outside_the_programme_is_explained(scope, text, expected):
    reply = build(text, [info()], scope).reply
    assert expected in reply and reply.count("không có trong") == 1 and "(MAT2501, " not in reply


def test_without_model_shows_the_data(scope):
    answer = without_model([courses(), prerequisite()], scope)
    assert answer.reply.startswith("Trợ lý AI đang bận")
    assert "MAT2501 — Giải tích 1 (4 tín chỉ) [1]" in answer.reply
    assert "trước. [2]" in answer.reply
    assert answer.generation_mode == "extractive" and len(answer.citations) == 2
    assert "đang bận" not in without_model([courses()], scope, busy=False).reply


def test_without_model_and_nothing_found(scope):
    missing = ToolResult(COURSE_INFO, "Không tìm thấy môn đã hỏi.\nHãy hỏi lại.", found=False)
    for answer in (without_model([missing], scope), build("Mình chưa tìm thấy môn này.", [missing], scope)):
        assert answer.status == "no_information" and not answer.citations
    assert "Không tìm thấy môn đã hỏi." in without_model([missing], scope).reply
