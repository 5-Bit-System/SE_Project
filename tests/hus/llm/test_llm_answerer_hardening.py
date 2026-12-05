"""Hardening tests for legacy HUS_RAG_LLM path in app.hus.llm_answerer."""

from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from app.hus import llm_answerer
from app.schemas.hus import HUSCitation, HUSQuestion

SECRET_KEY = "AIzaSyTestSecretKey1234567890"


class _DummyResponse:
    def __init__(self, status_code: int = 200, payload: dict[str, Any] | None = None, url: str = "https://example.test") -> None:
        self.status_code = status_code
        self._payload = payload or {}
        self._url = url

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            req = httpx.Request(
                "POST",
                self._url,
                headers={"x-goog-api-key": SECRET_KEY, "Authorization": f"Bearer {SECRET_KEY}"},
            )
            resp = httpx.Response(self.status_code, request=req)
            raise httpx.HTTPStatusError(
                f"HTTP {self.status_code} for {self._url} with key {SECRET_KEY}",
                request=req,
                response=resp,
            )

    def json(self) -> dict[str, Any]:
        return self._payload


def test_call_gemini_llm_proxy_client_kwargs_and_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_kwargs: list[dict[str, Any]] = []

    class _FakeClient:
        def __init__(self, **kwargs: Any) -> None:
            captured_kwargs.append(kwargs)

        def __enter__(self) -> _FakeClient:
            return self

        def __exit__(self, *args: Any) -> None:
            return None

        def post(self, url: str, *, headers: dict[str, str], json: dict[str, Any]) -> _DummyResponse:
            return _DummyResponse(
                200,
                {"choices": [{"message": {"content": "Xin chào từ proxy"}}]},
                url=url,
            )

    monkeypatch.setattr(llm_answerer.httpx, "Client", _FakeClient)
    ticks = iter([100.0, 100.0])
    monkeypatch.setattr(llm_answerer.time, "monotonic", lambda: next(ticks))

    result = llm_answerer.call_gemini_llm(
        "Hello",
        api_key=SECRET_KEY,
        base_url="https://proxy.example.com/v1",
        model="gemini-3.5-flash-lite",
        total_timeout=12.0,
    )

    assert result == "Xin chào từ proxy"
    assert len(captured_kwargs) == 1
    assert captured_kwargs[0]["follow_redirects"] is False
    assert captured_kwargs[0]["trust_env"] is False
    assert captured_kwargs[0]["timeout"] == pytest.approx(12.0)


