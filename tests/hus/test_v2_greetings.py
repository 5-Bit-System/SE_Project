"""Greetings and openers are answered by code; anything more in the sentence is not a greeting."""

import pytest
from langgraph.checkpoint.memory import MemorySaver

from app.hus.rag_loader import HUSRAGData
from app.hus.v2.greetings import ASK_AWAY, GREETING, SMALL_TALK, greeting_reply, without_greeting
from app.schemas.hus import HUSQuestion
from app.services.hus_service import HUSRAGRuntime

MAJOR = "computer_science"


@pytest.fixture(scope="module")
def data():
    return HUSRAGData.load_current()


def ask(data, question, **kw):
    """No model at all: whatever is answered here is answered by code."""
    runtime = HUSRAGRuntime(data, chat_model=None, structured_model=None, checkpointer=MemorySaver(), pipeline="v2")
    return runtime.chat(HUSQuestion(question=question, major=MAJOR, **kw), account_id="a")


@pytest.mark.parametrize("question", [
    "chào", "Xin chào", "xin chào nhé", "chào bạn", "chafoo bạn", "chaof bạn", "chafo ban", "chàoo bạn", "chòa bạn",
    "helo bạn", "chaoo banj", "chào ad", "chào admin ơi", "chào bot", "chào shop", "chào anh chị", "chào thầy cô",
    "chào mọi người", "chào trợ lý", "chào trợ lý HUS", "chào chatbot", "chào cậu", "hi there",
    "em chào thầy ạ", "dạ em chào ạ", "cho em chào", "hi", "hii", "hiii", "hey",
    "hellooo", "hallo", "halo", "alo", "alô", "lô", "hế lô", "hí", "yo", "good morning", "good afternoon",
    "good evening", "chào buổi sáng", "chào buổi trưa", "chào buổi chiều", "chào buổi tối", "buổi sáng tốt lành",
    "chúc bạn một ngày tốt lành", "chúc bạn một ngày vui vẻ", "xin chào, chúc bạn một ngày tốt lành", "ad ơi",
    "bạn ơi", "bot ơi", "có ai ở đây không", "có ai không", "có ai ko", "bạn có đó không", "rất vui được gặp bạn",
    "chào bạn!!! 👋", "chào :)", "hello ^^", "hi :D", "chào nha", "chào ạ", "chào bạn nhá",
])
def test_a_greeting_is_answered_as_one(question):
    assert greeting_reply(question) == GREETING


@pytest.mark.parametrize("question", ["bạn khỏe không", "bạn có khoẻ không", "dạo này thế nào", "chào bạn, bạn khỏe không"])
def test_small_talk(question):
    assert greeting_reply(question) == SMALL_TALK


@pytest.mark.parametrize("question", [
    "chào bạn, cho mình hỏi", "cho em hỏi chút ạ", "mình cần hỗ trợ", "tư vấn giúp mình với", "ad ơi cho em hỏi",
])
def test_an_opener_is_invited_to_ask(question):
    assert greeting_reply(question) == ASK_AWAY


@pytest.mark.parametrize("question", [
    "chafo bạn, học máy mấy tín", "hi vọng học tiếp được không", "chào cờ", "hello world là gì", "sao", "hai",
    "alo học phí", "môn chào hỏi", "ạ", "bạn", "hix", "cháo", "bạn là ai", "cảm ơn bạn", "ok", "bạn có không",
    "chào bạn 2", "",
])
def test_anything_else_is_not_a_greeting(question):
    assert greeting_reply(question) is None


def test_the_greeting_ends_the_turn_without_a_model(data):
    reply = ask(data, "chafoo bạn")
    assert reply.reply == GREETING and reply.mode == "basic_chat"
    assert ask(data, "chào bạn", course_code="MAT3533").reply == GREETING


@pytest.mark.parametrize("question", [
    "chào bạn, học máy mấy tín?", "chafo ad cho mình hỏi học máy mấy tín", "xin chào, khung chương trình là gì",
])
def test_the_question_after_a_greeting_is_answered_by_code(data, question):
    reply = ask(data, question)
    assert reply.hus_answer.status == "answered"
    assert "Trợ lý AI" not in reply.reply


def test_only_a_leading_greeting_is_dropped():
    assert without_greeting("Chào bạn, học máy mấy tín?") == "học máy mấy tín?"
    assert without_greeting("chào ad, anh văn mấy tín") == "anh văn mấy tín"
    assert without_greeting("bạn khỏe không") == "bạn khỏe không"
    assert without_greeting("học máy mấy tín") == "học máy mấy tín"
