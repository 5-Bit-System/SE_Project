"""A question "I passed or failed X, may I take Y?" gets the verdict of code, whichever tool the model picked."""

import re
from time import perf_counter

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver

from app.hus.rag_loader import HUSRAGData
from app.hus.v3.contracts import Scope
from app.hus.v3.eligibility import asked, gives_verdict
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


def info(*codes):
    return ("thong_tin_mon", {"mon": list(codes)})


def check(targets, **facts):
    return ("kiem_tra_hoc_truoc", {"mon_muon_hoc": targets, **facts})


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


# What Gemini wrote in the replays: a wrong verdict with an invented prerequisite.
WRONG = ("Bạn chưa đủ điều kiện học môn Học máy (MAT3533). [KQ1.1]\n\nMôn Học máy (MAT3533) có điều kiện học trước là "
         "Xác suất - Thống kê (MAT2323) [KQ1.1] và Đại số tuyến tính. Bạn đã qua Xác suất - Thống kê nhưng chưa học "
         "Đại số tuyến tính nên chưa thể đăng ký học môn này.")
YES_WRONG = "Được, bạn cứ đăng ký thoải mái nhé."
VERDICT = re.compile(r"(?m)^(?:Được|Chưa được)\b")


def body(reply):
    return reply.split("Nguồn [")[0]


@pytest.mark.parametrize("question", [
    "mình qua Giải tích 1, Giải tích 2 và Xác suất thống kê rồi, học Học máy được chưa?",
    "Học máy mình học được chưa? Mình qua Giải tích 1, Giải tích 2 và Xác suất thống kê rồi",
    "mình qua xác suất thống kê rồi, học môn đó được chưa?",
    "minh qua gt1 gt2 va xstk roi, hoc may duoc chua",
    "mình học xong xstk r, đăng ký học máy đc ko",
])
def test_passed_courses_give_yes_from_code(ask, question):
    reply = ask(question, call(info("MAT3533")), AIMessage(WRONG))
    assert reply.startswith("Được") and "Đại số tuyến tính" not in reply and "chưa đủ" not in reply
    assert len(VERDICT.findall(body(reply))) == 1 and "Nguồn [1]" in reply


@pytest.mark.parametrize("question, code, missing", [
    ("mình trượt cơ sở dữ liệu thì học khai phá dữ liệu được không", "MAT3534", "Cơ sở dữ liệu"),
    ("Khai phá dữ liệu mình đăng ký được không, mình rớt Cơ sở dữ liệu rồi", "MAT3534", "Cơ sở dữ liệu"),
    ("mình chưa qua xác suất thống kê, có được học học máy không", "MAT3533", "Xác suất - Thống kê"),
    ("minh rot csdl, hoc khai pha du lieu duoc ko", "MAT3534", "Cơ sở dữ liệu"),
    ("mình rớt cơ sở dữ liệu, học môn đó được không?", "MAT3534", "Cơ sở dữ liệu"),
    ("mình qua giải tích 1 nhưng trượt giải tích 2, học xác suất thống kê được chưa", "MAT2323", "Giải tích 2"),
])
def test_missing_course_gives_no_from_code(ask, question, code, missing):
    reply = ask(question, call(info(code)), AIMessage(YES_WRONG))
    assert reply.startswith("Chưa được.") and missing in reply and "thoải mái" not in reply
    assert len(VERDICT.findall(body(reply))) == 1


@pytest.mark.parametrize("question, text", [
    ("mình qua xác suất thống kê rồi, học Học máy được chưa và mấy tín?",
     "Bạn chưa đủ điều kiện. Học máy có 3 tín chỉ [KQ1.1]."),
    ("mình qua xác suất thống kê rồi, học Học máy được chưa và mấy tín?", WRONG),
    ("học máy mấy tín, mình qua xstk rồi thì học được chưa", "Được. Học máy có 3 tín chỉ [KQ1.1]."),
])
def test_asked_credits_stay_with_the_verdict(ask, question, text):
    reply = ask(question, call(info("MAT3533")), AIMessage(text))
    assert reply.startswith("Được") and "3 tín chỉ" in reply and "chưa đủ" not in reply
    assert len(VERDICT.findall(body(reply))) == 1


