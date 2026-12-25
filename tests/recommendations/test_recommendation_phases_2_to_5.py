"""Offline unit, integration, and Phase 5 evaluation tests for recommendation Phases 2–5."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.api import academic
from app.models import (
    Catalog,
    ChoiceGroup,
    Course,
    PlanExplanation,
    Program,
    RecommendationRequest,
    StructuredPreference,
)
from app.progress import calculate_progress
from app.recommendation.explanation import (
    LLMPlanExplainer,
    build_deterministic_plan_explanation,
    clear_plan_explanation_cache,
    compress_plan_context,
)
from app.recommendation.preference import extract_structured_preference
from app.recommendation.scoring import compute_transcript_context, gpa_thesis_advisory
from app.schemas.study_intent import StudyIntentState
from app.services import recommendation_service, study_intent_state
from app.services.recommendation_service import (
    explain_selected_bundle,
    recommend,
    recommend_variants,
)
from app.services.study_intent_service import resolve_study_intent
from tests.integrations.conftest import client, ready_context  # noqa: F401
from tools.evaluate_recommendations import (
    EVALUATION_AXES,
    EXPECTED_HUS_PROGRAMS,
    VARIANT_WEIGHT_PRESETS,
    YEAR_KEYS,
    load_hus_catalogs,
    run_evaluation,
)


@pytest.fixture(autouse=True)
def _reset_explanation_cache():
    clear_plan_explanation_cache()
    yield
    clear_plan_explanation_cache()


def _phase2_catalog() -> Catalog:
    """Synthetic verified catalog covering prereq chains, electives, and choice groups."""
    return Catalog(
        program=Program(
            program_id="phase2_demo",
            name="Phase 2–4 Synthetic Curriculum",
            total_credits=30,
            catalog_status="verified",
            source_file="synthetic",
            source_pages="none",
            choice_groups=[
                ChoiceGroup(id="grp_el", name="Tự chọn chuyên ngành", required_credits=6),
            ],
        ),
        courses=[
            Course(
                code="A",
                name="Nhập môn lập trình",
                credits=3,
                block="general",
                requirement_type="required",
                topics=["programming"],
                prerequisite_status="verified",
                source_status="verified",
            ),
            Course(
                code="B",
                name="Cấu trúc dữ liệu",
                credits=3,
                block="field",
                requirement_type="required",
                prerequisites=[["A"]],
                topics=["programming", "algorithms"],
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
                prerequisite_status="verified",
                source_status="verified",
            ),
            Course(
                code="D_IMP",
                name="Xác suất thống kê",
                credits=3,
                block="field",
                requirement_type="required",
                topics=["probability", "statistics"],
                prerequisite_status="verified",
                source_status="verified",
            ),
            Course(
                code="F_REQ",
                name="Đại số tuyến tính",
                credits=3,
                block="field",
                requirement_type="required",
                topics=["algebra"],
                prerequisite_status="verified",
                source_status="verified",
            ),
            Course(
                code="E",
                name="Học máy ứng dụng",
                credits=3,
                block="major",
                requirement_type="elective",
                choice_group_ids=["grp_el"],
                topics=["machine_learning"],
                career_paths=["ai_engineer"],
                prerequisite_status="verified",
                source_status="verified",
            ),
            Course(
                code="G",
                name="Kỹ năng viết kỹ thuật",
                credits=3,
                block="general",
                requirement_type="elective",
                choice_group_ids=["grp_el"],
                topics=["general_education"],
                prerequisite_status="verified",
                source_status="verified",
            ),
            Course(
                code="H",
                name="Phân tích dữ liệu",
                credits=3,
                block="major",
                requirement_type="elective",
                choice_group_ids=["grp_el"],
                topics=["data_science"],
                career_paths=["data_scientist"],
                prerequisite_status="verified",
                source_status="verified",
            ),
        ],
    )


# ---------------------------------------------------------------------------
# Phase 2: In-progress, D/D+ Improvements, Pinned, Excluded, match_score_pct
# ---------------------------------------------------------------------------


def test_phase2_in_progress_excluded_unlocks_downstream_and_warns():
    catalog = _phase2_catalog()
    res = recommend(
        catalog,
        RecommendationRequest(
            program_id="phase2_demo",
            passed_course_codes=[],
            in_progress_course_codes=["A"],
            max_credits=6,
            credit_tolerance=0,
            limit=5,
            allow_co_enrollment=False,
        ),
    )
    codes = {item.code for item in res.recommendations}
    assert "A" not in codes
    assert "B" in codes  # unlocked via in_progress A even with allow_co_enrollment=False
    assert "C" not in codes  # B is not completed/in_progress yet
    assert any("A" in w and "đang học" in w.lower() for w in res.warnings)
    for item in res.recommendations:
        assert isinstance(item.match_score_pct, int)
        assert 0 <= item.match_score_pct <= 100
        assert item.match_score_pct == int(round(item.score * 100))


@pytest.mark.usefixtures("toy_catalog_without_credit_frame")
def test_phase2_improvement_courses_eligible_and_rank_below_f_retakes():
    catalog = _phase2_catalog()
    res = recommend(
        catalog,
        RecommendationRequest(
            program_id="phase2_demo",
            passed_course_codes=["D_IMP", "A"],
            failed_course_codes=["F_REQ"],
            improvement_course_codes=["D_IMP"],
            include_improvements=True,
            excluded_course_codes=["B", "E", "H"],
            max_credits=6,
            credit_tolerance=0,
            limit=5,
        ),
    )
    by_code = {item.code: item for item in res.recommendations}
    assert "F_REQ" in by_code
    assert "D_IMP" in by_code
    assert by_code["F_REQ"].is_retake is True
    assert by_code["F_REQ"].is_improvement is False
    assert by_code["D_IMP"].is_retake is False
    assert by_code["D_IMP"].is_improvement is True
    assert by_code["F_REQ"].score > by_code["D_IMP"].score
    assert by_code["F_REQ"].rank < by_code["D_IMP"].rank

    # Tight budget (1 course): F-retake strictly beats D/D+ improvement.
    tight = recommend(
        catalog,
        RecommendationRequest(
            program_id="phase2_demo",
            passed_course_codes=["D_IMP", "A"],
            failed_course_codes=["F_REQ"],
            improvement_course_codes=["D_IMP"],
            include_improvements=True,
            max_credits=3,
            credit_tolerance=0,
            limit=5,
        ),
    )
    assert [item.code for item in tight.recommendations] == ["F_REQ"]


def test_phase2_pinned_courses_forced_and_infeasible_pin_warns():
    catalog = _phase2_catalog()
    # Pin low-scoring elective G while preferring machine_learning.
    res = recommend(
        catalog,
        RecommendationRequest(
            program_id="phase2_demo",
            passed_course_codes=["A"],
            pinned_course_codes=["G"],
            max_credits=6,
            credit_tolerance=0,
            limit=5,
            goal="học máy trí tuệ nhân tạo",
        ),
    )
    by_code = {item.code: item for item in res.recommendations}
    assert "G" in by_code
    assert by_code["G"].is_pinned is True

    # Infeasible pins: blocked internship C (B not passed) and over-budget pins.
    strict = _phase2_catalog()
    next(c for c in strict.courses if c.code == "C").name = "Thực tập C"
    infeasible = recommend(
        strict,
        RecommendationRequest(
            program_id="phase2_demo",
            passed_course_codes=[],
            pinned_course_codes=["C", "A", "E"],
            max_credits=3,
            credit_tolerance=0,
            limit=5,
            allow_co_enrollment=False,
        ),
    )
    assert len(infeasible.recommendations) == 1
    assert infeasible.selected_credits <= 3
    assert any("Không thể ghim C" in w for w in infeasible.warnings)
    assert any("Không thể giữ toàn bộ học phần đã ghim" in w for w in infeasible.warnings)


def test_phase2_excluded_courses_removed_and_beats_pin_conflict():
    catalog = _phase2_catalog()
    res = recommend(
        catalog,
        RecommendationRequest(
            program_id="phase2_demo",
            passed_course_codes=["A"],
            pinned_course_codes=["E"],
            excluded_course_codes=["E", "B"],
            max_credits=6,
            credit_tolerance=0,
            limit=5,
        ),
    )
    codes = {item.code for item in res.recommendations}
    assert "E" not in codes
    assert "B" not in codes
    assert any("vừa nằm trong danh sách ghim" in w for w in res.warnings)


# ---------------------------------------------------------------------------
# Phase 3: Variants, Explain Selected Bundle, EN support & Cache isolation
# ---------------------------------------------------------------------------


def test_phase3_recommend_variants_shares_single_eligibility_pass(monkeypatch):
    catalog = _phase2_catalog()
    for c in catalog.courses:
        if c.code == "E":
            c.choice_group_ids = []
    elig_calls = 0
    real_eval = recommendation_service.evaluate_eligibility

    def spy_eval(*args, **kwargs):
        nonlocal elig_calls
        elig_calls += 1
        return real_eval(*args, **kwargs)

    monkeypatch.setattr(recommendation_service, "evaluate_eligibility", spy_eval)

    llm_calls: list[str] = []

    def fake_provider(prompt: str) -> dict:
        llm_calls.append(prompt)
        return {
            "headline": "Gợi ý cân bằng học kỳ",
            "bundle_rationale": "Kết hợp học phần bắt buộc và tự chọn phù hợp định hướng AI và tiến độ.",
            "highlights": ["Giữ cân bằng tải học tập."],
            "caveats": [],
        }

    explainer = LLMPlanExplainer(provider=fake_provider)
    variants = recommend_variants(
        catalog,
        RecommendationRequest(
            program_id="phase2_demo",
            passed_course_codes=["A", "B"],
            max_credits=6,
            credit_tolerance=0,
            limit=5,
            include_narrative=True,
            preference=StructuredPreference(
                interest_topics=["machine_learning"],
                course_type="required",
                course_type_mode="prefer",
            ),
        ),
        VARIANT_WEIGHT_PRESETS,
        primary_variant="balanced",
        plan_explainer=explainer,
    )

    assert elig_calls == 1
    assert list(variants.keys()) == ["balanced", "graduation", "direction"]
    assert len(llm_calls) == 1
    assert variants["balanced"].plan_explanation.explanation_source == "llm_grounded"
    assert variants["graduation"].plan_explanation.explanation_source == "deterministic_fallback"
    assert variants["direction"].plan_explanation.explanation_source == "deterministic_fallback"
    grad_codes = {r.code for r in variants["graduation"].recommendations}
    dir_codes = {r.code for r in variants["direction"].recommendations}
    assert grad_codes != dir_codes


def test_phase3_explain_selected_bundle_skips_search_and_validates(monkeypatch):
    catalog = _phase2_catalog()
    search_calls = 0
    real_search = recommendation_service._select_optimal_bundle

    def spy_search(*args, **kwargs):
        nonlocal search_calls
        search_calls += 1
        return real_search(*args, **kwargs)

    monkeypatch.setattr(recommendation_service, "_select_optimal_bundle", spy_search)

    req = RecommendationRequest(
        program_id="phase2_demo",
        passed_course_codes=["A"],
        max_credits=9,
        language="en",
    )
    explanation = explain_selected_bundle(catalog, req, ["B", "E"])
    assert search_calls == 0
    assert isinstance(explanation, PlanExplanation)
    assert explanation.explanation_source == "deterministic_fallback"
    assert "2 courses" in explanation.headline

    with pytest.raises(ValueError):
        explain_selected_bundle(catalog, req, ["UNKNOWN999"])
    # C usually follows B: the student may take it ahead, unless it is an internship.
    assert explain_selected_bundle(catalog, req, ["C"])
    next(c for c in catalog.courses if c.code == "C").name = "Thực tập C"
    with pytest.raises(ValueError):
        explain_selected_bundle(catalog, req, ["C"])  # B not completed or in bundle


def test_phase3_language_en_deterministic_llm_guardrails_and_cache_isolation():
    catalog = _phase2_catalog()
    req_en = RecommendationRequest(
        program_id="phase2_demo",
        passed_course_codes=["A"],
        max_credits=6,
        credit_tolerance=0,
        include_narrative=False,
        language="en",
    )
    det_en = recommend(catalog, req_en)
    assert det_en.plan_explanation is not None
    assert "Recommended" in det_en.plan_explanation.headline
    assert any("unverified" in c.lower() for c in det_en.plan_explanation.caveats)

    # Mocked LLM prompt in English + VI/EN cache isolation.
    seen_prompts: list[str] = []

    def bilingual_provider(prompt: str) -> dict:
        seen_prompts.append(prompt)
        if "natural English explanation" in prompt:
            return {
                "headline": "Balanced AI & Core Bundle (B, E)",
                "bundle_rationale": "Pairs core course B with AI elective E within 6 credits.",
                "highlights": ["Supports machine learning focus."],
                "caveats": [],
            }
        return {
            "headline": "Tổ hợp cân bằng B và E",
            "bundle_rationale": "Kết hợp môn nền tảng B và môn tự chọn E trong 6 tín chỉ.",
            "highlights": ["Phù hợp định hướng học máy."],
            "caveats": [],
        }

    explainer = LLMPlanExplainer(provider=bilingual_provider)
    res_vi = recommend(
        catalog,
        RecommendationRequest(
            program_id="phase2_demo",
            passed_course_codes=["A"],
            max_credits=6,
            credit_tolerance=0,
            include_narrative=True,
            language="vi",
        ),
        plan_explainer=explainer,
    )
    res_en = recommend(
        catalog,
        RecommendationRequest(
            program_id="phase2_demo",
            passed_course_codes=["A"],
            max_credits=6,
            credit_tolerance=0,
            include_narrative=True,
            language="en",
        ),
        plan_explainer=explainer,
    )
    assert len(seen_prompts) == 2  # Distinct cache keys for VI vs EN
    assert res_vi.plan_explanation.explanation_source == "llm_grounded"
    assert res_en.plan_explanation.explanation_source == "llm_grounded"
    assert "Tổ hợp" in res_vi.plan_explanation.headline
    assert "Balanced AI" in res_en.plan_explanation.headline

    # Repeated EN call hits cache without invoking provider again.
    res_en_cached = recommend(
        catalog,
        RecommendationRequest(
            program_id="phase2_demo",
            passed_course_codes=["A"],
            max_credits=6,
            credit_tolerance=0,
            include_narrative=True,
            language="en",
        ),
        plan_explainer=explainer,
    )
    assert len(seen_prompts) == 2
    assert res_en_cached.plan_explanation.headline == res_en.plan_explanation.headline

    # Guardrail test in EN: forbidden phrase triggers fallback to deterministic EN.
    def unsafe_en_provider(_prompt: str) -> dict:
        return {
            "headline": "Guaranteed plan",
            "bundle_rationale": "Course B is guaranteed to open and guaranteed to pass.",
            "highlights": ["Easy A"],
            "caveats": [],
        }

    unsafe_explainer = LLMPlanExplainer(provider=unsafe_en_provider)
    guarded = recommend(
        catalog,
        RecommendationRequest(
            program_id="phase2_demo",
            passed_course_codes=["A"],
            max_credits=6,
            credit_tolerance=0,
            include_narrative=True,
            language="en",
        ),
        plan_explainer=unsafe_explainer,
    )
    assert guarded.plan_explanation.explanation_source == "deterministic_fallback"
    assert "Recommended" in guarded.plan_explanation.headline


# ---------------------------------------------------------------------------
# Phase 4: study_intent_state persistence + New Academic API routes
# ---------------------------------------------------------------------------


def test_phase4_study_intent_state_persists_and_enforces_security(monkeypatch, tmp_path):
    state_file = tmp_path / "study_intent_state.json"
    monkeypatch.setenv("STUDY_INTENT_STATE_PATH", str(state_file))
    ctx_key = "rev-" + "a" * 60

    session_a = SimpleNamespace(session_id="session-alpha")
    version, initial = study_intent_state.begin(session_a, ctx_key)
    assert version == 0
    assert initial.questions == []

    updated = StudyIntentState(
        values={"target_credits": 15, "interest_topics": ["machine_learning"]},
        field_sources={"target_credits": "text_rule", "interest_topics": "text_rule"},
    )
    new_version = study_intent_state.commit(session_a, ctx_key, version, updated)
    assert new_version == 1
    assert state_file.is_file()

    # Fresh session object with the same session_id restores persisted state.
    session_b = SimpleNamespace(session_id="session-alpha")
    restored_ver, restored_state = study_intent_state.begin(session_b, ctx_key)
    assert restored_ver == 1
    assert restored_state.values == {"target_credits": 15, "interest_topics": ["machine_learning"]}

    shared = study_intent_state.read_shared(SimpleNamespace(session_id="session-alpha"), ctx_key)
    assert shared is not None
    assert shared["version"] == 1
    assert shared["state"].values["target_credits"] == 15

    # Security check: no session_id + has_history=True forces clarification.
    anon = SimpleNamespace(session_id=None)
    assert study_intent_state.read_shared(anon, ctx_key) is None
    anon_ver, anon_state = study_intent_state.begin(anon, ctx_key, has_history=True)
    assert anon_ver == 0
    assert any(q.startswith("context:") for q in anon_state.questions)
    resolved = resolve_study_intent(
        "gợi ý môn học",
        _phase2_catalog(),
        previous_state=anon_state,
    )
    assert resolved.diagnostics.status == "needs_clarification"


def test_phase4_academic_endpoints_require_authentication(client):  # noqa: F811
    assert client.post("/me/recommendations/variants", json={"program_id": "khdl"}).status_code == 401
    assert (
        client.post(
            "/me/recommendations/explain",
            json={"program_id": "khdl", "course_codes": ["MAT2505"]},
        ).status_code
        == 401
    )
    assert client.get("/me/study-intent?program_id=khdl").status_code == 401


def test_phase4_api_variants_explain_study_intent_base_plans_and_improvements(
    client, ready_context, monkeypatch, tmp_path  # noqa: F811
):
    monkeypatch.setenv("STUDY_INTENT_STATE_PATH", str(tmp_path / "api_intent.json"))

    # 1. GET /me/study-intent before advisor chat -> shared_intent is None.
    intent_before = client.get("/me/study-intent?program_id=khdl")
    assert intent_before.status_code == 200
    assert intent_before.json()["shared_intent"] is None

    # 2. Advisor chat persists study intent; GET /me/study-intent returns it.
    chat_resp = client.post(
        "/me/advisor/chat",
        json={
            "program_id": "khdl",
            "expected_revision": ready_context["revision"],
            "message": "Tối đa 15 tín chỉ học máy",
        },
    )
    assert chat_resp.status_code == 200, chat_resp.text
    assert chat_resp.json()["intent_version"] == 1

    intent_after = client.get("/me/study-intent?program_id=khdl")
    assert intent_after.status_code == 200
    shared = intent_after.json()["shared_intent"]
    assert shared is not None
    assert shared["version"] == 1
    assert shared["state"]["values"]["target_credits"] == 15

    # 3. POST /me/recommendations/variants returns 3 variants cleanly.
    var_resp = client.post(
        "/me/recommendations/variants",
        json={
            "program_id": "khdl",
            "expected_revision": ready_context["revision"],
            "max_credits": 12,
            "limit": 5,
            "language": "en",
        },
    )
    assert var_resp.status_code == 200, var_resp.text
    var_data = var_resp.json()
    assert var_data["context_revision"] == ready_context["revision"]
    assert set(var_data["variants"].keys()) == {"balanced", "graduation", "direction"}
    for variant_payload in var_data["variants"].values():
        assert "Recommended" in variant_payload["plan_explanation"]["headline"]
        for item in variant_payload["recommendations"]:
            assert isinstance(item["match_score_pct"], int)
            assert 0 <= item["match_score_pct"] <= 100

    # 4. POST /me/recommendations/explain validates and explains selected courses.
    explain_resp = client.post(
        "/me/recommendations/explain",
        json={
            "program_id": "khdl",
            "expected_revision": ready_context["revision"],
            "course_codes": ["MAT2505", "MAT2400"],
            "language": "en",
        },
    )
    assert explain_resp.status_code == 200, explain_resp.text
    exp_payload = explain_resp.json()["plan_explanation"]
    assert exp_payload["explanation_source"] == "deterministic_fallback"
    assert "2 courses" in exp_payload["headline"]

    ahead_body = {
        "program_id": "khdl",
        "expected_revision": ready_context["revision"],
        "course_codes": ["AND101"],  # requires MAT2400
    }
    # An ordinary course may be taken ahead; an internship may not.
    assert client.post("/me/recommendations/explain", json=ahead_body).status_code == 200
    reviewed = academic.load_catalog

    def with_internship(program_id):
        catalog = reviewed(program_id).model_copy(deep=True)
        next(c for c in catalog.courses if c.code == "AND101").name = "Thực tập AND101"
        return catalog

    with monkeypatch.context() as patch:
        patch.setattr(academic, "load_catalog", with_internship)
        # The renamed course changes the catalogue, so the context has a new revision.
        changed = client.get("/me/academic-context?program_id=khdl").json()
        bad_explain = client.post("/me/recommendations/explain",
                                  json={**ahead_body, "expected_revision": changed["revision"]})
        assert bad_explain.status_code == 422, bad_explain.text

    # 5. POST /me/recommendations with base_plan_ids + include_improvements.
    # ready_context has PHI1006 graded 'D' (improvable!) and MAT2505 eligible (unlocks THESIS101).
    monkeypatch.setattr(
        academic.plans,
        "list_plans",
        lambda _principal: [
            {
                "id": "plan-in-progress-1",
                "program_id": "khdl_7460108_2022",
                "course_codes": ["MAT2505"],
                "needs_review": True,
            }
        ],
    )
    sel_ctx = client.get(
        "/me/academic-context?program_id=khdl"
        "&selected_track_id=synthetic_track&selected_graduation_path_id=thesis"
    ).json()
    rec_resp = client.post(
        "/me/recommendations",
        json={
            "program_id": "khdl",
            "expected_revision": sel_ctx["revision"],
            "selected_track_id": "synthetic_track",
            "selected_graduation_path_id": "thesis",
            "base_plan_ids": ["plan-in-progress-1"],
            "include_improvements": True,
            "pinned_course_codes": ["PHI1006"],
            "max_credits": 15,
            "limit": 6,
        },
    )
    assert rec_resp.status_code == 200, rec_resp.text
    rec_data = rec_resp.json()
    rec_by_code = {item["code"]: item for item in rec_data["recommendations"]}
    assert "MAT2505" not in rec_by_code  # excluded as in-progress from base plan
    assert "PHI1006" in rec_by_code
    assert rec_by_code["PHI1006"]["is_improvement"] is True
    assert rec_by_code["PHI1006"]["is_pinned"] is True
    assert any("kế hoạch học kỳ" in w.lower() for w in rec_data["warnings"])
    assert any("MAT2505" in w and "đang học" in w.lower() for w in rec_data["warnings"])


# ---------------------------------------------------------------------------
# Stage 2/3 Regressions: Track Isolation, F-Retake Dominance, NLP, EN Parity, Validation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("program_id", "selected_track", "unselected_track", "graduation_path"),
    [
        ("toan_hoc_7460101_2022", "V.2.1", "V.2.2", "V.3.1"),
        ("toan_tin_7460117_2022", "V.2.1", "V.2.2", "V.3.1"),
    ],
)
def test_stage2_multitrack_choice_group_quota_isolation(
    program_id: str,
    selected_track: str,
    unselected_track: str,
    graduation_path: str,
):
    catalogs = load_hus_catalogs()
    catalog = catalogs[program_id]

    unselected_only_codes = sorted(
        c.code
        for c in catalog.courses
        if unselected_track in c.choice_group_ids
        and selected_track not in c.choice_group_ids
    )
    assert unselected_only_codes

    baseline_progress = calculate_progress(catalog, set(), selected_track, graduation_path)
    baseline_sel_group = next(g for g in baseline_progress.choice_groups if g.id == selected_track)

    after_progress = calculate_progress(
        catalog, set(unselected_only_codes), selected_track, graduation_path
    )
    after_sel_group = next(g for g in after_progress.choice_groups if g.id == selected_track)
    assert after_sel_group.earned_credits == baseline_sel_group.earned_credits
    assert after_sel_group.remaining_credits == baseline_sel_group.remaining_credits
    assert (after_sel_group.remaining_credits or 0) > 0

    res = recommend(
        catalog,
        RecommendationRequest(
            program_id=program_id,
            passed_course_codes=unselected_only_codes,
            max_credits=20,
            credit_tolerance=2,
            limit=10,
            selected_track_id=selected_track,
            selected_graduation_path_id=graduation_path,
        ),
    )
    course_by_code = {c.code: c for c in catalog.courses}
    for item in res.recommendations:
        course = course_by_code[item.code]
        if course.choice_group_ids:
            assert not (
                unselected_track in course.choice_group_ids
                and selected_track not in course.choice_group_ids
            )


def test_stage2_f_retake_dominates_high_fit_improvement_and_electives_across_variants():
    catalog = _phase2_catalog()
    for c in catalog.courses:
        if c.code == "D_IMP":
            c.topics = ["machine_learning"]
            c.career_paths = ["ai_engineer"]

    req = RecommendationRequest(
        program_id="phase2_demo",
        passed_course_codes=["A", "D_IMP"],
        failed_course_codes=["F_REQ"],
        improvement_course_codes=["D_IMP"],
        include_improvements=True,
        excluded_course_codes=["B"],
        max_credits=3,
        credit_tolerance=0,
        limit=5,
        goal="học máy trí tuệ nhân tạo",
        preference=StructuredPreference(
            interest_topics=["machine_learning"],
            career_paths=["ai_engineer"],
        ),
    )
    variants = recommend_variants(catalog, req, VARIANT_WEIGHT_PRESETS, primary_variant="balanced")
    assert set(variants.keys()) == {"balanced", "graduation", "direction"}
    for name, v_res in variants.items():
        assert [item.code for item in v_res.recommendations] == ["F_REQ"], (
            f"Expected F_REQ to dominate in variant '{name}', got {[r.code for r in v_res.recommendations]}"
        )
        assert v_res.recommendations[0].is_retake is True

    # With room for 2 courses, F-retake still strictly outranks high-fit D/D+ improvement and elective E.
    wider_variants = recommend_variants(
        catalog,
        req.model_copy(update={"max_credits": 6}),
        VARIANT_WEIGHT_PRESETS,
        primary_variant="balanced",
    )
    for name, v_res in wider_variants.items():
        by_code = {item.code: item for item in v_res.recommendations}
        assert "F_REQ" in by_code, f"Missing F_REQ in variant '{name}'"
        for rival in ("D_IMP", "E"):
            if rival in by_code:
                assert by_code["F_REQ"].rank < by_code[rival].rank
                assert by_code["F_REQ"].score > by_code[rival].score


def test_stage2_nlp_short_tokens_and_applied_math_orientation_guard():
    pref_ml = extract_structured_preference("Mình muốn học ml, nlp và cv")
    assert "machine_learning" in pref_ml.interest_topics
    assert "natural_language_processing" in pref_ml.interest_topics
    assert "computer_vision" in pref_ml.interest_topics

    pref_sec = extract_structured_preference("Định hướng an toàn thông tin")
    assert "cybersecurity" in pref_sec.interest_topics

    pref_applied_math = extract_structured_preference("Định hướng toán ứng dụng")
    assert pref_applied_math.orientation != "practice"

    pref_practice = extract_structured_preference("Muốn học các môn thiên về thực hành")
    assert pref_practice.orientation == "practice"


def test_stage2_full_en_parity_advisory_explanation_and_compressed_context():
    catalog = _phase2_catalog()
    thesis_course = Course(
        code="MAT4099",
        name="Khóa luận tốt nghiệp",
        credits=10,
        block="graduation",
        requirement_type="graduation",
        graduation_path_ids=["V.3.1"],
        prerequisite_status="verified",
        source_status="verified",
    )
    catalog.courses.append(thesis_course)
    course_by_code = {c.code: c for c in catalog.courses}
    ctx = compute_transcript_context(
        catalog,
        {"A", "B", "D_IMP", "F_REQ"},
        failed_codes=set(),
        cumulative_gpa4=2.35,
    )

    vi_markers = (
        "tích lũy",
        "khóa luận",
        "tốt nghiệp",
        "học phần",
        "tín chỉ",
        "đủ điều kiện",
        "chiến lược",
        "chien luoc:",
        "tin chi:",
        "trang thai:",
        "muc tieu sv",
        "mon khac",
    )

    advisory = gpa_thesis_advisory(ctx, thesis_min_gpa4=2.7, language="en")
    assert advisory is not None
    assert "gpa" in advisory.lower()
    assert "thesis" in advisory.lower()
    assert not any(m in advisory.lower() for m in vi_markers)

    res_en = recommend(
        catalog,
        RecommendationRequest(
            program_id="phase2_demo",
            passed_course_codes=["A", "B"],
            max_credits=6,
            credit_tolerance=0,
            language="en",
            goal="machine learning and data modeling",
        ),
        cumulative_gpa4=2.35,
    )
    det_exp = build_deterministic_plan_explanation(
        catalog,
        res_en.recommendations,
        course_by_code,
        res_en.preference,
        ctx,
        target_credits=6,
        selected_credits=res_en.selected_credits,
        warnings=[advisory],
        language="en",
    )
    exp_blob = " ".join(
        [det_exp.headline, det_exp.bundle_rationale, *det_exp.highlights, *det_exp.caveats]
    ).lower()
    assert "recommended" in det_exp.headline.lower()
    assert not any(m in exp_blob for m in vi_markers)

    compressed = compress_plan_context(
        catalog,
        res_en.recommendations,
        course_by_code,
        res_en.preference,
        ctx,
        target_credits=6,
        selected_credits=res_en.selected_credits,
        language="en",
    )
    assert compressed.compact_text.strip()
    assert not any(m in compressed.compact_text.lower() for m in vi_markers)


def test_stage2_strict_include_improvements_rejects_string_yes():
    with pytest.raises(ValidationError):
        RecommendationRequest(program_id="phase2_demo", include_improvements="yes")  # type: ignore[arg-type]

    assert RecommendationRequest(program_id="phase2_demo", include_improvements=True).include_improvements is True
    assert RecommendationRequest(program_id="phase2_demo", include_improvements=False).include_improvements is False


# ---------------------------------------------------------------------------
# Phase 5: Quantitative Evaluation Harness
# ---------------------------------------------------------------------------


def test_phase5_evaluation_harness_passes_constraints_and_all_4_graduation_sims():
    report = run_evaluation()

    assert report["total_personas"] == 32
    assert report["hard_constraint_pass_rate"] == 1.0
    assert report["retake_recall"] >= 0.9
    assert report["pin_adherence_rate"] == 1.0
    assert report["improvement_recall"] >= 0.9
    assert report["variant_diversity_rate"] > 0.0

    # 5-axis quantitative scorecard & 4 university years x 4 verified HUS majors matrix.
    assert report["all_axes_passed"] is True
    goal_fit = report["axes"]["preference_personalization"]["metrics"]
    assert 0.95 <= goal_fit["goal_fit_ratio"] <= 1.0
    assert goal_fit["goal_fit_avg"] <= goal_fit["goal_fit_max"] + 1e-9
    assert 0.0 < report["overall_5axis_score"] <= 1.0
    assert set(report["axes"].keys()) == set(EVALUATION_AXES)
    for axis_key in EVALUATION_AXES:
        axis = report["axes"][axis_key]
        assert axis["passed"] is True
        assert 0.0 <= axis["score"] <= 1.0

    assert set(report["by_major"].keys()) == set(EXPECTED_HUS_PROGRAMS)
    assert set(report["by_year"].keys()) == set(YEAR_KEYS)
    assert set(report["matrix_4x4"].keys()) == set(EXPECTED_HUS_PROGRAMS)
    for pid in EXPECTED_HUS_PROGRAMS:
        assert set(report["matrix_4x4"][pid].keys()) == set(YEAR_KEYS)
        for yk in YEAR_KEYS:
            cell = report["matrix_4x4"][pid][yk]
            assert cell["persona_count"] == 2
            assert cell["hard_constraint_pass_rate"] == 1.0
            assert cell["passed"] is True

    sims = report["multi_term_graduation_sim"]
    assert set(sims.keys()) == set(EXPECTED_HUS_PROGRAMS)
    for pid in EXPECTED_HUS_PROGRAMS:
        sim = sims[pid]
        assert sim["deadlocked"] is False
        assert sim["remaining_credits"] == 0
        assert sim["graduation_requirements_met"] is True
        assert sim["all_terms_prereq_valid"] is True
        assert 1 <= sim["terms_taken"] <= 12

    grad_matrix = report["multi_term_graduation_matrix"]
    assert len(grad_matrix) == 8
    for pid in EXPECTED_HUS_PROGRAMS:
        for path_id in ("V.3.1", "V.3.2"):
            key = f"{pid}__{path_id}"
            assert key in grad_matrix
            entry = grad_matrix[key]
            assert entry["deadlocked"] is False
            assert entry["graduation_requirements_met"] is True
            assert entry["remaining_credits"] == 0
            assert entry["unmet_active_choice_groups"] == []
            assert entry["unpassed_required_courses"] == []
            assert entry["all_terms_prereq_valid"] is True
            assert 1 <= entry["terms_taken"] <= 12

    blockers = report["known_source_blockers"]
    assert any(
        b["program_id"] == "toan_hoc_7460101_2022"
        and b["course_code"] == "MAT3423"
        and b["prerequisite_status"] == "unknown"
        for b in blockers
    )

    perf = report["performance"]
    assert perf["avg_variants_ms"] > 0
    assert perf["avg_3x_recommend_ms"] > 0
    assert perf["variants_vs_3x_speedup"] > 0
