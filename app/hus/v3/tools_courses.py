"""Tools thong_tin_mon and kiem_tra_hoc_truoc: facts and verdicts read from the curriculum tables, no AI call."""

from __future__ import annotations

import re
from dataclasses import replace
from typing import Any

from app.hus.citations import CitationResolver
from app.hus.diagnostics import MAJOR_LABELS
from app.hus.f2_lookup import title_norm
from app.hus.program_catalog import program_review_note
from app.hus.v2.contracts import PipelineAnswer, QuestionFlag
from app.hus.v2.direct import _CAN_STILL, still_open
from app.hus.v2.f2_answer import TYPE_LABELS, answer_f2
from app.hus.v2.program_table import CODE, ProgramTable
from app.hus.v2.table_answer import (
    _DONE,
    _NOT_DONE,
    BLANK_NOTE,
    TableAnswer,
    course_lines,
    eligibility_answer,
    path_answer,
    table_reply,
)
from app.hus.v3 import eligibility
from app.hus.v3.contracts import COURSE_INFO, PREREQUISITES, Scope, ToolResult
from app.schemas.hus import HUSCitation, HUSQuestion

_MAX_COURSES = 12
_MAX_LATER = 8
_HOURS_LINE = "- **Số giờ theo nguồn:**"
_NOT_WRITTEN = "nguồn không ghi"


def values(value: Any) -> list[str]:
    """What the model wrote in a list field: a list, one string, or nothing."""
    items = value if isinstance(value, list | tuple | set) else [value]
    return [text for item in items if isinstance(item, str | int) and (text := str(item).strip())]


def _labels(table: ProgramTable, codes: list[str]) -> str:
    return ", ".join(f"{table.name(c)} ({c})" for c in codes)


def _unknown_lines(scope: Scope, names: list[str]) -> list[str]:
    lines = []
    for name in names:
        near = scope.similar(name)
        hint = f" Môn có tên gần giống: {_labels(scope.table, near)}." if near else ""
        lines.append(f"Không có môn nào tên «{name}» trong chương trình {scope.table.program['major_name']}.{hint}")
    return lines


_TYPED_CODE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]{3}\d{4}[Ee]?(?![A-Za-z0-9])")


def with_real_codes(question: str, scope: Scope) -> tuple[str, str]:
    """The question with a code typed without, or with a needless, final E put right, and what to tell the student.

    A code of this programme, one its conditions accept, or one of another programme the question names stays.
    """
    table, asked = scope.table, title_norm(question)
    named = [scope.for_major(major).table for major, label in MAJOR_LABELS.items()
             if major != scope.major and title_norm(label) in asked]
    known = {*table.courses, *_outside(table), *(code for other in named for code in other.courses)}
    notes: dict[str, str] = {}

    def mend(match: re.Match[str]) -> str:
        typed = match[0].upper()
        real = typed[:-1] if typed.endswith("E") else f"{typed}E"
        if typed in known or real not in table.courses:
            return match[0]
        notes[typed] = f"Mã đúng là {real} ({table.name(real)}), không phải {typed}."
        return real

    return _TYPED_CODE.sub(mend, question), " ".join(notes.values())


# --- thong_tin_mon -----------------------------------------------------------

class _Sources:
    """Citations of one result, numbered from 1; the same record is listed once."""

    def __init__(self) -> None:
        self.citations: list[HUSCitation] = []
        self._seen: list[tuple[str, str | None, Any]] = []

    def add(self, found: list[HUSCitation]) -> str:
        marks = []
        for citation in found:
            key = (citation.label, citation.quote, citation.locator)
            if key not in self._seen:
                self._seen.append(key)
                self.citations.append(citation.model_copy(update={"citation_id": str(len(self._seen))}))
            marks.append(f"[{self._seen.index(key) + 1}]")
        return " ".join(dict.fromkeys(marks))


