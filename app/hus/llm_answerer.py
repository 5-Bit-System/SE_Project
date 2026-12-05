"""Direct LLM generation for HUS RAG answers when configured with an API key."""

from __future__ import annotations

import json
import logging
import os
import re
import time
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from app.hus.answering import HUSAnswerer
from app.schemas.hus import HUSAnswer, HUSCitation, HUSQuestion

LOGGER = logging.getLogger(__name__)
PROJECT_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class HUSLLMSettings:
    gemini_api_key: str
    gemini_base_url: str
    gemini_model: str
    recommendation_llm_enabled: bool
    hus_rag_llm_enabled: bool
    hus_rag_llm_model: str


def get_hus_llm_settings() -> HUSLLMSettings:
    from dotenv import load_dotenv

    load_dotenv(PROJECT_ROOT / ".env", override=False)
    rec_enabled = (
        os.getenv("RECOMMENDATION_LLM_ENABLED", "true")
        .strip()
        .casefold()
        not in {"0", "false", "no", "off"}
    )
    hus_enabled = (
        os.getenv("HUS_RAG_LLM_ENABLED", "true")
        .strip()
        .casefold()
        not in {"0", "false", "no", "off"}
    )
    return HUSLLMSettings(
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_base_url=os.getenv("GEMINI_BASE_URL", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite",
        recommendation_llm_enabled=rec_enabled,
        hus_rag_llm_enabled=hus_enabled,
        hus_rag_llm_model=os.getenv("HUS_RAG_LLM_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite",
    )


def get_settings() -> Any:
    try:
        from app.config import get_settings as _app_get_settings
        return _app_get_settings()
    except Exception:
        return get_hus_llm_settings()


def _redact_key(text: str, key: str) -> str:
    if not key or not isinstance(text, str):
        return text
    return text.replace(key, "[REDACTED_API_KEY]")


_UNSAFE_HTML_RE = re.compile(
    r"<\s*/?\s*(?:script|iframe|img|svg|a|object|embed|form|input|style|link|meta|base|body|html|video|audio|source|details|marquee)\b",
    re.IGNORECASE,
)
_UNSAFE_SCHEME_RE = re.compile(r"(?:javascript|vbscript)\s*:", re.IGNORECASE)
_EXTERNAL_URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>\"'\]\)]+", re.IGNORECASE)
_NUMERIC_CITATION_RE = re.compile(r"\[(\d+)\]")
_REPLY_COURSE_CODE_RE = re.compile(r"\b[A-Z]{2,6}\s*[0-9]{3,6}[A-Z]?\b")
_CONTEXT_COURSE_CODE_RE = re.compile(r"\b[A-Z]{2,6}\s*[0-9]{3,6}[A-Z]?\b", re.IGNORECASE)


def _normalize_course_code(code: str) -> str:
    return re.sub(r"\s+", "", code).casefold()


def _validate_legacy_reply(
    reply_text: str,
    *,
    context_text: str,
    valid_citation_ids: Collection[str],
    api_key: str,
) -> bool:
    """Validate legacy LLM output before returning it to the user."""
    if not isinstance(reply_text, str) or not reply_text.strip():
        LOGGER.warning("Rejected legacy LLM reply: empty response.")
        return False

    if api_key and len(api_key) >= 8 and api_key in reply_text:
        LOGGER.warning("Rejected legacy LLM reply: API key leaked in generated text.")
        return False

    if _UNSAFE_HTML_RE.search(reply_text) or _UNSAFE_SCHEME_RE.search(reply_text):
        LOGGER.warning("Rejected legacy LLM reply: unsafe HTML tag or script scheme detected.")
        return False

    context_lower = context_text.casefold()
    for match in _EXTERNAL_URL_RE.finditer(reply_text):
        url = match.group(0).rstrip(".,;:!?")
        if url and url.casefold() not in context_lower:
            LOGGER.warning(
                "Rejected legacy LLM reply: ungrounded external URL (%s).",
                _redact_key(url, api_key),
            )
            return False

    valid_ids = {str(cid).strip() for cid in valid_citation_ids if str(cid).strip()}
    if valid_ids:
        for match in _NUMERIC_CITATION_RE.finditer(reply_text):
            cid = match.group(1)
            if cid not in valid_ids:
                LOGGER.warning(
                    "Rejected legacy LLM reply: invalid citation reference [%s] (valid: %s).",
                    cid,
                    sorted(valid_ids),
                )
                return False

    context_codes = {
        _normalize_course_code(match.group(0))
        for match in _CONTEXT_COURSE_CODE_RE.finditer(context_text)
    }
    for match in _REPLY_COURSE_CODE_RE.finditer(reply_text):
        raw_code = match.group(0)
        if _normalize_course_code(raw_code) not in context_codes:
            LOGGER.warning(
                "Rejected legacy LLM reply: ungrounded course code (%s).",
                _redact_key(raw_code, api_key),
            )
            return False

    return True


def call_gemini_llm(
    prompt: str,
    *,
    api_key: str,
    base_url: str = "",
    model: str = "gemini-3.8-flash",
    total_timeout: float = 30.0,
) -> str:
    """Call Google Gemini API directly or via an OpenAI-compatible proxy."""
    model_name = model.removeprefix("models/").strip()
    deadline = time.monotonic() + max(0.0, total_timeout)

    # 1. OpenAI-compatible endpoint (e.g., Beeknoee proxy)
    if base_url and "generativelanguage.googleapis.com" not in base_url:
        remaining = deadline - time.monotonic()
        if remaining <= 0.5:
            raise RuntimeError("Proxy API request exceeded total timeout budget.") from None
        endpoint = base_url.rstrip("/")
        if not endpoint.endswith("/chat/completions"):
            endpoint = f"{endpoint}/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        payload: dict[str, Any] = {
            "model": model_name,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Bạn là trợ lý AI học vụ của Trường Đại học Khoa học Tự nhiên (HUS - ĐHQGHN). "
                        "Hãy trả lời câu hỏi của sinh viên một cách tự nhiên, mạch lạc, chính xác và bám sát thông tin được cung cấp."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.4,
            "max_tokens": 4000,
        }
        try:
            with httpx.Client(
                timeout=min(30.0, remaining),
                follow_redirects=False,
                trust_env=False,
            ) as client:
                resp = client.post(endpoint, headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
                choices = data.get("choices", [])
                if not choices:
                    raise ValueError("Proxy API không trả về choice nào.")
                content = choices[0].get("message", {}).get("content", "")
                if not content:
                    raise ValueError("Nội dung phản hồi từ LLM API rỗng.")
                return content.strip()
        except Exception as exc:
            clean_msg = _redact_key(str(exc), api_key)
            raise RuntimeError(f"Lỗi khi gọi Proxy API ({clean_msg})") from None

    # 2. Google AI Studio / Generative Language API directly
    models_to_try = [model_name]
    if "lite" in model_name.lower():
        fallback_candidates = (
            "gemini-flash-lite-latest",
            "gemini-3.5-flash-lite",
            "gemini-3.1-flash-lite",
            "gemini-2.5-flash-lite",
        )
    else:
        fallback_candidates = (
            "gemini-3.6-flash",
            "gemini-3.5-flash",
            "gemini-flash-lite-latest",
            "gemini-3.5-flash-lite",
        )

    for alt in fallback_candidates:
        if alt not in models_to_try:
            models_to_try.append(alt)

    last_error_msg: str | None = None
    for cur_model in models_to_try:
        remaining = deadline - time.monotonic()
        if remaining <= 0.5:
            LOGGER.warning(
                "Gemini API total timeout budget (%.1fs) exhausted before trying %s",
                total_timeout,
                cur_model,
            )
            break
        req_timeout = min(15.0, remaining)
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{cur_model}:generateContent"
        headers = {
            "x-goog-api-key": api_key,
            "Content-Type": "application/json",
        }
        payload = {
            "contents": [
                {
                    "parts": [{"text": prompt}]
                }
            ],
            "generationConfig": {
                "temperature": 0.4,
                "maxOutputTokens": 4000,
            },
        }
        try:
            with httpx.Client(
                timeout=req_timeout,
                follow_redirects=False,
                trust_env=False,
            ) as client:
                resp = client.post(url, headers=headers, json=payload)
                if resp.status_code == 503:
                    LOGGER.warning("Model %s 503 high demand, trying next fallback model...", cur_model)
                    continue
                resp.raise_for_status()
                data = resp.json()
                candidates = data.get("candidates", [])
                if not candidates:
                    raise ValueError(f"Google Gemini API ({cur_model}) không trả về candidate nào.")
                parts = candidates[0].get("content", {}).get("parts", [])
                text = "".join(p.get("text", "") for p in parts).strip()
                if not text:
                    raise ValueError(f"Nội dung phản hồi từ Gemini API ({cur_model}) rỗng.")
                if cur_model != model_name:
                    LOGGER.info("Successfully used fallback model %s instead of %s", cur_model, model_name)
                return text
        except (httpx.TimeoutException, httpx.HTTPStatusError) as exc:
            clean_msg = _redact_key(str(exc), api_key)
            last_error_msg = clean_msg
            LOGGER.warning("Call to %s failed (%s), trying next fallback...", cur_model, clean_msg)
            continue
        except Exception as exc:
            clean_msg = _redact_key(str(exc), api_key)
            last_error_msg = clean_msg
            LOGGER.warning("Call to %s failed unexpectedly (%s)", cur_model, clean_msg)
            break

    if last_error_msg is not None:
        raise RuntimeError(f"Lỗi khi gọi Gemini API ({last_error_msg})") from None
    raise RuntimeError("Tất cả các model Gemini đều không phản hồi.")


def _resolve_f2_pdf_citation(
    bundle: Any,
    request: HUSQuestion,
    answerer: HUSAnswerer,
) -> HUSCitation | None:
    """Resolve authoritative F2 PDF citation for the course or program decision."""
    major = request.major
    version = getattr(bundle, "version", None) or request.version
    course_fact = bundle.structured_data.get("course")
    if course_fact and course_fact.get("course_code") and version:
        code = course_fact["course_code"]
        course = answerer.data.get_f2_course(code, major=major, version=version)
        if course and course.source_rows:
            return answerer.citation_resolver.course_row(
                course,
                course.source_rows[0],
                1,
                json.dumps(course.source_rows[0], ensure_ascii=False),
            )
    prog_fact = bundle.structured_data.get("program")
    if prog_fact and version:
        prog = answerer.data.get_f2_program(major=major, version=version)
        if prog:
            citation = answerer.citation_resolver.program_record(
                prog, {"credits_required": prog["credits_required"]}, 1,
            )
            if citation.evidence_kind == "pdf":
                return citation
    return None


def generate_grounded_answer(
    request: HUSQuestion,
    answerer: HUSAnswerer,
    answer: HUSAnswer | None = None,
) -> tuple[str, list[HUSCitation]] | None:
    """Retrieve context and generate an intelligent natural language answer using Gemini."""
    try:
        settings = get_settings()
    except Exception:
        settings = get_hus_llm_settings()

    hus_rag_llm_enabled = getattr(
        settings,
        "hus_rag_llm_enabled",
        getattr(settings, "recommendation_llm_enabled", False),
    )
    if not hus_rag_llm_enabled:
        return None
    api_key = getattr(settings, "gemini_api_key", "").strip()
    if not api_key:
        return None

    try:
        bundle = answerer.retrieve_context(request, top_k=5)
    except Exception as exc:
        LOGGER.warning("Context retrieval failed for LLM generation: %s", exc)
        return None

    # Don't invoke LLM for out-of-scope or unparseable queries with zero context
    if bundle.intent_source == "none" or (not bundle.top_k_chunks and not bundle.structured_data):
        return None

    # Collect citations: start with base answer citations so primary authoritative citations are preserved first
    llm_citations: list[HUSCitation] = []
    existing_signatures = set()

    # If F2 structured data (course or program decision) exists, resolve its official PDF citation first
    f2_pdf = _resolve_f2_pdf_citation(bundle, request, answerer)
    f2_pdf_cit_id = None
    if f2_pdf is not None:
        llm_citations.append(f2_pdf)
        existing_signatures.add((f2_pdf.dataset, f2_pdf.source_id, f2_pdf.open_url))
        f2_pdf_cit_id = "1"

    if answer is not None and answer.citations:
        for cit in answer.citations:
            sig = (cit.dataset, cit.source_id, cit.open_url)
            if sig not in existing_signatures:
                llm_citations.append(cit)
                existing_signatures.add(sig)

    chunk_citation_map: dict[int, int] = {}
    for c in bundle.top_k_chunks:
        if c.citation is not None:
            sig = (c.citation.dataset, c.citation.source_id, c.citation.open_url)
            matched_idx = None
            for idx, exist_cit in enumerate(llm_citations):
                if (exist_cit.dataset, exist_cit.source_id, exist_cit.open_url) == sig:
                    matched_idx = idx
                    break
            if matched_idx is None:
                llm_citations.append(c.citation)
                existing_signatures.add(sig)
                matched_idx = len(llm_citations) - 1
            chunk_citation_map[c.rank] = matched_idx + 1

    # Ensure citation IDs are sequential "1", "2", ...
    llm_citations = [
        cit.model_copy(update={"citation_id": str(i)})
        for i, cit in enumerate(llm_citations, 1)
    ]

    # Build prompt context
    context_sections = []

    # A. Structured course/program facts (F2)
    course_fact = bundle.structured_data.get("course")
    if course_fact:
        c_lines = [
            f"- Mã học phần: {course_fact.get('course_code')}",
            f"- Tên học phần: {course_fact.get('course_name')}",
            f"- Số tín chỉ: {course_fact.get('credits')}",
        ]
        if course_fact.get("hours"):
            c_lines.append(f"- Phân bổ giờ học: {json.dumps(course_fact['hours'], ensure_ascii=False)}")
        # Prerequisites of this course:
        raw_prereqs = [str(p).strip() for p in (course_fact.get("prerequisites_raw") or []) if p and str(p).strip()]
        prereqs_named = course_fact.get("prerequisites_named") or []
        if prereqs_named:
            prereq_desc = ", ".join(
                f"{item['course_code']} ({item['course_name']})" if item.get("course_name") else item["course_code"]
                for item in prereqs_named
            )
            c_lines.append(f"- Điều kiện tiên quyết: {prereq_desc}")
        elif raw_prereqs:
            c_lines.append(f"- Điều kiện tiên quyết: {'; '.join(raw_prereqs)}")
        else:
            c_lines.append("- Điều kiện tiên quyết: Không (môn học không yêu cầu môn tiên quyết)")

        # Dependent courses:
        deps = course_fact.get("dependent_courses") or []
        if deps:
            dep_desc = ", ".join(
                f"{d['course_code']} ({d['course_name']})" if d.get("course_name") else d["course_code"]
                for d in deps[:5]
            )
            c_lines.append(f"- Là học phần tiên quyết cho các môn: {dep_desc}")
        f2_tag = "### Dữ kiện học phần chính thức (F2)"
        if f2_pdf_cit_id:
            f2_tag += f" [{f2_pdf_cit_id}]"
        f2_tag += ":\n"
        context_sections.append(f2_tag + "\n".join(c_lines))

    prog_fact = bundle.structured_data.get("program")
    if prog_fact:
        p_lines = [
            f"- Ngành: {prog_fact.get('major_name')}",
            f"- Phiên bản CTĐT: {prog_fact.get('version')}",
            f"- Tổng tín chỉ yêu cầu toàn khóa: {prog_fact.get('credits_required')}",
        ]
        if prog_fact.get("group_rules"):
            p_lines.append("- Các khối/nhóm kiến thức trong khung chương trình:")
            for grp in prog_fact["group_rules"][:10]:
                p_lines.append(f"  * Nhóm {grp.get('group_key')}: {grp.get('group_title')} (Tối thiểu: {grp.get('min_credits_if_selected')} tín chỉ)")
        f2_tag = "### Dữ kiện chương trình đào tạo (F2)"
        if f2_pdf_cit_id:
            f2_tag += f" [{f2_pdf_cit_id}]"
        f2_tag += ":\n"
        context_sections.append(f2_tag + "\n".join(p_lines))

    # B. Retrieved textual excerpts (Top-K Chunks F1/F3)
    if bundle.top_k_chunks:
        chunk_lines = []
        for c in bundle.top_k_chunks:
            assigned_id = chunk_citation_map.get(c.rank, c.rank)
            source_tag = f"[{assigned_id}] ({c.dataset}/{c.field or 'info'}"
            if c.course_code:
                source_tag += f" - {c.course_code}"
            source_tag += ")"
            chunk_lines.append(f"{source_tag}:\n{c.body.strip()}\n")
        context_sections.append("### Các đoạn trích dẫn tài liệu liên quan:\n" + "\n".join(chunk_lines))

    context_text = "\n".join(context_sections)
    valid_citation_ids = {cit.citation_id for cit in llm_citations if cit.citation_id}

    prompt = (
        "Bạn là trợ lý AI học vụ của Trường Đại học Khoa học Tự nhiên (HUS - ĐHQGHN).\n"
        f"Sinh viên đang hỏi: \"{request.question}\"\n"
        f"Phạm vi: Ngành {request.major}, Phiên bản {bundle.version or 'chính thức'}.\n\n"
        "Dưới đây là các thông tin chính thức và trích đoạn tài liệu đã được đối chiếu từ hệ thống HUS:\n"
        "----------------------------------------\n"
        f"{context_text}\n"
        "----------------------------------------\n\n"
        "HƯỚNG DẪN TRẢ LỜI CHO SINH VIÊN:\n"
        "1. Trả lời đúng trọng tâm trước tiên (Answer-first): Đi thẳng vào nội dung sinh viên hỏi ngay câu đầu tiên. Tuyệt đối không mở bài rườm rà hay chào hỏi thừa thãi.\n"
        "2. Bố cục linh hoạt và tự nhiên theo đúng câu hỏi (TUYỆT ĐỐI KHÔNG chia mục theo khuôn mẫu cứng nhắc 1, 2, 3, 4 hay Phần 1, Phần 2, Phần 3, Phần 4):\n"
        "   - Nếu sinh viên hỏi về học phần/môn học (khi có dữ kiện học phần F2): Mở đầu với thông tin học phần ngắn gọn (dạng '### Thông tin học phần' gồm các gạch đầu dòng: Mã học phần, Tên học phần, Số tín chỉ, Phân bổ thời lượng, Điều kiện tiên quyết - nếu không yêu cầu môn tiên quyết ghi rõ 'Không', nếu môn này là tiên quyết cho môn khác thì có thể ghi thêm môn mở tiếp theo), sau đó giải thích trực tiếp nội dung hoặc yêu cầu của câu hỏi.\n"
        "   - Nếu sinh viên hỏi về chương trình đào tạo, mục tiêu ngành, hoặc cơ hội nghề nghiệp: Trình bày mạch lạc theo các nhóm ý tự nhiên của chủ đề đó (ví dụ: mục tiêu đào tạo, cấu trúc khối kiến thức, hoặc các vị trí việc làm). Không áp đặt bố cục của môn học hay đưa vào lời khuyên học tập không liên quan.\n"
        "   - Nếu là câu hỏi tra cứu dữ kiện ngắn (ví dụ: số tín chỉ, môn tiên quyết, thời lượng môn): Trả lời súc tích, ngắn gọn (1 - 3 câu), đi thẳng vào đáp án.\n"
        "   - Nếu là câu hỏi tìm hiểu nội dung môn học hoặc tổng quan: Giải thích mạch lạc, súc tích (khoảng 200 - 400 từ), sử dụng các đoạn văn ngắn hoặc gạch đầu dòng rõ ràng.\n"
        "3. Tuyệt đối chính xác về số liệu: Giữ nguyên vẹn mã môn, số tín chỉ, phân bổ số tiết và điều kiện tiên quyết theo dữ liệu F2 đã cung cấp. Không tự ý suy diễn hoặc thay đổi số liệu.\n"
        "4. Dẫn nguồn minh bạch: Khi sử dụng thông tin từ các đoạn trích dẫn tài liệu ở trên, hãy gắn số thứ tự trích dẫn dạng [1], [2],... tương ứng vào cuối câu hoặc mệnh đề.\n"
        "5. Giọng điệu cố vấn học vụ: Lịch sự, khách quan và đáng tin cậy. Chỉ trả lời dựa trên dữ liệu đã cung cấp. Nếu dữ liệu trên không đề cập đến thông tin sinh viên hỏi, hãy trung thực thông báo tài liệu chưa có thông tin, tuyệt đối không bịa đặt.\n"
        "6. Quy tắc điều kiện tiên quyết: Tuyệt đối KHÔNG viết các câu mơ hồ như '(Chưa có thông tin cụ thể trong hệ thống)'. Nếu dữ liệu F2 ghi điều kiện tiên quyết là 'Không', hãy khẳng định rõ ràng là môn học không yêu cầu môn học tiên quyết."
    )

    model = (
        getattr(settings, "hus_rag_llm_model", None)
        or getattr(settings, "gemini_model", "gemini-3.5-flash-lite")
    )
    base_url = getattr(settings, "gemini_base_url", "")

    try:
        reply_text = call_gemini_llm(
            prompt,
            api_key=api_key,
            base_url=base_url,
            model=model,
        )
        if not _validate_legacy_reply(
            reply_text,
            context_text=context_text,
            valid_citation_ids=valid_citation_ids,
            api_key=api_key,
        ):
            return None
        return (reply_text, llm_citations)
    except Exception as exc:
        clean_msg = _redact_key(str(exc), api_key)
        LOGGER.warning("Gemini LLM call failed, falling back to extractive answer: %s", clean_msg)
        return None

