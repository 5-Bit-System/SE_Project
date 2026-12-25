"""A syllabus of another programme may be read, but the student is told so."""

from dataclasses import replace

import pytest

from app.hus.citations import CitationResolver
from app.hus.rag_loader import HUSRAGData
from app.hus.v3 import tools_text
from app.hus.v3.contracts import Scope
from app.hus.v3.course_sources import source_for
from app.hus.v3.reply import build, prepared, without_model

PHILOSOPHY = (
    "Mình chưa có đề cương chi tiết riêng của ngành Khoa học dữ liệu cho môn Triết học Mác - Lênin (PHI1006), "
    "nên phần nội dung môn dưới đây lấy từ đề cương ngành Toán tin (2021)." + tools_text._MAY_DIFFER)
CALCULUS = (
    "Mình chưa có đề cương chi tiết riêng của ngành Toán học cho môn Giải tích 1 (MAT2302), "
    "nên phần nội dung môn dưới đây lấy từ đề cương ngành Toán tin (2021)." + tools_text._MAY_DIFFER)


@pytest.fixture(scope="module")
def data():
    return HUSRAGData.load_current()


def scope(data, major, question="môn này học gì"):
    version = dict(data.program_scopes().values())[major]
    return Scope(data, CitationResolver(data), major, version, question)


def read(data, major, courses, **options):
    asked = scope(data, major, **options)
    return tools_text.course_text({"mon": courses}, asked), asked


@pytest.mark.parametrize("major, code, note", [("data_science", "PHI1006", PHILOSOPHY),
                                                ("mathematics", "MAT2302", CALCULUS)])
def test_another_programmes_syllabus_is_named_once_and_first(data, major, code, note):
    result, asked = read(data, major, code)
    assert result.origin_note == note and note not in result.block and note not in result.text
    assert "đừng nhắc lại" in result.text
    for answer in (build("{{KQ1}}", [result], asked), build("Môn này có trong chương trình.", [result], asked),
                   prepared(result, asked)):
        assert answer.reply.startswith(note) and answer.reply.count(note) == 1
    fallback = without_model([result], asked).reply
    assert fallback.startswith(note) and fallback.count(note) == 1


def test_nothing_is_said_about_the_own_programme(data):
    result, asked = read(data, "mathematics_informatics", "MAT2302")
    assert result.origin_note == "" and "đừng nhắc lại" not in result.text
    assert "Mình chưa có" not in prepared(result, asked).reply


def test_the_programme_the_model_asks_about_counts(data):
    asked = scope(data, "mathematics")
    result = tools_text.course_text({"mon": "MAT2302", "nganh": "mathematics_informatics"}, asked)
    assert result.origin_note == ""


def test_only_the_borrowed_course_is_named(data):
    result, _ = read(data, "mathematics", ["MAT3305", "MAT2302"])
    assert result.course_codes == ["MAT3305", "MAT2302"] and result.origin_note.startswith(CALCULUS)
    old = result.origin_note.removeprefix(CALCULUS)
    assert "(MAT3305, tài liệu ghi mã MATH 441)" in old and "(2008)" in old and "MAT2302" not in old


def test_courses_from_one_document_share_the_sentence(data):
    result, asked = read(data, "data_science", ["PHI1006", "HIS1001"])
    note = result.origin_note
    assert "cho các môn Triết học Mác - Lênin (PHI1006) và " in note and "(HIS1001)" in note
    assert note.count("đề cương ngành Toán tin (2021)") == 1 and note.count(tools_text._MAY_DIFFER) == 1
    assert prepared(result, asked).reply.count(note) == 1


def test_courses_from_two_documents_are_grouped(data, monkeypatch):
    def borrowed(code, major):
        found = source_for(code, major)
        return replace(found, major="computer_science", year=2024) if code == "HIS1001" else found

    monkeypatch.setattr(tools_text, "source_for", borrowed)
    note = read(data, "data_science", ["PHI1006", "HIS1001"])[0].origin_note
    assert "(PHI1006) lấy từ đề cương ngành Toán tin (2021), còn " in note
    assert "(HIS1001) lấy từ đề cương ngành Khoa học máy tính và thông tin (2024)." in note


def test_a_description_is_not_called_a_syllabus(data, monkeypatch):
    # The data has no borrowed description today, so one is made from a borrowed syllabus.
    monkeypatch.setattr(tools_text, "source_for", lambda code, major: replace(source_for(code, major), full=False))
    note = read(data, "data_science", "PHI1006")[0].origin_note
    assert "đề cương" not in note and "lấy từ tài liệu ngành Toán tin (2021)" in note
    assert note.startswith("Mình chưa có tài liệu riêng của ngành Khoa học dữ liệu")
