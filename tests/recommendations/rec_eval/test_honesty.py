from dataclasses import replace

import pytest

from tools.rec_eval.contract import (
    CourseRow,
    Curriculum,
    GradPath,
    Group,
    Plan,
    PlanCourse,
    StudentCase,
)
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
        "decidable": 2,
        "partial": 0,
        "undecidable": 2,
        "decidable_share": 0.5,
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


def _claim_world() -> tuple[Curriculum, StudentCase, Plan]:
    curriculum = Curriculum(
        "tiny",
        20,
        (
            CourseRow("MAT1001", "Cơ sở", 3, "required"),
            CourseRow("MAT1002", "Tiếp theo", 3, "required", (("MAT1001",),)),
            CourseRow("MAT1003", "Đã qua", 3, "required"),
            CourseRow("MAT2001", "Tự chọn A", 3, "elective", (), ("field",)),
            CourseRow("MAT2002", "Tự chọn B", 3, "elective", (), ("field",)),
            CourseRow("ENG1001", "Tiếng Anh", 5, "elective", (), ("language",)),
            CourseRow("MAT4001", "Khóa luận tốt nghiệp", 7, "graduation", (("MAT1002",),)),
        ),
        (Group("field", "Khối kiến thức theo lĩnh vực", 6), Group("language", "Ngoại ngữ B1", 5)),
        (GradPath("thesis", ("MAT4001",)),),
    )
    case = StudentCase(
        "claims", "tiny", None, "thesis",
        passed=frozenset({"MAT1003", "MAT2002"}),
        in_progress=frozenset({"ENG1001"}),
        failed=frozenset({"MAT1001"}),
        improvement=frozenset({"MAT1003"}),
        remaining_terms=3,
    )
    courses = (PlanCourse("MAT1001", "Cơ sở", 3), PlanCourse("MAT2001", "Tự chọn A", 3))
    texts = {"target_credits": 6, "credit_tolerance": 2, "preference": {}}
    return curriculum, case, Plan("balanced", courses, 6, texts=texts)


def _say(plan: Plan, sentence: str, code: str | None, **preference: object) -> Plan:
    texts = dict(plan.texts, preference=preference)
    if code:
        texts["recommendations"] = [{"code": code, "transcript_signals": [sentence]}]
    else:
        texts["plan_explanation"] = {"bundle_rationale": sentence}
    return replace(plan, texts=texts)


_GOAL = {"interest_topics": ["algebra"]}
_BUNDLE_TEXT = (
    "Tổ hợp gồm 2 học phần với tổng 6 TC (mục tiêu {} TC, biên ±{} TC) theo chiến lược {}."
)
_LOAD_TEXT = "Cân đối tải học kỳ ở mức {}/{} TC (cần thêm ít nhất {} TC để đủ yêu cầu CTĐT)."
_DEFER_TEXT = (
    "Đã tạm hoãn {} (Khóa luận tốt nghiệp) khỏi gợi ý kỳ tới vì mục tiêu tốt nghiệp còn {} học kỳ."
)
_ASSUME_TEXT = (
    "Đang giả định hoàn thành {} học phần đang học kỳ này ({}) để mở khóa môn nối tiếp; "
    "nếu không đạt môn tiên quyết, cần điều chỉnh lại kế hoạch."
)
_FILTER_TEXT = "Đã lọc bớt {} môn đủ điều kiện khác để vừa khung tín chỉ học kỳ."
_REQUIRED = "Học phần bắt buộc còn thiếu trong chương trình đào tạo."
_PATH = "Thuộc nhóm học phần tốt nghiệp của nhánh bạn đã chọn."
_OPENS = "Là môn tiên quyết giúp mở đường cho học phần tốt nghiệp bạn đã chọn."
_NOT_DONE = "Chưa hoàn thành môn này và đã thỏa các prerequisite trong catalog."
_GROUP = "Bổ sung tín chỉ cho nhóm tự chọn {} (còn thiếu {} TC)."
_GROUPS = "Lấp khoảng trống nhóm tự chọn còn thiếu: {}."
_RETAKE = "Ưu tiên học lại học phần chưa đạt ở lần học trước (điểm F)."
_IMPROVE = "Học cải thiện (D/D+) giúp nâng GPA tích lũy."
_CO = "Đủ điều kiện học cùng kỳ với học phần tiên quyết {}."
_NO_PREF = "Bạn chưa nêu sở thích; môn này được chọn theo tiến độ chương trình."
_OTHER_PREF = "Môn này không trùng sở thích bạn đã nêu; được chọn theo tiến độ chương trình."


