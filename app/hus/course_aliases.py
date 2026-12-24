"""Scoped HUS course abbreviations, Roman numeral variants, and longest-first matcher."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from functools import lru_cache

from app.hus.rag_loader import F2Course
from app.hus.text_utils import (
    COURSE_CODE,
    COURSE_FIELD_TERMS,
    CREDIT_TERMS,
    _tokens,
    requested_text,
)

# Fuzzy fallback policy. A title prefix must be distinctive (>=3 tokens, or
# >=2 when the question carries a numeral, and >=8 compact characters) so a
# fragment like "tot nghiep" can never match "Khoa luan tot nghiep" and
# "dai so" stays ambiguous instead of guessing.
FUZZY_MIN_TOKENS = 3
FUZZY_MIN_TOKENS_WITH_NUMERAL = 2
FUZZY_MIN_COMPACT_CHARS = 8
ROMAN_NUMERALS = {"i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5"}
ALIAS_KEY_GUARD_HINT = "an alias in another major must not become a fuzzy guess"
# "về phân tích và thiết kế" describes a careers topic; the same words are also
# the head of a course title, so a preposition before the prefix means the text
# introduces a subject rather than naming a course.
TOPIC_PREPOSITIONS = frozenset(("ve", "cua", "trong", "theo", "bang", "boi", "den", "tu", "gom"))


@lru_cache(maxsize=4096)
def _title_tokens(name: str) -> tuple[str, ...]:
    """Cache accent-folded course-title tokens; titles repeat across requests."""
    return _tokens(name)


def _numerals(tokens: tuple[str, ...]) -> frozenset[str]:
    found = {
        token for token in tokens
        if (token.isdigit() and 1 <= len(token) <= 2 and int(token) > 0 and token == str(int(token)))
        or token in ROMAN_NUMERALS
        or token in ROMAN_NUMERALS.values()
    }
    return frozenset(ROMAN_NUMERALS.get(token, token) for token in found)


def _compact_length(phrase: str) -> int:
    return len(phrase.replace(" ", ""))


def _foreign_major_alias(remaining: str, active_major_aliases: dict[str, tuple[str, ...]]) -> bool:
    """True when leftover text names a major that is not in scope.

    Purpose: ALIAS_KEY_GUARD_HINT — an alias in another major must not become a
    fuzzy guess. Active major aliases are consumed above with empty code sets,
    so only aliases of inactive majors can survive into `remaining`.
    """
    for major, names in DEFAULT_MAJOR_ALIASES.items():
        if major in active_major_aliases:
            continue
        for alias in names:
            norm_alias = " ".join(_tokens(alias))
            if norm_alias and f" {norm_alias} " in remaining:
                return True
    return False


def _accented_words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFC", text).casefold())


def _accent_clash(question: str, title: str, size: int) -> bool:
    """True when the folded title prefix occurs in the question only with other accents ("có" for "cơ")."""
    want = _accented_words(title)[:size]
    if [t for w in want for t in _tokens(w)] != list(_title_tokens(title)[:size]):
        return False  # tokenisation differs; keep the folded match
    words = _accented_words(question)
    return not any(
        [_tokens(q) for q in window] == [_tokens(t) for t in want]
        and all(q == t or _tokens(q) == (q,) for q, t in zip(window, want))  # unaccented typing still matches
        for window in (words[i:i + size] for i in range(len(words) - size + 1))
    )


def _prefix_candidates(remaining: str, scoped_courses: tuple[F2Course, ...], question: str = "") -> set[str]:
    """Return every scoped course whose distinctive title prefix occurs verbatim.

    Only a leading prefix of the real title qualifies, so a mid-title fragment
    cannot borrow an unrelated course. Numerals are scoped to each candidate
    prefix (or the token immediately following it), so unrelated numerals
    elsewhere in the question neither lower the token threshold nor reject
    non-numbered courses; ambiguous prefixes return all candidates.
    """
    matched: set[str] = set()
    for course in scoped_courses:
        tokens = _title_tokens(course.course["course_name"])
        if len(tokens) < FUZZY_MIN_TOKENS_WITH_NUMERAL:
            continue
        title_numerals = _numerals(tokens)
        seen_positions: set[int] = set()
        found_course = False
        for size in range(len(tokens), FUZZY_MIN_TOKENS_WITH_NUMERAL - 1, -1):
            phrase = " ".join(tokens[:size])
            if _compact_length(phrase) < FUZZY_MIN_COMPACT_CHARS:
                continue
            needle = f" {phrase} "
            phrase_numerals = _numerals(tokens[:size])
            start = 0
            while True:
                position = remaining.find(needle, start)
                if position < 0:
                    break
                start = position + 1
                if position in seen_positions:
                    continue
                seen_positions.add(position)
                # "về phân tích và thiết kế" introduces a topic, not a course title.
                lead = remaining[:position].rsplit(" ", 1)[-1]
                if lead in TOPIC_PREPOSITIONS:
                    continue
                after = remaining[position + len(needle):].lstrip(" ")
                next_token = after.split(" ", 1)[0] if after else ""
                local_numerals = phrase_numerals | (_numerals((next_token,)) if next_token else frozenset())
                min_tokens = FUZZY_MIN_TOKENS_WITH_NUMERAL if local_numerals else FUZZY_MIN_TOKENS
                if size < min_tokens:
                    continue
                if local_numerals and title_numerals != local_numerals:
                    continue
                if question and _accent_clash(question, course.course["course_name"], size):
                    continue
                matched.add(course.course_code)
                found_course = True
                break
            if found_course:
                break
    return matched


DEFAULT_MAJOR_ALIASES: dict[str, tuple[str, ...]] = {
    "mathematics": ("toan hoc", "toanhoc", "nganh toan", "mathematics"),
    "mathematics_informatics": ("toan tin", "toantin", "toan hoc va tin hoc", "mathematics informatics"),
    "computer_science": (
        "khoa hoc may tinh va thong tin",
        "khoa hoc may tinh",
        "may tinh va khoa hoc thong tin",
        "may tinh va thong tin",
        "khmttt",
        "khmtt",
        "khmt tt",
        "khmt",
        "computer science",
    ),
    "data_science": ("khoa hoc du lieu", "khdl", "data science"),
}

# Map normalized student abbreviations and Roman numeral / short variants to
# normalized course title phrases (`_tokens` joined by single spaces).
# Bare "ai" is deliberately excluded because in Vietnamese it means "who"
# ("ai dạy", "làm việc cho ai", "ai cấp bằng"); only explicit course-qualified
# phrases ("mon ai", "hoc phan ai", "nhap mon ai") or "ttnt" map to AI courses.
COURSE_ALIAS_MAP: dict[str, tuple[str, ...]] = {
    "gt1": ("giai tich 1",),
    "gt 1": ("giai tich 1",),
    "giai tich i": ("giai tich 1",),
    "gt2": ("giai tich 2",),
    "gt 2": ("giai tich 2",),
    "giai tich ii": ("giai tich 2",),
    "gt3": ("giai tich 3",),
    "gt 3": ("giai tich 3",),
    "giai tich iii": ("giai tich 3",),
    "dstt": (
        "dai so tuyen tinh",
        "dai so tuyen tinh 1",
        "dai so tuyen tinh 2",
        "dai so tuyen tinh 3",
    ),
    "d s t t": (
        "dai so tuyen tinh",
        "dai so tuyen tinh 1",
        "dai so tuyen tinh 2",
        "dai so tuyen tinh 3",
    ),
    "dstt1": ("dai so tuyen tinh 1",),
    "dstt 1": ("dai so tuyen tinh 1",),
    "dai so tuyen tinh i": ("dai so tuyen tinh 1",),
    "dstt2": ("dai so tuyen tinh 2",),
    "dstt 2": ("dai so tuyen tinh 2",),
    "dai so tuyen tinh ii": ("dai so tuyen tinh 2",),
    "dstt3": ("dai so tuyen tinh 3",),
    "dstt 3": ("dai so tuyen tinh 3",),
    "dai so tuyen tinh iii": ("dai so tuyen tinh 3",),
    "csdl": ("co so du lieu",),
    "ttnt": ("tri tue nhan tao", "nhap mon tri tue nhan tao"),
    "mon ai": ("tri tue nhan tao", "nhap mon tri tue nhan tao"),
    "hoc phan ai": ("tri tue nhan tao", "nhap mon tri tue nhan tao"),
    "nhap mon ai": ("tri tue nhan tao", "nhap mon tri tue nhan tao"),
    "tri tue nhan tao": ("tri tue nhan tao", "nhap mon tri tue nhan tao"),
    "ctdl": ("cau truc du lieu va giai thuat", "cau truc du lieu va thuat toan"),
    "ctdlgt": ("cau truc du lieu va giai thuat", "cau truc du lieu va thuat toan"),
    "ctdl gt": ("cau truc du lieu va giai thuat", "cau truc du lieu va thuat toan"),
    "ctdl va gt": ("cau truc du lieu va giai thuat", "cau truc du lieu va thuat toan"),
    "ctdl tt": ("cau truc du lieu va giai thuat", "cau truc du lieu va thuat toan"),
    "ctdl va tt": ("cau truc du lieu va giai thuat", "cau truc du lieu va thuat toan"),
    "cau truc du lieu va giai thuat": (
        "cau truc du lieu va giai thuat",
        "cau truc du lieu va thuat toan",
    ),
    "xstk": ("xac suat thong ke", "xac suat va thong ke"),
    "xs tk": ("xac suat thong ke", "xac suat va thong ke"),
    "xac suat va thong ke": ("xac suat thong ke", "xac suat va thong ke"),
    "mmt": ("mang may tinh",),
    "hdh": ("he dieu hanh", "nguyen li he dieu hanh", "nguyen ly he dieu hanh"),
    "he dieu hanh": ("he dieu hanh", "nguyen li he dieu hanh", "nguyen ly he dieu hanh"),
    "nguyen ly he dieu hanh": (
        "he dieu hanh",
        "nguyen li he dieu hanh",
        "nguyen ly he dieu hanh",
    ),
    "cnpm": ("cong nghe phan mem", "nhap mon cong nghe phan mem"),
    "nhap mon cnpm": ("cong nghe phan mem", "nhap mon cong nghe phan mem"),
    "nhap mon cong nghe phan mem": ("cong nghe phan mem", "nhap mon cong nghe phan mem"),
    "ktmt": ("kien truc may tinh",),
    "lthdt": ("lap trinh huong doi tuong",),
    "oop": ("lap trinh huong doi tuong",),
    "ltdt": ("ly thuyet do thi",),
    "gt so": ("giai tich so", "giai tich so 1", "giai tich so 2"),
    "gts": ("giai tich so", "giai tich so 1", "giai tich so 2"),
    "gts1": ("giai tich so 1",),
    "gts 1": ("giai tich so 1",),
    "gt so 1": ("giai tich so 1",),
    "giai tich so i": ("giai tich so 1",),
    "gts2": ("giai tich so 2",),
    "gts 2": ("giai tich so 2",),
    "gt so 2": ("giai tich so 2",),
    "giai tich so ii": ("giai tich so 2",),
    "attt": ("an toan thong tin", "an toan va bao mat thong tin"),
    "kpdll": ("khai pha du lieu", "nhap mon khai pha cac tap du lieu lon"),
    "kpdl": ("khai pha du lieu", "nhap mon khai pha cac tap du lieu lon"),
    "khai pha dl": ("khai pha du lieu",),
    "xlha": ("xu ly anh", "xu ly hinh anh"),
    "xlnn": (
        "xu ly ngon ngu tu nhien",
        "xu li ngon ngu tu nhien",
        "xu li ngon ngu tu nhien va ung dung",
        "xu li ngon ngu tu nhien va hoc sau",
    ),
    "xlnntn": (
        "xu ly ngon ngu tu nhien",
        "xu li ngon ngu tu nhien",
        "xu li ngon ngu tu nhien va ung dung",
        "xu li ngon ngu tu nhien va hoc sau",
    ),
    "nlp": (
        "xu ly ngon ngu tu nhien",
        "xu li ngon ngu tu nhien",
        "xu li ngon ngu tu nhien va ung dung",
        "xu li ngon ngu tu nhien va hoc sau",
    ),
    "xu ly ngon ngu tu nhien": (
        "xu ly ngon ngu tu nhien",
        "xu li ngon ngu tu nhien",
        "xu li ngon ngu tu nhien va ung dung",
        "xu li ngon ngu tu nhien va hoc sau",
    ),
    "xu li ngon ngu tu nhien": (
        "xu ly ngon ngu tu nhien",
        "xu li ngon ngu tu nhien",
        "xu li ngon ngu tu nhien va ung dung",
        "xu li ngon ngu tu nhien va hoc sau",
    ),
    "xu ly ngon ngu tu nhien va ung dung": ("xu li ngon ngu tu nhien va ung dung",),
    "xu ly ngon ngu tu nhien va hoc sau": ("xu li ngon ngu tu nhien va hoc sau",),
    "to po dai cuong": ("topo dai cuong",),
    "trr": ("toan roi rac",),
    "ptvp": ("phuong trinh vi phan",),
    "ptdhr": (
        "phuong trinh dao ham rieng",
        "phuong trinh dao ham rieng 1",
        "phuong trinh dao ham rieng 2",
    ),
    "ptdhr1": ("phuong trinh dao ham rieng 1",),
    "ptdhr 1": ("phuong trinh dao ham rieng 1",),
    "phuong trinh dao ham rieng i": ("phuong trinh dao ham rieng 1",),
    "ptdhr2": ("phuong trinh dao ham rieng 2",),
    "ptdhr 2": ("phuong trinh dao ham rieng 2",),
    "phuong trinh dao ham rieng ii": ("phuong trinh dao ham rieng 2",),
    "tkdgtt": ("thiet ke va danh gia thuat toan",),
    "tk va dgtt": ("thiet ke va danh gia thuat toan",),
    "ltcb": ("lap trinh co ban",),
    "thcs": ("tin hoc co so",),
    "kltn": ("khoa luan tot nghiep",),
    "tgmt": ("thi giac may tinh",),
    "tuh": ("toi uu hoa",),
    "ttss": ("tinh toan song song",),
    "ppnckh": ("phuong phap nghien cuu khoa hoc",),
    "atmt": ("nhap mon an toan may tinh",),
    "mmatdl": ("mat ma va an toan du lieu",),
    "mm va atdl": ("mat ma va an toan du lieu",),
    "xs1": ("xac suat 1",),
    "xs 1": ("xac suat 1",),
    "xac suat i": ("xac suat 1",),
    "xs2": ("xac suat 2",),
    "xs 2": ("xac suat 2",),
    "xac suat ii": ("xac suat 2",),
    "cac mo hinh toan ung dung i": ("cac mo hinh toan ung dung 1",),
    "cac mo hinh toan ung dung ii": ("cac mo hinh toan ung dung 2",),
    "ly thuyet tro choi": ("li thuyet tro choi",),
    "ky thuat lay mau khao sat": ("ki thuat lay mau khao sat",),
    "he thong thong tin dia ly": ("he thong thong tin dia li",),
    "nguyen ly cac ngon ngu lap trinh": ("nguyen li cac ngon ngu lap trinh",),
}


def _match_scoped_phrases(
    question: str,
    scoped_courses: tuple[F2Course, ...],
    *,
    major_aliases: dict[str, tuple[str, ...]] | None = None,
    field_terms: dict[str, tuple[str, ...]] | None = None,
) -> tuple[set[str], set[str], set[str], set[str]]:
    """Consume longest phrases first and return
    (matched_codes, alias_tokens_used, name_matched_codes, fuzzy_codes)."""
    active_major_aliases = DEFAULT_MAJOR_ALIASES if major_aliases is None else major_aliases
    active_field_terms = COURSE_FIELD_TERMS if field_terms is None else field_terms

    remaining = f" {requested_text(question)} "
    by_name: dict[str, set[str]] = {}
    for course in scoped_courses:
        phrase = " ".join(_tokens(course.course["course_name"]))
        if phrase:
            by_name.setdefault(phrase, set()).add(course.course_code)

    by_alias: dict[str, set[str]] = {}
    for raw_alias, target_phrases in COURSE_ALIAS_MAP.items():
        alias = " ".join(_tokens(raw_alias))
        if not alias:
            continue
        codes: set[str] = set()
        for target in target_phrases:
            norm_target = " ".join(_tokens(target))
            if norm_target in by_name:
                codes.update(by_name[norm_target])
        if codes:
            by_alias.setdefault(alias, set()).update(codes)

    by_phrase: dict[str, set[str]] = {}
    for phrase, codes in by_name.items():
        by_phrase.setdefault(phrase, set()).update(codes)
    for alias, codes in by_alias.items():
        by_phrase.setdefault(alias, set()).update(codes)
    for names in active_major_aliases.values():
        for alias in names:
            norm_alias = " ".join(_tokens(alias))
            if norm_alias:
                by_phrase.setdefault(norm_alias, set())
    # Credit wording can overlap the normalized name "hoc may".
    # Consume the whole credit expression before matching the course name.
    field_phrases = (*CREDIT_TERMS, *(term for terms in active_field_terms.values() for term in terms))
    for term in field_phrases:
        norm_term = " ".join(_tokens(term))
        if norm_term:
            by_phrase.setdefault(norm_term, set())

    matched_codes: set[str] = set()
    alias_tokens_used: set[str] = set()
    name_matched_codes: set[str] = set()

    for phrase in sorted(by_phrase, key=lambda item: (len(item), item), reverse=True):
        if f" {phrase} " in remaining:
            codes = by_phrase[phrase]
            if codes:
                matched_codes.update(codes)
                if phrase in by_name:
                    name_matched_codes.update(by_name[phrase])
                if phrase in by_alias and phrase not in by_name:
                    alias_tokens_used.update(_tokens(phrase))
            remaining = remaining.replace(f" {phrase} ", " ")

    # Fuzzy fallback: only on text left over after every exact name, alias,
    # major and field phrase was consumed. Never guess across majors.
    if _foreign_major_alias(remaining, active_major_aliases):
        fuzzy_codes: set[str] = set()
    else:
        fuzzy_codes = _prefix_candidates(remaining, scoped_courses, question) - matched_codes

    return matched_codes, alias_tokens_used, name_matched_codes, fuzzy_codes


def match_scoped_courses_detailed(
    question: str,
    courses: Iterable[F2Course],
    *,
    major_aliases: dict[str, tuple[str, ...]] | None = None,
    field_terms: dict[str, tuple[str, ...]] | None = None,
) -> tuple[set[str], set[str], set[str]]:
    """Return `(all_matched_codes, alias_tokens_used, fuzzy_codes)` in a single pass."""
    scoped_courses = tuple(courses)
    if not scoped_courses:
        return set(), set(), set()
    matched_codes, alias_tokens_used, _, fuzzy_codes = _match_scoped_phrases(
        question,
        scoped_courses,
        major_aliases=major_aliases,
        field_terms=field_terms,
    )
    return matched_codes | fuzzy_codes, alias_tokens_used, fuzzy_codes


def match_scoped_courses(
    question: str,
    courses: Iterable[F2Course],
    *,
    major_aliases: dict[str, tuple[str, ...]] | None = None,
    field_terms: dict[str, tuple[str, ...]] | None = None,
) -> tuple[set[str], set[str]]:
    """Match exact course names and scoped abbreviations longest-first.

    Returns `(matched_codes, alias_tokens_used)` where `matched_codes` contains
    only courses present in `courses` and `alias_tokens_used` contains the
    normalized tokens of matched aliases.
    """
    codes, alias_tokens_used, _ = match_scoped_courses_detailed(
        question,
        courses,
        major_aliases=major_aliases,
        field_terms=field_terms,
    )
    return codes, alias_tokens_used


def match_fuzzy_courses(
    question: str,
    courses: Iterable[F2Course],
    *,
    major_aliases: dict[str, tuple[str, ...]] | None = None,
    field_terms: dict[str, tuple[str, ...]] | None = None,
) -> set[str]:
    """Return only the title-prefix (fuzzy) matches, excluding exact/alias ones."""
    scoped_courses = tuple(courses)
    if not scoped_courses:
        return set()
    _, _, _, fuzzy_codes = _match_scoped_phrases(
        question,
        scoped_courses,
        major_aliases=major_aliases,
        field_terms=field_terms,
    )
    return fuzzy_codes


def resolve_course_details(
    question: str,
    courses: Iterable[F2Course],
    **kwargs,
) -> list[dict[str, str]]:
    """Return sorted details (`course_code`, `course_name`, `match_type`) for matched courses in `courses`."""
    scoped_courses = tuple(courses)
    if not scoped_courses:
        return []
    course_by_code = {course.course_code: course for course in scoped_courses}
    text = requested_text(question)
    explicit_codes = {
        token.upper()
        for token in _tokens(text)
        if COURSE_CODE.fullmatch(token) and token.upper() in course_by_code
    }
    matched_codes, _, name_matched_codes, fuzzy_codes = _match_scoped_phrases(
        question,
        scoped_courses,
        major_aliases=kwargs.get("major_aliases"),
        field_terms=kwargs.get("field_terms"),
    )
    all_codes = sorted(explicit_codes | matched_codes | fuzzy_codes)
    details: list[dict[str, str]] = []
    for code in all_codes:
        if code in explicit_codes:
            match_type = "code"
        elif code in name_matched_codes:
            match_type = "name"
        elif code in matched_codes:
            match_type = "alias"
        else:
            match_type = "fuzzy"
        details.append(
            {
                "course_code": code,
                "course_name": course_by_code[code].course["course_name"],
                "match_type": match_type,
            }
        )
    return details
