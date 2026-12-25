"""Acceptance tests of three v3 fixes, through the whole pipeline with a scripted model.

1. An overview of the programme says its total and that only one of the alternatives is chosen.
2. Data we lack is never told as something the university has not published.
3. A syllabus of another programme is announced, once, near the start.
"""

import itertools
import re

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver

from app.hus.rag_loader import HUSRAGData
from app.schemas.hus import HUSQuestion
from app.services.hus_service import HUSRAGRuntime

CREDITS = {"mathematics": 135, "mathematics_informatics": 132, "computer_science": 129, "data_science": 127}
# Only these two programmes choose one of several V.2 orientations; in the others every V.2 group is taken.
ONE_ORIENTATION = {"mathematics", "mathematics_informatics"}
FRAMEWORK_QUESTION = "Khung chương trình ngành này gồm những khối kiến thức nào?"
NO_TUITION = "Mình chưa có dữ liệu về học phí."
OVERVIEW = ("tra_chuong_trinh", {"kieu": "tong_quan"})


class Model:
    def __init__(self):
        self.replies = []
        self.broken = False

    def bind_tools(self, *_args, **_options):
        return self

    def invoke(self, _messages):
        if self.broken:
            raise TimeoutError
        return self.replies.pop(0)


def call(*calls):
    return AIMessage("", tool_calls=[{"name": n, "args": a, "id": str(i)} for i, (n, a) in enumerate(calls)])


@pytest.fixture(scope="module")
def data():
    return HUSRAGData.load_current()


@pytest.fixture
def ask(data):
    model = Model()
    runtime = HUSRAGRuntime(data, chat_model=model, structured_model=model, checkpointer=MemorySaver(), pipeline="v3")
    versions = dict(data.program_scopes().values())
    accounts = itertools.count()

    def run(major, question, *replies, broken=False):
        model.replies, model.broken = list(replies), broken
        answer = runtime.chat(HUSQuestion(question=question, major=major, version=versions[major],
                                          allow_generated_reference=True), account_id=f"a{next(accounts)}")
        assert not model.replies, "the scripted replies were not all used"
        return answer

    return run


def body(answer):
    """The reply without the source lines and without bold."""
    return re.split(r"(?m)^Nguồn \[", answer.reply)[0].replace("**", "")


# --- 1. the framework of the programme ---------------------------------------

_ONE = r"(?:chọn (?:một|1)(?!\d)|(?:chỉ|một|1) (?:một |1 )?(?:trong|phương án|định hướng)|một trong)"


def says_one_of(text, what):
    """Some line says that one alternative is chosen and names what it is about."""
    return any(re.search(_ONE, line, re.IGNORECASE) and re.search(what, line, re.IGNORECASE)
               for line in text.split("\n"))


def assert_framework(answer, major):
    text = body(answer)
    assert re.search(rf"(?<!\d){CREDITS[major]}\s*(?:tín|TC)", text), f"total credits missing:\n{answer.reply}"
    assert says_one_of(text, r"V\.3|khóa luận"), f"one of the V.3 alternatives is not said:\n{answer.reply}"
    if major in ONE_ORIENTATION:
        assert says_one_of(text, r"V\.2|định hướng"), f"one of the V.2 orientations is not said:\n{answer.reply}"


def flat_list(major):
    """Every block side by side, as if the student had to take all of them. No total, no choice."""
    orientations = {"mathematics": ("V.2.1", "V.2.2", "V.2.3"), "data_science": ("V.2.1", "V.2.2", "V.2.3", "V.2.4")}
    blocks = ["I", "II", "III", "IV", "V.1", *orientations.get(major, ("V.2.1", "V.2.2")), "V.3.1", "V.3.2"]
    return "Chương trình gồm các khối kiến thức sau:\n" + "\n".join(f"- Khối {b}" for b in blocks)


@pytest.mark.parametrize("major", CREDITS)
def test_flat_list_of_blocks_still_gets_total_and_choice(ask, major):
    assert_framework(ask(major, FRAMEWORK_QUESTION, call(OVERVIEW), AIMessage(flat_list(major))), major)


@pytest.mark.parametrize("major", CREDITS)
def test_narrow_total_question_keeps_the_short_answer(ask, major):
    said = f"Chương trình ngành này yêu cầu {CREDITS[major]} tín chỉ."
    answer = ask(major, "ngành này tổng bao nhiêu tín chỉ?", call(OVERVIEW), AIMessage(said))
    text = body(answer)
    assert said.rstrip(".") in text, answer.reply
    assert not re.search(r"V\.\d|Kiến thức chung", text), f"the whole table was added:\n{answer.reply}"
    assert len(text) < 300, answer.reply


@pytest.mark.parametrize("major", CREDITS)
@pytest.mark.parametrize("with_block", [False, True], ids=["flat", "placeholder"])
def test_two_part_question_keeps_the_missing_tuition_sentence(ask, major, with_block):
    said = ("Khung chương trình như sau:\n{{KQ1}}" if with_block else flat_list(major)) + f"\n\n{NO_TUITION}"
    answer = ask(major, "khung chương trình thế nào và học phí bao nhiêu?", call(OVERVIEW), AIMessage(said))
    assert re.search(r"chưa có (?:dữ liệu|thông tin)[^.\n]{0,40}học phí", body(answer), re.IGNORECASE), answer.reply
    assert_framework(answer, major)


