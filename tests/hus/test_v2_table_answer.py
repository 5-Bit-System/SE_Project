"""v2 table questions: the model fills in what is asked, code filters and concludes. Offline, on the real tables."""

import pytest
from langchain_core.runnables import RunnableLambda

from app.hus.citations import CitationResolver
from app.hus.rag_loader import HUSRAGData
from app.hus.v2.contracts import QuestionFlag
from app.hus.v2.flagging import check_flag, same_question_next_course
from app.hus.v2.program_table import ProgramTable
from app.hus.v2.table_answer import NO_ANSWER, TableAnswer, answer_table_question
from app.schemas.hus import HUSQuestion

CS, DS, MA, MI = "computer_science", "data_science", "mathematics", "mathematics_informatics"
VERSIONS = {CS: "QD3568-2023", DS: "QD3569-2023", MA: "QD3565-2023", MI: "QD3567-2023"}
LISTED = [("user", "có môn nào"), ("assistant", "Có 3 môn:\n- **MAT3507** — Cơ sở dữ liệu\n"
                                               "- **MAT3514** — Cấu trúc dữ liệu\n- **MAT3534** — Khai phá dữ liệu")]


@pytest.fixture(scope="module")
def data():
    return HUSRAGData.load_current()


@pytest.fixture(scope="module")
def tables(data):
    return {major: ProgramTable(data, major, version) for major, version in VERSIONS.items()}


def run(data, major, question, *fields, history=()):
    """Answer `question` with a model that returns `fields`, one item per call; also the number of calls."""
    left, calls = list(fields), []

    class Model:
        def with_structured_output(self, schema):
            def call(prompt):
                calls.append(prompt.to_string())
                return TableAnswer(**(left.pop(0) if len(left) > 1 else left[0]))
            return RunnableLambda(call)

    answer = answer_table_question(
        data, CitationResolver(data), question=HUSQuestion(question=question, major=major, version=VERSIONS[major]),
        flag=QuestionFlag(dataset="f2", intent="table_question", standalone_question=question),
        history=list(history), structured_model=Model())
    return answer, calls


def codes(answer):
    return answer.facts["course_codes"]


@pytest.mark.parametrize("major,question,block", [
    (MI, "môn nào trong định hướng tính toán khoa học ko có tiên quyết", "V.2.2"),
    (MA, "liệt kê môn trong định hướng cơ học mà ko cần tiên quyết", "V.2.3"),
    (CS, "môn nào ko cần tiên quyết trong khối V.2.2", "V.2.2"),
])
def test_a_block_without_free_courses_says_none(data, tables, major, question, block):
    assert all(tables[major].conditions(c.course_code) for c in tables[major].in_group(block))
    answer, _ = run(data, major, question, {"kind": "filter", "blocks": [block], "prerequisites": "none"})
    assert answer.reply.startswith(f"Không có môn nào. Mọi học phần ở khối {block} đều có môn cần học trước. [1]")


def test_not_needing_a_course_is_read_from_its_prerequisites(data, tables):
    answer, _ = run(data, CS, "khối V.2.2 cái nào ko cần học máy",
                    {"kind": "filter", "blocks": ["V.2.2"], "not_needs": ["MAT3533"]})
    assert codes(answer) == [c for c in tables[CS].courses if c in {x.course_code for x in tables[CS].in_group("V.2.2")}
                             and "MAT3533" not in tables[CS].direct(c)]
    assert "MAT3562E" not in codes(answer) and "MAT3534" in codes(answer)


def test_a_filter_the_question_does_not_state_is_dropped(data):
    stale = {"kind": "filter", "course_type": "elective", "topic": "thống kê", "topic_codes": ["MAT3387"],
             "credits": 3, "limit": 2, "not_needs": ["MAT3387"]}
    answer, _ = run(data, DS, "có những môn nào về thống kê", stale)
    # The required course is back, and the title holding the topic is found although the model left it out.
    assert {"MAT2323", "MAT3386", "MAT3387"} == set(codes(answer))