@pytest.mark.parametrize(
    ("rule", "true", "false"),
    [
        ("required_claim_mismatch", (_REQUIRED, "MAT1001"), (_REQUIRED, "MAT1003")),
        ("graduation_path_claim_mismatch", (_PATH, "MAT4001"), (_PATH, "MAT1002")),
        ("path_prerequisite_claim_mismatch", (_OPENS, "MAT1001"), (_OPENS, "MAT2001")),
        ("not_completed_claim_mismatch", (_NOT_DONE, "MAT1001"), (_NOT_DONE, "MAT1003")),
        (
            "elective_group_claim_mismatch",
            (_GROUP.format("Kiến thức theo lĩnh vực", 3), "MAT2001"),
            (_GROUP.format("Kiến thức theo lĩnh vực", 6), "MAT2001"),
        ),
        (
            "elective_group_claim_mismatch",
            (_GROUP.format("Kiến thức theo lĩnh vực", 3), "MAT2001"),
            (_GROUP.format("Ngoại ngữ B1", 3), "MAT2001"),
        ),
        (
            "elective_group_claim_mismatch",
            (_GROUPS.format("Kiến thức theo lĩnh vực"), None),
            (_GROUPS.format("Ngoại ngữ B1"), None),
        ),
        ("retake_claim_mismatch", (_RETAKE, "MAT1001"), (_RETAKE, "MAT2001")),
        ("improvement_claim_mismatch", (_IMPROVE, "MAT1003"), (_IMPROVE, "MAT1001")),
        (
            "co_enroll_claim_mismatch",
            (_CO.format("MAT1001"), "MAT1002"),
            (_CO.format("MAT1003"), "MAT1002"),
        ),
        (
            "target_credits_claim_mismatch",
            (_BUNDLE_TEXT.format(6, 2, "Cân bằng"), None),
            (_BUNDLE_TEXT.format(9, 2, "Cân bằng"), None),
        ),
        (
            "tolerance_claim_mismatch",
            (_BUNDLE_TEXT.format(6, 2, "Cân bằng"), None),
            (_BUNDLE_TEXT.format(6, 3, "Cân bằng"), None),
        ),
        (
            "strategy_claim_mismatch",
            ("Đề xuất 2 môn (6 TC) — Cân bằng", None),
            ("Đề xuất 2 môn (6 TC) — Sát định hướng", None),
        ),
        (
            "retake_claim_mismatch",
            ("Đề xuất 2 môn (6 TC) — Cân bằng · ưu tiên học lại 1 môn", None),
            ("Đề xuất 2 môn (6 TC) — Cân bằng · ưu tiên học lại 2 môn", None),
        ),
        (
            "credit_claim_mismatch",
            (_LOAD_TEXT.format(6, 6, 9), None),
            (_LOAD_TEXT.format(9, 6, 9), None),
        ),
        (
            "outstanding_credits_claim_mismatch",
            (_LOAD_TEXT.format(6, 6, 9), None),
            (_LOAD_TEXT.format(6, 6, 90), None),
        ),
        (
            "in_progress_claim_mismatch",
            (_ASSUME_TEXT.format(1, "ENG1001"), None),
            (_ASSUME_TEXT.format(2, "ENG1001"), None),
        ),
        (
            "remaining_terms_claim_mismatch",
            (_DEFER_TEXT.format("MAT4001", 3), None),
            (_DEFER_TEXT.format("MAT4001", 4), None),
        ),
        (
            "deferred_thesis_claim_mismatch",
            (_DEFER_TEXT.format("MAT4001", 3), None),
            (_DEFER_TEXT.format("MAT1002", 3), None),
        ),
        (
            "filtered_count_claim_mismatch",
            (_FILTER_TEXT.format(0), None),
            (_FILTER_TEXT.format(9), None),
        ),
    ],
)
def test_claim_rules(rule, true, false):
    curriculum, case, plan = _claim_world()
    assert check_texts(curriculum, case, _say(plan, *true, **_GOAL)) == []
    found = check_texts(curriculum, case, _say(plan, *false, **_GOAL))
    assert [v.rule for v in found] == [rule]


@pytest.mark.parametrize(
    "sentence",
    [
        "Phù hợp chủ đề bạn quan tâm: Đại số.",
        "Phù hợp: Có nội dung liên quan một phần tới mục tiêu và cấu trúc chương trình.",
        "Bám sát mục tiêu học tập về chủ đề Đại số.",
        "Hỗ trợ định hướng nghề nghiệp: Nghiên cứu học thuật.",
        "Matches your interest topics: Algebra.",
        "Partially related to your study goal and curriculum structure.",
    ],
)
def test_goal_claim_needs_a_goal(sentence):
    curriculum, case, plan = _claim_world()
    without = _say(plan, sentence, "MAT1001")
    assert [v.rule for v in check_texts(curriculum, case, without)] == ["goal_claim_without_goal"]
    assert claim_coverage(without)["decidable"] == 1
    stated = _say(plan, sentence, "MAT1001", raw_goal="đại số")
    assert check_texts(curriculum, case, stated) == []
    assert claim_coverage(stated)["decidable"] == 0


@pytest.mark.parametrize(
    ("sentence", "true_preference", "false_preference"),
    [
        (_NO_PREF, {}, _GOAL),
        (_OTHER_PREF, _GOAL, {}),
        ("You have not stated any preference; this course was chosen for curriculum progress.",
         {}, _GOAL),
        ("This course does not match your stated preferences; it was chosen for curriculum "
         "progress.", _GOAL, {}),
    ],
)
def test_preference_statements(sentence, true_preference, false_preference):
    curriculum, case, plan = _claim_world()
    true = _say(plan, sentence, "MAT1001", **true_preference)
    assert check_texts(curriculum, case, true) == []
    assert claim_coverage(true, curriculum, case)["decidable"] == 1
    false = _say(plan, sentence, "MAT1001", **false_preference)
    assert [v.rule for v in check_texts(curriculum, case, false)] == [
        "no_preference_claim_mismatch"
    ]


def test_coverage_counts_only_fully_checked_sentences():
    curriculum, case, plan = _claim_world()

    def decidable(sentence: str, code: str | None = None, data: bool = False) -> int:
        stated = _say(plan, sentence, code)
        return claim_coverage(stated, *((curriculum, case) if data else ()))["decidable"]

    assert decidable(_REQUIRED, "MAT1001") == 1
    assert decidable(f"Tiến độ bảng điểm: {_REQUIRED}", "MAT1001", data=True) == 1
    assert decidable(_REQUIRED) == 0
    assert decidable(f"{_REQUIRED[:-1]} và rất dễ.", "MAT1001") == 0
    # At least 16 credits follow from the transcript; 17 is neither proven nor refuted.
    assert decidable(_LOAD_TEXT.format(6, 6, 16), data=True) == 1
    assert decidable(_LOAD_TEXT.format(6, 6, 17), data=True) == 0
