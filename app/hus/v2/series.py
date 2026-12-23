"""Numbered courses such as Giải tích 1, 2, 3: the name without its number does not pick one of them."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from app.hus.f2_lookup import title_norm

_NUMBERED = re.compile(r"(.+) (\d+|i{1,3}|iv|v)")
_NUMERAL = re.compile(r"\d+|i{1,3}|iv|v")
_NAME_TAIL = re.compile(r"\s+(?:\d+|[IVX]+)\s*$")
_OPEN_COURSE = re.compile(r"\(môn đang nói tới: ([A-Z]{3}\d{4}[A-Z]?)\)")


# Ends of the replies that ask which course is meant; see `join_reply_to_question`.
ASK_COURSE = "Bạn muốn hỏi học phần nào? Hãy cho tôi tên hoặc mã môn."
ASK_SERIES = {
    "how_to_study": "Bạn muốn mình gợi ý cách học môn nào?",
    "suggested_assessment": "Bạn muốn tự kiểm tra môn nào?",
    None: "Bạn muốn xem kỹ môn nào?",
}
_ASKED = (ASK_COURSE, *ASK_SERIES.values())
_ONLY_NUMBER = re.compile(r"(?:(?:mon|so|cai|hoc phan|thu)\s+)*(\d)(?:\s+(?:nhe|nha|a|di|ay|do))*")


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
    if len(history) < 2 or history[-2][0] != "user" or not any(ask in history[-1][1] for ask in _ASKED):
        return None
    earlier, asked = history[-2][1], title_norm(history[-1][1])
    titles = {title_norm(c.course["course_name"]): c.course["course_name"] for c in courses}
    plain = title_norm(question)
    if plain in titles:
        return f"{earlier} (ý là môn {titles[plain]})"
    if number := _ONLY_NUMBER.fullmatch(plain):
        chosen = [name for title, name in titles.items()
                  if title.endswith(f" {number[1]}") and f" {title} " in f" {asked} "]
        if len(chosen) == 1:
            return f"{earlier} (ý là môn {chosen[0]})"
    return None
