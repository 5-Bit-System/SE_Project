"""The last step of v3: code checks what the model wrote, then puts blocks, notices and sources around it.

The model writes plain text with {{KQn}} where a block of result n belongs and [KQn.m] after a claim taken from
citation m of result n. Everything a student sees as a list, a label or a source number is added here.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from app.hus.citations import citation_line
from app.hus.diagnostics import MAJOR_LABELS
from app.hus.f2_lookup import title_norm
from app.hus.text_utils import extract_course_codes
from app.hus.v2.contracts import F3_NOTICE, PipelineAnswer
from app.hus.v2.evidence import _NOT_TAUGHT_RE
from app.hus.v2.layout import badly_written_text, tidy_markers
from app.hus.v2.mentions import named_courses, plain, series_titles
from app.hus.v2.program_table import CODE
from app.hus.v3 import eligibility
from app.hus.v3.contracts import (
    COURSE_INFO,
    COURSE_TEXT,
    PREREQUISITES,
    PROGRAM,
    PROGRAM_TEXT,
    Scope,
    ToolResult,
)
from app.hus.v3.english import checkable
from app.hus.v3.tools_text import HARDNESS_NOTE

_PLACEHOLDER = re.compile(r"\{\{KQ(\d+)\}\}")
_MODEL_MARKER = re.compile(r"KQ(\d+)\.(\d+(?:\.\d+)*)")
_NUMBER_MARKER = re.compile(r"[ \t]*\[\s*(?:KQ)?\d+(?:\.\d+)*(?:\s*,\s*(?:KQ)?\d+(?:\.\d+)*)*\s*\]")
_ANY_MARKER = re.compile(r"\[\s*(?:KQ)?[\d., KQ]+\]")
_SLOT = re.compile("\x00(\\d+)\\.(\\d+)\x00")
_LIST_LINE = re.compile(r"^\s*(?:[-*•+]|\d{1,2}[.)])\s+")
_SENTENCE_END = re.compile(r"(?<=[.!?;])\s+")

_UNITS = {
    "credits": r"(?:tín chỉ|tín(?!\w)|TC(?!\w))",
    "courses": r"(?:môn(?!\w)|học phần)",
    "hours": r"(?:tiết(?!\w)|giờ(?!\w))",
    "percent": r"%",
}
_TIED = {kind: re.compile(rf"(?<![\w.,])(\d+(?:[.,]\d+)?)\s*{unit}", re.IGNORECASE) for kind, unit in _UNITS.items()}
_MENTIONS = {kind: re.compile(rf"(?<!\w){unit}", re.IGNORECASE) for kind, unit in _UNITS.items()}
_LOOSE_NUMBER = re.compile(r"(?<![\w.,])\d+(?:[.,]\d+)?(?!\w)")
# Words after which a number is a label ("học kỳ 2 môn ..."), not a count.
_LABEL_BEFORE = re.compile(r"(?:\b(?:kỳ|kì|năm|khối|đợt|phần|bậc)|\bGT)\s*$", re.IGNORECASE)
_NOT_ONE_COURSE = re.compile(
    r"khối|tổng|tối thiểu|ít nhất|chương trình|tích lũy|không phải|nhóm|tự chọn về|\bV\.\d", re.IGNORECASE)

# "khoa học máy tính" is not the course Học máy.
_COMPUTER = re.compile(r"(?:khoa )?học máy tính", re.IGNORECASE)

_YES = re.compile(r"^(?:có, )?(?:bạn (?:vẫn )?)?(?:được|có thể|đủ điều kiện)\b")
_NO = re.compile(r"^(?:(?:không|chưa)[,.] )?(?:bạn )?(?:vẫn )?(?:chưa|không) (?:được|thể|đủ)\b")

_GRADING_RE = re.compile(
    r"trọng số|\d\s*%|đề thi|dạng đề|cấu trúc đề|hình thức (?:thi|kiểm tra)|thi (?:trắc nghiệm|tự luận|vấn đáp)"
    r"|điểm (?:quá trình|chuyên cần|giữa kỳ|giữa kì|cuối kỳ|cuối kì|thành phần)", re.IGNORECASE)
_SAYS_UNKNOWN = re.compile(r"chưa có|chưa được|chưa xác minh|không có (?:thông tin|dữ liệu)|đề cương chính thức",
                           re.IGNORECASE)
_LEAK_RE = re.compile(
    "|".join([COURSE_INFO, PROGRAM, PREREQUISITES, PROGRAM_TEXT, COURSE_TEXT])
    + r"|kết quả công cụ|```|\{\s*\"|\"\w+\"\s*:", re.IGNORECASE)
_SAYS_FOREIGN = re.compile(r"(?:không|chưa) (?:có|thuộc|nằm|tìm)|ngoài ngành|ngành khác", re.IGNORECASE)
_TOPIC = re.compile(r"(?m)^- \*\*([^*\n]+?):?\*\*")
# The label is one short line that code adds; the model likes to write its own, longer one.
_OWN_LABEL = re.compile(r"[^.!?\n]*\b(?:do|từ|bởi) AI\b[^.!?\n]*[.!?]?", re.IGNORECASE)
_OWN_DESCRIPTION_CHARS = 250
_ONE_OF = re.compile(r"(?:chọn|học) (?:một|1)(?!\w)|(?:một|1) trong|chỉ (?:chọn|học|lấy)|(?:một|1) (?:phương án|định hướng|hướng)(?!\w)", re.IGNORECASE)
_PROGRAMME_TOOLS = {PROGRAM, PROGRAM_TEXT}


# --- checks -----------------------------------------------------------------

def problems(text: str, results: list[ToolResult], scope: Scope) -> list[str]:
    """Why the model's text must not be shown; empty means it may."""
    body = _ANY_MARKER.sub("", _PLACEHOLDER.sub("", text))
    if not text.strip():
        return ["empty text"]
    found = [
        *_unknown_codes(body, results, scope),
        *_unsupported_numbers(body, results, scope),
        *_wrong_credits(body, results, scope),
        *_wrong_total(body, results, scope),
        *_wrong_verdict(body, results),
        *_course_content_claims(body, results),
        *_leaks(text, results),
    ]
    if badly_written_text(body):
        found.append("badly written Vietnamese")
    return list(dict.fromkeys(found))


def _sources_of(results: list[ToolResult]) -> Iterable[str]:
    return (_ANY_MARKER.sub("", part) for r in results for part in (r.text, r.block))


def _unknown_codes(body: str, results: list[ToolResult], scope: Scope) -> list[str]:
    known = {c.upper() for r in results for c in r.course_codes} | set(extract_course_codes(scope.question))
    for part in [*_sources_of(results), scope.question]:
        known |= set(CODE.findall(part.upper()))
        # A course given by name only: its code is in the list the model reads.
        known |= {c for line in part.split("\n") for c in _courses_in(line, scope)}
    return [f"unknown course code {code}" for code in CODE.findall(body.upper()) if code not in known]


