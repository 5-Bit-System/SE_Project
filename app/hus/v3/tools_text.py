"""The two tools that read prose: documents about a programme (F1) and about its courses (syllabi, else AI text: F3)."""

from __future__ import annotations

import re
from itertools import zip_longest
from typing import Any

from app.hus.diagnostics import MAJOR_LABELS
from app.hus.f2_lookup import title_norm
from app.hus.graph.nodes import _program_type
from app.hus.rag_loader import RAGChunk
from app.hus.retrieval import _body
from app.hus.v2.course_briefs import CourseBrief, brief_for
from app.hus.v2.evidence import (
    _NO_OUTCOMES,
    _OTHER_PROGRAMME_RE,
    _SECTION_TITLES,
    _WHOLE_SECTION_CHARS,
    _brief_blocks,
    _readable,
    _section,
    _section_body,
    _text,
    _topics,
)
from app.hus.v3.contracts import COURSE_TEXT, PROGRAM_TEXT, Scope, ToolResult
from app.hus.v3.course_sources import _BRACKETED, FIELDS, CourseSource, source_for
from app.hus.v3.toolset import SECTIONS

_FIELD_OF = dict(zip(SECTIONS, ("introduction", "careers", "further_study", "objectives"), strict=True))
_PROGRAM_CHARS = 9_000
_BLOCK_CHARS = 3_500
_MAX_COURSES = 4
_COURSE_CHARS = 6_000
_ALL_COURSES_CHARS = 12_000
_MIN_COURSE_CHARS = 3_000
_STANDARD = "Chương trình chuẩn"
_NOT_HELD = (
    "Dữ liệu này KHÔNG có đề cương chính thức, hình thức thi, trọng số điểm, giáo trình, đánh giá độ khó, "
    "số tín chỉ hay môn học trước; phần do AI soạn \"không thấy nhắc\" một nội dung không có nghĩa là môn \"không dạy\"."
)
_FROM_SYLLABUS = (
    "Đề cương đã đọc đầy đủ: nội dung nào không có trong đó thì nói \"đề cương không nhắc tới\". "
    "Số tín chỉ và môn học trước không lấy từ đây.")
_PARTLY_HELD = (
    "Chỉ phần ghi \"Theo đề cương\" hoặc \"Theo tài liệu\" là của Khoa. Mục nào không có ở trên (cách tính điểm, giáo trình...) "
    "thì nói chưa có thông tin; không thấy nhắc một nội dung không có nghĩa là môn \"không dạy\".")
_AI_IS_OFF = "Sinh viên chưa bật “Cho phép kiến thức AI tham khảo”, nên không xem được phần do AI soạn."
_SOURCE_CHARS = 16_000
_ALL_SOURCES_CHARS = 24_000
_COMPACT_CHAPTERS = 8
_LINE_SIGN = re.compile(r"^[-•+*–−▪]\s*")
HARDNESS_NOTE = "Nhận xét về độ khó là kiến thức tham khảo từ AI."
_HARD = re.compile(r"\b(?:do kho|(?:kho|de) (?:khong|k|ko|hong|nhat|hon|hay|lam)|co kho)\b")
_STUDY = re.compile(r"\b(?:cach hoc|nen hoc|hoc (?:(?!tinh|diem|thi|kiem|danh)\w+ ){0,7}(?:the nao|nhu nao|sao)|meo|on tap|on thi|tu hoc|hoc tot|bat dau tu dau|chuan bi)\b")
# Which part of a syllabus a question is about; tested on the question without accents.
_ASKED_FIELDS = {
    "assessment": re.compile(r"\b(?:tinh diem|cham diem|trong so|danh gia|kiem tra|diem|thi|giua ki|cuoi ki|giua ky|cuoi ky|phan tram)\b"),
    "textbooks": re.compile(r"\b(?:giao trinh|tai lieu|sach|hoc lieu)\b"),
    "outcomes": re.compile(r"\bchuan dau ra\b"),
    "objectives": re.compile(r"\bmuc tieu\b"),
}


