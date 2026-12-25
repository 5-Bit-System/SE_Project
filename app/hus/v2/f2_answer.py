"""F2 step of the v2 pipeline: code reads the curriculum tables and writes the reply, with no AI call."""

from __future__ import annotations

import json
import re
from typing import Any

from app.hus.citations import CitationResolver, citation_line
from app.hus.f2_lookup import build_f2_extractive_answer, title_norm
from app.hus.program_catalog import program_review_note, render_notes
from app.hus.rag_loader import F2Course, HUSRAGData, Row
from app.hus.v2.contracts import PipelineAnswer, QuestionFlag
from app.hus.v2.layout import tidy_markers
from app.schemas.hus import HUSCitation, HUSQuestion

_COURSE_INTENTS = frozenset({"course_info", "course_code", "credits", "prerequisites", "dependents", "hours"})
_ROMAN = {"I": 1, "V": 5, "X": 10}
TYPE_LABELS = {"required": "bắt buộc", "elective": "tự chọn", "thesis": "khóa luận"}
_SEMESTER_RE = re.compile(r"\b(?:hoc )?k[yi] (?:may|nao|thu may)\b")
_HOUR_LABELS = {"lecture": "lý thuyết", "practice": "thực hành", "self_study": "tự học"}
_INTAKE_RE = re.compile(r"áp dụng từ khóa tuyển sinh (\d{4})")
# The two ways a block title says that one course of a set is enough.
_ONE_OF_SLASH = re.compile(r"(?P<label>[^;,]*?)\s*chọn 1/(?P<total>\d+)", re.IGNORECASE)
_ONE_OF_WORDS = re.compile(r"chọn 1 trong (?P<total>\d+) (?P<label>[^;,.]+)", re.IGNORECASE)


def answer_f2(
    data: HUSRAGData, resolver: CitationResolver, question: HUSQuestion, flag: QuestionFlag
) -> PipelineAnswer:
    answer = _answer(data, resolver, question, flag)
    answer.reply = tidy_markers(answer.reply)
    return answer


def _answer(
    data: HUSRAGData, resolver: CitationResolver, question: HUSQuestion, flag: QuestionFlag
) -> PipelineAnswer:
    version = question.version or next(
        (v for m, v in data.program_scopes().values() if m == question.major), None
    )
    if not version:
        return _missing("Chưa có dữ liệu chương trình cho ngành đã chọn.")
    if flag.intent in _COURSE_INTENTS:
        return _courses_answer(data, resolver, question.model_copy(update={"version": version}), flag)

    program = data.get_f2_program(major=question.major, version=version)
    if program is None:
        return _missing("Chưa có dữ liệu chương trình cho ngành và phiên bản đã chọn.")
    if flag.intent == "program_credits":
        return _program_credits(resolver, program, version)
    if flag.intent in {"course_list", "course_count", "program_structure"}:
        return _Catalog(data, resolver, program, question.major, version, flag).answer()
    return _missing("Chưa hỗ trợ loại câu hỏi này.", diagnostic="unsupported_operation")


def _missing(message: str, *, clarify: bool = False, diagnostic: str = "evidence_unavailable") -> PipelineAnswer:
    return PipelineAnswer(
        reply=message,
        status="needs_clarification" if clarify else "no_information",
        diagnostic="clarification_required" if clarify else diagnostic,
    )


def _finish(
    program: Row, version: str, body: list[str], citation: HUSCitation,
    facts: dict[str, Any], notes: tuple[str, ...] = (),
) -> PipelineAnswer:
    warnings = [*notes, program_review_note(program)]
    heading = f"### {program['major_name']} ({version})"
    # Older students follow another programme, so say whose this is whenever the source does.
    if intake := _INTAKE_RE.search(program.get("source_note") or ""):
        heading += f"\nChương trình áp dụng từ khóa tuyển sinh {intake[1]}."
    reply = "\n\n".join([heading, *body, *render_notes(warnings), citation_line(citation)])
    return PipelineAnswer(reply=reply, citations=[citation], facts=facts, warnings=warnings)


