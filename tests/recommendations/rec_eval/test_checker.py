import ast
from dataclasses import replace
from pathlib import Path
from random import Random

import pytest

from tools.rec_eval import checker
from tools.rec_eval.checker import (
    brute_force_plans,
    check_disclosures,
    check_plan,
    credit_frame,
    find_any_plan,
    least_credits_left,
    takeable,
    unmet_obligations,
)
from tools.rec_eval.contract import (
    PROGRAMS,
    CourseRow,
    Curriculum,
    GradPath,
    Group,
    Plan,
    PlanCourse,
    StudentCase,
)


def row(code: str, credits: int = 3, **fields) -> CourseRow:
    return CourseRow(code, code, credits, **({"kind": "required"} | fields))


def plan(curriculum: Curriculum, *codes: str, warnings: tuple[str, ...] = ()) -> Plan:
    rows = (curriculum.by_code[code] for code in codes)
    courses = tuple(PlanCourse(row.code, row.name, row.credits) for row in rows)
    return Plan("test", courses, sum(c.credits for c in courses), warnings)


@pytest.fixture
def curriculum() -> Curriculum:
    return Curriculum(
        "tiny", 64,
        (replace(row("A"), name="Đại số, tuyến tính"), row("B"), row("C", prerequisites=(("B",),)),
         row("D"), row("HEAVY", 10), row("X", 1, kind="excluded"),
         row("E1", kind="elective", group_ids=("blue",)),
         row("E2", kind="elective", group_ids=("red",)),
         row("E3", kind="elective", group_ids=("blue",)), row("P1", kind="graduation"),
         row("P2", kind="graduation"), row("UNSURE", prerequisites=None)),
        (Group("blue", "Blue", 3, "blue"), Group("red", "Red", 3, "red")),
        (GradPath("p1", ("P1",)), GradPath("p2", ("P2",), ("red",))),
        graduation_credits=3,
    )


@pytest.fixture
def case() -> StudentCase:
    return StudentCase("test", "tiny", "blue", "p1", target_credits=15, credit_tolerance=0,
                       max_courses=8)


@pytest.mark.parametrize("total,expected", [(127, (11, 23)), (129, (11, 24)),
                                             (132, (11, 24)), (135, (12, 25))])
def test_credit_frame(curriculum: Curriculum, total: int, expected: tuple[int, int]) -> None:
    assert credit_frame(replace(curriculum, total_credits=total)) == expected


def test_checker_import_boundary() -> None:
    source = Path(checker.__file__).read_text(encoding="utf-8")
    allowed = {"__future__", "collections", "dataclasses", "itertools", "re", "unicodedata"}
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            assert all(alias.name.split(".")[0] in allowed for alias in node.names)
        if isinstance(node, ast.ImportFrom):
            if node.level:
                assert node.level == 1 and node.module == "contract"
            else:
                assert node.module and node.module.split(".")[0] in allowed


