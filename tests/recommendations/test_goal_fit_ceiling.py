from itertools import combinations, permutations
from random import Random

import pytest

from app.services import recommendation_service
from tools.evaluate_recommendations import MIN_GOAL_FIT_RATIO, run_evaluation
from tools.goal_fit_ceiling import CeilingCourse, best_fit_sums, pooled_maximum


def _best(courses, credits, max_courses=9, earned=None, required=None):
    return best_fit_sums(
        courses,
        credits=credits,
        max_courses=max_courses,
        group_earned=earned or {},
        group_required=required or {},
    )


def test_maximum_is_reported_per_course_count():
    courses = [
        CeilingCourse("A", 3, 0.9),
        CeilingCourse("B", 3, 0.5),
        CeilingCourse("C", 2, 0.4),
        CeilingCourse("D", 4, 0.1),
    ]
    # 6 credits: A+B (1.4) or C+D (0.5), two courses either way.
    assert _best(courses, 6) == {2: pytest.approx(1.4)}
    # 9 credits: only A+D+C (1.4) and B+D+C (1.0) add up.
    assert _best(courses, 9) == {3: pytest.approx(1.4)}
    assert _best(courses, 6, max_courses=1) == {}


def test_required_course_and_group_quota_limit_the_maximum():
    courses = [
        CeilingCourse("REQ", 3, 0.0, required=True),
        CeilingCourse("E1", 3, 0.9, ("g",)),
        CeilingCourse("E2", 3, 0.8, ("g",)),
        CeilingCourse("F", 3, 0.2, ("h",)),
    ]
    # Group g is one course short, so E1 and E2 cannot both be taken.
    best = _best(courses, 9, earned={"g": 3, "h": 0}, required={"g": 6, "h": 6})
    assert best == {3: pytest.approx(1.1)}


def test_pooled_maximum_does_not_maximise_each_student_separately():
    # Student 1 alone would pick the single 0.9 course, student 2 has ten courses at 0.1.
    first = {1: 0.9, 10: 8.0}
    second = {10: 1.0}
    assert pooled_maximum([first, second]) == pytest.approx((8.0 + 1.0) / 20)
    assert pooled_maximum([]) == 0.0
    assert pooled_maximum([{1: 0.0}]) == 0.0


def _brute_force(courses, credits, max_courses, earned, required):
    def legal(bundle):
        for order in permutations(bundle):
            used = dict(earned)
            for course in order:
                if course.groups and all(used[g] >= required[g] for g in course.groups):
                    break
                for g in course.groups:
                    used[g] += course.credits
            else:
                return True
        return False

    best = {}
    for count in range(1, max_courses + 1):
        for bundle in combinations(courses, count):
            if (
                sum(c.credits for c in bundle) == credits
                and {c for c in courses if c.required} <= set(bundle)
                and legal(bundle)
            ):
                fit = sum(c.fit for c in bundle)
                best[count] = max(fit, best.get(count, 0.0))
    return best


@pytest.mark.parametrize("multi_group", [False, True])
def test_maximum_agrees_with_brute_force_on_random_catalogs(multi_group):
    rng = Random(7)
    groups = ("g", "h")
    for _ in range(150):
        courses = []
        for i in range(7):
            size = rng.choice((0, 1, 1, 2)) if multi_group else rng.choice((0, 1, 1))
            courses.append(CeilingCourse(
                f"C{i}", rng.randint(2, 4), rng.randint(0, 10) / 10,
                tuple(rng.sample(groups, size)), i == 0 and rng.random() < 0.3,
            ))
        required = {g: rng.randint(2, 7) for g in groups}
        earned = {g: rng.randint(0, 4) for g in groups}
        credits, max_courses = rng.randint(4, 14), rng.randint(2, 5)
        found = _best(courses, credits, max_courses, earned, required)
        expected = _brute_force(courses, credits, max_courses, earned, required)
        if multi_group:
            # Courses in several groups are unrestricted, so the result is only an upper bound.
            assert all(found[count] >= fit - 1e-9 for count, fit in expected.items())
        else:
            assert found == pytest.approx(expected)


def test_gate_fails_when_the_selection_ignores_preferences(monkeypatch):
    # Only the product's preference score is removed; the evaluator keeps measuring with its own.
    monkeypatch.setattr(recommendation_service, "pref_fit_score", lambda *args, **kwargs: 0.0)
    axis = run_evaluation()["axes"]["preference_personalization"]

    assert axis["metrics"]["goal_fit_unverified_bundles"] == 0
    assert axis["metrics"]["goal_fit_ratio"] < MIN_GOAL_FIT_RATIO
    assert axis["passed"] is False
