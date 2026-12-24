"""v3 agent loop: a scripted model, no network."""

import logging
import threading
import time
from contextvars import ContextVar
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from app.hus.citations import CitationResolver
from app.hus.graph.llm import build_chat_model
from app.hus.rag_loader import HUSRAGData
from app.hus.v2.model_call import turn_budget
from app.hus.v3 import agent
from app.hus.v3.contracts import COURSE_INFO, COURSE_TEXT, Scope, ToolResult
from app.hus.v3.toolset import TOOLS

MAJOR = "computer_science"
OFF_TOPIC = "học phí bao nhiêu"


@pytest.fixture(scope="module")
def data():
    return HUSRAGData.load_current()


@pytest.fixture(scope="module")
def make_scope(data):
    versions = {m: v for m, v in data.program_scopes().values()}
    resolver = CitationResolver.__new__(CitationResolver)  # the agent never cites

    def make(question=OFF_TOPIC, major=MAJOR):
        return Scope(data, resolver, major, versions[major], question)

    return make


class FakeModel:
    """Plays its replies in order; an exception is raised, a callable is run."""

    def __init__(self, *replies):
        self.replies, self.choices, self.seen = list(replies), [], []

    def bind_tools(self, tools, tool_choice=None):
        assert tools is TOOLS

        def invoke(messages):
            self.choices.append(tool_choice)
            self.seen.append(messages)
            reply = self.replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply() if callable(reply) else reply

        return SimpleNamespace(invoke=invoke)


def calls(*specs):
    return AIMessage(content="", tool_calls=[
        {"name": name, "args": args, "id": f"id-{i}-{name}", "type": "tool_call"} for i, (name, args) in enumerate(specs)],
        additional_kwargs={"signature": "kept"})


def info(code):
    return (COURSE_INFO, {"mon": [code]})


def tool(name, args):
    return ToolResult(tool=name, text=f"{name} {args}")


def run(model, scope, history=(), run_tool=tool):
    return agent.run_agent(model, scope=scope, history=list(history), run_tool=run_tool)


def tool_messages(messages):
    return [m for m in messages if isinstance(m, ToolMessage)]


def test_two_tools_run_at_once_and_keep_their_order(make_scope):
    meet = threading.Barrier(2, timeout=5)
    turn = ContextVar("turn", default="lost")
    turn.set("copied")
    context = []

    def together(name, args):
        meet.wait()
        context.append(turn.get())
        return tool(name, args)

    first = calls(info("MAT1"), (COURSE_TEXT, {"mon": ["MAT1"]}))
    model = FakeModel(first, AIMessage("Xong."))
    out = run(model, make_scope(), run_tool=together)
    assert (out.text, out.model_calls, out.failed, context) == ("Xong.", 2, None, ["copied"] * 2)
    assert [r.tool for r in out.results] == [COURSE_INFO, COURSE_TEXT]
    assert model.seen[1][-3] is first
    sent = tool_messages(model.seen[1])
    assert [(m.content.split("\n")[0], m.tool_call_id, m.name) for m in sent] == [
        ("KQ1", f"id-0-{COURSE_INFO}", COURSE_INFO), ("KQ2", f"id-1-{COURSE_TEXT}", COURSE_TEXT)]
    assert model.choices == [None, None]


def test_second_round_reuses_a_repeated_call(make_scope):
    done = []

    def record(name, args):
        done.append(args)
        return tool(name, args)

    model = FakeModel(calls(info("A"), info("A")), calls(info("A"), info("B")), AIMessage([{"type": "text", "text": "Đủ."}]))
    out = run(model, make_scope(), run_tool=record)
    assert (out.text, out.model_calls, len(out.results)) == ("Đủ.", 3, 2)
    assert done == [{"mon": ["A"]}, {"mon": ["B"]}]
    assert [m.content[:3] for m in tool_messages(model.seen[2])] == ["KQ1", "KQ1", "KQ1", "KQ2"]


def test_limit_of_rounds_and_of_calls_per_round(make_scope):
    done = []

    def record(name, args):
        done.append(args)
        return tool(name, args)

    model = FakeModel(calls(*(info(str(i)) for i in range(7))), calls(info("x")), calls(info("y")))
    out = run(model, make_scope(), run_tool=record)
    assert model.choices == [None, None, "none"]
    assert (out.model_calls, out.failed, len(done), len(out.results)) == (3, "write", 6, 8)
    assert [r.found for r in out.results[4:7]] == [True, False, False]
    assert len(tool_messages(model.seen[1])) == 7


