"""Check HUS Lookup source scope through its workspace API with a mock provider."""

import json
import re

import httpx
import pytest
from fastapi.testclient import TestClient

from app.hus.llm.auto import AutoLLMPolicy
from app.main import app
from app.services.hus_service import get_hus_answerer
from tests.hus.llm.test_pipeline import completion, transport


@pytest.fixture(scope="module")
def _warm_hus_answerer():
    mp = pytest.MonkeyPatch()
    mp.setenv("HUS_RETRIEVAL_MODE", "lexical")
    mp.setenv("HUS_ANSWER_POLICY", "grounded_rag")
    mp.delenv("HUS_RAG_ROOT", raising=False)
    get_hus_answerer.cache_clear()
    get_hus_answerer()
    try:
        yield
    finally:
        get_hus_answerer.cache_clear()
        mp.undo()


@pytest.fixture
def lookup(monkeypatch, _warm_hus_answerer):
    monkeypatch.setenv("HUS_LLM_ENABLED", "true")
    monkeypatch.setenv("HUS_LLM_API_KEY", "synthetic-lookup-scope-key")
    monkeypatch.setenv("HUS_LLM_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setenv("HUS_LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai")
    monkeypatch.setenv("HUS_RETRIEVAL_MODE", "lexical")
    monkeypatch.setenv("HUS_ANSWER_POLICY", "grounded_rag")
    monkeypatch.delenv("HUS_RAG_ROOT", raising=False)
    monkeypatch.setattr("app.hus.router.auto_policy", AutoLLMPolicy())
    with TestClient(app) as client:
        yield client


def _payload(request):
    return json.loads(json.loads(request.content)["messages"][-1]["content"])


def _answer(chunk, reply_vi):
    return httpx.Response(200, json=completion({
        "kind": "grounded_rag_v1",
        "decision": "answered",
        "dataset": chunk["dataset"],
        "condition_audit": {"has_unverified_condition_or_negation": False, "note": ""},
        "used_chunk_ids": [chunk["chunk_id"]],
        "reply_vi": reply_vi,
    }))


@pytest.mark.parametrize(("question", "major", "version", "field", "source_kind", "mime", "magic"), [
    ("Mục tiêu đào tạo ngành Toán tin theo bản PDF năm 2015 gồm những ý nào?",
     "mathematics_informatics", "2015", "objectives", "pdf", "application/pdf", b"%PDF-"),
    ("Theo bản DOCX, ngành KHMTTT có thể học tiếp sau đại học như thế nào?",
     "computer_science", "2023", "further_study", "file",
     "application/vnd.openxmlformats-officedocument.wordprocessingml.document", b"PK"),
])
def test_lookup_f1_cites_the_requested_document(
    lookup, monkeypatch, question, major, version, field, source_kind, mime, magic,
):
    quoted = []

    def respond(request):
        chunks = _payload(request)["retrieved_chunks"]
        assert chunks and all((c["dataset"], c["version"], c["field"]) == ("f1", version, field) for c in chunks)
        source = chunks[0]
        sentence = next(
            line.strip(" #*-") for line in re.split(r"(?<=[.!?])\s+|\n", source["quote"])
            if len(line.strip()) > 50
        )
        quoted.append(sentence)
        return _answer(source, sentence)

    calls = transport(monkeypatch, respond)
    response = lookup.post("/hus/chat", json={
        "question": question, "major": major, "dataset": "f1", "version": version,
        "field": field, "allow_llm_rewrite": True,
    })
    assert response.status_code == 200 and len(calls) == 1
    body = response.json()
    assert body["generation"]["used"] is True
    answer = body["hus_answer"]
    assert answer["status"] == "answered" and answer["version"] == version
    citation, = answer["citations"]
    assert citation["evidence_kind"] == source_kind and citation["media_type"] == mime
    assert quoted[0] in body["reply"] and quoted[0] in citation["quote"]
    source_file = lookup.get(citation["open_url"])
    assert source_file.status_code == 200 and source_file.content.startswith(magic)


def test_lookup_f1_missing_pdf_does_not_substitute_a_web_source(lookup, monkeypatch):
    calls = transport(monkeypatch, lambda _: httpx.Response(503))
    response = lookup.post("/hus/chat", json={
        "question": "Giới thiệu ngành Khoa học dữ liệu theo bản PDF?",
        "major": "data_science", "version": "QD3569-2023", "dataset": "f1",
        "field": "introduction", "allow_llm_rewrite": True,
    })
    assert response.status_code == 200 and not calls
    answer = response.json()["hus_answer"]
    assert answer["status"] == "no_information" and not answer["citations"] and not answer.get("source_choices")


def test_lookup_f3_wrong_curriculum_cannot_borrow_a_profile(lookup, monkeypatch):
    calls = transport(monkeypatch, lambda _: httpx.Response(503))
    response = lookup.post("/hus/chat", json={
        "question": "Nội dung học phần MAT3533?", "major": "data_science",
        "version": "QD3565-2023", "dataset": "f3", "field": "content", "course_code": "MAT3533",
        "allow_llm_rewrite": True, "allow_generated_reference": True,
    })
    assert response.status_code == 200 and not calls
    answer = response.json()["hus_answer"]
    assert answer["status"] == "no_information" and not answer["citations"]


@pytest.mark.parametrize("invented_claim", [None, "Học phần đánh giá bằng vấn đáp.",
                                          "Học phần yêu cầu học trước môn giải tích."])
def test_lookup_f3_checks_claims_against_the_cited_profile(lookup, monkeypatch, invented_claim):
    evidence = []

    def respond(request):
        chunks = _payload(request)["retrieved_chunks"]
        assert chunks
        assert all((c["dataset"], c["version"], c["course_code"], c["field"]) == (
            "f3", "QD3569-2023", "MAT3533", "content",
        ) for c in chunks)
        source = chunks[0]
        evidence.append(source["quote"])
        return _answer(source, invented_claim or source["quote"])

    calls = transport(monkeypatch, respond)
    response = lookup.post("/hus/chat", json={
        "question": "Nội dung học phần MAT3533?", "major": "data_science",
        "version": "QD3569-2023", "dataset": "f3", "field": "content", "course_code": "MAT3533",
        "allow_llm_rewrite": True, "allow_generated_reference": True,
    })
    assert response.status_code == 200 and len(calls) == 1
    body = response.json()
    if invented_claim:
        assert invented_claim not in body["reply"]
        assert not body.get("generation", {}).get("used", False)
    else:
        assert body["generation"]["used"] is True
        answer = body["hus_answer"]
        assert answer["status"] == "answered" and answer["version"] == "QD3569-2023"
        citation, = answer["citations"]
        assert citation["evidence_kind"] == "ai" and citation["metadata"]["course_code"] == "MAT3533"
        assert evidence[0] == citation["quote"] and evidence[0] in body["reply"]
