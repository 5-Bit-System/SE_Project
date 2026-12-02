"""Unit tests and shared fixture parity tests for GPA improvement solver and advisory gates."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest

from app.academic_policies import (
    GPA_GATE_POLICY_VERSION,
    gpa_gate_view,
    gpa_gates,
)
from app.catalog_contracts import EXPECTED_PROGRAM_IDS
from app.models import Catalog, Course, Program
from app.recommendation.gpa_improvement import (
    SCALE,
    GpaAttempt,
    build_ledger,
    gate_status,
    solve_outlook,
    what_if,
)
from app.recommendation.scoring import compute_transcript_context, gpa_thesis_advisory

FIXTURE_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "gpa_solver_cases.json"
FIXTURE_DATA = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def _to_attempts(raw_attempts: list[dict]) -> list[GpaAttempt]:
    attempts: list[GpaAttempt] = []
    for row in raw_attempts:
        grade4 = row.get("grade4")
        grade4_units = (
            None if grade4 is None else int(Decimal(str(grade4)) * SCALE)
        )
        attempts.append(
            GpaAttempt(
                code=row["code"],
                name=row["name"],
                credits=int(row["credits"]),
                letter=row["letter"],
                grade4_units=grade4_units,
            )
        )
    return attempts


def test_fixture_has_all_13_cases():
    assert len(FIXTURE_DATA["cases"]) == 13


@pytest.mark.parametrize("case", FIXTURE_DATA["cases"], ids=lambda c: c["id"])
def test_gpa_solver_fixture_parity(case: dict):
    attempts = _to_attempts(case["attempts"])
    future_credits = int(case.get("future_credits", 0))
    target = case["target"]
    assumptions = case.get("assumptions")

    if "expect_error" in case:
        with pytest.raises(ValueError, match=case["expect_error"]):
            if assumptions is not None:
                what_if(
                    attempts,
                    target=target,
                    assumptions=assumptions,
                    future_credits=future_credits,
                )
            else:
                ledger = build_ledger(attempts, future_credits=future_credits)
                solve_outlook(ledger, target)
        return

    if assumptions is not None:
        outlook = what_if(
            attempts,
            target=target,
            assumptions=assumptions,
            future_credits=future_credits,
        )
    else:
        ledger = build_ledger(attempts, future_credits=future_credits)
        outlook = solve_outlook(ledger, target)

    expected = case["expect"]
    assert outlook.state == expected["state"]
    assert outlook.required_level == expected["required_level"]
    assert float(outlook.current_gpa4) == pytest.approx(expected["current_gpa4"])
    assert float(outlook.max_gpa4) == pytest.approx(expected["max_gpa4"])
    assert outlook.counted_credits == expected["counted_credits"]

    actual_items = [
        {
            "code": item.code,
            "min_letter": item.min_letter,
            "impact": float(item.impact),
        }
        for item in outlook.items
    ]
    assert actual_items == expected["items"]


def test_gate_status_values_and_boundaries():
    assert gate_status(None, Decimal("2.00"), verified=True) == "unknown"
    assert gate_status(Decimal("1.99"), Decimal("2.00"), verified=True) == "below"
    assert gate_status(Decimal("2.00"), Decimal("2.00"), verified=True) == "ok"
    assert gate_status(Decimal("2.69"), Decimal("2.70"), verified=False) == "below"
    assert gate_status(Decimal("2.70"), Decimal("2.70"), verified=False) == "ok"
    assert gate_status(3.60, 2.70, verified=False) == "ok"


def test_gpa_gates_are_draft_unverified_for_all_expected_programs():
    assert GPA_GATE_POLICY_VERSION == "vnu-gpa-gate-v1"
    for program_id in EXPECTED_PROGRAM_IDS:
        gates = gpa_gates(program_id)
        assert set(gates) == {"graduation", "thesis"}
        grad_view = gpa_gate_view(gates["graduation"])
        thesis_view = gpa_gate_view(gates["thesis"])
        assert grad_view["min_gpa4"] == 2.0
        assert grad_view["verified"] is True
        assert "vnu_3626_2022.pdf#page=48" in grad_view["source_ref"]
        assert grad_view["customizable"] is False
        assert grad_view["user_configured"] is False
        assert thesis_view["min_gpa4"] == 2.7
        assert thesis_view["verified"] is False
        assert thesis_view["customizable"] is True
        assert thesis_view["user_configured"] is False
        assert grad_view["policy_version"] == GPA_GATE_POLICY_VERSION
        assert thesis_view["policy_version"] == GPA_GATE_POLICY_VERSION
        custom_thesis = gpa_gate_view(
            gates["thesis"], min_gpa4=Decimal("3.00"), user_configured=True
        )
        assert custom_thesis["min_gpa4"] == 3.0
        assert custom_thesis["verified"] is False
        assert custom_thesis["customizable"] is True
        assert custom_thesis["user_configured"] is True
    assert gpa_gates("unknown-program-id") == {}


def test_gpa_thesis_advisory_threshold_and_none():
    catalog = Catalog(
        program=Program(
            program_id="synthetic",
            name="Synthetic",
            total_credits=10,
            catalog_status="verified",
            source_file="synthetic",
            source_pages="1",
        ),
        courses=[
            Course(
                code="SYN101",
                name="Course 1",
                credits=3,
                block="major",
                prerequisite_status="verified",
                source_status="verified",
            ),
        ],
    )
    ctx_none = compute_transcript_context(catalog, set(), cumulative_gpa4=None)
    assert gpa_thesis_advisory(ctx_none) is None

    ctx_ok = compute_transcript_context(catalog, set(), cumulative_gpa4=2.70)
    assert gpa_thesis_advisory(ctx_ok) is None

    ctx_low = compute_transcript_context(catalog, set(), cumulative_gpa4=2.20)
    warning = gpa_thesis_advisory(ctx_low)
    assert warning is not None
    assert "2.20" in warning
    assert "2.70" in warning
    assert "khóa luận" in warning.lower()

    ctx_mid = compute_transcript_context(catalog, set(), cumulative_gpa4=2.85)
    assert gpa_thesis_advisory(ctx_mid) is None
    custom_warning = gpa_thesis_advisory(ctx_mid, thesis_min_gpa4=3.00)
    assert custom_warning is not None
    assert "2.85" in custom_warning
    assert "3.00" in custom_warning
