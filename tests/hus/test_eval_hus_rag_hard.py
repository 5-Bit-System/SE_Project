"""Offline checks for the hard_v1 HUS RAG evaluation pack and its evaluator."""

import json
from pathlib import Path

import pytest

from app.hus.f2_lookup import lookup_f2_course_facts
from app.hus.rag_loader import HUSRAGData
from tools.eval_hus_rag_hard import check_turn, load_pack, validate_pack

ROOT = Path(__file__).resolve().parents[2]
PACK = ROOT / "data/hus/evaluation/hard_v1/cases.jsonl"


@pytest.fixture(scope="module")
def data():
    return HUSRAGData.load_current()


def _answer(reply="", **kw):
    return {"status": "answered", "dataset": None, "reply": reply, "facts": {}, "cited_chunk_ids": [], **kw}


def test_check_turn_accent_insensitive_include():
    expect = {"status": "answered", "must_include": [["Giải tích 1", "MAT2302"]]}
    assert check_turn(expect, _answer("Tiên quyết là giai tich 1.")) == {"status": True, "must_include": True}


def test_check_turn_include_needs_every_group():
    expect = {"status": "answered", "must_include": [["MAT2302"], ["5 tín chỉ"]]}
    assert check_turn(expect, _answer("Cần học MAT2302 trước."))["must_include"] is False


def test_check_turn_forbidden_phrase():
    expect = {"status": "answered", "must_not_include": ["MAT9999"]}
    assert check_turn(expect, _answer("Tiên quyết là MAT9999."))["must_not_include"] is False


def test_check_turn_only_defined_checks():
    assert check_turn({"status": "no_information"}, _answer(status="no_information")) == {"status": True}


def test_check_turn_cite_any():
    expect = {"status": "answered", "cite_any": ["a", "b"]}
    assert check_turn(expect, _answer(cited_chunk_ids=["c", "b"]))["cite_any"] is True
    assert check_turn(expect, _answer(cited_chunk_ids=["c"]))["cite_any"] is False


def test_check_turn_facts_credits_and_prerequisites():
    expect = {"status": "answered", "facts": {"course_code": "MAT2303", "credits": 5, "prerequisites": ["MAT2302"]}}
    good = _answer("MAT2303 có 5 tín chỉ, tiên quyết MAT2302.")
    assert check_turn(expect, good)["facts"] is True
    assert check_turn(expect, _answer("MAT2303 có 4 tín chỉ, tiên quyết MAT2302."))["facts"] is False
    assert check_turn(expect, _answer("MAT2303 có 5 tín chỉ, không có tiên quyết."))["facts"] is False


def _case(**kw):
    case = {
        "case_id": "T-1",
        "category": "course_by_name",
        "major": "mathematics",
        "version": "QD3565-2023",
        "allow_generated_reference": False,
        "turns": [{"question": "Giải tích 2 mấy tín?", "expect": {"status": "answered"}}],
    }
    case.update(kw)
    return case


def test_validate_pack_rejects_unknown_chunk_and_wrong_credits(data):
    real = lookup_f2_course_facts(data, course_code="MAT2303", major="mathematics", version="QD3565-2023")
    bad = _case(turns=[{
        "question": "x",
        "expect": {"status": "answered", "cite_any": ["nope"],
                   "facts": {"course_code": "MAT2303", "credits": real["credits"] + 1}},
    }])
    errors = validate_pack([bad], data)
    assert len(errors) == 2
    assert any("nope" in e for e in errors) and any("credits" in e for e in errors)


def test_validate_pack_rejects_duplicates_bad_scope_and_status(data):
    cases = [_case(), _case(), _case(case_id="T-2", version="1999"),
             _case(case_id="T-3", turns=[{"question": "x", "expect": {"status": "maybe"}}])]
    errors = validate_pack(cases, data)
    assert any("duplicate" in e for e in errors)
    assert any("T-2" in e for e in errors)
    assert any("T-3" in e for e in errors)


