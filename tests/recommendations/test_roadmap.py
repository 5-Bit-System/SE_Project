"""The multi-term roadmap obeys the curriculum rules (contract section B)."""

from types import SimpleNamespace

import pytest

from app.models import (
    Catalog,
    ChoiceGroup,
    Course,
    GraduationPath,
    GraduationSelection,
    Program,
    RecommendationRequest,
    Track,
    TrackSelection,
)
from tests.recommendations.roadmap_rules import check_roadmap
from tools.evaluate_recommendations import load_hus_catalogs

CATALOGS = load_hus_catalogs()


def _course(
    code, prerequisites=(), *, kind="required", group=None, path=None, counted=True, credits=3
):
    return Course(
        code=code,
        name=f"Course {code}",
        credits=credits,
        block="major",
        requirement_type=kind,
        counted_in_total=counted,
        prerequisites=[list(clause) for clause in prerequisites],
        choice_group_ids=[group] if group else [],
        graduation_path_ids=[path] if path else [],
        prerequisite_status="verified",
        source_status="verified",
    )


def _catalog(*extra):
    """A -> B -> C, one elective of the chosen track, one graduation course.

    K is already passed in every case (see BASE). It lifts the total to 36 so that the
    regulation's main-term maximum (3/16 of the total) is 6 credits, not 2.
    """
    program = Program(
        program_id="tiny",
        name="Tiny",
        total_credits=36,
        catalog_status="verified",
        source_file="synthetic",
        source_pages="none",
        choice_groups=[
            ChoiceGroup(id="g1", name="Group 1", required_credits=3),
            ChoiceGroup(id="g2", name="Group 2", required_credits=3),
        ],
        track_selection=TrackSelection(
            mode="exactly_one_track",
            tracks=[
                Track(id="t1", name="Track 1", choice_group_ids=["g1"]),
                Track(id="t2", name="Track 2", choice_group_ids=["g2"]),
            ],
        ),
        graduation_selection=GraduationSelection(
            mode="exactly_one_path",
            required_credits=3,
            paths=[
                GraduationPath(id="p1", name="Path 1", course_codes=["GRA1"]),
                GraduationPath(id="p2", name="Path 2", course_codes=["GRA2"]),
            ],
        ),
    )
    courses = [
        _course("K", credits=21),
        _course("A"),
        _course("B", [["A"]]),
        _course("C", [["B", "E1"]]),
        _course("E1", kind="elective", group="g1"),
        _course("E2", kind="elective", group="g1"),
        _course("F", kind="elective", group="g2"),
        _course("GRA1", [["C"]], kind="graduation", path="p1"),
        _course("GRA2", [["C"]], kind="graduation", path="p2"),
        *extra,
    ]
    return Catalog(program=program, courses=courses)


# ---- the checker itself, on hand-made roadmaps ----

GOOD = (["A", "E1"], ["B"], ["C"], ["GRA1"])
BASE = {"K"}


def _roadmap(plan, *, status="complete", reason="", terms_at=None, missing=()):
    catalog = _catalog(_course("X", kind="required_excluded", counted=False))
    courses = {c.code: c for c in catalog.courses}
    slots = terms_at or [(2026, 2), (2027, 1), (2027, 2), (2028, 1), (2028, 2), (2029, 1)]
    terms = tuple(
        SimpleNamespace(
            year=year,
            semester=semester,
            courses=tuple(courses[code] for code in codes),
            credits=sum(courses[code].credits for code in codes),
            given=index == 0,
        )
        for index, (codes, (year, semester)) in enumerate(zip(plan, slots))
    )
    return catalog, SimpleNamespace(
        terms=terms,
        status=status,
        reason=reason,
        missing_courses=tuple(courses[code] for code in missing),
        missing_groups=(),
        missing_credits=0,
    )


def _check(plan, *, passed=(), in_progress=(), first=None, later=6, **kwargs):
    catalog, roadmap = _roadmap(plan, **kwargs)
    return check_roadmap(
        catalog,
        roadmap,
        passed=BASE | set(passed),
        in_progress=set(in_progress),
        first_term_codes=list(plan[0]) if first is None else first,
        later_credits=later,
        track_id="t1",
        path_id="p1",
    )


def test_checker_accepts_a_sound_roadmap():
    assert _check(GOOD) == []
    assert _check((["B", "E1"], ["C"], ["GRA1"]), passed=["A"]) == []
    assert _check((["B", "E1"], ["C"], ["GRA1"]), in_progress=["A"]) == []
    assert _check(
        (["A"],), status="partial", reason="term_limit", missing=["B"]
    ) == []


