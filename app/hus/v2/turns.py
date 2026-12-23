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
_THE_OTHER = re.compile(r"\bmon (?:kia|con lai)\b")


def _codes(turn: dict[str, Any]) -> list[str]:
    return list(turn.get("codes") or [])


def referred_courses(question: str, turns: list[dict[str, Any]]) -> list[str]:
    """Course codes that "trong đó", "mấy môn đó", "còn lại" or "môn kia" points to; empty when nothing is pointed at."""
    text = title_norm(question)
    listed = [codes for t in turns if (codes := _codes(t))]
    if not listed:
        return []
    if (_REST.search(text) or _THE_OTHER.search(text)) and not _WITHOUT.search(text):
        for earlier in reversed(listed[:-1]):
            if set(listed[-1]) < set(earlier):
                return [c for c in earlier if c not in listed[-1]]
        if _THE_OTHER.search(text) and len(listed[-1]) == 1:
            return next((codes for codes in reversed(listed[:-1]) if len(codes) == 1 and codes != listed[-1]), [])
    left_after = _WITHOUT.search(text) and _LEFT.search(text) and not re.search(r"\b(?:khoi|nganh|chuong trinh)\b", text)
    if left_after or _REST.search(text) or _THOSE.search(text):
        return next((codes for codes in reversed(listed[-3:]) if len(codes) > 1), [])
    return []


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
    kept = {"question": question, "flag": flag, "codes": list(dict.fromkeys(codes)), "fields": facts.get("fields")}
    return [*turns, kept][-KEPT_TURNS:]
