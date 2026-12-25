"""v2 Lookup: flag checks and graph wiring, offline."""

import threading
from concurrent.futures import ThreadPoolExecutor, wait
from types import SimpleNamespace

import pytest
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.memory import MemorySaver

from app.hus.rag_loader import HUSRAGData
from app.hus.v2 import evidence, model_call, workflow
from app.hus.v2.contracts import (
    AI_KNOWLEDGE_NOTICE,
    EvidenceAnswer,
    FlagPart,
    KnowledgeAnswer,
    QuestionFlag,
)
from app.hus.v2.direct import plain_course_question
from app.hus.v2.flagging import flag_question, keyword_flag
from app.hus.v2.series import expand_short_names, find_series, settled_course
from app.hus.v2.table_answer import BUSY, TableAnswer
from app.hus.v2.workflow import OLDER_COHORT, _older_cohort, _unflagged_reply
from app.schemas.hus import HUSQuestion
from app.services import hus_service
from app.services.hus_service import HUSRAGRuntime

MAJOR, VERSION = "computer_science", "QD3568-2023"


class FakeModel:
    def __init__(self, **outputs):
        self.outputs, self.calls, self.prompts = outputs, [], []

    def with_structured_output(self, schema):
        def call(prompt):
            self.calls.append(schema.__name__)
            self.prompts.append(prompt.to_string())
            out = self.outputs[schema.__name__]
            if isinstance(out, Exception):
                raise out
            return out
        return RunnableLambda(call)


@pytest.fixture(scope="module")
def data():
    return HUSRAGData.load_current()


@pytest.fixture
def no_briefs(monkeypatch):
    """Courses without a brief written in advance, so the answer comes from the model."""
    monkeypatch.setattr(evidence, "brief_for", lambda code: None)


def flag(dataset, intent, **kw):
    return QuestionFlag(dataset=dataset, intent=intent, standalone_question=kw.pop("q", "câu hỏi"), **kw)


def ask(data, model, *questions):
    runtime = HUSRAGRuntime(data, chat_model=model, structured_model=model, checkpointer=MemorySaver(), pipeline="v2")
    return [runtime.chat(HUSQuestion(question=q, major=MAJOR, allow_generated_reference=True), account_id="a")
            for q in questions][-1]


def run_flag(data, out, question="câu hỏi"):
    return flag_question(FakeModel(QuestionFlag=out), question=question, major=MAJOR, version=VERSION, history=[],
                         courses=data.f2_courses(major=MAJOR, version=VERSION),
                         groups=data.f2_group_rules(major=MAJOR, version=VERSION))


def test_intent_decides_the_dataset():
    assert flag("f2", "how_to_study").dataset == "f3"
    assert flag("clarify", "credits").intent == "none"
    with pytest.raises(ValueError):
        flag("f1", "none")


def test_made_up_codes_and_groups_are_dropped(data):
    got = run_flag(data, flag("f2", "course_list", group_key="IX"))
    assert (got.dataset, got.group_key) == ("f2", None)
    got = run_flag(data, flag("f3", "course_content", course_codes=["MAT9999"]))
    assert got.dataset == "clarify" and got.reason
    typed = run_flag(data, flag("f3", "course_content", course_codes=["MAT9999"]), "MAT9999 học gì")
    assert typed.course_codes == ["MAT9999"]  # the answer step says it does not exist


def test_required_list_costs_one_call(data):
    model = FakeModel(QuestionFlag=flag("f2", "course_list", course_type="required"))
    reply = ask(data, model, "kiến thức bắt buộc gồm những môn gì")
    assert model.calls == ["QuestionFlag"]
    assert reply.hus_answer.status == "answered" and reply.hus_answer.dataset == "f2"
    required = {c.course_code for c in data.f2_courses(major=MAJOR, version=VERSION)
                if c.membership["course_type"] == "required"}
    optional = {c.course_code for c in data.f2_courses(major=MAJOR, version=VERSION)
                if c.membership["course_type"] == "elective" and c.membership["course_group"] != "V.3.2"}
    assert all(code in reply.reply for code in required) and not any(code in reply.reply for code in optional)


def test_greeting_and_other_major_need_no_call(data):
    model = FakeModel()
    assert ask(data, model, "chào").mode == "basic_chat"
    assert ask(data, model, "ngành khoa học dữ liệu có mấy tín chỉ").hus_answer.diagnostic.code == "scope_conflict"
    assert model.calls == []