@pytest.mark.parametrize("question, facts, opening", [
    ("mình qua Giải tích 1, Giải tích 2 và Xác suất thống kê rồi, học Học máy được chưa?",
     {"da_hoc": ["MAT2501", "MAT2502", "MAT2323"]}, "Được"),
    # The failed course comes from an earlier message: the check of the model is the only verdict.
    ("mình qua giải tích 1 và giải tích 2 rồi, học khai phá dữ liệu được chưa", {"chua_hoc": ["MAT3507"]}, "Chưa được."),
])
@pytest.mark.parametrize("text", [WRONG, YES_WRONG, "{{KQ1}}\n\n{{KQ2}}"])
def test_both_tools_give_one_verdict(ask, question, facts, opening, text):
    target = "MAT3533" if "Học máy" in question else "MAT3534"
    reply = ask(question, call(info(target), check([target], **facts)), AIMessage(text))
    assert reply.startswith(opening) and len(VERDICT.findall(body(reply))) == 1
    assert "chưa đủ" not in reply and "thoải mái" not in reply


@pytest.mark.parametrize("replies", [
    [AIMessage("Bạn chưa đủ điều kiện học môn này.")],
    [AIMessage("Được, bạn đủ điều kiện học môn này rồi.")],
    [call(("noi_dung_mon", {"mon": ["MAT3533"]})), AIMessage("Bạn chưa đủ điều kiện học môn này.")],
    [call(("tra_chuong_trinh", {"kieu": "danh_sach", "khoi": ["V.1"]})), AIMessage("Được, bạn đủ điều kiện học.\n\n{{KQ1}}")],
])
def test_without_a_check_the_verdict_of_the_model_is_not_shown(ask, replies):
    reply = ask("mình qua xác suất thống kê rồi, học môn đó được chưa?", *replies)
    assert "đủ điều kiện học" not in reply and not reply.startswith("Được")


@pytest.mark.parametrize("question, tool, text", [
    ("Học máy cần học trước môn nào", info("MAT3533"), "Học máy cần học trước Xác suất - Thống kê. [KQ1.1]"),
    ("học xong Giải tích 1 thì học được môn nào", info("MAT2501"), "Sau Giải tích 1 bạn học được Giải tích 2. [KQ1.1]"),
    ("trượt Cơ sở dữ liệu thì bị chặn môn nào", info("MAT3507"), "Bạn sẽ vướng môn Khai phá dữ liệu. [KQ1.1]"),
    ("môn này học online được không", info("MAT3533"), "Mình chưa có dữ liệu về việc học online của môn này."),
    ("mình qua xác suất thống kê rồi, học máy mấy tín", info("MAT3533"), "Học máy có 3 tín chỉ. [KQ1.1]"),
    ("học máy mấy tín", info("MAT3533"), "Học máy có 3 tín chỉ. [KQ1.1]"),
    ("học máy học gì", ("noi_dung_mon", {"mon": ["MAT3533"]}), "Môn này học về học từ dữ liệu. [KQ1.1]"),
    ("học phí môn học máy bao nhiêu", info("MAT3533"), "Mình chưa có dữ liệu về học phí của môn này."),
    ("mình trượt cơ sở dữ liệu, học lại có mất học phí không", info("MAT3507"), "Mình chưa có dữ liệu về học phí học lại."),
])
def test_other_questions_gain_no_verdict(ask, question, tool, text):
    reply = ask(question, call(tool), AIMessage(text))
    assert not VERDICT.search(body(reply)) and text.split(" [")[0] in reply


def test_the_course_asked_about_is_checked_even_when_the_model_calls_it_not_passed(ask):
    # Seen from Gemini: Mạng máy tính among the courses not passed, and no course to take.
    reply = ask("ltcb mình qua r, học mạng máy tính đc chưa",
                call(check([], da_hoc=["MAT2505"], chua_hoc=["MAT3506"])),
                AIMessage("Môn này không có điều kiện học trước."))
    assert reply.startswith("Được. Mạng máy tính cần học trước Lập trình cơ bản")


