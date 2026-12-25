"""v3 tool tra_chuong_trinh: overview and course lists from the real tables. Offline."""

import pytest

from app.hus.citations import CitationResolver
from app.hus.rag_loader import HUSRAGData
from app.hus.v3.comparison import asked_comparison
from app.hus.v3.contracts import Scope
from app.hus.v3.tools_program import program

MAJOR, VERSION = "computer_science", "QD3568-2023"


@pytest.fixture(scope="module")
def data():
    return HUSRAGData.load_current()


@pytest.fixture(scope="module")
def scope(data):
    return Scope(data, CitationResolver(data), MAJOR, VERSION, "câu hỏi")


def courses(scope, result):
    return [scope.table.courses[c] for c in result.course_codes]


def check_block(result):
    assert result.found and result.dataset == "f2"
    assert "###" not in result.block and "Nguồn [" not in result.block and "Trạng thái" not in result.block
    assert [c.citation_id for c in result.citations] == ["1"]


@pytest.mark.parametrize("args", [{}, {"kieu": "tong_quan"}, {"kieu": "linh tinh"}])
def test_overview(scope, args):
    result = program(args, scope)
    check_block(result)
    assert not result.must_show and not result.course_codes
    assert "Tổng yêu cầu" in result.text and "K67" in result.text and "CÁC MÔN" not in result.text
    assert all(f"- {key} |" in result.text for key in scope.table.rules)


def test_overview_of_one_block(scope):
    result = program({"kieu": "tong_quan", "khoi": ["V.1"]}, scope)
    check_block(result)
    assert "- V.1 |" in result.text and "- I |" not in result.text


def test_all_electives(scope):
    result = program({"kieu": "danh_sach", "loai": "tu_chon"}, scope)
    check_block(result)
    assert result.must_show and result.course_codes
    assert {c.membership["course_type"] for c in courses(scope, result)} == {"elective"}
    assert all(f"- {code} |" in result.text and code in result.block for code in result.course_codes)


@pytest.mark.parametrize("key", ["V.1", "v.1", "khối V.1"])
def test_one_block(scope, key):
    result = program({"kieu": "danh_sach", "khoi": key}, scope)
    check_block(result)
    assert set(result.course_codes) == {c.course_code for c in scope.table.in_group("V.1")}


def test_two_blocks_share_one_citation(scope):
    first, second = (program({"khoi": [k]}, scope) for k in ("V.1", "III"))
    both = program({"khoi": ["III", "V.1"]}, scope)
    check_block(both)
    assert set(both.course_codes) == set(first.course_codes) | set(second.course_codes)
    pointers = set(both.citations[0].locator["json_pointers"])
    assert pointers >= set(first.citations[0].locator["json_pointers"])
    assert pointers >= set(second.citations[0].locator["json_pointers"])


def test_no_prerequisite_in_block(scope):
    result = program({"khoi": ["V.1"], "hoc_truoc": "khong_can"}, scope)
    check_block(result)
    assert all(scope.table.before(c) == "không ghi" for c in courses(scope, result))
    assert result.block.startswith("**") if result.course_codes else result.block.startswith("Không có môn nào")


def test_most_credits(scope):
    result = program({"kieu": "danh_sach", "xep_tin_chi": "nhieu_nhat"}, scope)
    best = max(c.course["credits"] for c in scope.table.courses.values())
    assert result.course_codes and {c.course["credits"] for c in courses(scope, result)} == {best}


def test_topic(scope):
    result = program({"chu_de": "thống kê"}, scope)
    check_block(result)
    assert result.course_codes and "thống kê" in result.block


def test_within_a_list_and_without_one(scope):
    listed = program({"khoi": "V.1"}, scope).course_codes[:3]
    result = program({"trong_cac_mon": listed, "tru_mon": listed[0]}, scope)
    assert result.course_codes == listed[1:]


def test_long_exclusion_list(scope):
    codes = list(scope.table.courses)
    assert program({"tru_mon": codes[:-1]}, scope).course_codes == codes[-1:]


@pytest.mark.parametrize("args", [{"so_tin_chi": 99}, {"loai": "tu_chon", "khoi": ["I"], "so_tin_chi": "99"}])
def test_empty_result_is_an_answer(scope, args):
    result = program(args, scope)
    check_block(result)
    assert result.must_show and not result.course_codes
    assert result.block.startswith("Không có môn nào") and "Không có môn nào" in result.text


def test_unknown_block(scope):
    result = program({"khoi": ["XII"]}, scope)
    assert not result.found and "V.1" in result.text


def test_unknown_course_condition(scope):
    assert not program({"can_mon": ["môn không hề có"]}, scope).found


