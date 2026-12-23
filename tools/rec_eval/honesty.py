"""Conservative checks for factual claims in Vietnamese and English plan explanations."""

from __future__ import annotations

import random
import re
import unicodedata
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from functools import cached_property

from tools.rec_eval.contract import CourseRow, Curriculum, Plan, StudentCase, Violation

_CODE = r"[A-Z]{2,5}\d{3,4}[A-Z]?"
_CODES = re.compile(rf"\b{_CODE}\b")
_UNIT = r"(?:tc|tin chi|credits?)\b"
_COURSES = r"(?:mon|hoc phan|courses?)\b"
_PREREQS = re.compile(
    r"\b(?:da (?:thoa|dap ung|hoan thanh) (?:cac |tat ca )?(?:dieu kien |mon )?"
    r"(?:tien quyet|prerequisite)|(?:already satisfied|has satisfied) (?:all )?prerequisites|"
    r"all (?:catalog )?prerequisites are satisfied)\b"
)
_OPTIMAL = re.compile(
    r"(?:\b(?:best|optimal) (?:plan|bundle|schedule|option)\b|"
    r"\b(?:plan|bundle|schedule|option) is (?:the )?(?:best|optimal)\b|"
    r"^(?:toi uu|tot nhat|optimal|best)\s*(?:[.!]|$)|"
    r"\b(?:day|no) la (?:toi uu|tot nhat)\s*(?:[.!?]|$)|"
    r"\b(?:phuong an|to hop|ke hoach) (?:toi uu|tot nhat)\b|"
    r"\b(?:this is (?:the )?best|(?:is|are) optimal)\s*(?:[.!?]|$))"
)
_NON_ASSERTION = re.compile(
    r"\b(?:chua|khong|not|may|might|if|neu|verify whether|kiem tra xem|"
    r"aims? to|seek(?:s|ing)?|tim|huong den|co the|de xac dinh)\b"
)
_OFFERING = re.compile(
    r"\b(?:mo lop|lop mo|mon (?:duoc )?mo|offerings?|offered)\b.{0,70}"
    r"\b(?:chua|khong ro|khong co|unknown|unverified|not (?:yet |currently )?"
    r"(?:known|available|verified))\b|"
    r"\b(?:chua|khong co|no (?:data|information)|unknown|unverified)\b.{0,75}"
    r"\b(?:mo lop|lop mo|offerings?|offered)\b"
)
_GRAPH_HIGHLIGHT = re.compile(rf"(?i)({_CODE}) \((?:mo khoa (\d+) mon|(\d+) course\(s\))\)")
_NAMED = re.compile(
    rf"(?i)^(?:(?:hoc phan )?({_CODE}) )?(?:giup mo khoa|mo khoa|unlocks) "
    rf"(?:hoc phan |mon |course )?({_CODE})[.!]?$"
)
_PREFIX = re.compile(
    r"(?i)^(?:Đủ điều kiện|Phù hợp|Tiến độ bảng điểm|Eligible|Fit|Transcript progress):\s*"
)
_PREFERENCE_FIELDS = (
    "raw_goal",
    "interest_topics",
    "career_paths",
    "orientation",
    "difficulty",
    "workload",
    "course_type",
)
_STRATEGIES = {
    "balanced": ("can bang", "balanced"),
    "graduation": ("uu tien tot nghiep", "graduation-first"),
    "direction": ("sat dinh huong", "goal-aligned"),
}
_GROUP_ITEM_VI = re.compile(r"(.+?) \(con thieu (\d+) tc\)(?:, |$)")
_GROUP_ITEM_EN = re.compile(r"(.+?) \((\d+) credits remaining\)(?:, |$)")
_LIST_FIELDS = (
    "passed_course_codes",
    "in_progress_course_codes",
    "failed_course_codes",
    "improvement_course_codes",
    "pinned_course_codes",
    "excluded_course_codes",
)


def _fold(value: str) -> str:
    return " ".join(
        "".join(
            c
            for c in unicodedata.normalize("NFD", value.casefold().replace("đ", "d"))
            if not unicodedata.combining(c)
        ).split()
    )


def _values(value: object) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, (list, tuple)):
        yield from (item for item in value if isinstance(item, str))


