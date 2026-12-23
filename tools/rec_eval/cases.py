"""Independent student histories, boundary cases, and hand-labelled notes."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, replace
from random import Random

from tools.rec_eval.contract import DATA_DIR, CourseRow, Curriculum, StudentCase


def _frame(curriculum: Curriculum) -> tuple[int, int]:
    return (curriculum.total_credits + 11) // 12, 3 * curriculum.total_credits // 16


@dataclass(frozen=True)
class _Selection:
    required: frozenset[str]
    graduation: frozenset[str]
    groups: dict[str, int]
    courses: dict[str, CourseRow]

    @classmethod
    def of(cls, curriculum: Curriculum, track: str | None, path: str) -> _Selection:
        groups = {
            g.id: g.required_credits
            for g in curriculum.groups
            if g.track_id is None or g.track_id == track
        }
        graduation = frozenset(next(p.course_codes for p in curriculum.paths if p.id == path))
        required = frozenset(c.code for c in curriculum.courses if c.kind == "required")
        courses = {
            c.code: c
            for c in sorted(curriculum.courses, key=lambda row: row.code)
            if c.code in required | graduation
            or (c.kind == "elective" and any(g in groups for g in c.group_ids))
        }
        return cls(required, graduation, groups, courses)

    def balances(self, passed: set[str] | frozenset[str]) -> dict[str, int]:
        left = self.groups.copy()
        for code in passed:
            row = self.courses[code]
            for group in row.group_ids:
                if row.kind == "elective" and group in left:
                    left[group] -= row.credits
        return left

    def takeable(
        self, passed: set[str] | frozenset[str], *, graduation: bool
    ) -> list[CourseRow]:
        left = self.balances(passed)
        return [
            row
            for code, row in self.courses.items()
            if code not in passed
            and (graduation or code not in self.graduation)
            and row.prerequisites is not None
            and all(passed.intersection(clause) for clause in row.prerequisites)
            and (row.kind != "elective" or any(left.get(g, 0) > 0 for g in row.group_ids))
        ]


def _permitted(rows: list[CourseRow], left: dict[str, int]) -> bool:
    # A group may go over its quota only by the indivisible credits of a useful course.
    credits = left.copy()
    for row in rows:
        for group in row.group_ids:
            if row.kind == "elective" and group in credits:
                credits[group] -= row.credits
    return all(
        row.kind != "elective"
        or any(g in credits and credits[g] + row.credits > 0 for g in row.group_ids)
        for row in rows
    )


def _sample(
    rng: Random,
    candidates: list[CourseRow],
    left: dict[str, int],
    bounds: tuple[int, int],
    limit: int,
    pins: frozenset[str] = frozenset(),
    exempt: frozenset[str] = frozenset(),
    regulated: tuple[int, int] | None = None,
    unlocks: Counter[str] | None = None,
) -> tuple[str, ...] | None:
    low, high = bounds
    fixed = [row for row in candidates if row.code in pins]
    if len(fixed) != len(pins) or len(fixed) > limit or not _permitted(fixed, left):
        return None
    available = [row for row in candidates if row.code not in pins]
    regulated_low, regulated_high = regulated if regulated is not None else (0, high)
    if sum(row.credits for row in candidates) < low or high < low:
        return None
    for _ in range(12):
        rng.shuffle(available)
        if unlocks is not None:
            available.sort(key=lambda row: rng.random() ** (1 + unlocks[row.code]), reverse=True)
        picked = fixed.copy()
        total = sum(row.credits for row in picked)
        counted = sum(row.credits for row in picked if row.code not in exempt)
        for row in available:
            if (total >= low and counted >= regulated_low) or len(picked) == limit:
                break
            extra = 0 if row.code in exempt else row.credits
            if (
                total + row.credits <= high
                and counted + extra <= regulated_high
                and _permitted([*picked, row], left)
            ):
                picked.append(row)
                total += row.credits
                counted += extra
        if low <= total <= high and regulated_low <= counted <= regulated_high:
            return tuple(sorted(row.code for row in picked))
    return None


def _late(selection: _Selection, passed: set[str] | frozenset[str], past_terms: int) -> bool:
    return past_terms >= 6 and 4 * len(selection.required & passed) >= 3 * len(selection.required)


def _history(
    curriculum: Curriculum, selection: _Selection, past_terms: int, rng: Random
) -> Iterator[tuple[set[str], set[str]]]:
    passed: set[str] = set()
    low, high = _frame(curriculum)
    for term in range(past_terms):
        candidates = selection.takeable(passed, graduation=_late(selection, passed, term))
        unlocks = Counter(
            code
            for row in selection.courses.values()
            if row.code not in passed and row.prerequisites is not None
            for clause in row.prerequisites
            if not passed.intersection(clause)
            for code in clause
        )
        quota = selection.balances(passed)
        proposals = []
        for draw in range(12):
            target = rng.randint(low, high)
            attempt = _sample(
                rng, candidates, quota, (max(low, target - 1), min(high, target + 1)),
                len(candidates), unlocks=unlocks if draw % 2 else None,
            )
            if attempt is not None:
                proposals.append(attempt)
        if not proposals:
            attempt = _sample(rng, candidates, quota, (low, high), len(candidates))
            if attempt is not None:
                proposals.append(attempt)
        if not proposals:
            break

        def next_load(attempt: tuple[str, ...]) -> int:
            # Keep routes through prerequisites open without prescribing a semester plan.
            updated = passed.union(attempt)
            available = selection.takeable(updated, graduation=_late(selection, updated, term + 1))
            return min(high + 4, sum(row.credits for row in available))

        attempt = max(proposals, key=next_load)
        failed = {code for code in attempt if rng.random() < 0.09}
        success = set(attempt) - failed
        passed.update(success)
        yield success, failed


def _with_witness(
    curriculum: Curriculum,
    selection: _Selection,
    case: StudentCase,
    rng: Random,
    *,
    graduation: bool,
) -> StudentCase:
    frame = None if case.is_final_term else _frame(curriculum)
    low = max(0, case.target_credits - case.credit_tolerance)
    high = case.target_credits + case.credit_tolerance
    candidates = selection.takeable(case.passed, graduation=graduation)
    candidates.extend(
        replace(selection.courses[code], kind="required")
        for code in sorted(case.improvement & selection.courses.keys())
    )
    witness = _sample(
        rng,
        [row for row in candidates if row.code not in case.excluded | case.in_progress],
        selection.balances(case.passed | case.in_progress),
        (low, high),
        case.max_courses,
        case.pinned,
        case.improvement,
        frame,
    )
    return replace(case, witness=witness)


def generate_cases(
    curricula: dict[str, Curriculum], per_stratum: int, seed: int
) -> list[StudentCase]:
    """Sample study histories and attach strict witnesses wherever the greedy search succeeds."""
    rng = Random(seed)
    cases = []
    for program_id, curriculum in sorted(curricula.items()):
        for index, (track, path) in enumerate(curriculum.selections(), 1):
            selection = _Selection.of(curriculum, track, path)
            for year in range(1, 5):
                for sample in range(per_stratum):
                    past_terms = 2 * (year - 1) + rng.randrange(2)
                    history = list(_history(curriculum, selection, past_terms, rng))
                    passed = frozenset().union(*(success for success, _ in history))
                    failed = frozenset().union(*(failure for _, failure in history)) - passed
                    graduation = _late(selection, passed, past_terms)
                    available = [r.code for r in selection.takeable(passed, graduation=graduation)]
                    rng.shuffle(available)
                    in_progress = frozenset(available[:1]) if rng.random() < 0.22 else frozenset()
                    left = selection.balances(passed | in_progress)
                    available = [
                        code for code in available if code not in in_progress
                        and _permitted([selection.courses[code]], left)
                    ]
                    pins = frozenset(available[:1]) if rng.random() < 0.25 else frozenset()
                    available = [code for code in available if code not in pins]
                    excluded = frozenset(available[:1]) if rng.random() < 0.22 else frozenset()
                    improvable = sorted(passed & selection.required)
                    improvement = frozenset(
                        rng.sample(improvable, 1) if improvable and rng.random() < 0.2 else ()
                    )
                    remaining = max(1, 8 - past_terms + rng.choice((-1, 0, 0, 1, 2)))
                    case = StudentCase(
                        f"{program_id}-s{index}-y{year}-{sample + 1}", curriculum.program_id,
                        track, path, passed, in_progress, failed, improvement, pins, excluded,
                        target_credits=rng.randint(14, 22),
                        credit_tolerance=rng.choice((1, 2, 2, 3)),
                        max_courses=rng.randint(7, 10),
                        remaining_terms=remaining,
                        tags=("generated", f"year_{year}", f"past_terms_{len(history)}"),
                    )
                    witness_rng = Random(f"{seed}/{case.case_id}")
                    cases.append(_with_witness(
                        curriculum, selection, case, witness_rng, graduation=graduation
                    ))
    return cases


def _snapshot(selection: _Selection, blocked: set[str]) -> frozenset[str]:
    """Construct a reachable transcript for a boundary, with specified courses left out."""
    passed: set[str] = set()
    while available := [
        row for row in selection.takeable(passed, graduation=True) if row.code not in blocked
    ]:
        left = selection.balances(passed)

        def priority(row: CourseRow) -> tuple[int, int, str]:
            if row.code in selection.required:
                return (0, 0, row.code)
            if row.code in selection.graduation:
                return (3, 0, row.code)
            deficit = max(left.get(g, 0) for g in row.group_ids) - row.credits
            return (1 + (deficit < 0), abs(deficit), row.code)

        passed.add(min(available, key=priority).code)
    return frozenset(passed)


def _groups_done(selection: _Selection, passed: frozenset[str]) -> bool:
    return all(credits <= 0 for credits in selection.balances(passed).values())


def _chain(
    selection: _Selection, full: frozenset[str]
) -> tuple[int, frozenset[str]] | None:
    obligations = selection.required | selection.graduation
    best = None
    for code in sorted(obligations & full):
        passed = _snapshot(selection, {code})
        if not _groups_done(selection, passed):
            continue
        remaining = obligations - passed
        simulated = passed
        length = 0
        while remaining - simulated:
            available = {
                row.code for row in selection.takeable(simulated, graduation=True)
                if row.code in remaining
            }
            if not available:
                break
            simulated |= available
            length += 1
        if remaining <= simulated and length >= 3 and (best is None or length > best[0]):
            best = (length, passed)
    return best


def boundary_cases(curricula: dict[str, Curriculum]) -> list[StudentCase]:
    """Exercise named edge conditions when the supplied programme can represent them."""
    cases: list[StudentCase] = []
    rng = Random(0)
    for program_id, curriculum in sorted(curricula.items()):
        selections = curriculum.selections()
        if not selections:
            continue
        # Prefer a reachable graduation route for the near-completion cases.
        profiles = [
            (track, path, _Selection.of(curriculum, track, path)) for track, path in selections
        ]
        track, path, selection = min(
            profiles,
            key=lambda profile: len(
                (profile[2].required | profile[2].graduation) - _snapshot(profile[2], set())
            ),
        )

        def add(name: str, *, graduation: bool = False, **changes: object) -> None:
            case = replace(
                StudentCase(
                    f"{program_id}-boundary-{name}", curriculum.program_id, track, path,
                    tags=("boundary", name),
                ),
                **changes,
            )
            cases.append(_with_witness(curriculum, selection, case, rng, graduation=graduation))

        low, high = _frame(curriculum)
        for name, target in (
            ("regulatory_min", low), ("regulatory_max", high),
            ("above_regulatory_max", high + 1), ("target_30", 30), ("target_3", 3),
        ):
            add(name, target_credits=target, credit_tolerance=0)

        initial = selection.takeable(set(), graduation=False)
        if initial:
            add("pinned_and_excluded", pinned=frozenset({initial[0].code}),
                excluded=frozenset({initial[0].code}))
        locked = next(
            (row for row in selection.courses.values()
             if row.code not in selection.graduation and row.prerequisites),
            None,
        )
        if locked is not None:
            add("pinned_not_takeable", pinned=frozenset({locked.code}))
        failed = _sample(rng, initial, selection.groups, (low, high), len(initial))
        if failed:
            add("many_failed", failed=frozenset(failed), remaining_terms=7)

        full = _snapshot(selection, set())
        obligations = selection.required | selection.graduation
        if obligations <= full and _groups_done(selection, full):
            add("everything_done", passed=full, target_credits=1, credit_tolerance=0,
                remaining_terms=1, is_final_term=True)
            for code in sorted(
                obligations,
                key=lambda code: (code in selection.graduation, selection.courses[code].credits,
                                  code),
            ):
                passed = _snapshot(selection, {code})
                if full - passed == {code}:
                    credits = selection.courses[code].credits
                    add("one_obligation_left", passed=passed, target_credits=credits,
                        credit_tolerance=0, remaining_terms=1, is_final_term=True, graduation=True)
                    if credits < low:
                        add("final_few_credits", passed=passed, target_credits=credits,
                            credit_tolerance=0, remaining_terms=1, is_final_term=True,
                            graduation=True)
                    break

        before_grad = _snapshot(selection, set(selection.graduation))
        if selection.graduation and selection.required <= before_grad and _groups_done(
            selection, before_grad
        ):
            target = sum(selection.courses[code].credits for code in selection.graduation)
            add("graduation_path_left", passed=before_grad, target_credits=target,
                credit_tolerance=0, remaining_terms=1, is_final_term=True, graduation=True)
        chain = _chain(selection, full)
        if chain:
            length, passed = chain
            add("long_prerequisite_chain", passed=passed, remaining_terms=length, graduation=True)

        for group, quota in selection.groups.items():
            if quota != 5:
                continue
            members = {
                row.code for row in selection.courses.values()
                if row.kind == "elective" and group in row.group_ids
            }
            passed = _snapshot(selection, members)
            eligible = selection.takeable(passed, graduation=False)
            twos = [row.code for row in eligible if row.code in members and row.credits == 2]
            threes = [row.code for row in eligible if row.code in members and row.credits == 3]
            if len(twos) >= 2 and threes:
                keep = set(twos[:2] + threes[:1])
                add("odd_quota_5", passed=passed, excluded=frozenset(
                    row.code for row in eligible if row.code not in keep
                ),
                    target_credits=5, credit_tolerance=0, remaining_terms=1, is_final_term=True)
                break

        for row in initial:
            before = {r.code for r in initial}
            after = {r.code for r in selection.takeable({row.code}, graduation=False)}
            if after - before:
                add("in_progress_unlock", in_progress=frozenset({row.code}))
                break
        else:
            for code in sorted(full - selection.graduation):
                passed = _snapshot(selection, {code} | selection.graduation)
                before = {r.code for r in selection.takeable(passed, graduation=False)}
                after = {r.code for r in selection.takeable(passed | {code}, graduation=False)}
                if code in before and after - before:
                    add("in_progress_unlock", passed=passed, in_progress=frozenset({code}))
                    break
    return cases


# "regression" and "holdout" were used to fix the note reader, so both only guard against
# regressions now. Every set was frozen in git before its first run.
NOTE_SETS = {
    "regression": "labelled_notes.json",
    "holdout": "labelled_notes_holdout.json",
    "holdout2": "labelled_notes_holdout2.json",
    "holdout3": "labelled_notes_holdout3.json",
}


def load_notes(name: str = "regression") -> list[dict]:
    """Read one set of labelled registration notes."""
    return json.loads((DATA_DIR / NOTE_SETS[name]).read_text(encoding="utf-8"))
