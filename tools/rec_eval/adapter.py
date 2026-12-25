"""The only bridge between the product and the evaluation data types."""

from __future__ import annotations

from collections.abc import Iterable

from app.models import Catalog, RecommendationRequest, RecommendationResponse
from app.services.recommendation_service import recommend_variants
from tools.evaluate_recommendations import VARIANT_WEIGHT_PRESETS, load_hus_catalogs
from tools.rec_eval.contract import (
    CourseRow,
    Curriculum,
    GradPath,
    Group,
    Plan,
    PlanCourse,
    StudentCase,
)

_KIND = {"required_excluded": "excluded"}


def curriculum_from_catalog(catalog: Catalog) -> Curriculum:
    """Product data in neutral form. Use it to compare with the answer key, never as the key."""
    program = catalog.program
    track_of_group = {
        gid: track.id for track in program.track_selection.tracks for gid in track.choice_group_ids
    }
    return Curriculum(
        program_id=program.program_id,
        total_credits=program.total_credits,
        graduation_credits=program.graduation_selection.required_credits,
        courses=tuple(
            CourseRow(
                code=c.code,
                name=c.name,
                credits=c.credits,
                kind=_KIND.get(c.requirement_type, c.requirement_type),
                prerequisites=(
                    None
                    if c.prerequisite_status in {"unknown", "conflict", "source_conflict"}
                    else tuple(tuple(clause) for clause in c.prerequisites)
                ),
                group_ids=tuple(c.choice_group_ids),
                page=c.source_page,
            )
            for c in catalog.courses
        ),
        groups=tuple(
            Group(g.id, g.name, g.required_credits, track_of_group.get(g.id))
            for g in program.choice_groups
        ),
        paths=tuple(
            GradPath(p.id, tuple(p.course_codes), tuple(p.allowed_track_ids))
            for p in program.graduation_selection.paths
        ),
    )


def load_catalogs() -> dict[str, Catalog]:
    return load_hus_catalogs()


def to_request(case: StudentCase, **overrides) -> RecommendationRequest:
    values = dict(
        program_id=case.program_id,
        passed_course_codes=sorted(case.passed),
        in_progress_course_codes=sorted(case.in_progress),
        failed_course_codes=sorted(case.failed),
        improvement_course_codes=sorted(case.improvement),
        include_improvements=bool(case.improvement),
        pinned_course_codes=sorted(case.pinned),
        excluded_course_codes=sorted(case.excluded),
        max_credits=case.target_credits,
        credit_tolerance=case.credit_tolerance,
        limit=case.max_courses,
        goal=case.goal,
        target_remaining_terms=case.remaining_terms,
        selected_track_id=case.track_id,
        selected_graduation_path_id=case.path_id,
    )
    return RecommendationRequest(**(values | overrides))


def to_plan(variant: str, response: RecommendationResponse) -> Plan:
    return Plan(
        variant=variant,
        courses=tuple(PlanCourse(r.code, r.name, r.credits, tuple(r.studied_with))
                      for r in response.recommendations),
        stated_total=response.selected_credits,
        warnings=tuple(response.warnings),
        texts=response.model_dump(mode="json"),
    )


def run_case(catalog: Catalog, case: StudentCase, **overrides) -> list[Plan]:
    """Return the three variants shown to the student, with the LLM switched off."""
    responses = recommend_variants(catalog, to_request(case, **overrides), VARIANT_WEIGHT_PRESETS)
    return [to_plan(name, response) for name, response in responses.items()]


def run_cases(catalogs: dict[str, Catalog], cases: Iterable[StudentCase]):
    for case in cases:
        yield case, run_case(catalogs[case.program_id], case)
