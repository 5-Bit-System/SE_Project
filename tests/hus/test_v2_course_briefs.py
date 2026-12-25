"""The course briefs written in advance: the loader, the checks, and the packaged file."""

from __future__ import annotations

import json

import pytest

from app.hus.rag_loader import HUSRAGData
from app.hus.retrieval import _body
from app.hus.v2 import course_briefs
from app.hus.v2.compose import compose
from app.hus.v2.contracts import PipelineAnswer, QuestionFlag
from app.hus.v2.course_briefs import BRIEFS_PATH, CourseBrief, brief_for, brief_problems

TITLES = ("Hồi quy tuyến tính", "Cây quyết định", "Đánh giá mô hình")
SOURCE = "Tổng quan tham khảo: " + "; ".join(TITLES)
TEXT = "Bạn làm quen với ý chính, tự làm ví dụ nhỏ bằng tay rồi so kết quả với máy để hiểu vì sao mô hình cho ra như vậy."


def raw(**changes):
    return {
        "codes": ["AAA1000", "BBB2000"], "name": "Học máy",
        "about": "Môn này dạy cách để máy tính rút ra quy luật từ dữ liệu rồi dùng quy luật đó để dự đoán.",
        "topics": [{"title": title, "text": TEXT} for title in TITLES],
        "tips": ["Ôn lại xác suất và đại số trước, rồi mới đọc phần công thức của từng mô hình."],
        **changes,
    }


@pytest.fixture
def briefs_file(tmp_path, monkeypatch):
    path = tmp_path / "course_briefs.json"
    monkeypatch.setattr(course_briefs, "BRIEFS_PATH", path)
    course_briefs._by_code.cache_clear()
    yield path
    course_briefs._by_code.cache_clear()


def test_codes_with_the_same_content_share_one_brief(briefs_file):
    briefs_file.write_text(json.dumps([raw()], ensure_ascii=False), encoding="utf-8")
    assert brief_for("AAA1000") is brief_for("BBB2000") and brief_for("AAA1000").name == "Học máy"
    assert brief_for("CCC3000") is None


def test_no_file_means_no_brief(briefs_file):
    assert brief_for("AAA1000") is None


def test_a_brief_with_an_unknown_key_is_refused(briefs_file):
    briefs_file.write_text(json.dumps([raw(note="x")], ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError):
        brief_for("AAA1000")


def test_a_brief_is_unreviewed_until_someone_says_so():
    assert not CourseBrief(**raw()).reviewed and CourseBrief(**raw(reviewed=True)).reviewed


def test_a_good_brief_has_no_problems():
    assert brief_problems(CourseBrief(**raw()), SOURCE) == []


@pytest.mark.parametrize(("changes", "problem"), [
    ({"about": "Môn này có 3 tín chỉ và dạy cách rút ra quy luật từ dữ liệu."}, "school rule"),
    ({"about": "Theo phương án tham khảo, môn này dạy cách rút ra quy luật từ dữ liệu."}, "stiff wording"),
    ({"tips": ["**Ôn lại** xác suất và đại số trước."]}, "markup"),
    ({"tips": ["Ôn lại phần overfitting trước khi làm bài."]}, "foreign word"),
    ({"topics": [{"title": "Nấu bếp ngoài trời", "text": TEXT}, *raw()["topics"][1:]]}, "topic not in the source"),
    ({"topics": [{"title": title, "text": "Ngắn quá, chưa đủ ý."} for title in TITLES]}, "words, wanted"),
])
def test_what_a_person_must_fix_is_listed(changes, problem):
    assert any(problem in found for found in brief_problems(CourseBrief(**raw(**changes)), SOURCE))


@pytest.mark.skipif(not BRIEFS_PATH.exists(), reason="course_briefs.json is not written yet")
def test_every_course_of_every_programme_has_a_clean_brief():
    course_briefs._by_code.cache_clear()
    data = HUSRAGData.load_current()
    scopes = list(data.program_scopes().values())
    assert len({major for major, _ in scopes}) == 4
    missing, problems = [], {}
    for major, version in scopes:
        passages: dict[str, list[str]] = {}
        for chunk in data.chunks("f3", major=major, version=version, allow_generated=True):
            passages.setdefault(chunk.metadata["course_code"], []).append(_body(chunk))
        for course in data.f2_courses(major=major, version=version):
            brief = brief_for(course.course_code)
            if brief is None:
                missing.append(f"{major}:{course.course_code}")
                continue
            # Same source text as the writers got: the overview first, each passage once.
            source = "\n\n".join(sorted(dict.fromkeys(passages.get(course.course_code, [])),
                                         key=lambda text: "Tổng quan tham khảo" not in text))
            if found := brief_problems(brief, source):
                problems[f"{major}:{course.course_code}"] = found
    assert missing == []
    assert problems == {}


def test_two_requests_answered_by_one_brief_give_one_section():
    notice, about, topics, tips = "Thông báo.", "Môn A.", "Chủ đề.", "Lưu ý."
    parts = [
        (QuestionFlag(dataset="f3", intent="course_content", course_codes=["MAT2503"], standalone_question="a"),
         PipelineAnswer("\n\n".join([notice, about, topics, tips]))),
        (QuestionFlag(dataset="f3", intent="how_to_study", course_codes=["MAT2503"], standalone_question="b"),
         PipelineAnswer("\n\n".join([notice, about, tips, topics]))),
    ]
    assert compose(parts).reply == "\n\n".join([notice, about, topics, tips])
