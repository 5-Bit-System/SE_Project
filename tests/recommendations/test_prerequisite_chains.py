from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import pytest

from app.models import Catalog, Course, Program
from tools.evaluate_recommendations import load_hus_catalogs

if TYPE_CHECKING:
    from app.models import PrerequisiteAlert

AnalyzeChains = Callable[..., list["PrerequisiteAlert"]]


@pytest.fixture
def analyze_chains() -> AnalyzeChains:
    from app.recommendation.prerequisite_chains import analyze_prerequisite_chains

    return analyze_prerequisite_chains


@pytest.fixture(scope="module")
def hus_catalogs() -> dict[str, Catalog]:
    return load_hus_catalogs()


def _course(code: str, prerequisites: list[list[str]] | None = None, **fields: Any) -> Course:
    defaults = {
        "name": f"Synthetic {code}",
        "credits": 3,
        "block": "field",
        "requirement_type": "elective",
        "source_status": "verified",
        "prerequisite_status": "verified",
    }
    return Course(code=code, prerequisites=prerequisites or [], **(defaults | fields))


def _catalog(*courses: Course, **fields: Any) -> Catalog:
    return Catalog(
        program=Program(
            program_id="demo",
            name="Synthetic program",
            total_credits=30,
            catalog_status="verified",
            source_file="synthetic",
            source_pages="1",
            **fields,
        ),
        courses=list(courses),
    )


def test_mathematics_mechanics_path_reports_unknown_root_for_both_courses(
    analyze_chains: AnalyzeChains, hus_catalogs: dict[str, Catalog],
) -> None:
    alerts = analyze_chains(hus_catalogs["toan_hoc_7460101_2022"], {"MAT2306"}, "V.2.3", "V.3.3")

    [alert] = [item for item in alerts if item.root_code == "MAT3423"]
    assert alert.model_dump() == {
        "severity": "blocked",
        "root_code": "MAT3423",
        "root_name": "Cơ học môi trường liên tục",
        "root_name_en": "Continuum Mechanics",
        "reason": "prerequisite_unknown",
        "chain": ["MAT3423", "MAT3407", "MAT3362"],
        "affected": [
            {
                "code": "MAT3362",
                "name": "Một số vấn đề chọn lọc trong Cơ học",
                "name_en": "Selected Topics in Mechanics",
                "requirement": "graduation",
            },
            {
                "code": "MAT3422",
                "name": "Lý thuyết bản và vỏ mỏng",
                "name_en": "Theory of Plates and Shells",
                "requirement": "graduation",
            },
        ],
        "alternative_path_ids": ["V.3.1"],
    }


def test_mathematics_thesis_path_clears_mechanics_warning(
    analyze_chains: AnalyzeChains, hus_catalogs: dict[str, Catalog],
) -> None:
    alerts = analyze_chains(hus_catalogs["toan_hoc_7460101_2022"], {"MAT2306"}, "V.2.3", "V.3.1")

    assert all(alert.root_code != "MAT3423" for alert in alerts)
    assert all(course.requirement == "required" for alert in alerts for course in alert.affected)


def test_other_language_fills_choice_group_and_english_is_an_extra_course(
    analyze_chains: AnalyzeChains, hus_catalogs: dict[str, Catalog],
) -> None:
    alerts = analyze_chains(hus_catalogs["khmtt_7480113qtd_2022"], {"FLF1307"})

    [alert] = [item for item in alerts if item.root_code == "FLF1107"]
    assert alert.model_dump() == {
        "severity": "extra_course",
        "root_code": "FLF1107",
        "root_name": "Tiếng Anh B1",
        "root_name_en": "English B1",
        "reason": "choice_group_full",
        "chain": ["FLF1107", "MAT1205E"],
        "affected": [{
            "code": "MAT1205E",
            "name": "Tiếng Anh chuyên ngành khoa học máy tính",
            "name_en": "English for Computer Science",
            "requirement": "required",
        }],
        "alternative_path_ids": [],
    }


def test_verified_pass_of_mat3423_overrides_unknown_prerequisites(
    analyze_chains: AnalyzeChains, hus_catalogs: dict[str, Catalog],
) -> None:
    alerts = analyze_chains(
        hus_catalogs["toan_hoc_7460101_2022"], {"MAT2306", "MAT3423"}, "V.2.3", "V.3.3",
    )

    assert all(alert.root_code != "MAT3423" for alert in alerts)
    assert all(course.requirement == "required" for alert in alerts for course in alert.affected)


