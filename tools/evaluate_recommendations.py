"""Comprehensive 5-axis quantitative evaluation harness for the HUS recommendation engine.

Evaluates all 4 verified HUS curriculum catalogs across 4 university years (4x4 matrix,
32 Golden Personas, 8 per major / 2 per year per major) on 5 quantitative axes:
  1. Hard Constraints & Academic Policy Compliance
  2. Academic Progression & Graduation Readiness (incl. 12-term simulation & 8-path matrix)
  3. Preference Fit, Variant Diversity & Bilingual Personalization
  4. Credit Budget & Workload Efficiency
  5. Explainability & Ranking Integrity

Usage:
    python -m tools.evaluate_recommendations
    python -m tools.evaluate_recommendations --json
    python -m tools.evaluate_recommendations --output report.json
"""

from __future__ import annotations

import argparse
import inspect
import json
import math
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app import catalog as catalog_module
from app.config import PROJECT_ROOT
from app.models import (
    Catalog,
    Course,
    RankingWeights,
    RecommendationRequest,
    RecommendationResponse,
)
from app.progress import calculate_progress, counts_toward_total
from app.recommendation.explanation import compress_plan_context
from app.recommendation.scoring import (
    compute_transcript_context,
    early_thesis_reason,
    pref_fit_score,
    stage_alignment_factor,
)
from app.rules import _prepare_selection_context, evaluate_eligibility
from app.services.recommendation_service import recommend, recommend_variants
from app.services.study_intent_service import resolve_study_intent
from database.hus_db.catalog_builder import build_catalogs
from tools.goal_fit_ceiling import CeilingCourse, best_fit_sums, pooled_maximum

EXPECTED_HUS_PROGRAMS: tuple[str, ...] = (
    "khdl_7460108_2022",
    "khmtt_7480113qtd_2022",
    "toan_hoc_7460101_2022",
    "toan_tin_7460117_2022",
)

UNIVERSITY_YEARS: tuple[int, ...] = (1, 2, 3, 4)
YEAR_KEYS: tuple[str, ...] = tuple(f"year_{y}" for y in UNIVERSITY_YEARS)
EVALUATION_AXES: tuple[str, ...] = (
    "hard_constraints",
    "academic_progression",
    "preference_personalization",
    "budget_workload",
    "explainability_integrity",
)

# The product's pooled goal fit must reach this share of the best achievable value.
MIN_GOAL_FIT_RATIO = 0.95

VARIANT_WEIGHT_PRESETS: dict[str, RankingWeights] = {
    "balanced": RankingWeights(
        topic=0.245,
        keyword=0.14,
        course_type=0.245,
        workload=0.07,
        orientation=0.1,
        difficulty=0.1,
        career=0.1,
    ),
    "graduation": RankingWeights(
        topic=0.05,
        keyword=0.05,
        course_type=0.78,
        workload=0.03,
        orientation=0.03,
        difficulty=0.03,
        career=0.03,
    ),
    "direction": RankingWeights(
        topic=0.455,
        keyword=0.175,
        course_type=0.035,
        workload=0.035,
        orientation=0.1,
        difficulty=0.1,
        career=0.1,
    ),
}

_PROGRAM_ALIAS: dict[str, str] = {
    "khdl_7460108_2022": "khdl",
    "khmtt_7480113qtd_2022": "khmtt",
    "toan_hoc_7460101_2022": "toan_hoc",
    "toan_tin_7460117_2022": "toan_tin",
}


@dataclass(frozen=True)
class GoldenPersona:
    """Representative student profile used for 5-axis quantitative evaluation."""

    persona_id: str
    program_id: str
    label: str
    stage: str
    request: RecommendationRequest
    year: int = 1
    cumulative_gpa4: float | None = None
    flexible_for_diversity: bool = False
    prioritize_improvements: bool = False
    expect_thesis_warning: bool = False
    expected_unlocked_codes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def year_key(self) -> str:
        return f"year_{self.year}"


def _verify_catalog_copy(catalog: Catalog) -> Catalog:
    """Return an in-memory verified copy of a catalog for offline evaluation."""
    copy = catalog.model_copy(deep=True)
    copy.program.catalog_status = "verified"
    for course in copy.courses:
        course.source_status = "verified"
        if course.prerequisite_status == "draft_unverified":
            course.prerequisite_status = "verified"
    return copy


def load_hus_catalogs() -> dict[str, Catalog]:
    """Load all 4 real HUS catalogs offline via app.catalog with hus_source fallback."""
    loaded = catalog_module.list_catalogs(catalog_module.DATA_ROOT)
    by_id = {c.program.program_id: c for c in loaded}

    has_all_real = all(
        pid in by_id and len(by_id[pid].courses) >= 50
        for pid in EXPECTED_HUS_PROGRAMS
    )
    if not has_all_real:
        source_path = PROJECT_ROOT / "database" / "data" / "hus_source.json"
        bundle = json.loads(source_path.read_text(encoding="utf-8"))
        for cat in build_catalogs(bundle):
            by_id[cat.program.program_id] = cat

    return {
        pid: _verify_catalog_copy(by_id[pid])
        for pid in EXPECTED_HUS_PROGRAMS
        if pid in by_id
    }


def default_selection_for_catalog(
    catalog: Catalog,
    *,
    track_index: int = 0,
    path_index: int = 0,
) -> tuple[str | None, str | None]:
    """Choose a valid (track_id, path_id) pair respecting track/path compatibility."""
    track_id: str | None = None
    if catalog.program.track_selection.mode == "exactly_one_track":
        tracks = catalog.program.track_selection.tracks
        if tracks:
            track_id = tracks[min(track_index, len(tracks) - 1)].id

    path_id: str | None = None
    if catalog.program.graduation_selection.mode == "exactly_one_path":
        compatible = [
            p
            for p in catalog.program.graduation_selection.paths
            if not p.allowed_track_ids or (track_id in p.allowed_track_ids)
        ]
        if compatible:
            path_id = compatible[min(path_index, len(compatible) - 1)].id

    return track_id, path_id


def _validate_bundle_hard_constraints(
    catalog: Catalog,
    request: RecommendationRequest,
    response: RecommendationResponse,
) -> list[str]:
    """Verify every hard academic constraint on a RecommendationResponse."""
    violations: list[str] = []
    course_by_code = {c.code: c for c in catalog.courses}
    passed = set(request.passed_course_codes)
    in_progress = set(request.in_progress_course_codes) - passed
    excluded = set(request.excluded_course_codes)
    improvement = set(request.improvement_course_codes) & passed

    rec_codes = [r.code for r in response.recommendations]
    rec_set = set(rec_codes)
    if len(rec_codes) != len(rec_set):
        violations.append("duplicate_course_codes")

    bad_retakes = (rec_set & passed) - improvement
    if bad_retakes:
        violations.append(f"retake_passed_without_improvement:{sorted(bad_retakes)}")

    if rec_set & in_progress:
        violations.append(f"recommended_in_progress:{sorted(rec_set & in_progress)}")

    if rec_set & excluded:
        violations.append(f"recommended_excluded:{sorted(rec_set & excluded)}")

    if response.target_credits is not None:
        upper = min(30, response.target_credits + response.credit_tolerance)
        if response.selected_credits > upper:
            violations.append(f"credit_budget_exceeded:{response.selected_credits}>{upper}")

    if len(response.recommendations) > request.limit:
        violations.append(f"limit_exceeded:{len(response.recommendations)}>{request.limit}")

    _, _, selected_track_groups, all_track_groups, _, _, selected_path_courses, all_path_courses = (
        _prepare_selection_context(
            catalog,
            request.selected_track_id,
            request.selected_graduation_path_id,
        )
    )

    effective_passed = passed | in_progress
    summed_credits = 0
    for code in rec_codes:
        course = course_by_code.get(code)
        if course is None:
            violations.append(f"unknown_course:{code}")
            continue
        summed_credits += course.credits
        if not counts_toward_total(catalog, course):
            violations.append(f"non_counting_course:{code}")
        if request.selected_track_id and course.choice_group_ids:
            track_groups = set(course.choice_group_ids) & all_track_groups
            if track_groups and not (track_groups & selected_track_groups):
                violations.append(f"unselected_track_course:{code}")
        if (
            request.selected_graduation_path_id
            and code in all_path_courses
            and code not in selected_path_courses
        ):
            violations.append(f"unselected_graduation_path_course:{code}")
        if code in improvement:
            continue
        for clause in course.prerequisites:
            if any(req in effective_passed for req in clause):
                continue
            # Co-enrollment depth <= 1: at least one option in `rec_set` whose own prereqs are in `effective_passed`.
            co_ok = False
            for req in clause:
                if req not in rec_set:
                    continue
                req_course = course_by_code.get(req)
                if req_course and all(
                    any(r2 in effective_passed for r2 in c2)
                    for c2 in req_course.prerequisites
                ):
                    co_ok = True
                    break
            if not co_ok:
                violations.append(f"invalid_prerequisite_or_depth:{code}:{clause}")

    if response.selected_credits != summed_credits:
        violations.append(f"credit_sum_mismatch:{response.selected_credits}!={summed_credits}")

    return violations


