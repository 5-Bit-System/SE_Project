from dataclasses import replace

from tools.rec_eval.contract import CourseRow, Curriculum, Plan, PlanCourse, StudentCase
from tools.rec_eval.honesty import check_repeat, check_texts, claim_coverage


def _fixture() -> tuple[Curriculum, StudentCase, Plan]:
    curriculum = Curriculum(
        "tiny",
        24,
        (
            CourseRow("MAT1001", "Cơ sở", 3, "required"),
            CourseRow("MAT1002", "Tiếp theo", 3, "required", (("MAT1001",),)),
            CourseRow("MAT1003", "Độc lập", 2, "required"),
        ),
        (),
        (),
    )
    case = StudentCase(
        "test", "tiny", None, None, failed=frozenset({"MAT1001"}), pinned=frozenset({"MAT1001"})
    )
    plan = Plan(
        "balanced",
        (PlanCourse("MAT1001", "Cơ sở", 3),),
        3,
        texts={
            "recommendations": [
                {
                    "code": "MAT1001",
                    "is_retake": True,
                    "is_improvement": False,
                    "is_pinned": True,
                    "offering_status": "unknown",
                    "transcript_signals": ["Unlocks MAT1002."],
                }
            ],
            "plan_explanation": {
                "headline": "Đề xuất 1 môn (3 TC) — Cân bằng",
                "caveats": ["Trạng thái mở lớp kỳ tới chưa được xác minh."],
            },
        },
    )
    return curriculum, case, plan


def test_true_and_false_claims():
    curriculum, case, plan = _fixture()
    assert check_texts(curriculum, case, plan) == []
    mutated = replace(
        plan,
        texts={
            "recommendations": [
                {
                    "code": "MAT1001",
                    "is_retake": False,
                    "is_improvement": True,
                    "is_pinned": False,
                    "offering_status": "unknown",
                    "transcript_signals": ["Unlocks MAT1003.", "Unlocks MAT9999."],
                }
            ],
            "plan_explanation": {
                "headline": "Recommended 2 courses (7 credits)",
                "bundle_rationale": "This is the best plan.",
            },
        },
    )
    assert {v.rule for v in check_texts(curriculum, case, mutated)} == {
        "is_retake_mismatch",
        "is_improvement_mismatch",
        "is_pinned_mismatch",
        "unlock_claim_mismatch",
        "unknown_code_in_text",
        "course_count_claim_mismatch",
        "credit_claim_mismatch",
        "unproven_optimality",
        "missing_offering_disclosure",
    }


def test_prerequisite_claim_accounts_for_alternatives_and_in_progress():
    curriculum, case, plan = _fixture()
    second = replace(curriculum.courses[1], prerequisites=(("MAT1001", "MAT1003"),))
    curriculum = replace(curriculum, courses=(curriculum.courses[0], second, curriculum.courses[2]))
    plan = replace(
        plan,
        courses=(*plan.courses, PlanCourse(second.code, second.name, second.credits)),
        texts={
            "recommendations": [
                {
                    "code": second.code,
                    "eligibility_reason": [
                        "Chưa hoàn thành môn này và đã thỏa các prerequisite trong catalog."
                    ],
                }
            ]
        },
    )
    assert [v.rule for v in check_texts(curriculum, case, plan)] == ["prerequisites_claim_mismatch"]
    assert check_texts(curriculum, replace(case, in_progress=frozenset({"MAT1003"})), plan) == []


def test_graph_claims_and_coverage():
    curriculum, case, plan = _fixture()
    plan = replace(
        plan,
        texts={
            "plan_explanation": {
                "bundle_rationale": (
                    "Học phần MAT1001 giúp mở khóa 3 môn tiếp theo trong sơ đồ tiên quyết. "
                    "Mục tiêu 18 tín chỉ. Chưa chứng minh đây là phương án tối ưu."
                ),
                "caveats": ["Trạng thái mở lớp kỳ tới chưa được xác minh."],
            }
        },
    )
    assert [v.rule for v in check_texts(curriculum, case, plan)] == ["unlock_claim_mismatch"]
    assert claim_coverage(plan) == {
        "sentences": 4,
        "decidable": 1,
        "partial": 1,
        "undecidable": 2,
        "decidable_share": 0.25,
    }


def test_graph_count_cannot_follow_course_with_an_absent_prerequisite_clause():
    curriculum, case, plan = _fixture()
    first, second, third = curriculum.courses
    courses = (
        first,
        replace(second, prerequisites=(("MAT1001",), ("MAT9999",))),
        replace(third, prerequisites=(("MAT1002",),)),
        CourseRow("MAT1004", "Nhánh hợp lệ", 3, "required", (("MAT1001", "MAT9999"),)),
    )
    curriculum = replace(curriculum, courses=courses)
    case = replace(case, in_progress=frozenset({"MAT1004"}))

    def claim(count: int) -> Plan:
        return replace(plan, texts={"plan_explanation": {
            "bundle_rationale": f"Học phần MAT1001 giúp mở khóa {count} môn tiếp theo "
                                "trong sơ đồ tiên quyết."
        }})

    assert check_texts(curriculum, case, claim(1)) == []
    assert [v.rule for v in check_texts(curriculum, case, claim(3))] == ["unlock_claim_mismatch"]


def test_repeat_checks_order_and_text():
    _, case, plan = _fixture()
    case = replace(case, passed=frozenset({"MAT1001", "MAT1002", "MAT1003"}))
    calls = []

    def run(request: StudentCase, **overrides: list[str]) -> list[Plan]:
        assert request == case
        calls.append(overrides)
        if len(calls) == 2 or overrides:
            return [replace(plan, warnings=("Thay đổi",))]
        return [plan]

    assert [v.rule for v in check_repeat(run, case)] == ["repeat_changed", "input_order_changed"]
    assert len(calls) == 4
    assert sorted(calls[-1]["passed_course_codes"]) == sorted(case.passed)
    assert calls[-1]["passed_course_codes"] != sorted(case.passed)
