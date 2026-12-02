"""Source-owned course states and constrained views of independently resolved facts."""

from app.academic_context import AcademicContextError, require_ready
from app.models import Catalog, Course
from app.progress import calculate_progress, counts_toward_total
from app.rules import evaluate_eligibility


def _default_eligibility_basis(catalog: Catalog, course: Course) -> str | None:
    """Board defaults requested by the user; never evidence of completion."""
    if not counts_toward_total(catalog, course):
        return "excluded_from_total"
    if (not course.prerequisites and not course.external_prerequisite_codes
            and not any(course.prerequisite_variants)
            and course.prerequisite_status not in {"unknown", "conflict", "source_conflict"}):
        return "no_prerequisites"
    # The user also explicitly requested this internship on 2026-10-28.
    # Only called for courses already allowed by the prerequisite rule engine.
    if course.code == "MAT3374":
        return "requested_default"
    return None


def course_board(
    catalog: Catalog, context: dict, max_credits: int = 20,
    selected_track_id: str | None = None,
    selected_graduation_path_id: str | None = None,
) -> dict:
    passed = require_ready(context)
    outcomes = context.get("outcomes", [])
    failed = {
        outcome["code"] for outcome in outcomes
        if outcome.get("state") == "not_completed"
    }
    improvable = {
        outcome["code"] for outcome in outcomes
        if outcome.get("state") == "completed" and outcome.get("letter") in {"D", "D+"}
    } or None
    return _assemble_board(catalog, passed, context["revision"], max_credits,
                           selected_track_id, selected_graduation_path_id,
                           failed=failed, improvable=improvable)


def course_board_display(board: dict) -> dict:
    """Project the map without changing completed facts or plan eligibility.

    Excluded credits are omitted from all three columns. Planning-only review
    gates do not turn an otherwise eligible course red. Missing prerequisite
    AND/OR clauses are then followed through the available column. Display-only
    rows never become completed facts or permission to save a same-term bundle.
    """
    if not board.get("courses"):
        return board
    rows = {state: [{**row} for row in courses if row["counted_in_total"]]
            for state, courses in board["courses"].items()}
    available = {row["code"] for row in rows["eligible"]}
    pending = {item["code"] for item in board.get("review_items", [])
               if item["state"] == "unresolved"}
    plannable = {
        row["code"]
        for row in rows["eligible"]
        if board.get("can_plan") is not False
        and row.get("planning_eligible", True)
        and not row.get("result_pending")
        and row["code"] not in pending
    }
    kept = []
    for row in rows["blocked"]:
        # These rows passed the source/prerequisite/track/quota rule engine and
        # were moved only by reviewed_course_board's planning/outcome gate.
        # Restore them BEFORE walking the graph so dependents can use them.
        if row["reasons"] and all(reason["kind"] == "academic_review_required"
                                  for reason in row["reasons"]):
            rows["eligible"].append({**row, "reasons": [], "suggested": False,
                                     "eligibility_basis": "completed_prerequisites",
                                     "planning_eligible": False,
                                     "result_pending": row["code"] in pending})
            available.add(row["code"])
        else:
            kept.append(row)
    rows["blocked"] = kept
    while True:
        remaining, promoted = [], []
        for row in rows["blocked"]:
            reasons = row["reasons"]
            clauses = [clause for reason in reasons
                       for clause in reason.get("missing_prerequisites", [])]
            if (reasons and all(reason["kind"] == "missing_prerequisites" for reason in reasons)
                    and clauses and all(any(code in available for code in clause)
                                        for clause in clauses)):
                can_coplan = (
                    board.get("can_plan") is not False
                    and row["code"] not in pending
                    and not row.get("result_pending")
                    and all(any(code in plannable for code in clause) for clause in clauses)
                )
                promoted.append({**row, "reasons": [], "suggested": False,
                                 "eligibility_basis": "available_prerequisites",
                                 "planning_eligible": can_coplan,
                                 "result_pending": row["code"] in pending,
                                 "prerequisite_clauses": clauses})
            else:
                remaining.append(row)
        if not promoted:
            break
        rows["eligible"].extend(promoted)
        rows["blocked"] = remaining
        available.update(row["code"] for row in promoted)
        plannable.update(row["code"] for row in promoted if row["planning_eligible"])
    rows["eligible"].sort(key=lambda row: (
        row["requirement_type"] not in {"required", "required_excluded"}, row["code"]))
    result = {**board, "courses": rows}
    if board.get("plan"):
        # Hidden courses must not consume the budget or elective quota before
        # visible courses are considered. Reachable follow-ups remain view-only.
        codes, total, used = [], 0, {}
        for row in rows["eligible"]:
            groups = [group for group in row["groups"] if group["required_credits"] is not None]
            row["suggested"] = False
            if (board.get("can_plan") is False or not row.get("planning_eligible", True)
                    or row.get("eligibility_basis") == "available_prerequisites"
                    or total + row["credits"] > board["plan"]["max_credits"]
                    or (groups and all(group["earned_credits"] + used.get(group["id"], 0)
                                       >= group["required_credits"] for group in groups))):
                continue
            row["suggested"] = True
            codes.append(row["code"])
            total += row["credits"]
            for group in groups:
                used[group["id"]] = used.get(group["id"], 0) + row["credits"]
        result["plan"] = {**board["plan"], "course_codes": codes,
                          "suggested_credits": total}
    return result


