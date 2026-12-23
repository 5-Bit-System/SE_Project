import pytest

from app.models import Course
from app.recommendation.constraint_parser import parse_constraints
from app.services.study_intent_service import resolve_study_intent
from tests.recommendations.test_recommendations import sample_catalog


def _values(message):
    result = parse_constraints(message)
    return {u.field: u.value for u in result.updates}, result.questions


@pytest.mark.parametrize(("message", "credits", "count"), [
    ("tối đa 15 tín", 15, None),
    ("không nên vượt 15 tín", 15, None),
    ("toi da muoi lam tin mot hoc ky", 15, None),
    ("tối đa 18 tín. à mà thôi, 15 thôi", 15, None),
    ("toi da 15 tin thoi", 15, None),
    ("nhiều nhất mười tám tín", 18, None),
    ("không quá bốn học phần", None, 4),
    ("fewer than 17 credits", 16, None),
    ("less than 17 credits", 16, None),
    ("nhiều nhất 12 tín chỉ", 12, None),
    ("đừng xếp quá mười sáu tín", 16, None),
    ("dung xep qua 16 tin", 16, None),
    ("đừng quá bốn môn", None, 4),
    ("do not take more than 4 courses", None, 4),
    ("dưới 18 tín và dưới sáu học phần", 17, 5),
    ("không quá mười sáu tín và đừng quá bốn môn", 16, 4),
    ("20 tín, à thôi 15 tín thôi", 15, None),
    ("tối đa 18 tín, giờ sửa lại là không quá 16 nhé", 16, None),
    ("tối đa 15 tín, à nhầm, 18 tín", 18, None),
    ("toi da 4 mon, a nham, 5 thoi", None, 5),
    ("at most 12 credits, actually 15", 15, None),
    ("tối đa 18 tín, không quá 16 tín", 16, None),
    ("Em đã tích lũy 60 tín rồi, kỳ này đừng quá 4 môn", None, 4),
])
def test_limits(message, credits, count):
    values, questions = _values(message)
    assert not questions
    assert values.get("target_credits") == credits
    assert values.get("target_course_count") == count


@pytest.mark.parametrize("message", [
    "em thích xử lý 2 tín hiệu", "em muốn học 2 tin học", "có 2 tin nhắn", "co 2 tin nhan",
    "em cần 3 thông tin", "3 tin tức mới", "Em đã tích lũy 60 tín chỉ rồi", "đúng 3 ngành",
])
def test_not_a_limit(message):
    assert _values(message) == ({}, [])


@pytest.mark.parametrize("message", ["không ít hơn 12 tín chỉ", "no fewer than 12 credits",
                                     "không dưới 12 tín", "ít nhất 18 tín chỉ", "tối đa 0 tín chỉ"])
def test_still_asks(message):
    values, questions = _values(message)
    assert questions and not values


def _catalog():
    cat = sample_catalog()
    for code in ("MAT2303", "MAT2314", "MAT2505"):
        cat.courses.append(Course(code=code, name=f"Học phần {code}", credits=3, block="elective",
                                  requirement_type="elective"))
    return cat


@pytest.mark.parametrize("message", [
    "Đừng xếp MAT2505", "dung them MAT2505 vao", "đừng đưa MAT2505 vào kế hoạch",
    "đừng cho em học MAT2505", "em không muốn MAT2505", "miễn MAT2505", "without MAT2505",
    "do not add MAT2505", "please leave out MAT2505", "MAT2505 thì bỏ đi", "né MAT2505",
    "MAT2505 thì em không muốn học",
])
def test_course_excluded(message):
    result = resolve_study_intent(message, _catalog())
    assert result.excluded_course_codes == ["MAT2505"]
    assert result.requested_course_codes == []


@pytest.mark.parametrize("message", [
    "đừng bỏ MAT2505", "don't drop MAT2505", "đừng quên MAT2505", "không chỉ MAT2505",
    "bổ sung MAT2505", "bo sung MAT2505", "đúng, thêm MAT2505",
    "không quá bốn môn gồm MAT2505", "đừng quá 16 tín và thêm MAT2505",
    "em không thích lý thuyết và muốn học MAT2505",
])
def test_course_requested(message):
    result = resolve_study_intent(message, _catalog())
    assert result.requested_course_codes == ["MAT2505"]
    assert result.excluded_course_codes == []