@pytest.mark.parametrize("args", [
    None, [], {"kieu": None, "khoi": None, "loai": "abc", "so_tin_chi": "nhiều"},
    {"kieu": 3, "khoi": [None, 1], "nganh": ["x"], "tru_mon": "không rõ", "xep_tin_chi": {}},
])
def test_bad_args_never_raise(scope, args):
    assert program(args, scope).text


MI = "mathematics_informatics"


def test_compare_two_programmes(scope):
    args = {"kieu": "danh_sach", "nganh": MI, "so_voi_nganh": MAJOR, "kieu_so": "chi_co"}
    result = program(args, scope)
    assert [c.citation_id for c in result.citations] == ["1", "2"] and result.must_show
    theirs = scope.for_major(MI).table.courses
    names = {c.course["course_name"].casefold() for c in scope.table.courses.values()}
    assert len(result.course_codes) == 24 and set(result.course_codes) <= set(theirs) - set(scope.table.courses)
    assert not [c for c in result.course_codes if theirs[c].course["course_name"].casefold() in names]
    assert "Toán tin có 24 môn mà Khoa học máy tính" in result.block and "Triết học" not in result.block
    assert "12 môn trùng tên nhưng khác mã" in result.block and "không phải quy định" in result.block
    shared = program({**args, "kieu_so": "chung"}, scope)
    assert "Triết học" in shared.block and not set(shared.course_codes) & set(result.course_codes)
    both = program({**args, "kieu_so": "khac_nhau"}, scope)
    assert set(result.course_codes) < set(both.course_codes) and "mà Toán tin không có" in both.block


@pytest.mark.parametrize("question", [
    "ok có môn nào của toán tin mà khoa học máy tính k được học k ?", "môn nào khmt không có mà toán tin có",
    "có môn nào không có ở khmt mà toán tin lại có", "toán tin học môn gì mà ngành mình không học"])
@pytest.mark.parametrize("first, second", [(MI, MAJOR), (MAJOR, MI)])
def test_the_question_decides_which_programme_lacks_the_courses(data, scope, question, first, second):
    place = Scope(data, scope.resolver, MAJOR, VERSION, question)
    result = program({"kieu": "danh_sach", "nganh": first, "so_voi_nganh": second}, place)
    assert result.block.startswith("**Toán tin có 24 môn mà")
    # The model forgets the second programme, or adds conditions nobody asked for.
    forgot = program({"kieu": "danh_sach", "nganh": first, "kieu_so": "chi_co"}, place)
    extra = program({"nganh": first, "so_voi_nganh": second, "khoi": ["V.1"], "chu_de": "toán tin", "tru_mon": ["MAT3500"],
                     "loai": "bat_buoc", "so_tin_chi": 2, "xep_tin_chi": "it_nhat", "hoc_truoc": "khong_can"}, place)
    bare = program({"kieu": "danh_sach", "nganh": first}, place)
    assert forgot.block == extra.block == bare.block == result.block


@pytest.mark.parametrize("question, expected", [
    ("so sánh các môn của toán tin và khmt", ("both", MI, MAJOR)), ("môn chung của khmt với toán tin", ("shared", MAJOR, MI)),
    ("toán tin và khmt có môn thống kê không", None), ("môn của toán tin", None), ("khác nhau thế nào", None),
    ("khối kiến thức chung của toán tin và khmt", None)])
def test_comparison_read_from_the_question(question, expected):
    assert asked_comparison(question, MAJOR) == expected


def test_how_two_programmes_differ_shows_both_sides(data, scope):
    place = Scope(data, scope.resolver, MAJOR, VERSION, "toán tin khác gì khoa học máy tính")
    block = program({"kieu": "tong_quan", "nganh": MI, "so_voi_nganh": MAJOR}, place).block
    assert "Toán tin cần 132 tín chỉ" in block and "mà Toán tin không có" in block


def test_compare_only_the_asked_courses(scope):
    place = Scope(scope.data, scope.resolver, MAJOR, VERSION, "môn bắt buộc khối V.1 của toán tin mà khmt không có")
    result = program({"kieu": "danh_sach", "nganh": MI, "so_voi_nganh": MAJOR, "khoi": ["V.1"]}, place)
    table = scope.for_major(MI).table
    assert result.course_codes and all("V.1" in table.groups_of(table.courses[c]) for c in result.course_codes)
    assert {table.courses[c].membership["course_type"] for c in result.course_codes} == {"required"}


@pytest.mark.parametrize("second", [MAJOR, "khác", None, 3])
def test_no_second_programme_is_a_plain_list(scope, second):
    assert program({"kieu": "danh_sach", "so_voi_nganh": second}, scope).whole == MAJOR


def test_whole_list_tells_the_total(scope):
    assert "Tổng yêu cầu 129 tín chỉ" in program({"kieu": "danh_sach"}, scope).text


def test_other_major(scope):
    result = program({"nganh": "data_science"}, scope)
    assert "Khoa học dữ liệu" in result.text
