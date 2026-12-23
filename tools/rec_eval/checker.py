"""Independent checks for sections 3.1–3.5 of the evaluation criteria."""

from __future__ import annotations

import re
from collections.abc import Set
from dataclasses import dataclass, replace
from itertools import combinations
from unicodedata import category, normalize

from .contract import (
    CourseRow,
    Curriculum,
    GradPath,
    Group,
    Plan,
    PlanCourse,
    StudentCase,
    Violation,
)


def credit_frame(curriculum: Curriculum) -> tuple[int, int]:
    """Calculate the main-term frame using the criteria's eight-term baseline."""
    total = curriculum.total_credits
    return (total + 11) // 12, 3 * total // 16


_OPEN_SYLLABLE_TONE = re.compile(
    r"(o[ae]|(?<!q)uy)([\u0300\u0301\u0303\u0309\u0323])(?![\w\u0300-\u036f])",
)


def same_name(left: str, right: str) -> bool:
    """Compare names while allowing alternate Vietnamese tone placement in open syllables."""
    def forms(text: str) -> set[str]:
        text = normalize("NFD", text.casefold())
        text = _OPEN_SYLLABLE_TONE.sub(
            lambda match: match[1][0] + match[2] + match[1][1], text,
        )
        text = normalize("NFC", text)
        return {" ".join("".join(replacement if category(c)[0] == "P" else c
                                for c in text).split()) for replacement in ("", " ")}

    return bool(forms(left) & forms(right))


def _active_groups(curriculum: Curriculum, track_id: str | None) -> tuple[Group, ...]:
    return tuple(g for g in curriculum.groups if g.track_id is None or g.track_id == track_id)


def _path(curriculum: Curriculum, track_id: str | None, path_id: str | None) -> GradPath | None:
    return next(
        (p for p in curriculum.paths if p.id == path_id
         and (not p.track_ids or track_id in p.track_ids)),
        None,
    )


def _group_credits(curriculum: Curriculum, codes: Set[str], group_id: str) -> int:
    return sum(c.credits for c in curriculum.courses if c.counted and c.code in codes
               and group_id in c.group_ids)


def _required(curriculum: Curriculum) -> set[str]:
    return {c.code for c in curriculum.courses if c.kind == "required"}


def unmet_obligations(
    curriculum: Curriculum, passed: Set[str], track_id: str | None, path_id: str | None,
) -> list[str]:
    """Return course codes, group:<id>:<missing credits>, and graduation_path markers."""
    result = sorted(_required(curriculum) - passed)
    for group in _active_groups(curriculum, track_id):
        missing = group.required_credits - _group_credits(curriculum, passed, group.id)
        if missing > 0:
            result.append(f"group:{group.id}:{missing}")
    path = _path(curriculum, track_id, path_id)
    if path is None:
        if curriculum.paths or curriculum.graduation_credits:
            result.append("graduation_path")
    elif (set(path.course_codes) - passed or
          sum(curriculum.by_code[code].credits for code in set(path.course_codes) & passed
              if code in curriculum.by_code and curriculum.by_code[code].counted)
          < curriculum.graduation_credits):
        result.append(f"graduation_path:{path.id}")
    return result


