"""Offline checks for the hard_v1 HUS RAG evaluation pack and its evaluator."""

import json
from pathlib import Path

import pytest

from app.hus.f2_lookup import lookup_f2_course_facts
from app.hus.rag_loader import HUSRAGData
from tools.eval_hus_rag_hard import check_turn, load_pack, validate_pack

ROOT = Path(__file__).resolve().parents[2]
PACK = ROOT / "data/hus/evaluation/hard_v1/cases.jsonl"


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


def test_validate_pack_rejects_unknown_chunk_and_wrong_credits():
    data = HUSRAGData.load_current()
    real = lookup_f2_course_facts(data, course_code="MAT2303", major="mathematics", version="QD3565-2023")
    bad = _case(turns=[{
        "question": "x",
        "expect": {"status": "answered", "cite_any": ["nope"],
                   "facts": {"course_code": "MAT2303", "credits": real["credits"] + 1}},
    }])
    errors = validate_pack([bad], data)
    assert len(errors) == 2
    assert any("nope" in e for e in errors) and any("credits" in e for e in errors)


def test_validate_pack_rejects_duplicates_bad_scope_and_status():
    data = HUSRAGData.load_current()
    cases = [_case(), _case(), _case(case_id="T-2", version="1999"),
             _case(case_id="T-3", turns=[{"question": "x", "expect": {"status": "maybe"}}])]
    errors = validate_pack(cases, data)
    assert any("duplicate" in e for e in errors)
    assert any("T-2" in e for e in errors)
    assert any("T-3" in e for e in errors)


def test_validate_pack_accepts_real_gold():
    data = HUSRAGData.load_current()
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


def test_committed_pack_is_valid():
    if not PACK.exists():
        pytest.skip("hard_v1 pack not authored yet")
    cases = load_pack(PACK)
    assert validate_pack(cases, HUSRAGData.load_current()) == []
    assert len(cases) >= 100