def _program_credits(resolver: CitationResolver, program: Row, version: str) -> PipelineAnswer:
    total = program.get("credits_required")
    if total is None:
        return _missing("Nguồn chưa ghi tổng tín chỉ yêu cầu của chương trình.")
    citation = resolver.program_record(program, {"credits_required": total}, 1)
    facts = {"field": "program_credits", "program_id": program["program_id"], "credits_required": total}
    return _finish(program, version, [f"Chương trình yêu cầu **{total} tín chỉ** [1]."], citation, facts)


# --- one or two courses -----------------------------------------------------

def _courses_answer(
    data: HUSRAGData, resolver: CitationResolver, request: HUSQuestion, flag: QuestionFlag
) -> PipelineAnswer:
    if not flag.course_codes:
        return _missing("Bạn cho mình mã học phần cần hỏi nhé (ví dụ MAT3507).", clarify=True)
    replies, citations, facts, warnings, missing = [], [], [], [], []
    for code in flag.course_codes:
        if flag.intent == "dependents":
            answer = _dependents(data, resolver, request, code)
        elif flag.intent == "course_code":
            answer = _course_code(data, resolver, request, code)
        else:
            field = "credits_and_prerequisites" if flag.intent == "course_info" else flag.intent
            answer = _delegated(data, resolver, request, code, field)
            if flag.intent in {"credits", "hours"}:
                _drop_prerequisite_note(answer)
            if flag.intent == "course_info" and answer.status == "answered":
                _add_group(data, request, code, answer)
        if answer.status != "answered":
            missing.append((f"{code}: {answer.reply}", answer.diagnostic or "evidence_unavailable"))
            continue
        offset = len(citations)
        replies.append(re.sub(r"\[(\d+)\]", lambda m: f"[{int(m[1]) + offset}]", answer.reply))
        citations += [c.model_copy(update={"citation_id": str(offset + i)}) for i, c in enumerate(answer.citations, 1)]
        facts.append(answer.facts)
        warnings += [w for w in answer.warnings if w not in warnings]
    if not replies:
        return _missing("\n".join(text for text, _ in missing), diagnostic=missing[0][1])
    codes = [f["course_code"] for f in facts]
    merged = {**facts[0], "course_codes": codes} if len(facts) == 1 else {
        "field": flag.intent, "course_codes": codes, "courses": facts}
    if flag.intent == "course_code":
        replies = ["\n".join(replies)]
    elif flag.intent == "dependents":
        replies += render_notes(warnings)
    elif len(replies) > 1 and flag.intent == "credits":
        replies = _credit_lines(replies, facts, warnings, flag.series, question=request.question)
    elif len(replies) > 1:
        # Keep one copy of a note that every section repeats.
        blocks = [reply.split("\n\n") for reply in replies]
        replies = list(dict.fromkeys(b for parts in blocks for b in parts))
    if _SEMESTER_RE.search(title_norm(request.question)):
        replies.append("Bảng chương trình không ghi môn học ở học kỳ nào; bạn xem kế hoạch học tập của Khoa.")
    reply = "\n\n".join([*replies, *(text for text, _ in missing), *map(citation_line, citations)])
    return PipelineAnswer(reply=reply, citations=citations, facts=merged, warnings=warnings)


def _delegated(
    data: HUSRAGData, resolver: CitationResolver, request: HUSQuestion, code: str, field: str
) -> PipelineAnswer:
    """The existing extractive answer for one course, without its source lines (re-added after numbering)."""
    answer = build_f2_extractive_answer(data, resolver, request, course_code=code, field=field)
    if answer.status != "answered":
        return _missing(answer.reply, diagnostic=answer.diagnostic.code if answer.diagnostic else "evidence_unavailable")
    body = "\n\n".join(b for b in answer.reply.split("\n\n") if not b.startswith("Nguồn ["))
    body = re.sub(r"\{[^{}]*\}", _hours_text, body)
    return PipelineAnswer(reply=body, citations=answer.citations, facts=answer.facts, warnings=answer.warnings)