@pytest.mark.parametrize(("defect", "section", "rule"), [
    ("heavy", "3.2", "credit_above_max"),
    ("passed", "3.2", "already_passed"),
    ("track", "3.2", "wrong_track"),
    ("excluded", "3.3", "excluded_course_present"),
    ("credits", "3.1", "credits_mismatch"),
    ("total", "3.1", "total_mismatch"),
    ("pin", "3.3", "pinned_missing"),
    ("empty", "3.4", "empty_but_feasible"),
    ("unknown", "3.1", "unknown_course"),
    ("name", "3.1", "name_mismatch"),
    ("duplicate", "3.1", "duplicate_course"),
    ("low", "3.2", "credit_below_min"),
    ("missing", "3.2", "prerequisite_missing"),
    ("unresolved", "3.2", "prerequisite_unresolved"),
    ("ongoing", "3.2", "in_progress_again"),
    ("path", "3.2", "wrong_path"),
    ("excluded_kind", "3.2", "excluded_kind_course"),
    ("overfilled", "3.2", "group_overfilled"),
    ("requested", "3.3", "over_requested_credits"),
    ("count", "3.3", "too_many_courses"),
])
def test_mutation(
    curriculum: Curriculum, case: StudentCase, defect: str, section: str, rule: str,
) -> None:
    case = {
        "passed": replace(case, passed=frozenset({"D"})),
        "excluded": replace(case, excluded=frozenset({"D"})),
        "pin": replace(case, pinned=frozenset({"D"})),
        "empty": replace(case, is_final_term=True, target_credits=6),
        "ongoing": replace(case, in_progress=frozenset({"D"})),
        "overfilled": replace(case, passed=frozenset({"E3"})),
        "requested": replace(case, target_credits=6),
        "count": replace(case, max_courses=2),
    }.get(defect, case)
    original = plan(curriculum, "A", "B", "D") if defect == "pin" else plan(curriculum, "A", "B")
    assert check_plan(curriculum, case, original) == []
    additions = {"heavy": "HEAVY", "passed": "D", "track": "E2",
                 "excluded": "D", "duplicate": "B", "unresolved": "UNSURE", "ongoing": "D",
                 "path": "P2", "excluded_kind": "X", "overfilled": "E1",
                 "requested": "D", "count": "D"}
    if defect in additions:
        if defect == "heavy":
            mutated = plan(curriculum, "A", additions[defect])
        else:
            mutated = plan(curriculum, *original.codes, additions[defect])
    elif defect in {"pin", "empty", "low", "missing"}:
        codes = {"pin": ("A", "B"), "empty": (), "low": ("A",), "missing": ("A", "C")}
        mutated = plan(curriculum, *codes[defect])
    elif defect == "total":
        mutated = replace(original, stated_total=7)
    elif defect == "unknown":
        mutated = replace(original, courses=(*original.courses, PlanCourse("TYPO", "TYPO", 3)),
                          stated_total=9)
    else:
        first = original.courses[0]
        first = (replace(first, credits=4) if defect == "credits"
                 else replace(first, name="Đại số tuyến"))
        mutated = replace(original, courses=(first, original.courses[1]),
                          stated_total=first.credits + original.courses[1].credits)
    violations = check_plan(curriculum, case, mutated)
    assert [(v.criterion, v.rule) for v in violations] == [(section, rule)]


def test_names_ignore_case_punctuation_and_unicode_composition(
    curriculum: Curriculum, case: StudentCase,
) -> None:
    original = plan(curriculum, "A", "B")
    variant = replace(original.courses[0], name="  ĐẠI  SỐ—TUYẾN\tTÍNH!!  ")
    translated = replace(original, courses=(variant, original.courses[1]))
    assert check_plan(curriculum, case, translated) == []


@pytest.mark.parametrize(("expected", "returned", "matches"), [
    ("Tối ưu hoá nâng cao", "Tối ưu hóa nâng cao", True),
    ("thuỷ", "thủy", True),
    ("khoẻ", "khỏe", True),
    ("luỹ", "lũy", True),
    ("hoà", "hóa", False),
    ("hoa", "hóa", False),
    ("hóa", "hốa", False),
    ("toán", "tóan", False),
])
def test_vietnamese_name_tone_placement(expected: str, returned: str, matches: bool) -> None:
    course = replace(row("MAT3360"), name=expected)
    curriculum = Curriculum("tiny", 3, (course,), (), (), graduation_credits=0)
    case = StudentCase("tone-placement", "tiny", None, None, is_final_term=True)
    result = Plan("test", (PlanCourse(course.code, returned, course.credits),), course.credits)
    assert [v.rule for v in check_plan(curriculum, case, result)] == (
        [] if matches else ["name_mismatch"]
    )


