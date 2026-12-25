"""v3 overview of a programme: the code's block answers a framework question, alternatives are not added up."""

import pytest

from app.hus.citations import CitationResolver
from app.hus.rag_loader import HUSRAGData
from app.hus.v3.contracts import Scope
from app.hus.v3.tools_program import program

# total, the groups of which only one block is taken
PROGRAMMES = {
    "mathematics": (135, [("V.2.1", "V.2.2", "V.2.3"), ("V.3.1", "V.3.2", "V.3.3")]),
    "mathematics_informatics": (132, [("V.2.1", "V.2.2"), ("V.3.1", "V.3.2")]),
    "computer_science": (129, [("V.3.1", "V.3.2")]),
    "data_science": (127, [("V.3.1", "V.3.2")]),
}


@pytest.fixture(scope="module")
def data():
    return HUSRAGData.load_current()


def overview(data, major, question, args=None):
    version = dict(data.program_scopes().values())[major]
    return program(args or {"kieu": "tong_quan"}, Scope(data, CitationResolver(data), major, version, question))


@pytest.mark.parametrize("major", PROGRAMMES)
@pytest.mark.parametrize("question", [
    "Khung chương trình ngành này gồm những khối kiến thức nào?",
    "cho em hỏi cấu trúc chương trình đào tạo như thế nào ạ",
    "chương trình ngành mình gồm mấy khối, mỗi khối bao nhiêu tín chỉ?",
    "các khối kiến thức của ngành Toán tin",
    "khung chuong trinh",
])
def test_framework_question_is_answered_by_the_block(data, major, question):
    total, choices = PROGRAMMES[major]
    result = overview(data, major, question)
    assert result.complete
    assert f"**{total} tín chỉ**" in result.block
    for keys in choices:
        assert f"**{' / '.join(keys)}:**" in result.block
    assert "một" in result.block.casefold()


@pytest.mark.parametrize("major", PROGRAMMES)
@pytest.mark.parametrize("question", [
    "tổng bao nhiêu tín chỉ",
    "khối V.1 cần mấy tín chỉ",
    "phải học bao nhiêu tín tự chọn",
    "quốc phòng có tính tín chỉ không",
    "khung chương trình tổng bao nhiêu tín chỉ",
    "các khối kiến thức có bao nhiêu tín tự chọn",
    "khung chương trình thế nào và ra trường làm gì",
    "khung chương trình và học phí",
    "cấu trúc dữ liệu là gì",
])
def test_narrow_and_mixed_questions_keep_the_model_text(data, major, question):
    assert not overview(data, major, question).complete


@pytest.mark.parametrize("major", PROGRAMMES)
def test_text_marks_the_alternative_blocks_only(data, major):
    choices = PROGRAMMES[major][1]
    lines = overview(data, major, "câu hỏi").text.split("\n")
    marked = {line.split(" | ")[0].removeprefix("- "): line for line in lines if "CHỈ HỌC MỘT" in line}
    assert set(marked) == {key for keys in choices for key in keys}
    for keys in choices:
        assert all(f"các khối {', '.join(keys)}; KHÔNG cộng" in marked[key] for key in keys)


def test_asked_blocks(data):
    args = {"kieu": "tong_quan", "khoi": ["V"]}
    result = overview(data, "mathematics_informatics", "khối V gồm những khối nào?", args)
    assert result.complete and "V.3.1 / V.3.2" in result.block and "CHỈ HỌC MỘT" in result.text
    one = overview(data, "mathematics_informatics", "khối V.1 cần mấy tín chỉ",
                   {"kieu": "tong_quan", "khoi": ["V.1"]})
    assert not one.complete and "CHỈ HỌC MỘT" not in one.text


def test_unknown_block_keeps_the_model_text(data):
    args = {"kieu": "tong_quan", "khoi": ["V", "XII"]}
    assert not overview(data, "computer_science", "khung chương trình gồm những khối nào", args).complete


def test_note_does_not_name_another_track(data):
    text = overview(data, "mathematics_informatics", "khối V.2.2 có môn nào", {"kieu": "danh_sach", "khoi": ["V.2.2"]}).text
    assert "Tính toán khoa học" in text and "định hướng Tin học" not in text and "Chọn MỘT" in text