def _course_code(
    data: HUSRAGData, resolver: CitationResolver, request: HUSQuestion, code: str
) -> PipelineAnswer:
    """Only the code was asked for: one sentence with the course's own sources, nothing else about it."""
    answer = _delegated(data, resolver, request, code, "name")
    if answer.status != "answered":
        return answer
    refs = "".join(f" [{c.citation_id}]" for c in answer.citations)
    reply = f"Mã học phần của **{answer.facts['course_name']}** là **{code}**{refs}."
    facts = {**answer.facts, "field": "course_code", "value": code}
    return PipelineAnswer(reply=reply, citations=answer.citations, facts=facts)


def _drop_prerequisite_note(answer: PipelineAnswer) -> None:
    """A note about prerequisites means nothing under a number of credits or hours."""
    kept = [w for w in answer.warnings if "xét tiên quyết" not in w]
    if len(kept) < len(answer.warnings):
        facts_block = answer.reply.split("\n\n")[0]
        answer.reply = "\n\n".join([facts_block, *render_notes(kept)])
        answer.warnings = kept


def _credit_lines(replies: list[str], facts: list[dict[str, Any]], warnings: list[str], series: str | None,
                  *, question: str) -> list[str]:
    """Several courses asked for their credits only: one line each instead of one heading each."""
    lines = []
    for reply, fact in zip(replies, facts, strict=True):
        value = next(line for line in reply.split("\n") if line.startswith("- **Số tín chỉ:**"))
        lines.append(f"- **{fact['course_code']} — {fact['course_name']}:**{value.removeprefix('- **Số tín chỉ:**')}")
    values = [int(m[1]) if (m := re.search(r":\*\* (\d+) tín chỉ", line)) else None for line in lines]
    if re.search(r"\b(?:tong|cong lai)\b", title_norm(question)) and None not in values:
        lines.append(f"\n**Tổng: {sum(values)} tín chỉ.**")
    head = [f"{series} gồm {len(lines)} môn:"] if series else []
    return [*head, "\n".join(lines), *render_notes(warnings)]


def _add_group(data: HUSRAGData, request: HUSQuestion, code: str, answer: PipelineAnswer) -> None:
    """Say which block of the curriculum the course is in, right after its credits."""
    course = data.get_f2_course(code, major=request.major, version=request.version)
    titles = {r["group_key"]: r["group_title"].split(";")[0].strip()
              for r in data.f2_group_rules(major=request.major, version=request.version)}
    keys = [k for k in dict.fromkeys(r["group_key"] for r in course.source_rows) if k in titles]
    answer.facts = {**answer.facts, "field": "course_info", "group_keys": keys}
    if not keys:
        return
    kind = course.membership.get("course_type")
    refs = "".join(f" [{i}]" for i in range(1, len(course.source_rows) + 1))
    blocks, label = "; ".join(f"{k} — {titles[k]}" for k in keys), TYPE_LABELS.get(kind, str(kind))
    # "Kiến thức nhóm ngành bắt buộc (bắt buộc)" says it twice.
    said = title_norm(label) in title_norm(blocks)
    line = f"- **Thuộc khối:** {blocks}{'' if said else f' ({label})'}{refs}"
    head, credits, rest = answer.reply.split("\n", 2)
    answer.reply = "\n".join([head, credits, line, rest])


