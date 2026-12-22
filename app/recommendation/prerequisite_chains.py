"""Explain prerequisite barriers that can persist beyond the current term."""

from collections import defaultdict
from dataclasses import dataclass

from app.models import (
    Catalog,
    Course,
    PrerequisiteAlert,
    PrerequisiteAlertCourse,
    PrerequisiteAlertReason,
)
from app.progress import counts_toward_total
from app.rules import _prepare_selection_context, evaluate_eligibility

_HARD_REASONS: dict[str, PrerequisiteAlertReason] = {
    "prerequisite_unknown": "prerequisite_unknown",
    "source_conflict": "prerequisite_conflict",
    "prerequisite_unverified": "prerequisite_unverified",
    "course_source_unverified": "course_source_unverified",
    "track_mismatch": "track_or_path_mismatch",
    "graduation_path_mismatch": "track_or_path_mismatch",
}


@dataclass
class _Reachability:
    reachable: set[str]
    with_extra: set[str]
    reasons: dict[str, set[PrerequisiteAlertReason]]
    out_of_scope: set[str]
    full_groups: set[str]


def _reachable_courses(
    courses: dict[str, Course], passed: set[str], excluded: set[str]
) -> set[str]:
    reachable = set(passed)
    pending = courses.keys() - passed - excluded
    # The least fixed point allows an OR clause to escape a cycle via another course.
    while unlocked := {
        code
        for code in pending
        if all(reachable.intersection(clause) for clause in courses[code].prerequisites)
    }:
        reachable.update(unlocked)
        pending.difference_update(unlocked)
    return reachable


def _reachability(
    catalog: Catalog,
    courses: dict[str, Course],
    passed: set[str],
    track_id: str | None,
    path_id: str | None,
) -> _Reachability:
    eligibility = evaluate_eligibility(
        catalog,
        passed,
        selected_track_id=track_id,
        selected_graduation_path_id=path_id,
    )
    reasons: dict[str, set[PrerequisiteAlertReason]] = {}
    out_of_scope: set[str] = set()
    full_groups: set[str] = set()
    for course in eligibility.blocked_courses:
        kinds = {reason.kind for reason in course.reasons}
        local = {_HARD_REASONS[kind] for kind in kinds if kind in _HARD_REASONS}
        if "track_or_path_mismatch" in local:
            out_of_scope.add(course.code)
        if [] in courses[course.code].prerequisites:
            local.add("prerequisite_unknown")
        if local:
            reasons[course.code] = local
        if "choice_group_full" in kinds:
            full_groups.add(course.code)

    with_extra = _reachable_courses(courses, passed, set(reasons))
    reachable = _reachable_courses(courses, passed, set(reasons) | full_groups)
    return _Reachability(reachable, with_extra, reasons, out_of_scope, full_groups)


def _failed_dependencies(
    courses: dict[str, Course],
    reachable: set[str],
    reasons: dict[str, set[PrerequisiteAlertReason]],
) -> dict[str, set[str]]:
    return {
        code: {
            alt
            for clause in courses[code].prerequisites
            if not reachable.intersection(clause)
            for alt in clause
        }
        for code in courses.keys() - reachable - reasons.keys()
    }


def _shortest_chains(target: str, dependencies: dict[str, set[str]]) -> dict[str, tuple[str, ...]]:
    chains = {target: (target,)}
    pending = [target]
    for code in pending:
        for prerequisite in dependencies.get(code, ()):
            chain = (prerequisite, *chains[code])
            best = chains.get(prerequisite)
            if best is None:
                pending.append(prerequisite)
            if best is None or (len(chain), chain) < (len(best), best):
                chains[prerequisite] = chain
    return chains


def _cycle_roots(dependencies: dict[str, set[str]]) -> set[str]:
    dependents: dict[str, set[str]] = defaultdict(set)
    for code, prerequisites in dependencies.items():
        for prerequisite in prerequisites:
            dependents[prerequisite].add(code)
    roots: set[str] = set()
    covered: set[str] = set()
    # Use the lowest code in each cycle component as its stable alert root.
    for code in sorted(dependencies):
        if code in covered:
            continue
        ancestors = _shortest_chains(code, dependencies).keys()
        if ancestors & dependents[code]:
            covered.update(ancestors & _shortest_chains(code, dependents).keys())
            roots.add(code)
    return roots


