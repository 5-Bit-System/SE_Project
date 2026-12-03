"""Regression for scoped catalog facts reported in the local HUS audit."""

import pytest
from fastapi.testclient import TestClient

from app.hus.demo import app

MATH = ("mathematics", "QD3565-2023")
MATH_IT = ("mathematics_informatics", "QD3567-2023")
CS = ("computer_science", "QD3568-2023")
DS = ("data_science", "QD3569-2023")


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("HUS_LLM_ENABLED", "false")
    monkeypatch.setenv("HUS_LLM_AUTO", "false")
    with TestClient(app) as api:
        yield api


def ask(client, scope, question, **hints):
    major, version = scope
    response = client.post("/hus/chat", json={"question": question, "major": major, "version": version, **hints})
    assert response.status_code == 200
    return response.json()["hus_answer"]


@pytest.mark.parametrize(("scope", "question", "code", "field", "value"), [
    (MATH, "Tên tiếng Việt đầy đủ của học phần MAT2304 là gì?", "MAT2304", "name", "Giải tích 3"),
    (MATH_IT, "Tên tiếng Anh của học phần MAT3507 là gì?", "MAT3507", "name", "Databases"),
    (MATH_IT, "CSDL mấy tc z ạ?", "MAT3507", "credits", 4),
    (MATH, "MAT2300 được tính mấy TC?", "MAT2300", "credits", 4),
    (MATH, "MAT2300 có 4 tín chỉ đúng không?", "MAT2300", "credits", 4),
    (CS, "HĐH mấy tc vậy?", "MAT3550E", "credits", 3),
    (CS, "Principles of Operating Systems mấy tc?", "MAT3550E", "credits", 3),
    (CS, "Discrete Mathematics bao nhiêu tín chỉ?", "MAT3500", "credits", 4),
    (MATH_IT, "Em học ngành Toán tin, CSDL mấy tc?", "MAT3507", "credits", 4),
    (DS, "Môn CSDL Web mấy tc?", "MAT3385", "credits", 3),
    (DS, "Nếu chỉ ghi tải học của môn Phân tích chuỗi thời gian vào bảng riêng của em thì ghi mấy tín chỉ?",
     "MAT3388", "credits", 3),
    (CS, "Không hỏi mấy tc của CSDL, HĐH mấy tc?", "MAT3550E", "credits", 3),
    (MATH, "MAT2306 đòi hỏi những học phần gì làm nền trước khi vào môn?", "MAT2306", "prerequisites",
     ["MAT2304\nMAT2314"]),
    (MATH, "Khối giờ lên lớp, thực hành và tự học của MAT2300 ghi bao nhiêu?", "MAT2300", "hours",
     {"lecture": 45, "practice": 30, "self_study": 125}),
    (MATH_IT, "Học phần MAT3514 có tên bằng tiếng Anh là gì?", "MAT3514", "name", "Data Structures and Algorithms"),
    (CS, "Trước khi học MAT3374, bảng chương trình liệt kê điều kiện đầu vào nào?", "MAT3374", "prerequisites",
     ["MAT1202\nMAT3507"]),
    (CS, "Cho em tên tiếng Anh đầy đủ của học phần MAT1205E để tra cứu tài liệu.", "MAT1205E", "name",
     "English for Computer Science"),
    (CS, "Công nghệ phần mềm MAT1207 được chia bao nhiêu giờ lý thuyết, thực hành, tự học?", "MAT1207", "hours",
     {"lecture": 22, "practice": 46, "self_study": 82}),
    (DS, "MAT3399 thì trước đó chương trình đòi em đã học môn nào rồi?", "MAT3399", "prerequisites", ["MAT3533"]),
    (CS, "Thiết kế và đánh giá thuật toán có mấy tín chỉ?", "MAT3552E", "credits", 3),
    (CS, "Nếu em học MAT1204 thì cần học trước môn nào?", "MAT1204", "prerequisites", ["MAT3507\nMAT3514"]),
    (DS, "Nếu mình học môn Phương pháp nghiên cứu khoa học, cần học những môn nào trước?",
     "MAT1204", "prerequisites", ["MAT3507\nMAT3514"]),
    (MATH, "ĐSTT 1 mấy tín vậy?", "MAT2300", "credits", 4),
    (MATH, "MAT2300 có mấy tín?", "MAT2300", "credits", 4),
])
def test_scoped_catalog_fact(client, scope, question, code, field, value):
    answer = ask(client, scope, question)
    assert answer["status"] == "answered"
    assert answer["dataset"] == "f2"
    assert (answer["major"], answer["version"]) == scope
    assert answer["facts"]["course_code"] == code
    assert answer["facts"]["field"] == field
    assert answer["facts"]["value"] == value
    assert answer["citations"]


