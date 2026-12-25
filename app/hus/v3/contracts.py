"""What the parts of the v3 pipeline hand to each other.

question -> agent.py: the model calls tools -> tools_*.py: code reads the data -> agent.py: the model writes
         -> reply.py: code checks the text against the tool results, inserts lists and labels
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any

from app.hus.citations import CitationResolver
from app.hus.f2_lookup import title_norm
from app.hus.rag_loader import HUSRAGData
from app.hus.text_utils import extract_course_codes
from app.hus.v2.mentions import named_courses
from app.hus.v2.program_table import ProgramTable
from app.schemas.hus import HUSCitation

COURSE_INFO, PROGRAM, PREREQUISITES = "thong_tin_mon", "tra_chuong_trinh", "kiem_tra_hoc_truoc"
PROGRAM_TEXT, COURSE_TEXT = "gioi_thieu_nganh", "noi_dung_mon"


@dataclass
class ToolResult:
    """What one tool call found. [n] in `text` and `block` counts this result's own citations from 1."""

    tool: str
    text: str  # what the model reads: plain facts, one per line
    block: str = ""  # Markdown that code shows unchanged where the model writes {{KQn}}
    must_show: bool = False  # the block belongs in the reply even when the model forgets it
    found: bool = True  # False: nothing in the data; `text` says so and what to do next
    dataset: str = "f2"  # f1, f2 or f3
    course_codes: list[str] = field(default_factory=list)  # the courses the result is about
    complete: bool = False  # the block answers the question by itself; words of the model only repeat it
    verdict: bool = False  # it says whether named courses may be taken, not only what a passed course opens
    substituted: bool = False  # a verdict code gave where the model only looked the course up
    table_block: str = ""  # of such a verdict: the block of the look-up it stands for
    # An overview only: blocks of which a student takes one (key -> title), and the credits of the programme.
    alternatives: list[dict[str, str]] = field(default_factory=list)
    total_credits: int | None = None
    whole: str = ""  # the programme whose complete course list this is
    # Course content (dataset f3) only.
    ai_note: str | None = None  # the label about AI-written parts; "" when there are none, None for the usual one
    official: bool = False  # whole syllabi: what they do not mention may be said
    graded: bool = False  # the syllabus gives the grading, so the reply may
    origin_note: str = ""  # said by code when the document belongs to another programme; "" when it does not
    # Topic search: courses found through another programme's document (code -> "đề cương ngành ... (year)").
    borrowed: dict[str, str] = field(default_factory=dict)
    citations: list[HUSCitation] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class Scope:
    """The programme a tool reads, and the student's own words."""

    data: HUSRAGData
    resolver: CitationResolver
    major: str
    version: str
    question: str
    allow_ai: bool = True  # the student agreed to see course text written by AI
    names: dict[str, list[str]] = field(default_factory=dict, repr=False)  # courses already found in parts of the question

    @cached_property
    def table(self) -> ProgramTable:
        return ProgramTable(self.data, self.major, self.version)

    def for_major(self, major: Any) -> Scope:
        """The same question in another programme; an unknown name keeps this one."""
        versions = {m: v for m, v in self.data.program_scopes().values()}
        if major == self.major or major not in versions:
            return self
        return Scope(self.data, self.resolver, major, versions[major], self.question, self.allow_ai)

    def courses(self, values: Any) -> tuple[list[str], list[str]]:
        """Codes of this programme for what the model wrote (codes or names), and what matched nothing."""
        codes: list[str] = []
        unknown: list[str] = []
        rows = list(self.table.courses.values())
        for value in [values] if isinstance(values, str) else values or []:
            value = str(value).strip()
            if not value:
                continue
            code = value.upper()
            if code in self.table.courses:
                found = [code]
            elif written := extract_course_codes(value):
                found = [c for c in written if c in self.table.courses]
            else:
                found = named_courses(value, rows)
            codes += found
            if not found:
                unknown.append(value)
        return list(dict.fromkeys(codes)), list(dict.fromkeys(unknown))

    def similar(self, name: str, count: int = 3) -> list[str]:
        """Codes of the courses whose names look most like `name`; may be empty."""
        titles = {title_norm(c.course["course_name"]): code for code, c in self.table.courses.items()}
        return [titles[t] for t in difflib.get_close_matches(title_norm(name), titles, n=count, cutoff=0.6)]
