"""Only internships insist on their prerequisites, on all four real catalogues."""

import pytest

from app.prerequisite_policy import may_study_ahead, requires_passed_prerequisites
from app.services.course_status_service import course_board, course_board_display
from tests.eligibility.test_course_status import context
from tools.rec_eval.adapter import load_catalogs

CATALOGS = load_catalogs()


def _board(catalog, *passed):
    return course_board(catalog, context(*passed), max_credits=20)


@pytest.mark.parametrize("program_id", sorted(CATALOGS))
def test_each_catalogue_has_one_strict_course_and_it_is_the_internship(program_id):
    assert len(CATALOGS) == 4
    strict = [c for c in CATALOGS[program_id].courses if requires_passed_prerequisites(c)]
    assert len(strict) == 1
    assert strict[0].name.startswith("Thực tập") and strict[0].prerequisites


@pytest.mark.parametrize("program_id", sorted(CATALOGS))
def test_board_of_a_new_student(program_id):
    catalog = CATALOGS[program_id]
    by_code = {c.code: c for c in catalog.courses}
    internship = next(c for c in catalog.courses if requires_passed_prerequisites(c))
    board = _board(catalog)
    view = course_board_display(board)
    for target in (board, view, course_board_display(view)):
        assert internship.code not in {row["code"] for row in target["courses"]["eligible"]}
        assert internship.code in {row["code"] for row in target["courses"]["blocked"]}
    ahead = {row["code"]: row for row in view["courses"]["eligible"]
             if row.get("eligibility_basis") == "study_ahead"}
    assert ahead
    for code, row in ahead.items():
        assert row["suggested"] is False and row["planning_eligible"] is False
        assert row["prerequisite_clauses"] and by_code[code].prerequisites
    assert not ahead.keys() & set(view["plan"]["course_codes"])
    # Whatever only lacks prerequisites is now offered; the rest stays blocked for its own reason.
    for row in view["courses"]["blocked"]:
        if row["code"] != internship.code:
            assert any(r["kind"] != "missing_prerequisites" for r in row["reasons"]), row["code"]


@pytest.mark.parametrize("blocker", ["unknown", "conflict", "source_conflict", "group_full", "track"])
def test_another_reason_still_blocks_a_course(blocker):
    catalog = CATALOGS["khdl_7460108_2022"].model_copy(deep=True)
    by_code = {c.code: c for c in catalog.courses}
    passed, track_id = [], None
    program = catalog.program
    if blocker == "group_full":
        group, course = next(
            (g, c) for g in program.choice_groups for c in catalog.courses
            if g.required_credits and c.prerequisites and c.choice_group_ids == [g.id])
        total = 0
        for other in catalog.courses:
            if group.id in other.choice_group_ids and other.code != course.code:
                passed.append(other.code)
                total += other.credits
                if total >= group.required_credits:
                    break
    elif blocker == "track":
        program = CATALOGS["toan_hoc_7460101_2022"].program
        catalog = CATALOGS["toan_hoc_7460101_2022"]
        by_code = {c.code: c for c in catalog.courses}
        tracks = program.track_selection.tracks
        track_id = tracks[0].id
        others = set().union(*(set(t.choice_group_ids) for t in tracks[1:])) - set(tracks[0].choice_group_ids)
        course = next(c for c in catalog.courses
                      if c.prerequisites and c.choice_group_ids and set(c.choice_group_ids) <= others)
    else:
        course = next(c for c in catalog.courses
                      if c.prerequisites and not requires_passed_prerequisites(c))
        by_code[course.code].prerequisite_status = blocker
    board = course_board(catalog, context(*passed), selected_track_id=track_id)
    view = course_board_display(board)
    row = next(row for row in view["courses"]["blocked"] if row["code"] == course.code)
    reasons = next(r for r in board["courses"]["blocked"] if r["code"] == course.code)["reasons"]
    assert any(r["kind"] != "missing_prerequisites" for r in row["reasons"]), reasons


def test_no_reason_is_not_a_reason_to_study_ahead():
    course = CATALOGS["khdl_7460108_2022"].courses[0]
    assert may_study_ahead(course, []) is False
