"""#257: career questions about a program year were refused, and comparisons were refused by the answer LLM."""
import uuid

import pytest
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.memory import MemorySaver

from app.hus.citations import CitationResolver
from app.hus.graph.llm import ANSWER_PROMPT
from app.hus.graph.nodes import HUSGraphNodes
from app.hus.graph.schemas import RouteDecision
from app.hus.graph.workflow import build_hus_rag_graph, invoke_chat
from app.hus.rag_loader import HUSRAGData
from app.schemas.hus import HUSQuestion
from tests.hus.conftest import FakeHUSChatModel


class _OutOfScopeRouter(FakeHUSChatModel):
    """Replays the real Gemini router answer seen on 14-15/12: every question is out_of_scope."""

    def with_structured_output(self, schema):
        return RunnableLambda(lambda _p: RouteDecision(route="out_of_scope", standalone_query="x"))


@pytest.fixture(scope="module")
def graph():
    data = HUSRAGData.load_current()
    nodes = HUSGraphNodes(data, CitationResolver(data), chat_model=_OutOfScopeRouter())
    return build_hus_rag_graph(nodes, checkpointer=MemorySaver())


def _ask(graph, question):
    return invoke_chat(graph, HUSQuestion(question=question, major="computer_science", version="QD3568-2023"),
                       account_id=f"i257-{uuid.uuid4().hex[:6]}")


@pytest.mark.parametrize("question", [
    "Vị trí việc làm của chương trình chất lượng cao năm 2019 là gì?",
    "Cơ hội nghề nghiệp của chương trình chuẩn năm 2015?",
])
def test_career_question_with_a_year_is_answered_from_f1(graph, question):
    a = _ask(graph, question).hus_answer
    assert (a.status, a.dataset) == ("answered", "f1")


@pytest.mark.parametrize("question", [
    "Tỷ lệ sinh viên có việc làm sau một năm tốt nghiệp là bao nhiêu phần trăm?",
    "Mức lương trung bình khi ra trường năm 2019 là bao nhiêu?",
    "Bao nhiêu sinh viên có việc làm năm 2019?",
])
def test_employment_statistics_stay_out_of_scope(graph, question):
    assert _ask(graph, question).hus_answer.status == "no_information"


def test_answer_prompt_says_renamed_high_quality_programs_belong_to_the_major():
    # The CLC passages call the major "Máy tính và Khoa học thông tin", so Gemini treated them as another major.
    system = ANSWER_PROMPT.messages[0].prompt.template
    assert "đều thuộc ngành đang chọn" in system

