"""Every AI-written answer has the same layout, whatever the model types into the fields."""

from app.hus.v2.contracts import AnswerParts, EvidenceAnswer, KnowledgeAnswer, Point
from app.hus.v2.layout import badly_written, render, tidy_markers


def test_steps_and_bullets():
    points = [Point(title="Ôn nền", text="Xem lại đạo hàm."), Point(text="Làm bài tập.")]
    answer = KnowledgeAnswer(can_answer=True, summary="Học đều mỗi tuần.", points=points)
    assert render(answer) == "Học đều mỗi tuần.\n\n- **Ôn nền:** Xem lại đạo hàm.\n- Làm bài tập."
    answer.ordered = True
    assert render(answer).endswith("\n\n1. **Ôn nền:** Xem lại đạo hàm.\n2. Làm bài tập.")


def test_typed_markdown_and_markers_are_removed():
    answer = EvidenceAnswer(
        verdict="partial", summary="## **Có** [7]", summary_sources=[4], missing="lịch thi.",
        points=[Point(title="1. **Ý:**", text="- dòng\n\nhai [2, 3]", sources=[4, 2])])
    assert render(answer, {4: 1, 2: 2}, missing=answer.missing) == (
        "Có [1]\n\n- **Ý:** Dòng hai [1][2]\n\n**Dữ liệu chưa có:** Lịch thi.")


def test_list_typed_into_the_summary_gets_its_own_lines():
    answer = KnowledgeAnswer(can_answer=True, summary=(
        "Để học tốt, sinh viên nên: 1. **Nắm nền tảng**: Ôn đạo hàm. 2. **Làm bài tập**: Từ dễ đến khó. 3. Học nhóm."))
    assert render(answer) == (
        "Để học tốt, sinh viên nên:\n\n1. **Nắm nền tảng:** Ôn đạo hàm.\n"
        "2. **Làm bài tập:** Từ dễ đến khó.\n3. Học nhóm.")


def test_a_number_inside_a_sentence_is_not_a_list():
    text = "Môn học dùng Python 3. Cần biết vòng lặp."
    assert render(KnowledgeAnswer(can_answer=True, summary=text)) == text


def test_marker_goes_after_the_sign_but_source_lines_stay():
    assert tidy_markers("Có **129 tín chỉ** [1]. Gồm [1][2]:\nNguồn [1]: QĐ") == (
        "Có **129 tín chỉ**. [1] Gồm: [1][2]\nNguồn [1]: QĐ")


def test_foreign_letters_are_badly_written_but_formulas_are_not():
    good = "Phân biệt bài toán hồi quy và phân loại, với tham số λ và Σ."
    assert not badly_written(AnswerParts(summary=good))
    assert badly_written(AnswerParts(summary=good, points=[Point(text="Bài toán phân类 cần chú ý.")]))