def _dependents(data: HUSRAGData, resolver: CitationResolver, request: HUSQuestion, code: str) -> PipelineAnswer:
    """One source for the whole list: each dependency is stated in the dependent course's own row."""
    course = data.get_f2_course(code, major=request.major, version=request.version)
    program = data.get_f2_program(major=request.major, version=request.version)
    if course is None or program is None:
        return _missing("Không có môn này trong ngành và phiên bản đã chọn.")
    dependents = sorted(
        (c for c in data.f2_courses(major=request.major, version=request.version)
         if any(p.get("prerequisite_course_code") == code for p in c.prerequisites)),
        key=lambda c: c.course_code,
    )
    codes = [c.course_code for c in dependents]
    citation = resolver.program_record(program, {"course_code": code, "dependents": codes}, 1)
    pointers = sorted({p for c in dependents or [course] for p in c.provenance["source_row_pointers"]})
    citation = citation.model_copy(update={"locator": {
        "evidence_path": citation.locator["evidence_path"], "json_pointers": pointers}})
    head = (f"**{len(codes)} học phần ghi môn này trong điều kiện tiên quyết** [1]:" if codes
            else "Không có học phần nào trong chương trình ghi môn này là tiên quyết [1].")
    lines = [f"- {_named(c)}" for c in dependents]
    warnings = [program_review_note(program)]
    body = "\n".join([f"### {code} — {course.course['course_name']} ({request.version})", head, *lines])
    facts = {"field": "dependents", "course_code": code, "course_name": course.course["course_name"],
             "value": codes}
    return PipelineAnswer(reply=body, citations=[citation], facts=facts, warnings=warnings)


def _hours_text(match: re.Match[str]) -> str:
    try:
        hours = json.loads(match[0])
    except ValueError:
        return match[0]
    return ", ".join(f"{_HOUR_LABELS.get(k, k)} {v}" for k, v in hours.items() if v is not None)


# --- course lists, counts and program structure -----------------------------

def group_order(key: str) -> tuple[int, ...]:
    head, *rest = key.split(".")
    values = [_ROMAN.get(ch, 0) for ch in head]
    roman = sum(-v if v < following else v for v, following in zip(values, [*values[1:], 0], strict=True))
    return (roman, *(int(part) for part in rest if part.isdigit()))


def parent_groups(keys: Any) -> list[str]:
    """'V' and 'V.2' for V.2.1: students name a block by its parent, which often has no row of its own."""
    known = list(keys)
    parents = {k.rsplit(".", n)[0] for k in known for n in range(1, k.count(".") + 1)}
    return sorted(parents - set(known), key=group_order)


def _note_parts(rule: Row) -> list[str]:
    return [part.strip().rstrip(".") for part in (rule.get("group_note") or "").split(";") if part.strip()]


def _named(course: F2Course) -> str:
    return f"{course.course['course_name']} ({course.course_code})"


def _credit_sum(courses: list[F2Course]) -> int | None:
    values = [c.course.get("credits") for c in courses]
    return None if None in values else sum(values)


def _shown(credits: int | None) -> str:
    return "chưa rõ" if credits is None else str(credits)


def _kind_order(course: F2Course) -> int:
    """Required courses are shown first; "môn đầu tiên đó" must mean the same order as the reply."""
    kind = course.membership.get("course_type")
    return list(TYPE_LABELS).index(kind) if kind in TYPE_LABELS else len(TYPE_LABELS)


