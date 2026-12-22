from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.catalog import load_catalog
from app.integrations.daotao import store
from tests.support.catalog_fixtures import mark_catalog_reviewed_for_test
from tests.support.system_auth import SyntheticAccounts

SELECTIONS = {
    "selected_track_id": "synthetic_track",
    "selected_graduation_path_id": "thesis",
}
REQUIRED_ALERT = {
    "severity": "blocked",
    "root_code": "MAT2505",
    "root_name": "Synthetic MAT2505",
    "root_name_en": None,
    "reason": "prerequisite_unknown",
    "chain": ["MAT2505"],
    "affected": [
        {"code": "MAT2505", "name": "Synthetic MAT2505", "name_en": None,
         "requirement": "required"},
        {"code": "MAT3399", "name": "Synthetic MAT3399", "name_en": None,
         "requirement": "required"},
    ],
    "alternative_path_ids": [],
}
REQUIRED_ONLY_ALERT = {
    "severity": "blocked",
    "root_code": "OR101",
    "root_name": "Synthetic OR101",
    "root_name_en": None,
    "reason": "prerequisite_unknown",
    "chain": ["OR101"],
    "affected": [{
        "code": "OR101", "name": "Synthetic OR101", "name_en": None,
        "requirement": "required",
    }],
    "alternative_path_ids": [],
}
THESIS_ALERT = {
    **REQUIRED_ALERT,
    "affected": [*REQUIRED_ALERT["affected"], {
        "code": "THESIS101", "name": "Synthetic THESIS101", "name_en": None,
        "requirement": "graduation",
    }],
    "alternative_path_ids": ["project"],
}


@pytest.fixture
def portal_profile(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    profile = {
        "subject": "synthetic",
        "profile": {"program": "Khoa học dữ liệu", "cohort": "68"},
        "snapshot": {
            "schema_version": 1,
            "completeness": "complete",
            "digest": "synthetic",
            "unknown_rows": [],
            "attempts": [{
                "row_key": "0", "code": "PHI1006", "credits": "3",
                "grade10": "8.5", "letter": "A", "grade4": "3.7",
            }],
        },
    }
    monkeypatch.setattr(store, "profile", lambda _owner: profile)
    return profile


@pytest.fixture
def alert_client(
    verified_client: TestClient,
    fake_accounts: SyntheticAccounts,
    portal_profile: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> TestClient:
    from app.api import academic

    catalog = mark_catalog_reviewed_for_test(load_catalog("khdl").model_copy(deep=True))
    codes = {"PHI1006", "MAT2505", "MAT2400", "MAT3399", "OR101", "THESIS101", "THESIS102"}
    catalog.courses = [course for course in catalog.courses if course.code in codes]
    for course in catalog.courses:
        if course.code in {"MAT2505", "OR101"}:
            course.prerequisite_status = "unknown"
    monkeypatch.setattr(academic, "load_catalog", lambda _program_id: catalog)
    fake_accounts.issue(verified_client, "synthetic-owner", portal_profile["subject"], linked=True)
    return verified_client


def test_course_board_explains_required_courses_and_each_graduation_path(alert_client: TestClient) -> None:
    response = alert_client.get("/me/course-status", params={"selected_track_id": "synthetic_track"})

    assert response.status_code == 200, response.text
    board = response.json()
    assert board["prerequisite_alerts"] == [REQUIRED_ALERT, REQUIRED_ONLY_ALERT]
    assert {path["id"]: path["prerequisite_alerts"] for path in board["selections"]["paths"]} == {
        "thesis": [THESIS_ALERT],
        "project": [],
    }


def test_course_board_returns_empty_alert_lists_without_usable_transcript(
    alert_client: TestClient, portal_profile: dict[str, Any],
) -> None:
    portal_profile["snapshot"]["completeness"] = "unknown"

    response = alert_client.get("/me/course-status", params=SELECTIONS)

    assert response.status_code == 200, response.text
    board = response.json()
    assert "source_incomplete" in board["blocking_reasons"]
    assert board["prerequisite_alerts"] == []
    assert {path["id"]: path["prerequisite_alerts"] for path in board["selections"]["paths"]} == {
        "thesis": [], "project": [],
    }


def test_eligibility_keeps_existing_strict_course_states(alert_client: TestClient) -> None:
    response = alert_client.get("/me/eligibility", params={"program_id": "khdl", **SELECTIONS})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["completed_course_codes"] == ["PHI1006"]
    assert [course["code"] for course in body["eligible_courses"]] == ["MAT2400"]
    assert {course["code"]: [reason["kind"] for reason in course["reasons"]]
            for course in body["blocked_courses"]} == {
        "MAT2505": ["prerequisite_unknown"],
        "MAT3399": ["missing_prerequisites"],
        "OR101": ["prerequisite_unknown"],
        "THESIS101": ["missing_prerequisites"],
        "THESIS102": ["missing_prerequisites", "graduation_path_mismatch"],
    }


@pytest.mark.parametrize("endpoint", ["/me/recommendations", "/me/recommendations/variants"])
@pytest.mark.parametrize(
    ("max_credits", "goal", "intent_status", "expected_codes"),
    [
        (3, "", "ready", ["MAT2400"]),
        (1, "", "ready", []),
        (3, "không biết nên học gì kỳ tới", "needs_clarification", []),
    ],
    ids=["selected-bundle", "empty-bundle", "needs-clarification"],
)
def test_recommendation_results_include_alerts_with_unchanged_course_codes(
    alert_client: TestClient,
    endpoint: str,
    max_credits: int,
    goal: str,
    intent_status: str,
    expected_codes: list[str],
) -> None:
    context = alert_client.get("/me/academic-context", params={"program_id": "khdl", **SELECTIONS})
    assert context.status_code == 200, context.text
    response = alert_client.post(endpoint, json={
        "program_id": "khdl", **SELECTIONS, "max_credits": max_credits,
        "credit_tolerance": 0, "goal": goal, "expected_revision": context.json()["revision"],
    })

    assert response.status_code == 200, response.text
    body = response.json()
    if endpoint.endswith("/variants"):
        assert set(body["variants"]) == {"balanced", "graduation", "direction"}
        results = body["variants"].values()
    else:
        results = [body]
    for result in results:
        assert result["intent"]["status"] == intent_status
        assert [course["code"] for course in result["recommendations"]] == expected_codes
        assert result["prerequisite_alerts"] == [THESIS_ALERT, REQUIRED_ONLY_ALERT]


def test_new_student_without_passed_courses_still_gets_path_alerts(
    alert_client: TestClient, portal_profile: dict[str, Any],
) -> None:
    portal_profile["snapshot"]["attempts"][0].update(grade10="2.0", letter="F", grade4="0.0")

    board = alert_client.get(
        "/me/course-status", params={"selected_track_id": "synthetic_track"}
    ).json()

    alerts = {path["id"]: path["prerequisite_alerts"] for path in board["selections"]["paths"]}
    assert [alert["root_code"] for alert in alerts["thesis"]] == ["MAT2505"]
    assert alerts["project"] == []