def test_no_verdict_about_a_passed_course_when_another_one_was_looked_up(ask):
    # "được chưa" is about Học máy from an earlier message, not about Giải tích 2.
    reply = ask("mình qua Giải tích 1, Giải tích 2 thì học được chưa", call(info("MAT3533")), AIMessage(WRONG))
    assert not VERDICT.search(body(reply)) and "Đại số tuyến tính" not in body(reply)


@pytest.mark.parametrize("tool", [info("MAT3533"), check([], da_hoc=["MAT2501", "MAT2502"])])
def test_a_list_of_passed_courses_does_not_end_in_the_wanted_one(ask, tool):
    # Asked after a question about Học máy: Giải tích 2 was passed, and nobody checked Học máy.
    reply = ask("mình qua Giải tích 1, Giải tích 2 thì học được chưa", call(tool), AIMessage("Được bạn nhé."))
    assert "Được" not in body(reply)


@pytest.mark.parametrize("said", [
    "Được bạn nhé.", "Được nha bạn, bạn cứ đăng ký.", "Bạn đăng ký được nhé.", "Bạn học được môn này.", "Có, bạn học được.",
    "Chưa đâu bạn.", "Chưa đủ bạn nhé."])
def test_every_way_to_say_yes_or_no_needs_a_check(said):
    assert gives_verdict(said)
    assert not gives_verdict("Mình chưa có dữ liệu về học phí của môn này.")


@pytest.mark.parametrize("question, opening", [
    ("mình qua gt1 gt2 xstk rồi muốn học học máy, có được không", "Được."),
    ("mình trượt xstk rồi, giờ muốn học học máy, được không?", "Chưa được."),
    ("mình trượt xác suất thống kê, vẫn đăng ký học máy được chứ?", "Chưa được."),
    ("mình qua xstk rồi học học máy được chưa, có cần Giải tích 1 nữa không?", "Được."),
])
def test_more_ways_to_ask(ask, question, opening):
    text = "Chưa được bạn nhé." if opening == "Được." else "Được bạn nhé."
    reply = ask(question, call(info("MAT3533")), AIMessage(text))
    assert reply.startswith(f"{opening} Học máy cần học trước Xác suất - Thống kê")


def test_the_credits_asked_beside_a_verdict_are_shown_when_the_model_forgets_them(ask):
    reply = ask("mình qua xstk rồi học học máy được chưa, mấy tín?", call(info("MAT3533")), AIMessage("Được bạn nhé. {{KQ1}}"))
    assert len(VERDICT.findall(body(reply))) == 1 and "3 tín chỉ" in body(reply)


def test_a_long_question_is_read_quickly(data):
    version = dict(data.program_scopes().values())["computer_science"]
    question = ("Chào ad, em K68, kỳ trước em trượt Cơ sở dữ liệu nhưng đã qua Xác suất thống kê và Lập trình cơ bản, "
                "kỳ này em muốn học Khai phá dữ liệu có được không ạ, " + "em cảm ơn ad nhiều lắm, " * 20)
    scope = Scope(data, None, "computer_science", version, question)
    asked(scope)
    started = perf_counter()
    assert asked(scope) == {"mon_muon_hoc": ["MAT3534"], "da_hoc": ["MAT2323", "MAT2505"], "chua_hoc": ["MAT3507"]}
    assert perf_counter() - started < 5  # it took over ten seconds


def test_a_second_question_with_co_can_does_not_turn_the_verdict_into_yes(ask):
    reply = ask("mình trượt csdl thì học khai phá dữ liệu được không, csdl có cần xstk không?",
                call(check(["MAT3534"], chua_hoc=["MAT3507"])), AIMessage("{{KQ1}}"))
    assert reply.startswith("Chưa được. Khai phá dữ liệu cần học trước")
    needs = ask("học máy có cần học xstk trước không", call(check(["MAT3533"], chua_hoc=["MAT2323"])), AIMessage("{{KQ1}}"))
    assert needs.startswith("Có. Học máy cần học trước Xác suất - Thống kê")