class _Catalog:
    def __init__(
        self, data: HUSRAGData, resolver: CitationResolver, program: Row,
        major: str, version: str, flag: QuestionFlag,
    ):
        self.resolver, self.program, self.version, self.flag = resolver, program, version, flag
        rules = sorted(data.f2_group_rules(major=major, version=version), key=lambda r: group_order(r["group_key"]))
        self.rules = {r["group_key"]: r for r in rules}
        # A course may be printed in several group tables, so membership comes from every source row.
        members: dict[str, dict[str, tuple[int, F2Course]]] = {key: {} for key in self.rules}
        for course in data.f2_courses(major=major, version=version):
            for row in course.source_rows:
                members.setdefault(row["group_key"], {})[course.course_code] = (row["source_row_number"] or 0, course)
        self.members = {
            key: [c for _, c in sorted(found.values(), key=lambda v: (_kind_order(v[1]), v[0], v[1].course_code))]
            for key, found in members.items()
        }
        # Groups whose notes share the same "chọn một ..." sentence are alternatives of each other.
        shared: dict[str, list[str]] = {}
        for key, rule in self.rules.items():
            parts = _note_parts(rule)
            start = next((i for i, part in enumerate(parts) if "chon mot" in title_norm(part)), None)
            if start is not None:
                # The rest of the sentence ("tổng khối V.2 chỉ 15 tín chỉ") belongs to the choice.
                shared.setdefault("; ".join(parts[start:]), []).append(key)
        self.alternatives = {clause: keys for clause, keys in shared.items() if len(keys) > 1}
        self.thesis = [
            keys for keys in self.alternatives.values()
            if any(c.membership.get("course_type") == "thesis" for k in keys for c in self.members[k])
        ]
        self.thesis_keys = {k for keys in self.thesis for k in keys}

    def answer(self) -> PipelineAnswer:
        wanted = self.flag.group_key
        self.keys = [k for k in self.rules if not wanted or k == wanted or k.startswith(wanted + ".")]
        if not self.keys:
            return _missing(f"Không có khối kiến thức {wanted} trong chương trình này.")
        if self.flag.intent == "program_structure":
            return self._structure()
        return self._count() if self.flag.intent == "course_count" else self._list()

    # shared pieces

    def _filtered(self, key: str) -> list[F2Course]:
        kind = self.flag.course_type
        return [c for c in self.members[key] if kind == "all" or c.membership.get("course_type") == kind]

    def _sections(self) -> list[tuple[str, list[F2Course]]]:
        """Selected groups with matching courses; thesis choices are kept apart from required courses."""
        required = self.flag.course_type == "required"
        return [(k, self._filtered(k)) for k in self.keys
                if self._filtered(k) and not (required and k in self.thesis_keys)]

    def _thesis_shown(self) -> list[list[str]]:
        return [keys for keys in self.thesis if set(keys) & set(self.keys)]

    def _choice_lines(self, keys: list[str], seen: set[str]) -> list[str]:
        lines = []
        for clause, members in self.alternatives.items():
            if clause not in seen and set(members) & set(keys):
                seen.add(clause)
                lines.append(f"**{' / '.join(members)}:** {clause}.")
        return lines

    def _title(self, key: str) -> tuple[str, list[str]]:
        """'Kiến thức chung; ngoại ngữ B1 chọn 1/7, ...' -> the name and the rules printed after it."""
        name, *rules = [p.strip() for p in self.rules[key]["group_title"].split(";") if p.strip()]
        return name, [f"{p[0].upper()}{p[1:].rstrip('.')}." for p in rules]

    def _one_of(self, key: str) -> tuple[str, int] | None:
        """(what is chosen, out of how many) when the block's title says to take one course of a set."""
        title = self.rules[key].get("group_title") or ""
        found = _ONE_OF_SLASH.search(title) or _ONE_OF_WORDS.search(title)
        if not found:
            return None
        label = found["label"].strip()
        return f"{label[0].upper()}{label[1:]}", int(found["total"])

    def _set_to_choose(self, key: str, courses: list[F2Course]) -> list[F2Course]:
        """The listed courses that are that set; empty unless their number and credits match what one line says."""
        choice = self._one_of(key)
        found = [c for c in courses if c.membership.get("course_type") == "elective"]
        same_credits = len({c.course.get("credits") for c in found}) == 1 and found[0].course.get("credits") is not None
        return found if choice and len(found) == choice[1] and same_credits else []

    def _readable(self, part: str) -> str:
        """'CME1000, PES1000 không tính ...' -> the same sentence with the course names of this programme."""
        names = {c.course_code: c.course["course_name"] for cs in self.members.values() for c in cs}

        def spell(match: re.Match[str]) -> str:
            found = [names.get(code, code) for code in match[0].split(", ")]
            return " và ".join([", ".join(found[:-1]), found[-1]]) if len(found) > 1 else found[0]

        return re.sub(r"[A-Z]{3}\d{4}[A-Z]?(?:, [A-Z]{3}\d{4}[A-Z]?)*", spell, part)

    def _extra_notes(self, key: str, *, choice_listed: bool = False) -> list[str]:
        """Rules inside one group that change how its list must be read; `choice_listed` drops the one-of rule."""
        rule = self.rules[key]
        title = title_norm(rule.get("group_title") or "")
        # The note repeats the rules of the title with exact course codes, so it wins when both exist.
        parts = [
            part for part in _note_parts(rule)
            if not any(part in clause for clause in self.alternatives) and title_norm(part) not in title
            and any(t in title_norm(part) for t in ("chon mot", "khong tinh vao tong"))
        ]
        notes = [f"{self._readable(p)[0].upper()}{self._readable(p)[1:]}." for p in parts
                 if not (self._one_of(key) and "chon mot" in title_norm(p))]
        choice = self._one_of(key)
        if not parts:
            notes = [r for r in self._title(key)[1] if not (choice and _ONE_OF_WORDS.search(r))]
        if choice and not choice_listed:
            notes.insert(0, f"{choice[0]}, chọn 1 trong {choice[1]}.")
        return notes

    def _lines(self, key: str, courses: list[F2Course]) -> str:
        """Course lines of one block, split by kind only when the block holds more than one."""
        chosen = self._set_to_choose(key, courses)
        kinds = list(dict.fromkeys(c.membership.get("course_type") for c in courses))
        lines = []
        for kind in kinds:
            if len(kinds) > 1:
                label = TYPE_LABELS.get(kind, str(kind))
                lines.append(f"**{label[0].upper()}{label[1:]}**")
            own = [c for c in courses if c.membership.get("course_type") == kind]
            if kind == "elective" and chosen:
                what, total = self._one_of(key)
                names = ", ".join(_named(c) for c in chosen)
                lines.append(f"- {what}, chọn 1 trong {total}: {names}, mỗi môn {chosen[0].course.get('credits')} tín chỉ")
            else:
                lines += [f"- {_named(c)}, {_shown(c.course.get('credits'))} tín chỉ" for c in own]
        return "\n".join(lines)

    def _only_kind(self, key: str, courses: list[F2Course]) -> str:
        """The kind to state once for a whole block; empty when mixed or when its name already says it."""
        kinds = {c.membership.get("course_type") for c in courses}
        label = TYPE_LABELS.get(kinds.pop(), "") if len(kinds) == 1 else ""
        return "" if title_norm(label) in title_norm(self._title(key)[0]) else label

    def _heading(self, key: str) -> str:
        return f"{key} — {self._title(key)[0]}"

    def _label(self) -> str:
        kind = self.flag.course_type
        return "học phần" if kind == "all" else f"học phần {TYPE_LABELS[kind]}"

    def _scope(self) -> str:
        if not self.flag.group_key:
            return "toàn chương trình"
        key = self.flag.group_key
        return f"khối {self._heading(key)}" if key in self.rules else f"khối {key}"

    def _thesis_section(self) -> list[str]:
        blocks = []
        for keys in self._thesis_shown():
            blocks.append(f"**Khóa luận hoặc học phần thay thế ({' / '.join(keys)}): chỉ chọn một phương án**, "
                          "không tính vào số học phần bắt buộc ở trên [1].")
            blocks += [f"**{self._heading(k)}**\n{self._lines(k, self.members[k])}" for k in keys]
        return blocks

    def _facts(self, sections: list[tuple[str, list[F2Course]]]) -> dict[str, Any]:
        codes = list(dict.fromkeys(c.course_code for _, courses in sections for c in courses))
        facts = {
            "field": self.flag.intent, "program_id": self.program["program_id"],
            "course_type": self.flag.course_type, "group_key": self.flag.group_key,
            "course_codes": codes, "course_count": len(codes),
            "groups": [{"group_key": k, "course_count": len(cs), "credits": _credit_sum(cs),
                        "course_codes": [c.course_code for c in cs]} for k, cs in sections],
            "alternative_groups": [keys for keys in self.alternatives.values() if set(keys) & set(self.keys)],
        }
        if self.flag.course_type == "required":
            facts["thesis_options"] = {
                k: [c.course_code for c in self.members[k]] for keys in self._thesis_shown() for k in keys}
        return facts

    def _citation(self, sections: list[tuple[str, list[F2Course]]], value: Row) -> HUSCitation:
        """One decision citation per reply, pointing at every source row and group rule it was built from."""
        citation = self.resolver.program_record(self.program, value, 1)
        courses = [c for _, cs in sections for c in cs]
        courses += [c for keys in self._thesis_shown() for k in keys for c in self.members[k]]
        pointers = {p for c in courses for p in c.provenance["source_row_pointers"]}
        pointers |= {self.rules[k]["citation"]["json_pointer"] for k in self.keys}
        return citation.model_copy(update={"locator": {
            "evidence_path": citation.locator["evidence_path"], "json_pointers": sorted(pointers)}})

    def _done(
        self, body: list[str], sections: list[tuple[str, list[F2Course]]],
        notes: tuple[str, ...] = (), extra: dict[str, Any] | None = None,
    ) -> PipelineAnswer:
        facts = {**self._facts(sections), **(extra or {})}
        citation = self._citation(sections, {"course_codes": facts["course_codes"],
                                             "group_keys": self.keys})
        return _finish(self.program, self.version, body, citation, facts, notes)

    # intents

    def _list(self) -> PipelineAnswer:
        sections = self._sections()
        required = self.flag.course_type == "required"
        codes = {c.course_code for _, cs in sections for c in cs}
        single = len(sections) == 1 and sections[0][0] == self.flag.group_key
        headline = f"{self._scope()[0].upper()}{self._scope()[1:]}: {len(codes)} {self._label()}"
        if single:
            headline += self._need(sections[0][0])
        if not codes:
            headline = f"Danh mục {self._scope()} không có {self._label()}"
        body = [f"**{headline}** [1]."]
        seen: set[str] = set()
        for key, courses in sections:
            body += self._choice_lines([key], seen)
            block = self._extra_notes(key, choice_listed=bool(self._set_to_choose(key, courses)))
            # A filtered list already names the kind in its headline.
            kind = self._only_kind(key, courses) if self.flag.course_type == "all" else ""
            if not single:
                count = f"{len(courses)} học phần{f' {kind}' if kind else ''}{self._need(key)}"
                block.insert(0, f"**{self._heading(key)}** ({count}) [1]")
            elif kind:
                block.insert(0, f"Đều là học phần {kind}.")
            body.append("\n".join([*block, self._lines(key, courses)]))
        if required:
            body += self._thesis_section()
        else:
            # A choice whose other group has no matching course (thesis among electives) still has to be said.
            body += self._choice_lines(self.keys, seen) if self._thesis_shown() else []
        return self._done(body, sections)

    def _count(self) -> PipelineAnswer:
        sections = self._sections()
        codes = {c.course_code for _, cs in sections for c in cs}
        body = [f"**{len(codes)} {self._label()}** trong danh mục {self._scope()} [1]."]
        if len(sections) == 1:
            body += self._courses_to_take(*sections[0])
        if len(sections) > 1:
            body.append("\n".join(f"- {self._heading(k)}: {len(cs)} học phần" for k, cs in sections))
            if sum(len(cs) for _, cs in sections) > len(codes):
                body.append("Một số học phần được ghi ở nhiều nhóm nên tổng theo nhóm lớn hơn số mã học phần.")
        if self.flag.course_type == "required":
            for keys in self._thesis_shown():
                body.append(f"Chưa tính khóa luận/học phần thay thế: chọn một trong các nhóm {', '.join(keys)}.")
        else:
            seen: set[str] = set()
            body += self._choice_lines([k for k, _ in sections], seen)
        note = ("Đây là số học phần có trong danh mục, không phải số môn mỗi sinh viên phải học.",)
        return self._done(body, sections, note)

    def _courses_to_take(self, key: str, courses: list[F2Course]) -> list[str]:
        """'phải học mấy môn': the minimum credits in courses, when every course of the block weighs the same."""
        minimum = self.rules[key].get("min_credits_if_selected")
        credits = {c.course.get("credits") for c in courses}
        if minimum is None or len(credits) != 1 or None in credits or not (each := credits.pop()):
            return []
        return [f"Bạn cần tối thiểu {minimum} tín chỉ ở khối này; mỗi môn {each} tín chỉ, tức ít nhất "
                f"{-(-minimum // each)} môn."]

    def _minimum(self, key: str) -> str:
        minimum = self.rules[key].get("min_credits_if_selected")
        return "chưa ghi tín chỉ tối thiểu" if minimum is None else f"{minimum} tín chỉ"

    def _need(self, key: str) -> str:
        """The credits a student needs in the block, never the sum of the catalogue: most blocks offer more."""
        minimum = self.rules[key].get("min_credits_if_selected")
        return "" if minimum is None else f"; cả khối cần tối thiểu {minimum} tín chỉ"

    def _outline(self) -> str:
        """Groups as nested bullets: a group sits under its parent, alternatives under their choice."""
        lines, seen = [], set()
        for key in self.keys:
            lines += [f"- {line}" for line in self._choice_lines([key], seen)]
            nested = any(key in keys for keys in self.alternatives.values()) or any(
                key.startswith(k + ".") for k in self.keys)
            indent = "  " if nested else ""
            lines.append(f"{indent}- **{self._heading(key)}:** {self._minimum(key)}")
            lines += [f"{indent}  - {rule}" for rule in self._extra_notes(key)]
        return "\n".join(lines)

    def _details(self) -> tuple[list[str], list[tuple[str, list[F2Course]]]]:
        """One block per group with its courses."""
        blocks, listed, seen = [], [], set()
        for key in self.keys:
            blocks += self._choice_lines([key], seen)
            children = [k for k in self.rules if k.startswith(key + ".")]
            inside = f", gồm các nhóm {', '.join(children)}" if children else ""
            courses = [] if children else self._filtered(key)
            kind = self._only_kind(key, courses)
            need = self._minimum(key) + (f", {kind}" if kind else "")
            block = [f"**{self._heading(key)}** ({need}{inside}) [1]",
                     *self._extra_notes(key, choice_listed=bool(courses and self._set_to_choose(key, courses)))]
            if courses:
                block.append(self._lines(key, courses))
                listed.append((key, courses))
            blocks.append("\n".join(block))
        return blocks, listed

    def _structure(self) -> PipelineAnswer:
        total = self.program.get("credits_required")
        head = (f"Cấu trúc {self._scope()} [1]." if self.flag.group_key
                else f"Chương trình yêu cầu **{_shown(total)} tín chỉ** [1].")
        head += " Số tín chỉ ghi ở mỗi khối là mức tối thiểu."
        blocks, listed = self._details() if self.flag.detail == "full" else ([self._outline()], [])
        groups = [{"group_key": k, "min_credits": self.rules[k].get("min_credits_if_selected")} for k in self.keys]
        extra = {"credits_required": total, "program_groups": groups, "detail": self.flag.detail}
        return self._done([head, *blocks], listed, extra=extra)