def test_f3_uses_ai_knowledge_only_without_data(data, no_briefs):
    chosen = flag("f3", "course_content", course_codes=["MAT4080"])
    model = FakeModel(QuestionFlag=chosen, EvidenceAnswer=EvidenceAnswer(verdict="enough", summary="Đọc", summary_sources=[1]))
    assert ask(data, model, "khóa luận học những gì").generation_mode == "grounded_llm"
    assert model.calls == ["EvidenceAnswer"]  # the wording is plain enough to need no flagging call
    model = FakeModel(QuestionFlag=chosen, EvidenceAnswer=EvidenceAnswer(verdict="none"),
                      KnowledgeAnswer=KnowledgeAnswer(can_answer=True, summary="Chọn đề tài sớm."))
    reply = ask(data, model, "khóa luận học những gì")
    assert reply.generation_mode == "ai_knowledge" and AI_KNOWLEDGE_NOTICE in reply.reply
    assert reply.hus_answer.citations == []


def test_history_reaches_the_flag_step(data):
    model = FakeModel(QuestionFlag=flag("f2", "course_info", course_codes=["MAT3533"]))
    ask(data, model, "học máy", "nó có đáng học không")
    assert "môn đang nói tới: MAT3533" in model.prompts[-1]


def test_model_failure_falls_back_to_keywords(data):
    model = FakeModel(QuestionFlag=RuntimeError("quota"))
    reply = ask(data, model, "MAT3533 có bao nhiêu tín chỉ")
    assert reply.hus_answer.status == "answered" and reply.hus_answer.dataset == "f2"
    assert keyword_flag({"route": "f2", "field": "credits", "course_code": "MAT3533"}, "x").intent == "credits"


# --- Course series ---------------------------------------------------------------------------


@pytest.mark.parametrize(("major", "question", "name"), [
    ("computer_science", "giải tích mấy tín chỉ", "Giải tích"),
    ("computer_science", "giai tich hoc ra sao", "Giải tích"),
    ("computer_science", "giải tích 3 học ra sao", None),
    ("computer_science", "giải tích 1 và 2 khác nhau thế nào", None),
    ("computer_science", "giải tích số học gì", None),
    ("mathematics", "giải tích số học gì", "Giải tích số"),
    ("mathematics", "giải tích hàm học gì", None),
    ("mathematics", "ĐSTT cần học trước gì", "Đại số tuyến tính"),
    ("computer_science", "ĐSTT cần học trước gì", None),
    ("mathematics", "xác suất học thế nào", "Xác suất"),
    ("computer_science", "học máy khó không", None),
])
def test_a_series_is_a_name_typed_without_its_number(data, major, question, name):
    from app.hus.course_aliases import DEFAULT_MAJOR_ALIASES, resolve_course_details
    from app.hus.text_utils import COURSE_FIELD_TERMS

    version = next(v for m, v in data.program_scopes().values() if m == major)
    courses = data.f2_courses(major=major, version=version)
    hints = resolve_course_details(
        question, courses, major_aliases=DEFAULT_MAJOR_ALIASES, field_terms=COURSE_FIELD_TERMS)
    found = find_series(question, courses, hints)
    assert (found.name if found else None) == name


def test_the_conversation_settles_a_series(data):
    series = find_series("giải tích", data.f2_courses(major=MAJOR, version=VERSION))
    assert series.codes == ["MAT2501", "MAT2502", "MAT2503"]
    assert settled_course(series, [("user", "giải tích 3 mấy tín")], None) == "MAT2503"
    assert settled_course(series, [("assistant", "(môn đang nói tới: MAT2502) cần Giải tích 1")], None) == "MAT2502"
    assert settled_course(series, [("assistant", "Có Giải tích 1, Giải tích 2, Giải tích 3")], None) is None
    assert settled_course(series, [], "MAT2501") == "MAT2501"


def test_a_series_shows_every_course_instead_of_picking_one(data, no_briefs):
    model = FakeModel(QuestionFlag=flag("f2", "credits", course_codes=["MAT2501"]))
    reply = ask(data, model, "giải tích mấy tín chỉ")
    assert all(code in reply.reply for code in ("MAT2501", "MAT2502", "MAT2503"))
    model = FakeModel(QuestionFlag=flag("f3", "how_to_study", course_codes=["MAT2501"]))
    reply = ask(data, model, "giải tích học ra sao")
    assert reply.hus_answer.status == "needs_clarification" and model.calls == ["QuestionFlag"]
    assert "Giải tích 3" in reply.reply and "xem kỹ môn nào" in reply.reply


# --- Two requests in one question ------------------------------------------------------------


def second(dataset, intent, **kw):
    return FlagPart(dataset=dataset, intent=intent, standalone_question=kw.pop("q", "ý hai"), **kw)


