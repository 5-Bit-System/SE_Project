"""Estimate remaining curriculum credits from whole-course obligations."""

from collections.abc import Iterable
from dataclasses import dataclass

from app.models import Catalog, Course
from app.progress import CurriculumProgress, calculate_progress, counts_toward_total
from app.rules import _prepare_selection_context


def min_reachable(course_credits: Iterable[int], shortfall: int) -> int | None:
    """Return the smallest whole-course credit sum that covers the shortfall."""
    if shortfall <= 0:
        return 0

    reachable = {0}
    for credits in course_credits:
        reachable.update({total + credits for total in reachable})
    return min((total for total in reachable if total >= shortfall), default=None)


@dataclass(frozen=True)
class RemainingObligations:
    total_credits: int | None
    required_credits: int
    group_credits: dict[str, int]
    graduation_credits: int
    infeasible_group_ids: tuple[str, ...]


def _group_total(group_credits: dict[str, int], group_pools: dict[str, set[str]]) -> int:
    """Add the largest obligation in each connected component of overlapping pools.

    This is a lower bound when groups share courses; it never double counts one course.
    """
    pending = set(group_credits)
    total = 0
    while pending:
        group_id = pending.pop()
        component_max = group_credits[group_id]
        frontier = [group_id]
        while frontier:
            pool = group_pools[frontier.pop()]
            neighbors = {other for other in pending if pool & group_pools[other]}
            pending.difference_update(neighbors)
            frontier.extend(neighbors)
            for other in neighbors:
                component_max = max(component_max, group_credits[other])
        total += component_max
    return total


def compute_remaining_obligations(
    catalog: Catalog,
    passed_codes: set[str],
    selected_track_id: str | None = None,
    selected_graduation_path_id: str | None = None,
    *,
    progress: CurriculumProgress | None = None,
) -> RemainingObligations:
    """Estimate credit obligations using progress for the same transcript and selections."""
    if progress is None:
        progress = calculate_progress(
            catalog, passed_codes, selected_track_id, selected_graduation_path_id
        )
    (
        _,
        _,
        selected_track_groups,
        all_track_groups,
        _,
        selected_path,
        selected_path_courses,
        path_course_ids,
    ) = _prepare_selection_context(catalog, selected_track_id, selected_graduation_path_id)
    inactive_track_groups = all_track_groups - selected_track_groups

    def in_scope(course: Course) -> bool:
        track_groups = set(course.choice_group_ids) & all_track_groups
        if selected_track_id and track_groups and not (track_groups & selected_track_groups):
            return False
        return not (
            selected_path
            and course.code in path_course_ids
            and course.code not in selected_path_courses
        )

    unpassed = {
        course.code: course
        for course in catalog.courses
        if course.code not in passed_codes
        and counts_toward_total(catalog, course)
        and in_scope(course)
    }
    required = {
        code: course.credits for code, course in unpassed.items()
        if course.requirement_type == "required"
    }
    required_credits = sum(required.values())

    group_credits: dict[str, int] = {}
    group_pools: dict[str, set[str]] = {}
    infeasible_group_ids: list[str] = []
    for group in progress.choice_groups:
        shortfall = group.remaining_credits
        if group.id in inactive_track_groups or shortfall is None or shortfall <= 0:
            continue
        members = {code for code, course in unpassed.items() if group.id in course.choice_group_ids}
        shortfall -= sum(required[code] for code in members & required.keys())
        if shortfall <= 0:
            continue
        pool = members - required.keys()
        reachable = min_reachable((unpassed[code].credits for code in pool), shortfall)
        if reachable is None:
            infeasible_group_ids.append(group.id)
        group_credits[group.id] = shortfall if reachable is None else reachable
        group_pools[group.id] = pool

    graduation_credits = 0
    if selected_path and progress.graduation_path is not None:
        graduation_credits = progress.graduation_path.remaining_credits or 0
    total_credits = progress.total.remaining_credits
    if total_credits is not None:
        obligated_credits = required_credits + _group_total(group_credits, group_pools)
        total_credits = max(total_credits, obligated_credits + graduation_credits)
    return RemainingObligations(
        total_credits=total_credits,
        required_credits=required_credits,
        group_credits=group_credits,
        graduation_credits=graduation_credits,
        infeasible_group_ids=tuple(infeasible_group_ids),
    )
