"""Direct Google AI Studio ChatModel, 1024d Embeddings, and Prompt templates."""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Collection
from itertools import cycle
from types import SimpleNamespace
from typing import Any

from google.genai.errors import APIError
from google.genai.types import HttpOptions
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable
from langchain_google_genai import ChatGoogleGenerativeAI, GoogleGenerativeAIEmbeddings

from app.services.api_key_manager import get_key_pool, key_status

LOGGER = logging.getLogger(__name__)
EMBEDDING_DIMENSIONS = 1024
MAX_KEYS_PER_MODEL = 3
# Free quotas also have a limit per day, per key and per model. Such a key is left alone for this model only,
# and tried again after an hour in case the quota was reset or raised.
SPENT_KEY_SECONDS = 3600.0
_spent_until: dict[tuple[str, str], tuple[float, APIError]] = {}
_DB_CRED_RE = re.compile(r"(://[^:\s/@]+):[^@\s/]+@")
_GOOGLE_KEY_RE = re.compile(r"\b(?:AIza|AQ\.)[\w.-]{10,}")

_LITE_FALLBACKS = (
    "gemini-flash-lite-latest",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-2.5-flash-lite",
)
_STANDARD_FALLBACKS = (
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "gemini-flash-lite-latest",
    "gemini-3.5-flash-lite",
)


class LLMUnavailableError(RuntimeError):
    """Raised when HUS RAG LLM is disabled or missing GEMINI_API_KEY."""


def redact_api_key(text: str, api_key: str | Collection[str]) -> str:
    if not isinstance(text, str):
        return text
    out = _DB_CRED_RE.sub(r"\1:***@", text)
    for key in (api_key,) if isinstance(api_key, str) else api_key:
        if key:
            out = out.replace(key, "[REDACTED_API_KEY]")
    return _GOOGLE_KEY_RE.sub("[REDACTED_API_KEY]", out)


def configured_api_keys(settings: Any) -> tuple[str, ...]:
    """Return every configured Google key, for redaction."""
    single = (getattr(settings, "gemini_api_key", "") or "").strip()
    pool_keys = getattr(settings, "gemini_api_keys", ()) or ()
    return tuple(dict.fromkeys(key for key in (single, *pool_keys) if key))


class _RotatingClient:
    """Wrap a google.genai.Client so that every request uses its own pool key."""

    def __init__(self, client: Any, settings: Any) -> None:
        self._client = client
        self._pool = get_key_pool(settings)
        self._resting_keys = cycle(getattr(settings, "gemini_api_keys", ()) or configured_api_keys(settings))
        self.models = SimpleNamespace(
            generate_content=lambda **request: self._call("generate_content", request),
            embed_content=lambda **request: self._call("embed_content", request),
            generate_content_stream=lambda **request: self._send(
                "generate_content_stream", request, self._next_key()
            ),
        )

    @property
    def aio(self) -> Any:
        return self._client.aio

    def _send(self, method: str, request: dict[str, Any], key: str) -> Any:
        options = request["config"].http_options or HttpOptions()
        # A header per request avoids building one slow SSL client per key.
        options = options.model_copy(update={"headers": {**(options.headers or {}), "x-goog-api-key": key}})
        config = request["config"].model_copy(update={"http_options": options})
        return getattr(self._client.models, method)(**{**request, "config": config})

    def _next_key(self) -> str:
        # Quotas are per model, so a resting key is still worth one attempt.
        return self._pool.acquire() or next(self._resting_keys)

    def _call(self, method: str, request: dict[str, Any]) -> Any:
        model, now = str(request.get("model") or "").removeprefix("models/"), time.monotonic()
        spent = {key: error for (name, key), (until, error) in list(_spent_until.items()) if name == model and until > now}
        tried: set[str] = set()
        error: APIError | None = None
        key: str | None = self._pool.acquire(spent) or next(
            (k for k in (next(self._resting_keys) for _ in range(len(self._pool) + 1)) if k not in spent), None)
        if key is None:
            raise next(iter(spent.values())).with_traceback(None)  # every key is used up for today: go to the next model at once
        while key and len(tried) < MAX_KEYS_PER_MODEL:
            tried.add(key)
            try:
                return self._send(method, request, key)
            except APIError as exc:
                if exc.code == 429 and "PerDay" in str(exc):
                    _spent_until[model, key] = (time.monotonic() + SPENT_KEY_SECONDS, exc)
                    LOGGER.warning("One Gemini key is used up for today on %s", model)
                    error, spent[key] = exc, exc
                    key = self._pool.acquire(spent.keys() | tried) if len(tried) < MAX_KEYS_PER_MODEL else None
                    continue
                if not self._pool.report_status(key, key_status(exc.code, str(exc))):
                    raise
                LOGGER.warning("Gemini refused one key with HTTP %s (%d of %d tries)",
                               exc.code, len(tried), MAX_KEYS_PER_MODEL)
                # Indexing retries only on 429, so do not let a later 403 hide it.
                if error is None or error.code != 429:
                    error = exc
            if len(tried) < MAX_KEYS_PER_MODEL:
                key = self._pool.acquire(tried)
        raise error


