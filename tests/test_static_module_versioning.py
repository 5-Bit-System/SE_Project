"""Tests for static module importmap versioning and Cache-Control headers."""

from __future__ import annotations

import base64
import hashlib
import json
import re
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app

STATIC_ROOT = Path(__file__).resolve().parents[1] / "app" / "static"


def _expected_revision(filename: str) -> str:
    return hashlib.sha256((STATIC_ROOT / filename).read_bytes()).hexdigest()[:16]


def test_index_returns_no_store_and_injects_importmap_before_module_scripts() -> None:
    client = TestClient(app)
    response = client.get("/")

    assert response.status_code == 200
    assert response.headers.get("cache-control") == "no-store"

    html = response.text
    match = re.search(r'<script type="importmap">(.*?)</script>', html, re.DOTALL)
    assert match is not None
    import_map_hash = base64.b64encode(hashlib.sha256(match.group(1).encode("utf-8")).digest()).decode("ascii")
    assert response.headers["x-csp-import-map"] == f"'sha256-{import_map_hash}'"

    rec_workspace_marker = '<script src="/static/recommendation-workspace.js?v='
    rec_workspace_pos = html.find(rec_workspace_marker)
    assert rec_workspace_pos != -1
    assert match.start() < rec_workspace_pos

    payload = json.loads(match.group(1))
    expected_hash = _expected_revision("recommendation-model.mjs")
    assert len(expected_hash) == 16
    assert (
        payload["imports"]["/static/recommendation-model.mjs"]
        == f"/static/recommendation-model.mjs?v={expected_hash}"
    )


def test_static_module_cache_control_headers() -> None:
    client = TestClient(app)
    expected_hash = _expected_revision("recommendation-model.mjs")

    versioned = client.get(f"/static/recommendation-model.mjs?v={expected_hash}")
    assert versioned.status_code == 200
    assert versioned.headers.get("cache-control") == "public, max-age=31536000, immutable"

    unversioned = client.get("/static/recommendation-model.mjs")
    assert unversioned.status_code == 200
    assert unversioned.headers.get("cache-control") == "no-cache"


def test_chat_script_styles_and_modules_are_versioned() -> None:
    html = TestClient(app).get("/").text
    for name in ("recommendation-chat.js", "recommendation-chat.css"):
        assert f'/static/{name}?v={_expected_revision(name)}"' in html
    payload = json.loads(re.search(r'<script type="importmap">(.*?)</script>', html, re.DOTALL).group(1))
    for module in ("recommendation-planner-model.mjs", "recommendation-chat-model.mjs",
                   "recommendation-chat-view.mjs"):
        assert payload["imports"][f"/static/{module}"] == f"/static/{module}?v={_expected_revision(module)}"
