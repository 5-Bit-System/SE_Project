"""Issue 281: the total of several courses is added by code. Issue 282: a code typed with or without the final E."""

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver

from app.hus.rag_loader import HUSRAGData
from app.schemas.hus import HUSQuestion
from app.services.hus_service import HUSRAGRuntime


class Model:
    def __init__(self):
        self.replies, self.asked = [], []

    def bind_tools(self, *_args, **_options):
        return self

    def invoke(self, messages):
        self.asked.append(messages[-1].content)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def look_up(*codes):
    return AIMessage("", tool_calls=[{"name": "thong_tin_mon", "args": {"mon": list(codes)}, "id": "0"}])


@pytest.fixture(scope="module")
def data():
    return HUSRAGData.load_current()


@pytest.fixture
def ask(data):
    model = Model()
    runtime = HUSRAGRuntime(data, chat_model=model, structured_model=model, checkpointer=MemorySaver(), pipeline="v3")
    version = dict(data.program_scopes().values())["computer_science"]

    def run(question, *replies):
        model.replies, model.asked = list(replies), []
        answer = runtime.chat(HUSQuestion(question=question, major="computer_science", version=version,
                                          allow_generated_reference=True), account_id="a")
        assert not model.replies
        return answer

    run.model = model
    return run


TWO = ("Giải tích 1 và Giải tích 2 cộng lại bao nhiêu tín?", ("MAT2501", "MAT2502"), 8)
THREE = ("Cơ sở dữ liệu, Mạng máy tính và Cấu trúc dữ liệu tổng cộng bao nhiêu tín chỉ?",
         ("MAT3507", "MAT3506", "MAT3514"), 11)


@pytest.mark.parametrize("question, codes, total", [TWO, THREE])
@pytest.mark.parametrize("words", ["Bạn xem từng môn bên dưới nhé.\n\n{{{{KQ1}}}}", "Tổng cộng là **{total} tín chỉ** [KQ1.1].",
                                   "Các môn này là {total} tín chỉ."])
def test_total_is_told_once_with_sources(ask, question, codes, total, words):
    reply = ask(question, look_up(*codes), AIMessage(words.format(total=total))).reply
    assert reply.count(f"{total} tín chỉ") == 1 and "Nguồn [1]" in reply and "chưa viết được" not in reply


@pytest.mark.parametrize("wrong", ["Tổng cộng là 10 tín chỉ.", "Tổng cộng là 4 tín chỉ.", "Hai môn này là 9 tín chỉ."])
def test_wrong_total_is_blocked(ask, wrong):
    reply = ask(TWO[0], look_up(*TWO[1]), AIMessage(wrong)).reply
    assert wrong.rstrip(".") not in reply and "8 tín chỉ" in reply


def test_total_of_the_courses_just_listed(ask):
    ask(THREE[0], look_up(*THREE[1]), AIMessage("{{KQ1}}"))
    reply = ask("tổng 3 môn đó là bao nhiêu tín chỉ?", look_up(*THREE[1]), AIMessage("Tổng là 11 tín chỉ.")).reply
    assert "11 tín chỉ" in reply and "Nguồn [1]" in reply and "chưa viết được" not in reply


def test_no_total_when_a_course_was_not_looked_up(ask):
    reply = ask(THREE[0], look_up("MAT3507", "MAT3506"), AIMessage("Tổng cộng là 7 tín chỉ.")).reply
    assert "Tổng" not in reply


def test_no_total_for_one_course(ask):
    assert "Tổng" not in ask("Học máy tổng cộng mấy tín?", look_up("MAT3533"), AIMessage("Học máy có 3 tín chỉ.")).reply


@pytest.mark.parametrize("question, typed, real", [
    ("mat3533e / mat3533e là môn gì", "MAT3533E", "MAT3533"),
    ("MAT3550 là môn gì?", "MAT3550", "MAT3550E"),
    ("MAT1206 mấy tín chỉ?", "MAT1206", "MAT1206E")])
def test_code_with_or_without_e_is_the_course_of_the_programme(ask, question, typed, real):
    reply = ask(question, look_up(real), AIMessage(f"Mã {real} có 3 tín chỉ.")).reply
    assert reply.startswith(f"Mã đúng là {real}") and f"không phải {typed}" in reply and "ngoài phạm vi" not in reply
    assert all(typed not in said.upper().split() for said in ask.model.asked[:1])


def test_corrected_code_without_the_model(ask):
    reply = ask("MAT3550 mấy tín chỉ?", RuntimeError("x")).reply
    assert "MAT3550E" in reply and "3 tín chỉ" in reply


def test_unknown_code_is_not_guessed(ask):
    answer = ask("MAT9999 là môn gì?", look_up("MAT9999"), AIMessage("Mình không có môn mã MAT9999."))
    assert "Mã đúng" not in answer.reply and "MAT9999" in answer.reply


def test_code_of_another_programme_named_in_the_question_stays(data):
    from app.hus.citations import CitationResolver
    from app.hus.v3.contracts import Scope
    from app.hus.v3.tools_courses import with_real_codes

    version = dict(data.program_scopes().values())["computer_science"]
    scope = Scope(data, CitationResolver(data), "computer_science", version, "")
    asked = "MAT3561 của ngành Toán Tin mấy tín?"
    assert with_real_codes(asked, scope) == (asked, "")


def test_total_is_not_followed_by_the_same_courses_again(ask):
    said = ("Tổng là 11 tín chỉ, gồm:\n- Cơ sở dữ liệu (MAT3507): 4 tín chỉ [KQ1.1]\n"
            "- Mạng máy tính (MAT3506): 3 tín chỉ [KQ1.2]\n- Cấu trúc dữ liệu và thuật toán (MAT3514): 4 tín chỉ\n\nDữ liệu cần:\n"
            "Bạn đăng ký theo thứ tự nào cũng được xem thêm nhé.")
    reply = ask(THREE[0], look_up(*THREE[1]), AIMessage(said)).reply
    assert reply.count("(MAT3506)") == 1 and "gồm:" not in reply and "xem thêm" in reply


# --- the same two things asked in English (issue 285) ---

def test_total_in_english(ask):
    answer = ask("How many credits in total are Giải tích 1 and Giải tích 2?", look_up("MAT2501", "MAT2502"),
                 AIMessage("Giải tích 1 has 4 credits and Giải tích 2 has 4 credits, so they have 8 credits in total."))
    assert answer.reply.startswith("The 2 courses add up to **8 credits**: Giải tích 1 (MAT2501) 4 credits")
    assert "Nguồn [2]" in answer.reply
    assert answer.reply.count("8 credits") == 1  # the model's sentence would only say it again


def test_wrong_total_in_english_is_not_shown(ask):
    wrong = AIMessage("Together they are 9 credits in total.")
    answer = ask("How many credits in total are Giải tích 1 and Giải tích 2?", look_up("MAT2501", "MAT2502"), wrong)
    assert "9 credits" not in answer.reply and "**8 credits**" in answer.reply


def test_mended_code_in_english(ask):
    answer = ask("What is the course MAT3550 about, how many credits?", look_up("MAT3550E"), AIMessage("{{KQ1}}"))
    assert answer.reply.startswith("The correct code is MAT3550E (") and "not MAT3550." in answer.reply