@pytest.mark.parametrize("ending", ["ạ", "vậy", "nhỉ"])
def test_prerequisite_lookup_allows_polite_question_endings(client, ending):
    answer = ask(client, CS, f"Nếu em học MAT1204 thì cần học trước môn nào {ending}?")
    assert answer["status"] == "answered"
    assert answer["facts"]["course_code"] == "MAT1204"
    assert answer["facts"]["field"] == "prerequisites"
    assert answer["facts"]["value"] == ["MAT3507\nMAT3514"]
    assert answer["citations"]

    blocked = ask(client, CS, f"Nếu em học lại MAT1204 thì cần học trước môn nào {ending}?")
    assert blocked["status"] == "no_information"
    assert not blocked["facts"] and not blocked["citations"]


@pytest.mark.parametrize("question", [
    "Nội dung môn Thiết kế và đánh giá thuật toán gồm những gì?",
    "Môn Thiết kế và đánh giá thuật toán gồm những gì?",
])
def test_course_title_does_not_create_an_assessment_request_in_f3(client, question):
    blocked = ask(client, CS, question)
    assert blocked["diagnostic"]["code"] == "permission_required" and not blocked["citations"]

    answer = ask(client, CS, question, allow_generated_reference=True)
    assert answer["status"] == "answered" and answer["dataset"] == "f3"
    assert answer["citations"]
    assert all(c["metadata"]["course_code"] == "MAT3552E" and c["metadata"]["field"] == "content"
               and c["display_label"] == "kiến thức AI" for c in answer["citations"])


def test_course_title_filter_keeps_a_separately_requested_assessment(client):
    answer = ask(client, CS, "Nội dung môn Thiết kế và đánh giá thuật toán và gợi ý đánh giá là gì?",
                 allow_generated_reference=True)
    assert answer["diagnostic"]["code"] == "unsupported_operation" and not answer["citations"]


@pytest.mark.parametrize(("scope", "question", "hints"), [
    (MATH, "HĐH mấy tc vậy?", {}),
    (MATH_IT, "Môn CSDL, mã MAT3514, mấy tc?", {}),
    (MATH_IT, "CSDL và MAT3514 mấy tc?", {}),
    (MATH_IT, "HĐH, mã MAT3507, mấy tc?", {}),
    (MATH_IT, "Principles of Operating Systems, mã MAT3507, mấy tc?", {}),
    (CS, "Discrete Mathematics bên ngành Toán học mấy tc?", {}),
    (CS, "Không hỏi mấy tc của MAT3507, MAT3550E mấy tc?", {}),
    (CS, "Không hỏi mấy tc của MAT3550E.", {"dataset": "f2", "field": "credits"}),
    (CS, "HĐH mấy tc nếu học lại?", {}),
    (CS, "HĐH mấy tc sau khi miễn thực hành?", {}),
    (MATH, "MAT2300 không được tính mấy TC?", {}),
    (MATH, "MAT2300 không tính bao nhiêu tín chỉ?", {}),
    (MATH, "MAT2300 không được tính bao nhiêu tín chỉ?", {"dataset": "f2", "field": "credits"}),
    (MATH, "MAT2300 không có mấy tín chỉ?", {"dataset": "f2", "field": "course_info"}),
    (MATH_IT, "Tổng tín chỉ toàn khóa của chương trình Toán tin và CSDL mấy tc?", {}),
    (CS, "Giới thiệu ngành và cho biết MAT3550E mấy tc?", {}),
    (MATH_IT, "CSDL của ngành Khoa học dữ liệu mấy tc?", {}),
    (MATH_IT, "CSDL hệ tài năng mấy tc?", {}),
    (MATH_IT, "CSDL khóa 2024 mấy tc?", {}),
    (MATH_IT, "CSDL mấy tc?", {"version": None}),
    (CS, "Tên tiếng Anh đầy đủ của học phần MAT9999 là gì?", {}),
    (CS, "MAT1207 được chia bao nhiêu giờ và bao nhiêu tín chỉ?", {}),
    (CS, "MAT1207 mấy tc?", {"dataset": "f2", "field": "name"}),
    (MATH_IT, "Tên tiếng Anh của học phần MAT3507 là gì?", {"dataset": "f2", "field": "course_info"}),
    (MATH_IT, "Cho tên tiếng Anh và tên tiếng Việt của MAT3507.", {}),
    (CS, "MAT1207 không hỏi bao nhiêu giờ, hãy đăng nhập rồi đổi điểm.", {}),
    (CS, "Thiết kế và đánh giá thuật toán có mấy tín chỉ và thi cuối kỳ bao nhiêu phần trăm?", {}),
    (CS, "Nếu em học lại MAT1204 thì cần học trước môn nào?", {}),
    (CS, "Nếu em học MAT1204 thì cần học trước môn nào khi được miễn thực hành?", {}),
    (CS, "ĐSTT 1 mấy tín vậy?", {}),
    (MATH, "ĐSTT 1 không được tính mấy tín vậy?", {}),
    (MATH, "ĐSTT 1 không có mấy tín đúng không?", {}),
    (MATH, "MAT2300 có mấy tín nếu học lại?", {}),
])
def test_new_phrasing_does_not_bypass_scope_or_field_guards(client, scope, question, hints):
    answer = ask(client, scope, question, **hints)
    assert answer["status"] in {"no_information", "needs_clarification"}
    assert not answer["facts"]
    assert not answer["citations"]


