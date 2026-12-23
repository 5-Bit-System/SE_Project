"""Unit and integration tests for remaining curriculum credit obligations."""

from __future__ import annotations

from dataclasses import FrozenInstanceError, is_dataclass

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
from app.progress import calculate_progress
from app.recommendation.obligations import (
    RemainingObligations,
    compute_remaining_obligations,
    min_reachable,
)
from app.recommendation.scoring import TranscriptContext, compute_transcript_context
from app.services.recommendation_service import recommend


def _course(
    code: str,
    credits: int = 3,
    *,
    name: str | None = None,
    block: str = "major",
    requirement_type: str = "required",
    counted_in_total: bool = True,
    choice_group_ids: list[str] | None = None,
    graduation_path_ids: list[str] | None = None,
    prerequisites: list[list[str]] | None = None,
) -> Course:
    return Course(
        code=code,
        name=name or f"Học phần {code}",
        credits=credits,
        block=block,
        requirement_type=requirement_type,
        counted_in_total=counted_in_total,
        choice_group_ids=choice_group_ids or [],
        graduation_path_ids=graduation_path_ids or [],
        prerequisites=prerequisites or [],
        prerequisite_status="verified",
        source_status="verified",
    )


def _catalog(
    program_id: str,
    total_credits: int,
    courses: list[Course],
    *,
    choice_groups: list[ChoiceGroup] | None = None,
    track_selection: TrackSelection | None = None,
    graduation_selection: GraduationSelection | None = None,
    excluded_from_total: list[str] | None = None,
) -> Catalog:
    program_kwargs: dict[str, object] = {
        "program_id": program_id,
        "name": f"Chương trình {program_id}",
        "total_credits": total_credits,
        "catalog_status": "verified",
        "source_file": "synthetic",
        "source_pages": "none",
        "choice_groups": choice_groups or [],
        "track_selection": track_selection or TrackSelection(),
        "graduation_selection": graduation_selection or GraduationSelection(),
    }
    if excluded_from_total is not None:
        program_kwargs["excluded_from_total"] = excluded_from_total
    return Catalog(program=Program(**program_kwargs), courses=courses)


@pytest.mark.parametrize(
    ("pool", "shortfall", "expected"),
    [
        ([], 0, 0),
        ([], -2, 0),
        ([3, 4], 0, 0),
        ([2, 3], -5, 0),
        ([3], 3, 3),
        ([2, 3, 4], 5, 5),
        ([2, 3, 4], 9, 9),
        ([3, 3, 4], 6, 6),
        ([3], 1, 3),
        ([3, 3], 4, 6),
        ([2, 5], 4, 5),
        ([4, 5, 6], 7, 9),
        ([3, 4], 5, 7),
        ([2, 3], 6, None),
        ([3], 4, None),
        ([], 1, None),
        ([], 4, None),
    ],
)
def test_min_reachable_cases(
    pool: list[int],
    shortfall: int,
    expected: int | None,
) -> None:
    assert min_reachable(pool, shortfall) == expected


def test_min_reachable_accepts_generator() -> None:
    assert min_reachable((c for c in (2, 3, 4)), 5) == 5


def test_remaining_obligations_dataclass_and_context_defaults() -> None:
    catalog = _catalog("dc_demo", 6, [_course("A", 3), _course("B", 3)])
    obligations = compute_remaining_obligations(catalog, {"A"})
    assert isinstance(obligations, RemainingObligations)
    assert is_dataclass(obligations)
    with pytest.raises(FrozenInstanceError):
        obligations.total_credits = 99  # type: ignore[misc]

    progress = calculate_progress(catalog, {"A"})
    ctx = TranscriptContext(progress=progress)
    assert ctx.infeasible_group_ids == ()