def test_validate_pack_accepts_real_gold(data):
    real = lookup_f2_course_facts(data, course_code="MAT2303", major="mathematics", version="QD3565-2023")
    f1 = data.chunks("f1", major="mathematics")[0].chunk_id
    good = _case(turns=[{"question": "x", "expect": {
        "status": "answered", "cite_any": [f1],
        "facts": {"course_code": "MAT2303", "credits": real["credits"], "prerequisites": ["MAT2302"]}}}])
    assert validate_pack([good], data) == []


def test_load_pack_reads_jsonl(tmp_path):
    p = tmp_path / "cases.jsonl"
    p.write_text(json.dumps(_case()) + "\n\n", encoding="utf-8")
    assert [c["case_id"] for c in load_pack(p)] == ["T-1"]


def test_committed_pack_is_valid(data):
    if not PACK.exists():
        pytest.skip("hard_v1 pack not authored yet")
    cases = load_pack(PACK)
    assert validate_pack(cases, data) == []
    assert len(cases) >= 100


# --- runner and report (Task 2) ---------------------------------------------------------

from app.schemas.hus import HUSAnswer, HUSChatReply  # noqa: E402
from tools.eval_hus_rag_hard import report, run_pack  # noqa: E402


def _reply(text, status="answered"):
    return HUSChatReply(mode="hus_rag", reply=text,
                        hus_answer=HUSAnswer(reply=text, status=status, major="mathematics"))


def _two_turn_case(cid="R-1"):
    return _case(case_id=cid, turns=[
        {"question": "Giải tích 2 mấy tín?", "expect": {"status": "answered", "must_include": [["5"]]}},
        {"question": "Môn đó tiên quyết gì?", "expect": {"status": "answered"}},
    ])


def _rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_run_pack_shares_conversation_within_case(tmp_path):
    calls = []

    def chat(question, account_id, conversation_id):
        calls.append((question.question, account_id, conversation_id))
        return _reply("5 tín chỉ")

    out = tmp_path / "results.jsonl"
    run_pack([_two_turn_case()], chat, lambda *a: None, out, repeats=2)
    assert len(calls) == 4
    assert calls[0][1:] == calls[1][1:]
    assert calls[2][1:] == calls[3][1:]
    assert calls[0][2] != calls[2][2]
    rows = _rows(out)
    assert [(r["case_id"], r["repeat"]) for r in rows] == [("R-1", 0), ("R-1", 1)]
    assert rows[0]["turns"][0]["checks"] == {"status": True, "must_include": True}


def test_run_pack_records_error_and_continues(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "SECRET")

    def chat(question, account_id, conversation_id):
        if question.question.startswith("Giải tích"):
            raise RuntimeError("429 RESOURCE_EXHAUSTED key=SECRET")
        return _reply("ok")

    other = _case(case_id="R-2", turns=[{"question": "Xin chào ngành", "expect": {"status": "answered"}}])
    out = tmp_path / "results.jsonl"
    run_pack([_two_turn_case(), other], chat, lambda *a: None, out, repeats=1)
    rows = {r["case_id"]: r for r in _rows(out)}
    assert "SECRET" not in out.read_text(encoding="utf-8")
    assert "429" in rows["R-1"]["turns"][0]["error"]
    assert rows["R-2"]["turns"][0]["checks"]["status"] is True


def test_run_pack_resumes_and_retries_errors(tmp_path):
    state = {"fail": True, "calls": 0}

    def chat(question, account_id, conversation_id):
        state["calls"] += 1
        if state["fail"] and question.question.startswith("Xin"):
            raise RuntimeError("quota")
        return _reply("5")

    cases = [_two_turn_case(), _case(case_id="R-2", turns=[{"question": "Xin chào", "expect": {"status": "answered"}}])]
    out = tmp_path / "results.jsonl"
    run_pack(cases, chat, lambda *a: None, out, repeats=1)
    state.update(fail=False, calls=0)
    run_pack(cases, chat, lambda *a: None, out, repeats=1)
    assert state["calls"] == 1
    rows = _rows(out)
    assert sorted(r["case_id"] for r in rows) == ["R-1", "R-2"]
    assert all(not t.get("error") for r in rows for t in r["turns"])