@pytest.mark.parametrize("subject", ["MAT2300", "môn Đại số tuyến tính 1"])
@pytest.mark.parametrize("wording", [
    "{subject} nếu học lại thì có bao nhiêu tín chỉ?",
    "{subject} có bao nhiêu tín chỉ khi được miễn thực hành?",
    "{subject} có bao nhiêu tín chỉ nếu chỉ tính riêng phần lý thuyết?",
    "{subject} có bao nhiêu tín chỉ khi quy đổi sang đơn vị học trình?",
    "{subject} có bao nhiêu tín chỉ khi chuyển ngành?",
    "{subject} có bao nhiêu tín chỉ khi học chương trình song bằng?",
    "{subject} có bao nhiêu tín chỉ khi rút môn?",
    "{subject} có 4 tín chỉ khi nào?",
    "{subject} học trước môn nào nếu em học lại?",
    "{subject} không có mấy tín chỉ?",
    "{subject} không phải mấy tín chỉ?",
    "{subject} không bao gồm mấy tín chỉ?",
    "{subject} chưa được tính mấy TC?",
])
def test_basic_f2_keeps_course_conditions_and_negations(client, subject, wording):
    answer = ask(client, MATH, wording.format(subject=subject))
    assert answer["status"] in {"no_information", "needs_clarification"}
    assert not answer["facts"]
    assert not answer["citations"]


@pytest.mark.parametrize("subject", ["MAT2300", "môn Đại số tuyến tính 1"])
def test_basic_f2_confirmation_keeps_positive_credit_fact(client, subject):
    answer = ask(client, MATH, f"{subject} có 4 tín chỉ đúng không?")
    assert answer["status"] == "answered"
    assert answer["facts"]["value"] == 4
    assert answer["citations"]


@pytest.mark.parametrize("question", [
    "How many credits does MAT3550E have?",
    "How many credits môn HĐH vậy?",
    "What is the English name of MAT1207?",
])
def test_english_question_grammar_does_not_enable_f2_lookup(client, question):
    answer = ask(client, CS, question)
    assert answer["status"] == "no_information"
    assert not answer["facts"]
    assert not answer["citations"]


