"""Unit and regression tests for Phase 1 recommendation core fixes."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.api import academic
from app.models import (
    Catalog,
    ChoiceGroup,
    Course,
    GraduationPath,
    GraduationSelection,
    Program,
    RankingWeights,
    RecommendationRequest,
    StructuredPreference,
)
from app.recommendation.scoring import (
    combine_scores,
    compute_transcript_context,
    early_thesis_reason,
    is_thesis_course,
    preference_blend_alpha,
    stage_alignment_factor,
)
from app.services import synthetic_preview
from app.services.recommendation_service import recommend
from app.services.synthetic_preview import (
    SyntheticPreviewRequest,
    run_synthetic_recommendation_preview,
)

DIRECTION_WEIGHTS = RankingWeights(
    topic=0.455,
    keyword=0.175,
    course_type=0.035,
    workload=0.035,
    orientation=0.1,
    difficulty=0.1,
    career=0.1,
)


def _chain_catalog() -> Catalog:
    """Synthetic catalog with a 2-layer prerequisite chain A -> B -> C plus an independent course E."""
    return Catalog(
        program=Program(
            program_id="phase1_chain",
            name="Phase 1 Co-Enrollment Chain Demo",
            total_credits=30,
            catalog_status="verified",
            source_file="synthetic",
            source_pages="none",
        ),
        courses=[
            Course(
                code="A",
                name="Nền tảng lập trình",
                credits=3,
                block="field",
                requirement_type="required",
                topics=["programming"],
                prerequisite_status="verified",
                source_status="verified",
            ),
            Course(
                code="B",
                name="Học máy cơ bản",
                credits=3,
                block="major",
                requirement_type="required",
                prerequisites=[["A"]],
                topics=["machine_learning"],
                career_paths=["ai_engineer"],
                prerequisite_status="verified",
                source_status="verified",
            ),
            Course(
                code="C",
                name="Học sâu nâng cao",
                credits=3,
                block="major",
                requirement_type="required",
                prerequisites=[["B"]],
                topics=["machine_learning"],
                career_paths=["ai_engineer"],
                prerequisite_status="verified",
                source_status="verified",
            ),
            Course(
                code="E",
                name="Kỹ năng bổ trợ",
                credits=3,
                block="general",
                requirement_type="elective",
                topics=["general"],
                prerequisite_status="verified",
                source_status="verified",
            ),
        ],
    )


def _thesis_advisory_catalog() -> Catalog:
    """Synthetic catalog with thesis path (blocked by an elective prereq) and non-thesis path."""
    return Catalog(
        program=Program(
            program_id="phase1_thesis",
            name="Phase 1 Thesis Advisory Demo",
            total_credits=22,
            catalog_status="verified",
            source_file="synthetic",
            source_pages="none",
            graduation_selection=GraduationSelection(
                mode="exactly_one_path",
                required_credits=7,
                paths=[
                    GraduationPath(
                        id="P_THESIS",
                        name="Khóa luận tốt nghiệp",
                        course_codes=["THESIS"],
                    ),
                    GraduationPath(
                        id="P_ALT",
                        name="Học phần thay thế tốt nghiệp",
                        course_codes=["ALT_GRAD"],
                    ),
                ],
            ),
        ),
        courses=[
            Course(
                code="BASE1",
                name="Cơ sở 1",
                credits=4,
                block="general",
                requirement_type="required",
                prerequisite_status="verified",
                source_status="verified",
            ),
            Course(
                code="BASE2",
                name="Cơ sở 2",
                credits=4,
                block="field",
                requirement_type="required",
                prerequisite_status="verified",
                source_status="verified",
            ),
            Course(
                code="BASE3",
                name="Cơ sở 3",
                credits=4,
                block="major",
                requirement_type="required",
                prerequisite_status="verified",
                source_status="verified",
            ),
            Course(
                code="PRE_THESIS",
                name="Seminar nghiên cứu",
                credits=3,
                block="major",
                requirement_type="elective",
                prerequisite_status="verified",
                source_status="verified",
            ),
            Course(
                code="THESIS",
                name="Khóa luận tốt nghiệp",
                credits=7,
                block="graduation",
                requirement_type="graduation",
                graduation_path_ids=["P_THESIS"],
                prerequisites=[["PRE_THESIS"]],
                prerequisite_status="verified",
                source_status="verified",
            ),
            Course(
                code="ALT_GRAD",
                name="Chuyên đề tốt nghiệp",
                credits=7,
                block="graduation",
                requirement_type="graduation",
                graduation_path_ids=["P_ALT"],
                prerequisite_status="verified",
                source_status="verified",
            ),
        ],
    )


def _stage_catalog() -> Catalog:
    """Synthetic catalog with 100 total credits for early-stage vs upperclassman checks."""
    return Catalog(
        program=Program(
            program_id="phase1_stage",
            name="Phase 1 Stage Alignment Demo",
            total_credits=100,
            catalog_status="verified",
            source_file="synthetic",
            source_pages="none",
        ),
        courses=[
            Course(
                code="EARN10",
                name="Tín chỉ đầu khóa",
                credits=10,
                block="general",
                requirement_type="required",
                prerequisite_status="verified",
                source_status="verified",
            ),
            Course(
                code="EARN70",
                name="Tín chỉ tích lũy nâng cao",
                credits=70,
                block="field",
                requirement_type="required",
                prerequisite_status="verified",
                source_status="verified",
            ),
            Course(
                code="GEN1",
                name="Đại cương",
                credits=3,
                block="general",
                requirement_type="required",
                prerequisite_status="verified",
                source_status="verified",
            ),
            Course(
                code="FLD1",
                name="Cơ sở ngành",
                credits=3,
                block="field",
                requirement_type="required",
                prerequisite_status="verified",
                source_status="verified",
            ),
            Course(
                code="MAJ1",
                name="Chuyên ngành",
                credits=3,
                block="major",
                requirement_type="required",
                prerequisite_status="verified",
                source_status="verified",
            ),
            Course(
                code="SYN_CORE",
                name="Synthetic Core",
                credits=3,
                block="core",
                requirement_type="required",
                prerequisite_status="verified",
                source_status="verified",
            ),
            Course(
                code="SYN_OTHER",
                name="Synthetic Other",
                credits=3,
                block="other",
                requirement_type="elective",
                prerequisite_status="verified",
                source_status="verified",
            ),
            Course(
                code="EXP_Y4",
                name="Môn năm 4 gắn block general",
                credits=3,
                block="general",
                year=4,
                requirement_type="elective",
                prerequisite_status="verified",
                source_status="verified",
            ),
            Course(
                code="EXP_T8",
                name="Môn kỳ 8 gắn block field",
                credits=3,
                block="field",
                suggested_term=8,
                requirement_type="elective",
                prerequisite_status="verified",
                source_status="verified",
            ),
        ],
    )


# ---------------------------------------------------------------------------
# 1. allow_co_enrollment schema (strict bool) & blocking co-enrollment
# ---------------------------------------------------------------------------


def test_allow_co_enrollment_schema_defaults_and_strict_bool():
    req_default = RecommendationRequest(program_id="demo")
    assert req_default.allow_co_enrollment is False

    req_true = RecommendationRequest(program_id="demo", allow_co_enrollment=True)
    assert req_true.allow_co_enrollment is True

    op_default = academic.AcademicOperation(program_id="demo")
    assert op_default.allow_co_enrollment is False

    op_true = academic.AcademicOperation(program_id="demo", allow_co_enrollment=True)
    assert op_true.allow_co_enrollment is True

    for invalid_value in ("false", "true", 0, 1):
        with pytest.raises(ValidationError):
            RecommendationRequest(program_id="demo", allow_co_enrollment=invalid_value)
        with pytest.raises(ValidationError):
            academic.AcademicOperation(program_id="demo", allow_co_enrollment=invalid_value)


def test_allow_co_enrollment_false_strictly_blocks_co_enrolled_courses():
    catalog = _chain_catalog()
    pref = StructuredPreference(
        interest_topics=["machine_learning"],
        career_paths=["ai_engineer"],
    )
    res = recommend(
        catalog,
        RecommendationRequest(
            program_id="phase1_chain",
            passed_course_codes=[],
            max_credits=9,
            credit_tolerance=0,
            limit=5,
            preference=pref,
            allow_co_enrollment=False,
        ),
    )
    codes = {item.code for item in res.recommendations}
    assert "B" not in codes
    assert "C" not in codes
    assert codes <= {"A", "E"}
    assert res.eligible_count == 2
    assert not any("học song hành" in w.lower() for w in res.warnings)


# ---------------------------------------------------------------------------
# 2. 1-layer co-enrollment warning & 2-layer chain blocking
# ---------------------------------------------------------------------------


@pytest.mark.usefixtures("toy_catalog_without_credit_frame")
def test_co_enrollment_allows_one_layer_with_warning_and_blocks_two_layer_chain():
    catalog = _chain_catalog()
    pref = StructuredPreference(
        interest_topics=["machine_learning"],
        career_paths=["ai_engineer"],
    )
    res = recommend(
        catalog,
        RecommendationRequest(
            program_id="phase1_chain",
            passed_course_codes=[],
            max_credits=9,
            credit_tolerance=0,
            limit=5,
            preference=pref,
            allow_co_enrollment=True,
        ),
    )
    codes = [item.code for item in res.recommendations]
    assert "A" in codes
    assert "B" in codes
    assert "C" not in codes
    assert any("học song hành" in w.lower() and "B" in w for w in res.warnings)

    # Once A is passed, B is layer=0 and C becomes layer=1 -> B and C can co-enroll.
    res_after_a = recommend(
        catalog,
        RecommendationRequest(
            program_id="phase1_chain",
            passed_course_codes=["A"],
            max_credits=6,
            credit_tolerance=0,
            limit=5,
            preference=pref,
            allow_co_enrollment=True,
        ),
    )
    codes_after_a = [item.code for item in res_after_a.recommendations]
    assert "B" in codes_after_a
    assert "C" in codes_after_a
    assert any("học song hành" in w.lower() and "C" in w for w in res_after_a.warnings)


# ---------------------------------------------------------------------------
# 3. gpa_thesis_advisory emitted for thesis path even when thesis is blocked
# ---------------------------------------------------------------------------


def test_gpa_thesis_advisory_emitted_when_thesis_path_selected_even_if_blocked():
    catalog = _thesis_advisory_catalog()
    passed = ["BASE1", "BASE2", "BASE3"]
    thesis_course = next(c for c in catalog.courses if c.code == "THESIS")
    alt_course = next(c for c in catalog.courses if c.code == "ALT_GRAD")
    assert is_thesis_course(thesis_course) is True
    assert is_thesis_course(alt_course) is False

    # Confirm early_thesis_reason is None at final term so early_thesis_reasons is empty.
    ctx = compute_transcript_context(
        catalog,
        set(passed),
        selected_graduation_path_id="P_THESIS",
        target_remaining_terms=1,
        cumulative_gpa4=2.2,
    )
    assert early_thesis_reason(thesis_course, ctx) is None

    res_thesis = recommend(
        catalog,
        RecommendationRequest(
            program_id="phase1_thesis",
            passed_course_codes=passed,
            max_credits=10,
            credit_tolerance=0,
            target_remaining_terms=1,
            selected_graduation_path_id="P_THESIS",
            allow_co_enrollment=False,
            thesis_min_gpa4=2.7,
        ),
        cumulative_gpa4=2.2,
    )
    assert "THESIS" not in [item.code for item in res_thesis.recommendations]
    assert not any("tạm hoãn" in w.lower() for w in res_thesis.warnings)
    assert any("GPA tích lũy" in w and "2.20" in w and "2.70" in w for w in res_thesis.warnings)

    # Non-thesis graduation path must NOT emit gpa_thesis_advisory.
    res_alt = recommend(
        catalog,
        RecommendationRequest(
            program_id="phase1_thesis",
            passed_course_codes=passed,
            max_credits=10,
            credit_tolerance=0,
            target_remaining_terms=1,
            selected_graduation_path_id="P_ALT",
            allow_co_enrollment=False,
            thesis_min_gpa4=2.7,
        ),
        cumulative_gpa4=2.2,
    )
    assert not any("GPA tích lũy" in w for w in res_alt.warnings)

    # Thesis path with GPA >= threshold must NOT emit gpa_thesis_advisory.
    res_ok_gpa = recommend(
        catalog,
        RecommendationRequest(
            program_id="phase1_thesis",
            passed_course_codes=passed,
            max_credits=10,
            credit_tolerance=0,
            target_remaining_terms=1,
            selected_graduation_path_id="P_THESIS",
            allow_co_enrollment=False,
            thesis_min_gpa4=2.7,
        ),
        cumulative_gpa4=3.1,
    )
    assert not any("GPA tích lũy" in w for w in res_ok_gpa.warnings)


# ---------------------------------------------------------------------------
# 4. Grade-F retake boost under direction weights
# ---------------------------------------------------------------------------


def test_grade_f_retake_boost_with_direction_weights_and_low_pref():
    alpha = preference_blend_alpha(DIRECTION_WEIGHTS)
    assert 0.78 <= alpha <= 0.85

    retake_score = combine_scores(0.0, 0.45, DIRECTION_WEIGHTS, is_retake=True)
    non_retake_score = combine_scores(0.0, 0.45, DIRECTION_WEIGHTS, is_retake=False)
    assert retake_score >= 0.65
    assert retake_score > non_retake_score

    catalog = Catalog(
        program=Program(
            program_id="phase1_retake",
            name="Phase 1 Retake Boost Demo",
            total_credits=24,
            catalog_status="verified",
            source_file="synthetic",
            source_pages="none",
            choice_groups=[ChoiceGroup(id="el", name="Tự chọn", required_credits=6)],
        ),
        courses=[
            Course(
                code="FAILED1",
                name="Đại số tuyến tính",
                credits=3,
                block="field",
                requirement_type="required",
                topics=["algebra"],
                prerequisite_status="verified",
                source_status="verified",
            ),
            Course(
                code="EL1",
                name="Cơ sở dữ liệu",
                credits=3,
                block="major",
                requirement_type="elective",
                choice_group_ids=["el"],
                topics=["databases"],
                prerequisite_status="verified",
                source_status="verified",
            ),
            Course(
                code="EL2",
                name="An toàn thông tin",
                credits=3,
                block="major",
                requirement_type="elective",
                choice_group_ids=["el"],
                topics=["cybersecurity"],
                prerequisite_status="verified",
                source_status="verified",
            ),
            Course(
                code="EL3",
                name="Mạng máy tính",
                credits=3,
                block="major",
                requirement_type="elective",
                choice_group_ids=["el"],
                topics=["networking"],
                prerequisite_status="verified",
                source_status="verified",
            ),
        ],
    )
    res = recommend(
        catalog,
        RecommendationRequest(
            program_id="phase1_retake",
            passed_course_codes=[],
            failed_course_codes=["FAILED1"],
            max_credits=6,
            credit_tolerance=0,
            limit=4,
            ranking_weights=DIRECTION_WEIGHTS,
            preference=StructuredPreference(interest_topics=["machine_learning"]),
        ),
    )
    by_code = {item.code: item for item in res.recommendations}
    assert "FAILED1" in by_code
    failed_item = by_code["FAILED1"]
    assert failed_item.is_retake is True
    assert failed_item.score >= 0.65
    assert res.recommendations[0].code == "FAILED1"
    for item in res.recommendations[1:]:
        assert failed_item.score > item.score


# ---------------------------------------------------------------------------
# 5. stage_alignment_factor behavior
# ---------------------------------------------------------------------------


def test_stage_alignment_factor_blocks_and_explicit_overrides():
    catalog = _stage_catalog()
    courses = {c.code: c for c in catalog.courses}

    early_ctx = compute_transcript_context(catalog, {"EARN10"})
    upper_ctx = compute_transcript_context(catalog, {"EARN10", "EARN70"})

    # Early-stage student (10/100 = 0.10 < 0.20)
    major_factor = stage_alignment_factor(courses["MAJ1"], early_ctx)
    assert 0.72 <= major_factor <= 0.95
    assert major_factor < 1.0
    assert stage_alignment_factor(courses["GEN1"], early_ctx) == 1.0
    assert stage_alignment_factor(courses["FLD1"], early_ctx) == 1.0

    # Synthetic non-HUS block names always get 1.0
    assert stage_alignment_factor(courses["SYN_CORE"], early_ctx) == 1.0
    assert stage_alignment_factor(courses["SYN_OTHER"], early_ctx) == 1.0

    # Explicit year=4 or suggested_term=8 overrides general/field block for early-stage students
    year4_factor = stage_alignment_factor(courses["EXP_Y4"], early_ctx)
    term8_factor = stage_alignment_factor(courses["EXP_T8"], early_ctx)
    assert 0.72 <= year4_factor < 1.0
    assert 0.72 <= term8_factor < 1.0

    # Upperclassman (80/100 = 0.80 >= 0.75) gets 1.0 across all courses
    for code in ("GEN1", "FLD1", "MAJ1", "SYN_CORE", "SYN_OTHER", "EXP_Y4", "EXP_T8"):
        assert stage_alignment_factor(courses[code], upper_ctx) == 1.0


# ---------------------------------------------------------------------------
# 6. run_synthetic_recommendation_preview forwards failed_course_codes & catalog
# ---------------------------------------------------------------------------


@pytest.mark.usefixtures("toy_catalog_without_credit_frame")
def test_synthetic_preview_forwards_failed_codes_and_passes_catalog_to_adapters(monkeypatch):
    catalog = Catalog(
        program=Program(
            program_id="syn_phase1",
            name="Synthetic Preview Demo",
            total_credits=12,
            catalog_status="verified",
            source_file="synthetic",
            source_pages="none",
        ),
        courses=[
            Course(
                code="F1",
                name="Môn học lại",
                credits=3,
                block="field",
                requirement_type="required",
                prerequisite_status="verified",
                source_status="verified",
            ),
            Course(
                code="C2",
                name="Môn khác",
                credits=3,
                block="general",
                requirement_type="elective",
                prerequisite_status="verified",
                source_status="verified",
            ),
        ],
    )
    adapter_calls: list[tuple] = []

    def fake_configured_adapters(*args, **kwargs):
        adapter_calls.append((args, kwargs))
        return None, None

    monkeypatch.setattr(synthetic_preview, "load_catalog", lambda _pid: catalog)
    monkeypatch.setattr(synthetic_preview, "configured_adapters", fake_configured_adapters)

    result = run_synthetic_recommendation_preview(
        SyntheticPreviewRequest(
            program_id="syn_phase1",
            passed_course_codes=[],
            failed_course_codes=["F1"],
            max_credits=6,
        )
    )

    assert len(adapter_calls) == 1
    args, kwargs = adapter_calls[0]
    passed_catalog = args[0] if args else kwargs.get("catalog")
    assert passed_catalog is catalog

    recs = {item["code"]: item for item in result["recommendations"]}
    assert "F1" in recs
    assert recs["F1"]["is_retake"] is True


# ---------------------------------------------------------------------------
# 7. POST /me/recommendations forwards allow_co_enrollment=False
# ---------------------------------------------------------------------------


def test_me_recommendations_forwards_allow_co_enrollment_false(verified_client, monkeypatch):
    catalog = _chain_catalog()
    context = {
        "revision": "a" * 64,
        "status": "ready",
        "blocking_reasons": [],
        "outcomes": [],
    }
    captured_requests: list[RecommendationRequest] = []
    real_recommend = academic.recommend

    async def fake_operation_with_saved(request):
        query = await academic.parse_body(request)
        return query, catalog, context, set(), {"snapshot": None}

    async def fake_ensure_current(_request, _query, _context):
        return None

    async def fake_record_activity(_account_id, _kind):
        return None

    def spy_recommend(cat, req, *args, **kwargs):
        captured_requests.append(req)
        return real_recommend(cat, req, *args, **kwargs)

    monkeypatch.setattr(academic, "_operation_with_saved", fake_operation_with_saved)
    monkeypatch.setattr(academic, "ensure_current", fake_ensure_current)
    monkeypatch.setattr(academic, "configured_adapters", lambda _cat: (None, None))
    monkeypatch.setattr(academic, "record_activity_safely", fake_record_activity)
    monkeypatch.setattr(academic, "recommend", spy_recommend)

    response = verified_client.post(
        "/me/recommendations",
        json={
            "program_id": "phase1_chain",
            "expected_revision": "a" * 64,
            "max_credits": 9,
            "credit_tolerance": 0,
            "allow_co_enrollment": False,
        },
    )
    assert response.status_code == 200
    assert len(captured_requests) == 1
    assert captured_requests[0].allow_co_enrollment is False
    rec_codes = {item["code"] for item in response.json()["recommendations"]}
    assert "B" not in rec_codes
    assert "C" not in rec_codes

    studying = verified_client.post(
        "/me/recommendations",
        json={"program_id": "phase1_chain", "expected_revision": "a" * 64,
              "max_credits": 9, "in_progress_course_codes": ["a"]},
    ).json()
    # The server reports the in-progress codes it used; the client keeps their follow-ups.
    assert studying["in_progress_course_codes"] == ["A"]
    codes = {item["code"] for item in studying["recommendations"]}
    assert "B" in codes and not codes & {"A", "C"}

    bad_response = verified_client.post(
        "/me/recommendations",
        json={
            "program_id": "phase1_chain",
            "expected_revision": "a" * 64,
            "allow_co_enrollment": "false",
        },
    )
    assert bad_response.status_code == 422
