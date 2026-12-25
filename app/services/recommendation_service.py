import heapq
import logging
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from math import ceil
from typing import NamedTuple

from app.academic_policies import gpa_gates
from app.models import (
    BlockedReason,
    Catalog,
    Course,
    CourseRef,
    EligibilityResult,
    PlanExplanation,
    PrerequisiteAlert,
    RankingWeights,
    RecommendationRequest,
    RecommendationResponse,
    RecommendedCourse,
)
from app.prerequisite_policy import may_study_ahead
from app.progress import counts_toward_total
from app.recommendation.explanation import (
    LLMPlanExplainer,
    build_deterministic_plan_explanation,
    build_grounded_explanation,
    configured_plan_explainer,
)
from app.recommendation.llm import LLMRanker
from app.recommendation.obligations import compute_remaining_obligations, min_reachable
from app.recommendation.preference import PreferenceExtractor
from app.recommendation.prerequisite_chains import analyze_prerequisite_chains
from app.recommendation.ranking import KeywordRanker, Ranker
from app.recommendation.scoring import (
    combine_scores,
    compute_transcript_context,
    early_thesis_reason,
    fit_reason,
    fits_direction,
    gpa_thesis_advisory,
    is_thesis_course,
    pref_fit_score,
    preference_blend_alpha,
    softmax_probabilities,
    solo_thesis_reason,
    transcript_need_score,
)
from app.recommendation.validation import validate_ranking_output
from app.rules import _prepare_selection_context, evaluate_eligibility
from app.services.study_intent_service import resolve_study_intent
from app.transcript import resolve_program_id

logger = logging.getLogger(__name__)

# Trừ cho mỗi tín chỉ dư tránh được trong nhóm tự chọn. Nhỉnh hơn 0.08 (một tín chỉ lệch mục tiêu)
# để khi điểm ngang nhau thì ít dư thắng, nhưng vẫn nhỏ hơn chênh lệch sở thích rõ rệt.
_SURPLUS_PENALTY_PER_CREDIT = 0.1
# Nhỏ hơn bước làm tròn 4 chữ số của điểm môn nên chỉ tác động khi hai tổ hợp ngang điểm.
_TIE_BREAK = 1e-6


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


def main_term_credit_frame(total_credits: int) -> tuple[int, int]:
    """Khung tín chỉ một học kỳ chính theo Điều 21.1 Quy chế 3626/QĐ-ĐHQGHN.

    Tải trung bình được tạm tính bằng tổng tín chỉ CTĐT / 8 (Khoa chưa xác nhận),
    nên khung là [ceil(2/3 * total/8), floor(3/2 * total/8)] = [ceil(total/12), floor(3*total/16)].
    """
    return (total_credits + 11) // 12, 3 * total_credits // 16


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


def _bundle_key(
    credits_sum: int,
    util_sum: float,
    penalty: float,
    target_credits: int,
    lower_credits: int,
    upper_credits: int,
) -> tuple:
    """Khóa so sánh tổ hợp; trong khoảng tín chỉ luôn hơn ngoài khoảng."""
    diff = abs(credits_sum - target_credits)
    net_util = util_sum - penalty
    if lower_credits <= credits_sum <= upper_credits:
        objective = round(net_util - 0.08 * diff, 6)
        return (1, objective, -diff, int(credits_sum <= target_credits), round(net_util, 6))
    return (0, -diff, round(net_util, 6), credits_sum, 0)


def _group_waste(
    earned: int,
    required: int,
    pool: dict[str, int],
    chosen: dict[str, int],
) -> int:
    """Tín chỉ dư tối thiểu không còn tránh được của nhóm sau khi học các môn đã chọn.

    Không giảm khi chọn thêm môn. Nhóm không thể đạt yêu cầu được tính là không dư.
    """
    total = earned + sum(chosen.values())
    more = min_reachable(
        (credits for code, credits in pool.items() if code not in chosen), required - total
    )
    return 0 if more is None else max(0, total + more - required)


def _group_slot_caps(credits: list[int], required: int) -> list[int]:
    """caps[r]: số môn tối đa còn thêm được khi nhóm thiếu r tín chỉ mà không môn nào thừa."""
    ordered = sorted(credits)
    caps = [0]
    for shortfall in range(1, required + 1):
        total = count = 0
        for value in ordered:
            total += value
            if total >= shortfall:
                break
            count += 1
        caps.append(count + 1)
    return caps


def _needed_prerequisite_codes(
    catalog: Catalog,
    completed: set[str],
    selected_graduation_path_id: str | None,
) -> set[str]:
    """Mã môn còn cần làm tiên quyết cho môn bắt buộc hoặc môn của hướng tốt nghiệp đã chọn.

    Điều kiện OR chỉ lấy một môn (ít tín chỉ nhất) để không miễn trừ cả các môn thay thế.
    """
    by_code = {course.code: course for course in catalog.courses}
    targets = {
        course.code
        for course in catalog.courses
        if course.requirement_type == "required" and counts_toward_total(catalog, course)
    }
    for path in catalog.program.graduation_selection.paths:
        if path.id == selected_graduation_path_id:
            targets.update(path.course_codes)
    pending = sorted((targets & set(by_code)) - completed)
    seen = set(pending)
    needed: set[str] = set()
    while pending:
        for clause in by_code[pending.pop()].prerequisites:
            if completed.intersection(clause):
                continue
            options = [code for code in clause if code in by_code]
            if not options or needed.intersection(options) or targets.intersection(options):
                continue
            code = min(options, key=lambda value: (by_code[value].credits, value))
            needed.add(code)
            if code not in seen:
                seen.add(code)
                pending.append(code)
    return needed


def _critical_chain_boosts(
    catalog: Catalog,
    eligibility: EligibilityResult,
    done: set[str],
    graduation_path_id: str | None,
    remaining_terms: int | None,
    *,
    allow_full_groups: bool = False,
) -> dict[str, float]:
    """Điểm ưu tiên cho môn đứng đầu chuỗi tiên quyết không còn kịp hoãn.

    Chuỗi của một môn là số môn bắt buộc phải học lần lượt, mỗi kỳ một môn, bắt đầu từ môn đó.
    Chuỗi dài bằng hoặc hơn số kỳ còn lại thì hoãn môn đầu chuỗi là chậm tốt nghiệp.
    ``allow_full_groups`` tính cả môn thuộc nhóm tự chọn đã đủ tín chỉ (học thêm ngoài nhóm).
    """
    if not remaining_terms or remaining_terms < 1:
        return {}
    *_, selected_path_courses, _ = _prepare_selection_context(catalog, None, graduation_path_id)
    out_of_scope = {
        blocked.code
        for blocked in eligibility.blocked_courses
        if any(
            r.kind != "missing_prerequisites"
            and not (allow_full_groups and r.kind == "choice_group_full")
            for r in blocked.reasons
        )
    }
    courses = {c.code: c for c in catalog.courses}
    done = done & courses.keys()

    def reach(excluded: set[str]) -> set[str]:
        seen = set(done)
        pending = courses.keys() - seen - excluded
        while unlocked := {
            code for code in pending
            if all(seen.intersection(clause) for clause in courses[code].prerequisites)
        }:
            seen |= unlocked
            pending -= unlocked
        return seen - done

    reachable = reach(out_of_scope)
    required = {
        code for code in reachable
        if courses[code].requirement_type == "required" or code in selected_path_courses
    }
    # Môn không thể mở được nếu chưa học ``code`` (môn thay thế trong điều kiện OR đã tính).
    forced = {
        code: reachable - {code} - reach(out_of_scope | {code}) for code in reachable
    }
    # Môn tự chọn là lối duy nhất tới môn bắt buộc (FLF1107 trước MAT1205E) cũng phải học.
    required |= {code for code in reachable if forced[code] & required}
    chain: dict[str, int] = {}

    def length(code: str, path: frozenset[str]) -> int:
        if code not in chain:
            chain[code] = int(code in required) + max(
                (length(d, path | {code}) for d in forced[code] - path - {code}), default=0
            )
        return chain[code]

    return {
        code: 1.0 + 0.1 * (length(code, frozenset()) - remaining_terms)
        for code in sorted(required)
        if length(code, frozenset()) >= remaining_terms
    }