def test_two_requests_are_both_answered(data, no_briefs):
    model = FakeModel(
        QuestionFlag=flag("f2", "prerequisites", course_codes=["MAT2503"],
                          second=second("f3", "how_to_study", course_codes=["MAT2503"])),
        KnowledgeAnswer=KnowledgeAnswer(can_answer=True, summary="Luyện xét hội tụ."))
    reply = ask(data, model, "giải tích 3 cần học trước môn gì, ôn thế nào cho tốt")
    assert reply.reply.index("## Môn cần học trước") < reply.reply.index("## Cách học")
    assert "MAT2502" in reply.reply and "Luyện xét hội tụ" in reply.reply
    assert sorted(model.calls) == ["KnowledgeAnswer", "QuestionFlag"]
    assert reply.hus_answer.status == "answered" and reply.generation_mode == "ai_knowledge"
    assert reply.hus_answer.facts["course_code"] == "MAT2503"


def test_citations_of_the_second_request_are_renumbered(data):
    model = FakeModel(QuestionFlag=flag("f2", "program_credits",
                                        second=second("f2", "credits", course_codes=["MAT3533"])))
    reply = ask(data, model, "ngành bao nhiêu tín, học máy mấy tín")
    assert [c.citation_id for c in reply.hus_answer.citations] == ["1", "2"]
    assert "tín chỉ [2]" in reply.reply and "Nguồn [2]" in reply.reply


@pytest.mark.parametrize("first_out", [True, False])
def test_a_request_out_of_scope_does_not_block_the_other(data, first_out):
    good, bad = ("f2", "credits", ["MAT3533"]), ("out_of_scope", "none", [])
    a, b = (bad, good) if first_out else (good, bad)
    model = FakeModel(QuestionFlag=flag(a[0], a[1], course_codes=a[2],
                                        second=second(b[0], b[1], course_codes=b[2])))
    reply = ask(data, model, "học máy mấy tín, học phí bao nhiêu")
    assert reply.hus_answer.status == "answered" and reply.hus_answer.dataset == "f2"
    assert reply.reply.index("3 tín chỉ") < reply.reply.index("ngoài phạm vi")


def test_a_second_request_that_is_not_one_is_dropped(data):
    same = dict(course_codes=["MAT3533"])
    got = run_flag(data, flag("f3", "course_content", second=second("f3", "course_objectives", **same), **same))
    assert (got.intent, got.second) == ("course_content", None)
    got = run_flag(data, flag("f2", "credits", second=second("f2", "prerequisites", **same), **same))
    assert (got.intent, got.second) == ("course_info", None)
    got = run_flag(data, flag("f2", "credits", second=second("f2", "credits", **same), **same))
    assert got.second is None
    broken = QuestionFlag.model_validate({"dataset": "f2", "intent": "credits", "standalone_question": "x",
                                          "second": {"dataset": "f3", "intent": "none", "standalone_question": "y"}})
    assert broken.second is None and broken.intent == "credits"


def test_a_third_request_is_mentioned(data):
    model = FakeModel(QuestionFlag=flag("f2", "program_credits", has_more=True))
    assert "Mình mới trả lời phần: tổng số tín chỉ của ngành. Câu hỏi còn ý khác" in ask(data, model, "x").reply


def test_course_info_names_credits_block_and_prerequisites(data):
    model = FakeModel(QuestionFlag=flag("f2", "course_info", course_codes=["MAT2503"]))
    reply = ask(data, model, "thông tin giải tích 3").reply
    assert "**Số tín chỉ:** 2" in reply and "**Thuộc khối:**" in reply and "MAT2502" in reply


def test_a_full_house_asks_to_send_again(data, monkeypatch):
    from app.services import hus_service

    monkeypatch.setattr(hus_service, "TURN_WAIT_SECONDS", 0.01)
    model = FakeModel(QuestionFlag=flag("f2", "program_credits"))
    runtime = HUSRAGRuntime(data, chat_model=model, structured_model=model, checkpointer=MemorySaver(), pipeline="v2")
    for _ in range(hus_service.MAX_TURNS_AT_ONCE):
        runtime._turns.acquire()
    reply = runtime.chat(HUSQuestion(question="x", major=MAJOR), account_id="a")
    assert reply.hus_answer.diagnostic.code == "busy" and model.calls == []
    runtime._turns.release()
    assert runtime.chat(HUSQuestion(question="x", major=MAJOR), account_id="a").hus_answer.status == "answered"
    assert runtime._turns.acquire(blocking=False)  # the turn was given back


