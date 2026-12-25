"""English answers: code reads the language of the question and translates the sentences code writes.

Course names, block titles, syllabus text and source lines stay in Vietnamese, as they are in the documents.
A Vietnamese question never reaches any of the rewriting here.
"""

from __future__ import annotations

import re

_ASKS_ENGLISH = re.compile(r"(?:bằng|bang) (?:tiếng|tieng) anh|\b(?:answer|reply|respond)\b[^.?!\n]*\bin english\b",
                           re.IGNORECASE)
_ASKS_VIETNAMESE = re.compile(r"(?:bằng|bang) (?:tiếng|tieng) (?:việt|viet)|\bin vietnamese\b", re.IGNORECASE)
_ACCENTED = re.compile(r"[à-ỹ]")  # read on lower case; IGNORECASE would match "i" and "s" too
# No "the", "can", "do", "me": each is also a Vietnamese word typed without accents.
_ENGLISH_WORDS = frozenset(
    "how what which who where when why does are is many much should please tell list about need before required "
    "credit credits course courses prerequisite prerequisites graduate graduation elective electives semester "
    "study learn hello thanks weather today".split())

INSTRUCTION = """

The student wants English. This overrides the Vietnamese rule above: write every sentence in natural, short English. \
Keep course names, course codes and document names as they are in Vietnamese. Write numbers as digits followed by \
"credits", "courses" or "hours". Do not say whether the student may take a course; code shows that. For what a course covers, do not write \
only {{KQn}}: write the content yourself in English from that result."""


def wanted(question: str) -> bool:
    if _ASKS_VIETNAMESE.search(question):
        return False
    if _ASKS_ENGLISH.search(question):
        return True
    # Course names may be written in Vietnamese inside an English question.
    words = re.findall(r"[^\W\d_]+", question.lower())
    english = {w for w in words if w in _ENGLISH_WORDS}
    accented = sum(bool(_ACCENTED.search(w)) for w in words)
    return len(english) >= 2 and len(english) > accented / 2


def instruction(question: str) -> str:
    return INSTRUCTION if wanted(question) else ""


# The checks in reply.py read Vietnamese; these words put an English text in front of the same checks.
_FOR_CHECKS = (
    (r"(\d)[\s-]*(?:credit hours?|credits?)\b", r"\1 tín chỉ"),
    (r"(\d)\s*(?:courses?|subjects?)\b", r"\1 môn"),
    (r"(\d)\s*(?:hours?|periods?)\b", r"\1 tiết"),
    (r"(\d)\s*percent\b", r"\1%"),
    (r"\b(?:midterm|mid-term|final exam|grading|assessment|weighting|multiple[- ]choice|written exam|oral exam)\b",
     "trọng số"),
)
# What the checks cannot read in English is not shown; the looked-up data is shown in its place.
_UNCHECKABLE = re.compile(
    r"\byou (?:can(?:not|'t)?|may(?: not)?|are (?:not )?(?:eligible|allowed))\b[^.?!\n]{0,20}\b(?:take|enrol+|register)"
    r"|\b(?:has|have) not (?:yet )?(?:published|announced|issued|decided)"
    r"|\b(?:does not|doesn't) (?:cover|teach|include)", re.IGNORECASE)


def checkable(text: str, question: str) -> str:
    if not wanted(question):
        return text
    for pattern, replacement in _FOR_CHECKS:
        text = re.sub(pattern, replacement, text, flags=re.IGNORECASE)
    return text


def relevant(found: list[str], question: str) -> list[str]:
    """English is not badly written Vietnamese."""
    return [f for f in found if not (wanted(question) and f == "badly written Vietnamese")]


def uncheckable(text: str, question: str) -> list[str]:
    return ["English claim no check can read"] if wanted(question) and _UNCHECKABLE.search(text) else []


