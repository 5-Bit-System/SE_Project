"""Offline checks of the v2 flag question set and its evaluation tool."""

from __future__ import annotations

import sys
import threading
import time
from types import ModuleType
from typing import Any, get_args

import pytest
from langchain_core.runnables import RunnableLambda

from app.hus.f2_lookup import CATALOG_FIELDS, PROGRAM_FIELDS
from app.hus.graph import nodes as graph_nodes
from app.hus.graph.schemas import RouteDecision
from app.hus.rag_loader import HUSRAGData
from app.hus.text_utils import tokens
from app.hus.v2.contracts import INTENT_DATASET, Intent, QuestionFlag
from app.schemas.hus import HUSMajor
from tools import eval_hus_flags as ev

CASES = ev.load_cases()
INTENTS = set(get_args(Intent))


@pytest.fixture(scope="module")
def data() -> HUSRAGData:
    return HUSRAGData.load_current()


class _Model:
    """Fake chat model: every structured call returns, or raises, `answer`."""

    def __init__(self, answer: Any):
        self.answer = answer
        self.calls = 0

    def with_structured_output(self, _schema: Any) -> RunnableLambda:
        def call(_value: Any) -> Any:
            self.calls += 1
            if isinstance(self.answer, Exception):
                raise self.answer
            return self.answer

        return RunnableLambda(call)


def _case(question: str, *, major: str = "computer_science", history=(), expected=None,
          cid: str = "t", split: str = "dev") -> dict:
    return {"id": cid, "major": major, "question": question, "split": split,
            "history": [{"role": r, "text": t} for r, t in history],
            "expected": expected or {"dataset": "f2", "intent": "credits"}}


def _values(case: dict, field: str) -> list:
    return ev.allowed_values(case["expected"], field) or []


# --- The question set ------------------------------------------------------------------------


def test_cases_are_well_formed(data: HUSRAGData):
    assert len(CASES) >= 80
    assert len({c["id"] for c in CASES}) == len(CASES)
    versions = {m: v for m, v in data.program_scopes().values()}
    allowed = {
        "dataset": set(ev.DATASETS), "intent": INTENTS, "course_type": {"all", "required", "elective"},
        "detail": {"brief", "full"}, "other_major": {None, *get_args(HUSMajor)},
    }
    for case in CASES:
        cid, expected = case["id"], case["expected"]
        assert set(case) <= {"id", "major", "history", "question", "expected", "split", "note"}, cid
        assert case["split"] in ev.SPLITS and case["question"].strip(), cid
        assert all(t["role"] in ("user", "assistant") and t["text"].strip()
                   for t in case["history"]), cid
        assert set(expected) <= {*ev.FIELDS, "accept"}, cid
        accept = expected.get("accept", {})
        assert set(accept) <= set(ev.FIELDS) and not set(accept) & set(expected), cid
        assert all(isinstance(v, list) and len(v) > 1 for v in accept.values()), cid
        assert _values(case, "dataset") and (_values(case, "intent") or _values(case, "requests")), cid
        for field, values in allowed.items():
            assert set(_values(case, field)) <= values, (cid, field)
        # Every accepted intent has an accepted dataset, and the reverse.
        datasets = {INTENT_DATASET.get(i) for i in _values(case, "intent")} - {None}
        assert datasets <= set(_values(case, "dataset")), cid
        if "none" in _values(case, "intent"):
            assert set(_values(case, "dataset")) & {"clarify", "out_of_scope"}, cid

        version = versions[case["major"]]
        groups = {g["group_key"] for g in data.f2_group_rules(major=case["major"], version=version)}
        for codes in _values(case, "course_codes"):
            assert len(codes) <= 3, cid  # a whole course series, else one or two
            for code in codes:
                assert data.get_f2_course(code, major=case["major"], version=version), (cid, code)
        assert {g for g in _values(case, "group_key") if g} <= groups, cid


def test_no_question_is_shared_between_the_splits():
    def keys(split: str) -> set:
        return {(tuple(tokens(c["question"])), tuple(t["text"] for t in c["history"]))
                for c in CASES if c["split"] == split}

    def standalone(split: str) -> set:
        return {tuple(tokens(c["question"])) for c in CASES if c["split"] == split}

    assert not keys("dev") & keys("holdout")
    assert not standalone("dev") & standalone("holdout")
    assert 0.5 <= sum(c["split"] == "dev" for c in CASES) / len(CASES) <= 0.7


