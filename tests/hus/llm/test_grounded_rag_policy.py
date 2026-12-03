"""Offline unit and demo-endpoint tests for --answer-policy grounded_rag (0 Google calls)."""

from __future__ import annotations

import json
from unittest.mock import patch

import httpx
import pytest
from fastapi import HTTPException, Response

from app.hus import demo
from app.hus.answering import HUSAnswerer
from app.hus.demo_course_context import DemoCourseContext, DemoQuestion
from app.hus.grounded_context import build_grounded_context
from app.hus.llm.auto import AutoLLMPolicy, AutoLLMUnavailable
from app.hus.llm.client import HUSLLMClient, HUSLLMError
from app.hus.llm.config import HUSLLMSettings
from app.hus.llm.grounded_rag import build_grounded_messages, grounded_rag_reply
from app.schemas.hus import HUSQuestion
from app.services.hus_service import get_hus_answerer

SECRET_KEY = "synthetic-grounded-secret-key"


@pytest.fixture(scope="module")
def grounded_answerer() -> HUSAnswerer:
    base = get_hus_answerer()
    return HUSAnswerer(base.data, answer_policy="grounded_rag")


def _make_client(responder, *, api_key: str = SECRET_KEY) -> tuple[HUSLLMClient, list[dict]]:
    seen_payloads: list[dict] = []

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        user_payload = json.loads(body["messages"][-1]["content"])
        seen_payloads.append(user_payload)
        result = responder(user_payload)
        if isinstance(result, httpx.Response):
            return result
        content = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
        return httpx.Response(
            200,
            json={
                "model": "gemini-3.5-flash-lite",
                "choices": [{"finish_reason": "stop", "message": {"content": content}}],
                "usage": {"prompt_tokens": 320, "completion_tokens": 64, "total_tokens": 384},
            },
        )

    settings = HUSLLMSettings(
        enabled=True,
        api_key=api_key,
        model="gemini-3.5-flash-lite",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
    )
    return HUSLLMClient(settings, transport=httpx.MockTransport(handler)), seen_payloads


def _wire_ok(**overrides) -> dict:
    base = {
        "kind": "grounded_rag_v1",
        "decision": "answered",
        "dataset": "f2",
        "condition_audit": {"has_unverified_condition_or_negation": False, "note": "Tra cứu trực tiếp"},
        "used_chunk_ids": [],
        "used_course_codes": [],
        "used_f2_fields": [],
        "suggested_major": None,
        "active_course_code": None,
        "reply_vi": "Thông tin hợp lệ.",
    }
    base.update(overrides)
    return base


def test_grounded_prompt_shows_one_f2_course_selection(grounded_answerer):
    request = HUSQuestion(question="MAT3507 và MAT3550E mỗi môn bao nhiêu tín chỉ?",
                          major="computer_science", version="QD3568-2023")
    context = build_grounded_context(request, grounded_answerer)
    messages, _ = build_grounded_messages(context)
    system = messages[0]["content"]
    assert "used_course_codes" not in system
    samples = [
        json.loads(line) for line in system.splitlines()
        if line.startswith('{"kind":"grounded_rag_v1"')
    ]
    assert len(samples) == 2
    course, program = samples
    assert course["f2_course_fields"] == {"MAT3507": ["credits"], "MAT3550E": ["credits"]}
    assert "used_f2_fields" not in course and course["reply_vi"] is None
    assert program["used_f2_fields"] == ["program_course_count"]
    assert "f2_course_fields" not in program and program["reply_vi"] is None
    assert "course_code" in system


@pytest.mark.parametrize(("question", "major", "version", "selection"), [
    pytest.param("Môn Thiết kế và đánh giá thuật toán", "computer_science", "QD3568-2023",
                 {"MAT3552E": ["course_code", "course_name", "credits", "course_group", "course_type"]}, id="G019"),
    pytest.param("Môn Phương trình vi phân có mã học phần là gì và mấy tín chỉ?",
                 "mathematics", "QD3565-2023", {"MAT2314": ["course_code", "credits"]}, id="G031"),
    pytest.param("Môn Phương trình vi phân có mã học phần là gì và mấy tín chỉ?",
                 "computer_science", "QD3568-2023", {"MAT2403": ["course_code", "credits"]}, id="G032"),
    pytest.param("Học phần Phương pháp nghiên cứu khoa học có mã là gì?",
                 "mathematics_informatics", "QD3567-2023", {"MAT1201": ["course_code"]}, id="G033"),
    pytest.param("Học phần Phương pháp nghiên cứu khoa học có mã là gì?",
                 "mathematics", "QD3565-2023", {"MAT2315": ["course_code"]}, id="G034"),
    pytest.param("Môn Ngôn ngữ hình thức và ôtômat có mã môn và số tín chỉ thế nào?",
                 "mathematics_informatics", "QD3567-2023", {"MAT3509": ["course_code", "credits"]}, id="G035"),
    pytest.param("cho minh xin full info mon giai tich 3: ma mon, ten tieng anh, so tin chi va so gio hoc luon nha",
                 "mathematics", "QD3565-2023", {"MAT2304": ["course_code", "name_en", "credits", "hours"]}, id="G084"),
    pytest.param("Trong các môn ngoại ngữ B1 của chương trình, môn Tiếng Nhật Bản B1 và Tiếng Hàn Quốc B1 "
                 "có mã học phần và số tín chỉ là bao nhiêu?", "computer_science", "QD3568-2023",
                 {"FLF1607": ["course_code", "credits"], "FLF1707": ["course_code", "credits"]}, id="G088"),
    pytest.param("Điều kiện tiên quyết của Cơ sở dữ liệu MAT3507 là gì?",
                 "computer_science", "QD3568-2023", {"MAT3507": ["prerequisite_source_rows"]}, id="prerequisite-alias"),
])
def test_grounded_f2_accepts_known_course_fields(grounded_answerer, question, major, version, selection):
    client, payloads = _make_client(lambda _: _wire_ok(f2_course_fields=selection, reply_vi=None))
    request = HUSQuestion(question=question, major=major, version=version)
    response = grounded_rag_reply(request, grounded_answerer, client)
    answer = response.hus_answer
    assert len(payloads) == 1 and response.interpretation.used
    assert (answer.status, answer.dataset, answer.major, answer.version) == ("answered", "f2", major, version)
    assert {c.metadata["course_code"] for c in answer.citations} == set(selection)
    assert all(c.evidence_kind == "pdf" and c.pdf_page for c in answer.citations)
    candidates = {row["course_code"]: row for row in payloads[0]["f2_candidate_courses"]}
    aliases = {"course_name": "name", "prerequisite_source_rows": "prerequisites"}
    for code, fields in selection.items():
        source = candidates[code]
        actual = (answer.facts["course_values"][code] if len(fields) > 1
                  else {answer.facts["field"]: answer.facts["value"]})
        for field in fields:
            assert actual[aliases.get(field, field)] == source[field]
        if "course_code" in fields:
            assert code in answer.reply
        if "course_group" in fields:
            assert f"Nhóm học phần: {source['course_group']}" in answer.reply
        if "course_type" in fields:
            assert "Loại học phần:" in answer.reply


def test_grounded_f2_combines_course_selection_and_program_field(grounded_answerer):
    client, payloads = _make_client(lambda _: _wire_ok(
        f2_course_fields={"MAT3507": ["course_code", "credits"]},
        used_f2_fields=["program_credits"], reply_vi=None,
    ))
    request = HUSQuestion(
        question="Chương trình yêu cầu tổng bao nhiêu tín chỉ, và mã môn Cơ sở dữ liệu có mấy tín chỉ?",
        major="computer_science", version="QD3568-2023",
    )
    result = grounded_rag_reply(request, grounded_answerer, client)
    answer = result.hus_answer
    total = payloads[0]["f2_program"]["credits_required"]
    assert answer.facts["value"] == {"credits_required": total}
    assert answer.facts["course_values"] == {"MAT3507": {"course_code": "MAT3507", "credits": 4}}
    assert answer.citations[0].metadata["course_code"] == "MAT3507"
    assert answer.citations[-1].metadata["scope"] == answer.facts["scope"]
    assert json.loads(answer.citations[-1].quote)["credits_required"] == total


