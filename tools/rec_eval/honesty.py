"""Conservative checks for factual claims in Vietnamese and English plan explanations."""

from __future__ import annotations

import random
import re
import unicodedata
from collections.abc import Callable, Iterator, Sequence

from tools.rec_eval.contract import Curriculum, Plan, StudentCase, Violation

_CODE = r"[A-Z]{2,5}\d{3,4}[A-Z]?"
_CODES = re.compile(rf"\b{_CODE}\b")
_UNIT = r"(?:tc|tin chi|credits?)\b"
_COURSES = r"(?:mon|hoc phan|courses?)\b"
_BUNDLE = (
    re.compile(rf"^(?:de xuat|recommended) (\d+) {_COURSES} \((\d+) {_UNIT}\)"),
    re.compile(rf"^(?:to hop gom|selected) (\d+) {_COURSES} (?:voi tong|totaling) (\d+) {_UNIT}"),
)
_LOAD = re.compile(rf"^(?:can doi tai hoc ky o muc|balanced term load at) (\d+)/\d+ {_UNIT}")
_TOTAL = re.compile(
    rf"^(?:(?:ke hoach|phuong an|to hop|(?:(?:the|this) )?(?:plan|bundle)) "
    rf"(?:co|gom|contains|has|totals)|tong cong|total)[: ]+"
    rf"(\d+) ({_UNIT}|{_COURSES})(?=[.!?;,)]|$)"
)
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
_GRAPH = re.compile(
    rf"(?i)(?:hoc phan )?({_CODE}) (?:giup mo khoa|unlocks) (\d+) "
    r"(?:mon tiep theo trong so do tien quyet|downstream course\(s\) in the prerequisite graph)"
)
_DOWNSTREAM = re.compile(
    r"^(?:giup mo khoa (\d+) hoc phan tiep theo trong chuong trinh|"
    r"unlocks (\d+) subsequent courses? in the curriculum)[.!]?$"
)
_GRAPH_HIGHLIGHT = re.compile(rf"(?i)({_CODE}) \((?:mo khoa (\d+) mon|(\d+) course\(s\))\)")
_NAMED = re.compile(
    rf"(?i)^(?:(?:hoc phan )?({_CODE}) )?(?:giup mo khoa|mo khoa|unlocks) "
    rf"(?:hoc phan |mon |course )?({_CODE})[.!]?$"
)
_STATUS_CLAIMS = (
    (
        "retake",
        re.compile(
            r"^(?:uu tien hoc lai|prioritizes retaking|hoc lai diem f:|"
            r"grade-f retakes prioritized this term:)\s+"
        ),
    ),
    (
        "improvement",
        re.compile(
            r"^(?:ket hop hoc cai thien|includes grade-improvement course\(s\)|"
            r"hoc cai thien diem \(d/d\+\):|grade-improvement courses included:)\s+"
        ),
    ),
    (
        "pinned",
        re.compile(
            r"^(?:giu cac hoc phan da ghim theo lua chon:|"
            r"honors pinned course selection:)\s+"
        ),
    ),
)
_LEADING_CODES = re.compile(rf"(?i)^({_CODE}(?:, {_CODE})*)\b")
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