@pytest.mark.parametrize("message", [
    "bỏ MAT2303 và MAT2314 khỏi danh sách", "đừng thêm MAT2303, MAT2314 vào",
    "MAT2303 và MAT2314 ra khỏi danh sách",
])
def test_negated_list(message):
    result = resolve_study_intent(message, _catalog())
    assert sorted(result.excluded_course_codes) == ["MAT2303", "MAT2314"]
    assert result.requested_course_codes == []


def test_new_verb_ends_negated_list():
    result = resolve_study_intent("bỏ MAT2303, thêm MAT2314", _catalog())
    assert result.excluded_course_codes == ["MAT2303"]
    assert result.requested_course_codes == ["MAT2314"]


def test_contradiction_is_reported_and_exclusion_wins():
    result = resolve_study_intent("thêm MAT2505 nhưng đừng xếp MAT2505", _catalog())
    assert result.excluded_course_codes == ["MAT2505"]
    assert result.requested_course_codes == []
    assert any("MAT2505" in w and "mâu thuẫn" in w for w in result.diagnostics.warnings)


@pytest.mark.parametrize("limit", ["tối đa 1 môn", "tối đa 4 tín chỉ"])
def test_required_courses_over_limit_warn(limit):
    result = resolve_study_intent(f"học MAT2303 và MAT2314, {limit}", _catalog())
    assert any("mâu thuẫn" in w and "MAT2303" in w for w in result.diagnostics.warnings)


@pytest.mark.parametrize("message", [
    "Em đã tích lũy 60 tín chỉ rồi, giờ muốn xem phương án kỳ tới", "Em học năm ba rồi",
    "em da hoc xong 20 mon roi", "I am a third year student", "tối đa 15 tín",
    "Cho em xem kế hoạch kỳ sau được không ạ",
])
def test_plain_notes_do_not_ask(message):
    result = resolve_study_intent(message, _catalog())
    assert result.diagnostics.status == "ready", result.diagnostics.questions


@pytest.mark.parametrize("message", ["Em học năm ba, muốn học gì đó thú vị",
                                     "không biết nên học gì kỳ tới"])
def test_vague_notes_still_ask(message):
    assert resolve_study_intent(message, _catalog()).diagnostics.status == "needs_clarification"


@pytest.mark.parametrize(("message", "credits", "count"), [
    ("Tối đa 17 tín, à không, 20 tín", 20, None),
    ("Kỳ trước em học 18 tín, thi xong rồi", None, None),
    ("Kỳ trước, em học 18 tín", None, None),
    ("em đang nợ 6 tín", None, None),
    ("em dang no 6 tin", None, None),
    ("Em rớt 2 môn kỳ trước, muốn học lại", None, None),
    ("Em còn thiếu 12 tín nữa là ra trường", None, None),
    ("Em đang học 5 môn", None, None),
    ("I failed 2 courses last term", None, None),
    ("I am currently taking 5 courses", None, None),
    ("I still need 30 credits", None, None),
    ("I have 2 courses to retake", None, None),
    ("Kỳ này em có 2 môn thi lại, xếp thêm tối đa 4 môn", None, 4),
    ("Kỳ trước em học 20 tín thấy nặng, kỳ này tối đa 16 tín", 16, None),
    ("I took 20 credits last semester, this term at most 16 credits", 16, None),
    ("Em nợ 2 môn nên kỳ này tối đa 4 môn", None, 4),
    ("cho em 19 tín thôi", 19, None),
    ("em không thể học hơn 15 tín vì bận", 15, None),
    ("I can't take more than 15 credits", 15, None),
    ("Em bị rớt 2 môn nên kỳ này chỉ 4 môn thôi", None, 4),
    ("I retake 1 course, add at most 3 courses", None, 3),
    ("em muốn học lại 2 môn", None, None),
    ("tầm 15 tín là đủ", 15, None),
    ("em không khỏe nên 15 tín thôi", 15, None),
    ("nhà em không gần trường nên dưới 16 tín", 15, None),
    ("vì không có nhiều thời gian nên 14 tín", 14, None),
    ("I can't commute daily so less than 16 credits please", 15, None),
    ("a 15-credit load, I work part time", 15, None),
    ("tối đa 18 tín, mà thôi giảm xuống 16 cho đỡ mệt", 16, None),
])
def test_facts_and_reasons(message, credits, count):
    values, questions = _values(message)
    assert not questions
    assert values.get("target_credits") == credits
    assert values.get("target_course_count") == count


