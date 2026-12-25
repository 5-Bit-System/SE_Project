"""Offline contracts of the course-suggestion chat API; persistence is covered on PostgreSQL."""

import json
import logging
import time
from types import SimpleNamespace

import pytest

from app.api import recommendation_chat as api
from app.auth.security import AuthFailure
from app.services import module_switches as switches
from app.services.lookup_turns import TurnGate
from tests.support.recommendation_chat import chat_state, save_body, state_of_size, stored_bytes

BASE = "/me/recommendation-chat"
TERM = BASE + "?academic_year_start=2026&semester=2"
INVALID = "invalid_recommendation_chat"
ASK = {"program_id": "khdl", "message": "secret words of a student"}
OPTIONS = {"program_id": "khdl", "course_codes": ["MAT1093"]}
ROUTES = [("get", TERM, None), ("put", BASE, save_body()), ("delete", TERM, None),
          ("post", BASE + "/options", OPTIONS), ("post", BASE + "/interpret", ASK)]


def call(client, method, url, body):
    return client.request(method.upper(), url, **({} if body is None else {"json": body}))


def answer(response):
    return response.status_code, response.json().get("detail")


@pytest.fixture(autouse=True)
def stubs(monkeypatch):
    switches.reset()
    calls = []

    def stub(name, result):
        def run(*args, **kwargs):
            calls.append((name, args, kwargs))
            return result
        return run

    monkeypatch.setattr(api.chats, "load_chat", stub("load", None))
    monkeypatch.setattr(api.chats, "save_chat", stub("save", {"version": 1, "updated_at": "now"}))
    monkeypatch.setattr(api.chats, "delete_chat", stub("delete", None))
    monkeypatch.setattr(api.chat_interpreter, "read_by_rules", stub("rules", {"type": "undo"}))
    monkeypatch.setattr(api.chat_interpreter, "read_by_llm", stub("llm", {"type": "save"}))
    monkeypatch.setattr(api.chat_interpreter, "chat_options",
                        stub("options", {"topics": [], "orientations": []}))
    yield calls
    switches.reset()


def use_ai(monkeypatch, *, enabled=True, key="synthetic-key"):
    monkeypatch.setattr(api, "get_settings", lambda: SimpleNamespace(
        recommendation_llm_enabled=enabled, gemini_api_key=key, gemini_api_keys=()))
    monkeypatch.setattr(api.chat_interpreter, "read_by_rules", lambda *a, **k: None)


@pytest.mark.parametrize("method,url,body", ROUTES)
def test_every_route_answers_privately(verified_client, method, url, body):
    response = call(verified_client, method, url, body)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "private, no-store"


@pytest.mark.parametrize("method,url,body", ROUTES)
def test_signed_out_is_rejected(verified_client, stubs, method, url, body):
    verified_client.cookies.clear()
    assert answer(call(verified_client, method, url, body)) == (401, "session_expired")
    assert stubs == []


@pytest.mark.parametrize("method,url,body", [route for route in ROUTES if route[0] != "get"])
def test_writes_need_csrf(verified_client, stubs, method, url, body):
    verified_client.headers["x-csrf-token"] = "wrong"
    assert answer(call(verified_client, method, url, body)) == (403, "csrf_rejected")
    assert stubs == []


@pytest.mark.parametrize("method,url,body", ROUTES)
def test_module_switched_off(verified_client, stubs, monkeypatch, method, url, body):
    state = switches._default()
    state["recommendation"]["enabled"] = False
    monkeypatch.setattr(switches, "_state", state)
    assert answer(call(verified_client, method, url, body)) == (503, "recommendation_disabled")
    assert stubs == []