def test_every_intent_is_in_both_splits():
    for split in ev.SPLITS:
        rows = [c for c in CASES if c["split"] == split]
        assert {i for c in rows for i in _values(c, "intent")} == INTENTS
        assert {"clarify", "out_of_scope"} <= {ev.expected_dataset(c["expected"]) for c in rows}
        assert any(c["expected"].get("other_major") for c in rows)


def test_the_users_conversation_is_in_dev_in_order():
    conversation = [c for c in CASES if c["id"].startswith("conv-")]
    assert [c["question"] for c in conversation] == [
        "cho tôi khung chương trình đi", "trả lời chi tiết hơn xem nào",
        "kiến thức bắt buộc gồm những môn gì", "liệt kê", "khoa luận tốt nghiệp là gì",
        "học như thế nào", "khóa luận học như thế nào", "Khóa luận tốt nghiệp học như thế nào",
    ]
    for index, case in enumerate(conversation):
        assert case["split"] == "dev" and case["major"] == "computer_science"
        asked = [t["text"] for t in case["history"] if t["role"] == "user"]
        assert asked == [c["question"] for c in conversation[:index]]


# --- Scoring ---------------------------------------------------------------------------------


def test_score_case_scores_only_stated_fields():
    expected = {"dataset": "f2", "course_codes": ["MAT2501", "MAT2502"], "group_key": None,
                "accept": {"intent": ["credits", "hours"]}}
    right = {"dataset": "f2", "intent": "hours", "course_codes": ["mat2502", "MAT2501"],
             "group_key": None, "detail": "full"}
    assert ev.score_case(expected, right) == dict.fromkeys(
        ("dataset", "intent", "course_codes", "group_key"), True)
    wrong = {"dataset": "f3", "intent": "careers", "course_codes": ["MAT2501"], "group_key": "V.1"}
    assert not any(ev.score_case(expected, wrong).values())


def test_other_major_null_is_scored():
    assert ev.score_case({"other_major": None}, {"other_major": "mathematics"}) == {
        "other_major": False}


def test_summary_keeps_errors_out_of_accuracy():
    f2 = {"dataset": "f2", "intent": "credits"}
    f1 = {"dataset": "f1", "intent": "careers"}
    results = [
        ev.evaluate_case(_case("a", cid="a", expected=f2), dict(f2)),
        ev.evaluate_case(_case("b", cid="b", expected=f2), {"dataset": "f2", "intent": "hours"}),
        ev.evaluate_case(_case("c", cid="c", expected=f1), None, "TimeoutError"),
    ]
    summary = ev.summarize(results)
    assert summary["f2"]["all_correct"] == {"correct": 1, "total": 2, "accuracy": 0.5}
    assert summary["f2"]["fields"]["dataset"]["accuracy"] == 1.0
    assert summary["f1"] == {**summary["f1"], "cases": 1, "errors": 1}
    assert summary["f1"]["all_correct"]["accuracy"] is None
    assert summary["overall"]["cases"] == 3 and summary["overall"]["all_correct"]["total"] == 2
    report = ev.format_report(results, summary)
    assert "intent: expected credits, actual hours" in report and "c: TimeoutError" in report


def test_run_cases_records_errors_and_limits_parallel_calls():
    lock, running, peak = threading.Lock(), [0], [0]

    def predict(case: dict) -> dict:
        with lock:
            running[0] += 1
            peak[0] = max(peak[0], running[0])
        time.sleep(0.01)
        with lock:
            running[0] -= 1
        if case["id"] == "3":
            raise ValueError("secret key AIzaXXXX")
        return {"dataset": "f2", "intent": "credits"}

    results = ev.run_cases([_case("q", cid=str(i)) for i in range(12)], predict)
    assert [r["id"] for r in results] == [str(i) for i in range(12)]
    assert results[3]["error"] == "ValueError" and results[3]["all_correct"] is None
    assert sum(r["all_correct"] is True for r in results) == 11
    assert peak[0] <= ev.MAX_PARALLEL_CALLS


def test_select_cases_splits_and_limits():
    assert {c["split"] for c in ev.select_cases(CASES, "holdout")} == {"holdout"}
    assert len(ev.select_cases(CASES, "all", 5)) == 5


# --- v1 mapping ------------------------------------------------------------------------------


