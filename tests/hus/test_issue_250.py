"""Issue #250: beta feedback BL-002, BL-004, BL-006, BL-007 reproduced on production (no LLM)."""

from __future__ import annotations

import pytest
from langchain_core.documents import Document
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.checkpoint.memory import MemorySaver

from app.hus.citations import CitationResolver
from app.hus.graph import nodes as nodes_module
from app.hus.graph.nodes import HUSGraphNodes, fallback_route_decision
from app.hus.graph.workflow import build_hus_rag_graph, invoke_chat
from app.hus.rag_loader import HUSRAGData
from app.hus.release_text import strip_page_markers
from app.hus.retrieval import _body
from app.schemas.hus import HUSQuestion

F1_GOALS_CHUNK = "a434674194e7e8479130328b923bf7a3"  # CLC 2019 PDF "2. Mục tiêu của chương trình đào tạo"
F1_DOCX_GOALS_CHUNK = "c7ba6206d0dd89a4366c16fa118134d9"  # docx quote starting "## 2. Mục tiêu của chương trình đào tạo"
F3_TOPICS_CHUNK = "0163387817f3140d8e885cf23f36b4bf"  # F3 reference overview with a topic list


@pytest.fixture(scope="module")
def rag_data() -> HUSRAGData:
    # These formatting rules were reported on passages Lookup no longer serves (superseded programmes).
    return HUSRAGData.load_current(include_superseded=True)


@pytest.fixture(scope="module")
def nodes(rag_data):
    return HUSGraphNodes(rag_data, CitationResolver(rag_data), chat_model=None)


@pytest.fixture()
def ask(nodes):
    graph = build_hus_rag_graph(nodes, checkpointer=MemorySaver())

    def _ask(question, *, major="computer_science", version="QD3568-2023"):
        return invoke_chat(
            graph,
            HUSQuestion(question=question, major=major, version=version, allow_generated_reference=True),
            account_id="i250",
        ).hus_answer

    return _ask


def _extractive(nodes, chunk_id):
    chunk = nodes._chunk_by_id[chunk_id]
    doc = Document(page_content=strip_page_markers(_body(chunk)), metadata={"chunk_id": chunk_id})
    return doc.page_content, nodes._extractive_reply({"retrieved_docs": [doc]}, [], [])["reply"]


# BL-002: extractive F1 answers keep PDF hard wraps and page numbers
def test_extractive_f1_reply_joins_pdf_wrapped_lines(nodes):
    source, reply = _extractive(nodes, F1_GOALS_CHUNK)
    assert "\n4\n" in source  # page number inside the paragraph, as seen on production
    assert ("Mục tiêu chung của chương trình Máy tính và Khoa học Thông tin chất lượng cao (MT&KHTT CLC) "
            "là đào tạo nguồn nhân lực") in reply
    assert "trong quá trình đào tạo, qua đó" in reply
    assert not any(line.strip().isdigit() for line in reply.splitlines())


def test_extractive_f1_reply_keeps_headings_and_bullets(nodes):
    source, reply = _extractive(nodes, F1_GOALS_CHUNK)
    assert reply.splitlines()[:2] == ["Chương trình chất lượng cao:", "[1] " + source.splitlines()[0]]
    count = lambda text: sum(line.startswith("+ ") for line in text.splitlines())  # noqa: E731
    assert count(reply) == count(source) > 0


def test_extractive_f1_reply_shows_markdown_headings_as_text(nodes):
    source, reply = _extractive(nodes, F1_DOCX_GOALS_CHUNK)
    assert source.startswith("## 2. Mục tiêu của chương trình đào tạo")
    assert reply.startswith("Chương trình chuẩn:\n[1] 2. Mục tiêu của chương trình đào tạo\n")
    for chunk_id, chunk in nodes._chunk_by_id.items():
        if chunk.dataset == "f1":
            _, reply = _extractive(nodes, chunk_id)
            assert not any(line.removeprefix("[1] ").startswith("#") for line in reply.splitlines()), chunk_id


def test_extractive_f3_reply_is_unchanged(nodes):
    source, reply = _extractive(nodes, F3_TOPICS_CHUNK)
    assert reply == "[1] " + source.strip()


