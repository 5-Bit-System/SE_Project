"""A ceiling without the word "tín chỉ" is read by the rules, without the model. No network."""

from types import SimpleNamespace

import pytest

from app.recommendation import chat_interpreter as chat

COURSE = SimpleNamespace(code="MAT3500", name="Toán rời rạc", name_en="Discrete mathematics")
CATALOG = SimpleNamespace(courses=[COURSE], program=None, vocabulary=None)
CREDITS_Q = {"kind": "credits", "options": [{"id": str(n), "label": f"{n} tín chỉ"} for n in (14, 16, 18)]}


def read(message, question=None):
    return chat.read_by_rules(CATALOG, message, list_codes=[COURSE.code], question=question)


CEILINGS = [
    ("tối đa 8", 8), ("toi da 8", 8), ("Tối đa 8 thôi nhé", 8), ("tối đa là 15", 15), ("tối đa 8 tín", 8),
    ("không quá 8 tín chỉ", 8), ("khong qua 8 tin chi", 8), ("không quá 15", 15), ("khong qua 15", 15),
    ("ko quá 15", 15), ("không vượt quá 15", 15), ("nhiều nhất 15", 15), ("nhieu nhat 15", 15),
    ("kỳ tới em chỉ học tối đa 8", 8), ("học không quá 16 được không", None), ("tín chỉ tối đa 12", 12),
    ("at most 8", 8), ("no more than 8 credits", 8), ("not more than 8", 8), ("max 15", 15), ("maximum 15", 15),
    ("up to 15 credits", 15), ("I want at most 8 this term", 8), ("tối đa 30", 30), ("tối đa 1", 1),
]


@pytest.mark.parametrize("message,value", [case for case in CEILINGS if case[1] is not None])
def test_ceiling_is_credits(message, value):
    assert read(message) == {"type": "credits", "value": value}
    assert read(message, CREDITS_Q) == {"type": "credits", "value": value}


@pytest.mark.parametrize("message", [
    # courses, marks and other things that are not credits
    "tối đa 3 môn", "toi da 3 mon", "không quá 2 môn", "khong qua 2 mon", "at most 3 courses", "max 3 courses",
    "tối đa 3 học phần", "tối đa 8 điểm", "điểm tối đa 10", "GPA tối đa 4", "gpa không quá 3", "max GPA 4",
    "tối đa 3,2", "tối đa 8 tiếng", "tối đa 8 kỳ nữa rồi ra trường được không", "up to 3 subjects",
    # no number
    "không quá khó", "không quá nặng", "khong qua nang", "tối đa", "max",
    # outside what a term may hold
    "tối đa 0", "tối đa 35", "không quá 40 tín chỉ",
    # a range, a negation, a record
    "từ 12 đến 15", "tu 12 den 15", "từ 12 đến tối đa 15", "ít nhất 12 tối đa 15", "không phải tối đa 8",
    "em còn nợ tối đa 8",
])
def test_not_a_credit_ceiling(message):
    for question in (None, CREDITS_Q):
        action = read(message, question)
        assert not action or action["type"] != "credits", action


@pytest.mark.parametrize("message", [
    "tối đa 15 và bỏ MAT3500", "tối đa 15, bỏ MAT3500", "bỏ MAT3500, không quá 15", "max 15 and drop MAT3500",
    "tối đa 15 tín và bỏ MAT3500",
])
def test_two_wishes_are_not_half_done(message):
    assert read(message) is None


@pytest.mark.parametrize("message", ["bỏ MAT3500", "bỏ MAT 3500"])
def test_course_code_digits_are_not_credits(message):
    assert read(message) == {"type": "drop", "codes": [COURSE.code]}
