"""F2 step of the v2 Lookup pipeline: replies built from the tables, compared with the tables."""

from __future__ import annotations

import re

import pytest

from app.hus.citations import CitationResolver
from app.hus.rag_loader import HUSRAGData
from app.hus.v2.contracts import PipelineAnswer, QuestionFlag
from app.hus.v2.f2_answer import answer_f2
from app.schemas.hus import HUSCitation, HUSDiagnostic, HUSQuestion

MAJORS = ("mathematics", "mathematics_informatics", "computer_science", "data_science")


@pytest.fixture(scope="module")
def data() -> HUSRAGData:
    return HUSRAGData.load_current()


@pytest.fixture(scope="module")
def resolver(data: HUSRAGData) -> CitationResolver:
    return CitationResolver(data)


@pytest.fixture(scope="module")
def ask(data: HUSRAGData, resolver: CitationResolver):
    def _ask(intent: str, major: str = "computer_science", version: str | None = None, **flag) -> PipelineAnswer:
        question = HUSQuestion(question="câu hỏi", major=major, version=version)
        answer = answer_f2(data, resolver, question, QuestionFlag(
            dataset="f2", intent=intent, standalone_question="câu hỏi", **flag))
        _check_shape(answer)
        return answer
    return _ask


def _check_shape(answer: PipelineAnswer) -> None:
    assert answer.generation_mode == "extractive"
    assert ".." not in answer.reply.replace("...", "")
    ids = [c.citation_id for c in answer.citations]
    assert ids == [str(i) for i in range(1, len(ids) + 1)]
    assert set(re.findall(r"\[(\d+)\]", answer.reply)) == set(ids)
    for citation in answer.citations:
        HUSCitation.model_validate(citation.model_dump())
    if answer.status == "answered":
        assert answer.citations
    else:
        HUSDiagnostic(code=answer.diagnostic)


def _courses(data: HUSRAGData, major: str):
    version = next(v for m, v in data.program_scopes().values() if m == major)
    return data.f2_courses(major=major, version=version), version


def _codes_of_type(data: HUSRAGData, major: str, *types: str) -> set[str]:
    return {c.course_code for c in _courses(data, major)[0] if c.membership["course_type"] in types}


@pytest.mark.parametrize("major", MAJORS)
@pytest.mark.parametrize("course_type", ["all", "required", "elective"])
def test_course_list_and_count_follow_the_filter(ask, data, major, course_type):
    courses, _ = _courses(data, major)
    expected = {c.course_code for c in courses
                if course_type == "all" or c.membership["course_type"] == course_type}
    listed = ask("course_list", major, course_type=course_type)
    counted = ask("course_count", major, course_type=course_type)

    assert set(listed.facts["course_codes"]) == expected
    assert listed.facts["course_count"] == counted.facts["course_count"] == len(expected)
    assert all(f"({code})" in listed.reply for code in expected)
    assert "không phải số môn mỗi sinh viên phải học" in counted.reply
    assert [g["group_key"] for g in counted.facts["groups"]] == [g["group_key"] for g in listed.facts["groups"]]
    for group in listed.facts["groups"]:
        own = {c.course_code: c.course["credits"] for c in courses
               if any(row["group_key"] == group["group_key"] for row in c.source_rows)
               and (course_type == "all" or c.membership["course_type"] == course_type)}
        assert set(group["course_codes"]) == set(own)
        assert group["credits"] == sum(own.values())


def test_computer_science_v1_has_16_required_courses_and_49_credits(ask):
    answer = ask("course_list", group_key="V.1", course_type="required")

    assert answer.facts["course_count"] == 16
    assert answer.facts["groups"][0]["credits"] == 49
    assert "16 học phần bắt buộc; cả khối cần tối thiểu 49 tín chỉ" in answer.reply.split("\n\n")[1]
    assert answer.reply.count("[1]") == 1 + 1  # headline and source line
    assert "MAT4080" not in answer.reply


def test_groups_come_in_curriculum_order(ask):
    keys = [g["group_key"] for g in ask("program_structure", "data_science").facts["program_groups"]]

    assert keys.index("V.1") < keys.index("V.2") < keys.index("V.2.1") < keys.index("V.3.1")


@pytest.mark.parametrize("major", MAJORS)
def test_required_list_keeps_the_thesis_as_a_choice(ask, data, major):
    answer = ask("course_list", major, course_type="required")
    thesis = _codes_of_type(data, major, "thesis")

    assert not thesis & set(answer.facts["course_codes"])
    assert {"V.3.1", "V.3.2"} <= set(answer.facts["thesis_options"])
    assert "chọn một phương án" in answer.reply
    assert all(f"({code})" in answer.reply for codes in answer.facts["thesis_options"].values() for code in codes)


