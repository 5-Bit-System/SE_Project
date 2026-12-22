"""Real API tests with explicit v4 snapshot, LangGraph runtime, and isolated rollback."""

from __future__ import annotations

import hashlib
import json
import shutil

import pytest
from fastapi.testclient import TestClient

from app.hus import router as hus_router_mod
from app.hus.citation_assets import DEFAULT_ASSET_ROOT
from app.hus.citations import CitationResolver
from app.hus.data_release import digest, encoded
from app.hus.f3_detail import section_texts
from app.hus.f3_runtime_release import build_release, stage_preview
from app.hus.question_catalog import question_catalog
from app.hus.rag_loader import HUSRAGData
from tests.hus.conftest import FakeHUSChatModel, auth_patch, hus_test_app, make_test_runtime
from tests.hus.test_f3_runtime_release import CANDIDATE, PARENT, save

MAJORS = [
    ("mathematics", "QD3565-2023"),
    ("mathematics_informatics", "QD3567-2023"),
    ("computer_science", "QD3568-2023"),
    ("data_science", "QD3569-2023"),
]


@pytest.fixture(scope="module")
def pair(tmp_path_factory, historical_v3_data):
    root = tmp_path_factory.mktemp("f3-api")
    release = save(build_release(PARENT, CANDIDATE), root / "v4")
    stage_preview(release, root / "preview")
    return historical_v3_data, HUSRAGData.load_current(root / "preview"), root / "preview"


@pytest.fixture
def client(pair, monkeypatch):
    runtime = make_test_runtime(pair[1])
    monkeypatch.setattr(hus_router_mod, "get_hus_runtime", lambda: runtime)
    with auth_patch("u-v4"), TestClient(hus_test_app()) as c:
        yield c


def _payload(major="data_science", version="QD3569-2023", field="content"):
    return {
        "question": ("Nội dung" if field == "content" else "Mục tiêu") + " CME1000?",
        "major": major,
        "version": version,
        "allow_generated_reference": True,
    }


@pytest.mark.parametrize("major,version", MAJORS)
@pytest.mark.parametrize("field", ["content", "objectives"])
def test_v4_two_fields_preserve_exact_source_unit_locators(client, pair, major, version, field):
    source = {
        r["record_id"]: r
        for r in map(json.loads, (CANDIDATE / "records.jsonl").read_bytes().splitlines())
    }
    res = client.post("/hus/chat", json=_payload(major, version, field))
    assert res.status_code == 200
    ans = res.json()["hus_answer"]
    assert ans["status"] == "answered" and ans["release_id"] == pair[1].release_identity["release_id"]
    f3_cits = [c for c in ans["citations"] if c["dataset"] == "f3"]
    assert f3_cits
    for cit in f3_cits:
        assert cit["evidence_kind"] == "ai" and cit["display_label"] == "kiến thức AI"
        assert cit["open_url"] is None and cit["metadata"]["field"] == field
        loc = cit["locator"]
        record = source[loc["record_id"]]
        assert cit["quote"] == section_texts(record)[field][loc["start_char"] : loc["end_char"]]


@pytest.fixture(scope="module")
def v3_served(historical_v3_root):
    """v3 as the runtime serves it: superseded programmes hidden, like the current menu."""
    return HUSRAGData.load_current(historical_v3_root)


@pytest.mark.parametrize("major,version", MAJORS)
def test_menu_only_two_fields_and_f1_f2_menu_unchanged(client, pair, v3_served, major, version):
    old = question_catalog(v3_served, major=major, version=version)
    current = client.get("/hus/questions", params={"major": major, "version": version}).json()
    for group in ("f1", "f2", "help"):
        assert next(g for g in old["groups"] if g["id"] == group) == next(
            g for g in current["groups"] if g["id"] == group
        )
    f3_qs = next(g for g in current["groups"] if g["id"] == "f3")["questions"]
    assert {q["request"]["field"] for q in f3_qs} == {"content", "objectives"}
    assert len(f3_qs) == 2 * len(pair[1].f2_courses(major=major, version=version))


def test_f3_opt_in_and_provider_fallback_to_extractive(pair, monkeypatch):
    failing_rt = make_test_runtime(pair[1], chat_model=FakeHUSChatModel(reply_override=RuntimeError("503")))
    monkeypatch.setattr(hus_router_mod, "get_hus_runtime", lambda: failing_rt)
    with auth_patch("u-fb"), TestClient(hus_test_app()) as cli:
        denied = cli.post("/hus/chat", json={**_payload(), "allow_generated_reference": False}).json()
        assert denied["hus_answer"]["status"] == "needs_clarification"
        fb = cli.post("/hus/chat", json=_payload()).json()
        assert fb["generation_mode"] == "extractive"
        assert fb["hus_answer"]["status"] == "answered" and fb["hus_answer"]["citations"]


def test_isolated_root_v3_v4_v3_rollback(pair, tmp_path, monkeypatch):
    root = tmp_path / "rag"
    shutil.copytree(pair[2], root)
    shutil.copytree(PARENT, root / "releases" / PARENT.name)
    v4 = (root / "CURRENT.json").read_bytes()
    v3 = encoded(
        {
            "schema_version": "2.0",
            "state": "isolated_rollback_test",
            "release_id": PARENT.name,
            "release_path": "releases/" + PARENT.name,
            "release_sha256": pair[0].release_identity["release_sha256"],
            "index_entrypoint": "chunks.jsonl",
            "generated_reference_requires_opt_in": True,
        }
    )
    release_ids = []
    for pointer in (v3, v4, v3):
        (root / "CURRENT.json").write_bytes(pointer)
        rt = make_test_runtime(HUSRAGData.load_current(root))
        monkeypatch.setattr(hus_router_mod, "get_hus_runtime", lambda r=rt: r)
        with auth_patch("u-rb"), TestClient(hus_test_app()) as cli:
            res = cli.post("/hus/chat", json=_payload("data_science", "QD3569-2023")).json()
            release_ids.append(res["hus_answer"]["release_id"])
    assert release_ids[0] == release_ids[2] == PARENT.name
    assert release_ids[1] == pair[1].release_identity["release_id"]


def test_inherited_source_binary_and_foreign_asset_registry(client, pair, tmp_path):
    res = client.post(
        "/hus/chat",
        json={"question": "CME1000 có bao nhiêu tín chỉ?", "major": "data_science", "version": "QD3569-2023"},
    ).json()
    cit = res["hus_answer"]["citations"][0]
    assert cit["availability"] == "available"
    binary = client.get(cit["open_url"].split("#")[0])
    assert binary.status_code == 200 and binary.content.startswith(b"%PDF-")
    assert hashlib.sha256(binary.content).hexdigest() == cit["document_sha256"]

    registry = json.loads((DEFAULT_ASSET_ROOT / "registry.json").read_bytes())
    registry["release_sha256"] = "f" * 64
    registry.pop("registry_sha256")
    registry["registry_sha256"] = digest(encoded(registry))
    (tmp_path / "registry.json").write_bytes(encoded(registry))
    assert CitationResolver(pair[1], asset_root=tmp_path).assets.problem is not None
