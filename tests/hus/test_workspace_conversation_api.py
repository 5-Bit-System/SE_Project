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


def _cs_mat2400_f3_recent_turns(answerer: HUSAnswerer) -> tuple[list[dict], set[str]]:
    release_id = answerer.data.release_identity["release_id"]
    mat2400_f3_chunks = answerer.data.chunks(
        "f3",
        major="computer_science",
        version="QD3568-2023",
        course_code="MAT2400",
        allow_generated=True,
    )
    assert mat2400_f3_chunks
    turns = [
        _turn(
            question="khung chương trình",
            reply="Khung chương trình ngành Khoa học máy tính gồm các nhóm kiến thức từ I đến V.",
            major="computer_science",
            version="QD3568-2023",
            release_id=release_id,
            dataset="f2",
            course_code=None,
        ),
        _turn(
            question="MAT2400 học những gì?",
            reply="Học phần MAT2400 giới thiệu kiến thức nền tảng về đại số tuyến tính.",
            major="computer_science",
            version="QD3568-2023",
            release_id=release_id,
            dataset="f3",
            course_code="MAT2400",
            evidence_ids=[mat2400_f3_chunks[0].chunk_id],
        ),
    ]
    return turns, {chunk.chunk_id for chunk in mat2400_f3_chunks}


@pytest.mark.parametrize(
    "followup",
    [
        "trả lời chi tiết hơn",
        "viết thành 3 ý chính cho dễ nhớ",
        "explain this more simply",
    ],
)
def test_workspace_f2_then_mat2400_f3_continuation_isolates_wire_payload(
    grounded_workspace, monkeypatch, followup
):
    turns, expected_ids = _cs_mat2400_f3_recent_turns(grounded_workspace)
    captured_wires: list[dict] = []

    def provider(request):
        wire = json.loads(json.loads(request.content)["messages"][-1]["content"])
        captured_wires.append(wire)
        assert wire["active_topic_anchor"] == {
            "mode": "continue_latest_turn",
            "dataset": "f3",
            "course_code": "MAT2400",
        }
        history = wire["conversation_history"]
        assert len(history) == 1
        assert history[0]["is_latest"] is True
        assert history[0]["question"] == turns[1]["question"]
        assert wire["f2_program"] is None
        assert [row["course_code"] for row in wire["f2_candidate_courses"]] == ["MAT2400"]
        retrieved = wire["retrieved_chunks"]
        assert retrieved
        assert all(c["dataset"] == "f3" and c.get("course_code") == "MAT2400" for c in retrieved)
        return httpx.Response(200, json=completion({
            "kind": "grounded_rag_v1",
            "decision": "answered",
            "dataset": "f3",
            "condition_audit": {"has_unverified_condition_or_negation": False, "note": ""},
            "used_chunk_ids": [retrieved[0]["chunk_id"]],
            "active_course_code": "MAT2400",
            "reply_vi": "Học phần MAT2400 được trình bày rõ ràng hơn theo hồ sơ tham khảo đã lưu.",
        }))

    calls = transport(monkeypatch, provider)
    with closing(TestClient(app)) as client:
        resp = client.post(
            "/hus/chat",
            json=_base_payload(
                question=followup,
                major="computer_science",
                version="QD3568-2023",
                allow_generated_reference=True,
                allow_llm_rewrite=True,
                recent_turns=turns,
            ),
        )
    assert resp.status_code == 200
    assert len(calls) == 1 and len(captured_wires) == 1
    answer = resp.json()["hus_answer"]
    assert answer["status"] == "answered"
    assert answer["dataset"] == "f3"
    assert answer["citations"]
    assert all(c["dataset"] == "f3" for c in answer["citations"])
    assert any(c["metadata"].get("chunk_id") in expected_ids for c in answer["citations"])