def _names(value: Any) -> list[str]:
    """What the model wrote where a list of courses is expected."""
    values = value if isinstance(value, (list, tuple)) else [value]
    return [s for v in values if isinstance(v, (str, int)) and (s := str(v).strip())]


def _first(value: Any) -> str:
    return next(iter(_names(value)), "")


def _within(chunks: list[RAGChunk], limit: int) -> list[RAGChunk]:
    """Whole passages up to `limit` characters; the first is kept even when it alone is longer."""
    kept: list[RAGChunk] = []
    size = 0
    for chunk in chunks:
        length = len(_readable(chunk))
        if not kept or size + length <= limit:
            kept.append(chunk)
            size += length
    return kept


# F1: the programme


def _programme_passages(chunks: list[RAGChunk], field: str, others: bool) -> list[RAGChunk]:
    """The standard programme first; talented and high-quality ones only when the student asks."""
    found = _section(chunks, field, standard_only=True)
    if others:
        rest = [c for c in chunks if _program_type(c.metadata) != _STANDARD]
        found += _section(rest, field, standard_only=False)
    return found


def _selection(chunks: list[RAGChunk], section: str, others: bool) -> list[RAGChunk]:
    """The asked section; "gioi_thieu" also says what the programme is about, not only when it began."""
    field = _FIELD_OF[section]
    found = _programme_passages(chunks, field, others)
    if section != "gioi_thieu" or not found:
        return _within(found, _PROGRAM_CHARS)
    found = found + _programme_passages(chunks, "objectives", others)
    careers = _programme_passages(chunks, "careers", others)
    if sum(len(_readable(c)) for c in careers) <= _WHOLE_SECTION_CHARS:
        found += careers
    return _within(found, _PROGRAM_CHARS)


def _numbered(passages: list[RAGChunk]) -> str:
    lines: list[str] = []
    heading = None
    for number, chunk in enumerate(passages, 1):
        field, kind = chunk.metadata.get("field"), _program_type(chunk.metadata)
        if field != heading:
            heading = field
            lines.append(f"{_SECTION_TITLES.get(field, field)}:")
        label = "" if kind == _STANDARD else f"({kind}) "
        lines.append(f"[{number}] {label}{_readable(chunk)}")
    return "\n\n".join(lines)


def _programme_block(passages: list[RAGChunk], field: str, major: str) -> str:
    """The asked section as code shows it; its [n] are the first citations of the result."""
    asked = [c for c in passages if c.metadata.get("field") == field]
    shown = _within(asked, _BLOCK_CHARS)
    standard = [c for c in shown if _program_type(c.metadata) == _STANDARD]
    if shown and standard == shown[: len(standard)]:
        blocks = [_section_body(standard, field, major)] if standard else []
        for number, chunk in enumerate(shown[len(standard):], len(standard) + 1):
            blocks.append(f"**{_program_type(chunk.metadata)}:** {_readable(chunk)} [{number}]")
    else:
        blocks = [_section_body(shown, field, major)]
    if len(shown) < len(asked):
        blocks.append("Phần này trong tài liệu còn dài hơn đoạn trích trên.")
    return "\n\n".join(blocks)


def _warnings(passages: list[RAGChunk]) -> list[str]:
    warnings = [w for c in passages if (w := c.metadata.get("warning"))]
    if any(c.metadata.get("review_status") == "include_markdown" for c in passages):
        warnings.append("Nguồn được duyệt trên Markdown; chưa đối chiếu PDF/DOCX gốc.")
    return list(dict.fromkeys(warnings))


def _asks_missing_outcomes(question: str, chunks: list[RAGChunk]) -> bool:
    return "chuan dau ra" in title_norm(question) and not any(
        "chuan dau ra" in title_norm(_text(c)) for c in chunks)


