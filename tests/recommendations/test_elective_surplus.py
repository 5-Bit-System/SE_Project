"""Elective selection: no redundant course and no avoidable surplus credits."""

from __future__ import annotations

import random
from itertools import combinations

import pytest

from app.models import Catalog, ChoiceGroup, Course, Program, RecommendationRequest
from app.services import recommendation_service as service
from app.services.recommendation_service import recommend

FIELD = {"A": 3, "B": 3, "C": 2, "D": 2, "E": 3}


def _course(code, credits, groups=("g",), kind="elective", prerequisites=()):
    return Course(
        code=code,
        name=f"Course {code}",
        credits=credits,
        block="major",
        requirement_type=kind,
        choice_group_ids=list(groups),
        prerequisites=[list(clause) for clause in prerequisites],
        prerequisite_status="verified",
        source_status="verified",
    )


def _item(course, utility=0.1, improvement=False, co=()):
    return service._CandidateEval(
        course=course,
        pref_score=0.0,
        need_score=0.0,
        total_score=utility,
        probability=0.0,
        signals=[],
        is_retake=False,
        is_improvement=improvement,
        co_prerequisite_clauses=co,
    )


def _select(items, required, earned=None, *, target, tolerance=2, limit=8, **kwargs):
    utilities = {item.course.code: item.total_score for item in items}
    ranked = sorted(items, key=lambda item: (-item.total_score, item.course.code))
    chosen = service._select_optimal_bundle(
        ranked,
        utilities,
        target_credits=target,
        lower_credits=max(1, target - tolerance),
        upper_credits=target + tolerance,
        max_courses=limit,
        group_earned=earned or {},
        group_required=required,
        **kwargs,
    )
    return sorted(item.course.code for item in chosen)


def _field(utilities=None, codes="ABCDE"):
    utilities = utilities or {}
    return [_item(_course(c, FIELD[c]), utilities.get(c, 0.1)) for c in codes]


def test_b1_exact_fit_wins_over_similar_surplus_pair():
    items = _field({"C": 0.12, "D": 0.12})
    chosen = _select(items, {"g": 5}, target=5)

    assert sum(FIELD[c] for c in chosen) == 5


def test_b1_leaves_group_finishable_when_the_band_has_room_for_more():
    items = _field({"C": 0.12, "D": 0.12}) + [_item(_course("X", 3, groups=()), 0.1)]
    chosen = _select(items, {"g": 5}, target=8, tolerance=0)

    assert "X" in chosen
    assert sum(FIELD[c] for c in chosen if c != "X") == 5


def test_b2_student_with_two_small_courses_may_take_a_large_one():
    items = _field(codes="ABE")
    pools = {"g": {"A": 3, "B": 3, "E": 3}}
    chosen = _select(items, {"g": 5}, {"g": 4}, target=3, group_pools=pools)

    assert len(chosen) == 1


def test_b3_pins_are_respected():
    chosen = _select(_field(), {"g": 5}, target=5, pinned_codes={"C", "D"})

    assert {"C", "D"} <= set(chosen)
    assert len(chosen) == 2 or sum(FIELD[c] for c in chosen) == 7


def test_b4_without_exact_fit_the_smallest_surplus_wins():
    credits = {"A": 3, "B": 3, "C": 4}
    items = [_item(_course(c, n), 0.1) for c, n in credits.items()]
    chosen = _select(items, {"g": 5}, target=7, tolerance=2)

    assert chosen == ["A", "B"]


def test_clear_preference_beats_the_surplus_penalty():
    items = _field({"C": 0.5, "D": 0.5, "A": 0.05, "B": 0.05, "E": 0.05})
    assert _select(items, {"g": 5}, target=5) == ["C", "D"]


@pytest.mark.parametrize(
    "utilities",
    [
        {"C": 0.9, "D": 0.8, "E": 0.7},
        {"E": 0.9, "C": 0.8, "D": 0.7},
        {"C": 0.9, "E": 0.8, "D": 0.7},
    ],
)
def test_no_redundant_elective_whatever_the_order(utilities):
    codes = "CDE"
    chosen = _select(_field(utilities, codes), {"g": 5}, target=7, tolerance=2)

    total = sum(FIELD[c] for c in chosen)
    assert all(total - FIELD[c] < 5 for c in chosen)


def test_course_in_two_groups_is_kept_while_one_group_needs_it():
    items = [
        _item(_course("BOTH", 2, groups=("g", "h")), 0.2),
        _item(_course("G5", 5), 0.9),
    ]
    chosen = _select(items, {"g": 5, "h": 2}, target=7, tolerance=0)

    # g is full without BOTH, but h still needs it.
    assert chosen == ["BOTH", "G5"]


def test_course_in_two_full_groups_is_redundant():
    items = [
        _item(_course("BOTH", 2, groups=("g", "h")), 0.9),
        _item(_course("G5", 5), 0.3),
        _item(_course("H2", 2, groups=("h",)), 0.3),
    ]
    chosen = _select(items, {"g": 5, "h": 2}, target=7, tolerance=2)

    assert not {"BOTH", "G5", "H2"} <= set(chosen)