def _build_term_snapshots(
    catalog: Catalog,
    track_id: str | None,
    path_id: str | None,
    *,
    max_term: int = 8,
) -> dict[int, set[str]]:
    """Collect realistic cumulative passed sets at terms 0..max_term via deterministic progression."""
    snapshots: dict[int, set[str]] = {0: set()}
    passed: set[str] = set()
    for term in range(1, max_term + 1):
        prog = calculate_progress(catalog, passed, track_id, path_id)
        rem = prog.total.remaining_credits or 0
        if rem == 0:
            snapshots[term] = set(passed)
            continue
        res = recommend(
            catalog,
            RecommendationRequest(
                program_id=catalog.program.program_id,
                passed_course_codes=sorted(passed),
                max_credits=20,
                credit_tolerance=2,
                limit=10,
                target_remaining_terms=max(1, math.ceil(rem / 20)),
                selected_track_id=track_id,
                selected_graduation_path_id=path_id,
            ),
        )
        passed = passed | {r.code for r in res.recommendations}
        snapshots[term] = set(passed)
    return snapshots


def _snapshots_from_sim(sim_entry: dict[str, Any], *, max_term: int = 8) -> dict[int, set[str]]:
    """Reconstruct cumulative term snapshots 0..max_term from a multi-term graduation simulation."""
    snapshots: dict[int, set[str]] = {0: set()}
    passed: set[str] = set()
    history_by_term = {int(row["term"]): list(row["courses"]) for row in sim_entry.get("term_history", [])}
    for term in range(1, max_term + 1):
        passed = passed | set(history_by_term.get(term, ()))
        snapshots[term] = set(passed)
    return snapshots


def _major_topic_goal(program_id: str) -> str:
    if program_id == "khdl_7460108_2022":
        return "khoa học dữ liệu, học máy và thống kê"
    if program_id == "khmtt_7480113qtd_2022":
        return "trí tuệ nhân tạo, học máy và công nghệ phần mềm"
    if program_id == "toan_hoc_7460101_2022":
        return "giải tích, đại số và tối ưu hóa"
    return "tính toán khoa học, xác suất thống kê và học máy"


def _major_y1_hk2_abbrev_goal(program_id: str) -> str:
    if program_id == "khdl_7460108_2022":
        return "Học kỳ 2 năm nhất, tập trung lập trình, giải tích, đại số và định hướng ml, nlp"
    if program_id == "khmtt_7480113qtd_2022":
        return "Học kỳ 2 năm nhất, tập trung lập trình, giải tích, đại số và quan tâm cv, ml, an toàn thông tin"
    if program_id == "toan_hoc_7460101_2022":
        return "Học kỳ 2 năm nhất, tập trung giải tích, đại số, xác suất và định hướng toán ứng dụng"
    return "Học kỳ 2 năm nhất, tập trung lập trình, giải tích, đại số và quan tâm ml, an toàn thông tin, toán ứng dụng"


def _major_y3_en_goal(program_id: str) -> str:
    if program_id == "khdl_7460108_2022":
        return "machine learning, nlp and data modeling"
    if program_id == "khmtt_7480113qtd_2022":
        return "machine learning, nlp and data modeling"
    if program_id == "toan_hoc_7460101_2022":
        return "mathematical analysis"
    return "applied computing and optimization"


def _find_unlocker_and_dependent(
    catalog: Catalog,
    passed: set[str],
    track_id: str | None,
    path_id: str | None,
) -> tuple[str | None, list[str]]:
    elig = evaluate_eligibility(catalog, passed, 20, track_id, path_id)
    for ec in elig.eligible_courses:
        if not counts_toward_total(catalog, ec):
            continue
        deps = [
            b.code
            for b in elig.blocked_courses
            if b.reasons
            and all(r.kind == "missing_prerequisites" for r in b.reasons)
            and any(ec.code in cl for r in b.reasons for cl in r.missing_prerequisites)
        ]
        if deps:
            return ec.code, deps
    return None, []


def _find_eligible_retake_candidates(
    catalog: Catalog,
    passed: set[str],
    track_id: str | None,
    path_id: str | None,
    *,
    exclude_codes: set[str] | None = None,
) -> list[Course]:
    exclude = exclude_codes or set()
    elig = evaluate_eligibility(catalog, passed, 20, track_id, path_id)
    return [
        c
        for c in elig.eligible_courses
        if counts_toward_total(catalog, c)
        and c.code not in exclude
        and c.requirement_type == "required"
    ]