def _f2(scope: Scope, resolver: CitationResolver, code: str, intent: str) -> PipelineAnswer:
    question = HUSQuestion(question=scope.question or code, major=scope.major, version=scope.version)
    flag = QuestionFlag(dataset="f2", intent=intent, standalone_question=question.question, course_codes=[code])
    return answer_f2(scope.data, resolver, question, flag)


def _before(table: ProgramTable, code: str) -> str:
    if not table.conditions(code):
        return _NOT_WRITTEN
    shown = table.before(table.courses[code])
    return table.before_short(code) if shown == "không ghi" else shown


def _two_ways(condition: str) -> str:
    """"(A và B) hoặc C" as two ways: a model rewrote it as "A, và B hoặc C", which asks for more."""
    ways = re.fullmatch(r"\((MAT\d.* và .*)\) hoặc ((?:(?! và | hoặc ).)+)", condition)
    return f"một trong hai cách: cách 1 là học cả {ways[1]}; cách 2 là chỉ cần học {ways[2]}, không cần cách 1" if ways else condition


def _with_conditions(table: ProgramTable, codes: list[str]) -> str:
    """Later courses with all their conditions: naming only the asked course reads as if it were enough."""
    rows = [f"{_labels(table, [code])}, cần học trước: {_two_ways(table.before(table.courses[code]))}" for code in codes[:_MAX_LATER]]
    if len(codes) > _MAX_LATER:
        rows.append(_labels(table, codes[_MAX_LATER:]) + " (có thể cần thêm môn khác)")
    return "; ".join(rows)


def _course_facts(scope: Scope, code: str, sources: _Sources, warnings: list[str]) -> tuple[list[str], str]:
    """The fact lines of one course and its line of the short list."""
    table = scope.table
    course = table.courses[code]
    info, hours = (_f2(scope, scope.resolver, code, intent) for intent in ("course_info", "hours"))
    needed_by = table.needed_directly(code)
    whole = table_reply(scope.resolver, table, "", [code, *needed_by], facts={}).citations
    main = sources.add(info.citations if info.status == "answered" else whole)
    hour_line = next((line for line in hours.reply.split("\n") if line.startswith(_HOURS_LINE)), "")
    hour_mark = sources.add(hours.citations) if hour_line else ""
    hour_text = hour_line.removeprefix(_HOURS_LINE).split(" [")[0].strip() or _NOT_WRITTEN
    table_mark = sources.add(whole)
    warnings += [w for answer in (info, hours) for w in answer.warnings]

    name, credits = course.course["course_name"], course.course.get("credits")
    credits_text = f"{credits} tín chỉ" if credits is not None else _NOT_WRITTEN
    kind = course.membership.get("course_type")
    kind_text = TYPE_LABELS.get(kind, kind or _NOT_WRITTEN)
    keys = [k for k in table.groups_of(course) if k in table.rules]
    blocks = "; ".join(f"{k} — {table.title(k)}" for k in keys) or _NOT_WRITTEN
    counted = "không tính" if code in table.not_counted() else "có tính"
    before = _before(table, code)
    lines = [
        f"Môn {name}, mã {code} {main}",
        f"- Số tín chỉ: {credits_text} {main}",
        f"- Số tiết: {hour_text} {hour_mark}".rstrip(),
        f"- Loại: {kind_text} {main}",
        f"- Thuộc khối: {blocks} {main}",
        f"- Tính vào tổng {table.program['credits_required']} tín chỉ của chương trình: {counted} {table_mark}",
        f"- Môn phải học trước: {before} {main}",
        "- Môn cần môn này làm điều kiện học trước (nhắc tới môn nào thì nêu đủ các môn phải học trước của môn đó): "
        + (_with_conditions(table, needed_by) if needed_by else "không môn nào trong chương trình ghi môn này")
        + f" {table_mark}",
    ]
    short = (f"- **{name}** ({code}): {credits_text}, {kind_text}, khối {', '.join(keys) or _NOT_WRITTEN}; "
             f"học trước: {before} {main}")
    return lines, short