def test_load_delete_and_term_checks(verified_client, stubs):
    assert verified_client.get(TERM).json() == {"chat": None}
    assert verified_client.delete(TERM).json() == {"deleted": True}
    assert stubs[0][1][1:] == (2026, 2) and stubs[1][1][1:] == (2026, 2)
    for query in ("", "?academic_year_start=2026", "?academic_year_start=2026&semester=4",
                  "?academic_year_start=1999&semester=1", "?academic_year_start=x&semester=1",
                  "?academic_year_start=2026&semester=1&account_id=other"):
        assert answer(verified_client.get(BASE + query)) == (422, INVALID), query
        assert answer(verified_client.delete(BASE + query)) == (422, INVALID), query


def test_save_keeps_exactly_what_was_sent(verified_client, stubs):
    sent = chat_state()
    assert verified_client.put(BASE, json=save_body(sent)).json() == {"version": 1, "updated_at": "now"}
    _, args, _ = stubs[-1]
    assert args[1:4] == (2026, 2, "khdl") and json.loads(args[4]) == sent and args[5] is None
    intro = {"v": 1, "stage": "intro", "settings": {}}
    assert verified_client.put(BASE, json=save_body(intro, version=3)).status_code == 200
    assert json.loads(stubs[-1][1][4]) == intro and stubs[-1][1][5] == 3


def broken(path, value):
    state = json.loads(json.dumps(chat_state()))
    target = state
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return state


@pytest.mark.parametrize("path,value", [
    (("v",), 2), (("stage",), "done"), (("extra",), 1), (("step",), "x" * 21), (("step",), None),
    (("answered",), ["other"]), (("queue",), ["topics"] * 11),
    (("settings", "topics"), ["a", "b", "c"]), (("settings", "credits"), "16"),
    (("settings", "priority"), "light"), (("settings", "extra"), 1), (("draft",), {"extra": 1}),
    (("studying",), ["A"] * 31), (("own",), ["A"] * 21), (("removed",), ["A" * 41]),
    (("list", 0, "extra"), 1), (("list", 0, "credits"), 31), (("list", 0, "unlocks", 0, "extra"), 1),
    (("saved",), {"id": "1", "version": 0, "signature": ""}), (("history", 0, "warnings"), []),
    (("messages", 0, "who"), "line"), (("messages", 0, "html"), "<b>"),
    (("messages", 0, "items"), [{"text": "a"}] * 41), (("messages", 0, "items"), ["plain"]),
    (("messages", 0, "quiet"), ["a"] * 11), (("messages", 0, "card"), False),
    (("messages", 0, "link"), "https://example.invalid"), (("messages", 0, "edit"), "swap"),
    (("messages", 0, "text"), "a" * 2001), (("messages", 0, "text"), "a\x00b"),
    (("messages",), [{"who": "bot"}] * 201),
])
def test_bad_state_is_rejected_without_an_echo(verified_client, stubs, path, value):
    response = verified_client.put(BASE, json=save_body(broken(path, value)))
    assert response.status_code == 422, response.text
    assert response.json() == {"detail": INVALID}
    assert stubs == []


def test_bad_save_envelope(verified_client, stubs):
    missing = save_body()
    del missing["expected_version"]
    for body in (missing, save_body(version=0), save_body(version="1"), save_body(account_id="other"),
                 save_body(program_id=""), save_body(program_id="a\x00"), save_body(semester=4), []):
        assert answer(verified_client.put(BASE, json=body)) == (422, INVALID), body
    surrogate = json.dumps(save_body(broken(("messages", 0, "text"), "\ud800")))
    assert answer(verified_client.put(BASE, content=surrogate)) == (422, INVALID)
    assert stubs == []


def test_size_limit(verified_client, stubs):
    def put(state):
        body = json.dumps(save_body(state), ensure_ascii=False, separators=(",", ":")).encode()
        return len(body), verified_client.put(BASE, content=body)

    size, response = put(state_of_size(131072))
    assert response.status_code == 200, response.text
    size, response = put(state_of_size(131073))
    assert size <= api.MAX_SAVE_BYTES and answer(response) == (413, INVALID)
    huge = chat_state(messages=[{"who": "bot", "text": "a" * 2000}] * 70)
    assert stored_bytes(huge) > api.MAX_SAVE_BYTES
    assert answer(put(huge)[1]) == (413, INVALID)
    assert len(stubs) == 1