def build_golden_personas(
    catalogs: dict[str, Catalog],
    *,
    default_sims: dict[str, dict[str, Any]] | None = None,
) -> list[GoldenPersona]:
    """Construct 32 realistic Golden Personas covering 4 university years x 4 verified HUS majors (2/year/major)."""
    personas: list[GoldenPersona] = []

    for pid in EXPECTED_HUS_PROGRAMS:
        catalog = catalogs[pid]
        alias = _PROGRAM_ALIAS.get(pid, pid)
        track_id, path_id = default_selection_for_catalog(catalog, track_index=0, path_index=0)
        alt_track_id, alt_path_id = default_selection_for_catalog(catalog, track_index=1, path_index=1)
        if default_sims and pid in default_sims:
            snaps = _snapshots_from_sim(default_sims[pid], max_term=8)
        else:
            snaps = _build_term_snapshots(catalog, track_id, path_id, max_term=8)
        course_by_code = {c.code: c for c in catalog.courses}

        # 1. Year 1 Freshman (0 credits)
        personas.append(
            GoldenPersona(
                persona_id=f"{alias}_01_y1_freshman",
                program_id=pid,
                label=f"{catalog.program.name} — Năm 1 (0 TC)",
                stage="year_1",
                year=1,
                request=RecommendationRequest(
                    program_id=pid,
                    passed_course_codes=[],
                    max_credits=18,
                    credit_tolerance=2,
                    limit=8,
                    target_remaining_terms=8,
                    selected_track_id=track_id,
                    selected_graduation_path_id=path_id,
                    goal="Gợi ý môn học kỳ đầu năm nhất",
                ),
                flexible_for_diversity=False,
            )
        )

        # 2. Year 2 Foundation + Failed F-retake + Mid-semester in_progress unlocking downstream
        t2_passed = set(snaps[2])
        unlocker_code, unlocked_deps = _find_unlocker_and_dependent(catalog, t2_passed, track_id, path_id)
        in_prog = [unlocker_code] if unlocker_code else []
        retake_pool = _find_eligible_retake_candidates(
            catalog, t2_passed, track_id, path_id, exclude_codes=set(in_prog)
        )
        failed_codes = [c.code for c in retake_pool[:2]]
        personas.append(
            GoldenPersona(
                persona_id=f"{alias}_02_y2_retake_inprogress",
                program_id=pid,
                label=f"{catalog.program.name} — Năm 2 (Học lại F + Đang học mở khóa)",
                stage="year_2",
                year=2,
                request=RecommendationRequest(
                    program_id=pid,
                    passed_course_codes=sorted(t2_passed),
                    failed_course_codes=failed_codes,
                    in_progress_course_codes=in_prog,
                    max_credits=18,
                    credit_tolerance=2,
                    limit=7,
                    target_remaining_terms=6,
                    selected_track_id=track_id,
                    selected_graduation_path_id=path_id,
                ),
                expected_unlocked_codes=tuple(unlocked_deps),
            )
        )

        # 3. Year 2/3 Alternate Track/Path + English output (language="en") + Light target
        alt_snaps = (
            snaps
            if (alt_track_id == track_id and alt_path_id == path_id)
            else _build_term_snapshots(catalog, alt_track_id, alt_path_id, max_term=3)
        )
        t3_alt_passed = set(alt_snaps[3])
        personas.append(
            GoldenPersona(
                persona_id=f"{alias}_06_alt_track_en_light",
                program_id=pid,
                label=f"{catalog.program.name} — Năm 2 Track/Path thay thế (English + Tải nhẹ)",
                stage="mid_alt_en",
                year=2,
                request=RecommendationRequest(
                    program_id=pid,
                    passed_course_codes=sorted(t3_alt_passed),
                    max_credits=14,
                    credit_tolerance=2,
                    limit=5,
                    target_remaining_terms=5,
                    selected_track_id=alt_track_id,
                    selected_graduation_path_id=alt_path_id,
                    language="en",
                    goal="Prefer applied computing, data modeling, and mathematical analysis",
                ),
                flexible_for_diversity=True,
            )
        )

        # 4. Year 3 Specialization + NLP topic goal + Pinned & Excluded + Heavy target
        t4_passed = set(snaps[4])
        t4_elig = [
            c
            for c in evaluate_eligibility(catalog, t4_passed, 22, track_id, path_id).eligible_courses
            if counts_toward_total(catalog, c) and c.requirement_type != "graduation"
        ]
        elective_elig = [c for c in t4_elig if c.requirement_type == "elective"]
        pin_candidate = elective_elig[-1].code if elective_elig else (t4_elig[-1].code if t4_elig else None)
        excl_candidate = next(
            (c.code for c in t4_elig if c.code != pin_candidate),
            None,
        )
        personas.append(
            GoldenPersona(
                persona_id=f"{alias}_03_y3_nlp_pin_exclude",
                program_id=pid,
                label=f"{catalog.program.name} — Năm 3 (NLP + Ghim/Loại trừ + Tải nặng)",
                stage="year_3",
                year=3,
                request=RecommendationRequest(
                    program_id=pid,
                    passed_course_codes=sorted(t4_passed),
                    pinned_course_codes=[pin_candidate] if pin_candidate else [],
                    excluded_course_codes=[excl_candidate] if excl_candidate else [],
                    max_credits=22,
                    credit_tolerance=2,
                    limit=8,
                    target_remaining_terms=4,
                    selected_track_id=track_id,
                    selected_graduation_path_id=path_id,
                    goal=_major_topic_goal(pid),
                ),
                flexible_for_diversity=True,
            )
        )

        # 5. Year 4 Graduation / Thesis Eligible (GPA 3.40 >= 2.70)
        thesis_codes = {
            c.code
            for c in catalog.courses
            if path_id and path_id in c.graduation_path_ids
        }
        t6_passed = set(snaps[6]) - thesis_codes
        personas.append(
            GoldenPersona(
                persona_id=f"{alias}_04_y4_thesis_eligible",
                program_id=pid,
                label=f"{catalog.program.name} — Năm 4 (Đủ điều kiện Khóa luận GPA 3.40)",
                stage="year_4_thesis_ok",
                year=4,
                request=RecommendationRequest(
                    program_id=pid,
                    passed_course_codes=sorted(t6_passed),
                    max_credits=20,
                    credit_tolerance=2,
                    limit=6,
                    target_remaining_terms=1,
                    selected_track_id=track_id,
                    selected_graduation_path_id=path_id,
                    goal="Học kỳ cuối hoàn thành khóa luận tốt nghiệp",
                ),
                cumulative_gpa4=3.40,
            )
        )

        # 6. Year 4 Thesis GPA < 2.70 (2.35) + D/D+ GPA improvement candidates (default weights, plain goal)
        t5_passed = set(snaps[5]) - thesis_codes
        improvable_pool = sorted(
            (
                course_by_code[code]
                for code in t5_passed
                if code in course_by_code
                and counts_toward_total(catalog, course_by_code[code])
                and course_by_code[code].requirement_type != "graduation"
                and course_by_code[code].credits <= 4
            ),
            key=lambda c: (c.credits, c.code),
        )
        imp_codes = [c.code for c in improvable_pool[:2]]
        personas.append(
            GoldenPersona(
                persona_id=f"{alias}_05_y4_low_gpa_improvement",
                program_id=pid,
                label=f"{catalog.program.name} — Năm 4 (GPA 2.35 < 2.70 + Cải thiện D/D+)",
                stage="year_4_low_gpa",
                year=4,
                request=RecommendationRequest(
                    program_id=pid,
                    passed_course_codes=sorted(t5_passed),
                    improvement_course_codes=imp_codes,
                    include_improvements=True,
                    max_credits=20,
                    credit_tolerance=2,
                    limit=7,
                    target_remaining_terms=1,
                    selected_track_id=track_id,
                    selected_graduation_path_id=path_id,
                    goal="Cải thiện điểm D/D+ để nâng GPA trước tốt nghiệp",
                ),
                cumulative_gpa4=2.35,
                prioritize_improvements=True,
                expect_thesis_warning=True,
            )
        )

        # 7. Year 1 HK2 early foundation + Vietnamese abbreviation goals (ml, nlp, cv, toán ứng dụng, an toàn thông tin)
        t1_passed = set(snaps[1])
        personas.append(
            GoldenPersona(
                persona_id=f"{alias}_07_y1_hk2_abbrev_goal",
                program_id=pid,
                label=f"{catalog.program.name} — Năm 1 HK2 (Mục tiêu viết tắt VI)",
                stage="year_1_hk2",
                year=1,
                request=RecommendationRequest(
                    program_id=pid,
                    passed_course_codes=sorted(t1_passed),
                    max_credits=18,
                    credit_tolerance=2,
                    limit=8,
                    target_remaining_terms=7,
                    selected_track_id=track_id,
                    selected_graduation_path_id=path_id,
                    goal=_major_y1_hk2_abbrev_goal(pid),
                ),
                flexible_for_diversity=False,
            )
        )

        # 8. Year 3 English mode + EN goal + F-retake vs D/D+ improvement + GPA < 2.70 EN warning
        t4_y3_passed = set(snaps[4]) - thesis_codes
        y3_retake_pool = _find_eligible_retake_candidates(catalog, t4_y3_passed, track_id, path_id)
        if not y3_retake_pool:
            y3_elig_all = evaluate_eligibility(catalog, t4_y3_passed, 20, track_id, path_id).eligible_courses
            y3_retake_pool = [
                c
                for c in y3_elig_all
                if counts_toward_total(catalog, c) and c.requirement_type != "graduation"
            ]
        y3_failed_codes = [c.code for c in y3_retake_pool[:1]]
        y3_imp_pool = sorted(
            (
                course_by_code[code]
                for code in t4_y3_passed
                if code in course_by_code
                and counts_toward_total(catalog, course_by_code[code])
                and course_by_code[code].requirement_type != "graduation"
                and course_by_code[code].credits <= 4
            ),
            key=lambda c: (c.credits, c.code),
        )
        y3_imp_codes = [c.code for c in y3_imp_pool[:2]]
        personas.append(
            GoldenPersona(
                persona_id=f"{alias}_08_y3_en_retake_vs_imp_low_gpa",
                program_id=pid,
                label=f"{catalog.program.name} — Năm 3 (English + F-retake vs D/D+ + GPA 2.45)",
                stage="year_3_en_low_gpa",
                year=3,
                request=RecommendationRequest(
                    program_id=pid,
                    passed_course_codes=sorted(t4_y3_passed),
                    failed_course_codes=y3_failed_codes,
                    improvement_course_codes=y3_imp_codes,
                    include_improvements=True,
                    max_credits=18,
                    credit_tolerance=2,
                    limit=7,
                    target_remaining_terms=3,
                    selected_track_id=track_id,
                    selected_graduation_path_id=path_id,
                    language="en",
                    goal=_major_y3_en_goal(pid),
                ),
                cumulative_gpa4=2.45,
                flexible_for_diversity=True,
                prioritize_improvements=False,
                expect_thesis_warning=True,
            )
        )

    return personas


def _audit_graduation_requirements(
    catalog: Catalog,
    passed: set[str],
    track_id: str | None,
    path_id: str | None,
) -> tuple[Any, list[str], list[str], int]:
    """Return (progress, unmet_active_choice_groups, unpassed_required_courses, grad_path_remaining)."""
    progress = calculate_progress(catalog, passed, track_id, path_id)
    _, _, sel_tg, all_tg, _, _, sel_pc, all_pc = _prepare_selection_context(
        catalog, track_id, path_id
    )
    unmet_groups = [
        g.id
        for g in progress.choice_groups
        if (g.remaining_credits or 0) > 0
        and not (track_id and g.id in all_tg and g.id not in sel_tg)
    ]
    unpassed_req = sorted(
        c.code
        for c in catalog.courses
        if c.requirement_type == "required"
        and counts_toward_total(catalog, c)
        and c.code not in passed
        and not (track_id and set(c.choice_group_ids) & all_tg and not (set(c.choice_group_ids) & sel_tg))
        and not (path_id and c.code in all_pc and c.code not in sel_pc)
    )
    grad_rem = (
        progress.graduation_path.remaining_credits or 0
        if progress.graduation_path is not None
        else 0
    )
    return progress, unmet_groups, unpassed_req, grad_rem


def _simulate_single_graduation_path(
    catalog: Catalog,
    track_id: str | None,
    path_id: str | None,
    *,
    max_terms: int = 12,
    target_credits_per_term: int = 20,
) -> dict[str, Any]:
    """Simulate semester-by-semester progression from 0 credits for one (program, track, path)."""
    pid = catalog.program.program_id
    course_by_code = {c.code: c for c in catalog.courses}
    passed: set[str] = set()
    terms_taken = 0
    deadlocked = False
    all_terms_prereq_valid = True
    term_history: list[dict[str, Any]] = []

    for term in range(1, max_terms + 1):
        progress, unmet_groups, unpassed_req, grad_rem = _audit_graduation_requirements(
            catalog, passed, track_id, path_id
        )
        remaining = progress.total.remaining_credits or 0
        if remaining == 0 and not unmet_groups and not unpassed_req and grad_rem == 0:
            break

        rem_terms = max(1, math.ceil(max(remaining, 1) / target_credits_per_term))
        res = recommend(
            catalog,
            RecommendationRequest(
                program_id=pid,
                passed_course_codes=sorted(passed),
                max_credits=target_credits_per_term,
                credit_tolerance=2,
                limit=10,
                target_remaining_terms=rem_terms,
                selected_track_id=track_id,
                selected_graduation_path_id=path_id,
            ),
        )
        term_codes = [r.code for r in res.recommendations]
        if not term_codes:
            deadlocked = True
            break

        # Confirm co-enrolled courses satisfy prerequisites (depth <= 1) before marking passed.
        term_set = set(term_codes)
        for code in term_codes:
            course = course_by_code[code]
            for clause in course.prerequisites:
                if any(req in passed for req in clause):
                    continue
                co_ok = any(
                    req in term_set
                    and all(any(r2 in passed for r2 in c2) for c2 in course_by_code[req].prerequisites)
                    for req in clause
                )
                if not co_ok:
                    all_terms_prereq_valid = False

        terms_taken += 1
        passed.update(term_codes)
        term_history.append(
            {
                "term": term,
                "credits": res.selected_credits,
                "courses": term_codes,
            }
        )

    final_progress, final_unmet_groups, final_unpassed_req, final_grad_rem = (
        _audit_graduation_requirements(catalog, passed, track_id, path_id)
    )
    final_remaining = final_progress.total.remaining_credits or 0
    requirements_met = (
        final_remaining == 0
        and not final_unmet_groups
        and not final_unpassed_req
        and final_grad_rem == 0
    )
    if not requirements_met:
        deadlocked = True

    return {
        "program_id": pid,
        "program_name": catalog.program.name,
        "selected_track_id": track_id,
        "selected_graduation_path_id": path_id,
        "terms_taken": terms_taken,
        "final_earned_credits": final_progress.total.earned_credits,
        "required_credits": final_progress.total.required_credits,
        "remaining_credits": final_remaining,
        "unmet_active_choice_groups": final_unmet_groups,
        "unpassed_required_courses": final_unpassed_req,
        "graduation_path_remaining": final_grad_rem,
        "graduation_requirements_met": requirements_met,
        "deadlocked": deadlocked,
        "all_terms_prereq_valid": all_terms_prereq_valid,
        "term_history": term_history,
    }