def course_info(args: dict, scope: Scope) -> ToolResult:
    """Tool thong_tin_mon."""
    args = args if isinstance(args, dict) else {}
    major = args.get("nganh")
    scope = scope.for_major(major if isinstance(major, str) else None)
    codes, unknown = scope.courses(values(args.get("mon")))
    missing = _unknown_lines(scope, unknown)
    if not codes:
        text = "\n".join(missing) or "Chưa có tên hoặc mã môn. Gọi lại công cụ với trường mon."
        return ToolResult(COURSE_INFO, text, found=False)
    sources, warnings = _Sources(), [program_review_note(scope.table.program)]
    facts = [_course_facts(scope, code, sources, warnings) for code in codes[:_MAX_COURSES]]
    text = ["\n".join(lines) for lines, _ in facts]
    short = [line for _, line in facts]
    if rest := codes[_MAX_COURSES:]:
        note = f"Còn {len(rest)} môn chưa trình bày: {_labels(scope.table, rest)}."
        text.append(note)
        short.append(f"\n{note}")
    return ToolResult(
        COURSE_INFO, "\n\n".join([*text, *missing]), block="\n".join([*short, *(f"\n{line}" for line in missing)]),
        course_codes=codes, citations=sources.citations, warnings=list(dict.fromkeys(warnings)))


# --- kiem_tra_hoc_truoc ------------------------------------------------------

def _outside(table: ProgramTable) -> dict[str, str]:
    """Courses of other programmes that a condition here accepts, with their names."""
    codes = {p for c in table.courses for options in table.conditions(c) for p in options} - set(table.courses)
    return {c: title_norm(table.name(c).removesuffix(" (ngoài ngành)")) for c in sorted(codes)}


def _with_outside_codes(text: str, table: ProgramTable) -> str:
    """"Đại số tuyến tính 2 (ngoài ngành)" with its code, unless two codes share the title."""
    codes: dict[str, list[str]] = {}
    for code in _outside(table):
        codes.setdefault(table.name(code), []).append(code)
    for name, same in codes.items():
        if len(same) == 1 and name.endswith(" (ngoài ngành)"):
            title = name.removesuffix(" (ngoài ngành)")
            text = re.sub(rf"(?<!\w){re.escape(name)}", f"{title} ({same[0]}, ngoài ngành)", text)
    return text


def _split(scope: Scope, value: Any, outside: dict[str, str]) -> tuple[list[str], list[str]]:
    """Like Scope.courses, but a course of another programme that a condition accepts is also known."""
    codes: list[str] = []
    rest: list[str] = []
    for text in values(value):
        found = [c for c, name in outside.items() if c == text.upper() or name == title_norm(text)]
        if found:
            codes += found
        else:
            rest.append(text)
    own, unknown = scope.courses(rest)
    return list(dict.fromkeys([*own, *codes])), unknown


def _conditions_answer(table: ProgramTable, target: str) -> tuple[str, list[str]]:
    name, conditions = table.name(target), table.conditions(target)
    if not conditions:
        return f"Môn học trước của {name}: {_NOT_WRITTEN}. [1]\n\n{BLANK_NOTE}", [target]
    lines = course_lines(table, [target], before=True, facts=False)
    return f"{name} cần học trước {table.condition_text(conditions)}. [1]\n\n{lines}", [target]