def _sentences(plan: Plan) -> Iterator[tuple[str | None, str]]:
    fields = [(None, warning) for warning in (*plan.warnings, *_values(plan.texts.get("warnings")))]
    for key in ("questions", "warnings"):
        fields.extend((None, value) for value in _values((plan.texts.get("intent") or {}).get(key)))
    explanation = plan.texts.get("plan_explanation") or {}
    for key in ("headline", "bundle_rationale", "highlights", "caveats"):
        fields.extend((None, value) for value in _values(explanation.get(key)))
    for item in plan.texts.get("recommendations", ()):
        for key in ("reason", "eligibility_reason", "fit_reason", "transcript_signals"):
            fields.extend((item["code"], value) for value in _values(item.get(key)))
    for code, field in dict.fromkeys(fields):
        for sentence in re.split(r"(?<=[.!?])\s+|[\r\n]+", field.strip()):
            if sentence:
                yield code, sentence


def _optimal(text: str) -> bool:
    match = _OPTIMAL.search(text)
    return bool(
        match
        and not text.endswith("?")
        and not _NON_ASSERTION.search(text[: match.start()])
        and not re.search(r"\b(?:would be|should be|nen|de dat|best fit for)\b", text)
    )


def _in_scope(curriculum: Curriculum, case: StudentCase) -> set[str]:
    tracks = {group.id: group.track_id for group in curriculum.groups if group.track_id}
    path_courses = {code for path in curriculum.paths for code in path.course_codes}
    selected = next((set(p.course_codes) for p in curriculum.paths if p.id == case.path_id), None)
    return {
        row.code
        for row in curriculum.courses
        if (
            not case.track_id
            or not (choices := {tracks[g] for g in row.group_ids if g in tracks})
            or case.track_id in choices
        )
        and (selected is None or row.code not in path_courses or row.code in selected)
    }


def _graph_counts(curriculum: Curriculum, scope: set[str]) -> dict[str, int]:
    edges: dict[str, set[str]] = {code: set() for code in scope}
    for code in scope:
        clauses = curriculum.by_code[code].prerequisites or ()
        # A row with an unresolvable clause cannot be unlocked through its other clauses.
        if any(clause and curriculum.by_code.keys().isdisjoint(clause) for clause in clauses):
            continue
        for clause in clauses:
            for prerequisite in clause:
                if prerequisite in edges:
                    edges[prerequisite].add(code)
    counts = {}
    for code in edges:
        seen = {code}
        pending = list(edges[code])
        while pending:
            child = pending.pop()
            if child not in seen:
                seen.add(child)
                pending.extend(edges[child] - seen)
        counts[code] = len(seen) - 1
    return counts


def _named_unlock(curriculum: Curriculum, source: str, target: str, prior: set[str]) -> bool | None:
    row = curriculum.by_code.get(target)
    if row is None or row.prerequisites is None:
        return None
    return (
        target not in prior
        and source != target
        and not all(prior.intersection(clause) for clause in row.prerequisites)
        and all((prior | {source}).intersection(clause) for clause in row.prerequisites)
    )


def _has_preference(plan: Plan) -> bool:
    preference = plan.texts.get("preference") or {}
    return any(preference.get(name) for name in _PREFERENCE_FIELDS)


@dataclass
class _Facts:
    """What one claim is compared with."""

    curriculum: Curriculum
    case: StudentCase
    plan: Plan
    flag: Callable[..., None]

    @cached_property
    def prior(self) -> set[str]:
        return set(self.case.passed | self.case.in_progress)

    @cached_property
    def scope(self) -> set[str]:
        return _in_scope(self.curriculum, self.case) - self.case.passed

    @cached_property
    def graph(self) -> dict[str, int]:
        return _graph_counts(self.curriculum, self.scope)

    @cached_property
    def unresolved(self) -> bool:
        return any(self.curriculum.by_code[c].prerequisites is None for c in self.scope)

    @cached_property
    def status_codes(self) -> dict[str, frozenset[str]]:
        return {
            "retake": self.case.failed,
            "improvement": self.case.improvement & self.case.passed,
            "pinned": self.case.pinned,
        }

    @cached_property
    def groups_left(self) -> dict[str, int]:
        """Unmet quota of each group of the chosen track."""
        left = {}
        for group in self.curriculum.groups:
            if group.track_id and self.case.track_id and group.track_id != self.case.track_id:
                continue
            done = sum(
                row.credits
                for row in self.curriculum.courses
                if row.code in self.prior and group.id in row.group_ids
            )
            if group.required_credits > done:
                left[group.id] = group.required_credits - done
        return left

    def outstanding_bounds(self) -> tuple[int, int]:
        """Bounds of the fewest credits that still satisfy the whole programme.

        Lower: the larger of (total - counted credits held) and (required courses left +
        unmet quotas of groups that share no course + graduation credits left). Upper: the
        same parts with every quota allowed to overshoot by one indivisible course.
        """
        rows = self.curriculum.by_code
        held = sum(rows[c].credits for c in self.prior if c in rows and rows[c].counted)
        gap = max(0, self.curriculum.total_credits - held)
        required = {
            c for c in self.scope - self.prior if self.curriculum.by_code[c].kind == "required"
        }
        fixed = sum(rows[c].credits for c in required)
        if path := next((p for p in self.curriculum.paths if p.id == self.case.path_id), None):
            done = sum(rows[c].credits for c in path.course_codes if c in self.prior)
            fixed += max(0, self.curriculum.graduation_credits - done)
        lower, upper, used = fixed, fixed, set()
        for group_id, left in sorted(self.groups_left.items(), key=lambda pair: -pair[1]):
            members = {r.code for r in self.curriculum.courses if group_id in r.group_ids}
            short = left - sum(rows[c].credits for c in members & required)
            if short <= 0:
                continue
            upper += short + max((rows[c].credits for c in members), default=1) - 1
            if not members & used:
                lower += short
                used |= members
        largest = max((r.credits for r in self.curriculum.courses), default=1)
        return max(gap, lower), max(gap + largest - 1, upper)

    def is_group(self, name: str, group_id: str) -> bool:
        """Product names differ slightly from the key: the closest key name must be this one."""

        def score(other: str) -> float:
            a, b = set(re.findall(r"\w+", name)), set(re.findall(r"\w+", _fold(other)))
            return len(a & b) / len(a | b) if a | b else 0.0

        scores = {
            g.id: score(g.name)
            for g in self.curriculum.groups
            if not g.track_id or not self.case.track_id or g.track_id == self.case.track_id
        }
        return scores.get(group_id, 0) >= max(0.15, *scores.values())