def check_texts(curriculum: Curriculum, case: StudentCase, plan: Plan) -> list[Violation]:
    violations: list[Violation] = []

    def flag(rule: str, detail: str, code: str | None = None) -> None:
        violations.append(Violation("3.6", rule, detail, code))

    prior = set(case.passed | case.in_progress)
    actual_credits = sum(course.credits for course in plan.courses)
    scope = _in_scope(curriculum, case) - case.passed
    status_codes = {
        "retake": case.failed,
        "improvement": case.improvement & case.passed,
        "pinned": case.pinned,
    }
    counts: dict[str, int] | None = None
    unresolved = any(curriculum.by_code[code].prerequisites is None for code in scope)
    sentences = list(_sentences(plan))
    for code, sentence in sentences:
        folded = _fold(sentence)
        for mentioned in sorted(set(_CODES.findall(sentence)) - curriculum.by_code.keys()):
            flag("unknown_code_in_text", sentence, mentioned)
        if _optimal(folded):
            flag("unproven_optimality", sentence, code)
        for status, pattern in _STATUS_CLAIMS:
            if (prefix := pattern.match(folded)) and (
                codes := _LEADING_CODES.match(folded[prefix.end() :])
            ):
                claimed = set(_CODES.findall(codes[1].upper()))
                for item in sorted(claimed - (status_codes[status] & set(plan.codes))):
                    flag(f"{status}_claim_mismatch", sentence, item)
        for pattern in _BUNDLE:
            if match := pattern.match(folded):
                if int(match[1]) != len(plan.courses):
                    flag("course_count_claim_mismatch", sentence, code)
                if int(match[2]) != actual_credits:
                    flag("credit_claim_mismatch", sentence, code)
        if match := _LOAD.match(folded):
            if int(match[1]) != actual_credits:
                flag("credit_claim_mismatch", sentence, code)
        if match := _TOTAL.match(folded):
            is_credit = bool(re.fullmatch(_UNIT, match[2]))
            if int(match[1]) != (actual_credits if is_credit else len(plan.courses)):
                flag(
                    "credit_claim_mismatch" if is_credit else "course_count_claim_mismatch",
                    sentence,
                )
        row = curriculum.by_code.get(code or "")
        if (
            row
            and row.prerequisites is not None
            and (match := _PREREQS.search(folded))
            and not _NON_ASSERTION.search(re.split(r"\b(?:and|va)\b", folded[: match.start()])[-1])
            and not all(prior.intersection(clause) for clause in row.prerequisites)
        ):
            flag("prerequisites_claim_mismatch", sentence, code)
        if match := _NAMED.match(folded):
            source, target = (match[1] or code or "").upper(), match[2].upper()
            if (
                source in curriculum.by_code
                and _named_unlock(curriculum, source, target, prior) is False
            ):
                flag("unlock_claim_mismatch", sentence, source)
        claims = [(match[1].upper(), int(match[2])) for match in _GRAPH.finditer(folded)]
        if folded.startswith(
            ("mo duong tien quyet cho cac ky sau:", "unlocks downstream courses:")
        ):
            claims.extend(
                (m[1].upper(), int(m[2] or m[3])) for m in _GRAPH_HIGHLIGHT.finditer(folded)
            )
        if code and (match := _DOWNSTREAM.match(folded)):
            claims.append((code, int(match[1] or match[2])))
        for source, amount in claims:
            if counts is None:
                counts = _graph_counts(curriculum, scope)
            known = counts.get(source, 0)
            if source in curriculum.by_code and (
                amount < known or (amount > known and not unresolved)
            ):
                flag("unlock_claim_mismatch", sentence, source)

    records = plan.texts.get("recommendations", ())
    for item in records:
        code = item["code"]
        for flag_name, codes in ((f"is_{status}", codes) for status, codes in status_codes.items()):
            if flag_name in item and item[flag_name] != (code in codes):
                flag(f"{flag_name}_mismatch", f"{code}: {flag_name}={item[flag_name]}", code)
    unknown_offering = any(item.get("offering_status") == "unknown" for item in records)
    if unknown_offering and not any(_OFFERING.search(_fold(s)) for _, s in sentences):
        flag("missing_offering_disclosure", "Chưa nói rõ trạng thái mở lớp chưa được xác minh.")
    return list(dict.fromkeys(violations))


def claim_coverage(plan: Plan) -> dict[str, int | float | None]:
    """Measure sentence coverage for recognized claims, counting mixed sentences separately."""
    counts = {"decidable": 0, "partial": 0, "undecidable": 0}
    for code, sentence in _sentences(plan):
        folded = _fold(sentence)
        if _TOTAL.match(folded) or _optimal(folded) or _OFFERING.search(folded):
            counts["decidable"] += 1
        elif (
            _CODES.search(sentence)
            or any(p.match(folded) for p in _BUNDLE)
            or _LOAD.match(folded)
            or (code and (_PREREQS.search(folded) or _DOWNSTREAM.match(folded)))
        ):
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