# A programme or a year the data does not hold. Tested on the question without accents.
_VARIANTS = {"chat luong cao": "high_quality", "clc": "high_quality", "tai nang": "talent", "tien tien": "advanced"}
_VARIANT_NAMES = {"high_quality": "chất lượng cao", "talent": "tài năng", "advanced": "tiên tiến"}
_DATED = re.compile(r"\b(chat luong cao|clc|tai nang|tien tien|chuan|chuong trinh(?: dao tao)?|ctdt)(?: nam)? (20[0-2]\d)\b")
_COMPARES = re.compile(r"\bso sanh\b|\bkhac (?:gi|nhau)\b")
_SECTION_WORDS = {
    "viec_lam": re.compile(r"\b(?:viec lam|ra truong (?:\w+ )?lam|co hoi nghe nghiep)\b"),
    "muc_tieu": re.compile(r"\b(?:muc tieu|chuan dau ra)\b"),
    "hoc_tiep": re.compile(r"\b(?:hoc tiep|sau dai hoc|nang cao trinh do)\b"),
    "gioi_thieu": re.compile(r"\bgioi thieu\b"),
}
# Something a section of the documents does not answer, so the model has to read the whole question.
_MORE_THAN_A_SECTION = re.compile(r"\b(?:tin chi|mon|hoc phan|hoc phi|(?<!chat )luong|ty le|ti le|bao nhieu|diem chuan)\b")


def _missing_programmes(scope: Scope, chunks: list[RAGChunk], field: str) -> list[str]:
    """What the question asks for and the data lacks, as words for the student."""
    words = title_norm(scope.question)
    held = {c.metadata.get("program_variant") for c in chunks if c.metadata.get("field") == field}
    years = {str(c.metadata.get("program_version")) for c in chunks} | set(re.findall(r"20\d\d", scope.version)[-1:])
    dated = {head: year for head, year in _DATED.findall(words)}
    missing = []
    for word, variant in _VARIANTS.items():
        if re.search(rf"\b{word}\b", words) and variant not in held:
            year = f" năm {dated[word]}" if word in dated else ""
            missing.append(f"chương trình {_VARIANT_NAMES[variant]}{year}")
    missing += [f"chương trình{' chuẩn' if head == 'chuan' else ''} năm {year}"
                for head, year in dated.items() if head not in _VARIANTS and year not in years]
    return list(dict.fromkeys(missing))


def _missing_note(missing: list[str], scope: Scope) -> str:
    if not missing:
        return ""
    start = f"Mình chưa có dữ liệu của {_listed(missing)} ngành {MAJOR_LABELS[scope.major]}"
    if _COMPARES.search(title_norm(scope.question)):
        return f"{start}, nên chưa so sánh được. Dưới đây chỉ là phần của chương trình chuẩn đang có."
    return f"{start}. Nội dung dưới đây là của chương trình chuẩn đang có."


def missing_programme_answer(scope: Scope) -> ToolResult | None:
    """A question about one section of a programme or year not held: code answers, so the warning cannot be lost."""
    words = title_norm(scope.question)
    sections = [name for name, pattern in _SECTION_WORDS.items() if pattern.search(words)]
    others = (title_norm(label) for major, label in MAJOR_LABELS.items() if major != scope.major)
    if len(sections) != 1 or _MORE_THAN_A_SECTION.search(words) or any(label in words for label in others):
        return None
    result = program_text({"muc": sections[0]}, scope)
    return result if result.found and result.origin_note else None


