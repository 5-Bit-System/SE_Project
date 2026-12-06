"""Phase 5 offline quantitative evaluation harness for the HUS recommendation engine.

Loads all 4 real HUS curriculum catalogs offline, evaluates 24 Golden Personas
(>= 6 per major), computes hard-constraint, recall, alignment, utilization, and
variant-diversity metrics, and runs a 12-term graduation simulation across all
4 programs.

Usage:
    python -m tools.evaluate_recommendations
    python -m tools.evaluate_recommendations --json
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass, field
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
from app.recommendation.scoring import (
    compute_transcript_context,
    stage_alignment_factor,
)
from app.rules import evaluate_eligibility
from app.services.recommendation_service import recommend, recommend_variants
from database.hus_db.catalog_builder import build_catalogs

EXPECTED_HUS_PROGRAMS: tuple[str, ...] = (
    "khdl_7460108_2022",
    "khmtt_7480113qtd_2022",
    "toan_hoc_7460101_2022",
    "toan_tin_7460117_2022",
)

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
        topic=0.105,
        keyword=0.105,
        course_type=0.455,
        workload=0.035,
        orientation=0.1,
        difficulty=0.1,
        career=0.1,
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


@dataclass(frozen=True)
class GoldenPersona:
    """Representative student profile used for quantitative evaluation."""

    persona_id: str
    program_id: str
    label: str
    stage: str
    request: RecommendationRequest
    cumulative_gpa4: float | None = None
    flexible_for_diversity: bool = False
    prioritize_improvements: bool = False
    expect_thesis_warning: bool = False
    expected_unlocked_codes: tuple[str, ...] = field(default_factory=tuple)


def _verify_catalog_copy(catalog: Catalog) -> Catalog:
    """Return an in-memory reviewed copy of a catalog for offline evaluation."""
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

    effective_passed = passed | in_progress
    for code in rec_codes:
        course = course_by_code.get(code)
        if course is None:
            violations.append(f"unknown_course:{code}")
            continue
        if code in improvement:
            continue
        for clause in course.prerequisites:
            if any(req in effective_passed for req in clause):
                continue
            # Co-enrollment depth <= 1: at least one option in `rec_set` whose own prereqs are already in `effective_passed`.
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

    return violations


def _build_term_snapshots(
    catalog: Catalog,
    track_id: str | None,
    path_id: str | None,
) -> dict[int, set[str]]:
    """Collect realistic cumulative passed sets at terms 0..8 via deterministic progression."""
    snapshots: dict[int, set[str]] = {0: set()}
    passed: set[str] = set()
    for term in range(1, 9):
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


def _major_topic_goal(program_id: str) -> str:
    if program_id == "khdl_7460108_2022":
        return "khoa học dữ liệu, học máy và thống kê"
    if program_id == "khmtt_7480113qtd_2022":
        return "trí tuệ nhân tạo, học máy và công nghệ phần mềm"
    if program_id == "toan_hoc_7460101_2022":
        return "giải tích, đại số và tối ưu hóa"
    return "tính toán khoa học, xác suất thống kê và học máy"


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


_PROGRAM_ALIAS: dict[str, str] = {
    "khdl_7460108_2022": "khdl",
    "khmtt_7480113qtd_2022": "khmtt",
    "toan_hoc_7460101_2022": "toan_hoc",
    "toan_tin_7460117_2022": "toan_tin",
}


def build_golden_personas(catalogs: dict[str, Catalog]) -> list[GoldenPersona]:
    """Construct 24 realistic Golden Personas (6 per major across all 4 HUS catalogs)."""
    personas: list[GoldenPersona] = []

    for pid in EXPECTED_HUS_PROGRAMS:
        catalog = catalogs[pid]
        alias = _PROGRAM_ALIAS.get(pid, pid)
        track_id, path_id = default_selection_for_catalog(catalog, track_index=0, path_index=0)
        alt_track_id, alt_path_id = default_selection_for_catalog(catalog, track_index=1, path_index=1)
        snaps = _build_term_snapshots(catalog, track_id, path_id)
        course_by_code = {c.code: c for c in catalog.courses}

        # 1. Year 1 Freshman (0 credits)
        personas.append(
            GoldenPersona(
                persona_id=f"{alias}_01_y1_freshman",
                program_id=pid,
                label=f"{catalog.program.name} — Năm 1 (0 TC)",
                stage="year_1",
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

        # 3. Year 3 Specialization + NLP topic goal + Pinned & Excluded + Heavy target
        t4_passed = set(snaps[4])
        t4_elig = [
            c
            for c in evaluate_eligibility(catalog, t4_passed, 22, track_id, path_id).eligible_courses
            if counts_toward_total(catalog, c) and c.requirement_type != "graduation"
        ]
        # Pin a lower-priority elective (or last eligible) and exclude the top-scoring eligible course.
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

        # 4. Year 4 Graduation / Thesis Eligible (GPA 3.40 >= 2.70)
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

        # 5. Year 4 Thesis GPA < 2.70 (2.35) + D/D+ GPA improvement candidates (prioritized)
        # Keep remaining credits >= 16 (by taking T5 snapshot minus thesis) or use T5 with remaining_terms=1
        # so thesis GPA advisory fires AND improvement courses have budget & priority over electives.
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
            key=lambda c: (-(len(c.topics or [])), c.credits, c.code),
        )
        imp_codes = [c.code for c in improvable_pool[:2]]
        imp_topics = [t for c in improvable_pool[:2] for t in (c.topics or [])]
        imp_goal = (
            f"Cải thiện điểm D/D+ để nâng GPA trước tốt nghiệp, ưu tiên {', '.join(imp_topics[:2])}"
            if imp_topics
            else "Cải thiện điểm D/D+ để nâng GPA"
        )
        personas.append(
            GoldenPersona(
                persona_id=f"{alias}_05_y4_low_gpa_improvement",
                program_id=pid,
                label=f"{catalog.program.name} — Năm 4 (GPA 2.35 < 2.70 + Cải thiện D/D+)",
                stage="year_4_low_gpa",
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
                    ranking_weights=VARIANT_WEIGHT_PRESETS["direction"],
                    goal=imp_goal,
                ),
                cumulative_gpa4=2.35,
                prioritize_improvements=True,
                expect_thesis_warning=True,
            )
        )

        # 6. Alternate Track/Path + English output (language="en") + Light target
        alt_snaps = _build_term_snapshots(catalog, alt_track_id, alt_path_id)
        t3_alt_passed = set(alt_snaps[3])
        personas.append(
            GoldenPersona(
                persona_id=f"{alias}_06_alt_track_en_light",
                program_id=pid,
                label=f"{catalog.program.name} — Track/Path thay thế (English + Tải nhẹ)",
                stage="mid_alt_en",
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

    return personas


def run_multi_term_graduation_sim(catalogs: dict[str, Catalog]) -> dict[str, dict[str, Any]]:
    """Simulate semester-by-semester progression from 0 credits to completion for all 4 catalogs."""
    results: dict[str, dict[str, Any]] = {}
    for pid in EXPECTED_HUS_PROGRAMS:
        catalog = catalogs[pid]
        track_id, path_id = default_selection_for_catalog(catalog, track_index=0, path_index=0)
        course_by_code = {c.code: c for c in catalog.courses}
        passed: set[str] = set()
        terms_taken = 0
        deadlocked = False
        all_terms_prereq_valid = True
        term_history: list[dict[str, Any]] = []

        for term in range(1, 13):
            progress = calculate_progress(catalog, passed, track_id, path_id)
            remaining = progress.total.remaining_credits or 0
            if remaining == 0:
                break

            rem_terms = max(1, math.ceil(remaining / 20))
            res = recommend(
                catalog,
                RecommendationRequest(
                    program_id=pid,
                    passed_course_codes=sorted(passed),
                    max_credits=20,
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

        final_progress = calculate_progress(catalog, passed, track_id, path_id)
        final_remaining = final_progress.total.remaining_credits or 0
        if final_remaining > 0:
            deadlocked = True

        results[pid] = {
            "program_id": pid,
            "program_name": catalog.program.name,
            "selected_track_id": track_id,
            "selected_graduation_path_id": path_id,
            "terms_taken": terms_taken,
            "final_earned_credits": final_progress.total.earned_credits,
            "required_credits": final_progress.total.required_credits,
            "remaining_credits": final_remaining,
            "deadlocked": deadlocked,
            "all_terms_prereq_valid": all_terms_prereq_valid,
            "term_history": term_history,
        }
    return results


def run_evaluation(catalogs: dict[str, Catalog] | None = None) -> dict[str, Any]:
    """Run the full Phase 5 quantitative evaluation and return the structured report dict."""
    hus_catalogs = catalogs if catalogs is not None else load_hus_catalogs()
    personas = build_golden_personas(hus_catalogs)

    hard_pass_count = 0
    eligible_retakes_total = 0
    captured_retakes_total = 0
    feasible_pins_total = 0
    included_pins_total = 0
    prioritized_imp_total = 0
    included_imp_total = 0
    stage_factors: list[float] = []
    credit_utils: list[float] = []
    flexible_checked = 0
    flexible_diverse = 0
    persona_reports: list[dict[str, Any]] = []

    for persona in personas:
        catalog = hus_catalogs[persona.program_id]
        req = persona.request
        res = recommend(catalog, req, cumulative_gpa4=persona.cumulative_gpa4)
        course_by_code = {c.code: c for c in catalog.courses}

        violations = _validate_bundle_hard_constraints(catalog, req, res)
        if not violations:
            hard_pass_count += 1

        selected_codes = {r.code for r in res.recommendations}
        passed_set = set(req.passed_course_codes)
        in_prog_set = set(req.in_progress_course_codes)
        excluded_set = set(req.excluded_course_codes)

        # Retake recall over eligible failed courses.
        elig = evaluate_eligibility(
            catalog,
            passed_set | in_prog_set,
            max_credits=min(30, (res.target_credits or req.max_credits) + res.credit_tolerance),
            selected_track_id=req.selected_track_id,
            selected_graduation_path_id=req.selected_graduation_path_id,
        )
        eligible_codes = {c.code for c in elig.eligible_courses if counts_toward_total(catalog, c)}
        eligible_failed = (set(req.failed_course_codes) & eligible_codes) - excluded_set - in_prog_set
        eligible_retakes_total += len(eligible_failed)
        captured_retakes_total += len(eligible_failed & selected_codes)

        # Pin adherence over feasible pinned courses.
        feasible_pins = (set(req.pinned_course_codes) & eligible_codes) - excluded_set - in_prog_set
        feasible_pins_total += len(feasible_pins)
        included_pins_total += len(feasible_pins & selected_codes)

        # Improvement recall when prioritized.
        if persona.prioritize_improvements and req.improvement_course_codes:
            eligible_imp = (
                set(req.improvement_course_codes) & passed_set
            ) - in_prog_set - excluded_set
            prioritized_imp_total += len(eligible_imp)
            included_imp_total += len(eligible_imp & selected_codes)

        # Stage alignment average across recommended courses.
        ctx = compute_transcript_context(
            catalog,
            passed_set | in_prog_set,
            failed_codes=set(req.failed_course_codes),
            selected_track_id=req.selected_track_id,
            selected_graduation_path_id=req.selected_graduation_path_id,
            target_remaining_terms=req.target_remaining_terms,
            cumulative_gpa4=persona.cumulative_gpa4,
            improvement_codes=set(req.improvement_course_codes),
            in_progress_codes=in_prog_set,
        )
        for item in res.recommendations:
            course = course_by_code.get(item.code)
            if course is not None:
                stage_factors.append(stage_alignment_factor(course, ctx))

        # Credit utilization ratio.
        if res.target_credits and res.target_credits > 0:
            credit_utils.append(min(1.0, res.selected_credits / res.target_credits))

        # Variant diversity check on flexible profiles.
        variant_codes_by_name: dict[str, list[str]] = {}
        if persona.flexible_for_diversity:
            flexible_checked += 1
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
            variant_codes_by_name = {
                name: sorted(codes) for name, codes in variant_sets.items()
            }
            if len(set(variant_sets.values())) > 1:
                flexible_diverse += 1

        persona_reports.append(
            {
                "persona_id": persona.persona_id,
                "program_id": persona.program_id,
                "label": persona.label,
                "stage": persona.stage,
                "language": req.language,
                "selected_credits": res.selected_credits,
                "target_credits": res.target_credits,
                "selected_courses": [r.code for r in res.recommendations],
                "hard_constraint_ok": not violations,
                "violations": violations,
                "variant_bundles": variant_codes_by_name,
            }
        )

    total_personas = len(personas)
    sim = run_multi_term_graduation_sim(hus_catalogs)

    return {
        "total_personas": total_personas,
        "hard_constraint_pass_rate": round(hard_pass_count / total_personas, 4) if total_personas else 0.0,
        "retake_recall": round(captured_retakes_total / eligible_retakes_total, 4)
        if eligible_retakes_total
        else 1.0,
        "pin_adherence_rate": round(included_pins_total / feasible_pins_total, 4)
        if feasible_pins_total
        else 1.0,
        "improvement_recall": round(included_imp_total / prioritized_imp_total, 4)
        if prioritized_imp_total
        else 1.0,
        "stage_alignment_avg": round(sum(stage_factors) / len(stage_factors), 4)
        if stage_factors
        else 1.0,
        "credit_utilization_avg": round(sum(credit_utils) / len(credit_utils), 4)
        if credit_utils
        else 0.0,
        "variant_diversity_rate": round(flexible_diverse / flexible_checked, 4)
        if flexible_checked
        else 0.0,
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
        },
        "multi_term_graduation_sim": sim,
        "personas": persona_reports,
    }


def format_report(report: dict[str, Any]) -> str:
    """Format quantitative evaluation report for human-readable CLI output."""
    lines = [
        "=== PHASE 5 RECOMMENDATION EVALUATION REPORT ===",
        f"Total Golden Personas   : {report['total_personas']}",
        f"Hard Constraint Pass    : {report['hard_constraint_pass_rate']:.2%}",
        f"Retake Recall (F)       : {report['retake_recall']:.2%}",
        f"Pin Adherence Rate      : {report['pin_adherence_rate']:.2%}",
        f"Improvement Recall (D)  : {report['improvement_recall']:.2%}",
        f"Stage Alignment Avg     : {report['stage_alignment_avg']:.4f}",
        f"Credit Utilization Avg  : {report['credit_utilization_avg']:.2%}",
        f"Variant Diversity Rate  : {report['variant_diversity_rate']:.2%}",
        "",
        "--- Multi-Term Graduation Simulation (Max 12 Terms @ 20 TC) ---",
    ]
    for pid, sim in report["multi_term_graduation_sim"].items():
        lines.append(
            f"  [{pid}] track={sim['selected_track_id']} path={sim['selected_graduation_path_id']} | "
            f"terms={sim['terms_taken']} | earned={sim['final_earned_credits']}/{sim['required_credits']} | "
            f"rem={sim['remaining_credits']} | deadlocked={sim['deadlocked']} | "
            f"prereqs_ok={sim['all_terms_prereq_valid']}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Evaluate HUS academic recommendation engine across 24 Golden Personas and 4 programs."
    )
    parser.add_argument("--json", action="store_true", help="Output full JSON report.")
    args = parser.parse_args(argv)

    report = run_evaluation()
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