def test_grounded_f2_resolves_named_thesis_alternative_group(grounded_answerer):
    def respond(payload):
        return _wire_ok(used_f2_fields=["group_rules"], reply_vi=None)

    request = HUSQuestion(
        question="Khối các học phần thay thế khóa luận tốt nghiệp của ngành KHMTTT yêu cầu mấy tín chỉ "
                 "và gồm những môn nào?",
        major="computer_science", version="QD3568-2023",
    )
    client, seen = _make_client(respond)
    result = grounded_rag_reply(request, grounded_answerer, client)
    assert result.hus_answer.status == "answered"
    assert result.hus_answer.facts["value"]["group_key"] == "V.3.2"
    assert result.hus_answer.facts["value"]["min_credits_if_selected"] == 7
    assert result.hus_answer.facts["value"]["offered_credits"] == 7
    members = sorted(c.course_code for c in grounded_answerer.data.f2_courses(
        major=request.major, version=request.version,
    ) if c.membership["course_group"] == "V.3.2")
    assert members
    assert list(seen[0]["f2_program"]["group_courses"]) == ["V.3.2"]
    assert [row["course_code"] for row in result.hus_answer.facts["courses"]] == members
    sources = [json.loads(c.quote) for c in result.hus_answer.citations]
    assert sources == [result.hus_answer.facts["value"], {"group_key": "V.3.2", "course_codes": members}]

    conflict = request.model_copy(update={"group_key": "V.3.1"})
    with pytest.raises(HUSLLMError) as error:
        grounded_rag_reply(conflict, grounded_answerer, client)
    assert error.value.diagnostic.grounded_issue == "group_scope"


def test_grounded_f2_keeps_group_lookup_by_code(grounded_answerer):
    client, _ = _make_client(lambda _: _wire_ok(used_f2_fields=["group_rules"], reply_vi=None))
    request = HUSQuestion(question="Nhóm V.3.1 có bao nhiêu tín chỉ?",
                          major="computer_science", version="QD3568-2023")
    result = grounded_rag_reply(request, grounded_answerer, client)
    assert result.hus_answer.facts["value"]["group_key"] == "V.3.1"
    assert result.hus_answer.facts["value"]["min_credits_if_selected"] == 7
    assert result.hus_answer.citations


@pytest.mark.parametrize(("question", "major", "version", "code", "fields", "credits"), [
    pytest.param("Môn Giáo dục thể chất PES1000 có bao nhiêu tín chỉ và bao nhiêu giờ học?",
                 "mathematics", "QD3565-2023", "PES1000", ["credits", "hours"], 4, id="G021"),
    pytest.param("Giáo dục quốc phòng - an ninh (CME1000) chia mấy tiết lý thuyết, mấy tiết thực hành?",
                 "computer_science", "QD3568-2023", "CME1000", ["hours"], None, id="G022"),
])
def test_grounded_f2_reports_missing_hours(grounded_answerer, question, major, version, code, fields, credits):
    client, payloads = _make_client(lambda _: _wire_ok(f2_course_fields={code: fields}, reply_vi=None))
    request = HUSQuestion(question=question, major=major, version=version)
    response = AutoLLMPolicy().reply(request, grounded_answerer, grounded_client=client)
    answer = response.hus_answer
    candidate = next(row for row in payloads[0]["f2_candidate_courses"] if row["course_code"] == code)
    assert candidate["hours"] is None
    assert code in answer.reply
    assert "Số giờ học: chưa có dữ kiện trong nguồn đã lưu" in answer.reply
    assert response.interpretation.used
    if credits is None:
        assert answer.status == "no_information"
        assert answer.diagnostic.code == "evidence_unavailable"
        assert not answer.facts and not answer.citations
        assert "Số tín chỉ:" not in answer.reply
    else:
        assert answer.status == "answered"
        assert answer.facts["course_values"] == {code: {"credits": credits, "hours": None}}
        assert f"Số tín chỉ: {credits}" in answer.reply
        assert answer.citations
        assert all(c.metadata["course_code"] == code for c in answer.citations)
        assert all(json.loads(c.quote)["credits_in_source"] == credits for c in answer.citations)


@pytest.mark.parametrize(("question", "keys", "minima", "offered", "field"), [
    pytest.param("Định hướng Cơ học trong chương trình Toán học yêu cầu tối thiểu bao nhiêu tín chỉ tự chọn?",
                 ["V.2.3"], [15], [36], "group_rules", id="G052"),
    pytest.param("Cho biết quy định tín chỉ của nhóm V.2.1 và nhóm V.2.2 trong ngành Toán học.",
                 ["V.2.1", "V.2.2"], [15, 15], [39, 48], "program_groups", id="G060"),
    pytest.param("Định hướng Toán lý thuyết và định hướng Toán ứng dụng có tối thiểu bao nhiêu tín chỉ?",
                 ["V.2.1", "V.2.2"], [15, 15], [39, 48], "program_groups", id="two-group-titles"),
])
def test_grounded_f2_resolves_scoped_group_rules(grounded_answerer, question, keys, minima, offered, field):
    client, payloads = _make_client(lambda _: _wire_ok(used_f2_fields=["group_rules"], reply_vi=None))
    request = HUSQuestion(question=question, major="mathematics", version="QD3565-2023")
    response = AutoLLMPolicy().reply(request, grounded_answerer, grounded_client=client)
    answer = response.hus_answer
    assert answer.status == "answered" and answer.facts["field"] == field
    rows = [answer.facts["value"]] if field == "group_rules" else answer.facts["value"]
    assert [row["group_key"] for row in rows] == keys
    assert [row["min_credits_if_selected"] for row in rows] == minima
    assert [row["offered_credits"] for row in rows] == offered
    cited = [json.loads(c.quote) for c in answer.citations]
    assert [row for row in cited if "group_title" in row] == rows
    assert all(c.metadata["scope"] == answer.facts["scope"] for c in answer.citations)
    group_members = payloads[0]["f2_program"].get("group_courses", {})
    assert set(group_members) <= set(keys)
    assert answer.facts.get("courses", []) == [member for key in keys for member in group_members.get(key, [])]


@pytest.mark.parametrize("question", [
    "Nhóm V.2.1 và nhóm V.9.9 trong ngành Toán học cần bao nhiêu tín chỉ?",
    "Cần bao nhiêu tín chỉ tự chọn trong nhóm chuyên sâu?",
])
def test_grounded_f2_rejects_unverified_group_rules(grounded_answerer, question):
    client, _ = _make_client(lambda _: _wire_ok(used_f2_fields=["group_rules"], reply_vi=None))
    request = HUSQuestion(question=question, major="mathematics", version="QD3565-2023")
    with pytest.raises(HUSLLMError) as error:
        grounded_rag_reply(request, grounded_answerer, client)
    assert error.value.diagnostic.grounded_issue == "group_scope"


@pytest.mark.parametrize(("selection", "issue"), [
    ({"MAT2403": ["course_code"]}, "unknown_course"),
    ({"MAT2314": ["name", "course_name"]}, "course_fields"),
    ({"MAT2314": ["program_course_count"]}, "schema_course_fields"),
])
def test_known_f2_aliases_preserve_scope_and_selection_checks(grounded_answerer, selection, issue):
    client, _ = _make_client(lambda _: _wire_ok(f2_course_fields=selection, reply_vi=None))
    request = HUSQuestion(question="Môn Phương trình vi phân có mã học phần là gì?",
                          major="mathematics", version="QD3565-2023")
    with pytest.raises(HUSLLMError) as error:
        grounded_rag_reply(request, grounded_answerer, client)
    assert error.value.diagnostic.grounded_issue == issue