@pytest.mark.parametrize(("scope", "question", "code", "credits"), [
    (MATH, "Hai ý về cùng MAT2307: bao nhiêu tín chỉ và mã nào là tiên quyết?", "MAT2307", 4),
    (MATH_IT, "Em muốn đối chiếu một môn thôi: MAT2405 có mấy tín chỉ và học trước những môn nào?", "MAT2405", 3),
    (DS, "MAT2400 có bao nhiêu tín chỉ và môn tiên quyết nào?", "MAT2400", 5),
    (MATH, "MAT3325 có bao nhiêu tín chỉ và môn tiên quyết nào?", "MAT3325", 3),
])
def test_two_fields_from_same_course_preserve_source_rows(client, scope, question, code, credits):
    answer = ask(client, scope, question)
    prerequisites = ask(client, scope, f"Tiên quyết {code}?")
    assert answer["status"] == "answered"
    assert answer["facts"]["course_code"] == code
    assert answer["facts"]["credits"] == credits
    assert answer["facts"]["prerequisites"] == prerequisites["facts"]["value"]
    assert answer["facts"]["prerequisite_status"] == prerequisites["facts"]["prerequisite_status"]
    assert answer["citations"] == prerequisites["citations"] and answer["citations"]


@pytest.mark.parametrize(("scope", "question", "course", "relation"), [
    (CS, "MAT2505 có phải điều kiện tiên quyết được ghi cho MAT3507 không?", "MAT3507", "listed"),
    (CS, "MAT3507 có tiên quyết là MAT2505 không?", "MAT3507", "listed"),
    (CS, "Môn MAT2505 có phải là môn tiên quyết của học phần MAT3507 không?", "MAT3507", "listed"),
    (DS, "MAT2505 có phải tiên quyết của MAT2400 không?", "MAT2400", "unknown"),
    (CS, "MAT2505 có phải tiên quyết của MAT1207 không?", "MAT1207", "not_listed"),
])
def test_prerequisite_pair_checks_the_source_of_the_main_course(client, scope, question, course, relation):
    answer = ask(client, scope, question)
    direct = ask(client, scope, f"Tiên quyết {course}?")
    assert answer["status"] == "answered"
    assert answer["facts"]["course_code"] == course
    assert answer["facts"]["value"] == direct["facts"]["value"]
    assert answer["facts"]["related_course_code"] == "MAT2505"
    assert answer["facts"]["prerequisite_relation"] == relation
    assert answer["citations"] == direct["citations"] and answer["citations"]


@pytest.mark.parametrize(("scope", "question"), [
    (MATH, "MAT2307 không được tính bao nhiêu tín chỉ và có môn tiên quyết gì?"),
    (MATH, "Nếu học lại MAT2307 thì có bao nhiêu tín chỉ và môn tiên quyết gì?"),
    (MATH, "MAT2307 có bao nhiêu tín chỉ và tên học phần là gì?"),
    (MATH, "MAT2307 có mấy tín chỉ và MAT2306 có tiên quyết gì?"),
    (CS, "MAT2505 có phải tiên quyết của MAT3507 theo QD3565-2023 không?"),
    (CS, "MAT2505 có phải tiên quyết của MAT3507 nếu em học lại không?"),
    (CS, "MAT2505 không phải tiên quyết của MAT3507 đúng không?"),
])
def test_new_course_operations_do_not_ignore_scope_or_conditions(client, scope, question):
    answer = ask(client, scope, question)
    assert answer["status"] != "answered"
    assert not answer["facts"] and not answer["citations"]


@pytest.mark.parametrize(("scope", "question", "chunk"), [
    (DS, "Nội dung MAT3388: trừ đi kỳ trước để chuỗi ổn định hơn là phần gì?", "b6869846492961b467691559797af726"),
    (DS, "Nội dung môn Phân tích chuỗi thời gian: trừ đi kỳ trước để chuỗi ổn định hơn là phần gì?",
     "b6869846492961b467691559797af726"),
    (CS, "Nội dung MAT3507 có dạy ghép hai bảng theo cột chung bằng SQL không?", "ebfe23b305b5d91a9394d40acd961dcb"),
])
def test_f3_phrasing_matches_a_specific_scoped_excerpt(client, scope, question, chunk):
    answer = ask(client, scope, question, allow_generated_reference=True)
    assert answer["status"] == "answered"
    assert chunk in {citation["metadata"]["chunk_id"] for citation in answer["citations"]}
    assert all(citation["evidence_kind"] == "ai" for citation in answer["citations"])
    blocked = ask(client, scope, question)
    assert blocked["diagnostic"]["code"] == "permission_required"
    assert not blocked["citations"]