@pytest.mark.usefixtures("toy_catalog_without_credit_frame")
def test_a1_surplus_elsewhere_does_not_hide_group_shortfalls() -> None:
    catalog = _catalog(
        "a1_demo",
        18,
        [
            _course("REQ1", 3, requirement_type="required"),
            _course("REQ2", 3, requirement_type="required"),
            _course("SUR1", 3, requirement_type="elective", choice_group_ids=["g_done"]),
            _course("SUR2", 3, requirement_type="elective", choice_group_ids=["g_done"]),
            _course("G1A", 2, requirement_type="elective", choice_group_ids=["g1"]),
            _course("G1B", 2, requirement_type="elective", choice_group_ids=["g1"]),
            _course("G2A", 3, requirement_type="elective", choice_group_ids=["g2"]),
            _course("G2B", 3, requirement_type="elective", choice_group_ids=["g2"]),
            _course("G3A", 3, requirement_type="elective", choice_group_ids=["g3"]),
            _course("G3B", 3, requirement_type="elective", choice_group_ids=["g3"]),
        ],
        choice_groups=[
            ChoiceGroup(id="g_done", name="Nhóm đã dư", required_credits=4),
            ChoiceGroup(id="g1", name="Nhóm tự chọn 1", required_credits=2),
            ChoiceGroup(id="g2", name="Nhóm tự chọn 2", required_credits=3),
            ChoiceGroup(id="g3", name="Nhóm tự chọn 3", required_credits=3),
        ],
    )
    passed = {"REQ1", "REQ2", "SUR1", "SUR2"}

    obligations = compute_remaining_obligations(catalog, passed)
    assert obligations.total_credits == 8
    assert obligations.required_credits == 0
    assert obligations.group_credits == {"g1": 2, "g2": 3, "g3": 3}
    assert obligations.graduation_credits == 0
    assert obligations.infeasible_group_ids == ()

    ctx = compute_transcript_context(catalog, passed)
    assert ctx.progress.total.remaining_credits == 6
    assert ctx.remaining_total_credits == 8
    assert ctx.infeasible_group_ids == ()

    res = recommend(
        catalog,
        RecommendationRequest(
            program_id="a1_demo",
            passed_course_codes=sorted(passed),
            max_credits=20,
            credit_tolerance=2,
        ),
    )
    assert res.target_credits == 8
    assert res.selected_credits == 8
    assert sum(item.credits for item in res.recommendations) == 8

    course_by_code = {c.code: c for c in catalog.courses}
    for gid, needed in (("g1", 2), ("g2", 3), ("g3", 3)):
        filled = sum(
            item.credits
            for item in res.recommendations
            if gid in course_by_code[item.code].choice_group_ids
        )
        assert filled >= needed


@pytest.mark.usefixtures("toy_catalog_without_credit_frame")
def test_a2_total_short_zero_but_group_short_three() -> None:
    catalog = _catalog(
        "a2_demo",
        9,
        [
            _course("REQ1", 3, requirement_type="required"),
            _course("DONE1", 3, requirement_type="elective", choice_group_ids=["g_done"]),
            _course("DONE2", 3, requirement_type="elective", choice_group_ids=["g_done"]),
            _course("NEED3", 3, requirement_type="elective", choice_group_ids=["g_need"]),
        ],
        choice_groups=[
            ChoiceGroup(id="g_done", name="Nhóm đã đủ", required_credits=3),
            ChoiceGroup(id="g_need", name="Nhóm còn thiếu", required_credits=3),
        ],
    )
    passed = {"REQ1", "DONE1", "DONE2"}

    obligations = compute_remaining_obligations(catalog, passed)
    assert obligations.total_credits == 3
    assert obligations.required_credits == 0
    assert obligations.group_credits == {"g_need": 3}
    assert obligations.infeasible_group_ids == ()

    ctx = compute_transcript_context(catalog, passed)
    assert ctx.progress.total.remaining_credits == 0
    assert ctx.remaining_total_credits == 3

    res = recommend(
        catalog,
        RecommendationRequest(
            program_id="a2_demo",
            passed_course_codes=sorted(passed),
            max_credits=18,
            credit_tolerance=2,
        ),
    )
    assert res.selected_credits == 3
    assert [item.code for item in res.recommendations] == ["NEED3"]
    assert not any(w.startswith("Đã đủ tín chỉ") for w in res.warnings)