def _supported(results: list[ToolResult], scope: Scope) -> dict[str, set[str]]:
    """Numbers the results or the question give for each unit. A line naming the unit backs all its numbers."""
    allowed: dict[str, set[str]] = {kind: set() for kind in _UNITS}
    for part in [*_sources_of(results), scope.question]:
        for line in part.split("\n"):
            numbers = _LOOSE_NUMBER.findall(line)
            for kind, mention in _MENTIONS.items():
                allowed[kind].update(_TIED[kind].findall(line))
                if mention.search(line):
                    allowed[kind].update(numbers)
    for result in results:  # a model may count the list it was given
        items = [line for line in result.block.split("\n") if _LIST_LINE.match(line)]
        by_type = [sum(kind in line for line in items) for kind in ("bắt buộc", "tự chọn")]
        allowed["courses"].update(str(n) for n in (len(items), len(result.course_codes), *by_type) if n)
    return allowed


def _is_label(body: str, start: int, number: str, series: dict[str, dict[str, str]]) -> bool:
    """'Giải tích 1 môn ...': the number belongs to the name before it."""
    before = body[max(0, start - 40):start]
    if _LABEL_BEFORE.search(before):
        return True
    words = f" {plain(before)}"
    return any(number in numbers and words.endswith(f" {base}") for base, numbers in series.items())


def _unsupported_numbers(body: str, results: list[ToolResult], scope: Scope) -> list[str]:
    allowed = _supported(results, scope)
    if total := _credit_total(results, scope):
        allowed["credits"].add(str(total[1]))
    series = series_titles(list(scope.table.courses.values()))
    return [
        f"number not in the data: {match[0]}"
        for kind, pattern in _TIED.items() for match in pattern.finditer(body)
        if match[1] not in allowed[kind] and not (kind != "percent" and _is_label(body, match.start(), match[1], series))
    ]


def _segments(body: str) -> list[str]:
    return [s for line in body.split("\n") for s in _SENTENCE_END.split(line.replace("**", "")) if s.strip()]


def _courses_in(text: str, scope: Scope) -> list[str]:
    """Every course a piece of text names, by code (of any programme) or by name."""
    codes = CODE.findall(text.upper())
    named = named_courses(_COMPUTER.sub(" ", CODE.sub(" ", text)), list(scope.table.courses.values()))
    return list(dict.fromkeys([*codes, *named]))


def _about_another_programme(results: list[ToolResult], scope: Scope) -> bool:
    for citation in (c for r in results for c in r.citations):
        stated = citation.metadata.get("scope")
        major = stated.get("major") if isinstance(stated, dict) else None
        if major and major != scope.major:
            return True
    return False


def _wrong_credits(body: str, results: list[ToolResult], scope: Scope) -> list[str]:
    if _about_another_programme(results, scope):
        return []
    wrong = []
    for segment in _segments(body):
        stated = _TIED["credits"].findall(segment)
        if not stated or _NOT_ONE_COURSE.search(segment):
            continue
        codes = _courses_in(segment, scope)
        if len(codes) != 1 or codes[0] not in scope.table.courses:
            continue
        credits = scope.table.courses[codes[0]].course.get("credits")
        wrong += [f"wrong credits for {codes[0]}: {n}" for n in stated
                  if credits is not None and n != str(credits) and not _result_line_says(results, codes[0], n)]
    return wrong


def _result_line_says(results: list[ToolResult], code: str, number: str) -> bool:
    """A result about another programme may give the course other credits on its own line."""
    return any(set(CODE.findall(line)) == {code} and number in _TIED["credits"].findall(line)
               for part in _sources_of(results) for line in part.split("\n"))


# --- the total of several courses ---------------------------------------------
# Code adds the credits itself; the model is told not to, and a sum of its own is in no data.

_ASKS_TOTAL = re.compile(r"\b(?:tong|cong|gop|tat ca|total|altogether|combined|sum)\b")
_NOT_A_SUM = re.compile(r"\b(?:khoi|toi thieu|tot nghiep|tiet|gio|con (?:lai|thieu)|graduat\w*|minimum|blocks?|hours?|remaining|left)\b")
_HOW_MANY = re.compile(r"\b(\d{1,2}|hai|ba|bon|nam|sau) (?:mon|hoc phan)\b")
_NUMBER_WORDS = {"hai": 2, "ba": 3, "bon": 4, "nam": 5, "sau": 6}
_POINTS_BACK = re.compile(r"\b(?:do|nay|tren|ay|kia|vua)\b")
_SAYS_TOTAL = re.compile(
    r"tổng|(?<!\w)cộng(?!\w)(?! nghệ| đồng)|(?<!\w)(?:cả |các |hai |ba |bốn |\d+ )(?:môn|học phần)(?!.*(?<!\w)(?:đều|mỗi)(?!\w))",
    re.IGNORECASE)
_MAX_SUMMED = 12


def _credit_total(results: list[ToolResult], scope: Scope) -> tuple[list[str], int] | None:
    """The courses whose total the question asks for, all looked up in this turn, and their credits."""
    asked = plain(scope.question)
    if (not _ASKS_TOTAL.search(asked) or not re.search(r"\b(?:tin|credits?)\b", asked) or _NOT_A_SUM.search(asked)
            or _about_another_programme(results, scope)):
        return None
    looked_up = list(dict.fromkeys(c for r in results if r.found for c in r.course_codes))
    said = _HOW_MANY.search(asked)
    count = (_NUMBER_WORDS.get(said[1]) or int(said[1])) if said else None
    codes = [c for c in _courses_in(scope.question, scope) if c in scope.table.courses]
    if len(codes) < 2 or count not in (None, len(codes)):  # "3 môn đó": the courses the model looked up again
        if not (count or _POINTS_BACK.search(asked)) or count not in (None, len(looked_up)):
            return None
        codes = looked_up
    if not 2 <= len(codes) <= _MAX_SUMMED or not set(codes) <= set(looked_up) or not set(codes) <= set(scope.table.courses):
        return None
    credits = [scope.table.courses[c].course.get("credits") for c in codes]
    return None if None in credits else (codes, sum(credits))


def _wrong_total(body: str, results: list[ToolResult], scope: Scope) -> list[str]:
    """A total that is not the sum, even when the number stands somewhere else in the data."""
    if not (total := _credit_total(results, scope)):
        return []
    required = str((scope.table.program or {}).get("credits_required"))
    wrong = []
    for segment in _segments(body):
        stated = [n for n in _TIED["credits"].findall(segment) if n != required]
        if stated and str(total[1]) not in stated and _SAYS_TOTAL.search(segment):
            wrong += [f"wrong total of credits: {n}" for n in stated]
    return wrong


def _total_sentence(results: list[ToolResult], scope: Scope) -> str:
    """"Tổng 2 môn là 8 tín chỉ: ...", each course with its own source."""
    if not (total := _credit_total(results, scope)):
        return ""
    codes, credits = total
    each = []
    for code in codes:
        number, result = next((n, r) for n, r in enumerate(results, 1) if r.found and code in r.course_codes)
        line = next((line for line in result.block.split("\n") if f"({code})" in line), "")
        mark = re.search(r"\[([1-9]\d*)\]", line)
        each.append(f"{scope.table.name(code)} ({code}) {scope.table.courses[code].course['credits']} tín chỉ "
                    f"{_slot(number, int(mark[1]) if mark else 1, results)}".rstrip())
    return f"Tổng {len(codes)} môn là **{credits} tín chỉ**: {'; '.join(each)}."