_NOTICE = "AI reference knowledge."
# Longer sentences first: the short words at the end would break them.
_SENTENCES = tuple((re.compile(pattern), replacement) for pattern, replacement in (
    (r"Chương trình yêu cầu \*\*(\d+) tín chỉ\*\*\.", r"The programme requires **\1 credits**."),
    (r"Số tín chỉ ghi ở mỗi khối là mức tối thiểu\.", "The credits shown for each block are the minimum."),
    (r"(\(\d+ (?:học phần|môn)); cả khối cần tối thiểu (\d+) tín chỉ\)", r"\1; the block needs at least \2 credits)"),
    (r"\*\*Khối ([\w.]+): (\d+) học phần tự chọn\*\*", r"**Block \1: \2 elective courses**"),
    (r"\*\*Khối ([\w.]+): (\d+) học phần bắt buộc\*\*", r"**Block \1: \2 required courses**"),
    (r"\*\*Khối ([\w.]+): (\d+) học phần\*\*", r"**Block \1: \2 courses**"),
    (r"Trợ lý AI đang bận nên chưa viết được câu trả lời; dưới đây là dữ liệu đã tra được:",
     "The AI assistant is busy; here is the data that was found:"),
    (r"Trợ lý AI chưa viết được câu trả lời cho câu này; dưới đây là dữ liệu đã tra được:",
     "Here is the data found in the programme documents:"),
    (r"Chưa tìm được thông tin cho câu này trong dữ liệu tra cứu\.",
     "No information for this question was found in the lookup data."),
    (r"Câu hỏi nằm ngoài phạm vi tra cứu ngành học và chương trình đào tạo HUS\.",
     "This question is outside the scope of the HUS programme and curriculum lookup."),
    (r"Dữ liệu hiện chỉ có chương trình áp dụng từ khóa tuyển sinh 2022, nên mình chưa xác nhận được cho khóa của bạn\.",
     "The data only holds the programme for intakes from 2022, so I cannot confirm it for your cohort."),
    (r"Môn học trước của ([^:\n]+): nguồn không ghi\.", r"Prerequisites of \1: not stated in the source."),
    (r"(?m)^(- \*\*[^\n]+?|[^\n]+?) cần học trước (?=[^\n]*\[\d)", r"\1 requires first: "),
    (r"Phần nội dung môn học là kiến thức tham khảo từ AI\.", f"The course content part is {_NOTICE}"),
    (r"Kiến thức tham khảo từ AI\.", _NOTICE),
    (r"Phần này mình chưa có dữ liệu\.", "I have no data on this part."),
    (r"Không có môn nào tên «([^»\n]+)» trong chương trình ([^.\n]+)\.", r"There is no course named «\1» in the \2 programme."),
    (r"Môn có tên gần giống:", "Courses with similar names:"),
    (r"\(học trước: ", "(prerequisites: "),
    (r"Tổng (\d+) môn là \*\*(\d+) tín chỉ\*\*: ", r"The \1 courses add up to **\2 credits**: "),
    (r"Mã đúng là (\w+ \([^\n]+?\)), không phải (\w+)\.", r"The correct code is \1, not \2."),
    (r"; học trước: ", "; prerequisites: "),
    (r", cần học trước: ", ", requires first: "),
    (r"(?<=prerequisites: )không(?![ \w])|(?<=prerequisites: )không có(?![ \w])", "none"),
    (r", bắt buộc, khối ", ", required, block "),
    (r", tự chọn, khối ", ", elective, block "),
    (r"Ngoại ngữ B1, chọn 1 trong (\d+)\.", r"Foreign language B1: choose 1 of \1."),
    (r"Giáo dục quốc phòng - an ninh, Giáo dục thể chất và Kỹ năng bổ trợ không tính vào tổng tín chỉ chương trình\.",
     "National defence education, physical education and soft skills do not count towards the programme total."),
    (r"(\d+) tín chỉ", r"\1 credits"),
    (r"(\d+) học phần", r"\1 courses"),
))


def render(reply: str, question: str) -> str:
    """The reply with its code-written sentences in English. Source lines keep the shape the page removes."""
    if not wanted(question):
        return reply
    lines = []
    for line in reply.split("\n"):
        if not line.startswith("Nguồn ["):
            for pattern, replacement in _SENTENCES:
                line = pattern.sub(replacement, line)
        lines.append(line)
    return "\n".join(lines)