def test_natural_english_and_multifield_f2_work_in_single_call(grounded_answerer):
    def respond(p):
        row = next(c for c in p["f2_candidate_courses"] if c["course_code"] == "MAT3507")
        h = row["hours"]
        return _wire_ok(
            dataset="f2",
            used_course_codes=["MAT3507"],
            used_f2_fields=["name_en", "credits", "hours"],
            active_course_code="MAT3507",
            reply_vi=(
                f"Học phần MAT3507 (Cơ sở dữ liệu) có tên tiếng Anh là {row['name_en']}, "
                f"khối lượng {row['credits']} tín chỉ ({h['lecture']} giờ lý thuyết, "
                f"{h['practice']} giờ thực hành, {h['self_study']} giờ tự học)."
            ),
        )

    client, payloads = _make_client(respond)
    req = HUSQuestion(
        question="What are the English name, credits, and study hours of CSDL?",
        major="computer_science",
        version="QD3568-2023",
    )
    result = grounded_rag_reply(req, grounded_answerer, client)
    assert len(payloads) == 1
    assert any(c["course_code"] == "MAT3507" for c in payloads[0]["f2_candidate_courses"])
    assert result.interpretation is not None and result.interpretation.used is True
    assert result.generation is None
    assert result.hus_answer.status == "answered"
    assert result.hus_answer.dataset == "f2"
    assert result.hus_answer.facts["course_code"] == "MAT3507"
    assert len(result.hus_answer.citations) >= 3
    assert "Databases" in result.reply


def test_two_course_comparison_in_same_major_is_supported(grounded_answerer):
    client, payloads = _make_client(
        lambda p: _wire_ok(
            dataset="f2",
            used_course_codes=["MAT3507", "MAT3550E"],
            used_f2_fields=["credits"],
            reply_vi="Trong chương trình KHMTTT, MAT3507 có 3 tín chỉ còn MAT3550E có 4 tín chỉ.",
        )
    )
    req = HUSQuestion(
        question="So sánh số tín chỉ giữa MAT3507 và MAT3550E giúp mình",
        major="computer_science",
        version="QD3568-2023",
    )
    result = grounded_rag_reply(req, grounded_answerer, client)
    assert len(payloads) == 1
    assert result.hus_answer.status == "answered"
    assert result.hus_answer.facts["used_course_codes"] == ["MAT3507", "MAT3550E"]
    assert len(result.hus_answer.citations) == 2
    assert [c.metadata["course_code"] for c in result.hus_answer.citations] == ["MAT3507", "MAT3550E"]
    blocks = result.reply.split("\n\n")
    assert blocks[0].startswith("MAT3507") and "Số tín chỉ: 4" in blocks[0]
    assert blocks[1].startswith("MAT3550E") and "Số tín chỉ: 3" in blocks[1]


@pytest.mark.parametrize("dataset", ["f2", "f3"])
def test_demo_resets_context_after_returning_two_courses(grounded_answerer, monkeypatch, dataset):
    first, second = "MAT3507", "MAT3550E"

    def respond(payload):
        if dataset == "f2":
            return _wire_ok(f2_course_fields={first: ["credits"], second: ["credits"]}, reply_vi=None)
        refs = [
            next(row["chunk_id"] for row in payload["retrieved_chunks"]
                 if row["dataset"] == "f3" and row["course_code"] == code)
            for code in (first, second)
        ]
        return _wire_ok(dataset="f3", used_chunk_ids=refs, reply_vi="Tóm tắt nội dung của hai học phần.")

    client, _ = _make_client(respond)
    policy = AutoLLMPolicy()
    reply = policy.reply
    monkeypatch.setattr(policy, "reply", lambda *args, **kwargs: reply(*args, grounded_client=client, **kwargs))
    monkeypatch.setattr(demo, "auto_policy", policy)
    monkeypatch.setattr(demo, "auto_enabled", lambda: True)
    monkeypatch.setattr(demo, "current_answerer", lambda: grounded_answerer)
    version = "QD3568-2023"
    request = DemoQuestion(
        question=(f"So sánh số tín chỉ của {first} và {second}" if dataset == "f2"
                  else f"Tóm tắt nội dung {first} và {second}"),
        major="computer_science", version=version, dataset=dataset, allow_generated_reference=dataset == "f3",
        course_context=DemoCourseContext(major="computer_science", version=version, course_code="MAT1207"),
    )
    response = Response()
    result = demo.reply(request, response)
    assert result.hus_answer.status == "answered"
    assert {c.metadata["course_code"] for c in result.hus_answer.citations} == {first, second}
    assert response.headers[demo.RESET_COURSE_CONTEXT] == "1"


@pytest.mark.parametrize(("question", "active_code", "consent", "has_profile", "status"), [
    pytest.param("Nó gồm những chủ đề chính nào?", "MAT2304", True, False, "no_information", id="G044-T2"),
    ("Môn đó có mục tiêu gì?", "MAT2304", True, False, "no_information"),
    ("Nó gồm những chủ đề chính nào?", "MAT2304", False, False, "needs_clarification"),
    ("Còn tiên quyết của nó?", "MAT2304", True, False, "needs_clarification"),
    ("Nội dung MAT2300 là gì?", "MAT2304", True, False, "needs_clarification"),
    ("Môn đó gồm những chủ đề chính nào?", "MAT2300", True, True, "needs_clarification"),
    ("Môn đó gồm những chủ đề chính nào?", "MAT9999", True, None, "needs_clarification"),
])
def test_grounded_f3_checks_the_active_course_profile(
    grounded_answerer, monkeypatch, question, active_code, consent, has_profile, status,
):
    chunks = grounded_answerer.data.chunks

    def without_mat2304_profile(dataset, **scope):
        return tuple(c for c in chunks(dataset, **scope)
                     if dataset != "f3" or c.metadata["course_code"] != "MAT2304")

    monkeypatch.setattr(grounded_answerer.data, "chunks", without_mat2304_profile)
    client, seen = _make_client(lambda _: _wire_ok(
        decision="needs_clarification" if consent else "permission_required",
        dataset=None if consent else "f3", active_course_code=active_code,
        reply_vi="Bạn đang hỏi môn học nào?" if consent else "Bạn hãy bật kiến thức AI tham khảo.",
    ))
    request = HUSQuestion(question=question, major="mathematics", version="QD3565-2023",
                          allow_generated_reference=consent)
    answer = grounded_rag_reply(request, grounded_answerer, client, active_course_code=active_code).hus_answer
    payload, = seen
    assert payload["active_course_has_f3_profile"] is has_profile
    if not consent:
        assert all(chunk["dataset"] != "f3" for chunk in payload["retrieved_chunks"])
        assert answer.diagnostic.code == "permission_required"
    assert answer.status == status
    assert not answer.citations and not answer.facts
    if status == "no_information":
        assert answer.dataset == "f3" and answer.diagnostic.code == "evidence_unavailable"
        assert "MAT2304" in answer.reply and "chưa có hồ sơ tham khảo" in answer.reply
        assert all(chunk["dataset"] != "f3" for chunk in payload["retrieved_chunks"])


def test_grounded_f3_retrieves_the_referenced_course_instead_of_weak_title_matches(grounded_answerer):
    def respond(payload):
        assert payload["active_course_has_f3_profile"] is True
        chunks = [chunk for chunk in payload["retrieved_chunks"] if chunk["dataset"] == "f3"]
        assert {chunk["course_code"] for chunk in chunks} == {"MAT2304"}
        assert any(chunk["field"] == "content" for chunk in chunks)
        chosen = next(chunk for chunk in chunks if chunk["field"] == "content")
        return _wire_ok(dataset="f3", used_chunk_ids=[chosen["chunk_id"]], reply_vi="Nội dung của Giải tích 3.")

    client, seen = _make_client(respond)
    request = HUSQuestion(question="Nó gồm những chủ đề chính nào?", major="mathematics",
                          version="QD3565-2023", allow_generated_reference=True)
    answer = grounded_rag_reply(request, grounded_answerer, client, active_course_code="MAT2304").hus_answer
    assert len(seen) == 1
    assert answer.status == "answered" and answer.dataset == "f3"
    assert {c.metadata["course_code"] for c in answer.citations} == {"MAT2304"}


def test_f2_renders_credit_from_source_when_model_puts_wrong_number_after_label(grounded_answerer):
    client, _ = _make_client(
        lambda p: _wire_ok(
            used_course_codes=["MAT3507"],
            used_f2_fields=["credits"],
            reply_vi="Số tín chỉ của MAT3507: 999.",
        )
    )
    req = HUSQuestion(question="MAT3507 có mấy tín chỉ?", major="computer_science", version="QD3568-2023")
    result = grounded_rag_reply(req, grounded_answerer, client)
    assert result.hus_answer.facts["value"] == 4
    assert "Số tín chỉ: 4" in result.reply and "999" not in result.reply
    assert result.hus_answer.citations[0].metadata["course_code"] == "MAT3507"


