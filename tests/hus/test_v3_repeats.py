"""What a block of code already says is not said again by the model; what the model adds stays."""

import re

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver

from app.hus.rag_loader import HUSRAGData
from app.schemas.hus import HUSQuestion
from app.services.hus_service import HUSRAGRuntime


class Model:
    def __init__(self):
        self.replies = []

    def bind_tools(self, *_args, **_options):
        return self

    def invoke(self, _messages):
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
    version = dict(data.program_scopes().values())["computer_science"]

    def run(question, *replies):
        model.replies = list(replies)
        answer = runtime.chat(HUSQuestion(question=question, major="computer_science", version=version,
                                          allow_generated_reference=True), account_id="a")
        assert not model.replies
        return answer.reply

    return run


CHAIN_QUESTION = "muốn học Học máy thì phải học những môn nào từ đầu?"
CHAIN = ("kiem_tra_hoc_truoc", {"mon_muon_hoc": ["MAT3533"], "ca_chuoi": True})
FAILED_QUESTION = "mình trượt Cơ sở dữ liệu thì có được học Khai phá dữ liệu không?"
FAILED = ("kiem_tra_hoc_truoc", {"mon_muon_hoc": ["MAT3534"], "chua_hoc": ["MAT3507"]})
NAMES = {"MAT2501": "Giải tích 1", "MAT2502": "Giải tích 2", "MAT2323": "Xác suất - Thống kê", "MAT3533": "Học máy"}


def lines_of(reply):
    """The lines a student reads above the sources, without source numbers and bold."""
    text = re.sub(r"[ \t]*\[\d+\]", "", reply.split("Nguồn [")[0]).replace("**", "")
    return [line.strip() for line in text.split("\n") if line.strip()]


def assert_tidy(reply):
    lines = lines_of(reply)
    for line, after in zip(lines, [*lines[1:], ""], strict=True):
        assert not line.endswith(":") or re.match(r"(?:[-*•]|\d+\.) ", after), f"nothing under {line!r}"
        assert not re.fullmatch(r"(?:[-*•]|\d+\.)", line)
    sources = set(re.findall(r"(?m)^Nguồn (\[\d+\])", reply))
    assert sources and set(re.findall(r"\[\d+\]", reply.split("Nguồn [")[0])) <= sources


# The words of the model after (or before) the block of the chain, as seen in the replays of question 7.
@pytest.mark.parametrize("text", [
    "Để học môn Học máy (MAT3533), bạn cần học theo chuỗi 3 môn từ đầu: [KQ1.1]\n\n"
    "1. **MAT2501** — Giải tích 1\n2. **MAT2502** — Giải tích 2\n3. **MAT2323** — Xác suất - Thống kê",
    "Trước khi học Học máy (MAT3533), bạn phải hoàn thành chuỗi 3 môn theo thứ tự sau:\n\n"
    "1. Giải tích 1 (MAT2501) [KQ1.1]\n2. Giải tích 2 (MAT2502)\n3. Xác suất - Thống kê (MAT2323)",
    "1. **MAT2501** — Giải tích 1 (học trước: không ghi) [KQ1.1]\n2. **MAT2502** — Giải tích 2 (học trước: Giải tích 1) [KQ1.1]\n"
    "3. **MAT2323** — Xác suất - Thống kê (học trước: Giải tích 2) [KQ1.1]\n\n"
    "- **MAT3533** — Học máy (học trước: Xác suất - Thống kê hoặc Thống kê ứng dụng (ngoài ngành)) [KQ1.1]",
    "1. **MAT2501** — Giải tích 1 [KQ1.1]\n2. **MAT2502** — Giải tích 2 [KQ1.1]\n3. **MAT2323** — Xác suất - Thống kê [KQ1.1]\n\n"
    "- **MAT3533** — Học máy [KQ1.1]",
    "Trước khi học Học máy (MAT3533), bạn phải đi qua chuỗi 3 môn theo thứ tự sau:\n\n"
    "1. **MAT2501** — Giải tích 1 [KQ1.1]\n2. **MAT2502** — Giải tích 2 (học trước: Giải tích 1) [KQ1.1]\n"
    "3. **MAT2323** — Xác suất - Thống kê (học trước: Giải tích 2) [KQ1.1]",
    "Để học môn Học máy (MAT3533), bạn cần hoàn thành chuỗi môn học trước theo thứ tự sau:\n\n{{KQ1}}",
    "Để học Học máy (MAT3533), bạn cần hoàn thành chuỗi môn học theo thứ tự sau:\n\n"
    "- Giải tích 1 (MAT2501) [KQ1.1]\n- Giải tích 2 (MAT2502)\n- Xác suất - Thống kê (MAT2323)",
])
def test_the_chain_is_listed_once(ask, text):
    reply = ask(CHAIN_QUESTION, call(CHAIN), AIMessage(text))
    lines = lines_of(reply)
    for code, name in NAMES.items():
        own = re.compile(rf"(?:[-*•]|\d+\.) (?:{code}\b|{name}(?! ?\d))")
        assert sum(bool(own.match(line)) for line in lines) == 1, (code, reply)
    assert_tidy(reply)
    assert len(lines) == 6, reply  # heading, three courses, "Sau đó là môn đích:", the target