def test_credit_exceptions(curriculum: Curriculum, case: StudentCase) -> None:
    final = replace(case, is_final_term=True)
    assert not check_plan(curriculum, final, plan(curriculum, "HEAVY", "A"))
    assert not check_plan(curriculum, final, plan(curriculum, "A"))
    case = replace(case, passed=frozenset({"HEAVY"}), improvement=frozenset({"HEAVY"}),
                   target_credits=20)
    assert not check_plan(curriculum, case, plan(curriculum, "HEAVY", "A", "B"))
    assert [v.rule for v in check_plan(curriculum, case, plan(curriculum, "HEAVY", "A", "X"))] == [
        "excluded_kind_course", "credit_below_min",
    ]
    good = "Phương án có 3 tín chỉ, thấp hơn mức tối thiểu 6 tín chỉ; cần đơn vị đào tạo đồng ý."
    assert not check_plan(curriculum, case, plan(curriculum, "A", warnings=(good,)))
    for bad in (
        "Approval required",  # no numbers
        "Phương án có 3 tín chỉ, thấp hơn mức tối thiểu 6 tín chỉ.",  # approval not mentioned
        good.replace("6", "5"),
        good.replace("cần đơn vị", "không cần đơn vị"),
        "Yêu cầu của bạn chỉ có 3 tín chỉ.",
    ):
        assert [v.rule for v in check_plan(curriculum, case, plan(curriculum, "A", warnings=(bad,)))
                ] == ["credit_below_min"], bad


def test_shortfall_needs_a_cause_and_no_fuller_plan(
    curriculum: Curriculum, case: StudentCase,
) -> None:
    # Regulated maximum is 12, so the floor is 12 although the student asked for 15.
    why = "Phương án có 3 tín chỉ, ít hơn mức 12–12 tín chỉ bạn chọn. Lý do: khóa luận P1."

    def rules(request: StudentCase, *warnings: str) -> list[str]:
        return [v.rule for v in check_disclosures(
            curriculum, request, plan(curriculum, "A", warnings=warnings))]

    # A, B, D and an elective make 12 credits, so 3 credits were avoidable even when explained.
    twelve = replace(case, target_credits=12)
    assert rules(twelve, why) == ["avoidable_shortfall"]
    only_a = replace(twelve, excluded=frozenset({"B", "D", "HEAVY", "E1", "E3"}))
    assert rules(only_a) == ["shortfall_unexplained"]
    assert rules(only_a, why.replace("Lý do", "Ghi chú")) == ["shortfall_unexplained"]
    assert rules(only_a, why.replace("12", "11")) == ["shortfall_unexplained"]
    assert not rules(only_a, why)
    assert not rules(replace(only_a, target_credits=3))


def test_unrealistic_deadline_needs_a_notice(curriculum: Curriculum, case: StudentCase) -> None:
    case = replace(case, target_credits=12, remaining_terms=2)
    assert least_credits_left(curriculum, case) == 64

    def rules(*warnings: str) -> list[str]:
        full = plan(curriculum, "A", "B", "D", "E1", warnings=warnings)
        return [v.rule for v in check_disclosures(curriculum, case, full)]

    good = "Còn 64 tín chỉ trong 2 học kỳ tới hạn tốt nghiệp, khoảng 32 tín chỉ mỗi kỳ. Hạn này không kịp."
    assert not rules(good)
    assert rules() == ["deadline_unrealistic_unwarned"]
    assert rules(good.replace("2 học kỳ", "4 học kỳ")) == ["deadline_unrealistic_unwarned"]
    assert rules("Hạn tốt nghiệp còn 2 học kỳ.") == ["deadline_unrealistic_unwarned"]
    assert not check_disclosures(
        curriculum, replace(case, remaining_terms=8), plan(curriculum, "A", "B", "D", "E1"))


def test_remaining_elective_credits_must_fit_as_whole_courses() -> None:
    courses = (row("A", 3), row("E", 3, kind="elective", group_ids=("g", "h")))
    group = (Group("g", "g", 1), Group("h", "h", 1))
    curriculum = Curriculum("tiny", 64, courses, group, (), graduation_credits=0)
    case = StudentCase("test", "tiny", None, None)
    violations = check_plan(curriculum, case, plan(curriculum, "A"))
    assert [v.rule for v in violations] == ["credit_below_min"]
    assert not check_plan(curriculum, replace(case, in_progress=frozenset({"A"})),
                          plan(curriculum, "E"))