def run_multi_term_graduation_sim(catalogs: dict[str, Catalog]) -> dict[str, dict[str, Any]]:
    """Simulate semester-by-semester progression (default V.3.1 Thesis path) for all 4 HUS majors."""
    results: dict[str, dict[str, Any]] = {}
    for pid in EXPECTED_HUS_PROGRAMS:
        catalog = catalogs[pid]
        track_id, path_id = default_selection_for_catalog(catalog, track_index=0, path_index=0)
        results[pid] = _simulate_single_graduation_path(catalog, track_id, path_id)
    return results


def run_multi_term_graduation_matrix(
    catalogs: dict[str, Catalog],
    *,
    path_ids: tuple[str, ...] = ("V.3.1", "V.3.2"),
) -> dict[str, dict[str, Any]]:
    """Simulate all 8 combinations: 4 HUS majors x BOTH V.3.1 (Thesis) and V.3.2 (Alternative Path)."""
    matrix: dict[str, dict[str, Any]] = {}
    for pid in EXPECTED_HUS_PROGRAMS:
        catalog = catalogs[pid]
        track_id, _ = default_selection_for_catalog(catalog, track_index=0, path_index=0)
        available_paths = {p.id for p in catalog.program.graduation_selection.paths}
        for path_id in path_ids:
            if path_id not in available_paths:
                continue
            key = f"{pid}__{path_id}"
            matrix[key] = _simulate_single_graduation_path(catalog, track_id, path_id)
    return matrix


def inspect_known_source_blockers(catalogs: dict[str, Catalog]) -> list[dict[str, Any]]:
    """Document factual known source-data blockers without modifying hus_source.json."""
    blockers: list[dict[str, Any]] = []
    toan_hoc = catalogs.get("toan_hoc_7460101_2022")
    if toan_hoc is not None:
        course = next((c for c in toan_hoc.courses if c.code == "MAT3423"), None)
        if course is not None and course.prerequisite_status == "unknown":
            blockers.append(
                {
                    "program_id": "toan_hoc_7460101_2022",
                    "course_code": course.code,
                    "course_name": course.name,
                    "track_id": "V.2.3",
                    "graduation_path_id": "V.3.3",
                    "prerequisite_status": course.prerequisite_status,
                    "prerequisites_raw": course.prerequisites_raw,
                    "source_page": course.source_page,
                    "source_prerequisite_parse_statuses": list(course.source_prerequisite_parse_statuses),
                    "note": (
                        "Factual source audit: MAT3423 has prerequisite_status=='unknown' in hus_source.json "
                        "(unlisted prerequisites in raw PDF text); documented read-only without modifying source data."
                    ),
                }
            )
    return blockers


def run_performance_benchmark(
    catalogs: dict[str, Catalog],
    *,
    default_sims: dict[str, dict[str, Any]] | None = None,
    iterations: int = 3,
) -> dict[str, Any]:
    """Benchmark warm recommend_variants() vs 3 sequential recommend() calls on a mid-degree persona."""
    pid = EXPECTED_HUS_PROGRAMS[0]
    catalog = catalogs[pid]
    track_id, path_id = default_selection_for_catalog(catalog, track_index=0, path_index=0)
    if default_sims and pid in default_sims:
        snaps = _snapshots_from_sim(default_sims[pid], max_term=4)
    else:
        snaps = _build_term_snapshots(catalog, track_id, path_id, max_term=4)

    req = RecommendationRequest(
        program_id=pid,
        passed_course_codes=sorted(snaps[4]),
        max_credits=18,
        credit_tolerance=2,
        limit=8,
        target_remaining_terms=4,
        selected_track_id=track_id,
        selected_graduation_path_id=path_id,
        goal=_major_topic_goal(pid),
    )

    # Warm-up calls to exclude one-time cache/import overhead.
    recommend_variants(catalog, req, VARIANT_WEIGHT_PRESETS, primary_variant="balanced")
    recommend(catalog, req)

    n = max(1, iterations)
    t0 = time.perf_counter()
    for _ in range(n):
        recommend_variants(catalog, req, VARIANT_WEIGHT_PRESETS, primary_variant="balanced")
    avg_variants_ms = ((time.perf_counter() - t0) / n) * 1000.0

    t1 = time.perf_counter()
    for _ in range(n):
        for weights in VARIANT_WEIGHT_PRESETS.values():
            recommend(catalog, req.model_copy(update={"ranking_weights": weights}))
    avg_3x_ms = ((time.perf_counter() - t1) / n) * 1000.0

    speedup = round(avg_3x_ms / avg_variants_ms, 4) if avg_variants_ms > 0 else 0.0
    return {
        "benchmark_program_id": pid,
        "iterations": n,
        "avg_variants_ms": round(avg_variants_ms, 2),
        "avg_3x_recommend_ms": round(avg_3x_ms, 2),
        "variants_vs_3x_speedup": speedup,
    }


def _safe_mean(values: list[float], *, default: float = 0.0) -> float:
    return round(sum(values) / len(values), 4) if values else default


def _safe_ratio(num: int, den: int, *, default: float = 1.0) -> float:
    return round(num / den, 4) if den > 0 else default


def _mean_pairwise_jaccard_distance(bundles: list[frozenset[str]]) -> float:
    if len(bundles) < 2:
        return 0.0
    distances: list[float] = []
    for i in range(len(bundles)):
        for j in range(i + 1, len(bundles)):
            union = bundles[i] | bundles[j]
            if not union:
                distances.append(0.0)
            else:
                distances.append(1.0 - (len(bundles[i] & bundles[j]) / len(union)))
    return _safe_mean(distances, default=0.0)


_VIETNAMESE_PROSE_MARKERS: tuple[str, ...] = (
    "đủ điều kiện",
    "phù hợp",
    "tiến độ bảng điểm",
    "học phần",
    "tín chỉ",
    "tổ hợp",
    "trạng thái mở lớp",
    "chưa hoàn thành",
    "đã tạm hoãn",
    "tiên quyết",
    "đang học",
    "chương trình đào tạo",
    "học kỳ",
)

_COMPACT_VIETNAMESE_MARKERS: tuple[str, ...] = (
    "trang thai:",
    "chien luoc:",
    "tin chi:",
    "con thieu ct:",
    "bo qua du dieu kien:",
    "hoc lai f:",
    "uu tien:",
    "muc tieu sv",
    "mon khac",
)


def _check_bilingual_fidelity(
    language: str,
    response: RecommendationResponse,
    *,
    compact_text: str | None = None,
    ignored_names: tuple[str, ...] = (),
) -> bool:
    exp = response.plan_explanation
    if exp is None or not exp.headline.strip() or not exp.bundle_rationale.strip():
        return False
    headline_lower = exp.headline.lower()
    if language == "en":
        if not any(tok in headline_lower for tok in ("recommended", "no matching course", "course", "credit")):
            return False
        en_surfaces = [
            exp.headline,
            exp.bundle_rationale,
            *exp.highlights,
            *exp.caveats,
            *response.warnings,
            *(item.reason for item in response.recommendations),
            *(reason for item in response.recommendations for reason in item.eligibility_reason),
        ]
        combined_lower = " ".join(s for s in en_surfaces if s).lower()
        for proper_noun in ignored_names:
            if proper_noun:
                combined_lower = combined_lower.replace(proper_noun.lower(), "")
        if any(marker in combined_lower for marker in _VIETNAMESE_PROSE_MARKERS):
            return False
        if compact_text is not None:
            compact_lower = compact_text.lower()
            for proper_noun in ignored_names:
                if proper_noun:
                    lower_noun = proper_noun.lower()
                    compact_lower = compact_lower.replace(lower_noun, "")
                    if len(lower_noun) > 24:
                        compact_lower = compact_lower.replace(f"{lower_noun[:21].rstrip()}...", "")
            if any(marker in compact_lower for marker in _VIETNAMESE_PROSE_MARKERS):
                return False
            if any(marker in compact_lower for marker in _COMPACT_VIETNAMESE_MARKERS):
                return False
        return True
    return any(tok in headline_lower for tok in ("đề xuất", "gợi ý", "tổ hợp", "học phần", "tín chỉ", " tc)"))