@pytest.mark.usefixtures("toy_catalog_without_credit_frame")
def test_a3_group_short_one_only_three_credit_course_left() -> None:
    catalog = _catalog(
        "a3_demo",
        6,
        [
            _course("REQ1", 3, requirement_type="required"),
            _course("G_PART", 2, requirement_type="elective", choice_group_ids=["g_short"]),
            _course("G_ONLY3", 3, requirement_type="elective", choice_group_ids=["g_short"]),
        ],
        choice_groups=[ChoiceGroup(id="g_short", name="Nhóm thiếu 1 TC", required_credits=3)],
    )
    passed = {"REQ1", "G_PART"}

    obligations = compute_remaining_obligations(catalog, passed)
    assert obligations.total_credits == 3
    assert obligations.required_credits == 0
    assert obligations.group_credits == {"g_short": 3}
    assert obligations.infeasible_group_ids == ()

    ctx = compute_transcript_context(catalog, passed)
    assert ctx.remaining_total_credits == 3

    res = recommend(
        catalog,
        RecommendationRequest(
            program_id="a3_demo",
            passed_course_codes=sorted(passed),
            max_credits=18,
            credit_tolerance=2,
        ),
    )
    assert res.selected_credits == 3
    assert [item.code for item in res.recommendations] == ["G_ONLY3"]


def test_a4_everything_met_warns_advisory_vi_and_en() -> None:
    catalog = _catalog(
        "a4_demo",
        6,
        [
            _course("R1", 3, requirement_type="required"),
            _course("E1", 3, requirement_type="elective", choice_group_ids=["g1"]),
            _course("E2", 3, requirement_type="elective", choice_group_ids=["g1"]),
        ],
        choice_groups=[ChoiceGroup(id="g1", name="Nhóm tự chọn", required_credits=3)],
    )
    passed = {"R1", "E1"}

    obligations = compute_remaining_obligations(catalog, passed)
    assert obligations.total_credits == 0
    assert obligations.required_credits == 0
    assert obligations.group_credits == {}
    assert obligations.graduation_credits == 0
    assert obligations.infeasible_group_ids == ()

    ctx = compute_transcript_context(catalog, passed)
    assert ctx.remaining_total_credits == 0

    res_vi = recommend(
        catalog,
        RecommendationRequest(
            program_id="a4_demo",
            passed_course_codes=sorted(passed),
            max_credits=18,
            language="vi",
        ),
    )
    assert not any("cần thêm ít nhất" in w.lower() for w in res_vi.warnings)
    assert any(w.startswith("Đã đủ tín chỉ") for w in res_vi.warnings)

    res_en = recommend(
        catalog,
        RecommendationRequest(
            program_id="a4_demo",
            passed_course_codes=sorted(passed),
            max_credits=18,
            language="en",
        ),
    )
    assert not any("more credits are needed" in w.lower() for w in res_en.warnings)
    assert any(w.startswith("All curriculum credit obligations are met") for w in res_en.warnings)


