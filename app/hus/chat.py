"""F1/F2/F3 and basic conversation, with no course recommendation dependencies."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.hus.answering import HUSAnswerer, question_intent
from app.hus.llm_answerer import generate_grounded_answer
from app.hus.question_routing import out_of_scope, unsupported_request
from app.hus.retrieval import _tokens
from app.schemas.hus import HUSAnswer, HUSQuestion


class HUSChatReply(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["basic_chat", "hus_rag"]
    reply: str
    hus_answer: HUSAnswer | None = None
    generation_mode: Literal["grounded_llm", "extractive"] | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )


def basic_reply(question: str) -> str | None:
    text = " ".join(_tokens(question))
    if text == "cach doc nguon":
        return (
            "Với câu trả lời dựa trên dữ liệu, đọc nội dung và phiên bản nguồn kèm theo. "
            "Các thẻ dẫn chứng bên dưới ghi tên nguồn và trạng thái review. "
            "Bấm tên nguồn để mở tài liệu khi có liên kết đã kiểm tra. "
            "Nguồn chưa xác minh hiện hành không xác nhận hiệu lực hiện tại; "
            "nhãn “kiến thức AI” là nội dung tham khảo do AI sinh, không phải nguồn chính thức."
        )
    if text == "cach bat noi dung ai":
        return (
            "Đánh dấu “Cho phép kiến thức AI tham khảo” bên dưới ô nhập câu hỏi, "
            "rồi chọn câu trong mục Tìm hiểu môn học. Bạn tự quyết định quyền này; "
            "đổi ngành sẽ tắt lại. Nội dung AI không phải đề cương hay quy định đánh giá chính thức."
        )
    if (
        text in {"chao", "xin chao", "chao ban", "xin chao ban", "hi", "hello", "alo"}
        or re.fullmatch(
            r"(?:xin )?chao(?: ban)? chuc (?:ban )?(?:mot )?ngay (?:tot lanh|vui ve)", text
        )
    ):
        return "Chào bạn! Bạn muốn tìm hiểu về ngành học, chương trình đào tạo hay một học phần?"
    if text in {"cam on", "cam on ban", "thanks", "thank you", "ok cam on"}:
        return "Rất vui được giúp bạn. Bạn có thể hỏi tiếp về ngành học hoặc học phần."
    if text in {"tam biet", "bye", "hen gap lai", "goodbye"}:
        return "Hẹn gặp lại bạn!"
    if text in {
        "ban la ai",
        "ban co the lam gi",
        "ban giup duoc gi",
        "toi co the hoi gi",
        "huong dan su dung",
    }:
        return (
            "Tôi hỗ trợ thông tin ngành học, dữ kiện chương trình và nội dung học phần. "
            "Bạn có thể hỏi giới thiệu ngành, tín chỉ hoặc tiên quyết theo mã môn. "
            "Câu hỏi cấp chương trình/nhóm không cần mã môn; chọn đúng ngành và phiên bản. "
            "Mỗi lượt hỏi một loại thông tin; câu cấp môn ghi lại mã hoặc tên đầy đủ của môn; "
            "câu sau không tự lấy môn từ câu trước. "
            "Nội dung học phần AI cần bật cho phép kiến thức AI tham khảo."
        )
    return None


_DIFFICULTY_QUESTION = re.compile(
    r"(?:(?P<subject>.+?) )?(?:co )?kho(?: lam)? (?:khong|k|ko|kh|hong|hok|ha|a)"
)
_STUDY_METHOD = (
    re.compile(
        r"(?:(?:toi|minh|em) )?(?:(?:co the|nen|muon) )?(?:bat dau )?"
        r"(?:hoc|on) (?P<subject>.+?) (?:nhu the nao|the nao|ra sao|tu dau)"
    ),
    re.compile(
        r"(?P<subject>.+?) (?:(?:co the|nen) )?(?:bat dau )?"
        r"(?:hoc|on) (?:nhu the nao|the nao|ra sao|tu dau)"
    ),
)
_COURSE_REFERENCE = re.compile(r"(?:mon|hoc phan) (?:nay|do|day)")
_GEMINI_IDENTITY = re.compile(
    r"ban (?:la|co phai(?: la)?|co dung|dung) gemini(?: (?:a|ha|khong|k|ko|dung khong))?"
)


def _extractive_chat(request: HUSQuestion, answerer: HUSAnswerer) -> HUSChatReply:
    if request.dataset == "auto" and request.course_code is None and request.field is None:
        reply = basic_reply(request.question)
        if reply is not None:
            return HUSChatReply(mode="basic_chat", reply=reply)
    route_question = getattr(answerer, "route_question", question_intent)
    dataset, _ = route_question(request.question)
    decision_versions = {
        version for major, version in answerer.programs.values() if major == request.major
    }
    match_codes = getattr(answerer, "_matched_course_codes", None)
    if (
        request.dataset == "auto"
        and dataset == "f1"
        and request.version in decision_versions
        and not (match_codes and match_codes(request))
    ):
        # The selector's decision version belongs to F2/F3, not F1 source editions.
        request = request.model_copy(update={"version": None})
    answer = answerer.answer(request)
    return HUSChatReply(mode="hus_rag", reply=answer.reply, hus_answer=answer)


def _course_guidance(request: HUSQuestion, answerer: HUSAnswerer) -> HUSChatReply | None:
    if request.dataset != "auto" or request.field is not None or request.group_key is not None:
        return None
    route_question = getattr(answerer, "route_question", question_intent)
    if route_question(request.question)[0] == "f1":
        return None
    text = " ".join(_tokens(request.question))
    difficulty = _DIFFICULTY_QUESTION.fullmatch(text)
    match = difficulty or _STUDY_METHOD[0].fullmatch(text) or _STUDY_METHOD[1].fullmatch(text)
    if not match or out_of_scope(request.question) or unsupported_request(request.question):
        return None

    subject = match["subject"] or ""
    if _COURSE_REFERENCE.fullmatch(subject):
        subject = ""
    if request.allow_generated_reference:
        result = _extractive_chat(
            request.model_copy(update={"question": f"Nội dung học phần {subject}".strip()}),
            answerer,
        )
        answer = result.hus_answer
        if answer and answer.status == "answered":
            introduction = (
                "Độ khó tùy vào nền tảng của bạn. Nguồn đang tra cứu chưa đánh giá độ khó. "
                "Bạn có thể xem các chủ đề dưới đây để biết phần nào cần ôn trước."
                if difficulty
                else "Bạn có thể bắt đầu bằng phần tổng quan bên dưới. Chọn một chủ đề nền tảng, "
                "thử làm lại ví dụ bằng tay, rồi làm một bài tương tự để kiểm tra mình đã hiểu chưa."
            )
            result.reply = introduction + "\n\n" + result.reply
            return result
        if answer and (not answer.diagnostic or answer.diagnostic.code != "retrieval_empty"):
            return result

    result = _extractive_chat(
        request.model_copy(
            update={
                "question": subject or "Thông tin học phần",
                "dataset": "f2",
                "field": "course_info",
            }
        ),
        answerer,
    )
    if result.hus_answer and result.hus_answer.status == "answered":
        introduction = (
            "Nguồn hiện có cho biết thông tin học phần dưới đây. "
            "Chỉ dựa vào số tín chỉ thì chưa thể kết luận môn dễ hay khó."
            if difficulty
            else "Mình có thông tin về học phần trong khung chương trình. "
            "Để lên kế hoạch học từng chủ đề, bạn có thể đối chiếu thêm đề cương hoặc tài liệu giảng viên cung cấp."
        )
        result.reply = introduction + "\n\n" + result.reply
    return result


def chat(request: HUSQuestion, answerer: HUSAnswerer) -> HUSChatReply:
    if (
        request.dataset == "auto"
        and request.field is None
        and request.course_code is None
        and request.group_key is None
        and _GEMINI_IDENTITY.fullmatch(" ".join(_tokens(request.question)))
    ):
        return HUSChatReply(
            mode="basic_chat",
            reply=(
                "Mình là Trợ lý HUS. Khi bạn bật tùy chọn Gemini, "
                "Gemini có thể giúp diễn đạt câu trả lời dựa trên dữ liệu và dẫn chứng của HUS."
            ),
        )
    guidance = _course_guidance(request, answerer)
    if guidance is not None:
        if guidance.hus_answer is not None and guidance.hus_answer.status == "answered":
            guidance.generation_mode = "extractive"
        return guidance
    result = _extractive_chat(request, answerer)
    answer = result.hus_answer
    if answer is None or answer.status != "answered":
        return result
    result.generation_mode = "extractive"
    # Respect explicit opt-out from Workspace UI.
    if "allow_llm_rewrite" in request.model_fields_set and not request.allow_llm_rewrite:
        return result
    grounded = generate_grounded_answer(request, answerer, answer=answer)
    if grounded is not None:
        reply, citations = grounded if isinstance(grounded, tuple) else (grounded, None)
        if reply:
            result.reply = reply
            result.generation_mode = "grounded_llm"
        if citations:
            result.hus_answer = answer.model_copy(update={"citations": citations})
    return result
