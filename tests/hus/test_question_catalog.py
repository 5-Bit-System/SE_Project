"""The discoverable menu must describe scoped, answerable questions."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.hus import router as hus_router_mod
from app.hus.question_catalog import question_catalog
from app.hus.rag_loader import HUSRAGData, RAGDataError
from tests.hus.conftest import auth_patch, hus_test_app, make_test_runtime


@pytest.fixture(scope="module")
def rag_data() -> HUSRAGData:
    return HUSRAGData.load_current()


@pytest.fixture
def client(rag_data: HUSRAGData, monkeypatch):
    runtime = make_test_runtime(rag_data)
    monkeypatch.setattr(hus_router_mod, "get_hus_runtime", lambda: runtime)
    with auth_patch("u-menu"), TestClient(hus_test_app()) as c:
        yield c


def test_catalog_requires_known_exact_scope_and_never_falls_back(client):
    assert client.get("/hus/questions").status_code == 422
    assert client.get("/hus/questions", params={"major": "foreign", "version": "QD3569-2023"}).status_code == 422
    assert client.get("/hus/questions", params={"major": "mathematics", "version": "QD3569-2023"}).status_code == 404


@pytest.mark.parametrize(
    "major,version",
    [
        ("mathematics", "QD3565-2023"),
        ("mathematics_informatics", "QD3567-2023"),
        ("computer_science", "QD3568-2023"),
        ("data_science", "QD3569-2023"),
    ],
)
def test_catalog_covers_scoped_sources_and_courses_without_promoting_ai(client, rag_data, major, version):
    response = client.get("/hus/questions", params={"major": major, "version": version})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    value = response.json()
    assert value["major"] == major and value["version"] == version
    assert value["release_sha256"] == rag_data.release_identity["release_sha256"]
    groups = {group["id"]: group for group in value["groups"]}
    assert set(groups) == {"f1", "f2", "f3", "help"}
    entries = [item for group in value["groups"] for item in group["questions"]]
    assert len({item["id"] for item in entries}) == len(entries)
    courses = rag_data.f2_courses(major=major, version=version)
    assert {
        item["request"]["course_code"] for item in groups["f2"]["questions"] if "course_code" in item["request"]
    } == {c.course_code for c in courses}
    for item in entries:
        assert item["request"]["major"] == major
        assert "allow_generated_reference" not in item["request"]
        assert item["requires_ai"] == (item in groups["f3"]["questions"])
    assert not any(item["request"].get("field") == "official_assessment" for item in entries)


def test_sample_exposed_menu_questions_answer_with_citations(client):
    for scope in client.get("/hus/config").json()["majors"]:
        menu = client.get("/hus/questions", params={"major": scope["id"], "version": scope["version"]}).json()
        for group in menu["groups"]:
            for item in group["questions"][:2]:
                payload = {**item["request"], "allow_generated_reference": item["requires_ai"]}
                res = client.post("/hus/chat", json=payload)
                assert res.status_code == 200, item
                body = res.json()
                if group["id"] == "help":
                    assert body["mode"] == "basic_chat" and body["hus_answer"] is None
                    continue
                ans = body["hus_answer"]
                assert ans["status"] == "answered", (item, ans["reply"])
                assert ans["dataset"] == group["id"] and ans["citations"]


def test_catalog_ai_questions_cannot_enable_their_own_consent(client):
    menu = client.get("/hus/questions", params={"major": "data_science", "version": "QD3569-2023"}).json()
    ai = next(g for g in menu["groups"] if g["id"] == "f3")["questions"][0]
    ans = client.post("/hus/chat", json=ai["request"]).json()["hus_answer"]
    assert ans["status"] == "needs_clarification" and not ans["citations"]


def test_catalog_data_error_is_sanitized(client, monkeypatch):
    def corrupt():
        raise RAGDataError("private/path")

    monkeypatch.setattr(hus_router_mod, "get_hus_runtime", corrupt)
    res = client.get("/hus/questions", params={"major": "data_science", "version": "QD3569-2023"})
    assert res.status_code == 503 and "private/path" not in res.text


def test_missing_or_conflicting_credits_and_hours_are_not_advertised(rag_data: HUSRAGData):
    original = rag_data.f2_courses(major="data_science", version="QD3569-2023")[0]
    for rows in [({"credits_in_source": None},), ({"credits_in_source": 2}, {"credits_in_source": 3})]:
        course = replace(original, source_rows=rows, course_metadata={"values": {"hours": None}})
        data = SimpleNamespace(
            f2_courses=lambda **_: (course,),
            chunks=lambda *_, **__: (),
            get_f2_program=lambda **_: None,
            release_identity={},
        )
        value = question_catalog(data, major="data_science", version="QD3569-2023")
        questions = next(g for g in value["groups"] if g["id"] == "f2")["questions"]
        assert {q["request"]["field"] for q in questions} == {"name", "prerequisites"}
        assert not next(g for g in value["groups"] if g["id"] == "f3")["questions"]