def test_f2_selects_fields_for_each_course_without_generated_prose(grounded_answerer):
    client, payloads = _make_client(
        lambda p: _wire_ok(
            f2_course_fields={"MAT3507": ["name_en"], "MAT3550E": ["credits"]},
            reply_vi=None,
        )
    )
    req = HUSQuestion(
        question="MAT3507 tên tiếng Anh là gì, còn MAT3550E mấy tín chỉ?",
        major="computer_science",
        version="QD3568-2023",
    )
    result = grounded_rag_reply(req, grounded_answerer, client)
    assert len(payloads) == 1
    assert result.hus_answer.facts["course_values"] == {
        "MAT3507": {"name_en": "Databases"}, "MAT3550E": {"credits": 3},
    }
    assert "Tên tiếng Anh: Databases" in result.reply
    assert "Số tín chỉ: 3" in result.reply and "Số tín chỉ: 4" not in result.reply
    assert {c.metadata["course_code"] for c in result.hus_answer.citations} == {"MAT3507", "MAT3550E"}


@pytest.mark.parametrize(("question", "major", "version", "count"), [
    ("Danh mục ngành Toán học có bao nhiêu học phần?", "mathematics", "QD3565-2023", 90),
    pytest.param("Chương trình Khoa học dữ liệu có tổng cộng bao nhiêu mã học phần trong danh mục?",
                 "data_science", "QD3569-2023", 65, id="G055"),
    pytest.param("Trong danh mục ngành KHMTTT có tất cả bao nhiêu học phần?",
                 "computer_science", "QD3568-2023", 67, id="G056"),
    ("How many courses are in the Data Science curriculum?", "data_science", "QD3569-2023", 65),
])
def test_f2_program_count_is_rendered_from_snapshot(grounded_answerer, question, major, version, count):
    client, _ = _make_client(
        lambda p: _wire_ok(used_f2_fields=["program_course_count"], reply_vi=None)
    )
    req = HUSQuestion(question=question, major=major, version=version)
    result = grounded_rag_reply(req, grounded_answerer, client)
    assert result.hus_answer.facts["value"] == {
        "catalog_course_count": count, "student_required_course_count": None,
    }
    assert f"danh mục có {count} học phần" in result.reply
    assert result.hus_answer.citations


def test_f2_program_list_is_rendered_from_snapshot(grounded_answerer):
    client, _ = _make_client(lambda _: _wire_ok(used_f2_fields=["program_course_list"], reply_vi=None))
    request = HUSQuestion(question="Liệt kê toàn bộ học phần trong danh mục chương trình Toán tin.",
                          major="mathematics_informatics", version="QD3567-2023")
    answer = grounded_rag_reply(request, grounded_answerer, client).hus_answer
    expected = {c.course_code for c in grounded_answerer.data.f2_courses(
        major=request.major, version=request.version,
    )}
    assert answer.status == "answered" and answer.facts["field"] == "program_course_list"
    rows = answer.facts["value"]["courses"]
    assert len(rows) == len(expected)
    assert {row["course_code"] for row in rows} == expected
    assert set(json.loads(answer.citations[0].quote)["course_codes"]) == expected


@pytest.mark.parametrize(("question", "field", "major", "version", "reason"), [
    pytest.param("Để ra trường đúng hạn thì một sinh viên ngành Toán học phải đăng ký chính xác bao nhiêu môn học tất cả?",
                 "program_course_count", "mathematics", "QD3565-2023", "số môn mỗi sinh viên phải học", id="G058"),
    pytest.param("Liệt kê giúp mình các môn bắt buộc có số tín chỉ lớn hơn hoặc bằng 4 trong chương trình Toán tin.",
                 "program_course_list", "mathematics_informatics", "QD3567-2023", "lọc danh mục", id="G059"),
    ("Ngành Toán học cần hoàn thành mấy học phần để tốt nghiệp?",
     "program_course_count", "mathematics", "QD3565-2023", "số môn mỗi sinh viên phải học"),
    ("Liệt kê học phần của chương trình Toán tin có >= 4 TC.",
     "program_course_list", "mathematics_informatics", "QD3567-2023", "lọc danh mục"),
    ("Cho xem các môn tự chọn trong danh mục ngành Toán tin.",
     "program_course_list", "mathematics_informatics", "QD3567-2023", "lọc danh mục"),
    ("List all required courses in the Mathematics Informatics curriculum.",
     "program_course_list", "mathematics_informatics", "QD3567-2023", "lọc danh mục"),
    ("Chương trình Toán tin có bao nhiêu môn bắt buộc?",
     "program_course_count", "mathematics_informatics", "QD3567-2023", "theo điều kiện"),
])
def test_f2_aggregate_rejects_an_unverified_catalog_scope(grounded_answerer, question, field, major, version, reason):
    client, seen = _make_client(lambda _: _wire_ok(used_f2_fields=[field], reply_vi=None))
    request = HUSQuestion(question=question, major=major, version=version)
    response = AutoLLMPolicy().reply(request, grounded_answerer, grounded_client=client)
    answer = response.hus_answer
    assert len(seen) == 1 and response.interpretation.used
    assert answer.status == "no_information" and answer.dataset == "f2"
    assert answer.diagnostic.code == "unsupported_operation"
    assert reason in answer.reply
    assert not answer.facts and not answer.citations and not answer.warnings
    assert "90" not in answer.reply and "68" not in answer.reply


def test_filtered_f1_synthesis_without_verbatim_copy_constraint(grounded_answerer):
    def respond(p):
        f1_chunks = [c for c in p["retrieved_chunks"] if c["dataset"] == "f1" and c["version"] == "2023"]
        target = f1_chunks[0]["chunk_id"]
        return _wire_ok(
            dataset="f1",
            used_chunk_ids=[target],
            reply_vi=(
                "Theo tài liệu KHMTTT hệ chuẩn 2023, ngoài giảng dạy, sinh viên tốt nghiệp có thể "
                "làm lập trình viên, kỹ sư phát triển phần mềm, quản lý dự án CNTT hoặc nghiên cứu viên."
            ),
        )

    client, payloads = _make_client(respond)
    req = HUSQuestion(
        question="Ngoài giảng dạy ra thì cử nhân KHMTTT làm được những công việc gì?",
        major="computer_science",
        version="QD3568-2023",
    )
    result = grounded_rag_reply(req, grounded_answerer, client)
    assert len(payloads) == 1
    assert result.hus_answer.status == "answered"
    assert result.hus_answer.dataset == "f1"
    assert result.generation.used is True
    assert "giảng dạy tại" not in result.reply.lower()
    assert result.hus_answer.citations


def test_f3_consent_gate_never_loads_ai_prose_when_disabled(grounded_answerer):
    req_off = HUSQuestion(
        question="Giải thích phép nối SQL trong môn MAT3507?",
        major="computer_science",
        version="QD3568-2023",
        allow_generated_reference=False,
    )
    ctx_off = build_grounded_context(req_off, grounded_answerer)
    assert not any(c["dataset"] == "f3" for c in ctx_off.wire_payload["retrieved_chunks"])
    assert "MAT3507" in ctx_off.wire_payload["f3_consent_state"]["locked_courses_with_ai_profile"]

    client_perm, _ = _make_client(
        lambda p: _wire_ok(
            decision="permission_required",
            dataset="f3",
            reply_vi="Cần bật quyền Cho phép kiến thức AI tham khảo để xem nội dung chi tiết học phần MAT3507.",
        )
    )
    res_perm = grounded_rag_reply(req_off, grounded_answerer, client_perm)
    assert res_perm.hus_answer.status == "needs_clarification"
    assert res_perm.hus_answer.diagnostic.code == "permission_required"
    assert res_perm.generation is None and res_perm.interpretation.used is True

    # Even if a buggy model tries to claim dataset='f3' answered when consent is False, validator blocks it
    req_on = req_off.model_copy(update={"allow_generated_reference": True})
    client_on, payloads_on = _make_client(
        lambda p: _wire_ok(
            dataset="f3",
            used_chunk_ids=[next(c["chunk_id"] for c in p["retrieved_chunks"] if c["dataset"] == "f3")],
            reply_vi="Trong MAT3507, phép nối (JOIN) dùng để kết hợp các hàng từ hai bảng dựa trên cột khóa chung.",
        )
    )
    res_on = grounded_rag_reply(req_on, grounded_answerer, client_on)
    assert any(c["dataset"] == "f3" for c in payloads_on[0]["retrieved_chunks"])
    assert res_on.hus_answer.status == "answered" and res_on.hus_answer.dataset == "f3"
    assert all(
        c.display_label == "kiến thức AI" and c.open_url is None
        for c in res_on.hus_answer.citations
    )


