"""Sinh viên năm cuối đúng tiến độ phải được gợi ý khóa luận dù không khai hạn tốt nghiệp."""

from app.models import RecommendationRequest
from app.services.recommendation_service import recommend
from tools.rec_eval.adapter import load_catalogs

PASSED = (
    "MAT2400 PHI1006 MAT2501 HUS1011 HIS1001 FLF1107 MAT2505 MAT2502 MAT2403 MAT2323 "
    "MAT3507 MAT3514 MAT1202 PEC1008 MAT3533 MAT3378 PHI1002 POL1001 THL1057 MAT1204 "
    "MAT2034 MAT2407 MAT2503 MAT3148 MAT3379 MAT3557 MAT3500 HIS1056 HUS1021 MAT1209 "
    "MAT3382 "
).split()
TAKING = "MAT3381 MAT3385 MAT3386 MAT3387 MAT3388".split()
THESIS = "MAT4083"


def _plan(**values):
    catalog = load_catalogs()["khdl_7460108_2022"]
    request = RecommendationRequest(
        program_id=catalog.program.program_id,
        selected_graduation_path_id="V.3.1",
        **({
            "passed_course_codes": PASSED,
            "in_progress_course_codes": TAKING,
            "max_credits": 18,
        } | values),
    )
    return [item.code for item in recommend(catalog, request).recommendations]


def test_thesis_is_suggested_when_everything_left_fits_next_term():
    assert THESIS in _plan()


def test_thesis_waits_when_the_rest_needs_more_than_one_term():
    assert THESIS not in _plan(in_progress_course_codes=[])


def test_a_stated_later_deadline_still_defers_the_thesis():
    assert THESIS not in _plan(target_remaining_terms=2)