def test_a4_all_met_warning_requires_needed_track_and_graduation_path() -> None:
    catalog = _catalog(
        "a4_guarded",
        6,
        [
            _course("E_T1", 3, requirement_type="elective", choice_group_ids=["g_t1"]),
            _course(
                "TH1",
                3,
                block="graduation",
                requirement_type="graduation",
                graduation_path_ids=["P1"],
            ),
        ],
        choice_groups=[ChoiceGroup(id="g_t1", name="Tự chọn hướng 1", required_credits=3)],
        track_selection=TrackSelection(
            mode="exactly_one_track",
            tracks=[Track(id="T1", name="Hướng 1", choice_group_ids=["g_t1"])],
        ),
        graduation_selection=GraduationSelection(
            mode="exactly_one_path",
            required_credits=3,
            paths=[GraduationPath(id="P1", name="Khóa luận", course_codes=["TH1"])],
        ),
    )
    passed = ["E_T1", "TH1"]

    no_track = recommend(
        catalog,
        RecommendationRequest(
            program_id="a4_guarded",
            passed_course_codes=passed,
            selected_track_id=None,
            selected_graduation_path_id="P1",
            language="vi",
        ),
    )
    assert not any(w.startswith("Đã đủ tín chỉ") for w in no_track.warnings)

    no_path = recommend(
        catalog,
        RecommendationRequest(
            program_id="a4_guarded",
            passed_course_codes=passed,
            selected_track_id="T1",
            selected_graduation_path_id=None,
            language="vi",
        ),
    )
    assert not any(w.startswith("Đã đủ tín chỉ") for w in no_path.warnings)

    both_vi = recommend(
        catalog,
        RecommendationRequest(
            program_id="a4_guarded",
            passed_course_codes=passed,
            selected_track_id="T1",
            selected_graduation_path_id="P1",
            language="vi",
        ),
    )
    assert any(w.startswith("Đã đủ tín chỉ") for w in both_vi.warnings)

    both_en = recommend(
        catalog,
        RecommendationRequest(
            program_id="a4_guarded",
            passed_course_codes=passed,
            selected_track_id="T1",
            selected_graduation_path_id="P1",
            language="en",
        ),
    )
    assert any(w.startswith("All curriculum credit obligations are met") for w in both_en.warnings)


def test_infeasible_group_listed_shortfall_counted_and_recommend_warns() -> None:
    catalog = _catalog(
        "inf_demo",
        10,
        [
            _course("P1", 8, requirement_type="required"),
            _course(
                "E_SMALL",
                2,
                requirement_type="elective",
                choice_group_ids=["grp_infeasible_demo"],
            ),
        ],
        choice_groups=[
            ChoiceGroup(
                id="grp_infeasible_demo",
                name="Tự chọn chuyên sâu X",
                required_credits=6,
            ),
            ChoiceGroup(
                id="grp_empty_demo",
                name="Tự chọn rỗng Y",
                required_credits=4,
            ),
        ],
    )
    passed = {"P1"}

    obligations = compute_remaining_obligations(catalog, passed)
    assert set(obligations.infeasible_group_ids) == {"grp_infeasible_demo", "grp_empty_demo"}
    assert obligations.group_credits == {"grp_infeasible_demo": 6, "grp_empty_demo": 4}
    assert obligations.total_credits == 10

    ctx = compute_transcript_context(catalog, passed)
    assert set(ctx.infeasible_group_ids) == {"grp_infeasible_demo", "grp_empty_demo"}
    assert ctx.remaining_total_credits == 10

    res_vi = recommend(
        catalog,
        RecommendationRequest(
            program_id="inf_demo",
            passed_course_codes=["P1"],
            max_credits=18,
            language="vi",
        ),
    )
    vi_hits_x = [
        w for w in res_vi.warnings if "Tự chọn chuyên sâu X" in w or "grp_infeasible_demo" in w
    ]
    vi_hits_y = [w for w in res_vi.warnings if "Tự chọn rỗng Y" in w or "grp_empty_demo" in w]
    assert vi_hits_x and all("không thể đạt yêu cầu tín chỉ" in w for w in vi_hits_x)
    assert vi_hits_y and all("không thể đạt yêu cầu tín chỉ" in w for w in vi_hits_y)

    res_en = recommend(
        catalog,
        RecommendationRequest(
            program_id="inf_demo",
            passed_course_codes=["P1"],
            max_credits=18,
            language="en",
        ),
    )
    en_hits_x = [
        w for w in res_en.warnings if "Tự chọn chuyên sâu X" in w or "grp_infeasible_demo" in w
    ]
    en_hits_y = [w for w in res_en.warnings if "Tự chọn rỗng Y" in w or "grp_empty_demo" in w]
    assert en_hits_x and all("cannot meet its credit requirement" in w for w in en_hits_x)
    assert en_hits_y and all("cannot meet its credit requirement" in w for w in en_hits_y)
    assert vi_hits_x != en_hits_x