def flag_prompt(model):
    return next(p for p in reversed(model.prompts) if "Câu hỏi cần gắn cờ" in p)


def test_a_short_reply_completes_the_question_we_asked_back(data):
    model = FakeModel(QuestionFlag=flag("f3", "course_content", course_codes=["MAT2501"]))
    ask(data, model, "giải tích học những gì", "số 2")
    assert "giải tích học những gì (ý là môn Giải tích 2)" in flag_prompt(model)
    model = FakeModel(QuestionFlag=flag("f3", "how_to_study"))
    ask(data, model, "học thế nào cho tốt", "học máy")
    assert "học thế nào cho tốt (ý là môn Học máy)" in flag_prompt(model)
    ask(data, model, "học thế nào cho tốt", "khung chương trình")
    assert "ý là môn" not in flag_prompt(model)


def test_source_lines_come_last_so_the_page_can_hide_them(data):
    model = FakeModel(QuestionFlag=flag("f2", "credits", course_codes=["MAT3533"], has_more=True,
                                        second=second("out_of_scope", "none", q="Học phí bao nhiêu?")))
    reply = ask(data, model, "học máy mấy tín, học phí").reply
    assert "“Học phí bao nhiêu?” nằm ngoài phạm vi" in reply
    assert reply.split("\n\n")[-1].startswith("Nguồn [1]:") and "xét tiên quyết" not in reply


def test_credits_of_a_series_are_one_line_each(data):
    model = FakeModel(QuestionFlag=flag("f2", "credits"))
    reply = ask(data, model, "giải tích mấy tín chỉ").reply
    assert reply.startswith("Giải tích gồm 3 môn:\n\n- **MAT2501 — Giải tích 1:** 4 tín chỉ [1]\n")
    assert "[3]" in reply and "###" not in reply


@pytest.mark.parametrize("question", ["bạn làm được gì", "bạn có thể giúp gì cho mình", "bot trả lời được những câu hỏi nào"])
def test_asking_what_the_bot_does_needs_no_call(data, question):
    model = FakeModel()
    reply = ask(data, model, question)
    assert reply.mode == "basic_chat" and "môn cần học trước" in reply.reply and model.calls == []


def test_course_questions_are_not_about_the_bot(data):
    model = FakeModel(QuestionFlag=flag("f3", "course_content", course_codes=["MAT3533"]))
    ask(data, model, "học máy làm được gì")
    assert model.calls[0] == "QuestionFlag"


def test_a_reply_naming_all_or_the_next_course_is_completed(data):
    model = FakeModel(QuestionFlag=flag("f3", "course_content", course_codes=["MAT2501"]))
    ask(data, model, "giải tích học những gì", "cả 3 môn")
    assert "(ý là các môn Giải tích 1, Giải tích 2, Giải tích 3)" in flag_prompt(model)
    model = FakeModel()
    reply = ask(data, model, "giải tích 2 cần học gì trước", "còn 1")
    assert "MAT2501" in reply.reply and model.calls == []


def table_answer(**values):
    return TableAnswer(**{"kind": "explain", "summary": "Bạn xem các môn sau.", **values})


def test_the_table_answer_may_not_invent_a_number(data):
    model = FakeModel(QuestionFlag=flag("f2", "table_question"),
                      TableAnswer=table_answer(summary="Bạn cần 987 tín chỉ.", course_codes=["MAT3533"]))
    reply = ask(data, model, "cần bao nhiêu tín")
    assert "987" not in reply.reply and "MAT3533" in reply.reply
    assert model.calls.count("TableAnswer") == 2


def test_the_total_is_added_by_code_only_when_asked(data):
    codes = ["MAT3507", "MAT3514"]
    for wanted in (True, False):
        model = FakeModel(QuestionFlag=flag("f2", "table_question"),
                          TableAnswer=table_answer(summary="Hai môn đó đây.", course_codes=codes, show_total=wanted))
        assert ("**2 học phần, tổng 8 tín chỉ:**" in ask(data, model, "tổng 2 môn đó mấy tín").reply) is wanted


def test_difficulty_is_said_to_be_unrated_and_exams_are_refused(data):
    model = FakeModel(QuestionFlag=flag("f3", "course_content", course_codes=["MAT3533"]), EvidenceAnswer=EvidenceAnswer(
        verdict="enough", summary="Môn học dựa trên dữ liệu và mô hình.", summary_sources=[1]))
    assert "không có đánh giá môn này khó hay dễ" in ask(data, model, "học máy khó k").reply
    model = FakeModel(QuestionFlag=flag("f3", "course_content", course_codes=["MAT3533"]))
    assert "đề thi" in ask(data, model, "thi học máy có khó ko").reply and model.calls == ["QuestionFlag"]


