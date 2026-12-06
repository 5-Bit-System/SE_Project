"""Smoke tests for the offline HUS paraphrase measurement harness."""

from __future__ import annotations

from tools.hus_paraphrase_probe import PARAPHRASE_CASES, run_probe

REQUIRED_KEYS = {"category", "question", "status", "dataset", "field", "diagnostic"}


def test_paraphrase_probe_smoke():
    reduced_cases = [
        case for case in PARAPHRASE_CASES if case[0] == "credits_by_code"
    ][:2] + [
        case for case in PARAPHRASE_CASES if case[0] == "out_of_scope"
    ][:1]

    results = run_probe(cases=reduced_cases)

    assert isinstance(results, list)
    assert len(results) == len(reduced_cases)
    for item in results:
        assert isinstance(item, dict)
        assert REQUIRED_KEYS.issubset(item.keys())

    credits_results = [r for r in results if r["category"] == "credits_by_code"]
    assert any(r["status"] == "answered" for r in credits_results)
