"""Multi-term roadmap built by repeating the deterministic next-term recommendation.

Courses outside the credit total (physical education, defence education) are never
recommended or counted elsewhere in the app, so they are not roadmap obligations.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from app.models import Catalog, Course, RecommendationRequest
from app.progress import calculate_progress, counts_toward_total
from app.rules import _prepare_selection_context
from app.services.recommendation_service import recommend


@dataclass(frozen=True)
class RoadmapTerm:
    year: int
    semester: int
    courses: tuple[Course, ...]
    given: bool

    @property
    def credits(self) -> int:
        return sum(course.credits for course in self.courses)


@dataclass(frozen=True)
class Roadmap:
    terms: tuple[RoadmapTerm, ...]
    status: Literal["complete", "partial"]
    reason: Literal["", "no_course_fits", "term_limit", "time_limit", "unknown_total"]
    missing_courses: tuple[Course, ...]
    missing_groups: tuple[tuple[str, int], ...]
    missing_credits: int | None


def next_main_term(year: int, semester: int) -> tuple[int, int]:
    """Return the next main term, skipping the summer term."""
    return (year, 2) if semester == 1 else (year + 1, 1)


def _missing(
    catalog: Catalog, request: RecommendationRequest, passed: set[str]
) -> tuple[tuple[Course, ...], tuple[tuple[str, int], ...], int | None]:
    """List unmet obligations for the passed courses and the chosen track and path."""
    track_id = request.selected_track_id
    path_id = request.selected_graduation_path_id
    progress = calculate_progress(catalog, passed, track_id, path_id)
    (_, _, track_groups, all_track_groups, _, path, path_courses, all_path_courses) = (
        _prepare_selection_context(catalog, track_id, path_id)
    )
    path_short = bool(path and (progress.graduation_path.remaining_credits or 0) > 0)

    courses = []
    for course in catalog.courses:
        if course.code in passed or not counts_toward_total(catalog, course):
            continue
        groups = set(course.choice_group_ids) & all_track_groups
        if track_id and groups and not groups & track_groups:
            continue
        if path and course.code in all_path_courses and course.code not in path_courses:
            continue
        if course.requirement_type == "required" or (path_short and course.code in path_courses):
            courses.append(course)

    remaining = {g.id: g.remaining_credits or 0 for g in progress.choice_groups}
    names = {g.id: g.name for g in progress.choice_groups}
    missing_groups = [
        (names[gid], short)
        for gid, short in remaining.items()
        if short > 0 and (gid not in all_track_groups or gid in track_groups)
    ]

    # Without a selection, the rule is met only when some track (or path) is complete.
    english = request.language == "en"
    selection = catalog.program.track_selection
    if selection.mode == "exactly_one_track" and not track_id and selection.tracks:
        short = min(
            sum(remaining.get(gid, 0) for gid in track.choice_group_ids)
            for track in selection.tracks
        )
        if short:
            missing_groups.append(("Track" if english else "Định hướng chuyên sâu", short))
    graduation = catalog.program.graduation_selection
    if graduation.mode == "exactly_one_path" and not path_id and graduation.paths:
        credits = {c.code: c.credits for c in catalog.courses if counts_toward_total(catalog, c)}
        short = max(0, graduation.required_credits - max(
            sum(credits.get(code, 0) for code in set(item.course_codes) & passed)
            for item in graduation.paths
        ))
        if short:
            missing_groups.append(
                ("Graduation path" if english else "Hình thức tốt nghiệp", short)
            )
    return tuple(courses), tuple(missing_groups), progress.total.remaining_credits


def _later_request(
    request: RecommendationRequest, passed: set[str], credits: int
) -> RecommendationRequest:
    """Copy the request for a later term, keeping topics, orientation and weights."""
    form = request.form_input
    if form:
        values = form.values.model_copy(update={"target_credits": credits, "workload": None})
        explicit = [f for f in form.explicit_fields if f not in ("target_credits", "workload")]
        form = form.model_copy(
            update={"values": values, "explicit_fields": [*explicit, "target_credits"]}
        )
    preference = request.preference
    if preference:
        preference = preference.model_copy(update={"target_credits": credits, "workload": None})
    return request.model_copy(update={
        "passed_course_codes": sorted(passed),
        "failed_course_codes": [c for c in request.failed_course_codes if c not in passed],
        "in_progress_course_codes": [],
        "improvement_course_codes": [],
        "include_improvements": False,
        "pinned_course_codes": [],
        "excluded_course_codes": [],
        "target_remaining_terms": None,
        # Exclusions and limits written in the goal are about next term.
        "goal": "",
        "include_narrative": False,
        "max_credits": credits,
        "credit_tolerance": 0,
        "limit": 20,
        "form_input": form,
        "preference": preference,
    })


def build_roadmap(
    catalog: Catalog,
    request: RecommendationRequest,
    *,
    first_term_codes: list[str],
    year: int,
    semester: int,
    later_credits: int,
    cumulative_gpa4: float | None = None,
    max_terms: int = 14,
    seconds: float = 20.0,
    clock: Callable[[], float] = time.monotonic,
) -> Roadmap:
    """Keep the given first term, then recommend term by term until nothing is left.

    Raises ValueError for an empty first term or one with unknown, repeated,
    passed or in-progress codes.
    """
    started = clock()
    by_code = {course.code: course for course in catalog.courses}
    codes = list(first_term_codes)
    taken = set(request.passed_course_codes) | set(request.in_progress_course_codes)
    if not codes or len(set(codes)) != len(codes) or set(codes) - set(by_code) or taken & set(codes):
        raise ValueError("Danh sách môn kỳ tới không hợp lệ")

    terms = [RoadmapTerm(year, semester, tuple(by_code[c] for c in codes), True)]
    passed = (taken & set(by_code)) | set(codes)
    while True:
        courses, groups, credits = _missing(catalog, request, passed)
        if not courses and not groups and not credits:
            if credits is None:
                reason = "unknown_total"
                break
            return Roadmap(tuple(terms), "complete", "", (), (), 0)
        if len(terms) >= max_terms:
            reason = "term_limit"
            break
        if clock() - started >= seconds:
            reason = "time_limit"
            break
        response = recommend(
            catalog,
            _later_request(request, passed, later_credits),
            cumulative_gpa4=cumulative_gpa4,
        )
        chosen = tuple(by_code[item.code] for item in response.recommendations)
        if not chosen:
            reason = "no_course_fits"
            break
        year, semester = next_main_term(year, semester)
        terms.append(RoadmapTerm(year, semester, chosen, False))
        passed |= {course.code for course in chosen}
    return Roadmap(tuple(terms), "partial", reason, courses, groups, credits)
