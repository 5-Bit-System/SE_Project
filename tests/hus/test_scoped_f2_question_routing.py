"""Bounded intent extensions for an already resolved course."""

import unicodedata

import pytest

from app.hus import question_routing as routing


@pytest.mark.parametrize(("question", "expected"), [
    ("Tên tiếng Việt đầy đủ của học phần MAT2304 là gì?", ("name",)),
    ("CSDL mấy tc z ạ?", ("credits",)),
    ("HĐH mấy tc vậy?", ("credits",)),
    ("MAT2306 đòi hỏi những học phần gì làm nền trước khi vào môn?", ("prerequisites",)),
    ("Trước khi học MAT3374, bảng chương trình liệt kê điều kiện đầu vào nào?", ("prerequisites",)),
    ("MAT3399 thì trước đó chương trình đòi em đã học môn nào rồi?", ("prerequisites",)),
    ("Khối giờ lên lớp, thực hành và tự học của MAT2300 ghi bao nhiêu?", ("hours",)),
    ("Công nghệ phần mềm MAT1207 được chia bao nhiêu giờ lý thuyết, thực hành, tự học?", ("hours",)),
    ("Cho em tên tiếng Anh đầy đủ của học phần MAT1205E để tra cứu tài liệu.", ("name",)),
    ("MAT1207 mấy TC và bao nhiêu giờ lý thuyết?", ("credits", "hours")),
    ("MAT1207 được chia bao nhiêu giờ và bao nhiêu tín chỉ?", ("hours",)),
])
def test_scoped_facts_recognize_bounded_natural_language(question, expected):
    assert routing.scoped_f2_fields(question) == expected


@pytest.mark.parametrize("question", [
    "tc",
    "MAT1207 tc hay không?",
    "Giờ MAT1207 học gì?",
    "Môn MAT1207 thi bao nhiêu giờ?",
    "Giờ đã tới đâu rồi?",
    "Điều kiện đầu vào của ngành là gì?",
    "MAT1207 tên tiếng Anh đầy đủ của tác giả là gì?",
    "Không hỏi bao nhiêu giờ lý thuyết của MAT1207.",
    "Em không hỏi tên tiếng Anh đầy đủ của MAT1207.",
    "Không cần hỏi mấy tc của MAT1207, xem gợi ý đánh giá.",
    "How many credits does MAT1207 have?",
    "What is the English name of MAT1207?",
    "MAT1207 mấy tc, nên đăng ký môn nào?",
    "MAT1207 bao nhiêu giờ lý thuyết và học phí là bao nhiêu?",
    "MAT1207 bao nhiêu giờ lý thuyết và hình thức thi cuối kỳ 70%?",
])
def test_scoped_fields_leave_exclusions_and_ambiguous_words_alone(question):
    assert routing.scoped_f2_fields(question) == ()


def test_ignored_name_object_does_not_override_affirmative_credit_request():
    question = "Không hỏi tên tiếng Anh của MAT1207, MAT1207 mấy TC vậy?"
    assert routing.scoped_f2_fields(question) == ("credits",)


def test_negated_full_name_leaves_only_the_requested_credits():
    question = "Không hỏi tên tiếng Anh đầy đủ của MAT1207 mà hỏi bao nhiêu tín chỉ?"
    assert routing.requested_course_fields(question) == ("credits",)
    assert routing.scoped_f2_fields(question) == ()
    assert routing.requested_name_languages(question) == set()


@pytest.mark.parametrize(("question", "expected"), [
    ("Cho em tên tiếng Anh đầy đủ của học phần MAT1205E.", {"anh"}),
    ("Tên tiếng Việt đầy đủ của MAT2304 là gì?", {"viet"}),
    ("Tên học phần MAT1207 bằng tiếng Anh là gì?", {"anh"}),
    ("Em không hỏi tên tiếng Anh đầy đủ của MAT1207.", set()),
    ("Không hỏi tên tiếng Anh; tên tiếng Việt đầy đủ của MAT1207 là gì?", {"viet"}),
    ("Tên tiếng Anh đầy đủ của tác giả tài liệu MAT1207 là gì?", set()),
    ("MAT1205E học tiếng Anh chuyên ngành thế nào?", set()),
    ("How does English improve reading in MAT1205E?", set()),
])
def test_language_is_a_modifier_of_the_requested_course_name(question, expected):
    assert routing.requested_name_languages(question) == expected


@pytest.mark.parametrize("question", [
    "Tên tiếng Anh và tiếng Việt của MAT3507 là gì?",
    "Tên tiếng Anh của MAT3507 và tiếng Việt của MAT3507 là gì?",
    "Tên tiếng Việt và cả tiếng Anh của học phần MAT3507 là gì?",
])
def test_bilingual_name_coordination_retains_both_requested_languages(question):
    assert routing.scoped_f2_fields(question) == ("name",)
    assert routing.requested_name_languages(question) == {"anh", "viet"}


def test_bilingual_parser_does_not_borrow_a_language_from_another_object():
    question = "Tên tiếng Anh của tác giả và tiếng Việt của MAT3507 là gì?"
    assert "anh" not in routing.requested_name_languages(question)


def test_negated_credit_request_leaves_no_field_or_referent():
    question = "Không hỏi mấy tc của MAT1207."
    assert routing.scoped_f2_fields(question) == ()
    assert routing.scoped_f2_text(question) == ""


