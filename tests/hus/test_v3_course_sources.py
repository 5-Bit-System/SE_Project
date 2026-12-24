"""The faculty's syllabi: which one is read for a course, and what is said about where it comes from."""

import json
import re

import pytest

from app.hus.citations import CitationResolver
from app.hus.rag_loader import HUSRAGData
from app.hus.v3.contracts import Scope
from app.hus.v3.course_sources import FIELDS, SOURCES_PATH, mentions, source_for
from app.hus.v3.reply import build, problems
from app.hus.v3.tools_courses import course_info
from app.hus.v3.tools_program import program
from app.hus.v3.tools_text import course_text


@pytest.fixture(scope="module")
def data():
    return HUSRAGData.load_current()


def scope(data, question, major="computer_science", *, allow_ai=True):
    version = dict(data.program_scopes().values())[major]
    return Scope(data, CitationResolver(data), major, version, question, allow_ai)


def read(data, question, course, major="computer_science", **options):
    return course_text({"mon": course}, scope(data, question, major, **options))


def test_every_record_can_be_cited_and_is_clean(data):
    stored = json.loads(SOURCES_PATH.read_text(encoding="utf-8"))
    known = {c for major, version in data.program_scopes().values() for c in scope(data, "", major).table.courses}
    for record in stored["records"]:
        source = source_for(record["code"], "mathematics")
        assert record["code"] in known and source.citation(1).open_url.startswith("http://mim.hus.vnu.edu.vn/")
        text = "\n".join(record.get(name, "") for name in FIELDS)
        assert text.strip() and not re.search(r"[\ue000-\uf8ff]|<br>|<!--|Mức đóng góp", text), record["code"]


@pytest.mark.parametrize("major, year", [("computer_science", 2024), ("mathematics_informatics", 2021), ("mathematics", 2024)])
def test_own_programme_first_then_the_newest(major, year):
    assert source_for("MAT3514", major).year == year


def test_own_code_beats_a_course_of_the_same_name():
    assert source_for("MAT2502", "mathematics").source_code is None
    assert source_for("MAT3302", "mathematics").source_code == "MAT3500"


@pytest.mark.parametrize("question, shown, hidden", [
    ("MAT2300 tính điểm thế nào", "Thi cuối kỳ: 60%", "Các chương chính"),
    ("giáo trình đại số tuyến tính 1", "Giáo trình, tài liệu", "60%"),
    ("đại số tuyến tính 1 học gì", "Các chương chính", "60%")])
def test_only_the_part_asked_for_is_shown(data, question, shown, hidden):
    result = read(data, question, "MAT2300", "mathematics")
    assert result.official and result.graded and result.ai_note == "" and len(result.citations) == 1
    assert shown in result.block and hidden not in result.block and "Thi cuối kỳ: 60%" in result.text


@pytest.mark.parametrize("question", ["học máy học thế nào", "nên học môn đó như thế nào", "cách học học máy", "học môn này sao cho tốt"])
def test_study_tips_are_the_only_ai_part_of_a_syllabus(data, question):
    result = read(data, question, "MAT3533")
    assert "Gợi ý cách học:" in result.block and result.ai_note == "Gợi ý cách học là kiến thức tham khảo từ AI."


@pytest.mark.parametrize("question, note", [
    ("học máy học những gì, có khó không", "Nhận xét về độ khó là kiến thức tham khảo từ AI."),
    ("môn học này tính điểm thế nào", ""), ("học máy thi thế nào", ""), ("học máy học gì", "")])
def test_opinions_are_labelled_and_facts_are_not(data, question, note):
    assert read(data, question, "MAT3533").ai_note == note


def test_short_description_says_how_old_it_is_and_what_ai_adds(data):
    result = read(data, "tôpô đại cương học gì", "MAT3305", "mathematics")
    assert "MATH 441" in result.block and "năm 2008" in result.block and "Phần giải thích thêm" in result.ai_note
    assert not result.official and not result.graded


def test_official_and_ai_courses_together(data):
    result = read(data, "đại số tuyến tính 1 và lý thuyết galois học gì", ["MAT2300", "MAT3347"], "mathematics")
    assert result.course_codes == ["MAT2300", "MAT3347"] and "Nội dung môn Lý thuyết Galois" in result.ai_note


def test_without_consent_only_the_official_text_is_read(data):
    machine_learning = read(data, "học máy học thế nào", "MAT3533", allow_ai=False)
    assert machine_learning.official and "AI soạn" not in machine_learning.text and "Gợi ý" not in machine_learning.block
    topology = read(data, "tôpô học gì", "MAT3305", "mathematics", allow_ai=False)
    assert topology.found and "AI soạn" not in topology.text and topology.ai_note == ""
    galois = read(data, "galois học gì", "MAT3347", "mathematics", allow_ai=False)
    assert not galois.found and "chưa bật" in galois.text


def test_many_syllabi_stay_within_the_limit(data):
    codes = ["MAT3514", "MAT3533", "MAT3500", "MAT3507"]
    result = read(data, "so sánh các môn này", codes)
    assert result.course_codes == codes and len(result.citations) == 4 and len(result.text) < 32_000


