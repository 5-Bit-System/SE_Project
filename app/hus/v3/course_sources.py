"""What the faculty's own documents say about a course: full syllabi, else a short official description.

course_sources.json copies the text of the documents word for word. Credits and prerequisites are left out on purpose:
those come from the 2023 decisions (F2), and the syllabi are older or were written for another programme.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.hus.f2_lookup import title_norm
from app.schemas.hus import HUSCitation

SOURCES_PATH = Path(__file__).with_name("course_sources.json")
FIELDS = {"summary": "Tóm tắt", "objectives": "Mục tiêu", "assessment": "Cách tính điểm, kiểm tra đánh giá",
          "content": "Nội dung chi tiết", "textbooks": "Giáo trình, tài liệu", "outcomes": "Chuẩn đầu ra"}
_HEADINGS = tuple(re.compile(p, re.IGNORECASE) for p in (
    r"^(?:chương|chapter)\s+[\dIVX]+\b[\s.:–-]*(.*)$", r"^(?:bài|nội dung)\s+\d+\b[\s.:–-]*(.*)$",
    r"^phần\s+[\dIVX]+\b[\s.:–-]*(.*)$", r"^[IVX]+\.\s+(.+)$", r"^\d{1,2}[.)]\s+(.+)$"))
_MAX_CHAPTERS = 20
_HOURS = re.compile(r"\s*\([^()]*\b(?:tiết|giờ|tuần|LT|BT)\b[^()]*\)\s*\.?$", re.IGNORECASE)
_BRACKETED = re.compile(r"\[(\d+)\]")  # a numbered book list must not look like a citation
_SENTENCE_END = re.compile(r"\n|(?<=[a-zà-ỹđ)]\.) (?=[A-ZÀ-ỸĐ])")
_CUT = "(còn tiếp trong tài liệu)"


@dataclass(frozen=True)
class CourseSource:
    code: str
    name: str
    title: str
    year: int
    full: bool  # a whole syllabus, not only a description
    major: str
    url: str
    pages: tuple[int, int] | None
    source_name: str
    source_code: str | None  # the course's other code in the document
    fields: dict[str, str]

    @property
    def label(self) -> str:
        first, last = self.pages or (0, 0)
        where = "" if not self.pages else f", trang {first}" if first == last else f", trang {first}-{last}"
        return f"{self.title} — {self.source_name}{where}"

    @property
    def remark(self) -> str:
        """What a reader has to know before trusting the document for this course."""
        notes = []
        if self.source_code:
            notes.append(f"tài liệu ghi môn này là {self.source_name}, mã {self.source_code}")
        if self.year < 2015:
            notes.append(f"tài liệu từ năm {self.year}, nội dung hiện nay có thể đã thay đổi")
        return "; ".join(notes)

    def citation(self, number: int) -> HUSCitation:
        url = self.url + (f"#page={self.pages[0]}" if self.pages else "")
        return HUSCitation(
            citation_id=str(number), dataset="f3", label=self.label, display_label=self.label, source_url=url, open_url=url,
            quote=next(iter(self.fields.values()))[:500], locator={"pages": list(self.pages or ())},
            review_status="official_document", content_origin="official_document", evidence_kind="web",
            availability="available", metadata={"course_code": self.code, "year": self.year, "source_code": self.source_code})

    def chapters(self) -> list[str]:
        """Titles of the chapters, or of the highest numbered level when the syllabus has no chapters."""
        lines = self.fields.get("content", "").split("\n")
        for heading in _HEADINGS:
            titles = [m[1] or following for line, following in zip(lines, [*lines[1:], ""], strict=True)
                      if (m := heading.match(line))]
            clean = [_HOURS.sub("", _HOURS.sub("", t)).strip(" .:;") for t in titles]
            clean = [t for t in clean if 2 < len(t) <= 160]
            if 2 <= len(clean) <= _MAX_CHAPTERS:
                return clean
        return []

    def text(self, limit: int) -> tuple[str, bool]:
        """The passages for the model, at most about `limit` characters, and whether nothing was cut."""
        parts, size, whole = [], 0, True
        for name, heading in FIELDS.items():
            passage = _BRACKETED.sub(r"(\1)", self.fields.get(name, ""))
            if not passage:
                continue
            room = limit - size
            if len(passage) > room:
                whole = False
                if name == "content" and (titles := self.chapters()):
                    passage = "\n".join(f"- {t}" for t in titles)
                if len(passage) > room:
                    if room < 300:
                        continue
                    passage = passage[:room].rsplit("\n", 1)[0] + f"\n{_CUT}"
            parts.append(f"{heading}:\n{passage}")
            size += len(passage)
        return "\n\n".join(parts), whole


@lru_cache(maxsize=1)
def _by_code() -> dict[str, list[CourseSource]]:
    stored: dict[str, Any] = json.loads(SOURCES_PATH.read_text(encoding="utf-8"))
    found: dict[str, list[CourseSource]] = {}
    for record in stored["records"]:
        document = stored["documents"][record["document"]]
        fields = {name: record[name] for name in FIELDS if record.get(name)}
        found.setdefault(record["code"], []).append(CourseSource(
            code=record["code"], name=record["name"], title=document["title"], year=document["year"],
            full=document["kind"] == "full", major=document["major"], url=record["url"],
            pages=tuple(record["pages"]) if record.get("pages") else None, source_name=record["source_name"],
            source_code=record.get("source_code"), fields=fields))
    return found


def source_for(code: str, major: str) -> CourseSource | None:
    """The best document: a syllabus, under this very code, of the student's programme, the newest."""
    return max(_by_code().get(code, []), default=None,
               key=lambda s: (s.full, s.source_code is None, s.major == major, s.year))


def mentions(topic: str, codes: list[str], major: str, limit: int = 6) -> list[tuple[CourseSource, str]]:
    """Courses whose document names the topic, those that name it most first, each with a line that does."""
    wanted = title_norm(topic)
    if len(wanted) < 5:
        return []
    found = []
    for code in codes:
        source = source_for(code, major)
        if not source:
            continue
        lines = [line for name in ("content", "summary") for line in _SENTENCE_END.split(source.fields.get(name, ""))]
        hits = [line for line in lines if f" {wanted} " in f" {title_norm(line)} "]
        if hits:
            found.append((len(hits), source, min(hits, key=len)[:200]))
    found.sort(key=lambda item: -item[0])
    return [(source, line) for _, source, line in found[:limit]]