def _verdict(a: TableAnswer, table: ProgramTable, question: str, *, chain: bool) -> tuple[str, list[str]] | None:
    if chain and a.targets:
        paths = [path_answer(a.model_copy(update={"targets": [t]}), table) for t in a.targets]
        texts = [text + ("" if table.conditions(t) else f"\n\n{BLANK_NOTE}")
                 for t, (text, _) in zip(a.targets, paths, strict=True)]
        return "\n\n".join(texts), list(dict.fromkeys(c for _, codes in paths for c in codes))
    if len(a.targets) == 1 and not (a.learned or a.not_learned):
        return _conditions_answer(table, a.targets[0])
    own = [c for c in a.not_learned if c in table.courses]
    if own and not (a.targets or a.learned) and _CAN_STILL.search(title_norm(question)):
        return still_open(table, own)
    found = eligibility_answer(a, table, question)
    blank = not (a.learned or a.not_learned) and not all(table.conditions(t) for t in a.targets)
    if found and blank:
        return f"{found[0]}\n\n{BLANK_NOTE}", found[1]
    return found


def prerequisites(args: dict, scope: Scope) -> ToolResult:
    """Tool kiem_tra_hoc_truoc: the verdict is written by code and shown unchanged."""
    args = args if isinstance(args, dict) else {}
    table = scope.table
    outside = _outside(table)
    targets, unknown_targets = scope.courses(values(args.get("mon_muon_hoc")))
    learned, unknown_learned = _split(scope, args.get("da_hoc"), outside)
    not_learned, unknown_not = _split(scope, args.get("chua_hoc"), outside)
    missing = _unknown_lines(scope, list(dict.fromkeys([*unknown_targets, *unknown_learned, *unknown_not])))
    # The student names a course of another programme and the model, not finding it in its list, leaves it out.
    question = title_norm(scope.question)
    if _DONE.search(question) and not _NOT_DONE.search(question):
        learned += [c for c in table.outside_named(scope.question) if c not in learned and c not in not_learned]

    found = None
    if targets or not unknown_targets:
        a = TableAnswer(kind="eligibility", targets=targets[:6], learned=learned[:20], not_learned=not_learned[:20])
        chain = str(args.get("ca_chuoi")).strip().lower() in {"true", "1"}
        asked = scope.question
        if eligibility.asks_to_take(scope):
            # "Trượt X thì học Y được không, X có cần Z không": "có cần" is not about Y, so the verdict is no "Có.".
            asked = re.sub(r"\bco (?=(?:can|phai)\b)", "", title_norm(asked))
        found = _verdict(a, table, asked, chain=chain)
    if found is None:
        need = ("Chưa đủ thông tin để kiểm tra: cần mon_muon_hoc (môn muốn học), hoặc da_hoc / chua_hoc "
                "(môn đã qua, chưa học hoặc trượt).")
        return ToolResult(PREREQUISITES, "\n".join([*missing, need]), found=False)
    body, codes = found
    if targets and not chain:  # the conditions of the courses still missing were not asked about
        body = "\n".join(line for line in body.split("\n")
                         if not (row := re.match(r"- \*\*([A-Z]{3}\d{4}[A-Z]?)\*\*", line)) or row[1] in targets)
    text = _with_outside_codes("\n\n".join([body, *missing]), table)
    return ToolResult(
        PREREQUISITES, text, block=text, must_show=True, verdict=bool(targets),
        course_codes=list(dict.fromkeys([*targets, *(c for c in codes if CODE.fullmatch(c))])),
        citations=table_reply(scope.resolver, table, "", codes, facts={}).citations,
        warnings=[program_review_note(table.program)])


def with_facts(verdict: ToolResult, facts: ToolResult) -> ToolResult:
    """The verdict, then the facts the model looked up: it may still need them."""
    shift = len(verdict.citations)

    def moved(text: str) -> str:
        return re.sub(r"\[([1-9]\d*)\]", lambda m: f"[{int(m[1]) + shift}]", text)

    return replace(
        verdict, text=f"{verdict.text}\n\n{moved(facts.text)}", table_block=moved(facts.block),
        course_codes=list(dict.fromkeys([*verdict.course_codes, *facts.course_codes])),
        citations=[*verdict.citations, *(c.model_copy(update={"citation_id": str(shift + i)})
                                         for i, c in enumerate(facts.citations, 1))],
        warnings=list(dict.fromkeys([*verdict.warnings, *facts.warnings])))