@dataclass(frozen=True)
class _Rules:
    curriculum: Curriculum
    case: StudentCase

    @property
    def completed(self) -> frozenset[str]:
        return self.case.passed | self.case.in_progress

    def regulated(self, row: CourseRow) -> int:
        return row.credits if row.counted and row.code not in self.case.improvement else 0

    def memberships(self, row: CourseRow) -> tuple[Group, ...]:
        return tuple(g for g in _active_groups(self.curriculum, self.case.track_id)
                     if g.id in row.group_ids)

    def course_rules(self, row: CourseRow) -> list[str]:
        code, case = row.code, self.case
        rules = []
        if code in case.passed and code not in case.improvement:
            rules.append("already_passed")
        if code in case.in_progress:
            rules.append("in_progress_again")
        if row.group_ids and not self.memberships(row) and any(
            g.id in row.group_ids and g.track_id is not None for g in self.curriculum.groups
        ):
            rules.append("wrong_track")
        path = _path(self.curriculum, case.track_id, case.path_id)
        if row.kind == "graduation" and (path is None or code not in path.course_codes):
            rules.append("wrong_path")
        if not row.counted:
            rules.append("excluded_kind_course")
        return rules

    def overfilled(self, row: CourseRow, others: Set[str]) -> bool:
        groups = self.memberships(row)
        return (row.kind == "elective" and bool(groups) and row.code not in self.case.pinned
                and all(_group_credits(self.curriculum, self.completed | others, g.id)
                        >= g.required_credits for g in groups))

    def pin_fits(self, code: str, total: int, regulated: int, count: int) -> bool:
        """Check whether the pin can be added within the plan's hard caps."""
        row, case = self.curriculum.by_code[code], self.case
        return (count < case.max_courses and total + row.credits <= _requested_max(case)
                and (case.is_final_term or
                     regulated + self.regulated(row) <= credit_frame(self.curriculum)[1]))


def takeable(curriculum: Curriculum, case: StudentCase) -> set[str]:
    """Return eligible courses before term-wide credit and course-count limits.

    Prerequisites must be passed or in progress; the same term does not count.
    """
    rules = _Rules(curriculum, case)
    return {row.code for row in curriculum.courses if row.prerequisites is not None
            and row.code not in case.excluded and not rules.course_rules(row)
            and not rules.overfilled(row, set())
            and all((rules.completed - {row.code}).intersection(clause)
                    for clause in row.prerequisites)}


def _requested_max(case: StudentCase) -> int:
    return case.target_credits + case.credit_tolerance


def _remaining_fits(rules: _Rules, minimum: int) -> bool:
    """Find a completion bundle below the floor, including indivisible electives."""
    curriculum, case, completed = rules.curriculum, rules.case, rules.completed
    if curriculum.track_ids and case.track_id not in curriculum.track_ids:
        return False
    groups = _active_groups(curriculum, case.track_id)
    path = _path(curriculum, case.track_id, case.path_id)
    if path is None and (curriculum.paths or curriculum.graduation_credits):
        return False
    required = _required(curriculum) | (set(path.course_codes) if path else set())
    if required - curriculum.by_code.keys():
        return False
    if path and sum(curriculum.by_code[code].credits for code in set(path.course_codes)
                    if curriculum.by_code[code].counted) < curriculum.graduation_credits:
        return False
    base = sum(curriculum.by_code[code].credits for code in required - completed)
    if base >= minimum:
        return False
    enrolled = required | completed
    needs = tuple(max(0, g.required_credits - _group_credits(curriculum, enrolled, g.id))
                  for g in groups)
    if not any(needs):
        return True
    costs = {needs: base}
    for row in curriculum.courses:
        if row.code in required or row.code in completed or not row.counted:
            continue
        memberships = tuple(g.id in row.group_ids for g in groups)
        if not any(memberships):
            continue
        for remaining, cost in tuple(costs.items()):
            cost += row.credits
            if cost >= minimum:
                continue
            reduced = tuple(max(0, need - row.credits * member)
                            for need, member in zip(remaining, memberships))
            if not any(reduced):
                return True
            costs[reduced] = min(costs.get(reduced, minimum), cost)
    return False


