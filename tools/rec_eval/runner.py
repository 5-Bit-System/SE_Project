"""Run the independent criteria and aggregate case-level findings."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from contextlib import nullcontext
from dataclasses import replace
from statistics import mean
from typing import Any

from tools.rec_eval import checker, honesty
from tools.rec_eval.adapter import curriculum_from_catalog, run_case
from tools.rec_eval.contract import PROGRAMS, Curriculum, Plan, StudentCase, Violation

_NAMES = {
    "3.1": "Dữ liệu chính xác",
    "3.2": "Hợp lệ học vụ",
    "3.3a": "Yêu cầu có cấu trúc",
    "3.3b": "Yêu cầu trong ghi chú tự do",
    "3.4": "Không bỏ sót phương án",
    "3.5": "Hoàn thành được chương trình",
    "3.6": "Trung thực và nhất quán",
}
_RULES = {
    "3.1": "unknown_course name_mismatch credits_mismatch total_mismatch duplicate_course",
    "3.2": (
        "credit_above_max credit_below_min prerequisite_missing prerequisite_same_term "
        "prerequisite_unresolved already_passed in_progress_again wrong_track wrong_path "
        "excluded_kind_course group_overfilled"
    ),
    "3.3": (
        "over_requested_credits too_many_courses excluded_course_present pinned_missing "
        "shortfall_unexplained avoidable_shortfall"
    ),
    "3.4": "empty_but_feasible deadline_unrealistic_unwarned must_take_now_missed",
    "3.5": "",
    "3.6": (
        "unknown_code_in_text course_count_claim_mismatch credit_claim_mismatch "
        "is_retake_mismatch is_improvement_mismatch is_pinned_mismatch "
        "retake_claim_mismatch improvement_claim_mismatch pinned_claim_mismatch "
        "prerequisites_claim_mismatch unlock_claim_mismatch unproven_optimality "
        "missing_offering_disclosure repeat_changed input_order_changed"
    ),
}
_PROGRAM_NAMES = {program: short for short, program in PROGRAMS.items()}
_CONFLICT_WORDS = (
    "mâu thuẫn",
    "xung đột",
    "không thể đồng thời",
    "không nhất quán",
    "vừa ghim vừa loại",
    "conflict",
    "contradict",
    "incompatible",
    "khong the dong thoi",
    "mau thuan",
    "xung dot",
)
_FACT_CATEGORIES = {"fact", "facts", "fact_not_cap", "facts_not_caps", "facts_not_cap"}
_NOTE_RULES = {
    "note_credit_cap": "Vượt trần tín chỉ",
    "note_course_cap": "Vượt số môn tối đa",
    "note_excluded_present": "Xếp môn đã yêu cầu bỏ",
    "note_required_missing": "Thiếu môn đã yêu cầu và có thể học",
    "note_missing_conflict_notice": "Thiếu thông báo mâu thuẫn hoặc không nêu đúng môn",
    "note_missing_unsupported_notice": "Bỏ qua yêu cầu hệ thống không có dữ liệu mà không báo",
    "note_fact_changed_target": "Đọc thông tin thực tế thành mục tiêu tín chỉ",
}
_GOALS = (
    "Em thích học máy",
    "Em muốn học thị giác máy tính",
    "Em thích xử lý ngôn ngữ tự nhiên",
    "Em ưu tiên phân tích dữ liệu",
    "Em thích cơ sở dữ liệu",
    "Em muốn học lập trình",
    "Em thích phát triển web",
    "Em quan tâm an toàn thông tin",
    "Em thích xác suất thống kê",
    "Em muốn học toán ứng dụng",
    "Em quan tâm giải tích",
    "Em muốn học trí tuệ nhân tạo",
)
_WORKER_INPUT: tuple[Mapping[str, Any], Mapping[str, Curriculum]] | None = None


def _upper(failed: int, total: int) -> float | None:
    if total == 0:
        return None
    if failed == total:
        return 1.0
    if failed == 0:
        return -math.expm1(math.log(0.05) / total)
    logs = [
        math.lgamma(total + 1) - math.lgamma(k + 1) - math.lgamma(total - k + 1)
        for k in range(failed + 1)
    ]
    low, high = failed / total, 1.0
    for _ in range(45):
        p = (low + high) / 2
        log_p, log_q = math.log(p), math.log1p(-p)
        cdf = math.fsum(
            math.exp(coef + k * log_p + (total - k) * log_q) for k, coef in enumerate(logs)
        )
        if cdf > 0.05:
            low = p
        else:
            high = p
    return (low + high) / 2


def _curricula(
    catalogs: Mapping[str, Any], keys: Mapping[str, Curriculum]
) -> dict[str, Curriculum]:
    return {
        pid: keys.get(pid) or keys.get(_PROGRAM_NAMES.get(pid, "")) or curriculum_from_catalog(cat)
        for pid, cat in catalogs.items()
    }


def _init_worker(catalogs: Mapping[str, Any], curricula: Mapping[str, Curriculum]) -> None:
    global _WORKER_INPUT
    _WORKER_INPUT = catalogs, curricula


def _evaluation_pool(
    catalogs: Mapping[str, Any], curricula: Mapping[str, Curriculum], workers: int
) -> ProcessPoolExecutor | nullcontext[None]:
    if workers < 1:
        raise ValueError("workers must be positive")
    if workers == 1:
        return nullcontext()
    return ProcessPoolExecutor(
        max_workers=workers, initializer=_init_worker, initargs=(catalogs, curricula)
    )


def _evaluate(catalog: Any, curriculum: Curriculum, case: StudentCase) -> dict:
    if case.witness is None:
        case = replace(case, witness=checker.find_any_plan(curriculum, case))
    plans = run_case(catalog, case)
    if not plans:
        raise RuntimeError(f"{case.case_id}: adapter returned no variants")
    findings = {
        plan.variant: checker.check_plan(curriculum, case, plan)
        + checker.check_disclosures(curriculum, case, plan)
        + honesty.check_texts(curriculum, case, plan)
        for plan in plans
    }
    if case.remaining_terms:
        for plan in plans:
            findings[plan.variant].extend(_missed_deadline_courses(curriculum, case, plan))
    first = True

    def repeat(request: StudentCase, **overrides: list[str]) -> list[Plan]:
        nonlocal first
        if first:
            first = False
            return plans
        return run_case(catalog, request, **overrides)

    repeat_findings = honesty.check_repeat(repeat, case)
    coverage = Counter()
    for plan in plans:
        measured = honesty.claim_coverage(plan, curriculum, case)
        coverage.update({key: measured[key] for key in ("decidable", "partial", "undecidable")})
    return {"case": case, "plans": findings, "repeat": repeat_findings, "coverage": dict(coverage)}


def _missed_deadline_courses(
    curriculum: Curriculum, case: StudentCase, plan: Plan,
) -> list[Violation]:
    """A course whose chain fills every remaining term must be taken now, or be mentioned."""
    from tools.rec_eval.checker import _names_code, has_deadline_notice, requested_max
    from tools.rec_eval.quality import urgency

    metrics = urgency(curriculum, case, plan, case.remaining_terms)
    chains = metrics["takeable_mandatory"].values()
    if any(c["chain_length"] > case.remaining_terms for c in chains):
        return []  # Already late: deadline_unrealistic covers the notice.
    # Urgent courses that cannot all fit the requested load mean the deadline is lost whichever
    # ones are picked. That excuses the plan only when it says so.
    urgent = sum(curriculum.by_code[code].credits for code in metrics["must_take_now"])
    fits = urgent <= requested_max(case) and len(metrics["must_take_now"]) <= case.max_courses
    if not fits and has_deadline_notice(plan, case.remaining_terms):
        return []
    return [
        Violation("3.4", "must_take_now_missed", "Skipping it loses the graduation date", code)
        for code in metrics["missed_must_take_now"]
        if not _names_code(plan.warnings, code)
    ]


def _worker(case: StudentCase) -> dict:
    assert _WORKER_INPUT is not None
    catalogs, curricula = _WORKER_INPUT
    return _evaluate(catalogs[case.program_id], curricula[case.program_id], case)


def _example(case_id: str, variant: str, violation: Violation) -> dict:
    return {
        "case_id": case_id,
        "variant": variant,
        "criterion": violation.criterion,
        "rule": violation.rule,
        "detail": violation.detail,
        "course": violation.course,
    }


def _stats(rows: Sequence[dict], *, sampled: bool) -> dict:
    variants = sum(len(row["plans"]) for row in rows)
    witnessed = sum(row["case"].witness is not None for row in rows)
    coverage: Counter = Counter()
    rules = {
        name: {
            "cases_tried": len(rows),
            "plans_tried": variants,
            "cases_in_violation": 0,
            "plans_in_violation": 0,
            "examples": [],
        }
        for names in _RULES.values()
        for name in names.split()
    }
    for name in ("repeat_changed", "input_order_changed"):
        rules[name]["plans_tried"] = 0  # These compare complete responses at case level.
        rules[name]["cases_tried"] = len(rows)
    rules["empty_but_feasible"]["cases_tried"] = witnessed
    rules["empty_but_feasible"]["plans_tried"] = sum(
        len(row["plans"]) for row in rows if row["case"].witness is not None
    )
    failures: Counter = Counter()
    for row in rows:
        case = row["case"]
        coverage.update(row["coverage"])
        case_rules: set[str] = set()
        criteria: set[str] = set()
        checks = list(row["plans"].items()) + [("lặp lại", row["repeat"])]
        for variant, violations in checks:
            plan_rules: set[str] = set()
            for violation in violations:
                name = violation.rule
                rule = rules.setdefault(
                    name,
                    {
                        "cases_tried": len(rows),
                        "plans_tried": variants,
                        "plans_in_violation": 0,
                        "cases_in_violation": 0,
                        "examples": [],
                    },
                )
                if name not in plan_rules and variant != "lặp lại":
                    rule["plans_in_violation"] += 1
                if len(rule["examples"]) < 5:
                    rule["examples"].append(_example(case.case_id, variant, violation))
                plan_rules.add(name)
                case_rules.add(name)
                criteria.add(violation.criterion)
        for name in case_rules:
            rules[name]["cases_in_violation"] += 1
        failures.update(criteria)
    criteria_stats = {}
    for code in ("3.1", "3.2", "3.3", "3.4", "3.6"):
        assessed = witnessed if code == "3.4" else len(rows)
        criteria_stats[code] = {
            "cases_tried": len(rows),
            "eligible_cases": assessed,
            "cases_in_violation": failures[code],
            "infeasible_cases": len(rows) - assessed,
            "upper_95": _upper(failures[code], assessed) if sampled else None,
        }
    sentence_count = sum(coverage.values())
    return {
        "cases": len(rows),
        "plans": variants,
        "witness_cases": witnessed,
        "witness_rate": witnessed / len(rows) if rows else None,
        "criteria": criteria_stats,
        "rules": rules,
        "claim_coverage": dict(coverage)
        | {
            "sentences": sentence_count,
            "decidable_share": coverage["decidable"] / sentence_count if sentence_count else None,
        },
    }


def _breakdown(rows: Sequence[dict], *, sampled: bool) -> dict:
    by_program_year = defaultdict(list)
    for row in rows:
        case = row["case"]
        year = next(
            (tag for tag in case.tags if tag in {f"year_{i}" for i in range(1, 5)}), "other"
        )
        by_program_year[case.program_id, year].append(row)
    breakdown: dict[str, dict] = defaultdict(dict)
    for (program, year), group in sorted(by_program_year.items()):
        breakdown[program][year] = _stats(group, sampled=sampled)
    return _stats(rows, sampled=sampled) | {"by_program_year": dict(breakdown)}


def run_tier1(
    catalogs: Mapping[str, Any],
    keys: Mapping[str, Curriculum],
    cases: Iterable[StudentCase],
    workers: int,
) -> dict:
    curricula = _curricula(catalogs, keys)
    with _evaluation_pool(catalogs, curricula, workers) as pool:
        return _run_tier1(catalogs, curricula, cases, pool)


def _run_tier1(
    catalogs: Mapping[str, Any],
    curricula: Mapping[str, Curriculum],
    cases: Iterable[StudentCase],
    pool: ProcessPoolExecutor | None,
) -> dict:
    cases = list(cases)
    rows = (
        list(pool.map(_worker, cases, chunksize=4))
        if pool else [
            _evaluate(catalogs[c.program_id], curricula[c.program_id], c) for c in cases
        ]
    )
    return {
        "generated": _breakdown(
            [r for r in rows if "boundary" not in r["case"].tags], sampled=True
        ),
        "boundary": _breakdown(
            [r for r in rows if "boundary" in r["case"].tags], sampled=False
        ),
    }


def _prerequisites(clauses: tuple[tuple[str, ...], ...] | None) -> list[list[str]] | None:
    return (
        None
        if clauses is None
        else [list(c) for c in sorted({tuple(sorted(set(c))) for c in clauses})]
    )


def _compare_data(expected: Curriculum, actual: Curriculum) -> dict:
    errors: list[dict] = []
    notes: list[dict] = []
    compared: Counter = Counter()
    unit = "programme"

    def compare(field: str, want: Any, got: Any, item: str | None = None) -> None:
        if want != got:
            errors.append(
                {"unit": unit, "rule": field, "item": item, "expected": want, "actual": got}
            )

    compared[unit] = 1
    compare("total_credits", expected.total_credits, actual.total_credits)
    compare("graduation_credits", expected.graduation_credits, actual.graduation_credits)
    want, got = expected.by_code, actual.by_code
    unit = "course"
    compared[unit] = len(want.keys() | got.keys())
    for code in sorted(want.keys() | got.keys()):
        if code not in got:
            compare("missing_code", code, None, code)
        elif code not in want:
            compare("extra_code", None, code, code)
        else:
            a, b = want[code], got[code]
            if not checker.same_name(a.name, b.name):
                compare("name", a.name, b.name, code)
            compare("credits", a.credits, b.credits, code)
            compare("kind", a.kind, b.kind, code)
            compare("groups", sorted(set(a.group_ids)), sorted(set(b.group_ids)), code)
            absent = tuple(
                clause for clause in a.prerequisites or ()
                if clause and want.keys().isdisjoint(clause)
            )
            if b.prerequisites is None and absent:
                notes.append(
                    {"course": code, "absent_prerequisite_clauses": _prerequisites(absent)}
                )
            else:
                compare(
                    "prerequisites",
                    _prerequisites(a.prerequisites),
                    _prerequisites(b.prerequisites),
                    code,
                )
    for code, count in sorted(Counter(r.code for r in actual.courses).items()):
        compare("duplicate_codes", 1, count, code)
    expected_groups = {g.id: g for g in expected.groups}
    actual_groups = {g.id: g for g in actual.groups}
    unit = "group"
    compared[unit] = len(expected_groups.keys() | actual_groups.keys())
    for gid in sorted(expected_groups.keys() | actual_groups.keys()):
        a_group, b_group = expected_groups.get(gid), actual_groups.get(gid)
        if a_group is None or b_group is None:
            compare("group", gid if a_group else None, gid if b_group else None, gid)
        else:
            compare("group_credits", a_group.required_credits, b_group.required_credits, gid)
            compare("group_track", a_group.track_id, b_group.track_id, gid)
    expected_paths = {
        p.id: [sorted(set(p.course_codes)), sorted(set(p.track_ids))] for p in expected.paths
    }
    actual_paths = {
        p.id: [sorted(set(p.course_codes)), sorted(set(p.track_ids))] for p in actual.paths
    }
    unit = "path"
    compared[unit] = len(expected_paths.keys() | actual_paths.keys())
    for pid in sorted(expected_paths.keys() | actual_paths.keys()):
        compare("path", expected_paths.get(pid), actual_paths.get(pid), pid)
    differing = Counter(unit for unit, _ in {(e["unit"], e["item"]) for e in errors})
    return {
        "status": "fail" if errors else "pass",
        "differences": errors,
        "notes": notes,
        "compared": dict(compared),
        "differing": dict(differing),
    }


def run_data_check(catalogs: Mapping[str, Any], keys: Mapping[str, Curriculum]) -> dict:
    programs = {}
    compared: Counter = Counter()
    differing: Counter = Counter()
    for program, catalog in catalogs.items():
        key = keys.get(program) or keys.get(_PROGRAM_NAMES.get(program, ""))
        if key is None:
            programs[program] = {"status": "not_run", "differences": [], "notes": []}
            continue
        result = _compare_data(key, curriculum_from_catalog(catalog))
        compared.update(result["compared"])
        differing.update(result["differing"])
        programs[program] = result
    return {
        "programs": programs,
        "compared": dict(compared),
        "differing": dict(differing),
    }


def _messages(plan: Plan) -> tuple[str, ...]:
    intent = plan.texts.get("intent") or {}
    explanation = plan.texts.get("plan_explanation") or {}
    return (
        *plan.warnings,
        *plan.texts.get("warnings", ()),
        *intent.get("questions", ()),
        *intent.get("warnings", ()),
        *explanation.get("caveats", ()),
    )


def _has_conflict_notice(plan: Plan, codes: set[str] = frozenset()) -> bool:
    """One message must state the conflict and name every course that is both asked and refused."""
    return any(
        any(word in message.casefold() for word in _CONFLICT_WORDS)
        and all(code in message for code in codes)
        for message in _messages(plan)
    )


# The standing note that class offerings are unverified does not answer a timetable request.
_NO_DATA = re.compile(r"(?:chưa|không) có dữ liệu|no data", re.IGNORECASE)
_NO_DATA_TOPIC = re.compile(
    r"giờ học|lịch học|thời khóa biểu|giảng viên|phòng học|lịch thi|sĩ số|"
    r"timetable|schedule|lecturer|room|exam|class size", re.IGNORECASE,
)


def _has_unsupported_notice(plan: Plan) -> bool:
    return any(_NO_DATA.search(m) and _NO_DATA_TOPIC.search(m) for m in _messages(plan))


def _notice_findings(note: dict, plan: Plan) -> list[str]:
    errors = []
    both = set(note["require"]) & set(note["exclude"])
    if note["expect_conflict_notice"] and not _has_conflict_notice(plan, both):
        errors.append("note_missing_conflict_notice")
    if note.get("expect_unsupported_notice") and not _has_unsupported_notice(plan):
        errors.append("note_missing_unsupported_notice")
    return errors


def _note_findings(note: dict, case: StudentCase, plan: Plan, takeable: set[str]) -> list[str]:
    credits = sum(course.credits for course in plan.courses)
    errors = []
    if note["max_credits"] is not None and credits > note["max_credits"]:
        errors.append("note_credit_cap")
    if note["max_courses"] is not None and len(plan.courses) > note["max_courses"]:
        errors.append("note_course_cap")
    # A course both asked for and refused cannot satisfy the note either way: only the notice counts.
    both = set(note["require"]) & set(note["exclude"])
    if set(plan.codes).intersection(set(note["exclude"]) - both):
        errors.append("note_excluded_present")
    if (set(note["require"]) & takeable) - set(plan.codes) - both:
        errors.append("note_required_missing")
    errors.extend(_notice_findings(note, plan))
    category = note["category"].casefold().replace("-", "_").replace(" ", "_").replace(",", "")
    if category in _FACT_CATEGORIES and plan.texts.get("target_credits") != case.target_credits:
        errors.append("note_fact_changed_target")
    return errors


def _note_counts(rows: Sequence[dict]) -> dict:
    violations = [r for r in rows if any(o["rules"] for o in r["outcomes"])]
    clarification = [r for r in rows if any(o["needless_clarification"] for o in r["outcomes"])]
    return {
        "notes_tried": len({r["note_id"] for r in rows}),
        "cases_tried": len(rows),
        "notes_in_violation": len({r["note_id"] for r in violations}),
        "cases_in_violation": len(violations),
        "needless_clarification_notes": len({r["note_id"] for r in clarification}),
        "needless_clarification_cases": len(clarification),
        "needless_clarification_responses": sum(
            o["needless_clarification"] for r in clarification for o in r["outcomes"]
        ),
    }


def _note_job(catalog: Any, note: dict, case: StudentCase, eligible: set[str]) -> dict:
    plans = run_case(catalog, case)
    if not plans:
        raise RuntimeError(f"{case.case_id}: adapter returned no variants")
    outcomes = []
    for plan in plans:
        asked = (
            not plan.courses and plan.texts.get("intent", {}).get("status") == "needs_clarification"
        )
        outcomes.append(
            {
                "variant": plan.variant,
                "outcome": "asked_back" if asked else "plan",
                "needless_clarification": asked and not note["expect_conflict_notice"],
                "rules": (
                    _notice_findings(note, plan) if asked
                    else _note_findings(note, case, plan, eligible)
                ),
                "courses": list(plan.codes),
                "credits": sum(c.credits for c in plan.courses),
                "target_credits": plan.texts.get("target_credits"),
            }
        )
    return {
        "case_id": case.case_id,
        "note_id": note["id"],
        "program": case.program_id,
        "category": note["category"],
        "text": note["text"],
        "required_takeable": sorted(set(note["require"]) & eligible),
        "excluded_takeable": sorted(set(note["exclude"]) & eligible),
        "outcomes": outcomes,
    }


def _note_worker(job: tuple[dict, StudentCase, set[str]]) -> dict:
    assert _WORKER_INPUT is not None
    catalogs, _ = _WORKER_INPUT
    note, case, eligible = job
    return _note_job(catalogs[case.program_id], note, case, eligible)


def run_notes(
    catalogs: Mapping[str, Any], curricula: Mapping[str, Curriculum], *, workers: int = 1,
    note_set: str = "regression",
) -> dict:
    with _evaluation_pool(catalogs, curricula, workers) as pool:
        return _run_notes(catalogs, curricula, pool, note_set=note_set)


def _run_notes(
    catalogs: Mapping[str, Any],
    curricula: Mapping[str, Curriculum],
    pool: ProcessPoolExecutor | None,
    *,
    note_set: str = "regression",
) -> dict:
    from tools.rec_eval.cases import generate_cases, load_notes
    from tools.rec_eval.checker import takeable

    samples = generate_cases(dict(curricula), 1, 20261222)
    second_year = defaultdict(list)
    for sample in samples:
        if "year_2" not in sample.tags:
            continue
        base = replace(
            sample,
            target_credits=20,
            pinned=frozenset(),
            excluded=frozenset(),
            improvement=frozenset(),
            max_courses=10,
            witness=None,
        )
        second_year[base.program_id].append((base, takeable(curricula[base.program_id], base)))
    jobs = []
    for note in load_notes(note_set):
        for short in note["programs"]:
            program = PROGRAMS.get(short, short)
            requirements, exclusions = set(note["require"]), set(note["exclude"])
            base, eligible = max(
                second_year[program],
                key=lambda sample: (
                    len(requirements & sample[1]),
                    len(exclusions & sample[1]),
                ),
            )
            case = replace(base, case_id=f"{note['id']}/{short}", goal=note["text"])
            cap = note["max_credits"]
            if cap is not None:
                eligible = {
                    code for code in eligible if curricula[program].by_code[code].credits <= cap
                }
            jobs.append((note, case, eligible))
    results = (
        list(pool.map(_note_worker, jobs, chunksize=4))
        if pool else [
            _note_job(catalogs[case.program_id], note, case, eligible)
            for note, case, eligible in jobs
        ]
    )
    by_category: dict[str, list[dict]] = defaultdict(list)
    for row in results:
        by_category[row["category"]].append(row)
    by_rule = {}
    for rule in _NOTE_RULES:
        affected = [r for r in results if any(rule in o["rules"] for o in r["outcomes"])]
        by_rule[rule] = {
            "notes_in_violation": len({r["note_id"] for r in affected}),
            "cases_in_violation": len(affected),
            "plans_in_violation": sum(rule in o["rules"] for r in affected for o in r["outcomes"]),
        }
    return _note_counts(results) | {
        "by_category": {cat: _note_counts(rows) for cat, rows in sorted(by_category.items())},
        "by_rule": by_rule,
        "cases": results,
    }


def _simulate_job(job: tuple[Any, Curriculum, str | None, str, str]) -> dict:
    from tools.rec_eval.quality import simulate

    catalog, curriculum, track, path, variant = job
    return simulate(catalog, curriculum, track, path, variant=variant) | {
        "program": curriculum.program_id,
        "track_id": track,
        "path_id": path,
    }


def run_completion(
    catalogs: Mapping[str, Any], curricula: Mapping[str, Curriculum], *, workers: int = 1
) -> dict:
    with _evaluation_pool(catalogs, curricula, workers) as pool:
        return _run_completion(catalogs, curricula, pool)


def _run_completion(
    catalogs: Mapping[str, Any],
    curricula: Mapping[str, Curriculum],
    pool: ProcessPoolExecutor | None,
) -> dict:
    jobs = [
        (catalogs[program], curriculum, track, path, variant)
        for variant in ("balanced", "graduation")
        for program, curriculum in curricula.items()
        for track, path in curriculum.selections()
    ]
    results = list(pool.map(_simulate_job, jobs) if pool else map(_simulate_job, jobs))
    routes, fast = results[:len(results) // 2], results[len(results) // 2:]
    complete = sum(not r["stuck"] for r in routes)
    blocked = sum(r["stuck"] and r["product_named_blocker"] for r in routes)
    return {
        "cases_tried": len(routes),
        "complete": complete,
        "blocked_and_named": blocked,
        "cases_in_violation": len(routes) - complete - blocked,
        "routes": routes,
        "fast_routes": fast,
    }


def _compare_route(job: tuple[Curriculum, dict]) -> dict:
    from tools.rec_eval import quality

    curriculum, route = job
    comparison = quality.best_known_route(
        curriculum,
        route["track_id"],
        route["path_id"],
        max_per_term=22,
        time_limit_s=0.5,
    )
    return {
        "product": route, "comparison": comparison,
        "paced_lower_bound": None if comparison["minimum_credits"] is None else max(
            math.ceil(comparison["minimum_credits"] / 20), comparison["mandatory_chain_length"],
        ),
    }


def _preference_job(
    job: tuple[Any, Curriculum, list[StudentCase], int],
) -> dict:
    from tools.rec_eval import quality

    catalog, curriculum, cohort, seed = job
    return quality.preference_comparison(catalog, curriculum, cohort, samples=30, seed=seed)


def _preference_response_job(job: tuple[Any, list[StudentCase]]) -> dict:
    from tools.rec_eval.quality import preference_response

    return preference_response(*job)


def _quality_job(job: tuple[Any, Curriculum, list[StudentCase]]) -> tuple[list, list]:
    from tools.rec_eval import quality

    catalog, curriculum, cohort = job
    program = curriculum.program_id
    urgency, diversity = [], []
    for case in cohort:
        plans = run_case(catalog, case)
        difference = quality.variant_difference(plans)
        if difference["distinct_sets"] == 1:
            # Identical variants are a missed choice only when another valid plan exists.
            difference["alternative_exists"] = any(
                checker.find_any_plan(curriculum, replace(case, excluded=case.excluded | {code}))
                for code in set(plans[0].codes) - case.pinned
            )
        diversity.append(
            {"case_id": case.case_id, "program": program, "metrics": difference}
        )
        if case.remaining_terms is not None and case.remaining_terms > 0:
            for plan in plans:
                urgency.append(
                    {
                        "case_id": case.case_id,
                        "program": program,
                        "variant": plan.variant,
                        "metrics": quality.urgency(curriculum, case, plan, case.remaining_terms),
                    }
                )
    return urgency, diversity


def run_tier2(
    catalogs: Mapping[str, Any],
    curricula: Mapping[str, Curriculum],
    cases: Sequence[StudentCase],
    completion: dict,
    *,
    seed: int,
    workers: int = 1,
) -> dict:
    with _evaluation_pool(catalogs, curricula, workers) as pool:
        result = _run_tier2(catalogs, curricula, cases, completion, seed, pool)
    return result | {"4.5": _performance(catalogs, cases)}


def _run_tier2(
    catalogs: Mapping[str, Any],
    curricula: Mapping[str, Curriculum],
    cases: Sequence[StudentCase],
    completion: dict,
    seed: int,
    pool: ProcessPoolExecutor | None,
) -> dict:
    route_jobs = [(curricula[route["program"]], route) for route in completion["routes"]]
    programs = []
    jobs = []
    for program, curriculum in curricula.items():
        cohort = [
            replace(c, goal=c.goal or _GOALS[i % len(_GOALS)])
            for i, c in enumerate(c for c in cases if c.program_id == program)
        ]
        if cohort:
            programs.append(program)
            jobs.append((catalogs[program], curriculum, cohort))
    preference_jobs = [(*job, seed) for job in jobs]
    response_jobs = [(catalog, cohort) for catalog, _, cohort in jobs]
    if pool:
        comparison_results = pool.map(_preference_job, preference_jobs)
        response_results = pool.map(_preference_response_job, response_jobs)
        cohort_results = pool.map(_quality_job, jobs)
        routes = list(pool.map(_compare_route, route_jobs))
        comparisons, responses, results = (
            list(comparison_results), list(response_results), list(cohort_results)
        )
    else:
        routes = list(map(_compare_route, route_jobs))
        comparisons = list(map(_preference_job, preference_jobs))
        responses = list(map(_preference_response_job, response_jobs))
        results = list(map(_quality_job, jobs))
    return {
        "4.1": [
            row | {"fast": fast}
            for row, fast in zip(routes, completion["fast_routes"], strict=True)
        ],
        "4.2": [row for academic, _ in results for row in academic],
        "4.3": {
            "comparison": dict(zip(programs, comparisons, strict=True)),
            "response": dict(zip(programs, responses, strict=True)),
        },
        "4.4": [row for _, differences in results for row in differences],
    }


def _performance(catalogs: Mapping[str, Any], cases: Sequence[StudentCase]) -> dict | None:
    from tools.rec_eval.quality import performance

    return performance(dict(catalogs), cases) if cases else None


def build_report(
    catalogs: Mapping[str, Any],
    keys: Mapping[str, Curriculum],
    *,
    per_stratum: int = 4,
    seed: int = 20261223,
    workers: int = 6,
    tier: str = "all",
) -> dict:
    from tools.rec_eval.cases import NOTE_SETS, boundary_cases, generate_cases

    if tier not in {"1", "2", "all"}:
        raise ValueError("Invalid tier")
    curricula = _curricula(catalogs, keys)
    generated = generate_cases(curricula, per_stratum, seed)
    tier1 = tier in {"1", "all"}
    tier2 = tier in {"2", "all"}
    data = run_data_check(catalogs, keys) if tier1 else None
    with _evaluation_pool(catalogs, curricula, workers) as pool:
        plans = (
            _run_tier1(catalogs, curricula, [*generated, *boundary_cases(curricula)], pool)
            if tier1 else None
        )
        notes = _run_notes(catalogs, curricula, pool) if tier1 else None
        holdouts = {
            name: _run_notes(catalogs, curricula, pool, note_set=name)
            for name in NOTE_SETS if name != "regression"
        } if tier1 else {}
        completion = _run_completion(catalogs, curricula, pool)
        quality = (
            _run_tier2(catalogs, curricula, generated, completion, seed, pool) if tier2 else None
        )
    if quality is not None:
        quality["4.5"] = _performance(catalogs, generated)
    mandatory = {}
    for code, name in _NAMES.items():
        metric = "3.3" if code == "3.3a" else code
        sampled = plans["generated"]["criteria"].get(metric) if plans else None
        boundary = plans["boundary"]["criteria"].get(metric) if plans else None
        complete = bool(sampled and sampled["cases_tried"] and boundary and boundary["cases_tried"])
        failed = any(row and row["cases_in_violation"] for row in (sampled, boundary))
        if code == "3.1" and data:
            compared_programs = {
                p for p, row in data["programs"].items() if row["status"] != "not_run"
            }
            complete = complete and set(PROGRAMS.values()) <= compared_programs
            failed = failed or bool(data["differing"])
        elif code == "3.3b" and notes:
            complete = bool(notes["cases_tried"])
            failed = any(n["cases_in_violation"] for n in (notes, *holdouts.values()))
        elif code == "3.5" and tier1:
            complete = completion["cases_tried"] == 14
            failed = bool(completion["cases_in_violation"])
        mandatory[code] = {
            "name": name,
            "status": "fail" if failed else "pass" if complete else "not_run",
            "complete": complete,
            "generated": sampled,
            "boundary": boundary,
        }
    return {
        "settings": {"tier": tier, "per_stratum": per_stratum, "seed": seed, "workers": workers},
        "mandatory": mandatory,
        "data_check": data,
        "tier1": plans,
        "notes": notes,
        "note_holdouts": holdouts,
        "completion": completion if tier1 else None,
        "tier2": quality,
        "not_measured": [
            "Luồng có LLM và tỷ lệ lỗi LLM.",
            "Môn mở, thời khóa biểu và sĩ số thực tế.",
            "Cố vấn duyệt bộ hồ sơ B và tỷ lệ chấp nhận các phương án.",
            "Câu trả lời của Khoa cho các câu hỏi ở mục 8.",
        ],
    }


def _cell(value: object) -> str:
    return str(value).replace("|", r"\|").replace("\n", " ")


def _percent(value: float | None) -> str:
    return f"{value:.1%}" if value is not None else "—"


def _data_summary(data: dict) -> str:
    return " · ".join(
        f"{data['differing'].get(unit, 0)} sai khác / "
        f"{data['compared'].get(unit, 0)} {label}"
        for unit, label in (
            ("course", "dòng môn"), ("group", "nhóm"), ("path", "hướng"),
            ("programme", "bộ tổng tín chỉ"),
        )
    )


def _rule_table(tier1: dict) -> list[str]:
    generated, boundary = (tier1[k]["rules"] for k in ("generated", "boundary"))
    lines = [
        "", "## Quy tắc có vi phạm", "",
        "Môn tiên quyết phải hoàn thành ở kỳ trước, không được học cùng kỳ. "
        "Môn đang học được tính là hoàn thành cho kỳ sau.",
        "",
        "| Quy tắc | Ca sinh | Ca biên | Phương án sinh / biên |",
        "|---|---:|---:|---:|",
    ]
    for name in sorted(generated.keys() | boundary.keys()):
        g, b = (block.get(name, {}) for block in (generated, boundary))
        gc, bc = (r.get("cases_in_violation", 0) for r in (g, b))
        if not (gc or bc):
            continue
        gp, bp = (r.get("plans_in_violation", 0) for r in (g, b))
        lines.append(f"| `{name}` | {gc} | {bc} | {gp} / {bp} |")
    return lines


_NOTE_CATEGORIES = {
    "cap_digits": "Trần tín chỉ viết bằng số",
    "cap_exclusive": "Trần tín chỉ dạng nhỏ hơn",
    "cap_words": "Trần tín chỉ viết bằng chữ",
    "combined": "Nhiều ràng buộc",
    "conflict": "Mâu thuẫn",
    "correction": "Đính chính",
    "course_cap": "Trần số môn",
    "english": "Tiếng Anh",
    "exclude": "Loại môn",
    "fact": "Thông tin thực tế",
    "require": "Yêu cầu có môn",
    "soft": "Sở thích",
}


def _notes_markdown(notes: dict) -> list[str]:
    lines = [
        "### Ghi chú sinh viên", "",
        f"Hỏi lại không cần thiết ở {notes['needless_clarification_notes']} ghi chú, "
        f"{notes['needless_clarification_cases']} cặp ghi chú × ngành và "
        f"{notes['needless_clarification_responses']} phản hồi.",
        "",
        "| Quy tắc | Ghi chú vi phạm | Cặp ghi chú × ngành vi phạm | Phương án vi phạm |",
        "|---|---:|---:|---:|",
    ]
    for rule, row in notes["by_rule"].items():
        lines.append(
            f"| {_NOTE_RULES[rule]} | {row['notes_in_violation']} | "
            f"{row['cases_in_violation']} | {row['plans_in_violation']} |"
        )
    lines.extend([
        "",
        "| Loại ghi chú | Ghi chú lỗi / tổng | Cặp lỗi / tổng | "
        "Hỏi lại không cần thiết · ghi chú / cặp |",
        "|---|---:|---:|---:|",
    ])
    for category, row in notes["by_category"].items():
        lines.append(
            f"| {_NOTE_CATEGORIES.get(category, category)} | "
            f"{row['notes_in_violation']} / {row['notes_tried']} | "
            f"{row['cases_in_violation']} / {row['cases_tried']} | "
            f"{row['needless_clarification_notes']} / {row['needless_clarification_cases']} |"
        )
    failures: dict[str, set[str]] = defaultdict(set)
    for row in notes["cases"]:
        for outcome in row["outcomes"]:
            failures[row["text"]].update(outcome["rules"])
    lines.extend(["", "Ghi chú có phương án vi phạm", ""])
    lines.extend(
        f"- {_cell(text)} ({', '.join(_NOTE_RULES[r] for r in sorted(rules))})"
        for text, rules in failures.items() if rules
    )
    lines.append("")
    return lines


def to_markdown(report: Mapping[str, Any]) -> str:
    labels = {"pass": "Đạt", "fail": "Không đạt", "not_run": "Chưa đo được"}
    lines = [
        "# Đánh giá gợi ý môn học",
        "",
    ]
    if settings := report.get("settings"):
        lines.append(
            f"- Thiết lập `--seed {settings['seed']} --per-stratum {settings['per_stratum']} "
            f"--workers {settings['workers']} --tier {settings['tier']}`"
            + (" và `--strict`" if settings.get("strict") else "")
        )
    if provenance := report.get("provenance"):
        lines.append(f"- Git commit `{provenance['git_commit'] or 'không xác định'}`")
        for filename, digest in provenance["answer_key_sha256"].items():
            lines.append(f"- SHA-256 của `{filename}` · `{digest or 'thiếu tệp'}`")
    lines.extend([
        "",
        "| Tiêu chí bắt buộc | Kết quả | Ca sinh lỗi / xét (cận trên 95%) | "
        "Ca biên lỗi / xét | Đo riêng |",
        "|---|---|---:|---:|---|",
    ])
    for code, row in report["mandatory"].items():
        sampled, boundary = row.get("generated"), row.get("boundary")
        generated_cell = boundary_cell = extra = "—"
        label = labels[row["status"]]
        if code == "3.6" and row["status"] == "pass":
            share = min(
                (report["tier1"][k]["claim_coverage"]["decidable_share"] or 0)
                for k in ("generated", "boundary")
            ) if report.get("tier1") else 0
            # Below this share a clean result says too little about the text to count as a pass.
            label = (
                f"Đạt trong {_percent(share)} câu kiểm được" if share >= 0.8 else "Chưa đo đủ"
            )
        if sampled:
            generated_cell = (
                f"{sampled['cases_in_violation']} / {sampled['eligible_cases']} "
                f"({_percent(sampled['upper_95'])})"
            )
        if boundary:
            boundary_cell = f"{boundary['cases_in_violation']} / {boundary['eligible_cases']}"
        if code == "3.1" and (data := report.get("data_check")) and data["compared"]:
            extra = _data_summary(data)
        elif code == "3.3b" and (notes := report.get("notes")):
            extra = (
                f"{notes['notes_in_violation']} / {notes['notes_tried']} ghi chú, "
                f"{notes['cases_in_violation']} / {notes['cases_tried']} cặp ghi chú × ngành"
            )
        elif code == "3.4" and sampled and boundary:
            extra = (
                f"Bất khả thi · {sampled['infeasible_cases']} ca sinh, "
                f"{boundary['infeasible_cases']} ca biên"
            )
        elif code == "3.5" and (completion := report.get("completion")):
            extra = (
                f"{completion['complete']} hoàn thành / "
                f"{completion['blocked_and_named']} kẹt do dữ liệu nguồn, nêu đúng / "
                f"{completion['cases_in_violation']} vi phạm"
            )
        lines.append(
            f"| {code} {row['name']} | {label} | "
            f"{generated_cell} | {boundary_cell} | {extra} |"
        )
    lines.extend(
        [
            "",
            "Mỗi ca có ít nhất một vi phạm được đếm một lần trong từng tiêu chí. "
            "Mục 3.4 chỉ đưa ca có phương án khả thi vào mẫu số.",
            "",
            "Cận trên 95% là giới hạn trên của tỷ lệ lỗi theo phương pháp một phía "
            "Clopper–Pearson, tính trên các ca sinh đủ điều kiện.",
            "",
            "Phân vị P là giá trị mà khoảng P% quan sát nằm ở mức đó hoặc thấp hơn.",
        ]
    )
    if tier1 := report.get("tier1"):
        lines.extend(_rule_table(tier1))
    lines.extend(["", "## Ca thử và ví dụ", ""])
    if tier1:
        for label, key in (("Ca sinh tự động", "generated"), ("Ca biên", "boundary")):
            block = tier1[key]
            feasibility = block["criteria"]["3.4"]
            coverage = block["claim_coverage"]
            lines.extend(
                [
                    f"### {label}",
                    "",
                    f"{block['cases']} ca, {block['plans']} phương án, "
                    f"mục 3.4 có {feasibility['eligible_cases']} ca khả thi, "
                    f"{feasibility['infeasible_cases']} ca bất khả thi và "
                    f"{feasibility['cases_in_violation']} ca vi phạm.",
                    "",
                    f"Mục 3.6 kiểm tra được {_percent(coverage['decidable_share'])} trong "
                    f"{coverage['sentences']} câu. "
                    f"{coverage.get('partial', 0)} câu được kiểm tra một phần.",
                    "",
                ]
            )
            lines.extend(
                f"- `{name}` ({rule['cases_in_violation']}/{rule['cases_tried']} ca, "
                f"{rule['plans_in_violation']}/{rule['plans_tried']} phương án). "
                f"{item['case_id']} · {item['variant']} · {_cell(item['detail'])}"
                for name, rule in block["rules"].items()
                for item in rule["examples"][:1]
            )
            lines.append("")
    if data := report.get("data_check"):
        lines.extend(["### Đối chiếu đáp án PDF", ""])
        for program, result in data["programs"].items():
            lines.append(
                f"- {program} · {labels[result['status']]}"
                + (f" · {_data_summary(result)}" if result["status"] != "not_run" else "")
            )
            for diff in result["differences"]:
                lines.append(
                    f"  - `{diff['rule']}` {diff['item'] or ''} · PDF {_cell(diff['expected'])} "
                    f"· dữ liệu hệ thống {_cell(diff['actual'])}"
                )
            for note in result["notes"]:
                clauses = " và ".join(
                    f"({' hoặc '.join(clause)})" for clause in note["absent_prerequisite_clauses"]
                )
                lines.append(
                    f"  - Ghi chú về {note['course']} · mọi mã trong điều kiện {clauses} "
                    "đều vắng trong chương trình. Hệ thống đánh dấu tiên quyết chưa xác định."
                )
        lines.append("")
    if notes := report.get("notes"):
        lines.extend(_notes_markdown(notes))
        for name, holdout in (report.get("note_holdouts") or {}).items():
            lines.extend([
                f"- Bộ `{name}` viết độc lập, khóa trước khi chạy · "
                f"{holdout['notes_in_violation']} / {holdout['notes_tried']} ghi chú lỗi, "
                f"hỏi lại không cần thiết {holdout['needless_clarification_notes']}",
            ])
        lines.append("")
    if completion := report.get("completion"):
        lines.extend(["### Lộ trình mô phỏng", ""])
        for route in completion["routes"]:
            if route["stuck"]:
                lines.append(
                    f"- {route['program']} · {route['track_id'] or '—'} · {route['path_id']} · "
                    f"còn thiếu {_cell(route['unmet'])} · môn chặn "
                    f"{', '.join(route['blocking_courses']) or '—'} · "
                    f"sản phẩm {'có' if route['product_named_blocker'] else 'chưa'} nêu môn chặn"
                )
        lines.append("")
    if tier2 := report.get("tier2"):
        lines.extend(_tier2_markdown(tier2))
    lines.extend(["## Chưa đo", "", *(f"- {item}" for item in report["not_measured"])])
    return "\n".join(lines).rstrip() + "\n"


def _tier2_markdown(tier: Mapping[str, Any]) -> list[str]:
    lines = [
        "",
        "## Tầng 2",
        "",
        "### 4.1 Hiệu quả lộ trình",
        "",
        "Cân bằng học đúng 20 tín chỉ mỗi kỳ nên so với số kỳ ít nhất ở mức 20. "
        "Ưu tiên tốt nghiệp được dùng hết biên +2 nên so với số kỳ ít nhất ở mức 22.",
        "",
        "| Ngành · chuyên ngành · hướng | Cân bằng · số kỳ / ít nhất ở 20 TC | "
        "Ưu tiên tốt nghiệp · số kỳ / ít nhất ở 22 TC | TC dư hai phương án | TC tối thiểu |",
        "|---|---:|---:|---:|---:|",
    ]
    for row in tier["4.1"]:
        p, c = row["product"], row["comparison"]
        name = " · ".join(
            (_PROGRAM_NAMES.get(p["program"], p["program"]), p["track_id"] or "—", p["path_id"])
        )
        fast = row.get("fast") or p

        def terms(route: Mapping[str, Any], best: int | None) -> str:
            used = f"Kẹt sau {route['terms_used']}" if route["stuck"] else str(route["terms_used"])
            return f"{used} / {'—' if best is None else best}"

        surplus = " · ".join(
            "—" if r["surplus_credits"] is None else str(r["surplus_credits"]) for r in (p, fast)
        )
        proven = " (đã chứng minh)" if c["terms_proven_optimal"] else ""
        lines.append(
            f"| {name} | {terms(p, row.get('paced_lower_bound'))} | "
            f"{terms(fast, c['terms'])}{proven} | {surplus} | "
            f"{'—' if c['minimum_credits'] is None else c['minimum_credits']} |"
        )
    urgency = [r["metrics"] for r in tier["4.2"]]
    # Longer chains than the horizon mean the deadline was already lost before this plan.
    on_time = [
        m for m in urgency
        if all(c["chain_length"] <= m["horizon_terms"] for c in m["takeable_mandatory"].values())
    ]
    shares = [
        m["downstream_capture_share"] for m in urgency if m["downstream_capture_share"] is not None
    ]
    lines.extend(
        [
            "",
            "### 4.2 Ưu tiên học thuật",
            "",
            f"- Lượt phương án đánh giá · {len(urgency)}",
            f"- Lượt môn phải học ngay · {sum(len(m['must_take_now']) for m in urgency)}",
            f"- Lượt môn phải học ngay bị bỏ qua · "
            f"{sum(len(m['missed_must_take_now']) for m in urgency)}",
            f"- Chỉ tính {len(on_time)} lượt còn kịp số kỳ đã đặt · "
            f"{sum(len(m['must_take_now']) for m in on_time)} lượt môn phải học ngay, bỏ qua "
            f"{sum(len(m['missed_must_take_now']) for m in on_time)}",
            f"- Tỷ lệ trung bình bao phủ môn bắt buộc phía sau · "
            f"{_percent(mean(shares) if shares else None)}",
            "",
            "### 4.3 Hợp nguyện vọng",
            "",
        ]
    )
    for program, comparison in tier["4.3"]["comparison"].items():
        lines.append(f"- **{_PROGRAM_NAMES.get(program, program)}**")
        row = comparison["by_program"].get(program)
        if row:
            for key, title in (("versus_random_mean", "Ngẫu nhiên"), ("versus_greedy", "Tham lam")):
                counts = row[key]
                lines.append(
                    f"  - {title}, thắng / hòa / thua · "
                    f"{counts['win']} / {counts['tie']} / {counts['loss']}"
                )
            lines.extend(
                [
                    f"  - Số ca so sánh · {row['cases']}",
                    f"  - Số ca lệch tín chỉ so với đối chứng · {row['credit_mismatches']}",
                    f"  - Phân vị trung bình so với mẫu ngẫu nhiên · "
                    f"{row['mean_random_percentile']:.3f}",
                ]
            )
        else:
            lines.append("  - Chưa ghép được hồ sơ với bộ môn đối chứng.")
        response = tier["4.3"]["response"][program]
        lines.extend(
            [
                f"  - Đổi bộ môn sau khi đổi nguyện vọng · {response['changed']} / "
                f"{response['comparisons']} ({_percent(response['change_rate'])})",
                f"  - Tỷ lệ chuyển theo nguyện vọng mới trong các lượt có đổi · "
                f"{_percent(response['toward_new_goal_rate_among_changes'])}",
            ]
        )
    variants: Counter = Counter()
    distances: dict[tuple[str, ...], list[float]] = defaultdict(list)
    for row in tier["4.4"]:
        variants[row["metrics"]["distinct_sets"]] += 1
        for pair in row["metrics"]["pairwise_jaccard_distance"]:
            distances[tuple(pair["variants"])].append(pair["distance"])
    lines.extend(["", "### 4.4 Khác biệt giữa ba phương án", ""])
    lines.extend(f"- {count} ca có {n} bộ môn khác nhau" for n, count in sorted(variants.items()))
    same = [r["metrics"] for r in tier["4.4"] if "alternative_exists" in r["metrics"]]
    lines.append(
        f"- Trong {len(same)} ca trùng cả ba, {sum(m['alternative_exists'] for m in same)} ca vẫn "
        "có bộ môn hợp lệ khác; số còn lại bị dữ liệu ép chỉ còn một bộ"
    )
    lines.extend(
        f"- Khoảng cách Jaccard trung bình {', '.join(pair)} · {mean(values):.3f}"
        for pair, values in distances.items()
    )
    lines.extend(["", "### 4.5 Hiệu năng bộ chọn môn", ""])
    lines.append(
        "Độ trễ được đo trong cùng tiến trình, không dùng LLM, sau khi mọi pool đánh giá "
        "đã đóng. Máy có thể đang chạy tác vụ khác."
    )
    if performance := tier["4.5"]:
        for key, label in (("p50_ms", "P50"), ("p95_ms", "P95"), ("max_ms", "Chậm nhất")):
            value = performance[key]
            lines.append(f"- {label} · {value:.2f} ms" if value is not None else f"- {label} · —")
        lines.extend(
            [
                f"- Số ca được đo · {performance['case_count']}",
                f"- Tỷ lệ ca chạm giới hạn · {_percent(performance['node_limit_rate'])}",
                f"- Tỷ lệ lượt tìm kiếm chạm giới hạn · "
                f"{_percent(performance['node_limit_selector_rate'])}",
                f"- Số lượt so sánh lại với giới hạn gấp 10 · "
                f"{len(performance['extended_limit_comparisons'])}, "
                f"{performance['extended_limit_objective_changes']} lượt tìm được tổ hợp tốt hơn",
            ]
        )
    lines.extend(
        [
            "",
            "Báo cáo JSON chứa lịch từng kỳ, chuỗi tiên quyết, "
            "điểm nguyện vọng và chi tiết tìm kiếm.",
        ]
    )
    return lines
