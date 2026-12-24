"""Gợi ý môn thay thế / bù tín chỉ cho trang một màn hình."""

import pytest

from app.models import (
    Catalog,
    ChoiceGroup,
    Course,
    GraduationPath,
    GraduationSelection,
    Program,
    RecommendationRequest,
    StructuredPreference,
)
from app.recommendation.scoring import fits_direction
from app.services.recommendation_service import recommend, recommend_alternatives
from tools.rec_eval.adapter import load_catalogs


def _course(code, credits=3, prereqs=(), group=None):
    return Course(
        code=code,
        name=f"Môn {code}",
        name_en=f"Course {code}",
        credits=credits,
        block="M",
        requirement_type="elective" if group else "required",
        prerequisites=[list(clause) for clause in prereqs],
        choice_group_ids=[group] if group else [],
        source_status="verified",
        prerequisite_status="verified",
    )


def _catalog(total_credits=120, *, reverse=False):
    courses = [
        _course("A"),
        _course("B", prereqs=[["A"]]),
        _course("C", prereqs=[["B"]]),
        _course("D", prereqs=[["R", "A"]]),
        _course("R"),
        _course("S", 4),
        _course("T", 2),
        _course("X", prereqs=[["R"]]),
        _course("E1", group="G1"),
        _course("E2", group="G1"),
        _course("E3", group="G1"),
    ]
    return Catalog(
        program=Program(
            program_id="alt_demo",
            name="Alternatives",
            total_credits=total_credits,
            catalog_status="verified",
            source_file="synthetic",
            source_pages="1",
            choice_groups=[ChoiceGroup(id="G1", name="Tự chọn một", required_credits=3)],
        ),
        courses=courses[::-1] if reverse else courses,
    )


def _request(passed=("A",), **values):
    values.setdefault("program_id", "alt_demo")
    return RecommendationRequest(passed_course_codes=list(passed), **values)


def _codes(items):
    return [item.code for item in items]


def _offered(course_codes, *, request=None, catalog=None, **target):
    """Mọi môn được phép, lấy từ nhiều lượt để không bị cắt bởi ``count``."""
    catalog = catalog or _catalog()
    request = request or _request()
    found, excluded = [], list(request.excluded_course_codes)
    while True:
        batch = recommend_alternatives(
            catalog,
            request.model_copy(update={"excluded_course_codes": excluded}),
            course_codes,
            count=5,
            **target,
        )
        if not batch:
            return set(found)
        found += _codes(batch)
        excluded += _codes(batch)


def test_swap_returns_closest_credits_first_then_score():
    result = recommend_alternatives(_catalog(), _request(), ["R"], replace_code="R", count=5)
    distances = [abs(item.credits - 3) for item in result]
    assert distances == sorted(distances) and distances[0] == 0
    same = [item for item in result if item.credits == 3]
    assert [(-item.score, item.code) for item in same] == sorted(
        (-item.score, item.code) for item in same
    )
    assert "R" not in _codes(result)
    assert [item.rank for item in result] == list(range(1, len(result) + 1))


def test_full_choice_group_is_not_offered():
    assert not {"E2", "E3"} & _offered(["E1", "R"], replace_code="R")
    assert {"E2", "E3"} <= _offered(["E1", "R"], replace_code="E1")
    assert not {"E1", "E2", "E3"} & _offered(["R"], request=_request(("A", "E1")), replace_code="R")


@pytest.mark.parametrize("co_enroll", [False, True])
def test_course_and_prerequisite_never_share_a_term(co_enroll):
    request = _request(allow_co_enrollment=co_enroll)
    # C cần B: không gợi ý C khi giữ B, và không gợi ý B khi danh sách đang có C.
    assert "C" not in _offered(["B", "R"], request=request, replace_code="R")
    assert "B" not in _offered(["C", "R"], request=request, replace_code="R")
    assert "B" in _offered(["R"], request=request, replace_code="R")
    # Đổi chính C thì B không còn vướng.
    assert "B" in _offered(["C", "R"], request=request, replace_code="C")
    # D cần R hoặc A, A đã đạt nên học cùng R được.
    assert "D" in _offered(["R", "T"], request=request, replace_code="T")


def test_excluded_and_in_progress_courses_are_not_offered():
    request = _request(excluded_course_codes=["S"], in_progress_course_codes=["T"])
    offered = _offered(["R"], request=request, replace_code="R")
    assert offered and not {"S", "T"} & offered


def test_total_credits_stay_under_main_term_maximum():
    catalog = _catalog(total_credits=48)  # trần kỳ chính 9 tín chỉ
    offered = _offered(["R", "E1", "B"], catalog=catalog, replace_code="B")
    assert "T" in offered and "D" in offered
    assert "S" not in offered  # 3 + 3 + 4 = 10
    assert "S" in _offered(["R", "E1", "B"], replace_code="B")


def test_fill_mode_limits_and_orders_by_missing_credits():
    result = recommend_alternatives(_catalog(), _request(), ["R"], fill_credits=2, count=5)
    assert result[0].code == "T"
    assert all(item.credits <= 3 for item in result)
    assert "R" not in _codes(result)
    assert "S" in _offered(["R"], fill_credits=3)


