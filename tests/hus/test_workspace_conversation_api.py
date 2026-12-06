"""Mocked Workspace /hus/chat conversation, fast-path, blocker, and fallback tests."""

from __future__ import annotations

import json
from contextlib import closing

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.hus import router as hus_router
from app.hus.answering import HUSAnswerer
from app.hus.chat import HUSChatReply
from app.hus.llm import auto as hus_auto
from app.hus.llm import grounded_rag as hus_grounded_rag
from app.hus.llm.client import HUSLLMError
from app.hus.llm.contracts import HUSGeneration
from app.hus.rag_loader import HUSRAGData
from app.schemas.hus import HUSAnswer, HUSConversationTurn, HUSConversationTurnContext, HUSQuestion
from tests.hus.llm.test_pipeline import completion, transport

app = FastAPI()
app.include_router(hus_router.router)


@pytest.fixture(scope="module")
def grounded_answerer():
    return HUSAnswerer(HUSRAGData.load_current(), answer_policy="grounded_rag")


@pytest.fixture
def grounded_workspace(monkeypatch, grounded_answerer):
    monkeypatch.setenv("HUS_LLM_ENABLED", "true")
    monkeypatch.setenv("HUS_LLM_AUTO", "true")
    monkeypatch.setenv("HUS_LLM_API_KEY", "synthetic-workspace-conv-key")
    monkeypatch.setenv("HUS_LLM_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setenv("HUS_LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai")
    monkeypatch.setattr(hus_router, "current_answerer", lambda: grounded_answerer)
    monkeypatch.setattr(hus_router, "auto_policy", hus_auto.AutoLLMPolicy())

    def forbid_legacy_provider(*args, **kwargs):
        raise AssertionError("Legacy HUS_RAG_LLM provider must never be called in grounded_rag workspace")

    monkeypatch.setattr("app.hus.chat.generate_grounded_answer", forbid_legacy_provider)
    return grounded_answerer


def _base_payload(**overrides):
    return {
        "question": "MAT3533 có bao nhiêu tín chỉ?",
        "major": "data_science",
        "version": "QD3569-2023",
        **overrides,
    }


def _turn(
    *,
    question: str = "MAT3533 có bao nhiêu tín chỉ?",
    reply: str = "Học phần MAT3533 có 3 tín chỉ.",
    major: str = "data_science",
    version: str = "QD3569-2023",
    release_id: str = "hus-data-20261111-v4",
    dataset: str | None = "f2",
    course_code: str | None = "MAT3533",
    evidence_ids: list[str] | None = None,
) -> dict:
    return {
        "question": question,
        "reply": reply,
        "context": {
            "major": major,
            "version": version,
            "release_id": release_id,
            "dataset": dataset,
            "course_code": course_code,
            "evidence_ids": evidence_ids or [],
        },
    }


def _fake_grounded_reply(request: HUSQuestion, answerer, *, reply_text: str = "Trả lời có căn cứ.") -> HUSChatReply:
    identity = answerer.data.release_identity
    answer = HUSAnswer(
        reply=reply_text,
        status="answered",
        dataset="f2",
        major=request.major,
        version=request.version,
        release_id=identity["release_id"],
        release_sha256=identity["release_sha256"],
        generated_reference_allowed=request.allow_generated_reference,
    )
    return HUSChatReply(
        mode="hus_rag",
        reply=reply_text,
        hus_answer=answer,
        generation=HUSGeneration(used=True, model="gemini-3.5-flash-lite"),
    )


@pytest.mark.parametrize(("provider_status", "expected_calls"), [(200, 2), (None, 0), (503, 2), (429, 1)])
def test_workspace_course_follow_up_clears_after_major_question(
    grounded_workspace, monkeypatch, provider_status, expected_calls,
):
    responses = []

    def provider(request):
        wire = json.loads(json.loads(request.content)["messages"][-1]["content"])
        responses.append(wire)
        if provider_status != 200:
            return httpx.Response(provider_status or 503)
        asked_for_course = wire["question"].startswith("Môn này")
        if asked_for_course:
            assert wire["active_course_context"] == "MAT3533"
            selected = {"dataset": "f2", "f2_course_fields": {"MAT3533": ["credits"]}}
        else:
            assert wire["active_course_context"] is None
            chunk = next(c for c in wire["retrieved_chunks"] if c["dataset"] == "f1")
            selected = {"dataset": "f1", "used_chunk_ids": [chunk["chunk_id"]], "reply_vi": chunk["quote"]}
        return httpx.Response(200, json=completion({
            "kind": "grounded_rag_v1",
            "decision": "answered",
            "condition_audit": {"has_unverified_condition_or_negation": False, "note": ""},
            **selected,
        }))

    calls = transport(monkeypatch, provider)
    allow_ai = provider_status is not None
    context = {"major": "data_science", "version": "QD3569-2023", "course_code": "MAT3533"}
    follow_up = "Môn này có bao nhiêu tín chỉ?"
    major_question = "Giới thiệu ngành Khoa học dữ liệu"
    with closing(TestClient(app)) as client:
        first = client.post("/hus/chat", json=_base_payload(allow_llm_rewrite=allow_ai))
        second = client.post("/hus/chat", json=_base_payload(
            question=follow_up, allow_llm_rewrite=allow_ai, course_context=context,
        ))
        major = client.post("/hus/chat", json=_base_payload(
            question=major_question, allow_llm_rewrite=allow_ai, course_context=context,
            recent_turns=[_turn(question=follow_up)],
        ))
        last = client.post("/hus/chat", json=_base_payload(
            question=follow_up, allow_llm_rewrite=allow_ai, course_context=context,
            recent_turns=[_turn(question=follow_up), _turn(
                question=major_question, reply=major.json()["reply"][:1000], dataset="f1", course_code=None,
            )],
        ))
    assert all(response.status_code == 200 for response in (first, second, major, last))
    for response in (first, second):
        answer = response.json()["hus_answer"]
        assert answer["status"] == "answered" and answer["facts"]["course_code"] == "MAT3533", answer
        assert answer["facts"]["value"] == 3 and answer["citations"]
    if provider_status in {429, 503}:
        assert second.json()["generation"]["http_status"] == provider_status
    elif provider_status == 200:
        assert second.json()["interpretation"]["used"]
    assert major.headers[hus_router.RESET_COURSE_CONTEXT] == "1"
    assert major.json()["hus_answer"]["dataset"] == "f1"
    final = last.json()["hus_answer"]
    assert final["status"] == "needs_clarification" and not final["facts"] and not final["citations"]
    assert len(calls) == len(responses) == expected_calls


@pytest.mark.parametrize(("question", "expected_codes", "reset"), [
    ("MAT2400 có tiên quyết gì?", {"MAT2400"}, False),
    ("So sánh số tín chỉ của MAT3533 và MAT2400", {"MAT3533", "MAT2400"}, True),
    ("Chương trình cần tổng bao nhiêu tín chỉ?", set(), True),
])
def test_workspace_resolves_new_subject_and_resets_multi_course_or_program(
    grounded_workspace, monkeypatch, question, expected_codes, reset,
):
    def provider(request):
        wire = json.loads(json.loads(request.content)["messages"][-1]["content"])
        assert wire["active_course_context"] is None
        if expected_codes == {"MAT2400"}:
            assert all(row["course_code"] != "MAT3533" for row in wire["f2_candidate_courses"])
        selected = ({"f2_course_fields": {code: ["credits" if reset else "prerequisites"] for code in sorted(expected_codes)}}
                    if expected_codes else {"used_f2_fields": ["program_credits"]})
        return httpx.Response(200, json=completion({
            "kind": "grounded_rag_v1", "decision": "answered", "dataset": "f2",
            "condition_audit": {"has_unverified_condition_or_negation": False, "note": ""},
            **selected,
        }))

    transport(monkeypatch, provider)
    with closing(TestClient(app)) as client:
        response = client.post("/hus/chat", json=_base_payload(
            question=question, allow_llm_rewrite=True, course_context={
                "major": "data_science", "version": "QD3569-2023", "course_code": "MAT3533",
            },
        ))
    assert response.status_code == 200
    answer = response.json()["hus_answer"]
    assert answer["status"] == "answered", answer
    assert {c["metadata"]["course_code"] for c in answer["citations"]
            if c["metadata"].get("course_code")} == expected_codes
    assert (response.headers.get(hus_router.RESET_COURSE_CONTEXT) == "1") == reset


@pytest.mark.parametrize("policy", ["legacy", "grounded_rag"])
def test_workspace_natural_questions_keep_their_course_field_and_scope(grounded_workspace, monkeypatch, policy):
    answerer = HUSAnswerer(grounded_workspace.data, answer_policy=policy)
    monkeypatch.setattr(hus_router, "current_answerer", lambda: answerer)
    scope = ("computer_science", "QD3568-2023")
    ds = ("data_science", "QD3569-2023")
    math = ("mathematics", "QD3565-2023")

    with closing(TestClient(app)) as client:
        def ask(question, selected):
            major, version = selected
            response = client.post("/hus/chat", json=_base_payload(
                question=question, major=major, version=version,
                allow_llm_rewrite=False, allow_generated_reference=True,
            ))
            assert response.status_code == 200
            return response.json()["hus_answer"]

        for selected, code in ((scope, "MAT3562E"), (ds, "MAT3562")):
            for question in ("Thị giác máy tính có bao nhiêu tín chỉ?", "Môn Thị giác máy tính được tính mấy tín chỉ?"):
                answer = ask(question, selected)
                assert answer["status"] == "answered"
                assert answer["facts"]["field"] == "credits"
                assert answer["facts"]["course_code"] == code and answer["facts"]["value"] == 3
                citation, = answer["citations"]
                assert citation["evidence_kind"] == "pdf" and citation["availability"] == "available"
                assert json.loads(citation["quote"])["course_code"] == code
                assert answer["version"] == selected[1]

        for question in ("Thị giác máy tính thi thế nào?", "Hình thức thi cuối kỳ của môn Thị giác máy tính là gì?"):
            answer = ask(question, scope)
            assert answer["status"] == "no_information" and answer["dataset"] == "f3"
            assert not answer["facts"] and not answer["citations"]
        mixed = ask("Thị giác máy tính có bao nhiêu tín chỉ và thi thế nào?", scope)
        assert mixed["status"] == "needs_clarification" and not mixed["facts"] and not mixed["citations"]

        for question in ("Tên tiếng Anh của MAT3533 là gì?", "Môn Học máy có tên tiếng Anh là gì?"):
            answer = ask(question, ds)
            assert answer["status"] == "answered" and answer["facts"]["field"] == "name"
            assert answer["facts"]["course_code"] == "MAT3533" and answer["facts"]["value"] == "Machine learning"
            citation, = answer["citations"]
            assert citation["metadata"]["course_code"] == "MAT3533"
            assert json.loads(citation["quote"]) == {"name_en": "Machine learning"}

        keys = [row["group_key"] for row in answerer.data.f2_group_rules(major=math[0], version=math[1])]
        for question in (
            "Chương trình đào tạo Toán học được chia thành các nhóm học phần nào?",
            "Cấu trúc phân bổ tín chỉ theo khối kiến thức của ngành Toán học.",
            "Liệt kê các nhóm học phần trong chương trình ngành Toán học.",
        ):
            answer = ask(question, math)
            assert answer["status"] == "answered" and answer["facts"]["field"] == "program_groups"
            assert [row["group_key"] for row in answer["facts"]["value"]] == keys
            assert [json.loads(c["quote"]) for c in answer["citations"]] == answer["facts"]["value"]

        group = ask("Nhóm III của chương trình Toán học cần bao nhiêu tín chỉ?", math)
        assert group["facts"]["field"] == "group_rules" and group["facts"]["value"]["group_key"] == "III"
        filtered = ask("Liệt kê các nhóm học phần của chương trình Toán học có từ 4 tín chỉ trở lên.", math)
        assert filtered["status"] != "answered" and not filtered["citations"]

        for question, code in (
            ("Học phần Giải tích 3 nhằm đạt mục tiêu gì?", "MAT2304"),
            ("Học xong môn Xác suất 1 sinh viên đạt được mục tiêu nào?", "MAT2308"),
        ):
            answer = ask(question, math)
            assert answer["status"] == "answered" and answer["dataset"] == "f3"
            citation, = answer["citations"]
            assert citation["evidence_kind"] == "ai"
            assert citation["metadata"]["course_code"] == code and citation["metadata"]["field"] == "objectives"


def test_workspace_schema_accepts_recent_turns_and_excludes_from_plain_hus_question(grounded_workspace):
    with pytest.raises(Exception):
        HUSQuestion.model_validate({**_base_payload(), "recent_turns": [_turn()]})

    with closing(TestClient(app)) as client:
        too_many = client.post(
            "/hus/chat",
            json=_base_payload(recent_turns=[_turn(), _turn(), _turn()]),
        )
        assert too_many.status_code == 422


@pytest.mark.parametrize(
    "question,expected_mode,expected_field,expect_reset",
    [
        ("Khung chương trình", "hus_rag", "program_groups", True),
        ("Xin chào", "basic_chat", None, False),
        ("MAT3533 có bao nhiêu tín chỉ?", "hus_rag", "credits", False),
        ("Số tín chỉ của MAT3533 là bao nhiêu?", "hus_rag", "credits", False),
        ("Chương trình đào tạo cần bao nhiêu tín chỉ?", "hus_rag", "program_credits", True),
        ("Tổng số tín chỉ toàn khóa là bao nhiêu?", "hus_rag", "program_credits", True),
    ],
)
def test_zero_call_fast_paths_succeed_without_provider(
    grounded_workspace, monkeypatch, question, expected_mode, expected_field, expect_reset
):
    def forbid_provider(*args, **kwargs):
        raise AssertionError("Zero-call fast path must not invoke grounded_rag_reply")

    monkeypatch.setattr(hus_grounded_rag, "grounded_rag_reply", forbid_provider)

    with closing(TestClient(app)) as client:
        resp = client.post("/hus/chat", json=_base_payload(question=question, allow_llm_rewrite=True))
    assert resp.status_code == 200
    assert resp.headers.get("cache-control") == "no-store"
    assert (resp.headers.get(hus_router.RESET_COURSE_CONTEXT) == "1") is expect_reset
    body = resp.json()
    assert body["mode"] == expected_mode
    assert "generation" not in body
    if expected_mode == "hus_rag":
        assert body["hus_answer"]["status"] == "answered"
        assert body["hus_answer"]["dataset"] == "f2"
        assert body["hus_answer"]["facts"]["field"] == expected_field
        assert body["hus_answer"]["citations"]


@pytest.mark.parametrize(
    "payload,expected_status,expected_diag",
    [
        (
            _base_payload(question="Nội dung học phần MAT3533?", allow_generated_reference=False),
            "needs_clarification",
            "permission_required",
        ),
        (
            _base_payload(
                question="Cho em xem nội dung môn này",
                dataset="f3",
                course_code="MAT3533",
                allow_generated_reference=False,
            ),
            "needs_clarification",
            "permission_required",
        ),
        (
            _base_payload(question="Học phí bao nhiêu?"),
            "no_information",
            "unsupported_operation",
        ),
        (
            _base_payload(question="Điểm chuẩn bao nhiêu?"),
            "no_information",
            "unsupported_operation",
        ),
    ],
)
def test_zero_call_strict_blockers_do_not_invoke_provider(
    grounded_workspace, monkeypatch, payload, expected_status, expected_diag
):
    def forbid_provider(*args, **kwargs):
        raise AssertionError("Strict definite blocker must not invoke grounded_rag_reply")

    monkeypatch.setattr(hus_grounded_rag, "grounded_rag_reply", forbid_provider)

    with closing(TestClient(app)) as client:
        resp = client.post("/hus/chat", json={**payload, "allow_llm_rewrite": True})
    assert resp.status_code == 200
    assert resp.headers.get("cache-control") == "no-store"
    body = resp.json()
    assert body["mode"] == "hus_rag"
    assert body["hus_answer"]["status"] == expected_status
    assert not body["hus_answer"]["citations"]
    if expected_diag is not None:
        assert body["hus_answer"]["diagnostic"]["code"] == expected_diag


@pytest.mark.parametrize(
    "question",
    [
        "Nếu học lại thì MAT3533 có bao nhiêu tín chỉ?",
        "Còn môn đó có mấy tín chỉ?",
        "Còn MAT3533 có mấy tín chỉ?",
        "Học phí bao nhiêu? Và MAT3533 có mấy tín chỉ?",
        "MAT3533 có mấy tín chỉ và tiên quyết là gì?",
        "Học máy có bao nhiêu tín chỉ?",
        "Môn này giúp đi làm data engineer không?",
    ],
)
def test_uncertain_and_contextual_questions_fall_through_once_to_grounded_rag(
    grounded_workspace, monkeypatch, question
):
    calls: list[dict] = []

    def fake_grounded(request, answerer, client, *, active_course_code=None, recent_turns=()):
        calls.append(
            {
                "question": request.question,
                "active_course_code": active_course_code,
                "recent_turns": recent_turns,
            }
        )
        return _fake_grounded_reply(request, answerer)

    monkeypatch.setattr(hus_grounded_rag, "grounded_rag_reply", fake_grounded)
    release_id = grounded_workspace.data.release_identity["release_id"]
    turns = [_turn(release_id=release_id)]

    with closing(TestClient(app)) as client:
        resp = client.post(
            "/hus/chat",
            json=_base_payload(
                question=question,
                allow_llm_rewrite=True,
                recent_turns=turns,
            ),
        )
    assert resp.status_code == 200
    assert len(calls) == 1
    assert len(calls[0]["recent_turns"]) == 1
    assert isinstance(calls[0]["recent_turns"][0], HUSConversationTurn)
    assert isinstance(calls[0]["recent_turns"][0].context, HUSConversationTurnContext)


def test_recent_turns_filtering_enforces_scope_release_and_f3_consent(grounded_workspace, monkeypatch):
    captured: list[tuple[HUSConversationTurn, ...]] = []

    def fake_grounded(request, answerer, client, *, active_course_code=None, recent_turns=()):
        captured.append(recent_turns)
        return _fake_grounded_reply(request, answerer)

    monkeypatch.setattr(hus_grounded_rag, "grounded_rag_reply", fake_grounded)
    release_id = grounded_workspace.data.release_identity["release_id"]

    with closing(TestClient(app)) as client:
        # Wrong major and stale release are both dropped.
        resp = client.post(
            "/hus/chat",
            json=_base_payload(
                question="Còn môn đó có mấy tín chỉ?",
                recent_turns=[
                    _turn(major="computer_science", version="QD3568-2023", release_id=release_id, course_code="MAT1202"),
                    _turn(release_id="old-release-0000"),
                ],
            ),
        )
        assert resp.status_code == 200
        assert resp.json()["hus_answer"]["status"] == "needs_clarification"
        assert not captured

        # Wrong curriculum version and invalid course code are dropped; valid turn survives.
        resp = client.post(
            "/hus/chat",
            json=_base_payload(
                question="Còn môn đó có mấy tín chỉ?",
                recent_turns=[
                    _turn(version="QD9999-2099", release_id=release_id),
                    _turn(release_id=release_id, course_code="MAT3533"),
                ],
            ),
        )
        assert resp.status_code == 200
        assert len(captured[-1]) == 1
        assert captured[-1][0].context.course_code == "MAT3533"

        # F3 turn is dropped when allow_generated_reference=False, kept when True.
        f3_turn = _turn(
            question="Nội dung MAT3533?",
            reply="MAT3533 giới thiệu học máy.",
            release_id=release_id,
            dataset="f3",
            course_code="MAT3533",
            evidence_ids=["f3_mat3533_1"],
        )
        resp = client.post(
            "/hus/chat",
            json=_base_payload(
                question="Còn môn đó có khó không?",
                allow_generated_reference=False,
                recent_turns=[f3_turn],
            ),
        )
        assert resp.status_code == 200
        assert resp.json()["hus_answer"]["status"] == "needs_clarification"
        assert len(captured) == 1

        resp = client.post(
            "/hus/chat",
            json=_base_payload(
                question="Còn môn đó có khó không?",
                allow_generated_reference=True,
                recent_turns=[f3_turn],
            ),
        )
        assert resp.status_code == 200
        assert len(captured[-1]) == 1
        assert captured[-1][0].context.dataset == "f3"


@pytest.mark.parametrize(
    "error",
    [
        HUSLLMError("invalid_output"),
        HUSLLMError("http_error", status_code=503),
        HUSLLMError("transport_error"),
    ],
)
def test_invalid_output_and_provider_errors_fall_back_safely_with_single_call(
    grounded_workspace, monkeypatch, error
):
    calls: list[str] = []

    def failing_grounded(request, answerer, client, *, active_course_code=None, recent_turns=()):
        calls.append(request.question)
        raise error

    monkeypatch.setattr(hus_grounded_rag, "grounded_rag_reply", failing_grounded)

    # Omitting allow_llm_rewrite still uses auto_enabled() once, then falls back with 0 extra calls.
    with closing(TestClient(app)) as client:
        resp = client.post(
            "/hus/chat",
            json=_base_payload(question="MAT3533 có tiên quyết là gì?"),
        )
    assert resp.status_code == 200
    assert resp.headers.get("cache-control") == "no-store"
    assert len(calls) == 1
    assert "synthetic-workspace-conv-key" not in resp.text
    body = resp.json()
    assert body["mode"] == "hus_rag"
    assert body["hus_answer"]["status"] == "answered"
    assert body["generation"]["used"] is False
    assert body["generation"]["fallback_reason"] == error.code


def test_omitted_allow_llm_rewrite_when_auto_disabled_makes_zero_calls(grounded_workspace, monkeypatch):
    monkeypatch.setenv("HUS_LLM_AUTO", "false")

    def forbid_provider(*args, **kwargs):
        raise AssertionError("Provider must not be called when allow_llm_rewrite is omitted and auto is false")

    monkeypatch.setattr(hus_grounded_rag, "grounded_rag_reply", forbid_provider)

    with closing(TestClient(app)) as client:
        resp = client.post(
            "/hus/chat",
            json=_base_payload(question="MAT3533 có tiên quyết là gì?"),
        )
    assert resp.status_code == 200
    assert resp.headers.get("cache-control") == "no-store"
    body = resp.json()
    assert body["hus_answer"]["status"] == "answered"
    assert "generation" not in body


def test_quota_429_preserves_latch_and_offline_fallback(grounded_workspace, monkeypatch):
    calls: list[str] = []

    def quota_grounded(request, answerer, client, *, active_course_code=None, recent_turns=()):
        calls.append(request.question)
        raise HUSLLMError("http_error", status_code=429)

    monkeypatch.setattr(hus_grounded_rag, "grounded_rag_reply", quota_grounded)

    with closing(TestClient(app)) as client:
        first = client.post("/hus/chat", json=_base_payload(question="MAT3533 có tiên quyết là gì?"))
        second = client.post("/hus/chat", json=_base_payload(question="MAT3533 có tiên quyết là gì?"))
    assert first.status_code == 200 and second.status_code == 200
    assert len(calls) == 1
    assert hus_router.auto_policy.quota_exhausted is True
    for resp in (first, second):
        body = resp.json()
        assert body["hus_answer"]["status"] == "answered"
        assert body["generation"]["used"] is False
        assert body["generation"]["http_status"] == 429


@pytest.mark.parametrize(
    "question",
    [
        "khung chương trình của tôi",
        "khung chương trình năm 2023",
    ],
)
def test_program_framework_variants_use_zero_call_f2_program_groups(grounded_workspace, monkeypatch, question):
    def forbid_provider(*args, **kwargs):
        raise AssertionError("Program framework fast path must not invoke grounded_rag_reply")

    monkeypatch.setattr(hus_grounded_rag, "grounded_rag_reply", forbid_provider)

    with closing(TestClient(app)) as client:
        resp = client.post(
            "/hus/chat",
            json=_base_payload(
                question=question,
                major="computer_science",
                version="QD3568-2023",
                allow_llm_rewrite=True,
            ),
        )
    assert resp.status_code == 200
    assert resp.headers.get("cache-control") == "no-store"
    body = resp.json()
    assert body["mode"] == "hus_rag"
    assert "generation" not in body
    assert body["hus_answer"]["status"] == "answered"
    assert body["hus_answer"]["dataset"] == "f2"
    assert body["hus_answer"]["facts"]["field"] == "program_groups"
    assert body["hus_answer"]["citations"]


def test_program_framework_mismatched_year_returns_no_information_without_llm_call(grounded_workspace, monkeypatch):
    def forbid_provider(*args, **kwargs):
        raise AssertionError("Mismatched curriculum year must not invoke grounded_rag_reply")

    monkeypatch.setattr(hus_grounded_rag, "grounded_rag_reply", forbid_provider)

    with closing(TestClient(app)) as client:
        resp = client.post(
            "/hus/chat",
            json=_base_payload(
                question="khung chương trình năm 2022",
                major="computer_science",
                version="QD3568-2023",
                allow_llm_rewrite=True,
            ),
        )
    assert resp.status_code == 200
    assert resp.headers.get("cache-control") == "no-store"
    body = resp.json()
    assert body["mode"] == "hus_rag"
    assert "generation" not in body
    assert body["hus_answer"]["status"] == "no_information"
    assert body["hus_answer"]["dataset"] == "f2"
    assert "QD3568-2023" in body["reply"]
    assert "2022" in body["reply"]

