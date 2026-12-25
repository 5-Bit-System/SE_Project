"""The courses of two programmes compared by code and name: only what differs, or what both have. No AI call."""

from __future__ import annotations

import re

from app.hus.course_aliases import DEFAULT_MAJOR_ALIASES
from app.hus.diagnostics import MAJOR_LABELS
from app.hus.f2_lookup import title_norm
from app.hus.program_catalog import program_review_note
from app.hus.v2.mentions import plain
from app.hus.v2.table_answer import table_reply
from app.hus.v3.contracts import PROGRAM, Scope, ToolResult

_BASIS = "Danh sách này so theo mã và tên môn trong hai chương trình, không phải quy định môn nào được đăng ký."


# The "không" that only makes a sentence a question.
_ASKS = re.compile(r"[ ?]*\bkhong(?: (?:nhi|vay|a|ha|ban|the|nhe|nao))*[ ?.!]*$")


def _named(text: str, selected: str) -> list[tuple[int, str]]:
    """Where a question (already plain) names a programme, in order."""
    names = {m: tuple(aliases) for m, aliases in DEFAULT_MAJOR_ALIASES.items()}
    names[selected] += ("nganh minh", "nganh em", "nganh toi", "nganh nay")
    return sorted((match.start(), major) for major, aliases in names.items() for alias in aliases
                  for match in re.finditer(rf"(?<!\w){re.escape(alias)}(?!\w)", text))


def second_programme(question: str, first: str, selected: str) -> str | None:
    """The programme to compare with when the model left it out: the other one named, else the selected one."""
    others = {major for _, major in _named(plain(question), selected)} - {first}
    return others.pop() if len(others) == 1 else selected if not others and selected != first else None


def names_a_programme(words: str) -> bool:
    return any(words in aliases for aliases in DEFAULT_MAJOR_ALIASES.values())


def lacking(question: str, selected: str) -> str | None:
    """The programme said not to have the courses: "môn nào của toán tin mà KHMT không học" -> KHMT.

    The model mixes the two up, so the question decides: the programme named last before the first "không",
    or, when none is named before it, the one named right after.
    """
    text = _ASKS.sub("", plain(question))
    found = _named(text, selected)
    no = re.search(r"\b(?:khong|chua)\b", text)
    if not no or len({major for _, major in found}) != 2:
        return None
    before = [major for at, major in found if at < no.start()]
    return before[-1] if before else found[0][1]


def asked_comparison(question: str, selected: str) -> tuple[str, str, str] | None:
    """(mode, first programme, second) when the question itself compares the courses of two named programmes."""
    text = _ASKS.sub("", plain(question))
    majors = list(dict.fromkeys(major for _, major in _named(text, selected)))
    if len(majors) != 2:
        return None
    without = lacking(question, selected)
    if without and re.search(r"\b(?:ma|nhung|con)\b", text):
        return "only", next(m for m in majors if m != without), without
    if re.search(r"\bso sanh\b|\bkhac\b", text):
        return "both", majors[0], majors[1]
    if re.search(r"(?<!kien thuc )\bchung\b|\bgiong\b", text):
        return "shared", majors[0], majors[1]
    return None