@pytest.mark.parametrize(
    ("plan", "kwargs", "expected"),
    [
        ((["A", "E1"], ["B", "A"], ["C"], ["GRA1"]), {}, "A appears twice"),
        (GOOD, {"passed": ["A"]}, "A was already passed"),
        (GOOD, {"in_progress": ["A"]}, "A is already in progress"),
        ((["A", "E2"], ["C"], ["B"], ["GRA1"]), {}, "C needs one of"),
        ((["E1"], ["A", "B"], ["C"], ["GRA1"]), {}, "B needs one of ['A']"),
        ((["B", "E1"], ["A"], ["C"], ["GRA1"]), {}, "B needs one of ['A']"),
        (GOOD, {"first": ["E1", "A"]}, "term 1 is"),
        ((["A"], ["B", "E1", "E2"], ["C"], ["GRA1"]), {}, "above the cap 6"),
        (GOOD, {"terms_at": [(2026, 2), (2027, 2), (2028, 1), (2028, 2)]}, "expected (2027, 1)"),
        (GOOD, {"terms_at": [(2026, 2), (2026, 3), (2027, 1), (2027, 2)]}, "not a main term"),
        ((["A", "E1"], ["B"], ["C"]), {}, "total credits are reached"),
        ((["A", "E1"], ["E2"], ["C"], ["GRA1"]), {}, "required course B is not taken"),
        ((["A"], ["B"], ["C"], ["GRA1"]), {}, "group g1 has 0 of 3"),
        ((["A", "E1"], ["B"], ["C"], ["E2"]), {}, "path p1 still needs ['GRA1']"),
        ((["A", "E1"], ["B", "F"], ["C"], ["GRA1"]), {}, "F belongs to another track"),
        ((["A", "E1"], ["B"], ["C"], ["GRA1", "GRA2"]), {}, "another graduation path"),
        (GOOD, {"status": "partial", "reason": "term_limit"}, "nothing is missing"),
        ((["A"],), {"status": "partial"}, "reason is empty"),
        (GOOD, {"reason": "term_limit"}, "complete but reason"),
        ((["A"],), {"status": "partial", "reason": "term_limit", "missing": ["A"]},
         "reported missing but is taken"),
    ],
)
def test_checker_catches_each_violation(plan, kwargs, expected):
    errors = _check(plan, **kwargs)
    assert errors
    if expected:
        assert any(expected in error for error in errors), errors


# ---- build_roadmap ----


@pytest.fixture
def service():
    from app.services import recommendation_roadmap

    return recommendation_roadmap


def _build(service, catalog, first, *, passed=(), in_progress=(), later=6,
           track="t1", path="p1", goal="", **extra):
    request = RecommendationRequest(
        program_id=catalog.program.program_id,
        passed_course_codes=sorted(passed),
        in_progress_course_codes=sorted(in_progress),
        selected_track_id=track,
        selected_graduation_path_id=path,
        max_credits=later,
        goal=goal,
    )
    extra.setdefault("seconds", 120.0)
    roadmap = service.build_roadmap(
        catalog, request, first_term_codes=list(first), year=2026, semester=2,
        later_credits=later, **extra,
    )
    errors = check_roadmap(
        catalog, roadmap, passed=set(passed), in_progress=set(in_progress),
        first_term_codes=list(first), later_credits=later, track_id=track, path_id=path,
    )
    return roadmap, errors


@pytest.mark.parametrize(
    ("first", "passed", "in_progress"),
    [(["E1", "A"], [], []), (["C"], ["A", "B"], []), (["E1"], [], ["A"])],
)
def test_synthetic_roadmap_is_complete(service, first, passed, in_progress):
    roadmap, errors = _build(
        service, _catalog(), first, passed=BASE | set(passed), in_progress=in_progress
    )
    assert errors == []
    assert roadmap.status == "complete", roadmap.reason
    assert (roadmap.terms[0].year, roadmap.terms[0].semester) == (2026, 2)


@pytest.mark.parametrize("goal", ["tối đa 3 tín chỉ", "tối đa 1 môn", "không học môn B"])
def test_limits_in_the_goal_are_about_next_term_only(service, goal):
    plain, _ = _build(service, _catalog(), ["A", "E1"], passed=BASE)
    limited, errors = _build(service, _catalog(), ["A", "E1"], passed=BASE, goal=goal)
    assert errors == []
    codes = [[course.code for course in term.courses] for term in limited.terms]
    assert codes == [[course.code for course in term.courses] for term in plain.terms]
    assert limited.status == "complete", limited.reason


def test_stuck_required_course_is_named(service):
    # D needs F, which belongs to the track the student did not choose.
    roadmap, errors = _build(
        service, _catalog(_course("D", [["F"]])), ["A", "E1"], passed=BASE
    )
    assert errors == []
    assert roadmap.status == "partial"
    assert roadmap.reason == "no_course_fits"
    assert "D" in {c.code for c in roadmap.missing_courses}


def test_max_terms_stops_the_roadmap(service):
    roadmap, errors = _build(
        service, _catalog(), ["A", "E1"], passed=BASE, max_terms=2
    )
    assert errors == []
    assert (roadmap.status, roadmap.reason, len(roadmap.terms)) == ("partial", "term_limit", 2)


