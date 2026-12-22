"""Lookup serves only the current programmes: replaced ones are neither retrieved, cited nor downloadable."""

import json

import pytest
from langgraph.checkpoint.memory import MemorySaver

from app.hus.citation_assets import DEFAULT_ASSET_ROOT, CitationAssetError
from app.hus.citations import CitationResolver
from app.hus.graph.nodes import HUSGraphNodes
from app.hus.graph.workflow import build_hus_rag_graph, invoke_chat
from app.hus.portable_adapter import SUPERSEDED_SOURCES
from app.hus.rag_loader import HUSRAGData
from app.schemas.hus import HUSQuestion

MAJORS = {"mathematics": "QD3565-2023", "mathematics_informatics": "QD3567-2023",
          "computer_science": "QD3568-2023", "data_science": "QD3569-2023"}
OLD_PDF = "2bc81e20fa37d37234cdb50862bdcbd2c1ae0fb4b136a7612a56da34fb712920"  # Toán học 2015


@pytest.fixture(scope="module")
def data():
    return HUSRAGData.load_current()


@pytest.fixture(scope="module")
def ask(data):
    graph = build_hus_rag_graph(HUSGraphNodes(data, CitationResolver(data), chat_model=None),
                                checkpointer=MemorySaver())

    def _ask(question, major="computer_science"):
        return invoke_chat(graph, HUSQuestion(question=question, major=major, version=MAJORS[major]),
                           account_id=f"{major}-{question}").hus_answer

    return _ask


def _f1(data):
    return [c for major in MAJORS for c in data.chunks("f1", major=major)]


def test_superseded_sources_are_the_only_ones_hidden(data):
    history = _f1(HUSRAGData.load_current(include_superseded=True))
    served = _f1(data)
    assert {c.metadata["document_id"] for c in history} - {c.metadata["document_id"] for c in served} == (
        SUPERSEDED_SOURCES - {"8afffd3cada3d048"})  # that duplicate PDF never had passages of its own
    assert len(served) == sum(c.metadata["document_id"] not in SUPERSEDED_SOURCES for c in history) == 40
    assert {c.version for c in served} == {"2023", "unknown"}
    assert {c.metadata["program_variant"] for c in served} == {"standard", "talent", "unknown"}
    assert not SUPERSEDED_SOURCES & set(data.citation_context["sources"])


def test_old_files_are_gone_and_every_registered_file_exists(data):
    registry = json.loads((DEFAULT_ASSET_ROOT / "registry.json").read_bytes())
    on_disk = {p.stem for p in (DEFAULT_ASSET_ROOT / "files").iterdir()}
    assert on_disk == set(registry["assets"]) == set(registry["bindings"].values())
    resolver = CitationResolver(data)
    assert resolver.assets.problem is None and on_disk <= resolver.assets.allowed
    assert OLD_PDF not in resolver.assets.allowed
    with pytest.raises(CitationAssetError) as error:
        resolver.assets.read(OLD_PDF)
    assert error.value.status == 404


@pytest.mark.parametrize("question", [
    "Vị trí việc làm của chương trình chất lượng cao năm 2019 là gì?",
    "Cơ hội nghề nghiệp của chương trình chuẩn năm 2015?",
    "Còn hệ CLC thì sao?",
    "Mục tiêu của chương trình tiên tiến là gì?",
    "Theo edition 2015 hệ chuẩn, khả năng học tiếp thế nào?",
    "Tổng số tín chỉ của chương trình năm 2019?",
    "Mục tiêu chương trình ban hành năm 2015 là gì?",
    "Cơ hội nghề nghiệp của chương trình đào tạo áp dụng năm 2015?",
    "Tổng số tín chỉ của chương trình năm 2021?",
])
def test_questions_about_old_programs_are_not_answered_from_the_current_one(ask, question):
    answer = ask(question)
    assert answer.status == "no_information" and not answer.citations
    assert "2023" in answer.reply


@pytest.mark.parametrize(("question", "major"), [
    ("Ngành mình bắt đầu tuyển sinh từ năm nào?", "computer_science"),
    ("Ngành này có tuyển sinh từ năm 2012 không?", "computer_science"),
    ("Chương trình có đào tạo nguồn nhân lực chất lượng cao không?", "computer_science"),
    ("Mục tiêu của chương trình đào tạo tài năng là gì?", "mathematics"),
    ("Tổng số tín chỉ của chương trình năm 2023?", "data_science"),
    ("Tổng số tín chỉ của chương trình năm 2022?", "data_science"),
])
def test_similar_questions_about_the_current_program_still_work(ask, question, major):
    assert ask(question, major).status == "answered"


def test_old_program_named_with_its_major_is_refused(ask):
    answer = ask("Mục tiêu chương trình ngành Toán học ban hành năm 2015", "mathematics")
    assert answer.status == "no_information" and not answer.citations