def test_prerequisite_clauses_and_takeability(curriculum: Curriculum, case: StudentCase) -> None:
    extra = (row("OR", prerequisites=(("A", "B"), ("D",))),
             row("LOCKED", prerequisites=(("UNSURE",),)),
             row("CASCADE", prerequisites=(("LOCKED",),)))
    curriculum = replace(curriculum, courses=curriculum.courses + extra)
    assert {"C", "OR", "UNSURE", "LOCKED", "CASCADE", "X", "P2", "E2"}.isdisjoint(
        takeable(curriculum, case),
    )
    # OR needs both clauses; A alone leaves the second one unmet and not in the plan.
    bad = check_plan(curriculum, case, plan(curriculum, "OR", "B"))
    assert [(v.rule, v.course) for v in bad] == [("prerequisite_same_term", "OR")]
    bad = check_plan(curriculum, replace(case, passed=frozenset({"A"})), plan(curriculum, "OR"))
    assert [(v.rule, v.course) for v in bad if v.course] == [("prerequisite_missing", "OR")]
    # A prerequisite taken in the same term does not satisfy the clause.
    bad = check_plan(curriculum, case, plan(curriculum, "A", "B", "C"))
    assert [(v.rule, v.course) for v in bad] == [("prerequisite_same_term", "C")]
    case = replace(case, passed=frozenset({"B"}), in_progress=frozenset({"D"}))
    assert {"C", "OR"} <= takeable(curriculum, case)
    assert not check_plan(curriculum, case, plan(curriculum, "C", "OR"))


def test_group_removal_credit_sizes_overlap_and_pins() -> None:
    courses = (row("A", 2, kind="elective", group_ids=("g", "h")),
               row("B", 3, kind="elective", group_ids=("g",)),
               row("C", 2, kind="elective", group_ids=("g",)),
               row("D", 3, kind="elective", group_ids=("h",)))
    groups = (Group("g", "g", 4), Group("h", "h", 4))
    curriculum = Curriculum("tiny", 64, courses, groups, (), graduation_credits=0)
    case = StudentCase("test", "tiny", None, None, is_final_term=True)
    assert not check_plan(curriculum, case, plan(curriculum, "A", "B", "D"))
    violations = check_plan(curriculum, case, plan(curriculum, "A", "B", "C", "D"))
    assert {v.course for v in violations} == {"B", "C"}
    case = replace(case, in_progress=frozenset({"B"}), passed=frozenset({"C"}))
    assert not check_plan(curriculum, case, plan(curriculum, "A", "D"))
    curriculum = replace(curriculum, groups=(groups[0], replace(groups[1], required_credits=3)))
    case = replace(case, passed=frozenset({"C", "D"}))
    violations = check_plan(curriculum, case, plan(curriculum, "A"))
    assert [v.rule for v in violations] == ["group_overfilled"]
    assert not check_plan(curriculum, replace(case, pinned=frozenset({"A"})), plan(curriculum, "A"))


def test_pin_warning_exact_code_and_room(curriculum: Curriculum, case: StudentCase) -> None:
    case = replace(case, pinned=frozenset({"D", "C"}))
    assert not check_plan(curriculum, case, plan(curriculum, "A", "B", warnings=("Omitted (d)",)))
    other_warning = plan(curriculum, "A", "B", warnings=("Omitted D100",))
    assert [v.course for v in check_plan(curriculum, case, other_warning)] == ["D"]
    assert not check_plan(curriculum, replace(case, max_courses=2), plan(curriculum, "A", "B"))
    assert not check_plan(curriculum, replace(case, target_credits=6), plan(curriculum, "A", "B"))


def test_empty_plan_witness_and_infeasibility(curriculum: Curriculum, case: StudentCase) -> None:
    final = replace(case, target_credits=1, is_final_term=True)
    assert find_any_plan(curriculum, final) is None
    assert not check_plan(curriculum, final, plan(curriculum))
    assert [v.rule for v in check_plan(curriculum, replace(final, witness=("A",)),
                                       plan(curriculum))] == ["empty_but_feasible"]


def test_search_keeps_strict_credit_bounds_and_indivisible_electives() -> None:
    rows = tuple(row(code, credits, kind="elective", group_ids=("g",))
                 for code, credits in (("A", 2), ("B", 2), ("C", 3)))
    curriculum = Curriculum("tiny", 64, rows, (Group("g", "g", 5),), (), graduation_credits=0)
    case = StudentCase("test", "tiny", None, None, target_credits=5, credit_tolerance=0)
    assert not check_plan(curriculum, case, plan(curriculum, "A", "C"))
    assert find_any_plan(curriculum, case) is None
    final = replace(case, is_final_term=True)
    assert brute_force_plans(curriculum, final) == [("A", "C"), ("B", "C")]
    assert find_any_plan(curriculum, final) in {("A", "C"), ("B", "C")}
    assert find_any_plan(curriculum, replace(final, target_credits=7)) is None


