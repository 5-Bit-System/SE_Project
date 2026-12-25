"""Which courses a question names, in reading order, including the short forms students type."""

from __future__ import annotations

import re
from collections.abc import Sequence
from functools import lru_cache
from typing import Any

from app.hus.course_aliases import DEFAULT_MAJOR_ALIASES, resolve_course_details
from app.hus.f2_lookup import title_norm
from app.hus.text_utils import COURSE_FIELD_TERMS
from app.hus.v2.series import expand_short_names

# Chat spellings that the rules below would otherwise each have to list.
_CHAT = {
    "ko": "khong", "k": "khong", "hong": "khong", "hok": "khong", "kg": "khong", "dc": "duoc", "dk": "dang ki", "trc": "truoc",
    "j": "gi", "z": "vay", "v": "vay", "vs": "voi", "r": "roi", "hoc phan": "mon", "tq": "tien quyet", "tin chi": "tin",
    "tc": "tin", "m": "minh", "mk": "minh", "ntn": "nhu the nao",
}
_CHAT_RE = re.compile(rf"\b(?!v \d)(?:{'|'.join(sorted(_CHAT, key=len, reverse=True))})\b")
# Short form -> how the title starts. The first title of the programme that fits is meant, or every one with "*".
_SHORT = {
    r"triet(?: hoc)?": "triet hoc", r"kinh te chinh tri|kt chinh tri|ktct": "kinh te chinh tri",
    r"cnxh(?:kh)?|chu nghia xa hoi": "chu nghia xa hoi", r"tu tuong(?: hcm| ho chi minh)?|tthcm": "tu tuong ho chi minh",
    r"lich su dang|lsd": "lich su dang", r"gdtc|the duc|the chat": "giao duc the chat",
    r"gdqp(?: an)?|quoc phong": "giao duc quoc phong", r"phap luat(?: dai cuong)?|pldc": "nha nuoc va phap luat",
    r"tieng anh(?! chuyen)": "tieng anh b1", r"tieng nhat": "tieng nhat", r"tieng trung": "tieng trung",
    r"tieng han": "tieng han", r"tieng phap": "tieng phap", r"tieng duc": "tieng duc", r"tieng nga": "tieng nga",
    r"python": "lap trinh python", r"julia": "lap trinh julia", r"cpp|c c|c plus plus": "lap trinh c c",
    r"linux": "moi truong lap trinh linux", r"galois": "li thuyet galois", r"do an tot nghiep|khoa luan(?: tot nghiep)?": "khoa luan tot nghiep",
    r"mat ma": "mat ma va an toan", r"xac suat thong ke|xac suat(?! \d)": "xac suat thong ke",
    r"(?:tieng anh|anh van|ta) chuyen nganh|tacn": "tieng anh chuyen nganh",
    r"quan tri (?:dl|du lieu)(?: lon)?": "quan tri du lieu lon", r"tin sinh(?: hoc)?": "nhap mon tin sinh hoc",
}
_FIELD_NAMES = {"phan tich du lieu"}  # a subject area as often as the course named after it
_NUMBERS_AFTER = r"((?: (?:va |voi |hoac |hay |,)?(?:so |cai )?\d(?! tin| mon(?! nao)))+)"


@lru_cache(maxsize=16384)
def plain(question: str) -> str:
    """Lower case, no accents, chat spellings written out: the text the rules match against."""
    text = re.sub(r"[cC]\+\+", " cpp ", question)
    return _CHAT_RE.sub(lambda m: _CHAT[m[0]], title_norm(text))  # "v 2 1" is a block, not "vậy"


def _titles(courses: Sequence[Any]) -> dict[str, str]:
    return {c.course_code: title_norm(c.course["course_name"]) for c in courses}


def series_titles(courses: Sequence[Any]) -> dict[str, dict[str, str]]:
    """'giai tich' -> {'1': code, '2': code, ...} for names that only differ by a number."""
    found: dict[str, dict[str, str]] = {}
    for code, title in _titles(courses).items():
        if match := re.fullmatch(r"(.+) (\d)", title):
            found.setdefault(match[1], {})[match[2]] = code
    return {base: numbers for base, numbers in found.items() if len(numbers) > 1}


