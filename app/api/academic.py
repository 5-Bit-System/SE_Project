"""Source-owned academic endpoints using current account sessions and owner binding.

Complete source evidence and applicable program/policy remain mandatory. The
course board can show individually resolved facts while strict APIs stay gated.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from functools import partial
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.academic_context import AcademicContextError, build_context, require_ready
from app.academic_policies import (
    GPA_GATE_POLICY_VERSION,
    POLICIES,
    gpa_gate_view,
    gpa_gates,
)
from app.api.portal import safe_call, session
from app.auth import portal as account_portal
from app.auth import repository as auth_repository
from app.auth.dependencies import COOKIE, optional_account, require_account
from app.auth.dependencies import call as auth_call
from app.catalog import load_catalog
from app.catalog_contracts import digest
from app.curriculum_names import english_name
from app.integrations.daotao import runtime, store
from app.models import RankingWeights, RecommendationRequest, StructuredPreference
from app.program_bindings import ProgramBindingError, resolved_program, source_binding
from app.program_bindings import confirm as confirm_program
from app.program_bindings import options as program_options
from app.progress import calculate_progress, counts_toward_total
from app.recommendation.gpa_improvement import (
    LETTER_UNITS,
    SCALE,
    GpaAttempt,
    GpaOutlook,
    build_ledger,
    gate_status,
    solve_outlook,
)
from app.recommendation.gpa_improvement import what_if as gpa_what_if
from app.recommendation.llm import configured_adapters
from app.recommendation.prerequisite_chains import analyze_prerequisite_chains
from app.rules import _prepare_selection_context, evaluate_eligibility
from app.schemas.advisor import AdvisorMessage, AdvisorRequest
from app.schemas.study_intent import FormInput, FormValues
from app.services import recommendation_service, study_ahead, study_intent_state
from app.services import semester_plan_service as plans
from app.services.advisor_service import chat_advisor, check_scope_guardrails
from app.services.course_status_service import (
    course_board,
    course_board_display,
    reviewed_course_board,
)
from app.services.module_switches import require_module
from app.services.operational_metrics import measured_consultation, metrics_recorder
from app.services.recommendation_service import recommend
from app.services.study_intent_service import WORKLOAD_RANGES, resolve_study_intent

try:
    from app.services.recommendation_service import (
        explain_selected_bundle,
        recommend_alternatives,
        recommend_variants,
    )
except ImportError:
    explain_selected_bundle = None  # type: ignore[assignment]
    recommend_alternatives = None  # type: ignore[assignment]
    recommend_variants = None  # type: ignore[assignment]

RECOMMENDATION_SWITCH = [Depends(require_module("recommendation"))]
router = APIRouter()
# Server-reviewed policies only; no route accepts a policy or review flag from a student.

logger = logging.getLogger(__name__)


async def record_activity_safely(account_id: str, kind: str) -> None:
    """A failed metadata write must not discard an already validated answer."""
    try:
        await auth_call(auth_repository.record_activity, account_id, kind)
    except HTTPException as exc:
        if exc.status_code != 503:
            raise
        # Do not include account IDs, message content, credentials or DB errors.
        logger.warning("Account activity storage unavailable for %s", kind)


@router.get("/academic-policy/vnu-3626-2022")
def policy_source():
    path = Path(__file__).resolve().parents[2] / "docs/policies/vnu_3626_2022.pdf"
    return FileResponse(path, media_type="application/pdf", filename="vnu_3626_2022.pdf",
                        content_disposition_type="inline")


@router.get("/academic/documents/published")
def get_published_academic_documents(major: str | None = None) -> list[dict]:
    """Return only approved and published academic documents for user-facing readers."""
    from app.api.admin import engine
    from app.curriculum.publication_gate import get_published_documents

    with engine().connect() as conn:
        return get_published_documents(conn, major=major)



class AcademicQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    program_id: str = Field(min_length=1, max_length=100)
    selected_track_id: str | None = Field(default=None, max_length=100)
    selected_graduation_path_id: str | None = Field(default=None, max_length=100)


class AcademicOperation(AcademicQuery):
    expected_revision: str | None = Field(default=None, max_length=64)
    goal: str = Field(default="", max_length=500)
    max_credits: int = Field(default=18, ge=1, le=30)
    credit_tolerance: int = Field(default=2, ge=0, le=5)
    target_remaining_terms: int | None = Field(default=None, ge=1, le=20)
    limit: int = Field(default=5, ge=1, le=20)
    preference: StructuredPreference | None = None
    ranking_weights: RankingWeights | None = None
    message: str = Field(default="", max_length=1000)
    history: list[AdvisorMessage] = Field(default_factory=list, max_length=20)
    form_input: FormInput | None = None
    intent_version: int | None = Field(default=None, ge=0, strict=True)
    reset_intent: bool = Field(default=False, strict=True)
    include_narrative: bool = Field(default=False, strict=True)
    thesis_min_gpa4: float | None = Field(default=None, ge=0.01, le=4.0)
    allow_co_enrollment: bool = Field(default=False, strict=True)
    in_progress_course_codes: list[str] = Field(default_factory=list, max_length=30)
    improvement_course_codes: list[str] = Field(default_factory=list, max_length=30)
    include_improvements: bool = Field(default=False, strict=True)
    pinned_course_codes: list[str] = Field(default_factory=list, max_length=20)
    excluded_course_codes: list[str] = Field(default_factory=list, max_length=50)
    base_plan_ids: list[str] = Field(default_factory=list, max_length=10)
    language: Literal["vi", "en"] = "vi"
    use_shared_intent: bool = Field(default=False, strict=True)
    # Chỉ chatbot "Gợi ý kỳ tới" bật ba cờ này; mặc định giữ cách chọn cũ.
    required_first: bool = Field(default=False, strict=True)
    solo_thesis: Literal["keep_terms", "add_term"] | None = None
    # Sinh viên tự kéo thanh 10–30 tín chỉ, nên trần khung học kỳ chính chỉ còn là lời nhắc trên trang.
    wide_credit_range: bool = Field(default=False, strict=True)


class VariantsOperation(AcademicOperation):
    variants: dict[str, RankingWeights] | None = None
    primary_variant: str = Field(default="balanced", min_length=1, max_length=32)

    @model_validator(mode="after")
    def validate_variants(self) -> VariantsOperation:
        if self.variants is not None:
            if not (1 <= len(self.variants) <= 6):
                raise ValueError("variants_count_invalid")
            if any(not key.strip() or len(key) > 32 for key in self.variants):
                raise ValueError("variant_name_invalid")
        return self


class ExplainOperation(AcademicOperation):
    course_codes: list[str] = Field(min_length=1, max_length=20)


class AlternativesOperation(AcademicOperation):
    course_codes: list[str] = Field(default_factory=list, max_length=20)
    replace_code: str | None = Field(default=None, min_length=1, max_length=30)
    fill_credits: int | None = Field(default=None, ge=1, le=30, strict=True)
    count: int = Field(default=3, ge=1, le=5, strict=True)

    @model_validator(mode="after")
    def validate_target(self) -> AlternativesOperation:
        if (self.replace_code is None) == (self.fill_credits is None):
            raise ValueError("alternatives_target_invalid")
        return self


def parse_query(request: Request) -> AcademicQuery:
    try:
        return AcademicQuery.model_validate(dict(request.query_params))
    except ValidationError:
        raise HTTPException(422, "invalid_academic_request") from None


async def _parse_operation_model(request: Request, model_cls: type[AcademicOperation]) -> Any:
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > 16384:
            raise HTTPException(413, "invalid_academic_request")
    try:
        result = model_cls.model_validate_json(raw)
        if any(message.role == "system" for message in result.history):
            raise ValueError
        return result
    except (ValueError, ValidationError):
        # Never echo a submitted student payload in validation errors.
        raise HTTPException(422, "invalid_academic_request") from None


async def parse_body(request: Request) -> AcademicOperation:
    return await _parse_operation_model(request, AcademicOperation)


def _catalog_context(program_id: str):
    catalog = load_catalog(program_id)
    # Content-addressed revision for this staged read-only context, not a DB FK.
    revision = hashlib.sha256(json.dumps(catalog.model_dump(mode="json"),
                                        sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return catalog, revision


async def resolve_context(request: Request, query: AcademicQuery, saved: dict | None = None,
                          source_session: runtime.Session | None = None,
                          preview_unverified_metadata: bool = False) -> tuple[Any, dict]:
    value = source_session or await session(request)
    owner_id = value.owner
    if saved is None:
        saved = await safe_call(store.profile, owner_id)
    await auth_call(account_portal.check, value)
    try:
        catalog, revision = await asyncio.to_thread(_catalog_context, query.program_id)
        _prepare_selection_context(catalog, query.selected_track_id,
                                   query.selected_graduation_path_id)
    except ValueError:
        raise HTTPException(422, "academic_program_invalid") from None
    metadata = saved.get("profile") or {}
    binding = source_binding(metadata, catalog)
    policy = POLICIES.get(binding.get("policy_version")) if binding else None
    context = build_context(saved.get("snapshot"), owner_id=owner_id, catalog=catalog,
                            catalog_revision=revision, binding=binding, policy=policy,
                            preview_unverified_metadata=preview_unverified_metadata)
    if "program_binding_unverified" in context["blocking_reasons"]:
        reason = ("academic_program_source_mismatch" if resolved_program(metadata)
                  and resolved_program(metadata) != catalog.program.program_id
                  else "source_enrollment_unresolved")
        context["blocking_reasons"] = [reason if item == "program_binding_unverified" else item
                                       for item in context["blocking_reasons"]]
        context["status"] = "needs_source_review"
    # Track/path are part of the revision even if they do not change passed facts.
    context["revision"] = hashlib.sha256(json.dumps({
        "context": context["revision"], "track": query.selected_track_id,
        "path": query.selected_graduation_path_id,
        "session": runtime.digest(request.cookies[COOKIE])}, sort_keys=True).encode()).hexdigest()
    context["fetched_at"] = saved.get("fetched_at")
    await auth_call(account_portal.check, value)  # Recheck the original owner after I/O.
    return catalog, context


def ready(context: dict, expected_revision: str | None = None) -> set[str]:
    try:
        return require_ready(context, expected_revision)
    except AcademicContextError as exc:
        raise HTTPException(409, {"code": str(exc), "context_revision": context["revision"],
                                  "status": context["status"],
                                  "blocking_reasons": context["blocking_reasons"]}) from None


async def ensure_current(request: Request, query: AcademicQuery, context: dict) -> None:
    """Discard slow ranking/chat output if its owner/session/source has changed."""
    _, current = await resolve_context(request, query)
    ready(current, context["revision"])


@router.get("/me/academic-context")
async def context_view(request: Request):
    await session(request)
    _, context = await resolve_context(request, parse_query(request))
    return context


class CourseBoardQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_credits: int = Field(default=20, ge=1, le=30)
    selected_track_id: str | None = Field(default=None, max_length=100)
    selected_graduation_path_id: str | None = Field(default=None, max_length=100)


class ProgramConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    program_id: str = Field(min_length=1, max_length=100)
    cohort: int = Field(ge=67, le=200)
    expected_catalog_revision: str = Field(min_length=64, max_length=64)
    expected_snapshot_digest: str = Field(min_length=1, max_length=100)
    expected_source_scope: str = Field(min_length=64, max_length=64)
    confirm: bool = Field(strict=True)


@router.get("/me/academic-program")
async def academic_program(request: Request):
    value = (await session(request))
    saved = await safe_call(store.profile, value.owner)
    result = await asyncio.to_thread(program_options, saved)
    await auth_call(account_portal.check, value)
    return result


@router.post("/me/academic-program")
async def academic_program_confirm(request: Request):
    value = (await session(request))
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > 4096:
            raise HTTPException(413, "invalid_academic_request")
    try:
        body = ProgramConfirmation.model_validate_json(raw)
        if body.confirm is not True:
            raise ValueError
    except ValueError:
        raise HTTPException(422, "academic_program_confirmation_required") from None
    saved = await safe_call(store.profile, value.owner)
    try:
        binding = await asyncio.to_thread(confirm_program, saved,
            **body.model_dump(exclude={"confirm"}))
    except ProgramBindingError as exc:
        raise HTTPException(409, str(exc)) from None
    await session(request)
    await auth_call(account_portal.save_academic_binding, value, binding,
                    body.expected_snapshot_digest, body.expected_source_scope)
    await session(request)
    return {"confirmed": True, "program_id": binding["program_id"], "cohort": binding["cohort"]}


@router.get("/me/course-status")
async def course_status(request: Request):
    """Choose the catalog from server-owned evidence, never a display name/default."""
    value = await session(request)
    owner_id = value.owner
    try:
        options = CourseBoardQuery.model_validate(dict(request.query_params))
    except ValidationError:
        raise HTTPException(422, "invalid_academic_request") from None
    saved = await safe_call(store.profile, owner_id)
    await auth_call(account_portal.check, value)
    metadata = saved.get("profile") or {}
    program_id = resolved_program(metadata)
    unavailable = {
        "status": "needs_source_review", "blocking_reasons": [],
        "courses": None, "progress": None, "plan": None,
        "latest_collection": value.latest_collection,
        "prerequisite_alerts": [],
    }
    snapshot = saved.get("snapshot") or {}
    unavailable["collection_status"] = {
        "connector_version": snapshot.get("connector_version"),
        "completeness": snapshot.get("completeness"),
        "evidence": snapshot.get("collection_evidence"),
        "unparsed_rows": len(snapshot.get("unknown_rows") or []),
    }
    if not snapshot:
        unavailable["blocking_reasons"].append("source_missing")
    elif snapshot.get("completeness") != "complete":
        unavailable["blocking_reasons"].append("source_incomplete")
    if not program_id:
        unavailable["blocking_reasons"].append("source_enrollment_unresolved")
        return unavailable
    query = AcademicQuery(program_id=program_id, **options.model_dump(exclude={"max_credits"}))
    catalog, context = await resolve_context(
        request, query, saved, source_session=value,
        preview_unverified_metadata=True,
    )
    paths = [dict(path.model_dump(), name_en=english_name(path.name), prerequisite_alerts=[])
             for path in catalog.program.graduation_selection.paths]
    selections = {
        "tracks": [dict(track.model_dump(), name_en=english_name(track.name))
                   for track in catalog.program.track_selection.tracks],
        "paths": paths,
        "track_required": catalog.program.track_selection.mode == "exactly_one_track",
        "path_required": catalog.program.graduation_selection.mode == "exactly_one_path",
    }
    board_context = dict(context)
    preview_reasons = []
    if catalog.program.catalog_status != "verified":
        preview_reasons.append("catalog_unverified")
    if any(course.source_status != "verified" for course in catalog.courses):
        preview_reasons.append("course_source_unverified")
    if any(course.prerequisite_status not in {
        "verified", "unknown", "conflict", "source_conflict",
    } for course in catalog.courses):
        preview_reasons.append("prerequisite_unverified")
    board_context["blocking_reasons"] = list(dict.fromkeys([
        *context["blocking_reasons"], *preview_reasons,
    ]))
    if preview_reasons and context["status"] == "ready":
        board_context["status"] = "needs_policy_review"
    allowed_review_reasons = {
        "catalog_unverified", "course_source_unverified", "prerequisite_unverified",
        "course_outcomes_unresolved", "program_rules_review_required",
    }
    reviewable = (board_context["status"] == "needs_policy_review"
                  and board_context["blocking_reasons"]
                  and set(board_context["blocking_reasons"]) <= allowed_review_reasons)
    if board_context["status"] != "ready" and not reviewable:
        result = {**unavailable, "status": board_context["status"],
                  "blocking_reasons": board_context["blocking_reasons"], "selections": selections}
        return result
    missing = []
    if selections["track_required"] and not query.selected_track_id:
        missing.append("track_selection_required")
    if selections["path_required"] and not query.selected_graduation_path_id:
        missing.append("graduation_selection_required")
    if missing:
        result = reviewed_course_board(catalog, board_context, options.max_credits,
            query.selected_track_id, query.selected_graduation_path_id, missing)
    elif reviewable:
        result = reviewed_course_board(catalog, board_context, options.max_credits,
            query.selected_track_id, query.selected_graduation_path_id)
    else:
        result = course_board(catalog, board_context, options.max_credits,
                              query.selected_track_id, query.selected_graduation_path_id)
    if result["status"] == "partial":
        _, current = await resolve_context(request, query)
        if current["revision"] != context["revision"]:
            raise HTTPException(409, "context_changed")
    else:
        await ensure_current(request, query, context)
    prerequisite_codes = {code for course in catalog.courses
                          for clause in course.prerequisites for code in clause}
    verified_codes = {course.code for course in catalog.courses if course.source_status == "verified"}
    passed = {outcome["code"] for outcome in context["outcomes"]
              if outcome["state"] == "completed" and outcome["code"] in verified_codes}
    prerequisite_alerts = []
    if passed or board_context["status"] == "ready":
        track_id = query.selected_track_id
        prerequisite_alerts = [alert.model_dump(mode="json") for alert in
                               analyze_prerequisite_chains(catalog, passed, track_id)]
        for path in paths:
            if track_id and path["allowed_track_ids"] and track_id not in path["allowed_track_ids"]:
                continue
            path["prerequisite_alerts"] = [
                alert.model_dump(mode="json")
                for alert in analyze_prerequisite_chains(catalog, passed, track_id, path["id"])
                if any(course.requirement == "graduation" for course in alert.affected)
            ]
    return {**course_board_display(result), "selections": selections,
            "prerequisite_alerts": prerequisite_alerts,
            "prerequisite_courses": {course.code: {"name": course.name, "name_en": course.name_en}
                                     for course in catalog.courses if course.code in prerequisite_codes},
            "plan_basis": digest(plans.basis_for(saved, catalog,
                query.selected_track_id, query.selected_graduation_path_id))}


@router.get("/me/eligibility")
async def eligibility(request: Request):
    await session(request)
    query = parse_query(request)
    catalog, context = await resolve_context(request, query)
    passed = ready(context)
    result = evaluate_eligibility(catalog, passed, max_credits=30,
        selected_track_id=query.selected_track_id,
        selected_graduation_path_id=query.selected_graduation_path_id).model_dump(mode="json")
    return {**result, "context_revision": context["revision"]}


class GpaOutlookQuery(AcademicQuery):
    target: Decimal = Field(default=Decimal("3.60"), allow_inf_nan=False)
    future_credits: int | None = Field(default=None, ge=0, le=300)
    improve_failed: bool = Field(default=True)
    thesis_min_gpa4: Decimal | None = Field(
        default=None, ge=Decimal("0.01"), le=Decimal("4.00"), allow_inf_nan=False
    )


class FuturePinnedInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=1, max_length=32)
    name: str = Field(default="", max_length=200)
    credits: int = Field(ge=1, le=30)
    letter: str = Field(min_length=1, max_length=4)


class GpaWhatIfRequest(AcademicQuery):
    expected_revision: str | None = Field(default=None, max_length=64)
    target: Decimal = Field(default=Decimal("3.60"), allow_inf_nan=False)
    assumptions: dict[str, str] = Field(default_factory=dict, max_length=100)
    future_credits: int | None = Field(default=None, ge=0, le=300)
    future_pinned: list[FuturePinnedInput] = Field(default_factory=list, max_length=50)
    improve_failed: bool = Field(default=True)
    thesis_min_gpa4: Decimal | None = Field(
        default=None, ge=Decimal("0.01"), le=Decimal("4.00"), allow_inf_nan=False
    )


def parse_gpa_outlook_query(request: Request) -> GpaOutlookQuery:
    try:
        return GpaOutlookQuery.model_validate(dict(request.query_params))
    except ValidationError:
        raise HTTPException(422, "invalid_academic_request") from None


async def parse_gpa_what_if_body(request: Request) -> GpaWhatIfRequest:
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > 16384:
            raise HTTPException(413, "invalid_academic_request")
    try:
        return GpaWhatIfRequest.model_validate_json(raw)
    except (ValueError, ValidationError):
        raise HTTPException(422, "invalid_academic_request") from None


def _extract_official_gpa4(snapshot: dict | None) -> float | None:
    """Read official cumulative GPA (scale 4) from VNU source_summary only; never fabricate."""
    label = "Điểm trung bình tích lũy hệ 4"
    rows = (snapshot or {}).get("source_summary")
    if not isinstance(rows, list):
        return None
    for row in rows:
        if not isinstance(row, list):
            continue
        for index, cell in enumerate(row):
            value = str(cell or "").strip()
            if not value.casefold().startswith(label.casefold()):
                continue
            suffix = value[len(label):].lstrip(" :：")
            if not suffix and index + 1 < len(row):
                suffix = str(row[index + 1] or "").strip()
            if re.fullmatch(r"\d+(?:[.,]\d+)?", suffix):
                try:
                    parsed = float(Decimal(suffix.replace(",", ".")))
                except InvalidOperation:
                    continue
                if 0.0 <= parsed <= 4.0:
                    return parsed
    return None


def _parse_snapshot_credits(raw: Any, fallback: int) -> int:
    text = str(raw if raw is not None else "").strip().replace(",", ".")
    if re.fullmatch(r"\d+(?:\.0+)?", text):
        try:
            return int(Decimal(text))
        except InvalidOperation:
            pass
    return fallback


def _parse_grade4_units(letter: str, raw_grade4: Any) -> int | None:
    if letter == "P":
        return None
    if letter in LETTER_UNITS:
        return LETTER_UNITS[letter]
    text = str(raw_grade4 if raw_grade4 is not None else "").strip().replace(",", ".")
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        try:
            val = Decimal(text)
        except InvalidOperation:
            return None
        if Decimal("0") <= val <= Decimal("4"):
            return int((val * SCALE).to_integral_value(rounding=ROUND_HALF_UP))
    return None


_SNAPSHOT_TERM_RE = re.compile(
    r"HỌC K[ỲÌ]\s+([1-3])\s*-\s*(\d{4})\s*[-–]\s*(\d{4})(?:\..*)?",
    re.I,
)


def _snapshot_term_sort_key(term: str, index: int) -> tuple[int, int, int, int]:
    match = _SNAPSHOT_TERM_RE.fullmatch(term.strip())
    if match and int(match[3]) == int(match[2]) + 1:
        return (1, int(match[2]), int(match[1]), index)
    return (0, 0, 0, index)


def _gpa_attempts_from_snapshot(snapshot: dict | None, catalog: Any) -> list[GpaAttempt]:
    courses_by_code = {course.code.upper(): course for course in catalog.courses}
    indexed_attempts: list[tuple[tuple[int, int, int, int], GpaAttempt]] = []
    for index, row in enumerate((snapshot or {}).get("attempts") or []):
        if not isinstance(row, dict):
            continue
        code = str(row.get("code") or "").strip().upper()
        if not code:
            continue
        course = courses_by_code.get(code)
        if course is not None and not counts_toward_total(catalog, course):
            continue
        credits = _parse_snapshot_credits(row.get("credits"), course.credits if course else 0)
        letter = str(row.get("letter") or "").strip().upper()
        grade4_units = _parse_grade4_units(letter, row.get("grade4"))
        name = str(row.get("name") or (course.name if course else code)).strip() or code
        term = str(row.get("term") or "").strip()
        indexed_attempts.append(
            (
                _snapshot_term_sort_key(term, index),
                GpaAttempt(
                    code=code,
                    name=name,
                    credits=credits,
                    letter=letter,
                    grade4_units=grade4_units,
                    term=term,
                ),
            )
        )
    indexed_attempts.sort(key=lambda item: item[0])
    return [attempt for _, attempt in indexed_attempts]


def _dec_or_none(value: Decimal | None) -> float | None:
    return float(value) if value is not None else None


def _serialize_outlook(outlook: GpaOutlook) -> dict[str, Any]:
    return {
        "state": outlook.state,
        "target": float(outlook.target),
        "current_gpa4": _dec_or_none(outlook.current_gpa4),
        "counted_credits": outlook.counted_credits,
        "future_credits": outlook.future_credits,
        "max_gpa4": _dec_or_none(outlook.max_gpa4),
        "required_level": outlook.required_level,
        "items": [
            {
                "code": item.code,
                "name": item.name,
                "credits": item.credits,
                "current_letter": item.current_letter,
                "current_grade4": float(item.current_grade4),
                "min_letter": item.min_letter,
                "min_grade4": _dec_or_none(item.min_grade4),
                "impact": float(item.impact),
                "needs_retake": item.needs_retake,
            }
            for item in outlook.items
        ],
        "max_gpa4_after_all_improvements": _dec_or_none(outlook.max_gpa4_after_all_improvements),
        "notes": list(outlook.notes),
    }


def _serialize_gpa_gates(
    program_id: str,
    current_gpa4: Decimal | None,
    *,
    thesis_min_gpa4: Decimal | None = None,
) -> dict[str, dict[str, Any]]:
    serialized: dict[str, dict[str, Any]] = {}
    for gate_name, gate in gpa_gates(program_id).items():
        if gate.gate_kind == "thesis" and thesis_min_gpa4 is not None:
            effective_min = thesis_min_gpa4
            user_configured = True
        else:
            effective_min = gate.min_gpa4
            user_configured = False
        serialized[gate_name] = {
            **gpa_gate_view(gate, min_gpa4=effective_min, user_configured=user_configured),
            "status": gate_status(current_gpa4, effective_min, verified=gate.verified),
        }
    return serialized


@router.get("/me/academic-progress")
async def progress(request: Request):
    await session(request)
    query = parse_query(request)
    catalog, context = await resolve_context(request, query)
    passed = ready(context)
    result = calculate_progress(catalog, passed, query.selected_track_id,
                                query.selected_graduation_path_id)
    return {"context_revision": context["revision"], "progress": result,
            "gpa": None, "gpa_source": "portal_only"}


@router.get("/me/gpa-outlook")
async def gpa_outlook_endpoint(request: Request):
    value = await session(request)
    query = parse_gpa_outlook_query(request)
    saved = await safe_call(store.profile, value.owner)
    catalog, context = await resolve_context(request, query, saved, source_session=value)
    passed = ready(context)
    if query.future_credits is not None:
        future_credits = query.future_credits
    else:
        prog = calculate_progress(
            catalog, passed, query.selected_track_id, query.selected_graduation_path_id
        )
        future_credits = max(0, int(prog.total.remaining_credits or 0))
    attempts = _gpa_attempts_from_snapshot(saved.get("snapshot"), catalog)
    try:
        ledger = build_ledger(attempts, future_credits=future_credits)
        outlook = solve_outlook(ledger, query.target, improve_failed=query.improve_failed)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    return {
        "context_revision": context["revision"],
        "outlook": _serialize_outlook(outlook),
        "gates": _serialize_gpa_gates(
            catalog.program.program_id,
            outlook.current_gpa4,
            thesis_min_gpa4=query.thesis_min_gpa4,
        ),
        "policy_version": GPA_GATE_POLICY_VERSION,
    }


@router.post("/me/gpa-what-if")
async def gpa_what_if_endpoint(request: Request):
    value = await session(request)
    body = await parse_gpa_what_if_body(request)
    saved = await safe_call(store.profile, value.owner)
    catalog, context = await resolve_context(request, body, saved, source_session=value)
    passed = ready(context, body.expected_revision)
    if body.expected_revision is None:
        raise HTTPException(409, "context_revision_required")
    if body.future_credits is not None:
        future_credits = body.future_credits
    else:
        prog = calculate_progress(
            catalog, passed, body.selected_track_id, body.selected_graduation_path_id
        )
        future_credits = max(0, int(prog.total.remaining_credits or 0))
    attempts = _gpa_attempts_from_snapshot(saved.get("snapshot"), catalog)
    snapshot_codes = {
        str(row.get("code") or "").strip().upper()
        for row in ((saved.get("snapshot") or {}).get("attempts") or [])
        if isinstance(row, dict) and str(row.get("code") or "").strip()
    } | {attempt.code for attempt in attempts}
    seen_pinned: set[str] = set()
    pinned_items: list[GpaAttempt] = []
    for item in body.future_pinned:
        code = item.code.strip().upper()
        if not code:
            raise HTTPException(422, "future_pinned_code_invalid")
        if code in seen_pinned:
            raise HTTPException(422, "future_pinned_duplicate_course")
        if code in snapshot_codes:
            raise HTTPException(422, "future_pinned_existing_course")
        seen_pinned.add(code)
        letter = item.letter.strip().upper()
        pinned_items.append(
            GpaAttempt(
                code=code,
                name=item.name.strip() or code,
                credits=item.credits,
                letter=letter,
                grade4_units=LETTER_UNITS.get(letter),
            )
        )
    pinned = tuple(pinned_items)
    try:
        outlook = gpa_what_if(
            attempts,
            target=body.target,
            assumptions=body.assumptions,
            future_credits=future_credits,
            future_pinned=pinned,
            improve_failed=body.improve_failed,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    return {
        "context_revision": context["revision"],
        "outlook": _serialize_outlook(outlook),
        "gates": _serialize_gpa_gates(
            catalog.program.program_id,
            outlook.current_gpa4,
            thesis_min_gpa4=body.thesis_min_gpa4,
        ),
        "policy_version": GPA_GATE_POLICY_VERSION,
    }


_DEFAULT_VARIANT_WEIGHTS: dict[str, RankingWeights] = {
    "balanced": RankingWeights(
        topic=0.245, keyword=0.14, course_type=0.245, workload=0.07,
        orientation=0.1, difficulty=0.1, career=0.1,
    ),
    "graduation": RankingWeights(
        topic=0.05, keyword=0.05, course_type=0.78, workload=0.03,
        orientation=0.03, difficulty=0.03, career=0.03,
    ),
    "direction": RankingWeights(
        topic=0.455, keyword=0.175, course_type=0.035, workload=0.035,
        orientation=0.1, difficulty=0.1, career=0.1,
    ),
}


def _dedupe_codes(codes: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for code in codes:
        norm = str(code or "").strip().upper()
        if norm and norm not in seen:
            seen.add(norm)
            result.append(norm)
    return result


async def _operation_with_saved(
    request: Request,
    *,
    model_cls: type[AcademicOperation] = AcademicOperation,
):
    value = await session(request)
    query = await _parse_operation_model(request, model_cls)
    saved = await safe_call(store.profile, value.owner)
    catalog, context = await resolve_context(request, query, saved, source_session=value)
    passed = ready(context, query.expected_revision)
    if query.expected_revision is None:
        raise HTTPException(409, "context_revision_required")
    return query, catalog, context, passed, saved


async def operation(request: Request):
    query, catalog, context, passed, _ = await _operation_with_saved(request)
    return query, catalog, context, passed


async def _resolve_student_enhancements(
    request: Request,
    query: AcademicOperation,
    catalog: Any,
    context: dict,
    passed: set[str],
    saved: dict,
    value: Any = None,
) -> dict[str, Any]:
    del passed
    extra_warnings: list[str] = []
    in_progress = _dedupe_codes(query.in_progress_course_codes)
    seen_in_progress = set(in_progress)

    if query.base_plan_ids:
        principal = await require_account(request)
        saved_plans = await auth_call(plans.list_plans, principal)
        requested_ids = {str(pid).strip() for pid in query.base_plan_ids if str(pid).strip()}
        matched_needs_review = False
        for plan in saved_plans:
            if (
                str(plan.get("id")) in requested_ids
                and plan.get("program_id") == catalog.program.program_id
            ):
                for code in plan.get("course_codes") or []:
                    norm = str(code or "").strip().upper()
                    if norm and norm not in seen_in_progress:
                        seen_in_progress.add(norm)
                        in_progress.append(norm)
                if plan.get("needs_review"):
                    matched_needs_review = True
        if matched_needs_review:
            extra_warnings.append(
                "One or more selected base semester plans need review because academic data changed."
                if query.language == "en"
                else "Một số kế hoạch học kỳ dùng làm môn đang học đã được đánh dấu cần rà soát do dữ liệu học vụ thay đổi."
            )

    improvement: list[str] = []
    if query.include_improvements or query.improvement_course_codes:
        attempts = _gpa_attempts_from_snapshot(saved.get("snapshot"), catalog)
        ledger = build_ledger(attempts)
        catalog_codes = {course.code.upper(): course.code for course in catalog.courses}
        improvable: list[str] = []
        seen_improvable: set[str] = set()
        for attempt in ledger.improvable_attempts:
            code_upper = attempt.code.upper()
            if (
                attempt.letter in {"D", "D+"}
                and code_upper in catalog_codes
                and code_upper not in seen_improvable
            ):
                seen_improvable.add(code_upper)
                improvable.append(catalog_codes[code_upper])
        if query.improvement_course_codes:
            requested_imp = set(_dedupe_codes(query.improvement_course_codes))
            improvement = [code for code in improvable if code.upper() in requested_imp]
        else:
            improvement = improvable

    effective_form_input = query.form_input
    effective_goal = query.goal
    if query.use_shared_intent:
        if value is None:
            value = await session(request)
        shared = study_intent_state.read_shared(value, context["revision"])
        if shared is not None:
            shared_state = shared["state"]
            shared_values = shared_state.values or {}
            question_fields = {
                q.split(":", 1)[0].strip()
                for q in (shared_state.questions or [])
                if ":" in q
            }
            base_values = (
                effective_form_input.values.model_dump()
                if effective_form_input is not None
                else FormValues().model_dump()
            )
            explicit_fields = (
                list(effective_form_input.explicit_fields)
                if effective_form_input is not None
                else []
            )
            explicit_set = set(explicit_fields)
            merged_values = dict(base_values)
            shared_target_applied = False
            for field in FormValues.model_fields:
                if field in explicit_set or field in question_fields:
                    continue
                candidate = shared_values.get(field)
                if candidate is None or candidate == []:
                    continue
                if field == "interest_topics":
                    if isinstance(candidate, list):
                        combined = [
                            item
                            for item in [*(merged_values.get("interest_topics") or []), *candidate]
                            if isinstance(item, str) and item.strip()
                        ]
                        merged_values["interest_topics"] = list(dict.fromkeys(combined))[:20]
                    continue
                if field == "target_credits" and "workload" in explicit_set:
                    explicit_workload = merged_values.get("workload")
                    if explicit_workload in WORKLOAD_RANGES and isinstance(candidate, int):
                        low, high = WORKLOAD_RANGES[explicit_workload]
                        if not (low <= candidate <= high):
                            continue
                if field == "workload" and "target_credits" in explicit_set:
                    explicit_credits = merged_values.get("target_credits")
                    if candidate in WORKLOAD_RANGES and isinstance(explicit_credits, int):
                        low, high = WORKLOAD_RANGES[candidate]
                        if not (low <= explicit_credits <= high):
                            continue
                merged_values[field] = candidate
                if field == "target_credits":
                    shared_target_applied = True
            if (
                shared_target_applied
                and "workload" not in explicit_set
                and merged_values.get("workload") in WORKLOAD_RANGES
                and isinstance(merged_values.get("target_credits"), int)
            ):
                low, high = WORKLOAD_RANGES[merged_values["workload"]]
                if not (low <= merged_values["target_credits"] <= high):
                    merged_values["workload"] = None
            try:
                validated = FormValues.model_validate(merged_values)
                effective_form_input = FormInput(
                    values=validated,
                    explicit_fields=explicit_fields,
                )
            except ValidationError:
                pass
            if not effective_goal.strip():
                career_paths = shared_values.get("career_paths")
                if isinstance(career_paths, list):
                    labels = [
                        item.strip().replace("_", " ")
                        for item in career_paths
                        if isinstance(item, str) and item.strip()
                    ]
                    if labels:
                        effective_goal = ", ".join(dict.fromkeys(labels))[:500]

    return {
        "in_progress": in_progress,
        "improvement": improvement,
        "goal": effective_goal,
        "form_input": effective_form_input,
        "extra_warnings": extra_warnings,
    }


def _build_recommendation_request(
    query: AcademicOperation,
    catalog: Any,
    passed: set[str],
    failed_codes: list[str],
    enhancements: dict[str, Any],
) -> RecommendationRequest:
    return RecommendationRequest(
        **query.model_dump(include={
            "max_credits", "credit_tolerance", "target_remaining_terms",
            "limit", "selected_track_id", "selected_graduation_path_id",
            "preference", "ranking_weights", "include_narrative",
            "thesis_min_gpa4", "allow_co_enrollment",
            "include_improvements", "language", "required_first", "solo_thesis",
            "wide_credit_range",
        }),
        goal=enhancements["goal"],
        form_input=enhancements["form_input"],
        program_id=catalog.program.program_id,
        passed_course_codes=sorted(passed),
        failed_course_codes=failed_codes,
        in_progress_course_codes=enhancements["in_progress"],
        improvement_course_codes=enhancements["improvement"],
        pinned_course_codes=_dedupe_codes(query.pinned_course_codes),
        excluded_course_codes=_dedupe_codes(query.excluded_course_codes),
    )


@router.post("/me/recommendations", dependencies=RECOMMENDATION_SWITCH)
@measured_consultation('recommendation')
async def recommendations(request: Request):
    query, catalog, context, passed, saved = await _operation_with_saved(request)
    value = await session(request) if query.use_shared_intent else None
    enhancements = await _resolve_student_enhancements(
        request, query, catalog, context, passed, saved, value
    )
    failed_codes = sorted(
        outcome["code"] for outcome in context.get("outcomes", [])
        if outcome.get("state") == "not_completed"
    )
    cumulative_gpa4 = _extract_official_gpa4(saved.get("snapshot"))
    internal = _build_recommendation_request(
        query, catalog, passed, failed_codes, enhancements
    )
    extractor, _ = configured_adapters(catalog)
    # Chỉ chatbot gửi solo_thesis; các trang khác giữ nguyên kết quả.
    options = {}
    if internal.solo_thesis:
        options["study_together"] = recommendation_service.StudyTogether(
            partial(study_ahead.studied_together, cumulative_gpa4=cumulative_gpa4),
            study_ahead.waiting_courses,
        )
    result = await asyncio.to_thread(
        recommend,
        catalog,
        internal,
        preference_extractor=extractor,
        llm_ranker=None,
        cumulative_gpa4=cumulative_gpa4,
        **options,
    )
    await ensure_current(request, query, context)
    principal = await require_account(request)
    await record_activity_safely(principal['account_id'], 'recommendation')
    metrics_recorder.record_recommendation(
        [(item.code, item.score) for item in result.recommendations],
        [item.fit_reason for item in result.recommendations],
    )
    payload = result.model_dump(mode="json")
    if enhancements["extra_warnings"]:
        payload["warnings"] = list(dict.fromkeys([*enhancements["extra_warnings"], *payload["warnings"]]))
    return {**payload, "context_revision": context["revision"],
            "in_progress_course_codes": internal.in_progress_course_codes}


@router.post("/me/recommendations/variants", dependencies=RECOMMENDATION_SWITCH)
@measured_consultation('recommendation')
async def recommendations_variants(request: Request):
    query, catalog, context, passed, saved = await _operation_with_saved(
        request, model_cls=VariantsOperation
    )
    value = await session(request) if query.use_shared_intent else None
    enhancements = await _resolve_student_enhancements(
        request, query, catalog, context, passed, saved, value
    )
    failed_codes = sorted(
        outcome["code"] for outcome in context.get("outcomes", [])
        if outcome.get("state") == "not_completed"
    )
    cumulative_gpa4 = _extract_official_gpa4(saved.get("snapshot"))
    internal = _build_recommendation_request(
        query, catalog, passed, failed_codes, enhancements
    )
    variant_weights = (
        dict(query.variants)
        if query.variants is not None
        else {name: weights.model_copy() for name, weights in _DEFAULT_VARIANT_WEIGHTS.items()}
    )
    extractor, _ = configured_adapters(catalog)
    variants_fn = recommend_variants or getattr(recommendation_service, "recommend_variants", None)
    if variants_fn is None:
        raise HTTPException(503, "recommendation_variants_unavailable")
    try:
        results = await asyncio.to_thread(
            variants_fn,
            catalog,
            internal,
            variant_weights,
            primary_variant=query.primary_variant,
            preference_extractor=extractor,
            plan_explainer=None,
            cumulative_gpa4=cumulative_gpa4,
        )
    except ValueError:
        raise HTTPException(422, "invalid_academic_request") from None
    await ensure_current(request, query, context)
    principal = await require_account(request)
    await record_activity_safely(principal['account_id'], 'recommendation')
    primary_result = results.get(query.primary_variant) or next(iter(results.values()), None)
    if primary_result is not None:
        metrics_recorder.record_recommendation(
            [(item.code, item.score) for item in primary_result.recommendations],
            [item.fit_reason for item in primary_result.recommendations],
        )
    variants_payload: dict[str, Any] = {}
    for name, variant_result in results.items():
        item_payload = variant_result.model_dump(mode="json")
        if enhancements["extra_warnings"]:
            item_payload["warnings"] = list(dict.fromkeys([*enhancements["extra_warnings"], *item_payload["warnings"]]))
        variants_payload[name] = item_payload
    return {"context_revision": context["revision"], "variants": variants_payload,
            "in_progress_course_codes": internal.in_progress_course_codes}


@router.post("/me/recommendations/explain", dependencies=RECOMMENDATION_SWITCH)
async def recommendations_explain(request: Request):
    query, catalog, context, passed, saved = await _operation_with_saved(
        request, model_cls=ExplainOperation
    )
    selected_codes = _dedupe_codes(query.course_codes)
    if not selected_codes:
        raise HTTPException(422, "invalid_academic_request")
    value = await session(request) if query.use_shared_intent else None
    enhancements = await _resolve_student_enhancements(
        request, query, catalog, context, passed, saved, value
    )
    failed_codes = sorted(
        outcome["code"] for outcome in context.get("outcomes", [])
        if outcome.get("state") == "not_completed"
    )
    cumulative_gpa4 = _extract_official_gpa4(saved.get("snapshot"))
    internal = _build_recommendation_request(
        query, catalog, passed, failed_codes, enhancements
    )
    extractor, _ = configured_adapters(catalog)
    explain_fn = explain_selected_bundle or getattr(
        recommendation_service, "explain_selected_bundle", None
    )
    if explain_fn is None:
        raise HTTPException(503, "recommendation_explain_unavailable")
    try:
        explanation = await asyncio.to_thread(
            explain_fn,
            catalog,
            internal,
            selected_codes,
            preference_extractor=extractor,
            plan_explainer=None,
            cumulative_gpa4=cumulative_gpa4,
        )
    except ValueError:
        raise HTTPException(422, "invalid_academic_request") from None
    await ensure_current(request, query, context)
    return {
        "context_revision": context["revision"],
        "plan_explanation": explanation.model_dump(mode="json"),
    }


@router.post("/me/recommendations/alternatives", dependencies=RECOMMENDATION_SWITCH)
async def recommendations_alternatives(request: Request):
    query, catalog, context, passed, saved = await _operation_with_saved(
        request, model_cls=AlternativesOperation
    )
    value = await session(request) if query.use_shared_intent else None
    enhancements = await _resolve_student_enhancements(
        request, query, catalog, context, passed, saved, value
    )
    failed_codes = sorted(
        outcome["code"] for outcome in context.get("outcomes", [])
        if outcome.get("state") == "not_completed"
    )
    cumulative_gpa4 = _extract_official_gpa4(saved.get("snapshot"))
    internal = _build_recommendation_request(
        query, catalog, passed, failed_codes, enhancements
    )
    extractor, _ = configured_adapters(catalog)
    if recommend_alternatives is None:
        raise HTTPException(503, "recommendation_alternatives_unavailable")
    replace_code = (
        query.replace_code.strip().upper() if query.replace_code is not None else None
    )
    try:
        alternatives = await asyncio.to_thread(
            recommend_alternatives,
            catalog,
            internal,
            _dedupe_codes(query.course_codes),
            replace_code=replace_code,
            fill_credits=query.fill_credits,
            count=query.count,
            preference_extractor=extractor,
            cumulative_gpa4=cumulative_gpa4,
        )
    except ValueError:
        raise HTTPException(422, "invalid_academic_request") from None
    await ensure_current(request, query, context)
    return {
        "context_revision": context["revision"],
        "alternatives": [item.model_dump(mode="json") for item in alternatives],
    }


@router.get("/me/study-intent")
async def get_study_intent(request: Request):
    value = await session(request)
    query = parse_query(request)
    saved = await safe_call(store.profile, value.owner)
    _, context = await resolve_context(request, query, saved, source_session=value)
    if context["status"] != "ready":
        return {"context_revision": context["revision"], "shared_intent": None}
    ready(context, None)
    shared = study_intent_state.read_shared(value, context["revision"])
    if shared is None:
        return {"context_revision": context["revision"], "shared_intent": None}
    return {
        "context_revision": context["revision"],
        "shared_intent": {
            "version": shared["version"],
            "state": shared["state"].model_dump(mode="json"),
        },
    }


@router.post("/me/recommendations/what-if", dependencies=RECOMMENDATION_SWITCH)
async def what_if(request: Request):
    # A ready context alone is not a baseline. No fabricated what-if comparison.
    await operation(request)
    raise HTTPException(409, "academic_baseline_not_available")


@router.post("/me/advisor/chat", dependencies=RECOMMENDATION_SWITCH)
async def advisor(request: Request):
    query, catalog, context, passed = await operation(request)
    if not query.message.strip():
        raise HTTPException(422, "academic_message_required")
    value = await session(request)
    # Session identity already binds account/owner. Revision also binds selection/source.
    key = context["revision"]
    try:
        version, previous = study_intent_state.begin(value, key,
            expected_version=query.intent_version, reset=query.reset_intent,
            has_history=bool(query.history))
    except study_intent_state.IntentStateConflict:
        raise HTTPException(409, "intent_version_changed") from None
    extractor = None
    if not check_scope_guardrails(query.message)[0]:
        extractor, _ = configured_adapters(catalog)
    resolved = await asyncio.to_thread(resolve_study_intent, query.message, catalog,
        form_input=query.form_input, previous_state=previous, extractor=extractor,
        max_credits=30, max_courses=20)
    internal = AdvisorRequest(program_id=catalog.program.program_id, message=query.message,
        history=query.history, passed_course_codes=sorted(passed), form_input=query.form_input,
        selected_track_id=query.selected_track_id,
        selected_graduation_path_id=query.selected_graduation_path_id)
    result = await asyncio.to_thread(chat_advisor, catalog, internal, resolved_intent=resolved)
    await ensure_current(request, query, context)
    if not result.is_guardrail_triggered:
        try:
            result.intent_version = study_intent_state.commit(value, key, version, resolved.state)
        except study_intent_state.IntentStateConflict:
            raise HTTPException(409, "intent_version_changed") from None
    principal = await require_account(request)
    await record_activity_safely(principal['account_id'], 'advisor')
    return {**result.model_dump(mode="json"), "context_revision": context["revision"]}


class SemesterPlanInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=100)
    academic_year_start: int = Field(ge=2000, le=2100, strict=True)
    semester: int = Field(ge=1, le=3, strict=True)
    max_credits: int = Field(default=20, ge=1, le=30, strict=True)
    selected_track_id: str | None = Field(default=None, max_length=100)
    selected_graduation_path_id: str | None = Field(default=None, max_length=100)
    course_codes: list[str] = Field(max_length=100)
    in_progress_course_codes: list[str] = Field(default_factory=list, max_length=30)
    expected_basis: str = Field(pattern=r'^[a-f0-9]{64}$')
    expected_version: int | None = Field(default=None, ge=1, strict=True)


async def plan_body(request):
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > 16384:
            raise HTTPException(413, 'invalid_semester_plan')
    try:
        return SemesterPlanInput.model_validate_json(raw)
    except ValueError:
        raise HTTPException(422, 'invalid_semester_plan') from None


@router.get('/me/semester-plans')
async def semester_plans(request: Request):
    principal = await require_account(request)
    return {'plans': await auth_call(plans.list_plans, principal)}


@router.post('/me/semester-plans', status_code=201)
async def semester_plan_create(request: Request):
    value = await session(request)
    body = await plan_body(request)
    if body.expected_version is not None:
        raise HTTPException(422, 'invalid_semester_plan')
    return await auth_call(plans.save_plan, value, body)


@router.put('/me/semester-plans/{plan_id}')
async def semester_plan_update(plan_id: UUID, request: Request):
    value = await session(request)
    body = await plan_body(request)
    if body.expected_version is None:
        raise HTTPException(422, 'semester_plan_version_required')
    return await auth_call(plans.save_plan, value, body, plan_id)


@router.delete('/me/semester-plans/{plan_id}')
async def semester_plan_delete(plan_id: UUID, request: Request):
    principal = await require_account(request)
    raw = request.query_params.get('expected_version', '')
    if not raw.isdigit() or int(raw) < 1 or len(raw) > 10:
        raise HTTPException(422, 'semester_plan_version_required')
    await auth_call(plans.delete_plan, principal, plan_id, int(raw))
    return {'deleted': True}


@router.get('/academic/announcements')
async def list_active_announcements(
    request: Request,
    response: Response,
    audience: str | None = None,
) -> list[dict[str, Any]]:
    """Return active published academic announcements with valid attributable source."""
    response.headers["Cache-Control"] = "private, no-store"
    principal = await optional_account(request)

    if audience is not None and audience not in {'all', 'students', 'faculty'}:
        raise HTTPException(400, 'invalid_audience')

    if audience is None:
        effective_audience = 'students' if (principal and principal.get('role') in {'student', 'admin'}) else 'all'
    else:
        effective_audience = audience

    if effective_audience == 'all':
        from app.announcements.service import get_public_announcements
        return get_public_announcements(audience='all')

    if not principal:
        raise HTTPException(401, 'authentication_required')

    role = principal.get('role')
    if effective_audience == 'students' and role in {'student', 'admin'}:
        from app.announcements.service import get_public_announcements
        return get_public_announcements(audience='students')

    if effective_audience == 'faculty':
        raise HTTPException(403, 'faculty_audience_forbidden')

    raise HTTPException(403, 'audience_forbidden')
