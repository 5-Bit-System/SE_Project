"""Join the answers of a question with two requests into one reply with a titled section for each."""

from __future__ import annotations

import re
from typing import Any

from app.hus.v2.contracts import PipelineAnswer, QuestionFlag

TITLES = {
    "introduction": "Giới thiệu ngành", "careers": "Việc làm sau khi ra trường",
    "further_study": "Học lên cao", "program_objectives": "Mục tiêu đào tạo",
    "course_info": "Thông tin học phần", "course_code": "Mã học phần", "credits": "Số tín chỉ", "prerequisites": "Môn cần học trước",
    "dependents": "Môn học tiếp theo", "hours": "Số giờ học", "program_credits": "Tổng số tín chỉ của ngành",
    "program_structure": "Khung chương trình", "course_list": "Danh sách học phần",
    "course_count": "Số lượng học phần", "table_question": "Theo bảng chương trình", "course_content": "Nội dung môn học",
    "course_objectives": "Mục tiêu môn học", "how_to_study": "Cách học",
    "suggested_assessment": "Gợi ý tự kiểm tra", "official_assessment": "Đánh giá chính thức",
}
MORE = "Câu hỏi còn ý khác, bạn hỏi riêng ý đó nhé."
_MODES = ("ai_knowledge", "grounded_llm", "extractive")


def _more_note(parts: list[tuple[QuestionFlag, PipelineAnswer]]) -> str:
    """Name what was answered: the request left out may be the middle one, or one of the two may have failed."""
    done = dict.fromkeys(TITLES[flag.intent].lower() for flag, answer in parts
                         if answer.status == "answered" and flag.intent in TITLES)
    return f"Mình mới trả lời phần: {', '.join(done)}. {MORE}" if done else MORE


def compose(parts: list[tuple[QuestionFlag, PipelineAnswer]], *, has_more: bool = False) -> PipelineAnswer:
    """One answered request is enough for an answer; the other then says what is missing about it."""
    if len(parts) == 1:
        answer = parts[0][1]
        if has_more:
            body, mark, tail = answer.reply.partition("\n\nNguồn [")
            answer.reply = f"{body}\n\n{_more_note(parts)}{mark}{tail}"
        return answer

    sections: list[tuple[str, str]] = []
    sources: list[str] = []
    citations, warnings, facts = [], [], []
    seen: set[str] = set()
    for flag, answer in parts:
        offset = len(citations)
        text = re.sub(r"\[(\d+)\]", lambda m, o=offset: f"[{int(m[1]) + o}]", answer.reply)
        # Both sections may open with the same course line or notice; say it once.
        blocks = [b for b in text.split("\n\n") if b not in seen]
        seen.update(blocks)
        # The page hides source lines only at the very end of a reply; the cards below it show them.
        sources += [b for b in blocks if b.startswith("Nguồn [")]
        blocks = [b for b in blocks if not b.startswith("Nguồn [")]
        if flag.dataset == "out_of_scope":
            blocks = [f"“{flag.standalone_question.strip()}” nằm ngoài phạm vi tra cứu ngành học và chương trình đào tạo."]
        if blocks:  # "học gì và cách học" of one course is one brief; the second time nothing is left to say
            sections.append((TITLES.get(flag.intent, "Phần còn lại"), "\n\n".join(blocks)))
        citations += [c.model_copy(update={"citation_id": str(offset + i)})
                      for i, c in enumerate(answer.citations, 1)]
        warnings += [w for w in answer.warnings if w not in warnings]
        facts.append({"intent": flag.intent, "status": answer.status, **answer.facts})

    texts = [f"## {title}\n\n{text}" for title, text in sections] if len(sections) > 1 else [t for _, t in sections]
    answers = [answer for _, answer in parts]
    statuses = {a.status for a in answers}
    status = next(s for s in ("answered", "needs_clarification", "no_information") if s in statuses)
    modes = {a.generation_mode for a in answers if a.status == "answered"}
    merged: dict[str, Any] = {"parts": facts}
    codes = {code for flag, _ in parts for code in flag.course_codes}
    if len(codes) == 1:
        merged["course_code"] = codes.pop()
    return PipelineAnswer(
        reply="\n\n".join([*texts, *([_more_note(parts)] if has_more else []), *sources]),
        status=status,
        generation_mode=next((m for m in _MODES if m in modes), None),
        citations=citations,
        facts=merged,
        warnings=warnings,
        diagnostic=None if status == "answered" else next(a.diagnostic for a in answers if a.status == status),
    )
