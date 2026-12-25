"""Chat only: a short list takes a needed course with its prerequisite. No AI."""

import itertools

import pytest

from app.api import academic as api
from app.models import (
    Catalog,
    ChoiceGroup,
    Course,
    GraduationPath,
    GraduationSelection,
    Program,
    RecommendationRequest,
)
from app.services import study_ahead
from app.services.recommendation_roadmap import build_roadmap
from app.services.recommendation_service import StudyTogether, recommend
from tests.integrations.conftest import client, ready_context  # noqa: F401
from tests.recommendations.test_roadmap import CATALOGS

HOOK = StudyTogether(study_ahead.studied_together, study_ahead.waiting_courses)
# An invented KHMTTT student with about 22 credits left.
PASSED = (
    "FLF1107 HIS1001 HIS1056 HUS1011 HUS1021 MAT1202 MAT1204 MAT1205E MAT1206E MAT2323 MAT2400 "
    "MAT2403 MAT2407 MAT2501 MAT2502 MAT2503 MAT2505 MAT3500 MAT3505 MAT3506 MAT3507 MAT3514 "
    "MAT3519 MAT3533 MAT3541E MAT3550E MAT3552E MAT3557 MAT3558 MAT3561E MAT3562E PEC1008 "
    "PHI1002 PHI1006 POL1001 THL1057"
).split()


def _real(path, credits, priority="keep_terms", **hook):
    catalog = CATALOGS["khmtt_7480113qtd_2022"]
    request = RecommendationRequest(
        program_id=catalog.program.program_id, passed_course_codes=PASSED,
        selected_graduation_path_id=path, max_credits=credits, credit_tolerance=0, limit=20,
        wide_credit_range=True, required_first=priority == "keep_terms", solo_thesis=priority)
    response = recommend(catalog, request, **(hook or {"study_together": HOOK}))
    roadmap = build_roadmap(
        catalog, request, first_term_codes=[i.code for i in response.recommendations],
        year=2026, semester=2, later_credits=credits)
    return response, roadmap


def _added(response):
    return {i.code: i.studied_with for i in response.recommendations if i.studied_with}


@pytest.mark.parametrize("priority", ["keep_terms", "add_term"])
def test_thesis_path_leaves_the_thesis_alone(priority):
    response, roadmap = _real("V.3.1", 30, priority)
    assert _added(response) == {"MAT1207": ["MAT3374"]} and response.selected_credits == 15
    assert [c.code for c in roadmap.terms[-1].courses] == ["MAT4080"] and len(roadmap.terms) == 2
    assert not any("22–22" in warning for warning in response.warnings)


@pytest.mark.parametrize("priority", ["keep_terms", "add_term"])
def test_replacement_path_saves_a_term(priority):
    response, roadmap = _real("V.3.2", 30, priority)
    plain, before = _real("V.3.2", 30, priority, study_together=None)
    assert [len(before.terms), len(roadmap.terms)] == [3, 2]
    assert [t.credits for t in roadmap.terms] == [18, 4]
    assert _added(response) == {"MAT1207": ["MAT3374"]}
    # The list of today is kept as it was, in order.
    assert response.recommendations[:-1] == plain.recommendations
    short = next(w for w in response.warnings if w.startswith("Phương án có"))
    assert "mức 22 tín chỉ" in short and "MAT1203 phải chờ" in short and "xếp môn bắt buộc" not in short


def test_no_room_adds_nothing():
    response, _ = _real("V.3.1", 12)
    plain, _ = _real("V.3.1", 12, study_together=None)
    assert response == plain and not _added(response)
    assert all("studied_with" not in item for item in response.model_dump(mode="json")["recommendations"])


def _course(code, *needs, **extra):
    return Course(code=code, credits=3, block="major", prerequisite_status="verified",
                  source_status="verified", prerequisites=[[n] for n in needs],
                  **({"name": f"Course {code}"} | extra))