@pytest.mark.parametrize("question, first", [
    ("môn giải tích 1 thế nào", "Môn này khó."),
    (OFF_TOPIC, "Môn MAT2300 nhé."),
    (OFF_TOPIC, "Môn đó có 3 tín chỉ."),
])
def test_tool_is_forced_once(make_scope, question, first):
    model = FakeModel(AIMessage(first), calls(info("A")), AIMessage("Đây."))
    out = run(model, make_scope(question))
    assert model.choices == [None, "any", None]
    assert (out.text, out.model_calls, len(out.results)) == ("Đây.", 3, 1)
    assert model.seen[1] == model.seen[0]


def test_no_tool_needed(make_scope):
    out = run(FakeModel(AIMessage("Mình chưa có dữ liệu học phí.")), make_scope())
    assert (out.model_calls, out.failed, out.results) == (1, None, [])


def test_tool_raising_and_unknown_tool(make_scope, caplog):
    def broken(name, args):
        raise KeyError("AIza-secret")

    model = FakeModel(calls(info("A"), ("xoa_du_lieu", {})), AIMessage("Chưa tra được."))
    with caplog.at_level(logging.WARNING):
        out = run(model, make_scope(), run_tool=broken)
    assert [r.found for r in out.results] == [False, False]
    assert "KeyError" in caplog.text and "secret" not in caplog.text
    assert "Không có công cụ này" in tool_messages(model.seen[1])[1].content


@pytest.mark.parametrize("replies, failed, count, found", [
    ([RuntimeError("AIza-secret")], "choose", 1, 0),
    ([calls(info("A")), RuntimeError("AIza-secret")], "write", 2, 1),
    ([AIMessage("3 tín chỉ."), RuntimeError("AIza-secret")], "write", 2, 0),
    ([calls(info("A")), AIMessage("  ")], "write", 2, 1),
])
def test_failures_do_not_escape(make_scope, caplog, replies, failed, count, found):
    with caplog.at_level(logging.WARNING):
        out = run(FakeModel(*replies), make_scope())
    assert (out.text, out.failed, out.model_calls, len(out.results)) == ("", failed, count, found)
    assert "secret" not in caplog.text


@pytest.mark.parametrize("slow_call, failed", [(0, "choose"), (1, "write")])
def test_timeout(make_scope, slow_call, failed):
    release = threading.Event()

    def hang():
        release.wait(5)
        return AIMessage("muộn")

    scope = make_scope()
    scope.table  # loaded outside the budget
    replies = [calls(info("A"))] * slow_call + [hang]
    began = time.monotonic()
    with turn_budget(1.0):
        out = run(FakeModel(*replies), scope)
    release.set()
    assert out.failed == failed and time.monotonic() - began < 4


def test_history_is_trimmed(make_scope):
    source = "Đáp án [1], xem [2, 3].\nNguồn [1]: tài liệu A\n- Nguồn [2]: tài liệu B"
    history = [("user", "cũ quá"), ("assistant", "cũ quá"),
               ("user", "u1 [1]"), ("assistant", "a" * 900), ("user", "u2"), ("assistant", source),
               ("user", "u3"), ("assistant", "b" * 3000)]
    model = FakeModel(AIMessage("Ừ."))
    run(model, make_scope(), history=history)
    system, *past, question = model.seen[0]
    assert isinstance(system, SystemMessage) and question == HumanMessage(OFF_TOPIC)
    assert [m.content for m in past] == ["u1", "a" * 500, "u2", "Đáp án, xem.", "u3", "b" * 2500]
    assert [m.type for m in past] == ["human", "ai"] * 3


def test_prompt_holds_every_course_of_each_programme(data, make_scope):
    for major, version in data.program_scopes().values():
        prompt = agent.system_prompt(make_scope(major=major))
        for course in data.f2_courses(major=major, version=version):
            assert f"- {course.course_code}: {course.course['course_name']}" in prompt
        for rule in data.f2_group_rules(major=major, version=version):
            assert f"- {rule['group_key']}: {rule['group_title']}" in prompt
        assert "{KQn}" in prompt


def test_binding_tools_covers_every_fallback():
    model = build_chat_model(SimpleNamespace(gemini_api_key="test-key", hus_rag_llm_enabled=True,
                                             hus_rag_llm_model="gemini-3.5-flash-lite"))
    bound = model.bind_tools(TOOLS, tool_choice="none")
    every = [bound.runnable, *bound.fallbacks]
    assert len(every) == len(model.fallbacks) + 1 > 1
    assert all("kiem_tra_hoc_truoc" in str(b.kwargs["tools"]) for b in every)
    assert all(b.kwargs["tool_choice"] == "none" for b in every)


def test_prompt_shows_the_list_marker_reply_understands(make_scope):
    assert "{{KQn}}" in agent.system_prompt(make_scope())