@pytest.mark.parametrize("question,expected", [
    ("trong đó môn nào bắt buộc", ["MAT3507", "MAT3514"]), ("mấy môn đó cái nào ko bắt buộc", ["MAT3534"]),
    ("cái nào trong đó cần học csdl trước", ["MAT3534"]),
])
def test_a_filter_over_the_courses_just_listed(data, question, expected):
    fields = {"kind": "filter", "needs": ["MAT3507"]}
    answer, _ = run(data, CS, question, fields, history=LISTED)
    assert codes(answer) == expected and "trong các môn vừa nêu" in answer.reply


def test_most_credits_and_a_limit_are_worded_as_a_part_of_the_whole(data):
    answer, _ = run(data, CS, "mấy môn đó nhiều tín nhất", {"kind": "filter"}, history=LISTED)
    assert "Trong 3 học phần trong các môn vừa nêu, nhiều tín chỉ nhất là 2 môn sau, mỗi môn 4 tín chỉ" in answer.reply
    answer, _ = run(data, CS, "cho xin 2 môn trong đó", {"kind": "filter", "limit": 2}, history=LISTED)
    assert "2 trong số 3 học phần" in answer.reply and len(codes(answer)) == 2


@pytest.mark.parametrize("major,fields,start", [
    (MI, {"targets": ["MAT3370"], "learned": ["MAT2405"]}, "Được. Thống kê Bayes cần học trước Xác suất, và bạn đã học đủ"),
    (DS, {"targets": ["MAT3533"], "learned": ["MAT2323"]}, "Được. "),
    (DS, {"targets": ["MAT3533"], "not_learned": ["MAT2323"]}, "Chưa được. "),
    (MI, {"targets": ["MAT3508"], "learned": ["MAT3507"]}, "Chưa đủ. "),
    (CS, {"targets": ["MAT2502", "MAT2503"]}, "Giải tích 2 phải học trước Giải tích 3."),
    (CS, {"targets": ["MAT3507", "MAT3514"]}, "Cơ sở dữ liệu và Cấu trúc dữ liệu và thuật toán không cần học trước nhau"),
    (CS, {"targets": ["MAT2501"], "learned": ["MAT3507"]}, "Bảng không ghi môn học trước của Giải tích 1"),
])
def test_whether_a_course_may_be_taken_is_decided_by_code(data, major, fields, start):
    answer, calls = run(data, major, "học môn này được chưa", {"kind": "eligibility", **fields})
    assert answer.reply.startswith(start) and len(calls) == 1


def test_a_failed_course_blocks_the_ones_behind_it(data):
    answer, _ = run(data, MA, "rớt gt2 thì không học được những môn nào", {"kind": "eligibility", "not_learned": ["MAT2303"]})
    # MAT2304 needs it directly; MAT3301 only through MAT2304.
    assert {"MAT2304", "MAT3301"} <= set(codes(answer)) and "MAT2300" not in codes(answer)


def test_a_cell_that_was_never_split_up_is_still_a_condition(data, tables):
    assert not tables[MA].courses["MAT3423"].prerequisites
    assert tables[MA].conditions("MAT3423") == [{"MAT2314"}, {"MAT3402"}]
    assert "MAT3423" in tables[MA].blocked_by({"MAT2303"})


@pytest.mark.parametrize("major", VERSIONS)
def test_every_written_prerequisite_is_a_condition(tables, major):
    for code, course in tables[major].courses.items():
        assert bool(tables[major].conditions(code)) is (tables[major].before(course) != "không ghi"), code


@pytest.mark.parametrize("major", VERSIONS)
def test_a_path_never_puts_a_course_before_what_it_needs(tables, major):
    table = tables[major]
    for target in table.courses:
        path = [*table.path_to(target), target]
        assert len(path) == len(set(path))
        for place, code in enumerate(path):
            for options in table.conditions(code):
                assert not options & set(table.courses) or options & set(path[:place]), (target, code)


