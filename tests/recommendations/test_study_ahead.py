"""Studying ahead is the student's choice; the system never proposes it. Real catalogues, no AI."""

import pytest

from app.models import Catalog, ChoiceGroup, Course, Program, RecommendationRequest
from app.prerequisite_policy import requires_passed_prerequisites
from app.recommendation.scoring import is_thesis_course
from app.services.recommendation_roadmap import build_roadmap
from app.services.recommendation_service import (
    compute_remaining_obligations,
    explain_selected_bundle,
    main_term_credit_frame,
    recommend,
    recommend_alternatives,
)
from tests.recommendations.roadmap_rules import check_roadmap
from tests.recommendations.test_roadmap import CATALOGS, _selection, _student, _study_order

PROGRAMS = sorted(CATALOGS)


def _request(catalog, passed=(), path_index=0, **values):
    track, path = _selection(catalog, path_index)
    return RecommendationRequest(
        program_id=catalog.program.program_id, passed_course_codes=sorted(passed),
        selected_track_id=track, selected_graduation_path_id=path,
        **({"max_credits": 18, "limit": 20, "credit_tolerance": 0} | values))


def _codes(response):
    return [item.code for item in response.recommendations]


def _ready(catalog, code, done):
    course = next(c for c in catalog.courses if c.code == code)
    return all(done & set(clause) for clause in course.prerequisites)


def _ahead_course(catalog, passed=frozenset()):
    """A small required ordinary course whose prerequisites are not met."""
    return next(
        c for c in sorted(catalog.courses, key=lambda c: c.code)
        if c.requirement_type == "required" and c.counted_in_total and c.prerequisites
        and c.code not in passed and c.credits <= 4 and not c.choice_group_ids
        and c.prerequisite_status == "verified" and c.source_status == "verified"
        and not requires_passed_prerequisites(c) and not is_thesis_course(c)
        and not _ready(catalog, c.code, set(passed)))


@pytest.mark.parametrize("share", [0.0, 0.5, 0.85])
@pytest.mark.parametrize("program_id", PROGRAMS)
def test_without_pins_no_course_lacks_a_prerequisite(program_id, share):
    catalog = CATALOGS[program_id]
    track, path = _selection(catalog, 0)
    passed, _ = _student(catalog, share, 16, track, path)
    for wide in (False, True):
        chosen = _codes(recommend(catalog, _request(catalog, passed, max_credits=30,
                                                     wide_credit_range=wide)))
        assert chosen
        assert [code for code in chosen if not _ready(catalog, code, passed)] == []


@pytest.mark.parametrize("program_id", PROGRAMS)
def test_a_pinned_course_may_be_ahead_but_not_the_internship(program_id):
    catalog = CATALOGS[program_id]
    ahead = _ahead_course(catalog)
    internship = next(c for c in catalog.courses if requires_passed_prerequisites(c))
    response = recommend(catalog, _request(catalog, pinned_course_codes=[ahead.code, internship.code]))
    chosen = {item.code: item for item in response.recommendations}
    assert ahead.code in chosen and internship.code not in chosen
    assert any("Học vượt" in reason for reason in chosen[ahead.code].eligibility_reason)
    assert any(f"Không thể ghim {internship.code}" in warning for warning in response.warnings)
    request = _request(catalog)
    assert explain_selected_bundle(catalog, request, [ahead.code])
    with pytest.raises(ValueError):
        explain_selected_bundle(catalog, request, [internship.code])


def _small_catalog():
    def course(code, **extra):
        return Course(code=code, name=f"Course {code}", credits=3, block="major",
                      prerequisite_status="verified", source_status="verified", **extra)

    elective = {"requirement_type": "elective", "choice_group_ids": ["G"]}
    program = Program(
        program_id="tiny", name="Tiny", total_credits=120, catalog_status="verified",
        source_file="synthetic", source_pages="none",
        choice_groups=[ChoiceGroup(id="G", name="Electives", required_credits=3)])
    return Catalog(program=program, courses=[
        course("B"), course("R"), course("S"),
        course("E1", prerequisites=[["B"]], **elective), course("E2", **elective)])


