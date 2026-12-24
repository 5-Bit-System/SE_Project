"""Tier-2 measurements for the offline course recommender."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from functools import lru_cache
from inspect import getsource
from itertools import combinations
from math import ceil
from random import Random
from statistics import mean
from time import perf_counter
from typing import Any
from unittest.mock import patch

from app.models import Catalog, RecommendationResponse
from app.recommendation.constraint_parser import fold
from app.recommendation.scoring import pref_fit_score
from app.services import recommendation_service as service
from app.services.study_intent_service import resolve_study_intent
from tools.rec_eval.adapter import VARIANT_WEIGHT_PRESETS, to_request
from tools.rec_eval.contract import CourseRow, Curriculum, Plan, StudentCase


@dataclass(frozen=True)
class _Scope:
    rows: dict[str, CourseRow]
    mandatory: frozenset[str]
    quotas: dict[str, tuple[int, frozenset[str]]]
    total: int


def _scope(curriculum: Curriculum, track: str | None, path: str | None) -> _Scope:
    active = [g for g in curriculum.groups if g.track_id is None or g.track_id == track]
    all_track = {g.id for g in curriculum.groups if g.track_id is not None}
    active_track = all_track & {g.id for g in active}
    selected = next((p for p in curriculum.paths if p.id == path), None)
    if path is not None and (selected is None or selected.track_ids and
                             track not in selected.track_ids):
        raise ValueError(f"Incompatible track/path: {track!r}, {path!r}")
    if track is not None and track not in curriculum.track_ids:
        raise ValueError(f"Unknown track: {track!r}")
    path_codes = frozenset(selected.course_codes if selected else ())
    other_path = {c for p in curriculum.paths for c in p.course_codes} - path_codes
    rows = {}
    for code, row in sorted(curriculum.by_code.items()):
        membership = all_track.intersection(row.group_ids)
        if track is not None and membership and not membership & active_track:
            continue
        if path is not None and code in other_path:
            continue
        rows[code] = row
    mandatory = path_codes | frozenset(
        code for code, row in rows.items() if row.kind == "required"
    )
    quotas = {
        g.id: (g.required_credits, frozenset(
            code for code, row in rows.items() if row.counted and g.id in row.group_ids
        ))
        for g in active if track is not None or g.track_id is None
    }
    if selected:
        quotas["graduation"] = (curriculum.graduation_credits, path_codes.intersection(rows))
    return _Scope(rows, mandatory, quotas, curriculum.total_credits)


def _credits(scope: _Scope, codes: Iterable[str], *, counted: bool = True) -> int:
    return sum(
        scope.rows[c].credits for c in codes
        if c in scope.rows and (scope.rows[c].counted or not counted)
    )


def _route_scope(curriculum: Curriculum, track: str | None, path: str | None) -> _Scope:
    if (curriculum.track_ids and track is None) or (curriculum.paths and path is None):
        raise ValueError("A full route requires a track and graduation path where applicable")
    return _scope(curriculum, track, path)


def _unmet(scope: _Scope, done: frozenset[str] | set[str]) -> dict[str, Any]:
    gaps = {
        gid: required - _credits(scope, members & done)
        for gid, (required, members) in scope.quotas.items()
    }
    return {
        "courses": sorted(scope.mandatory - done),
        "groups": {gid: gap for gid, gap in gaps.items() if gap > 0},
        "total_credits": max(0, scope.total - _credits(scope, done)),
    }


def _ready(row: CourseRow, done: set[str] | frozenset[str]) -> bool:
    return row.prerequisites is not None and all(
        not done.isdisjoint(options) for options in row.prerequisites
    )


def _reachable(
    scope: _Scope, allowed: frozenset[str] | set[str], done: frozenset[str] | set[str]
) -> set[str]:
    seen = set(done)
    while ready := {c for c in allowed - seen if _ready(scope.rows[c], seen)}:
        seen.update(ready)
    return seen


def _minimum_courses(
    scope: _Scope, done: frozenset[str] = frozenset(), *, examples: int = 1,
) -> tuple[int | None, list[frozenset[str]]]:
    """Exact branch and bound on workload credits, with prerequisite closure."""
    available = _reachable(scope, scope.rows.keys(), done) - done
    if any(_unmet(scope, available | done).values()):
        return None, []
    # Disjoint group gaps add, while overlapping gaps can only give a maximum.
    ordered_groups = sorted(scope.quotas.values(), key=lambda q: len(q[1]))
    disjoint = set()
    additive = []
    for required, members in ordered_groups:
        if disjoint.isdisjoint(members):
            additive.append(members)
            disjoint.update(members)

    @lru_cache(maxsize=4096)
    def gap_cost(gap: int, choices: frozenset[str]) -> int:
        attainable = 1
        for code in choices:
            attainable |= attainable << scope.rows[code].credits
        above = attainable >> gap
        return gap + (above & -above).bit_length() - 1

    def lower_bound(chosen: frozenset[str]) -> int:
        completed = done | chosen
        increments = {}
        for required, members in ordered_groups:
            gap = required - _credits(scope, members & completed)
            increments[members] = max(
                increments.get(members, 0),
                gap_cost(gap, frozenset(members & available - chosen)) if gap > 0 else 0,
            )
        return _credits(scope, chosen, counted=False) + max(
            scope.total - _credits(scope, completed),
            sum(increments[members] for members in additive),
            max(increments.values(), default=0),
        )

    start = scope.mandatory - done
    bound = lower_bound(start)
    best = _credits(scope, available, counted=False) + 1
    solutions: list[frozenset[str]] = []
    seen: set[frozenset[str]] = set()

    def visit(chosen: frozenset[str]) -> None:
        nonlocal best
        if chosen in seen or (best == bound and len(solutions) >= examples):
            return
        seen.add(chosen)
        estimate = lower_bound(chosen)
        if estimate > best or estimate == best and len(solutions) >= examples:
            return

        completed = chosen | done
        needs = [
            available.intersection(clause) for code in sorted(chosen)
            for clause in scope.rows[code].prerequisites or ()
            if completed.isdisjoint(clause)
        ]
        needs.extend(
            members & available - chosen for required, members in ordered_groups
            if _credits(scope, members & completed) < required
        )
        if needs:
            options = min(needs, key=lambda choices: (len(choices), tuple(sorted(choices))))
        elif _credits(scope, completed) < scope.total:
            options = {code for code in available - chosen if scope.rows[code].counted}
        else:
            reached = _reachable(scope, chosen, done)
            if completed <= reached:
                cost = _credits(scope, chosen, counted=False)
                if cost < best:
                    best, solutions[:] = cost, []
                if len(solutions) < examples:
                    solutions.append(chosen)
                return
            # The chosen alternatives close a cycle. A valid superset must break it.
            options = {
                req for code in chosen - reached for clause in scope.rows[code].prerequisites or ()
                if reached.isdisjoint(clause) for req in clause if req in available - chosen
            }
        for code in sorted(options, key=lambda c: (scope.rows[c].credits, c)):
            visit(chosen | {code})

    visit(start)
    return (best, solutions) if solutions else (None, [])


def _earliest(
    scope: _Scope, allowed: set[str] | frozenset[str], done: set[str] | frozenset[str],
) -> dict[str, int]:
    terms = dict.fromkeys(done, 0)
    pending = allowed - done
    term = 1
    while ready := {c for c in pending if _ready(scope.rows[c], terms.keys())}:
        terms.update(dict.fromkeys(ready, term))
        pending -= ready
        term += 1
    return terms


def _schedule(
    scope: _Scope, chosen: frozenset[str], cap: int, rng: Random | None,
) -> list[list[str]] | None:
    # Unavoidable edges drive priority. Replay still uses the original AND/OR clauses.
    remaining = set(chosen)
    earliest = _earliest(scope, chosen, frozenset())
    depth = dict.fromkeys(chosen, 1)
    for code in sorted(chosen, key=lambda c: (-earliest[c], c)):
        for clause in scope.rows[code].prerequisites or ():
            options = chosen.intersection(clause)
            if len(options) == 1:
                req = next(iter(options))
                depth[req] = max(depth[req], depth[code] + 1)
    noise = {c: rng.uniform(0, 3) for c in sorted(chosen)} if rng else dict.fromkeys(chosen, 0)
    order = sorted(chosen, key=lambda c: (-depth[c] - noise[c], -scope.rows[c].credits, c))
    terms = []
    done: set[str] = set()
    while remaining:
        term = []
        load = 0
        while True:
            course = next((
                c for c in order if c in remaining and load + scope.rows[c].credits <= cap
                and _ready(scope.rows[c], done)
            ), None)
            if course is None:
                break
            term.append(course)
            remaining.remove(course)
            load += scope.rows[course].credits
        if not term:
            return None
        terms.append(term)
        done.update(term)
    return terms


def _replay_errors(
    scope: _Scope, schedule: Iterable[Iterable[str]], cap: int,
) -> list[str]:
    done: set[str] = set()
    errors = []
    for number, term in enumerate(schedule, 1):
        codes = list(term)
        taken = set(codes)
        if not codes or len(taken) != len(codes) or taken & done:
            errors.append(f"term {number}: empty term or duplicate course")
        unknown = taken - scope.rows.keys()
        if unknown:
            errors.append(f"term {number}: out of scope {sorted(unknown)}")
        if _credits(scope, codes, counted=False) > cap:
            errors.append(f"term {number}: credit cap exceeded")
        known = taken - unknown
        # Only earlier terms satisfy prerequisites.
        reached = done | {c for c in known if _ready(scope.rows[c], done)}
        if blocked := taken - unknown - reached:
            errors.append(f"term {number}: unsatisfied prerequisites {sorted(blocked)}")
        done.update(reached)
    if any(_unmet(scope, done).values()):
        errors.append("curriculum obligations remain")
    return errors


def _term_rows(scope: _Scope, schedule: Sequence[Sequence[str]]) -> list[dict[str, Any]]:
    return [
        {"courses": list(term), "credits": _credits(scope, term, counted=False)}
        for term in schedule
    ]


def best_known_route(
    curriculum: Curriculum, track_id: str | None, path_id: str | None, *,
    max_per_term: int, time_limit_s: float,
) -> dict[str, Any]:
    """Prove minimum workload credits on known data, then time-box schedule search."""
    if max_per_term <= 0 or time_limit_s < 0:
        raise ValueError("Expected a positive term cap and a nonnegative search time")
    scope = _route_scope(curriculum, track_id, path_id)
    minimum, choices = _minimum_courses(scope, examples=12)
    earliest = _earliest(scope, scope.rows.keys(), frozenset())
    chain = max((earliest.get(c, 0) for c in scope.mandatory), default=0)
    result = {
        "minimum_credits": minimum,
        "mandatory_chain_length": chain,
        "credit_bound": None if minimum is None else ceil(minimum / max_per_term),
        "term_lower_bound": None if minimum is None else max(
            ceil(minimum / max_per_term), chain,
        ),
        "minimum_course_sets_considered": len(choices),
        "terms": None,
        "terms_proven_optimal": False,
        "schedule_status": "unreachable_obligations" if minimum is None else "not_found",
        "schedule": [],
        "scheduled_credits": None,
        "surplus_credits": None,
        "unresolved_courses": sorted(c for c, row in scope.rows.items()
                                     if row.prerequisites is None),
    }
    if minimum is None:
        result["unmet"] = _unmet(scope, set(earliest))
        return result

    # A minimum-credit set can contain a course above the term cap.
    feasible_rows = {c: row for c, row in scope.rows.items() if row.credits <= max_per_term}
    if len(feasible_rows) != len(scope.rows):
        limited = _Scope(feasible_rows, scope.mandatory, scope.quotas, scope.total)
        _, choices = _minimum_courses(limited, examples=12)
        result["minimum_course_sets_considered"] = len(choices)

    deadline = perf_counter() + time_limit_s
    rng = Random(0)
    best = None
    attempts = min(128, max(1, ceil(1000 * time_limit_s)))
    for attempt in range(attempts):
        if not choices or attempt and perf_counter() >= deadline:
            break
        chosen = choices[attempt % len(choices)]
        schedule = _schedule(scope, chosen, max_per_term,
                             rng if attempt >= len(choices) else None)
        if schedule is not None and (best is None or len(schedule) < len(best)):
            best = schedule
        if best is not None and len(best) == result["term_lower_bound"]:
            break
    if best is not None:
        errors = _replay_errors(scope, best, max_per_term)
        if errors:
            raise AssertionError(errors)
        earned = _credits(scope, (c for term in best for c in term))
        optimal = len(best) == result["term_lower_bound"]
        result.update(terms=len(best), terms_proven_optimal=optimal,
                      schedule_status="proven_optimal" if optimal else "best_found",
                      schedule=_term_rows(scope, best), surplus_credits=earned - scope.total,
                      scheduled_credits=sum(_credits(scope, term, counted=False) for term in best))
    return result


def _blocking_courses(
    curriculum: Curriculum, scope: _Scope, done: set[str], cap: int,
) -> set[str]:
    pool = {
        c for c, row in scope.rows.items() if row.counted and row.credits <= cap
        and (not (groups := [
            group for gid, group in scope.quotas.items() if gid != "graduation" and c in group[1]
        ])
             or any(_credits(scope, members & done) < quota for quota, members in groups))
    }
    reachable = _reachable(scope, pool, done)
    unmet = _unmet(scope, reachable)
    pending = set(unmet["courses"])
    for gid in unmet["groups"]:
        pending.update(scope.quotas[gid][1] - reachable)
    if not pending and unmet["total_credits"]:
        pending.update(c for c in scope.rows.keys() - reachable if scope.rows[c].counted)
    roots = set()
    seen = set()
    curriculum_codes = curriculum.by_code.keys()
    while pending:
        code = pending.pop()
        if code in seen:
            continue
        seen.add(code)
        row = scope.rows.get(code)
        if row is None or row.prerequisites is None:
            roots.add(code)
        else:
            missing = [curriculum_codes & clause for clause in row.prerequisites
                       if reachable.isdisjoint(clause)]
            if (not missing and code not in pool) or any(not clause for clause in missing):
                roots.add(code)
            else:
                pending.update(req for clause in missing for req in clause)
    return roots or seen


def simulate(
    catalog: Catalog, curriculum: Curriculum, track_id: str | None, path_id: str | None, *,
    target: int = 20, tolerance: int = 2, variant: str = "balanced",
    max_terms: int = 14,
) -> dict[str, Any]:
    """Follow one product variant from an empty transcript."""
    scope = _route_scope(curriculum, track_id, path_id)
    if target <= 0 or max_terms < 0:
        raise ValueError("Expected a positive credit target and a nonnegative term limit")
    weights = {variant: VARIANT_WEIGHT_PRESETS[variant]}
    done: set[str] = set()
    terms = []
    alerts = []
    unmet = _unmet(scope, done)
    stop = "complete"
    for i in range(max_terms):
        if not any(unmet.values()):
            break
        minimum, _ = _minimum_courses(scope, frozenset(done))
        remaining = minimum if minimum is not None else max(
            unmet["total_credits"], _credits(scope, unmet["courses"]), *unmet["groups"].values(),
        )
        case = StudentCase(
            f"simulation-{i + 1}", catalog.program.program_id, track_id, path_id,
            passed=frozenset(done), target_credits=target, credit_tolerance=tolerance,
            remaining_terms=max(1, ceil(remaining / target)),
        )
        request = to_request(case, include_narrative=False)
        response = service.recommend_variants(catalog, request, weights)[variant]
        alerts = [alert.model_dump(mode="json") for alert in response.prerequisite_alerts]
        codes = [course.code for course in response.recommendations]
        candidates = set(codes) & scope.rows.keys() - done
        taken = {c for c in candidates if _ready(scope.rows[c], done)}
        if codes:
            terms.append({
                "courses": codes, "credits": response.selected_credits,
                "remaining_terms": case.remaining_terms, "uncredited_courses": sorted(
                    set(codes) - taken
                ),
            })
        if not taken:
            stop = "no_progress"
            break
        done.update(taken)
        unmet = _unmet(scope, done)

    stuck = any(unmet.values())
    if stuck and stop == "complete":
        stop = "term_limit"
    roots = _blocking_courses(curriculum, scope, done, target + tolerance) if stuck else set()
    named = roots & {alert["root_code"] for alert in alerts}
    earned = _credits(scope, done)
    return {
        "variant": variant, "schedule": terms,
        "terms_used": len(terms), "earned_credits": earned,
        "surplus_credits": None if stuck else earned - scope.total,
        "stuck": stuck, "stop_reason": stop, "unmet": unmet,
        "blocking_courses": sorted(roots), "named_blocking_courses": sorted(named),
        "product_named_blocker": bool(named) if stuck else None, "prerequisite_alerts": alerts,
    }


def _max_coverage(effects: Iterable[frozenset[str]], size: int) -> int:
    maximal: list[frozenset[str]] = []
    for effect in sorted(set(effects), key=lambda e: (-len(e), sorted(e))):
        if effect and not any(effect <= other for other in maximal):
            maximal.append(effect)
    size = min(size, len(maximal))
    total = len(frozenset().union(*maximal))
    best = 0
    for subset in combinations(maximal, size):
        best = max(best, len(frozenset().union(*subset)))
        if best == total:
            break
    return best


def urgency(
    curriculum: Curriculum, case: StudentCase, plan: Plan, horizon_terms: int,
) -> dict[str, Any]:
    if horizon_terms < 1:
        raise ValueError("Expected at least one remaining term")
    scope = _scope(curriculum, case.track_id, case.path_id)
    done = case.passed | case.in_progress
    remaining = scope.rows.keys() - done
    reachable = _reachable(scope, remaining, done) - done
    required = scope.mandatory & reachable
    earliest = _earliest(scope, reachable, done)
    forced = {
        c: reachable - {c} - _reachable(scope, reachable - {c}, done) for c in reachable
    }
    # An elective that is the only way to a required course cannot be put off either.
    required = required | {c for c in reachable if forced[c] & required}
    takeable = sorted(c for c in required - case.excluded if _ready(scope.rows[c], done))
    chain = {}
    for c in sorted(reachable, key=lambda c: (-earliest[c], c)):
        chain[c] = int(c in required) + max((chain[d] for d in forced[c]), default=0)
    downstream = {c: frozenset(forced[c] & required) for c in takeable}
    must = [c for c in takeable if chain[c] >= horizon_terms]
    selected = set(plan.codes)
    captured = len(frozenset().union(*(downstream[c] for c in takeable if c in selected)))
    best = _max_coverage(downstream.values(), len(selected))
    return {
        "horizon_terms": horizon_terms,
        "takeable_mandatory": {
            c: {
                "chain_length": chain[c],
                "direct_unlocks": sum(
                    not _ready(scope.rows[d], done) and _ready(scope.rows[d], done | {c})
                    for d in required - {c}
                ),
                "downstream_mandatory": len(downstream[c]),
            } for c in takeable
        },
        "must_take_now": must,
        "missed_must_take_now": sorted(set(must) - selected),
        "downstream_captured": captured,
        "downstream_best_possible": best,
        "downstream_capture_share": captured / best if best else None,
    }


# Vietnamese and English aliases recognize compound goals without using the product parser.
_GOALS = (
    ("trí tuệ nhân tạo|artificial intelligence|ai", "artificial_intelligence", "ai_engineer"),
    ("học máy|machine learning|ml", "machine_learning deep_learning", "ai_engineer"),
    ("thị giác máy tính|computer vision|cv", "computer_vision image_processing",
     "computer_vision_engineer"),
    ("xử lý ngôn ngữ tự nhiên|natural language processing|nlp", "natural_language_processing", ""),
    ("khoa học dữ liệu|data science|phân tích dữ liệu|data analysis|data modeling",
     "data_science statistics databases", "data_scientist data_analyst"),
    ("dữ liệu lớn|big data|cơ sở dữ liệu|databases", "big_data databases", ""),
    ("công nghệ phần mềm|kỹ thuật phần mềm|software engineering|lập trình|programming",
     "software_engineering programming data_structures_and_algorithms", "software_engineer"),
    ("phát triển web|web development", "web_development software_engineering", "software_engineer"),
    ("an toàn thông tin|an ninh mạng|cybersecurity|security",
     "cybersecurity computer_networks operating_systems", "security_engineer"),
    ("xác suất|thống kê|probability|statistics", "probability statistics", ""),
    ("tối ưu|optimization|tính toán khoa học|scientific computing|toán ứng dụng",
     "optimization numerical_analysis mathematical_modeling", "applied_mathematician"),
    ("giải tích|đại số|calculus|algebra|mathematical analysis",
     "calculus algebra differential_equations", ""),
)


def _goal_weights(catalog: Catalog, goal: str) -> dict[str, float] | None:
    text = " ".join(re.findall(r"\w+", fold(goal)))
    topics: set[str] = set()
    careers: set[str] = set()
    for aliases, topic_ids, career_ids in _GOALS:
        if any(f" {fold(alias)} " in f" {text} " for alias in aliases.split("|")):
            topics.update(topic_ids.split())
            careers.update(career_ids.split())
    if not topics:
        return None
    weights = {}
    for c in catalog.courses:
        topic_fit = len(topics.intersection(c.topics or ())) / len(topics)
        career_fit = (
            len(careers.intersection(c.career_paths or ())) / len(careers) if careers else 0
        )
        weights[c.code] = (topic_fit + career_fit) / 2 if careers else topic_fit
    return weights


def _fit(codes: Iterable[str], weights: dict[str, float], credits: dict[str, int]) -> float:
    codes = sorted(codes)
    total = sum(credits.get(c, 0) for c in codes)
    return sum(weights.get(c, 0) * credits.get(c, 0) for c in codes) / total if total else 0.0


@dataclass(frozen=True)
class _Baseline:
    candidates: list[str]
    scope: _Scope
    done: frozenset[str]
    pins: frozenset[str]
    earned: dict[str, int]
    memberships: dict[str, tuple[str, ...]]
    credits: dict[str, int]
    slots: int
    upper: int


def _baseline(
    catalog: Catalog, curriculum: Curriculum, case: StudentCase, recommended: list[str],
) -> _Baseline:
    scope = _scope(curriculum, case.track_id, case.path_id)
    request = to_request(case)
    intent = resolve_study_intent(
        case.goal, catalog, max_credits=request.max_credits, max_courses=request.limit,
    )
    done = case.passed | case.in_progress
    excluded = case.excluded | (set(intent.excluded_course_codes) - case.pinned)
    by_code = {c.code: c for c in catalog.courses}
    earned = {g: _credits(scope, done & members) for g, (_, members) in scope.quotas.items()}
    memberships = {
        c: tuple(
            g for g, (_, members) in scope.quotas.items() if g != "graduation" and c in members
        ) for c in scope.rows
    }
    upper = min(30, intent.max_credits + (
        0 if intent.diagnostics.field_sources.get("target_credits") == "text_rule"
        else request.credit_tolerance
    ))
    candidates: list[str] = []
    for c, row in scope.rows.items():
        course = by_code.get(c)
        improvement = c in case.passed & case.improvement and row.kind != "graduation"
        if (not course or not row.counted or c in excluded or c in case.in_progress
                or c in done and not improvement or row.credits > upper):
            continue
        if (catalog.program.catalog_status != "verified" or course.source_status != "verified"
                or not improvement and course.prerequisite_status != "verified"):
            continue
        p = intent.preference
        if p.course_type_mode == "only" and p.course_type and p.course_type != row.kind:
            continue
        if not improvement and memberships[c] and all(
            earned[g] >= scope.quotas[g][0] for g in memberships[c]
        ):
            continue
        if improvement or _ready(row, done):
            candidates.append(c)
    # Match retained pins when a request contains conflicting or infeasible pins.
    pins = (case.pinned | set(intent.requested_course_codes)) & set(recommended)
    return _Baseline(
        candidates, scope, done, frozenset(pins), earned, memberships,
        {c: scope.rows[c].credits for c in candidates}, intent.max_courses, upper,
    )


def _bundle(baseline: _Baseline, order: list[str], target: int) -> tuple[str, ...] | None:
    suffix = [[1] * (baseline.slots + 1) for _ in range(len(order) + 1)]
    mask = (1 << (target + 1)) - 1
    for i in range(len(order) - 1, -1, -1):
        credit = baseline.credits[order[i]]
        for slots in range(1, baseline.slots + 1):
            suffix[i][slots] = (suffix[i + 1][slots] | (suffix[i + 1][slots - 1] << credit)) & mask
    if not baseline.pins <= set(order):
        return None
    chosen: set[str] = set()
    earned = baseline.earned.copy()
    exclusive: dict[str, tuple[int, int]] = {}

    # Candidates are already eligible, so ordering only matters for elective quotas.
    def legal_order(pending: frozenset[str], failed: set[frozenset[str]]) -> bool:
        if not pending:
            return True
        if pending in failed:
            return False
        for c in sorted(pending):
            groups = () if c in baseline.done else baseline.memberships[c]
            if groups and all(earned[g] >= baseline.scope.quotas[g][0] for g in groups):
                continue
            for g in groups:
                earned[g] += baseline.scope.rows[c].credits
            valid = legal_order(pending - {c}, failed)
            for g in groups:
                earned[g] -= baseline.scope.rows[c].credits
            if valid:
                return True
        failed.add(pending)
        return False

    def visit(i: int, need: int) -> tuple[str, ...] | None:
        if not (suffix[i][baseline.slots - len(chosen)] >> need) & 1:
            return None
        if need == 0:
            if baseline.pins <= chosen and legal_order(frozenset(chosen), set()):
                return tuple(sorted(chosen))
            return None
        if i == len(order) or len(chosen) == baseline.slots:
            return None
        c = order[i]
        credit = baseline.credits[c]
        groups = baseline.memberships[c] if c not in baseline.done else ()
        group = groups[0] if len(groups) == 1 else None
        previous = exclusive.get(group, (0, 0)) if group else (0, 0)
        total = previous[0] + baseline.scope.rows[c].credits
        peak = max(previous[1], baseline.scope.rows[c].credits)
        # The last exclusively assigned course must start before its quota is full.
        room = group is None or total - peak < baseline.scope.quotas[group][0] - earned[group]
        if credit <= need and room:
            chosen.add(c)
            if group:
                exclusive[group] = total, peak
            result = visit(i + 1, need - credit)
            if result is not None:
                return result
            if group:
                exclusive[group] = previous
            chosen.remove(c)
        return None if c in baseline.pins else visit(i + 1, need)

    return visit(0, target)


def _balanced(catalog: Catalog, case: StudentCase) -> RecommendationResponse:
    return service.recommend_variants(
        catalog, to_request(case, include_narrative=False),
        {"balanced": VARIANT_WEIGHT_PRESETS["balanced"]},
    )["balanced"]


def _result(left: float, right: float) -> str:
    delta = round(left - right, 12)
    return "win" if delta > 0 else "loss" if delta < 0 else "tie"


def preference_comparison(
    catalog: Catalog, curriculum: Curriculum, cases: Iterable[StudentCase], *,
    samples: int, seed: int,
) -> dict[str, Any]:
    """Compare credit-matched balanced bundles with independent metadata scoring."""
    if samples < 1:
        raise ValueError("Expected at least one random sample")
    rng = Random(seed)
    courses = {c.code: c for c in catalog.courses}
    credits = {row.code: row.credits for row in curriculum.courses}
    records: list[dict[str, Any]] = []
    skipped: dict[str, str] = {}
    for case in cases:
        if not case.goal.strip():
            continue
        weights = _goal_weights(catalog, case.goal)
        if weights is None:
            skipped[case.case_id] = "unmapped_goal"
            continue
        response = _balanced(catalog, case)
        recommended = [item.code for item in response.recommendations]
        if not recommended:
            skipped[case.case_id] = "empty_recommendation"
            continue
        if set(recommended) - credits.keys():
            skipped[case.case_id] = "recommendation_outside_curriculum"
            continue
        baseline = _baseline(catalog, curriculum, case, recommended)
        greedy_order = sorted(
            baseline.candidates, key=lambda c: (c not in baseline.pins, -weights[c], c),
        )
        target = sum(credits[c] for c in recommended)
        greedy = None
        for matched in sorted(range(1, baseline.upper + 1), key=lambda n: (abs(n - target), n)):
            greedy = _bundle(baseline, greedy_order, matched)
            if greedy is not None:
                break
        if greedy is None:
            skipped[case.case_id] = "no_valid_baseline"
            continue

        random_sets = []
        for _ in range(samples):
            order = baseline.candidates.copy()
            rng.shuffle(order)
            sampled = _bundle(baseline, order, matched)
            if sampled is None:
                raise AssertionError("Bundle feasibility changed with traversal order")
            random_sets.append(sampled)

        product_weights = {
            c: pref_fit_score(courses[c], response.preference, response.ranking_weights)
            for c in set(recommended).union(greedy, *random_sets)
        }
        score = _fit(recommended, weights, credits)
        random_scores = [_fit(bundle, weights, credits) for bundle in random_sets]
        greedy_score = _fit(greedy, weights, credits)
        comparisons = [_result(score, other) for other in random_scores]
        records.append({
            "case_id": case.case_id, "program_id": case.program_id,
            "product_reported_credits": response.selected_credits,
            "recommended_credits": target, "baseline_credits": matched,
            "credit_mismatch": matched - target,
            "recommended_score": score, "greedy_score": greedy_score,
            "random_mean": mean(random_scores),
            "random_percentile": (
                comparisons.count("win") + 0.5 * comparisons.count("tie")
            ) / samples,
            "versus_random_mean": _result(score, mean(random_scores)),
            "versus_greedy": _result(score, greedy_score),
            "distinct_random_sets": len(set(random_sets)),
            "product_pref_fit": {
                "recommended": _fit(recommended, product_weights, credits),
                "greedy": _fit(greedy, product_weights, credits),
                "random_mean": mean(_fit(bundle, product_weights, credits)
                                    for bundle in random_sets),
            },
        })
    by_program: dict[str, Any] = {}
    for program in sorted({record["program_id"] for record in records}):
        rows = [record for record in records if record["program_id"] == program]
        by_program[program] = {
            "cases": len(rows), "credit_mismatches": sum(r["credit_mismatch"] != 0 for r in rows),
            "mean_random_percentile": mean(r["random_percentile"] for r in rows),
            **{
                field: {outcome: sum(r[field] == outcome for r in rows)
                        for outcome in ("win", "tie", "loss")}
                for field in ("versus_random_mean", "versus_greedy")
            },
        }
    return {"by_program": by_program, "cases": records, "skipped": skipped, "samples": samples}


def preference_response(catalog: Catalog, cases: Iterable[StudentCase]) -> dict[str, Any]:
    """Compare supplied goals or two fixed prompts for an unpaired transcript."""
    groups = defaultdict(dict)
    credits = {c.code: c.credits for c in catalog.courses}
    for case in cases:
        key = (
            case.program_id, case.track_id, case.path_id, case.passed, case.in_progress,
            case.failed, case.improvement, case.pinned, case.excluded, case.target_credits,
            case.credit_tolerance,
            case.max_courses, case.remaining_terms, case.is_final_term,
        )
        groups[key].setdefault(case.goal.strip(), case)
    pairs = []
    generated_pairs = 0
    for goals in groups.values():
        if len(goals) < 2:
            case = next(iter(goals.values()))
            goals = {
                goal: replace(case, goal=goal, case_id=f"{case.case_id}/goal-{i}")
                for i, goal in enumerate(("Học máy", "Giải tích và đại số"), 1)
            }
            generated_pairs += 1
        bundles = {
            goal: frozenset(c.code for c in _balanced(catalog, case).recommendations)
            for goal, case in goals.items()
        }
        weights = {goal: _goal_weights(catalog, goal) for goal in goals}
        for old, new in combinations(sorted(goals), 2):
            for source, target in ((old, new), (new, old)):
                goal_weights = weights[target]
                score_before = (
                    _fit(bundles[source], goal_weights, credits) if goal_weights else None
                )
                score_after = (
                    _fit(bundles[target], goal_weights, credits) if goal_weights else None
                )
                direction = (
                    _result(score_after, score_before)
                    if score_after is not None and score_before is not None else None
                )
                pairs.append({
                    "from_case": goals[source].case_id, "to_case": goals[target].case_id,
                    "from_goal": source, "to_goal": target,
                    "changed": bundles[source] != bundles[target],
                    "toward_new_goal": direction,
                    "score_before": score_before, "score_after": score_after,
                })
    changed = sum(pair["changed"] for pair in pairs)
    scored_changes = sum(pair["changed"] and pair["toward_new_goal"] is not None for pair in pairs)
    toward = sum(pair["toward_new_goal"] == "win" for pair in pairs)
    return {
        "comparisons": len(pairs), "changed": changed, "toward_new_goal": toward,
        "change_rate": changed / len(pairs) if pairs else None,
        "scored_changes": scored_changes,
        "toward_new_goal_rate_among_changes": toward / scored_changes if scored_changes else None,
        "generated_prompt_pairs": generated_pairs, "pairs": pairs,
    }


def variant_difference(plans: Iterable[Plan]) -> dict[str, Any]:
    sets = [(plan.variant, frozenset(plan.codes)) for plan in plans]
    return {
        "distinct_sets": len({codes for _, codes in sets}),
        "pairwise_jaccard_distance": [
            {"variants": [a, b], "distance": 1 - len(x & y) / len(x | y) if x | y else 0.0}
            for (a, x), (b, y) in combinations(sets, 2)
        ],
    }


def _instrument_selector(original: Any, limit: int, hit: list[bool]) -> Any:
    source = getsource(original)
    expected = "    max_nodes = 35000\n"
    exit_point = "    dfs(0, 0, 0.0, 0, 0)\n"
    if any(source.count(line) != 1 for line in (
        expected, exit_point, "        if nodes > max_nodes:\n",
    )):
        raise AssertionError("Product selector instrumentation points have changed")
    source = source.replace(expected, f"    max_nodes = {limit}\n")
    source = source.replace(exit_point, exit_point + "    _record_limit(nodes > max_nodes)\n")
    namespace = dict(original.__globals__, _record_limit=hit.append)
    exec(compile(source, original.__code__.co_filename, "exec"), namespace)
    return namespace[original.__name__]


def _objective(
    selected: list[Any], utilities: dict[str, float], params: dict[str, Any],
) -> tuple:
    credits = sum(item.course.credits for item in selected)
    util = sum(utilities[item.course.code] + 0.05 for item in selected)
    delta = abs(credits - params["target_credits"])
    if params["lower_credits"] <= credits <= params["upper_credits"]:
        return (1, round(util - 0.08 * delta, 6), -delta,
                int(credits <= params["target_credits"]), round(util, 6))
    return (0, -delta, round(util, 6), credits, 0)


def performance(catalogs: dict[str, Catalog], cases: Iterable[StudentCase]) -> dict[str, Any]:
    original = service._select_optimal_bundle
    hits: list[bool] = []
    extended_hits: list[bool] = []
    instrumented = _instrument_selector(original, 35_000, hits)
    extended = _instrument_selector(original, 350_000, extended_hits)
    hit_inputs = []
    timings: list[float] = []
    records = []
    warmed = set()
    comparisons = []
    selector_calls = 0
    variants = tuple(VARIANT_WEIGHT_PRESETS)

    def measured(candidates: list[Any], utilities: dict[str, float], **params: Any) -> list[Any]:
        nonlocal selector_calls
        hits.clear()
        selector_calls += 1
        result = instrumented(candidates, utilities, **params)
        if any(hits):
            hit_inputs.append((candidates, utilities, params, list(result), selector_calls))
        return result

    for case in cases:
        catalog = catalogs[case.program_id]
        request = to_request(case, include_narrative=False)
        if case.program_id not in warmed:
            service.recommend_variants(catalog, request, VARIANT_WEIGHT_PRESETS)
            warmed.add(case.program_id)
        hit_inputs.clear()
        first_call = selector_calls + 1
        with patch.object(service, "_select_optimal_bundle", measured):
            start = perf_counter()
            service.recommend_variants(catalog, request, VARIANT_WEIGHT_PRESETS)
            latency = (perf_counter() - start) * 1000
        timings.append(latency)
        records.append({"case_id": case.case_id, "program_id": case.program_id,
                        "latency_ms": latency, "node_limit_hit": bool(hit_inputs)})
        for candidates, utilities, params, selected, call in hit_inputs:
            extended_hits.clear()
            alternative = extended(candidates, utilities, **params)
            before = sorted(item.course.code for item in selected)
            after = sorted(item.course.code for item in alternative)
            old_objective = _objective(selected, utilities, params)
            new_objective = _objective(alternative, utilities, params)
            comparisons.append({
                "case_id": case.case_id, "program_id": case.program_id, "selector_call": call,
                "variant": variants[call - first_call],
                "selection_changed": before != after, "objective_changed": (
                    old_objective != new_objective
                ),
                "selected_codes": before, "extended_limit_codes": after,
                "objective": list(old_objective), "extended_limit_objective": list(new_objective),
                "extended_limit_hit": any(extended_hits),
            })
    timings.sort()
    count = len(timings)
    hit_count = sum(record["node_limit_hit"] for record in records)
    return {
        "llm_measured": False, "cases": records, "case_count": count,
        "p50_ms": timings[ceil(count * 0.50) - 1] if count else None,
        "p95_ms": timings[ceil(count * 0.95) - 1] if count else None,
        "max_ms": timings[-1] if count else None,
        "node_limit_cases": hit_count, "node_limit_rate": hit_count / count if count else None,
        "selector_calls": selector_calls, "node_limit_selector_calls": len(comparisons),
        "node_limit_selector_rate": len(comparisons) / selector_calls if selector_calls else None,
        "extended_limit_selection_changes": sum(c["selection_changed"] for c in comparisons),
        "extended_limit_objective_changes": sum(c["objective_changed"] for c in comparisons),
        "extended_limit_comparisons": comparisons,
    }