@pytest.mark.parametrize("good_passed", [False, True], ids=["reachable", "already-passed"])
def test_or_clause_with_one_working_alternative_has_no_alert(
    analyze_chains: AnalyzeChains, good_passed: bool,
) -> None:
    catalog = _catalog(
        _course("REQ101", [["BAD101", "GOOD101"]], requirement_type="required"),
        _course("BAD101", prerequisite_status="unknown"),
        _course("GOOD101", [["BASE101"]]),
        _course("BASE101"),
    )

    assert analyze_chains(catalog, {"GOOD101"} if good_passed else set()) == []


@pytest.mark.parametrize("conflict_status", ["conflict", "source_conflict"])
def test_or_clause_reports_each_failing_root(analyze_chains: AnalyzeChains, conflict_status: str) -> None:
    catalog = _catalog(
        _course("REQ101", [["UNK101", "MID101"]], requirement_type="required"),
        _course("UNK101", prerequisite_status="unknown"),
        _course("MID101", [["CON101"]]),
        _course("CON101", prerequisite_status=conflict_status),
    )

    conflict, unknown = analyze_chains(catalog, set())
    assert (conflict.root_code, conflict.reason, conflict.chain) == (
        "CON101", "prerequisite_conflict", ["CON101", "MID101", "REQ101"],
    )
    assert (unknown.root_code, unknown.reason, unknown.chain) == (
        "UNK101", "prerequisite_unknown", ["UNK101", "REQ101"],
    )
    for alert in (conflict, unknown):
        assert alert.severity == "blocked"
        assert [course.code for course in alert.affected] == ["REQ101"]


def test_and_clause_reports_missing_code_despite_other_satisfied_clause(
    analyze_chains: AnalyzeChains,
) -> None:
    catalog = _catalog(
        _course("REQ101", [["UNK101", "OK101"], ["ABSENT101"]], requirement_type="required"),
        _course("UNK101", prerequisite_status="unknown"),
        _course("OK101"),
    )

    [alert] = analyze_chains(catalog, {"OK101"})
    assert (alert.root_code, alert.root_name, alert.reason, alert.chain) == (
        "ABSENT101", "ABSENT101", "prerequisite_not_in_catalog", ["ABSENT101", "REQ101"],
    )
    assert alert.severity == "blocked"


def test_self_cycle_blocks_downstream_requirement(analyze_chains: AnalyzeChains) -> None:
    catalog = _catalog(
        _course("REQ101", [["LOOP101"]], requirement_type="required"),
        _course("LOOP101", [["LOOP101"]]),
    )

    [alert] = analyze_chains(catalog, set())
    assert (alert.severity, alert.root_code, alert.reason, alert.chain) == (
        "blocked", "LOOP101", "dependency_cycle", ["LOOP101", "REQ101"],
    )
    assert [course.code for course in alert.affected] == ["REQ101"]


def test_cycle_with_reachable_or_exit_does_not_poison_a_later_target(analyze_chains: AnalyzeChains) -> None:
    catalog = _catalog(
        _course("REQ101", [["MID101"]], requirement_type="required"),
        _course("REQ102", [["MID102"]], requirement_type="required"),
        _course("MID101", [["MID102", "OPEN101"]]),
        _course("MID102", [["MID101"]]),
        _course("OPEN101"),
    )

    assert analyze_chains(catalog, set()) == []


@pytest.mark.parametrize(
    ("fields", "passed", "reason"),
    [
        ({"source_status": "draft_unverified"}, {"ROOT101"}, "course_source_unverified"),
        ({"prerequisite_status": "transcribed"}, set(), "prerequisite_unverified"),
    ],
)
def test_only_verified_source_counts_as_passed_and_only_verified_prerequisites_are_takeable(
    analyze_chains: AnalyzeChains, fields: dict[str, str], passed: set[str], reason: str,
) -> None:
    catalog = _catalog(
        _course("REQ101", [["ROOT101"]], requirement_type="required"),
        _course("ROOT101", **fields),
    )

    [alert] = analyze_chains(catalog, passed)
    assert (alert.root_code, alert.severity, alert.reason) == ("ROOT101", "blocked", reason)