def _shortened(titles: dict[str, str]) -> dict[str, str]:
    """Titles without "nhập môn" or without what follows "và", where that still means one course only."""
    short: dict[str, str] = {}
    for code, title in titles.items():
        cut = plain(title.removeprefix("nhap mon ").split(" va ")[0])
        if cut != plain(title) and cut not in _FIELD_NAMES and len(cut.split()) >= 3:
            short[code] = cut
    every = [plain(t) for t in titles.values()]
    return {code: cut for code, cut in short.items()
            if sum(f" {cut} " in f" {t} " for t in every) == 1 and list(short.values()).count(cut) == 1}


def named_courses(question: str, courses: Sequence[Any], *, whole_series: bool = True) -> list[str]:
    """Codes of the courses the question names. "giải tích" without a number is the whole series when asked for."""
    expanded = expand_short_names(re.sub(r"\b[đd]stt(?=\s?\d?\b)", "đại số tuyến tính", question, flags=re.IGNORECASE), courses)
    expanded = re.sub(r"(?i)(giải tích|giai tich|gt|tính|tinh)(\d)\b", r"\1 \2", expanded)
    text = f" {plain(expanded)} "
    titles = _titles(courses)
    spots: dict[str, int] = {}
    taken: list[tuple[int, int]] = []

    def add(code: str, start: int, end: int) -> None:
        if not any(a <= start and end <= b for a, b in taken):
            spots.setdefault(code, start)

    for code, title in sorted(titles.items(), key=lambda item: -len(item[1])):
        written = plain(title)
        for match in re.finditer(rf"(?<= ){re.escape(written)}(?= )", text):
            add(code, *match.span())
            taken.append(match.span())
    for code, short in _shortened(titles).items():
        for match in re.finditer(rf"(?<= ){re.escape(short)}(?= )", text):
            if not any(a <= match.start() and match.end() <= b for a, b in taken):
                add(code, *match.span())
                taken.append(match.span())
    for base, numbers in series_titles(courses).items():
        for match in re.finditer(rf"(?<= ){re.escape(base)}{_NUMBERS_AFTER}(?= )", text):
            inside = any(a <= match.start() and match.end() <= b for a, b in taken)
            for number in [] if inside else re.findall(r"\d", match[1]):
                if number in numbers:
                    spots.setdefault(numbers[number], match.start())
            taken.append(match.span())
        for match in re.finditer(rf"(?<= ){re.escape(base)}(?= )(?! \d)", text):
            if whole_series and not any(a <= match.start() and match.end() <= b for a, b in taken):
                for code in numbers.values():
                    spots.setdefault(code, match.start())
    for short, start_of_title in _SHORT.items():
        for match in re.finditer(rf"(?<= )(?:{short})(?= )", text):
            code = next((c for c, title in titles.items() if title.startswith(start_of_title)), None)
            if code:
                add(code, *match.span())
    for hint in resolve_course_details(
            expanded, courses, major_aliases=DEFAULT_MAJOR_ALIASES, field_terms=COURSE_FIELD_TERMS):
        if hint["match_type"] != "fuzzy" and hint["course_code"] not in spots:
            spots[hint["course_code"]] = _alias_spot(text, hint, len(text))
    return sorted(spots, key=lambda code: spots[code])


def _alias_spot(text: str, hint: dict[str, str], last: int) -> int:
    """Where the short name stands, so "X cần Y" keeps its order; unknown short names go last."""
    code = hint["course_code"].casefold()
    if code in text:
        return text.index(code)
    initials = "".join(word[0] for word in title_norm(hint["course_name"]).split())
    for word in re.finditer(r"[a-z]{2,}\d?", text):
        if word[0] in initials or initials.startswith(word[0]):
            return word.start()
    return last - 1
