"""Short course introductions, written and checked in advance, that code shows without an AI call.

They were rewritten by AI from the packaged F3 text, which is AI-written too: they are easier to read, not more official.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from app.hus.text_utils import tokens

BRIEFS_PATH = Path(__file__).with_name("course_briefs.json")
MIN_WORDS, MAX_WORDS = 80, 200


class BriefTopic(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=2, max_length=80)
    text: str = Field(min_length=10, max_length=260)


class CourseBrief(BaseModel):
    """One course, or several codes that share the same content."""

    model_config = ConfigDict(extra="forbid")

    codes: list[str] = Field(min_length=1)
    name: str
    about: str = Field(min_length=20, max_length=400)
    topics: list[BriefTopic] = Field(min_length=3, max_length=4)
    tips: list[str] = Field(min_length=1, max_length=2)
    reviewed: bool = False  # true once a person of the team has read it

    @property
    def text(self) -> str:
        return " ".join([self.about, *(f"{t.title}. {t.text}" for t in self.topics), *self.tips])


@lru_cache(maxsize=1)
def _by_code() -> dict[str, CourseBrief]:
    if not BRIEFS_PATH.exists():
        return {}
    briefs = [CourseBrief.model_validate(b) for b in json.loads(BRIEFS_PATH.read_text(encoding="utf-8"))]
    return {code: brief for brief in briefs for code in brief.codes}


def brief_for(course_code: str) -> CourseBrief | None:
    return _by_code().get(course_code)


_STIFF = re.compile(
    r"phương án tham khảo|chủ đề khởi đầu|nội dung tham khảo|phân chương|không phải xác nhận|AI (?:soạn|biên soạn|đề xuất)|HUS\b"
    r"|đối chiếu|khái niệm thành phần|sinh viên sẽ được", re.IGNORECASE)
_SCHOOL_RULE = re.compile(
    r"tín chỉ|tiên quyết|giáo trình|đề thi|đề cương|chuẩn đầu ra|thang điểm|giảng viên|cuối kỳ|giữa kỳ|qua môn"
    r"|bắt buộc phải học|\b[A-Z]{3}\d{4}", re.IGNORECASE)
_MARKUP = re.compile(r"\*\*|__|^#|\[\d+\]|\n|^\s*[-•]", re.MULTILINE)
# A lower-case word that cannot be a Vietnamese syllable is a foreign term.
_SYLLABLE = re.compile(
    r"(?:ngh|ng|nh|gh|gi|kh|ph|th|tr|ch|qu|[bcdghklmnprstvx])?[aeiouy]{1,3}(?:ng|nh|ch|[cmnpt])?")
_KNOWN = frozenset({"web", "email", "internet", "robot", "video", "logic", "vector", "ma", "gen", "axit", "enzyme", "protein",
                    "ion", "laser", "entropy", "parabol", "hyperbol", "elip", "tensor", "tuple", "byte", "bit"})


def brief_problems(brief: CourseBrief, source: str) -> list[str]:
    """What must be fixed before a person reads the brief; `source` is the packaged F3 text of the course."""
    text = brief.text
    count = len(text.split())
    problems = [] if MIN_WORDS <= count <= MAX_WORDS else [f"{count} words, wanted {MIN_WORDS}-{MAX_WORDS}"]
    for label, pattern in (("stiff wording", _STIFF), ("school rule", _SCHOOL_RULE), ("markup", _MARKUP)):
        problems += [f"{label}: {m[0]!r}" for part in (brief.about, *(t.title for t in brief.topics),
                                                      *(t.text for t in brief.topics), *brief.tips)
                     for m in pattern.finditer(part)]
    for match in re.finditer(r"(?<![\w(/-])[a-z]{3,}(?![\w)/-])", text):
        word = match[0]
        explained = "(" in text[match.end():match.end() + 25] or "(" in text[max(0, match.start() - 25):match.start()]
        if word not in _KNOWN and not _SYLLABLE.fullmatch(word) and not explained:
            problems.append(f"foreign word without an explanation in brackets: {word!r}")
    known = set(tokens(source))
    for topic in brief.topics:
        words = [w for w in tokens(topic.title) if len(w) > 1]
        if words and sum(w in known for w in words) < 0.5 * len(words):
            problems.append(f"topic not in the source: {topic.title!r}")
    return problems