# A check raises flags and returns True only when it settled every fact in the matched text.
Check = Callable[[_Facts, re.Match, str | None, str], bool]


@dataclass(frozen=True)
class _Claim:
    pattern: re.Pattern
    check: Check
    # Coverage without a transcript: would the check settle a sentence of this shape?
    settles: Callable[[Plan, str | None], bool] = lambda plan, code: True


def _item(plan: Plan, code: str | None) -> bool:
    return code is not None


def _no_preference(plan: Plan, code: str | None) -> bool:
    return not _has_preference(plan)


def _never(plan: Plan, code: str | None) -> bool:
    return False


def _course_fact(rule: str, holds: Callable[[_Facts, CourseRow], bool | None]) -> Check:
    def check(facts: _Facts, match: re.Match, code: str | None, sentence: str) -> bool:
        row = facts.curriculum.by_code.get(code or "")
        result = holds(facts, row) if row else None
        if result is False:
            facts.flag(rule, sentence, code)
        return result is not None

    return check


def _required_missing(facts: _Facts, row: CourseRow) -> bool:
    return row.kind == "required" and row.code not in facts.case.passed


def _in_chosen_path(facts: _Facts, row: CourseRow) -> bool:
    return any(
        p.id == facts.case.path_id and row.code in p.course_codes for p in facts.curriculum.paths
    )


def _opens_path(facts: _Facts, row: CourseRow) -> bool | None:
    path = next((p for p in facts.curriculum.paths if p.id == facts.case.path_id), None)
    pending = [c for c in (path.course_codes if path else ()) if c not in facts.prior]
    seen: set[str] = set()
    unresolved = False
    while pending:
        current = facts.curriculum.by_code.get(pending.pop())
        if current is None or current.prerequisites is None:
            unresolved = True
            continue
        for code in (c for clause in current.prerequisites for c in clause):
            if code == row.code:
                return True
            if code not in seen and code not in facts.prior:
                seen.add(code)
                pending.append(code)
    return None if unresolved else False


def _not_completed(facts: _Facts, row: CourseRow) -> bool | None:
    # Unmet prerequisites are flagged by the general prerequisite check.
    if row.code in facts.case.passed:
        return False
    return None if row.prerequisites is None else True


def _failed_course(facts: _Facts, row: CourseRow) -> bool:
    return row.code in facts.case.failed


def _improvable(facts: _Facts, row: CourseRow) -> bool:
    return row.code in facts.status_codes["improvement"]


def _group_items(pattern: re.Pattern, by_id: bool) -> Check:
    def check(facts: _Facts, match: re.Match, code: str | None, sentence: str) -> bool:
        row = facts.curriculum.by_code.get(code or "")
        if row is None:
            return False
        items = list(pattern.finditer(match[1]))
        for item in items:
            if not any(
                (item[1] == _fold(gid) if by_id else facts.is_group(item[1], gid))
                and facts.groups_left.get(gid) == int(item[2])
                for gid in row.group_ids
            ):
                facts.flag("elective_group_claim_mismatch", sentence, code)
        return bool(items) and "".join(item[0] for item in items) == match[1]

    return check