@pytest.mark.parametrize(("message", "requested", "excluded"), [
    ("Em chưa học MAT2505, xếp giúp em", ["MAT2505"], []),
    ("I have not taken MAT2505 yet, please add it", ["MAT2505"], []),
    ("Không có vấn đề gì với MAT2505, xếp đi", ["MAT2505"], []),
    ("MAT2505 cũng không sao", ["MAT2505"], []),
    ("no problem with MAT2505", ["MAT2505"], []),
    ("em chưa muốn học MAT2505", [], ["MAT2505"]),
    ("Em học MAT2505 rồi, đừng xếp lại", [], ["MAT2505"]),
    ("MAT2505 khó quá, để kỳ sau", [], ["MAT2505"]),
    ("I passed MAT2505, don't add it again", [], ["MAT2505"]),
    ("thêm MAT2303, đừng xếp MAT2505", ["MAT2303"], ["MAT2505"]),
    ("học MAT2505, đừng xếp môn khác", ["MAT2505"], []),
    ("instead of MAT2303 take MAT2314", ["MAT2314"], ["MAT2303"]),
    ("instead of MAT2303, MAT2314", ["MAT2314"], ["MAT2303"]),
    ("thay MAT2303 bằng MAT2314", ["MAT2314"], ["MAT2303"]),
    ("xếp MAT2314 thay cho MAT2303", ["MAT2314"], ["MAT2303"]),
    ("replace MAT2303 with MAT2314", ["MAT2314"], ["MAT2303"]),
    ("Đừng xếp MAT2505, à em đổi ý, MAT2505 phải có kỳ này", ["MAT2505"], []),
    ("Please leave out MAT2505. Actually, I do need it in this semester's plan.", ["MAT2505"], []),
    ("Thêm MAT2505. À mà thôi, bỏ nó đi", [], ["MAT2505"]),
])
def test_course_wording(message, requested, excluded):
    result = resolve_study_intent(message, _catalog())
    assert result.requested_course_codes == requested
    assert result.excluded_course_codes == excluded
    assert not any("mâu thuẫn" in w for w in result.diagnostics.warnings)


def test_rejection_without_correction_still_conflicts():
    result = resolve_study_intent("thêm MAT2505, đừng xếp nó", _catalog())
    assert result.excluded_course_codes == ["MAT2505"]
    assert any("mâu thuẫn" in w for w in result.diagnostics.warnings)


def test_complaint_about_rejected_course_is_not_a_preference():
    assert resolve_study_intent("MAT2505 khó quá, để kỳ sau", _catalog()).preference.difficulty is None


@pytest.mark.parametrize("message", [
    "Em rớt 2 môn kỳ trước, muốn học lại", "em đang nợ 6 tín", "Kỳ trước em học 18 tín, thi xong rồi",
])
def test_record_only_notes_do_not_ask(message):
    assert resolve_study_intent(message, _catalog()).diagnostics.status == "ready"


@pytest.mark.parametrize("message", [
    "Khoan học MAT2505 đã", "khoan đã, đừng xếp MAT2505", "tạm khoan MAT2505", "MAT2505 thì khoan đã",
    "MAT2505 tạm khoan nhé", "khoan xếp MAT2505", "Em khoan đăng ký MAT2505", "MAT2505 khó, khoan học đã", "Môn MAT2505 em xin khoan lại kỳ sau",
    "MAT2505 chắc em khoan đã", "MAT2505 để em khoan đã",
])
def test_hold_off_excludes(message):
    result = resolve_study_intent(message, _catalog())
    assert result.excluded_course_codes == ["MAT2505"]
    assert result.requested_course_codes == []


@pytest.mark.parametrize("message", [
    "khoan bỏ MAT2505", "đừng khoan MAT2505", "khoan, xếp MAT2505 cho em", "em muốn học kỹ thuật khoan, thêm MAT2505",
    "Em muốn học MAT2505, không khoan nhượng với điểm số",
])
def test_khoan_that_does_not_exclude(message):
    result = resolve_study_intent(message, _catalog())
    assert result.requested_course_codes == ["MAT2505"]
    assert result.excluded_course_codes == []


@pytest.mark.parametrize("message", [
    "MAT2303 và MAT2314 em học rồi, đừng xếp lại", "MAT2303, MAT2314 em qua hết rồi, khỏi xếp",
    "Em đã học MAT2303 và MAT2314 rồi đừng xếp lại", "em pass MAT2303, MAT2314 rồi, đừng cho vào kế hoạch",
    "MAT2303 và MAT2314 em học xong rồi, không cần xếp nữa", "MAT2303 với MAT2314 khó quá, bỏ cả hai đi",
    "khoan xếp MAT2303 và MAT2314", "Em học MAT2303 và MAT2314 rồi", "cả MAT2303 lẫn MAT2314 em đều không muốn học", "Hai môn MAT2303, MAT2314 em đã qua, bỏ ra nhé",
])
def test_whole_list_dropped(message):
    result = resolve_study_intent(message, _catalog())
    assert sorted(result.excluded_course_codes) == ["MAT2303", "MAT2314"]
    assert result.requested_course_codes == []