def test_workspace_f2_program_continuation_isolates_program_context(grounded_workspace, monkeypatch):
    release_id = grounded_workspace.data.release_identity["release_id"]
    mat2400_f3_chunks = grounded_workspace.data.chunks(
        "f3",
        major="computer_science",
        version="QD3568-2023",
        course_code="MAT2400",
        allow_generated=True,
    )
    assert mat2400_f3_chunks
    turns = [
        _turn(
            question="MAT2400 học những gì?",
            reply="Học phần MAT2400 giới thiệu kiến thức nền tảng về đại số tuyến tính.",
            major="computer_science",
            version="QD3568-2023",
            release_id=release_id,
            dataset="f3",
            course_code="MAT2400",
            evidence_ids=[mat2400_f3_chunks[0].chunk_id],
        ),
        _turn(
            question="khung chương trình",
            reply="Khung chương trình gồm các khối kiến thức bắt buộc và tự chọn.",
            major="computer_science",
            version="QD3568-2023",
            release_id=release_id,
            dataset="f2",
            course_code=None,
        ),
    ]

    def provider(request):
        wire = json.loads(json.loads(request.content)["messages"][-1]["content"])
        assert wire["active_topic_anchor"] == {
            "mode": "continue_latest_turn",
            "dataset": "f2",
            "course_code": None,
        }
        assert wire["f2_program"] is not None
        assert wire["f2_candidate_courses"] == []
        assert all(c["dataset"] not in {"f1", "f3"} for c in wire["retrieved_chunks"])
        assert len(wire["conversation_history"]) == 1
        assert wire["conversation_history"][0]["is_latest"] is True
        return httpx.Response(200, json=completion({
            "kind": "grounded_rag_v1",
            "decision": "answered",
            "dataset": "f2",
            "condition_audit": {"has_unverified_condition_or_negation": False, "note": ""},
            "used_f2_fields": ["program_groups"],
            "f2_presentation": {"style": "detailed", "group_keys": None},
            "reply_vi": None,
        }))

    calls = transport(monkeypatch, provider)
    with closing(TestClient(app)) as client:
        resp = client.post(
            "/hus/chat",
            json=_base_payload(
                question="chia theo nhóm bắt buộc và tự chọn dễ nhìn hơn",
                major="computer_science",
                version="QD3568-2023",
                allow_generated_reference=True,
                allow_llm_rewrite=True,
                recent_turns=turns,
            ),
        )
    assert resp.status_code == 200
    assert len(calls) == 1
    answer = resp.json()["hus_answer"]
    assert answer["status"] == "answered"
    assert answer["dataset"] == "f2"
    assert answer["facts"]["field"] == "program_groups"
    assert answer["citations"]


