"""The terms after next term, for the list the student is looking at.

Course codes are academic data: they are not logged or echoed in an error.
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field

from app.api.academic import (
    AcademicOperation,
    _build_recommendation_request,
    _dedupe_codes,
    _extract_official_gpa4,
    _operation_with_saved,
    _resolve_student_enhancements,
    ensure_current,
    session,
)
from app.services.lookup_turns import LookupBusy, TurnGate
from app.services.module_switches import require_module
from app.services.recommendation_roadmap import build_roadmap

router = APIRouter(dependencies=[Depends(require_module("recommendation"))])
# Threads of its own, so a long calculation cannot hold up the rest of the site.
roadmap_gate = TurnGate(running=2, waiting=8, wait_seconds=20)


class RoadmapOperation(AcademicOperation):
    course_codes: list[str] = Field(min_length=1, max_length=20)
    academic_year_start: int = Field(ge=2000, le=2100, strict=True)
    semester: int = Field(ge=1, le=2, strict=True)
    later_credits: int = Field(ge=1, le=30, strict=True)


def _course(course) -> dict:
    return {"code": course.code, "name": course.name, "name_en": course.name_en,
            "credits": course.credits}


@router.post("/me/recommendation-chat/roadmap")
async def recommendation_roadmap(request: Request):
    query, catalog, context, passed, saved = await _operation_with_saved(
        request, model_cls=RoadmapOperation
    )
    value = await session(request) if query.use_shared_intent else None
    enhancements = await _resolve_student_enhancements(
        request, query, catalog, context, passed, saved, value
    )
    failed_codes = sorted(
        outcome["code"] for outcome in context.get("outcomes", [])
        if outcome.get("state") == "not_completed"
    )
    try:
        internal = _build_recommendation_request(query, catalog, passed, failed_codes, enhancements)
        roadmap = await roadmap_gate.run(
            build_roadmap,
            catalog,
            internal,
            first_term_codes=_dedupe_codes(query.course_codes),
            year=query.academic_year_start,
            semester=query.semester,
            later_credits=query.later_credits,
            cumulative_gpa4=_extract_official_gpa4(saved.get("snapshot")),
        )
    except LookupBusy:
        raise HTTPException(503, "recommendation_roadmap_busy") from None
    except ValueError:
        raise HTTPException(422, "invalid_academic_request") from None
    await ensure_current(request, query, context)
    return {
        "context_revision": context["revision"],
        "status": roadmap.status,
        "reason": roadmap.reason,
        "terms": [
            {"year": term.year, "semester": term.semester, "credits": term.credits, "given": term.given,
             "courses": [{**_course(course), "requirement_type": course.requirement_type}
                         for course in term.courses]}
            for term in roadmap.terms
        ],
        "missing": {
            "credits": roadmap.missing_credits,
            "courses": [_course(course) for course in roadmap.missing_courses],
            "groups": [{"name": name, "credits": credits} for name, credits in roadmap.missing_groups],
        },
    }
