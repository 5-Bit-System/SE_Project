"""Direct Google AI Studio ChatModel, 1024d Embeddings, and Prompt templates."""

from __future__ import annotations

import re
from typing import Any

from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable
from langchain_google_genai import ChatGoogleGenerativeAI, GoogleGenerativeAIEmbeddings

EMBEDDING_DIMENSIONS = 1024
_DB_CRED_RE = re.compile(r"(://[^:\s/@]+):[^@\s/]+@")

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


def redact_api_key(text: str, api_key: str) -> str:
    if not isinstance(text, str):
        return text
    out = _DB_CRED_RE.sub(r"\1:***@", text)
    if api_key:
        out = out.replace(api_key, "[REDACTED_API_KEY]")
    return out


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
    api_key = getattr(settings, "gemini_api_key", "").strip()
    if not enabled or not api_key:
        raise LLMUnavailableError("Trợ lý AI HUS chưa được cấu hình khóa API.")
    return api_key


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
    return HUSGeminiEmbeddings(
        model=model_name,
        google_api_key=api_key,
        output_dimensionality=EMBEDDING_DIMENSIONS,
    )


ROUTER_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "Bạn là bộ định tuyến học vụ Trường ĐH Khoa học Tự nhiên (HUS - ĐHQGHN).\n"
            "Phân loại câu hỏi vào đúng 1 nhánh:\n"
            "- f2: dữ kiện chính thức có cấu trúc (credits, prerequisites, hours, name, course_info, "
            "program_credits, program_groups, group_rules, program_course_count, program_course_list).\n"
            "- f1: mô tả ngành/chương trình (introduction, careers, further_study, objectives).\n"
            "- f3: nội dung chi tiết/mục tiêu/gợi ý đánh giá môn học do AI tham khảo "
            "(content, objectives, suggested_assessment). Nếu hỏi tỷ lệ điểm/quy định thi chính thức -> field='official_assessment'.\n"
            "- out_of_scope: câu hỏi ngoài phạm vi tra cứu CTĐT (tư vấn chọn môn cá nhân, học phí, điểm chuẩn, thời tiết, tài khoản).\n"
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

GRADER_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "Bạn là bộ chấm điểm mức độ liên quan của tài liệu học vụ HUS.\n"
            "Kiểm tra các đoạn tài liệu đánh số [1]..[N] và chọn đúng các chỉ số THỰC SỰ chứa căn cứ trả lời câu hỏi.\n"
            "Loại bỏ đoạn lệch ngành, sai môn hoặc không trả lời đúng khía cạnh câu hỏi yêu cầu.",
        ),
        (
            "human",
            "Câu hỏi: {query}\n"
            "Ngành: {major} | Mã môn mục tiêu: {course_code}\n\n"
            "Các đoạn tài liệu:\n{documents}",
        ),
    ]
)

REWRITER_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "Viết lại câu hỏi học vụ HUS thành truy vấn tìm kiếm tiếng Việt ngắn gọn, rõ từ khóa chuyên môn, "
            "giữ nguyên mã môn/tên môn nếu có. Không bịa thông tin mới.",
        ),
        (
            "human",
            "Ngành: {major_label} | Mã môn: {course_code}\n"
            "Câu hỏi gốc: {query}\n"
            "Lý do lượt tìm trước chưa đạt: {reason}",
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
            "2. Tuyệt đối giữ nguyên số liệu F2 đã cung cấp (mã môn, tên môn, số tín chỉ, số tiết, tiên quyết, tổng tín chỉ). Không tự bịa hoặc sửa số liệu.\n"
            "3. Nếu dữ liệu F2 ghi môn học không có điều kiện tiên quyết, khẳng định rõ ràng môn không yêu cầu tiên quyết; nếu nguồn chưa rõ/mâu thuẫn thì nêu đúng trạng thái.\n"
            "4. Gắn trích dẫn dạng [1], [2]... khớp chính xác với chỉ số nguồn được cung cấp.\n"
            "5. Nếu ngữ cảnh không đề cập thông tin được hỏi, trả lời trung thực rằng tài liệu chưa có thông tin.\n"
            "6. Khi trả lời về một học phần có dữ kiện F2, mở đầu bằng mục ngắn '### Thông tin học phần' gồm gạch đầu dòng các trường F2, sau đó giải thích phần nội dung được hỏi.",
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