# The sentence after the verdict block, as seen in the replays of question 5.
@pytest.mark.parametrize("text", [
    "Khai phá dữ liệu (MAT3534) cần học trước Cơ sở dữ liệu và Xác suất - Thống kê, bạn còn thiếu Cơ sở dữ liệu. [KQ1.1]",
    "Môn Khai phá dữ liệu (MAT3534) yêu cầu phải hoàn thành môn Cơ sở dữ liệu (MAT3507) và Xác suất - Thống kê (MAT2323) trước.",
    "Khai phá dữ liệu (MAT3534) cần học trước Cơ sở dữ liệu (MAT3507) và Xác suất - Thống kê (MAT2323); "
    "bạn còn thiếu Cơ sở dữ liệu. [KQ1.1]",
    "Bạn chưa qua môn Cơ sở dữ liệu (MAT3507), nên không thể học môn Khai phá dữ liệu (MAT3534).",
    "Môn Khai phá dữ liệu (MAT3534) cần học trước Cơ sở dữ liệu (MAT3507) và Xác suất - Thống kê (MAT2323), "
    "bạn chưa học hoặc trượt Cơ sở dữ liệu.",
    "Bạn chưa đăng ký được môn Khai phá dữ liệu (MAT3534) vì môn này yêu cầu phải hoàn thành môn Cơ sở dữ liệu "
    "(MAT3507) trước. [KQ1.1]",
])
def test_the_verdict_is_told_once(ask, text):
    reply = ask(FAILED_QUESTION, call(FAILED), AIMessage(text))
    lines = lines_of(reply)
    assert reply.startswith("Chưa được.") and len(lines) == 2, reply  # the verdict and the line of the course
    assert lines[1].startswith("- MAT3534")
    assert_tidy(reply)


@pytest.mark.parametrize("question, tool, text", [
    (FAILED_QUESTION, FAILED, "Khai phá dữ liệu có 3 tín chỉ, còn Cơ sở dữ liệu có 4 tín chỉ."),
    (FAILED_QUESTION, FAILED, "Trong kỳ này bạn vẫn có thể đăng ký Học máy (MAT3533)."),
    (FAILED_QUESTION, FAILED, "Bạn nên học lại Cơ sở dữ liệu ngay kỳ tới để không bị chậm tiến độ."),
    (FAILED_QUESTION, FAILED, "Cơ sở dữ liệu (MAT3507) cần học trước Lập trình cơ bản (MAT2505)."),
    (FAILED_QUESTION, FAILED, "Lưu ý: bạn hỏi lại phòng Đào tạo trước khi đăng ký."),
    (CHAIN_QUESTION, CHAIN, "Cả ba môn đều nặng về tính toán, nên đừng học dồn trong một kỳ."),
    (CHAIN_QUESTION, CHAIN, "Số tín chỉ của từng môn:\n\n1. Giải tích 1 (MAT2501): 4 tín chỉ\n"
     "2. Giải tích 2 (MAT2502): 4 tín chỉ\n3. Xác suất - Thống kê (MAT2323): 4 tín chỉ"),
    (CHAIN_QUESTION, CHAIN, "Cách ôn từng môn:\n\n- Giải tích 1: luyện kỹ đạo hàm và tích phân.\n"
     "- Giải tích 2: ôn tích phân bội.\n- Xác suất - Thống kê: làm nhiều bài tập ước lượng."),
    (CHAIN_QUESTION, CHAIN, "Ngoài chuỗi này bạn nên học thêm:\n\n- Lập trình cơ bản (MAT2505)\n- Cơ sở dữ liệu (MAT3507)"),
    (CHAIN_QUESTION, CHAIN, "Còn Khai phá dữ liệu thì cần thêm Cơ sở dữ liệu (MAT3507)."),
])
def test_what_the_model_adds_stays(ask, question, tool, text):
    facts = ("thong_tin_mon", {"mon": ["MAT2501", "MAT2502", "MAT2323", "MAT3507", "MAT3533", "MAT3534"]})
    reply = ask(question, call(tool, facts), AIMessage(text))
    lines = lines_of(reply)
    for line in lines_of(text):
        assert re.sub(r"^(?:[-*•]|\d+\.) ", "", line) in "\n".join(lines), reply
    assert_tidy(reply)