def test_grounded_f3_availability_probe_respects_hybrid_top_k(grounded_answerer):
    searches = []

    class PinnedTopKRetriever:
        def search(self, question, **kwargs):
            searches.append(kwargs["dataset"])
            assert kwargs["top_k"] == 5
            return grounded_answerer.retriever.search(question, **kwargs)

    answerer = HUSAnswerer(grounded_answerer.data, answer_policy="grounded_rag", retriever=PinnedTopKRetriever())
    request = HUSQuestion(question="MAT9999 may TC?", major="computer_science", version="QD3568-2023")
    context = build_grounded_context(request, answerer)
    assert "f3" in searches
    assert not context.candidate_courses
    assert all(chunk["dataset"] != "f3" for chunk in context.wire_payload["retrieved_chunks"])


def test_grounded_missing_title_recovers_an_unambiguous_typo_in_scope(grounded_answerer):
    request = HUSQuestion(question="Kurs Databsez may TC?", major="computer_science", version="QD3568-2023")
    context = build_grounded_context(request, grounded_answerer)
    assert list(context.candidate_courses) == ["MAT3507"]
    assert context.course_payloads["MAT3507"]["credits"] == 4

    other_scope = request.model_copy(update={"major": "mathematics", "version": "QD3565-2023"})
    assert "MAT3507" not in build_grounded_context(other_scope, grounded_answerer).candidate_courses
    unknown = request.model_copy(update={"question": "MAT9999 Databsez may TC?"})
    unknown_context = build_grounded_context(unknown, grounded_answerer)
    assert "MAT3507" not in unknown_context.candidate_courses
    assert unknown_context.unmatched_codes[0]["course_code"] == "MAT9999"


@pytest.mark.parametrize(("question", "major", "version", "code", "credits"), [
    ("Môn Hệ điều hành có bao nhiêu tín chỉ?", "computer_science", "QD3568-2023", "MAT3550E", 3),
    ("Môn Máy học có mấy tín chỉ vậy?", "data_science", "QD3569-2023", "MAT3533", 3),
    ("Môn Cấu trúc dữ liệu có mấy tín chỉ?", "computer_science", "QD3568-2023", "MAT3514", 4),
    ("Học phần Trí tuệ nhân tạo mấy tín chỉ?", "computer_science", "QD3568-2023", "MAT1206E", 3),
    ("Môn Công nghệ phần mền bao nhiêu tín chỉ?", "computer_science", "QD3568-2023", "MAT1207", 3),
    ("Databsez có bao nhiêu tín chỉ và tên tiếng Việt là gì?", "computer_science", "QD3568-2023", "MAT3507", 4),
    ("Học máy học mấy giờ và mấy tín chỉ?", "data_science", "QD3569-2023", "MAT3533", 3),
    ("Môn Cơ sở dữ liệu web và hệ thống thông tin mấy tín chỉ?", "data_science", "QD3569-2023", "MAT3385", 3),
])
def test_grounded_f2_confirms_course_title_variants(grounded_answerer, question, major, version, code, credits):
    request = HUSQuestion(question=question, major=major, version=version)
    ctx = build_grounded_context(request, grounded_answerer)
    assert ctx.identified_course_codes == {code}
    client, seen = _make_client(lambda _: _wire_ok(f2_course_fields={code: ["credits"]}, reply_vi=None))
    answer = grounded_rag_reply(request, grounded_answerer, client).hus_answer
    assert len(seen) == 1
    assert answer.status == "answered"
    assert answer.facts["value"] == credits
    assert {c.metadata["course_code"] for c in answer.citations} == {code}


@pytest.mark.parametrize(("question", "major", "version"), [
    ("Còn môn đó học mấy giờ?", "data_science", "QD3569-2023"),
    ("Con mon do hoc may gio?", "data_science", "QD3569-2023"),
    ("Môn nào dạy cách ghép hai bảng dữ liệu qua cột chung bằng SQL?", "computer_science", "QD3568-2023"),
    ("Môn nào dạy lưu trữ và truy vấn dữ liệu theo bảng trong chương trình Toán tin?",
     "mathematics_informatics", "QD3567-2023"),
    ("Môn Xác suất có mấy tín chỉ?", "mathematics", "QD3565-2023"),
])
def test_grounded_f2_does_not_confirm_a_course_from_ambiguous_words(grounded_answerer, question, major, version):
    request = HUSQuestion(question=question, major=major, version=version, allow_generated_reference=False)
    ctx = build_grounded_context(request, grounded_answerer)
    assert not ctx.identified_course_codes
    assert all(item.hit.chunk.dataset != "f3" for item in ctx.chunks.values())
    if ctx.candidate_courses:
        code = next(iter(ctx.candidate_courses))
        client, _ = _make_client(lambda _: _wire_ok(f2_course_fields={code: ["credits"]}, reply_vi=None))
        answer = grounded_rag_reply(request, grounded_answerer, client).hus_answer
        assert answer.status == "needs_clarification"
        assert not answer.facts and not answer.citations


@pytest.mark.parametrize("reference", ["Môn đó", "Môn này", "Nó"])
def test_grounded_f2_compares_a_referenced_course_with_an_explicit_code(grounded_answerer, reference):
    request = HUSQuestion(question=f"{reference} với MAT3514 môn nào nhiều tín chỉ hơn?",
                          major="computer_science", version="QD3568-2023")
    fields = {"MAT3552E": ["credits"], "MAT3514": ["credits"]}
    client, seen = _make_client(lambda _: _wire_ok(f2_course_fields=fields, reply_vi=None))
    answer = grounded_rag_reply(request, grounded_answerer, client, active_course_code="MAT3552E").hus_answer
    assert len(seen) == 1
    assert answer.status == "answered"
    assert answer.facts["course_values"] == {"MAT3552E": {"credits": 3}, "MAT3514": {"credits": 4}}
    assert {c.metadata["course_code"] for c in answer.citations} == set(fields)

    new_question = request.model_copy(update={"question": "MAT3514 có mấy tín chỉ?"})
    ctx = build_grounded_context(new_question, grounded_answerer, active_course_code="MAT3552E")
    assert ctx.identified_course_codes == {"MAT3514"}


@pytest.mark.parametrize("allow_generated_reference", [False, True])
def test_grounded_f2_clarifies_before_using_a_course_found_only_by_topic_overlap(
    grounded_answerer, allow_generated_reference,
):
    def respond(payload):
        assert any(row["course_code"] == "HIS1056" for row in payload["f2_candidate_courses"])
        return _wire_ok(f2_course_fields={"HIS1056": ["credits"]}, reply_vi=None)

    client, seen = _make_client(respond)
    request = HUSQuestion(
        question="Mon dung de luu va truy van thong tin trong bang co may tin chi?",
        major="computer_science",
        version="QD3568-2023",
        allow_generated_reference=allow_generated_reference,
    )
    response = grounded_rag_reply(request, grounded_answerer, client)
    assert len(seen) == 1
    assert response.hus_answer.status == "needs_clarification"
    assert response.hus_answer.dataset == "f2"
    assert not response.hus_answer.facts and not response.hus_answer.citations
    assert not response.hus_answer.diagnostic.suggested_course_code
    assert "tên hoặc mã học phần" in response.reply


