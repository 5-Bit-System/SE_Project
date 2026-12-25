"""Neutral data types shared by the evaluation modules. Must not import ``app``."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent / "data"

# Short name -> program_id used by the product.
PROGRAMS: dict[str, str] = {
    "khdl": "khdl_7460108_2022",
    "khmtt": "khmtt_7480113qtd_2022",
    "toan_hoc": "toan_hoc_7460101_2022",
    "toan_tin": "toan_tin_7460117_2022",
}


@dataclass(frozen=True)
class CourseRow:
    code: str
    name: str
    credits: int
    # required | elective | graduation | excluded (not counted in the programme total)
    kind: str
    # Outer tuple = AND, inner tuple = OR. None = the source does not settle it.
    prerequisites: tuple[tuple[str, ...], ...] | None = ()
    group_ids: tuple[str, ...] = ()
    page: int | None = None

    @property
    def counted(self) -> bool:
        return self.kind != "excluded"


@dataclass(frozen=True)
class Group:
    """An elective group. ``track_id`` is set when it only applies to that track."""

    id: str
    name: str
    required_credits: int
    track_id: str | None = None


@dataclass(frozen=True)
class GradPath:
    id: str
    course_codes: tuple[str, ...]
    # Empty = every track.
    track_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class Curriculum:
    program_id: str
    total_credits: int
    courses: tuple[CourseRow, ...]
    groups: tuple[Group, ...]
    paths: tuple[GradPath, ...]
    graduation_credits: int = 7
    standard_terms: int = 8

    @cached_property
    def by_code(self) -> dict[str, CourseRow]:
        return {c.code: c for c in self.courses}

    @property
    def track_ids(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(g.track_id for g in self.groups if g.track_id))

    def selections(self) -> list[tuple[str | None, str]]:
        """Every compatible (track_id, path_id) pair."""
        return [
            (track, path.id)
            for track in (self.track_ids or (None,))
            for path in self.paths
            if not path.track_ids or track in path.track_ids
        ]


@dataclass(frozen=True)
class StudentCase:
    """One evaluated request. ``tags`` label strata, e.g. ``year_2`` or ``final_term``."""

    case_id: str
    program_id: str
    track_id: str | None
    path_id: str | None
    passed: frozenset[str] = frozenset()
    in_progress: frozenset[str] = frozenset()
    failed: frozenset[str] = frozenset()
    improvement: frozenset[str] = frozenset()
    pinned: frozenset[str] = frozenset()
    excluded: frozenset[str] = frozenset()
    target_credits: int = 18
    credit_tolerance: int = 2
    max_courses: int = 10
    goal: str = ""
    remaining_terms: int | None = None
    is_final_term: bool = False
    tags: tuple[str, ...] = ()
    # A plan known to be valid for this case, found without the recommender.
    witness: tuple[str, ...] | None = None


@dataclass(frozen=True)
class PlanCourse:
    code: str
    name: str
    credits: int
    studied_with: tuple[str, ...] = ()


@dataclass(frozen=True)
class Plan:
    """One returned variant, copied out of the product response."""

    variant: str
    courses: tuple[PlanCourse, ...]
    stated_total: int
    warnings: tuple[str, ...] = ()
    # Everything else needed by honesty checks (reasons, flags, headline, ...).
    texts: Mapping[str, Any] = field(default_factory=dict)

    @property
    def codes(self) -> tuple[str, ...]:
        return tuple(c.code for c in self.courses)


@dataclass(frozen=True)
class Violation:
    """``criterion`` is the section of the criteria document, e.g. ``3.2``."""

    criterion: str
    rule: str
    detail: str
    course: str | None = None


def curriculum_from_dict(raw: Mapping[str, Any]) -> Curriculum:
    return Curriculum(
        program_id=raw["program_id"],
        total_credits=raw["total_credits"],
        graduation_credits=raw.get("graduation_credits", 7),
        courses=tuple(
            CourseRow(
                code=c["code"],
                name=c["name"],
                credits=c["credits"],
                kind=c["kind"],
                prerequisites=(
                    None
                    if c.get("prerequisites", []) is None
                    else tuple(tuple(clause) for clause in c.get("prerequisites", []))
                ),
                group_ids=tuple(c.get("group_ids", [])),
                page=c.get("page"),
            )
            for c in raw["courses"]
        ),
        groups=tuple(
            Group(g["id"], g["name"], g["required_credits"], g.get("track_id"))
            for g in raw["groups"]
        ),
        paths=tuple(
            GradPath(p["id"], tuple(p["course_codes"]), tuple(p.get("track_ids", [])))
            for p in raw["paths"]
        ),
    )


def load_answer_key(short_name: str) -> Curriculum:
    """Load the curriculum transcribed by hand from the official PDF."""
    path = DATA_DIR / f"answer_key_{short_name}.json"
    return curriculum_from_dict(json.loads(path.read_text(encoding="utf-8")))