@pytest.mark.parametrize("major", MAJORS)
@pytest.mark.parametrize("intent", ["course_list", "course_count", "program_structure"])
@pytest.mark.parametrize("course_type", ["all", "elective"])
def test_thesis_and_replacement_groups_are_alternatives(ask, major, intent, course_type):
    answer = ask(intent, major, course_type=course_type)
    thesis = next(keys for keys in answer.facts["alternative_groups"] if "V.3.1" in keys)

    assert "V.3.2" in thesis
    assert f"**{' / '.join(thesis)}:**" in answer.reply


def test_direction_groups_are_alternatives_only_where_the_source_says_so(ask):
    alternatives = {major: ask("program_structure", major).facts["alternative_groups"] for major in MAJORS}

    assert ["V.2.1", "V.2.2", "V.2.3"] in alternatives["mathematics"]
    assert ["V.2.1", "V.2.2"] in alternatives["mathematics_informatics"]
    assert "tổng khối V.2 chỉ 15 tín chỉ" in ask("program_structure", "mathematics_informatics").reply
    for major in ("computer_science", "data_science"):
        assert [keys[0] for keys in alternatives[major]] == ["V.3.1"]


@pytest.mark.parametrize("major", MAJORS)
def test_program_structure_brief_and_full(ask, data, major):
    courses, version = _courses(data, major)
    program = data.get_f2_program(major=major, version=version)
    rules = {r["group_key"]: r for r in data.f2_group_rules(major=major, version=version)}
    brief = ask("program_structure", major)
    full = ask("program_structure", major, detail="full")

    for answer in (brief, full):
        assert answer.facts["credits_required"] == program["credits_required"]
        assert f"**{program['credits_required']} tín chỉ**" in answer.reply
        assert {g["group_key"]: g["min_credits"] for g in answer.facts["program_groups"]} == {
            key: rule["min_credits_if_selected"] for key, rule in rules.items()}
    assert brief.facts["course_codes"] == []
    assert not re.search(r"[A-Z]{3}\d{4}", brief.reply)
    assert set(full.facts["course_codes"]) == {c.course_code for c in courses}
    assert all(f"({c.course_code})" in full.reply for c in courses)


@pytest.mark.parametrize("major", MAJORS)
def test_program_credits(ask, data, major):
    version = _courses(data, major)[1]
    total = data.get_f2_program(major=major, version=version)["credits_required"]
    answer = ask("program_credits", major)

    assert answer.facts["credits_required"] == total
    assert f"**{total} tín chỉ**. [1]" in answer.reply


@pytest.mark.parametrize("major", MAJORS)
@pytest.mark.parametrize("intent", ["course_info", "credits", "prerequisites", "dependents", "hours"])
def test_course_intents_answer_for_every_program(ask, data, major, intent):
    courses, _ = _courses(data, major)
    course = next(c for c in courses if c.prerequisites and c.course_metadata["values"].get("hours"))
    answer = ask(intent, major, course_codes=[course.course_code])

    assert answer.status == "answered"
    assert answer.facts["course_codes"] == [course.course_code]
    assert course.course_code in answer.reply
    assert "{" not in answer.reply


def test_two_courses_get_separate_citation_numbers(ask):
    answer = ask("credits", course_codes=["MAT2505", "MAT3507"])

    assert answer.facts["course_codes"] == ["MAT2505", "MAT3507"]
    assert [f["course_code"] for f in answer.facts["courses"]] == ["MAT2505", "MAT3507"]
    assert len(answer.citations) == 2
    assert answer.reply.count("Trạng thái") == 1


def test_dependents_share_one_source(ask, data):
    courses, _ = _courses(data, "computer_science")
    expected = sorted(c.course_code for c in courses
                      if any(p["prerequisite_course_code"] == "MAT2505" for p in c.prerequisites))
    answer = ask("dependents", course_codes=["MAT2505"])

    assert answer.facts["value"] == expected
    assert len(answer.citations) == 1


@pytest.mark.parametrize("intent", ["course_list", "course_count", "program_structure"])
def test_unknown_group(ask, intent):
    answer = ask(intent, group_key="IX.9")

    assert (answer.status, answer.diagnostic) == ("no_information", "evidence_unavailable")
    assert "IX.9" in answer.reply


def test_unknown_course_missing_code_and_unknown_version(ask):
    unknown = ask("credits", course_codes=["XXX9999"])
    assert (unknown.status, unknown.diagnostic) == ("no_information", "evidence_unavailable")

    for intent in ("course_info", "credits", "prerequisites", "dependents", "hours"):
        missing = ask(intent)
        assert (missing.status, missing.diagnostic) == ("needs_clarification", "clarification_required")

    assert ask("program_credits", version="QD0000-1900").status == "no_information"

    partial = ask("credits", course_codes=["MAT3507", "XXX9999"])
    assert partial.status == "answered"
    assert "XXX9999" in partial.reply
    assert partial.facts["course_codes"] == ["MAT3507"]


