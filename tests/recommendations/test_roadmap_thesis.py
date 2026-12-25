"""The thesis term takes at most one other course, or the roadmap says why not."""

import pytest

from app.models import (
    Catalog,
    ChoiceGroup,
    Course,
    GraduationPath,
    GraduationSelection,
    Program,
    RecommendationRequest,
)
from app.recommendation.scoring import is_thesis_course
from app.services import recommendation_roadmap as service
from app.services.recommendation_service import main_term_credit_frame, recommend
from tests.recommendations.roadmap_rules import check_roadmap
from tests.recommendations.test_roadmap import CATALOGS, _selection, _student


def _course(code, credits, **extra):
    extra.setdefault("requirement_type", "required")
    return Course(
        code=code, name=extra.pop("name", f"Course {code}"), credits=credits, block="major",
        prerequisite_status="verified", source_status="verified", **extra,
    )


def _catalog(count, credits=3, earlier=60):
    """K (`earlier` credits, passed), `count` required courses and a 3-credit thesis.

    Totals here put the regulation minimum of a main term at 7 or more credits.
    """
    total = earlier + count * credits + 3
    program = Program(
        program_id="tiny", name="Tiny", total_credits=total, catalog_status="verified",
        source_file="synthetic", source_pages="none",
        graduation_selection=GraduationSelection(
            mode="exactly_one_path", required_credits=3,
            paths=[
                GraduationPath(id="thesis", name="Thesis", course_codes=["TH"]),
                GraduationPath(id="courses", name="Courses", course_codes=["ALT"]),
            ],
        ),
    )
    courses = [
        _course("K", earlier),
        *[_course(f"R{n}", credits) for n in range(1, count + 1)],
        _course("TH", 3, name="Khóa luận tốt nghiệp", requirement_type="graduation",
                graduation_path_ids=["thesis"]),
        _course("ALT", 3, requirement_type="graduation", graduation_path_ids=["courses"]),
    ]
    return Catalog(program=program, courses=courses)


def _request(catalog, passed, later, mode, path="thesis", track=None):
    return RecommendationRequest(
        program_id=catalog.program.program_id, passed_course_codes=sorted(passed),
        selected_track_id=track, selected_graduation_path_id=path, max_credits=later,
        credit_tolerance=0, limit=20, solo_thesis=mode,
    )


def _build(catalog, first, later, mode, *, passed=("K",), path="thesis", track=None, **extra):
    extra.setdefault("seconds", 120.0)
    roadmap = service.build_roadmap(
        catalog, _request(catalog, passed, later, mode, path, track),
        first_term_codes=list(first), year=2026, semester=2, later_credits=later, **extra,
    )
    assert check_roadmap(
        catalog, roadmap, passed=set(passed), in_progress=set(), first_term_codes=list(first),
        later_credits=later, track_id=track, path_id=path,
    ) == []
    return roadmap


def _terms(roadmap):
    return [term.credits for term in roadmap.terms]


def _thesis(roadmap):
    return (roadmap.thesis.companions, roadmap.thesis.reason, roadmap.thesis.suggested_credits)


def test_without_the_flag_nothing_changes():
    roadmap = _build(_catalog(3), ["R1"], 9, None)
    assert _terms(roadmap) == [3, 9]
    assert roadmap.thesis is None


def test_add_term_spreads_the_courses_evenly():
    catalog = _catalog(6, credits=4)
    assert _terms(_build(catalog, ["R1"], 12, None)) == [4, 12, 11]
    roadmap = _build(catalog, ["R1"], 12, "add_term")
    assert _terms(roadmap) == [4, 8, 8, 7]
    assert _thesis(roadmap) == (1, "", None)


@pytest.mark.parametrize("mode", ["keep_terms", "add_term"])
def test_one_leftover_course_shares_the_thesis_term(mode):
    roadmap = _build(_catalog(5, credits=4), ["R1"], 12, mode)
    assert _terms(roadmap) == [4, 12, 7]
    assert _thesis(roadmap) == (1, "", None)


def test_add_term_never_creates_a_short_term():
    # The minimum is 8, so the 6 credits left after next term cannot make a term of their own.
    roadmap = _build(_catalog(3, earlier=84), ["R1"], 9, "add_term")
    assert _terms(roadmap) == [3, 9]
    assert _thesis(roadmap) == (2, "small_term", None)


def test_keep_terms_suggests_the_number_that_works():
    catalog = _catalog(6)
    roadmap = _build(catalog, ["R1"], 9, "keep_terms", max_term_credits=15)
    assert _terms(roadmap) == [3, 9, 9]
    assert (roadmap.thesis.companions, roadmap.thesis.reason) == (2, "keep_terms")
    number = roadmap.thesis.suggested_credits
    assert number and number > 9

    request = _request(catalog, ["K"], number, "keep_terms")
    first = [item.code for item in recommend(catalog, request).recommendations]
    rebuilt = _build(catalog, first, number, "keep_terms")
    assert len(rebuilt.terms) <= len(roadmap.terms)
    assert rebuilt.thesis.companions <= 1


