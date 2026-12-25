"""Tool tra_chuong_trinh: a curriculum as an overview or a list of courses, or two compared. No AI call."""

from __future__ import annotations

import re
from typing import Any

from app.hus.diagnostics import MAJOR_LABELS
from app.hus.f2_lookup import title_norm
from app.hus.program_catalog import render_notes
from app.hus.v2.contracts import PipelineAnswer, QuestionFlag
from app.hus.v2.f2_answer import TYPE_LABELS, answer_f2, group_order, parent_groups
from app.hus.v2.table_answer import TableAnswer, filter_courses, table_reply
from app.hus.v3.comparison import (
    asked_comparison,
    compare,
    lacking,
    names_a_programme,
    second_programme,
)
from app.hus.v3.contracts import PROGRAM, Scope, ToolResult
from app.hus.v3.course_sources import _BRACKETED, mentions
from app.schemas.hus import HUSCitation, HUSQuestion

_COURSE_TYPES = {"bat buoc": "required", "required": "required", "tu chon": "elective", "elective": "elective"}
_RANKS = {"nhieu nhat": "most", "most": "most", "it nhat": "least", "least": "least"}
_BEFORE = {"khong can": "none", "none": "none", "co can": "some", "some": "some"}
_COMPARISONS = {"chi co": "only", "chung": "shared", "khac nhau": "both"}
# In a comparison the model adds conditions nobody asked for, which hides most of the answer.
_ASKED_FOR = {"credits": re.compile(r"\d+ ?(?:tin|tc)\b"), "credits_rank": re.compile(r"\b(?:nhieu|it) (?:tin chi |tin )?nhat\b"),
              "prerequisites": re.compile(r"tien quyet|hoc truoc|dieu kien")}
_BLOCK_PREFIX = re.compile(r"^\s*(?:khối|khoi|nhóm|nhom|mục|muc)(?:\s+kiến\s+thức)?\s+", re.IGNORECASE)
_MARKER = re.compile(r"\*\*|\s*\[\d+\]")
# "khung chương trình", "gồm những khối nào": the block of an overview is the whole answer.
_FRAMEWORK = re.compile(r"\bkhung (?:chuong trinh|ctdt)\b|\bcau truc (?:cua )?(?:chuong trinh|ctdt|nganh|khoi)\b"
                        r"|\b(?:cac|nhung|may|bao nhieu) khoi\b|\bkhoi (?:kien thuc )?nao\b")
# Every word such a question may hold. Any other word ("học phí", "ra trường", "tổng", "tự chọn") asks for
# something more or something narrower, so the words of the model are kept.
_FRAMEWORK_WORDS = frozenset(
    "khung chuong trinh ctdt dao tao cau truc khoi kien thuc gom bao nhieu may nhung cac moi tin chi tc "
    "nao gi the sao ra nhu ntn la co duoc khong k ko vay a ah nhe nha nhi oi da u ak "
    "cho minh em toi ban anh chi ad bot chao hoi biet xem voi cua ve trong phai hoc va thi "
    "liet ke giup xin hay trinh bay tom tat day du toan bo hien nay "
    "nganh nay do minh toan khoa may tinh du lieu thong khmt khdl".split())
_BLOCK_WORD = re.compile(r"i{1,3}|iv|v|\d")
_COHORT_WORD = re.compile(r"k\d\d")


