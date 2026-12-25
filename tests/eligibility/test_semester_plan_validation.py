"""Bundle validation on synthetic courses: only an internship insists on its prerequisites."""

import pytest

from app.academic_context import AcademicContextError
from app.models import Course
from app.services.course_status_service import (
    course_board,
    course_board_display,
    reviewed_course_board,
    validate_plan_courses,
)
from tests.eligibility.test_course_status import context, curriculum, internship, pending_context  # noqa: F401


def test_valid_bundle_uses_server_credits_and_keeps_selected_courses_unpassed(curriculum):  # noqa: F811
    board = course_board(curriculum, context('A'))
    rows = validate_plan_courses(board, ['B', 'X'], 5)
    assert sum(row['credits'] for row in rows) == 5
    # C usually follows B; as an ordinary course it may be taken ahead of it or with it.
    for codes in (['C'], ['C', 'X'], ['C', 'B']):
        assert [row['code'] for row in validate_plan_courses(board, codes, 20)] == codes
    assert [row['code'] for row in board['courses']['completed']] == ['A']
    # An internship requiring B cannot be planned without it, not even in the same term as B.
    internship(curriculum, 'C')
    strict = course_board(curriculum, context('A'))
    for codes in (['C'], ['C', 'X'], ['C', 'B']):
        with pytest.raises(AcademicContextError, match='course_unavailable'):
            validate_plan_courses(strict, codes, 20)


@pytest.mark.parametrize(('codes', 'budget', 'error'), [
    (['B', 'B'], 20, 'duplicate_course'),
    (['A'], 20, 'course_unavailable'),
    (['D'], 20, 'course_unavailable'),
    (['FOREIGN'], 20, 'course_unavailable'),
    (['B', 'X'], 4, 'budget_exceeded'),
    (['E1', 'E2'], 20, 'group_full'),
])
def test_invalid_bundles_rejected(curriculum, codes, budget, error):  # noqa: F811
    with pytest.raises(AcademicContextError, match=error):
        validate_plan_courses(course_board(curriculum, context('A')), codes, budget)


def test_unverified_catalog_courses_cannot_be_saved_to_a_plan(curriculum):  # noqa: F811
    curriculum.program.catalog_status = 'draft_unverified'
    board = course_board(curriculum, context('A'))

    with pytest.raises(AcademicContextError, match='course_unavailable'):
        validate_plan_courses(board, ['B'], 20)


def test_unverified_course_source_cannot_be_saved_to_a_plan(curriculum):  # noqa: F811
    next(course for course in curriculum.courses if course.code == 'E1').source_status = 'draft_unverified'
    board = course_board(curriculum, context('A'))

    with pytest.raises(AcademicContextError, match='course_unavailable'):
        validate_plan_courses(board, ['E1'], 20)


def test_paused_plan_cannot_be_saved_even_when_empty():
    with pytest.raises(AcademicContextError, match='not_ready'):
        validate_plan_courses({'status': 'partial', 'can_plan': False}, [], 20)


@pytest.mark.parametrize('strict', [False, True], ids=['ordinary', 'internship'])
def test_reviewed_defaults_can_be_saved_without_satisfying_downstream_courses(curriculum, strict):  # noqa: F811
    curriculum.courses.append(Course(
        code='FOLLOWUP', name='Thực tập follow-up' if strict else 'Synthetic follow-up', credits=3, block='major',
        prerequisites=[['E1']], prerequisite_status='verified', source_status='verified',
    ))
    pending = pending_context()
    board = reviewed_course_board(curriculum, pending)
    rows = validate_plan_courses(board, ['E1', 'X'], 5)
    assert [row['code'] for row in rows] == ['E1', 'X']
    assert sum(row['credits'] for row in rows) == 5
    assert [row['code'] for row in board['courses']['completed']] == ['A']
    assert board['progress']['total']['earned_credits'] == 3
    if strict:
        with pytest.raises(AcademicContextError, match='course_unavailable'):
            validate_plan_courses(board, ['E1', 'FOLLOWUP'], 20)
    else:
        assert validate_plan_courses(board, ['E1', 'FOLLOWUP'], 20)
    assert next(row for row in board['courses']['blocked']
                if row['code'] == 'FOLLOWUP')['reasons'][0]['missing_prerequisites'] == [['E1']]
    assert next(row for row in pending['outcomes'] if row['code'] == 'E1')['state'] == 'unresolved'


@pytest.mark.parametrize('gate', ['selection', 'outside', 'program'])
@pytest.mark.parametrize('codes', [[], ['E1', 'X']])
def test_defaults_cannot_be_saved_across_global_planning_gates(curriculum, gate, codes):  # noqa: F811
    if gate == 'program':
        curriculum.program.planning_blockers = ['synthetic-rule-conflict']
    board = reviewed_course_board(
        curriculum, pending_context(outside=gate == 'outside'),
        selection_blockers=['graduation_selection_required'] if gate == 'selection' else None,
    )
    assert {'E1', 'X'} <= {row['code'] for row in board['courses']['eligible']}
    with pytest.raises(AcademicContextError, match='not_ready'):
        validate_plan_courses(board, codes, 20)