@pytest.mark.parametrize(
    "course_codes, target",
    [
        (["R"], {}),
        (["R"], {"replace_code": "R", "fill_credits": 3}),
        (["R"], {"replace_code": "S"}),
        (["R", "NOPE"], {"replace_code": "R"}),
        (["NOPE"], {"fill_credits": 3}),
    ],
)
def test_invalid_input_is_rejected(course_codes, target):
    with pytest.raises(ValueError):
        recommend_alternatives(_catalog(), _request(), course_codes, **target)


def test_result_is_deterministic_and_ignores_pins_and_limit():
    base = recommend_alternatives(_catalog(), _request(), ["R", "E1"], replace_code="R", count=5)
    for catalog, request in (
        (_catalog(), _request()),
        (_catalog(reverse=True), _request()),
        (_catalog(), _request(pinned_course_codes=["S", "T"], limit=1)),
    ):
        again = recommend_alternatives(
            catalog, request, ["R", "E1"], replace_code="R", count=5
        )
        assert [item.model_dump() for item in again] == [item.model_dump() for item in base]


def test_new_fields_on_candidates_and_recommendations():
    request = _request(in_progress_course_codes=["B"])
    items = {
        item.code: item
        for item in recommend_alternatives(
            _catalog(), request, ["T"], replace_code="T", count=5
        )
    }
    assert [ref.code for ref in items["C"].needs_in_progress] == ["B"]
    assert items["C"].needs_in_progress[0].name_en == "Course B"
    assert items["C"].name_en == "Course C"
    assert items["C"].requirement_type == "required" and items["C"].group_name is None
    assert items["R"].needs_in_progress == []
    # D đã mở nhờ A nên R chỉ mở khóa X.
    assert [ref.code for ref in items["R"].unlocks] == ["X"]

    plan = {item.code: item for item in recommend(_catalog(), request).recommendations}
    elective = next(item for code, item in plan.items() if code.startswith("E"))
    assert elective.requirement_type == "elective" and elective.group_name == "Tự chọn một"
    assert [ref.code for ref in plan["C"].needs_in_progress] == ["B"]


def test_fits_direction_only_speaks_with_data():
    ai = StructuredPreference(interest_topics=["artificial_intelligence"])
    match = _course("M").model_copy(update={"topics": ["artificial_intelligence"]})
    other = _course("O").model_copy(update={"topics": ["statistics"]})
    assert fits_direction(match, ai) is True
    assert fits_direction(other, ai) is False
    assert fits_direction(_course("N"), ai) is None
    assert fits_direction(match, StructuredPreference()) is None
    research = StructuredPreference(orientation="research")
    assert fits_direction(_course("P").model_copy(update={"orientation": "research"}), research) is True
    assert fits_direction(_course("Q"), research) is None


def test_unlocks_ignore_courses_of_other_graduation_paths():
    catalog = _catalog()
    catalog.program.graduation_selection = GraduationSelection(
        mode="exactly_one_path",
        required_credits=3,
        paths=[
            GraduationPath(id="P1", name="Một", course_codes=["S"]),
            GraduationPath(id="P2", name="Hai", course_codes=["X"]),
        ],
    )
    result = recommend_alternatives(
        catalog, _request(selected_graduation_path_id="P1"), ["T"], replace_code="T", count=5
    )
    assert next(item for item in result if item.code == "R").unlocks == []


def test_data_science_sample():
    catalog = load_catalogs()["khdl_7460108_2022"]
    passed = (
        "PHI1006 PEC1008 PHI1002 HUS1011 FLF1107 HUS1021 HUS1023 MAT2505 MAT2400 MAT2501 "
        "MAT2502 MAT2503 MAT2323 MAT3500 MAT3557 MAT1202 MAT3514"
    ).split()
    taking = ["MAT3507", "MAT2403", "HIS1001"]
    request = RecommendationRequest(
        program_id=catalog.program.program_id,
        passed_course_codes=passed,
        in_progress_course_codes=taking,
        selected_graduation_path_id="V.3.1",
    )
    plan = {item.code: item for item in recommend(catalog, request).recommendations}
    assert [ref.code for ref in plan["MAT3378"].needs_in_progress] == ["MAT3507"]
    # MAT3397/MAT3398 cũng cần MAT3533 nhưng thuộc hướng tốt nghiệp khác.
    assert [ref.code for ref in plan["MAT3533"].unlocks] == [
        "MAT1209", "MAT3393", "MAT3399", "MAT3562",
    ]

    swapped = recommend_alternatives(
        catalog, request, list(plan), replace_code="MAT3378", count=5
    )
    assert swapped and all(item.credits == 3 for item in swapped)
    assert not {*passed, *taking, *plan} & set(_codes(swapped))
    by_code = {course.code: course for course in catalog.courses}
    studied = {*passed, *taking}
    for item in swapped:
        assert all(studied & set(clause) for clause in by_code[item.code].prerequisites)