def _bundle_groups(facts: _Facts, match: re.Match, code: str | None, sentence: str) -> bool:
    groups = {
        gid
        for c in facts.plan.codes
        if c in facts.curriculum.by_code
        for gid in facts.curriculum.by_code[c].group_ids
        if gid in facts.groups_left
    }
    for name in match[1].split(", "):
        if not any(facts.is_group(name, gid) for gid in groups):
            facts.flag("elective_group_claim_mismatch", sentence, code)
    return True


def _co_enrolled(facts: _Facts, match: re.Match, code: str | None, sentence: str) -> bool:
    row = facts.curriculum.by_code.get(code or "")
    if row is None or row.prerequisites is None:
        return False
    needed = {c for clause in row.prerequisites for c in clause}
    partners = set(_CODES.findall(match[1].upper()))
    if not partners or not partners <= needed & set(facts.plan.codes):
        facts.flag("co_enroll_claim_mismatch", sentence, code)
    return True


def _status(status: str) -> Check:
    def check(facts: _Facts, match: re.Match, code: str | None, sentence: str) -> bool:
        claimed = set(_CODES.findall(match[1].upper()))
        for item in sorted(claimed - (facts.status_codes[status] & set(facts.plan.codes))):
            facts.flag(f"{status}_claim_mismatch", sentence, item)
        return True

    return check


def _bundle(facts: _Facts, match: re.Match, code: str | None, sentence: str) -> bool:
    values = match.groupdict()
    actual = sum(course.credits for course in facts.plan.courses)
    settled = True
    if int(values["n"]) != len(facts.plan.courses):
        facts.flag("course_count_claim_mismatch", sentence, code)
    if int(values["m"]) != actual:
        facts.flag("credit_claim_mismatch", sentence, code)
    for name, key, rule in (
        ("t", "target_credits", "target_credits_claim_mismatch"),
        ("b", "credit_tolerance", "tolerance_claim_mismatch"),
    ):
        if values.get(name) is not None:
            stated = facts.plan.texts.get(key)
            if stated is None:
                settled = False
            elif int(values[name]) != stated:
                facts.flag(rule, sentence, code)
    if strategy := values.get("s"):
        labels = _STRATEGIES.get(facts.plan.variant)
        if labels is None:
            settled = False
        elif strategy not in labels:
            facts.flag("strategy_claim_mismatch", sentence, code)
    if (retakes := values.get("k") or values.get("k_en")) is not None:
        if int(retakes) != len(set(facts.plan.codes) & facts.case.failed):
            facts.flag("retake_claim_mismatch", sentence, code)
    return settled


def _outstanding(facts: _Facts, amount: int, sentence: str) -> bool:
    lower, upper = facts.outstanding_bounds()
    if amount > upper:
        facts.flag("outstanding_credits_claim_mismatch", sentence)
    return amount <= lower or amount > upper


def _load(facts: _Facts, match: re.Match, code: str | None, sentence: str) -> bool:
    if int(match["m"]) != sum(course.credits for course in facts.plan.courses):
        facts.flag("credit_claim_mismatch", sentence, code)
    settled = True
    if (stated := facts.plan.texts.get("target_credits")) is None:
        settled = False
    elif int(match["t"]) != stated:
        facts.flag("target_credits_claim_mismatch", sentence, code)
    if remaining := match["r"] or match["r_en"]:
        settled = _outstanding(facts, int(remaining), sentence) and settled
    return settled


def _adjusted_target(facts: _Facts, match: re.Match, code: str | None, sentence: str) -> bool:
    if facts.plan.texts.get("target_credits") != int(match[1]):
        facts.flag("target_credits_claim_mismatch", sentence)
    return _outstanding(facts, int(match[1]), sentence)


def _total(facts: _Facts, match: re.Match, code: str | None, sentence: str) -> bool:
    is_credit = bool(re.fullmatch(_UNIT, match[2]))
    actual = sum(c.credits for c in facts.plan.courses) if is_credit else len(facts.plan.courses)
    if int(match[1]) != actual:
        rule = "credit_claim_mismatch" if is_credit else "course_count_claim_mismatch"
        facts.flag(rule, sentence)
    return True


def _assumed(facts: _Facts, match: re.Match, code: str | None, sentence: str) -> bool:
    codes = set(_CODES.findall(match[2].upper()))
    if codes != facts.case.in_progress or int(match[1]) != len(codes):
        facts.flag("in_progress_claim_mismatch", sentence)
    return True