def test_a_syllabus_may_be_quoted_on_grading_but_not_with_other_numbers(data):
    asked = scope(data, "MAT2300 tính điểm thế nào", "mathematics")
    results = [course_text({"mon": "MAT2300"}, asked)]
    good = "Theo đề cương năm 2021, thi giữa kỳ 20%, thi cuối kỳ 60% [KQ1.1]. Đề cương không nhắc tới thi vấn đáp."
    assert problems(good, results, asked) == []
    assert problems("Thi cuối kỳ chiếm 70% [KQ1.1].", results, asked)
    answer = build(good, results, asked)
    assert "Nguồn [1]" in answer.reply and "tham khảo từ AI" not in answer.reply
    assert answer.facts["course_source"] == "official"


def test_topic_only_the_syllabus_names(data):
    result = program({"kieu": "danh_sach", "chu_de": "mạng nơ-ron"}, scope(data, "môn nào dạy mạng nơ-ron"))
    assert "MAT3533" in result.course_codes and "Chương 3: Mạng nơ-ron" in result.block and result.must_show
    electives = program({"kieu": "danh_sach", "chu_de": "mạng nơ-ron", "loai": "tu_chon"}, scope(data, "tự chọn dạy mạng nơ-ron"))
    assert set(electives.course_codes) < set(result.course_codes)


@pytest.mark.parametrize("major", ["data_science", "computer_science"])
def test_topic_lines_from_another_programme_say_so(data, major):
    result = program({"kieu": "danh_sach", "chu_de": "mạng nơ-ron"}, scope(data, "môn nào dạy mạng nơ-ron", major))
    rows = {code: next(line for line in result.block.split("\n") if f"({code})" in line) for code in result.course_codes}
    assert rows
    for code, row in rows.items():
        assert ("ngành" in row.rpartition("(theo ")[2]) == (source_for(code, major).major != major)


def test_origin_is_said_first_in_a_mixed_answer(data):
    asked = scope(data, "môn triết mấy tín chỉ và học gì", "data_science")
    results = [course_info({"mon": ["PHI1006"]}, asked), course_text({"mon": ["PHI1006"]}, asked)]
    reply = build("Triết học Mác - Lênin (PHI1006) có 3 tín chỉ [KQ1.1].\n\n{{KQ2}}", results, asked).reply
    assert reply.startswith("Mình chưa có đề cương chi tiết riêng") and reply.count("Mình chưa có đề cương") == 1
    assert "3 tín chỉ" in reply


@pytest.mark.parametrize("text, said", [
    ("Không có môn tên Xử lý ảnh, nhưng môn Thị giác máy tính (MAT3562) có nội dung này.", True),
    ("Môn Thị giác máy tính có nội dung này.", True),
    ("Môn MAT3562 có nội dung này, theo đề cương ngành Toán tin (2021).", False),
    ("Ngành này không có môn nào như vậy.", False)])
def test_borrowed_source_is_said_when_the_model_leaves_it_out(data, text, said):
    asked = scope(data, "Chương trình có môn nào về xử lý ảnh?", "data_science")
    result = program({"kieu": "danh_sach", "chu_de": "xử lý ảnh"}, asked)
    assert "MAT3562" in result.borrowed
    result.must_show = False
    reply = build(text, [result], asked).reply.split("Nguồn [")[0]
    assert ("Lưu ý: nội dung MAT3562 theo đề cương ngành Toán tin (2021)" in reply) == said


def test_topic_is_a_whole_phrase():
    assert mentions("nơ-ro", ["MAT3533"], "computer_science") == [] == mentions("tập", ["MAT3533"], "computer_science")


@pytest.mark.parametrize("marker", ["[KQ1.1]", "[KQ1.6.2]", "[KQ1.6.2, KQ1.8.3]"])
def test_section_numbers_in_a_marker_point_to_the_syllabus(data, marker):
    asked = scope(data, "học máy học gì")
    answer = build(f"Môn dạy mạng nơ-ron {marker}.", [course_text({"mon": "MAT3533"}, asked)], asked)
    assert answer.reply.startswith("Môn dạy mạng nơ-ron. [1]\n") and "KQ" not in answer.reply


def test_difficulty_note_only_with_an_opinion(data):
    asked = scope(data, "học máy có khó không")
    results = [course_text({"mon": "MAT3533"}, asked)]
    prepared = build("{{KQ1}}", results, asked).reply
    assert "không đánh giá độ khó" in prepared and "tham khảo từ AI" not in prepared
    assert "Nhận xét về độ khó" in build("Môn này cần nền tảng xác suất tốt nên khá thử thách.", results, asked).reply


@pytest.mark.parametrize("text", ["Các môn dạy mạng nơ-ron gồm:\n\n{{KQ1}}", "Các môn dạy mạng nơ-ron gồm:",
                                  "Các môn dạy mạng nơ-ron gồm:\n- MAT1206E\n- MAT3533\n- MAT3534\n- MAT3561E\n- MAT3563"])
def test_a_topic_list_has_one_introduction(data, text):
    asked = scope(data, "môn nào dạy mạng nơ-ron")
    answer = build(text, [program({"kieu": "danh_sach", "chu_de": "mạng nơ-ron"}, asked)], asked)
    assert answer.reply.startswith("Các môn dạy mạng nơ-ron gồm:") and "nhắc tới" not in answer.reply
    assert "(MAT3533)" in answer.reply