class HUSGeminiEmbeddings(GoogleGenerativeAIEmbeddings):
    """Direct Google AI Studio embeddings enforcing 1024d and retrieval document/query task types."""

    def embed_documents(self, texts: list[str], **kwargs: Any) -> list[list[float]]:
        kwargs.setdefault("task_type", "RETRIEVAL_DOCUMENT")
        kwargs.setdefault("output_dimensionality", EMBEDDING_DIMENSIONS)
        return super().embed_documents(texts, **kwargs)

    def embed_query(self, text: str, **kwargs: Any) -> list[float]:
        kwargs.setdefault("task_type", "RETRIEVAL_QUERY")
        kwargs.setdefault("output_dimensionality", EMBEDDING_DIMENSIONS)
        return super().embed_query(text, **kwargs)


def _require_google_key(settings: Any, *, require_llm_enabled: bool = True) -> str:
    enabled = getattr(settings, "hus_rag_llm_enabled", True) if require_llm_enabled else True
    api_keys = configured_api_keys(settings)
    if not enabled or not api_keys:
        raise LLMUnavailableError("Trợ lý AI HUS chưa được cấu hình khóa API.")
    return api_keys[0]


def build_chat_model(settings: Any, *, temperature: float = 0.3) -> Runnable:
    """Build direct Google AI Studio ChatGoogleGenerativeAI with automatic model fallbacks."""
    api_key = _require_google_key(settings)
    primary_name = (
        getattr(settings, "hus_rag_llm_model", None)
        or getattr(settings, "gemini_model", "gemini-3.5-flash-lite")
        or "gemini-3.5-flash-lite"
    ).removeprefix("models/").strip()

    candidates = _LITE_FALLBACKS if "lite" in primary_name.lower() else _STANDARD_FALLBACKS
    model_names = [primary_name, *(m for m in candidates if m != primary_name)]

    models = [
        ChatGoogleGenerativeAI(
            model=name,
            google_api_key=api_key,
            temperature=temperature,
            max_output_tokens=4000,
            timeout=15.0,
            max_retries=1,
        )
        for name in model_names
    ]
    for model in models:
        model.client = _RotatingClient(model.client, settings)
    return models[0].with_fallbacks(models[1:])


def build_embeddings(settings: Any) -> HUSGeminiEmbeddings:
    """Build direct Google AI Studio embeddings locked to 1024 dimensions."""
    api_key = _require_google_key(settings, require_llm_enabled=False)
    model_name = (
        getattr(settings, "hus_embedding_model", "models/gemini-embedding-001")
        or "models/gemini-embedding-001"
    ).strip()
    dim = int(getattr(settings, "hus_embedding_dimensions", EMBEDDING_DIMENSIONS))
    if dim != EMBEDDING_DIMENSIONS:
        raise ValueError(f"HUS embedding dimensions must be {EMBEDDING_DIMENSIONS}, got {dim}")
    embeddings = HUSGeminiEmbeddings(
        model=model_name,
        google_api_key=api_key,
        output_dimensionality=EMBEDDING_DIMENSIONS,
    )
    embeddings.client = _RotatingClient(embeddings.client, settings)
    return embeddings


