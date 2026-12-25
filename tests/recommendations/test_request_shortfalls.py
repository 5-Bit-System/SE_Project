"""Phương án hoặc hạn tốt nghiệp không đạt yêu cầu thì phải nói rõ cho sinh viên."""

import pytest

from app.models import StructuredPreference
from app.recommendation.scoring import fit_reason
from app.services.recommendation_service import (
    _deadline_pace,
    _fast_track_credits,
    recommend_variants,
)
from tools.evaluate_recommendations import VARIANT_WEIGHT_PRESETS, load_hus_catalogs
from tools.rec_eval.adapter import to_request
from tools.rec_eval.contract import PROGRAMS, StudentCase, load_answer_key
from tools.rec_eval.quality import simulate


def _pace(remaining, terms, *, target=20, upper=22, normal_max=23, chains=None, is_en=False):
    return _deadline_pace(
        remaining, terms, target_credits=target, upper_credits=upper, normal_max=normal_max,
        chains=chains or {}, is_en=is_en,
    )


def test_deadline_within_the_band_only_raises_the_target():
    assert _pace(127, 6) == (None, 22)
    assert _pace(40, 2) == (None, 20)
    assert _pace(None, 2) == _pace(40, None) == (None, 0)


@pytest.mark.parametrize("is_en, words", [(False, "không kịp"), (True, "cannot be met")])
def test_deadline_beyond_the_regulation_is_impossible(is_en, words):
    warning, paced = _pace(80, 3, is_en=is_en)
    assert paced == 0
    assert words in warning
    assert all(number in warning for number in ("80", "3", "27", "23", "4"))


def test_deadline_beyond_the_request_asks_for_a_heavier_term():
    warning, paced = _pace(90, 5, target=14, upper=16)
    assert paced == 0
    assert "Hãy tăng lên 18 tín chỉ" in warning and "ít nhất 6 học kỳ" in warning


def test_last_term_is_not_held_to_the_main_term_maximum():
    assert _pace(24, 1, target=24, upper=26) == (None, 24)


def test_deadline_shorter_than_a_prerequisite_chain():
    warning, _ = _pace(20, 2, chains={"B": 1.0, "A": 1.1})
    assert "bắt đầu từ A cần 3 học kỳ" in warning
    assert _pace(20, 2, chains={"A": 1.0})[0] is None


@pytest.mark.parametrize("remaining, target, upper, expected", [
    (127, 20, 22, 22),  # 7 kỳ còn 6
    (126, 20, 22, 21),  # mức nhỏ nhất đủ bớt một kỳ
    (135, 20, 22, 20),  # không bớt được kỳ nào thì không học nặng hơn
    (None, 20, 22, 20),
])
def test_fast_track_uses_the_smallest_load_that_saves_a_term(remaining, target, upper, expected):
    assert _fast_track_credits(remaining, target, upper) == expected


@pytest.fixture(scope="module")
def catalog():
    return load_hus_catalogs()[PROGRAMS["khdl"]]


def _variants(catalog, **fields):
    case = StudentCase("t", catalog.program.program_id, None, "V.3.1", **fields)
    return recommend_variants(catalog, to_request(case), VARIANT_WEIGHT_PRESETS)


def test_no_goal_claims_without_a_stated_preference(catalog):
    for response in _variants(catalog, target_credits=20).values():
        text = response.model_dump_json()
        assert response.recommendations
        for claim in ("Bám sát mục tiêu", "Hỗ trợ định hướng nghề nghiệp", "liên quan một phần tới mục tiêu"):
            assert claim not in text
        assert "Bạn chưa nêu sở thích" in text


def test_a_stated_preference_is_answered_honestly(catalog):
    course = next(c for c in catalog.courses if c.topics and "machine_learning" not in c.topics)
    wanted = StructuredPreference(interest_topics=["machine_learning"])
    assert fit_reason(course, wanted, 0.9).startswith("Môn này không trùng sở thích")


def test_only_the_fast_variant_uses_the_upper_band(catalog):
    plans = _variants(catalog, target_credits=20)
    assert plans["balanced"].selected_credits == 20
    assert plans["graduation"].selected_credits == 22


