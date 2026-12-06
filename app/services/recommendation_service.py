import heapq
import logging
from dataclasses import dataclass

from app.academic_policies import gpa_gates
from app.models import (
    Catalog,
    Course,
    EligibilityResult,
    PlanExplanation,
    RankingWeights,
    RecommendationRequest,
    RecommendationResponse,
    RecommendedCourse,
)
from app.progress import counts_toward_total
from app.recommendation.explanation import (
    LLMPlanExplainer,
    build_deterministic_plan_explanation,
    build_grounded_explanation,
    configured_plan_explainer,
)
from app.recommendation.llm import LLMRanker
from app.recommendation.preference import PreferenceExtractor
from app.recommendation.ranking import KeywordRanker, Ranker
from app.recommendation.scoring import (
    combine_scores,
    compute_transcript_context,
    early_thesis_reason,
    gpa_thesis_advisory,
    is_thesis_course,
    pref_fit_score,
    softmax_probabilities,
    transcript_need_score,
)
from app.recommendation.validation import validate_ranking_output
from app.rules import _prepare_selection_context, evaluate_eligibility
from app.services.study_intent_service import resolve_study_intent
from app.transcript import resolve_program_id

logger = logging.getLogger(__name__)


@dataclass
class _CandidateEval:
    course: object
    pref_score: float
    need_score: float
    total_score: float
    probability: float
    signals: list[str]
    is_retake: bool
    is_improvement: bool = False
    co_prerequisite_clauses: tuple[tuple[str, ...], ...] = ()
    dag_layer: int = 0


def _group_allows(course, used_by_group: dict[str, int], group_required: dict[str, int]) -> bool:
    bounded = [gid for gid in course.choice_group_ids if gid in group_required]
    if not bounded:
        return True
    return any(used_by_group.get(gid, 0) < group_required[gid] for gid in bounded)


def _group_allows_item(
    item: _CandidateEval,
    used_by_group: dict[str, int],
    group_required: dict[str, int],
) -> bool:
    if item.is_improvement:
        return True
    return _group_allows(item.course, used_by_group, group_required)


def _is_bundle_prereq_valid(chosen: list[_CandidateEval]) -> bool:
    """Kiểm tra mọi môn học song hành trong tổ hợp đều mở được từ môn đã đạt."""
    reached = {item.course.code for item in chosen if not item.co_prerequisite_clauses}
    pending = [item for item in chosen if item.co_prerequisite_clauses]
    while pending:
        next_pending: list[_CandidateEval] = []
        progressed = False
        for item in pending:
            if all(any(req in reached for req in clause) for clause in item.co_prerequisite_clauses):
                reached.add(item.course.code)
                progressed = True
            else:
                next_pending.append(item)
        if not progressed:
            return False
        pending = next_pending
    return True


def _topological_order_pool(
    pool: list[_CandidateEval],
    utilities: dict[str, float],
) -> list[_CandidateEval]:
    """Sắp topo (Kahn) để tiên quyết luôn đứng trước môn phụ thuộc và giữ ưu tiên cặp cao."""
    by_code = {item.course.code: item for item in pool}
    pool_codes = set(by_code)
    dependents: dict[str, set[str]] = {code: set() for code in pool_codes}
    in_degree: dict[str, int] = {code: 0 for code in pool_codes}
    for item in pool:
        prereq_nodes = {
            req
            for clause in item.co_prerequisite_clauses
            for req in clause
            if req in pool_codes and req != item.course.code
        }
        in_degree[item.course.code] = len(prereq_nodes)
        for req in prereq_nodes:
            dependents[req].add(item.course.code)

    effective_priority: dict[str, float] = {}
    for item in sorted(
        pool,
        key=lambda ev: (-ev.dag_layer, -utilities[ev.course.code], ev.course.code),
    ):
        code = item.course.code
        child_priorities = [
            effective_priority[dep] for dep in dependents[code] if dep in effective_priority
        ]
        if child_priorities:
            best_pair = 0.5 * (utilities[code] + max(child_priorities))
            effective_priority[code] = max(utilities[code], best_pair)
        else:
            effective_priority[code] = utilities[code]

    heap: list[tuple[float, int, float, str]] = [
        (-effective_priority[code], by_code[code].dag_layer, -utilities[code], code)
        for code, deg in in_degree.items()
        if deg == 0
    ]
    heapq.heapify(heap)
    ordered: list[_CandidateEval] = []
    emitted: set[str] = set()

    while len(ordered) < len(pool):
        if not heap:
            # Phòng hờ vòng lặp OR tổng hợp: phá vòng theo tầng DAG nhỏ nhất.
            remaining_codes = sorted(
                pool_codes - emitted,
                key=lambda c: (by_code[c].dag_layer, -effective_priority[c], -utilities[c], c),
            )
            seed = remaining_codes[0]
            in_degree[seed] = 0
            heapq.heappush(heap, (-effective_priority[seed], by_code[seed].dag_layer, -utilities[seed], seed))
        _, _, _, code = heapq.heappop(heap)
        if code in emitted:
            continue
        emitted.add(code)
        ordered.append(by_code[code])
        for dep in dependents[code]:
            if dep in emitted:
                continue
            in_degree[dep] -= 1
            if in_degree[dep] <= 0:
                heapq.heappush(
                    heap,
                    (-effective_priority[dep], by_code[dep].dag_layer, -utilities[dep], dep),
                )
    return ordered