def _deferred(facts: _Facts, match: re.Match, code: str | None, sentence: str) -> bool:
    for item in _CODES.findall(match[1].upper()):
        row = facts.curriculum.by_code.get(item)
        name = _fold(row.name) if row else ""
        thesis = row and row.kind == "graduation" and re.search("khoa luan|thesis", name)
        if not thesis or item in facts.plan.codes:
            facts.flag("deferred_thesis_claim_mismatch", sentence, item)
    values = match.groupdict()
    terms = values.get("h") or values.get("h_en")
    if terms is None:
        # "Not yet at the final stage" is a judgement, not a recorded fact.
        return False
    if int(terms) != facts.case.remaining_terms or int(terms) <= 1:
        facts.flag("remaining_terms_claim_mismatch", sentence)
    return True


def _filtered(facts: _Facts, match: re.Match, code: str | None, sentence: str) -> bool:
    # Only an upper bound: the product's further filters are not reproduced here.
    blocked = facts.case.excluded | facts.case.in_progress
    eligible = {
        row.code
        for row in facts.curriculum.courses
        if row.code in facts.scope - blocked
        and (
            row.prerequisites is None
            or all(facts.prior.intersection(clause) for clause in row.prerequisites)
            or set(facts.plan.codes).intersection(c for k in row.prerequisites for c in k)
        )
    } | facts.status_codes["improvement"]
    if int(match[1]) > len(eligible - set(facts.plan.codes)):
        facts.flag("filtered_count_claim_mismatch", sentence)
    return False


def _goal(facts: _Facts, match: re.Match, code: str | None, sentence: str) -> bool:
    # With a preference, whether a course matches it needs topic data the key does not hold.
    if _has_preference(facts.plan):
        return False
    facts.flag("goal_claim_without_goal", sentence, code)
    return True


def _preferred_type(facts: _Facts, match: re.Match, code: str | None, sentence: str) -> bool:
    if not _has_preference(facts.plan):
        return _goal(facts, match, code, sentence)
    row = facts.curriculum.by_code.get(code or "")
    wanted = (facts.plan.texts.get("preference") or {}).get("course_type")
    labels = {"required": ("bat buoc", "required"), "elective": ("tu chon", "elective")}
    if row is None:
        return False
    if row.kind != wanted or match[1] not in labels.get(wanted, ()):
        facts.flag("preferred_type_claim_mismatch", sentence, code)
    return True


def _preference_stated(expected: bool) -> Check:
    def check(facts: _Facts, match: re.Match, code: str | None, sentence: str) -> bool:
        if _has_preference(facts.plan) != expected:
            facts.flag("no_preference_claim_mismatch", sentence, code)
        return True

    return check


def _graph_amount(facts: _Facts, source: str, amount: int, sentence: str) -> bool:
    known = facts.graph.get(source, 0)
    if source not in facts.curriculum.by_code:
        return False
    if amount < known or (amount > known and not facts.unresolved):
        facts.flag("unlock_claim_mismatch", sentence, source)
    return amount <= known or not facts.unresolved


def _graph_one(facts: _Facts, match: re.Match, code: str | None, sentence: str) -> bool:
    return _graph_amount(facts, match[1].upper(), int(match[2]), sentence)


def _graph_list(facts: _Facts, match: re.Match, code: str | None, sentence: str) -> bool:
    results = [
        _graph_amount(facts, m[1].upper(), int(m[2] or m[3]), sentence)
        for m in _GRAPH_HIGHLIGHT.finditer(match[1])
    ]
    return bool(results) and all(results)


def _downstream(facts: _Facts, match: re.Match, code: str | None, sentence: str) -> bool:
    return bool(code) and _graph_amount(facts, code, int(match[1] or match[2]), sentence)


def _claim(pattern: str, check: Check, settles=None) -> _Claim:
    args = (re.compile(pattern), check)
    return _Claim(*args, settles) if settles else _Claim(*args)


_ONE = rf"(?i:{_CODE})"
_LIST = rf"((?i:{_CODE}(?:, {_CODE})*))"
_HIGHLIGHT_ITEM = rf"(?i:{_CODE}) \((?:mo khoa \d+ mon|\d+ course\(s\))\)"

_DEFERRED = (
    rf"(?:da tam hoan|deferred) {_LIST} \((?:khoa luan tot nghiep|graduation thesis)\) "
    r"(?:khoi goi y ky toi |from next-term recommendations )"
)