ROUTER_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "Bạn là bộ định tuyến học vụ Trường ĐH Khoa học Tự nhiên (HUS - ĐHQGHN).\n"
            "Phân loại câu hỏi vào đúng 1 nhánh:\n"
            "- f2: dữ kiện chính thức có cấu trúc (credits, prerequisites, hours, name, course_info, "
            "program_credits, program_groups, group_rules, program_course_count, program_course_list).\n"
            "- f1: mô tả ngành/chương trình (introduction, careers, further_study, objectives); "
            "lịch sử ngành, năm thành lập, năm bắt đầu tuyển sinh/đào tạo thuộc f1 introduction; "
            "vị trí việc làm và so sánh giữa các chương trình (chuẩn, tài năng) thuộc f1.\n"
            "- f3: nội dung chi tiết/mục tiêu/gợi ý đánh giá môn học do AI tham khảo "
            "(content, objectives, suggested_assessment). Nếu hỏi tỷ lệ điểm/quy định thi chính thức -> field='official_assessment'.\n"
            "- out_of_scope: câu hỏi ngoài phạm vi tra cứu CTĐT (tư vấn chọn môn cá nhân, học phí, điểm chuẩn, thời tiết, tài khoản; "
            "số liệu thống kê không có trong CTĐT như tỷ lệ việc làm, mức lương, số sinh viên).\n"
            "- clarify: câu hỏi quá mơ hồ, thiếu tên/mã môn khi cần tra 1 học phần cụ thể.\n"
            "Dùng lịch sử hội thoại gần đây để viết lại `standalone_query` độc lập khi câu hỏi có đại từ ('môn đó', 'nó', 'học phần này').\n"
            "Chỉ chọn `course_code` nằm trong danh sách gợi ý hoặc câu hỏi; không tự bịa mã môn.",
        ),
        (
            "human",
            "Ngành đang chọn: {major} ({major_label}) | Phiên bản: {version}\n"
            "Mã môn đã nhận diện sẵn từ câu hỏi: {detected_courses}\n"
            "Lịch sử gần đây:\n{history}\n\n"
            "Câu hỏi hiện tại: {question}",
        ),
    ]
)

ANSWER_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "Bạn là trợ lý AI học vụ của Trường Đại học Khoa học Tự nhiên (HUS - ĐHQGHN).\n"
            "Quy tắc bắt buộc:\n"
            "1. Đi thẳng vào đáp án ngay câu đầu tiên (answer-first), không chào hỏi rườm rà.\n"
            "2. Gắn trích dẫn dạng [1], [2]... khớp chính xác với chỉ số nguồn được cung cấp.\n"
            "3. Chỉ dùng thông tin có trong ngữ cảnh; nếu ngữ cảnh không đề cập ý được hỏi, trả lời trung thực rằng tài liệu chưa có thông tin. "
            "Mọi trích đoạn trong ngữ cảnh đều thuộc ngành đang chọn, kể cả khi chương trình chất lượng cao "
            "hoặc tài năng ghi tên ngành khác đi.\n"
            "Không chép dấu ngắt trang `<!-- Page N -->` hoặc nhãn kỹ thuật `Page N` vào câu trả lời. "
            "Giữ trích dẫn [n] theo nguồn được cung cấp.\n"
            "{format_instruction}",
        ),
        (
            "human",
            "Phạm vi: Ngành {major_label}, Phiên bản {version}\n"
            "Lịch sử gần đây:\n{history}\n\n"
            "Câu hỏi sinh viên: {question}\n\n"
            "Ngữ cảnh đã kiểm chứng:\n{context}",
        ),
    ]
)