@pytest.mark.parametrize("highest", [None, 9])
def test_no_suggestion_above_the_highest_number(highest):
    roadmap = _build(_catalog(6), ["R1"], 9, "keep_terms", max_term_credits=highest)
    assert _thesis(roadmap) == (2, "keep_terms", None)


def test_thesis_in_the_students_own_list_is_only_reported():
    roadmap = _build(_catalog(2), ["R1", "R2", "TH"], 9, "add_term")
    assert len(roadmap.terms) == 1
    assert _thesis(roadmap) == (2, "", None)


def test_other_graduation_option_has_no_thesis():
    roadmap = _build(_catalog(3), ["R1"], 9, "add_term", path="courses")
    assert roadmap.thesis is None


def test_time_limit_keeps_the_plain_plan():
    ticks = iter(range(0, 10**6, 8))
    roadmap = _build(
        _catalog(6), ["R1"], 9, "keep_terms", max_term_credits=15,
        seconds=20.0, clock=lambda: next(ticks),
    )
    assert roadmap.status == "complete"
    assert _thesis(roadmap) == (2, "keep_terms", None)


@pytest.mark.parametrize("credits", [16, 18])
@pytest.mark.parametrize("share", [0.0, 0.5, 0.7, 0.85])
def test_real_curriculum(share, credits):
    catalog = CATALOGS["khdl_7460108_2022"]
    track, path = _selection(catalog, 0)
    thesis = next(c for c in catalog.courses if is_thesis_course(c))
    passed, first = _student(catalog, share, credits, track, path)
    passed -= {thesis.code}
    common = {"passed": passed, "path": path, "track": track, "cumulative_gpa4": 3.5}
    minimum = main_term_credit_frame(catalog.program.total_credits)[0]

    plain = _build(catalog, first, credits, None, **common)
    keep = _build(catalog, first, credits, "keep_terms", max_term_credits=23, **common)
    add = _build(catalog, first, credits, "add_term", **common)

    assert plain.status == keep.status == add.status == "complete"
    assert len(keep.terms) <= len(plain.terms)
    for roadmap in (keep, add):
        assert thesis in roadmap.terms[-1].courses
        assert roadmap.thesis.companions == len(roadmap.terms[-1].courses) - 1
        assert bool(roadmap.thesis.reason) == (roadmap.thesis.companions > 1)
    if add.thesis.companions <= 1:
        assert all(term.credits >= minimum for term in add.terms[1:-1])

    number = keep.thesis.suggested_credits
    if number:
        request = _request(catalog, passed, number, "keep_terms", path, track)
        again = [i.code for i in recommend(catalog, request, cumulative_gpa4=3.5).recommendations]
        rebuilt = _build(catalog, again, number, "keep_terms", **common)
        assert len(rebuilt.terms) <= len(keep.terms)
        assert rebuilt.thesis.companions <= 1


def _chain_catalog():
    """Four 2-credit required courses and two 2-credit electives, the second needing the first."""
    program = Program(
        program_id="chain", name="Chain", total_credits=74, catalog_status="verified",
        source_file="synthetic", source_pages="none",
        choice_groups=[ChoiceGroup(id="E", name="Electives", required_credits=4)],
    )
    elective = {"requirement_type": "elective", "choice_group_ids": ["E"]}
    courses = [
        _course("K", 60),
        *[_course(f"R{n}", 2) for n in range(0, 5)],
        _course("E1", 2, **elective),
        _course("E2", 2, prerequisites=[["E1"]], **elective),
    ]
    return Catalog(program=program, courses=courses)


def test_required_courses_first_never_adds_a_term():
    catalog = _chain_catalog()

    def terms(required_first):
        request = _request(catalog, ["K"], 6, None, path=None).model_copy(
            update={"required_first": required_first}
        )
        return service.build_roadmap(
            catalog, request, first_term_codes=["R0"], year=2026, semester=2,
            later_credits=6, seconds=120.0,
        ).terms

    assert len(terms(True)) == len(terms(False))


@pytest.mark.parametrize("mode, count, earlier, first, expected", [
    # Everything is done next term, so moving a course out would add a term.
    ("keep_terms", 2, 60, ["R1", "R2", "TH"], (2, "keep_terms", None)),
    # The minimum is 8 and the other courses of the list are 6 credits.
    ("keep_terms", 3, 84, ["R1", "R2", "TH"], (2, "small_term", None)),
    ("add_term", 3, 84, ["R1", "R2", "TH"], (2, "small_term", None)),
    # The other courses could fill a term: the list is the student's own, no reason is claimed.
    ("add_term", 2, 60, ["R1", "R2", "TH"], (2, "", None)),
    ("keep_terms", 3, 60, ["R1", "R2", "TH"], (2, "", None)),
])
def test_reason_when_the_thesis_is_in_the_next_term_list(mode, count, earlier, first, expected):
    roadmap = _build(_catalog(count, earlier=earlier), first, 9, mode, max_term_credits=15)
    assert _thesis(roadmap) == expected