def test_workspace_f1_continuation_rehydrates_f1_and_isolates_context(grounded_workspace, monkeypatch):
    release_id = grounded_workspace.data.release_identity["release_id"]
    f1_careers = next(
        c
        for c in grounded_workspace.data.chunks("f1", major="computer_science", field="careers")
        if c.metadata.get("review_status") in {"include", "include_markdown"}
    )
    turns = [
        _turn(
            question="khung chương trình",
            reply="Khung chương trình gồm các khối kiến thức từ nhóm I đến nhóm V.",
            major="computer_science",
            version="QD3568-2023",
            release_id=release_id,
            dataset="f2",
            course_code=None,
        ),
        _turn(
            question="Học ngành Khoa học máy tính ra trường làm nghề gì?",
            reply="Sinh viên tốt nghiệp có nhiều cơ hội việc làm trong lĩnh vực công nghệ thông tin.",
            major="computer_science",
            version="QD3568-2023",
            release_id=release_id,
            dataset="f1",
            course_code=None,
            evidence_ids=[f1_careers.chunk_id],
        ),
    ]

    def provider(request):
        wire = json.loads(json.loads(request.content)["messages"][-1]["content"])
        assert wire["active_topic_anchor"] == {
            "mode": "continue_latest_turn",
            "dataset": "f1",
            "course_code": None,
        }
        assert wire["f2_program"] is None
        assert wire["f2_candidate_courses"] == []
        assert all(c["dataset"] != "f3" for c in wire["retrieved_chunks"])
        f1_entries = [c for c in wire["retrieved_chunks"] if c["dataset"] == "f1"]
        assert f1_entries
        assert len(wire["conversation_history"]) == 1
        assert wire["conversation_history"][0]["is_latest"] is True
        return httpx.Response(200, json=completion({
            "kind": "grounded_rag_v1",
            "decision": "answered",
            "dataset": "f1",
            "condition_audit": {"has_unverified_condition_or_negation": False, "note": ""},
            "used_chunk_ids": [f1_entries[0]["chunk_id"]],
            "reply_vi": f1_entries[0]["quote"],
        }))

    calls = transport(monkeypatch, provider)
    with closing(TestClient(app)) as client:
        resp = client.post(
            "/hus/chat",
            json=_base_payload(
                question="viết ngắn lại thành 3 gạch đầu dòng",
                major="computer_science",
                version="QD3568-2023",
                allow_generated_reference=True,
                allow_llm_rewrite=True,
                recent_turns=turns,
            ),
        )
    assert resp.status_code == 200
    assert len(calls) == 1
    answer = resp.json()["hus_answer"]
    assert answer["status"] == "answered"
    assert answer["dataset"] == "f1"
    assert answer["citations"]


@pytest.mark.parametrize(
    "question",
    [
        "quay lại khung chương trình đào tạo",
        "MAT3507 có mấy tín chỉ?",
        "ngành Khoa học dữ liệu có gì?",
        "nội dung môn Giải tích",
    ],
)
def test_workspace_topic_shifts_after_mat2400_f3_do_not_anchor_mat2400(
    grounded_workspace, monkeypatch, question
):
    turns, _ = _cs_mat2400_f3_recent_turns(grounded_workspace)

    def provider(request):
        wire = json.loads(json.loads(request.content)["messages"][-1]["content"])
        assert "active_topic_anchor" not in wire
        return httpx.Response(200, json=completion({
            "kind": "grounded_rag_v1",
            "decision": "needs_clarification",
            "dataset": None,
            "condition_audit": {"has_unverified_condition_or_negation": False, "note": ""},
            "reply_vi": "Vui lòng nêu rõ hơn yêu cầu tra cứu của bạn.",
        }))

    transport(monkeypatch, provider)
    with closing(TestClient(app)) as client:
        resp = client.post(
            "/hus/chat",
            json=_base_payload(
                question=question,
                major="computer_science",
                version="QD3568-2023",
                allow_generated_reference=True,
                allow_llm_rewrite=True,
                recent_turns=turns,
            ),
        )
    assert resp.status_code == 200


def test_workspace_f3_continuation_without_consent_never_leaks_f3_chunks(grounded_workspace, monkeypatch):
    turns, _ = _cs_mat2400_f3_recent_turns(grounded_workspace)

    def provider(request):
        wire = json.loads(json.loads(request.content)["messages"][-1]["content"])
        assert all(c["dataset"] != "f3" for c in wire["retrieved_chunks"])
        return httpx.Response(200, json=completion({
            "kind": "grounded_rag_v1",
            "decision": "permission_required",
            "dataset": "f3",
            "condition_audit": {"has_unverified_condition_or_negation": False, "note": ""},
            "reply_vi": "Vui lòng bật quyền kiến thức AI tham khảo để xem nội dung chi tiết môn học.",
        }))

    transport(monkeypatch, provider)
    with closing(TestClient(app)) as client:
        resp = client.post(
            "/hus/chat",
            json=_base_payload(
                question="trả lời chi tiết hơn",
                major="computer_science",
                version="QD3568-2023",
                allow_generated_reference=False,
                allow_llm_rewrite=True,
                recent_turns=turns,
            ),
        )
    assert resp.status_code == 200
    answer = resp.json()["hus_answer"]
    assert all(c["dataset"] != "f3" for c in answer["citations"])