def _assemble_board(catalog: Catalog, passed: set[str], context_revision: str,
                    max_credits: int, selected_track_id: str | None,
                    selected_graduation_path_id: str | None,
                    preview_unverified_metadata: bool = False,
                    failed: set[str] | None = None,
                    improvable: set[str] | None = None) -> dict:
    failed_set = set(failed or ())
    improvable_set = set(improvable or ())
    eligibility = evaluate_eligibility(
        catalog, passed, max_credits=30, selected_track_id=selected_track_id,
        selected_graduation_path_id=selected_graduation_path_id,
        preview_unverified_metadata=preview_unverified_metadata,
    )
    progress = calculate_progress(catalog, passed, selected_track_id, selected_graduation_path_id)
    groups = {group.id: group for group in progress.choice_groups}
    used = {group.id: group.earned_credits for group in progress.choice_groups}
    blocked = {course.code: course for course in eligibility.blocked_courses}
    eligible = {course.code for course in eligibility.eligible_courses}
    rows: dict[str, list[dict]] = {"completed": [], "eligible": [], "blocked": []}
    # Eligibility remains independent of the semester budget. The budget only
    # limits the suggested bundle, never turns an otherwise eligible course red.
    ordered = sorted(catalog.courses, key=lambda course: (
        course.requirement_type not in {"required", "required_excluded"}, course.code,
    ))
    suggested: list[str] = []
    suggested_credits = 0
    for course in ordered:
        state = "completed" if course.code in passed else (
            "eligible" if course.code in eligible else "blocked"
        )
        memberships = [groups[key] for key in course.choice_group_ids if key in groups]
        item = {
            "code": course.code, "name": course.name, "name_en": course.name_en,
            "credits": course.credits, "requirement_type": course.requirement_type,
            "counted_in_total": counts_toward_total(catalog, course),
            "groups": [group.model_dump(mode="json") for group in memberships],
            "reasons": [reason.model_dump(mode="json")
                        for reason in blocked[course.code].reasons] if state == "blocked" else [],
            "eligibility_basis": _default_eligibility_basis(catalog, course)
            if state == "eligible" else None,
            "is_retake": state == "eligible" and course.code in failed_set,
            "is_improvable": state == "completed" and course.code in improvable_set,
            "suggested": False,
        }
        if (state == "eligible" and suggested_credits + course.credits <= max_credits
                and (not memberships or any(
                    used[group.id] < group.required_credits for group in memberships))):
            item["suggested"] = True
            suggested.append(course.code)
            suggested_credits += course.credits
            for group in memberships:
                used[group.id] += course.credits
        rows[state].append(item)
    return {
        "status": "ready", "context_revision": context_revision,
        "program_id": catalog.program.program_id, "program_name": catalog.program.name,
        "catalog_status": catalog.program.catalog_status, "blocking_reasons": [],
        "courses": rows, "progress": progress.model_dump(mode="json"),
        "plan": {"max_credits": max_credits, "suggested_credits": suggested_credits,
                 "course_codes": suggested, "offering_status": "unknown"},
    }


