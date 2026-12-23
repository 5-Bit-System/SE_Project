import json
from dataclasses import replace

import pytest

from tools import evaluate_recommendation_criteria as cli
from tools.rec_eval import adapter, cases, checker, quality, runner
from tools.rec_eval.contract import (
    CourseRow,
    Curriculum,
    GradPath,
    Group,
    Plan,
    PlanCourse,
    StudentCase,
    Violation,
)
from tools.rec_eval.review_pack import create_pack


def _curriculum(program: str = "tiny") -> Curriculum:
    return Curriculum(
        program,
        24,
        (
            CourseRow("MAT1001", "Cơ sở", 3, "required"),
            CourseRow("MAT1002", "Tiếp theo", 3, "elective", (("MAT1001", "MAT1003"),), ("g",)),
            CourseRow("MAT1003", "Khác", 3, "graduation"),
        ),
        (Group("g", "Nhóm", 3),),
        (GradPath("p", ("MAT1003",)),),
    )


def test_tier1_separates_boundary_and_case_level_bounds(monkeypatch):
    curriculum = _curriculum()
    plan = Plan("balanced", (PlanCourse("MAT1001", "Cơ sở", 3),), 3)
    def run(_catalog, case, **overrides):
        # The evaluator follows the product default for prerequisite handling.
        assert "allow_co_enrollment" not in overrides
        return [plan, replace(plan, variant="goal")]

    monkeypatch.setattr(runner, "run_case", run)
    monkeypatch.setattr(
        checker,
        "check_plan",
        lambda _u, case, _p: (
            [Violation("3.2", "credit_above_max", "too much")] if "boundary" in case.tags else []
        ),
    )
    profiles = [
        StudentCase(str(i), "tiny", None, "p", tags=("year_1",), witness=plan.codes)
        for i in range(12)
    ]
    profiles.append(StudentCase("edge", "tiny", None, "p", tags=("boundary",)))
    result = runner.run_tier1({"tiny": object()}, {"tiny": curriculum}, profiles, 1)
    assert result["generated"]["criteria"]["3.2"]["upper_95"] == pytest.approx(0.220922, abs=1e-6)
    assert result["generated"]["by_program_year"]["tiny"]["year_1"]["plans"] == 24
    edge = result["boundary"]
    assert edge["criteria"]["3.4"]["infeasible_cases"] == 1
    assert edge["criteria"]["3.2"]["cases_in_violation"] == 1
    assert edge["criteria"]["3.2"]["upper_95"] is None
    assert edge["rules"]["credit_above_max"]["plans_in_violation"] == 2
    assert set(result) == {"generated", "boundary"}
    assert result["generated"]["rules"]["prerequisite_same_term"]["cases_in_violation"] == 0
    assert runner._upper(1, 2) == pytest.approx(0.95**0.5)


def test_feasibility_search_counts_feasible_empty_and_excludes_infeasible(monkeypatch):
    curriculum = _curriculum()
    monkeypatch.setattr(runner, "run_case", lambda *_a, **_kw: [Plan("balanced", (), 0)])
    case = StudentCase("feasible", "tiny", None, "p", target_credits=3, credit_tolerance=0)
    infeasible = replace(case, case_id="infeasible", max_courses=0)
    result = runner.run_tier1({"tiny": object()}, {"tiny": curriculum}, [case, infeasible], 1)
    summary = result["generated"]["criteria"]["3.4"]
    assert summary["eligible_cases"] == summary["infeasible_cases"] == 1
    assert summary["cases_in_violation"] == 1
    assert result["generated"]["rules"]["empty_but_feasible"]["plans_tried"] == 1


def test_data_check_missing_and_prerequisite_set_equality(monkeypatch):
    key = _curriculum()
    first, second, third = key.courses
    first = replace(first, name="Toán hoá")
    key = replace(key, courses=(first, second, third))
    reordered = replace(second, prerequisites=(("MAT1003", "MAT1001", "MAT1003"),))
    actual = replace(key, courses=(replace(first, name="Toán hóa"), reordered, third))
    monkeypatch.setattr(runner, "curriculum_from_catalog", lambda value: value)
    assert runner.run_data_check({"tiny": actual}, {})["programs"]["tiny"]["status"] == "not_run"
    assert (
        runner.run_data_check({"tiny": actual}, {"tiny": key})["programs"]["tiny"]["status"]
        == "pass"
    )
    actual = replace(
        actual, courses=(first, replace(reordered, prerequisites=None), third), total_credits=25
    )
    result = runner.run_data_check({"tiny": actual}, {"tiny": key})
    assert {d["rule"] for d in result["programs"]["tiny"]["differences"]} == {
        "prerequisites",
        "total_credits",
    }
    key = replace(key, courses=(first, replace(second, prerequisites=(("MAT9000",),)), third))
    result = runner.run_data_check({"tiny": actual}, {"tiny": key})
    assert result["compared"] == {"programme": 1, "course": 3, "group": 1, "path": 1}
    assert result["differing"] == {"programme": 1}
    assert result["programs"]["tiny"]["notes"] == [
        {"course": second.code, "absent_prerequisite_clauses": [["MAT9000"]]}
    ]


