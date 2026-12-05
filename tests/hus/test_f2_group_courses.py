"""Tests for deterministic F2 group course listing (Issue #174)."""

from __future__ import annotations

import pytest

from app.hus.citations import CitationResolver
from app.hus.f2_lookup import build_f2_extractive_answer
from app.hus.rag_loader import HUSRAGData
from app.hus.text_utils import extract_group_keys
from app.schemas.hus import HUSQuestion


@pytest.fixture(scope="module")
def f2_ctx():
    data = HUSRAGData.load_current()
    return data, CitationResolver(data)


def _ask_group(f2_ctx, question: str, major: str, version: str):
    data, resolver = f2_ctx
    q = HUSQuestion(question=question, major=major, version=version)
    gkey = next(iter(extract_group_keys(question)), None)
    return build_f2_extractive_answer(data, resolver, q, course_code=None, field="group_rules", group_key=gkey)


def test_group_course_listing_data_science_group_ii(f2_ctx):
    ans = _ask_group(f2_ctx, "nhóm II gồm những môn học nào?", "data_science", "QD3569-2023")
    assert ans.status == "answered"
    assert "Nhóm II" in ans.reply
    assert "HIS1056" in ans.reply
    assert "Cơ sở văn hóa Việt Nam" in ans.reply
    assert any(c.dataset == "f2" for c in ans.citations)


def test_group_course_listing_subgroup_v_2_1(f2_ctx):
    ans = _ask_group(f2_ctx, "danh sách môn trong nhóm V.2.1", "data_science", "QD3569-2023")
    assert ans.status == "answered" and "V.2.1" in ans.reply
    assert any(c.dataset == "f2" for c in ans.citations)


def test_group_course_listing_computer_science_group_iv(f2_ctx):
    ans = _ask_group(f2_ctx, "nhóm IV gồm các môn nào?", "computer_science", "QD3568-2023")
    assert ans.status == "answered" and "Nhóm IV" in ans.reply


def test_group_course_listing_mathematics_group_i(f2_ctx):
    ans = _ask_group(f2_ctx, "danh sách môn học nhóm I", "mathematics", "QD3565-2023")
    assert ans.status == "answered" and "Nhóm I" in ans.reply


def test_group_course_listing_unknown_group_returns_clean_rejection(f2_ctx):
    ans = _ask_group(f2_ctx, "danh sách môn trong nhóm X.9.9", "data_science", "QD3569-2023")
    assert ans.status in ("needs_clarification", "no_information")
    assert "Không có nhóm này" in ans.reply


def test_group_course_listing_required_major_group_v_1(f2_ctx):
    ans = _ask_group(f2_ctx, "danh sách môn học nhóm V.1", "data_science", "QD3569-2023")
    assert ans.status == "answered" and "Danh sách học phần thuộc nhóm:" in ans.reply
    assert ans.facts["value"]["course_count"] > 5


def test_group_course_listing_math_informatics_group_i(f2_ctx):
    ans = _ask_group(f2_ctx, "nhóm I gồm các môn học nào?", "mathematics_informatics", "QD3567-2023")
    assert ans.status == "answered" and ans.facts["value"]["course_count"] > 0