# BL-004: course context lasts until another course is asked
def test_course_followup_survives_many_unrelated_turns(ask):
    assert ask("Giải tích 3 mấy tín chỉ?").facts["course_code"] == "MAT2503"
    for question in ["Tổng số tín chỉ của chương trình là bao nhiêu?", "Xin chào", "Xin chào", "Xin chào", "Xin chào"]:
        ask(question)
    answer = ask("môn đó có tiên quyết gì?")
    assert answer.status == "answered" and answer.facts["course_code"] == "MAT2503"


def test_course_followup_uses_the_latest_course(ask):
    ask("Giải tích 3 mấy tín chỉ?")
    ask("Đại số tuyến tính mấy tín chỉ?")
    ask("Xin chào")
    assert ask("môn đó có tiên quyết gì?").facts["course_code"] == "MAT2400"


def test_bare_how_to_study_followup_uses_previous_course(ask):
    ask("Giải tích 3 mấy tín chỉ?")
    answer = ask("học như thế nào ?")
    assert answer.status == "answered" and answer.dataset == "f3"
    assert answer.facts["course_code"] == "MAT2503"


def test_bare_how_to_study_without_course_still_asks(ask):
    assert ask("học như thế nào ?").status == "needs_clarification"


# BL-006 regression (fixed by #239): phrasing from the report
def test_named_course_how_to_study_is_f3(ask):
    answer = ask("tôi muốn biết đại số tuyến tính học như thế nào")
    assert answer.status == "answered" and answer.dataset == "f3" and answer.facts["course_code"] == "MAT2400"


# BL-007: prerequisites show the course name next to the code
def test_prerequisite_shows_course_name(ask):
    answer = ask("học phần tiên quyết của giải tích 3")
    assert answer.status == "answered" and "MAT2502 (Giải tích 2)" in answer.reply


def test_prerequisite_names_codes_from_other_programs(ask):
    reply = ask("Học máy cần học môn gì trước?").reply
    assert "MAT2406 (Thống kê ứng dụng)" in reply and "MAT2323 (Xác suất - Thống kê)" in reply


# BL-002 follow-up: F1 answers mixed passages of the high-quality / talent programs into the
# selected standard program, each with its own source heading numbering.
def test_f1_reply_groups_passages_by_program_type_standard_first(ask):
    reply = ask("Mục tiêu của chương trình đào tạo là gì?").reply
    assert reply.startswith("Chương trình chuẩn:\n[1] ")
    clc = reply.index("\n\nChương trình chất lượng cao:\n[")
    assert reply.index("Mục tiêu của chương trình Khoa học máy tính và thông tin") < clc < reply.index("MT&KHTT CLC")
    assert "MT&KHTT CLC" not in reply[:clc]


def test_f1_reply_keeps_standard_program_when_talent_ranks_first(ask):
    reply = ask("Mục tiêu của chương trình đào tạo là gì?", major="mathematics", version="QD3565-2023").reply
    assert reply.startswith("Chương trình chuẩn:\n[1] ")
    talent = reply.index("\n\nChương trình tài năng:\n[")
    assert reply.index("Chương trình đào tạo Toán học nhằm đào tạo các cử nhân khoa học chuyên sâu") < talent
    assert "tài năng" not in reply[:talent]


def test_f1_retrieval_adds_a_standard_passage_when_none_ranked(nodes, monkeypatch):
    real = nodes_module.HUSHybridRetriever

    class OnlyOtherProgramsFirst(real):
        def invoke(self, query, *args, **kwargs):
            docs = super().invoke(query, *args, **kwargs)
            if self.scope.program_variant is None:
                docs = [d for d in docs if d.metadata.get("program_variant") not in ("standard", "unknown")]
            return docs

    monkeypatch.setattr(nodes_module, "HUSHybridRetriever", OnlyOtherProgramsFirst)
    question = "Mục tiêu của chương trình đào tạo là gì?"
    docs = nodes.hybrid_retrieve({
        "request": HUSQuestion(question=question, major="computer_science", version="QD3568-2023").model_dump(),
        "route": "f1", "field": "objectives", "standalone_query": question, "version": "QD3568-2023",
    })["retrieved_docs"]
    assert docs[0].metadata["program_variant"] == "standard"
    assert {d.metadata["program_variant"] for d in docs[1:3]} == {"high_quality"}