def test_unmet_obligations(curriculum: Curriculum) -> None:
    passed = frozenset({"B", "C", "D", "HEAVY", "E2", "P2", "UNSURE"})
    assert unmet_obligations(curriculum, passed, "blue", "p1") == [
        "A", "group:blue:3", "graduation_path:p1",
    ]
    assert unmet_obligations(curriculum, passed | {"A", "E1", "P1"}, "blue", "p1") == []
    assert unmet_obligations(curriculum, passed | {"A"}, "red", "p2") == []
    assert unmet_obligations(curriculum, passed | {"A"}, "red", None) == ["graduation_path"]


def test_subset_sum_matches_enumeration() -> None:
    rng = Random(715)
    for i in range(72):
        groups = (Group("g", "g", rng.randint(2, 8)), Group("h", "h", rng.randint(2, 8)))
        rows = tuple(row(str(j), rng.randint(1, 5), kind="elective" if j < 5 else "required",
                         group_ids=rng.choice([("g",), ("h",), ("g", "h")]) if j < 5 else (),
                         prerequisites=(("6",),) if j == 5 else ()) for j in range(8))
        curriculum = Curriculum("tiny", 64, rows, groups, (), graduation_credits=0)
        case = StudentCase(
            str(i), "tiny", None, None, passed=frozenset({"0", "6"}) if i % 2 else frozenset(),
            in_progress=frozenset({"4"}) if i % 4 else frozenset(),
            improvement=frozenset({"6"}) if i % 2 else frozenset(),
            pinned=frozenset({"1", "2"}) if i % 3 else frozenset(),
            excluded=frozenset({"3"}) if i % 5 else frozenset(),
            target_credits=rng.randint(3, 17), credit_tolerance=rng.randint(0, 2),
            max_courses=rng.randint(1, 5), is_final_term=bool(i % 3),
        )
        expected = brute_force_plans(curriculum, case)
        found = find_any_plan(curriculum, case)
        assert found in expected if expected else found is None
    with pytest.raises(ValueError, match="limited"):
        brute_force_plans(curriculum, case, max_courses=7)


def test_real_product_respects_frame_and_prerequisites() -> None:
    from tools.rec_eval.adapter import curriculum_from_catalog, load_catalogs, run_case

    pid = PROGRAMS["khdl"]
    catalog = load_catalogs()[pid]
    curriculum = curriculum_from_catalog(catalog)
    case = StudentCase("product-defects", pid, None, curriculum.paths[0].id, target_credits=30)
    plans = run_case(catalog, case)
    assert len(plans) == 3
    for product_plan in plans:
        violations = check_plan(curriculum, case, product_plan)
        assert product_plan.stated_total <= credit_frame(curriculum)[1]
        assert not violations


def test_a_course_marked_studied_with_may_share_the_term(curriculum: Curriculum,
                                                         case: StudentCase) -> None:
    extra = (row("CC", prerequisites=(("C",),)), row("INT", prerequisites=(("B",),)))
    extra = (extra[0], replace(extra[1], name="Thực tập"))
    curriculum = replace(curriculum, courses=curriculum.courses + extra)

    def marked(*codes: str, **partners: str) -> list[tuple[str, str]]:
        made = plan(curriculum, *codes)
        courses = tuple(replace(c, studied_with=(partners[c.code],)) if c.code in partners else c
                        for c in made.courses)
        found = check_plan(curriculum, case, replace(made, courses=courses))
        return [(v.rule, v.course) for v in found if v.rule.startswith("prerequisite_")]

    assert marked("B", "C", C="B") == []
    assert marked("B", "C", C="A") == [("prerequisite_same_term", "C")]
    # One level only, and never an internship.
    assert marked("B", "C", "CC", C="B", CC="C") == [("prerequisite_same_term", "CC")]
    assert marked("B", "INT", INT="B") == [("prerequisite_same_term", "INT")]
