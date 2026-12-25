"""English questions get English sentences; Vietnamese ones are left as they were. Offline."""

import pytest

from app.hus.citations import CitationResolver
from app.hus.rag_loader import HUSRAGData
from app.hus.v3 import english
from app.hus.v3.agent import AgentOutcome, system_prompt
from app.hus.v3.contracts import Scope
from app.hus.v3.tools_program import program
from app.hus.v3.workflow import settle


@pytest.fixture(scope="module")
def data():
    return HUSRAGData.load_current()


def scope_of(data, question):
    return Scope(data, CitationResolver(data), "computer_science", "QD3568-2023", question)


@pytest.mark.parametrize("question", [
    "I want to become an AI engineer, which electives should I choose?",
    "Is this course required in this semester?",
    "How many credits do I need to graduate?",
    "What are the prerequisites of Cơ sở dữ liệu?",
    "Hãy trả lời bằng tiếng Anh: môn Cơ sở dữ liệu học gì?",
])
def test_english_wanted(question):
    assert english.wanted(question)


@pytest.mark.parametrize("question", [
    "Tốt nghiệp cần bao nhiêu tín chỉ?", "mon co so du lieu may tin chi", "the thi can hoc gi truoc",
    "Môn Machine Learning is what?  trả lời bằng tiếng Việt", "MAT3507?",
])
def test_vietnamese_stays(question):
    assert not english.wanted(question)
    assert english.render("Chương trình yêu cầu **129 tín chỉ**.", question).endswith("tín chỉ**.")
    assert "English" not in system_prompt_tail(question)


def system_prompt_tail(question):
    return english.instruction(question)


def test_prompt_asks_for_english(data):
    assert system_prompt(scope_of(data, "How many credits do I need to graduate?")).endswith(english.INSTRUCTION)


def test_graduation_credits_in_english(data):
    scope = scope_of(data, "How many credits do I need to graduate?")
    answer = settle(AgentOutcome("{{KQ1}}", [program({}, scope)], 2), scope)
    reply = english.render(answer.reply, scope.question)
    assert "The programme requires **129 credits**." in reply
    assert "tín chỉ" not in reply.split("Nguồn [")[0]
    assert "Nguồn [1]:" in reply


@pytest.mark.parametrize("text", [
    "You need 999 credits to graduate.", "You can take this course.",
    "The university has not published this.",
])
def test_english_text_is_still_checked(data, text):
    scope = scope_of(data, "How many credits do I need to graduate?")
    answer = settle(AgentOutcome(text, [program({}, scope)], 2), scope)
    assert text not in answer.reply


def test_english_is_not_rejected_as_bad_vietnamese():
    found = ["badly written Vietnamese", "number not in the data: 9"]
    assert english.relevant(found, "What does the course cover?") == found[1:]
    assert english.relevant(found, "Môn này học gì?") == found
