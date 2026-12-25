"""Multi-term roadmap built by repeating the deterministic next-term recommendation.

Courses outside the credit total (physical education, defence education) are never
recommended or counted elsewhere in the app, so they are not roadmap obligations.
"""

import math
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Literal

from app.models import Catalog, Course, RecommendationRequest
from app.progress import calculate_progress, counts_toward_total
from app.recommendation.scoring import is_thesis_course
from app.rules import _prepare_selection_context
from app.services.recommendation_service import main_term_credit_frame, recommend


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
class RoadmapThesis:
    companions: int
    suggested_credits: int | None
    reason: Literal["", "keep_terms", "small_term"]


@dataclass(frozen=True)
class Roadmap:
    terms: tuple[RoadmapTerm, ...]
    status: Literal["complete", "partial"]
    reason: Literal["", "no_course_fits", "term_limit", "time_limit", "unknown_total"]
    missing_courses: tuple[Course, ...]
    missing_groups: tuple[tuple[str, int], ...]
    missing_credits: int | None
    thesis: RoadmapThesis | None = None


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
        # The roadmap places the thesis itself.
        "solo_thesis": None,
        "max_credits": credits,
        "credit_tolerance": 0,
        "limit": 20,
        "form_input": form,
        "preference": preference,
    })


def _with_credits(request: RecommendationRequest, credits: int) -> RecommendationRequest:
    """The next-term request at another number of credits, everything else unchanged."""
    update = {"max_credits": credits, "credit_tolerance": 0}
    form = request.form_input
    if form:
        values = form.values.model_copy(update={"target_credits": credits, "workload": None})
        explicit = [f for f in form.explicit_fields if f not in ("target_credits", "workload")]
        update["form_input"] = form.model_copy(
            update={"values": values, "explicit_fields": [*explicit, "target_credits"]}
        )
    if request.preference:
        update["preference"] = request.preference.model_copy(
            update={"target_credits": credits, "workload": None}
        )
    return request.model_copy(update=update)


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
    max_term_credits: int | None = None,
) -> Roadmap:
    """Keep the given first term, then recommend term by term until nothing is left.

    With ``request.solo_thesis`` the thesis term takes at most one other course when
    that is possible; ``max_term_credits`` bounds the number suggested when it is not.

    Raises ValueError for an empty first term or one with unknown, repeated,
    passed or in-progress codes.
    """
    deadline = clock() + seconds
    by_code = {course.code: course for course in catalog.courses}
    codes = list(first_term_codes)
    taken = set(request.passed_course_codes) | set(request.in_progress_course_codes)
    if not codes or len(set(codes)) != len(codes) or set(codes) - set(by_code) or taken & set(codes):
        raise ValueError("Danh sách môn kỳ tới không hợp lệ")

    paths = {p.id: p.course_codes for p in catalog.program.graduation_selection.paths}
    thesis = next(
        (by_code[c] for c in paths.get(request.selected_graduation_path_id, ())
         if c in by_code and is_thesis_course(by_code[c])),
        None,
    )
    minimum = main_term_credit_frame(catalog.program.total_credits)[0]

    def recommended(later: RecommendationRequest) -> tuple[Course, ...]:
        response = recommend(catalog, later, cumulative_gpa4=cumulative_gpa4)
        return tuple(by_code[item.code] for item in response.recommendations)

    def held_term(passed: set[str], credits: int) -> tuple[Course, ...]:
        """A later term that leaves the thesis until at most one other course is left."""
        later = _later_request(request, passed, credits)
        ready = all(passed & set(clause) for clause in thesis.prerequisites)
        if ready and not any(_missing(catalog, request, passed | {thesis.code})):
            return (thesis,) if thesis.credits <= credits else ()
        chosen = recommended(later.model_copy(update={"excluded_course_codes": [thesis.code]}))
        if not chosen:
            return recommended(later)
        after = passed | {thesis.code} | {course.code for course in chosen}
        if (
            ready
            and len(chosen) == 1
            and chosen[0].credits + thesis.credits <= credits
            and not any(_missing(catalog, request, after))
        ):
            return (chosen[0], thesis)
        return chosen

    def simulate(first: list[str], credits: int, hold: bool, asked=request) -> Roadmap:
        terms = [RoadmapTerm(year, semester, tuple(by_code[c] for c in first), True)]
        passed = (taken & set(by_code)) | set(first)
        at = (year, semester)
        while True:
            courses, groups, remaining = _missing(catalog, request, passed)
            if not courses and not groups and not remaining:
                if remaining is None:
                    reason = "unknown_total"
                    break
                return Roadmap(tuple(terms), "complete", "", (), (), 0)
            if len(terms) >= max_terms:
                reason = "term_limit"
                break
            if clock() >= deadline:
                reason = "time_limit"
                break
            if hold and thesis.code not in passed:
                chosen = held_term(passed, credits)
            else:
                chosen = recommended(_later_request(asked, passed, credits))
            if not chosen:
                reason = "no_course_fits"
                break
            at = next_main_term(*at)
            terms.append(RoadmapTerm(*at, chosen, False))
            passed |= {course.code for course in chosen}
        return Roadmap(tuple(terms), "partial", reason, courses, groups, remaining)

    def plain(first: list[str], credits: int) -> Roadmap:
        """Term by term. Required courses first must not cost a term: they can push back an elective
        that other electives need, so a plan with room to be shorter is tried without that order."""
        plan = simulate(first, credits, False)
        needed = math.ceil(sum(term.credits for term in plan.terms[1:]) / credits)
        if not request.required_first or len(plan.terms) - 1 <= needed or clock() >= deadline:
            return plan
        other = simulate(first, credits, False, request.model_copy(update={"required_first": False}))
        as_complete = (
            other.status == plan.status
            and len(other.missing_courses) <= len(plan.missing_courses)
            and (other.missing_credits or 0) <= (plan.missing_credits or 0)
        )
        return other if as_complete and len(other.terms) < len(plan.terms) else plan

    def companions(roadmap: Roadmap) -> int | None:
        """Other courses in the thesis term, or None when the plan has no thesis."""
        return next(
            (len(term.courses) - 1 for term in roadmap.terms if thesis in term.courses), None
        )

    def after_thesis(roadmap: Roadmap) -> int:
        """Terms that still follow the thesis term; the thesis belongs in the last one."""
        return next((len(roadmap.terms) - 1 - index for index, term in enumerate(roadmap.terms)
                     if thesis in term.courses), 0)

    def small_terms(roadmap: Roadmap) -> int:
        """Later terms under the regulation minimum; the last term is exempt."""
        return sum(term.credits < minimum for term in roadmap.terms[1:-1])

    def arrange(first: list[str], credits: int) -> Roadmap:
        """The best plan for the thesis rule with this first term and these credits."""
        base = plain(first, credits)
        count = companions(base)
        if base.status != "complete" or count is None or thesis.code in first:
            return base
        if count <= 1 and not small_terms(base) and not after_thesis(base):
            return base

        keep = request.solo_thesis == "keep_terms"
        length = len(base.terms)

        def rank(plan: Roadmap) -> tuple:
            others = max(companions(plan) - 1, 0)
            if keep:
                return (after_thesis(plan), others, small_terms(plan), len(plan.terms))
            middle = [term.credits for term in plan.terms[1:-1]] or [0]
            # A short term is worse than a crowded thesis term.
            return (after_thesis(plan), small_terms(plan), others, len(plan.terms),
                    max(middle) - min(middle))

        best = base
        for lower in range(credits, min(credits, minimum) - 1, -1):
            plan = simulate(first, lower, True)
            if plan.reason == "time_limit":
                break
            if plan.status != "complete" or companions(plan) is None:
                continue
            if keep and len(plan.terms) > length:
                # Fewer credits per term cannot make the plan shorter again.
                break
            if rank(plan) < rank(best):
                best = plan
            if keep and rank(best) == (0, 0, 0, length):
                break
            if not keep and rank(best)[:3] == (0, 0, 0) and len(plan.terms) > len(best.terms):
                break
        return best

    if thesis is None or not request.solo_thesis:
        return plain(codes, later_credits)

    roadmap = arrange(codes, later_credits)
    count = companions(roadmap)
    if count is None:
        return roadmap
    reason = ""
    suggested = None
    keep = request.solo_thesis == "keep_terms"
    if count > 1 and thesis.code in codes:
        # The given term is not rearranged here; say why only when it is true for that list.
        others = roadmap.terms[0].credits - thesis.credits
        if keep and roadmap.status == "complete" and len(roadmap.terms) == 1:
            reason = "keep_terms"
        elif others < minimum:
            reason = "small_term"
    elif count > 1 and roadmap.status == "complete":
        reason = "keep_terms" if keep else "small_term"
    if reason == "keep_terms" and thesis.code not in codes:
        for credits in range(later_credits + 1, (max_term_credits or 0) + 1):
            if clock() >= deadline:
                break
            first = [c.code for c in recommended(_with_credits(request, credits))]
            if not first:
                continue
            plan = arrange(first, credits)
            found = companions(plan)
            if (
                plan.status == "complete"
                and len(plan.terms) <= len(roadmap.terms)
                and found is not None
                and found <= 1
            ):
                suggested = credits
                break
    return replace(roadmap, thesis=RoadmapThesis(count, suggested, reason))