def test_run_pack_judges_only_answered_turns(tmp_path):
    seen = []

    def judge(question, reply, points, quotes):
        seen.append(question)
        return {"correctness": 2, "completeness": 1, "groundedness": 2}

    case = _case(turns=[{"question": "a", "expect": {"status": "answered", "points": ["p"]}},
                        {"question": "b", "expect": {"status": "no_information"}}])
    replies = iter([_reply("x"), _reply("không có", status="no_information")])
    out = tmp_path / "results.jsonl"
    run_pack([case], lambda *a: next(replies), judge, out, repeats=1)
    turns = _rows(out)[0]["turns"]
    assert seen == ["a"]
    assert turns[0]["judge"]["completeness"] == 1 and turns[1]["judge"] is None


def _row(cid, repeat, passed, judge):
    return {"case_id": cid, "repeat": repeat,
            "turns": [{"checks": {"status": passed}, "judge": judge, "error": None, "status": "answered"}]}


def test_report_counts_unstable_and_judge_missing():
    cases = [_case(case_id="A"), _case(case_id="B", category="false_premise")]
    good = {"correctness": 2, "completeness": 2, "groundedness": 2}
    rows = [_row("A", 0, True, good), _row("A", 1, False, None), _row("B", 0, True, good), _row("B", 1, True, good)]
    rep = report(rows, cases)
    assert rep["overall"]["unstable_cases"] == 1
    assert rep["overall"]["judge_missing"] == 1
    assert rep["overall"]["turn_pass"] == 0.75
    assert rep["by_category"]["false_premise"]["turn_pass"] == 1.0
    assert rep["overall"]["judge"]["correctness"] == 2.0


def test_run_pack_records_judge_error(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "SECRET")

    def judge(*_):
        raise RuntimeError("429 quota for key SECRET")

    out = tmp_path / "results.jsonl"
    run_pack([_case()], lambda *a: _reply("x"), judge, out, repeats=1)
    turn = _rows(out)[0]["turns"][0]
    assert turn["judge"] is None and "429" in turn["judge_error"] and "SECRET" not in turn["judge_error"]


def test_run_pack_skips_judge_when_refusal_expected(tmp_path):
    seen = []
    case = _case(turns=[{"question": "Học phí bao nhiêu?", "expect": {"status": "no_information"}}])
    run_pack([case], lambda *a: _reply("10 triệu"), lambda *a: seen.append(a), tmp_path / "r.jsonl", repeats=1)
    assert seen == []


def test_report_judges_only_turns_expected_answered():
    cases = [_case(case_id="A"), _case(case_id="N", turns=[{"question": "q", "expect": {"status": "no_information"}}])]
    zero = {"correctness": 0, "completeness": 0, "groundedness": 0}
    full = {"correctness": 2, "completeness": 2, "groundedness": 2}
    rows = [_row("A", 0, True, zero), _row("N", 0, False, full), _row("N", 1, False, None)]
    rep = report(rows, cases)
    assert rep["overall"]["judge"]["correctness"] == 0.0
    assert rep["overall"]["judge_missing"] == 0


