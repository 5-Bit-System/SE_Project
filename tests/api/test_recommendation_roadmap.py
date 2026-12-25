"""Route POST /me/recommendation-chat/roadmap; the calculation itself is stubbed."""

from types import SimpleNamespace

import pytest

from app.api import recommendation_roadmap as api
from app.services import module_switches as switches
from app.services.lookup_turns import TurnGate
from tests.integrations.conftest import client, ready_context  # noqa: F401

URL = "/me/recommendation-chat/roadmap"


def course(code, **extra):
    return SimpleNamespace(code=code, name=f"Synthetic {code}", name_en=None, credits=4,
                           requirement_type="required", **extra)


ROADMAP = SimpleNamespace(
    status="partial", reason="term_limit",
    terms=(SimpleNamespace(year=2026, semester=2, credits=4, given=True, courses=(course("MAT2505"),)),),
    missing_courses=(course("MAT3399"),), missing_groups=(("Nhóm thử", 3),), missing_credits=None,
)


def body(context, **change):
    return {"program_id": "khdl", "expected_revision": context["revision"], "course_codes": ["MAT2505"],
            "academic_year_start": 2026, "semester": 2, "later_credits": 16, **change}


@pytest.fixture(autouse=True)
def calls(monkeypatch):
    switches.reset()
    seen = []
    monkeypatch.setattr(api, "build_roadmap",
                        lambda catalog, request, **kwargs: seen.append((request, kwargs)) or ROADMAP)
    yield seen
    switches.reset()


def answer(response):
    return response.status_code, response.json().get("detail")


def test_success_shape_and_cleaned_codes(client, ready_context, calls):  # noqa: F811
    response = client.post(URL, json=body(ready_context, course_codes=[" mat2505", "MAT2505"],
                                          in_progress_course_codes=["mat3399", "MAT3399"]))
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "private, no-store"
    shown = {"name_en": None, "credits": 4}
    assert response.json() == {
        "context_revision": ready_context["revision"], "status": "partial", "reason": "term_limit",
        "terms": [{"year": 2026, "semester": 2, "credits": 4, "given": True, "courses": [
            {"code": "MAT2505", "name": "Synthetic MAT2505", "requirement_type": "required", **shown}]}],
        "missing": {"credits": None,
                    "courses": [{"code": "MAT3399", "name": "Synthetic MAT3399", **shown}],
                    "groups": [{"name": "Nhóm thử", "credits": 3}]},
    }
    request, kwargs = calls[0]
    assert request.in_progress_course_codes == ["MAT3399"]
    assert request.passed_course_codes == ["PHI1006"]
    assert kwargs == {"first_term_codes": ["MAT2505"], "year": 2026, "semester": 2, "later_credits": 16,
                      "cumulative_gpa4": None}


def test_signed_out_and_csrf(client, ready_context, calls):  # noqa: F811
    client.headers["x-csrf-token"] = "wrong"
    assert answer(client.post(URL, json=body(ready_context))) == (403, "csrf_rejected")
    client.cookies.clear()
    assert answer(client.post(URL, json=body(ready_context))) == (401, "session_expired")
    assert calls == []


def test_revision_is_required_and_current(client, ready_context, calls):  # noqa: F811
    missing = body(ready_context)
    del missing["expected_revision"]
    assert answer(client.post(URL, json=missing)) == (409, "context_revision_required")
    assert client.post(URL, json=body(ready_context, expected_revision="0" * 64)).status_code == 409
    assert calls == []


def test_data_changed_during_the_calculation(client, ready_context, monkeypatch):  # noqa: F811
    def change(*args, **kwargs):
        client.profile_data["snapshot"]["attempts"] = []
        client.profile_data["snapshot"]["digest"] = "changed"
        return ROADMAP

    monkeypatch.setattr(api, "build_roadmap", change)
    response = client.post(URL, json=body(ready_context))
    assert response.status_code == 409 and "terms" not in response.json()


@pytest.mark.parametrize("change", [
    {"account_id": "secret-value"}, {"course_codes": []}, {"course_codes": ["secret-value"] * 21},
    {"semester": 3}, {"semester": "2"}, {"later_credits": 0}, {"later_credits": 31},
    {"academic_year_start": 1999},
])
def test_bad_body_is_rejected_without_an_echo(client, ready_context, calls, change):  # noqa: F811
    response = client.post(URL, json=body(ready_context, **change))
    assert response.status_code == 422, response.text
    assert response.json() == {"detail": "invalid_academic_request"}
    assert calls == []


def test_busy(client, ready_context, monkeypatch, calls):  # noqa: F811
    gate = TurnGate(running=1, waiting=0, wait_seconds=0.01)
    gate._free = 0
    monkeypatch.setattr(api, "roadmap_gate", gate)
    assert answer(client.post(URL, json=body(ready_context))) == (503, "recommendation_roadmap_busy")
    assert calls == []


def test_service_value_error(client, ready_context, monkeypatch):  # noqa: F811
    def refuse(*args, **kwargs):
        raise ValueError("MAT2505 secret-value")

    monkeypatch.setattr(api, "build_roadmap", refuse)
    response = client.post(URL, json=body(ready_context))
    assert response.status_code == 422
    assert response.json() == {"detail": "invalid_academic_request"}
    assert response.headers["cache-control"] == "private, no-store"


def test_module_switched_off(client, ready_context, monkeypatch, calls):  # noqa: F811
    state = switches._default()
    state["recommendation"]["enabled"] = False
    monkeypatch.setattr(switches, "_state", state)
    assert answer(client.post(URL, json=body(ready_context))) == (503, "recommendation_disabled")
    assert calls == []


def test_thesis_rule_and_english_group_names(client, ready_context, monkeypatch, calls):  # noqa: F811
    plan = SimpleNamespace(**vars(ROADMAP), thesis=SimpleNamespace(
        companions=2, suggested_credits=19, reason="keep_terms"))
    monkeypatch.setattr(api, "build_roadmap",
                        lambda catalog, request, **kwargs: calls.append((request, kwargs)) or plan)
    monkeypatch.setattr(api, "english_name", lambda name: f"en:{name}")
    response = client.post(URL, json=body(
        ready_context, solo_thesis="keep_terms", max_term_credits=23, language="en"))
    assert response.status_code == 200, response.text
    assert response.json()["thesis"] == {"companions": 2, "suggested_credits": 19, "reason": "keep_terms"}
    assert response.json()["missing"]["groups"] == [{"name": "en:Nhóm thử", "credits": 3}]
    request, kwargs = calls[0]
    assert request.solo_thesis == "keep_terms"
    assert kwargs["max_term_credits"] == 23
