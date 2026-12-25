"""v3 tools thong_tin_mon and kiem_tra_hoc_truoc, offline on the real tables."""

import re

import pytest

from app.hus.citations import CitationResolver
from app.hus.rag_loader import HUSRAGData
from app.hus.v3.contracts import Scope
from app.hus.v3.tools_courses import course_info, prerequisites

CS, DS, MA, MI = "computer_science", "data_science", "mathematics", "mathematics_informatics"
VERSIONS = {CS: "QD3568-2023", DS: "QD3569-2023", MA: "QD3565-2023", MI: "QD3567-2023"}


@pytest.fixture(scope="module")
def data():
    return HUSRAGData.load_current()


@pytest.fixture(scope="module")
def resolver(data):
    return CitationResolver(data)


@pytest.fixture
def scope(data, resolver):
    def make(major=CS, question="q"):
        return Scope(data, resolver, major, VERSIONS[major], question)
    return make


def check(result):
    """No source or review lines in what is read or shown, and every marker has its citation."""
    for text in (result.text, result.block):
        assert "Nguồn [" not in text and "Trạng thái" not in text and "###" not in text
        assert all(1 <= int(n) <= len(result.citations) for n in re.findall(r"\[(\d+)\]", text))
    assert [c.citation_id for c in result.citations] == [str(i) for i in range(1, len(result.citations) + 1)]
    return result


@pytest.mark.parametrize("major", list(VERSIONS))
def test_course_facts_in_every_programme(scope, major):
    result = check(course_info({"mon": ["CME1000"]}, scope(major)))
    assert result.found and not result.must_show and result.dataset == "f2"
    assert result.course_codes == ["CME1000"] and result.citations
    assert "Số tín chỉ: 8 tín chỉ" in result.text and "không tính" in result.text
    assert "Môn phải học trước: nguồn không ghi" in result.text and "không cần" not in result.text


def test_course_info_by_name_and_other_major(scope):
    result = check(course_info({"mon": "Học máy", "nganh": DS}, scope(CS)))
    assert result.course_codes == ["MAT3533"]
    assert "lý thuyết 30, thực hành 30, tự học 90" in result.text
    assert "Thống kê ứng dụng" in result.block


def test_later_courses_say_everything_they_need(scope):
    line = next(x for x in course_info({"mon": ["MAT3507"]}, scope(MI)).text.split("\n") if "Môn cần môn này" in x)
    internship, _, ai = line.partition("; Nhập môn")
    assert "cách 1 là học cả MAT3507" in internship and "cách 2 là chỉ cần học MAT3304" in internship
    assert all(code in internship for code in ("MAT3359", "MAT1202", "MAT3304"))
    assert "MAT3508" in ai and "MAT1202" in ai and "cách" not in ai


def test_only_the_asked_course_is_explained(scope):
    asked = scope(DS, "Em học MAT2400 rồi nhưng chưa học Học máy thì đăng ký MAT3562 được không?")
    block = prerequisites({"mon_muon_hoc": ["MAT3562"], "da_hoc": ["MAT2400"], "chua_hoc": ["MAT3533"]}, asked).block
    assert block.startswith("Chưa đủ.") and "(MAT2301, ngoài ngành)" in block and "**MAT3533**" not in block


def test_twelve_courses(scope):
    codes = list(scope().table.courses)[:14]
    result = check(course_info({"mon": codes}, scope()))
    assert result.course_codes == codes and "Còn 2 môn" in result.text


def test_unknown_name_offers_similar(scope):
    result = check(course_info({"mon": ["Học máyy tính lượng"]}, scope()))
    assert not result.found and "Không có môn nào tên" in result.text


@pytest.mark.parametrize("args", [{}, None, {"mon": None}, {"mon": 5, "nganh": ["x"]}, {"mon": [None, {}]}])
def test_bad_arguments_never_raise(scope, args):
    assert not course_info(args, scope()).found
    assert not prerequisites(args, scope()).found


def test_verdict_is_held_in_the_block(scope):
    result = check(prerequisites({"mon_muon_hoc": "Học máy", "chua_hoc": ["MAT2323"]}, scope()))
    assert result.must_show and result.block == result.text and result.block.startswith("Chưa được.")
    assert result.course_codes[0] == "MAT3533" and len(result.citations) == 1


@pytest.mark.parametrize("major", list(VERSIONS))
def test_conditions_of_one_course(scope, major):
    table = scope(major).table
    code = next(c for c in table.courses if table.conditions(c))
    result = check(prerequisites({"mon_muon_hoc": [code]}, scope(major)))
    assert result.must_show and "cần học trước" in result.block
    free = next(c for c in table.courses if not table.conditions(c))
    assert "nguồn không ghi" in prerequisites({"mon_muon_hoc": [free]}, scope(major)).block


def test_chain_and_what_is_blocked(scope):
    chain = check(prerequisites({"mon_muon_hoc": ["MAT3533"], "ca_chuoi": True}, scope()))
    assert "theo thứ tự này" in chain.block
    blocked = check(prerequisites({"chua_hoc": ["MAT2505"]}, scope()))
    assert "MAT3507" in blocked.course_codes


@pytest.mark.parametrize("learned", [["Lập trình Python"], ["MAT2318"], []])
def test_course_of_another_programme_counts(scope, learned):
    place = scope(CS)
    table = place.table
    target = next(c for c in table.courses if any("MAT2318" in o for o in table.conditions(c)))
    result = prerequisites({"mon_muon_hoc": [target], "da_hoc": learned},
                           scope(CS, "mình học lập trình Python rồi, đăng ký được chưa"))
    assert "Lập trình Python (MAT2318, ngoài ngành)" in result.block and "nếu bạn đã học" not in result.block


def test_nothing_usable(scope):
    result = prerequisites({"mon_muon_hoc": ["môn không hề có"], "da_hoc": ["MAT2505"]}, scope())
    assert not result.found and not result.must_show and "mon_muon_hoc" in result.text