def _expand_co_prerequisite_candidates(
    catalog: Catalog,
    eligibility: EligibilityResult,
    base_eligible: list[Course],
    transcript_ctx,
    *,
    upper_credits: int,
    max_courses: int,
    course_type_only: str | None,
    allow_co_enrollment: bool = True,
    max_co_depth: int = 1,
    excluded_codes: set[str] | None = None,
    in_progress_codes: set[str] | None = None,
) -> tuple[list[Course], dict[str, tuple[tuple[str, ...], ...]], dict[str, int], dict[str, str]]:
    """Mở rộng tập ứng viên theo đồ thị DAG cho phép học cùng kỳ với môn tiên quyết."""
    course_by_code = {c.code: c for c in catalog.courses}
    excluded_set = excluded_codes or set()
    in_progress_set = in_progress_codes or set()
    effective_passed = set(eligibility.completed_course_codes)
    early_thesis_reasons: dict[str, str] = {}
    active: list[Course] = []
    dag_layers: dict[str, int] = {}
    raw_missing_clauses: dict[str, list[list[str]]] = {}

    for course in base_eligible:
        if course.code in excluded_set or course.code in in_progress_set:
            continue
        thesis_reason = early_thesis_reason(course, transcript_ctx)
        if thesis_reason is not None:
            early_thesis_reasons[course.code] = thesis_reason
        else:
            active.append(course)
            dag_layers[course.code] = 0

    active_codes = {c.code for c in active}
    available = effective_passed | active_codes | in_progress_set
    if allow_co_enrollment and max_co_depth > 0:
        layer = 1
        while layer <= max_co_depth:
            promoted: list[tuple[Course, list[list[str]]]] = []
            for blocked in eligibility.blocked_courses:
                if (
                    blocked.code in active_codes
                    or blocked.code in excluded_set
                    or blocked.code in in_progress_set
                ):
                    continue
                course = course_by_code.get(blocked.code)
                if course is None or not counts_toward_total(catalog, course):
                    continue
                if course_type_only and course.requirement_type != course_type_only:
                    continue
                if not blocked.reasons or any(r.kind != "missing_prerequisites" for r in blocked.reasons):
                    continue
                thesis_reason = early_thesis_reason(course, transcript_ctx)
                if thesis_reason is not None:
                    early_thesis_reasons[course.code] = thesis_reason
                    continue
                clauses = [clause for r in blocked.reasons for clause in r.missing_prerequisites]
                if clauses and all(any(req in available for req in clause) for clause in clauses):
                    promoted.append((course, clauses))
            if not promoted:
                break
            for course, clauses in promoted:
                active.append(course)
                active_codes.add(course.code)
                dag_layers[course.code] = layer
                raw_missing_clauses[course.code] = clauses
            available.update(course.code for course, _ in promoted)
            layer += 1

    co_clauses: dict[str, tuple[tuple[str, ...], ...]] = {
        code: tuple(
            tuple(req for req in clause if req in active_codes)
            for clause in clauses
        )
        for code, clauses in raw_missing_clauses.items()
    }

    # Lọc các môn phụ thuộc chắc chắn vượt giới hạn tín chỉ/số môn tối thiểu (cận dưới chắc chắn).
    while True:
        pruned: set[str] = set()
        for course in active:
            clauses = co_clauses.get(course.code, ())
            if not clauses:
                if course.credits > upper_credits or max_courses < 1:
                    pruned.add(course.code)
                continue
            if any(not clause for clause in clauses):
                pruned.add(course.code)
                continue
            must_have = {course.code}
            changed = True
            while changed:
                changed = False
                for code in list(must_have):
                    for clause in co_clauses.get(code, ()):
                        if len(clause) == 1 and clause[0] not in must_have:
                            must_have.add(clause[0])
                            changed = True
            must_credits = sum(course_by_code[code].credits for code in must_have)
            if must_credits > upper_credits or len(must_have) > max_courses:
                pruned.add(course.code)
                continue
            unsatisfied_or = [
                clause for clause in clauses if not any(req in must_have for req in clause)
            ]
            if any(
                all(must_credits + course_by_code[req].credits > upper_credits for req in clause)
                or len(must_have) + 1 > max_courses
                for clause in unsatisfied_or
            ):
                pruned.add(course.code)
        if not pruned:
            break
        active = [c for c in active if c.code not in pruned]
        active_codes = {c.code for c in active}
        co_clauses = {
            code: tuple(
                tuple(req for req in clause if req in active_codes)
                for clause in clauses
            )
            for code, clauses in co_clauses.items()
            if code in active_codes
        }

    return active, co_clauses, dag_layers, early_thesis_reasons