def analyze_prerequisite_chains(
    catalog: Catalog,
    passed_codes: set[str],
    selected_track_id: str | None = None,
    selected_graduation_path_id: str | None = None,
) -> list[PrerequisiteAlert]:
    """Trace permanent and choice-group barriers to outstanding curriculum targets."""
    _, _, _, _, paths, selected_path, path_codes, _ = _prepare_selection_context(
        catalog,
        selected_track_id,
        selected_graduation_path_id,
    )
    courses = {course.code: course for course in catalog.courses}
    passed = {
        code for code in passed_codes & courses.keys() if courses[code].source_status == "verified"
    }
    status = _reachability(catalog, courses, passed, selected_track_id, selected_graduation_path_id)
    graduation_credits = catalog.program.graduation_selection.required_credits

    def path_reachable(codes: set[str], reachable: set[str]) -> bool:
        return (
            sum(
                courses[code].credits
                for code in codes & reachable
                if counts_toward_total(catalog, courses[code])
            )
            >= graduation_credits
        )

    graduation_targets = (
        path_codes - status.reachable
        if selected_path
        and not path_reachable(
            path_codes,
            status.reachable,
        )
        else set()
    )
    required_targets = {
        code
        for code, course in courses.items()
        if course.requirement_type == "required"
        and code not in status.reachable
        and code not in status.out_of_scope
    }
    targets = required_targets | graduation_targets
    if not targets:
        return []

    dependencies = _failed_dependencies(courses, status.reachable, status.reasons)
    cycle_roots = _cycle_roots(_failed_dependencies(courses, status.with_extra, status.reasons))
    root_reasons = status.reasons
    for code in cycle_roots:
        root_reasons[code] = {"dependency_cycle"}
    for code in status.full_groups & status.with_extra - status.reachable:
        root_reasons[code] = {"choice_group_full"}

    affected: dict[tuple[str, PrerequisiteAlertReason], list[PrerequisiteAlertCourse]] = (
        defaultdict(list)
    )
    chains: dict[tuple[str, PrerequisiteAlertReason], tuple[str, ...]] = {}
    for code in sorted(targets):
        course = courses.get(code)
        target = PrerequisiteAlertCourse(
            code=code,
            name=course.name if course else code,
            name_en=course.name_en if course else None,
            requirement="graduation" if code in graduation_targets else "required",
        )
        for root, chain in _shortest_chains(code, dependencies).items():
            reasons = (
                root_reasons.get(root, set())
                if root in courses
                else {"prerequisite_not_in_catalog"}
            )
            for reason in reasons:
                if reason == "choice_group_full" and code not in status.with_extra:
                    continue
                key = (root, reason)
                affected[key].append(target)
                best = chains.get(key)
                if best is None or (len(chain), chain) < (len(best), best):
                    chains[key] = chain

    alternative_ids = []
    if any(target.requirement == "graduation" for group in affected.values() for target in group):
        for path_id, path in sorted(paths.items()):
            if path_id == selected_graduation_path_id or (
                selected_track_id
                and path.allowed_track_ids
                and selected_track_id not in path.allowed_track_ids
            ):
                continue
            other = _reachability(catalog, courses, passed, selected_track_id, path_id)
            if path_reachable(set(path.course_codes), other.reachable):
                alternative_ids.append(path_id)

    alerts = []
    for key in sorted(affected, key=lambda item: (item[1] == "choice_group_full", *item)):
        root, reason = key
        course = courses.get(root)
        alerts.append(
            PrerequisiteAlert(
                severity="extra_course" if reason == "choice_group_full" else "blocked",
                root_code=root,
                root_name=course.name if course else root,
                root_name_en=course.name_en if course else None,
                reason=reason,
                chain=list(chains[key]),
                affected=affected[key],
                alternative_path_ids=alternative_ids
                if any(target.requirement == "graduation" for target in affected[key])
                else [],
            )
        )
    return alerts
