import ast
from collections import Counter
from math import ceil, floor
from pathlib import Path

import pytest

from tools.rec_eval import cases
from tools.rec_eval.adapter import curriculum_from_catalog, load_catalogs
from tools.rec_eval.contract import PROGRAMS, CourseRow, Curriculum, GradPath, Group, StudentCase


@pytest.fixture(scope="module")
def catalogs() -> dict[str, Curriculum]:
    return {pid: curriculum_from_catalog(catalog) for pid, catalog in load_catalogs().items()}


@pytest.fixture
def small() -> Curriculum:
    required = tuple(
        CourseRow(f"R{i}", f"Required {i}", 3, "required") for i in range(24)
    )
    chain = (
        CourseRow("A", "A", 3, "required", (("R0", "R1"), ("R2",))),
        CourseRow("B", "B", 3, "required", (("A",),)),
        CourseRow("C", "C", 3, "required", (("B",),)),
    )
    options = (
        CourseRow("E2a", "E2a", 2, "elective", (), ("odd",)),
        CourseRow("E2b", "E2b", 2, "elective", (), ("odd",)),
        CourseRow("E3", "E3", 3, "elective", (), ("odd",)),
        CourseRow("X", "X", 3, "elective", (), ("x",)),
        CourseRow("Y", "Y", 3, "elective", (), ("y",)),
        CourseRow("UNKNOWN", "Unknown", 3, "elective", None, ("x",)),
        CourseRow("FREE", "Excluded", 1, "excluded"),
        CourseRow("THESIS", "Thesis", 7, "graduation", (("C",),)),
        CourseRow("PROJECT", "Project", 7, "graduation", (("C",),)),
    )
    return Curriculum(
        "small", 120, required + chain + options,
        (Group("odd", "Odd credits", 5), Group("x", "X", 3, "x"), Group("y", "Y", 3, "y")),
        (GradPath("thesis", ("THESIS",)), GradPath("project", ("PROJECT",), ("x",))),
    )


def _frame(curriculum: Curriculum) -> tuple[int, int]:
    average = curriculum.total_credits / 8
    return ceil(average * 2 / 3), floor(average * 3 / 2)


def _check_courses(
    curriculum: Curriculum,
    case: StudentCase,
    requested: set[str] | frozenset[str],
    passed: set[str] | frozenset[str],
    in_progress: frozenset[str] = frozenset(),
) -> None:
    selected_path = next(p for p in curriculum.paths if p.id == case.path_id)
    active = {
        g.id: g.required_credits for g in curriculum.groups if g.track_id in (None, case.track_id)
    }
    for code in requested:
        row = curriculum.by_code[code]
        assert row.counted
        assert row.prerequisites is not None
        assert all(set(choices) & passed for choices in row.prerequisites)
        if row.kind == "graduation":
            assert code in selected_path.course_codes
        if row.kind == "elective" and code not in passed:
            memberships = active.keys() & set(row.group_ids)
            others = (requested | passed | in_progress) - {code}
            assert any(
                sum(curriculum.by_code[c].credits for c in others
                    if group in curriculum.by_code[c].group_ids) < active[group]
                for group in memberships
            )


def _check_witness(curriculum: Curriculum, case: StudentCase) -> None:
    if case.witness is None:
        return
    codes = set(case.witness)
    assert len(codes) == len(case.witness) <= case.max_courses
    assert case.pinned <= codes
    assert not codes & (case.excluded | case.in_progress)
    assert codes & case.passed <= case.improvement
    _check_courses(curriculum, case, codes, case.passed, case.in_progress)
    credits = sum(curriculum.by_code[c].credits for c in codes)
    assert abs(credits - case.target_credits) <= case.credit_tolerance
    if not case.is_final_term:
        low, high = _frame(curriculum)
        regulated = sum(curriculum.by_code[c].credits for c in codes - case.improvement)
        assert low <= regulated <= high


def test_independent_imports() -> None:
    tree = ast.parse(Path(cases.__file__).read_text(encoding="utf-8"))
    forbidden = {"app", "evaluate_recommendations", "adapter", "quality", "checker"}
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            imports = {part for alias in node.names for part in alias.name.split(".")}
            if isinstance(node, ast.ImportFrom):
                imports.update((node.module or "").split("."))
            assert imports.isdisjoint(forbidden)


def test_determinism_and_strata(small: Curriculum) -> None:
    curricula = {small.program_id: small}
    generated = cases.generate_cases(curricula, 4, 13)
    assert generated == cases.generate_cases(curricula, 4, 13)
    assert generated != cases.generate_cases(curricula, 4, 14)
    assert len({case.case_id for case in generated}) == len(generated)
    assert Counter((c.program_id, c.track_id, c.path_id, c.tags[1]) for c in generated) == {
        (small.program_id, track, path, f"year_{year}"): 4
        for track, path in small.selections() for year in range(1, 5)
    }