def test_time_limit_keeps_the_terms_already_built(service):
    ticks = iter(range(0, 10**6, 100))
    roadmap, errors = _build(
        service, _catalog(), ["A", "E1"], passed=BASE, seconds=20.0, clock=lambda: next(ticks)
    )
    assert errors == []
    assert (roadmap.status, roadmap.reason) == ("partial", "time_limit")
    assert [c.code for c in roadmap.terms[0].courses] == ["A", "E1"]


@pytest.mark.parametrize(
    ("first", "passed", "in_progress"),
    [
        ([], [], []),
        (["NOPE"], [], []),
        (["A", "A"], [], []),
        (["A"], ["A"], []),
        (["A"], [], ["A"]),
    ],
)
def test_invalid_first_term_is_rejected(service, first, passed, in_progress):
    with pytest.raises(ValueError):
        _build(service, _catalog(), first, passed=passed, in_progress=in_progress)


def test_next_main_term_skips_summer(service):
    assert service.next_main_term(2026, 1) == (2026, 2)
    assert service.next_main_term(2026, 2) == (2027, 1)


# ---- the real HUS catalogues ----


def _study_order(catalog, track, path):
    """One valid order of everything a student of this track and path has to take."""
    program = catalog.program
    courses = {c.code: c for c in catalog.courses}
    tracks = {t.id: set(t.choice_group_ids) for t in program.track_selection.tracks}
    other_groups = set().union(*tracks.values()) - tracks.get(track, set())
    paths = {p.id: p.course_codes for p in program.graduation_selection.paths}
    needed = {c.code for c in catalog.courses if c.requirement_type == "required"}
    needed |= set(paths[path])
    for group in program.choice_groups:
        if group.id in other_groups:
            continue
        got = sum(courses[c].credits for c in needed if group.id in courses[c].choice_group_ids)
        members = sorted(
            (c for c in catalog.courses
             if group.id in c.choice_group_ids and c.code not in needed
             and c.prerequisite_status == "verified"),
            key=lambda c: (len(c.prerequisites), c.code),
        )
        for course in members:
            if got >= group.required_credits:
                break
            needed.add(course.code)
            got += course.credits
    pending = list(needed)
    while pending:
        for clause in courses[pending.pop()].prerequisites:
            if not needed & set(clause):
                extra = next(c for c in clause if c in courses)
                needed.add(extra)
                pending.append(extra)
    order, done = [], set()
    while needed - done:
        layer = sorted(
            c for c in needed - done
            if all(done & set(clause) for clause in courses[c].prerequisites)
        )
        assert layer, f"no valid order for {sorted(needed - done)}"
        order += layer
        done |= set(layer)
    return order


def _student(catalog, share, credits, track, path):
    """Passed courses (that share of the study order) and a valid next-term list."""
    courses = {c.code: c for c in catalog.courses}
    order = _study_order(catalog, track, path)
    passed = set(order[: int(len(order) * share)])
    first, total = [], 0
    for code in order:
        course = courses[code]
        if (
            code not in passed
            and course.requirement_type != "graduation"
            and all(passed & set(clause) for clause in course.prerequisites)
            and total + course.credits <= credits
        ):
            first.append(code)
            total += course.credits
    return passed, first or [next(c for c in order if c not in passed)]


def _selection(catalog, path_index):
    program = catalog.program
    path = program.graduation_selection.paths[path_index]
    tracks = [t.id for t in program.track_selection.tracks]
    allowed = [t for t in tracks if not path.allowed_track_ids or t in path.allowed_track_ids]
    return (allowed[0] if allowed else None), path.id


@pytest.mark.parametrize("credits", [14, 16, 18])
@pytest.mark.parametrize("share", [0.0, 0.5, 0.85], ids=["new", "half", "near_end"])
@pytest.mark.parametrize("program_id", sorted(CATALOGS))
def test_real_catalogue_roadmap(service, program_id, share, credits):
    catalog = CATALOGS[program_id]
    track, path = _selection(catalog, 1)
    passed, first = _student(catalog, share, credits, track, path)
    roadmap, errors = _build(
        service, catalog, first, passed=passed, later=credits, track=track, path=path
    )
    assert errors == []
    assert roadmap.status == "complete", (
        roadmap.reason,
        [c.code for c in roadmap.missing_courses],
        roadmap.missing_groups,
        roadmap.missing_credits,
    )


@pytest.mark.parametrize("program_id", sorted(CATALOGS))
def test_real_catalogue_thesis_path(service, program_id):
    catalog = CATALOGS[program_id]
    track, path = _selection(catalog, 0)
    passed, first = _student(catalog, 0.5, 16, track, path)
    roadmap, errors = _build(
        service, catalog, first, passed=passed, later=16, track=track, path=path,
        cumulative_gpa4=3.5,
    )
    assert errors == []
    assert roadmap.status == "complete", (
        roadmap.reason, [c.code for c in roadmap.missing_courses], roadmap.missing_groups
    )