def test_v1_mapping_covers_every_old_field():
    f2 = (PROGRAM_FIELDS | CATALOG_FIELDS | graph_nodes._FAST_PATH_F2_FIELDS
          | {"course_info", "name", "dependents", "credits_and_prerequisites"})
    old = ({("f1", f) for f in graph_nodes._F1_FIELDS} | {("f2", f) for f in f2}
           | {("f3", f) for f in graph_nodes._F3_FIELDS | {"official_assessment"}}
           | {(route, None) for route in ("f1", "f2", "f3")})
    assert old <= set(ev.V1_INTENTS)
    for (route, _field), intent in ev.V1_INTENTS.items():
        assert INTENT_DATASET[intent] == route
    assert ev.v1_intent("f3", "made_up") == "course_content"


def test_v1_flag_maps_blocked_and_refused_routes():
    refused = ev.v1_flag(
        {"route": "out_of_scope", "diagnostic": {"code": "evidence_unavailable"}},
        RouteDecision(route="f3", field="official_assessment", course_code="mat3507",
                      standalone_query="q"))
    assert (refused["dataset"], refused["intent"], refused["course_codes"]) == (
        "f3", "official_assessment", ["MAT3507"])
    other = ev.v1_flag({"route": "out_of_scope", "diagnostic": {
        "code": "scope_conflict", "suggested_major": "data_science"}})
    assert (other["intent"], other["other_major"]) == ("none", "data_science")
    assert ev.v1_flag({"route": "basic"})["dataset"] == "out_of_scope"


def test_v1_runs_the_guard_fast_path_without_the_model(data: HUSRAGData):
    model = _Model(AssertionError("must not be called"))
    flag = ev.v1_predictor(data, model)(_case("MAT3507 mấy tín chỉ"))
    assert model.calls == 0
    assert (flag["intent"], flag["course_codes"]) == ("credits", ["MAT3507"])
    assert (flag["course_type"], flag["detail"]) == ("all", "brief")


def test_v1_uses_the_router_and_the_course_from_history(data: HUSRAGData):
    model = _Model(RouteDecision(route="f3", field="content", standalone_query="q"))
    predict = ev.v1_predictor(data, model)
    flag = predict(_case("môn đó thì sao", history=(
        ("user", "cơ sở dữ liệu là gì"), ("assistant", "Học phần về cơ sở dữ liệu."))))
    assert model.calls == 1
    assert (flag["intent"], flag["course_codes"]) == ("course_content", ["MAT3507"])


def test_v1_failed_call_is_an_error_not_a_fallback_answer(data: HUSRAGData):
    predict = ev.v1_predictor(data, _Model(TimeoutError("secret")))
    [result] = ev.run_cases([_case("ra trường làm gì")], predict)
    assert result["error"] == "TimeoutError" and result["actual"] is None


# --- v2 --------------------------------------------------------------------------------------


@pytest.mark.parametrize("answer", ["flag", "error"])
def test_v2_passes_the_contract_arguments(monkeypatch, data: HUSRAGData, answer: str):
    seen: dict = {}

    def flag_question(model, **kwargs):
        seen.update(kwargs)
        try:
            return model.with_structured_output(QuestionFlag).invoke("prompt")
        except TimeoutError:  # a flag step that falls back must still count as a failed call
            return QuestionFlag(dataset="clarify", intent="none", standalone_question="q")

    module = ModuleType("app.hus.v2.flagging")
    module.flag_question = flag_question
    monkeypatch.setitem(sys.modules, "app.hus.v2.flagging", module)
    flag = QuestionFlag(dataset="f2", intent="credits", course_codes=["MAT3507"],
                        standalone_question="q")
    model = _Model(flag if answer == "flag" else TimeoutError())
    case = _case("thế còn CSDL", history=(("user", "GT1 mấy tín"), ("assistant", "4 tín chỉ")))
    [result] = ev.run_cases([case], ev.v2_predictor(data, model))

    assert seen["history"] == [("user", "GT1 mấy tín"), ("assistant", "4 tín chỉ")]
    assert (seen["major"], seen["version"]) == ("computer_science", "QD3568-2023")
    assert seen["courses"] and seen["groups"]
    if answer == "flag":
        assert result["actual"]["course_codes"] == ["MAT3507"] and result["all_correct"]
    else:
        assert result["error"] == "TimeoutError"
