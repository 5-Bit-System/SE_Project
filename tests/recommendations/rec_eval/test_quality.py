from dataclasses import replace

import pytest

from app.services import recommendation_service
from tools.rec_eval.adapter import curriculum_from_catalog, load_catalogs
from tools.rec_eval.contract import (
    CourseRow,
    Curriculum,
    GradPath,
    Group,
    Plan,
    PlanCourse,
    StudentCase,
)
from tools.rec_eval.quality import (
    _replay_errors,
    _scope,
    best_known_route,
    performance,
    preference_comparison,
    preference_response,
    simulate,
    urgency,
    variant_difference,
)


def _course(
    code: str, credits: int, *prerequisites: tuple[str, ...], group: str | None = None,
) -> CourseRow:
    return CourseRow(
        code, code, credits, "elective" if group else "required", prerequisites,
        (group,) if group else (),
    )


def _curriculum(*rows: CourseRow, total: int = 0, groups: tuple[Group, ...] = ()) -> Curriculum:
    return Curriculum("test", total, rows, groups, (), graduation_credits=0)


def test_minimum_indivisible_quota_and_schedule_replay() -> None:
    curriculum = _curriculum(
        _course("A", 2, group="g"), _course("B", 2, group="g"), _course("C", 3, group="g"),
        total=5, groups=(Group("g", "Electives", 5),),
    )
    result = best_known_route(
        curriculum, None, None, max_per_term=4, time_limit_s=0.01,
    )
    assert result["minimum_credits"] == 5
    assert result["terms"] == result["term_lower_bound"] == 2
    assert result["terms_proven_optimal"]
    assert result["surplus_credits"] == 0
    schedule = [term["courses"] for term in result["schedule"]]
    scope = _scope(curriculum, None, None)
    assert not _replay_errors(scope, schedule, 4)
    assert _replay_errors(scope, [["A", "C"]], 4)
    assert _replay_errors(scope, [["A"], ["A"], ["C"]], 4)


def test_exact_route_accounts_for_or_prerequisites_and_overlapping_groups() -> None:
    curriculum = _curriculum(
        CourseRow("A", "A", 2, "elective", (("Z",),), ("g", "h")),
        CourseRow("B", "B", 3, "elective", (), ("g", "h")),
        _course("Z", 4, group="other"),
        _course("R", 1, ("A", "B")),
        total=3, groups=(Group("g", "G", 2), Group("h", "H", 2)),
    )
    result = best_known_route(
        curriculum, None, None, max_per_term=10, time_limit_s=0.01,
    )
    assert result["minimum_credits"] == 4
    assert result["surplus_credits"] == 1
    assert [term["courses"] for term in result["schedule"]] == [["B"], ["R"]]


def test_chain_bound_and_must_take_now() -> None:
    curriculum = _curriculum(
        _course("A", 1), _course("B", 1, ("A",)), _course("C", 1, ("B",)), _course("D", 1),
        total=4,
    )
    options = dict(max_per_term=10, time_limit_s=0.01)
    strict = best_known_route(curriculum, None, None, **options)
    assert strict["credit_bound"] == 1
    assert strict["mandatory_chain_length"] == strict["term_lower_bound"] == strict["terms"] == 3
    assert strict["terms_proven_optimal"]
    scope = _scope(curriculum, None, None)
    assert _replay_errors(scope, [["A", "B", "C", "D"]], 10)
    assert not _replay_errors(scope, [["A", "D"], ["B"], ["C"]], 10)

    case = StudentCase("chain", curriculum.program_id, None, None)
    plan = Plan("balanced", (PlanCourse("D", "D", 1),), 1)
    result = urgency(curriculum, case, plan, 3)
    assert result["must_take_now"] == result["missed_must_take_now"] == ["A"]
    assert result["takeable_mandatory"]["A"] == {
        "chain_length": 3, "direct_unlocks": 1, "downstream_mandatory": 2,
    }
    assert result["downstream_best_possible"] == 2
    assert result["downstream_capture_share"] == 0
    plan = replace(plan, courses=(PlanCourse("A", "A", 1),))
    assert urgency(curriculum, case, plan, 3)["downstream_capture_share"] == 1