def test_khmtt_plan_takes_an_ordinary_course_ahead_but_not_the_internship():
    import json

    from app.config import PROJECT_ROOT
    from app.services.course_status_service import course_board_display
    from database.hus_db.catalog_builder import build_catalogs

    bundle = json.loads((PROJECT_ROOT / 'database/data/hus_source.json').read_text(encoding='utf-8'))
    khmtt = next(c for c in build_catalogs(bundle) if c.program.program_id == 'khmtt_7480113qtd_2022')
    req_minus_three = [
        c.code
        for c in khmtt.courses
        if c.requirement_type == 'required'
        and c.counted_in_total
        and c.code not in {'MAT3374', 'MAT1207', 'MAT3373E'}
    ]
    passed_107 = [
        *req_minus_three,
        'FLF1107',
        'HUS1021',
        'HUS1022',
        'MAT1208',
        'MAT3519',
        'MAT2034',
        'MAT3148',
    ]
    raw_board = course_board(khmtt, context(*passed_107), max_credits=20, selected_graduation_path_id='V.3.1')
    display_board = course_board_display(raw_board)

    # MAT1207 requires MAT3374, which is not finished yet: an ordinary course, so both fit one term.
    for target in (raw_board, display_board):
        saved = validate_plan_courses(target, ['MAT1207', 'MAT3374', 'MAT3373E'], 20)
        assert [row['code'] for row in saved] == ['MAT1207', 'MAT3374', 'MAT3373E']

    # MAT3374 is the internship and needs MAT3507: the same term is not enough.
    without = [code for code in passed_107 if code != 'MAT3507']
    raw_board = course_board(khmtt, context(*without), max_credits=20, selected_graduation_path_id='V.3.1')
    for target in (raw_board, course_board_display(raw_board)):
        for codes in (['MAT3374'], ['MAT3507', 'MAT3374']):
            with pytest.raises(AcademicContextError, match='semester_plan_course_unavailable'):
                validate_plan_courses(target, codes, 20)
        assert validate_plan_courses(target, ['MAT3374'], 20, ['MAT3507'])


def test_follow_up_of_an_in_progress_course_can_be_saved(curriculum):  # noqa: F811
    board = course_board(curriculum, context('A'))  # C requires B
    for target in (board, course_board_display(board)):
        rows = validate_plan_courses(target, ['C', 'E1'], 20, ['B'])
        assert [row['code'] for row in rows] == ['C', 'E1']
        assert rows[0]['assumed_in_progress'] == ['B']
        assert 'assumed_in_progress' not in rows[1]


@pytest.mark.parametrize(('codes', 'in_progress'), [
    (['C'], []),                # prerequisite neither completed nor in progress
    (['C'], ['X']),             # an unrelated course in progress unlocks nothing
    (['C', 'B'], []),           # prerequisite only in the same plan
    (['B', 'C'], ['B']),        # an in-progress course cannot be planned again
    (['C'], ['NOT-A-COURSE']),  # bogus code
])
def test_in_progress_claims_are_checked(curriculum, codes, in_progress):  # noqa: F811
    internship(curriculum, 'C')
    board = course_board(curriculum, context('A'))
    with pytest.raises(AcademicContextError, match='course_unavailable'):
        validate_plan_courses(board, codes, 20, in_progress)


@pytest.mark.parametrize('strict', [False, True], ids=['ordinary', 'internship'])
def test_a_course_in_progress_is_a_fact_even_with_unmet_prerequisites(curriculum, strict):  # noqa: F811
    if strict:
        internship(curriculum, 'C')
    board = course_board(curriculum, context('A'))  # C requires B
    for target in (board, course_board_display(board)):
        assert [row['code'] for row in validate_plan_courses(target, ['E1'], 20, ['C'])] == ['E1']


def test_saved_plan_reports_the_in_progress_courses_it_rests_on():
    from datetime import datetime

    from app.api.academic import SemesterPlanInput
    from app.services.semester_plan_service import serialize

    now = datetime(2026, 12, 1)
    row = {'id': 1, 'account_id': 2, 'created_at': now, 'updated_at': now,
           'courses': [{'code': 'C', 'assumed_in_progress': ['B']}, {'code': 'X'}]}
    assert serialize(row)['in_progress_course_codes'] == ['B']
    body = {'title': 't', 'academic_year_start': 2026, 'semester': 2,
            'course_codes': ['C'], 'expected_basis': 'a' * 64}
    assert SemesterPlanInput(**body).in_progress_course_codes == []
    with pytest.raises(ValueError):
        SemesterPlanInput(**body, in_progress_course_codes=['B'] * 31)