def program(args: dict, scope: Scope) -> ToolResult:
    """Overview of the programme or of blocks, or the courses that meet the given conditions."""
    args = args if isinstance(args, dict) else {}
    major, second = args.get("nganh"), args.get("so_voi_nganh")
    asked, scope = scope, scope.for_major(major if isinstance(major, str) else None)
    mode = _COMPARISONS.get(_word(args.get("kieu_so")))
    if mode and (second not in MAJOR_LABELS or second == scope.major):
        second = second_programme(asked.question, scope.major, asked.major)
    other = asked.for_major(second) if isinstance(second, str) and second in MAJOR_LABELS else scope
    wanted = asked_comparison(asked.question, asked.major) if _word(args.get("kieu")) != "tong quan" else None
    if wanted:  # the model often leaves out that two programmes are compared
        mode, scope, other = wanted[0], asked.for_major(wanted[1]), asked.for_major(wanted[2])
    elif other.major != scope.major:
        without = lacking(asked.question, asked.major)
        mode = mode or ("only" if without else "both")
        if mode == "only" and without == scope.major:
            scope, other = other, scope
    blocks, unknown = _blocks(args.get("khoi"), scope)
    if unknown and not blocks:
        return _unknown_blocks(unknown, scope)
    filters = _filters(args)
    if other.major != scope.major:
        return compare(mode, _chosen(filters, blocks, scope),
                       _chosen(filters, [k for k in blocks if k in other.table.rules], other), scope, other)
    kind = _word(args.get("kieu"))
    # "phải học bao nhiêu tín tự chọn" is about a total: no list of every elective.
    listing = bool(set(filters) - {"course_type"}) or (
        kind == "danh sach" or (kind != "tong quan" and bool(filters or blocks)))
    result = _list(args, filters, blocks, scope) if listing else _overview(blocks, scope)
    if unknown:
        result.text += f"\nKhông có khối {', '.join(unknown)} trong chương trình."
        result.complete = False
    return result


# --- reading the arguments ----------------------------------------------------

def _word(value: Any) -> str:
    return " ".join(title_norm(value.replace("_", " ")).split()) if isinstance(value, str) else ""


def _values(value: Any) -> list[str]:
    items = value if isinstance(value, (list, tuple)) else [value]
    return [str(v).strip() for v in items if isinstance(v, (str, int)) and str(v).strip()]


def _blocks(value: Any, scope: Scope) -> tuple[list[str], list[str]]:
    """Known block keys in table order (a parent covers its children), and what is not a block."""
    known = {*scope.table.rules, *parent_groups(scope.table.rules)}
    found, unknown = set(), []
    for written in _values(value):
        for part in re.split(r"[,;]|\bvà\b", written):
            key = _BLOCK_PREFIX.sub("", part).strip(" .").upper()
            if key in known:
                found.add(key)
            elif key:
                unknown.append(part.strip())
    top = [k for k in found if not any(k.startswith(p + ".") for p in found)]
    return sorted(top, key=group_order), list(dict.fromkeys(unknown))


def _filters(args: dict) -> dict[str, Any]:
    """The conditions beside the block, under the names of TableAnswer; unusable values are dropped."""
    found: dict[str, Any] = {
        "course_type": _COURSE_TYPES.get(_word(args.get("loai"))),
        "credits_rank": _RANKS.get(_word(args.get("xep_tin_chi"))),
        "prerequisites": _BEFORE.get(_word(args.get("hoc_truoc"))),
        "credits": _number(args.get("so_tin_chi")),
        "topic": " ".join(_values(args.get("chu_de"))) or None,
    }
    for name in ("mon_thuoc_chu_de", "can_mon", "trong_cac_mon", "tru_mon"):
        found[name] = _values(args.get(name))
    return {k: v for k, v in found.items() if v not in (None, [])}