def test_call_gemini_llm_direct_client_kwargs_and_timeout_clamping(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_kwargs: list[dict[str, Any]] = []

    class _FakeClient:
        def __init__(self, **kwargs: Any) -> None:
            captured_kwargs.append(kwargs)

        def __enter__(self) -> _FakeClient:
            return self

        def __exit__(self, *args: Any) -> None:
            return None

        def post(self, url: str, *, headers: dict[str, str], json: dict[str, Any]) -> _DummyResponse:
            if len(captured_kwargs) == 1:
                return _DummyResponse(503, {}, url=url)
            return _DummyResponse(
                200,
                {"candidates": [{"content": {"parts": [{"text": "Trả lời từ model dự phòng"}]}}]},
                url=url,
            )

    monkeypatch.setattr(llm_answerer.httpx, "Client", _FakeClient)
    # start=100.0 (deadline=120.0), attempt 1 at 100.0 (rem=20 -> clamped 15.0),
    # attempt 2 at 112.0 (rem=8.0 -> clamped 8.0)
    ticks = iter([100.0, 100.0, 112.0])
    monkeypatch.setattr(llm_answerer.time, "monotonic", lambda: next(ticks))

    result = llm_answerer.call_gemini_llm(
        "Test prompt",
        api_key=SECRET_KEY,
        model="gemini-3.5-flash-lite",
        total_timeout=20.0,
    )

    assert result == "Trả lời từ model dự phòng"
    assert len(captured_kwargs) == 2
    for kwargs in captured_kwargs:
        assert kwargs["follow_redirects"] is False
        assert kwargs["trust_env"] is False
    assert captured_kwargs[0]["timeout"] == pytest.approx(15.0)
    assert captured_kwargs[1]["timeout"] == pytest.approx(8.0)


def test_call_gemini_llm_total_timeout_cutoff_stops_fallback_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    attempted_urls: list[str] = []

    class _FakeClient:
        def __init__(self, **kwargs: Any) -> None:
            self.kwargs = kwargs

        def __enter__(self) -> _FakeClient:
            return self

        def __exit__(self, *args: Any) -> None:
            return None

        def post(self, url: str, *, headers: dict[str, str], json: dict[str, Any]) -> _DummyResponse:
            attempted_urls.append(url)
            return _DummyResponse(503, {}, url=url)

    monkeypatch.setattr(llm_answerer.httpx, "Client", _FakeClient)
    # start=50.0 (deadline=60.0); attempt 1 at 50.0 (rem=10.0);
    # before attempt 2 monotonic=59.5 -> remaining=0.5 (<= 0.5) -> must break immediately
    ticks = iter([50.0, 50.0, 59.5])
    monkeypatch.setattr(llm_answerer.time, "monotonic", lambda: next(ticks))

    with pytest.raises(RuntimeError):
        llm_answerer.call_gemini_llm(
            "Test prompt",
            api_key=SECRET_KEY,
            model="gemini-3.5-flash-lite",
            total_timeout=10.0,
        )

    assert len(attempted_urls) == 1


def test_call_gemini_llm_proxy_budget_exhausted_raises_without_http_call(monkeypatch: pytest.MonkeyPatch) -> None:
    called = False

    class _FailIfCalledClient:
        def __init__(self, **kwargs: Any) -> None:
            nonlocal called
            called = True

    monkeypatch.setattr(llm_answerer.httpx, "Client", _FailIfCalledClient)
    ticks = iter([10.0, 10.0])
    monkeypatch.setattr(llm_answerer.time, "monotonic", lambda: next(ticks))

    with pytest.raises(RuntimeError) as exc_info:
        llm_answerer.call_gemini_llm(
            "Test",
            api_key=SECRET_KEY,
            base_url="https://proxy.example.com/v1",
            total_timeout=0.5,
        )

    assert called is False
    assert exc_info.value.__cause__ is None


@pytest.mark.parametrize("base_url", ["", "https://proxy.example.com/v1"])
def test_call_gemini_llm_sanitizes_httpx_errors_without_leaking_headers_or_key(
    monkeypatch: pytest.MonkeyPatch,
    base_url: str,
) -> None:
    class _FailingClient:
        def __init__(self, **kwargs: Any) -> None:
            pass

        def __enter__(self) -> _FailingClient:
            return self

        def __exit__(self, *args: Any) -> None:
            return None

        def post(self, url: str, *, headers: dict[str, str], json: dict[str, Any]) -> _DummyResponse:
            return _DummyResponse(401, {}, url=url)

    monkeypatch.setattr(llm_answerer.httpx, "Client", _FailingClient)

    with pytest.raises(RuntimeError) as exc_info:
        llm_answerer.call_gemini_llm(
            "Test prompt",
            api_key=SECRET_KEY,
            base_url=base_url,
            model="gemini-3.5-flash-lite",
            total_timeout=30.0,
        )

    err = exc_info.value
    assert type(err) is RuntimeError
    assert not isinstance(err, httpx.HTTPError)
    assert err.__cause__ is None
    assert err.__suppress_context__ is True
    assert not hasattr(err, "request")
    assert SECRET_KEY not in str(err)
    assert "[REDACTED_API_KEY]" in str(err)


def test_validate_legacy_reply_accepts_grounded_reply() -> None:
    context_text = (
        "- Mã học phần: MAT 1093\n"
        "- Điều kiện tiên quyết: int 1008\n"
        "Xem thêm tại https://hus.vnu.edu.vn/ctdt"
    )
    reply = (
        "Học phần MAT1093 có điều kiện tiên quyết là INT1008 [1]. "
        "Sinh viên cần đạt x < 5 hoặc xem chi tiết tại https://hus.vnu.edu.vn/ctdt. [2]"
    )

    assert llm_answerer._validate_legacy_reply(
        reply,
        context_text=context_text,
        valid_citation_ids={"1", "2"},
        api_key=SECRET_KEY,
    ) is True


def test_validate_legacy_reply_rejects_leaked_api_key(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING)
    reply = f"Thông tin khóa API là {SECRET_KEY} [1]."

    ok = llm_answerer._validate_legacy_reply(
        reply,
        context_text="Ngành Toán học",
        valid_citation_ids={"1"},
        api_key=SECRET_KEY,
    )

    assert ok is False
    assert SECRET_KEY not in caplog.text


def test_validate_legacy_reply_ignores_short_api_key() -> None:
    assert llm_answerer._validate_legacy_reply(
        "Nội dung có chứa short12 hợp lệ [1].",
        context_text="Nội dung ngắn",
        valid_citation_ids={"1"},
        api_key="short12",
    ) is True


@pytest.mark.parametrize(
    "bad_reply",
    [
        "Nội dung <script>alert(1)</script> [1]",
        "Nhấn <iframe src='https://evil.test'></iframe> [1]",
        "Ảnh <img src=x onerror=alert(1)> [1]",
        "Vector <svg onload=alert(1)> [1]",
        "Liên kết <a href='https://evil.test'>tại đây</a> [1]",
        "Chạy javascript:alert(1) để xem [1]",
        "Truy cập https://evil.example.com/phish để đăng ký [1]",
        "Truy cập http://untrusted.local/info để xem [1]",
        "Xem tại www.fake-hus.vn ngay [1]",
    ],
)
def test_validate_legacy_reply_rejects_unsafe_html_and_ungrounded_urls(bad_reply: str) -> None:
    ok = llm_answerer._validate_legacy_reply(
        bad_reply,
        context_text="Thông tin chính thức tại https://hus.vnu.edu.vn/ctdt",
        valid_citation_ids={"1"},
        api_key=SECRET_KEY,
    )
    assert ok is False


def test_validate_legacy_reply_citation_checks() -> None:
    context = "Môn học MAT1093 gồm 3 tín chỉ."

    # Invalid citation [3] when only 1, 2 are valid -> reject
    assert llm_answerer._validate_legacy_reply(
        "Môn MAT1093 có 3 tín chỉ [3].",
        context_text=context,
        valid_citation_ids={"1", "2"},
        api_key=SECRET_KEY,
    ) is False

    # Valid citation [2] -> accept
    assert llm_answerer._validate_legacy_reply(
        "Môn MAT1093 có 3 tín chỉ [2].",
        context_text=context,
        valid_citation_ids={"1", "2"},
        api_key=SECRET_KEY,
    ) is True

    # Empty valid_citation_ids -> do not reject on [N]
    assert llm_answerer._validate_legacy_reply(
        "Môn MAT1093 có 3 tín chỉ [9].",
        context_text=context,
        valid_citation_ids=set(),
        api_key=SECRET_KEY,
    ) is True


def test_validate_legacy_reply_course_code_checks() -> None:
    context = "Mã học phần: MAT 1093; học phần tiếp theo: int 2203e."

    # Grounded with normalized whitespace/casing -> accept
    assert llm_answerer._validate_legacy_reply(
        "Môn MAT1093 mở đường cho INT2203E [1].",
        context_text=context,
        valid_citation_ids={"1"},
        api_key=SECRET_KEY,
    ) is True

    # Ungrounded course code -> reject
    assert llm_answerer._validate_legacy_reply(
        "Ngoài MAT1093 bạn nên học MAT9999 [1].",
        context_text=context,
        valid_citation_ids={"1"},
        api_key=SECRET_KEY,
    ) is False

    # Prefix collision (MAT10930 not in context even though MAT1093 is) -> reject
    assert llm_answerer._validate_legacy_reply(
        "Môn MAT10930 có 4 tín chỉ [1].",
        context_text=context,
        valid_citation_ids={"1"},
        api_key=SECRET_KEY,
    ) is False


def _make_stub_answerer() -> Any:
    citation = HUSCitation(
        citation_id="1",
        dataset="f3",
        label="Đề cương MAT1093",
        source_id="f3:MAT1093",
        quote="Nội dung MAT1093",
        locator={"course_code": "MAT1093"},
        review_status="verified",
        content_origin="official_syllabus",
        metadata={"major": "computer_science"},
        evidence_kind="file",
        display_label="Đề cương MAT1093",
        availability="available",
    )
    chunk = SimpleNamespace(
        rank=1,
        dataset="f3",
        field="content",
        course_code="MAT1093",
        body="Môn MAT1093 giới thiệu kiến thức đại số tuyến tính.",
        citation=citation,
    )
    bundle = SimpleNamespace(
        intent_source="f3",
        version="2022",
        structured_data={
            "course": {
                "course_code": "MAT1093",
                "course_name": "Đại số tuyến tính",
                "credits": 3,
                "prerequisites_raw": [],
            }
        },
        top_k_chunks=[chunk],
    )
    data = SimpleNamespace(get_f2_course=lambda *a, **k: None, get_f2_program=lambda *a, **k: None)
    return SimpleNamespace(retrieve_context=lambda req, top_k=5: bundle, data=data)


def test_generate_grounded_answer_rejects_invalid_reply_and_falls_back_to_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = llm_answerer.HUSLLMSettings(
        gemini_api_key=SECRET_KEY,
        gemini_base_url="",
        gemini_model="gemini-3.5-flash-lite",
        recommendation_llm_enabled=True,
        hus_rag_llm_enabled=True,
        hus_rag_llm_model="gemini-3.5-flash-lite",
    )
    monkeypatch.setattr(llm_answerer, "get_settings", lambda: settings)
    request = HUSQuestion(question="Môn MAT1093 học gì?", major="computer_science", version="2022")
    stub_answerer = _make_stub_answerer()

    # Invalid reply (hallucinated course code MAT9999) -> None
    monkeypatch.setattr(
        llm_answerer,
        "call_gemini_llm",
        lambda *a, **k: "Môn MAT1093 liên quan tới MAT9999 [1].",
    )
    assert llm_answerer.generate_grounded_answer(request, stub_answerer) is None

    # Valid reply -> (reply_text, llm_citations)
    monkeypatch.setattr(
        llm_answerer,
        "call_gemini_llm",
        lambda *a, **k: "Môn MAT1093 giới thiệu kiến thức đại số tuyến tính [1].",
    )
    result = llm_answerer.generate_grounded_answer(request, stub_answerer)
    assert result is not None
    reply_text, citations = result
    assert "MAT1093" in reply_text
    assert [c.citation_id for c in citations] == ["1"]