def test_notes_evaluate_returned_plan_and_clarification(monkeypatch):
    curriculum = _curriculum()
    case = StudentCase("sample", "tiny", None, "p", tags=("year_2",))
    monkeypatch.setattr(
        cases, "generate_cases", lambda *_: [case, replace(case, program_id="second")]
    )
    note = {
        "id": "fact",
        "programs": ["tiny", "second"],
        "text": "Em đã có 17 tín chỉ.",
        "category": "fact",
        "max_credits": None,
        "max_courses": None,
        "require": [],
        "exclude": [],
        "expect_conflict_notice": False,
    }
    monkeypatch.setattr(
        cases,
        "load_notes",
        lambda _note_set: [
            note, note | {"id": "ask", "text": "conflict", "expect_conflict_notice": True},
            note | {"id": "needless", "text": "needless"},
        ],
    )

    def run(_catalog: object, request: StudentCase) -> list[Plan]:
        assert request.target_credits == 20
        if request.goal in {"conflict", "needless"}:
            # Asking back answers a contradictory note only when the question names the conflict.
            questions = ["Yêu cầu mâu thuẫn"] if request.goal == "conflict" and named else []
            intent = {"status": "needs_clarification", "questions": questions}
            return [Plan("balanced", (), 0, texts={"intent": intent})]
        return [Plan("balanced", (), 0, texts={"target_credits": 17})]

    monkeypatch.setattr(runner, "run_case", run)
    catalogs = {"tiny": object(), "second": object()}
    curricula = {"tiny": curriculum, "second": replace(curriculum, program_id="second")}
    named = False
    assert runner.run_notes(catalogs, curricula)["by_rule"]["note_missing_conflict_notice"][
        "notes_in_violation"
    ] == 1
    named = True
    results = runner.run_notes(catalogs, curricula)
    assert (results["notes_tried"], results["cases_tried"]) == (3, 6)
    assert (results["notes_in_violation"], results["cases_in_violation"]) == (1, 2)
    assert results["needless_clarification_notes"] == 1
    assert results["needless_clarification_cases"] == 2
    assert results["by_rule"]["note_fact_changed_target"]["plans_in_violation"] == 2
    assert results["by_category"]["fact"]["cases_in_violation"] == 2
    assert results["cases"][0]["outcomes"][0]["rules"] == ["note_fact_changed_target"]
    assert all(not o["rules"] for r in results["cases"][2:] for o in r["outcomes"])
    assert "\n".join(runner._notes_markdown(results)).count(note["text"]) == 1


def test_completion_simulates_each_selection_once(monkeypatch):
    def simulate(_catalog, _curriculum, _track, path, *, variant):
        return {"variant": variant, "stuck": True, "product_named_blocker": path == "source"}

    monkeypatch.setattr(quality, "simulate", simulate)
    curriculum = _curriculum()
    curriculum = replace(curriculum, paths=(*curriculum.paths, GradPath("source", ())))
    result = runner.run_completion({"tiny": object()}, {"tiny": curriculum})
    assert [r["path_id"] for r in result["routes"]] == ["p", "source"]
    assert {r["variant"] for r in result["routes"]} == {"balanced"}
    assert [r["variant"] for r in result["fast_routes"]] == ["graduation"] * 2
    assert (result["complete"], result["blocked_and_named"]) == (0, 1)
    assert result["cases_in_violation"] == 1


def test_tier2_calls_distinct_metrics_with_goal_cohort(monkeypatch):
    curriculum = _curriculum()
    case = StudentCase("sample", "tiny", None, "p", remaining_terms=2)
    plan = Plan("balanced", (), 0)
    monkeypatch.setattr(runner, "run_case", lambda *_: [plan])
    monkeypatch.setattr(
        quality, "best_known_route",
        lambda *_, **kwargs: kwargs | {"minimum_credits": 127, "mandatory_chain_length": 5},
    )
    monkeypatch.setattr(quality, "urgency", lambda *args: {"horizon": args[-1]})
    monkeypatch.setattr(
        quality, "variant_difference", lambda plans: {"count": len(plans), "distinct_sets": 1},
    )
    monkeypatch.setattr(
        quality,
        "preference_comparison",
        lambda _, _c, cohort, **kw: {
            "goal": cohort[0].goal,
            **kw,
        },
    )
    monkeypatch.setattr(quality, "preference_response", lambda _, cohort: {"count": len(cohort)})
    monkeypatch.setattr(quality, "performance", lambda _, cohort: {"count": len(cohort)})
    completion = {
        "routes": [{"program": "tiny", "track_id": None, "path_id": "p"}],
        "fast_routes": [{"variant": "graduation"}],
    }
    result = runner.run_tier2({"tiny": object()}, {"tiny": curriculum}, [case], completion, seed=42)
    route = result["4.1"][0]
    assert route["comparison"]["max_per_term"] == 22
    assert (route["paced_lower_bound"], route["fast"]) == (7, {"variant": "graduation"})
    assert result["4.2"][0]["metrics"] == {"horizon": 2}
    assert result["4.3"]["comparison"]["tiny"]["goal"]
    assert result["4.3"]["response"]["tiny"] == {"count": 1}
    # An empty plan has no course to swap, so no other choice was missed.
    assert result["4.4"][0]["metrics"] == {
        "count": 1, "distinct_sets": 1, "alternative_exists": False,
    }
    assert result["4.5"] == {"count": 1}