def _with_total(parts: list[_Part], results: list[ToolResult], scope: Scope) -> list[_Part]:
    """The total of code opens the reply; the model's own sentence about it would only say it again."""
    if not (sentence := _total_sentence(results, scope)):
        return parts
    total = str(_credit_total(results, scope)[1])
    out: list[_Part] = [(sentence, -1)]
    for text, number in parts:
        if not number:
            lines = []
            for line in text.split("\n"):
                # "- Mạng máy tính (MAT3506): 3 tín chỉ" is in the sentence of code already.
                if _LIST_LINE.match(line) and _restates(
                        _NUMBER_MARKER.sub("", _TIED["credits"].sub("", _SLOT.sub("", line))), sentence, scope, _LINE_WORDS):
                    continue
                said = _SENTENCE_END.split(line)
                kept = [s for s in said
                        if total not in _TIED["credits"].findall(checkable(s.replace("**", ""), scope.question))]
                if len(kept) == len(said):
                    lines.append(line)
                elif rest := re.sub(rf"^(?:{_SLOT.pattern}\s*)+", "", " ".join(kept)).strip():
                    lines.append(rest)
            text = "\n".join(lines).strip()
            if text.endswith(":"):  # nothing is left to announce
                text = text.rpartition("\n")[0].strip()
        if _SLOT.sub("", text).strip():
            out.append((text, number))
    return out


def _verdict(text: str) -> bool | None:
    """True or False when the text opens with a clear yes or no about being allowed."""
    opening = " ".join(text.replace("*", "").split()).lstrip("#-> ").casefold()
    if _NO.match(opening):
        return False
    return True if _YES.match(opening) else None


def _wrong_verdict(body: str, results: list[ToolResult]) -> list[str]:
    verdicts = {_verdict(r.block) for r in results if r.tool == PREREQUISITES and r.found} - {None}
    said = _verdict(body)
    if len(verdicts) == 1 and said is not None and said not in verdicts:
        return ["contradicts the prerequisite check"]
    return []


def _course_content_claims(body: str, results: list[ToolResult]) -> list[str]:
    read = [r for r in results if r.dataset == "f3" and r.found]
    if not read:
        return []
    wrong = [] if all(r.official for r in read) or not _NOT_TAUGHT_RE.search(body) else ["says the course leaves something out"]
    if not any(r.graded for r in read) and any(_GRADING_RE.search(s) and not _SAYS_UNKNOWN.search(s) for s in _segments(body)):
        wrong.append("states grading or exam form")
    return wrong


def _leaks(text: str, results: list[ToolResult]) -> list[str]:
    rest = _PLACEHOLDER.sub(lambda m: "" if 1 <= int(m[1]) <= len(results) else m[0], text)
    return ["leaked internals"] if "{{" in rest or "}}" in rest or _LEAK_RE.search(rest) else []


# --- claims about missing data ----------------------------------------------
# "The university has not published it" is made up: all that is known is that this site has no such data.

_INSTITUTION = (r"(?:nhà trường|(?<!môi )(?<!thị )(?<!hiện )(?<!lập )(?<!ra )trường(?! hợp| phái)"
                r"|(?<!bách )(?<!giáo )(?<!chuyên )khoa(?! học)|ĐHQG(?:HN)?|Đại học Quốc gia(?: Hà Nội)?"
                r"|Đại học Khoa học Tự nhiên|HUS)(?!\w)")
_NAMES_INSTITUTION = re.compile(rf"(?<!\w){_INSTITUTION}", re.IGNORECASE)
_DENIAL = re.compile(
    rf"(?<!\w)(?:chưa|không) (?P<middle>(?:(?:được|có|hề|từng|chính thức|đưa ra|{_INSTITUTION}) )*)"
    r"(?P<verb>công bố|công khai|ban hành|thông báo|quy định|quyết định)", re.IGNORECASE)
_PUBLISHING = {"công bố", "công khai", "ban hành", "thông báo"}
# "Tài liệu của Khoa không quy định ..." is about a document, not about the institution.
_DOCUMENT_OF = re.compile(
    rf"(?:đề cương|tài liệu|chương trình(?: đào tạo)?|văn bản)(?: của)? {_INSTITUTION}(?: [A-ZĐ]\w*)*", re.IGNORECASE)
_ABOUT_OUR_SOURCES = re.compile(r"đề cương|tài liệu|chương trình|dữ liệu|nguồn|mình (?:hiện |vẫn )?(?:chưa|không)",
                                re.IGNORECASE)
_PREREQUISITE_WORDS = re.compile(r"học trước|tiên quyết", re.IGNORECASE)
_NO_DATA = re.compile(r"(?:chưa|không) có (?:\w+ ){0,2}?(?:dữ liệu|thông tin)", re.IGNORECASE)
_ASKABLE = {
    name: re.compile(rf"(?<!\w)(?:{pattern})(?!\w)", re.IGNORECASE) for name, pattern in {
        "học phí": "học phí", "điểm chuẩn": "điểm chuẩn", "lịch học": "lịch học", "lịch thi": "lịch thi",
        "giảng viên": "giảng viên", "học bổng": "học bổng", "lương": "lương",
        "tỷ lệ có việc làm": r"(?:tỷ|tỉ) lệ (?:\w+ ){0,3}?việc làm"}.items()}
_UNKNOWN_PART = "Phần này mình chưa có dữ liệu."
_LINE_SIGN = re.compile(r"^\s*(?:(?:[-*•+]|\d{1,2}[.)]|>|#{1,6})\s+)?")
_CLAUSE = re.compile(r",\s+(?=(?:còn|nhưng|và|tuy nhiên)\s)", re.IGNORECASE)
_JOINING_WORD = re.compile(r"^(?:còn|nhưng|và|tuy nhiên),?\s+", re.IGNORECASE)
_LEADING_MARKERS = re.compile(rf"^(?:{_ANY_MARKER.pattern}\s*)+")


def _asked_about(text: str) -> list[str]:
    return [name for name, pattern in _ASKABLE.items() if pattern.search(text)]


def _claims_unpublished(sentence: str, sources: list[str]) -> bool:
    """The sentence says an institution (named or implied) has not published or decided something."""
    said = _DOCUMENT_OF.sub("tài liệu", sentence.replace("**", ""))
    if not (match := _DENIAL.search(said)):
        return False
    verb, topics = match["verb"].lower(), _asked_about(said)
    if verb == "quy định" and _PREREQUISITE_WORDS.search(said):
        return False
    if not _NAMES_INSTITUTION.search(said):
        passive = bool(re.search("được|có", match["middle"], re.IGNORECASE))
        implied = (verb in _PUBLISHING and (passive or topics)) or (passive and topics)
        if not implied or _ABOUT_OUR_SOURCES.search(said):
            return False
    # The data may really say it.
    return not any((found := _DENIAL.search(line)) and found["verb"].lower() == verb and _asked_about(line) == topics
                   for line in sources)


def _claim_cut_out(sentence: str, sources: list[str]) -> list[str]:
    """"3 tín chỉ, còn học phí trường chưa công bố." in two, so that the true half can stay."""
    clauses = _CLAUSE.split(sentence)
    if len({_claims_unpublished(c, sources) for c in clauses}) < 2:
        return [sentence]
    halves = [_JOINING_WORD.sub("", c).rstrip() for c in clauses]
    return [c[:1].upper() + c[1:] + ("" if c.endswith((".", "!", "?", ";", ":")) else ".") for c in halves]