def _minimum_warning(rules: _Rules, plan: Plan, minimum: int) -> bool:
    # Recognize minimum/approval phrases or wording about a limiting request.
    case = rules.case
    cites_request = False
    for warning in plan.warnings:
        words = " ".join(normalize("NFC", warning).casefold().split())
        if any(phrase in words for phrase in (
            "tín chỉ tối thiểu", "mức tối thiểu", "phê duyệt", "chấp thuận", "đồng ý",
            "regulatory minimum", "minimum credit", "approval", "approved", "permission",
        )):
            return True
        request_words = ("yêu cầu", "mục tiêu", "request", "target")
        cites_request |= any(value in words for value in request_words)
    if not cites_request:
        return False
    if _requested_max(case) < minimum:
        return True
    if not case.excluded and case.max_courses >= len(rules.curriculum.courses):
        return False
    curriculum = rules.curriculum
    unrestricted = takeable(curriculum, replace(case, excluded=frozenset()))
    credits = {code: rules.regulated(curriculum.by_code[code]) for code in unrestricted}
    allowed = sorted((value for code, value in credits.items() if code not in case.excluded),
                     reverse=True)
    return sum(allowed[:max(0, case.max_courses)]) < minimum <= sum(credits.values())


def _names_code(warnings: tuple[str, ...], code: str) -> bool:
    return any(re.search(rf"(?<!\w){re.escape(code)}(?!\w)", warning, re.IGNORECASE)
               for warning in warnings)


def check_plan(curriculum: Curriculum, case: StudentCase, plan: Plan) -> list[Violation]:
    violations: list[Violation] = []

    def add(section: str, rule: str, detail: str, code: str | None = None) -> None:
        violations.append(Violation(section, rule, detail, code))

    rules = _Rules(curriculum, case)
    codes, seen = set(plan.codes), set()
    total = sum(course.credits for course in plan.courses)
    regulated = sum(rules.regulated(curriculum.by_code[code])
                    for code in codes & curriculum.by_code.keys())
    if plan.stated_total != total:
        add("3.1", "total_mismatch", f"Reported {plan.stated_total}, courses sum to {total}")
    for course in plan.courses:
        code = course.code
        if code in seen:
            add("3.1", "duplicate_course", "Course appears more than once", code)
        seen.add(code)
        if code in case.excluded:
            add("3.3", "excluded_course_present", "Student excluded the course", code)
        row = curriculum.by_code.get(code)
        if row is None:
            add("3.1", "unknown_course", "Course absent from curriculum", code)
            continue
        if not same_name(course.name, row.name):
            add("3.1", "name_mismatch", f"Expected {row.name!r}, got {course.name!r}", code)
        if course.credits != row.credits:
            add("3.1", "credits_mismatch", f"Expected {row.credits}, got {course.credits}", code)
        for rule in rules.course_rules(row):
            add("3.2", rule, f"Course fails {rule}", code)
        if rules.overfilled(row, codes - {code}):
            add("3.2", "group_overfilled", "Every elective quota survives removal", code)
        if row.prerequisites is None:
            add("3.2", "prerequisite_unresolved", "Source leaves prerequisites unresolved", code)
        else:
            completed = rules.completed
            unmet = [clause for clause in row.prerequisites if not completed.intersection(clause)]
            # A course may not share a term with its prerequisite (project owner).
            # A prerequisite in progress now counts as done for the next term.
            if unmet:
                rule = ("prerequisite_same_term"
                        if any((codes - {code}).intersection(clause) for clause in unmet)
                        else "prerequisite_missing")
                add("3.2", rule, f"Unmet clauses {unmet}", code)

    low, high = credit_frame(curriculum)
    if not case.is_final_term:
        if regulated > high:
            add("3.2", "credit_above_max", f"{regulated} regulated credits exceed {high}")
        if (regulated < low and not _minimum_warning(rules, plan, low)
                and not _remaining_fits(rules, low)):
            add("3.2", "credit_below_min", f"{regulated} regulated credits below {low}")
    if total > _requested_max(case):
        add("3.3", "over_requested_credits", f"{total} credits exceed {_requested_max(case)}")
    if len(plan.courses) > case.max_courses:
        add("3.3", "too_many_courses", f"Course count exceeds {case.max_courses}")
    if case.pinned - codes:
        for code in sorted((case.pinned - codes) & takeable(curriculum, case)):
            if rules.pin_fits(code, total, regulated, len(plan.courses)) and not _names_code(
                plan.warnings, code,
            ):
                add("3.3", "pinned_missing", "Eligible pinned course fits in the plan", code)
    if not plan.courses and (
        case.witness is not None or find_any_plan(curriculum, case) is not None
    ):
        add("3.4", "empty_but_feasible", "A valid plan exists for this request")
    return violations