def test_unselected_track_groups_and_no_track_selected_are_ignored() -> None:
    catalog = _catalog(
        "track_demo",
        6,
        [
            _course("P1", 6, requirement_type="required"),
            _course("C_COM", 3, requirement_type="elective", choice_group_ids=["g_common"]),
            _course("C_T1A", 3, requirement_type="elective", choice_group_ids=["g_t1"]),
            _course("C_T1B", 3, requirement_type="elective", choice_group_ids=["g_t1"]),
            _course("C_T2A", 3, requirement_type="elective", choice_group_ids=["g_t2"]),
            _course("C_T2B", 3, requirement_type="elective", choice_group_ids=["g_t2"]),
            _course("C_T2C", 3, requirement_type="elective", choice_group_ids=["g_t2"]),
        ],
        choice_groups=[
            ChoiceGroup(id="g_common", name="Tự chọn chung", required_credits=3),
            ChoiceGroup(id="g_t1", name="Tự chọn hướng 1", required_credits=6),
            ChoiceGroup(id="g_t2", name="Tự chọn hướng 2", required_credits=9),
        ],
        track_selection=TrackSelection(
            mode="exactly_one_track",
            tracks=[
                Track(id="T1", name="Hướng 1", choice_group_ids=["g_t1"]),
                Track(id="T2", name="Hướng 2", choice_group_ids=["g_t2"]),
            ],
        ),
    )
    passed = {"P1"}

    ob_t1 = compute_remaining_obligations(catalog, passed, selected_track_id="T1")
    assert ob_t1.group_credits == {"g_common": 3, "g_t1": 6}
    assert ob_t1.total_credits == 9
    assert (
        compute_transcript_context(catalog, passed, selected_track_id="T1").remaining_total_credits
        == 9
    )

    ob_t2 = compute_remaining_obligations(catalog, passed, selected_track_id="T2")
    assert ob_t2.group_credits == {"g_common": 3, "g_t2": 9}
    assert ob_t2.total_credits == 12
    assert (
        compute_transcript_context(catalog, passed, selected_track_id="T2").remaining_total_credits
        == 12
    )

    ob_none = compute_remaining_obligations(catalog, passed, selected_track_id=None)
    assert ob_none.group_credits == {"g_common": 3}
    assert ob_none.total_credits == 3
    assert (
        compute_transcript_context(
            catalog, passed, selected_track_id=None
        ).remaining_total_credits
        == 3
    )


def test_courses_excluded_from_total_never_contribute() -> None:
    catalog = _catalog(
        "excl_demo",
        6,
        [
            _course("P1", 6, requirement_type="required"),
            _course("REQ_FLAG_EX", 4, requirement_type="required", counted_in_total=False),
            _course("REQ_PROG_EX", 3, requirement_type="required", counted_in_total=True),
            _course("REQ_REAL", 2, requirement_type="required", counted_in_total=True),
            _course(
                "EL_G1_EX",
                2,
                requirement_type="elective",
                counted_in_total=False,
                choice_group_ids=["g1"],
            ),
            _course(
                "EL_G1_OK",
                3,
                requirement_type="elective",
                counted_in_total=True,
                choice_group_ids=["g1"],
            ),
            _course(
                "EL_ONLY_EX",
                2,
                requirement_type="elective",
                counted_in_total=False,
                choice_group_ids=["g_only_ex"],
            ),
        ],
        choice_groups=[
            ChoiceGroup(id="g1", name="Nhóm có môn loại trừ", required_credits=2),
            ChoiceGroup(id="g_only_ex", name="Nhóm chỉ có môn loại trừ", required_credits=2),
        ],
        excluded_from_total=["REQ_PROG_EX"],
    )

    obligations = compute_remaining_obligations(catalog, {"P1"})
    assert obligations.required_credits == 2
    assert obligations.group_credits == {"g1": 3, "g_only_ex": 2}
    assert obligations.infeasible_group_ids == ("g_only_ex",)
    assert obligations.total_credits == 7