@pytest.mark.parametrize("facts, text", [
    ({"da_hoc": ["MAT2323"]}, "Môn Học máy (MAT3533) chỉ yêu cầu học trước Xác suất - Thống kê và bạn đã học qua."),
    ({"da_hoc": ["MAT2323"]}, "Bạn đã học được môn Học máy (MAT3533) vì môn này yêu cầu học trước Xác suất - Thống kê "
                              "và bạn đã qua môn này."),
    ({"da_hoc": ["MAT2323"]}, "Môn Học máy yêu cầu học trước Xác suất - Thống kê, và bạn đã đáp ứng đủ các điều kiện này."),
    ({"chua_hoc": ["MAT2323"]}, "Bạn chưa học được môn Học máy (MAT3533) vì còn thiếu môn Xác suất - Thống kê."),
    ({"da_hoc": ["MAT2323"]}, "Bạn đã học đủ môn học trước nên có thể học môn Học máy (MAT3533)."),
    ({"da_hoc": ["MAT2323"]}, "Bạn đã qua Xác suất - Thống kê (MAT2323) nên có thể đăng ký học môn Học máy (MAT3533) được rồi."),
    ({"da_hoc": ["MAT2323"]}, "Bạn có thể đăng ký học môn này được rồi."),
])
def test_more_ways_to_repeat_a_verdict(ask, facts, text):
    tool = ("kiem_tra_hoc_truoc", {"mon_muon_hoc": ["MAT3533"], **facts})
    reply = ask("mình học Học máy được chưa?", call(tool), AIMessage(f"{{{{KQ1}}}}\n\n{text} [KQ1.1]"))
    assert text not in reply and "Học máy cần học trước Xác suất - Thống kê" in reply
    assert_tidy(reply)


@pytest.mark.parametrize("advice", [
    "Bạn nên học lại Giải tích 2 trước khi đăng ký môn này.",
    "Môn này có 3 tín chỉ.",
])
def test_a_sentence_about_this_course_that_says_more_stays(ask, advice):
    tools = [("kiem_tra_hoc_truoc", {"mon_muon_hoc": ["MAT3533"], "da_hoc": ["MAT2323"]}),
             ("thong_tin_mon", {"mon": ["MAT3533", "MAT2502"]})]
    assert advice in ask("mình học Học máy được chưa?", call(*tools), AIMessage(f"{{{{KQ1}}}}\n\n{advice}"))


@pytest.mark.parametrize("more", [
    "Bạn không cần học Xác suất - Thống kê trước Cơ sở dữ liệu.",
    "Bạn vẫn có thể học Cơ sở dữ liệu.",
    "Bạn có thể học Cơ sở dữ liệu trước.",
])
def test_a_sentence_about_another_course_than_the_verdict_stays(ask, more):
    # Not the first sentence: an opening "bạn có thể học ..." against a "Chưa được" rejects the whole text.
    text = f"{{{{KQ1}}}}\n\nKhai phá dữ liệu có 3 tín chỉ. {more}"
    reply = ask("mình trượt csdl thì học khai phá dữ liệu được không",
                call(FAILED, ("thong_tin_mon", {"mon": ["MAT3534"]})), AIMessage(text))
    assert more in reply
