"""Chat flags: required courses first, and a thesis term with at most one companion."""

import random
from itertools import combinations

from app.models import Course, RecommendationRequest
from app.recommendation.scoring import is_thesis_course
from app.services.recommendation_service import (
    _CandidateEval,
    _select_optimal_bundle,
    main_term_credit_frame,
    recommend,
)
from tools.rec_eval.adapter import load_catalogs


def _pool(seed):
    rng = random.Random(seed)
    evals, utilities = [], {}
    for index in range(11):
        code = f"C{index}"
        course = Course(
            code=code,
            name=code,
            block="M",
            credits=rng.choice([2, 3, 3, 4, 5]),
            requirement_type=rng.choice(["required", "elective"]),
        )
        clauses = ()
        if index > 2 and rng.random() < 0.25:
            clauses = ((f"C{rng.randrange(index)}",),)
        utilities[code] = round(rng.uniform(0.2, 1.0), 4)
        evals.append(
            _CandidateEval(
                course, 0, 0, utilities[code], 0, [], False, co_prerequisite_clauses=clauses
            )
        )
    return rng, evals, utilities


def _brute_force(evals, utilities, target, lower, upper, max_courses, required_first):
    bundles = []
    for size in range(1, max_courses + 1):
        for chosen in combinations(evals, size):
            codes = {item.course.code for item in chosen}
            total = sum(item.course.credits for item in chosen)
            if total <= upper and all(
                codes.intersection(clause)
                for item in chosen
                for clause in item.co_prerequisite_clauses
            ):
                bundles.append((total, chosen))
    if required_first:
        reachable = max((total for total, _ in bundles if total <= target), default=0)
        if reachable:
            lower = max(1, reachable - 2)

    def key(entry):
        total, chosen = entry
        required = sum(
            i.course.credits for i in chosen if i.course.requirement_type == "required"
        )
        util = sum(utilities[i.course.code] + 0.05 for i in chosen)
        diff = abs(total - target)
        return (
            required if required_first else 0,
            round(util - 0.08 * diff, 6),
            -diff,
            total <= target,
            round(util, 6),
        )

    inside = [entry for entry in bundles if entry[0] >= lower]
    return key(max(inside, key=key)) if inside else None, key


def test_search_matches_brute_force_with_and_without_required_first():
    compared = 0
    for seed in range(150):
        rng, evals, utilities = _pool(seed)
        target = rng.randint(8, 18)
        tolerance = rng.choice([0, 2])
        max_courses = rng.choice([4, 6])
        for required_first in (False, True):
            chosen = _select_optimal_bundle(
                evals,
                utilities,
                target_credits=target,
                lower_credits=target - tolerance,
                upper_credits=target + tolerance,
                max_courses=max_courses,
                group_earned={},
                group_required={},
                required_first=required_first,
            )
            best, key = _brute_force(
                evals,
                utilities,
                target,
                target - tolerance,
                target + tolerance,
                max_courses,
                required_first,
            )
            if best is None:
                continue
            total = sum(item.course.credits for item in chosen)
            assert total <= target + tolerance
            assert key((total, chosen)) == best, (seed, required_first)
            compared += 1
    assert compared > 250


def test_one_large_required_course_beats_two_small_electives():
    specs = {"R": (4, "required", 0.5), "A": (2, "elective", 0.6), "B": (2, "elective", 0.6)}
    evals = [
        _CandidateEval(
            Course(
                code=code, name=code, block="M", credits=credits, requirement_type=kind
            ),
            0,
            0,
            score,
            0,
            [],
            False,
        )
        for code, (credits, kind, score) in specs.items()
    ]
    utilities = {code: score for code, (_, _, score) in specs.items()}

    def pick(required_first):
        chosen = _select_optimal_bundle(
            evals,
            utilities,
            target_credits=4,
            lower_credits=4,
            upper_credits=4,
            max_courses=5,
            group_earned={},
            group_required={},
            required_first=required_first,
        )
        return {item.course.code for item in chosen}

    assert pick(False) == {"A", "B"}
    assert pick(True) == {"R"}


# Year-four student: everything left, thesis included, fits one term of 24 credits.
PASSED = (
    "MAT2400 PHI1006 MAT2501 HUS1011 HIS1001 FLF1107 MAT2505 MAT2502 MAT2403 MAT2323 "
    "MAT3507 MAT3514 MAT1202 PEC1008 MAT3533 MAT3378 PHI1002 POL1001 THL1057 MAT1204 "
    "MAT2034 MAT2407 MAT2503 MAT3148 MAT3379 MAT3557 MAT3500 HIS1056 HUS1021 MAT1209 "
    "MAT3382 MAT3381 MAT3385 MAT3386 MAT3387 MAT3388"
).split()


def _recommend(passed, **values):
    catalog = load_catalogs()["khdl_7460108_2022"]
    request = RecommendationRequest(
        program_id=catalog.program.program_id,
        selected_graduation_path_id="V.3.1",
        passed_course_codes=passed,
        **({"max_credits": 24} | values),
    )
    response = recommend(catalog, request)
    by_code = {course.code: course for course in catalog.courses}
    courses = [by_code[item.code] for item in response.recommendations]
    return catalog, courses, response


def test_add_term_keeps_the_thesis_for_its_own_term():
    catalog, today, _ = _recommend(PASSED)
    others = [course for course in today if not is_thesis_course(course)]
    assert len(others) >= 2 and len(others) < len(today)
    assert sum(c.credits for c in others) >= main_term_credit_frame(catalog.program.total_credits)[0]

    # Everything left fits 24 credits, and the thesis still keeps a term of its own.
    _, same, _ = _recommend(PASSED, solo_thesis="keep_terms")
    assert not any(is_thesis_course(course) for course in same)
    assert {c.code for c in others} <= {c.code for c in same}
    # With a one-term deadline, or a thesis the student pins, it stays.
    for extra in ({"target_remaining_terms": 1},
                  {"pinned_course_codes": [c.code for c in today if is_thesis_course(c)]}):
        _, kept, _ = _recommend(PASSED, solo_thesis="keep_terms", **extra)
        assert any(is_thesis_course(course) for course in kept)

    _, held, response = _recommend(PASSED, solo_thesis="add_term")
    assert not any(is_thesis_course(course) for course in held)
    assert {c.code for c in others} <= {c.code for c in held}
    assert any("Khóa luận nên học một mình" in warning for warning in response.warnings)

    # The next term holds the thesis.
    _, last, _ = _recommend(PASSED + [c.code for c in held], solo_thesis="add_term")
    assert any(is_thesis_course(course) for course in last)


def test_add_term_keeps_small_leftovers_with_the_thesis():
    _, today, _ = _recommend(PASSED)
    others = [course.code for course in today if not is_thesis_course(course)]
    # Leave a single other course: it stays with the thesis.
    _, chosen, _ = _recommend(PASSED + others[1:], solo_thesis="add_term")
    assert any(is_thesis_course(course) for course in chosen)
    assert others[0] in {course.code for course in chosen}