def _number(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    match = re.match(r"\s*(\d{1,3})\b", str(value))
    return int(match[1]) if match else None


# --- overview -----------------------------------------------------------------

def _overview(blocks: list[str], scope: Scope) -> ToolResult:
    answers = [_answer(scope, "program_structure", group_key=key) for key in blocks or [None]]
    choices = [keys for a in answers for keys in a.facts.get("alternative_groups", [])]
    result = _result(scope, _facts_text(blocks, scope, choices), _join(answers), answers)
    result.complete = _asks_framework(scope.question, blocks)
    result.alternatives = [{key: scope.table.title(key) for key in keys} for keys in choices]
    result.total_credits = scope.table.program["credits_required"]
    return result


def _asks_framework(question: str, blocks: list[str]) -> bool:
    """The question asks for the blocks of the programme and nothing else."""
    words = title_norm(question).replace("tong quan", " ")
    return bool(_FRAMEWORK.search(words)) and all(
        w in _FRAMEWORK_WORDS or _COHORT_WORD.fullmatch(w) or (blocks and _BLOCK_WORD.fullmatch(w)) for w in words.split())


def _facts_text(blocks: list[str], scope: Scope, choices: list[list[str]]) -> str:
    """The programme table without its course rows, narrowed to the asked blocks.

    A model adds up the credits of all blocks, so each alternative block says that only one of them is taken.
    """
    head, _, groups = scope.table.text().split("\n\nCÁC MÔN")[0].partition("\nCÁC KHỐI\n")
    lines = groups.splitlines()
    if blocks:
        lines = [line for line in lines if _under(line.removeprefix("- ").split(" | ")[0], blocks)]
    notes = {key: f" | CHỈ HỌC MỘT trong các khối {', '.join(keys)}; KHÔNG cộng tín chỉ các khối này với nhau"
             for keys in choices for key in keys}
    lines = [line + notes.get(line.removeprefix("- ").split(" | ")[0], "") for line in lines]
    return "\n".join([head.rstrip(), "", "CÁC KHỐI", *lines])


def _under(key: str, blocks: list[str]) -> bool:
    return any(key == b or key.startswith(b + ".") for b in blocks)


# --- course lists -------------------------------------------------------------

_ENOUGH_BY_NAME = 3  # with this many courses named after a topic, the syllabi are not searched


def _list(args: dict, filters: dict[str, Any], blocks: list[str], scope: Scope) -> ToolResult:
    if set(filters) <= {"course_type"}:
        course_type = filters.get("course_type", "all")
        answers = [_answer(scope, "course_list", group_key=key, course_type=course_type) for key in blocks or [None]]
        codes = list(dict.fromkeys(c for a in answers for c in _listed(a)))
        # An empty list is worded by the filter below.
        if codes:
            result = _catalog_result(scope, blocks, answers, codes)
            result.whole = "" if blocks or filters else scope.major
            return result
    return _filtered(filters, blocks, scope)


def _chosen(filters: dict[str, Any], blocks: list[str], scope: Scope) -> list[str]:
    """The courses to compare: all of the programme, or those that meet a condition the student set."""
    question = f" {title_norm(scope.question)} "
    blocks = [k for k in blocks if " khoi " in question or k.lower() in scope.question.lower()]
    kept = {k: v for k, v in filters.items() if k in _ASKED_FOR and _ASKED_FOR[k].search(question)}
    kinds = [kind for words, kind in (("tu chon", "elective"), ("bat buoc", "required")) if words in question]
    if len(kinds) == 1:
        kept["course_type"] = kinds[0]
    topic = title_norm(filters.get("topic") or "")
    if topic and topic in question and not names_a_programme(topic):
        kept["topic"] = filters["topic"]
    return _list({}, kept, blocks, scope).course_codes if kept or blocks else list(scope.table.courses)


def _listed(answer: PipelineAnswer) -> list[str]:
    thesis = answer.facts.get("thesis_options", {})
    return [*answer.facts.get("course_codes", []), *(c for codes in thesis.values() for c in codes)]


def _note_of(rule: dict[str, Any]) -> str:
    """The note without its copy of the title, which names the wrong track for V.2.2 of Toán tin in the data."""
    parts = [part.strip() for part in (rule.get("group_note") or "").split(";")]
    return "; ".join(p for p in parts if p and not ("dinh huong" in title_norm(p) and "chon" not in title_norm(p).replace("tu chon", "")))


def _catalog_result(scope: Scope, blocks: list[str], answers: list[PipelineAnswer], codes: list[str]) -> ToolResult:
    heads = [_MARKER.sub("", _body(a)[0]) for a in answers]
    notes = [f"Ghi chú khối {k}: {note}" for k, rule in scope.table.rules.items()
             if blocks and _under(k, blocks) and (note := _note_of(rule)) not in ("", scope.table.title(k))]
    total = [] if blocks else [f"Tổng yêu cầu {scope.table.program['credits_required']} tín chỉ."]
    lines = [*_intake(answers[0]), *total, *heads, *notes, *_course_rows(scope, codes)]
    return _result(scope, "\n".join(lines), _join(answers), answers, codes)


def _filtered(filters: dict[str, Any], blocks: list[str], scope: Scope) -> ToolResult:
    fields = {k: v for k, v in filters.items() if k in
              ("course_type", "credits", "credits_rank", "prerequisites", "topic")}
    topic_codes, _ = scope.courses(filters.get("mon_thuoc_chu_de"))
    if topic_codes:
        fields["topic_codes"] = topic_codes
        fields.setdefault("topic", "chủ đề được hỏi")
    needs, unknown_needs = scope.courses(filters.get("can_mon"))
    # A condition may be a course of another programme, which only its code can name.
    needs += [v.upper() for v in unknown_needs if re.fullmatch(r"[A-Za-z]{3}\d{4}[A-Za-z]?", v)]
    previous, _ = scope.courses(filters.get("trong_cac_mon"))
    excluded, unknown_excluded = scope.courses(filters.get("tru_mon"))
    for name, found in (("can_mon", needs), ("trong_cac_mon", previous)):
        if name in filters and not found:
            return _unknown_courses(filters[name])
    # model_construct: the length limits of the v2 model reply must not reject a long list here.
    asked = TableAnswer.model_construct(kind="filter", blocks=blocks, needs=needs, exclude=excluded,
                                        from_previous=bool(previous), **fields)
    text, codes = filter_courses(asked, scope.table, previous)
    if not codes and not topic_codes and (meant := scope.courses(filters.get("topic"))[0]):
        # "gt3" is no topic but a course under its short name.
        asked = asked.model_copy(update={"topic_codes": meant})
        text, codes = filter_courses(asked, scope.table, previous)
    text = text.replace("Không có học phần", "Không có môn nào", 1)
    answer = table_reply(scope.resolver, scope.table, text, codes, facts={}, groups=blocks)
    lines = [*_intake(answer), _MARKER.sub("", _body(answer)[0]), *_course_rows(scope, codes)]
    if unknown_excluded:
        lines.append(f"Không nhận ra môn để loại ra: {', '.join(unknown_excluded)}.")
    result = _result(scope, "\n".join(lines), "\n\n".join(_body(answer)), [answer], codes)
    topic = str(filters.get("topic") or "")
    if not topic or len(codes) >= _ENOUGH_BY_NAME or names_a_programme(title_norm(topic)):
        return result
    candidates = list(scope.table.courses)
    if blocks or needs or excluded or previous or set(fields) - {"topic", "topic_codes"}:
        _, candidates = filter_courses(asked.model_copy(update={"topic": None, "topic_codes": []}), scope.table, previous)
    return _with_syllabi(result, topic, [c for c in candidates if c not in codes], scope)


def _with_syllabi(result: ToolResult, topic: str, candidates: list[str], scope: Scope) -> ToolResult:
    """Courses whose name does not show the topic but whose syllabus does ("môn nào dạy mạng nơ-ron")."""
    taught = mentions(topic, candidates, scope.major)
    if not taught:
        return result
    rows = []
    for source, line in taught:
        result.citations.append(source.citation(len(result.citations) + 1))
        if source.major != scope.major:
            kind = "đề cương" if source.full else "tài liệu"
            result.borrowed[source.code] = f"{kind} ngành {MAJOR_LABELS[source.major]} ({source.year})"
        borrowed = "" if source.major == scope.major else (
            f" (theo {'đề cương' if source.full else 'tài liệu'} ngành {MAJOR_LABELS[source.major]} {source.year})")
        rows.append(f"- **{source.name}** ({source.code}): {_BRACKETED.sub('', line)}{borrowed} [{len(result.citations)}]")
    result.text += "\n".join(["", f"Môn có đề cương hoặc tài liệu của Khoa nhắc tới \"{topic}\":", *rows])
    if not result.course_codes:  # no course is named after it, so these are the answer
        result.must_show = True
        result.text = result.text.replace("Không có môn nào về", "Không có môn nào mang tên", 1)
        result.block = "\n".join([f"Các môn có nhắc tới “{topic}” trong đề cương hoặc tài liệu của Khoa:", *rows])
        result.course_codes = [source.code for source, _ in taught]
    return result


def _course_rows(scope: Scope, codes: list[str]) -> list[str]:
    table, rows = scope.table, []
    for code in codes:
        course = table.courses[code]
        kind = course.membership.get("course_type")
        rows.append(f"- {code} | {course.course['course_name']} | {course.course.get('credits')} tín chỉ | "
                    f"{TYPE_LABELS.get(kind, kind)} | khối {', '.join(table.groups_of(course))} | "
                    f"học trước: {table.before(course)}")
    return rows


# --- results ------------------------------------------------------------------

def _answer(scope: Scope, intent: str, **flag: Any) -> PipelineAnswer:
    request = HUSQuestion(question=scope.question[:1000].strip() or "?", major=scope.major, version=scope.version)
    return answer_f2(scope.data, scope.resolver, request, QuestionFlag(
        dataset="f2", intent=intent, standalone_question=request.question, **flag))


def _body(answer: PipelineAnswer) -> list[str]:
    """The paragraphs of a reply without programme heading, review notes and source lines."""
    notes = set(render_notes(answer.warnings))
    return [p for p in answer.reply.split("\n\n")
            if p not in notes and not p.startswith(("### ", "Nguồn [", "Trạng thái"))]


def _intake(answer: PipelineAnswer) -> list[str]:
    return [line for line in answer.reply.split("\n\n")[0].splitlines() if line.startswith("Chương trình áp dụng")]


def _join(answers: list[PipelineAnswer]) -> str:
    return "\n\n".join(dict.fromkeys(p for a in answers for p in _body(a)))


def _citation(answers: list[PipelineAnswer]) -> list[HUSCitation]:
    """One source, numbered [1], pointing at the rows of every list that was combined."""
    citations = [c for a in answers for c in a.citations]
    if len(citations) <= 1:
        return citations
    pointers = sorted({p for c in citations for p in c.locator.get("json_pointers", [])})
    return [citations[0].model_copy(update={"locator": {**citations[0].locator, "json_pointers": pointers}})]


def _result(
    scope: Scope, text: str, block: str, answers: list[PipelineAnswer], codes: list[str] | None = None,
) -> ToolResult:
    return ToolResult(PROGRAM, text, block=block, must_show=codes is not None, course_codes=codes or [],
                      citations=_citation(answers))


def _unknown_blocks(unknown: list[str], scope: Scope) -> ToolResult:
    table = scope.table
    valid = [f"- {k}: {table.title(k)}" for k in table.rules]
    valid += [f"- {k}: khối cha, gồm {', '.join(table.children(k))}" for k in parent_groups(table.rules)]
    text = "\n".join([f"Không có khối {', '.join(unknown)}. Các khối có trong chương trình:", *valid])
    return ToolResult(PROGRAM, text, found=False)


def _unknown_courses(written: list[str]) -> ToolResult:
    text = (f"Không nhận ra môn nào trong: {', '.join(written)}. "
            "Gọi lại công cụ với mã môn trong danh sách.")
    return ToolResult(PROGRAM, text, found=False)