def test_a_listed_ahead_course_fills_its_group_and_is_never_offered():
    catalog = _small_catalog()
    request = RecommendationRequest(program_id="tiny", max_credits=18)

    def offered(listed):
        return {item.code for item in recommend_alternatives(
            catalog, request, listed, replace_code="R", count=10)}

    assert offered(["R"]) >= {"E2", "S", "B"}
    assert "E1" not in offered(["R"])
    with_ahead = offered(["R", "E1"])
    assert "E2" not in with_ahead and "E1" not in with_ahead
    assert "S" in with_ahead and "B" not in with_ahead  # never together with a listed course


def test_the_wide_range_reaches_thirty_and_is_off_by_default():
    catalog = CATALOGS["khdl_7460108_2022"]
    assert RecommendationRequest(program_id="x").wide_credit_range is False
    track, path = _selection(catalog, 0)
    passed, _ = _student(catalog, 0.0, 16, track, path)
    top = main_term_credit_frame(catalog.program.total_credits)[1]
    usual = recommend(catalog, _request(catalog, passed, max_credits=30))
    wide = recommend(catalog, _request(catalog, passed, max_credits=30, wide_credit_range=True))
    assert usual.target_credits == top < 30 and usual.selected_credits <= top
    assert wide.target_credits == 30 and top < wide.selected_credits <= 30


@pytest.mark.parametrize("program_id", PROGRAMS)
def test_roadmap_with_an_ahead_course_in_the_first_term(program_id):
    catalog = CATALOGS[program_id]
    track, path = _selection(catalog, 1)
    passed, first = _student(catalog, 0.3, 14, track, path)
    ahead = _ahead_course(catalog, frozenset(passed | set(first)))
    first = [*first, ahead.code]
    request = _request(catalog, passed, path_index=1, max_credits=18)
    roadmap = build_roadmap(catalog, request, first_term_codes=first, year=2026, semester=2,
                            later_credits=18, seconds=120.0)
    assert roadmap.status == "complete", (roadmap.reason, roadmap.missing_groups)
    codes = [course.code for term in roadmap.terms for course in term.courses]
    assert len(codes) == len(set(codes)) and not set(codes) & passed
    errors = check_roadmap(catalog, roadmap, passed=passed, in_progress=set(), first_term_codes=first,
                           later_credits=18, track_id=track, path_id=path)
    # The only broken order is the one the student chose.
    assert errors and all(error.startswith(f"term 1: {ahead.code} needs") for error in errors), errors


def _near_the_end(catalog):
    """Only the thesis and about 15 other credits are left."""
    track, path = _selection(catalog, 0)
    by_code = {c.code: c for c in catalog.courses}
    order = _study_order(catalog, track, path)
    thesis = next(code for code in order if is_thesis_course(by_code[code]))
    passed = [code for code in order if code != thesis]
    left = 0
    while left < 15:
        left += by_code[passed.pop()].credits
    return set(passed), thesis


@pytest.mark.parametrize("credits", [10, 15, 24, 30])
@pytest.mark.parametrize("mode", ["keep_terms", "add_term"])
@pytest.mark.parametrize("program_id", PROGRAMS)
def test_a_high_ceiling_never_merges_the_thesis_term(program_id, mode, credits):
    catalog = CATALOGS[program_id]
    by_code = {c.code: c for c in catalog.courses}
    track, path = _selection(catalog, 0)
    passed, thesis = _near_the_end(catalog)
    left = compute_remaining_obligations(catalog, passed, track, path).total_credits
    assert 15 + by_code[thesis].credits <= left <= 30
    request = _request(catalog, passed, max_credits=credits, wide_credit_range=True,
                       required_first=True, solo_thesis=mode)
    first = _codes(recommend(catalog, request, cumulative_gpa4=3.5))
    roadmap = build_roadmap(catalog, request, first_term_codes=first, year=2026, semester=2,
                            later_credits=credits, cumulative_gpa4=3.5, seconds=120.0,
                            max_term_credits=30)
    assert check_roadmap(catalog, roadmap, passed=passed, in_progress=set(), first_term_codes=first,
                         later_credits=credits, track_id=track, path_id=path) == []
    assert roadmap.status == "complete"
    assert all(term.credits <= min(credits, left) for term in roadmap.terms)
    assert len(roadmap.terms) >= 2  # never one term of everything
    with_thesis = [term for term in roadmap.terms if thesis in {c.code for c in term.courses}]
    assert len(with_thesis) == 1 and len(with_thesis[0].courses) <= 2
    assert with_thesis[0] is roadmap.terms[-1]