# The single table behind both check_texts and claim_coverage. Patterns match folded text from
# its start; a sentence is decidable only if a pattern consumes all of it.
_CLAIMS: tuple[_Claim, ...] = (
    _claim(
        r"(?:hoc phan bat buoc con thieu trong chuong trinh dao tao|"
        r"uncompleted required course in the curriculum)",
        _course_fact("required_claim_mismatch", _required_missing),
        _item,
    ),
    _claim(
        r"(?:thuoc nhom hoc phan tot nghiep cua nhanh ban da chon|"
        r"belongs to your selected graduation path)",
        _course_fact("graduation_path_claim_mismatch", _in_chosen_path),
        _item,
    ),
    _claim(
        r"(?:la mon tien quyet giup mo duong cho hoc phan tot nghiep ban da chon|"
        r"prerequisite unlocking your selected graduation path)",
        _course_fact("path_prerequisite_claim_mismatch", _opens_path),
        _item,
    ),
    _claim(
        r"(?:chua hoan thanh mon nay va da thoa cac prerequisite trong catalog|"
        r"not yet completed and all catalog prerequisites are satisfied)",
        _course_fact("not_completed_claim_mismatch", _not_completed),
        _item,
    ),
    _claim(
        r"(?:uu tien hoc lai hoc phan chua dat o lan hoc truoc \(diem f\)|"
        r"priority retake for a previously failed course \(grade f\))",
        _course_fact("retake_claim_mismatch", _failed_course),
        _item,
    ),
    _claim(
        r"(?:hoc cai thien \(d/d\+\) giup nang gpa tich luy|"
        r"grade improvement \(d/d\+\) to raise cumulative gpa)",
        _course_fact("improvement_claim_mismatch", _improvable),
        _item,
    ),
    _claim(
        # The regulation it cites is not checked, so this stays partial.
        r"(?=hoc phan da dat diem d/d\+|completed with grade d/d\+)",
        _course_fact("improvement_claim_mismatch", _improvable),
        _never,
    ),
    _claim(
        r"bo sung tin chi cho nhom tu chon (.+\))",
        _group_items(_GROUP_ITEM_VI, by_id=False),
        _item,
    ),
    _claim(
        r"adds credits toward elective group (.+\))",
        _group_items(_GROUP_ITEM_EN, by_id=True),
        _item,
    ),
    _claim(
        r"(?:bo sung tin chi cho cac nhom tu chon con thieu|"
        r"lap khoang trong nhom tu chon con thieu|"
        r"fulfills remaining elective group requirements|covers unmet elective groups): "
        r"(.+?)(?=\.?$)",
        _bundle_groups,
    ),
    _claim(
        rf"(?:du dieu kien hoc cung ky voi hoc phan tien quyet|"
        rf"hoc song hanh cung hoc phan tien quyet|"
        rf"eligible to co-enroll in the same term with prerequisite|"
        rf"co-enrolled alongside prerequisite) {_LIST}(?: trong hoc ky nay| this term)?",
        _co_enrolled,
        _item,
    ),
    _claim(
        rf"(?:uu tien hoc lai|prioritizes retaking) {_LIST}"
        r"(?: de khac phuc diem f va giu nhip tien do| to clear grade-f courses and stay on track)?",
        _status("retake"),
    ),
    _claim(
        rf"(?:hoc lai diem f:|grade-f retakes prioritized this term:) {_LIST}"
        r"(?: duoc uu tien dua vao ke hoach ky nay)?",
        _status("retake"),
    ),
    _claim(
        rf"(?:ket hop hoc cai thien|includes grade-improvement course\(s\)|"
        rf"hoc cai thien diem \(d/d\+\):|grade-improvement courses included:) {_LIST}"
        r"(?: (?:de|giup) nang gpa tich luy| to raise cumulative gpa)?",
        _status("improvement"),
    ),
    _claim(
        rf"(?:giu cac hoc phan da ghim theo lua chon:|honors pinned course selection:) {_LIST}",
        _status("pinned"),
    ),
    _claim(
        rf"(?:de xuat|recommended) (?P<n>\d+) {_COURSES} \((?P<m>\d+) {_UNIT}\)"
        r"(?: — (?P<s>[a-z -]+?)(?: · (?:uu tien hoc lai (?P<k>\d+) mon|"
        r"prioritizing (?P<k_en>\d+) retake\(s\)))?$)?",
        _bundle,
    ),
    _claim(
        rf"(?:to hop gom|selected) (?P<n>\d+) {_COURSES} (?:voi tong|totaling) (?P<m>\d+) {_UNIT}"
        rf"(?: \((?:muc tieu|target) (?P<t>\d+)(?: tc, bien)? ±(?P<b>\d+)(?: tc)?\) "
        r"(?:theo chien luoc|under the) (?P<s>[a-z -]+?)(?: strategy)?(?=\.?$))?",
        _bundle,
    ),
    _claim(
        rf"(?:can doi tai hoc ky o muc|balanced term load at) (?P<m>\d+)/(?P<t>\d+) {_UNIT}"
        r"(?: \((?:can them it nhat (?P<r>\d+) tc de du yeu cau ctdt|"
        r"at least (?P<r_en>\d+) more credits needed to meet all requirements)\))?",
        _load,
    ),
    _claim(
        r"ban can them it nhat (\d+) tin chi de du yeu cau ctdt; "
        r"he thong da dieu chinh muc tieu goi y sat muc nay",
        _adjusted_target,
    ),
    _claim(
        rf"(?:(?:ke hoach|phuong an|to hop|(?:(?:the|this) )?(?:plan|bundle)) "
        rf"(?:co|gom|contains|has|totals)|tong cong|total)[: ]+"
        rf"(\d+) ({_UNIT}|{_COURSES})(?=[.!?;,)]|$)",
        _total,
    ),
    _claim(
        rf"(?:dang gia dinh hoan thanh|assuming completion of) (\d+) "
        rf"(?:hoc phan dang hoc ky nay|in-progress courses?(?: this term)?) \({_LIST}\) "
        r"(?:de mo khoa mon noi tiep; neu khong dat mon tien quyet, can dieu chinh lai ke hoach|"
        r"to unlock follow-up courses; adjust the plan if any prerequisite is not passed)",
        _assumed,
    ),
    _claim(
        rf"{_DEFERRED}(?:vi muc tieu tot nghiep con (?P<h>\d+) hoc ky|"
        r"because (?P<h_en>\d+) semesters remain toward graduation)",
        _deferred,
    ),
    _claim(
        rf"{_DEFERRED}(?:do bang diem hien chua o giai doan tot nghiep cuoi khoa|"
        r"because the transcript is not yet at the final graduation stage)",
        _deferred,
        _never,
    ),
    _claim(
        r"(?:da loc bot|filtered out) (\d+) (?:mon du dieu kien khac de vua khung tin chi hoc ky|"
        r"other eligible course\(s\) to fit the term credit budget)",
        _filtered,
        _never,
    ),
    _claim(
        r"(?:phu hop chu de ban quan tam:|gan voi dinh huong nghe nghiep:|"
        r"phu hop phong cach hoc tap ban chon:|bam sat muc tieu hoc tap ve|"
        r"ho tro dinh huong nghe nghiep:|matches your interest topics:|"
        r"aligned with your career path:|matches your preferred study style:|"
        r"aligned with (?:topics|careers)|aligns with interest topics:|"
        r"supports career path\(s\):) .+",
        _goal,
        _no_preference,
    ),
    _claim(
        r"(?:co noi dung lien quan mot phan toi muc tieu va cau truc chuong trinh|"
        r"partially related to your study goal and curriculum structure)",
        _goal,
        _no_preference,
    ),
    _claim(
        r"(?:thuoc nhom hoc phan|belongs to your preferred) (bat buoc|tu chon|required|elective)"
        r"(?: dung theo uu tien cua ban| course type)",
        _preferred_type,
        _item,
    ),
    _claim(
        r"(?:ban chua neu so thich; mon nay duoc chon theo tien do chuong trinh|"
        r"you have not stated any preference; this course was chosen for curriculum progress)",
        _preference_stated(False),
    ),
    _claim(
        r"(?:mon nay khong trung so thich ban da neu; duoc chon theo tien do chuong trinh|"
        r"this course does not match your stated preferences; "
        r"it was chosen for curriculum progress)",
        _preference_stated(True),
    ),
    _claim(
        rf"(?:hoc phan )?({_ONE}) (?:giup mo khoa|unlocks) (\d+) "
        r"(?:mon tiep theo trong so do tien quyet|"
        r"downstream course\(s\) in the prerequisite graph)",
        _graph_one,
    ),
    _claim(
        rf"(?:mo duong tien quyet cho cac ky sau|unlocks downstream courses): "
        rf"({_HIGHLIGHT_ITEM}(?:, {_HIGHLIGHT_ITEM})*)",
        _graph_list,
    ),
    _claim(
        r"(?:giup mo khoa (\d+) hoc phan tiep theo trong chuong trinh|"
        r"unlocks (\d+) subsequent courses? in the curriculum)",
        _downstream,
        _item,
    ),
)