class Hanging:
    """A model that never replies in time."""

    def __init__(self):
        self.calls, self.release = [], threading.Event()

    def with_structured_output(self, schema):
        def invoke(prompt):
            self.calls.append(schema.__name__)
            self.release.wait(5)
            raise RuntimeError("released")
        return RunnableLambda(invoke)


def test_a_hanging_model_call_ends_at_the_deadline_without_a_second_request(monkeypatch):
    monkeypatch.setattr(model_call, "ANSWER_SECONDS", 0.05)
    model = Hanging()
    try:
        with pytest.raises(TimeoutError):
            model_call.ask_model(model, TableAnswer, "p")
        assert model.calls == ["TableAnswer"]
    finally:
        model.release.set()


def test_nothing_is_sent_once_the_turn_is_out_of_time():
    model = Hanging()
    with model_call.turn_budget(0), pytest.raises(TimeoutError):
        model_call.ask_model(model, TableAnswer, "p")
    assert model.calls == []


class FakeClock:
    """Time for model_call that only moves when a test moves it, so a busy machine changes nothing.

    The graph, its pool threads and the model pool are the real ones; only the clock and the wait are not.
    """

    def __init__(self, monkeypatch, *, hanging=1):
        self.now, self.limits, self._lock = 100.0, [], threading.Lock()
        self._all_waiting = threading.Barrier(hanging)
        monkeypatch.setattr(model_call, "time", SimpleNamespace(monotonic=lambda: self.now))
        monkeypatch.setattr(model_call, "wait", self._wait)

    def _wait(self, futures, timeout):
        """`wait` in fake time: a call that raises NeverReplies uses up its whole limit."""
        with self._lock:
            self.limits.append(timeout)
            deadline = self.now + timeout
        done = wait(futures, timeout=60)  # real time, only so that a broken test cannot hang
        assert not done.not_done
        if not isinstance(futures[0].exception(), NeverReplies):
            return done
        self._all_waiting.wait(60)  # parts asked at the same time also wait at the same time
        with self._lock:
            self.now = max(self.now, deadline)
        return SimpleNamespace(done=set(), not_done=set(futures))


class NeverReplies(Exception):
    pass


class SlowFlagThenNoReply:
    """The flag call takes `flag_seconds` of fake time; no answer call ever replies."""

    def __init__(self, clock, chosen, flag_seconds):
        self.clock, self.chosen, self.flag_seconds, self.calls = clock, chosen, flag_seconds, []

    def with_structured_output(self, schema):
        def invoke(prompt):
            self.calls.append(schema.__name__)
            if schema is not QuestionFlag:
                raise NeverReplies
            self.clock.now += self.flag_seconds
            return self.chosen
        return RunnableLambda(invoke)


def how_to_study(two_parts):
    return flag("f3", "how_to_study", course_codes=["MAT2503"],
                second=second("f3", "how_to_study", course_codes=["MAT3533"]) if two_parts else None)


@pytest.mark.parametrize("two_parts", [False, True])
def test_the_turn_budget_reaches_every_node_and_pool_thread(data, no_briefs, monkeypatch, two_parts):
    """The flag call spends most of the turn; the answer calls only get what is left."""
    monkeypatch.setattr(model_call, "TURN_SECONDS", 3.0)
    monkeypatch.setattr(model_call, "ANSWER_SECONDS", 30.0)
    parts = 2 if two_parts else 1
    clock = FakeClock(monkeypatch, hanging=parts)
    model, began = SlowFlagThenNoReply(clock, how_to_study(two_parts), flag_seconds=1.0), clock.now
    reply = ask(data, model, "so sánh cách tiếp cận hai thứ này giúp mình")
    assert model.calls == ["QuestionFlag"] + ["KnowledgeAnswer"] * parts
    assert clock.limits == [3.0] + [2.0] * parts  # 30.0 where a node or a thread lost the budget
    assert clock.now - began == 3.0 and reply.reply