def test_shortfall_names_the_exclusions(catalog):
    offered = {r.code for v in _variants(catalog, target_credits=20).values() for r in v.recommendations}
    keep = sorted(offered)[:2]
    # Không còn đủ môn: loại mọi môn không có tiên quyết, trừ hai môn.
    excluded = frozenset(c.code for c in catalog.courses if not c.prerequisites and c.code not in keep)
    for response in _variants(catalog, target_credits=20, excluded=excluded).values():
        notes = [w for w in response.warnings if w.startswith("Phương án có") and "Lý do:" in w]
        assert len(notes) == 1
        assert f"có {response.selected_credits} tín chỉ" in notes[0] and "18–22" in notes[0]
        assert "bạn đã loại" in notes[0]


def test_passed_course_retaken_for_grade_is_not_called_missing(catalog):
    code = next(c.code for c in catalog.courses if c.requirement_type == "required" and not c.prerequisites)
    response = _variants(
        catalog, target_credits=20, passed=frozenset({code}), improvement=frozenset({code}),
        pinned=frozenset({code}),
    )["balanced"]
    row = next(r for r in response.recommendations if r.code == code)
    assert "bắt buộc còn thiếu" not in row.model_dump_json()


def test_only_way_to_a_required_course_is_urgent_even_when_elective():
    # FLF1107 xếp loại tự chọn nhưng là tiên quyết duy nhất của MAT1205E (bắt buộc).
    catalog = load_hus_catalogs()[PROGRAMS["khmtt"]]
    done = frozenset(
        c.code for c in catalog.courses if c.requirement_type == "required" and c.code != "MAT1205E"
    )
    case = StudentCase(
        "t", PROGRAMS["khmtt"], None, "V.3.1", passed=done, target_credits=12, remaining_terms=2,
    )
    for response in recommend_variants(catalog, to_request(case), VARIANT_WEIGHT_PRESETS).values():
        assert "FLF1107" in {r.code for r in response.recommendations}


def test_thesis_is_not_deferred_in_the_declared_last_term():
    catalog = load_hus_catalogs()[PROGRAMS["khmtt"]]
    left = {"MAT4080", "MAT1205E", "MAT2034", "MAT3148", "MAT3452", "MAT3519"}
    done = frozenset(c.code for c in catalog.courses if c.code not in left)
    case = StudentCase("t", PROGRAMS["khmtt"], None, "V.3.1", passed=done, target_credits=20)
    for terms, expected in ((1, True), (2, False)):
        request = to_request(case, target_remaining_terms=terms)
        for response in recommend_variants(catalog, request, VARIANT_WEIGHT_PRESETS).values():
            assert ("MAT4080" in {r.code for r in response.recommendations}) is expected


@pytest.mark.parametrize("program, track, path, terms", [
    ("khmtt", None, "V.3.1", 6),  # đúng số kỳ ít nhất đã chứng minh ở mức 22 tín chỉ
    ("toan_tin", "V.2.2", "V.3.1", 7),  # 132 = 6 x 22, không còn chỗ lệch một tín chỉ nào
])
def test_graduation_first_route_is_short_without_surplus(program, track, path, terms):
    route = simulate(
        load_hus_catalogs()[PROGRAMS[program]], load_answer_key(program), track, path,
        variant="graduation",
    )
    assert not route["stuck"]
    assert (route["terms_used"], route["surplus_credits"]) == (terms, 0)


@pytest.mark.parametrize("terms, told", [(2, True), (3, False)])
def test_gateway_outside_a_full_elective_group_is_reported_when_it_cannot_wait(terms, told):
    # Đã đủ nhóm ngoại ngữ bằng tiếng khác nên FLF1107 không được tự xếp, nhưng vẫn mở MAT1205E.
    catalog = load_hus_catalogs()[PROGRAMS["khmtt"]]
    done = {
        c.code for c in catalog.courses if c.requirement_type == "required"
    } - {"MAT1205E", "MAT3514", "MAT3500"} | {"FLF1207"}
    case = StudentCase(
        "t", PROGRAMS["khmtt"], None, "V.3.1", passed=frozenset(done), target_credits=16,
        remaining_terms=terms,
    )
    for response in recommend_variants(catalog, to_request(case), VARIANT_WEIGHT_PRESETS).values():
        assert "FLF1107" not in {r.code for r in response.recommendations}
        assert told == any("FLF1107" in w and "ngay kỳ tới" in w for w in response.warnings)
