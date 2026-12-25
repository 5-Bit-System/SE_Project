"""Route POST /me/recommendations/alternatives."""

from tests.integrations.conftest import client, ready_context  # noqa: F401

URL = "/me/recommendations/alternatives"


def test_alternatives_requires_authentication(client):  # noqa: F811
    body = {"program_id": "khdl", "fill_credits": 3}
    assert client.post(URL, json=body).status_code == 401


def test_alternatives_route(client, ready_context):  # noqa: F811
    base = {"program_id": "khdl", "expected_revision": ready_context["revision"]}

    filled = client.post(URL, json={**base, "course_codes": [], "fill_credits": 3})
    assert filled.status_code == 200, filled.text
    payload = filled.json()
    assert set(payload) == {"context_revision", "alternatives"}
    assert payload["context_revision"] == ready_context["revision"]
    assert len(payload["alternatives"]) == 3
    first = payload["alternatives"][0]
    assert {
        "code", "name_en", "requirement_type", "group_name", "needs_in_progress", "unlocks",
    } <= set(first)
    assert first["credits"] == 3

    swapped = client.post(
        URL,
        json={
            **base,
            "course_codes": [first["code"].lower()],
            "replace_code": first["code"].lower(),
            "count": 1,
        },
    )
    assert swapped.status_code == 200, swapped.text
    assert [item["code"] for item in swapped.json()["alternatives"]] != [first["code"]]
    assert len(swapped.json()["alternatives"]) == 1

    for extra in (
        {},
        {"fill_credits": 3, "replace_code": "MAT2505", "course_codes": ["MAT2505"]},
        {"replace_code": "MAT2505", "course_codes": []},
        {"fill_credits": 3, "course_codes": ["NOPE101"]},
        {"fill_credits": 0},
        {"fill_credits": 31},
        {"fill_credits": 3, "count": 6},
        {"fill_credits": 3, "course_codes": ["MAT2505"] * 21},
    ):
        response = client.post(URL, json={**base, **extra})
        assert response.status_code == 422, (extra, response.text)

    stale = client.post(URL, json={**base, "expected_revision": "0" * 64, "fill_credits": 3})
    assert stale.status_code == 409