def without_absent_claims(text: str, results: list[ToolResult], question: str) -> str:
    """Say "mình chưa có dữ liệu" where the model blamed the university for what this site does not have."""
    sources = [line.replace("**", "") for part in _sources_of(results) for line in _segments(part)]
    lines = []
    for line in text.split("\n"):
        sign = _LINE_SIGN.match(line)[0]
        sentences = [c for s in _SENTENCE_END.split(line[len(sign):]) for c in _claim_cut_out(s, sources)]
        lines.append((line, sign, sentences))
    claims = {s for _, _, sentences in lines for s in sentences if _claims_unpublished(s, sources)}
    if not claims:
        return text
    honest = [s for _, _, sentences in lines for s in sentences if s not in claims and _NO_DATA.search(s)]
    covered = {topic for s in honest for topic in _asked_about(s)}
    generic_said = any(_UNKNOWN_PART in s for s in honest)
    in_question = _asked_about(question)

    out = []
    for line, sign, sentences in lines:
        if not claims.intersection(sentences):
            out.append(line)
            continue
        kept, replaced = [], False
        for sentence in sentences:
            if replaced:  # a marker written after the full stop belonged to the claim
                sentence = _LEADING_MARKERS.sub("", sentence)
            replaced = sentence in claims
            if not replaced:
                kept.append(sentence)
                continue
            topics = _asked_about(sentence) or (in_question if len(in_question) == 1 else [])
            if new := [t for t in topics if t not in covered]:
                covered.update(new)
                kept.append(f"Mình chưa có dữ liệu về {' và '.join(new)}.")
            elif not topics and not generic_said:
                generic_said = True
                kept.append(_UNKNOWN_PART)
            kept += [m[0] for m in _PLACEHOLDER.finditer(sentence)]
        if body := " ".join(s for s in kept if s):
            out.append(sign + body)
    return "\n".join(out)


# --- Markdown ---------------------------------------------------------------

_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-*:?\s*)*\|?\s*$")
_ITALIC = re.compile(r"(?<![*\w])\*(?![*\s])([^*\n]+?)(?<![*\s])\*(?![*\w])")
_UNDERLINED = re.compile(r"(?<!\w)_(?![_\s])([^_\n]+?)(?<![_\s])_(?!\w)")


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _row_bullet(cells: list[str], header: list[str]) -> str:
    rest = [f"{name}: {value}" if name else value
            for name, value in zip(header[1:], cells[1:]) if value]
    return "- " + cells[0] + (f" — {'; '.join(rest)}" if rest else "")


def _without_tables(lines: list[str]) -> list[str]:
    out: list[str] = []
    header: list[str] = []
    for i, line in enumerate(lines):
        if not line.strip().startswith("|"):
            header = []
            out.append(line)
        elif _TABLE_RULE.match(line):
            continue
        elif not header and i + 1 < len(lines) and _TABLE_RULE.match(lines[i + 1]):
            header = _cells(line)
        else:
            cells = _cells(line)
            out.append(_row_bullet(cells, header or [""] * len(cells)))
    return out


def _tidy_line(line: str) -> str:
    line = re.sub(r"^\s*#{1,6}\s*", "## ", line.rstrip())
    if _LIST_LINE.match(line):
        line = line.replace(" | ", " — ")  # copied from a tool result
    if match := re.match(r"^(\s*)([-*•+]|\d{1,2}[.)])\s+(.*)$", line):
        spaces = len(match[1].replace("\t", "  "))
        indent = "    " if spaces >= 4 else "  " if spaces >= 2 else ""
        sign = f"{match[2][:-1]}." if match[2][0].isdigit() else "-"
        line = f"{indent}{sign} {match[3]}"
    return _UNDERLINED.sub(r"\1", _ITALIC.sub(r"\1", line))


def _markdown(text: str) -> str:
    """Only what the page draws: bold, two levels of bullets, numbered steps and ## headings."""
    lines = [_tidy_line(line) for line in _without_tables(text.replace("\r", "").split("\n"))]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


# --- assembling -------------------------------------------------------------

# A part of the reply: its text and the result it is the block of (0: written by the model).
_Part = tuple[str, int]


def _slot(number: int, citation: int, results: list[ToolResult]) -> str:
    if 1 <= number <= len(results) and 1 <= citation <= len(results[number - 1].citations):
        return f"\x00{number}.{citation}\x00"
    return ""


def _marked(number: int, citation: str, results: list[ToolResult]) -> str:
    """[KQ1.6.2] cites section 6.2 of a syllabus: with one document read, that is the document."""
    if "." in citation:
        return _slot(number, 1, results) if number <= len(results) and len(results[number - 1].citations) == 1 else ""
    return _slot(number, int(citation), results)


def _block(number: int, results: list[ToolResult]) -> str:
    """The block of result `number` with its local markers turned into slots."""
    return re.sub(r"\[([1-9]\d*)\]", lambda m: _slot(number, int(m[1]), results), results[number - 1].block).strip()


def _model_markers(text: str, results: list[ToolResult]) -> str:
    """[KQn.m] becomes a slot; any other bracketed number is the model's invention."""
    def replace(match: re.Match[str]) -> str:
        slots = "".join(dict.fromkeys(_marked(int(n), m, results) for n, m in _MODEL_MARKER.findall(match[0])))
        return (" " if slots and match[0].startswith((" ", "\t")) else "") + slots

    return _NUMBER_MARKER.sub(replace, text)


def without_markers(text: str) -> str:
    """A reply that found nothing has no source to point at."""
    return _NUMBER_MARKER.sub("", re.sub(r"[ \t]*\[KQ\d+\]", "", _markdown(text)))


def _placed(text: str, results: list[ToolResult]) -> list[_Part]:
    """The model's text cut at its {{KQn}}; a placeholder inside a sentence puts the block after that line."""
    parts: list[_Part] = []
    used: set[str] = set()
    pending: list[str] = []

    def flush() -> None:
        if "\n".join(pending).strip():
            parts.append(("\n".join(pending).strip(), 0))
        pending.clear()

    for line in text.split("\n"):
        numbers = [int(n) for n in _PLACEHOLDER.findall(line)]
        rest = _PLACEHOLDER.sub("", line)
        if _SLOT.sub("", _LIST_LINE.sub("", rest)).strip(" \t-.:*"):
            pending.append(re.sub(r" +([.,:;])", r"\1", rest.rstrip()))
        elif not numbers:
            pending.append(rest)
        for number in numbers:
            if 1 <= number <= len(results) and (block := _block(number, results)) and results[number - 1].block not in used:
                used.add(results[number - 1].block)
                flush()
                parts.append((block, number))
    flush()
    return parts


def _with_missing(parts: list[_Part], results: list[ToolResult]) -> list[_Part]:
    """Add the must-show blocks the model left out: a prerequisite verdict first, lists after the text."""
    shown = {results[n - 1].block for _, n in parts if n}
    first: list[_Part] = []
    last: list[_Part] = []
    for number, result in enumerate(results, 1):
        if not result.must_show or not result.block.strip() or result.block in shown:
            continue
        shown.add(result.block)
        (first if result.tool == PREREQUISITES else last).append((_block(number, results), number))
    return [*first, *parts, *last]


