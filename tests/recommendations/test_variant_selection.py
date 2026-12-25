"""Courses that cannot wait come first, and tied variants show different courses."""

from app.services.recommendation_service import recommend, recommend_variants
from tests.recommendations.test_regulation_3626 import _catalog, _course, _request
from tools.evaluate_recommendations import VARIANT_WEIGHT_PRESETS


def _chain_catalog():
    # K1 -> K2 -> K3 needs three terms; each F course unlocks more courses but has no long chain.
    chain = [_course("K1"), _course("K2", prerequisites=[["K1"]]),
             _course("K3", prerequisites=[["K2"]])]
    fans = [_course(f"F{i}") for i in range(6)]
    leaves = [_course(f"L{i}{j}", prerequisites=[[f"F{i}"]]) for i in range(6) for j in range(4)]
    return _catalog(127, [*fans, *leaves, *chain])


def _codes(response):
    return {item.code for item in response.recommendations}


def test_course_heading_a_chain_as_long_as_the_remaining_terms_is_not_skipped():
    catalog = _chain_catalog()
    urgent = recommend_variants(
        catalog, _request(max_credits=12, target_remaining_terms=3), VARIANT_WEIGHT_PRESETS)
    assert all("K1" in _codes(response) for response in urgent.values())


def test_chain_boost_needs_a_known_deadline_and_no_slack():
    catalog = _chain_catalog()
    relaxed = recommend(catalog, _request(max_credits=12, target_remaining_terms=6))
    unknown = recommend(catalog, _request(max_credits=12))
    assert "K1" not in _codes(relaxed)
    assert "K1" not in _codes(unknown)


def test_tied_variants_do_not_repeat_the_same_bundle():
    catalog = _catalog(127, [_course(f"C{i:02d}") for i in range(30)])
    variants = recommend_variants(catalog, _request(max_credits=15), VARIANT_WEIGHT_PRESETS)
    assert len({frozenset(_codes(response)) for response in variants.values()}) == len(variants)
    assert len({response.selected_credits for response in variants.values()}) == 1