def _expand_co_prerequisite_candidates(
    catalog: Catalog,
    eligibility: EligibilityResult,
    base_eligible: list[Course],
    transcript_ctx,
    *,
    upper_credits: int,
    max_courses: int,
    course_type_only: str | None,
    allow_co_enrollment: bool = False,
    max_co_depth: int = 1,
    excluded_codes: set[str] | None = None,
    in_progress_codes: set[str] | None = None,
    language: str = "vi",
) -> tuple[list[Course], dict[str, tuple[tuple[str, ...], ...]], dict[str, int], dict[str, str]]:
    """Tập ứng viên của kỳ; chỉ khi bật allow_co_enrollment mới cho học cùng kỳ với tiên quyết."""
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
        thesis_reason = early_thesis_reason(course, transcript_ctx, language=language)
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
                thesis_reason = early_thesis_reason(course, transcript_ctx, language=language)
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
    group_pools: dict[str, dict[str, int]] | None = None,
    surplus_penalty: float = _SURPLUS_PENALTY_PER_CREDIT,
    needed_codes: set[str] | None = None,
    required_first: bool = False,
) -> list[_CandidateEval]:
    """Chọn tổ hợp môn tối ưu tổng điểm phù hợp sao cho tổng TC nằm trong [L, U].

    Không chọn môn tự chọn thừa (bỏ đi mà mọi nhóm của môn vẫn đủ) và trừ điểm phần tín chỉ
    dư tránh được. ``group_pools`` là các môn chưa học của từng nhóm; thiếu thì lấy theo
    ứng viên. Môn ghim, cải thiện và ``needed_codes`` được miễn cả hai quy tắc.

    ``required_first``: tổ hợp nhiều tín chỉ môn bắt buộc hơn (kể cả môn làm tiên quyết cho môn
    bắt buộc) thắng trước, rồi mới so mục tiêu như trên. Tổng được thấp hơn tối đa 2 tín chỉ so
    với tổng cao nhất đạt được không quá mục tiêu; không bao giờ vượt ``upper_credits``.
    """
    if not candidates or max_courses <= 0 or upper_credits <= 0:
        return []

    # Giữ tập ứng viên có tính kiểm soát để Branch-and-Bound luôn < 5ms, đồng thời kéo theo tiên quyết bắt buộc.
    by_code = {item.course.code: item for item in candidates}
    required_codes = {
        item.course.code
        for item in candidates
        if required_first
        and not item.is_improvement
        and (item.course.requirement_type == "required" or item.course.code in (needed_codes or ()))
    }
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
        required_items = sorted(
            (item for item in candidates if item.course.code in required_codes - reserved_codes),
            key=lambda item: (-utilities[item.course.code], item.course.code),
        )[:20]
        reserved_codes |= {item.course.code for item in required_items}
        top_part = [
            item for item in candidates if item.course.code not in reserved_codes
        ][: max(8, 22 - len(required_items))]
        top_codes = reserved_codes | {item.course.code for item in top_part}
        small_fillers = sorted(
            (item for item in candidates if item.course.code not in top_codes),
            key=lambda item: (item.course.credits, -utilities[item.course.code], item.course.code),
        )[:6]
        pool = [*pinned_items, *improvement_items, *required_items, *top_part, *small_fillers]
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

    # Xếp môn bắt buộc lên đầu thứ tự duyệt để sớm có lời giải tốt và cắt nhánh được nhiều.
    ordered_pool = _topological_order_pool(
        pool,
        {code: value + 2.0 * (code in required_codes) for code, value in utilities.items()}
        if required_codes
        else utilities,
    )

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
                group_pools=group_pools,
                surplus_penalty=surplus_penalty,
                needed_codes=needed_codes,
                required_first=required_first,
            )

    # Môn ghim kèm tiên quyết của chúng (điều kiện OR lấy môn điểm cao nhất).
    seed_must = set(mandatory)
    changed = bool(seed_must)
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

    n = len(ordered_pool)
    code_to_idx = {ordered_pool[i].course.code: i for i in range(n)}
    item_credits = [ordered_pool[i].course.credits for i in range(n)]

    group_ids = list(group_required.keys())
    gid_to_idx = {gid: gi for gi, gid in enumerate(group_ids)}
    group_rem = [group_required[gid] - group_earned.get(gid, 0) for gid in group_ids]
    item_groups: list[tuple[int, ...]] = [
        ()
        if ordered_pool[i].is_improvement
        else tuple(
            gid_to_idx[gid]
            for gid in ordered_pool[i].course.choice_group_ids
            if gid in gid_to_idx
        )
        for i in range(n)
    ]

    if group_pools is None:
        group_pools = {}
        for item in candidates:
            if not item.is_improvement:
                for gid in item.course.choice_group_ids:
                    group_pools.setdefault(gid, {})[item.course.code] = item.course.credits

    # Chỉ môn tự chọn không được miễn trừ mới có thể bị xem là thừa hoặc bị trừ điểm.
    exempt_codes = seed_must | set(needed_codes or ())
    checked_mask = 0
    exempt_mask = 0
    group_masks = [0] * len(group_ids)
    for i in range(n):
        for gi in item_groups[i]:
            group_masks[gi] |= 1 << i
        course = ordered_pool[i].course
        if not item_groups[i]:
            continue
        if course.requirement_type == "elective" and course.code not in exempt_codes:
            checked_mask |= 1 << i
        else:
            exempt_mask |= 1 << i
    item_shared_mask = [0] * n
    for i in range(n):
        for gi in item_groups[i]:
            item_shared_mask[i] |= group_masks[gi]

    waste_cache: dict[tuple[int, int], int] = {}

    def waste(gi: int, mask: int) -> int:
        key = (gi, mask & group_masks[gi])
        value = waste_cache.get(key)
        if value is None:
            gid = group_ids[gi]
            chosen_in_group = {}
            bits = key[1]
            while bits:
                low = bits & -bits
                i = low.bit_length() - 1
                chosen_in_group[ordered_pool[i].course.code] = item_credits[i]
                bits ^= low
            value = waste_cache[key] = _group_waste(
                group_earned.get(gid, 0),
                group_required[gid],
                group_pools.get(gid, {}),
                chosen_in_group,
            )
        return value

    # Chỉ nhóm có môn chịu phạt mới cần tính.
    penalised_groups = [
        (gi, group_masks[gi] & checked_mask)
        for gi in range(len(group_ids))
        if group_masks[gi] & checked_mask
    ]
    # Không có môn miễn trừ thì mốc so sánh cố định, cộng dồn được theo từng môn.
    fixed_baseline = not any(group_masks[gi] & exempt_mask for gi, _ in penalised_groups)

    def surplus_credits(mask: int, baseline_mask: int) -> int:
        credits = 0
        for gi, checked in penalised_groups:
            if mask & checked:
                extra = waste(gi, mask) - waste(gi, baseline_mask)
                if extra > 0:
                    credits += extra
        return credits

    def redundant_after(idx: int, mask: int) -> bool:
        """Sau khi thêm ``idx`` (group_rem đã trừ), có môn tự chọn nào trở thành thừa không."""
        bits = mask & item_shared_mask[idx] & checked_mask
        while bits:
            low = bits & -bits
            j = low.bit_length() - 1
            for gi in item_groups[j]:
                if -group_rem[gi] < item_credits[j]:
                    break
            else:
                return True
            bits ^= low
        return False

    def takes_redundant(item: _CandidateEval, used: dict[str, int], codes: set[str]) -> bool:
        totals = dict(used)
        if not item.is_improvement:
            for gid in item.course.choice_group_ids:
                if gid in group_required:
                    totals[gid] = totals.get(gid, 0) + item.course.credits
        for code in (*codes, item.course.code):
            i = code_to_idx[code]
            if checked_mask >> i & 1 and all(
                totals.get(group_ids[gi], 0) - item_credits[i] >= group_required[group_ids[gi]]
                for gi in item_groups[i]
            ):
                return True
        return False

    # Sàn tín chỉ của "trong khoảng"; chế độ môn bắt buộc đặt lại sau khi biết tổng đạt được.
    floor_credits = lower_credits
    objective_at = 2 if required_first else 1
    required_credits = [
        item_credits[i] if ordered_pool[i].course.code in required_codes else 0 for i in range(n)
    ]

    def rank_key(credits_sum: int, util_sum: float, penalty: float, required_sum: int) -> tuple:
        key = _bundle_key(
            credits_sum, util_sum, penalty, target_credits, floor_credits, upper_credits
        )
        if required_first and key[0] == 1:
            return (1, required_sum, *key[1:])
        return key

    def score_subset(chosen: list[_CandidateEval], credits_sum: int) -> tuple:
        mask = 0
        for item in chosen:
            mask |= 1 << code_to_idx[item.course.code]
        return rank_key(
            credits_sum,
            sum(utilities[item.course.code] + 0.05 for item in chosen),
            surplus_penalty * surplus_credits(mask, mask & exempt_mask),
            sum(required_credits[code_to_idx[item.course.code]] for item in chosen),
        )

    # Seed bằng greedy hợp lệ theo thứ tự topo-ưu tiên để đảm bảo luôn có lời giải cận tốt.
    best_chosen: list[_CandidateEval] = []
    seed_used = dict(group_earned)
    seed_codes: set[str] = set()
    seed_credits = 0
    if mandatory:
        for item in ordered_pool:
            if item.course.code not in seed_must:
                continue
            if len(best_chosen) >= max_courses:
                break
            if seed_credits + item.course.credits > upper_credits:
                continue
            if not _group_allows_item(item, seed_used, group_required):
                continue
            if takes_redundant(item, seed_used, seed_codes):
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
            if takes_redundant(item, seed_used, seed_codes):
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
    item_utils = [utilities[ordered_pool[i].course.code] + 0.05 for i in range(n)]
    item_mandatory = [ordered_pool[i].course.code in mandatory for i in range(n)]
    mandatory_mask = 0
    for i in range(n):
        if item_mandatory[i]:
            mandatory_mask |= 1 << i

    item_clause_masks: list[tuple[int, ...]] = []
    item_possible = [True] * n
    for i in range(n):
        clauses = ordered_pool[i].co_prerequisite_clauses
        if not clauses:
            item_clause_masks.append(())
            continue
        masks: list[int] = []
        possible = True
        for clause in clauses:
            cm = 0
            for req in clause:
                req_idx = code_to_idx.get(req)
                if req_idx is not None:
                    cm |= 1 << req_idx
            if cm == 0:
                possible = False
                break
            masks.append(cm)
        item_clause_masks.append(tuple(masks))
        item_possible[i] = possible

    suffix_max_credits = [0] * (n + 1)
    suffix_mask = [0] * (n + 1)
    suffix_required = [0] * (n + 1)
    for i in range(n - 1, -1, -1):
        suffix_max_credits[i] = suffix_max_credits[i + 1] + item_credits[i]
        suffix_mask[i] = suffix_mask[i + 1] | (1 << i)
        suffix_required[i] = suffix_required[i + 1] + required_credits[i]

    if required_first:
        # Tổng cao nhất đạt được không quá mục tiêu, theo đúng các ràng buộc của tìm kiếm chính.
        reachable = 0
        steps = 0

        def reach(idx: int, credits_sum: int, chosen_mask: int, count: int) -> None:
            nonlocal reachable, steps
            steps += 1
            if count and (chosen_mask & mandatory_mask) == mandatory_mask:
                reachable = max(reachable, credits_sum)
            if (
                steps > 35000
                or idx >= n
                or count >= max_courses
                or min(target_credits, credits_sum + suffix_max_credits[idx]) <= reachable
            ):
                return
            c_cred = item_credits[idx]
            g_tuple = item_groups[idx]
            if (
                item_possible[idx]
                and credits_sum + c_cred <= target_credits
                and all(chosen_mask & cm for cm in item_clause_masks[idx])
                and (not g_tuple or any(group_rem[gi] > 0 for gi in g_tuple))
            ):
                for gi in g_tuple:
                    group_rem[gi] -= c_cred
                new_mask = chosen_mask | (1 << idx)
                if not (g_tuple and redundant_after(idx, new_mask)):
                    reach(idx + 1, credits_sum + c_cred, new_mask, count + 1)
                for gi in g_tuple:
                    group_rem[gi] += c_cred
            if not item_mandatory[idx]:
                reach(idx + 1, credits_sum, chosen_mask, count)

        reach(0, 0, 0, 0)
        if reachable:
            floor_credits = max(1, reachable - 2)

    best_key = (
        score_subset(best_chosen, seed_credits)
        if best_chosen and (not mandatory or mandatory <= seed_codes)
        else (-1, 0, 0, 0, 0)
    )

    # Tiền sắp xếp một lần theo utility giảm dần và dựng bảng cận trên O(1) suffix_top_util[idx][k].
    sorted_by_util = sorted(range(n), key=lambda j: -item_utils[j])
    max_k = min(max_courses, n)
    suffix_top_util: list[list[float]] = [[0.0] * (max_k + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        row = suffix_top_util[i]
        acc = 0.0
        taken = 0
        for j in sorted_by_util:
            if j >= i:
                taken += 1
                acc += item_utils[j]
                row[taken] = acc
                if taken == max_k:
                    break
        while taken < max_k:
            taken += 1
            row[taken] = acc

    # Số môn tối đa mỗi nhóm còn nhận thêm, dùng siết cận trên cho môn chỉ thuộc một nhóm.
    group_caps = [
        _group_slot_caps(
            [item_credits[i] for i in range(n) if checked_mask >> i & 1 and gi in item_groups[i]],
            max(0, group_rem[gi]),
        )
        for gi in range(len(group_ids))
    ]
    capped_group = [
        item_groups[i][0] if checked_mask >> i & 1 and len(item_groups[i]) == 1 else -1
        for i in range(n)
    ]

    best_mask = 0
    for item in best_chosen:
        idx_item = code_to_idx.get(item.course.code)
        if idx_item is not None:
            best_mask |= 1 << idx_item
    has_best_mask = bool(best_chosen)
    nodes = 0
    max_nodes = 35000

    def dfs(
        idx: int,
        credits_sum: int,
        util_sum: float,
        chosen_mask: int,
        count: int,
        surplus_floor: int = 0,
        required_sum: int = 0,
    ) -> None:
        nonlocal best_mask, has_best_mask, best_key, nodes
        nodes += 1
        if nodes > max_nodes:
            return
        if count > 0 and (chosen_mask & mandatory_mask) == mandatory_mask:
            # Loại nhanh tổ hợp không thể hơn lời giải trong khoảng hiện có.
            if best_key[0] != 1 or (
                floor_credits <= credits_sum <= upper_credits
                and (required_sum if required_first else 0, round(
                    util_sum
                    - surplus_penalty * surplus_floor
                    - 0.08 * abs(credits_sum - target_credits),
                    6,
                ))
                >= (best_key[1] if required_first else 0, best_key[objective_at])
            ):
                surplus = (
                    surplus_floor
                    if fixed_baseline
                    else surplus_credits(chosen_mask, chosen_mask & exempt_mask)
                )
                cand_key = rank_key(
                    credits_sum, util_sum, surplus_penalty * surplus, required_sum
                )
                if cand_key > best_key:
                    best_key = cand_key
                    best_mask = chosen_mask
                    has_best_mask = True
        if idx >= n or count >= max_courses:
            return
        if ((chosen_mask | suffix_mask[idx]) & mandatory_mask) != mandatory_mask:
            return
        best_in_band = best_key[0] == 1
        if best_in_band and credits_sum + suffix_max_credits[idx] < floor_credits:
            return
        # Cận trên tín chỉ bắt buộc của nhánh: ít hơn thì bỏ, nhiều hơn thì không được cắt theo điểm.
        required_bound = 0
        if best_in_band and required_first:
            required_bound = required_sum + min(suffix_required[idx], upper_credits - credits_sum)
            if required_bound < best_key[1]:
                return
        if best_in_band and not (required_first and required_bound > best_key[1]):
            rem_slots = max_courses - count
            k_cap = rem_slots if rem_slots <= max_k else max_k
            # Phần trừ chắc chắn: dư đã phát sinh và độ lệch mục tiêu không thể thu hẹp.
            loss = surplus_penalty * surplus_floor + 0.08 * max(
                0,
                credits_sum - target_credits,
                target_credits - credits_sum - suffix_max_credits[idx],
            )
            best_obj = best_key[objective_at]
            # Cận trên nhanh O(1) không cần duyệt vòng lặp.
            if round(util_sum - loss + suffix_top_util[idx][k_cap], 6) < best_obj:
                return
            slots: dict[int, int] = {}
            # Cận trên chặt hơn dùng mảng sorted_by_util tiền sắp xếp (không sort, không cấp phát set/list).
            rem_budget = upper_credits - credits_sum
            future_avail = chosen_mask | suffix_mask[idx]
            optimistic = util_sum - loss
            taken = 0
            for j in sorted_by_util:
                if j < idx or item_credits[j] > rem_budget or not item_possible[j]:
                    continue
                g_tuple = item_groups[j]
                if g_tuple:
                    g_ok = False
                    for gi in g_tuple:
                        if group_rem[gi] > 0:
                            g_ok = True
                            break
                    if not g_ok:
                        continue
                c_masks = item_clause_masks[j]
                if c_masks:
                    p_ok = True
                    for cm in c_masks:
                        if not (future_avail & cm):
                            p_ok = False
                            break
                    if not p_ok:
                        continue
                gi = capped_group[j]
                if gi >= 0:
                    left = slots.get(gi)
                    if left is None:
                        left = group_caps[gi][group_rem[gi]]
                    if not left:
                        continue
                    slots[gi] = left - 1
                optimistic += item_utils[j]
                taken += 1
                if taken == rem_slots:
                    break
            if round(optimistic, 6) < best_obj:
                return

        c_cred = item_credits[idx]
        if item_possible[idx] and credits_sum + c_cred <= upper_credits:
            c_masks = item_clause_masks[idx]
            prereqs_ok = True
            for cm in c_masks:
                if not (chosen_mask & cm):
                    prereqs_ok = False
                    break
            if prereqs_ok:
                g_tuple = item_groups[idx]
                group_ok = True
                if g_tuple:
                    group_ok = False
                    for gi in g_tuple:
                        if group_rem[gi] > 0:
                            group_ok = True
                            break
                if group_ok:
                    for gi in g_tuple:
                        group_rem[gi] -= c_cred
                    new_mask = chosen_mask | (1 << idx)
                    if not (g_tuple and redundant_after(idx, new_mask)):
                        floor = surplus_floor
                        if g_tuple and fixed_baseline:
                            for gi in g_tuple:
                                if group_masks[gi] & checked_mask:
                                    floor += waste(gi, new_mask) - waste(gi, chosen_mask)
                        elif g_tuple:
                            # Mốc so sánh lớn nhất có thể: thêm mọi môn miễn trừ còn lại.
                            floor = surplus_credits(
                                new_mask, (new_mask | suffix_mask[idx + 1]) & exempt_mask
                            )
                        dfs(
                            idx + 1,
                            credits_sum + c_cred,
                            util_sum + item_utils[idx],
                            new_mask,
                            count + 1,
                            floor,
                            required_sum + required_credits[idx],
                        )
                    for gi in g_tuple:
                        group_rem[gi] += c_cred

        if not item_mandatory[idx]:
            dfs(idx + 1, credits_sum, util_sum, chosen_mask, count, surplus_floor, required_sum)

    dfs(0, 0, 0.0, 0, 0)
    if has_best_mask:
        best_chosen = [ordered_pool[i] for i in range(n) if (best_mask >> i) & 1]
    else:
        best_chosen = []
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
            group_pools=group_pools,
            surplus_penalty=surplus_penalty,
            needed_codes=needed_codes,
            required_first=required_first,
        )
    assert _is_bundle_prereq_valid(best_chosen)
    return best_chosen


def _study_ahead_reason(course: Course, reasons: list[BlockedReason], is_en: bool) -> str:
    clauses = [clause for reason in reasons for clause in reason.missing_prerequisites]
    joined = (" and " if is_en else " và ").join((" or " if is_en else " hoặc ").join(c) for c in clauses)
    if is_en:
        return f"Taken ahead at your request: {course.code} usually follows {joined}."
    return f"Học vượt theo lựa chọn của bạn: {course.code} thường học sau {joined}."


def _above_maximum_warning(requested: int, limit: int, is_en: bool) -> str:
    if is_en:
        return (
            f"Your target of {requested} credits exceeds the maximum of {limit} credits "
            "for a main term (Article 21.1, Regulation 3626/QĐ-ĐHQGHN); it has been lowered to "
            f"{limit} credits."
        )
    return (
        f"Mục tiêu {requested} tín chỉ vượt mức tối đa {limit} tín chỉ của một "
        "học kỳ chính (Điều 21.1 Quy chế 3626/QĐ-ĐHQGHN); hệ thống đã giảm mục tiêu còn "
        f"{limit} tín chỉ."
    )


class StudyTogether(NamedTuple):
    """The chat's rule from ``study_ahead``, passed in because it builds on this module."""

    choose: Callable[..., dict[str, tuple[tuple[str, ...], ...]]]
    waiting: Callable[..., list[str]]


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
    normal_max_credits: int = 30
    urgency_boosts: dict[str, float] = field(default_factory=dict)
    course_type_only: str | None = None
    # Số tín chỉ mỗi kỳ cần có để kịp hạn sinh viên đặt, khi vẫn nằm trong biên đã chọn.
    deadline_credits: int = 0


def _prepare_recommendation_context(
    catalog: Catalog,
    request: RecommendationRequest,
    *,
    preference_extractor: PreferenceExtractor | None = None,
    eligibility: EligibilityResult | None = None,
    cumulative_gpa4: float | None = None,
    require_ready_intent: bool = True,
    max_courses_override: int | None = None,
    listed_codes: set[str] | None = None,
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
    ui_excluded = set(request.excluded_course_codes) & known
    conflict_pin = set(request.pinned_course_codes) & ui_excluded
    ui_pinned = (set(request.pinned_course_codes) & known) - ui_excluded

    intent = resolve_study_intent(
        request.goal,
        catalog,
        form_input=request.form_input,
        legacy_preference=request.preference,
        extractor=preference_extractor,
        max_credits=request.max_credits,
        max_courses=request.limit,
    )
    intent_excluded = (set(intent.excluded_course_codes) & known) - ui_pinned
    excluded = ui_excluded | intent_excluded
    intent_pinned = (set(intent.requested_course_codes) & known) - excluded
    pinned_requested = ui_pinned | intent_pinned
    improvement = (set(request.improvement_course_codes) & known & passed) - in_progress - excluded
    preference = intent.preference
    # Ràng buộc cứng từ câu chat ("tối đa N tín chỉ") giữ tolerance = 0; mục tiêu bình thường dùng ±2.
    is_hard_text_cap = intent.diagnostics.field_sources.get("target_credits") == "text_rule"
    effective_tolerance = 0 if is_hard_text_cap else request.credit_tolerance
    # Kỳ cuối được vượt trần chỉ khi phần còn thiếu học hết được trong kỳ; 30 vẫn là trần của API.
    # Tổ hợp chọn ra không học hết thì _score_and_select_bundle chọn lại theo trần thường.
    normal_max = (
        30 if request.wide_credit_range
        else min(30, main_term_credit_frame(catalog.program.total_credits)[1])
    )
    credit_ceiling = 30
    remaining_credits = compute_remaining_obligations(
        catalog, effective_passed, request.selected_track_id, request.selected_graduation_path_id
    ).total_credits
    if request.target_remaining_terms != 1 or remaining_credits is None or remaining_credits > 30:
        credit_ceiling = normal_max
    requested_credits = intent.max_credits
    target_credits = min(requested_credits, credit_ceiling)
    upper_credits = min(credit_ceiling, target_credits + effective_tolerance)
    lower_credits = max(1, target_credits - effective_tolerance)
    max_courses_eff = max_courses_override if max_courses_override is not None else intent.max_courses

    is_en = request.language == "en"
    eligibility = eligibility or evaluate_eligibility(
        catalog,
        effective_passed,
        max_credits=upper_credits,
        selected_track_id=request.selected_track_id,
        selected_graduation_path_id=request.selected_graduation_path_id,
    )
    if is_en:
        eligibility_reasons_by_code = {
            code: ["Not yet completed and all catalog prerequisites are satisfied."]
            for code in eligibility.eligible_reasons
        }
    else:
        eligibility_reasons_by_code = {
            code: list(reasons) for code, reasons in eligibility.eligible_reasons.items()
        }
    candidates = [
        c
        for c in eligibility.eligible_courses
        if counts_toward_total(catalog, c) and c.code not in in_progress and c.code not in excluded
    ]
    # Môn sinh viên tự chọn được học trước tiên quyết; hệ thống không tự đề xuất môn như vậy.
    student_choice = (pinned_requested | (listed_codes or set())) - in_progress - excluded
    for blocked in eligibility.blocked_courses:
        course = course_by_code[blocked.code]
        if (
            course.code in student_choice
            and counts_toward_total(catalog, course)
            and may_study_ahead(course, blocked.reasons)
        ):
            candidates.append(course)
            eligibility_reasons_by_code[course.code] = [_study_ahead_reason(course, blocked.reasons, is_en)]

    course_type_only = (
        preference.course_type
        if preference.course_type_mode == "only" and preference.course_type
        else None
    )
    if course_type_only:
        candidates = [c for c in candidates if c.requirement_type == course_type_only]

    warnings = intent.diagnostics.warnings.copy()
    if requested_credits > target_credits:
        warnings.append(_above_maximum_warning(requested_credits, target_credits, is_en))
    if in_progress:
        if is_en:
            suffix = "" if len(in_progress) == 1 else "s"
            warnings.append(
                f"Assuming completion of {len(in_progress)} in-progress course{suffix} this term "
                f"({', '.join(sorted(in_progress))}) to unlock follow-up courses; "
                "adjust the plan if any prerequisite is not passed."
            )
        else:
            warnings.append(
                f"Đang giả định hoàn thành {len(in_progress)} học phần đang học kỳ này "
                f"({', '.join(sorted(in_progress))}) để mở khóa môn nối tiếp; "
                "nếu không đạt môn tiên quyết, cần điều chỉnh lại kế hoạch."
            )
    if conflict_pin:
        if is_en:
            warnings.append(
                f"Courses {', '.join(sorted(conflict_pin))} appear in both pinned and excluded lists; "
                "exclusion takes precedence."
            )
        else:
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
    transcript_ctx.finishes_next_term = (
        request.target_remaining_terms is None
        and transcript_ctx.remaining_total_credits is not None
        and 0 < transcript_ctx.remaining_total_credits <= upper_credits
    )
    for group_id in transcript_ctx.infeasible_group_ids:
        group_name = transcript_ctx.group_names[group_id]
        warnings.append(
            f'Choice group "{group_name}" cannot meet its credit requirement with the '
            "remaining courses in the catalog."
            if is_en
            else f'Nhóm "{group_name}" không thể đạt yêu cầu tín chỉ với các học phần '
            "còn lại trong danh mục."
        )

    if (
        transcript_ctx.remaining_total_credits == 0
        and passed
        and (
            catalog.program.track_selection.mode != "exactly_one_track"
            or transcript_ctx.progress.track is not None
        )
        and (
            catalog.program.graduation_selection.mode != "exactly_one_path"
            or transcript_ctx.progress.graduation_path is not None
        )
    ):
        needs_in_progress = bool(in_progress) and (
            compute_remaining_obligations(
                catalog, passed, request.selected_track_id, request.selected_graduation_path_id
            ).total_credits
            != 0
        )
        if is_en:
            condition = " if the in-progress courses are passed" if needs_in_progress else ""
            warnings.append(
                f"All curriculum credit obligations are met{condition}. This is advisory. "
                "Graduation eligibility requires a separate decision."
            )
        else:
            condition = " nếu hoàn thành các học phần đang học" if needs_in_progress else ""
            warnings.append(
                f"Đã đủ tín chỉ theo CTĐT{condition}. Đây là thông tin tư vấn. "
                "Việc xét tốt nghiệp cần quyết định riêng."
            )

    if (
        transcript_ctx.remaining_total_credits is not None
        and 0 < transcript_ctx.remaining_total_credits < lower_credits
        and effective_passed
    ):
        target_credits = min(target_credits, transcript_ctx.remaining_total_credits)
        lower_credits = max(1, target_credits - effective_tolerance)
        upper_credits = min(credit_ceiling, target_credits + effective_tolerance)
        if is_en:
            warnings.append(
                f"At least {transcript_ctx.remaining_total_credits} more credits are needed to meet all requirements; "
                "the target recommendation credits have been adjusted to match."
            )
        else:
            warnings.append(
                f"Bạn cần thêm ít nhất {transcript_ctx.remaining_total_credits} tín chỉ để đủ yêu cầu CTĐT; "
                f"hệ thống đã điều chỉnh mục tiêu gợi ý sát mức này."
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
            language=request.language,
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
            "Completed with grade D/D+ — eligible to retake for grade improvement under VNU Regulation 3626/2022."
            if is_en
            else "Học phần đã đạt điểm D/D+ — đủ điều kiện đăng ký học cải thiện điểm theo Quy chế VNU 3626/2022."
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
        if is_en:
            warnings.append(
                f"Cannot pin {code} because the course is ineligible or outside the selected curriculum scope."
            )
        else:
            warnings.append(
                f"Không thể ghim {code} vì học phần chưa đủ điều kiện hoặc không thuộc phạm vi chương trình."
            )
    valid_pinned = pinned_requested & set(active_by_code)

    if early_thesis_reasons:
        deferred_codes = ", ".join(sorted(early_thesis_reasons))
        if transcript_ctx.target_remaining_terms is not None and transcript_ctx.target_remaining_terms > 1:
            if is_en:
                warnings.append(
                    f"Deferred {deferred_codes} (Graduation Thesis) from next-term recommendations "
                    f"because {transcript_ctx.target_remaining_terms} semesters remain toward graduation."
                )
            else:
                warnings.append(
                    f"Đã tạm hoãn {deferred_codes} (Khóa luận tốt nghiệp) khỏi gợi ý kỳ tới "
                    f"vì mục tiêu tốt nghiệp còn {transcript_ctx.target_remaining_terms} học kỳ."
                )
        else:
            if is_en:
                warnings.append(
                    f"Deferred {deferred_codes} (Graduation Thesis) from next-term recommendations "
                    "because the transcript is not yet at the final graduation stage."
                )
            else:
                warnings.append(
                    f"Đã tạm hoãn {deferred_codes} (Khóa luận tốt nghiệp) khỏi gợi ý kỳ tới "
                    "do bảng điểm hiện chưa ở giai đoạn tốt nghiệp cuối khóa."
                )
        gpa_advisory = gpa_thesis_advisory(
            transcript_ctx, thesis_min_gpa4=thesis_min_gpa4, language=request.language
        )
        if gpa_advisory and gpa_advisory not in warnings:
            warnings.append(gpa_advisory)

    urgency_boosts = _critical_chain_boosts(
        catalog,
        eligibility,
        effective_passed,
        request.selected_graduation_path_id,
        request.target_remaining_terms,
    )
    # Môn mở khóa nằm ngoài nhóm tự chọn đã đủ: không tự xếp, nhưng phải báo nếu không hoãn được.
    all_chains = _critical_chain_boosts(
        catalog,
        eligibility,
        effective_passed,
        request.selected_graduation_path_id,
        request.target_remaining_terms,
        allow_full_groups=True,
    )
    full_group_only = {
        blocked.code
        for blocked in eligibility.blocked_courses
        if blocked.reasons and all(r.kind == "choice_group_full" for r in blocked.reasons)
    }
    for code in sorted(full_group_only & all_chains.keys()):
        if all_chains[code] > 1.0:
            continue  # Chuỗi dài hơn số kỳ còn lại: ``_deadline_pace`` báo hạn không kịp.
        name = next(c.name for c in catalog.courses if c.code == code)
        warnings.append(
            f"{code} must be taken next term to keep your graduation goal: it is the only way to unlock a required "
            "course. It is outside an elective group you have already completed, so it is not added "
            "automatically; ask your Faculty how to register."
            if is_en
            else f"Cần học {code} ({name}) ngay kỳ tới mới kịp hạn tốt nghiệp bạn đặt, vì đây là lối duy nhất mở "
            "khóa một môn bắt buộc. Môn này nằm ngoài nhóm tự chọn bạn đã đủ tín chỉ nên hệ thống không tự "
            "xếp; hãy hỏi Khoa cách đăng ký."
        )
    deadline_warning, deadline_credits = _deadline_pace(
        transcript_ctx.remaining_total_credits,
        request.target_remaining_terms,
        target_credits=target_credits,
        upper_credits=upper_credits,
        normal_max=normal_max,
        chains=all_chains,
        is_en=is_en,
    )
    if deadline_warning:
        warnings.append(deadline_warning)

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
        normal_max_credits=normal_max,
        urgency_boosts=urgency_boosts,
        course_type_only=course_type_only,
        deadline_credits=deadline_credits,
    )


def _deadline_pace(
    remaining: int | None,
    terms: int | None,
    *,
    target_credits: int,
    upper_credits: int,
    normal_max: int,
    chains: dict[str, float],
    is_en: bool,
) -> tuple[str | None, int]:
    """Cảnh báo khi hạn tốt nghiệp không kịp, và mức tín chỉ cần có nếu còn trong biên."""
    if not remaining or not terms:
        return None, 0
    # Kỳ cuối học hết được phần còn thiếu thì không bị trần học kỳ chính.
    needed = ceil(remaining / terms)
    limit = 30 if terms == 1 else normal_max
    if needed > limit:
        more = ceil(remaining / normal_max)
        if is_en:
            return (
                f"At least {remaining} credits remain with {terms} term(s) before your graduation goal, "
                f"about {needed} credits per term, above the maximum of {normal_max} credits for a main term. "
                f"This goal cannot be met; at least {more} terms are needed. Choose a later graduation term."
            ), 0
        return (
            f"Còn ít nhất {remaining} tín chỉ trong {terms} học kỳ tới hạn tốt nghiệp bạn đặt, tức khoảng "
            f"{needed} tín chỉ mỗi kỳ, vượt mức tối đa {normal_max} tín chỉ của một học kỳ chính. "
            f"Hạn này không kịp; cần ít nhất {more} học kỳ. Hãy chọn hạn tốt nghiệp muộn hơn."
        ), 0
    # Điểm ưu tiên là 1 + 0,1 cho mỗi kỳ mà chuỗi dài hơn số kỳ còn lại.
    code = min(chains, key=lambda c: (-chains[c], c), default=None)
    length = terms + round((chains[code] - 1.0) * 10) if code else 0
    if length > terms:
        if is_en:
            return (
                f"The prerequisite chain starting at {code} needs {length} consecutive terms, but your graduation "
                f"goal leaves {terms}. This goal cannot be met. Choose a later graduation term."
            ), 0
        return (
            f"Chuỗi môn tiên quyết bắt đầu từ {code} cần {length} học kỳ liên tiếp, trong khi hạn tốt nghiệp "
            f"bạn đặt còn {terms} học kỳ. Hạn này không kịp. Hãy chọn hạn tốt nghiệp muộn hơn."
        ), 0
    if needed <= upper_credits:
        return None, needed
    more = ceil(remaining / upper_credits)
    if is_en:
        return (
            f"At least {remaining} credits remain with {terms} term(s) before your graduation goal, about "
            f"{needed} credits per term, above your chosen {target_credits} credits. Raise the term load to "
            f"{needed} credits, or allow at least {more} terms."
        ), 0
    return (
        f"Còn ít nhất {remaining} tín chỉ trong {terms} học kỳ tới hạn tốt nghiệp bạn đặt, tức khoảng "
        f"{needed} tín chỉ mỗi kỳ, cao hơn mức {target_credits} tín chỉ bạn chọn. Hãy tăng lên {needed} "
        f"tín chỉ mỗi kỳ, hoặc chọn hạn tốt nghiệp còn ít nhất {more} học kỳ."
    ), 0


def _fast_track_credits(remaining: int | None, target: int, upper: int) -> int:
    """Mức tín chỉ nhỏ nhất trong biên giúp bớt ít nhất một học kỳ; bằng ``target`` nếu không bớt được."""
    if not remaining or ceil(remaining / upper) >= ceil(remaining / target):
        return target
    return max(target, ceil(remaining / ceil(remaining / upper)))


def _shortfall_warning(
    catalog: Catalog,
    request: RecommendationRequest,
    prepared: _PreparedRecommendation,
    chosen_evals: list[_CandidateEval],
    waiting: tuple[str, ...] = (),
) -> str | None:
    """Nói rõ khi phương án ít tín chỉ hơn mức sinh viên chọn, kèm nguyên nhân."""
    total = sum(ev.course.credits for ev in chosen_evals)
    if not chosen_evals or total >= prepared.lower_credits:
        return None
    is_en = request.language == "en"
    causes: list[str] = []
    if prepared.early_thesis_reasons:
        codes = ", ".join(sorted(prepared.early_thesis_reasons))
        causes.append(
            f"the graduation thesis {codes} is not scheduled this term"
            if is_en else f"khóa luận {codes} chưa được xếp trong kỳ này"
        )
    excluded = [
        c for c in prepared.eligibility.eligible_courses
        if c.code in prepared.excluded and counts_toward_total(catalog, c)
    ]
    hidden = [c.code for c in excluded]
    if hidden:
        causes.append(
            f"you excluded {', '.join(sorted(hidden))}" if is_en
            else f"bạn đã loại {', '.join(sorted(hidden))}"
        )
    if prepared.course_type_only:
        causes.append("only one course type is allowed" if is_en else "bạn chỉ chọn một loại học phần")
    if len(chosen_evals) >= prepared.max_courses:
        causes.append(
            f"the plan is limited to {prepared.max_courses} courses" if is_en
            else f"giới hạn {prepared.max_courses} môn"
        )
    takeable = sum(c.credits for c in [*prepared.active_candidates, *excluded])
    if waiting:
        # Tiên quyết mới là lý do thật, không nói chung chung.
        causes.extend(waiting)
    elif not causes and request.required_first and takeable >= prepared.lower_credits:
        causes.append(
            "required courses were put first" if is_en else "hệ thống xếp môn bắt buộc trước"
        )
    if not waiting and (
        not causes or not prepared.course_type_only and takeable < prepared.lower_credits
    ):
        causes.append(
            f"only {len(prepared.active_candidates)} courses can be taken and still count toward the curriculum"
            if is_en
            else f"chỉ có {len(prepared.active_candidates)} môn đủ điều kiện, và học thêm môn khác sẽ dư nhóm tự chọn"
            if len(prepared.active_candidates) > len(chosen_evals)
            else f"chỉ có {len(prepared.active_candidates)} môn đủ điều kiện học trong kỳ"
        )
    chosen = f"{prepared.lower_credits}–{prepared.upper_credits}"
    if request.solo_thesis and prepared.lower_credits == prepared.upper_credits:
        chosen = str(prepared.lower_credits)
    if is_en:
        return (
            f"This plan has {total} credits, below the {chosen} "
            f"credits you chose, because {'; '.join(causes)}."
        )
    return (
        f"Phương án có {total} tín chỉ, ít hơn mức {chosen} "
        f"tín chỉ bạn chọn. Lý do: {'; '.join(causes)}."
    )


def _below_minimum_warning(
    catalog: Catalog,
    request: RecommendationRequest,
    prepared: _PreparedRecommendation,
    chosen_evals: list[_CandidateEval],
) -> str | None:
    """Cảnh báo khi phương án thấp hơn khung tối thiểu; không ép thêm tín chỉ."""
    low, _ = main_term_credit_frame(catalog.program.total_credits)
    # Học cải thiện điểm không tính vào khung.
    counted = sum(ev.course.credits for ev in chosen_evals if not ev.is_improvement)
    # Phần còn thiếu ít hơn mức tối thiểu chính là trường hợp kỳ cuối thật.
    remaining = prepared.transcript_ctx.remaining_total_credits
    if counted >= low or (remaining is not None and remaining < low):
        return None

    # Mọi môn học được trong kỳ, không xét loại trừ hay bộ lọc của người học.
    takeable = {
        course.code: course.credits
        for course in prepared.eligibility.eligible_courses
        if counts_toward_total(catalog, course)
        and course.code not in prepared.in_progress
        and course.code not in prepared.early_thesis_reasons
    }
    takeable.update(
        (course.code, course.credits)
        for course in prepared.active_candidates
        if course.code not in prepared.improvement
    )
    few_takeable = prepared.target_credits >= low and sum(takeable.values()) < low

    if request.language == "en":
        message = (
            f"This plan has {counted} credits toward the term load, below the regulatory minimum of "
            f"{low} credits for a main term (Article 21.1, Regulation 3626/QĐ-ĐHQGHN); "
            "registering below it requires approval from the training unit."
        )
        cause = " The cause is that only a few courses can currently be taken this term."
    else:
        message = (
            f"Phương án có {counted} tín chỉ tính vào khung học kỳ, thấp hơn mức tối thiểu {low} tín chỉ "
            "của một học kỳ chính (Điều 21.1 Quy chế 3626/QĐ-ĐHQGHN); đăng ký dưới mức này cần được "
            "đơn vị đào tạo đồng ý."
        )
        cause = " Nguyên nhân là hiện chỉ có ít học phần đủ điều kiện học trong kỳ."
    return message + cause if few_takeable else message


def _course_ref(course: Course) -> CourseRef:
    return CourseRef(code=course.code, name=course.name, name_en=course.name_en)


def _courses_in_scope(catalog: Catalog, request: RecommendationRequest) -> list[Course]:
    """Môn thuộc hướng chuyên sâu và hướng tốt nghiệp đã chọn, theo thứ tự mã môn."""
    (_, _, selected_track_groups, all_track_groups, _, _, selected_path_courses, path_course_ids) = (
        _prepare_selection_context(
            catalog, request.selected_track_id, request.selected_graduation_path_id
        )
    )
    scope: list[Course] = []
    for course in sorted(catalog.courses, key=lambda c: c.code):
        track_groups = set(course.choice_group_ids) & all_track_groups
        if request.selected_track_id and track_groups and not track_groups & selected_track_groups:
            continue
        if (
            request.selected_graduation_path_id
            and course.code in path_course_ids
            and course.code not in selected_path_courses
        ):
            continue
        scope.append(course)
    return scope


def _elective_group_name(course: Course, prepared: _PreparedRecommendation) -> str | None:
    """Tên nhóm tự chọn của môn, ưu tiên nhóm còn thiếu tín chỉ."""
    ctx = prepared.transcript_ctx
    if course.requirement_type != "elective" or ctx is None:
        return None
    # group_names chỉ gồm nhóm thuộc hướng đang chọn.
    group_ids = [gid for gid in course.choice_group_ids if gid in ctx.group_names]
    if not group_ids:
        return None
    unmet = [gid for gid in group_ids if ctx.group_remaining.get(gid, 0) > 0]
    return ctx.group_names[(unmet or group_ids)[0]]


def _finalize_selected_items(
    catalog: Catalog,
    request: RecommendationRequest,
    prepared: _PreparedRecommendation,
    chosen_evals: list[_CandidateEval],
    warnings: list[str],
    *,
    chosen_pinned: set[str],
    waiting: tuple[str, ...] = (),
) -> tuple[list[RecommendedCourse], int, dict[str, list[str]]]:
    is_en = request.language == "en"
    selected_codes = {ev.course.code for ev in chosen_evals}
    co_enrolled_prereqs: dict[str, list[str]] = {}
    selected: list[RecommendedCourse] = []
    total = 0
    course_by_code = {c.code: c for c in catalog.courses}
    passed = set(request.passed_course_codes)
    studied = passed | prepared.in_progress
    pending_scope = [c for c in _courses_in_scope(catalog, request) if c.code not in studied]
    for ev in chosen_evals:
        course = ev.course
        needed_now = {
            code
            for clause in course.prerequisites
            if not passed.intersection(clause)
            for code in clause
            if code in prepared.in_progress
        }
        unlocks = [
            _course_ref(other)
            for other in pending_scope
            if other.code != course.code
            and any(
                course.code in clause and not studied.intersection(clause)
                for clause in other.prerequisites
            )
        ]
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
                f"Eligible to co-enroll in the same term with prerequisite {prereq_joined}."
                if is_en
                else f"Đủ điều kiện học cùng kỳ với học phần tiên quyết {prereq_joined}."
            ]
            item_signals = [
                *ev.signals,
                f"Co-enrolled alongside prerequisite {prereq_joined} this term."
                if is_en
                else f"Học song hành cùng học phần tiên quyết {prereq_joined} trong học kỳ này.",
            ]
        else:
            item_eligibility_reasons = prepared.eligibility_reasons_by_code.get(course.code, [])
            item_signals = ev.signals
        if is_en:
            fit = fit_reason(course, prepared.preference, ev.total_score, language="en")
            elig_text = (
                "; ".join(item_eligibility_reasons)
                if item_eligibility_reasons
                else "Passed prerequisite and curriculum eligibility checks."
            )
            sig_text = f" Transcript progress: {' '.join(item_signals)}" if item_signals else ""
            explanation = f"Eligible: {elig_text} Fit: {fit}{sig_text}"
        else:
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
                name_en=course.name_en,
                requirement_type=course.requirement_type,
                group_name=_elective_group_name(course, prepared),
                needs_in_progress=[_course_ref(course_by_code[code]) for code in sorted(needed_now)],
                unlocks=unlocks,
                fits_direction=fits_direction(course, prepared.preference),
            )
        )
        total += course.credits

    shortfall = _shortfall_warning(catalog, request, prepared, chosen_evals, waiting)
    if shortfall:
        warnings.append(shortfall)
    below_minimum = _below_minimum_warning(catalog, request, prepared, chosen_evals)
    if below_minimum:
        warnings.append(below_minimum)

    if co_enrolled_prereqs:
        if is_en:
            warnings.append(
                f"This bundle includes courses suggested for co-enrollment with prerequisites "
                f"({', '.join(sorted(co_enrolled_prereqs))}); "
                "verify Faculty and registration portal co-enrollment rules before enrolling."
            )
        else:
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
            prepared.transcript_ctx,
            thesis_min_gpa4=prepared.thesis_min_gpa4,
            language=request.language,
        )
        if gpa_advisory and gpa_advisory not in warnings:
            warnings.append(gpa_advisory)

    if catalog.program.catalog_status != "verified":
        warnings.append(
            "Catalog is not fully verified; results are for testing only and not official academic advice."
            if is_en
            else "Catalog chưa được xác minh đầy đủ; kết quả chỉ dùng thử, không phải tư vấn học vụ."
        )
    warnings.append(
        "Course offering status for the upcoming term is unverified from available data."
        if is_en
        else "Trạng thái mở lớp trong học kỳ chưa được xác minh từ dữ liệu hiện có."
    )
    if prepared.preference.interest_topics and not any(c.topics for c in prepared.active_candidates):
        warnings.append(
            "Course topic metadata is missing; insufficient basis for topic-label matching."
            if is_en
            else "Metadata chủ đề của các môn còn thiếu; chưa đủ căn cứ chấm phù hợp theo nhãn chủ đề."
        )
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
    prerequisite_alerts: list[PrerequisiteAlert],
    ranker: Ranker | None = None,
    llm_ranker: LLMRanker | None = None,
    what_if: bool = False,
    plan_explainer: LLMPlanExplainer | None = None,
    allow_llm_explanation: bool = True,
    shown_codes: frozenset[str] = frozenset(),
    study_together: StudyTogether | None = None,
) -> RecommendationResponse:
    is_en = request.language == "en"
    warnings = list(prepared.shared_warnings)
    eval_by_code: dict[str, _CandidateEval] = {}
    for course in prepared.active_candidates:
        p_score = pref_fit_score(course, prepared.preference, ranking_weights)
        n_score, signals = need_by_code[course.code]
        is_retake = course.code in prepared.failed
        is_improvement = course.code in prepared.improvement
        t_score = combine_scores(
            p_score,
            n_score,
            ranking_weights,
            early_thesis_penalty=False,
            is_retake=is_retake,
            is_improvement=is_improvement,
        )
        eval_by_code[course.code] = _CandidateEval(
            course=course,
            pref_score=p_score,
            need_score=n_score,
            total_score=t_score,
            probability=0.0,
            signals=signals,
            is_retake=is_retake,
            is_improvement=is_improvement,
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
                warnings.append(
                    "Ranking output contained no valid eligible codes; fell back to deterministic ordering."
                    if is_en
                    else "Output ranking không có mã eligible hợp lệ; đã dùng toàn bộ fallback deterministic."
                )
            else:
                explicit_order = ordered_codes
        except Exception as exc:
            logger.warning("Ranking fallback: %s", type(exc).__name__)
            warnings.append(
                "LLM/ranker encountered an error; fell back to deterministic ordering."
                if is_en
                else "LLM/bộ xếp hạng gặp lỗi; đã dùng thứ tự deterministic dự phòng."
            )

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

    completed = set(prepared.eligibility.completed_course_codes)
    group_pools: dict[str, dict[str, int]] = {}
    for course in catalog.courses:
        if (
            course.code not in completed
            and course.code not in prepared.excluded
            and course.prerequisite_status not in {"unknown", "conflict", "source_conflict"}
            and counts_toward_total(catalog, course)
        ):
            for gid in course.choice_group_ids:
                group_pools.setdefault(gid, {})[course.code] = course.credits

    needed_codes = _needed_prerequisite_codes(
        catalog, completed, request.selected_graduation_path_id
    )

    remaining_total = prepared.transcript_ctx.remaining_total_credits
    fast_track = preference_blend_alpha(ranking_weights) <= 0.35  # cùng ngưỡng với nhãn phương án
    boosts = prepared.urgency_boosts
    if fast_track and remaining_total:
        # Học hết biên thì còn ít kỳ hơn, nên chuỗi tiên quyết phải bắt đầu sớm hơn.
        terms = ceil(remaining_total / prepared.upper_credits)
        if terms < (request.target_remaining_terms or terms + 1):
            boosts = _critical_chain_boosts(
                catalog, prepared.eligibility, completed, request.selected_graduation_path_id, terms
            )
    selection_utilities = {
        code: value + boosts.get(code, 0.0) for code, value in utilities.items()
    }
    # Chỉ phá thế hòa: môn đã nằm ở phương án trước xếp sau môn ngang điểm chưa xuất hiện.
    for ev in ranked_evals:
        if (
            ev.course.code in shown_codes
            and not ev.is_retake
            and not ev.is_improvement
        ):
            selection_utilities[ev.course.code] -= _TIE_BREAK

    def paced_target(limits: _PreparedRecommendation) -> int:
        """Mức nhắm tới trong biên sinh viên cho phép; không đổi mục tiêu hiển thị."""
        target = max(limits.target_credits, min(limits.deadline_credits, limits.upper_credits))
        return _fast_track_credits(remaining_total, target, limits.upper_credits) if fast_track else target

    # Môn gấp đứng trước để không bị cắt khỏi tập tìm kiếm.
    def select_bundle(
        limits: _PreparedRecommendation, held: str | None = None
    ) -> list[_CandidateEval]:
        return _select_optimal_bundle(
            sorted(
                (ev for ev in ranked_evals if ev.course.code != held),
                key=lambda ev: ev.course.code not in boosts,
            ),
            selection_utilities,
            target_credits=paced_target(limits),
            lower_credits=limits.lower_credits,
            upper_credits=limits.upper_credits,
            max_courses=limits.max_courses,
            group_earned=limits.transcript_ctx.group_earned,
            group_required=limits.transcript_ctx.group_required,
            pinned_codes=limits.valid_pinned or None,
            group_pools=group_pools,
            # Tín chỉ dư chỉ làm phương án tốt nghiệp nặng thêm, không về đích sớm hơn.
            surplus_penalty=_SURPLUS_PENALTY_PER_CREDIT * (2 if fast_track else 1),
            needed_codes=needed_codes,
            required_first=request.required_first,
        )

    chosen_evals = select_bundle(prepared)
    # Vượt trần kỳ chính chỉ khi chính tổ hợp này học hết chương trình.
    normal_max = prepared.normal_max_credits
    if sum(ev.course.credits for ev in chosen_evals) > normal_max and compute_remaining_obligations(
        catalog,
        completed | {ev.course.code for ev in chosen_evals},
        request.selected_track_id,
        request.selected_graduation_path_id,
    ).total_credits != 0:
        target = min(prepared.target_credits, normal_max)
        prepared = replace(
            prepared,
            target_credits=target,
            lower_credits=max(1, target - prepared.effective_tolerance),
            upper_credits=normal_max,
        )
        chosen_evals = select_bundle(prepared)
        if prepared.intent.max_credits > normal_max:
            warnings.append(_above_maximum_warning(prepared.intent.max_credits, normal_max, is_en))
    # Khóa luận đi cùng nhiều nhất một môn: để dành khi các môn còn lại đủ lập một kỳ riêng, kể cả khi
    # mức tín chỉ sinh viên chọn đủ chứa hết phần còn thiếu. Muốn gộp thì sinh viên tự thêm.
    thesis = next((ev.course.code for ev in chosen_evals if is_thesis_course(ev.course)), None)
    if (
        thesis
        and request.solo_thesis
        and request.target_remaining_terms != 1
        and thesis not in prepared.valid_pinned
        and sum(ev.course.code != thesis and not ev.is_improvement for ev in chosen_evals) >= 2
    ):
        others = select_bundle(prepared, held=thesis)
        low, _ = main_term_credit_frame(catalog.program.total_credits)
        if sum(ev.course.credits for ev in others if not ev.is_improvement) >= low:
            reason = solo_thesis_reason(request.language)
            chosen_evals = others
            prepared = replace(
                prepared,
                active_candidates=[c for c in prepared.active_candidates if c.code != thesis],
                active_by_code={k: v for k, v in prepared.active_by_code.items() if k != thesis},
                early_thesis_reasons={**prepared.early_thesis_reasons, thesis: reason},
            )
            warnings.append(f"{thesis}: {reason}")
    chosen_evals.sort(key=lambda ev: (-utilities[ev.course.code], ev.course.code))

    added: dict[str, tuple[tuple[str, ...], ...]] = {}
    if study_together:
        added = study_together.choose(
            catalog, request, [ev.course.code for ev in chosen_evals], prepared
        )
    if added:
        extra = [c for c in catalog.courses if c.code in added]
        prepared = replace(
            prepared,
            active_candidates=[*prepared.active_candidates, *extra],
            active_by_code={**prepared.active_by_code, **{c.code: c for c in extra}},
            co_clauses_by_code={**prepared.co_clauses_by_code, **added},
        )
        for course in sorted(extra, key=lambda c: c.code):
            ev = _evaluate_candidate(course, request, prepared, ranking_weights)
            ev.probability = softmax_probabilities(
                [*(e.total_score for e in eval_by_code.values()), ev.total_score]
            )[-1]
            chosen_evals.append(ev)
        # Mục tiêu có thể đã hạ theo phần còn thiếu; mức sinh viên chọn vẫn là trần.
        total_credits = sum(ev.course.credits for ev in chosen_evals)
        prepared = replace(prepared, upper_credits=max(prepared.upper_credits, total_credits))

    selected_codes = {ev.course.code for ev in chosen_evals}
    if prepared.valid_pinned and not (prepared.valid_pinned <= selected_codes):
        if is_en:
            warnings.append(
                f"Could not retain all pinned courses ({', '.join(sorted(prepared.valid_pinned))}) "
                "due to credit, course count, or elective group limits; selected an alternative bundle."
            )
        else:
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
        waiting=tuple(study_together.waiting(
            catalog, request, [ev.course.code for ev in chosen_evals], prepared
        )) if study_together else (),
    )
    for item in selected:
        if item.code in added:
            item.studied_with = co_enrolled_prereqs[item.code]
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
        prerequisite_alerts=prerequisite_alerts,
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
    study_together: StudyTogether | None = None,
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
    prerequisite_alerts = analyze_prerequisite_chains(
        catalog, set(request.passed_course_codes), request.selected_track_id,
        request.selected_graduation_path_id,
    )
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
            prerequisite_alerts=prerequisite_alerts,
        )

    need_by_code = {
        c.code: transcript_need_score(c, prepared.transcript_ctx, language=request.language)
        for c in prepared.active_candidates
    }
    return _score_and_select_bundle(
        catalog,
        request,
        prepared,
        ranking_weights,
        need_by_code,
        prerequisite_alerts=prerequisite_alerts,
        ranker=ranker,
        llm_ranker=llm_ranker,
        what_if=what_if,
        plan_explainer=plan_explainer,
        allow_llm_explanation=True,
        study_together=study_together,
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
    prerequisite_alerts = analyze_prerequisite_chains(
        catalog, set(base_request.passed_course_codes), base_request.selected_track_id,
        base_request.selected_graduation_path_id,
    )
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
                prerequisite_alerts=prerequisite_alerts,
            )
            for name, weights in variant_weights.items()
        }

    need_by_code = {
        c.code: transcript_need_score(c, prepared.transcript_ctx, language=base_request.language)
        for c in prepared.active_candidates
    }
    responses: dict[str, RecommendationResponse] = {}
    shown: set[str] = set()
    for name in sorted(variant_weights, key=lambda name: name != primary_variant):
        responses[name] = _score_and_select_bundle(
            catalog,
            base_request,
            prepared,
            variant_weights[name],
            need_by_code,
            prerequisite_alerts=prerequisite_alerts,
            plan_explainer=plan_explainer,
            allow_llm_explanation=(name == primary_variant),
            shown_codes=frozenset(shown),
        )
        shown.update(course.code for course in responses[name].recommendations)
    return {name: responses[name] for name in variant_weights}


