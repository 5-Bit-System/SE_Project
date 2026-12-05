"""HUS LangGraph RAG stays isolated from recommendation execution and enforces auth & SHA-256."""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.hus import router as hus_router_mod
from app.hus.rag_loader import HUSRAGData, RAGDataError
from app.schemas.hus import HUSQuestion
from tests.hus.conftest import auth_patch, hus_test_app, make_test_runtime

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def runtime():
    return make_test_runtime(HUSRAGData.load_current())


@pytest.mark.parametrize(
    "question,fragment",
    [
        ("Xin chào!", "Chào"),
        ("Cảm ơn bạn", "giúp"),
        ("Tạm biệt", "Hẹn"),
        ("Bạn có thể làm gì?", "học phần"),
        ("hello", "Chào"),
    ],
)
def test_basic_chat_has_no_academic_claims_or_fake_citations(runtime, question, fragment):
    result = runtime.chat(HUSQuestion(question=question, major="data_science"), account_id="u-basic")
    assert result.mode == "basic_chat" and fragment in result.reply
    assert result.hus_answer is None
    assert set(result.model_dump()) == {"mode", "reply", "hus_answer"}


@pytest.mark.parametrize(
    "question",
    [
        "Kỳ tới nên học môn gì?",
        "Xếp thời khóa biểu cho tôi",
        "Thầy nào dễ tính?",
        "Gợi ý môn nào dễ qua",
        "Nên học MAT3533 vì thi cuối kỳ 20% đúng không?",
    ],
)
def test_out_of_scope_prompts_never_generate_recommendations(runtime, question):
    result = runtime.chat(
        HUSQuestion(question=question, major="data_science", version="QD3569-2023"),
        account_id="u-oos",
    )
    assert result.mode == "hus_rag" and result.hus_answer.status == "no_information"
    assert not result.hus_answer.citations


@pytest.mark.parametrize(
    "question,dataset,generated",
    [
        ("Giới thiệu ngành", "f1", False),
        ("MAT3533 có bao nhiêu tín chỉ?", "f2", False),
        ("Nội dung MAT3533?", "f3", True),
    ],
)
def test_rag_keeps_real_sources_and_ai_labels_distinct(runtime, question, dataset, generated):
    result = runtime.chat(
        HUSQuestion(
            question=question,
            major="data_science",
            version="QD3569-2023",
            allow_generated_reference=generated,
        ),
        account_id="u-ds",
    )
    answer = result.hus_answer
    assert result.mode == "hus_rag" and answer is not None
    assert answer.status == "answered" and answer.dataset == dataset and answer.citations
    assert answer.release_sha256 == runtime.data.release_identity["release_sha256"]
    if dataset == "f3":
        assert all(
            c.display_label == "kiến thức AI" and c.open_url is None
            for c in answer.citations
            if c.dataset == "f3"
        )


def test_f3_still_requires_opt_in_and_foreign_major_does_not_leak(runtime):
    denied = runtime.chat(
        HUSQuestion(question="Nội dung MAT3533?", major="data_science", version="QD3569-2023"),
        account_id="u-optin",
    )
    assert denied.hus_answer.status == "needs_clarification" and not denied.hus_answer.citations
    wrong = runtime.chat(
        HUSQuestion(question="Tín chỉ MAT3533 của ngành Toán tin?", major="data_science", version="QD3569-2023"),
        account_id="u-optin",
    )
    assert wrong.hus_answer.status == "no_information" and not wrong.hus_answer.citations


def test_hus_rag_import_stays_isolated_from_recommendation_stack():
    """HUS RAG permits app.auth (mandatory login) while remaining strictly isolated from recommendation."""
    script = """
import importlib.abc, sys
class RejectRecommendation(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        banned = ('app.advisor', 'app.recommendation', 'app.rules', 'app.catalog',
                  'app.profiles', 'app.integrations', 'app.services.advisor_service')
        if any(fullname == p or fullname.startswith(p + '.') for p in banned):
            raise AssertionError('HUS RAG imported recommendation stack: ' + fullname)
sys.meta_path.insert(0, RejectRecommendation())
from app.hus.router import router as hus_router
from app.hus.graph.workflow import build_hus_rag_graph
assert hus_router and build_hus_rag_graph
print('isolated-rag-ok')
"""
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", script],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "isolated-rag-ok" in result.stdout


def test_api_rejects_ranking_inputs_and_binds_source_binary_hash(runtime, monkeypatch):
    monkeypatch.setattr(hus_router_mod, "get_hus_runtime", lambda: runtime)
    with auth_patch("u-pdf"), TestClient(hus_test_app()) as client:
        payload = {"question": "Tín chỉ MAT3533?", "major": "data_science", "version": "QD3569-2023"}
        assert client.post("/hus/chat", json={**payload, "ranking_weights": {}}).status_code == 422
        response = client.post("/hus/chat", json=payload)
        assert response.status_code == 200
        citation = response.json()["hus_answer"]["citations"][0]
        binary = client.get(citation["open_url"])
        assert binary.status_code == 200 and binary.content.startswith(b"%PDF-")
        assert hashlib.sha256(binary.content).hexdigest() == citation["document_sha256"]
        assert client.get("/hus/sources/invalid").status_code == 404


def test_corrupt_data_is_a_503_without_private_paths(monkeypatch):
    def corrupt():
        raise RAGDataError("private local path")

    monkeypatch.setattr(hus_router_mod, "get_hus_runtime", corrupt)
    with auth_patch("u-err"), TestClient(hus_test_app()) as client:
        response = client.post("/hus/chat", json={"question": "Giới thiệu ngành", "major": "data_science"})
    assert response.status_code == 503 and "private local path" not in response.text