def test_run_pack_marks_llm_fallback_as_error(tmp_path, monkeypatch):
    import logging

    monkeypatch.setenv("GEMINI_API_KEY", "SECRET")

    def chat(*_):
        logging.getLogger("app.hus.graph.nodes").warning(
            "LLM router failed (%s); falling back to deterministic routing", "429 RESOURCE_EXHAUSTED key SECRET")
        return _reply("Cần mã học phần.", status="needs_clarification")

    out = tmp_path / "results.jsonl"
    run_pack([_case()], chat, lambda *a: None, out, repeats=1)
    turn = _rows(out)[0]["turns"][0]
    assert turn["error"].startswith("llm_fallback") and "RESOURCE_EXHAUSTED" in turn["error"]
    assert "SECRET" not in turn["error"]
    run_pack([_case()], lambda *a: _reply("5 tín chỉ"), lambda *a: None, out, repeats=1)
    assert [t["error"] for t in _rows(out)[0]["turns"]] == [None]


def test_run_pack_records_invalid_request_and_continues(tmp_path):
    bad = _case(case_id="BAD", turns=[{"question": "x" * 1001, "expect": {"status": "answered"}}])
    out = tmp_path / "results.jsonl"
    run_pack([bad, _case(case_id="OK")], lambda *a: _reply("5 tín chỉ"), lambda *a: None, out, repeats=1)
    rows = {r["case_id"]: r for r in _rows(out)}
    assert "validation error for HUSQuestion" in rows["BAD"]["turns"][0]["error"]
    assert rows["OK"]["turns"][0]["error"] is None


def test_run_pack_resumes_after_truncated_last_line(tmp_path):
    out = tmp_path / "results.jsonl"
    run_pack([_case(case_id="A")], lambda *a: _reply("5 tín chỉ"), lambda *a: None, out, repeats=1)
    with out.open("a", encoding="utf-8") as fh:
        fh.write('{"case_id": "B", "repeat": 0, "tur')
    run_pack([_case(case_id="A"), _case(case_id="B")], lambda *a: _reply("5 tín chỉ"), lambda *a: None, out, repeats=1)
    assert sorted(r["case_id"] for r in _rows(out)) == ["A", "B"]


def test_validate_pack_checks_group_and_program_gold(data):
    case = _case(turns=[
        {"question": "q", "expect": {"status": "answered", "group": {"group_key": "V.2.3", "min_credits": 14, "courses": 12}}},
        {"question": "q", "expect": {"status": "answered", "program_credits": 130}},
    ])
    errors = validate_pack([case], data)
    assert any("V.2.3 min_credits 14 != release 15" in e for e in errors)
    assert any("program_credits 130 != release 135" in e for e in errors)
    good = _case(turns=[{"question": "q", "expect": {"status": "answered", "program_credits": 135,
                                                         "group": {"group_key": "V.2.3", "min_credits": 15, "courses": 12}}}])
    assert validate_pack([good], data) == []


def test_credits_check_ignores_other_courses_numbers():
    expect = {"course_code": "MAT2303", "credits": 5}
    wrong = {"reply": "MAT2303 có 4 tín chỉ; tiên quyết MAT2302 (5 tín chỉ).", "facts": {}}
    right = {"reply": "Tiên quyết MAT2302 (4 tín chỉ). MAT2303 Giải tích 2 có 5 tín chỉ.", "facts": {}}
    assert check_turn({"status": "answered", "facts": expect}, {**wrong, "status": "answered"})["facts"] is False
    assert check_turn({"status": "answered", "facts": expect}, {**right, "status": "answered"})["facts"] is True


def test_committed_pack_has_no_bare_small_number_phrases():
    if not PACK.exists():
        pytest.skip("pack not authored yet")
    bare = [(c["case_id"], p) for c in load_pack(PACK) for t in c["turns"]
            for group in t["expect"].get("must_include") or [] for p in group
            if p.strip().isdigit() and int(p) < 1000]
    assert bare == []


def test_run_pack_pauses_between_turns(tmp_path, monkeypatch):
    import tools.eval_hus_rag_hard as mod

    slept = []
    monkeypatch.setattr(mod.time, "sleep", slept.append)
    run_pack([_two_turn_case()], lambda *a: _reply("5 tín chỉ"), lambda *a: None, tmp_path / "r.jsonl", repeats=1, pause=2.5)
    assert slept == [2.5, 2.5]