def _evaluate_candidate(
    course: Course,
    request: RecommendationRequest,
    prepared: _PreparedRecommendation,
    ranking_weights: RankingWeights,
) -> _CandidateEval:
    p_score = pref_fit_score(course, prepared.preference, ranking_weights)
    n_score, signals = transcript_need_score(
        course, prepared.transcript_ctx, language=request.language
    )
    is_retake = course.code in prepared.failed
    is_improvement = course.code in prepared.improvement
    t_score = combine_scores(
        p_score,
        n_score,
        ranking_weights,
        early_thesis_penalty=False,
        is_retake=is_retake,
        is_improvement=is_improvement,
    )
    return _CandidateEval(
        course=course,
        pref_score=p_score,
        need_score=n_score,
        total_score=t_score,
        probability=0.0,
        signals=signals,
        is_retake=is_retake,
        is_improvement=is_improvement,
        co_prerequisite_clauses=prepared.co_clauses_by_code.get(course.code, ()),
        dag_layer=prepared.dag_layers.get(course.code, 0),
    )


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
        listed_codes=set(dedup_codes),
    )

    ineligible = [code for code in dedup_codes if code not in prepared.active_by_code]
    if ineligible:
        raise ValueError(
            "Học phần chưa đủ điều kiện hoặc không thuộc phạm vi chương trình: "
            + ", ".join(ineligible)
        )

    ranking_weights = request.ranking_weights or RankingWeights()
    selected_evals = [
        _evaluate_candidate(prepared.active_by_code[code], request, prepared, ranking_weights)
        for code in dedup_codes
    ]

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