def test_required_course_inside_group_not_double_counted() -> None:
    partial_cat = _catalog(
        "req_grp_partial",
        10,
        [
            _course("P1", 9, requirement_type="required"),
            _course("REQ_G1", 2, requirement_type="required", choice_group_ids=["g1"]),
            _course("EL_G1", 3, requirement_type="elective", choice_group_ids=["g1"]),
        ],
        choice_groups=[ChoiceGroup(id="g1", name="Nhóm hỗn hợp", required_credits=4)],
    )
    ob_partial = compute_remaining_obligations(partial_cat, {"P1"})
    assert ob_partial.required_credits == 2
    assert ob_partial.group_credits == {"g1": 3}
    assert ob_partial.total_credits == 5
    assert ob_partial.infeasible_group_ids == ()

    full_cat = _catalog(
        "req_grp_full",
        10,
        [
            _course("P1", 9, requirement_type="required"),
            _course("REQ_G2", 3, requirement_type="required", choice_group_ids=["g2"]),
            _course("EL_G2", 3, requirement_type="elective", choice_group_ids=["g2"]),
        ],
        choice_groups=[ChoiceGroup(id="g2", name="Nhóm đủ bởi bắt buộc", required_credits=3)],
    )
    ob_full = compute_remaining_obligations(full_cat, {"P1"})
    assert ob_full.required_credits == 3
    assert ob_full.group_credits.get("g2", 0) == 0
    assert ob_full.total_credits == 3
    assert ob_full.infeasible_group_ids == ()


def test_overlapping_groups_use_connected_component_max_not_sum() -> None:
    catalog = _catalog(
        "overlap_demo",
        12,
        [
            _course("P1", 10, requirement_type="required"),
            _course("SHARED", 3, requirement_type="elective", choice_group_ids=["g1", "g2"]),
            _course("ONLY_G2", 3, requirement_type="elective", choice_group_ids=["g2"]),
            _course("ONLY_G3", 2, requirement_type="elective", choice_group_ids=["g3"]),
        ],
        choice_groups=[
            ChoiceGroup(id="g1", name="Nhóm 1", required_credits=3),
            ChoiceGroup(id="g2", name="Nhóm 2", required_credits=6),
            ChoiceGroup(id="g3", name="Nhóm độc lập 3", required_credits=2),
        ],
    )
    ob = compute_remaining_obligations(catalog, {"P1"})
    assert ob.required_credits == 0
    assert ob.group_credits == {"g1": 3, "g2": 6, "g3": 2}
    assert ob.total_credits == 8

    chain_cat = _catalog(
        "chain_demo",
        6,
        [
            _course("P1", 6, requirement_type="required"),
            _course("CAB", 3, requirement_type="elective", choice_group_ids=["ga", "gb"]),
            _course("CBC", 4, requirement_type="elective", choice_group_ids=["gb", "gc"]),
            _course("CC", 2, requirement_type="elective", choice_group_ids=["gc"]),
        ],
        choice_groups=[
            ChoiceGroup(id="ga", name="Nhóm A", required_credits=3),
            ChoiceGroup(id="gb", name="Nhóm B", required_credits=4),
            ChoiceGroup(id="gc", name="Nhóm C", required_credits=6),
        ],
    )
    ob_chain = compute_remaining_obligations(chain_cat, {"P1"})
    assert ob_chain.group_credits == {"ga": 3, "gb": 4, "gc": 6}
    assert ob_chain.total_credits == 6

    passed_shared_cat = _catalog(
        "passed_shared_demo",
        6,
        [
            _course("P_SHARED", 3, requirement_type="elective", choice_group_ids=["g1", "g2"]),
            _course("P_EXTRA", 3, requirement_type="required"),
            _course("U1", 3, requirement_type="elective", choice_group_ids=["g1"]),
            _course("U2", 3, requirement_type="elective", choice_group_ids=["g2"]),
        ],
        choice_groups=[
            ChoiceGroup(id="g1", name="Nhóm 1", required_credits=6),
            ChoiceGroup(id="g2", name="Nhóm 2", required_credits=6),
        ],
    )
    ob_disjoint_unpassed = compute_remaining_obligations(
        passed_shared_cat, {"P_SHARED", "P_EXTRA"}
    )
    assert ob_disjoint_unpassed.group_credits == {"g1": 3, "g2": 3}
    assert ob_disjoint_unpassed.total_credits == 6