@pytest.mark.parametrize(("message", "excluded"), [
    ("MAT2303 học rồi, MAT2314 thì chưa", ["MAT2303"]),
    ("em đã qua MAT2303 nhưng MAT2314 rớt", ["MAT2303"]),
    ("Em học MAT2303 rồi, MAT2314 thì chưa", ["MAT2303"]),
    ("MAT2303 em học rồi còn MAT2314 chưa, đừng xếp MAT2303", ["MAT2303"]),
    ("thêm MAT2314, MAT2303 em học rồi, đừng xếp lại", ["MAT2303"]),
])
def test_contrast_keeps_the_other_course(message, excluded):
    result = resolve_study_intent(message, _catalog())
    assert "MAT2314" in result.requested_course_codes
    assert result.excluded_course_codes == excluded


@pytest.mark.parametrize("message", [
    "tối đa 18, tối thiểu 14", "tối đa 18 tín, tối thiểu 14 tín", "ít nhất 14 nhiều nhất 18 tín",
    "từ 14 đến 18 tín", "14 tín đến 18 tín là được", "from 14 to 18 credits", "14-18 tín",
    "max 18 credits but at least 14", "between 14 and 18 credits",
    "I need at least 14 but no more than 18 credits", "tối thiểu 14 tối đa 18", "không ít hơn 14 và không quá 18 tín",
    "đăng ký từ mười bốn đến mười tám tín", "toi thieu 14 tin, toi da 18 tin",
])
def test_minimum_is_reported_and_maximum_kept(message):
    result = resolve_study_intent(message, _catalog())
    assert result.preference.target_credits == 18
    assert result.diagnostics.status == "ready", result.diagnostics.questions
    assert any("tối thiểu 14" in w for w in result.diagnostics.warnings)


@pytest.mark.parametrize("message", ["tối đa 14 tín, tối thiểu 18 tín", "tối đa 14, tối thiểu 18", "ít nhất 14"
                                     " tín", "tối thiểu 14 tín"])
def test_unmet_minimum_still_asks(message):
    assert resolve_study_intent(message, _catalog()).diagnostics.status == "needs_clarification"


@pytest.mark.parametrize("message", [
    "GPA tối thiểu 3.2, tối đa 18 tín", "tôi thiếu 12 tín, tối đa 18 tín", "tối thiểu hóa rủi ro, tối đa 18 tín",
])
def test_minimum_about_something_else(message):
    result = resolve_study_intent(message, _catalog())
    assert result.preference.target_credits == 18
    assert not any("tối thiểu" in w for w in result.diagnostics.warnings)


@pytest.mark.parametrize(("message", "workload"), [
    ("em học ít thôi", "light"), ("xếp ít môn cho em", "light"), ("cho em học ít tín nhất có thể", "light"),
    ("học vừa sức thôi ạ", "moderate"), ("em muốn xếp lịch vừa sức", "moderate"),
    ("học ít môn thôi vì em đi làm", "light"), ("kỳ này đăng ký ít môn thôi ạ", "light"),
    ("em muốn học nhiều nhất có thể", "heavy"), ("em muốn đăng ký càng nhiều tín càng tốt", "heavy"),
])
def test_amount_wishes(message, workload):
    result = resolve_study_intent(message, _catalog())
    assert result.preference.workload == workload
    assert result.diagnostics.status == "ready", result.diagnostics.questions


@pytest.mark.parametrize("message", ["em không muốn học ít đâu", "em muốn học IT", "em muốn học ít lý thuyết",
                                     "học ít nhất 14 tín"])
def test_not_an_amount_wish(message):
    assert resolve_study_intent(message, _catalog()).preference.workload is None


@pytest.mark.parametrize("message", [
    "em học MAT2505 rồi mà điểm thấp, xếp học lại cho em", "em muốn pass MAT2505", "em muốn học xong MAT2505", "đừng hoãn MAT2505",
    "chuyển qua MAT2505 giúp em",
    "xếp MAT2505 rồi tính tiếp", "em đã học MAT2505 nhưng rớt", "Chưa học MAT2505, xếp giúp em",
    "thêm MAT2505, khoan đã",
])
def test_not_reported_as_passed(message):
    result = resolve_study_intent(message, _catalog())
    assert result.requested_course_codes == ["MAT2505"]
    assert result.excluded_course_codes == []