def test_workspace_progressive_four_turn_program_framework_flow(grounded_workspace, monkeypatch):
    release_id = grounded_workspace.data.release_identity["release_id"]
    major = "computer_science"
    version = "QD3568-2023"

    def provider(request):
        wire = json.loads(json.loads(request.content)["messages"][-1]["content"])
        payload = {
            "kind": "grounded_rag_v1",
            "decision": "answered",
            "dataset": "f2",
            "condition_audit": {"has_unverified_condition_or_negation": False, "note": ""},
            "used_f2_fields": ["program_groups"],
            "reply_vi": None,
        }
        if wire.get("conversation_history"):
            payload["f2_presentation"] = {"style": "detailed"}
        return httpx.Response(200, json=completion(payload))

    calls = transport(monkeypatch, provider)
    with closing(TestClient(app)) as client:
        # Turn 1: overview
        r1 = client.post(
            "/hus/chat",
            json=_base_payload(
                question="tôi muốn biết về khung chương trình",
                major=major,
                version=version,
                allow_llm_rewrite=True,
            ),
        )
        assert r1.status_code == 200
        body1 = r1.json()
        assert body1["hus_answer"]["status"] == "answered"
        assert body1["hus_answer"]["facts"]["field"] == "program_groups"
        assert "### Khung chương trình —" not in body1["reply"]
        turn1_calls = len(calls)

        t1 = _turn(
            question="tôi muốn biết về khung chương trình",
            reply=body1["reply"][:1000],
            major=major,
            version=version,
            release_id=release_id,
            dataset="f2",
            course_code=None,
        )

        # Turn 2: overview -> detailed
        r2 = client.post(
            "/hus/chat",
            json=_base_payload(
                question="trả lời chi tiết hơn đi",
                major=major,
                version=version,
                allow_llm_rewrite=True,
                recent_turns=[t1],
            ),
        )
        assert r2.status_code == 200
        assert len(calls) == turn1_calls + 1
        body2 = r2.json()
        assert "### Khung chương trình —" in body2["reply"]
        assert "Số học phần trong nhóm:" in body2["reply"]
        assert body2["hus_answer"]["facts"]["presentation_style"] == "detailed"

        t2 = _turn(
            question="trả lời chi tiết hơn đi",
            reply=body2["reply"][:1000],
            major=major,
            version=version,
            release_id=release_id,
            dataset="f2",
            course_code=None,
        )

        # Turn 3: detailed -> promoted to full
        r3 = client.post(
            "/hus/chat",
            json=_base_payload(
                question="trả lời chi tiết hơn nữa",
                major=major,
                version=version,
                allow_llm_rewrite=True,
                recent_turns=[t1, t2],
            ),
        )
        assert r3.status_code == 200
        assert len(calls) == turn1_calls + 2
        body3 = r3.json()
        assert "### Khung chương trình (Chi tiết đầy đủ) —" in body3["reply"]
        assert body3["hus_answer"]["facts"]["presentation_style"] == "full"

        t3 = _turn(
            question="trả lời chi tiết hơn nữa",
            reply=body3["reply"][:1000],
            major=major,
            version=version,
            release_id=release_id,
            dataset="f2",
            course_code=None,
        )

        # Turn 4: full -> promoted to ceiling
        r4 = client.post(
            "/hus/chat",
            json=_base_payload(
                question="chi tiết nữa được không",
                major=major,
                version=version,
                allow_llm_rewrite=True,
                recent_turns=[t2, t3],
            ),
        )
        assert r4.status_code == 200
        assert len(calls) == turn1_calls + 3
        body4 = r4.json()
        assert "Đã hiển thị toàn bộ dữ kiện chi tiết nhất" in body4["reply"]
        assert body4["hus_answer"]["facts"]["presentation_style"] == "ceiling"
        assert body4["hus_answer"]["facts"].get("detail_ceiling_reached") is True