def _tiny(*courses, groups=(), paths=None):
    courses = [*courses, _course("Z")]  # already passed
    program = Program(
        program_id="tiny", name="Tiny", total_credits=sum(c.credits for c in courses),
        catalog_status="verified", source_file="synthetic", source_pages="none",
        choice_groups=list(groups), graduation_selection=paths or GraduationSelection())
    return Catalog(program=program, courses=list(courses))


def _pick(catalog, credits=18, passed=(), **values):
    request = RecommendationRequest(
        program_id="tiny", passed_course_codes=["Z", *passed], max_credits=credits,
        credit_tolerance=0, limit=20, solo_thesis="keep_terms", wide_credit_range=True, **values)
    response = recommend(catalog, request, study_together=HOOK)
    return [item.code for item in response.recommendations], _added(response)


def test_one_level_only():
    catalog = _tiny(_course("A"), _course("B", "A"), _course("C", "B"))
    assert _pick(catalog) == (["A", "B"], {"B": ["A"]})


def test_nothing_is_added_when_no_term_is_saved():
    # The D-E-F chain (E is an internship) needs three terms with or without B.
    catalog = _tiny(_course("A"), _course("B", "A"), _course("D"),
                    _course("E", "D", name="Thực tập thực tế"), _course("F", "E"))
    codes, added = _pick(catalog, credits=9)
    assert sorted(codes) == ["A", "D"] and not added


def test_credits_exclusions_and_internship():
    catalog = _tiny(_course("A"), _course("B", "A"))
    assert _pick(catalog, credits=5) == (["A"], {})
    assert _pick(catalog, excluded_course_codes=["B"]) == (["A"], {})
    internship = _tiny(_course("A"), _course("T", "A", name="Thực tập thực tế"))
    assert _pick(internship) == (["A"], {})
    before = _tiny(_course("T", name="Thực tập thực tế"), _course("B", "T"))
    assert _pick(before) == (["T", "B"], {"B": ["T"]})


def test_the_thesis_is_never_added():
    paths = GraduationSelection(mode="exactly_one_path", required_credits=3, paths=[
        GraduationPath(id="P", name="Thesis", course_codes=["K"])])
    catalog = _tiny(
        _course("A"), _course("K", "A", name="Khóa luận tốt nghiệp", requirement_type="graduation"),
        paths=paths)
    assert _pick(catalog, selected_graduation_path_id="P") == (["A"], {})


def test_a_surplus_elective_and_an_in_progress_course_are_left_alone():
    group = ChoiceGroup(id="G", name="Electives", required_credits=3)
    elective = {"requirement_type": "elective", "choice_group_ids": ["G"]}
    catalog = _tiny(_course("A"), _course("B", "A", **elective), _course("C", **elective),
                    groups=[group])
    assert _pick(catalog, passed=["C"]) == (["A"], {})
    ongoing = _tiny(_course("A"), _course("B", "A"), _course("D"))
    assert _pick(ongoing, in_progress_course_codes=["B"])[1] == {}


def test_timeout_keeps_the_original_list():
    ticks = itertools.count(step=10)
    slow = StudyTogether(
        lambda *args: study_ahead.studied_together(*args, clock=lambda: next(ticks)),
        study_ahead.waiting_courses)
    catalog = _tiny(_course("A"), _course("B", "A"))
    request = RecommendationRequest(
        program_id="tiny", passed_course_codes=["Z"], solo_thesis="keep_terms",
        wide_credit_range=True)
    response = recommend(catalog, request, study_together=slow)
    assert [item.code for item in response.recommendations] == ["A"]


@pytest.mark.parametrize("mode", [None, "keep_terms"])
def test_only_the_chat_request_gets_the_rule(client, ready_context, monkeypatch, mode):  # noqa: F811
    seen = []

    def spy(*args, **kwargs):
        seen.append("study_together" in kwargs)
        return recommend(*args, **kwargs)

    monkeypatch.setattr(api, "recommend", spy)
    body = {"program_id": "khdl", "expected_revision": ready_context["revision"]}
    response = client.post("/me/recommendations", json=body | ({"solo_thesis": mode} if mode else {}))
    assert response.status_code == 200, response.text
    assert seen == [bool(mode)]