@pytest.mark.parametrize("message", ["Chưa học MAT2505 đâu, khoan đã", "em đã qua MAT2505", "Em vừa học xong MAT2505, giờ nên học gì tiếp", "Em hoãn MAT2505 sang kỳ sau nha",
    "MAT2505 qua rồi"])
def test_passed_or_paused_is_excluded(message):
    result = resolve_study_intent(message, _catalog())
    assert result.excluded_course_codes == ["MAT2505"]
    assert result.requested_course_codes == []


@pytest.mark.parametrize(("message", "credits", "floor"), [
    ("sàn 14 trần 18 tín", 18, "14 tín chỉ"), ("san 14 tran 18 tin", 18, "14 tín chỉ"),
    ("ít nhất 2 môn, không quá 16 tín", 16, "2 môn"),
])
def test_floor_is_reported(message, credits, floor):
    result = resolve_study_intent(message, _catalog())
    assert result.preference.target_credits == credits
    assert result.diagnostics.status == "ready", result.diagnostics.questions
    assert any(f"tối thiểu {floor}" in w for w in result.diagnostics.warnings)


@pytest.mark.parametrize("message", [
    "Môn nào cũng được trừ MAT2505, kỳ này em không đăng ký môn đó.", "mon nao cung duoc tru MAT2505",
    "ngoại trừ môn MAT2505", "ngoai tru MAT2505 ra", "anything except MAT2505", "except for course MAT2505, anything is fine",
    "còn MAT2505 thì tuyệt đối không xếp vào kỳ này nhé, để sau mình học", "MAT2505 thi tuyet doi khong xep",
    "MAT2505 nhất quyết không", "MAT2505 em nhất định không học đâu", "MAT2505 chắc chắn không đăng ký kỳ này",
    "MAT2505 thì nhất định đừng thêm", "MAT2505: absolutely not", "MAT2505 definitely not this term",
    "Về MAT2505 thì kỳ này em không đăng ký môn đó", "riêng MAT2505 thì thôi",
    "Ngoài MAT2505 ra thì môn nào cũng được", "MAT2505 thì không đời nào em học",
])
def test_more_exclusion_wording(message):
    result = resolve_study_intent(message, _catalog())
    assert result.excluded_course_codes == ["MAT2505"]
    assert result.requested_course_codes == []
    assert not any("mâu thuẫn" in w for w in result.diagnostics.warnings)


@pytest.mark.parametrize("message", ["xếp gì cũng được, trừ MAT2303 và MAT2314", "tru MAT2303, MAT2314",
                                     "MAT2303 và MAT2314 thì tuyệt đối không xếp"])
def test_excepted_list(message):
    result = resolve_study_intent(message, _catalog())
    assert sorted(result.excluded_course_codes) == ["MAT2303", "MAT2314"]
    assert result.requested_course_codes == []


@pytest.mark.parametrize("message", [
    "đừng trừ MAT2505", "MAT2505 thì tuyệt đối không được bỏ", "MAT2505 nhất định không thể thiếu",
    "em cần lưu trữ, xếp MAT2505", "MAT2505 chắc chắn không sao", "MAT2505, kỳ này em chưa đăng ký, xếp giúp em",
])
def test_not_an_exclusion(message):
    result = resolve_study_intent(message, _catalog())
    assert result.requested_course_codes == ["MAT2505"]
    assert result.excluded_course_codes == []


@pytest.mark.parametrize("message", [
    "MAT2505 phải có trong kỳ này, còn nếu hỏi môn nào không xếp thì chính là MAT2505, đừng xếp môn đó.",
    "MAT2505 bắt buộc phải học kỳ này. Đừng xếp MAT2505.", "MAT2505 la mon em muon nhat, dung xep no",
    "Đừng xếp MAT2505, môn đó phải có trong kỳ này", "MAT2505 must be in my plan, do not add it",
    "Em cần MAT2505 nhưng môn em không muốn học là MAT2505",
])
def test_demanded_and_refused_conflicts(message):
    result = resolve_study_intent(message, _catalog())
    assert any("MAT2505" in w and "mâu thuẫn" in w for w in result.diagnostics.warnings)