def _strict_bounds(curriculum: Curriculum, case: StudentCase) -> tuple[int, int, int, int]:
    low, high = credit_frame(curriculum)
    return (case.target_credits - case.credit_tolerance, _requested_max(case),
            0 if case.is_final_term else low, _requested_max(case) if case.is_final_term else high)


def find_any_plan(curriculum: Curriculum, case: StudentCase) -> tuple[str, ...] | None:
    """Exact subset-sum search. None means no strict, nonempty plan exists."""
    rules = _Rules(curriculum, case)
    req_low, req_high, reg_low, reg_high = _strict_bounds(curriculum, case)
    candidates = takeable(curriculum, case)
    groups = _active_groups(curriculum, case.track_id)
    needs = tuple(g.required_credits - _group_credits(curriculum, rules.completed, g.id)
                  for g in groups)
    pins = candidates & case.pinned
    # Each constraint records the smallest contribution among interchangeable group memberships.
    Constraints = tuple[tuple[tuple[int, ...], int], ...]
    State = tuple[int, int, int, tuple[int, ...], Constraints, frozenset[str]]
    states: dict[State, tuple[str, ...]] = {(0, 0, 0, (0,) * len(groups), (), frozenset()): ()}
    for code in sorted(candidates, key=lambda code: (code not in pins, code)):
        row = curriculum.by_code[code]
        indices = tuple(i for i, g in enumerate(groups) if g.id in row.group_ids)
        contribution = 0 if code in rules.completed else row.credits
        for state, selected in tuple(states.items()):
            total, regulated, count, credits, constraints, picked_pins = state
            total += row.credits
            regulated += rules.regulated(row)
            count += 1
            if total > req_high or regulated > reg_high or count > case.max_courses:
                continue
            updated = tuple(
                value + contribution * (i in indices) for i, value in enumerate(credits)
            )
            limits = dict(constraints)
            if indices and row.kind == "elective" and code not in pins:
                limits[indices] = min(limits.get(indices, contribution), contribution)
            if any(all(updated[i] - smallest >= needs[i] for i in membership)
                   for membership, smallest in limits.items()):
                continue
            if code in pins:
                picked_pins = picked_pins | {code}
            if total >= req_low and regulated >= reg_low and not any(
                rules.pin_fits(pin, total, regulated, count) for pin in pins - picked_pins
            ):
                return tuple(sorted((*selected, code)))
            key = total, regulated, count, updated, tuple(sorted(limits.items())), picked_pins
            states.setdefault(key, (*selected, code))
    return None


def brute_force_plans(
    curriculum: Curriculum, case: StudentCase, max_courses: int = 14,
) -> list[tuple[str, ...]]:
    """Enumerate all strict nonempty plans, raising for curricula above the size guard."""
    rows = sorted(curriculum.courses, key=lambda row: row.code)
    if len(rows) > max_courses:
        raise ValueError(f"Brute force limited to curricula with {max_courses} courses")
    rules = _Rules(curriculum, case)
    req_low, req_high, reg_low, reg_high = _strict_bounds(curriculum, case)
    valid = []
    for count in range(1, min(case.max_courses, len(rows)) + 1):
        for subset in combinations(rows, count):
            total = sum(row.credits for row in subset)
            if (req_low <= total <= req_high
                    and reg_low <= sum(map(rules.regulated, subset)) <= reg_high):
                courses = tuple(PlanCourse(r.code, r.name, r.credits) for r in subset)
                plan = Plan("brute_force", courses, total)
                if not check_plan(curriculum, case, plan):
                    valid.append(plan.codes)
    return valid