@pytest.mark.parametrize("late", [3.0, 4.5])
@pytest.mark.parametrize("two_parts", [False, True])
def test_a_turn_that_runs_out_before_its_first_call_asks_no_model_and_still_replies(
        data, no_briefs, monkeypatch, two_parts, late):
    """A busy machine can use up the turn in our own code, before the flag call."""
    monkeypatch.setattr(model_call, "TURN_SECONDS", 3.0)
    clock = FakeClock(monkeypatch)
    model = SlowFlagThenNoReply(clock, how_to_study(two_parts), flag_seconds=1.0)

    def late_flag_question(*args, **kwargs):
        clock.now += late
        return flag_question(*args, **kwargs)

    monkeypatch.setattr(workflow, "flag_question", late_flag_question)
    reply = ask(data, model, "so sánh cách tiếp cận hai thứ này giúp mình")
    assert model.calls == [] and clock.limits == []
    assert "Trợ lý AI hiện chưa trả lời được" in reply.reply


@pytest.mark.parametrize("two_parts", [False, True])
def test_a_really_stuck_model_holds_its_threads_but_not_the_turn_until_the_call_ends(data, monkeypatch, two_parts):
    """Real clock, wait and threads. Order of events is checked, not speed, so a busy machine may be slow."""
    parts = 2 if two_parts else 1
    monkeypatch.setattr(model_call, "TURN_SECONDS", 120.0)
    monkeypatch.setattr(model_call, "ANSWER_SECONDS", 2.0)  # a real wait, long enough for a thread to start
    monkeypatch.setattr(model_call, "FLAG_SECONDS", 60.0)
    monkeypatch.setattr(hus_service, "MAX_TURNS_AT_ONCE", 1)  # a turn not given back leaves no other
    monkeypatch.setattr(hus_service, "TURN_WAIT_SECONDS", 0.01)
    pool = ThreadPoolExecutor(max_workers=parts)  # a thread not given back leaves none for the next turn
    monkeypatch.setattr(model_call, "_POOL", pool)
    release, ended, calls = threading.Event(), threading.Semaphore(0), []

    class Stuck:
        def with_structured_output(self, schema):
            def invoke(prompt):
                calls.append(schema.__name__)
                if schema is QuestionFlag:
                    return how_to_study(two_parts)
                try:
                    release.wait(100)
                    raise RuntimeError("released")
                finally:
                    ended.release()
            return RunnableLambda(invoke)

    runtime = HUSRAGRuntime(data, chat_model=Stuck(), structured_model=Stuck(), checkpointer=MemorySaver(),
                            pipeline="v2")
    question = HUSQuestion(question="so sánh cách tiếp cận hai thứ này giúp mình", major=MAJOR,
                           allow_generated_reference=True)
    one_turn = ["QuestionFlag"] + ["KnowledgeAnswer"] * parts
    try:
        reply = runtime.chat(question, account_id="a")
        assert not ended.acquire(blocking=False)  # the reply came while every answer call was still stuck
        assert calls == one_turn
        assert "Trợ lý AI chưa trả lời được" in reply.reply and "Giải tích 3" in reply.reply
        # The turn is given back at once. The worker threads are not: Python cannot stop them.
        assert runtime._turns.acquire(blocking=False)
        runtime._turns.release()
        # Every worker is stuck, so the next turn's calls queue, run out of time and are never sent.
        monkeypatch.setattr(model_call, "FLAG_SECONDS", 0.5)
        crowded = runtime.chat(question, account_id="crowded")
        assert "Trợ lý AI hiện chưa trả lời được" in crowded.reply and calls == one_turn
        assert not ended.acquire(blocking=False)
        monkeypatch.setattr(model_call, "FLAG_SECONDS", 60.0)
        release.set()  # stands for the provider's own limit, which is what ends a real call
        assert all(ended.acquire(timeout=60) for _ in range(parts))
        again = runtime.chat(question, account_id="b")
        assert calls == one_turn * 2 and again.reply == reply.reply
    finally:
        release.set()
        pool.shutdown(wait=True)


def test_a_failing_model_call_raises_without_waiting():
    class Broken:
        def with_structured_output(self, schema):
            return self

        def invoke(self, prompt):
            raise ValueError("bad")

    with pytest.raises(ValueError, match="bad"):
        model_call.ask_model(Broken(), TableAnswer, "p")


def test_totals_and_semesters_in_a_credits_question(data):
    model = FakeModel(QuestionFlag=flag("f2", "credits", course_codes=["MAT3507", "MAT3514"]))
    assert "**Tổng: 8 tín chỉ.**" in ask(data, model, "tổng 2 môn đó mấy tín").reply
    assert "Tổng" not in ask(data, model, "2 môn đó mấy tín").reply
    model = FakeModel(QuestionFlag=flag("f2", "credits", course_codes=["MAT3506"]))
    assert "không ghi môn học ở học kỳ nào" in ask(data, model, "mạng máy tính mấy tín và học kỳ mấy").reply