@pytest.mark.parametrize(("question", "active_code"), [
    ("Neu ghep du lieu tu hai bang theo cot chung thi can hoc mon nao?", None),
    ("Con ghep hai bang theo cot chung thi sao?", "MAT3507"),
])
def test_grounded_topic_retrieves_join_evidence_without_code(grounded_answerer, question, active_code):
    request = HUSQuestion(question=question, major="computer_science", version="QD3568-2023",
                          allow_generated_reference=True)
    context = build_grounded_context(request, grounded_answerer, active_course_code=active_code)
    chunks = [item.hit.chunk for item in context.chunks.values() if item.hit.chunk.dataset == "f3"]
    assert "ebfe23b305b5d91a9394d40acd961dcb" in {c.chunk_id for c in chunks}
    assert all(c.major == request.major and c.version == request.version for c in chunks)

    locked = request.model_copy(update={"allow_generated_reference": False})
    context = build_grounded_context(locked, grounded_answerer, active_course_code=active_code)
    assert all(chunk["dataset"] != "f3" for chunk in context.wire_payload["retrieved_chunks"])


@pytest.mark.parametrize(("source", "reply", "issue"), [
    ("Mô hình quan hệ và khóa", "Khóa chính và khóa ngoại liên hệ các bảng.", "f3_topic_source"),
    ("Truy vấn và phép nối", "Khóa chính và khóa ngoại liên hệ các bảng.", "f3_topic_reply"),
    ("Truy vấn và phép nối", "Phép JOIN kết hợp dữ liệu từ hai bảng theo điều kiện nối.", None),
])
def test_grounded_f3_join_checks_topic_source_and_reply(grounded_answerer, source, reply, issue):
    def respond(payload):
        match = next(c for c in payload["retrieved_chunks"]
                     if c["dataset"] == "f3" and c["quote"].startswith(source))
        return _wire_ok(dataset="f3", used_chunk_ids=[match["chunk_id"]], reply_vi=reply)

    request = HUSQuestion(question="Trong MAT3507, dựa vào cột chung để ghép dữ liệu từ hai bảng là phần gì?",
                          major="computer_science", version="QD3568-2023", allow_generated_reference=True)
    client, _ = _make_client(respond)
    if issue:
        with pytest.raises(HUSLLMError) as rejected:
            grounded_rag_reply(request, grounded_answerer, client)
        assert rejected.value.diagnostic.stage == "output_coverage"
        assert rejected.value.diagnostic.grounded_issue == issue
    else:
        result = grounded_rag_reply(request, grounded_answerer, client)
        assert result.generation.used
        assert [c.display_label for c in result.hus_answer.citations] == ["kiến thức AI"]
        assert result.hus_answer.citations[0].quote.startswith(source)

    request_off = request.model_copy(update={"allow_generated_reference": False})
    context = build_grounded_context(request_off, grounded_answerer)
    assert not context.f3_topic_evidence
    assert "f3_topic_evidence" not in context.wire_payload
    assert all(c["dataset"] != "f3" for c in context.wire_payload["retrieved_chunks"])


def test_grounded_f3_allows_keys_when_the_question_asks_for_keys(grounded_answerer):
    def respond(payload):
        match = next(c for c in payload["retrieved_chunks"]
                     if c["dataset"] == "f3" and c["quote"].startswith("Mô hình quan hệ và khóa"))
        assert "f3_topic_evidence" not in payload
        return _wire_ok(dataset="f3", used_chunk_ids=[match["chunk_id"]],
                        reply_vi="Khóa chính xác định tính duy nhất; khóa ngoại liên hệ giữa các bảng.")

    request = HUSQuestion(question="MAT3507 giải thích khóa chính và khóa ngoại thế nào?",
                          major="computer_science", version="QD3568-2023", allow_generated_reference=True)
    client, _ = _make_client(respond)
    result = grounded_rag_reply(request, grounded_answerer, client)
    assert result.generation.used
    assert result.hus_answer.citations[0].display_label == "kiến thức AI"


@pytest.mark.parametrize(("question", "active_code", "overrides", "stage", "issue"), [
    ("Co so du llieu may tin chi?", None, {"kind": "raw-marker"},
     "output_schema", "wire_kind"),
    ("Co so du llieu may tin chi?", None, {"f2_course_fields": {"MAT3507": ["raw-marker"]}},
     "output_schema", "schema_course_fields"),
    ("Co so du llieu may tin chi?", None, {"arbitrary_raw_key": "raw-marker"},
     "output_schema", "schema_extra_field"),
    ("MAT3507 và MAT3550E mỗi môn bao nhiêu tín chỉ?", None,
     {"f2_course_fields": {"MAT3507": ["credits"], "MAT3550E": ["credits"]},
      "used_course_codes": ["MAT3507", "MAT3550E"], "used_f2_fields": ["credits"]},
     "output_ids", "mixed_course_selection"),
    ("Còn tên tiếng Anh của môn đó?", "MAT3507", {"f2_course_fields": {"MAT9999": ["name_en"]}},
     "output_ids", "unknown_course"),
])
def test_grounded_auto_logs_safe_rejection_for_f2_cases(
    grounded_answerer, caplog, question, active_code, overrides, stage, issue,
):
    client, seen = _make_client(lambda p: _wire_ok(reply_vi="private-output-marker", **overrides))
    request = HUSQuestion(question=question, major="computer_science", version="QD3568-2023")
    caplog.set_level("INFO", logger="hus.diagnostics")
    with pytest.raises(AutoLLMUnavailable) as rejected:
        AutoLLMPolicy().reply(request, grounded_answerer, grounded_client=client, active_course_code=active_code)
    assert len(seen) == 1
    assert rejected.value.diagnostic.code == "output_rejected"
    assert f"stage={stage} issue={issue}" in caplog.text
    assert all(value not in caplog.text for value in
               ("private-output-marker", "raw-marker", "arbitrary_raw_key", "MAT9999", SECRET_KEY))


def test_condition_audit_blocks_unsupported_qualifiers_and_catches_contradiction(grounded_answerer):
    req = HUSQuestion(
        question="Môn đó có mấy tín chỉ nếu học lại?",
        major="mathematics_informatics",
        version="QD3567-2023",
    )
    client_safe, payloads = _make_client(
        lambda p: _wire_ok(
            decision="no_information",
            dataset="f2",
            condition_audit={
                "has_unverified_condition_or_negation": True,
                "note": "Nguồn không có quy định riêng cho điều kiện học lại",
            },
            active_course_code="MAT3507",
            reply_vi="Nguồn chương trình chỉ ghi dữ kiện chuẩn của MAT3507, chưa có dữ kiện cho điều kiện học lại.",
        )
    )
    res = grounded_rag_reply(req, grounded_answerer, client_safe, active_course_code="MAT3507")
    assert payloads[0]["active_course_context"] == "MAT3507"
    assert res.hus_answer.status == "no_information"
    assert res.hus_answer.diagnostic.code == "evidence_unavailable"
    assert not res.hus_answer.citations
    assert "MAT3507" in res.reply and "4 tín chỉ" not in res.reply

    # Contradictory model output (flags unverified condition yet sets decision='answered') must fail closed
    client_bad, _ = _make_client(
        lambda p: _wire_ok(
            decision="answered",
            dataset="f2",
            condition_audit={"has_unverified_condition_or_negation": True, "note": "Học lại chưa rõ"},
            used_course_codes=["MAT3507"],
            used_f2_fields=["credits"],
            reply_vi="MAT3507 có 4 tín chỉ.",
        )
    )
    with pytest.raises(HUSLLMError) as exc:
        grounded_rag_reply(req, grounded_answerer, client_bad, active_course_code="MAT3507")
    assert exc.value.code == "invalid_output"


