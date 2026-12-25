"""Regulation 3626/QĐ-ĐHQGHN: passed prerequisites and the main-term credit frame."""

import pytest

from app.api import academic
from app.models import Catalog, Course, Program, RecommendationRequest
from app.services.recommendation_service import (
    explain_selected_bundle,
    main_term_credit_frame,
    recommend,
    recommend_variants,
)
from tools.evaluate_recommendations import VARIANT_WEIGHT_PRESETS

# Total programme credits -> (lowest, highest) credits of one main term.
FRAMES = {127: (11, 23), 129: (11, 24), 132: (11, 24), 135: (12, 25)}


def _course(code: str, credits: int = 3, prerequisites=None, **extra) -> Course:
    return Course(
        code=code, name=f"Học phần {code}", credits=credits, block="required",
        prerequisites=prerequisites or [], prerequisite_status="verified",
        source_status="verified", **extra,
    )


def _catalog(total: int, courses: list[Course]) -> Catalog:
    return Catalog(
        program=Program(
            program_id="reg3626", name="Chương trình giả lập", total_credits=total,
            catalog_status="verified", source_file="synthetic", source_pages="none",
        ),
        courses=courses,
    )


def _wide(total: int = 127, count: int = 30) -> Catalog:
    return _catalog(total, [_course(f"C{index:02d}") for index in range(count)])


def _request(**extra) -> RecommendationRequest:
    return RecommendationRequest(program_id="reg3626", limit=20, **extra)


def _has(warnings, *needles) -> bool:
    return any(all(needle in text for needle in needles) for text in warnings)


def _minimum_warnings(warnings) -> list[str]:
    return [t for t in warnings if "mức tối thiểu" in t or "regulatory minimum" in t]


def test_co_enrollment_is_off_by_default():
    assert RecommendationRequest(program_id="demo").allow_co_enrollment is False
    assert academic.AcademicOperation(program_id="demo").allow_co_enrollment is False


def test_prerequisite_never_shares_the_term_unless_opted_in():
    catalog = _catalog(127, [_course("A"), _course("B", prerequisites=[["A"]])])
    codes = [c.code for c in recommend(
        catalog, _request()
    ).recommendations]
    assert codes == ["A"]
    opted_in = recommend(catalog, _request(allow_co_enrollment=True))
    assert {c.code for c in opted_in.recommendations} == {"A", "B"}


def test_in_progress_prerequisite_still_counts_as_completed():
    catalog = _catalog(127, [_course("A"), _course("B", prerequisites=[["A"]])])
    response = recommend(catalog, _request(in_progress_course_codes=["A"]))
    assert [c.code for c in response.recommendations] == ["B"]


@pytest.mark.parametrize("total", sorted(FRAMES))
def test_frame_per_programme(total):
    assert main_term_credit_frame(total) == FRAMES[total]


@pytest.mark.parametrize("total", sorted(FRAMES))
def test_no_plan_exceeds_the_maximum(total):
    high = FRAMES[total][1]
    response = recommend(_wide(total), _request(max_credits=30, credit_tolerance=5))
    assert response.target_credits == high
    assert response.selected_credits <= high
    assert _has(response.warnings, "mức tối đa", str(high))


def test_tolerance_is_trimmed_without_a_warning():
    # 1-credit courses make any total reachable.
    catalog = _catalog(127, [_course(f"U{index:02d}", credits=1) for index in range(28)]
                       + [_course(f"V{index}", credits=4) for index in range(3)])
    response = recommend(catalog, _request(max_credits=22, credit_tolerance=5))
    assert response.selected_credits <= 23
    assert response.target_credits == 22
    assert not _has(response.warnings, "mức tối đa")


def test_maximum_warning_in_english():
    response = recommend(_wide(), _request(max_credits=30, language="en"))
    assert _has(response.warnings, "maximum", "23")
    assert not _has(response.warnings, "mức tối đa")


def test_note_hard_limit_is_never_exceeded():
    response = recommend(_wide(), _request(goal="tối đa 14 tín chỉ", max_credits=20))
    assert response.selected_credits <= 14


def test_low_request_is_respected_and_warned():
    response = recommend(_wide(), _request(max_credits=6, credit_tolerance=0))
    assert response.selected_credits == 6
    assert _has(response.warnings, "mức tối thiểu", "11", "đồng ý")
    assert not _has(response.warnings, "đủ điều kiện học trong kỳ")


def test_low_warning_in_english():
    response = recommend(_wide(), _request(max_credits=6, language="en"))
    assert _has(response.warnings, "regulatory minimum", "11", "approval")
    assert not _has(response.warnings, "mức tối thiểu")