def test_the_path_is_numbered(data):
    answer, _ = run(data, MI, "liệt kê cả chuỗi môn để tới học máy", {"kind": "path", "targets": ["MAT3533"]})
    assert "bạn đi qua 6 môn" in answer.reply and "\n7. **MAT3533**" in answer.reply


def test_fields_left_empty_are_asked_for_once_more(data):
    answer, calls = run(data, MI, "học xong xác suất thì học thống kê bayes được chưa", {"kind": "eligibility"},
                        {"kind": "eligibility", "targets": ["MAT3370"], "learned": ["MAT2405"]})
    assert answer.reply.startswith("Được.") and "chưa điền đủ ô" in calls[1]
    answer, calls = run(data, MI, "câu hỏi", {"kind": "filter"})
    assert answer.reply == NO_ANSWER and len(calls) == 2


@pytest.mark.parametrize("summary", ["Bạn cần 987 tín chỉ.", "Bạn học MAT9999 trước.", "Lịch sử hội thoại không ghi môn này."])
def test_an_explanation_that_cannot_be_trusted_is_refused(data, summary):
    answer, calls = run(data, CS, "câu hỏi", {"kind": "explain", "summary": summary})
    assert answer.reply == NO_ANSWER and len(calls) == 2


def test_a_parent_block_counts_the_courses_under_it(data, tables):
    answer, _ = run(data, DS, "khối V.2 khác khối V.1 chỗ nào", {
        "kind": "explain", "summary": "Hai khối khác nhau.", "group_keys": ["V.1", "V.2"]})
    assert len(tables[DS].in_group("V.2")) == 20 and "0 học phần" not in answer.reply.replace("20 học phần", "")


# --- "còn môn X" ------------------------------------------------------------

@pytest.mark.parametrize("intent,question,code", [
    ("prerequisites", "còn thị giác máy tính", "MAT3562E"), ("credits", "còn cơ sở dữ liệu thì sao", "MAT3507"),
    ("course_content", "thế còn học máy", "MAT3533"),
])
def test_the_next_course_keeps_the_last_question(data, intent, question, code):
    last = {"dataset": "f3" if intent == "course_content" else "f2", "intent": intent, "course_codes": ["MAT3534"]}
    got = same_question_next_course(question, last, data.f2_courses(major=CS, version=VERSIONS[CS]))
    assert (got.intent, got.course_codes) == (intent, [code])


@pytest.mark.parametrize("question", ["còn học máy học những gì", "còn môn nào khác không", "học máy"])
def test_a_new_question_is_left_to_the_flag_step(data, question):
    last = {"dataset": "f2", "intent": "credits"}
    assert same_question_next_course(question, last, data.f2_courses(major=CS, version=VERSIONS[CS])) is None
    assert same_question_next_course("còn học máy", {}, data.f2_courses(major=CS, version=VERSIONS[CS])) is None


@pytest.mark.parametrize("major,question,given", [
    (DS, "thích AI thì có môn tự chọn nào", {"intent": "course_list", "group_key": "V.2"}),
    (MA, "rớt gt2 thì ko học được những môn nào", {"intent": "dependents", "course_codes": ["MAT2303"]}),
    (MI, "liệt kê hết cả chuỗi môn để tới học máy", {"intent": "prerequisites", "course_codes": ["MAT3533"]}),
    (CS, "cái nào trong đó bắt buộc", {"intent": "course_list"}),
])
def test_these_wordings_go_to_the_table(data, major, question, given):
    flag = QuestionFlag(dataset="f2", standalone_question=question, **given)
    got = check_flag(flag, question=question, courses=data.f2_courses(major=major, version=VERSIONS[major]),
                     groups=data.f2_group_rules(major=major, version=VERSIONS[major]))
    assert got.intent == "table_question"
