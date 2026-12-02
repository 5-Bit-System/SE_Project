"""Integration tests for strict GPA outlook/what-if endpoints and recommendation GPA advisory."""

from __future__ import annotations

from app.academic_policies import GPA_GATE_POLICY_VERSION


def _authenticate(client, owner: str = "synthetic-owner"):
    client.fake_accounts.issue(client, owner, "synthetic", linked=True)


def test_gpa_endpoints_require_auth_and_ready_context(client):
    assert client.get("/me/gpa-outlook?program_id=khdl").status_code == 401
    assert client.post("/me/gpa-what-if", json={"program_id": "khdl"}).status_code == 401

    _authenticate(client)
    outlook_res = client.get("/me/gpa-outlook?program_id=khdl")
    assert outlook_res.status_code == 409
    assert outlook_res.json()["detail"]["code"] == "academic_context_not_ready"

    what_if_res = client.post(
        "/me/gpa-what-if",
        json={"program_id": "khdl", "expected_revision": None, "assumptions": {}},
    )
    assert what_if_res.status_code == 409
    assert what_if_res.json()["detail"]["code"] == "academic_context_not_ready"


def test_gpa_outlook_returns_three_states_and_draft_gates(client, ready_context):
    # ready_context has PHI1006 (3 TC, D -> 1.0)
    # 1) reachable with low target and future credits
    res_reach = client.get("/me/gpa-outlook?program_id=khdl&target=2.00&future_credits=10")
    assert res_reach.status_code == 200, res_reach.text
    data_reach = res_reach.json()
    assert data_reach["context_revision"] == ready_context["revision"]
    assert data_reach["policy_version"] == GPA_GATE_POLICY_VERSION
    assert data_reach["outlook"]["state"] == "reachable"
    assert data_reach["outlook"]["current_gpa4"] == 1.0
    assert data_reach["outlook"]["counted_credits"] == 3
    assert data_reach["outlook"]["future_credits"] == 10
    assert data_reach["gates"]["graduation"]["verified"] is True
    assert data_reach["gates"]["graduation"]["min_gpa4"] == 2.0
    assert data_reach["gates"]["graduation"]["status"] == "below"
    assert data_reach["gates"]["thesis"]["verified"] is False
    assert data_reach["gates"]["thesis"]["min_gpa4"] == 2.7
    assert data_reach["gates"]["thesis"]["customizable"] is True
    assert data_reach["gates"]["thesis"]["user_configured"] is False
    assert data_reach["gates"]["thesis"]["status"] == "below"

    # Custom thesis threshold via query param
    res_custom = client.get(
        "/me/gpa-outlook?program_id=khdl&target=2.00&future_credits=10&thesis_min_gpa4=3.00"
    )
    assert res_custom.status_code == 200, res_custom.text
    custom_thesis = res_custom.json()["gates"]["thesis"]
    assert custom_thesis["min_gpa4"] == 3.0
    assert custom_thesis["verified"] is False
    assert custom_thesis["user_configured"] is True
    assert custom_thesis["status"] == "below"

    # 2) needs_improvement: 3 TC D (1.0) + 0 future credits, target 3.00 -> PHI1006 needs B
    res_need = client.get("/me/gpa-outlook?program_id=khdl&target=3.00&future_credits=0")
    assert res_need.status_code == 200, res_need.text
    data_need = res_need.json()
    assert data_need["outlook"]["state"] == "needs_improvement"
    assert data_need["outlook"]["required_level"] == "B"
    assert [item["code"] for item in data_need["outlook"]["items"]] == ["PHI1006"]
    assert data_need["outlook"]["items"][0]["min_letter"] == "B"

    # 3) unreachable: add a C course so even improving PHI1006 to A+ cannot reach 3.90 with 0 future credits
    client.profile_data["snapshot"]["attempts"].append(
        {
            "row_key": "1",
            "code": "MAT2400",
            "credits": "3",
            "grade10": "6.0",
            "letter": "C",
            "grade4": "2",
        }
    )
    res_unreach = client.get("/me/gpa-outlook?program_id=khdl&target=3.90&future_credits=0")
    assert res_unreach.status_code == 200, res_unreach.text
    assert res_unreach.json()["outlook"]["state"] == "unreachable"

    # 4) invalid target or thesis_min_gpa4 -> 422
    assert client.get("/me/gpa-outlook?program_id=khdl&target=0").status_code == 422
    assert client.get("/me/gpa-outlook?program_id=khdl&target=4.5").status_code == 422
    assert (
        client.get("/me/gpa-outlook?program_id=khdl&target=2.00&thesis_min_gpa4=0").status_code
        == 422
    )
    assert (
        client.get("/me/gpa-outlook?program_id=khdl&target=2.00&thesis_min_gpa4=4.5").status_code
        == 422
    )


