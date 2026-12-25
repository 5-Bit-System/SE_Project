"""What earlier turns were about, kept as data, so "mấy môn đó" and "môn còn lại" need no guess by a model."""

from __future__ import annotations

import re
from typing import Any

from app.hus.f2_lookup import title_norm

KEPT_TURNS = 4
_NUMBER = r"(?:\d+|hai|ba|bon|nam|may|cac|nhung|ca)"
_REST = re.compile(r"\b(?:mon|cai|mon hoc) con lai\b|^(?:the |vay )?con lai\b|\bcon lai (?:mon|cai|nhung|thi|can)\b")
_WITHOUT = re.compile(r"\b(?:bo|tru|loai|ngoai)\b")
_LEFT = re.compile(r"\bcon (?:lai|gi|mon|nhung|may)\b")
_THOSE = re.compile(
    rf"\b(?:trong|o) (?:do|so do|day|so nay)\b|\b{_NUMBER} (?:{_NUMBER} )?(?:mon|cai|hoc phan|dua)(?: \w+)? (?:do|nay|kia|tren|vua)\b"
    r"|\bchung(?: no)?\b|^(?:the |vay )*(?:tong )?cong (?:lai|het)\b|^(?:the |vay )*(?:cai|mon) nao(?: thi)? (?:la )?(?:bat buoc|tu chon)$"
    rf"|^(?:cho|lay|xin|chi)(?: \w+){{0,3}}? {_NUMBER} (?:mon|cai)(?: \w+){{0,2}}$|^(?:the |vay )*thuoc (?:nhom|khoi) nao$|^(?:the |vay )*cai nao\b")
# "trừ X ra", "bỏ X đi": taken off the list just shown, unless the sentence names a list of its own.
_TAKE_OFF = re.compile(r"^(?:(?:the|vay|roi|con|neu) )*(?:tru|bo|loai) (?!.*\b(?:nganh|khoi|chuong trinh|mon nao)\b)")
_TWO = re.compile(r"\b(?:hai|2) (?:mon|cai|hoc phan)(?: hoc)? (?:do|nay|kia|tren|vua)\b")
_FIRST = re.compile(r"\b(?:mon|cai)(?: \w+){0,2} (?:dau tien|dau|thu nhat)(?: trong \w+)? (?:do|nay|kia)\b|\b(?:mon|cai)(?: \w+){0,2} dau tien trong (?:list|danh sach|so)\b")
_NTH = re.compile(r"\b(?:mon|cai) (?:thu|so) (\d|hai|ba|tu|nam)\b")
_LAST = re.compile(r"\b(?:mon|cai)(?: \w+){0,2} cuoi(?: cung)?(?: trong \w+)? (?:do|nay|kia)\b")
_THE_OTHER = re.compile(r"\bmon (?:kia|con lai)\b")


def _codes(turn: dict[str, Any]) -> list[str]:
    return list(turn.get("codes") or [])


def last_pair(turns: list[dict[str, Any]]) -> list[str]:
    """The two courses the conversation compares: named together, or one after the other."""
    single: list[str] = []
    for turn in reversed(turns[-3:]):
        asked = list((turn.get("flag") or {}).get("course_codes") or [])
        for codes in (asked, _codes(turn)):
            if len(codes) == 2 and set(single) <= set(codes):
                return codes
        focus = asked if len(asked) == 1 else _codes(turn)
        if len(focus) == 1 and focus[0] not in single:
            single.insert(0, focus[0])
        if len(single) == 2:
            return single
    return []


def _position(text: str) -> int | None:
    if _FIRST.search(text):
        return 0
    if _LAST.search(text):
        return -1
    if match := _NTH.search(text):
        return {"hai": 2, "ba": 3, "tu": 4, "nam": 5}.get(match[1]) or int(match[1])
    return None


def referred_courses(question: str, turns: list[dict[str, Any]]) -> list[str]:
    """Course codes that "trong đó", "mấy môn đó", "còn lại" or "môn kia" points to; empty when nothing is pointed at."""
    text = title_norm(question)
    listed = [codes for t in turns if (codes := _codes(t))]
    if not listed:
        return []
    # "môn kia" after two courses in one reply could be either of them.
    other = _THE_OTHER.search(text) and (len(listed[-1]) == 1 or "con lai" in text)
    if (_REST.search(text) or other) and not _WITHOUT.search(text):
        for earlier in reversed(listed[:-1]):
            if set(listed[-1]) < set(earlier):
                return [c for c in earlier if c not in listed[-1]]
        if _THE_OTHER.search(text) and len(listed[-1]) == 1:
            return next((codes for codes in reversed(listed[:-1]) if len(codes) == 1 and codes != listed[-1]), [])
    if (nth := _position(text)) is not None and "chuoi" not in text and len(listed[-1]) > max(nth, 1 if nth >= 0 else 0):
        return [listed[-1][nth]]
    if _TWO.search(text) and len(listed[-1]) != 2 and (two := last_pair(turns)):
        return two
    if _TAKE_OFF.search(text) and len(listed[-1]) > 1:
        return listed[-1]
    left_after = _WITHOUT.search(text) and _LEFT.search(text) and not re.search(r"\b(?:khoi|nganh|chuong trinh)\b", text)
    if left_after or _REST.search(text) or _THOSE.search(text):
        return next((codes for codes in reversed(listed[-3:]) if len(codes) > 1), [])
    return []


def points_at_list(question: str) -> bool:
    return bool(_THOSE.search(title_norm(question)))


def add_turn(turns: list[dict[str, Any]], flag: dict[str, Any], facts: dict[str, Any], question: str) -> list[dict[str, Any]]:
    """`codes` are the courses the reply showed, or the ones asked about when it only talked about them."""
    codes: list[str] = []
    for part in facts.get("parts") or [facts]:
        found = part.get("value") if part.get("field") == "dependents" else part.get("course_codes")
        codes += found or ([part["course_code"]] if part.get("course_code") else [])
    asked = [c for part in (flag, flag.get("second") or {}) for c in part.get("course_codes") or []]
    if facts.get("kind") in {"eligibility", "path"} and facts.get("targets"):
        codes = facts["targets"]
    elif flag.get("intent") != "table_question" and len(asked) > len(set(codes)):
        codes = asked
    if facts.get("focus") is not None:
        codes = facts["focus"]
    kept = {"question": question, "flag": flag, "codes": list(dict.fromkeys(codes)), "fields": facts.get("fields"),
            "groups": list(facts.get("group_keys") or [facts.get("group_key") or flag.get("group_key")]),
            "listed": list(facts.get("course_codes") or [])}
    return [*turns, kept][-KEPT_TURNS:]
