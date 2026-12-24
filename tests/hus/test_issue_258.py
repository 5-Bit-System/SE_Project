"""#258: without the LLM router, every question with "phần trăm" was routed to course grading."""
import pytest

from app.hus.graph.nodes import fallback_route_decision


@pytest.mark.parametrize("question", [
    "Tỷ lệ sinh viên có việc làm sau một năm tốt nghiệp là bao nhiêu phần trăm?",
    "Bao nhiêu phần trăm sinh viên tốt nghiệp loại giỏi?",
])
def test_student_statistics_are_out_of_scope(question):
    assert fallback_route_decision(question).route == "out_of_scope"


@pytest.mark.parametrize("question", [
    "MAT3533 thi cuối kỳ bao nhiêu phần trăm?",
    "Điểm giữa kỳ chiếm bao nhiêu phần trăm?",
])
def test_grading_percentages_still_ask_for_assessment(question):
    assert fallback_route_decision(question).field == "official_assessment"