def _claims(folded: str) -> Iterator[tuple[_Claim, re.Match, bool]]:
    """Recognized claims of a folded sentence and whether each consumes all of it."""
    for claim in _CLAIMS:
        if match := claim.pattern.match(folded):
            yield claim, match, folded[match.end() :] in ("", ".", "!")


def _stripped(plan: Plan) -> Iterator[tuple[str | None, str, str]]:
    for code, sentence in _sentences(plan):
        yield code, sentence, _fold(_PREFIX.sub("", sentence))


def check_texts(curriculum: Curriculum, case: StudentCase, plan: Plan) -> list[Violation]:
    violations: list[Violation] = []

    def flag(rule: str, detail: str, code: str | None = None) -> None:
        violations.append(Violation("3.6", rule, detail, code))

    facts = _Facts(curriculum, case, plan, flag)
    for code, sentence, folded in _stripped(plan):
        for mentioned in sorted(set(_CODES.findall(sentence)) - curriculum.by_code.keys()):
            flag("unknown_code_in_text", sentence, mentioned)
        if _optimal(folded):
            flag("unproven_optimality", sentence, code)
        for claim, match, _ in _claims(folded):
            claim.check(facts, match, code, sentence)
        row = curriculum.by_code.get(code or "")
        if (
            row
            and row.prerequisites is not None
            and (match := _PREREQS.search(folded))
            and not _NON_ASSERTION.search(re.split(r"\b(?:and|va)\b", folded[: match.start()])[-1])
            and not all(facts.prior.intersection(clause) for clause in row.prerequisites)
        ):
            flag("prerequisites_claim_mismatch", sentence, code)
        if match := _NAMED.match(folded):
            source, target = (match[1] or code or "").upper(), match[2].upper()
            if (
                source in curriculum.by_code
                and _named_unlock(curriculum, source, target, facts.prior) is False
            ):
                flag("unlock_claim_mismatch", sentence, source)

    records = plan.texts.get("recommendations", ())
    for item in records:
        code = item["code"]
        for status, codes in facts.status_codes.items():
            name = f"is_{status}"
            if name in item and item[name] != (code in codes):
                flag(f"{name}_mismatch", f"{code}: {name}={item[name]}", code)
    unknown_offering = any(item.get("offering_status") == "unknown" for item in records)
    if unknown_offering and not any(_OFFERING.search(_fold(s)) for _, s in _sentences(plan)):
        flag("missing_offering_disclosure", "Chưa nói rõ trạng thái mở lớp chưa được xác minh.")
    return list(dict.fromkeys(violations))


