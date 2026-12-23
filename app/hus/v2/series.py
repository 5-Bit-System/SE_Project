"""Numbered courses such as Giải tích 1, 2, 3: the name without its number does not pick one of them."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from app.hus.f2_lookup import title_norm

_NUMBERED = re.compile(r"(.+) (\d+|i{1,3}|iv|v)")
_NUMERAL = re.compile(r"\d+|i{1,3}|iv|v")
_SHORT_WITH_NUMBER = re.compile(r"\b[a-z]{2,6} ?\d\b")
_NAME_TAIL = re.compile(r"\s+(?:\d+|[IVX]+)\s*$")
_OPEN_COURSE = re.compile(r"\(môn đang nói tới: ([A-Z]{3}\d{4}[A-Z]?)\)")


# Ends of the replies that ask which course is meant; see `join_reply_to_question`.
ASK_COURSE = "Bạn muốn hỏi học phần nào? Hãy cho tôi tên hoặc mã môn."
ASK_SERIES = {
    "how_to_study": "Bạn muốn mình gợi ý cách học môn nào?",
    "suggested_assessment": "Bạn muốn tự kiểm tra môn nào?",
    None: "Bạn muốn xem kỹ môn nào?",
}
# Asked when only the name of a series was typed, with no question.
ASK_WHICH = "Bạn muốn hỏi môn nào, về điều gì?"
_ASKED = (ASK_COURSE, ASK_WHICH, *ASK_SERIES.values())
_ONLY_NUMBER = re.compile(r"(?:(?:mon|so|cai|hoc phan|thu)\s+)*(\d)(?:\s+(?:nhe|nha|a|di|ay|do))*")


_ALL = re.compile(r"(?:the )?(?:ca|tat ca|het)(?: (?:2|3|4|hai|ba|bon))?(?: (?:mon|cai))?(?: (?:do|nay|luon|nhe|nha|a|di))*")
_NEXT_NUMBER = re.compile(r"(?:the )?con (?:(?:mon|so|cai|phan) )*(\d)(?: thi sao| sao| nua)?")


@dataclass(frozen=True)
class Series:
    name: str
    titles: dict[str, str]  # course code -> title without accents, in number order

    @property
    def codes(self) -> list[str]:
        return list(self.titles)


def _all_series(courses: Iterable[Any]) -> dict[str, Series]:
    found: dict[str, list[tuple[str, str, str]]] = {}
    for c in courses:
        title = title_norm(c.course["course_name"])
        if match := _NUMBERED.fullmatch(title):
            found.setdefault(match[1], []).append((title, c.course_code, c.course["course_name"]))
    return {
        base: Series(_NAME_TAIL.sub("", sorted(rows)[0][2]), {code: title for title, code, _ in sorted(rows)})
        for base, rows in found.items() if len(rows) > 1
    }


def find_series(question: str, courses: Sequence[Any], hints: Sequence[dict[str, str]] = ()) -> Series | None:
    """The series the question names without a number, or None. `hints` are the courses the code recognised."""
    series = _all_series(courses)
    titles = [title_norm(c.course["course_name"]) for c in courses]
    text = f" {title_norm(question)} "
    # Longest name first: "Giải tích số" is a course name of its own, not "Giải tích".
    for base in sorted(series, key=len, reverse=True):
        spots = [m.start() for m in re.finditer(rf"(?= {re.escape(base)} )", text)]
        if not spots:
            continue
        rests = [text[i + len(base) + 2:] for i in spots]
        if any(_NUMERAL.fullmatch(rest.split(" ", 1)[0]) for rest in rests):
            return None  # "giải tích 1 và 2": the numbers were given
        longer = [t for t in titles if t.startswith(base + " ")]
        if all(any(f"{base} {rest}".startswith(t + " ") for t in longer) for rest in rests):
            return None
        return series[base]
    # A short name ("ĐSTT") reaches every course of the series through the alias table.
    if _SHORT_WITH_NUMBER.search(text):
        return None  # "gt1 với gt3"
    codes = {h["course_code"] for h in hints}
    if len(codes) > 1 and all(h["match_type"] in {"alias", "fuzzy"} for h in hints):
        return next((s for s in series.values() if codes <= set(s.codes)), None)
    return None


def settled_course(series: Series, history: Sequence[tuple[str, str]], last_course: str | None) -> str | None:
    """The one course of the series the conversation is already about, newest turn first."""
    for _, text in reversed(history):
        if (opened := _OPEN_COURSE.search(text)) and opened[1] in series.titles:
            return opened[1]
        plain = f" {title_norm(text)} "
        named = [code for code, title in series.titles.items()
                 if f" {title} " in plain or f" {code.casefold()} " in plain]
        if len(named) == 1:
            return named[0]
    return last_course if last_course in series.titles else None


def join_reply_to_question(question: str, history: Sequence[tuple[str, str]], courses: Sequence[Any]) -> str | None:
    """'số 1' right after we asked which course: the earlier question with that course named, else None."""
    if next_number := _NEXT_NUMBER.fullmatch(title_norm(question)):
        return _same_question_other_number(question, next_number[1], history, courses)
    if len(history) < 2 or history[-2][0] != "user" or not any(ask in history[-1][1] for ask in _ASKED):
        return None
    earlier, asked = history[-2][1], title_norm(history[-1][1])
    titles = {title_norm(c.course["course_name"]): c.course["course_name"] for c in courses}
    plain = title_norm(question)
    if plain in titles:
        return f"{earlier} (ý là môn {titles[plain]})"
    if _ALL.fullmatch(plain):
        chosen = [name for title, name in titles.items() if f" {title} " in f" {asked} "]
        return f"{earlier} (ý là các môn {', '.join(chosen)})" if chosen else None
    if number := _ONLY_NUMBER.fullmatch(plain):
        chosen = [name for title, name in titles.items()
                  if title.endswith(f" {number[1]}") and f" {title} " in f" {asked} "]
        if len(chosen) == 1:
            return f"{earlier} (ý là môn {chosen[0]})"
    return None


def _same_question_other_number(
    question: str, number: str, history: Sequence[tuple[str, str]], courses: Sequence[Any],
) -> str | None:
    """'còn 1' while Đại số tuyến tính 2 is open: name Đại số tuyến tính 1, so nobody has to guess."""
    opened = next((m[1] for _, text in reversed(history) if (m := _OPEN_COURSE.search(text))), None)
    for series in _all_series(courses).values():
        if opened in series.titles:
            code = next((c for c, title in series.titles.items() if title.endswith(f" {number}")), None)
            name = next((c.course["course_name"] for c in courses if c.course_code == code), None)
            return f"{question} (ý là môn {name}, hỏi đúng điều vừa hỏi ở câu trước)" if name else None
    return None


# "ai" is also the Vietnamese word for "who", so it only counts as the course next to words asked about a course.
_AI_COURSE = re.compile(
    r"(?<!may )(?<!nhung )(?<!cac )(?<!nhieu )\bmon ai\b(?! nao)"
    r"|^(?:(?:the )?con |mon )?ai (?:may|bao nhieu|la mon|can|hoc (?:gi|truoc|nhung)|intro|co may)\b|\bai intro\b")
_AI_IN_CAPITALS = re.compile(r"(?:^|[,.;!?]\s*|\b(?:thì|còn|môn|thi|con|mon)\s+)AI\s+(?:học|hoc|cần|can|mấy|may|bao|là|la|có|co|thì|thi)\b")
_PT = re.compile(r"\bpt(?=\s+(?:đạo|dao|vi|hàm|ham)\b)", re.IGNORECASE)
_GT = re.compile(r"(?<![&\w])(?<!và )(?<!va )gt(?=\s|[?.,!]|$)", re.IGNORECASE)


def expand_short_names(question: str, courses: Sequence[Any]) -> str:
    """Short names the shared alias table leaves out because they are ambiguous in general text."""
    names = {title_norm(c.course["course_name"]): c.course["course_name"] for c in courses}
    if any(title.startswith("giai tich") for title in names):
        question = _GT.sub("giải tích", question)
    question = _PT.sub("phương trình", question)
    ai = next((name for title, name in names.items() if title == "nhap mon tri tue nhan tao"), None)
    if ai and (_AI_COURSE.search(title_norm(question)) or _AI_IN_CAPITALS.search(question)):
        question = f"{question} (AI là môn {ai})"
    return question