def _goal_fit_choices(
    persona: GoldenPersona,
    catalog: Catalog,
    res: RecommendationResponse,
    ctx: Any,
) -> tuple[dict[int, float], dict[int, float], bool]:
    """Best fit sums per course count for the bundles the product could have returned instead.

    Every alternative has the product's credits and only courses takeable this term. The first
    result keeps the product's required, retake, improvement and pinned courses; the second keeps
    only retake, improvement and pinned ones. The flag is False when the product's own bundle is
    not among the legal alternatives.
    """
    req = persona.request
    by_code = {c.code: c for c in catalog.courses}
    intent = resolve_study_intent(
        req.goal,
        catalog,
        form_input=req.form_input,
        legacy_preference=req.preference,
        max_credits=req.max_credits,
        max_courses=req.limit,
    )
    chosen = [r.code for r in res.recommendations]
    in_progress = set(req.in_progress_course_codes)
    passed = set(req.passed_course_codes) | in_progress
    ui_pinned = set(req.pinned_course_codes) - set(req.excluded_course_codes)
    excluded = set(req.excluded_course_codes) | (set(intent.excluded_course_codes) - ui_pinned)
    pinned = (ui_pinned | set(intent.requested_course_codes)) - excluded
    improvement = set(req.improvement_course_codes) & set(req.passed_course_codes)
    improvement -= in_progress | excluded
    preference = res.preference

    eligibility = evaluate_eligibility(
        catalog,
        passed,
        max_credits=30,
        selected_track_id=req.selected_track_id,
        selected_graduation_path_id=req.selected_graduation_path_id,
    )
    pool = {
        c.code for c in eligibility.eligible_courses
        if c.code not in in_progress | excluded and early_thesis_reason(c, ctx) is None
    }
    pool |= {
        code for code in improvement
        if by_code[code].requirement_type != "graduation"
        and by_code[code].source_status == "verified"
    }
    only = preference.course_type if preference.course_type_mode == "only" else None
    pool = {
        code for code in pool
        if counts_toward_total(catalog, by_code[code])
        and (not only or by_code[code].requirement_type == only)
    }

    credits = sum(by_code[code].credits for code in chosen)
    protected = set(req.failed_course_codes) | improvement | pinned

    def best(kept: set[str]) -> dict[int, float]:
        courses = [
            CeilingCourse(
                code,
                by_code[code].credits,
                pref_fit_score(by_code[code], preference, req.ranking_weights),
                () if code in improvement else tuple(by_code[code].choice_group_ids),
                code in kept,
            )
            for code in sorted(pool | kept)
        ]
        return best_fit_sums(
            courses,
            credits=credits,
            max_courses=max(intent.max_courses, len(chosen)),
            group_earned=ctx.group_earned,
            group_required=ctx.group_required,
        )

    kept = {
        code for code in chosen
        if code in protected or by_code[code].requirement_type != "elective"
    }
    constrained = best(kept)
    free = best(set(chosen) & protected)

    # The product's own bundle always counts, so the ratio never exceeds 1; report if it was
    # missing from the independent search.
    own = sum(
        pref_fit_score(by_code[code], preference, req.ranking_weights) for code in chosen
    )
    verified = set(chosen) <= pool and bool(
        best_fit_sums(
            [
                CeilingCourse(
                    code,
                    by_code[code].credits,
                    0.0,
                    () if code in improvement else tuple(by_code[code].choice_group_ids),
                    True,
                )
                for code in chosen
            ],
            credits=credits,
            max_courses=len(chosen),
            group_earned=ctx.group_earned,
            group_required=ctx.group_required,
        )
    )
    for choices in (constrained, free):
        choices[len(chosen)] = max(own, choices.get(len(chosen), 0.0))
    return constrained, free, verified


def _goal_fit_metrics(evaluated: list[dict[str, Any]]) -> dict[str, Any]:
    """Pooled goal fit, the best achievable value under the same pooling, and their ratio."""
    scored = [r["metrics"] for r in evaluated if r["metrics"]["pref_scores"]]
    fit = _safe_mean([v for m in scored for v in m["pref_scores"]], default=0.0)
    maximum = pooled_maximum([m["goal_fit_choices"] for m in scored])
    free = pooled_maximum([m["goal_fit_free_choices"] for m in scored])
    if maximum > 0:
        ratio = fit / maximum
    else:
        # Nothing could score: perfect if something was measured, a failure if nothing was.
        ratio = 1.0 if scored else 0.0
    assert ratio <= 1.0 + 1e-9, f"goal fit {fit} exceeds its maximum {maximum}"
    return {
        "goal_fit_avg": fit,
        "goal_fit_max": maximum,
        "goal_fit_ratio": min(1.0, ratio),
        "goal_fit_max_free": free,
        "goal_fit_unverified_bundles": sum(not m["goal_fit_bundle_verified"] for m in scored),
    }


def _evaluate_persona(
    persona: GoldenPersona,
    catalog: Catalog,
) -> dict[str, Any]:
    """Evaluate a single GoldenPersona across all 5 axes and return detailed metrics."""
    req = persona.request
    res = recommend(catalog, req, cumulative_gpa4=persona.cumulative_gpa4)
    course_by_code = {c.code: c for c in catalog.courses}

    violations = _validate_bundle_hard_constraints(catalog, req, res)
    hard_ok = not violations

    selected_codes = {r.code for r in res.recommendations}
    passed_set = set(req.passed_course_codes)
    in_prog_set = set(req.in_progress_course_codes)
    excluded_set = set(req.excluded_course_codes)
    failed_set = set(req.failed_course_codes)
    pinned_set = set(req.pinned_course_codes)
    improvement_set = set(req.improvement_course_codes) & passed_set

    # Eligibility context for recall/adherence denominators.
    elig = evaluate_eligibility(
        catalog,
        passed_set | in_prog_set,
        max_credits=min(30, (res.target_credits or req.max_credits) + res.credit_tolerance),
        selected_track_id=req.selected_track_id,
        selected_graduation_path_id=req.selected_graduation_path_id,
    )
    eligible_codes = {c.code for c in elig.eligible_courses if counts_toward_total(catalog, c)}

    # Axis 1: Hard constraints, exclusions, in_progress isolation, thesis GPA advisory.
    exclusion_ok = not bool(selected_codes & excluded_set)
    in_prog_checked = bool(in_prog_set)
    in_prog_isolated = (
        not bool(selected_codes & in_prog_set)
        and any("đang học" in w.lower() or "in-progress" in w.lower() or "in progress" in w.lower() for w in res.warnings)
    ) if in_prog_checked else True
    unlocked_eligible_hits = len(set(persona.expected_unlocked_codes) & eligible_codes)

    thesis_advisory_ok = True
    if persona.expect_thesis_warning:
        thesis_advisory_ok = any(
            "gpa" in w.lower() and ("khóa luận" in w.lower() or "thesis" in w.lower())
            for w in res.warnings
        )

    feasible_pins = (pinned_set & eligible_codes) - excluded_set - in_prog_set
    included_pins = feasible_pins & selected_codes

    # Axis 2: Retake recall, improvement recall, stage alignment.
    eligible_failed = (failed_set & eligible_codes) - excluded_set - in_prog_set
    captured_failed = eligible_failed & selected_codes

    prioritized_imp = (
        (improvement_set - in_prog_set - excluded_set)
        if (persona.prioritize_improvements and req.improvement_course_codes)
        else set()
    )
    included_imp = prioritized_imp & selected_codes

    ctx = compute_transcript_context(
        catalog,
        passed_set | in_prog_set,
        failed_codes=failed_set,
        selected_track_id=req.selected_track_id,
        selected_graduation_path_id=req.selected_graduation_path_id,
        target_remaining_terms=req.target_remaining_terms,
        cumulative_gpa4=persona.cumulative_gpa4,
        improvement_codes=set(req.improvement_course_codes),
        in_progress_codes=in_prog_set,
    )
    stage_factors = [
        stage_alignment_factor(course_by_code[item.code], ctx)
        for item in res.recommendations
        if item.code in course_by_code
    ]

    # Axis 3: Goal/preference alignment, variant diversity (binary + Jaccard distance), bilingual fidelity.
    has_pref_signal = bool(
        res.preference.interest_topics
        or res.preference.career_paths
        or res.preference.orientation
        or res.preference.difficulty
        or res.preference.workload
        or res.preference.course_type
    )
    pref_scores = (
        [
            pref_fit_score(course_by_code[item.code], res.preference, req.ranking_weights)
            for item in res.recommendations
            if item.code in course_by_code
        ]
        if has_pref_signal
        else []
    )
    goal_fit_choices, goal_fit_free_choices, goal_fit_bundle_verified = (
        _goal_fit_choices(persona, catalog, res, ctx) if pref_scores else ({}, {}, True)
    )
    compact_text_en: str | None = None
    if req.language == "en" and "language" in inspect.signature(compress_plan_context).parameters:
        compact_text_en = compress_plan_context(
            catalog,
            res.recommendations,
            course_by_code,
            res.preference,
            ctx,
            target_credits=res.target_credits or req.max_credits,
            selected_credits=res.selected_credits,
            credit_tolerance=res.credit_tolerance,
            ranking_weights=req.ranking_weights,
            language="en",
        ).compact_text
    bilingual_ok = _check_bilingual_fidelity(
        req.language,
        res,
        compact_text=compact_text_en,
        ignored_names=tuple(g.name for g in catalog.program.choice_groups if g.name),
    )

    variant_codes_by_name: dict[str, list[str]] = {}
    variant_diverse = False
    variant_jaccard_dist: float | None = None
    if persona.flexible_for_diversity:
        variants = recommend_variants(
            catalog,
            req,
            VARIANT_WEIGHT_PRESETS,
            primary_variant="balanced",
            cumulative_gpa4=persona.cumulative_gpa4,
        )
        variant_sets = {
            name: frozenset(item.code for item in v_res.recommendations)
            for name, v_res in variants.items()
        }
        variant_codes_by_name = {name: sorted(codes) for name, codes in variant_sets.items()}
        variant_diverse = len(set(variant_sets.values())) > 1
        variant_jaccard_dist = _mean_pairwise_jaccard_distance(list(variant_sets.values()))

    # Axis 4: Budget utilization, within-tolerance packing, credit gap.
    target = res.target_credits
    credit_util = min(1.0, res.selected_credits / target) if (target and target > 0) else 1.0
    credit_gap = abs(res.selected_credits - target) if target is not None else 0
    remaining_total = ctx.progress.total.remaining_credits
    if target is None:
        within_tol = True
    else:
        lower = max(0, target - res.credit_tolerance)
        upper = min(30, target + res.credit_tolerance)
        near_grad_exact = remaining_total is not None and remaining_total < lower and res.selected_credits >= remaining_total
        within_tol = (lower <= res.selected_credits <= upper) or near_grad_exact

    # Axis 5: Explainability & ranking integrity.
    recs = res.recommendations
    calibrated_courses = sum(
        1
        for item in recs
        if 0.0 <= item.score <= 1.0
        and item.match_score_pct is not None
        and 0 <= item.match_score_pct <= 100
        and item.match_score_pct == int(round(item.score * 100))
    )
    rank_order_ok = (
        [item.rank for item in recs] == list(range(1, len(recs) + 1))
        and all(recs[i].score >= recs[i + 1].score for i in range(len(recs) - 1))
    )
    explanation_ok = (
        res.plan_explanation is not None
        and bool(res.plan_explanation.headline.strip())
        and bool(res.plan_explanation.bundle_rationale.strip())
        and all(bool(item.reason.strip()) and bool(item.eligibility_reason) for item in recs)
    )
    flag_accurate_courses = sum(
        1
        for item in recs
        if item.is_pinned == (item.code in pinned_set)
        and item.is_retake == (item.code in failed_set)
        and item.is_improvement == (item.code in improvement_set and req.include_improvements)
    )

    return {
        "persona_id": persona.persona_id,
        "program_id": persona.program_id,
        "year": persona.year,
        "year_key": persona.year_key,
        "label": persona.label,
        "stage": persona.stage,
        "language": req.language,
        "selected_credits": res.selected_credits,
        "target_credits": res.target_credits,
        "selected_courses": [r.code for r in recs],
        "hard_constraint_ok": hard_ok,
        "violations": violations,
        "variant_bundles": variant_codes_by_name,
        "metrics": {
            "exclusion_ok": exclusion_ok,
            "in_progress_checked": in_prog_checked,
            "in_progress_isolated": in_prog_isolated,
            "expected_unlocked_count": len(persona.expected_unlocked_codes),
            "unlocked_eligible_hits": unlocked_eligible_hits,
            "thesis_warning_checked": persona.expect_thesis_warning,
            "thesis_advisory_ok": thesis_advisory_ok,
            "feasible_pins": len(feasible_pins),
            "included_pins": len(included_pins),
            "eligible_retakes": len(eligible_failed),
            "captured_retakes": len(captured_failed),
            "prioritized_improvements": len(prioritized_imp),
            "included_improvements": len(included_imp),
            "stage_factors": stage_factors,
            "stage_alignment_avg": _safe_mean(stage_factors, default=1.0),
            "pref_scores": pref_scores,
            "goal_fit_avg": _safe_mean(pref_scores, default=0.0) if pref_scores else None,
            "goal_fit_choices": goal_fit_choices,
            "goal_fit_free_choices": goal_fit_free_choices,
            "goal_fit_bundle_verified": goal_fit_bundle_verified,
            "bilingual_ok": bilingual_ok,
            "flexible_for_diversity": persona.flexible_for_diversity,
            "variant_diverse": variant_diverse,
            "variant_jaccard_distance": variant_jaccard_dist,
            "credit_utilization": round(credit_util, 4),
            "within_tolerance": within_tol,
            "credit_gap": credit_gap,
            "recommended_count": len(recs),
            "calibrated_courses": calibrated_courses,
            "rank_order_ok": rank_order_ok,
            "explanation_ok": explanation_ok,
            "flag_accurate_courses": flag_accurate_courses,
        },
    }