def test_short_names_with_numbers_are_not_a_whole_series(data):
    courses = data.f2_courses(major=MAJOR, version=VERSION)
    hints = [{"course_code": c, "match_type": "alias"} for c in ("MAT2501", "MAT2503")]
    assert find_series("gt1 vs gt3 khác nhau gì", courses, hints) is None


@pytest.mark.parametrize(("question", "expected"), [
    ("AI may tin chi", True), ("AI intro là môn bắt buộc à", True), ("môn này ai cũng học được", False),
    ("muốn làm AI thì học gì", False), ("ai dạy môn này", False), ("các môn AI", False),
])
def test_ai_is_the_course_only_next_to_course_words(data, question, expected):
    got = expand_short_names(question, data.f2_courses(major=MAJOR, version=VERSION))
    assert ("AI là môn Nhập môn Trí tuệ nhân tạo" in got) is expected


def test_a_course_the_programme_does_not_have_goes_to_the_table(data):
    got = run_flag(data, flag("f2", "credits", unknown_course="xử lý ảnh"), "xử lý ảnh mấy tín")
    assert (got.dataset, got.intent, got.course_codes) == ("f2", "table_question", [])
    assert run_flag(data, flag("f2", "credits", unknown_course="xử lý ảnh"), "mấy tín").dataset == "clarify"


@pytest.mark.parametrize(("question", "given", "expected"), [
    ("ctdl với csdl tổng bao nhiêu tín", flag("f2", "program_credits"), ("f2", "credits", None)),
    ("V.2.1 gồm gì và cần chọn mấy tín", flag("f2", "program_structure", group_key="V.2.1"), ("f2", "course_list", "V.2.1")),
    ("khối V có gì", flag("f2", "program_structure", group_key="V"), ("f2", "program_structure", "V")),
    ("thế còn 2 hướng kia", flag("f2", "course_list", group_key="V.2"), ("f2", "table_question", "V.2")),
    ("phải học ít nhất bao nhiêu tín tự chọn", flag("f2", "program_structure"), ("f2", "table_question", None)),
    ("cơ sở dữ liệu khác gì học máy", flag("f2", "table_question"), ("f3", "course_content", None)),
    ("cơ sở dữ liệu học để làm gì", flag("f1", "careers"), ("f3", "course_content", None)),
    ("ngành này ra làm gì", flag("f1", "careers"), ("f1", "careers", None)),
    ("tổng tín chỉ của ngành", flag("f2", "program_credits"), ("f2", "program_credits", None)),
])
def test_wording_with_one_reading_settles_the_intent(data, question, given, expected):
    got = run_flag(data, given, question)
    assert (got.dataset, got.intent, got.group_key) == expected


def test_another_major_named_first_is_never_answered_for_this_one(data):
    assert run_flag(data, flag("f2", "program_credits"), "toan tin co bao nhieu tin chi").other_major == "mathematics_informatics"
    assert run_flag(data, flag("f1", "introduction"), "khoa học máy tính là gì").other_major is None


def test_prerequisites_with_a_condition_are_one_table_question(data):
    got = run_flag(data, flag("f2", "prerequisites", course_codes=["MAT3533"], q="Học máy cần học gì trước?",
                              second=second("f2", "table_question", q="Chưa học xác suất thì sao?")))
    assert got.second is None and got.intent == "table_question" and "Chưa học" in got.standalone_question


# --- When the AI cannot flag a question -------------------------------------------------------


@pytest.mark.parametrize("question", ["hôm nay nên ăn gì", "kể chuyện cười đi"])
def test_a_question_about_nothing_we_hold_is_not_blamed_on_a_busy_assistant(data, question):
    for model in (FakeModel(QuestionFlag=TimeoutError()), None):
        reply = ask(data, model, question)
        assert "Trợ lý AI hiện chưa trả lời được" in reply.reply and "môn cần học trước" in reply.reply
        assert BUSY not in reply.reply and reply.hus_answer.status == "needs_clarification"


def test_a_study_question_the_ai_could_not_read_says_it_is_busy(data):
    reply = ask(data, FakeModel(QuestionFlag=TimeoutError()), "môn gì đó mình quên tên rồi ấy")
    assert reply.reply == BUSY


def test_one_course_with_no_clear_request_offers_questions_code_can_answer(data):
    model = FakeModel(QuestionFlag=TimeoutError())
    reply = ask(data, model, "giai tich3 hmm")
    offered = [line.removeprefix("- ") for line in reply.reply.splitlines() if line.startswith("- ")]
    assert "Bạn muốn hỏi gì về Giải tích 3?" in reply.reply and len(offered) == 3
    for question in offered:
        silent = FakeModel()
        answer = ask(data, silent, question)
        assert silent.calls == [] and answer.hus_answer.status == "answered", question