# --- 2. missing data is not "not published" ----------------------------------

_NOT_PUBLISHED = re.compile(r"(?:chưa|không)(?: hề| được)? (?:công bố|ban hành|công khai|thông báo)", re.IGNORECASE)


def says_we_lack(text, what):
    missing = r"(?:chưa|không) có (?:dữ liệu|thông tin)"
    return any(re.search(missing, s, re.IGNORECASE) and re.search(what, s, re.IGNORECASE)
               for s in re.split(r"(?<=[.!?])\s+|\n", text))


TEXTBOOK = "Giáo trình bắt buộc là Đại Số Tuyến Tính của Nguyễn Hữu Việt Hưng [KQ1.1]."
CLAIMS = [
    "Đại học Quốc gia Hà Nội chưa công bố mức học phí cụ thể cho môn Đại số tuyến tính 1 (MAT2300).",
    "Hiện nhà trường không công bố học phí của môn này.",
    "Học phí của môn này chưa được công bố.",
]


@pytest.mark.parametrize("claim", CLAIMS)
@pytest.mark.parametrize("claim_first", [False, True], ids=["after", "before"])
def test_unpublished_claim_becomes_missing_data(ask, claim, claim_first):
    said = "\n\n".join([claim, TEXTBOOK] if claim_first else [TEXTBOOK, claim])
    answer = ask("mathematics", "MAT2300 dùng giáo trình gì, học phí bao nhiêu?",
                 call(("noi_dung_mon", {"mon": ["MAT2300"]})), AIMessage(said))
    text = body(answer)
    assert not _NOT_PUBLISHED.search(text), answer.reply
    assert says_we_lack(text, r"học phí"), answer.reply
    assert re.search(r"Giáo trình bắt buộc là Đại Số Tuyến Tính[^\n]*\[1\]", text), answer.reply
    assert re.search(r"(?m)^Nguồn \[1\]:.*Đại số tuyến tính 1", answer.reply), answer.reply


@pytest.mark.parametrize("said, what", [
    ("Trường chưa công bố điểm chuẩn năm nay.", r"điểm chuẩn"),
    (CLAIMS[0], r"học phí"),
])
def test_unpublished_claim_without_a_tool_call(ask, said, what):
    answer = ask("mathematics", f"{what} năm nay thế nào?", AIMessage(said))
    assert not _NOT_PUBLISHED.search(answer.reply), answer.reply
    assert says_we_lack(answer.reply, what), answer.reply
    assert answer.hus_answer.status == "no_information"


# --- 3. a syllabus of another programme --------------------------------------

_NO_OWN = re.compile(r"(?:chưa|không) (?:có|tìm thấy|tìm được)[^.\n]{0,40}đề cương[^.\n]{0,30}riêng", re.IGNORECASE)
BORROWED = [("mathematics", "MAT2302", "Giải tích 1"), ("data_science", "PHI1006", "Triết học Mác - Lênin")]


def assert_announced(answer):
    text = body(answer)
    found = list(_NO_OWN.finditer(text))
    assert len(found) == 1, f"said {len(found)} times:\n{answer.reply}"
    assert found[0].start() < 300, f"not near the start:\n{answer.reply}"
    paragraph = next(p for p in text.split("\n\n") if _NO_OWN.search(p))
    assert re.search(r"Toán[ -]?[Tt]in", paragraph) and "2021" in paragraph, answer.reply


@pytest.mark.parametrize("major, code, name", BORROWED)
@pytest.mark.parametrize("with_block", [False, True], ids=["own_words", "placeholder"])
def test_borrowed_syllabus_is_announced_once(ask, major, code, name, with_block):
    said = f"Môn {name} có các nội dung sau:\n{{{{KQ1}}}}" if with_block else f"Môn {name} học các nội dung chính [KQ1.1]."
    assert_announced(ask(major, f"{name} học những gì?", call(("noi_dung_mon", {"mon": [code]})), AIMessage(said)))


@pytest.mark.parametrize("major, question", [
    ("mathematics", "Giải tích 1 tính điểm thế nào?"),
    ("mathematics", "Giải tích 1 học những gì?"),
    ("data_science", "Triết học Mác - Lênin học những gì?"),
])
def test_borrowed_syllabus_is_announced_without_a_model(ask, major, question):
    answer = ask(major, question, broken=True)
    assert re.search(r"(?m)^Nguồn \[1\]:.*Toán tin \(2021\)", answer.reply), answer.reply
    assert_announced(answer)


@pytest.mark.parametrize("broken", [False, True], ids=["model", "no_model"])
def test_own_syllabus_is_not_announced(ask, broken):
    replies = () if broken else (call(("noi_dung_mon", {"mon": ["MAT2302"]})), AIMessage("Thi cuối kỳ chiếm 60% [KQ1.1]."))
    answer = ask("mathematics_informatics", "Giải tích 1 tính điểm thế nào?", *replies, broken=broken)
    assert "60%" in answer.reply and not _NO_OWN.search(answer.reply), answer.reply