def _select_optimal_bundle(
    candidates: list[_CandidateEval],
    utilities: dict[str, float],
    *,
    target_credits: int,
    lower_credits: int,
    upper_credits: int,
    max_courses: int,
    group_earned: dict[str, int],
    group_required: dict[str, int],
    pinned_codes: set[str] | None = None,
) -> list[_CandidateEval]:
    """Chọn tổ hợp môn tối ưu tổng điểm phù hợp sao cho tổng TC nằm trong [L, U]."""
    if not candidates or max_courses <= 0 or upper_credits <= 0:
        return []

    # Giữ tập ứng viên có tính kiểm soát để Branch-and-Bound luôn < 5ms, đồng thời kéo theo tiên quyết bắt buộc.
    by_code = {item.course.code: item for item in candidates}
    pinned_set = set(pinned_codes or ()) & set(by_code)
    if len(candidates) > 28:
        pinned_items = [item for item in candidates if item.course.code in pinned_set]
        improvement_items = sorted(
            (
                item
                for item in candidates
                if item.is_improvement and item.course.code not in pinned_set
            ),
            key=lambda item: (-utilities[item.course.code], item.course.code),
        )[:10]
        reserved_codes = {item.course.code for item in pinned_items} | {
            item.course.code for item in improvement_items
        }
        top_part = [
            item for item in candidates if item.course.code not in reserved_codes
        ][:22]
        top_codes = reserved_codes | {item.course.code for item in top_part}
        small_fillers = sorted(
            (item for item in candidates if item.course.code not in top_codes),
            key=lambda item: (item.course.credits, -utilities[item.course.code], item.course.code),
        )[:6]
        pool = [*pinned_items, *improvement_items, *top_part, *small_fillers]
        pool_codes = {item.course.code for item in pool}
        queue_idx = 0
        while queue_idx < len(pool):
            item = pool[queue_idx]
            queue_idx += 1
            for clause in item.co_prerequisite_clauses:
                if item.course.code in pinned_set:
                    for req in clause:
                        if req in by_code and req not in pool_codes:
                            pool.append(by_code[req])
                            pool_codes.add(req)
                    continue
                if any(req in pool_codes for req in clause):
                    continue
                options = [req for req in clause if req in by_code]
                if options:
                    best_req = max(
                        options,
                        key=lambda code: (utilities[code], -by_code[code].course.credits, code),
                    )
                    pool.append(by_code[best_req])
                    pool_codes.add(best_req)
    else:
        pool = list(candidates)
        pool_codes = set(by_code)

    ordered_pool = _topological_order_pool(pool, utilities)

    mandatory: set[str] = set(pinned_set)
    if mandatory:
        changed = True
        while changed:
            changed = False
            for code in list(mandatory):
                item = by_code.get(code)
                if not item:
                    continue
                for clause in item.co_prerequisite_clauses:
                    if any(req in mandatory for req in clause):
                        continue
                    options = [req for req in clause if req in by_code]
                    if len(options) == 1:
                        mandatory.add(options[0])
                        changed = True

        mandatory_feasible = (
            mandatory <= pool_codes
            and len(mandatory) <= max_courses
            and sum(by_code[code].course.credits for code in mandatory) <= upper_credits
        )
        if mandatory_feasible:
            sim_used = dict(group_earned)
            for item in ordered_pool:
                if item.course.code not in mandatory:
                    continue
                if not _group_allows_item(item, sim_used, group_required):
                    mandatory_feasible = False
                    break
                if not item.is_improvement:
                    for gid in item.course.choice_group_ids:
                        if gid in group_required:
                            sim_used[gid] = sim_used.get(gid, 0) + item.course.credits
        if not mandatory_feasible:
            return _select_optimal_bundle(
                candidates,
                utilities,
                target_credits=target_credits,
                lower_credits=lower_credits,
                upper_credits=upper_credits,
                max_courses=max_courses,
                group_earned=group_earned,
                group_required=group_required,
                pinned_codes=None,
            )

    def score_subset(chosen: list[_CandidateEval], credits_sum: int) -> tuple:
        total_util = sum(utilities[item.course.code] + 0.05 for item in chosen)
        diff = abs(credits_sum - target_credits)
        in_band = lower_credits <= credits_sum <= upper_credits
        if in_band:
            objective = round(total_util - 0.08 * diff, 6)
            return (1, objective, -diff, int(credits_sum <= target_credits), round(total_util, 6))
        return (0, -diff, round(total_util, 6), credits_sum, 0)

    # Seed bằng greedy hợp lệ theo thứ tự topo-ưu tiên để đảm bảo luôn có lời giải cận tốt.
    best_chosen: list[_CandidateEval] = []
    seed_used = dict(group_earned)
    seed_codes: set[str] = set()
    seed_credits = 0
    if mandatory:
        seed_must = set(mandatory)
        changed = True
        while changed:
            changed = False
            for code in list(seed_must):
                item = by_code.get(code)
                if not item:
                    continue
                for clause in item.co_prerequisite_clauses:
                    if any(req in seed_must for req in clause):
                        continue
                    options = [req for req in clause if req in pool_codes]
                    if options:
                        best_req = max(
                            options,
                            key=lambda req: (utilities[req], -by_code[req].course.credits, req),
                        )
                        seed_must.add(best_req)
                        changed = True
        for item in ordered_pool:
            if item.course.code not in seed_must:
                continue
            if len(best_chosen) >= max_courses:
                break
            if seed_credits + item.course.credits > upper_credits:
                continue
            if not _group_allows_item(item, seed_used, group_required):
                continue
            clauses = item.co_prerequisite_clauses
            if clauses and not all(any(req in seed_codes for req in clause) for clause in clauses):
                continue
            best_chosen.append(item)
            seed_codes.add(item.course.code)
            seed_credits += item.course.credits
            if not item.is_improvement:
                for gid in item.course.choice_group_ids:
                    if gid in group_required:
                        seed_used[gid] = seed_used.get(gid, 0) + item.course.credits
        if not (mandatory <= seed_codes):
            best_chosen = []
            seed_used = dict(group_earned)
            seed_codes = set()
            seed_credits = 0

    if not mandatory or seed_codes:
        for item in ordered_pool:
            if item.course.code in seed_codes:
                continue
            if len(best_chosen) >= max_courses:
                break
            if seed_credits + item.course.credits > upper_credits:
                continue
            if not _group_allows_item(item, seed_used, group_required):
                continue
            clauses = item.co_prerequisite_clauses
            if clauses and not all(any(req in seed_codes for req in clause) for clause in clauses):
                continue
            best_chosen.append(item)
            seed_codes.add(item.course.code)
            seed_credits += item.course.credits
            if not item.is_improvement:
                for gid in item.course.choice_group_ids:
                    if gid in group_required:
                        seed_used[gid] = seed_used.get(gid, 0) + item.course.credits
    best_key = (
        score_subset(best_chosen, seed_credits)
        if best_chosen and (not mandatory or mandatory <= seed_codes)
        else (-1, 0, 0, 0, 0)
    )

    n = len(ordered_pool)
    suffix_max_credits = [0] * (n + 1)
    suffix_codes: list[set[str]] = [set() for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        suffix_max_credits[i] = suffix_max_credits[i + 1] + ordered_pool[i].course.credits
        suffix_codes[i] = suffix_codes[i + 1] | {ordered_pool[i].course.code}

    # Chuẩn bị suffix utility sắp giảm dần để ước lượng cận trên chặt.
    used_groups = dict(group_earned)
    chosen_codes: set[str] = set()
    current: list[_CandidateEval] = []
    nodes = 0
    max_nodes = 35000

    def dfs(idx: int, credits_sum: int, util_sum: float) -> None:
        nonlocal best_chosen, best_key, nodes
        nodes += 1
        if nodes > max_nodes:
            return
        if current and (not mandatory or mandatory <= chosen_codes):
            cand_key = score_subset(current, credits_sum)
            if cand_key > best_key and _is_bundle_prereq_valid(current):
                best_key = cand_key
                best_chosen = list(current)
        if idx >= n or len(current) >= max_courses:
            return
        if best_key[0] == 1 and credits_sum + suffix_max_credits[idx] < lower_credits:
            return
        rem_slots = max_courses - len(current)
        # Cận trên lạc quan khả chấp: chỉ xét các môn còn nhóm, đủ ngân sách và có thể thỏa tiên quyết.
        if best_key[0] == 1:
            rem_budget = upper_credits - credits_sum
            future_avail = chosen_codes | suffix_codes[idx]
            top_utils = sorted(
                (
                    utilities[ordered_pool[j].course.code] + 0.05
                    for j in range(idx, n)
                    if ordered_pool[j].course.credits <= rem_budget
                    and _group_allows_item(ordered_pool[j], used_groups, group_required)
                    and (
                        not ordered_pool[j].co_prerequisite_clauses
                        or all(
                            any(req in future_avail for req in clause)
                            for clause in ordered_pool[j].co_prerequisite_clauses
                        )
                    )
                ),
                reverse=True,
            )[:rem_slots]
            optimistic = util_sum + sum(top_utils)
            if round(optimistic, 6) < best_key[1]:
                return

        item = ordered_pool[idx]
        course = item.course
        clauses = item.co_prerequisite_clauses
        prereqs_ok = not clauses or all(
            any(req in chosen_codes for req in clause) for clause in clauses
        )
        is_mandatory = course.code in mandatory
        if (
            prereqs_ok
            and credits_sum + course.credits <= upper_credits
            and _group_allows_item(item, used_groups, group_required)
        ):
            bounded = (
                []
                if item.is_improvement
                else [gid for gid in course.choice_group_ids if gid in group_required]
            )
            for gid in bounded:
                used_groups[gid] = used_groups.get(gid, 0) + course.credits
            chosen_codes.add(course.code)
            current.append(item)
            dfs(idx + 1, credits_sum + course.credits, util_sum + utilities[course.code] + 0.05)
            current.pop()
            chosen_codes.remove(course.code)
            for gid in bounded:
                used_groups[gid] -= course.credits

        if not is_mandatory:
            dfs(idx + 1, credits_sum, util_sum)

    dfs(0, 0, 0.0)
    if mandatory and (not best_chosen or not (mandatory <= {item.course.code for item in best_chosen})):
        return _select_optimal_bundle(
            candidates,
            utilities,
            target_credits=target_credits,
            lower_credits=lower_credits,
            upper_credits=upper_credits,
            max_courses=max_courses,
            group_earned=group_earned,
            group_required=group_required,
            pinned_codes=None,
        )
    assert _is_bundle_prereq_valid(best_chosen)
    return best_chosen


@dataclass
class _PreparedRecommendation:
    intent: object
    preference: object
    effective_tolerance: int
    target_credits: int
    lower_credits: int
    upper_credits: int
    max_courses: int
    eligibility: EligibilityResult
    eligibility_reasons_by_code: dict[str, list[str]]
    candidates: list[Course]
    active_candidates: list[Course]
    active_by_code: dict[str, Course]
    co_clauses_by_code: dict[str, tuple[tuple[str, ...], ...]]
    dag_layers: dict[str, int]
    early_thesis_reasons: dict[str, str]
    transcript_ctx: object
    failed: set[str]
    in_progress: set[str]
    excluded: set[str]
    improvement: set[str]
    pinned_requested: set[str]
    valid_pinned: set[str]
    shared_warnings: list[str]
    blocked_summary: dict[str, int]
    thesis_min_gpa4: float


def _prepare_recommendation_context(
    catalog: Catalog,
    request: RecommendationRequest,
    *,
    preference_extractor: PreferenceExtractor | None = None,
    eligibility: EligibilityResult | None = None,
    cumulative_gpa4: float | None = None,
    require_ready_intent: bool = True,
    max_courses_override: int | None = None,
) -> _PreparedRecommendation:
    if resolve_program_id(request.program_id) != catalog.program.program_id:
        raise ValueError("Ngành đã chọn không khớp catalog")
    known = {course.code for course in catalog.courses}
    course_by_code = {course.code: course for course in catalog.courses}
    passed = set(request.passed_course_codes)
    unknown = passed - known
    if unknown:
        raise ValueError("Mã môn không thuộc catalog đã chọn: " + ", ".join(sorted(unknown)))
    failed = set(request.failed_course_codes) & known
    in_progress = (set(request.in_progress_course_codes) & known) - passed
    effective_passed = passed | in_progress
    excluded = set(request.excluded_course_codes) & known
    conflict_pin = set(request.pinned_course_codes) & excluded
    pinned_requested = (set(request.pinned_course_codes) & known) - excluded
    improvement = (set(request.improvement_course_codes) & known & passed) - in_progress - excluded

    intent = resolve_study_intent(
        request.goal,
        catalog,
        form_input=request.form_input,
        legacy_preference=request.preference,
        extractor=preference_extractor,
        max_credits=request.max_credits,
        max_courses=request.limit,
    )
    preference = intent.preference
    # Ràng buộc cứng từ câu chat ("tối đa N tín chỉ") giữ tolerance = 0; mục tiêu bình thường dùng ±2.
    is_hard_text_cap = intent.diagnostics.field_sources.get("target_credits") == "text_rule"
    effective_tolerance = 0 if is_hard_text_cap else request.credit_tolerance
    target_credits = intent.max_credits
    upper_credits = min(30, target_credits + effective_tolerance)
    lower_credits = max(1, target_credits - effective_tolerance)
    max_courses_eff = max_courses_override if max_courses_override is not None else intent.max_courses

    eligibility = eligibility or evaluate_eligibility(
        catalog,
        effective_passed,
        max_credits=upper_credits,
        selected_track_id=request.selected_track_id,
        selected_graduation_path_id=request.selected_graduation_path_id,
    )
    eligibility_reasons_by_code = {
        code: list(reasons) for code, reasons in eligibility.eligible_reasons.items()
    }
    candidates = [
        c
        for c in eligibility.eligible_courses
        if counts_toward_total(catalog, c) and c.code not in in_progress and c.code not in excluded
    ]

    course_type_only = (
        preference.course_type
        if preference.course_type_mode == "only" and preference.course_type
        else None
    )
    if course_type_only:
        candidates = [c for c in candidates if c.requirement_type == course_type_only]

    warnings = intent.diagnostics.warnings.copy()
    if in_progress:
        warnings.append(
            f"Đang giả định hoàn thành {len(in_progress)} học phần đang học kỳ này "
            f"({', '.join(sorted(in_progress))}) để mở khóa môn nối tiếp; "
            "nếu không đạt môn tiên quyết, cần điều chỉnh lại kế hoạch."
        )
    if conflict_pin:
        warnings.append(
            f"Các học phần {', '.join(sorted(conflict_pin))} vừa nằm trong danh sách ghim "
            "vừa nằm trong danh sách loại trừ; hệ thống ưu tiên loại trừ."
        )

    blocked_summary: dict[str, int] = {}
    for blocked in eligibility.blocked_courses:
        for reason in blocked.reasons:
            blocked_summary[reason.kind] = blocked_summary.get(reason.kind, 0) + 1

    if request.thesis_min_gpa4 is not None:
        thesis_min_gpa4 = float(request.thesis_min_gpa4)
    else:
        thesis_gate = gpa_gates(catalog.program.program_id).get("thesis")
        thesis_min_gpa4 = float(thesis_gate.min_gpa4) if thesis_gate is not None else 2.7

    if require_ready_intent and intent.diagnostics.status != "ready":
        return _PreparedRecommendation(
            intent=intent,
            preference=preference,
            effective_tolerance=effective_tolerance,
            target_credits=target_credits,
            lower_credits=lower_credits,
            upper_credits=upper_credits,
            max_courses=max_courses_eff,
            eligibility=eligibility,
            eligibility_reasons_by_code=eligibility_reasons_by_code,
            candidates=candidates,
            active_candidates=[],
            active_by_code={},
            co_clauses_by_code={},
            dag_layers={},
            early_thesis_reasons={},
            transcript_ctx=None,
            failed=failed,
            in_progress=in_progress,
            excluded=excluded,
            improvement=improvement,
            pinned_requested=pinned_requested,
            valid_pinned=set(),
            shared_warnings=warnings,
            blocked_summary=blocked_summary,
            thesis_min_gpa4=thesis_min_gpa4,
        )

    transcript_ctx = compute_transcript_context(
        catalog,
        effective_passed,
        failed_codes=failed,
        selected_track_id=request.selected_track_id,
        selected_graduation_path_id=request.selected_graduation_path_id,
        target_remaining_terms=request.target_remaining_terms,
        cumulative_gpa4=cumulative_gpa4,
        improvement_codes=improvement,
        in_progress_codes=in_progress,
    )
    if (
        transcript_ctx.remaining_total_credits is not None
        and 0 < transcript_ctx.remaining_total_credits < lower_credits
        and effective_passed
    ):
        target_credits = min(target_credits, transcript_ctx.remaining_total_credits)
        lower_credits = max(1, target_credits - effective_tolerance)
        upper_credits = min(30, target_credits + effective_tolerance)
        warnings.append(
            f"Bạn chỉ còn thiếu {transcript_ctx.remaining_total_credits} tín chỉ theo CTĐT; "
            f"hệ thống đã điều chỉnh mục tiêu gợi ý sát phần tín chỉ còn lại."
        )

    active_candidates, co_clauses_by_code, dag_layers, early_thesis_reasons = (
        _expand_co_prerequisite_candidates(
            catalog,
            eligibility,
            candidates,
            transcript_ctx,
            upper_credits=upper_credits,
            max_courses=max_courses_eff,
            course_type_only=course_type_only,
            allow_co_enrollment=request.allow_co_enrollment,
            max_co_depth=1,
            excluded_codes=excluded,
            in_progress_codes=in_progress,
        )
    )
    active_by_code = {c.code: c for c in active_candidates}

    if improvement:
        (
            _,
            _,
            selected_track_groups,
            all_track_groups,
            _,
            _,
            selected_path_courses,
            path_course_ids,
        ) = _prepare_selection_context(
            catalog,
            request.selected_track_id,
            request.selected_graduation_path_id,
        )
        improvement_reason = (
            "Học phần đã đạt điểm D/D+ — đủ điều kiện đăng ký học cải thiện điểm theo Quy chế VNU 3626/2022."
        )
        for code in sorted(improvement):
            course = course_by_code[code]
            if catalog.program.catalog_status != "verified" or course.source_status != "verified":
                continue
            if not counts_toward_total(catalog, course):
                continue
            if course_type_only and course.requirement_type != course_type_only:
                continue
            if course.requirement_type == "graduation":
                continue
            if course.credits > upper_credits or max_courses_eff < 1:
                continue
            if request.selected_track_id and course.choice_group_ids:
                track_groups = set(course.choice_group_ids) & all_track_groups
                if track_groups and not (track_groups & selected_track_groups):
                    continue
            if (
                request.selected_graduation_path_id
                and course.code in path_course_ids
                and course.code not in selected_path_courses
            ):
                continue
            if code not in active_by_code:
                active_candidates.append(course)
                active_by_code[code] = course
                dag_layers[code] = 0
            eligibility_reasons_by_code[code] = [improvement_reason]

    for code in sorted(pinned_requested - set(active_by_code)):
        warnings.append(
            f"Không thể ghim {code} vì học phần chưa đủ điều kiện hoặc không thuộc phạm vi chương trình."
        )
    valid_pinned = pinned_requested & set(active_by_code)

    if early_thesis_reasons:
        deferred_codes = ", ".join(sorted(early_thesis_reasons))
        if transcript_ctx.target_remaining_terms is not None and transcript_ctx.target_remaining_terms > 1:
            warnings.append(
                f"Đã tạm hoãn {deferred_codes} (Khóa luận tốt nghiệp) khỏi gợi ý kỳ tới "
                f"vì mục tiêu tốt nghiệp còn {transcript_ctx.target_remaining_terms} học kỳ."
            )
        else:
            warnings.append(
                f"Đã tạm hoãn {deferred_codes} (Khóa luận tốt nghiệp) khỏi gợi ý kỳ tới "
                "do bảng điểm hiện chưa ở giai đoạn tốt nghiệp cuối khóa."
            )
        gpa_advisory = gpa_thesis_advisory(transcript_ctx, thesis_min_gpa4=thesis_min_gpa4)
        if gpa_advisory and gpa_advisory not in warnings:
            warnings.append(gpa_advisory)

    return _PreparedRecommendation(
        intent=intent,
        preference=preference,
        effective_tolerance=effective_tolerance,
        target_credits=target_credits,
        lower_credits=lower_credits,
        upper_credits=upper_credits,
        max_courses=max_courses_eff,
        eligibility=eligibility,
        eligibility_reasons_by_code=eligibility_reasons_by_code,
        candidates=candidates,
        active_candidates=active_candidates,
        active_by_code=active_by_code,
        co_clauses_by_code=co_clauses_by_code,
        dag_layers=dag_layers,
        early_thesis_reasons=early_thesis_reasons,
        transcript_ctx=transcript_ctx,
        failed=failed,
        in_progress=in_progress,
        excluded=excluded,
        improvement=improvement,
        pinned_requested=pinned_requested,
        valid_pinned=valid_pinned,
        shared_warnings=warnings,
        blocked_summary=blocked_summary,
        thesis_min_gpa4=thesis_min_gpa4,
    )


def _finalize_selected_items(
    catalog: Catalog,
    request: RecommendationRequest,
    prepared: _PreparedRecommendation,
    chosen_evals: list[_CandidateEval],
    warnings: list[str],
    *,
    chosen_pinned: set[str],
) -> tuple[list[RecommendedCourse], int, dict[str, list[str]]]:
    selected_codes = {ev.course.code for ev in chosen_evals}
    co_enrolled_prereqs: dict[str, list[str]] = {}
    selected: list[RecommendedCourse] = []
    total = 0
    for ev in chosen_evals:
        course = ev.course
        co_prereqs: list[str] = []
        if ev.co_prerequisite_clauses:
            for clause in ev.co_prerequisite_clauses:
                for req in clause:
                    if req in selected_codes and req not in co_prereqs:
                        co_prereqs.append(req)
        if co_prereqs:
            co_enrolled_prereqs[course.code] = co_prereqs
            prereq_joined = ", ".join(co_prereqs)
            item_eligibility_reasons = [
                f"Đủ điều kiện học cùng kỳ với học phần tiên quyết {prereq_joined}."
            ]
            item_signals = [
                *ev.signals,
                f"Học song hành cùng học phần tiên quyết {prereq_joined} trong học kỳ này.",
            ]
        else:
            item_eligibility_reasons = prepared.eligibility_reasons_by_code.get(course.code, [])
            item_signals = ev.signals
        explanation, fit = build_grounded_explanation(
            course,
            prepared.preference,
            item_eligibility_reasons,
            ev.total_score,
            transcript_signals=item_signals,
        )
        selected.append(
            RecommendedCourse(
                code=course.code,
                name=course.name,
                credits=course.credits,
                reason=explanation,
                rank=len(selected) + 1,
                score=ev.total_score,
                fit_probability=ev.probability,
                match_score_pct=int(round(max(0.0, min(1.0, ev.total_score)) * 100)),
                is_retake=ev.is_retake,
                is_improvement=(course.code in prepared.improvement),
                is_pinned=(course.code in chosen_pinned),
                transcript_signals=item_signals,
                eligibility_reason=item_eligibility_reasons,
                fit_reason=fit,
                source_status=catalog.program.catalog_status,
                offering_status="unknown",
            )
        )
        total += course.credits

    if co_enrolled_prereqs:
        warnings.append(
            f"Tổ hợp có học phần gợi ý học song hành cùng môn tiên quyết ({', '.join(sorted(co_enrolled_prereqs))}); "
            "hãy kiểm tra quy định đăng ký song hành của Khoa và Cổng ĐKMH trước khi đăng ký."
        )

    selected_path_has_thesis = bool(
        request.selected_graduation_path_id
        and any(
            p.id == request.selected_graduation_path_id
            and any(is_thesis_course(c) for c in catalog.courses if c.code in set(p.course_codes))
            for p in catalog.program.graduation_selection.paths
        )
    )
    if (
        prepared.early_thesis_reasons
        or any(is_thesis_course(ev.course) for ev in chosen_evals)
        or selected_path_has_thesis
    ):
        gpa_advisory = gpa_thesis_advisory(
            prepared.transcript_ctx, thesis_min_gpa4=prepared.thesis_min_gpa4
        )
        if gpa_advisory and gpa_advisory not in warnings:
            warnings.append(gpa_advisory)

    if catalog.program.catalog_status != "verified":
        warnings.append("Catalog chưa được xác minh đầy đủ; kết quả chỉ dùng thử, không phải tư vấn học vụ.")
    warnings.append("Trạng thái mở lớp trong học kỳ chưa được xác minh từ dữ liệu hiện có.")
    if prepared.preference.interest_topics and not any(c.topics for c in prepared.active_candidates):
        warnings.append("Metadata chủ đề của các môn còn thiếu; chưa đủ căn cứ chấm phù hợp theo nhãn chủ đề.")
    return selected, total, co_enrolled_prereqs


def _build_plan_explanation_for_bundle(
    catalog: Catalog,
    request: RecommendationRequest,
    prepared: _PreparedRecommendation,
    selected: list[RecommendedCourse],
    total: int,
    ranking_weights: RankingWeights,
    warnings: list[str],
    co_enrolled_prereqs: dict[str, list[str]],
    *,
    plan_explainer: LLMPlanExplainer | None = None,
    allow_llm_explanation: bool = True,
) -> PlanExplanation:
    omitted_eligible_count = max(0, len(prepared.active_candidates) - len(selected))
    deterministic_plan = build_deterministic_plan_explanation(
        catalog,
        selected,
        prepared.active_by_code,
        prepared.preference,
        prepared.transcript_ctx,
        target_credits=prepared.target_credits,
        selected_credits=total,
        credit_tolerance=prepared.effective_tolerance,
        omitted_eligible_count=omitted_eligible_count,
        ranking_weights=ranking_weights,
        warnings=warnings,
        co_enrolled_prereqs=co_enrolled_prereqs,
        thesis_min_gpa4=prepared.thesis_min_gpa4,
        language=request.language,
    )
    if allow_llm_explanation and request.include_narrative and selected:
        active_explainer = plan_explainer if plan_explainer is not None else configured_plan_explainer()
        if active_explainer is not None:
            return active_explainer.explain(
                catalog,
                selected,
                prepared.active_by_code,
                prepared.preference,
                prepared.transcript_ctx,
                target_credits=prepared.target_credits,
                selected_credits=total,
                credit_tolerance=prepared.effective_tolerance,
                omitted_eligible_count=omitted_eligible_count,
                ranking_weights=ranking_weights,
                warnings=warnings,
                fallback=deterministic_plan,
                co_enrolled_prereqs=co_enrolled_prereqs,
                thesis_min_gpa4=prepared.thesis_min_gpa4,
                language=request.language,
            )
    return deterministic_plan


def _score_and_select_bundle(
    catalog: Catalog,
    request: RecommendationRequest,
    prepared: _PreparedRecommendation,
    ranking_weights: RankingWeights,
    need_by_code: dict[str, tuple[float, list[str]]],
    *,
    ranker: Ranker | None = None,
    llm_ranker: LLMRanker | None = None,
    what_if: bool = False,
    plan_explainer: LLMPlanExplainer | None = None,
    allow_llm_explanation: bool = True,
) -> RecommendationResponse:
    warnings = list(prepared.shared_warnings)
    eval_by_code: dict[str, _CandidateEval] = {}
    for course in prepared.active_candidates:
        p_score = pref_fit_score(course, prepared.preference, ranking_weights)
        n_score, signals = need_by_code[course.code]
        t_score = combine_scores(
            p_score,
            n_score,
            ranking_weights,
            early_thesis_penalty=False,
            is_retake=course.code in prepared.failed,
        )
        eval_by_code[course.code] = _CandidateEval(
            course=course,
            pref_score=p_score,
            need_score=n_score,
            total_score=t_score,
            probability=0.0,
            signals=signals,
            is_retake=course.code in prepared.failed,
            is_improvement=course.code in prepared.improvement,
            co_prerequisite_clauses=prepared.co_clauses_by_code.get(course.code, ()),
            dag_layer=prepared.dag_layers.get(course.code, 0),
        )

    ordered_evals_for_prob = [eval_by_code[c.code] for c in prepared.active_candidates]
    probs = softmax_probabilities([ev.total_score for ev in ordered_evals_for_prob])
    for ev, prob in zip(ordered_evals_for_prob, probs, strict=True):
        ev.probability = prob

    backend_name = "probabilistic-transcript-dp-v2"
    explicit_order: list[str] | None = None
    if prepared.active_candidates and (ranker is not None or llm_ranker is not None):
        try:
            active_ranker = ranker or llm_ranker
            if isinstance(active_ranker, (KeywordRanker, LLMRanker)):
                ranking = active_ranker.rank(
                    prepared.active_candidates,
                    request.goal,
                    preference=prepared.preference,
                    weights=ranking_weights,
                )
            else:
                ranking = active_ranker.rank(prepared.active_candidates, request.goal)
            backend_name = (
                f"custom:{active_ranker.__class__.__name__}"
                if ranker is not None
                else f"llm:{active_ranker.__class__.__name__}"
            )
            ordered_codes, validation_warnings = validate_ranking_output(
                ranking, set(prepared.active_by_code)
            )
            warnings.extend(validation_warnings)
            if prepared.active_candidates and not ordered_codes:
                backend_name = "probabilistic-transcript-dp-v2"
                warnings.append("Output ranking không có mã eligible hợp lệ; đã dùng toàn bộ fallback deterministic.")
            else:
                explicit_order = ordered_codes
        except Exception as exc:
            logger.warning("Ranking fallback: %s", type(exc).__name__)
            warnings.append("LLM/bộ xếp hạng gặp lỗi; đã dùng thứ tự deterministic dự phòng.")

    if explicit_order is not None:
        fallback_rest = sorted(
            (c.code for c in prepared.active_candidates if c.code not in explicit_order),
            key=lambda code: (-eval_by_code[code].total_score, code),
        )
        ordered_codes = [*explicit_order, *fallback_rest]
        utilities = {
            code: max(0.01, 1.0 - idx * 0.01)
            for idx, code in enumerate(ordered_codes)
        }
        ranked_evals = [eval_by_code[code] for code in ordered_codes]
    else:
        ranked_evals = sorted(
            eval_by_code.values(),
            key=lambda ev: (-ev.total_score, -ev.pref_score, ev.course.code),
        )
        utilities = {ev.course.code: ev.total_score for ev in ranked_evals}

    chosen_evals = _select_optimal_bundle(
        ranked_evals,
        utilities,
        target_credits=prepared.target_credits,
        lower_credits=prepared.lower_credits,
        upper_credits=prepared.upper_credits,
        max_courses=prepared.max_courses,
        group_earned=prepared.transcript_ctx.group_earned,
        group_required=prepared.transcript_ctx.group_required,
        pinned_codes=prepared.valid_pinned or None,
    )
    chosen_evals.sort(key=lambda ev: (-utilities[ev.course.code], ev.course.code))

    selected_codes = {ev.course.code for ev in chosen_evals}
    if prepared.valid_pinned and not (prepared.valid_pinned <= selected_codes):
        warnings.append(
            f"Không thể giữ toàn bộ học phần đã ghim ({', '.join(sorted(prepared.valid_pinned))}) "
            "vì vượt quá giới hạn tín chỉ, số môn hoặc nhóm tự chọn; đã chọn tổ hợp thay thế."
        )
    chosen_pinned = prepared.valid_pinned & selected_codes

    selected, total, co_enrolled_prereqs = _finalize_selected_items(
        catalog,
        request,
        prepared,
        chosen_evals,
        warnings,
        chosen_pinned=chosen_pinned,
    )
    assert total <= prepared.upper_credits and total <= 30 and len(selected) <= prepared.max_courses

    plan_explanation = _build_plan_explanation_for_bundle(
        catalog,
        request,
        prepared,
        selected,
        total,
        ranking_weights,
        warnings,
        co_enrolled_prereqs,
        plan_explainer=plan_explainer,
        allow_llm_explanation=allow_llm_explanation,
    )

    return RecommendationResponse(
        program_id=catalog.program.program_id,
        catalog_status=catalog.program.catalog_status,
        recommendations=selected,
        eligible_count=len(prepared.active_candidates),
        target_credits=prepared.target_credits,
        selected_credits=total,
        credit_tolerance=prepared.effective_tolerance,
        warnings=warnings,
        preference=prepared.preference,
        ranking_backend=backend_name,
        ranking_version="v2",
        blocked_summary=prepared.blocked_summary,
        ranking_weights=ranking_weights,
        what_if=what_if,
        intent=prepared.intent.diagnostics,
        plan_explanation=plan_explanation,
    )


def recommend(
    catalog: Catalog,
    request: RecommendationRequest,
    ranker: Ranker | None = None,
    preference_extractor: PreferenceExtractor | None = None,
    llm_ranker: LLMRanker | None = None,
    eligibility: EligibilityResult | None = None,
    what_if: bool = False,
    plan_explainer: LLMPlanExplainer | None = None,
    cumulative_gpa4: float | None = None,
) -> RecommendationResponse:
    prepared = _prepare_recommendation_context(
        catalog,
        request,
        preference_extractor=preference_extractor,
        eligibility=eligibility,
        cumulative_gpa4=cumulative_gpa4,
        require_ready_intent=True,
    )
    ranking_weights = request.ranking_weights or RankingWeights()
    if prepared.intent.diagnostics.status != "ready":
        return RecommendationResponse(
            program_id=catalog.program.program_id,
            catalog_status=catalog.program.catalog_status,
            recommendations=[],
            eligible_count=len(prepared.candidates),
            target_credits=prepared.target_credits,
            selected_credits=0,
            credit_tolerance=prepared.effective_tolerance,
            preference=prepared.preference,
            warnings=[*prepared.shared_warnings, *prepared.intent.diagnostics.questions],
            ranking_weights=ranking_weights,
            what_if=what_if,
            intent=prepared.intent.diagnostics,
            plan_explanation=None,
        )

    need_by_code = {
        c.code: transcript_need_score(c, prepared.transcript_ctx)
        for c in prepared.active_candidates
    }
    return _score_and_select_bundle(
        catalog,
        request,
        prepared,
        ranking_weights,
        need_by_code,
        ranker=ranker,
        llm_ranker=llm_ranker,
        what_if=what_if,
        plan_explainer=plan_explainer,
        allow_llm_explanation=True,
    )


def recommend_variants(
    catalog: Catalog,
    base_request: RecommendationRequest,
    variant_weights: dict[str, RankingWeights],
    *,
    primary_variant: str = "balanced",
    preference_extractor: PreferenceExtractor | None = None,
    plan_explainer: LLMPlanExplainer | None = None,
    cumulative_gpa4: float | None = None,
) -> dict[str, RecommendationResponse]:
    """Đánh giá nhiều bộ trọng số phương án trên cùng ngữ cảnh eligibility và bảng điểm."""
    prepared = _prepare_recommendation_context(
        catalog,
        base_request,
        preference_extractor=preference_extractor,
        eligibility=None,
        cumulative_gpa4=cumulative_gpa4,
        require_ready_intent=True,
    )
    if not variant_weights:
        return {}
    if prepared.intent.diagnostics.status != "ready":
        early_warnings = [*prepared.shared_warnings, *prepared.intent.diagnostics.questions]
        return {
            name: RecommendationResponse(
                program_id=catalog.program.program_id,
                catalog_status=catalog.program.catalog_status,
                recommendations=[],
                eligible_count=len(prepared.candidates),
                target_credits=prepared.target_credits,
                selected_credits=0,
                credit_tolerance=prepared.effective_tolerance,
                preference=prepared.preference,
                warnings=list(early_warnings),
                ranking_weights=weights,
                intent=prepared.intent.diagnostics,
                plan_explanation=None,
            )
            for name, weights in variant_weights.items()
        }

    need_by_code = {
        c.code: transcript_need_score(c, prepared.transcript_ctx)
        for c in prepared.active_candidates
    }
    return {
        name: _score_and_select_bundle(
            catalog,
            base_request,
            prepared,
            weights,
            need_by_code,
            plan_explainer=plan_explainer,
            allow_llm_explanation=(name == primary_variant),
        )
        for name, weights in variant_weights.items()
    }


def explain_selected_bundle(
    catalog: Catalog,
    request: RecommendationRequest,
    selected_course_codes: list[str],
    *,
    preference_extractor: PreferenceExtractor | None = None,
    plan_explainer: LLMPlanExplainer | None = None,
    cumulative_gpa4: float | None = None,
) -> PlanExplanation:
    """Sinh giải thích cho tổ hợp môn đã chọn sẵn sau khi xác thực điều kiện hợp lệ."""
    known = {course.code for course in catalog.courses}
    dedup_codes = list(dict.fromkeys(selected_course_codes))
    unknown_selected = set(dedup_codes) - known
    if unknown_selected:
        raise ValueError(
            "Mã môn không thuộc catalog đã chọn: " + ", ".join(sorted(unknown_selected))
        )

    prepared = _prepare_recommendation_context(
        catalog,
        request,
        preference_extractor=preference_extractor,
        eligibility=None,
        cumulative_gpa4=cumulative_gpa4,
        require_ready_intent=False,
        max_courses_override=max(request.limit, len(dedup_codes)),
    )

    ineligible = [code for code in dedup_codes if code not in prepared.active_by_code]
    if ineligible:
        raise ValueError(
            "Học phần chưa đủ điều kiện hoặc không thuộc phạm vi chương trình: "
            + ", ".join(ineligible)
        )

    ranking_weights = request.ranking_weights or RankingWeights()
    selected_evals: list[_CandidateEval] = []
    for code in dedup_codes:
        course = prepared.active_by_code[code]
        p_score = pref_fit_score(course, prepared.preference, ranking_weights)
        n_score, signals = transcript_need_score(course, prepared.transcript_ctx)
        t_score = combine_scores(
            p_score,
            n_score,
            ranking_weights,
            early_thesis_penalty=False,
            is_retake=course.code in prepared.failed,
        )
        selected_evals.append(
            _CandidateEval(
                course=course,
                pref_score=p_score,
                need_score=n_score,
                total_score=t_score,
                probability=0.0,
                signals=signals,
                is_retake=course.code in prepared.failed,
                is_improvement=course.code in prepared.improvement,
                co_prerequisite_clauses=prepared.co_clauses_by_code.get(course.code, ()),
                dag_layer=prepared.dag_layers.get(course.code, 0),
            )
        )

    if selected_evals and not _is_bundle_prereq_valid(selected_evals):
        raise ValueError(
            "Tổ hợp học phần đã chọn chưa thỏa điều kiện tiên quyết song hành."
        )

    probs = softmax_probabilities([ev.total_score for ev in selected_evals])
    for ev, prob in zip(selected_evals, probs, strict=True):
        ev.probability = prob

    warnings = list(prepared.shared_warnings)
    chosen_pinned = prepared.valid_pinned & set(dedup_codes)
    selected, total, co_enrolled_prereqs = _finalize_selected_items(
        catalog,
        request,
        prepared,
        selected_evals,
        warnings,
        chosen_pinned=chosen_pinned,
    )
    return _build_plan_explanation_for_bundle(
        catalog,
        request,
        prepared,
        selected,
        total,
        ranking_weights,
        warnings,
        co_enrolled_prereqs,
        plan_explainer=plan_explainer,
        allow_llm_explanation=True,
    )
