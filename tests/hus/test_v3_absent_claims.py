"""The model must not say the university has not published what this site simply does not hold."""

from __future__ import annotations

import pytest

from app.hus.citations import CitationResolver
from app.hus.rag_loader import HUSRAGData
from app.hus.v3.agent import AgentOutcome
from app.hus.v3.contracts import COURSE_INFO, Scope, ToolResult
from app.hus.v3.reply import SCHOOL_SITE, without_absent_claims
from app.hus.v3.workflow import settle
from app.schemas.hus import HUSCitation

QUESTION = "Giáo trình môn Đại số tuyến tính 1 là gì, học phí bao nhiêu?"
REAL = "Đại học Quốc gia Hà Nội chưa công bố mức học phí cụ thể cho môn Đại số tuyến tính 1 (MAT2300)."
TUITION = "Mình chưa có dữ liệu về học phí."


@pytest.fixture(scope="module")
def scope():
    data = HUSRAGData.load_current()
    return Scope(data, CitationResolver(data), "data_science", "QD3569-2023", QUESTION)


def book(text="MAT2300 | Đại số tuyến tính 1: giáo trình Đại số tuyến tính [1]") -> ToolResult:
    citation = HUSCitation(citation_id="1", dataset="f2", label="Bảng A", quote="q", locator={},
                           review_status="verified", content_origin="structured_source_draft", metadata={},
                           evidence_kind="unavailable", display_label="Bảng A", availability="unavailable")
    return ToolResult(COURSE_INFO, text, course_codes=["MAT2300"], citations=[citation])


def fixed(text: str, question: str = QUESTION, results=()) -> str:
    return without_absent_claims(text, list(results), question)


@pytest.mark.parametrize("sentence, expected", [
    (REAL, TUITION),
    ("Học phí chưa được công bố.", TUITION),
    ("Hiện nhà trường chưa có quy định về học phí.", TUITION),
    ("Học phí chưa được nhà trường công bố.", TUITION),
    ("**Điểm chuẩn** hiện chưa được Trường thông báo.", "Mình chưa có dữ liệu về điểm chuẩn."),
    ("ĐHQGHN không quy định lịch thi riêng.", "Mình chưa có dữ liệu về lịch thi."),
    ("HUS chưa công bố học bổng và điểm chuẩn.", "Mình chưa có dữ liệu về điểm chuẩn và học bổng."),
    ("Khoa Toán chưa ban hành văn bản nào.", TUITION),  # the topic comes from the question
    ("Chưa có thông báo chính thức về tỷ lệ sinh viên có việc làm.", "Mình chưa có dữ liệu về tỷ lệ có việc làm."),
])
def test_claim_is_replaced(sentence, expected):
    assert fixed(sentence) == expected


@pytest.mark.parametrize("sentence, expected", [
    ("Môn có 3 tín chỉ [KQ1.1], còn học phí trường chưa công bố.", f"Môn có 3 tín chỉ [KQ1.1]. {TUITION}"),
    ("- Trường chưa công bố học phí, nhưng giáo trình là Đại số tuyến tính. [KQ1.1]",
     f"- {TUITION} Giáo trình là Đại số tuyến tính. [KQ1.1]"),
])
def test_true_half_of_a_sentence_stays(sentence, expected):
    assert fixed(sentence) == expected


def test_unknown_topic_gets_the_general_sentence():
    assert fixed("Nhà trường chưa quyết định việc này.", "Bao giờ đổi phòng?") == "Phần này mình chưa có dữ liệu."
    assert fixed("Trường chưa công bố.", "học phí và lịch học?") == "Phần này mình chưa có dữ liệu."


@pytest.mark.parametrize("text", [
    "Tài liệu của Khoa không đánh giá độ khó.",
    "Đề cương không nhắc tới xác suất.",
    "Đề cương của Khoa không quy định hình thức thi.",
    "Chương trình không quy định môn học trước cho môn này.",
    "Trường không yêu cầu học trước môn này.",
    "Khoa không quy định môn học trước cho MAT2300.",
    "Môn này không thuộc chương trình ngành Khoa học dữ liệu.",
    "Cách tính điểm không được quy định trong đề cương.",
    "Mình chưa có dữ liệu về học phí.",
    "Trong trường hợp này bài toán không quyết định được.",
    "Lương sau khi ra trường không quyết định tất cả.",
])
def test_true_statements_stay(text):
    assert fixed(text) == text


def test_what_the_data_says_stays():
    said = "Học phí chưa được công bố."
    assert fixed(said, results=[book(f"Học phí: {said}")]) == said


def test_rest_of_the_text_keeps_its_markers_and_signs():
    text = f"Giáo trình là **Đại số tuyến tính**. [KQ1.1]\n\n- Số tín chỉ: 3 [KQ1.1]\n2. {REAL} [KQ1.1] Bạn xem thêm đề cương.\n{{{{KQ1}}}}"
    assert fixed(text) == text.replace(f"{REAL} [KQ1.1]", TUITION)


@pytest.mark.parametrize("text", [f"{TUITION}\n- {REAL}", f"- {REAL}\n{TUITION}", f"{TUITION} {REAL}"])
def test_not_said_twice(text):
    assert fixed(text).strip() == TUITION


def test_two_claims_on_one_topic_say_it_once():
    assert fixed(f"{REAL} Học phí cũng chưa được thông báo.") == TUITION


def test_reply_with_results(scope):
    text = f"Giáo trình là Đại số tuyến tính. [KQ1.1]\n\n{REAL}"
    reply = settle(AgentOutcome(text, [book()], 2), scope).reply
    assert reply.startswith(f"Giáo trình là Đại số tuyến tính. [1]\n\n{TUITION}")
    assert "chưa công bố" not in reply and "Nguồn [1]" in reply


def test_refusal_without_results(scope):
    answer = settle(AgentOutcome(f"{REAL} Bạn cần tra môn nào không?", [], 1), scope)
    assert answer.reply == f"{TUITION} {SCHOOL_SITE}"
    assert answer.status == "no_information"
