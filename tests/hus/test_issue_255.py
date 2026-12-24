"""#255: F2 questions that list, count or add up courses of named groups (hard_v1 synthesis cases)."""

import pytest
from langgraph.checkpoint.memory import MemorySaver

from app.hus.citations import CitationResolver
from app.hus.graph.nodes import HUSGraphNodes
from app.hus.graph.workflow import build_hus_rag_graph, invoke_chat
from app.hus.rag_loader import HUSRAGData
from app.hus.text_utils import tokens
from app.schemas.hus import HUSQuestion

MAJOR_VERSION = {
    "data_science": "QD3569-2023",
    "mathematics": "QD3565-2023",
    "mathematics_informatics": "QD3567-2023",
    "computer_science": "QD3568-2023",
}


@pytest.fixture(scope="module")
def graph():
    data = HUSRAGData.load_current()
    return build_hus_rag_graph(HUSGraphNodes(data, CitationResolver(data), chat_model=None), checkpointer=MemorySaver())


def _ask(graph, question, major):
    reply = invoke_chat(graph, HUSQuestion(question=question, major=major, version=MAJOR_VERSION[major]), account_id="t255")
    return reply, f" {' '.join(tokens(reply.reply))} "


@pytest.mark.parametrize(("major", "question", "must_include"), [
    # mt09: the group title must win over the course "Khóa luận tốt nghiệp" named inside it
    ("data_science", "Các học phần thay thế khóa luận tốt nghiệp gồm những môn nào?", ["MAT3397", "MAT3398"]),
    # s03 / s08: "bao nhiêu học phần" must count the group's courses
    ("mathematics", "Nhóm định hướng Toán ứng dụng có bao nhiêu học phần và yêu cầu tối thiểu bao nhiêu tín chỉ?",
     ["16 hoc phan", "15 tin chi"]),
    ("computer_science", "Khối kiến thức ngành bắt buộc có bao nhiêu học phần và tổng bao nhiêu tín chỉ?",
     ["16 hoc phan", "49 tin chi"]),
    # s04: a range of groups, added up explicitly
    ("data_science", "Bốn nhóm tự chọn từ V.2.1 đến V.2.4 yêu cầu tối thiểu tổng cộng bao nhiêu tín chỉ?",
     ["4 + 6 + 9 + 9 = 28", "28 tin chi"]),
    # s05: words of the title in another order ("bắt buộc thuộc khối kiến thức ngành")
    ("mathematics_informatics", "Kể tên các học phần bắt buộc thuộc khối kiến thức ngành.",
     ["lap trinh huong doi tuong", "co so du lieu", "cau truc du lieu va thuat toan", "hoc may", "toan roi rac",
      "phuong trinh dao ham rieng"]),
    # s09: every thesis-replacement group, not the thesis group itself
    ("mathematics", "Sinh viên Toán học có những lựa chọn nào thay cho khóa luận tốt nghiệp?",
     ["MAT4071", "MAT4072", "MAT3362", "MAT3422"]),
    # s14: "ngoại ngữ B1" is the start of a segment of group I's title
    ("mathematics", "Ngoại ngữ B1 trong chương trình có những lựa chọn nào?",
     ["tieng anh", "tieng nga", "tieng phap", "tieng trung", "tieng duc", "tieng nhat", "tieng han"]),
    # s15: "kiến thức chung" is the first segment of group I's title
    ("data_science", "Trong khối kiến thức chung, những học phần nào không tính vào tổng tín chỉ chương trình?",
     ["CME1000", "PES1000", "khong tinh vao tong tin chi"]),
])
def test_group_listing_counting_and_sums(graph, major, question, must_include):
    reply, norm = _ask(graph, question, major)
    assert (reply.hus_answer.status, reply.hus_answer.dataset) == ("answered", "f2")
    missing = [m for m in must_include if f" {' '.join(tokens(m))} " not in norm and m not in reply.reply]
    assert not missing, reply.reply


# Guards: behaviour that must not change
@pytest.mark.parametrize(("major", "question", "field", "course"), [
    ("computer_science", "Khóa luận tốt nghiệp mấy tín chỉ?", "group_rules", None),
    ("data_science", "Khai phá dữ liệu mấy tín chỉ?", "credits", "MAT3534"),
    ("data_science", "CTĐT có bao nhiêu tín chỉ?", "program_credits", None),
])
def test_existing_routes_unchanged(graph, major, question, field, course):
    reply, _ = _ask(graph, question, major)
    facts = reply.hus_answer.facts or {}
    if field:
        assert facts.get("field") == field
    if course:
        assert facts.get("course_code") == course