def test_improvement_retake_and_needed_prerequisite_are_exempt():
    items = _field(codes="AC") + [_item(_course("R", 3), 0.9, improvement=True)]
    assert _select(items, {"g": 5}, target=8, tolerance=0) == ["A", "C", "R"]

    pair = _field(codes="CDE")
    assert _select(pair, {"g": 5}, target=7, tolerance=0) != ["C", "D", "E"]
    needed = _select(pair, {"g": 5}, target=7, tolerance=0, needed_codes={"C", "D"})
    assert needed == ["C", "D", "E"]


def test_needed_prerequisites_follow_mandatory_chains_and_one_or_option():
    courses = [
        _course("P0", 2),
        _course("P1", 2, prerequisites=[["P0"]]),
        _course("ALT2", 2),
        _course("ALT3", 3),
        _course("DONE", 2),
        _course("FREE", 2),
        _course(
            "REQ", 3, groups=(), kind="required",
            prerequisites=[["P1"], ["ALT3", "ALT2"], ["DONE", "FREE"]],
        ),
    ]
    catalog = _catalog(courses, 5)

    assert service._needed_prerequisite_codes(catalog, {"DONE"}, None) == {"P0", "P1", "ALT2"}


def _catalog(courses, required):
    return Catalog(
        program=Program(
            program_id="surplus_demo",
            name="Surplus demo",
            total_credits=60,
            catalog_status="verified",
            source_file="synthetic",
            source_pages="none",
            choice_groups=[ChoiceGroup(id="g", name="Field", required_credits=required)],
        ),
        courses=courses,
    )


@pytest.mark.parametrize("co_enrollment", [True, False])
@pytest.mark.parametrize(
    ("passed", "expected_totals"),
    [([], {5}), (["C", "D"], {3})],
)
def test_recommend_fills_the_group_without_surplus(co_enrollment, passed, expected_totals):
    catalog = _catalog([_course(c, n) for c, n in FIELD.items()], 5)
    response = recommend(
        catalog,
        RecommendationRequest(
            program_id="surplus_demo",
            passed_course_codes=passed,
            max_credits=5,
            credit_tolerance=2,
            allow_co_enrollment=co_enrollment,
            include_narrative=False,
        ),
    )

    assert response.selected_credits in expected_totals


# Brute-force comparison. The oracle below scores subsets on its own.


def _oracle_waste(courses, group, required, earned, chosen):
    total = earned + sum(courses[c][0] for c in chosen if group in courses[c][1])
    rest = [n for c, (n, groups, _) in courses.items() if group in groups and c not in chosen]
    finals = [
        total + sum(extra)
        for size in range(len(rest) + 1)
        for extra in combinations(rest, size)
        if total + sum(extra) >= required
    ]
    return min(finals) - required if finals else 0


def _oracle_key(courses, required, earned, chosen, target, tolerance):
    credits = sum(courses[c][0] for c in chosen)
    for code in chosen:
        groups = courses[code][1]
        if groups and all(
            earned[g] + sum(courses[c][0] for c in chosen if g in courses[c][1])
            - courses[code][0] >= required[g]
            for g in groups
        ):
            return None
    penalty = 0.1 * sum(
        _oracle_waste(courses, g, required[g], earned[g], chosen)
        - _oracle_waste(courses, g, required[g], earned[g], ())
        for g in required
        if any(g in courses[c][1] for c in chosen)
    )
    utility = sum(courses[c][2] + 0.05 for c in chosen) - penalty
    diff = abs(credits - target)
    if diff <= tolerance:
        return (1, round(utility - 0.08 * diff, 6), -diff)
    return (0, -diff, round(utility, 6))


def test_search_matches_brute_force_on_random_instances():
    rng = random.Random(20261223)
    for trial in range(250):
        required = {"g": rng.randint(2, 8), "h": rng.randint(2, 6)}
        earned = {g: rng.choice([0, 0, rng.randint(0, n - 1)]) for g, n in required.items()}
        courses = {}
        for index in range(rng.randint(3, 9)):
            groups = rng.choice([("g",), ("g",), ("h",), ("g", "h"), ()])
            courses[f"C{index}"] = (
                rng.choice([2, 3, 3, 4]),
                groups,
                rng.choice([0.05, 0.1, 0.1, 0.2, 0.6]),
            )
        target = rng.randint(3, 14)
        tolerance = rng.choice([0, 2])
        limit = rng.randint(2, 7)
        best = max(
            (
                key
                for size in range(1, limit + 1)
                for subset in combinations(courses, size)
                if sum(courses[c][0] for c in subset) <= target + tolerance
                and (key := _oracle_key(courses, required, earned, subset, target, tolerance))
            ),
            default=None,
        )
        items = [_item(_course(c, n, groups), u) for c, (n, groups, u) in courses.items()]

        chosen = _select(items, required, earned, target=target, tolerance=tolerance, limit=limit)

        key = (
            _oracle_key(courses, required, earned, chosen, target, tolerance) if chosen else None
        )
        assert key == best, (trial, courses, required, earned, target, tolerance, limit, chosen)