@pytest.mark.parametrize(("message", "low", "high"), [
    ("ít nhất 18 tín nhưng không được vượt 15 tín", "18", "15"),
    ("ít nhất sáu môn, tối đa bốn môn", "6", "4"),
    ("at least 20 credits and at most 12 credits", "20", "12"),
])
def test_minimum_above_maximum_is_a_contradiction(message, low, high):
    result = resolve_study_intent(message, _catalog())
    assert result.diagnostics.status == "needs_clarification"
    assert any("mâu thuẫn" in q and low in q and high in q for q in result.diagnostics.questions)
    assert any("mâu thuẫn" in q for q in _values(message)[1])


@pytest.mark.parametrize(("message", "topic"), [
    ("Em chỉ học được buổi tối", "giờ học"), ("em chi hoc duoc buoi toi", "giờ học"),
    ("Đừng xếp lớp sáng thứ 3", "giờ học"), ("em bận vào thứ ba", "giờ học"), ("tránh tiết 1-3 giúp em", "giờ học"),
    ("no morning classes please", "giờ học"), ("xếp sao cho không trùng lịch", "thời khóa biểu"),
    ("dung de bi trung gio", "thời khóa biểu"), ("no timetable clashes please", "thời khóa biểu"),
    ("em muốn học thầy Nam", "giảng viên"), ("tránh giảng viên khó tính", "giảng viên"),
    ("chon giang vien day de hieu", "giảng viên"), ("I want a friendly lecturer", "giảng viên"),
    ("phòng học phải có điều hòa", "phòng học"), ("phong hoc gan cong", "phòng học"),
    ("lịch thi cuối kỳ sau ngày 20", "lịch thi"), ("thi cuoi ky sau ngay 20", "lịch thi"),
    ("no exams before June please", "lịch thi"), ("sĩ số dưới 40", "sĩ số"), ("em ghét lớp đông", "sĩ số"),
    ("si so duoi 40", "sĩ số"), ("I prefer small classes", "sĩ số"),
])
def test_request_without_data_is_reported(message, topic):
    result = resolve_study_intent(message, _catalog())
    assert result.diagnostics.status == "ready", result.diagnostics.questions
    assert any("chưa có dữ liệu" in w and topic in w for w in result.diagnostics.warnings)
    assert result.preference.target_credits is None
    assert result.preference.target_course_count is None
    assert result.preference.difficulty is None


@pytest.mark.parametrize(("message", "credits", "count"), [
    ("tối đa 15 tín và không học buổi sáng", 15, None),
    ("không quá 2 môn buổi tối, tối đa 16 tín", 16, None),
    ("đăng ký 4 môn không trùng lịch", None, 4),
    ("tối thiểu 14 tín, tối đa 18 tín, sĩ số tối đa 25", 18, None),
    ("max 15 credits, class size under 30", 15, None),
    ("tối đa 3 môn một buổi", None, None),
])
def test_rest_of_the_note_is_still_read(message, credits, count):
    result = resolve_study_intent(message, _catalog())
    assert result.preference.target_credits == credits
    assert result.preference.target_course_count == count
    assert any("chưa có dữ liệu" in w for w in result.diagnostics.warnings)


def test_course_and_every_topic_survive_together():
    result = resolve_study_intent(
        "Xếp MAT2505, không học thứ 6 hàng tuần, không trùng giờ, thầy vui tính, phòng máy lạnh, "
        "lịch thi thưa và lớp ít người", _catalog())
    assert result.requested_course_codes == ["MAT2505"]
    warning = next(w for w in result.diagnostics.warnings if "chưa có dữ liệu" in w)
    assert "giờ học, thời khóa biểu, giảng viên, phòng học, lịch thi, sĩ số" in warning


@pytest.mark.parametrize("message", [
    "lịch thi sao cũng được", "em không quan tâm giảng viên", "buổi nào cũng được, sáng thứ mấy cũng được",
    "thay MAT2303 bằng MAT2314", "em có học MAT2505", "co MAT2505 thi xep", "toi muon hoc MAT2505",
    "học tối đa 15 tín", "hoc toi da 15 tin", "ky hoc toi em muon hoc MAT2505", "để phòng hờ, xếp MAT2505",
    "xếp MAT2505 là môn thứ hai", "năm thứ ba rồi", "em muốn học cả học máy", "học Mạng máy tính",
    "Em vừa thi cuối kỳ xong, xếp MAT2505", "Thầy cô tư vấn giúp em MAT2505", "em muốn lưu trữ dữ liệu",
])
def test_no_false_data_warning(message):
    result = resolve_study_intent(message, _catalog())
    assert not any("chưa có dữ liệu" in w for w in result.diagnostics.warnings)


