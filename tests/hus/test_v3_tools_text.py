import re

import pytest

from app.hus.citations import CitationResolver
from app.hus.rag_loader import HUSRAGData
from app.hus.v3.contracts import Scope
from app.hus.v3.tools_text import course_text, program_text
from app.hus.v3.toolset import SECTIONS

MAJORS = ("mathematics", "mathematics_informatics", "computer_science", "data_science")


@pytest.fixture(scope="module")
def data() -> HUSRAGData:
    return HUSRAGData.load_current()


@pytest.fixture(scope="module")
def resolver(data) -> CitationResolver:
    return CitationResolver(data)


def scope(data, resolver, major="mathematics", question="ngành này thế nào") -> Scope:
    version = dict(data.program_scopes().values())[major]
    return Scope(data, resolver, major, version, question)


def marks(text: str) -> list[int]:
    return [int(n) for n in re.findall(r"\[(\d+)\]", text)]


@pytest.mark.parametrize("major", MAJORS)
@pytest.mark.parametrize("section", SECTIONS)
def test_every_section_of_every_programme(data, resolver, major, section):
    result = program_text({"muc": section}, scope(data, resolver, major))
    assert result.found and result.dataset == "f1" and result.block and not result.must_show
    count = len(result.citations)
    assert count and [c.citation_id for c in result.citations] == [str(i) for i in range(1, count + 1)]
    assert set(marks(result.text)) == set(range(1, count + 1))
    assert set(marks(result.block)) <= set(range(1, count + 1)) and marks(result.block)
    assert len(result.text) < 10_500


def test_introduction_also_says_what_the_programme_is_about(data, resolver):
    result = program_text({"muc": "gioi_thieu"}, scope(data, resolver, "computer_science"))
    assert "Mục tiêu đào tạo:" in result.text
    assert "Mục tiêu đào tạo" not in result.block


def test_talented_programme_only_when_asked(data, resolver):
    plain = program_text({"muc": "muc_tieu"}, scope(data, resolver))
    asked = program_text({"muc": "muc_tieu"}, scope(data, resolver, question="mục tiêu hệ tài năng là gì"))
    assert "Chương trình tài năng" not in plain.text + plain.block
    assert "(Chương trình tài năng)" in asked.text and "Chương trình tài năng" in asked.block
    assert set(marks(asked.block)) <= set(range(1, len(asked.citations) + 1))


def test_missing_outcomes_are_said(data, resolver):
    result = program_text({"muc": "muc_tieu"}, scope(data, resolver, question="chuẩn đầu ra ngành"))
    assert "chưa có danh sách chuẩn đầu ra" in result.text
    held = program_text({"muc": "muc_tieu"}, scope(data, resolver, "computer_science", "chuẩn đầu ra ngành"))
    assert "chưa có danh sách chuẩn đầu ra" not in held.text


def test_other_major_argument(data, resolver):
    result = program_text({"muc": "viec_lam", "nganh": "data_science"}, scope(data, resolver))
    assert "Khoa học dữ liệu" in result.text


@pytest.mark.parametrize("args", [{}, None, {"muc": None, "nganh": ["x"]}, {"muc": ["viec_lam"], "nganh": 3}])
def test_program_bad_args(data, resolver, args):
    assert program_text(args, scope(data, resolver)).found


def test_unknown_section(data, resolver):
    result = program_text({"muc": "hoc_phi"}, scope(data, resolver))
    assert not result.found and "viec_lam" in result.text and not result.citations


def test_one_course_written_by_ai(data, resolver):
    result = course_text({"mon": "MAT3347"}, scope(data, resolver, "mathematics"))
    assert result.found and result.course_codes == ["MAT3347"] and result.dataset == "f3" and result.ai_note is None
    assert not result.citations and not result.must_show and "tín chỉ" in result.block
    assert "Nội dung tham khảo do AI biên soạn" not in result.text and "Phiên bản:" not in result.text
    assert "không dạy" in result.text.splitlines()[-1] and len(result.text) < 6_500
    assert "Mục tiêu tham khảo" in result.text


def test_two_courses_at_once(data, resolver):
    codes, _ = scope(data, resolver, "data_science").courses(["MAT2400", "FLF1507"])
    result = course_text({"mon": codes}, scope(data, resolver, "data_science"))
    assert result.course_codes == ["MAT2400", "FLF1507"]
    assert "(MAT2400)" in result.block and "(FLF1507)" in result.block and marks(result.block) == [1] and len(result.citations) == 1


def test_at_most_four_courses(data, resolver):
    codes = list(scope(data, resolver, "data_science").table.courses)[:6]
    result = course_text({"mon": codes}, scope(data, resolver, "data_science"))
    assert result.course_codes == codes[:4] and codes[5] in result.text and len(result.text) < 15_000


def test_course_name_and_unknown(data, resolver):
    named = course_text({"mon": "Tiếng Đức B1"}, scope(data, resolver, "data_science"))
    assert named.course_codes == ["FLF1507"]
    unknown = course_text({"mon": ["Cơ sở dữ liệu nâng caoo"]}, scope(data, resolver))
    assert not unknown.found and "nâng caoo" in unknown.text and "(MAT3361)" in unknown.text
    mixed = course_text({"mon": ["MAT2400", "nấu ăn"]}, scope(data, resolver, "data_science"))
    assert mixed.found and "nấu ăn" in mixed.text


@pytest.mark.parametrize("args", [{}, None, {"mon": None}, {"mon": 5}, {"mon": [None, {}]}, {"mon": {"a": 1}}])
def test_course_bad_args(data, resolver, args):
    assert not course_text(args, scope(data, resolver, "data_science")).found


# Issue 257: a programme or a year the data does not hold is said first, then the standard programme.

CLC_QUESTION = "Vị trí việc làm của chương trình chất lượng cao năm 2019 là gì?"
COMPARE_QUESTION = "So sánh vị trí việc làm giữa chương trình chuẩn 2015 và chương trình chất lượng cao."


def test_a_programme_not_held_is_named(data, resolver):
    result = program_text({"muc": "viec_lam"}, scope(data, resolver, "computer_science", CLC_QUESTION))
    assert result.found
    assert result.origin_note.startswith("Mình chưa có dữ liệu của chương trình chất lượng cao năm 2019")
    assert "chương trình chuẩn" in result.origin_note


def test_a_comparison_says_which_side_is_missing(data, resolver):
    note = program_text({"muc": "viec_lam"}, scope(data, resolver, "computer_science", COMPARE_QUESTION)).origin_note
    assert "chương trình chuẩn năm 2015" in note and "chất lượng cao" in note and "chưa so sánh được" in note


@pytest.mark.parametrize("major, question", [
    ("computer_science", "vị trí việc làm của chương trình chuẩn"),
    ("computer_science", "vị trí việc làm của chương trình 2023"),
    ("computer_science", "khóa 2022 ra trường làm gì"),
    ("mathematics", "mục tiêu hệ tài năng là gì")])
def test_no_note_when_nothing_asked_is_missing(data, resolver, major, question):
    section = "muc_tieu" if "mục tiêu" in question else "viec_lam"
    assert program_text({"muc": section}, scope(data, resolver, major, question)).origin_note == ""
