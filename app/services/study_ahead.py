"""Chat only: a short next-term list may take a needed course together with its prerequisite.

One level: every unmet prerequisite must already be in the list. A course is added only when
the whole roadmap gets shorter, or the thesis gets its own term at no extra cost.
"""

import time
from collections.abc import Callable

from app.models import Catalog, RecommendationRequest
from app.prerequisite_policy import may_study_ahead
from app.progress import counts_toward_total
from app.recommendation.scoring import is_thesis_course
from app.services.recommendation_roadmap import Roadmap, _missing, build_roadmap


def studied_together(
    catalog: Catalog,
    request: RecommendationRequest,
    codes: list[str],
    prepared,
    *,
    cumulative_gpa4: float | None = None,
    seconds: float = 5.0,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, tuple[tuple[str, ...], ...]]:
    """Courses to add to ``codes``, each with its unmet clauses narrowed to that list.

    ``prepared`` is the context ``recommend`` chose the list from. Empty on timeout.
    """
    deadline = clock() + seconds
    by_code = {course.code: course for course in catalog.courses}
    passed = set(request.passed_course_codes)
    done = passed | prepared.in_progress
    cap = min(prepared.intent.max_credits, prepared.normal_max_credits)
    room = cap - sum(by_code[code].credits for code in codes)
    slots = prepared.max_courses - len(codes)
    first = [code for code in codes if code not in done]
    if room <= 0 or slots <= 0 or not first:
        return {}
    # Only a course whose own prerequisites are met can carry another one.
    carriers = {
        code for code in first
        if all(done.intersection(clause) for clause in by_code[code].prerequisites)
    }
    needed = {c.code for c in _missing(catalog, request, done | set(codes))[0]}
    clauses: dict[str, tuple[tuple[str, ...], ...]] = {}
    for blocked in prepared.eligibility.blocked_courses:
        course = by_code[blocked.code]
        if (
            course.code not in needed
            or course.code in prepared.excluded
            or course.credits > room
            or is_thesis_course(course)
            or not counts_toward_total(catalog, course)
            or prepared.course_type_only not in (None, course.requirement_type)
            or not may_study_ahead(course, blocked.reasons)
        ):
            continue
        unmet = tuple(
            tuple(code for code in clause if code in carriers)
            for reason in blocked.reasons for clause in reason.missing_prerequisites
        )
        if unmet and all(unmet):
            clauses[course.code] = unmet
    if not clauses:
        return {}

    def roadmap(added: tuple[str, ...]) -> Roadmap:
        plan = build_roadmap(
            catalog, request, first_term_codes=[*first, *added], year=2000, semester=1,
            later_credits=request.max_credits, cumulative_gpa4=cumulative_gpa4,
            seconds=deadline - clock(), clock=clock,
        )
        if plan.reason == "time_limit" or clock() >= deadline:
            raise TimeoutError
        return plan

    def alone(plan: Roadmap) -> bool:
        return any(len(t.courses) == 1 and is_thesis_course(t.courses[0]) for t in plan.terms)

    try:
        base = roadmap(())
    except TimeoutError:
        return {}
    if base.status == "complete" and len(base.terms) == 1:
        return {}
    has_thesis = any(is_thesis_course(c) for t in base.terms for c in t.courses)

    def fits(added: tuple[str, ...]) -> bool:
        """Within the credits and courses left, each still needed beside the others."""
        return (
            len(added) <= slots
            and sum(by_code[code].credits for code in added) <= room
            and all(
                code in {c.code for c in _missing(
                    catalog, request, done | set(codes) | (set(added) - {code}))[0]}
                for code in added
            )
        )

    def helps(added: tuple[str, ...]) -> tuple | None:
        """Rank of the plan when it is worth adding, lower is better."""
        plan = roadmap(added)
        as_complete = plan.status == "complete" or (
            plan.status == base.status
            and len(plan.missing_courses) <= len(base.missing_courses)
            and (plan.missing_credits or 0) <= (base.missing_credits or 0)
        )
        shorter = len(plan.terms) < len(base.terms)
        freed = (
            has_thesis and alone(plan) and not alone(base) and len(plan.terms) <= len(base.terms)
        )
        if not as_complete or not (shorter or freed):
            return None
        return len(plan.terms), not alone(plan), sum(by_code[c].credits for c in added), added

    try:
        # One course if one is enough; otherwise all that fit, less those that change nothing.
        # Trying every combination takes too long early in a programme.
        singles = [helps((code,)) for code in sorted(clauses) if fits((code,))]
        if found := min(filter(None, singles), default=None):
            added = found[3]
        else:
            added = ()
            for code in sorted(clauses):
                if fits((*added, code)):
                    added = (*added, code)
            if len(added) < 2 or not helps(added):
                return {}
            for code in reversed(added):
                rest = tuple(c for c in added if c != code)
                if helps(rest):
                    added = rest
    except TimeoutError:
        return {}
    return {code: clauses[code] for code in added}


def waiting_courses(
    catalog: Catalog, request: RecommendationRequest, codes: list[str], prepared
) -> list[str]:
    """Up to two needed courses left out for their prerequisites, and what each waits for."""
    done = set(request.passed_course_codes) | prepared.in_progress
    needed = {
        c.code for c in _missing(catalog, request, done | set(codes))[0]
        if c.code not in prepared.excluded and not is_thesis_course(c)
    }
    english = request.language == "en"
    found = []
    for blocked in prepared.eligibility.blocked_courses:
        if blocked.code not in needed or any(
            r.kind != "missing_prerequisites" for r in blocked.reasons
        ):
            continue
        clauses = [c for r in blocked.reasons for c in r.missing_prerequisites]
        joined = (" and " if english else " và ").join(
            (" or " if english else " hoặc ").join(clause) for clause in clauses
        )
        text = (f"{blocked.code} waits for {joined}" if english
                else f"{blocked.code} phải chờ {joined}")
        # Courses whose prerequisite is in this list are the nearest ones.
        near = all(set(clause) & set(codes) for clause in clauses)
        found.append((not near, blocked.code, text))
    return [text for _, _, text in sorted(found)[:2]]