def test_options_and_interpret_check_the_program(verified_client, stubs):
    for path, body in ((BASE + "/options", OPTIONS), (BASE + "/interpret", ASK)):
        for change in ({"program_id": "nothing"}, {"selected_track_id": "nothing"},
                       {"selected_graduation_path_id": "nothing"}):
            response = verified_client.post(path, json={**body, **change})
            assert answer(response) == (422, "academic_program_invalid"), change
    assert stubs == []


def test_request_shapes(verified_client, stubs):
    path = BASE + "/interpret"
    for change in ({"message": ""}, {"message": "   "}, {"message": "a" * 501}, {"language": "fr"},
                   {"list_codes": ["A"] * 21}, {"question": {"options": []}},
                   {"question": {"kind": "which", "options": [{"id": "a", "label": "b"}] * 101}},
                   {"history": []}):
        response = verified_client.post(path, json={**ASK, **change})
        assert response.json() == {"detail": INVALID} and response.status_code == 422, change
    assert answer(verified_client.post(BASE + "/options",
                                       json={**OPTIONS, "course_codes": ["A"] * 201})) == (422, INVALID)
    assert answer(verified_client.post(path, content=b"x" * 70000)) == (413, INVALID)
    assert stubs == []


def test_rules_answer_first_and_get_the_question(verified_client, stubs, monkeypatch):
    use_ai(monkeypatch)
    monkeypatch.setattr(api.chat_interpreter, "read_by_rules",
                        lambda catalog, message, **context: {"type": "choose", "ids": [
                            catalog.program.program_id[:4], message, context["list_codes"][0],
                            context["question"]["options"][0]["id"]]})
    question = {"kind": "which", "options": [{"id": "one", "label": "Một"}]}
    response = verified_client.post(BASE + "/interpret", json={
        **ASK, "message": "môn 1", "list_codes": ["MAT1093"], "question": question})
    assert response.json() == {"action": {"type": "choose", "ids": ["khdl", "môn 1", "MAT1093", "one"]},
                               "source": "rules"}
    assert stubs == []


def test_ai_reads_what_rules_cannot(verified_client, stubs, monkeypatch):
    use_ai(monkeypatch)
    response = verified_client.post(BASE + "/interpret", json={**ASK, "language": "en"})
    assert response.json() == {"action": {"type": "save"}, "source": "llm"}
    assert stubs[-1][2] == {"list_codes": [], "question": None, "language": "en"}


UNKNOWN = {"action": {"type": "unknown"}, "source": "none"}


@pytest.mark.parametrize("settings", [{"enabled": False}, {"key": ""}])
def test_ai_off(verified_client, stubs, monkeypatch, settings):
    use_ai(monkeypatch, **settings)
    assert verified_client.post(BASE + "/interpret", json=ASK).json() == UNKNOWN
    assert stubs == []


@pytest.mark.parametrize("failure", ["busy", "slow", "raising", "nothing", "rules"])
def test_ai_failures_are_an_unknown_action(verified_client, monkeypatch, caplog, failure):
    use_ai(monkeypatch)

    def raising(*args, **kwargs):
        raise RuntimeError(ASK["message"])

    if failure == "busy":
        gate = TurnGate(running=1, waiting=0, wait_seconds=0.01)
        gate._free = 0
        monkeypatch.setattr(api, "llm_gate", gate)
    elif failure == "slow":
        monkeypatch.setattr(api, "LLM_SECONDS", 0.05)
        monkeypatch.setattr(api.chat_interpreter, "read_by_llm",
                            lambda *a, **k: time.sleep(0.3) or {"type": "save"})
    elif failure == "raising":
        monkeypatch.setattr(api.chat_interpreter, "read_by_llm", raising)
    elif failure == "nothing":
        monkeypatch.setattr(api.chat_interpreter, "read_by_llm", lambda *a, **k: None)
    else:
        monkeypatch.setattr(api.chat_interpreter, "read_by_rules", raising)
    with caplog.at_level(logging.DEBUG):
        response = verified_client.post(BASE + "/interpret", json=ASK)
    assert response.status_code == 200 and response.json() == UNKNOWN
    assert ASK["message"] not in caplog.text


