"""Structured program facts never require a course or invent missing numbers."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.hus import portable_adapter
from app.hus.citations import CitationResolver
from app.hus.f2_lookup import build_f2_extractive_answer
from app.hus.rag_loader import HUSRAGData, RAGDataError
from app.schemas.hus import HUSQuestion

SCOPES = [
    ("mathematics", "QD3565-2023", 135, 12),
    ("mathematics_informatics", "QD3567-2023", 132, 9),
    ("computer_science", "QD3568-2023", 129, 9),
    ("data_science", "QD3569-2023", 127, 12),
]


@pytest.fixture(scope="module")
def ctx():
    data = HUSRAGData.load_current()
    return data, CitationResolver(data)


@pytest.mark.parametrize("major,version,credits,count", SCOPES)
def test_program_credits_and_groups_have_exact_scope_and_source(ctx, major, version, credits, count):
    data, resolver = ctx
    req = HUSQuestion(question="Tổng tín chỉ chương trình?", major=major, version=version)
    ans = build_f2_extractive_answer(data, resolver, req, course_code=None, field="program_credits")
    assert ans.status == "answered" and ans.dataset == "f2" and ans.version == version
    assert ans.facts["value"] == {"credits_required": credits}
    review = "verified" if major == "computer_science" else "draft_unverified"
    assert ans.facts["review_status"] == review
    cit = ans.citations[0]
    assert cit.locator["json_pointer"].startswith("/tables/curricula/")
    assert cit.metadata["scope"]["major"] == major

    grp_req = HUSQuestion(question="Các nhóm kiến thức của chương trình?", major=major, version=version)
    groups = build_f2_extractive_answer(data, resolver, grp_req, course_code=None, field="program_groups")
    assert groups.status == "answered"
    assert len(groups.facts["value"]) == len(groups.citations) == count


def test_group_rules_null_notes_and_parent_child_distinct(ctx):
    data, resolver = ctx
    req_ii = HUSQuestion(question="Ghi chú nhóm II?", major="data_science", version="QD3569-2023")
    ans_ii = build_f2_extractive_answer(data, resolver, req_ii, course_code=None, field="group_rules", group_key="II")
    assert ans_ii.facts["value"]["min_credits_if_selected"] == 5
    assert ans_ii.facts["value"]["offered_credits"] == 13

    req_i = HUSQuestion(question="Ghi chú nhóm I?", major="data_science", version="QD3569-2023")
    ans_i = build_f2_extractive_answer(data, resolver, req_i, course_code=None, field="group_rules", group_key="I")
    assert ans_i.facts["value"]["offered_credits"] is None
    assert "chưa ghi" in ans_i.reply.lower()

    parent = build_f2_extractive_answer(
        data, resolver, HUSQuestion(question="Ghi chú nhóm V.2?", major="data_science", version="QD3569-2023"),
        course_code=None, field="group_rules", group_key="V.2",
    )
    child = build_f2_extractive_answer(
        data, resolver, HUSQuestion(question="Ghi chú nhóm V.2.4?", major="data_science", version="QD3569-2023"),
        course_code=None, field="group_rules", group_key="V.2.4",
    )
    assert parent.facts["value"]["min_credits_if_selected"] == 28
    assert child.facts["value"]["min_credits_if_selected"] == 9


def test_loader_returns_copies_and_missing_credits_never_zero(ctx, monkeypatch):
    data, resolver = ctx
    original = data.get_f2_program(major="data_science", version="QD3569-2023")
    assert original["credits_required"] == 127
    original["credits_required"] = -1
    assert data.get_f2_program(major="data_science", version="QD3569-2023")["credits_required"] == 127

    record = data.get_f2_program(major="data_science", version="QD3569-2023")
    record["credits_required"] = None
    monkeypatch.setattr(data, "get_f2_program", lambda **_: record)
    ans = build_f2_extractive_answer(
        data, resolver, HUSQuestion(question="Tổng tín chỉ?", major="data_science", version="QD3569-2023"),
        course_code=None, field="program_credits",
    )
    assert ans.status == "no_information" and not ans.citations


def test_every_group_quote_matches_pinned_canonical_table(ctx):
    data, resolver = ctx
    source = Path(__file__).resolve().parents[2] / "data/hus/rag/releases/hus-data-20261031-v3/evidence/canonical_f2.json"
    canonical = json.loads(source.read_bytes())
    for major, version, _, _ in SCOPES:
        req = HUSQuestion(question="Các nhóm kiến thức?", major=major, version=version)
        ans = build_f2_extractive_answer(data, resolver, req, course_code=None, field="program_groups")
        for value, citation in zip(ans.facts["value"], ans.citations, strict=True):
            idx = int(citation.locator["json_pointer"].split("/")[-1])
            raw = canonical["tables"]["official_curriculum_groups"][idx]
            assert all(raw[k] == value[k] for k in value)


@pytest.mark.parametrize(
    "filename,field,value",
    [
        ("programs.jsonl", "credits_required", 999),
        ("groups.jsonl", "offered_credits", 999),
        ("groups.jsonl", "scope", {"major": "foreign"}),
        ("programs.jsonl", "catalog_review", {"status": "verified", "institutional_certification": False}),
    ],
)
def test_exported_program_and_group_facts_must_match_canonical_snapshot(monkeypatch, filename, field, value):
    current, manifest, payloads = portable_adapter._snapshot(portable_adapter.DEFAULT_RAG_ROOT)
    changed = [json.loads(line) for line in payloads[filename].splitlines()]
    changed[0][field] = value
    payloads[filename] = b"\n".join(json.dumps(row).encode() for row in changed)
    monkeypatch.setattr(portable_adapter, "_snapshot", lambda _: (current, manifest, payloads))
    with pytest.raises(RAGDataError):
        portable_adapter.load_current()