def _names(said: str, code: str, scope: Scope) -> bool:
    """The text gives the course's full name; "Giải tích 1" is not named by "Giải tích 10"."""
    if code not in scope.table.courses:
        return False
    title = title_norm(scope.table.courses[code].course["course_name"])
    return bool(re.search(rf"(?<!\w){re.escape(title)}(?! ?\w*\d)(?!\w)", title_norm(_TIED["credits"].sub("", said))))


def _says_it_already(result: ToolResult, said: str, scope: Scope) -> bool:
    """A short course list adds nothing when the model's text names most of it or the one asked, or says there is none."""
    if result.tool != PROGRAM or not result.must_show:
        return False
    codes = result.course_codes
    if not codes:
        return bool(re.search(r"(?:không|chưa) có", said, re.IGNORECASE))
    coded = set(codes) & set(CODE.findall(said.upper()))
    asked = set(_courses_in(scope.question, scope))
    if asked and asked <= coded and len(codes) <= 6:  # "gt3 mã gì" looked up with every Giải tích
        return True
    named = {c for c in codes if _names(said, c, scope)}
    if len(codes) == 1 and not _TIED["credits"].search(said):
        named = set()  # the name may be only the topic: "các môn về Toán rời rạc gồm:"
    return len(codes) <= 3 and 2 * len(coded | named) > len(codes)


def _topics_named(result: ToolResult, said: str) -> bool:
    """At least half of the topics in the prepared description."""
    topics = [plain(t) for t in _TOPIC.findall(result.block)]
    return bool(topics) and 2 * sum(t in plain(said) for t in topics) >= len(topics)


def _prepared_description(text: str, results: list[ToolResult]) -> str:
    """A bare list of the topics is less than the prepared description, which also says how to study."""
    found = [i for i, r in enumerate(results, 1) if r.found]
    if len(found) == 1 and results[found[0] - 1].tool == COURSE_TEXT:
        result = results[found[0] - 1]
        if 2 * len(text) < len(result.block) and _topics_named(result, text):
            return f"{{{{KQ{found[0]}}}}}"
    return text


def _told_in_own_words(result: ToolResult, said: str, results: list[ToolResult]) -> bool:
    """The model described the course itself, so the prepared description would say it a second time."""
    if result.tool != COURSE_TEXT:
        return False
    if len(said) >= _OWN_DESCRIPTION_CHARS and all(r.tool == COURSE_TEXT for r in results if r.found):
        return True
    return _topics_named(result, said)


def _with_foreign_codes_marked(text: str, results: list[ToolResult], scope: Scope) -> str:
    """'hoặc MAT2321' tells a student nothing: say that the code is not in the chosen programme."""
    if _about_another_programme(results, scope):
        return text
    known = set(scope.table.courses) | set(extract_course_codes(scope.question))
    note = f"không có trong chương trình ngành {MAJOR_LABELS[scope.major]}"
    for code in dict.fromkeys(CODE.findall(text)):
        line = next(line for line in text.split("\n") if code in line)
        if code in known or _SAYS_FOREIGN.search(line):
            continue
        if f"({code})" in text:
            text = text.replace(f"({code})", f"({code}, {note})", 1)
        else:
            text = re.sub(rf"\b{code}\b(?:\*\*)?", lambda m: f"{m[0]} ({note})", text, count=1)
    return text


def _without_needless_lists(parts: list[_Part], results: list[ToolResult], scope: Scope) -> list[_Part]:
    said = "\n".join(text for text, n in parts if not n)
    out: list[_Part] = []
    for text, number in parts:
        if not number or not (_says_it_already(results[number - 1], said, scope)
                              or _told_in_own_words(results[number - 1], said, results)):
            out.append((text, number))
        elif out and not out[-1][1] and out[-1][0].endswith(":"):
            # "Chi tiết như sau:" announced the list that is gone.
            kept, _, lead = out.pop()[0].rpartition("\n")
            if CODE.search(lead.upper()):
                out.append((f"{kept}\n{lead[:-1]}.".strip(), 0))
            elif kept.strip():
                out.append((kept.strip(), 0))
    return out


def _bare(text: str) -> str:
    text = _SLOT.sub("", _LIST_LINE.sub("", text)).replace("**", "")
    return " ".join(text.split()).rstrip(" .:").casefold()


def _without_repeats(text: str, block_lines: set[str]) -> str:
    """Drop only what says exactly what a block line says."""
    lines = []
    for line in text.split("\n"):
        if not _LIST_LINE.match(line):
            sentences = _SENTENCE_END.split(line)
            kept = [s for s in sentences if _bare(s) not in block_lines or not _bare(s)]
            if len(kept) < len(sentences):
                line = " ".join(kept)
                if not line:
                    continue
        lines.append(line)
    return "\n".join(lines).strip()


_SAYS_NO = re.compile(r"(?:chưa|không) (?:thể|được|đủ).*(?:học|đăng ký)", re.IGNORECASE)


def _borrowed_unsaid(body: str, results: list[ToolResult], scope: Scope) -> str:
    """A topic search read another programme's syllabus: say so when the model's words left it out."""
    unsaid: dict[str, list[str]] = {}
    for code, document in {c: d for r in results for c, d in r.borrowed.items()}.items():
        lines = [line for line in body.split("\n") if code in _courses_in(line, scope)]
        if lines and not any(document.partition(" (")[0] in line for line in lines):
            unsaid.setdefault(document, []).append(code)
    if not unsaid:
        return ""
    said = "; ".join(f"{', '.join(codes)} theo {document}" for document, codes in unsaid.items())
    return f"Lưu ý: nội dung {said}; ở ngành, khóa của bạn có thể khác."


def _without_second_verdict(parts: list[_Part], results: list[ToolResult], scope: Scope) -> list[_Part]:
    """The verdict block opens the reply; the model's own "Chưa được bạn nhé, vì ..." only says it again."""
    if len(parts) > 1 and parts[1][1] and results[parts[1][1] - 1].tool == PREREQUISITES and not parts[0][1] and (
            eligibility.only_verdict(_SLOT.sub("", parts[0][0]))):
        parts = parts[1:]
    if len(parts) < 2 or not parts[0][1] or parts[1][1] or results[parts[0][1] - 1].tool != PREREQUISITES:
        return parts
    block, text = parts[0][0], parts[1][0]
    line, newline, rest = text.partition("\n")
    first, *others = _SENTENCE_END.split(line)
    repeats = _verdict(first) is not None or (_verdict(block) is False and _SAYS_NO.search(first))
    if (not repeats or not set(_courses_in(first, scope)) <= set(_courses_in(block, scope))
            or _allows_another(first, block, scope)):
        return parts
    kept = re.sub(rf"^(?:{_SLOT.pattern}\s*)+", "", " ".join(others)) + newline + rest
    return [parts[0], *([(kept.strip(), 0)] if kept.strip() else []), *parts[2:]]


# The words that tie course names to their conditions. A line or sentence with any other word says more than the block.
_LINE_WORDS = frozenset("môn học trước không ghi và hoặc ngoài ngành đích".split())
_SENTENCE_WORDS = _LINE_WORDS - {"không"} | frozenset(
    "bạn cần phải hoàn thành yêu cầu điều kiện tiên quyết đủ đáp ứng chỉ mới nhưng còn vẫn thiếu chưa đã qua trượt rớt "
    "vì do này đó là có rồi "
    "để khi sau đầu từ theo thứ tự chuỗi đi gồm cụ thể như các những".split())