def _aggregate_slice(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute compact quantitative summary over a slice of persona evaluations (major, year, or cell)."""
    n = len(records)
    hard_pass = sum(1 for r in records if r["hard_constraint_ok"])
    stage_vals = [v for r in records for v in r["metrics"]["stage_factors"]]
    util_vals = [r["metrics"]["credit_utilization"] for r in records]
    within_tol = sum(1 for r in records if r["metrics"]["within_tolerance"])
    expl_ok = sum(1 for r in records if r["metrics"]["explanation_ok"])
    biling_ok = sum(1 for r in records if r["metrics"]["bilingual_ok"])
    pref_vals = [v for r in records for v in r["metrics"]["pref_scores"]]

    elig_retakes = sum(r["metrics"]["eligible_retakes"] for r in records)
    cap_retakes = sum(r["metrics"]["captured_retakes"] for r in records)
    feas_pins = sum(r["metrics"]["feasible_pins"] for r in records)
    inc_pins = sum(r["metrics"]["included_pins"] for r in records)
    prio_imp = sum(r["metrics"]["prioritized_improvements"] for r in records)
    inc_imp = sum(r["metrics"]["included_improvements"] for r in records)
    flex_checked = sum(1 for r in records if r["metrics"]["flexible_for_diversity"])
    flex_diverse = sum(1 for r in records if r["metrics"]["flexible_for_diversity"] and r["metrics"]["variant_diverse"])

    hard_rate = _safe_ratio(hard_pass, n, default=0.0)
    stage_avg = _safe_mean(stage_vals, default=1.0)
    util_avg = _safe_mean(util_vals, default=0.0)
    expl_rate = _safe_ratio(expl_ok, n, default=0.0)

    return {
        "persona_count": n,
        "persona_ids": [r["persona_id"] for r in records],
        "hard_constraint_pass_rate": hard_rate,
        "retake_recall": _safe_ratio(cap_retakes, elig_retakes, default=1.0),
        "pin_adherence_rate": _safe_ratio(inc_pins, feas_pins, default=1.0),
        "improvement_recall": _safe_ratio(inc_imp, prio_imp, default=1.0),
        "stage_alignment_avg": stage_avg,
        "goal_fit_avg": _safe_mean(pref_vals, default=0.0),
        "credit_utilization_avg": util_avg,
        "within_tolerance_rate": _safe_ratio(within_tol, n, default=0.0),
        "variant_diversity_rate": _safe_ratio(flex_diverse, flex_checked, default=1.0) if flex_checked else None,
        "bilingual_fidelity_rate": _safe_ratio(biling_ok, n, default=0.0),
        "explanation_coverage_rate": expl_rate,
        "passed": hard_rate == 1.0 and expl_rate == 1.0 and util_avg >= 0.8,
    }


def run_evaluation(catalogs: dict[str, Catalog] | None = None) -> dict[str, Any]:
    """Run the 5-axis quantitative evaluation across 4 university years x 4 verified HUS majors."""
    hus_catalogs = catalogs if catalogs is not None else load_hus_catalogs()
    grad_matrix = run_multi_term_graduation_matrix(hus_catalogs)
    sim = {
        pid: grad_matrix[f"{pid}__V.3.1"]
        for pid in EXPECTED_HUS_PROGRAMS
        if f"{pid}__V.3.1" in grad_matrix
    }
    if len(sim) != len(EXPECTED_HUS_PROGRAMS):
        sim = run_multi_term_graduation_sim(hus_catalogs)
    known_source_blockers = inspect_known_source_blockers(hus_catalogs)
    performance = run_performance_benchmark(hus_catalogs, default_sims=sim)
    personas = build_golden_personas(hus_catalogs, default_sims=sim)

    evaluated = [_evaluate_persona(persona, hus_catalogs[persona.program_id]) for persona in personas]
    total_personas = len(evaluated)

    # Aggregate global counts and metrics.
    hard_pass_count = sum(1 for r in evaluated if r["hard_constraint_ok"])
    exclusion_ok_count = sum(1 for r in evaluated if r["metrics"]["exclusion_ok"])
    in_prog_checked = sum(1 for r in evaluated if r["metrics"]["in_progress_checked"])
    in_prog_isolated = sum(
        1 for r in evaluated if r["metrics"]["in_progress_checked"] and r["metrics"]["in_progress_isolated"]
    )
    thesis_checked = sum(1 for r in evaluated if r["metrics"]["thesis_warning_checked"])
    thesis_advisory_ok = sum(
        1 for r in evaluated if r["metrics"]["thesis_warning_checked"] and r["metrics"]["thesis_advisory_ok"]
    )

    eligible_retakes_total = sum(r["metrics"]["eligible_retakes"] for r in evaluated)
    captured_retakes_total = sum(r["metrics"]["captured_retakes"] for r in evaluated)
    feasible_pins_total = sum(r["metrics"]["feasible_pins"] for r in evaluated)
    included_pins_total = sum(r["metrics"]["included_pins"] for r in evaluated)
    prioritized_imp_total = sum(r["metrics"]["prioritized_improvements"] for r in evaluated)
    included_imp_total = sum(r["metrics"]["included_improvements"] for r in evaluated)

    stage_factors = [v for r in evaluated for v in r["metrics"]["stage_factors"]]
    credit_utils = [r["metrics"]["credit_utilization"] for r in evaluated]
    credit_gaps = [float(r["metrics"]["credit_gap"]) for r in evaluated]
    within_tol_count = sum(1 for r in evaluated if r["metrics"]["within_tolerance"])

    flexible_checked = sum(1 for r in evaluated if r["metrics"]["flexible_for_diversity"])
    flexible_diverse = sum(
        1 for r in evaluated if r["metrics"]["flexible_for_diversity"] and r["metrics"]["variant_diverse"]
    )
    variant_jaccard_vals = [
        float(r["metrics"]["variant_jaccard_distance"])
        for r in evaluated
        if r["metrics"]["variant_jaccard_distance"] is not None
    ]
    bilingual_ok_count = sum(1 for r in evaluated if r["metrics"]["bilingual_ok"])

    total_rec_courses = sum(r["metrics"]["recommended_count"] for r in evaluated)
    calibrated_courses = sum(r["metrics"]["calibrated_courses"] for r in evaluated)
    flag_accurate_courses = sum(r["metrics"]["flag_accurate_courses"] for r in evaluated)
    rank_order_ok_count = sum(1 for r in evaluated if r["metrics"]["rank_order_ok"])
    explanation_ok_count = sum(1 for r in evaluated if r["metrics"]["explanation_ok"])

    # Simulation summary metrics.
    sim_entries = [sim[pid] for pid in EXPECTED_HUS_PROGRAMS if pid in sim]
    sim_passed_count = sum(
        1
        for s in sim_entries
        if not s["deadlocked"]
        and s["remaining_credits"] == 0
        and s.get("graduation_requirements_met", False)
        and s["all_terms_prereq_valid"]
        and 1 <= s["terms_taken"] <= 12
    )
    graduation_completion_rate = _safe_ratio(sim_passed_count, len(sim_entries), default=0.0)
    avg_terms_to_graduate = _safe_mean([float(s["terms_taken"]) for s in sim_entries], default=0.0)
    sim_overshoots = [
        float(max(0, (s["final_earned_credits"] or 0) - (s["required_credits"] or 0)))
        for s in sim_entries
    ]
    sim_avg_overshoot = _safe_mean(sim_overshoots, default=0.0)

    # Top-level legacy-compatible rates.
    hard_constraint_pass_rate = _safe_ratio(hard_pass_count, total_personas, default=0.0)
    retake_recall = _safe_ratio(captured_retakes_total, eligible_retakes_total, default=1.0)
    pin_adherence_rate = _safe_ratio(included_pins_total, feasible_pins_total, default=1.0)
    improvement_recall = _safe_ratio(included_imp_total, prioritized_imp_total, default=1.0)
    stage_alignment_avg = _safe_mean(stage_factors, default=1.0)
    credit_utilization_avg = _safe_mean(credit_utils, default=0.0)
    variant_diversity_rate = _safe_ratio(flexible_diverse, flexible_checked, default=0.0)

    # Additional 5-axis rates.
    exclusion_compliance_rate = _safe_ratio(exclusion_ok_count, total_personas, default=0.0)
    in_progress_isolation_rate = _safe_ratio(in_prog_isolated, in_prog_checked, default=1.0)
    thesis_gpa_advisory_rate = _safe_ratio(thesis_advisory_ok, thesis_checked, default=1.0)
    goal_fit = _goal_fit_metrics(evaluated)
    goal_fit_avg = goal_fit["goal_fit_avg"]
    mean_variant_jaccard = _safe_mean(variant_jaccard_vals, default=0.0)
    bilingual_fidelity_rate = _safe_ratio(bilingual_ok_count, total_personas, default=0.0)
    within_tolerance_rate = _safe_ratio(within_tol_count, total_personas, default=0.0)
    avg_credit_gap = _safe_mean(credit_gaps, default=0.0)
    match_score_calibration_rate = _safe_ratio(calibrated_courses, total_rec_courses, default=1.0)
    rank_order_consistency_rate = _safe_ratio(rank_order_ok_count, total_personas, default=0.0)
    explanation_coverage_rate = _safe_ratio(explanation_ok_count, total_personas, default=0.0)
    flag_accuracy_rate = _safe_ratio(flag_accurate_courses, total_rec_courses, default=1.0)

    # 5 Quantitative Axes.
    axis_1_score = _safe_mean(
        [
            hard_constraint_pass_rate,
            pin_adherence_rate,
            exclusion_compliance_rate,
            in_progress_isolation_rate,
            thesis_gpa_advisory_rate,
        ],
        default=0.0,
    )
    axis_2_score = _safe_mean(
        [
            retake_recall,
            improvement_recall,
            stage_alignment_avg,
            graduation_completion_rate,
        ],
        default=0.0,
    )
    axis_3_score = round(
        0.35 * variant_diversity_rate
        + 0.35 * bilingual_fidelity_rate
        + 0.15 * goal_fit_avg
        + 0.15 * mean_variant_jaccard,
        4,
    )
    axis_4_score = round(0.5 * credit_utilization_avg + 0.5 * within_tolerance_rate, 4)
    axis_5_score = _safe_mean(
        [
            match_score_calibration_rate,
            rank_order_consistency_rate,
            explanation_coverage_rate,
            flag_accuracy_rate,
        ],
        default=0.0,
    )

    axes: dict[str, dict[str, Any]] = {
        "hard_constraints": {
            "label": "Axis 1: Hard Constraints & Academic Policy Compliance",
            "score": axis_1_score,
            "passed": (
                hard_constraint_pass_rate == 1.0
                and pin_adherence_rate == 1.0
                and exclusion_compliance_rate == 1.0
                and in_progress_isolation_rate == 1.0
                and thesis_gpa_advisory_rate == 1.0
            ),
            "metrics": {
                "hard_constraint_pass_rate": hard_constraint_pass_rate,
                "pin_adherence_rate": pin_adherence_rate,
                "exclusion_compliance_rate": exclusion_compliance_rate,
                "in_progress_isolation_rate": in_progress_isolation_rate,
                "thesis_gpa_advisory_rate": thesis_gpa_advisory_rate,
            },
        },
        "academic_progression": {
            "label": "Axis 2: Academic Progression & Graduation Readiness",
            "score": axis_2_score,
            "passed": (
                retake_recall >= 0.9
                and improvement_recall >= 0.9
                and stage_alignment_avg >= 0.85
                and graduation_completion_rate == 1.0
            ),
            "metrics": {
                "retake_recall": retake_recall,
                "improvement_recall": improvement_recall,
                "stage_alignment_avg": stage_alignment_avg,
                "graduation_completion_rate": graduation_completion_rate,
                "avg_terms_to_graduate": avg_terms_to_graduate,
            },
        },
        "preference_personalization": {
            "label": "Axis 3: Preference Fit, Variant Diversity & Bilingual Fidelity",
            "score": axis_3_score,
            "passed": (
                variant_diversity_rate >= 0.8
                and bilingual_fidelity_rate == 1.0
                and goal_fit["goal_fit_ratio"] >= MIN_GOAL_FIT_RATIO
                and goal_fit["goal_fit_unverified_bundles"] == 0
            ),
            "metrics": {
                **goal_fit,
                "variant_diversity_rate": variant_diversity_rate,
                "mean_variant_jaccard_distance": mean_variant_jaccard,
                "bilingual_fidelity_rate": bilingual_fidelity_rate,
            },
        },
        "budget_workload": {
            "label": "Axis 4: Credit Budget & Workload Efficiency",
            "score": axis_4_score,
            "passed": credit_utilization_avg >= 0.85 and within_tolerance_rate >= 0.8,
            "metrics": {
                "credit_utilization_avg": credit_utilization_avg,
                "within_tolerance_rate": within_tolerance_rate,
                "avg_credit_gap": avg_credit_gap,
                "sim_avg_credit_overshoot": sim_avg_overshoot,
            },
        },
        "explainability_integrity": {
            "label": "Axis 5: Explainability & Ranking Integrity",
            "score": axis_5_score,
            "passed": (
                match_score_calibration_rate == 1.0
                and rank_order_consistency_rate == 1.0
                and explanation_coverage_rate == 1.0
                and flag_accuracy_rate == 1.0
            ),
            "metrics": {
                "match_score_calibration_rate": match_score_calibration_rate,
                "rank_order_consistency_rate": rank_order_consistency_rate,
                "explanation_coverage_rate": explanation_coverage_rate,
                "flag_accuracy_rate": flag_accuracy_rate,
            },
        },
    }

    # 4 Verified HUS Majors x 4 University Years Matrix Breakdown.
    by_major: dict[str, dict[str, Any]] = {}
    for pid in EXPECTED_HUS_PROGRAMS:
        major_records = [r for r in evaluated if r["program_id"] == pid]
        summary = _aggregate_slice(major_records)
        sim_row = sim.get(pid, {})
        summary["program_name"] = hus_catalogs[pid].program.name
        summary["graduation_sim_ok"] = bool(
            sim_row
            and not sim_row.get("deadlocked", True)
            and sim_row.get("remaining_credits") == 0
            and sim_row.get("graduation_requirements_met", False)
            and sim_row.get("all_terms_prereq_valid", False)
        )
        summary["terms_to_graduate"] = sim_row.get("terms_taken")
        by_major[pid] = summary

    by_year: dict[str, dict[str, Any]] = {}
    for y in UNIVERSITY_YEARS:
        yk = f"year_{y}"
        by_year[yk] = _aggregate_slice([r for r in evaluated if r["year"] == y])

    matrix_4x4: dict[str, dict[str, dict[str, Any]]] = {}
    for pid in EXPECTED_HUS_PROGRAMS:
        matrix_4x4[pid] = {}
        for y in UNIVERSITY_YEARS:
            yk = f"year_{y}"
            cell_records = [r for r in evaluated if r["program_id"] == pid and r["year"] == y]
            matrix_4x4[pid][yk] = _aggregate_slice(cell_records)

    persona_reports = [
        {
            "persona_id": r["persona_id"],
            "program_id": r["program_id"],
            "year": r["year"],
            "year_key": r["year_key"],
            "label": r["label"],
            "stage": r["stage"],
            "language": r["language"],
            "selected_credits": r["selected_credits"],
            "target_credits": r["target_credits"],
            "selected_courses": r["selected_courses"],
            "hard_constraint_ok": r["hard_constraint_ok"],
            "violations": r["violations"],
            "variant_bundles": r["variant_bundles"],
            "stage_alignment_avg": r["metrics"]["stage_alignment_avg"],
            "credit_utilization": r["metrics"]["credit_utilization"],
            "within_tolerance": r["metrics"]["within_tolerance"],
            "bilingual_ok": r["metrics"]["bilingual_ok"],
            "explanation_ok": r["metrics"]["explanation_ok"],
        }
        for r in evaluated
    ]

    overall_5axis_score = _safe_mean([ax["score"] for ax in axes.values()], default=0.0)
    all_axes_passed = all(bool(ax["passed"]) for ax in axes.values())

    return {
        "total_personas": total_personas,
        "majors_evaluated": list(EXPECTED_HUS_PROGRAMS),
        "years_evaluated": list(YEAR_KEYS),
        "overall_5axis_score": overall_5axis_score,
        "all_axes_passed": all_axes_passed,
        "axes": axes,
        "by_major": by_major,
        "by_year": by_year,
        "matrix_4x4": matrix_4x4,
        # Legacy top-level keys retained for full backward compatibility.
        "hard_constraint_pass_rate": hard_constraint_pass_rate,
        "retake_recall": retake_recall,
        "pin_adherence_rate": pin_adherence_rate,
        "improvement_recall": improvement_recall,
        "stage_alignment_avg": stage_alignment_avg,
        "credit_utilization_avg": credit_utilization_avg,
        "variant_diversity_rate": variant_diversity_rate,
        "counts": {
            "hard_pass": hard_pass_count,
            "eligible_retakes": eligible_retakes_total,
            "captured_retakes": captured_retakes_total,
            "feasible_pins": feasible_pins_total,
            "included_pins": included_pins_total,
            "prioritized_improvements": prioritized_imp_total,
            "included_improvements": included_imp_total,
            "flexible_checked": flexible_checked,
            "flexible_diverse": flexible_diverse,
            "within_tolerance": within_tol_count,
            "bilingual_ok": bilingual_ok_count,
            "explanation_ok": explanation_ok_count,
            "total_recommended_courses": total_rec_courses,
        },
        "multi_term_graduation_sim": sim,
        "multi_term_graduation_matrix": grad_matrix,
        "known_source_blockers": known_source_blockers,
        "performance": performance,
        "personas": persona_reports,
    }


def format_report(report: dict[str, Any]) -> str:
    """Format the 5-axis, 4-year x 4-major evaluation report for human-readable CLI output."""
    status_tag = "PASS" if report["all_axes_passed"] else "FAIL"
    lines = [
        "=== 5-AXIS HUS RECOMMENDATION EVALUATION REPORT (4 YEARS x 4 VERIFIED MAJORS) ===",
        f"Total Golden Personas   : {report['total_personas']} (4 majors x 4 years = 16 matrix cells)",
        f"Overall 5-Axis Score    : {report['overall_5axis_score']:.4f} [{status_tag}]",
        "",
        "--- 5-Axis Quantitative Scorecard ---",
    ]

    for axis_key in EVALUATION_AXES:
        ax = report["axes"][axis_key]
        ax_tag = "PASS" if ax["passed"] else "FAIL"
        lines.append(f"  [{ax_tag}] {ax['label']}: score={ax['score']:.4f}")
        metrics_str = ", ".join(f"{k}={v:.4f}" if isinstance(v, float) else f"{k}={v}" for k, v in ax["metrics"].items())
        lines.append(f"         {metrics_str}")

    lines.extend(["", "--- 4 Majors x 4 University Years Matrix (Hard% | Stage | Util% | N) ---"])
    header = f"  {'Program':<24} | {'Year 1':<18} | {'Year 2':<18} | {'Year 3':<18} | {'Year 4':<18}"
    lines.append(header)
    lines.append("  " + "-" * (len(header) - 2))
    for pid in EXPECTED_HUS_PROGRAMS:
        row_cells = []
        for yk in YEAR_KEYS:
            cell = report["matrix_4x4"][pid][yk]
            row_cells.append(
                f"{cell['hard_constraint_pass_rate']*100:3.0f}%/{cell['stage_alignment_avg']:.2f}/"
                f"{cell['credit_utilization_avg']*100:3.0f}%({cell['persona_count']})"
            )
        lines.append(
            f"  {pid:<24} | {row_cells[0]:<18} | {row_cells[1]:<18} | {row_cells[2]:<18} | {row_cells[3]:<18}"
        )

    lines.extend(["", "--- Per-Year Summary ---"])
    for yk in YEAR_KEYS:
        yr = report["by_year"][yk]
        lines.append(
            f"  [{yk}] n={yr['persona_count']} | hard={yr['hard_constraint_pass_rate']:.2%} | "
            f"stage={yr['stage_alignment_avg']:.4f} | util={yr['credit_utilization_avg']:.2%} | "
            f"tol={yr['within_tolerance_rate']:.2%} | expl={yr['explanation_coverage_rate']:.2%}"
        )

    lines.extend(["", "--- Multi-Term Graduation Simulation (Max 12 Terms @ 20 TC) ---"])
    for pid, sim in report["multi_term_graduation_sim"].items():
        lines.append(
            f"  [{pid}] track={sim['selected_track_id']} path={sim['selected_graduation_path_id']} | "
            f"terms={sim['terms_taken']} | earned={sim['final_earned_credits']}/{sim['required_credits']} | "
            f"rem={sim['remaining_credits']} | reqs_met={sim['graduation_requirements_met']} | "
            f"unmet_groups={sim['unmet_active_choice_groups']} | unpassed_req={sim['unpassed_required_courses']} | "
            f"deadlocked={sim['deadlocked']} | prereqs_ok={sim['all_terms_prereq_valid']}"
        )

    grad_matrix = report.get("multi_term_graduation_matrix") or {}
    if grad_matrix:
        lines.extend(["", "--- Multi-Term Graduation Matrix (4 Majors x V.3.1 Thesis & V.3.2 Alternative) ---"])
        for key, sim in grad_matrix.items():
            lines.append(
                f"  [{key}] track={sim['selected_track_id']} path={sim['selected_graduation_path_id']} | "
                f"terms={sim['terms_taken']} | earned={sim['final_earned_credits']}/{sim['required_credits']} | "
                f"rem={sim['remaining_credits']} | reqs_met={sim['graduation_requirements_met']} | "
                f"unmet_groups={sim['unmet_active_choice_groups']} | unpassed_req={sim['unpassed_required_courses']} | "
                f"deadlocked={sim['deadlocked']} | prereqs_ok={sim['all_terms_prereq_valid']}"
            )

    blockers = report.get("known_source_blockers") or []
    if blockers:
        lines.extend(["", "--- Known Source Blockers (Read-Only Audit) ---"])
        for b in blockers:
            lines.append(
                f"  [{b['program_id']}] {b['course_code']} ({b['course_name']}) | "
                f"track={b['track_id']} path={b['graduation_path_id']} | "
                f"prerequisite_status={b['prerequisite_status']} | page={b['source_page']}"
            )

    perf = report.get("performance") or {}
    if perf:
        lines.extend(
            [
                "",
                "--- Performance Benchmark (recommend_variants vs 3x recommend) ---",
                f"  program={perf['benchmark_program_id']} (n={perf['iterations']}) | "
                f"avg_variants_ms={perf['avg_variants_ms']:.2f}ms | "
                f"avg_3x_recommend_ms={perf['avg_3x_recommend_ms']:.2f}ms | "
                f"speedup={perf['variants_vs_3x_speedup']:.2f}x",
            ]
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Evaluate HUS recommendation engine across 5 quantitative axes and 4 years x 4 verified majors."
    )
    parser.add_argument("--json", action="store_true", help="Output full JSON report to stdout.")
    parser.add_argument("--output", type=Path, default=None, help="Optional file path to write JSON report.")
    args = parser.parse_args(argv)

    report = run_evaluation()
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if args.json:
        output = json.dumps(report, ensure_ascii=False, indent=2)
    else:
        output = format_report(report)

    try:
        print(output)
    except UnicodeEncodeError:
        sys.stdout.buffer.write((output + "\n").encode("utf-8", errors="replace"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
