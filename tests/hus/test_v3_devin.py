"""Devin Lite as the backup of Lookup v3, against a stand-in Devin API: no key, no network, no credit."""

import json
import logging
import threading
import time

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import MemorySaver

from app.hus.rag_loader import HUSRAGData
from app.hus.v2.model_call import turn_budget
from app.hus.v3 import devin
from app.schemas.hus import HUSQuestion
from app.services.hus_service import HUSRAGRuntime

CHOICE = '{"goi": [{"ten": "thong_tin_mon", "tham_so": {"mon": ["MAT3533"]}}]}'
CREDITS = "Học máy (MAT3533) có 3 tín chỉ [KQ1.1]."
QUESTION = "Học máy mấy tín chỉ?"


class Server:
    """Answers each new session with the next reply; an int is an HTTP error at creation."""

    def __init__(self, *replies):
        self.replies, self.created, self.ended = list(replies), [], []
        self.all_ended = threading.Event()
        self.status, self.refusals = "running", 0
        self.expected = sum(not isinstance(r, int) for r in replies)

    def __call__(self, request):
        path = request.url.path
        if request.method == "POST":
            reply = self.replies.pop(0)
            if isinstance(reply, int):
                return httpx.Response(reply, json={"detail": "out_of_quota cog_secret"})
            self.created.append(json.loads(request.content))
            self.current = [reply] if isinstance(reply, str) else reply
            self.polls = 0
            return httpx.Response(200, json={"session_id": f"s{len(self.created)}"})
        if request.method == "DELETE" and self.refusals:
            self.refusals -= 1
            return httpx.Response(503)
        if request.method == "DELETE":
            self.ended.append(path.rsplit("/", 1)[1])
            if len(self.ended) == self.expected:
                self.all_ended.set()
            return httpx.Response(200, json={})
        if path.endswith("/messages"):
            shown = self.current[:max(1, self.polls)] if self.current else []
            return httpx.Response(200, json={"items": [
                {"source": "user", "message": "prompt"}, *({"source": "devin", "message": m} for m in shown)]})
        self.polls += 1
        done = self.polls >= len(self.current)
        return httpx.Response(200, json={"status": self.status,
                                         "status_detail": "waiting_for_user" if done and self.current else "working"})


class Gemini:
    def __init__(self, *replies):
        self.replies = list(replies)

    def bind_tools(self, *_args, **_options):
        return self

    def invoke(self, _messages):
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


@pytest.fixture(scope="module")
def data():
    return HUSRAGData.load_current()


@pytest.fixture
def ask(data, monkeypatch):
    monkeypatch.setattr(devin, "POLL_SECONDS", 0)
    version = dict(data.program_scopes().values())["computer_science"]

    def run(gemini, server, *questions):
        backup = devin.DevinLite(api_key="cog_secret", org_id="org-1", user_id="user-1",
                                 transport=httpx.MockTransport(server))
        runtime = HUSRAGRuntime(data, chat_model=gemini, structured_model=gemini, checkpointer=MemorySaver(),
                                pipeline="v3", backup_model=backup)
        for question in questions or (QUESTION,):
            answer = runtime.chat(HUSQuestion(question=question, major="computer_science", version=version,
                                              allow_generated_reference=True), account_id="a")
        return answer

    return run


CALL = AIMessage("", tool_calls=[{"name": "thong_tin_mon", "args": {"mon": ["MAT3533"]}, "id": "1"}])


def test_gemini_working_never_reaches_devin(ask):
    server = Server()
    assert "3 tín chỉ" in ask(Gemini(CALL, AIMessage(CREDITS)), server).reply
    assert server.created == []


def test_gemini_down_devin_chooses_and_writes(ask):
    server = Server(CHOICE, CREDITS)
    answer = ask(Gemini(RuntimeError()), server)
    assert answer.reply.startswith("Học máy (MAT3533) có 3 tín chỉ") and "Nguồn [1]" in answer.reply
    choose, write = (s["prompt"] for s in server.created)
    assert "<cong_cu>" in choose and "<cong_cu>" not in write
    assert "<ket_qua_cong_cu>\nKQ1\n" in write and f"<cau_hoi>\n{QUESTION}\n</cau_hoi>" in write