def test_alternative_can_break_a_cycle_and_unsettled_graduation_cannot() -> None:
    a = _course("A", 1, ("B", "C"))
    b = _course("B", 1, ("A",))
    c = _course("C", 2, group="other")
    curriculum = _curriculum(a, b, c)
    options = dict(max_per_term=5, time_limit_s=0.01)
    assert best_known_route(curriculum, None, None, **options)["minimum_credits"] == 4
    assert _replay_errors(_scope(curriculum, None, None), [["A", "B"]], 5)
    graduation = CourseRow("G", "G", 1, "graduation", None)
    curriculum = replace(
        curriculum, courses=(*curriculum.courses, graduation),
        paths=(GradPath("path", ("G",)),), graduation_credits=1,
    )
    result = best_known_route(curriculum, None, "path", **options)
    assert result["minimum_credits"] is None
    assert result["unresolved_courses"] == result["unmet"]["courses"] == ["G"]


def test_variant_difference_including_empty_sets() -> None:
    plans = [
        Plan("a", (), 0), Plan("b", (), 0), Plan("c", (PlanCourse("X", "X", 2),), 2),
    ]
    report = variant_difference(plans)
    assert report["distinct_sets"] == 2
    assert [p["distance"] for p in report["pairwise_jaccard_distance"]] == [0, 1, 1]


def test_real_catalog_and_instrumentation_restoration(monkeypatch: pytest.MonkeyPatch) -> None:
    catalogs = load_catalogs()
    program_id = "khdl_7460108_2022"
    catalog = catalogs[program_id]
    curriculum = curriculum_from_catalog(catalog)
    track, path = curriculum.selections()[0]
    case = StudentCase("smoke", program_id, track, path, goal="Học máy", target_credits=8)
    original = recommendation_service._select_optimal_bundle
    measured = performance(catalogs, [case])
    assert recommendation_service._select_optimal_bundle is original
    assert measured["selector_calls"] == 3
    assert 0 <= measured["p50_ms"] <= measured["p95_ms"] <= measured["max_ms"]
    assert measured["llm_measured"] is False

    result = preference_comparison(catalog, curriculum, [case], samples=5, seed=7)
    assert result["cases"][0]["credit_mismatch"] == 0
    assert result == preference_comparison(catalog, curriculum, [case], samples=5, seed=7)
    rerun = replace(case, case_id="other-goal", goal="Giải tích và đại số")
    assert preference_response(catalog, [case, rerun])["comparisons"] == 2
    simulation = simulate(catalog, curriculum, track, path)
    assert simulation["terms_used"] > 0
    assert all(term["credits"] > 0 for term in simulation["schedule"])

    recommend = recommendation_service.recommend_variants

    def fail_after_warmup(*args, **kwargs):
        if recommendation_service._select_optimal_bundle is not original:
            raise RuntimeError("measured call failed")
        return recommend(*args, **kwargs)

    monkeypatch.setattr(recommendation_service, "recommend_variants", fail_after_warmup)
    with pytest.raises(RuntimeError, match="measured call failed"):
        performance(catalogs, [case])
    assert recommendation_service._select_optimal_bundle is original


@pytest.mark.parametrize("prerequisites", [None, (("MAT2314",), ("MAT3402",))])
def test_simulation_names_course_with_missing_prerequisite_options(
    prerequisites: tuple[tuple[str, ...], ...] | None,
) -> None:
    catalog = load_catalogs()["toan_hoc_7460101_2022"]
    curriculum = curriculum_from_catalog(catalog)
    assert "MAT3402" not in curriculum.by_code
    curriculum = replace(curriculum, courses=tuple(
        replace(row, prerequisites=prerequisites) if row.code == "MAT3423" else row
        for row in curriculum.courses
    ))

    blocked = simulate(catalog, curriculum, "V.2.3", "V.3.3")

    assert blocked["stuck"]
    assert blocked["blocking_courses"] == blocked["named_blocking_courses"] == ["MAT3423"]
    assert blocked["product_named_blocker"] is True
