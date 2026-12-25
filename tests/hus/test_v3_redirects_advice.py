"""Issue 284: personal questions point to the page that answers them. Issue 283: electives for a goal. Offline."""

import json
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver

from app.hus.rag_loader import HUSRAGData
from app.hus.v3 import advice
from app.hus.v3.advice import asks_for_goal
from app.hus.v3.redirects import page_reply
from app.schemas.hus import HUSQuestion
from app.services.hus_service import HUSRAGRuntime


@pytest.mark.parametrize("question", [
    "Điểm GPA của mình là bao nhiêu?", "GPA của em mấy phẩy", "xem bảng điểm của mình ở đâu",
    "diem trung binh tich luy cua toi", "mình được bao nhiêu điểm GPA rồi"])
def test_own_grades_point_to_dashboard_and_profile(question):
    reply = page_reply(question)
    assert "Dashboard" in reply and "Hồ sơ của tôi" in reply


@pytest.mark.parametrize("question", [
    "Kỳ tới mình nên học môn gì?", "học kỳ sau em nên đăng ký môn nào", "gợi ý môn học kỳ tới cho mình",
    "ky toi minh hoc mon gi"])
def test_next_term_points_to_the_recommendation_page(question):
    assert "Gợi ý kỳ tới" in page_reply(question)


def test_english_questions_get_english_replies():
    assert "My profile" in page_reply("What is my GPA?")
    assert "Next semester" in page_reply("What should I take next semester?")


@pytest.mark.parametrize("question", [
    "How is my GPA calculated?",
    "Is my GPA enough for a scholarship?",
    "GPA bao nhiêu thì được làm khóa luận?", "cách tính GPA", "GPA của mình 3.2 thì được làm khóa luận không",
    "điểm môn học máy tính thế nào", "trượt giải tích 1 thì còn học được môn nào kỳ sau",
    "kỳ sau mình học học máy được chưa", "giải tích 1 mấy tín", "khối V.2.2 gồm những môn nào",
    "What GPA do I need to graduate?"])
def test_other_questions_go_the_normal_way(question):
    assert page_reply(question) is None


@pytest.mark.parametrize("question, expected", [
    ("Mình muốn làm AI engineer thì nên chọn các môn tự chọn nào?", True),
    ("định hướng làm web thì học môn tự chọn nào", True),
    ("I want to become a data engineer, which electives should I choose?", True),
    ("khối V.2.2 gồm những môn nào", False), ("có những môn tự chọn nào", False), ("muốn làm AI engineer", False)])
def test_goal_questions(question, expected):
    assert asks_for_goal(question) is expected


class Model:
    def __init__(self):
        self.replies, self.seen = [], []

    def bind_tools(self, *_args, **_options):
        return self

    def invoke(self, messages):
        self.seen.append(messages)
        return self.replies.pop(0)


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
        return answer

    return run


def test_redirect_needs_no_model(ask):
    answer = ask("Điểm GPA của mình là bao nhiêu?")
    assert "Hồ sơ của tôi" in answer.reply


GOAL = "Mình muốn làm AI engineer thì nên chọn các môn tự chọn nào?"


def pick(*courses):
    return AIMessage(json.dumps({"khoi": "V.2.2", "mon": [{"ma": code, "trich": quote} for code, quote in courses]}))


def test_a_selected_group_with_reasons_and_prerequisites(ask):
    answer = ask(GOAL, pick(("MAT3561E", "điều bịa đặt không có trong đề cương"), ("MAT3562E", "thị giác máy tính"),
                            ("MAT3534", "phân cụm dữ liệu"), ("MAT3538", "hệ thống tri thức"), ("MAT9999", "x"),
                            ("MAT3500", "toán rời rạc")))
    body = answer.reply.split("Nguồn [")[0]
    assert body.count("\n- **") == 4 and "12 tín chỉ" in body
    assert all(code in body for code in ("MAT3561E", "MAT3562E", "MAT3534", "MAT3538"))
    assert "MAT9999" not in body and "bịa đặt" not in body and "MAT3542" not in body
    assert "Học trước: MAT3533" in body and "“phân cụm dữ liệu”" in body
    assert body.rstrip().endswith("Việc chọn môn theo mục tiêu là kiến thức tham khảo từ AI.")
    assert "Nguồn [1]" in answer.reply and answer.hus_answer.status == "answered"


def test_too_few_real_courses_goes_the_normal_way(ask):
    answer = ask(GOAL, pick(("MAT3561E", ""), ("MAT9999", "")),
                 AIMessage("", tool_calls=[{"name": "tra_chuong_trinh", "args": {"kieu": "danh_sach", "khoi": ["V.2.2"]},
                                            "id": "1"}]),
                 AIMessage("{{KQ1}}"))
    assert "MAT3542" in answer.reply


def test_the_whole_block_is_still_listed(ask):
    answer = ask("khối V.2.2 gồm những môn nào", AIMessage("", tool_calls=[
        {"name": "tra_chuong_trinh", "args": {"kieu": "danh_sach", "khoi": ["V.2.2"]}, "id": "1"}]), AIMessage("{{KQ1}}"))
    assert answer.reply.split("Nguồn [")[0].count("MAT") >= 13


# Issue 257: these need no model, so the model cannot drop the warning or refuse.


@pytest.mark.parametrize("question", [
    "Vị trí việc làm của chương trình chất lượng cao năm 2019 là gì?",
    "So sánh vị trí việc làm giữa chương trình chuẩn 2015 và chương trình chất lượng cao."])
def test_a_missing_programme_is_said_first_then_the_standard_one(ask, question):
    answer = ask(question)
    assert answer.reply.startswith("Mình chưa có dữ liệu của chương trình")
    assert "chuyên gia" in answer.reply and "Nguồn [1]" in answer.reply


def test_english_question_gets_an_english_answer(ask):
    answer = ask("I want to become an AI engineer, which electives should I choose?",
                 pick(("MAT3561E", ""), ("MAT3562E", "thị giác máy tính"), ("MAT3534", "phân cụm dữ liệu"), ("MAT3538", "")))
    body = answer.reply.split("Nguồn [")[0]
    assert "at least 12 credits" in body and "Prerequisites: MAT3533 (Học máy) and MAT2400" in body
    assert "Thị giác máy tính" in body and "Học trước" not in body and "Khối" not in body
    assert body.rstrip().endswith("AI-generated reference.")


def test_a_long_reason_ends_at_a_whole_word(monkeypatch):
    monkeypatch.setattr(advice, "_content", lambda *_: "đồng dư, " * 40)
    monkeypatch.setattr(advice, "source_for", lambda *_: None)
    reason = advice._reason(SimpleNamespace(major="mathematics"), "MAT3313", "", False)
    assert len(reason) <= 201 and reason.endswith(("đồng dư…", "đồng…"))
