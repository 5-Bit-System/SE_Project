"""F1/F2/F3 and basic conversation, with no course recommendation dependencies."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.hus.answering import HUSAnswerer, question_intent
from app.hus.llm.contracts import HUSGeneration, HUSRewriteHandler
from app.hus.llm.generation import generate_reply
from app.hus.retrieval import _tokens
from app.schemas.hus import HUSAnswer, HUSQuestion


class HUSChatReply(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["basic_chat", "hus_rag"]
    reply: str
    hus_answer: HUSAnswer | None = None
    generation: HUSGeneration | None = Field(default=None, exclude_if=lambda value: value is None)
    interpretation: HUSGeneration | None = Field(default=None, exclude_if=lambda value: value is None)


def basic_reply(question: str) -> str | None:
    text = " ".join(_tokens(question))
    if text == 'cach doc nguon':
        return ('Với câu trả lời dựa trên dữ liệu, đọc nội dung và phiên bản nguồn kèm theo. '
                'Các thẻ dẫn chứng bên dưới ghi tên nguồn và trạng thái review. '
                'Bấm tên nguồn để mở tài liệu khi có liên kết đã kiểm tra. '
                'Nguồn chưa xác minh hiện hành không xác nhận hiệu lực hiện tại; '
                'nhãn “kiến thức AI” là nội dung tham khảo do AI sinh, không phải nguồn chính thức.')
    if text == 'cach bat noi dung ai':
        return ('Đánh dấu “Cho phép kiến thức AI tham khảo” bên dưới ô nhập câu hỏi, '
                'rồi chọn câu trong mục Tìm hiểu môn học. Bạn tự quyết định quyền này; '
                'đổi ngành sẽ tắt lại. Nội dung AI không phải đề cương hay quy định đánh giá chính thức.')
    if (text in {"chao", "xin chao", "chao ban", "xin chao ban", "hi", "hello", "alo"}
            or re.fullmatch(r'(?:xin )?chao(?: ban)? chuc (?:ban )?(?:mot )?ngay (?:tot lanh|vui ve)', text)):
        return "Chào bạn! Bạn muốn tìm hiểu về ngành học, chương trình đào tạo hay một học phần?"
    if text in {"cam on", "cam on ban", "thanks", "thank you", "ok cam on"}:
        return "Rất vui được giúp bạn. Bạn có thể hỏi tiếp về ngành học hoặc học phần."
    if text in {"tam biet", "bye", "hen gap lai", "goodbye"}:
        return "Hẹn gặp lại bạn!"
    if text in {"ban la ai", "ban co the lam gi", "ban giup duoc gi", "toi co the hoi gi", "huong dan su dung"}:
        return ("Tôi hỗ trợ thông tin ngành học, dữ kiện chương trình và nội dung học phần. "
                "Bạn có thể hỏi giới thiệu ngành, tín chỉ hoặc tiên quyết theo mã môn. "
                "Câu hỏi cấp chương trình/nhóm không cần mã môn; chọn đúng ngành và phiên bản. "
                "Mỗi lượt hỏi một chủ đề. Có thể hỏi cùng lúc tín chỉ và môn tiên quyết của một học phần. "
                "Câu cấp môn ghi lại mã hoặc tên đầy đủ của môn; "
                "Trong demo, bạn có thể hỏi tiếp về môn vừa được xác định trong cùng tab. "
                "Nội dung học phần AI cần bật cho phép kiến thức AI tham khảo.")
    return None


def chat(request: HUSQuestion, answerer: HUSAnswerer, *,
         rewriter: HUSRewriteHandler | None = None) -> HUSChatReply:
    if request.dataset == "auto" and request.course_code is None and request.field is None:
        reply = basic_reply(request.question)
        if reply is not None:
            reply, generation = generate_reply(request, None, reply, rewriter=rewriter)
            return HUSChatReply(mode="basic_chat", reply=reply, generation=generation)
    if (request.allow_llm_rewrite and rewriter is None
            and getattr(answerer, "answer_policy", "legacy") == "grounded_rag"):
        from app.hus.llm.capacity import llm_call_slot
        from app.hus.llm.client import HUSLLMClient, HUSLLMError
        from app.hus.llm.config import HUSLLMSettings, llm_rewrite_available
        from app.hus.llm.grounded_rag import grounded_rag_reply

        if llm_rewrite_available():
            try:
                with llm_call_slot(blocking=False):
                    return grounded_rag_reply(request, answerer, HUSLLMClient(HUSLLMSettings.from_env()))
            except HUSLLMError as error:
                fallback = answerer.answer(request)
                gen = HUSGeneration(used=False, fallback_reason=error.code,
                                    http_status=error.status_code)
                return HUSChatReply(mode="hus_rag", reply=fallback.reply, hus_answer=fallback,
                                    generation=gen if fallback.status == "answered" else None)
    dataset, _ = question_intent(request.question)
    decision_versions = {version for major, version in answerer.programs.values() if major == request.major}
    if request.dataset == "auto" and dataset == "f1" and request.version in decision_versions:
        scoped_f2_match = getattr(answerer, "scoped_f2_match", None)
        match = scoped_f2_match(request)[1] if callable(scoped_f2_match) else None
        if not match or not (match.codes or match.foreign_title):
            # The selector's decision version belongs to F2/F3, not F1 source editions.
            request = request.model_copy(update={"version": None})
    prepare = getattr(answerer, 'prepare_evidence', None)
    if request.allow_llm_rewrite and callable(prepare):
        plan = prepare(request)
        evidence = plan.evidence
        reply, generation = generate_reply(request, evidence, evidence.reply, rewriter=rewriter)
        answer = plan.materialize()
        if generation is None or not generation.used:
            reply = answer.reply
    else:
        answer = answerer.answer(request)
        reply, generation = generate_reply(request, answer, answer.reply, rewriter=rewriter)
    return HUSChatReply(mode="hus_rag", reply=reply, hus_answer=answer, generation=generation)