def test_workspace_prerequisite_multiturn_resolution_and_followup(grounded_workspace, monkeypatch):
    release_id = grounded_workspace.data.release_identity["release_id"]
    major = "computer_science"
    version = "QD3568-2023"
    captured_wires: list[dict] = []

    def provider(request):
        wire = json.loads(json.loads(request.content)["messages"][-1]["content"])
        captured_wires.append(wire)
        question = wire["question"].lower()
        if "giải tích 3" in question:
            selected = {
                "f2_course_fields": {"MAT2503": ["prerequisites"]},
                "active_course_code": "MAT2503",
            }
        elif "tiên quyết" in question:
            assert any(row["course_code"] == "MAT2502" for row in wire["f2_candidate_courses"])
            assert "MAT2502" in wire.get("related_course_codes", [])
            selected = {
                "f2_course_fields": {"MAT2502": ["name"]},
                "active_course_code": "MAT2502",
            }
        else:
            selected = {
                "f2_course_fields": {"MAT2502": ["credits"]},
                "active_course_code": "MAT2502",
            }
        return httpx.Response(200, json=completion({
            "kind": "grounded_rag_v1",
            "decision": "answered",
            "dataset": "f2",
            "condition_audit": {"has_unverified_condition_or_negation": False, "note": ""},
            "reply_vi": None,
            **selected,
        }))

    calls = transport(monkeypatch, provider)
    with closing(TestClient(app)) as client:
        # Turn 1: prerequisites for Giải tích 3 (MAT2503) -> resolves MAT2502 with 2 PDF citations.
        q1 = "cho tôi biết muốn học giải tích 3 thì phải học môn gì"
        r1 = client.post(
            "/hus/chat",
            json=_base_payload(
                question=q1,
                major=major,
                version=version,
                allow_llm_rewrite=True,
            ),
        )
        assert r1.status_code == 200
        body1 = r1.json()
        assert "- MAT2502 — Giải tích 2 [2]" in body1["reply"]
        assert len(body1["hus_answer"]["citations"]) == 2
        assert all(c["evidence_kind"] == "pdf" for c in body1["hus_answer"]["citations"])
        assert body1["hus_answer"]["facts"]["course_code"] == "MAT2503"

        t1 = _turn(
            question=q1,
            reply=body1["reply"][:1000],
            major=major,
            version=version,
            release_id=release_id,
            dataset="f2",
            course_code="MAT2503",
        )

        # Turn 2: follow-up asking what the prerequisite code is -> resolves MAT2502 name.
        q2 = "cái mã tiên quyết đấy là môn gì"
        r2 = client.post(
            "/hus/chat",
            json=_base_payload(
                question=q2,
                major=major,
                version=version,
                allow_llm_rewrite=True,
                recent_turns=[t1],
            ),
        )
        assert r2.status_code == 200
        body2 = r2.json()
        assert "MAT2502 — Giải tích 2" in body2["reply"]
        assert "Mỗi lượt hỏi một loại thông tin" not in body2["reply"]

        t2 = _turn(
            question=q2,
            reply=body2["reply"][:1000],
            major=major,
            version=version,
            release_id=release_id,
            dataset="f2",
            course_code="MAT2502",
        )

        # Turn 3: follow-up asking credits for that course -> returns MAT2502 credits (4).
        r3 = client.post(
            "/hus/chat",
            json=_base_payload(
                question="môn đó mấy tín chỉ?",
                major=major,
                version=version,
                allow_llm_rewrite=True,
                recent_turns=[t1, t2],
            ),
        )
        assert r3.status_code == 200
        body3 = r3.json()
        assert "Số tín chỉ: 4" in body3["reply"]

    assert len(calls) == 3 and len(captured_wires) == 3