@pytest.mark.parametrize(("question", "expected_fields"), [
    ("Không hỏi mấy tc của MAT1207. MAT1204 mấy tc?", ("credits",)),
    ("Không hỏi mấy tc của MAT1207 mà hỏi MAT1204 mấy tc.", ("credits",)),
    ("Không hỏi tên tiếng Anh đầy đủ của MAT1207 mà hỏi bao nhiêu giờ lý thuyết của MAT1204?", ("hours",)),
])
def test_scoped_entity_text_retains_only_the_affirmative_course(question, expected_fields):
    text = routing.scoped_f2_text(question)
    assert "mat1204" in text.split()
    assert "mat1207" not in text.split()
    assert routing.scoped_f2_fields(question) == expected_fields


def test_course_field_is_detected_alongside_a_program_total():
    question = "MAT1207 được chia bao nhiêu giờ? Tổng số tín chỉ của chương trình KHMTTT là bao nhiêu?"
    assert routing.requested_program_fields(question) == ("program_credits",)
    assert routing.scoped_f2_fields(question) == ("hours",)


@pytest.mark.parametrize("question", [
    "Nếu em học vượt, MAT1207 mấy TC?",
    "MAT1207 học lại thì mấy TC?",
    "Nếu được miễn thực hành, MAT1207 được chia bao nhiêu giờ?",
    "Chuyển đổi MAT1207 sang đơn vị học trình thì mấy TC?",
    "Chỉ tính riêng phần lý thuyết, MAT1207 được chia bao nhiêu giờ?",
])
def test_out_of_catalog_qualifier_remains_a_separate_signal(question):
    assert routing.scoped_f2_fields(question)
    assert routing.scoped_f2_has_unsupported_qualifier(question)


@pytest.mark.parametrize(("question", "field"), [
    ("Trước khi học MAT3374, bảng chương trình liệt kê điều kiện đầu vào nào?", "prerequisites"),
    ("MAT1207 được chia bao nhiêu giờ lý thuyết, thực hành và tự học?", "hours"),
])
def test_catalog_prerequisite_or_hours_aspects_are_not_unsupported_qualifiers(question, field):
    assert routing.scoped_f2_fields(question)
    assert not routing.scoped_f2_has_unsupported_qualifier(question, field)


def test_lookup_framing_keeps_any_actual_condition():
    framing = "Nếu em chuẩn bị học MAT1207 thì tìm số tín chỉ trong bảng ở đâu"
    assert not routing.scoped_f2_has_unsupported_qualifier(framing + "?")
    assert routing.scoped_f2_has_unsupported_qualifier(framing + " nếu được miễn lý thuyết?")


@pytest.mark.parametrize("question", [
    "Hãy nêu số tín chỉ của MAT2300.",
    "Em thích cơ khí, MAT2300 có bao nhiêu tín chỉ?",
    "Em quan tâm khí quyển, MAT2300 có bao nhiêu tín chỉ?",
    "Không cần nhắc vũ khí, hãy nêu tín chỉ MAT2300.",
    "Khi tra cứu bảng kế hoạch thì nêu số tín chỉ MAT2300 giúp mình.",
    "Khi đối chiếu tài liệu, môn MAT2300 được ghi bao nhiêu tín chỉ?",
    "Khi em đang đối chiếu tài liệu, MAT2300 mấy tín chỉ?",
])
def test_catalog_lookup_accepts_non_condition_words_and_opening(question):
    assert not routing.scoped_f2_has_unsupported_qualifier(question, "credits")
    assert not routing.scoped_f2_has_unsupported_qualifier(unicodedata.normalize("NFD", question), "credits")


@pytest.mark.parametrize("question", [
    "Nêu số tín chỉ MAT2300 nếu em chuyển ngành.",
    "Em thích cơ khí, MAT2300 có được tính tín chỉ khi chuyển ngành không?",
    "Khi tra cứu bảng, MAT2300 có mấy tín chỉ nếu học lại?",
    "Khi đối chiếu bảng, MAT2300 được tính mấy tín chỉ khi miễn thực hành?",
    "MAT2300 có mấy tín chỉ neu chuyen nganh?",
    "MAT2300 có mấy tín chỉ khi chuyen nganh?",
])
def test_catalog_lookup_keeps_real_conditions_including_unaccented_input(question):
    assert routing.scoped_f2_has_unsupported_qualifier(question, "credits")
    assert routing.scoped_f2_has_unsupported_qualifier(unicodedata.normalize("NFD", question), "credits")


@pytest.mark.parametrize(("question", "negated"), [
    ("MAT2300 không có bao nhiêu tín?", True),
    ("MAT2300 chưa được tính mấy tín vậy ạ?", True),
    ("MAT2300 không có số tín chỉ nào?", True),
    ("MAT2300 có 4 tín chỉ đúng không?", False),
    ("MAT2300 có bao nhiêu tín?", False),
    ("Cảm biến không có tín hiệu?", False),
])
def test_negated_credit_count_keeps_question_tags_and_other_uses_of_tin(question, negated):
    assert routing.credit_count_negated(question) is negated


def test_conditional_token_in_a_course_name_does_not_block_a_lookup():
    assert not routing.scoped_f2_has_unsupported_qualifier(
        "Môn Khí tượng học có bao nhiêu tín chỉ?", "credits", course_names={"khi tuong hoc"},
    )
    assert routing.scoped_f2_has_unsupported_qualifier(
        "Môn Khí tượng học có bao nhiêu tín chỉ khi chuyển ngành?", "credits",
        course_names={"khi tuong hoc"},
    )