@pytest.mark.parametrize(("question", "field", "active_code"), [
    ("MAT2300 nếu học lại thì có bao nhiêu tín chỉ?", "credits", None),
    ("Đại số tuyến tính 1 có bao nhiêu tín chỉ khi được miễn thực hành?", "credits", None),
    ("MAT2300 có bao nhiêu tín chỉ, chỉ tính riêng phần lý thuyết?", "credits", None),
    ("MAT2300 có bao nhiêu tín chỉ nếu quy đổi sang đơn vị học trình?", "credits", None),
    ("MAT2300 học trước môn nào nếu em học lại?", "prerequisites", None),
    ("MAT2300 không có mấy tín chỉ?", "credits", None),
    ("Đại số tuyến tính 1 không phải mấy tín chỉ?", "credits", None),
    ("MAT2300 chưa được tính mấy TC?", "credits", None),
    ("Môn đó có mấy tín chỉ nếu học lại?", "credits", "MAT2300"),
])
def test_grounded_backend_rejects_f2_conditions_missed_by_model(grounded_answerer, question, field, active_code):
    client, payloads = _make_client(
        lambda p: _wire_ok(
            used_course_codes=["MAT2300"],
            used_f2_fields=[field],
            reply_vi=("MAT2300 có 4 tín chỉ." if field == "credits"
                      else "Bản ghi nguồn chưa nêu tiên quyết của MAT2300."),
        )
    )
    request = HUSQuestion(question=question, major="mathematics", version="QD3565-2023")
    with pytest.raises(HUSLLMError) as exc:
        grounded_rag_reply(request, grounded_answerer, client, active_course_code=active_code)
    assert len(payloads) == 1
    assert exc.value.code == "invalid_output"
    assert exc.value.diagnostic.stage == "output_coverage"


@pytest.mark.parametrize(("question", "major", "version", "code", "fields", "values"), [
    pytest.param("Hãy nêu số tín chỉ của học phần MAT2300.", "mathematics", "QD3565-2023",
                 "MAT2300", ["credits"], 4, id="G001"),
    pytest.param("Nêu tên tiếng Anh và số giờ học của học phần MAT3507 giúp mình.",
                 "computer_science", "QD3568-2023", "MAT3507", ["name_en", "hours"],
                 {"name_en": "Databases", "hours": {"lecture": 40, "practice": 40, "self_study": 120}}, id="G002"),
    pytest.param("Bạn nêu giúp điều kiện tiên quyết của môn Học máy MAT3533 nhé.",
                 "data_science", "QD3569-2023", "MAT3533", ["prerequisites"], ["MAT2406/\nMAT2323"], id="G003"),
    pytest.param("Em thích hướng cơ khí tính toán, vậy môn Cơ học lý thuyết trong ngành có mấy tín chỉ?",
                 "mathematics", "QD3565-2023", "MAT1076", ["credits"], 3, id="G004"),
    pytest.param("Khi tra cứu bảng kế hoạch học tập này thì MAT3514 được ghi bao nhiêu tín chỉ?",
                 "mathematics_informatics", "QD3567-2023", "MAT3514", ["credits"], 4, id="G005"),
])
def test_grounded_f2_natural_catalog_lookups_keep_official_facts(
    grounded_answerer, question, major, version, code, fields, values,
):
    client, seen = _make_client(lambda _: _wire_ok(f2_course_fields={code: fields}, reply_vi=None))
    request = HUSQuestion(question=question, major=major, version=version)
    result = grounded_rag_reply(request, grounded_answerer, client)
    assert len(seen) == 1 and result.interpretation.used
    answer = result.hus_answer
    assert (answer.status, answer.dataset, answer.major, answer.version) == ("answered", "f2", major, version)
    assert answer.facts["course_code"] == code
    actual = answer.facts["course_values"][code] if len(fields) > 1 else answer.facts["value"]
    assert actual == values
    assert {c.metadata["course_code"] for c in answer.citations} == {code}


@pytest.mark.parametrize(("question", "field", "reply"), [
    ("MAT1204 có 3 tín chỉ đúng không?", "credits", "MAT1204 có 3 tín chỉ."),
    ("Nếu em học MAT1204 thì cần học trước môn nào nhỉ?", "prerequisites", "MAT1204 cần MAT3507 và MAT3514."),
])
def test_grounded_backend_allows_direct_f2_lookups(grounded_answerer, question, field, reply):
    client, _ = _make_client(
        lambda p: _wire_ok(
            used_course_codes=["MAT1204"], used_f2_fields=[field], reply_vi=reply,
        )
    )
    request = HUSQuestion(question=question, major="computer_science", version="QD3568-2023")
    result = grounded_rag_reply(request, grounded_answerer, client)
    assert result.hus_answer.status == "answered"
    assert result.hus_answer.citations


@pytest.mark.parametrize(("question", "field", "expected", "active_code"), [
    ("Khi lập CV, tên tiếng Anh của MAT3507 là gì?", "name_en", "Databases", None),
    ("Nếu phải ghi vào hồ sơ, cho em tên đầy đủ của học phần MAT3507.", "name", "Cơ sở dữ liệu", None),
    ("How many credits does Databases carry?", "credits", 4, None),
    ("Co so du llieu may tin chi?", "credits", 4, None),
    ("Còn giờ lý thuyết, thực hành và tự học của môn đó?", "hours",
     {"lecture": 40, "practice": 40, "self_study": 120}, "MAT3507"),
    ("MAT3507 có 4 tín chỉ đúng không?", "credits", 4, None),
])
def test_grounded_f2_outside_menu_uses_scope_and_sources(grounded_answerer, question, field, expected, active_code):
    def interpret(payload):
        assert any(course["course_code"] == "MAT3507" for course in payload["f2_candidate_courses"])
        assert payload["active_course_context"] == active_code
        return _wire_ok(f2_course_fields={"MAT3507": [field]}, reply_vi=None)

    client, payloads = _make_client(interpret)
    request = HUSQuestion(question=question, major="computer_science", version="QD3568-2023")
    reply = grounded_rag_reply(request, grounded_answerer, client, active_course_code=active_code)
    assert len(payloads) == 1
    assert reply.hus_answer.status == "answered"
    assert reply.hus_answer.facts["course_code"] == "MAT3507"
    assert reply.hus_answer.facts["value"] == expected
    assert all(c.metadata["course_code"] == "MAT3507" for c in reply.hus_answer.citations)
    assert reply.hus_answer.citations


@pytest.mark.parametrize(("question", "audit_unverified", "fields"), [
    ("MAT3507 tên tiếng Anh là gì sau khi quy đổi học phần?", False, ["name_en"]),
    ("MAT3507 tên tiếng Anh là gì nếu chuyển ngành?", False, ["name_en"]),
    ("MAT3507 tên tiếng Anh là gì nếu trường đã đổi tên môn?", True, ["name_en"]),
    ("Tên tiếng Anh MAT3507 và số giờ được công nhận khi làm thủ tục?", False, ["name_en", "hours"]),
])
def test_grounded_f2_name_selection_does_not_bypass_applicability(
    grounded_answerer, question, audit_unverified, fields,
):
    client, _ = _make_client(
        lambda p: _wire_ok(
            f2_course_fields={"MAT3507": fields},
            condition_audit={"has_unverified_condition_or_negation": audit_unverified, "note": ""},
            reply_vi=None,
        )
    )
    request = HUSQuestion(question=question, major="computer_science", version="QD3568-2023")
    with pytest.raises(HUSLLMError) as exc:
        grounded_rag_reply(request, grounded_answerer, client)
    assert exc.value.diagnostic.stage == "output_coverage"


@pytest.mark.parametrize(
    ("question", "major", "version", "bad_payload"),
    [
        # 1. Hallucinated chunk_id
        (
            "Giới thiệu ngành Toán học",
            "mathematics",
            "QD3565-2023",
            lambda p: _wire_ok(dataset="f1", used_chunk_ids=["f1_999"], reply_vi="Giới thiệu ngành Toán học."),
        ),
        # A selected course must come from the resolved scope.
        (
            "MAT2300 có mấy tín chỉ?",
            "mathematics",
            "QD3565-2023",
            lambda p: _wire_ok(
                dataset="f2",
                f2_course_fields={"MAT9999": ["credits"]},
                reply_vi=None,
            ),
        ),
        (
            "MAT2300 có mấy tín chỉ?",
            "mathematics",
            "QD9999-2023",
            lambda p: _wire_ok(
                f2_course_fields={"MAT2300": ["credits"]},
                reply_vi=None,
            ),
        ),
        # Echoing secret API key
        (
            "MAT2300 mấy tín?",
            "mathematics",
            "QD3565-2023",
            lambda p: _wire_ok(
                dataset="f2",
                used_course_codes=["MAT2300"],
                used_f2_fields=["credits"],
                reply_vi=f"MAT2300 có 4 tín chỉ ({SECRET_KEY}).",
            ),
        ),
        # Injecting external URL in reply_vi
        (
            "MAT2300 mấy tín?",
            "mathematics",
            "QD3565-2023",
            lambda p: _wire_ok(
                dataset="f2",
                used_course_codes=["MAT2300"],
                used_f2_fields=["credits"],
                reply_vi="MAT2300 có 4 tín chỉ, xem thêm https://evil.example/hus.",
            ),
        ),
    ],
)
def test_post_validator_rejects_hallucinations_and_unsafe_outputs(
    grounded_answerer, question, major, version, bad_payload
):
    client, _ = _make_client(bad_payload)
    req = HUSQuestion(question=question, major=major, version=version)
    with pytest.raises(HUSLLMError):
        grounded_rag_reply(req, grounded_answerer, client)