def program_text(args: dict, scope: Scope) -> ToolResult:
    """Tool gioi_thieu_nganh: passages of one section of the faculty's documents."""
    args = args if isinstance(args, dict) else {}
    scope = scope.for_major(_first(args.get("nganh")))
    section = _first(args.get("muc")).lower() or "gioi_thieu"
    if section not in SECTIONS:
        return ToolResult(PROGRAM_TEXT, f"Không có mục \"{section}\". Các mục đọc được: {', '.join(SECTIONS)}.",
                          found=False, dataset="f1")
    field = _FIELD_OF[section]
    name = MAJOR_LABELS[scope.major]
    chunks = list(scope.data.chunks("f1", major=scope.major))
    words = title_norm(scope.question)
    held = {c.metadata.get("program_variant") for c in chunks if c.metadata.get("field") == field}
    # Another programme's passages are read only when the one asked about is among them.
    others = bool(_OTHER_PROGRAMME_RE.search(words)) and any(
        re.search(rf"\b{word}\b", words) and variant in held for word, variant in _VARIANTS.items())
    passages = _selection(chunks, section, others)
    if not any(c.metadata.get("field") == field for c in passages):
        return ToolResult(PROGRAM_TEXT, f"Dữ liệu ngành {name} không có phần {_SECTION_TITLES[field].lower()}.",
                          found=False, dataset="f1")
    lines = [f"Tài liệu của Khoa về ngành {name}. Dẫn số đoạn [n] khi dùng."]
    if _asks_missing_outcomes(scope.question, chunks):
        lines.append(_NO_OUTCOMES)
    lines.append(_numbered(passages))
    return ToolResult(
        PROGRAM_TEXT, "\n\n".join(lines), block=_programme_block(passages, field, scope.major), dataset="f1",
        citations=[scope.resolver.chunk(c, _body(c), i) for i, c in enumerate(passages, 1)],
        warnings=_warnings(passages), origin_note=_missing_note(_missing_programmes(scope, chunks, field), scope))


# F3: the courses


def _course_passages(scope: Scope, code: str) -> list[str]:
    """The packaged passages of a course, fields taking turns so that a length cap cannot drop a whole field."""
    fields: dict[str, dict[str, None]] = {}
    for chunk in scope.data.chunks("f3", major=scope.major, version=scope.version, course_code=code,
                                   allow_generated=True):
        fields.setdefault(chunk.metadata.get("field"), {})[_text(chunk)] = None
    return [text for turn in zip_longest(*fields.values()) for text in turn if text]


def _course_body(brief: CourseBrief | None, passages: list[str], limit: int) -> str:
    parts = [brief.about, _topics(brief), *(f"Lưu ý khi học: {tip}" for tip in brief.tips)] if brief else []
    size = sum(map(len, parts))
    for passage in passages:
        if size + len(passage) <= limit or not parts:
            parts.append(passage[:limit])
            size += len(passage)
    return "\n\n".join(parts)


def _course_block(course: dict[str, Any], code: str, brief: CourseBrief, *, compact: bool) -> str:
    if compact:
        return "\n\n".join([f"**{course['course_name']} ({code})**", brief.about, _topics(brief)])
    return "\n\n".join(_brief_blocks(course, code, brief, tips_first=False))


def _unknown_lines(scope: Scope, unknown: list[str]) -> list[str]:
    lines = []
    for name in unknown:
        near = [f"{scope.table.courses[c].course['course_name']} ({c})" for c in scope.similar(name)]
        hint = f" Tên gần giống: {'; '.join(near)}." if near else ""
        lines.append(f"Không tìm thấy môn \"{name}\" trong ngành {MAJOR_LABELS[scope.major]}.{hint}")
    return lines


def _source_passages(source: CourseSource, number: int, limit: int, major: str) -> tuple[str, bool]:
    kind = "đề cương chính thức" if source.full else "tài liệu của Khoa"
    remark = f" Lưu ý: {source.remark}." if source.remark else ""
    if source.major != major:
        remark += (f" Tài liệu này của ngành {MAJOR_LABELS[source.major]}, không phải ngành của sinh viên; "
                   "hệ thống đã tự nói điều đó với sinh viên, đừng nhắc lại.")
    text, whole = source.text(limit)
    return f"Theo {kind} [{number}]: {source.label}.{remark}\n\n{text}", whole


def _listed(names: list[str]) -> str:
    return " và ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


_MAY_DIFFER = " Nội dung và cách tính điểm ở ngành, khóa của bạn có thể khác."


