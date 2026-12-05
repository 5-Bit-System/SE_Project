"""Diagnostic block reasons must identify the exact stage without leaking secrets."""

from __future__ import annotations

import logging
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.runnables import RunnableLambda

from app.hus import router as hus_router_mod
from app.hus.graph.schemas import GradeDecision, RewrittenQuery, RouteDecision
from app.hus.rag_loader import HUSRAGData
from app.schemas.hus import HUSQuestion
from tests.hus.conftest import auth_patch, hus_test_app, make_test_runtime


@pytest.fixture(scope="module")
def rag_data() -> HUSRAGData:
    return HUSRAGData.load_current()


def test_wrong_major_suggests_exact_major(rag_data: HUSRAGData):
    runtime = make_test_runtime(rag_data)
    res = runtime.chat(
        HUSQuestion(
            question="Ngành khoa học máy tính có bao nhiêu môn học?",
            major="data_science",
            version="QD3569-2023",
        ),
        account_id="u-diag",
    )
    ans = res.hus_answer
    assert ans.diagnostic.code == "scope_conflict"
    assert ans.diagnostic.suggested_major == "computer_science"
    assert "Khoa học dữ liệu" in ans.reply and "Khoa học máy tính và thông tin" in ans.reply
    assert not ans.citations


def test_multiple_course_codes_and_out_of_scope_diagnostics(rag_data: HUSRAGData):
    runtime = make_test_runtime(rag_data)
    multi = runtime.chat(
        HUSQuestion(question="So sánh tín chỉ MAT3533 và MAT3534", major="data_science", version="QD3569-2023"),
        account_id="u-diag",
    ).hus_answer
    assert multi.diagnostic.code == "unsupported_operation"

    oos = runtime.chat(
        HUSQuestion(question="Kỳ tới nên học môn gì?", major="data_science", version="QD3569-2023"),
        account_id="u-diag",
    ).hus_answer
    assert oos.diagnostic.code == "unsupported_operation"


def test_evidence_rejected_diagnostic_after_corrective_rag_exhausted(rag_data: HUSRAGData):
    class _RejectAllGrader:
        def with_structured_output(self, schema: type[Any]) -> RunnableLambda:
            def _call(_val: Any) -> Any:
                if schema is RouteDecision:
                    return RouteDecision(route="f1", field="introduction", standalone_query="Giới thiệu ngành")
                if schema is GradeDecision:
                    return GradeDecision(relevant_indices=[], sufficient=False, reason="Không đủ căn cứ")
                return RewrittenQuery(rewritten_query="Tổng quan ngành Khoa học dữ liệu")

            return RunnableLambda(_call)

    runtime = make_test_runtime(rag_data, chat_model=_RejectAllGrader())
    ans = runtime.chat(
        HUSQuestion(question="Giới thiệu ngành", major="data_science", version="QD3569-2023"),
        account_id="u-rej",
    ).hus_answer
    assert ans.status == "no_information"
    assert ans.diagnostic.code == "evidence_rejected"


def test_answered_contract_does_not_gain_diagnostic(rag_data: HUSRAGData):
    runtime = make_test_runtime(rag_data)
    ans = runtime.chat(
        HUSQuestion(question="MAT3533 có bao nhiêu tín chỉ?", major="data_science", version="QD3569-2023"),
        account_id="u-ok",
    ).hus_answer
    assert ans.status == "answered"
    assert "diagnostic" not in ans.model_dump(mode="json")


def test_api_logs_only_safe_diagnostic_code(rag_data: HUSRAGData, monkeypatch, caplog):
    runtime = make_test_runtime(rag_data)
    monkeypatch.setattr(hus_router_mod, "get_hus_runtime", lambda: runtime)
    caplog.set_level(logging.INFO, logger="hus.diagnostics")
    with auth_patch("u-log"), TestClient(hus_test_app()) as client:
        res = client.post(
            "/hus/chat",
            json={
                "question": "Tôi muốn biết vài điều secret-test-only",
                "major": "data_science",
                "version": "QD3569-2023",
            },
        )
    assert res.status_code == 200
    assert res.json()["hus_answer"]["diagnostic"]["code"] == "clarification_required"
    logs = [r.getMessage() for r in caplog.records if r.name == "hus.diagnostics"]
    assert logs == ["hus_chat_block code=clarification_required"]
    assert "secret-test-only" not in "\n".join(logs)