def reviewed_course_board(catalog: Catalog, context: dict, max_credits: int = 20,
                         selected_track_id: str | None = None,
                         selected_graduation_path_id: str | None = None,
                         selection_blockers: list[str] | None = None) -> dict:
    """View independently resolved courses while keeping strict academic APIs gated.

    Requires complete collection, valid program binding and applicable policy.
    Unresolved courses cannot satisfy prerequisites. Otherwise eligible courses
    without prerequisites, excluded from earned credits or explicitly requested
    by the user remain available when their own outcome still needs review.
    Any out-of-catalog code pauses the entire bundle until equivalence is reviewed.
    Unverified metadata can be previewed here, but always pauses plan selection.
    """
    allowed = {
        "catalog_unverified", "course_source_unverified", "prerequisite_unverified",
        "course_outcomes_unresolved", "program_rules_review_required",
    }
    if set(context.get("blocking_reasons", [])) - allowed:
        raise AcademicContextError("academic_context_not_ready")
    if context.get("status") not in {"ready", "needs_policy_review"}:
        raise AcademicContextError("academic_context_not_ready")
    completed = {outcome["code"] for outcome in context["outcomes"]
                 if outcome["state"] == "completed"}
    failed = {outcome["code"] for outcome in context["outcomes"]
              if outcome["state"] == "not_completed"}
    improvable = {outcome["code"] for outcome in context["outcomes"]
                  if outcome["state"] == "completed"
                  and outcome.get("letter") in {"D", "D+"}} or None
    unresolved = {outcome["code"] for outcome in context["outcomes"]
                  if outcome["state"] == "unresolved"}
    outside = any(outcome["state"] == "out_of_catalog" for outcome in context["outcomes"])
    preview_unverified_metadata = bool(
        set(context.get("blocking_reasons", []))
        & {"catalog_unverified", "course_source_unverified", "prerequisite_unverified"}
    )
    # A separate view calculation; the AcademicContext remains unready for the
    # strict recommendation/advisor/progress APIs. No readiness flag is changed.
    view = _assemble_board(catalog, completed, context["revision"], max_credits,
                           selected_track_id, selected_graduation_path_id,
                           preview_unverified_metadata=preview_unverified_metadata,
                           failed=failed, improvable=improvable)
    pause_plan = (outside or bool(selection_blockers)
                  or bool(getattr(catalog.program, "planning_blockers", []))
                  or preview_unverified_metadata)
    kept, moved = [], []
    for course in view["courses"]["eligible"]:
        course["result_pending"] = course["code"] in unresolved
        if (pause_plan or course["result_pending"]) and not course["eligibility_basis"]:
            course["suggested"] = False
            course["reasons"] = [{"kind": "academic_review_required",
                "message": "Kết quả hoặc lựa chọn chương trình cần được đối chiếu.",
                "missing_prerequisites": []}]
            moved.append(course)
        else:
            kept.append(course)
    view["courses"]["eligible"] = kept
    view["courses"]["blocked"].extend(moved)
    # Classification is independent of global planning gates. Defaults may stay
    # yellow while selections/outside mappings still pause the suggested bundle.
    selected, total, used = [], 0, {item.id: item.earned_credits for item in
        calculate_progress(catalog, completed, selected_track_id,
                           selected_graduation_path_id).choice_groups}
    for course in kept:
        course["suggested"] = False
        if (not pause_plan and total + course["credits"] <= max_credits
                and (not course["groups"] or any(
                used[group["id"]] < group["required_credits"] for group in course["groups"]))):
            course["suggested"] = True
            selected.append(course["code"])
            total += course["credits"]
            for group in course["groups"]:
                used[group["id"]] += course["credits"]
    view.update(status="partial", can_plan=not pause_plan, progress_is_lower_bound=True,
                blocking_reasons=[*context["blocking_reasons"], *(selection_blockers or [])],
                preview_only=preview_unverified_metadata,
                review_items=[outcome for outcome in context["outcomes"]
                              if outcome["state"] in {"unresolved", "out_of_catalog"}])
    view["plan"].update(course_codes=selected, suggested_credits=total)
    return view