def _origin_note(borrowed: list[tuple[str, CourseSource]], major: str) -> str:
    """One sentence for the courses read from another programme's document, grouped by document."""
    if not borrowed:
        return ""
    documents: dict[str, list[str]] = {}
    for course, source in borrowed:
        kind = "đề cương" if source.full else "tài liệu"
        documents.setdefault(f"{kind} ngành {MAJOR_LABELS[source.major]} ({source.year})", []).append(course)
    full = any(source.full for _, source in borrowed)
    missing = "đề cương chi tiết" if full else "tài liệu"
    told = "phần nội dung" if full else "phần thông tin của Khoa về"  # a description is not the whole content
    start = f"Mình chưa có {missing} riêng của ngành {MAJOR_LABELS[major]} cho"
    one = len(borrowed) == 1
    if len(documents) == 1:
        courses = _listed([course for course, _ in borrowed])
        return (f"{start} {'môn' if one else 'các môn'} {courses}, nên {told} "
                f"{'môn' if one else 'các môn này'} dưới đây lấy từ {next(iter(documents))}.{_MAY_DIFFER}")
    parts = [f"{told} {_listed(courses)} lấy từ {document}" for document, courses in documents.items()]
    return f"{start} một số môn dưới đây, nên {', còn '.join(parts)}.{_MAY_DIFFER}"


def asked_fields(question: str, source: CourseSource) -> list[str]:
    """The parts of the document that the question names."""
    text = title_norm(question)
    return [name for name, words in _ASKED_FIELDS.items() if words.search(text) and name in source.fields]


def _source_block(source: CourseSource, number: int, question: str, *, compact: bool) -> str:
    """The parts of the document that were asked for; what the course teaches when the question is general."""
    asked = asked_fields(question, source)
    parts = [f"**{source.name} ({source.code})**"]
    if not asked:
        if _HARD.search(title_norm(question)):
            parts.append("Tài liệu của Khoa không đánh giá độ khó. Bạn xem nội dung môn để tự ước lượng:")
        parts.append(f"{source.fields.get('summary', '')} [{number}]".strip())
        if chapters := source.chapters():
            shown = chapters[:_COMPACT_CHAPTERS] if compact else chapters
            more = [f"- và {len(chapters) - len(shown)} chương khác"] if len(shown) < len(chapters) else []
            parts.append("\n".join(["Các chương chính:", *(f"- {c}" for c in shown), *more]))
    for name in asked:
        lines = [_LINE_SIGN.sub("", line) for line in _BRACKETED.sub(r"(\1)", source.fields[name]).split("\n")]
        rows = [line if line.endswith(":") else f"- {line}" for line in lines if line]
        parts.append(f"{FIELDS[name]} (theo {'đề cương' if source.full else 'tài liệu'} năm {source.year}) [{number}]:\n"
                     + "\n".join(rows))
    if source.remark:
        parts.append(f"Lưu ý: {source.remark}.")
    return "\n\n".join(parts)


def _ai_note(official: list[str], added: list[str], written: list[str], scope: Scope) -> str | None:
    """Which part comes from AI: `added` to an official text, or `written` for want of one."""
    if not official:
        return None
    notes, question = [], title_norm(scope.question)
    if _STUDY.search(question):
        notes.append("Gợi ý cách học là kiến thức tham khảo từ AI.")
    elif _HARD.search(question):
        notes.append(HARDNESS_NOTE)
    elif added:
        notes.append("Phần giải thích thêm ngoài tài liệu của Khoa là kiến thức tham khảo từ AI.")
    if written:
        names = ", ".join(scope.table.courses[c].course["course_name"] for c in written)
        notes.append(f"Nội dung môn {names} là kiến thức tham khảo từ AI.")
    return " ".join(notes)