def test_indifference_does_not_ask():
    assert resolve_study_intent("lịch thi sao cũng được", _catalog()).diagnostics.status == "ready"


@pytest.mark.parametrize("message", [
    "Mình còn 47 tín chỉ chưa học, trong đó có 12 tín chỉ tự chọn.",
    "Em nhập học năm 2022, đến giờ đã học 96 tín chỉ, kỳ trước em học 21 tín và GPA tích lũy đang là 2.8.",
    "em con 30 tin chua hoc", "Em còn lại 5 môn chưa học, trong đó có 2 môn tự chọn",
])
def test_record_is_ready_and_sets_nothing(message):
    result = resolve_study_intent(message, _catalog())
    assert result.diagnostics.status == "ready", result.diagnostics.questions
    assert result.preference.target_credits is None
    assert result.preference.target_course_count is None
    assert result.preference.course_type is None


@pytest.mark.parametrize(("message", "credits", "count"), [
    ("Kỳ này em phải giữ tổng số tín chỉ thấp hơn 19.", 18, None),
    ("số tín chỉ không quá 17", 17, None), ("so tin chi kỳ này duoi 19", 18, None),
    ("số môn tối đa 4", None, 4), ("tổng số tín thấp hơn 19 tín", 18, None),
    ("Em đã học 19 tín kỳ trước, kỳ tới em chỉ nhận tối đa 16.", 16, None),
    ("ky toi minh chi dang ky toi da 14", 14, None), ("số tín em muốn là dưới 20", 19, None), ("kỳ trước số tín chỉ dưới 19", None, None),
])
def test_limit_worded_around_the_unit(message, credits, count):
    values, questions = _values(message)
    assert not questions
    assert values.get("target_credits") == credits
    assert values.get("target_course_count") == count


@pytest.mark.parametrize(("message", "credits", "count"), [
    ("Đừng để tổng tín vượt 20 nhé, 20 là kịch trần của mình rồi.", 20, None),
    ("dung de tong so tin vuot 18", 18, None), ("tổng tín không được vượt 17", 17, None),
    ("trần tín là 19", 19, None), ("kich tran so tin 16", 16, None), ("18 là max của em", 18, None),
    ("20 tín là trần rồi", 20, None), ("don't let total credits exceed 15", 15, None),
    ("16 credits is my ceiling", 16, None), ("số môn đừng để vượt quá, không để số môn vượt 4", None, 4),
])
def test_cap_around_the_bound(message, credits, count):
    values, questions = _values(message)
    assert not questions
    assert values.get("target_credits") == credits
    assert values.get("target_course_count") == count


@pytest.mark.parametrize("message", [
    "MAT2505 để sang năm đi, kỳ tới gạt nó ra khỏi list giúp mình.", "anything but MAT2505 this term pls",
    "MAT2505 dời qua kỳ khác nhé", "MAT2505 hoan lai", "MAT2505 để năm sau", "rút MAT2505 ra giúp em",
    "bất cứ môn nào trừ MAT2505", "bat ky mon nao ngoai MAT2505", "any course except MAT2505",
    "Em đăng ký MAT2505 hồi trước, thôi gạt nó ra khỏi danh sách", "MAT2505 must not be included",
    "MAT2505 ko dc xếp", "cấm xếp MAT2505", "cam xep MAT2505 nha", "MAT2505 phải bị loại",
])
def test_refusal_family(message):
    result = resolve_study_intent(message, _catalog())
    assert result.excluded_course_codes == ["MAT2505"]
    assert result.requested_course_codes == []


@pytest.mark.parametrize("message", [
    "Em đăng ký kiểu gì cũng được miễn sao có MAT2505 trong kỳ tới.", "mien la co MAT2505",
    "chỉ cần có MAT2505 là được", "as long as MAT2505 is in", "cảm ơn, xếp MAT2505", "xep MAT2505 vao nhe",
])
def test_demand_family(message):
    result = resolve_study_intent(message, _catalog())
    assert result.requested_course_codes == ["MAT2505"]
    assert result.excluded_course_codes == []
    assert not any("chưa chắc" in w for w in result.diagnostics.warnings)


