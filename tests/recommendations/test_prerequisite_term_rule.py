"""A prerequisite must be finished (or in progress) before the term that takes the course."""

import pytest

from app.models import RecommendationRequest
from app.services.recommendation_service import recommend_variants
from tools.evaluate_recommendations import VARIANT_WEIGHT_PRESETS, load_hus_catalogs

CATALOGS = load_hus_catalogs()
# Giải tích 2 -> Giải tích 3 of each programme.
ANALYSIS = {
    "khdl_7460108_2022": ("MAT2502", "MAT2503"),
    "khmtt_7480113qtd_2022": ("MAT2502", "MAT2503"),
    "toan_hoc_7460101_2022": ("MAT2303", "MAT2304"),
    "toan_tin_7460117_2022": ("MAT2303", "MAT2304"),
}


def _variants(catalog, **extra):
    request = RecommendationRequest(
        program_id=catalog.program.program_id, limit=14, max_credits=23, **extra
    )
    return recommend_variants(catalog, request, VARIANT_WEIGHT_PRESETS)


def _histories(catalog):
    """A few transcripts: nothing yet, then growing prefixes of a valid course order."""
    done: set[str] = set()
    histories = [(set(), set())]
    while True:
        layer = [
            c.code for c in catalog.courses
            if c.code not in done and all(done & set(clause) for clause in c.prerequisites)
        ]
        if not layer:
            return histories
        histories.append((set(done), set(layer[::2])))
        done |= set(layer)
        histories.append((set(done), set()))


@pytest.mark.parametrize("program_id", sorted(CATALOGS))
def test_no_variant_takes_a_course_together_with_its_prerequisite(program_id):
    catalog = CATALOGS[program_id]
    courses = {c.code: c for c in catalog.courses}
    for passed, in_progress in _histories(catalog):
        done = passed | in_progress
        for name, response in _variants(
            catalog,
            passed_course_codes=sorted(passed),
            in_progress_course_codes=sorted(in_progress),
        ).items():
            for item in response.recommendations:
                clauses = courses[item.code].prerequisites
                assert all(done & set(clause) for clause in clauses), (name, item.code, passed)


@pytest.mark.parametrize("program_id", sorted(ANALYSIS))
def test_analysis_3_waits_for_analysis_2(program_id):
    catalog = CATALOGS[program_id]
    second, third = ANALYSIS[program_id]
    first = next(c for c in catalog.courses if c.code == second).prerequisites[0]
    # The system never proposes Analysis 3 together with Analysis 2 ...
    for response in _variants(
        catalog, passed_course_codes=first, pinned_course_codes=[second]
    ).values():
        codes = {item.code for item in response.recommendations}
        assert second in codes and third not in codes
    # ... the student may, by pinning both: it is not an internship.
    for response in _variants(
        catalog, passed_course_codes=first, pinned_course_codes=[second, third]
    ).values():
        assert {second, third} <= {item.code for item in response.recommendations}
    for extra in ({"passed_course_codes": [*first, second]},
                  {"passed_course_codes": first, "in_progress_course_codes": [second]}):
        for response in _variants(catalog, pinned_course_codes=[third], **extra).values():
            assert third in {item.code for item in response.recommendations}