def course_text(args: dict, scope: Scope) -> ToolResult:
    """Tool noi_dung_mon: what up to four courses teach, from the faculty's documents, else from text written by AI."""
    args = args if isinstance(args, dict) else {}
    scope = scope.for_major(_first(args.get("nganh")))
    codes, unknown = scope.courses(_names(args.get("mon")))
    notes = _unknown_lines(scope, unknown)
    if len(codes) > _MAX_COURSES:
        notes.append(f"Mỗi lần chỉ đọc {_MAX_COURSES} môn; chưa đọc: {', '.join(codes[_MAX_COURSES:])}.")
        codes = codes[:_MAX_COURSES]
    share = max(len(codes), 1)
    limit = max(_MIN_COURSE_CHARS, min(_COURSE_CHARS, _ALL_COURSES_CHARS // share))
    texts, blocks, citations = [], [], []
    official, added, written, complete, graded = [], [], [], True, False
    borrowed: list[tuple[str, CourseSource]] = []
    old: list[str] = []
    study, compact = bool(_STUDY.search(title_norm(scope.question))), len(codes) > 1
    for code in codes:
        course = scope.table.courses[code].course
        source = source_for(code, scope.major)
        parts, shown = [], []
        if source:
            official.append(code)
            other = f", tài liệu ghi mã {source.source_code}" if source.source_code else ""
            if source.major != scope.major:
                borrowed.append((f"{course['course_name']} ({code}{other})", source))
            elif source.year < 2015:
                old.append(f"Phần nội dung môn {course['course_name']} ({code}{other}) dưới đây lấy từ {source.title}, "
                           "tài liệu đã cũ nên có thể khác chương trình hiện nay.")
            citations.append(source.citation(len(citations) + 1))
            passage, whole = _source_passages(source, len(citations), min(_SOURCE_CHARS, _ALL_SOURCES_CHARS // share),
                                             scope.major)
            complete &= source.full and whole
            graded |= "assessment" in source.fields
            parts.append(passage)
            shown.append(_source_block(source, len(citations), scope.question, compact=compact))
        brief = brief_for(code) if scope.allow_ai else None
        passages = _course_passages(scope, code) if scope.allow_ai else []
        if source and source.full and study and brief:
            tips = [f"- {tip}" for tip in brief.tips]
            parts.append("\n".join(["Gợi ý cách học (do AI soạn):", *tips]))
            shown.append("\n".join(["Gợi ý cách học:", *tips]))
            added.append(code)
        elif not (source and source.full) and (brief or passages):
            parts.append(("Phần do AI soạn, chỉ để giải thích thêm:\n" if source else "Phần do AI soạn:\n")
                         + _course_body(brief, passages, limit))
            complete = False
            if source:
                added.append(code)
                shown.extend(["Giải thích thêm:\n\n" + _topics(brief)] if brief else [])
            else:
                written.append(code)
                shown.extend([_course_block(course, code, brief, compact=compact)] if brief else [])
        if not parts:
            notes.append(f"Chưa có tài liệu của Khoa về nội dung môn {course['course_name']} ({code})."
                         + ("" if scope.allow_ai else f" {_AI_IS_OFF}"))
            continue
        texts.append(f"### {course['course_name']} ({code})\n" + "\n\n".join(parts))
        blocks.extend(["\n\n".join(shown)] if shown else [])
    read = [c for c in codes if c in {*official, *written}]
    if not read:
        text = "\n".join(notes) or "Chưa biết môn nào: hãy ghi mã môn hoặc tên môn."
        return ToolResult(COURSE_TEXT, text, found=False, dataset="f3")
    closing = _FROM_SYLLABUS if complete else _NOT_HELD if not official else _PARTLY_HELD
    return ToolResult(COURSE_TEXT, "\n\n".join([*notes, *texts, closing]), block="\n\n".join(blocks),
                      dataset="f3", course_codes=read, citations=citations, official=complete, graded=graded,
                      origin_note=" ".join(filter(None, [_origin_note(borrowed, scope.major), *old])),
                      ai_note=_ai_note(official, added, written, scope))
