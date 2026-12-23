"""Best achievable goal fit of a term bundle, computed without the product's selector.

The goal-fit gate compares the product's pooled mean fit with this maximum. It is an upper bound:
it is exact when every course belongs to at most one choice group, and courses in several groups
are not limited by any quota.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class CeilingCourse:
    code: str
    credits: int
    fit: float
    groups: tuple[str, ...] = ()  # empty for retake-for-improvement courses, which use no quota
    required: bool = False  # every bundle must contain it


def best_fit_sums(
    courses: Sequence[CeilingCourse],
    *,
    credits: int,
    max_courses: int,
    group_earned: Mapping[str, int],
    group_required: Mapping[str, int],
) -> dict[int, float]:
    """Map each course count to the largest fit sum of a legal bundle with exactly ``credits``.

    A bundle is legal when its courses can be added one by one while the course's group is still
    short of its quota. Adding in ascending credit order finds such an order whenever one exists.
    """
    bounded = sorted(group_required)
    index = {gid: i for i, gid in enumerate(bounded)}
    ordered = sorted(courses, key=lambda c: (c.credits, c.code))
    # State: (credits, count, credits used per group, capped at the quota) -> best fit sum.
    states = {(0, 0, tuple(min(group_earned.get(g, 0), group_required[g]) for g in bounded)): 0.0}
    for course in ordered:
        groups = [index[g] for g in course.groups if g in index]
        limited = len(groups) == 1
        following = {} if course.required else dict(states)
        for (total, count, used), fit in states.items():
            if total + course.credits > credits or count >= max_courses:
                continue
            after = used
            if limited:
                i = groups[0]
                quota = group_required[bounded[i]]
                if used[i] >= quota:
                    continue
                after = (*used[:i], min(quota, used[i] + course.credits), *used[i + 1:])
            key = (total + course.credits, count + 1, after)
            value = fit + course.fit
            if value > following.get(key, -1.0):
                following[key] = value
        states = following
    best: dict[int, float] = {}
    for (total, count, _), fit in states.items():
        if total == credits and fit > best.get(count, -1.0):
            best[count] = fit
    return best


def pooled_maximum(choices: Sequence[Mapping[int, float]]) -> float:
    """Largest sum(fit) / sum(count) when one ``count -> fit sum`` entry is taken per student.

    Students' bundles may differ in course count, so maximising each student's own mean would be
    wrong. Dinkelbach's iteration solves the pooled ratio exactly.
    """
    ratio = 0.0
    while True:
        picks = [
            max(options.items(), key=lambda item: (item[1] - ratio * item[0], -item[0]))
            for options in choices
            if options
        ]
        count = sum(n for n, _ in picks)
        if not count:
            return 0.0
        value = sum(fit for _, fit in picks) / count
        if value <= ratio + 1e-12:
            return max(ratio, value)
        ratio = value