def test_every_offered_question_is_read_by_code(data):
    for major, version in data.program_scopes().values():
        courses = list(data.f2_courses(major=major, version=version))
        for course in courses:
            reply = _unflagged_reply(f"{course.course_code} hmm", courses)
            for line in (line for line in reply.splitlines() if line.startswith("- ")):
                flagged = plain_course_question(line.removeprefix("- "), courses, None)
                assert flagged and flagged.course_codes == [course.course_code], line


def test_an_off_topic_flag_ends_the_turn_after_one_call(data):
    model = FakeModel(QuestionFlag=flag("out_of_scope", "none"))
    reply = ask(data, model, "hôm nay nên ăn gì")
    assert model.calls == ["QuestionFlag"] and reply.hus_answer.status == "no_information"
    assert "ngoài phạm vi" in reply.reply


@pytest.mark.parametrize("question, plan", [
    ("học phí kỳ này bao nhiêu", False), ("điểm chuẩn kỳ tới thế nào", False), ("kỳ 1 nên học gì", True)])
def test_only_a_question_about_terms_gets_the_study_plan_reply(data, question, plan):
    reply = ask(data, FakeModel(QuestionFlag=flag("out_of_scope", "none")), question).reply
    assert ("kế hoạch học theo từng học kỳ" in reply) is plan


def test_a_content_flag_without_a_course_never_reaches_ai_knowledge(data):
    model = FakeModel(QuestionFlag=flag("f3", "course_content"),
                      KnowledgeAnswer=KnowledgeAnswer(can_answer=True, summary="Ăn phở."))
    reply = ask(data, model, "hôm nay nên ăn gì")
    assert model.calls == ["QuestionFlag"] and reply.hus_answer.status == "needs_clarification"
    assert "Ăn phở" not in reply.reply


# --- Older intakes ----------------------------------------------------------------------------


@pytest.mark.parametrize("intake", ["khóa 2020", "K64", "tuyển sinh năm 2021", "k66", "khoá 65"])
def test_an_older_intake_is_told_the_tables_may_not_be_theirs(data, intake):
    model = FakeModel(QuestionFlag=flag("f2", "program_credits"))
    reply = ask(data, model, f"mình {intake} thì ngành cần bao nhiêu tín")
    assert reply.reply.count(OLDER_COHORT) == 1
    assert reply.reply.split("\n\n")[-1].startswith("Nguồn [1]:")


@pytest.mark.parametrize("question", [
    "K67 cần bao nhiêu tín", "khóa 2022 cần bao nhiêu tín", "MAT2500 với 64 tín chỉ", "còn k 60 tín nữa thì sao",
    "khóa luận mấy tín", "học kỳ 2 năm 2021 ngành cần mấy tín",
])
def test_other_numbers_are_not_an_older_intake(question):
    assert not _older_cohort(question)


def test_the_cohort_note_stays_off_answers_that_are_not_from_the_tables(data):
    model = FakeModel(QuestionFlag=flag("out_of_scope", "none"))
    assert OLDER_COHORT not in ask(data, model, "K64 học phí bao nhiêu").reply


# --- Runtime ----------------------------------------------------------------------------------


@pytest.mark.parametrize("pipeline", ["v1", "v2"])
def test_only_v1_builds_embeddings_and_the_vector_store(data, monkeypatch, pipeline):
    from app.services import hus_service

    built = []
    monkeypatch.setattr(hus_service, "configured_api_keys", lambda settings: ("key",))
    monkeypatch.setattr(hus_service, "resolve_hus_postgres_url", lambda settings: "postgresql://x")
    monkeypatch.setattr(hus_service, "build_embeddings", lambda settings: built.append("embeddings"))
    monkeypatch.setattr(hus_service, "build_pgvector_store", lambda *a, **kw: built.append("store"))
    settings = SimpleNamespace(storage_backend="postgres", hus_pipeline=pipeline,
                               hus_pgvector_collection="c", hus_embedding_dimensions=1024)
    options = dict(data=data, chat_model=None, checkpointer=MemorySaver(), settings=settings)
    runtime = hus_service.build_hus_runtime(**options)
    assert built == (["embeddings", "store"] if pipeline == "v1" else [])
    assert runtime.retrieve_context(HUSQuestion(question="học máy học gì", major=MAJOR)) is not None
    given = object()
    assert hus_service.build_hus_runtime(**options, vector_store=given).vector_store is given