# "nên" as "so" and "được" after a no: elsewhere they give advice or answer another question.
_SO = re.compile(r"(?<!\w)nên(?= (?:bạn )?(?:không|chưa|hoàn toàn|có thể|(?:đăng k[ýí] )?(?:học )?được))")
_ALLOWED = re.compile(r"(?<!\w)(?:hoàn toàn )?(?:có thể )?(?:đăng k[ýí] )?(?:học )?(?:được|có thể)(?: (?:học|đăng k[ýí]))?(?!\w)")
_NOT_ALLOWED = re.compile(
    r"(?<!\w)(?:chưa|không)(?:(?: thể)? (?:đăng k[ýí](?: được)?|(?:học )?được)| thể học| đủ)(?!\w)")


def _spaced(text: str) -> str:
    return " ".join(re.sub(r"[-–—]", " ", text).casefold().split())


def _restates(text: str, block: str, scope: Scope, words: frozenset[str], *, naming: bool = True) -> bool:
    """`text` names only courses of the block (at least one when `naming`) and says nothing beyond their conditions."""
    block = _SLOT.sub("", block).replace("**", "")
    courses = {*_courses_in(block, scope), *scope.table.outside_named(block)}
    said = _spaced(_LIST_LINE.sub("", _SLOT.sub("", text).replace("**", "")))
    named = 0
    names = {_spaced(scope.table.name(c).removesuffix(" (ngoài ngành)")): c for c in courses}
    for name in sorted(names, key=len, reverse=True):
        said, count = re.subn(rf"(?<!\w){re.escape(name)}(?! ?\d)(?!\w)", " ", said)
        named += count
    for code in courses:
        said, count = re.subn(rf"(?<!\w){code.casefold()}(?!\w)", " ", said)
        named += count
    said = _NOT_ALLOWED.sub(" ", _SO.sub(" ", " ".join(said.split())))
    if _verdict(block):
        said = _ALLOWED.sub(" ", said)
    # "chuỗi 3 môn": the courses of the block, with or without the one asked about.
    listed = sum(bool(_LIST_LINE.match(line)) for line in block.split("\n"))
    said = re.sub(rf"(?<!\w)(?:{listed}|{listed - 1}) (?=môn)", " ", said)
    return (named > 0 or not naming) and "?" not in said and set(re.findall(r"\w+", said)) <= words


def _without_lead(text: str, block: str, scope: Scope) -> str | None:
    """`text` without the closing "... như sau:" that only introduced the block's courses; None when it says more."""
    head, newline, line = text.rstrip().rpartition("\n")
    *before, lead = re.split(r"(?<=[.!?])\s+", line)
    if not _SLOT.sub("", lead).rstrip(" *").endswith(":") or not _restates(
            lead, block, scope, _SENTENCE_WORDS, naming=False):
        return None
    return f"{head}{newline}{' '.join(before)}".rstrip()


_THIS_COURSE = re.compile(r"(?<!\w)môn (?:này|đó)(?!\w)", re.IGNORECASE)


def _allows_another(sentence: str, block: str, scope: Scope) -> bool:
    """"Bạn vẫn học được X", where the verdict is about Y."""
    asked = set(re.findall(rf"(?m)^- \*\*({CODE.pattern})\*\*", block))
    named = {*_courses_in(sentence, scope), *scope.table.outside_named(sentence)}
    return bool(asked and named and not named & asked and _ALLOWED.search(_NOT_ALLOWED.sub(" ", _spaced(sentence))))


def _without_restated_sentences(text: str, block: str, scope: Scope) -> str:
    """Drop a sentence that only says the verdict block's condition, or what is missing, once more."""
    lines = []
    for line in text.split("\n"):
        if not _LIST_LINE.match(line):
            sentences = re.split(r"(?<=[.!?])\s+", line)
            kept, dropped = [], False
            for sentence in sentences:
                if dropped:  # a marker written after the full stop belonged to the sentence that is gone
                    sentence = re.sub(rf"^(?:{_SLOT.pattern}\s*)+", "", sentence)
                dropped = (not _SLOT.sub("", sentence).rstrip(" *").endswith(":")
                           and _restates(sentence, block, scope, _SENTENCE_WORDS,
                                         naming=not _THIS_COURSE.search(sentence))
                           and not _allows_another(sentence, block, scope))
                if not dropped and sentence:
                    kept.append(sentence)
            if kept != sentences:
                if not kept:
                    continue
                line = " ".join(kept)
        lines.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _without_copied_list(text: str, blocks: list[str], scope: Scope, *, introduces: bool = False) -> str:
    """Remove a list of the model that only says a shown block again, or repeats four or more of its courses.

    `introduces`: the block behind the text gives up its own heading for the last line of the text.
    """
    listed = [{c for line in block.split("\n") if _LIST_LINE.match(line) for c in _courses_in(line, scope)}
              for block in blocks]
    out: list[str] = []
    run: list[str] = []  # list lines and the blank lines between them

    def flush(*, at_end: bool = False) -> None:
        items = [line for line in run if line.strip()]
        block = next((b for b in blocks if all(_restates(line, b, scope, _LINE_WORDS) for line in items)), None)
        # The line above the list: what announces it must announce nothing else.
        above = "\n".join(out).rstrip()
        last = _SLOT.sub("", above.rpartition("\n")[2]).strip()
        announced = last.startswith("#") or last.rstrip(" *").endswith(":") or (
            last.startswith("**") and last.endswith("**"))
        kept = _without_lead(above, block, scope) if items and block and announced else None
        if items and block and (kept is not None or not announced):
            if kept is not None:
                out[:] = kept.split("\n")
        else:
            chunks = "\n".join(run).split("\n\n")
            left = [chunk for chunk in chunks
                    if not any(len({c for line in chunk.split("\n") for c in _courses_in(line, scope)} & b) >= 4
                               for b in listed)]
            if left:
                out.extend("\n\n".join(left).split("\n"))
            elif last.rstrip(" *").endswith(":") and not (at_end and introduces):  # nothing is left to announce
                kept = _without_lead(above, "\n".join(blocks), scope)
                out[:] = (above.rstrip(" *:") + "." if kept is None else kept).split("\n")
        run.clear()

    for line in text.split("\n"):
        if _LIST_LINE.match(line) or (run and not line.strip()):
            run.append(line)
        else:
            if run:
                flush()
            out.append(line)
    if run:
        flush(at_end=True)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


_TOPIC_HEADING = "Các môn có nhắc tới"


