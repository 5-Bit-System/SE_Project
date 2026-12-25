"""Closing offers, the pointer to the school's site and the choose-one note: added or dropped only where right."""

import pytest

from app.hus.citations import CitationResolver
from app.hus.rag_loader import HUSRAGData
from app.hus.v3.contracts import Scope
from app.hus.v3.reply import (
    SCHOOL_SITE,
    _choices_unsaid,
    with_school_site,
    with_slips_mended,
    without_small_talk,
)
from app.hus.v3.tools_program import program
from app.hus.v3.workflow import _ASKS_CONTENT


@pytest.mark.parametrize("text", [
    "Mình chưa thể biết bạn đang nói môn nào. Bạn có thể cho mình thêm tên môn được không?",
    "Xin lỗi, câu hỏi chưa rõ. Bạn muốn biết thêm về số tín chỉ hay nội dung môn?",
    "Có hai môn gần nhất là Học máy và Giải tích 1. Bạn hỏi môn nào trong đó, hay môn khác?",
    "Chưa được.\n\nBạn còn thiếu Giải tích 2, bạn đã đăng ký thêm môn này chưa?",
    "Mình chưa rõ. Bạn muốn hỏi thêm về môn nào?",
    "Bạn cần gì thêm không?",
])
def test_useful_questions_stay(text):
    assert without_small_talk(text) == text


@pytest.mark.parametrize("offer", [
    "Bạn có cần mình giúp gì thêm không? 😊", "Bạn cần gì thêm không? [KQ1.1]", "Mình có thể giúp gì thêm cho bạn không?",
    "Bạn muốn tìm hiểu môn nào khác không?"])
@pytest.mark.parametrize("before", ["Có 3 tín chỉ [KQ1.1].", "Có 3 tín chỉ. [KQ1.1]", "Các môn:\n\n{{KQ1}}", "- A\n- B"])
def test_offers_go_and_the_rest_is_untouched(before, offer):
    assert without_small_talk(f"{before}\n\n{offer}") == before
    assert without_small_talk(f"{before}\n- {offer}") == before


@pytest.mark.parametrize("text", [
    "Mình không có thông tin học phí; bạn hỏi phòng đào tạo nhé.", "Mình chưa có dữ liệu về học phí. [KQ1.1]",
    "Mình chưa có dữ liệu về học phí", "- Học phí: chưa có\n- Tín chỉ: 3", "Phần này mình chưa có dữ liệu."])
def test_school_site_comes_last_and_once(text):
    told = with_school_site(text, "hoc phi bao nhieu")
    assert told.startswith(text) and told[len(text):].strip() == SCHOOL_SITE
    assert with_school_site(told, "học phí bao nhiêu") == told


def test_no_school_site_when_not_asked():
    assert with_school_site("Mình chưa có dữ liệu về lương.", "lương bao nhiêu") == "Mình chưa có dữ liệu về lương."


def test_only_broken_lines_are_joined():
    assert with_slips_mended("Học trước\nmôn A.") == "Học trước môn A."
    for text in ("Gồm:\n- a\n- b", "Câu một.\ncâu hai", "Đoạn một\n\nđoạn hai", "**Học máy**\n\n{{KQ1}}", "Một\nHai"):
        assert with_slips_mended(text) == text


@pytest.mark.parametrize("text, expected", [
    ("học về véc tơ\n ngẫu nhiên, phân phối", "học về véc tơ ngẫu nhiên, phân phối"),
    ("học về véc tơ\n\xa0ngẫu nhiên, phân phối", "học về véc tơ ngẫu nhiên, phân phối"),
    ("Triết học Mác - L\n ênin", "Triết học Mác - Lênin"),
    ("Bạn được điểm D\nthì học lại", "Bạn được điểm D thì học lại"),
    ("Gồm\na) Đại số\nb) Giải tích", "Gồm\na) Đại số\nb) Giải tích"),
    ("Gồm:\n- a\n  - b\n  - c", "Gồm:\n- a\n  - b\n  - c"),
    ("- Nội dung về véc tơ\n  ngẫu nhiên", "- Nội dung về véc tơ ngẫu nhiên"),
    ("Điểm chữ gồm A, B, C\nvà D.", "Điểm chữ gồm A, B, C và D."),
    ("Nếu bạn bị D\nthì có thể học cải thiện.", "Nếu bạn bị D thì có thể học cải thiện."),
])
def test_indented_rest_is_joined_and_lists_stay(text, expected):
    assert with_slips_mended(text) == expected


@pytest.fixture(scope="module")
def overview():
    data = HUSRAGData.load_current()
    versions = dict(data.program_scopes().values())
    return {major: program({"kieu": "tong_quan"}, Scope(data, CitationResolver(data), major, versions[major], "x"))
            for major in ("computer_science", "mathematics")}


ROWS = "- V.3.1: Khóa luận, 7 TC\n- V.3.2: Học phần thay thế, 7 TC"


@pytest.mark.parametrize("body, needed", [
    (ROWS, True),
    (f"- I: 21 TC (ngoại ngữ chọn 1 trong 7)\n{ROWS}", True),
    (f"{ROWS}\n\nBạn chọn một trong hai.", False),
    (f"{ROWS}\n\nBạn chỉ phải hoàn thành một phương án.", False),
    ("- V.3 (chọn V.3.1 hoặc V.3.2): 7 tín chỉ", False),
    ("- V.3.1 hoặc V.3.2: 7 tín chỉ", False),
    (f"- **Tốt nghiệp:** chọn một trong hai phương án:\n\n  Phần này gồm:\n{ROWS}", False),
    ("- V.1: 49 TC", False),
])
def test_choose_one_note(overview, body, needed):
    assert bool(_choices_unsaid(body, [overview["computer_science"]])) == needed


def test_choose_one_note_of_three_tracks(overview):
    assert "V.2.1" not in _choices_unsaid("Các hướng V.2.1, V.2.2, V.2.3. Sinh viên theo một định hướng.", [overview["mathematics"]])


@pytest.mark.parametrize("question, content", [
    ("Môn triết học gì?", True), ("môn triết học gì vậy bạn", True), ("môn để học giải tích 3 phải học gì", False),
    ("môn giải tích 2 cần học gì", False), ("môn nào học gì", False), ("môn này học gì để ra trường", False)])
def test_question_about_content(question, content):
    assert bool(_ASKS_CONTENT.search(question)) == content


def test_a_course_code_cut_by_a_line_break_is_joined():
    assert with_slips_mended("Môn Khai phá dữ liệu (MAT353\n4) yêu cầu") == "Môn Khai phá dữ liệu (MAT3534) yêu cầu"
    for kept in ("Học MAT3534\n4) môn khác", "Phòng ABC12\n3 môn", "MAT3534\n2. Học máy"):
        assert with_slips_mended(kept) == kept