class _RecordingChatModel(BaseChatModel):
    prompts: list[str] = []

    @property
    def _llm_type(self) -> str:
        return "recording"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.prompts.append("\n".join(str(m.content) for m in messages))
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content="Mục tiêu đào tạo [1]."))])


def test_llm_prompt_labels_f1_passages_with_program_type(rag_data):
    model = _RecordingChatModel(prompts=[])
    graph = build_hus_rag_graph(HUSGraphNodes(rag_data, CitationResolver(rag_data), chat_model=model),
                                checkpointer=MemorySaver())
    invoke_chat(graph, HUSQuestion(question="Mục tiêu của chương trình đào tạo là gì?",
                                   major="computer_science", version="QD3568-2023"), account_id="i250-llm")
    prompt = next(p for p in model.prompts if "(f1/" in p)
    assert "(f1/objectives - Chương trình chuẩn)" in prompt
    assert "(f1/objectives - Chương trình chất lượng cao)" in prompt


# Follow-up: without the LLM, career / further-study questions phrased as "làm việc ở đâu",
# "học tiếp lên trình độ nào" were asked to clarify the major (all 4 programs on production).
@pytest.mark.parametrize(("question", "field"), [
    ("Sinh viên tốt nghiệp có thể làm việc ở đâu?", "careers"),
    ("Tốt nghiệp Toán học thì có thể làm việc ở những đâu?", "careers"),
    ("Người tốt nghiệp KHMTTT có thể đảm nhiệm những công việc gì?", "careers"),
    ("Ở edition chưa xác định, vị trí lập trình viên và quản trị dự án của KHDL được nêu kèm điều kiện nào?",
     "careers"),
    ("Với hệ tài năng ngành Toán học, bản PDF edition 2015 liệt kê cơ hội nghề nghiệp sau tốt nghiệp thế nào?",
     "careers"),
    ("Sau khi tốt nghiệp có thể học tiếp lên trình độ nào?", "further_study"),
    ("Nếu muốn học tiếp sau KHMTTT thì có những hướng nào?", "further_study"),
    ("Theo edition 2015 hệ chuẩn, tài liệu ngành Toán học trình bày khả năng học cao hơn như thế nào?",
     "further_study"),
    ("Theo bản PDF edition 2015 hệ chuẩn ngành Toán học, khả năng học tập nâng cao dựa trên những kiến thức "
     "và kỹ năng nào?", "further_study"),
    ("Theo edition 2023 hệ chuẩn, các lĩnh vực học tiếp Thạc sĩ và Tiến sĩ của KHMTTT được liệt kê thế nào?",
     "further_study"),
])
def test_fallback_routes_career_and_further_study_phrasings(question, field):
    decision = fallback_route_decision(question)
    assert (decision.route, decision.field) == ("f1", field)


@pytest.mark.parametrize(("question", "code", "expected"), [
    ("Học xong giải tích 2 thì học tiếp môn gì?", "MAT2502", ("f2", "course_info")),
    ("MAT2400 có thể làm gì?", None, ("f2", "course_info")),
    ("Liệt kê các môn của chương trình", None, ("f2", "program_course_list")),
    ("Bạn có thể làm gì?", None, ("clarify", None)),
])
def test_fallback_keeps_course_and_program_list_questions(question, code, expected):
    decision = fallback_route_decision(question, detected_code=code)
    assert (decision.route, decision.field) == expected


@pytest.mark.parametrize(("question", "major", "version"), [
    ("Sinh viên tốt nghiệp có thể làm việc ở đâu?", "computer_science", "QD3568-2023"),
    ("Sau khi tốt nghiệp có thể học tiếp lên trình độ nào?", "mathematics", "QD3565-2023"),
])
def test_career_questions_are_answered_without_llm(ask, question, major, version):
    answer = ask(question, major=major, version=version)
    assert answer.status == "answered" and answer.dataset == "f1" and answer.citations