def test_gemini_failing_while_writing_costs_one_session(ask):
    server = Server(CREDITS)
    assert "3 tín chỉ" in ask(Gemini(CALL, TimeoutError()), server).reply
    assert len(server.created) == 1 and "<ket_qua_cong_cu>" in server.created[0]["prompt"]


def test_sessions_are_locked_down_and_ended(ask):
    server = Server(CHOICE, CREDITS)
    ask(Gemini(RuntimeError()), server)
    for body in server.created:
        assert body.pop("prompt")
        assert body == {"devin_mode": "lite", "create_as_user_id": "user-1", "max_acu_limit": 1, "secret_ids": [],
                        "knowledge_ids": [], "memory_enabled": False, "resumable": False}
    assert server.all_ended.wait(5) and sorted(server.ended) == ["s1", "s2"]


@pytest.mark.parametrize("replies", [[403], [CHOICE, 403], ['{"goi": [{"ten": '], ['{"goi": [{}]}']])
def test_both_models_failing_leaves_the_answer_to_code(ask, caplog, replies):
    server = Server(*replies)
    with caplog.at_level(logging.INFO):
        answer = ask(Gemini(RuntimeError()), server)
    assert server.replies == [] and "used the backup model" in caplog.text  # Devin was really asked
    assert "3 tín chỉ" in answer.reply and "goi" not in answer.reply
    assert "cog_secret" not in caplog.text + answer.reply


def test_wrong_number_of_devin_is_rejected_too(ask, caplog):
    reply = ask(Gemini(RuntimeError()), Server(CHOICE, "Học máy (MAT3533) có 9 tín chỉ [KQ1.1].")).reply
    assert "9 tín chỉ" not in reply and "3" in reply and "text rejected" in caplog.text


def test_all_messages_of_a_session_are_read(ask):
    server = Server(CHOICE, ["Học máy (MAT3533) có 3 tín chỉ [KQ1.1].", "Đây là môn bắt buộc [KQ1.1]."])
    assert "môn bắt buộc" in ask(Gemini(RuntimeError()), server).reply


def test_history_reaches_devin(ask):
    server = Server(CHOICE, CREDITS)
    ask(Gemini(CALL, AIMessage(CREDITS), RuntimeError()), server, QUESTION, "môn đó mấy tín chỉ?")
    prompt = server.created[0]["prompt"]
    assert f"<lich_su>\nsinh viên: {QUESTION}" in prompt and "<cau_hoi>\nmôn đó mấy tín chỉ?" in prompt


def client(server):
    return devin.DevinLite(api_key="k", org_id="o", user_id="u", transport=httpx.MockTransport(server))


def test_no_answer_in_time(monkeypatch):
    monkeypatch.setattr(devin, "MIN_SECONDS", 0)
    server = Server([])
    with pytest.raises(TimeoutError):
        client(server).ask("x", time.monotonic() + 0.05)
    assert server.all_ended.wait(5)


def test_no_session_is_paid_for_when_the_turn_is_nearly_over():
    server = Server(CHOICE)
    with turn_budget(3), pytest.raises(TimeoutError):
        client(server).bind_tools([]).invoke([HumanMessage("x")])
    assert server.created == []


def test_session_that_stops_without_an_answer_is_not_waited_for():
    server = Server([])
    server.status = "error"
    with pytest.raises(RuntimeError):
        client(server).ask("x", time.monotonic() + 60)
    assert server.all_ended.wait(5)


def test_session_is_ended_while_the_program_closes(monkeypatch):
    class Closed:
        def submit(self, *_args):
            raise RuntimeError("cannot schedule new futures")

    monkeypatch.setattr(devin, "_CLEANUP", Closed())
    server = Server("Chào bạn.")
    assert client(server).ask("x", time.monotonic() + 60) == "Chào bạn." and server.ended == ["s1"]


def test_ending_a_session_is_tried_again(monkeypatch):
    monkeypatch.setattr(devin, "END_PAUSE", 0)
    server = Server("Chào bạn.")
    server.refusals = 2
    client(server).ask("x", time.monotonic() + 60)
    assert server.all_ended.wait(5)


def test_the_real_app_has_no_backup():
    import inspect

    from app.services import hus_service
    assert "backup_model" not in inspect.getsource(hus_service.build_hus_runtime)