def test_catalog_histories_and_witnesses(
    catalogs: dict[str, Curriculum], monkeypatch: pytest.MonkeyPatch
) -> None:
    walk = cases._history
    histories = []

    def record(curriculum, selection, past_terms, rng):
        terms = list(walk(curriculum, selection, past_terms, rng))
        histories.append((past_terms, terms))
        yield from terms

    monkeypatch.setattr(cases, "_history", record)
    generated = cases.generate_cases(catalogs, 20, 42)
    assert sum(c.witness is not None for c in generated) / len(generated) >= 0.9
    assert {c.target_credits for c in generated} == set(range(14, 23))
    for field in ("failed", "in_progress", "pinned", "excluded", "improvement"):
        assert any(getattr(c, field) for c in generated)
        assert any(not getattr(c, field) for c in generated)
    assert len({c.remaining_terms for c in generated}) > 1
    assert len({c.credit_tolerance for c in generated}) > 1

    retakes = 0
    for case, (past_terms, history) in zip(generated, histories, strict=True):
        curriculum = catalogs[case.program_id]
        low, high = _frame(curriculum)
        passed: set[str] = set()
        failed: set[str] = set()
        assert f"year_{past_terms // 2 + 1}" in case.tags
        for term, (success, failure) in enumerate(history):
            attempted = success | failure
            assert not (success & failure or passed & attempted)
            _check_courses(curriculum, case, attempted, passed)
            assert low <= sum(curriculum.by_code[c].credits for c in attempted) <= high
            if any(curriculum.by_code[c].kind == "graduation" for c in attempted):
                assert term >= 6
            retakes += len(failed & success)
            failed = (failed | failure) - success
            passed.update(success)
        assert passed == case.passed
        assert failed == case.failed
        assert case.improvement <= passed
        assert not case.pinned & (case.in_progress | case.excluded)
        _check_courses(curriculum, case, case.in_progress, passed)
        _check_courses(curriculum, case, case.pinned, passed)
        _check_witness(curriculum, case)
    assert retakes > 0


def test_boundary_cases(small: Curriculum, catalogs: dict[str, Curriculum]) -> None:
    for curriculum in (small, *catalogs.values()):
        generated = cases.boundary_cases({curriculum.program_id: curriculum})
        edges = {c.tags[1]: c for c in generated}
        assert len(edges) == len(generated) == 15
        assert len({c.case_id for c in generated}) == len(generated)
        low, high = _frame(curriculum)
        assert edges["regulatory_min"].target_credits == low
        assert edges["regulatory_max"].target_credits == high
        assert edges["above_regulatory_max"].target_credits == high + 1
        assert edges["target_30"].witness is None
        assert edges["target_3"].witness is None
        assert not edges["everything_done"].witness
        assert len(edges["one_obligation_left"].witness or ()) == 1
        assert edges["final_few_credits"].is_final_term
        assert edges["final_few_credits"].target_credits < low
        assert edges["graduation_path_left"].witness
        assert len(edges["odd_quota_5"].witness or ()) == 2
        assert edges["pinned_and_excluded"].pinned == edges["pinned_and_excluded"].excluded
        assert edges["pinned_and_excluded"].witness is None
        assert edges["pinned_not_takeable"].witness is None
        assert len(edges["many_failed"].failed) >= 3
        unlock = edges["in_progress_unlock"]
        assert any(
            row.prerequisites
            and all((unlock.in_progress | unlock.passed).intersection(or_set)
                    for or_set in row.prerequisites)
            and any(not unlock.passed.intersection(or_set) for or_set in row.prerequisites)
            for row in curriculum.courses if row.code not in unlock.passed
        )
        for case in edges.values():
            assert "boundary" in case.tags
            _check_witness(curriculum, case)
        assert edges["long_prerequisite_chain"].remaining_terms >= 3
        if curriculum == small:
            assert edges["long_prerequisite_chain"].remaining_terms == 5


def test_notes_schema_and_catalog_codes(catalogs: dict[str, Curriculum]) -> None:
    notes = cases.load_notes()
    assert len(notes) >= 60
    assert len({note["id"] for note in notes}) == len(notes)
    assert len({note["text"] for note in notes}) == len(notes)
    for note in notes:
        assert set(note) == {
            "id", "text", "max_credits", "max_courses", "exclude", "require",
            "expect_conflict_notice", "category", "programs",
        }
        for field in ("id", "text", "category"):
            assert isinstance(note[field], str) and note[field].strip()
        for field in ("max_credits", "max_courses"):
            assert note[field] is None or type(note[field]) is int and note[field] > 0
        assert type(note["expect_conflict_notice"]) is bool
        assert isinstance(note["programs"], list) and note["programs"]
        assert set(note["programs"]) <= PROGRAMS.keys()
        for field in ("exclude", "require"):
            assert isinstance(note[field], list)
            assert all(isinstance(code, str) for code in note[field])
            for short in note["programs"]:
                assert set(note[field]) <= catalogs[PROGRAMS[short]].by_code.keys()
        if set(note["require"]) & set(note["exclude"]):
            assert note["expect_conflict_notice"]
    assert {"cap_words", "cap_exclusive", "exclude", "require", "fact", "soft", "correction",
            "conflict", "english"} <= {note["category"] for note in notes}