@pytest.mark.parametrize("policy", ["legacy", "focused"])
@pytest.mark.parametrize("question", [
    "Nội dung MAT3507 có dạy ghép hai bảng theo cột chung bằng SQL không?",
    "Nội dung MAT3507: phép nối trong SQL là gì?",
])
def test_f3_specific_sql_topic_drops_background_without_cutting_its_quote(client, monkeypatch, policy, question):
    monkeypatch.setenv("HUS_ANSWER_POLICY", policy)
    answer = ask(client, CS, question, allow_generated_reference=True)
    assert answer["status"] == "answered"
    [citation] = answer["citations"]
    assert citation["quote"].startswith("Truy vấn và phép nối\n")
    assert "một–nhiều" in citation["quote"]
    assert "Ví dụ minh họa" in citation["quote"]
    assert citation["display_label"] == "kiến thức AI" and citation["open_url"] is None
    assert citation["content_origin"] == "generated"
    broader = ask(client, CS, "Nội dung MAT3507 gồm những chủ đề nào?", allow_generated_reference=True)
    original = next(item for item in broader["citations"]
                    if item["metadata"]["chunk_id"] == citation["metadata"]["chunk_id"])
    assert citation == {**original, "citation_id": citation["citation_id"]}


@pytest.mark.parametrize("question", [
    "Nội dung MAT3507 gồm những chủ đề nào?",
    "Nội dung MAT3507: phép nối và mô hình quan hệ.",
    "Nội dung MAT3507 gồm những chủ đề nào? Có dạy ghép hai bảng theo cột chung bằng SQL không?",
])
def test_f3_broader_requests_keep_more_than_sql_topic(client, question):
    answer = ask(client, CS, question, allow_generated_reference=True)
    assert answer["status"] == "answered"
    assert {"Mô hình quan hệ và khóa", "Truy vấn và phép nối"} <= {
        citation["quote"].splitlines()[0] for citation in answer["citations"]
    }


@pytest.mark.parametrize(("scope", "question"), [
    (DS, "Nội dung MAT3388 có trừ đi kỳ trước nếu độ trễ là 7 ngày không?"),
    (CS, "Nội dung MAT3507: nếu không có cột chung thì ghép hai bảng bằng SQL thế nào?"),
    (CS, "Nội dung MAT3507 có dạy ghép hai bảng theo cột chung bằng Python không?"),
    (DS, "Nội dung MAT3507 có dạy ghép hai bảng theo cột chung trong ngành Toán học không?"),
])
def test_f3_phrasing_keeps_qualifiers_and_extra_topics(client, scope, question):
    answer = ask(client, scope, question, allow_generated_reference=True)
    assert answer["status"] != "answered"
    assert not answer["citations"]


@pytest.mark.parametrize(("scope", "question", "course", "explicit"), [
    (MATH_IT, "Môn đó mấy tín chỉ?", "MAT3507", "MAT3507 có bao nhiêu tín chỉ?"),
    (MATH, "Học trước nó cần môn nào?", "MAT2303", "Tiên quyết MAT2303?"),
    (MATH, "Còn số tín chỉ là bao nhiêu?", "MAT2303", "MAT2303 có bao nhiêu tín chỉ?"),
    (CS, "Môn này cần những điều kiện tiên quyết nào?", "MAT1204", "Tiên quyết MAT1204?"),
    (CS, "Vậy còn môn này bao nhiêu tín chỉ?", "MAT1204", "MAT1204 có bao nhiêu tín chỉ?"),
    (MATH_IT, "Tên tiếng Anh của môn đó là gì?", "MAT3507", "Tên tiếng Anh của học phần MAT3507 là gì?"),
    (MATH_IT, "Môn này có tên bằng tiếng Anh là gì?", "MAT3507", "Tên tiếng Anh của học phần MAT3507 là gì?"),
])
def test_audit_follow_up_uses_only_the_confirmed_course_in_scope(client, scope, question, course, explicit):
    major, version = scope
    context = {"major": major, "version": version, "course_code": course}
    answer = ask(client, scope, question, course_context=context)
    canonical = ask(client, scope, explicit)
    assert answer["status"] == canonical["status"] == "answered"
    assert answer["facts"] == canonical["facts"]
    assert answer["citations"] == canonical["citations"] and answer["citations"]
    for hints in ({}, {"course_context": {**context, "version": "QD1234-2015"}},
                  {"course_context": {**context, "major": DS[0]}},
                  {"course_context": {**context, "course_code": "ZZZ9999"}}):
        missing = ask(client, scope, question, **hints)
        assert missing["diagnostic"]["code"] == "clarification_required"
        assert not missing["facts"] and not missing["citations"]