def test_aggregates_targets_and_orders_alerts_and_shortest_chains(analyze_chains: AnalyzeChains) -> None:
    catalog = _catalog(
        _course("REQ105", [["ROOT101"]], requirement_type="required"),
        _course("REQ104", [["EXTRA101"]], requirement_type="required"),
        _course("REQ103", [["MID101"]], requirement_type="required"),
        _course("REQ102", [["ROOT101"]], requirement_type="required", counted_in_total=False),
        _course("REQ101", [["MID101"]], requirement_type="required"),
        _course("REQ106", [["ROOT101"]], requirement_type="required"),
        _course("MID101", [["ROOT101"]]),
        _course("ROOT101", prerequisite_status="unknown"),
        _course("OTHER101", requirement_type="required", prerequisite_status="conflict"),
        _course("EXTRA101", choice_group_ids=["group"]),
        _course("PASSED101", choice_group_ids=["group"]),
        choice_groups=[{"id": "group", "name": "Electives", "required_credits": 3}],
    )
    passed = {"PASSED101", "REQ106"}

    alerts = analyze_chains(catalog, passed)
    assert [(alert.severity, alert.root_code, alert.reason) for alert in alerts] == [
        ("blocked", "OTHER101", "prerequisite_conflict"),
        ("blocked", "ROOT101", "prerequisite_unknown"),
        ("extra_course", "EXTRA101", "choice_group_full"),
    ]
    assert alerts[0].chain == ["OTHER101"]
    assert alerts[1].chain == ["ROOT101", "REQ102"]
    assert [course.code for course in alerts[1].affected] == ["REQ101", "REQ102", "REQ103", "REQ105"]
    assert alerts[2].chain == ["EXTRA101", "REQ104"]
    assert analyze_chains(catalog.model_copy(update={"courses": catalog.courses[::-1]}), passed) == alerts


def test_full_choice_group_does_not_make_an_unknown_prerequisite_takeable_as_extra(
    analyze_chains: AnalyzeChains,
) -> None:
    catalog = _catalog(
        _course("REQ101", [["ROOT101"]], requirement_type="required"),
        _course("ROOT101", prerequisite_status="unknown", choice_group_ids=["group"]),
        _course("PASSED101", choice_group_ids=["group"]),
        choice_groups=[{"id": "group", "name": "Electives", "required_credits": 3}],
    )

    [alert] = analyze_chains(catalog, {"PASSED101"})
    assert (alert.root_code, alert.severity, alert.reason) == (
        "ROOT101", "blocked", "prerequisite_unknown",
    )


@pytest.mark.parametrize("required_credits", [5, 6], ids=["can-cover", "credit-shortfall"])
def test_graduation_alert_depends_on_remaining_path_credits(
    analyze_chains: AnalyzeChains, required_credits: int,
) -> None:
    catalog = _catalog(
        _course("GRAD101", credits=2, requirement_type="graduation"),
        _course("GRAD102", requirement_type="graduation"),
        _course("GRAD103", [["ROOT101"]], requirement_type="graduation"),
        _course("ROOT101", prerequisite_status="unknown"),
        graduation_selection={
            "mode": "exactly_one_path",
            "required_credits": required_credits,
            "paths": [{"id": "projects", "name": "Projects", "course_codes": [
                "GRAD101", "GRAD102", "GRAD103",
            ]}],
        },
    )

    alerts = analyze_chains(catalog, {"GRAD101"}, selected_graduation_path_id="projects")
    if required_credits == 5:
        assert alerts == []
    else:
        [alert] = alerts
        assert alert.chain == ["ROOT101", "GRAD103"]
        assert [(course.code, course.requirement) for course in alert.affected] == [
            ("GRAD103", "graduation"),
        ]


def test_prerequisite_in_other_track_blocks_in_scope_requirement(analyze_chains: AnalyzeChains) -> None:
    catalog = _catalog(
        _course("REQ101", [["OTHER101"]], requirement_type="required"),
        _course("OTHER101", choice_group_ids=["b_courses"]),
        _course("REQ102", requirement_type="required", choice_group_ids=["b_courses"],
                prerequisite_status="unknown"),
        choice_groups=[
            {"id": "a_courses", "name": "A courses", "required_credits": 3},
            {"id": "b_courses", "name": "B courses", "required_credits": 3},
        ],
        track_selection={
            "mode": "exactly_one_track",
            "tracks": [
                {"id": "a", "name": "A", "choice_group_ids": ["a_courses"]},
                {"id": "b", "name": "B", "choice_group_ids": ["b_courses"]},
            ],
        },
    )

    [alert] = analyze_chains(catalog, set(), selected_track_id="a")
    assert (alert.root_code, alert.severity, alert.reason, alert.chain) == (
        "OTHER101", "blocked", "track_or_path_mismatch", ["OTHER101", "REQ101"],
    )
    assert [course.code for course in alert.affected] == ["REQ101"]