def _deduplicated(parts: list[_Part], results: list[ToolResult], scope: Scope) -> list[_Part]:
    blocks = [text for text, n in parts if n]
    if not blocks:
        return parts
    lines = {_bare(line) for block in blocks for line in block.split("\n")}
    verdict = ""
    cleaned: list[_Part] = []
    for i, (text, n) in enumerate(parts):
        if not n:
            text = _without_repeats(text, lines)
            if verdict:
                text = _without_restated_sentences(text, verdict, scope)
            follows = parts[i + 1][0] if i + 1 < len(parts) and parts[i + 1][1] else ""
            text = _without_copied_list(text, blocks, scope, introduces=follows.startswith(_TOPIC_HEADING))
        elif results[n - 1].tool == PREREQUISITES:
            verdict = f"{verdict}\n{text}"
        cleaned.append((text, n))
    out: list[_Part] = []
    for text, n in cleaned:
        if n and out and not out[-1][1]:
            if out[-1][0].endswith(":") and text.startswith(_TOPIC_HEADING):
                text = text.partition("\n")[2]  # the model introduced the list itself
            # A block with its own heading needs no second introduction.
            elif re.match(r"\*\*[^\n]*:\*\*", text) and (kept := _without_lead(out[-1][0], text, scope)) is not None:
                out.pop()
                out.extend([(kept, 0)] if kept else [])
        out.extend([(text, n)] if text else [])
    return out


# --- notice, sources, facts -------------------------------------------------

def _with_notice(parts: list[_Part], results: list[ToolResult]) -> list[_Part]:
    """End with one short line that says what comes from AI."""
    datasets = {r.dataset for r in results if r.found}
    usual = F3_NOTICE if datasets == {"f3"} else f"Phần nội dung môn học là {F3_NOTICE[0].lower()}{F3_NOTICE[1:]}"
    notes = [usual if r.ai_note is None else r.ai_note for r in results if r.found and r.dataset == "f3"]
    if all(number for _, number in parts):  # only the prepared text is shown, which judges nothing
        notes = [note.replace(HARDNESS_NOTE, "").strip() for note in notes]
    return [*parts, *((note, 0) for note in dict.fromkeys(notes) if note)]


def _with_origin(parts: list[_Part], results: list[ToolResult]) -> list[_Part]:
    """Say at the start whose syllabus was read, when it is not of the student's own programme."""
    notes = [(note, -1) for note in dict.fromkeys(r.origin_note for r in results if r.found) if note]  # -1: not the model's
    return [*notes, *parts]


# The history given to the model says "(môn đang nói tới: MAT2501)" before a turn; the model may copy it.
_HISTORY_NOTE = re.compile(r"\(môn đang nói tới:[^)\n]*\)[ \t]*", re.IGNORECASE)
# The last sentence, when it starts like an offer; without_small_talk decides whether it is one.
_LAST_QUESTION = re.compile(r"(?:^|(?<=[.!?\]}])\s+|\n+(?:[-*•]\s+)?)((?:Bạn|Mình)(?!\w)[^.!?\n]*\?)(?P<rest>[^\w\n]*(?:\[KQ[\d., KQ]+\])?\W*)$",
                            re.IGNORECASE)
_OFFER = re.compile(
    r"giúp (?:được )?gì|(?<!\w)(?:cần|muốn)(?!\w).*(?<!\w)(?:gì|nào|khác|thêm|nữa)(?!\w).*(?<!\w)không\s*\?$", re.IGNORECASE)
_ASKS_BACK = re.compile(r"\d|(?<!\w)(?:hay|rõ|tên môn|mã môn)(?!\w)", re.IGNORECASE)
_PUBLISHED_BY_SCHOOL = ("học phí", "điểm chuẩn", "học bổng")
SCHOOL_SITE = "Bạn xem thông báo chính thức trên trang của trường: hus.vnu.edu.vn."


_BARE_PLACEHOLDER = re.compile(r"(?m)^[ \t]*[\[{(*]*KQ(\d+)[\]})*]*[ \t]*$")
_LETTERED = r"[a-zđ]\d?[.)]\s"  # "a) ...", "b. ...": an item of a list, not the rest of a sentence
# "Mác - L" / "ênin", seen from Gemini. Only after a dash: in "A, B, C" / "và D" the letter is a word of its own.
_SPLIT_WORD = re.compile(rf"(?<=[-–] [BCDĐGHKLMNPQRSTVX])\n[ \t\xa0]*(?=[a-zà-ỹ])(?!{_LETTERED})")


_SPLIT_CODE = re.compile(r"(?<![A-Z\d])([A-Z]{3}\d{1,3})\n[ \t\xa0]*(\d{1,3}[A-Z]?)(?!\w)")  # "(MAT353" / "4) yêu cầu"


def with_slips_mended(text: str) -> str:
    """Slips of the model that would show as they are: "KQ1" alone on a line, a word or a sentence cut by a line break."""
    text = _SPLIT_WORD.sub("", _BARE_PLACEHOLDER.sub(r"{{KQ\1}}", text))
    text = _SPLIT_CODE.sub(lambda m: m[1] + m[2] if CODE.fullmatch(m[1] + m[2]) else m[0], text)
    lines: list[str] = []
    for line in text.split("\n"):
        rest = line.lstrip()  # Gemini may indent the rest: "véc tơ" / " ngẫu nhiên"
        if (lines and rest[:1].islower() and not re.match(_LETTERED, rest)
                and re.search(r"[\w,)]$", lines[-1].rstrip())):
            lines[-1] = f"{lines[-1].rstrip()} {rest}"
        else:
            lines.append(line)
    return "\n".join(lines)


def without_small_talk(text: str) -> str:
    """Drop the copied history note, and a closing "Bạn cần gì thêm không?" that follows an answer.

    A question that asks what the student meant stays.
    """
    text = _HISTORY_NOTE.sub("", text)
    last = _LAST_QUESTION.search(text)
    if not last or not _OFFER.search(last[1]) or _ASKS_BACK.search(last[1]):
        return text
    return text[:last.start()].rstrip() or text


def with_school_site(text: str, question: str) -> str:
    """Say where to look for what only the school announces, when the text says this site does not have it."""
    plain = title_norm(question)
    asked = {topic for topic in _PUBLISHED_BY_SCHOOL if title_norm(topic) in plain}
    lacking = any(re.search(r"(?:chưa|không) có", s, re.IGNORECASE)
                  and (_UNKNOWN_PART in s or asked.intersection(_asked_about(s)))
                  for line in text.split("\n") for s in _SENTENCE_END.split(line))
    if not asked or not lacking or "hus.vnu.edu.vn" in text:
        return text
    text = text.rstrip()
    return f"{text}{' ' if text.endswith('.') and chr(10) not in text else chr(10) * 2}{SCHOOL_SITE}"


def _choices_unsaid(body: str, results: list[ToolResult]) -> str:
    """A list of blocks in the model's words may read as if every alternative were taken: say what it left out."""
    lines = [line.casefold() for line in body.split("\n") if line.strip()]
    unsaid, total = [], None
    for result in results:
        for group in result.alternatives:
            names = [(re.compile(rf"(?<![\w.]){re.escape(key.casefold())}(?![\w.]*\d)"), title.casefold())
                     for key, title in group.items()]
            told = [sum(bool(key.search(line)) or title in line for key, title in names) for line in lines]
            if sum(any(key.search(line) or title in line for line in lines) for key, title in names) < 2:
                continue
            at = [i for i, count in enumerate(told) if count]
            parent = re.compile(rf"(?<![\w.]){re.escape(next(iter(group)).rpartition('.')[0].casefold())}(?!\w|\.?\d)")
            near = [line for i, line in enumerate(lines) if i in at or parent.search(line)]
            above = at[0] - 1
            while above >= 0 and lines[above].rstrip("* ").endswith(":"):  # the introduction of the list
                near.append(lines[above])
                above -= 1
            near += [lines[i + 1] for i in at if i + 1 < len(lines) and not _LIST_LINE.match(lines[i + 1])]
            if any(_ONE_OF.search(line) for line in near) or any(told[i] > 1 and "hoặc" in lines[i] for i in at):
                continue
            unsaid.append(f"{', '.join(group)} chỉ chọn một")
            total = result.total_credits
    return f"Lưu ý: trong các khối {'; '.join(unsaid)}. Tổng chương trình là {total} tín chỉ." if unsaid else ""


