"""Deterministic F2 answers are readable Markdown without internal status codes."""
import pytest

from app.hus.citations import CitationResolver
from app.hus.f2_lookup import build_f2_extractive_answer
from app.hus.rag_loader import HUSRAGData
from app.schemas.hus import HUSQuestion

VERSIONS = {"mathematics": "QD3565-2023", "computer_science": "QD3568-2023", "data_science": "QD3569-2023"}


@pytest.fixture(scope="module")
def ask():
    rag_data = HUSRAGData.load_current()
    resolver = CitationResolver(rag_data)

    def _ask(major, code, field, group_key=None):
        req = HUSQuestion(question=f"{field} {code or group_key}?", major=major, version=VERSIONS[major])
        answer = build_f2_extractive_answer(
            rag_data, resolver, req, course_code=code, field=field, group_key=group_key
        )
        assert answer.status == "answered"
        return answer
    return _ask


def test_course_facts_are_bold_bullets_with_the_citation_after_the_fact(ask):
    lines = ask("data_science", "MAT3533", "credits_and_prerequisites").reply.splitlines()
    assert lines[:3] == [
        "### MAT3533 — Học máy (QD3569-2023)",
        "- **Số tín chỉ:** 3 tín chỉ [1]",
        "- **Tiên quyết:** Một trong các môn: MAT2406 (Thống kê ứng dụng) hoặc MAT2323 (Xác suất - Thống kê) [1]",
    ]


def test_conditions_that_are_all_required_are_nested(ask):
    lines = ask("mathematics", "MAT2407", "prerequisites").reply.splitlines()
    assert lines[1] == "- **Tiên quyết** (cần đủ 2 điều kiện) [1]"
    assert lines[2].startswith("  - Một trong các môn: MAT2301") and lines[2].count(" hoặc ") == 2
    assert lines[3].startswith("  - Một trong các môn: MAT2303")


def test_bracketed_condition_keeps_its_grouping(ask):
    assert ("(MAT1202 (Lập trình hướng đối tượng) và MAT3507 (Cơ sở dữ liệu)) hoặc MAT3304"
            in ask("mathematics", "MAT3359", "prerequisites").reply)


def test_conflicting_source_rows_stay_apart(ask):
    reply = ask("mathematics", "MAT3325", "prerequisites").reply
    assert "Tiên quyết theo dòng nguồn 1" in reply and "Tiên quyết theo dòng nguồn 2" in reply
    assert "Có mâu thuẫn điều kiện tiên quyết" in reply


def test_empty_prerequisite_cell_is_not_reported_as_no_prerequisite(ask):
    assert "chưa kết luận là không có tiên quyết" in ask("computer_science", "MAT2400", "prerequisites").reply


@pytest.mark.parametrize("code,field,group_key", [
    ("MAT3533", "credits", None), ("MAT3533", "prerequisites", None), ("MAT3533", "course_info", None),
    ("MAT2323", "dependents", None), (None, "program_credits", None), (None, "group_rules", "V.2.1"),
])
def test_unverified_data_is_flagged_without_internal_codes(ask, code, field, group_key):
    reply = ask("data_science", code, field, group_key).reply
    assert "chưa được xác minh" in reply
    assert "draft_unverified" not in reply and "Chưa giải quyết" not in reply