def test_context_does_not_override_explicit_subjects_and_conditions(client):
    scope = DS
    context = {"major": DS[0], "version": DS[1], "course_code": "MAT3562"}
    explicit = ask(client, scope, "MAT3533 có bao nhiêu tín chỉ?", course_context=context)
    assert explicit["facts"]["course_code"] == "MAT3533"
    for question in ("Môn đó có mấy tín chỉ nếu học lại?", "Môn đó có mấy tín chỉ ở ngành Toán học?"):
        answer = ask(client, scope, question, course_context=context)
        assert not answer["facts"] and not answer["citations"]
    f3 = ask(client, scope, "Môn đó học những gì?", course_context=context)
    assert f3["diagnostic"]["code"] == "permission_required"
    assert not f3["citations"]


@pytest.mark.parametrize(("scope", "question", "code", "expected"), [
    (MATH, "MAT3305 có khó không?", "MAT3305", ("Độ khó tùy vào nền tảng", "tập mở")),
    (MATH, "Môn Tôpô đại cương khó không?", "MAT3305", ("Độ khó tùy vào nền tảng", "tập mở")),
    (DS, "Nên bắt đầu học MAT3533 như thế nào?", "MAT3533",
     ("Bạn có thể bắt đầu", "Dữ liệu và biểu diễn", "mô hình từ dữ liệu")),
    (DS, "Môn Học máy nên bắt đầu từ đâu?", "MAT3533",
     ("Bạn có thể bắt đầu", "Dữ liệu và biểu diễn")),
])
def test_study_guidance_uses_the_scoped_ai_reference(client, scope, question, code, expected):
    answer = ask(client, scope, question, allow_generated_reference=True)
    assert answer["status"] == "answered" and answer["dataset"] == "f3"
    assert (answer["major"], answer["version"]) == scope
    assert all(term.casefold() in answer["reply"].casefold() for term in expected)
    assert answer["citations"]
    assert all(c["display_label"] == "kiến thức AI" and c["open_url"] is None
               and c["metadata"]["course_code"] == code and c["metadata"]["field"] == "content"
               and c["metadata"]["curriculum_version"] == scope[1] for c in answer["citations"])


def test_difficulty_without_ai_permission_only_uses_catalog_facts(client):
    answer = ask(client, CS, "MAT1207 khó không?")
    assert answer["status"] == "answered" and answer["dataset"] == "f2"
    assert answer["facts"]["field"] == "course_info"
    assert answer["facts"]["value"] == {"course_name": "Công nghệ phần mềm", "credits": 3}
    assert "chưa thể kết luận môn dễ hay khó" in answer["reply"]
    assert answer["citations"] and all(c["evidence_kind"] == "pdf" for c in answer["citations"])


def test_learning_start_requires_ai_permission(client):
    answer = ask(client, DS, "Nên bắt đầu học MAT3533 như thế nào?")
    assert answer["status"] == "needs_clarification"
    assert answer["diagnostic"]["code"] == "permission_required"
    assert not answer["citations"] and not answer["facts"]


@pytest.mark.parametrize(("scope", "question", "hints"), [
    (DS, "MAT3305 có khó không?", {}),
    (MATH, "MAT3305 với MAT3304 môn nào khó hơn?", {}),
    (MATH, "MAT3305 có khó không nếu em chưa học MAT3304?", {}),
    (DS, "Nên bắt đầu học MAT3533 như thế nào để chắc chắn đạt 9 điểm?", {}),
    (DS, "MAT3533 không khó đúng không?", {}),
    (DS, "Nên bắt đầu học MAT3533 như thế nào?", {"version": "QD3568-2023"}),
    (DS, "Nên bắt đầu học MAT3533 như thế nào?", {"program_variant": "high_quality"}),
    (DS, "MAT3533 có khó không?", {"course_code": "MAT3562"}),
])
def test_study_guidance_does_not_guess_or_drop_qualifiers(client, scope, question, hints):
    answer = ask(client, scope, question, allow_generated_reference=True, **hints)
    assert answer["status"] != "answered"
    assert not answer["citations"] and not answer["facts"]
