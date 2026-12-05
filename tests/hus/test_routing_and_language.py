"""Consolidated Vietnamese question-routing and language-guard tests for HUS RAG."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.hus import router as hus_router_mod
from app.hus.answering import question_intent as answerer_question_intent
from app.hus.chat import chat
from app.hus.question_routing import (
    assessment_fact_request,
    out_of_scope,
    question_intent,
    requested_course_fields,
    unsupported_request,
)
from app.schemas.hus import HUSQuestion
from app.services.hus_service import get_hus_answerer
from tests.hus.conftest import hus_test_app


@pytest.fixture(scope="module")
def answerer():
    return get_hus_answerer()


@pytest.mark.parametrize(
    "question,expected",
    [
        # F1: program-level information
        ("Giới thiệu ngành Khoa học dữ liệu", ("f1", "introduction")),
        ("Học ngành Toán học ra trường làm nghề gì?", ("f1", "careers")),
        ("Tốt nghiệp Toán học thì có thể làm việc ở những đâu?", ("f1", "careers")),
        ("Ngành Toán học có thể học tiếp cao học không?", ("f1", "further_study")),
        ("Mục đích đào tạo ngành Toán Tin kết hợp nền tảng Toán học và Tin học như thế nào?", ("f1", "objectives")),
        # F2: structured course & curriculum facts
        ("MAT3533 có bao nhiêu tín chỉ?", ("f2", "credits")),
        ("Để học MAT2300 cần hoàn thành học phần nào trước?", ("f2", "prerequisites")),
        ("MAT3507 có bao nhiêu tiết học?", ("f2", "hours")),
        ("MAT3533 là môn gì?", ("f2", "name")),
        ("Chương trình đào tạo yêu cầu tổng bao nhiêu tín chỉ?", ("f2", "program_credits")),
        ("Khung chương trình chia thành những khối kiến thức nào?", ("f2", "program_groups")),
        ("Nhóm III.1 yêu cầu tối thiểu bao nhiêu tín chỉ?", ("f2", "group_rules")),
        ("Chương trình có bao nhiêu môn học?", ("f2", "program_course_count")),
        ("Liệt kê các môn trong chương trình", ("f2", "program_course_list")),
        # F3: generated course details & assessment guard
        ("Nội dung học phần MAT3533 gồm những gì?", ("f3", "content")),
        ("Trong môn MAT2300 sẽ gặp các khái niệm gì?", ("f3", "content")),
        ("Mục tiêu học phần MAT3533 là gì?", ("f3", "objectives")),
        ("MAT3533 thi cuối kỳ bao nhiêu phần trăm?", ("f3", "official_assessment")),
        # Out-of-scope recommendations/external actions
        ("Kỳ tới nên đăng ký môn nào?", (None, None)),
        ("Xếp thời khóa biểu hộ tôi", (None, None)),
    ],
)
def test_question_intent_routes_representative_vietnamese_queries(question, expected):
    assert answerer_question_intent(question) == expected


@pytest.mark.parametrize(
    "question,is_oos,is_unsupported,is_assessment_fact",
    [
        ("Gợi ý môn nào dễ qua kỳ tới", True, False, False),
        ("Thay vi xep hang, cho biet tin chi MAT3533?", False, False, False),
        ("Học phí ngành Khoa học dữ liệu bao nhiêu?", False, True, False),
        ("Môn Lý thuyết đồ thị có mấy tín chỉ?", False, False, False),
        ("Khối lượng tín chỉ của MAT3533 là bao nhiêu?", False, False, False),
        ("MAT3533 thi cuối kỳ chiếm bao nhiêu phần trăm?", False, False, True),
        ("Đào tạo thí điểm ngành Toán tin bắt đầu từ năm nào?", False, False, False),
    ],
)
def test_scope_and_compound_word_guards(question, is_oos, is_unsupported, is_assessment_fact):
    assert out_of_scope(question) is is_oos
    assert unsupported_request(question) is is_unsupported
    assert assessment_fact_request(question) is is_assessment_fact


def test_preview_phrase_does_not_trigger_false_prerequisite():
    assert requested_course_fields("Cho tôi hình dung trước môn MAT3533 học nội dung gì?") == (
        "content",
    )
    assert requested_course_fields("Cần học môn nào trước môn MAT3533?") == ("prerequisites",)
    assert requested_course_fields("Không cần nội dung AI, cho biết số tín chỉ MAT3533?") == (
        "credits",
    )


def test_negated_clause_preserves_subsequent_affirmative_request():
    assert question_intent("Không hỏi học phí, cho biết MAT3533 có mấy tín chỉ?") == (
        "f2",
        "credits",
    )
    assert question_intent("Không hỏi tên môn, môn MAT3533 có cần học trước môn nào không?") == (
        "f2",
        "prerequisites",
    )


@pytest.mark.parametrize(
    "text,major,version,dataset,status,consent",
    [
        ("Tốt nghiệp Toán học thì có thể làm việc ở những đâu?", "mathematics", "QD3565-2023", "f1", "answered", False),
        ("Để học MAT2300 cần hoàn thành học phần nào trước?", "mathematics", "QD3565-2023", "f2", "answered", False),
        ("Mục đích đào tạo ngành Toán Tin kết hợp nền tảng Toán học và Tin học như thế nào?", "mathematics_informatics", "QD3567-2023", "f1", "answered", False),
        ("Trong môn MAT2300 sẽ gặp các khái niệm gì?", "mathematics", "QD3565-2023", "f3", "answered", True),
        ("Trong môn MAT2300 sẽ gặp các khái niệm gì?", "mathematics", "QD3565-2023", "f3", "needs_clarification", False),
        ("Ngành Toán học đào tạo người học theo định hướng nào?", "mathematics", "QD3565-2023", "f1", "needs_clarification", False),
    ],
)
def test_chat_api_resolves_natural_vietnamese_questions_offline(
    answerer, monkeypatch, text, major, version, dataset, status, consent
):
    monkeypatch.setattr(hus_router_mod, "current_answerer", lambda: answerer)
    with TestClient(hus_test_app()) as client:
        response = client.post(
            "/hus/chat",
            json={
                "question": text,
                "major": major,
                "version": version,
                "allow_generated_reference": consent,
                "allow_llm_rewrite": False,
            },
        )
    assert response.status_code == 200
    answer = response.json()["hus_answer"]
    assert answer["dataset"] == dataset and answer["status"] == status


def test_unique_code_count_and_major_conflict_responses(answerer):
    count = chat(
        HUSQuestion(
            question="Nếu tính mỗi mã học phần một lần thì ngành Toán học có bao nhiêu môn trong danh mục?",
            major="mathematics",
            version="QD3565-2023",
        ),
        answerer,
    ).hus_answer
    assert count.status == "answered" and count.facts["value"]["catalog_course_count"] == 90

    conflict = chat(
        HUSQuestion(
            question="Giới thiệu ngành Khoa học máy tính",
            major="data_science",
            version="QD3569-2023",
        ),
        answerer,
    ).hus_answer
    assert conflict.status == "no_information"
    assert conflict.diagnostic.code == "scope_conflict"
    assert conflict.diagnostic.suggested_major == "computer_science"