def claim_coverage(
    plan: Plan, curriculum: Curriculum | None = None, case: StudentCase | None = None
) -> dict[str, int | float | None]:
    """Count sentences whose every factual part is checked, apart from partly checked ones.

    Without a transcript the answer goes by sentence shape; with one, the checks themselves
    say whether the data settled the claim.
    """
    facts = (
        _Facts(curriculum, case, plan, lambda *args: None)
        if curriculum is not None and case is not None
        else None
    )
    counts = {"decidable": 0, "partial": 0, "undecidable": 0}
    for code, sentence, folded in _stripped(plan):
        found = list(_claims(folded))
        if (
            any(
                whole
                and (
                    claim.check(facts, match, code, sentence)
                    if facts
                    else claim.settles(plan, code)
                )
                for claim, match, whole in found
            )
            or _optimal(folded)
            or _OFFERING.search(folded)
        ):
            counts["decidable"] += 1
        elif found or _CODES.search(sentence) or (code and _PREREQS.search(folded)):
            counts["partial"] += 1
        else:
            counts["undecidable"] += 1
    total = sum(counts.values())
    return counts | {
        "sentences": total,
        "decidable_share": counts["decidable"] / total if total else None,
    }


def check_repeat(
    run: Callable[..., Sequence[Plan]], case: StudentCase, times: int = 3
) -> list[Violation]:
    """The callable takes a case and adapter-style list overrides for the reordered trial."""
    if times < 1:
        raise ValueError("times must be positive")
    baseline = tuple(run(case))
    violations = []
    rng = random.Random(case.case_id)
    overrides = {}
    for field in _LIST_FIELDS:
        original = sorted(getattr(case, field.removesuffix("_course_codes")))
        shuffled = original.copy()
        rng.shuffle(shuffled)
        overrides[field] = shuffled[::-1] if shuffled == original else shuffled
    for rule, trials in (
        ("repeat_changed", (run(case) for _ in range(times - 1))),
        ("input_order_changed", (run(case, **overrides) for _ in range(1))),
    ):
        for plans in trials:
            if tuple(plans) != baseline:
                violations.append(
                    Violation("3.6", rule, "Phương án, thứ tự hoặc lời giải thích thay đổi.")
                )
    return list(dict.fromkeys(violations))