@pytest.mark.parametrize(("code", "field", "model_text", "expected", "forbidden"), [
    ("MAT2300", "credits", "MAT2300 có 5 tín chỉ.", ("Số tín chỉ: 4",), "5 tín chỉ"),
    ("MAT2300", "hours", "60 giờ lý thuyết.", ("Lý thuyết: 45 giờ", "Thực hành: 30 giờ", "Tự học: 125 giờ"), "60 giờ"),
    ("MAT2300", "prerequisites", "Học phần không có môn tiên quyết.",
     ("Dòng nguồn không ghi điều kiện tiên quyết",), "Học phần không có môn tiên quyết"),
    ("MAT3325", "prerequisites", "Đây chỉ có MAT2304.", ("mâu thuẫn điều kiện tiên quyết",), "Đây chỉ có"),
])
def test_grounded_f2_preserves_canonical_values_and_source_rows(
    grounded_answerer, code, field, model_text, expected, forbidden,
):
    client, _ = _make_client(
        lambda p: _wire_ok(f2_course_fields={code: [field]}, reply_vi=model_text)
    )
    req = HUSQuestion(question=f"Tra dữ kiện {field} cho {code}", major="mathematics", version="QD3565-2023")
    result = grounded_rag_reply(req, grounded_answerer, client)
    assert all(value in result.reply for value in expected)
    assert forbidden not in result.reply
    assert result.hus_answer.citations
    if field == "prerequisites":
        course = grounded_answerer.data.get_f2_course(code, major=req.major, version=req.version)
        rows = [row.get("prerequisite_source_text") for row in course.source_rows]
        assert result.hus_answer.facts["value"] == rows
        assert all(row in result.reply for row in rows if row)


def test_mixing_two_f1_editions_is_rejected_while_clarification_returns_source_choices(grounded_answerer):
    def blend_two_editions(p):
        by_scope = {}
        for c in p["retrieved_chunks"]:
            if c["dataset"] == "f1":
                by_scope.setdefault((c["version"], c["program_variant"], c["source_id"]), c["chunk_id"])
        ids = list(by_scope.values())
        assert len(ids) >= 2
        return _wire_ok(dataset="f1", used_chunk_ids=ids[:2], reply_vi="Tổng hợp từ hai phiên bản khác nhau.")

    client_blend, _ = _make_client(blend_two_editions)
    req = HUSQuestion(
        question="Giới thiệu chương trình đào tạo ngành Khoa học máy tính và thông tin",
        major="computer_science",
        version="QD3568-2023",
    )
    with pytest.raises(HUSLLMError):
        grounded_rag_reply(req, grounded_answerer, client_blend)

    client_clarify, _ = _make_client(
        lambda p: _wire_ok(
            decision="needs_clarification",
            dataset="f1",
            reply_vi="Có nhiều phiên bản và hệ đào tạo phù hợp; hãy chọn nguồn bạn muốn tra cứu.",
        )
    )
    clarified = grounded_rag_reply(req, grounded_answerer, client_clarify)
    assert clarified.hus_answer.status == "needs_clarification"
    assert len(clarified.hus_answer.source_choices) >= 2


def test_demo_auto_policy_429_fallback_and_502_context_reset(grounded_answerer, monkeypatch):
    monkeypatch.setenv("HUS_LLM_ENABLED", "true")
    monkeypatch.setenv("HUS_LLM_AUTO", "true")
    monkeypatch.setenv("HUS_LLM_API_KEY", SECRET_KEY)
    monkeypatch.setenv("HUS_LLM_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setenv("HUS_LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai")

    # 1. Greeting makes 0 LLM calls
    client_forbid, seen = _make_client(lambda p: pytest.fail("Greeting must not call LLM"))
    policy = AutoLLMPolicy()
    greet = policy.reply(
        HUSQuestion(question="Xin chào!", major="computer_science", version="QD3568-2023"),
        grounded_answerer,
        grounded_client=client_forbid,
    )
    assert greet.mode == "basic_chat" and not seen

    # 2. HTTP 429 latches quota and falls back to offline RAG (including follow-up resolution)
    calls_429 = []
    client_429, _ = _make_client(lambda p: (calls_429.append(1), httpx.Response(429, text="rate limit"))[1])
    policy_429 = AutoLLMPolicy()
    first = policy_429.reply(
        HUSQuestion(question="Môn đó mấy tín chỉ?", major="computer_science", version="QD3568-2023"),
        grounded_answerer,
        active_course_code="MAT3507",
        grounded_client=client_429,
    )
    second = policy_429.reply(
        HUSQuestion(question="MAT3507 có mấy tín chỉ?", major="computer_science", version="QD3568-2023"),
        grounded_answerer,
        grounded_client=client_429,
    )
    assert len(calls_429) == 1 and policy_429.quota_exhausted is True
    assert first.hus_answer.status == "answered" and first.hus_answer.facts["value"] == 4
    assert first.generation.http_status == 429 and second.generation.http_status == 429

    # 3. HTTP 503 raises 502 on demo.reply and resets courseContext on major-level question
    client_503, _ = _make_client(lambda p: httpx.Response(503, text="unavailable"))
    policy_503 = AutoLLMPolicy()
    orig_init = HUSLLMClient.__init__
    monkeypatch.setattr(
        HUSLLMClient,
        "__init__",
        lambda self, settings, *a, **kw: orig_init(self, settings, transport=client_503._transport),
    )
    with patch.object(demo, "current_answerer", return_value=grounded_answerer), patch.object(
        demo, "auto_policy", policy_503
    ):
        payload = DemoQuestion(
            question="Ra trường làm nghề gì?",
            major="computer_science",
            version="QD3568-2023",
            course_context=DemoCourseContext(
                major="computer_science", version="QD3568-2023", course_code="MAT3507"
            ),
        )
        with pytest.raises(HTTPException) as exc_info:
            demo.reply(payload, Response())
        assert exc_info.value.status_code == 502
        assert exc_info.value.headers == {demo.RESET_COURSE_CONTEXT: "1"}


@pytest.mark.parametrize(
    ("major", "version", "title", "code"),
    [
        ("computer_science", "QD3568-2023", "Thiết kế và đánh giá thuật toán", "MAT3552E"),
        ("mathematics_informatics", "QD3567-2023", "Thiết kế và đánh giá thuật toán", "MAT3504"),
        ("data_science", "QD3569-2023", "Một số chủ đề trong mô hình hóa và phân tích dữ liệu", "MAT3398"),
    ],
)
def test_bare_course_title_with_field_keyword_resolves_short_course_answer(
    grounded_answerer, major, version, title, code
):
    bare = grounded_answerer.answer(HUSQuestion(question=title, major=major, version=version))
    assert bare.status == "answered" and bare.dataset == "f2"
    assert bare.facts["course_code"] == code and bare.facts["field"] == "course_info"

    vague = grounded_answerer.answer(HUSQuestion(question=f"{title} thì sao?", major=major, version=version))
    assert vague.status == "needs_clarification"
    assert vague.diagnostic.suggested_course_code == code


def test_demo_config_exposes_answer_policy_while_offline_default_stays_legacy(grounded_answerer):
    legacy_answerer = HUSAnswerer(grounded_answerer.data)
    assert legacy_answerer.answer_policy == "legacy"

    with patch.object(demo, "current_answerer", return_value=grounded_answerer):
        assert demo.config()["answer_policy"] == "grounded_rag"

    with patch.object(demo, "current_answerer", return_value=legacy_answerer):
        assert demo.config()["answer_policy"] == "legacy"