def test_unknown_total_stays_none_and_unknown_group_target_skipped() -> None:
    catalog = _catalog(
        "unknown_demo",
        6,
        [
            _course("P1", 6, requirement_type="required"),
            _course("R2", 3, requirement_type="required"),
            _course("E1", 3, requirement_type="elective", choice_group_ids=["g_known"]),
            _course("E2", 3, requirement_type="elective", choice_group_ids=["g_unknown"]),
        ],
        choice_groups=[
            ChoiceGroup(id="g_known", name="Nhóm rõ đích", required_credits=3),
            ChoiceGroup(id="g_unknown", name="Nhóm chưa rõ đích", required_credits=3),
        ],
    )
    base_progress = calculate_progress(catalog, {"P1"})

    unknown_total_progress = base_progress.model_copy(
        update={
            "total": base_progress.total.model_copy(
                update={"required_credits": None, "remaining_credits": None}
            )
        }
    )
    ob_unknown_total = compute_remaining_obligations(
        catalog, {"P1"}, progress=unknown_total_progress
    )
    assert ob_unknown_total.total_credits is None

    updated_groups = [
        g.model_copy(update={"required_credits": None, "remaining_credits": None})
        if g.id == "g_unknown"
        else g
        for g in base_progress.choice_groups
    ]
    unknown_group_progress = base_progress.model_copy(update={"choice_groups": updated_groups})
    ob_unknown_group = compute_remaining_obligations(
        catalog, {"P1"}, progress=unknown_group_progress
    )
    assert ob_unknown_group.group_credits == {"g_known": 3}
    assert "g_unknown" not in ob_unknown_group.infeasible_group_ids
    assert ob_unknown_group.total_credits == 6


def test_graduation_path_shortfall_counted_when_selected() -> None:
    catalog = _catalog(
        "grad_demo",
        10,
        [
            _course("P1", 6, requirement_type="required"),
            _course("P2", 4, requirement_type="required"),
            _course(
                "TH1",
                7,
                block="graduation",
                requirement_type="graduation",
                graduation_path_ids=["P_THESIS"],
            ),
            _course(
                "ALT1",
                4,
                block="graduation",
                requirement_type="graduation",
                graduation_path_ids=["P_ALT"],
            ),
            _course(
                "ALT2",
                3,
                block="graduation",
                requirement_type="graduation",
                graduation_path_ids=["P_ALT"],
            ),
        ],
        graduation_selection=GraduationSelection(
            mode="exactly_one_path",
            required_credits=7,
            paths=[
                GraduationPath(id="P_THESIS", name="Khóa luận", course_codes=["TH1"]),
                GraduationPath(
                    id="P_ALT",
                    name="Học phần thay thế",
                    course_codes=["ALT1", "ALT2"],
                ),
            ],
        ),
    )

    ob_none = compute_remaining_obligations(
        catalog, {"P1", "P2"}, selected_graduation_path_id=None
    )
    assert ob_none.graduation_credits == 0
    assert ob_none.total_credits == 0

    ob_thesis = compute_remaining_obligations(
        catalog, {"P1", "P2"}, selected_graduation_path_id="P_THESIS"
    )
    assert ob_thesis.graduation_credits == 7
    assert ob_thesis.total_credits == 7
    assert (
        compute_transcript_context(
            catalog, {"P1", "P2"}, selected_graduation_path_id="P_THESIS"
        ).remaining_total_credits
        == 7
    )

    ob_alt_partial = compute_remaining_obligations(
        catalog, {"P1", "P2", "ALT1"}, selected_graduation_path_id="P_ALT"
    )
    assert ob_alt_partial.graduation_credits == 3
    assert ob_alt_partial.total_credits == 3

    ob_thesis_done = compute_remaining_obligations(
        catalog, {"P1", "P2", "TH1"}, selected_graduation_path_id="P_THESIS"
    )
    assert ob_thesis_done.graduation_credits == 0
    assert ob_thesis_done.total_credits == 0