def validate_plan_courses(board: dict, codes: list[str], budget: int) -> list[dict]:
    """Validate the whole bundle including acyclic same-term prerequisite co-enrollment."""
    if board.get('status') not in {'ready', 'partial'} or board.get('can_plan') is False:
        raise AcademicContextError('semester_plan_not_ready')
    if len(codes) != len(set(codes)):
        raise AcademicContextError('semester_plan_duplicate_course')
    pending = {
        item['code']
        for item in board.get('review_items', [])
        if item.get('state') == 'unresolved'
    }
    base_available: dict[str, dict] = {}
    co_eligible: dict[str, tuple[dict, list[list[str]]]] = {}
    for row in board['courses']['eligible']:
        if not row.get('planning_eligible', True):
            continue
        if row.get('eligibility_basis') == 'available_prerequisites':
            clauses = row.get('prerequisite_clauses') or []
            if (
                row.get('counted_in_total', True)
                and not row.get('result_pending')
                and row['code'] not in pending
                and clauses
            ):
                co_eligible[row['code']] = (row, clauses)
        else:
            base_available[row['code']] = row
    for row in board['courses'].get('blocked', []):
        if (
            row['code'] in base_available
            or row['code'] in co_eligible
            or not row.get('counted_in_total', True)
            or row.get('result_pending')
            or row['code'] in pending
        ):
            continue
        reasons = row.get('reasons') or []
        if not reasons or any(reason.get('kind') != 'missing_prerequisites' for reason in reasons):
            continue
        clauses = [
            clause
            for reason in reasons
            for clause in reason.get('missing_prerequisites', [])
        ]
        if clauses:
            co_eligible[row['code']] = (row, clauses)

    available = {**base_available, **{code: row for code, (row, _) in co_eligible.items()}}
    if set(codes) - available.keys():
        raise AcademicContextError('semester_plan_course_unavailable')

    reached = {
        code
        for code in codes
        if code in base_available
        and base_available[code].get('counted_in_total', True)
        and not base_available[code].get('result_pending')
        and code not in pending
    }
    co_pending = [code for code in codes if code in co_eligible]
    while co_pending:
        next_pending = []
        progressed = False
        for code in co_pending:
            _, clauses = co_eligible[code]
            if all(any(req in reached for req in clause) for clause in clauses):
                reached.add(code)
                progressed = True
            else:
                next_pending.append(code)
        if not progressed:
            raise AcademicContextError('semester_plan_course_unavailable')
        co_pending = next_pending

    selected, used = [], {}
    for code in codes:
        row = available[code]
        groups = [group for group in row['groups'] if group['required_credits'] is not None]
        if groups and all(group['earned_credits'] + used.get(group['id'], 0)
                          >= group['required_credits'] for group in groups):
            raise AcademicContextError('semester_plan_group_full')
        selected.append({key: row[key] for key in ('code', 'name', 'name_en', 'credits')})
        for group in groups:
            used[group['id']] = used.get(group['id'], 0) + row['credits']
    if sum(row['credits'] for row in selected) > budget:
        raise AcademicContextError('semester_plan_budget_exceeded')
    return selected