def test_rate_limit(verified_client, stubs, monkeypatch):
    seen = []

    def rate(*args):
        seen.append(args)
        raise AuthFailure("rate_limited", 429)

    monkeypatch.setattr(api.auth_repository, "rate", rate)
    response = verified_client.post(BASE + "/interpret", json=ASK)
    assert answer(response) == (429, "recommendation_chat_rate_limited")
    assert seen == [("recommendation_chat", "synthetic-account:synthetic-a", 20, 60)]
    assert stubs == []


REPLY = {"program_id": "khdl", "language": "vi", "event": "first",
         "courses": [{"code": "MAT2505", "kind": "required"}]}
NO_REPLY = {"text": None, "source": "none"}


def test_reply_returns_the_checked_text(verified_client, monkeypatch):
    use_ai(monkeypatch)
    sentence = "Tôi xếp môn bắt buộc Synthetic MAT2505 vào kỳ tới."
    answer_text = json.dumps({"paragraphs": [[{"text": sentence, "courses": ["MAT2505"],
                                               "claims": ["required"]}]]})
    monkeypatch.setattr(api.chat_writer.chat_interpreter, "_ask_model", lambda prompt: answer_text)
    response = verified_client.post(BASE + "/reply", json=REPLY)
    assert response.json() == {"text": sentence, "source": "llm"}
    assert response.headers["cache-control"] == "private, no-store"


@pytest.mark.parametrize("failure", ["off", "busy", "slow", "raising", "nothing", "rejected"])
def test_reply_failures_give_no_text(verified_client, monkeypatch, caplog, failure):
    use_ai(monkeypatch, enabled=failure != "off")

    def model(prompt):
        if failure == "raising":
            raise RuntimeError("secret model words")
        if failure == "slow":
            time.sleep(0.3)
        return None if failure == "nothing" else "secret model words"

    monkeypatch.setattr(api.chat_writer.chat_interpreter, "_ask_model", model)
    if failure == "busy":
        gate = TurnGate(running=1, waiting=0, wait_seconds=0.01)
        gate._free = 0
        monkeypatch.setattr(api, "llm_gate", gate)
    if failure == "slow":
        monkeypatch.setattr(api, "LLM_SECONDS", 0.05)
    with caplog.at_level(logging.DEBUG):
        response = verified_client.post(BASE + "/reply", json=REPLY)
    assert response.status_code == 200 and response.json() == NO_REPLY
    assert "secret model words" not in caplog.text and "MAT2505" not in caplog.text


def test_reply_refuses_free_text(verified_client):
    path = BASE + "/reply"
    for change in ({"message": "secret"}, {"language": "fr"}, {"added": ["ZZZ0000"]},
                   {"topics": ["free words"]}, {"courses": [{"code": "ZZZ0000", "kind": "required"}]},
                   {"courses": [{"code": "MAT2505", "kind": "required", "name": "x"}]}):
        assert answer(verified_client.post(path, json={**REPLY, **change})) == (422, INVALID), change
    assert answer(verified_client.post(path, json={**REPLY, "program_id": "nothing"})) == (
        422, "academic_program_invalid")


def test_reply_rate_limit_is_quiet(verified_client, monkeypatch):
    seen = []

    def rate(*args):
        seen.append(args)
        raise AuthFailure("rate_limited", 429)

    monkeypatch.setattr(api.auth_repository, "rate", rate)
    assert verified_client.post(BASE + "/reply", json=REPLY).json() == NO_REPLY
    assert seen == [("recommendation_chat_reply", "synthetic-account:synthetic-a", 20, 60)]