@pytest.mark.parametrize("message", [
    "Kỳ tới bắt buộc có MAT2505, đồng thời cấm xếp MAT2505 nhé.",
    "phai xep MAT2505 ky nay nhung cung ko dc xep MAT2505 dau",
    "MAT2505 must be included, and MAT2505 must be excluded, both this semester.",
    "xếp MAT2505 và k dc xếp MAT2505", "add MAT2505 but MAT2505 must be removed",
])
def test_forbidden_and_demanded_conflicts(message):
    result = resolve_study_intent(message, _catalog())
    assert any("MAT2505" in w and "mâu thuẫn" in w for w in result.diagnostics.warnings)


@pytest.mark.parametrize("message", [
    "Hồi kỳ 3 em học 22 tín, qua được 19 tín thôi ạ.", "hoi ky 3 em hoc 22 tin, qua duoc 19 tin",
    "I have finished 101 credits already, so 29 credits are left in my program.",
    "kỳ 2 em đã học 20 tín", "Hồi năm nhất em đăng ký 7 môn",
])
def test_past_record_family(message):
    result = resolve_study_intent(message, _catalog())
    assert result.diagnostics.status == "ready", result.diagnostics.questions
    assert result.preference.target_credits is None
    assert result.preference.target_course_count is None
    assert not any("Chưa áp dụng số" in w for w in result.diagnostics.warnings)


@pytest.mark.parametrize("message", [
    "MAT2505 thì sao nhỉ", "về MAT2505 ấy mà", "MAT2505 xin kiếu", "MAT2505: hard pass", "MAT2505",
])
def test_bare_mention_is_flagged(message):
    result = resolve_study_intent(message, _catalog())
    assert result.requested_course_codes == ["MAT2505"]
    assert any("MAT2505" in w and "chưa chắc" in w for w in result.diagnostics.warnings)


@pytest.mark.parametrize("message", [
    "xếp MAT2505", "em muốn học MAT2505", "I'd like MAT2505", "cả MAT2303 và MAT2505 đều bắt buộc có", "ưu tiên MAT2505 nếu được", "Em rớt MAT2505", "em không học MAT2505",
    "em đã qua MAT2505", "MAT2505 phải có", "xếp MAT2303 và MAT2505", "please add MAT2505",
])
def test_clear_mention_is_not_flagged(message):
    assert not any("chưa chắc" in w for w in resolve_study_intent(message, _catalog()).diagnostics.warnings)


@pytest.mark.parametrize(("message", "figure"), [
    ("em không muốn 20 tín đâu", "20 tín chỉ"), ("số tín em nhắm tới là 20", "20 tín chỉ"),
    ("I do not want 5 courses", "5 môn"),
])
def test_unapplied_figure_is_flagged(message, figure):
    warnings = resolve_study_intent(message, _catalog()).diagnostics.warnings
    assert any(f"Chưa áp dụng số {figure}" in w for w in warnings)


@pytest.mark.parametrize("message", [
    "tối đa 18 tín", "khoảng 15 tín", "em đã học 90 tín", "học môn 3 tín", "dưới 16 tín",
    "Tối đa 17 tín, à không, 20 tín", "tối đa 18 tín, không quá 16 tín", "từ 14 đến 18 tín",
])
def test_applied_or_irrelevant_figure_is_quiet(message):
    assert not any("Chưa áp dụng số" in w for w in resolve_study_intent(message, _catalog()).diagnostics.warnings)


@pytest.mark.parametrize("message, excluded", [
    ("Em để MAT2505 sang kỳ sau nhé.", True),
    ("mon khac thi ok, minh de MAT2505 ky sau hoc", True),
    ("Em chuyển MAT2505 qua năm sau", True),
    ("Mình chưa đăng ký MAT2505 kỳ này đâu.", True),
    ("ky nay e chua hoc MAT2505", True),
    ("Em chưa học MAT2505, kỳ này xếp giúp em", False),
    ("Em chưa học MAT2505 nên kỳ này muốn học", False),
    ("Để MAT2505 cho kỳ này nhé", False),
    ("Em muốn học MAT2505 kỳ sau", False),
])
def test_putting_a_course_off_to_a_later_term(message, excluded):
    result = resolve_study_intent(message, _catalog())
    assert ("MAT2505" in result.excluded_course_codes) is excluded
    assert ("MAT2505" in result.requested_course_codes) is not excluded


@pytest.mark.parametrize("message", [
    "Chương trình của em có 130 tín chỉ, em còn 41 tín chưa học.",
    "Em ưu tiên các môn liên quan đến dữ liệu.",
])
def test_programme_size_and_plain_data_wish_ask_nothing(message):
    assert resolve_study_intent(message, _catalog()).diagnostics.status == "ready"