def test_outline_nests_children_rules_and_alternatives(ask):
    reply = ask("program_structure", "computer_science").reply
    assert "- **I — Kiến thức chung:** 21 tín chỉ\n  - Ngoại ngữ B1, chọn 1 trong 7.\n  - Giáo dục quốc phòng - an ninh, " in reply
    assert ("- **V.3.1 / V.3.2:** Chỉ chọn một phương án hoàn thành khóa luận/thay thế phù hợp.\n"
            "  - **V.3.1 — Khóa luận tốt nghiệp:** 7 tín chỉ\n  - **V.3.2 — ") in reply
    data_science = ask("program_structure", "data_science").reply
    assert "- **V.2 — Các học phần tự chọn:** 28 tín chỉ\n  - **V.2.1 — " in data_science


LANGUAGES = [f"FLF1{n}07" for n in range(1, 8)]


@pytest.mark.parametrize("major", MAJORS)
@pytest.mark.parametrize("intent,course_type", [
    ("program_structure", "all"), ("course_list", "all"), ("course_list", "required"), ("course_list", "elective")])
def test_lists_are_readable_and_keep_every_course(ask, data, major, intent, course_type):
    courses, _ = _courses(data, major)
    flag = {"course_type": course_type, **({"detail": "full"} if intent == "program_structure" else {})}
    answer = ask(intent, major, **flag)
    shown = answer.reply.split("\n\nNguồn [")[0]
    expected = {c.course_code: c for c in courses
                if course_type == "all" or c.membership["course_type"] == course_type}
    listed = set(answer.facts["course_codes"]) | {
        c for codes in answer.facts.get("thesis_options", {}).values() for c in codes}

    assert set(expected) <= listed
    for code, course in expected.items():
        name, credits = course.course["course_name"], course.course["credits"]
        # A course of a choose-one set sits on the single line of that set, which ends with the shared credits.
        assert f"- {name} ({code}), {credits} tín chỉ" in shown or any(
            "chọn 1 trong" in x and f"{name} ({code})" in x and x.endswith(f"mỗi môn {credits} tín chỉ")
            for x in shown.split("\n"))
    # The kind is a heading, never a label repeated on course lines.
    assert not [line for line in shown.split("\n") if re.search(r"\([A-Z]{3}\d{4}.*(?:bắt buộc|tự chọn)", line)]
    assert "CME1000, PES1000" not in shown and "mã FLF" not in shown
    notes = [line for line in shown.split("\n") if "không tính vào tổng" in line or "chọn 1 trong 7" in line]
    assert len(notes) == len(set(notes))


@pytest.mark.parametrize("major", MAJORS)
def test_the_foreign_languages_are_one_line(ask, data, major):
    courses = {c.course_code: c for c in _courses(data, major)[0]}
    reply = ask("course_list", major, group_key="I").reply
    line, = [x for x in reply.split("\n") if "FLF" in x and not x.startswith("Nguồn")]

    assert line == "- Ngoại ngữ B1, chọn 1 trong 7: " + ", ".join(
        f"{courses[c].course['course_name']} ({c})" for c in LANGUAGES) + ", mỗi môn 5 tín chỉ"
    assert "**Bắt buộc**" in reply and "**Tự chọn**" in reply
    assert reply.count("chọn 1 trong 7") == 1
    assert ("Giáo dục quốc phòng - an ninh, Giáo dục thể chất và Kỹ năng bổ trợ "
            "không tính vào tổng tín chỉ chương trình.") in reply


@pytest.mark.parametrize("major", MAJORS)
def test_the_program_says_which_intake_it_is_for(ask, major):
    for intent in ("program_structure", "course_list", "program_credits"):
        assert ask(intent, major).reply.count("từ khóa tuyển sinh 2022") == 1


def test_course_code_is_one_sentence(ask, data):
    answer = ask("course_code", course_codes=["MAT2503"])

    assert answer.reply.split("\n\n")[0] == "Mã học phần của **Giải tích 3** là **MAT2503**. [1]"
    assert answer.reply.split("\n\n")[1].startswith("Nguồn [1]")
    assert len(answer.reply.split("\n\n")) == 2 and not answer.warnings
    assert (answer.facts["field"], answer.facts["course_code"], answer.facts["course_codes"]) == (
        "course_code", "MAT2503", ["MAT2503"])


def test_course_codes_of_several_courses_are_one_line_each(ask):
    answer = ask("course_code", course_codes=["MAT2503", "MAT3507", "XXX9999"])
    lines = answer.reply.split("\n\n")[0].split("\n")

    assert [line.rsplit(" ", 1)[1] for line in lines] == ["[1]", "[2]"]
    assert "**MAT3507**" in lines[1] and "XXX9999" in answer.reply
    assert answer.facts["course_codes"] == ["MAT2503", "MAT3507"]
