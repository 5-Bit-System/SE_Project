"""Shared accent-insensitive Vietnamese text normalization and identifier helpers."""

from __future__ import annotations

import re
import unicodedata

COURSE_CODE = re.compile(r"[a-z]{3}\d{4}[a-z]?")
GROUP_KEY = re.compile(r"\b(?:(?:nhom|khoi)(?:\s+kien\s+thuc)?|muc)\s+([ivx]+(?:\.[0-9]+)*)\b", re.IGNORECASE)

COURSE_FIELD_TERMS: dict[str, tuple[str, ...]] = {
    "credits": (
        "tin chi", "so tin", "bao nhieu tin", "may tin", "tong tin",
        "so tc", "bao nhieu tc", "may tc", "tong tc", "khoi luong tin chi",
        "hoc may tin", "hoc may tc", "hoc bao nhieu tin", "hoc bao nhieu tc",
    ),
    "prerequisites": (
        "tien quyet", "hoc truoc", "truoc mon", "dieu kien tien quyet",
        "yeu cau tien quyet", "mon tien quyet", "hoc phan tien quyet",
        "hoc mon gi truoc", "hoc gi truoc", "can hoc gi truoc",
        "can hoc mon gi truoc", "phai hoc mon gi truoc", "mon nao truoc",
        "hoc mon nao truoc", "can hoc truoc", "phai hoc truoc",
    ),
    "hours": (
        "so tiet", "so gio", "bao nhieu tiet", "bao nhieu gio",
        "may tiet", "may gio", "so gio hoc", "so tiet hoc",
        "hoc may tiet", "hoc may gio", "hoc bao nhieu tiet", "hoc bao nhieu gio",
    ),
    "name": (
        "ten mon", "ten hoc phan", "ten day du", "mang ten", "la mon gi",
        "ten cua ma", "ten cua mon", "ten cua hoc phan", "co ten gi",
    ),
    "content": (
        "noi dung", "chu de", "hoc gi", "hoc ve", "phan se hoc", "de cuong",
        "hoc nhung", "hoc nhu the nao", "hoc ra sao", "day nhu the nao",
        "day gi", "day nhung gi",
    ),
    "objectives": (
        "muc tieu", "muc dich", "chuan dau ra", "nang luc",
        "huong toi", "dao tao de", "dao tao nham", "muc dich dao tao",
    ),
    "suggested_assessment": ("danh gia", "thi", "kiem tra"),
}
CREDIT_TERMS = COURSE_FIELD_TERMS["credits"]

_REFUSED_OBJECTS = "|".join(
    re.escape(term)
    for term in sorted(
        {
            *(t for terms in COURSE_FIELD_TERMS.values() for t in terms),
            "so tin chi",
            "dieu kien tien quyet",
            "goi y danh gia",
            "giang day",
            "day hoc",
            "giang vien",
            "giao vien",
        },
        key=lambda item: (-len(item), item),
    )
)
_REFUSED_CLAUSE = re.compile(
    r"^(?:(?:minh|toi|ban) )?(?:khong (?:can|hoi|lay|trich|yeu cau|nho|nhac|coi)|dung (?:trich|ke|nhac|coi)) "
    r"(?:(?:ve|phan|noi dung|la) )?(?:" + _REFUSED_OBJECTS + r")\b"
)


def tokens(value: str) -> tuple[str, ...]:
    normalized = unicodedata.normalize("NFD", value.casefold()).replace("đ", "d")
    normalized = "".join(c for c in normalized if unicodedata.category(c) != "Mn")
    return tuple(re.findall(r"[a-z0-9]+", normalized))


_tokens = tokens


def requested_text(question: str) -> str:
    """Normalize Vietnamese clauses while dropping explicitly refused field clauses."""
    text = unicodedata.normalize("NFC", question)
    text = re.sub(r"\bthì\b", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\b((?:học|hoc)\s+)nhung\b", r"\1những", text, flags=re.IGNORECASE)
    parts = re.split(
        r"[,;:.!?]|\b(?:nhưng|nhung)\b|\b(?:và|va)\s+(?=không|khong|đừng|dung)",
        text,
        flags=re.IGNORECASE,
    )
    active = []
    for part in parts:
        cleaned = _REFUSED_CLAUSE.sub("", " ".join(tokens(part)), count=1).strip()
        if cleaned:
            active.append(cleaned)
    return " ".join(active)


def extract_course_codes(question: str) -> set[str]:
    return {t.upper() for t in tokens(question) if COURSE_CODE.fullmatch(t)}


def extract_group_keys(question: str) -> set[str]:
    normalized = unicodedata.normalize("NFD", question.casefold()).replace("đ", "d")
    normalized = "".join(c for c in normalized if unicodedata.category(c) != "Mn")
    return {match.group(1).upper() for match in GROUP_KEY.finditer(normalized)}