def recommend_alternatives(
    catalog: Catalog,
    request: RecommendationRequest,
    course_codes: list[str],
    *,
    replace_code: str | None = None,
    fill_credits: int | None = None,
    count: int = 3,
    preference_extractor: PreferenceExtractor | None = None,
    cumulative_gpa4: float | None = None,
) -> list[RecommendedCourse]:
    """Môn có thể thay ``replace_code``, hoặc bù ``fill_credits`` tín chỉ, khi giữ nguyên các môn khác.

    Không chạy lại bước tìm tổ hợp và không bao giờ xếp một môn cùng kỳ với tiên quyết của nó.
    """
    if (replace_code is None) == (fill_credits is None):
        raise ValueError("Cần đúng một trong replace_code hoặc fill_credits")
    course_by_code = {course.code: course for course in catalog.courses}
    listed = list(dict.fromkeys(course_codes))
    unknown = set(listed) - course_by_code.keys()
    if unknown:
        raise ValueError("Mã môn không thuộc catalog đã chọn: " + ", ".join(sorted(unknown)))
    if replace_code is not None and replace_code not in listed:
        raise ValueError("Môn cần đổi không nằm trong danh sách hiện tại")

    # Môn ghim không ảnh hưởng tới gợi ý thay thế.
    request = request.model_copy(
        update={"allow_co_enrollment": False, "pinned_course_codes": []}
    )
    prepared = _prepare_recommendation_context(
        catalog,
        request,
        preference_extractor=preference_extractor,
        cumulative_gpa4=cumulative_gpa4,
        require_ready_intent=False,
        max_courses_override=max(request.limit, len(listed) + 1),
        listed_codes=set(listed),
    )
    kept = [code for code in listed if code != replace_code]
    kept_credits = sum(course_by_code[code].credits for code in kept)
    group_required = prepared.transcript_ctx.group_required
    used_by_group = dict(prepared.transcript_ctx.group_earned)
    for code in kept:
        # Môn không còn đủ điều kiện (hoặc đã tính trong bảng điểm) không chiếm thêm chỗ trong nhóm.
        if code in prepared.active_by_code and code not in prepared.improvement:
            for gid in course_by_code[code].choice_group_ids:
                if gid in group_required:
                    used_by_group[gid] = used_by_group.get(gid, 0) + course_by_code[code].credits

    studied = set(request.passed_course_codes) | prepared.in_progress

    def rests_on(course: Course, others: set[str]) -> bool:
        return any(
            others.intersection(clause) and not studied.intersection(clause)
            for clause in course.prerequisites
        )

    def fits(course: Course) -> bool:
        code = course.code
        if code in listed or code in prepared.excluded or code in prepared.in_progress:
            return False
        if kept_credits + course.credits > prepared.normal_max_credits:
            return False
        if fill_credits is not None and course.credits > fill_credits + 1:
            return False
        if code not in prepared.improvement and not _group_allows(
            course, used_by_group, group_required
        ):
            return False
        if prepared.co_clauses_by_code.get(code) or rests_on(course, set(kept)):
            return False
        return not any(rests_on(course_by_code[other], {code}) for other in kept)

    ranking_weights = request.ranking_weights or RankingWeights()
    evals = [
        _evaluate_candidate(course, request, prepared, ranking_weights)
        for course in prepared.active_candidates
    ]
    for ev, prob in zip(
        evals, softmax_probabilities([ev.total_score for ev in evals]), strict=True
    ):
        ev.probability = prob
    wanted = course_by_code[replace_code].credits if replace_code is not None else fill_credits
    chosen = sorted(
        (ev for ev in evals if fits(ev.course)),
        key=lambda ev: (
            abs(ev.course.credits - wanted),
            -(ev.total_score + prepared.urgency_boosts.get(ev.course.code, 0.0)),
            ev.course.code,
        ),
    )[:count]
    selected, _, _ = _finalize_selected_items(
        catalog, request, prepared, chosen, [], chosen_pinned=set()
    )
    return selected