def compare(mode: str, codes: list[str], back: list[str], scope: Scope, other: Scope) -> ToolResult:
    """`codes` of the first programme and `back` of the second. Mode: "only", "shared" or "both"."""
    alone, same, twins = _split(codes, scope, other)
    if mode == "shared":
        listed = [*same, *twins]
        parts = [_lines(f"{_name(scope)} và {_name(other)} có {len(same)} môn chung", same, scope, "[1][2]")]
    else:
        listed = alone
        parts = [_lines(_only(alone, scope, other), alone, scope, "[1][2]")]
        if mode == "both":
            theirs = _split(back, other, scope)[0]
            listed = [*alone, *theirs]
            parts.append(_lines(_only(theirs, other, scope), theirs, other, "[1][2]"))
            totals = [f"{_name(s)} cần {s.table.program['credits_required']} tín chỉ" for s in (scope, other)]
            parts.insert(0, f"Tổng toàn chương trình: {'; '.join(totals)}. [1][2]")
    if twins:
        parts.append(_twins(twins, scope, other))
    text = "\n\n".join([*parts, _BASIS])
    citations = [table_reply(s.resolver, s.table, "", list(s.table.courses), facts={}).citations[0] for s in (scope, other)]
    return ToolResult(
        PROGRAM, text, block=text, must_show=True, complete=True, course_codes=listed,
        citations=[c.model_copy(update={"citation_id": str(i)}) for i, c in enumerate(citations, 1)],
        warnings=list(dict.fromkeys(program_review_note(s.table.program) for s in (scope, other))))


def without_two_curricula(results: list[ToolResult], scope: Scope) -> None:
    """Two complete course lists bury the answer: show how the programmes differ instead, in `results` itself."""
    whole = {r.whole: i for i, r in reversed(list(enumerate(results))) if r.whole}
    if len(whole) < 2:
        return
    (first, i), (second, _) = sorted(whole.items(), key=lambda item: item[1])[:2]
    one, two = scope.for_major(first), scope.for_major(second)
    for j, result in enumerate(list(results)):
        if result.whole in (first, second):
            results[j] = ToolResult(result.tool, result.text, dataset=result.dataset, course_codes=result.course_codes,
                                    citations=result.citations, warnings=result.warnings)
    results[i] = compare("both", list(one.table.courses), list(two.table.courses), one, two)
    results[i].block += "\n\nMuốn xem đủ môn của một ngành, bạn hỏi riêng ngành đó nhé."


def _name(scope: Scope) -> str:
    return MAJOR_LABELS[scope.major]


def _split(codes: list[str], scope: Scope, other: Scope) -> tuple[list[str], list[str], dict[str, str]]:
    """Courses the other programme lacks, those it has, and those it has under another code."""
    names = {title_norm(c.course["course_name"]): code for code, c in other.table.courses.items()}
    alone, same, twins = [], [], {}
    for code in codes:
        if code in other.table.courses:
            same.append(code)
        elif twin := names.get(title_norm(scope.table.name(code))):
            twins[code] = twin
        else:
            alone.append(code)
    return alone, same, twins


def _only(codes: list[str], scope: Scope, other: Scope) -> str:
    if not codes:
        return f"Không có môn nào của {_name(scope)} mà {_name(other)} không có"
    return f"{_name(scope)} có {len(codes)} môn mà {_name(other)} không có"


def _lines(head: str, codes: list[str], scope: Scope, marks: str) -> str:
    """One line per block, so that a long difference stays readable."""
    blocks: dict[str, list[str]] = {}
    for code in codes:
        blocks.setdefault(scope.table.groups_of(scope.table.courses[code])[0], []).append(code)
    rows = [f"- **{key} — {scope.table.title(key)}:** " + ", ".join(f"{scope.table.name(c)} ({c})" for c in blocks[key])
            for key in scope.table.rules if key in blocks]
    return f"**{head}{':' if rows else '.'}** {marks}" + ("\n\n" + "\n".join(rows) if rows else "")


def _twins(twins: dict[str, str], scope: Scope, other: Scope) -> str:
    def credits(place: Scope, code: str) -> int:
        return place.table.courses[code].course.get("credits") or 0

    code = max(twins, key=lambda c: abs(credits(scope, c) - credits(other, twins[c])))
    twin = twins[code]
    return (f"Ngoài ra có {len(twins)} môn trùng tên nhưng khác mã, ví dụ {scope.table.name(code)}: {code}, "
            f"{credits(scope, code)} tín chỉ ở {_name(scope)}; {twin}, {credits(other, twin)} tín chỉ ở {_name(other)}.")