def test_normal_request_with_few_takeable_courses_names_the_cause():
    courses = [_course("A"), _course("B")]
    courses += [_course(f"N{index}", prerequisites=[["A"]]) for index in range(10)]
    response = recommend(_catalog(127, courses), _request(max_credits=18))
    assert response.selected_credits == 6
    assert _has(response.warnings, "mức tối thiểu", "đồng ý", "đủ điều kiện học trong kỳ")


def test_exclusions_are_not_reported_as_too_few_takeable_courses():
    catalog = _wide(count=6)
    response = recommend(
        catalog, _request(max_credits=18, excluded_course_codes=["C00", "C01", "C02", "C03"])
    )
    assert _minimum_warnings(response.warnings)
    assert not _has(response.warnings, "đủ điều kiện học trong kỳ")


def test_every_variant_below_the_minimum_is_warned():
    variants = recommend_variants(
        _wide(), _request(max_credits=6), {name: _weights() for name in ("a", "b", "c")}
    )
    assert len(variants) == 3
    for response in variants.values():
        assert len(_minimum_warnings(response.warnings)) == 1


def test_variants_at_or_above_the_minimum_are_not_warned():
    variants = recommend_variants(_wide(), _request(max_credits=18), {"a": _weights()})
    assert not _minimum_warnings(variants["a"].warnings)


def _weights():
    from app.models import RankingWeights

    return RankingWeights()


def _nearly_done(remaining: int) -> Catalog:
    return _catalog(127, [
        _course("DONE", credits=127 - remaining),
        *(_course(f"C{index}") for index in range(remaining // 3)),
    ])


def test_final_term_may_exceed_the_maximum_when_it_finishes_the_programme():
    request = _request(max_credits=27, target_remaining_terms=1, passed_course_codes=["DONE"])
    response = recommend(_nearly_done(27), request)
    assert response.selected_credits == 27
    assert not _has(response.warnings, "mức tối đa")
    assert not _minimum_warnings(response.warnings)


def test_claiming_the_final_term_does_not_lift_the_frame_when_too_much_remains():
    request = _request(max_credits=30, target_remaining_terms=1, passed_course_codes=["DONE"])
    response = recommend(_nearly_done(60), request)
    assert response.selected_credits <= 23
    assert _has(response.warnings, "mức tối đa")


@pytest.mark.parametrize("target", [23, 27])
def test_final_term_left_unfinished_by_a_prerequisite_keeps_the_maximum(target):
    # 27 credits remain but C1 needs C0 first, so this term cannot finish the programme.
    catalog = _nearly_done(27)
    catalog.courses[2].prerequisites = [["C0"]]
    request = _request(
        max_credits=target, credit_tolerance=3, target_remaining_terms=1,
        passed_course_codes=["DONE"],
    )
    responses = [recommend(catalog, request), *recommend_variants(
        catalog, request, VARIANT_WEIGHT_PRESETS
    ).values()]
    for response in responses:
        assert "C1" not in {c.code for c in response.recommendations}
        assert response.selected_credits <= 23
        assert response.target_credits <= 23
        assert _has(response.warnings, "mức tối đa") is (target > 23)


def test_low_final_term_that_cannot_finish_is_warned():
    request = _request(max_credits=6, target_remaining_terms=1, passed_course_codes=["DONE"])
    assert _minimum_warnings(recommend(_nearly_done(27), request).warnings)


def test_no_low_warning_when_little_remains():
    # 127-credit programme with 120 earned: 7 credits remain, below the minimum of 11.
    courses = [_course("DONE", credits=120), _course("A"), _course("B")]
    response = recommend(_catalog(127, courses), _request(passed_course_codes=["DONE"]))
    assert response.selected_credits == 6
    assert not _minimum_warnings(response.warnings)


def test_improvement_retake_does_not_count_toward_the_minimum():
    courses = [_course("R", credits=6), _course("A"), _course("B")]
    response = recommend(
        _catalog(127, courses),
        _request(passed_course_codes=["R"], improvement_course_codes=["R"], max_credits=12),
    )
    assert response.selected_credits == 12
    assert _minimum_warnings(response.warnings)


def test_uncounted_course_is_not_recommended():
    courses = [_course("A"), _course("PE", requirement_type="required_excluded", counted_in_total=False)]
    response = recommend(_catalog(127, courses), _request())
    assert [c.code for c in response.recommendations] == ["A"]


def test_explanation_of_a_low_bundle_carries_the_warning():
    explanation = explain_selected_bundle(_wide(), _request(max_credits=18), ["C00"])
    assert _has(explanation.caveats, "mức tối thiểu")