# "X cần học trước môn nào" also reads as "before which courses does X come", and the model may tell only those.
_ASKS_BEFORE = re.compile(
    r"\bhoc truoc (?:(?:nhung|cac|may) )?(?:mon|hoc phan|gi)\b"
    r"|\b(?:hoc|qua|xong|hoan thanh) (?:(?:nhung|cac|may) )?(?:(?:mon|hoc phan) )?(?:nao|gi) truoc\b"
    r"|\b(?:tien quyet|hoc truoc) cua (?!(?:(?:nhung|cac|may) )?(?:mon|hoc phan) (?:nao|gi)\b)")
_BEFORE_LINE = "- Môn phải học trước: "


def _before_unsaid(body: str, results: list[ToolResult], scope: Scope) -> str:
    """What to take before the one course asked about, when the model's text leaves it out."""
    about = [(n, r) for n, r in enumerate(results, 1) if r.found and r.tool == COURSE_INFO and len(r.course_codes) == 1]
    if len(about) != 1 or not _ASKS_BEFORE.search(title_norm(scope.question)):
        return ""
    number, result = about[0]
    code, lines = result.course_codes[0], result.text.split("\n")
    before = next((line.removeprefix(_BEFORE_LINE) for line in lines if line.startswith(_BEFORE_LINE)), "")
    wanted = CODE.findall(before)
    for line in body.split("\n"):
        named = _courses_in(line, scope)
        # "- Khai phá dữ liệu, cần học trước: ..." is about a later course, whatever it needs.
        if _LIST_LINE.match(line) and named and named[0] not in {code, *wanted}:
            continue
        if set(named).intersection(wanted):
            return ""
    if not wanted:
        return ""
    conditions, marker = before.partition(" [")[::2]
    name = lines[0].removeprefix("Môn ").partition(", mã ")[0]
    told = f"Để học {name} ({code}), bạn cần học trước: {conditions}."
    return re.sub(r"\[([1-9]\d*)\]", lambda m: _slot(number, int(m[1]), results), f"{told} [{marker}" if marker else told)


def _numbered(body: str, results: list[ToolResult]) -> tuple[str, list[Any]]:
    """Global [n] in order of first use, and the citations they point to."""
    numbers: dict[tuple[int, int], int] = {}

    def replace(match: re.Match[str]) -> str:
        key = (int(match[1]), int(match[2]))
        return f"[{numbers.setdefault(key, len(numbers) + 1)}]"

    body = _SLOT.sub(replace, body)
    keys = list(numbers) or [(n, m) for n, r in enumerate(results, 1) if r.found
                             for m in range(1, len(r.citations) + 1)]
    citations = [results[n - 1].citations[m - 1].model_copy(update={"citation_id": str(i)})
                 for i, (n, m) in enumerate(keys, 1)]
    return body, citations


def _facts(results: list[ToolResult], scope: Scope) -> dict[str, Any]:
    found = [r for r in results if r.found]
    codes = list(dict.fromkeys(c for r in found for c in r.course_codes))
    facts: dict[str, Any] = {"tools": list(dict.fromkeys(r.tool for r in results)), "course_codes": codes}
    if any(r.dataset == "f3" and r.citations for r in found):
        facts["course_source"] = "official"
    if len(codes) == 1:
        facts["course_code"] = codes[0]
    if any(r.tool in _PROGRAMME_TOOLS for r in found) and scope.table.program:
        facts["program_id"] = scope.table.program["program_id"]
    return facts


def _answer(parts: list[_Part], results: list[ToolResult], scope: Scope, mode: str) -> PipelineAnswer:
    body = "\n\n".join(text for text, _ in _with_notice(_with_origin(parts, results), results))
    body, citations = _numbered(body, results)
    reply = "\n\n".join([tidy_markers(body), *(citation_line(c) for c in citations)])
    return PipelineAnswer(
        reply,
        status="answered" if any(r.found for r in results) else "no_information",
        generation_mode=mode,
        citations=citations,
        facts=_facts(results, scope),
        warnings=list(dict.fromkeys(w for r in results for w in r.warnings)),
    )


def build(text: str, results: list[ToolResult], scope: Scope) -> PipelineAnswer:
    """The reply from a model text that `problems` accepted."""
    if any(r.dataset == "f3" and r.found for r in results):
        text = "\n".join(kept for line in text.split("\n") if (kept := _OWN_LABEL.sub("", line)).strip(" *_()-") or not line)
    text = _with_foreign_codes_marked(_model_markers(_markdown(_prepared_description(text, results)), results), results, scope)
    parts = _without_needless_lists(_with_missing(_placed(text, results), results), results, scope)
    parts = _without_second_verdict(_deduplicated(parts, results, scope), results, scope)
    parts = _with_total(parts, results, scope)
    if note := _before_unsaid("\n".join(text for text, _ in parts), results, scope):
        parts.insert(0, (note, -1))
    if note := _choices_unsaid("\n".join(text for text, _ in parts), results):
        parts.append((note, -1))
    if note := _borrowed_unsaid("\n".join(text for text, _ in parts), results, scope):
        parts.append((note, -1))
    return _answer(parts, results, scope, "grounded_llm")


def prepared(result: ToolResult, scope: Scope) -> PipelineAnswer:
    """One result as it stands, for a question that code understood by itself."""
    return _answer([(_block(1, [result]), 1)], [result], scope, "extractive")


def without_model(results: list[ToolResult], scope: Scope, *, busy: bool = True) -> PipelineAnswer:
    """The looked-up data itself, when the model's text cannot be had or cannot be shown."""
    parts: list[_Part] = []
    seen: set[str] = set()
    for number, result in enumerate(results, 1):
        shown = result.block or result.text
        if result.found and shown.strip() and shown not in seen:
            seen.add(shown)
            block = _block(number, results) if result.block else _model_markers(result.text.strip(), [])
            parts.append((block, number))
    if not parts:
        lines = dict.fromkeys(r.text.strip().split("\n")[0] for r in results if r.text.strip())
        reply = "\n\n".join(["Chưa tìm được thông tin cho câu này trong dữ liệu tra cứu.", *lines])
        return PipelineAnswer(reply, status="no_information", generation_mode="extractive",
                              facts=_facts(results, scope),
                              warnings=list(dict.fromkeys(w for r in results for w in r.warnings)))
    cause = "đang bận nên chưa viết được câu trả lời" if busy else "chưa viết được câu trả lời cho câu này"
    lead = f"Trợ lý AI {cause}; dưới đây là dữ liệu đã tra được:"
    total = _total_sentence(results, scope)  # it answers the question, so there is nothing to excuse
    return _answer([(total, -1) if total else (lead, 0), *parts], results, scope, "extractive")