def test_program_total_shortfall_wins_when_larger_than_specific_obligations() -> None:
    catalog = _catalog(
        "total_wins_demo",
        20,
        [
            _course("P1", 5, requirement_type="required"),
            _course("R2", 3, requirement_type="required"),
            _course("E1", 3, requirement_type="elective", choice_group_ids=["g1"]),
        ],
        choice_groups=[ChoiceGroup(id="g1", name="Tự chọn", required_credits=3)],
    )
    obligations = compute_remaining_obligations(catalog, {"P1"})
    assert obligations.required_credits == 3
    assert obligations.group_credits == {"g1": 3}
    assert obligations.total_credits == 15


def _met_catalog() -> Catalog:
    return _catalog(
        "met_demo",
        6,
        [
            _course("R1", 3, requirement_type="required"),
            _course("E1", 3, requirement_type="elective", choice_group_ids=["g1"]),
            _course("E2", 3, requirement_type="elective", choice_group_ids=["g1"]),
        ],
        choice_groups=[ChoiceGroup(id="g1", name="Nhóm tự chọn", required_credits=3)],
    )


@pytest.mark.parametrize(
    ("passed", "in_progress", "conditional"),
    [(["R1", "E1"], [], False), (["R1", "E1"], ["E2"], False), (["R1"], ["E1"], True)],
)
def test_met_warning_is_advisory_and_conditional_only_when_needed(
    passed: list[str], in_progress: list[str], conditional: bool
) -> None:
    expected = {
        "vi": ("Đã đủ tín chỉ", "nếu hoàn thành các học phần đang học", "cần quyết định riêng"),
        "en": (
            "All curriculum credit obligations are met",
            "if the in-progress courses are passed",
            "requires a separate decision",
        ),
    }
    for language, (prefix, condition, advisory) in expected.items():
        res = recommend(
            _met_catalog(),
            RecommendationRequest(
                program_id="met_demo",
                passed_course_codes=passed,
                in_progress_course_codes=in_progress,
                language=language,
            ),
        )
        hits = [w for w in res.warnings if w.startswith(prefix)]
        assert len(hits) == 1
        assert advisory in hits[0]
        assert (condition in hits[0]) is conditional


@pytest.mark.parametrize("language", ["vi", "en"])
def test_explanation_omits_zero_credits_needed(language: str) -> None:
    res = recommend(
        _met_catalog(),
        RecommendationRequest(
            program_id="met_demo", passed_course_codes=["R1", "E1"], language=language
        ),
    )
    assert res.plan_explanation is not None
    text = " ".join([res.plan_explanation.bundle_rationale, *res.plan_explanation.highlights])
    for phrase in ("ít nhất 0", "CTĐT: 0", "At least 0", "at least 0", "requirements: 0"):
        assert phrase not in text


def test_courses_of_unselected_track_do_not_count_in_shared_group() -> None:
    catalog = _catalog(
        "scope_demo",
        4,
        [
            _course("DONE", 4, requirement_type="required"),
            _course("OTHER_REQ", 3, requirement_type="required", choice_group_ids=["g_t2"]),
            _course("OTHER", 3, requirement_type="elective", choice_group_ids=["g_all", "g_t2"]),
            _course("OK", 4, requirement_type="elective", choice_group_ids=["g_all"]),
        ],
        choice_groups=[
            ChoiceGroup(id="g_all", name="Tự chọn chung", required_credits=3),
            ChoiceGroup(id="g_t1", name="Hướng 1", required_credits=0),
            ChoiceGroup(id="g_t2", name="Hướng 2", required_credits=3),
        ],
        track_selection=TrackSelection(
            mode="exactly_one_track",
            tracks=[
                Track(id="T1", name="Hướng 1", choice_group_ids=["g_t1"]),
                Track(id="T2", name="Hướng 2", choice_group_ids=["g_t2"]),
            ],
        ),
    )
    obligations = compute_remaining_obligations(catalog, {"DONE"}, selected_track_id="T1")
    assert obligations.required_credits == 0
    assert obligations.group_credits == {"g_all": 4}
    assert obligations.total_credits == 4