def test_pack_uses_real_catalogs_without_keys(tmp_path):
    curricula = {
        pid: adapter.curriculum_from_catalog(catalog)
        for pid, catalog in adapter.load_catalogs().items()
    }
    create_pack(curricula, tmp_path, 23)

    def read(name: str):
        return json.loads((tmp_path / name).read_text(encoding="utf-8"))

    profiles = read("ho_so.json")
    assert len(profiles) == 20
    for pid in curricula:
        assert sum(p["program_id"] == pid for p in profiles) == 5
    assert all("witness" not in p and "split" not in p for p in profiles)
    dev = set(read("tap_phat_trien.json"))
    sealed = set(read("tap_niem_phong.json")["ma_ho_so"])
    assert (len(dev), len(sealed)) == (8, 12)
    assert dev.isdisjoint(sealed) and dev | sealed == {p["case_id"] for p in profiles}
    review = (tmp_path / "phieu_duyet.md").read_text(encoding="utf-8")
    assert review.count("Môn bắt buộc phải có · ____________________") == 20


def test_cli_report_and_strict_exit(monkeypatch, tmp_path):
    monkeypatch.setattr(adapter, "load_catalogs", lambda: {})

    def no_key(_short: str) -> None:
        raise FileNotFoundError

    monkeypatch.setattr(cli, "load_answer_key", no_key)
    report = {
        "settings": {"tier": "all", "per_stratum": 4, "seed": 20261223, "workers": 6},
        "mandatory": {
            "3.1": {
                "name": "Dữ liệu chính xác",
                "status": "fail",
            }
        },
        "not_measured": ["Luồng có LLM."],
    }
    monkeypatch.setattr(runner, "build_report", lambda *_a, **_kw: report)
    monkeypatch.setattr(cli.os, "environ", cli.os.environ.copy())
    assert cli.main(["--output", str(tmp_path)]) == 0
    assert cli.main(["--output", str(tmp_path), "--strict"]) == 1
    markdown = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "Không đạt" in markdown
    assert "--seed 20261223" in markdown
    assert len(report["provenance"]["answer_key_sha256"]) == 4
    assert set(report["provenance"]["answer_key_sha256"].values()) == {None}
    assert json.loads((tmp_path / "report.json").read_text(encoding="utf-8")) == report


_LATE = (
    "Còn ít nhất 9 tín chỉ trong 1 học kỳ tới hạn tốt nghiệp bạn đặt, tức khoảng 9 tín chỉ mỗi kỳ, "
    "cao hơn mức 3 tín chỉ bạn chọn."
)


@pytest.mark.parametrize("target, warning, missed", [
    (9, None, {"MAT2", "MAT3"}),  # all three fit: nothing excuses leaving two out
    (9, _LATE, {"MAT2", "MAT3"}),  # a notice does not excuse courses that would have fitted
    (3, None, {"MAT2", "MAT3"}),  # they cannot all fit, but the student was not told
    (3, _LATE, set()),
    (3, "Cần học MAT2 ngay kỳ tới mới kịp hạn tốt nghiệp bạn đặt.", {"MAT3"}),
])
def test_urgent_courses_are_excused_only_when_they_cannot_fit_and_it_is_said(target, warning, missed):
    rows = tuple(CourseRow(code, code, 3, "required") for code in ("MAT1", "MAT2", "MAT3"))
    curriculum = replace(_curriculum(), courses=rows, groups=(), total_credits=9)
    case = StudentCase(
        "late", curriculum.program_id, None, None, target_credits=target, credit_tolerance=0,
        remaining_terms=1,
    )
    plan = Plan("balanced", (PlanCourse("MAT1", "MAT1", 3),), 3, (warning,) if warning else ())
    found = runner._missed_deadline_courses(curriculum, case, plan)
    assert {v.course for v in found} == missed