def test_gpa_what_if_validation_revisions_and_assumptions(client, ready_context):
    rev = ready_context["revision"]

    # Missing revision -> 409
    missing = client.post(
        "/me/gpa-what-if",
        json={"program_id": "khdl", "target": "3.00", "assumptions": {"PHI1006": "A"}},
    )
    assert missing.status_code == 409
    assert missing.json()["detail"] == "context_revision_required"

    # Stale revision -> 409
    stale = client.post(
        "/me/gpa-what-if",
        json={
            "program_id": "khdl",
            "expected_revision": "0" * 64,
            "target": "3.00",
            "assumptions": {"PHI1006": "A"},
        },
    )
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "context_changed"

    # Valid what-if assumption: PHI1006 D -> A (3.7) makes target 3.50 reachable and gates ok
    ok = client.post(
        "/me/gpa-what-if",
        json={
            "program_id": "khdl",
            "expected_revision": rev,
            "target": "3.50",
            "future_credits": 0,
            "assumptions": {"PHI1006": "A"},
        },
    )
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["context_revision"] == rev
    assert body["policy_version"] == GPA_GATE_POLICY_VERSION
    assert body["outlook"]["state"] == "reachable"
    assert body["outlook"]["current_gpa4"] == 3.7
    assert body["gates"]["graduation"]["status"] == "ok"
    assert body["gates"]["thesis"]["status"] == "ok"
    assert body["gates"]["thesis"]["min_gpa4"] == 2.7
    assert body["gates"]["thesis"]["user_configured"] is False

    # Custom thesis_min_gpa4=3.80 on what-if turns 3.7 into below
    custom_what_if = client.post(
        "/me/gpa-what-if",
        json={
            "program_id": "khdl",
            "expected_revision": rev,
            "target": "3.50",
            "future_credits": 0,
            "assumptions": {"PHI1006": "A"},
            "thesis_min_gpa4": "3.80",
        },
    )
    assert custom_what_if.status_code == 200, custom_what_if.text
    custom_gate = custom_what_if.json()["gates"]["thesis"]
    assert custom_gate["min_gpa4"] == 3.8
    assert custom_gate["user_configured"] is True
    assert custom_gate["status"] == "below"

    # Out-of-range thesis_min_gpa4 -> 422
    bad_thesis = client.post(
        "/me/gpa-what-if",
        json={
            "program_id": "khdl",
            "expected_revision": rev,
            "target": "3.50",
            "future_credits": 0,
            "assumptions": {"PHI1006": "A"},
            "thesis_min_gpa4": "4.50",
        },
    )
    assert bad_thesis.status_code == 422

    # Unknown course -> 422
    unknown = client.post(
        "/me/gpa-what-if",
        json={
            "program_id": "khdl",
            "expected_revision": rev,
            "target": "3.00",
            "future_credits": 0,
            "assumptions": {"NOPE999": "A"},
        },
    )
    assert unknown.status_code == 422
    assert unknown.json()["detail"] == "unknown_assumption_course"

    # Invalid letter -> 422
    bad_letter = client.post(
        "/me/gpa-what-if",
        json={
            "program_id": "khdl",
            "expected_revision": rev,
            "target": "3.00",
            "future_credits": 0,
            "assumptions": {"PHI1006": "Z"},
        },
    )
    assert bad_letter.status_code == 422
    assert bad_letter.json()["detail"] == "assumption_letter_invalid"


def test_academic_progress_remains_portal_only(client, ready_context):
    res = client.get("/me/academic-progress?program_id=khdl")
    assert res.status_code == 200
    data = res.json()
    assert data["gpa"] is None
    assert data["gpa_source"] == "portal_only"


def test_recommendations_passes_official_gpa4_and_surfaces_thesis_advisory(client, ready_context):
    # Set up official VNU source_summary with GPA < 2.50 and select thesis path with MAT2505 passed
    # so THESIS101 is eligible in eligibility engine and deferred by early-thesis gate.
    client.profile_data["snapshot"]["attempts"].append(
        {
            "row_key": "1",
            "code": "MAT2505",
            "credits": "3",
            "grade10": "6.0",
            "letter": "C",
            "grade4": "2",
        }
    )
    client.profile_data["snapshot"]["source_summary"] = [
        ["Điểm trung bình tích lũy hệ 4", "2,20"],
    ]
    ctx = client.get(
        "/me/academic-context?program_id=khdl&selected_track_id=synthetic_track"
        "&selected_graduation_path_id=thesis"
    ).json()
    assert ctx["status"] == "ready"

    res = client.post(
        "/me/recommendations",
        json={
            "program_id": "khdl",
            "expected_revision": ctx["revision"],
            "selected_track_id": "synthetic_track",
            "selected_graduation_path_id": "thesis",
            "target_remaining_terms": 2,
            "goal": "",
        },
    )
    assert res.status_code == 200, res.text
    payload = res.json()
    assert any("2.20" in w and "2.70" in w for w in payload["warnings"])
    assert payload["plan_explanation"] is not None
    assert any("2.20" in c and "2.70" in c for c in payload["plan_explanation"]["caveats"])

    # When official GPA >= 2.70, no thesis GPA advisory is emitted with default threshold
    client.profile_data["snapshot"]["source_summary"] = [
        ["Điểm trung bình tích lũy hệ 4", "2.85"],
    ]
    ctx_ok = client.get(
        "/me/academic-context?program_id=khdl&selected_track_id=synthetic_track"
        "&selected_graduation_path_id=thesis"
    ).json()
    res_ok = client.post(
        "/me/recommendations",
        json={
            "program_id": "khdl",
            "expected_revision": ctx_ok["revision"],
            "selected_track_id": "synthetic_track",
            "selected_graduation_path_id": "thesis",
            "target_remaining_terms": 2,
            "goal": "",
        },
    )
    assert res_ok.status_code == 200, res_ok.text
    payload_ok = res_ok.json()
    assert not any("2.70" in w and "khóa luận" in w.lower() for w in payload_ok["warnings"])

    # Custom thesis_min_gpa4=3.00 emits advisory for 2.85
    res_custom = client.post(
        "/me/recommendations",
        json={
            "program_id": "khdl",
            "expected_revision": ctx_ok["revision"],
            "selected_track_id": "synthetic_track",
            "selected_graduation_path_id": "thesis",
            "target_remaining_terms": 2,
            "goal": "",
            "thesis_min_gpa4": 3.0,
        },
    )
    assert res_custom.status_code == 200, res_custom.text
    payload_custom = res_custom.json()
    assert any("2.85" in w and "3.00" in w for w in payload_custom["warnings"])
    assert any("2.85" in c and "3.00" in c for c in payload_custom["plan_explanation"]["caveats"])
