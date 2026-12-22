import httpx
import pytest

from app.config import get_settings
from app.recommendation import llm as rec_llm
from app.services.api_key_manager import _shared_pool

KEYS = ("synthetic-a", "synthetic-b", "synthetic-c", "synthetic-d")
MODEL = "gemini-3.5-flash-lite"


@pytest.fixture
def google(monkeypatch, tmp_path):
    """Configure keys and fake Google; statuses maps a key to its HTTP status."""

    def configure(keys, statuses=None, *, single="", base_url=""):
        keys_file = tmp_path / "pool.txt"
        keys_file.write_text("\n".join(keys), encoding="utf-8")
        monkeypatch.setenv("GEMINI_API_KEYS_FILE", str(keys_file))
        monkeypatch.setenv("GEMINI_API_KEY", single)
        monkeypatch.setenv("GEMINI_BASE_URL", base_url)
        monkeypatch.setenv("GEMINI_MODEL", MODEL)
        get_settings.cache_clear()
        calls = []

        def fake_post(url, *, headers, json, timeout):
            key = headers.get("x-goog-api-key") or headers["Authorization"].removeprefix("Bearer ")
            model = url.split("/models/")[-1].split(":")[0]
            calls.append((model, key))
            assert key not in url
            status = (statuses or {}).get(key, 200)
            if callable(status):
                status = status(model)
            if isinstance(status, Exception):
                raise status
            if status == "invalid":
                return httpx.Response(
                    400,
                    request=httpx.Request("POST", url),
                    json={"error": {"details": [{"reason": "API_KEY_INVALID"}]}},
                )
            return httpx.Response(
                status,
                request=httpx.Request("POST", url),
                json={
                    "candidates": [{"content": {"parts": [{"text": "ok"}]}}],
                    "choices": [{"message": {"content": "ok"}}],
                },
            )

        monkeypatch.setattr(httpx, "post", fake_post)
        return calls

    _shared_pool.cache_clear()
    yield configure
    _shared_pool.cache_clear()


def test_rotates_across_calls(google):
    calls = google(KEYS[:3])
    for _ in range(4):
        assert rec_llm._llm_text("hi") == "ok"
    assert calls == [(MODEL, KEYS[i]) for i in (0, 1, 2, 0)]


@pytest.mark.parametrize("status", [429, 401, 403, "invalid"])
def test_rejected_key_moves_to_next_key_with_same_model(google, status):
    calls = google(KEYS[:3], {KEYS[0]: status})
    assert rec_llm._llm_text("hi") == "ok"
    assert calls == [(MODEL, KEYS[0]), (MODEL, KEYS[1])]
    calls.clear()
    for _ in range(3):
        rec_llm._llm_text("hi")
    assert KEYS[0] not in {key for _, key in calls}


def test_at_most_three_keys_per_model(google):
    calls = google(KEYS, {key: 429 for key in KEYS[:3]})
    assert rec_llm._llm_text("hi") == "ok"
    assert [key for _, key in calls] == list(KEYS)
    assert [model == MODEL for model, _ in calls] == [True, True, True, False]


@pytest.mark.parametrize("failure", [404, 503, httpx.ReadTimeout("slow")])
def test_model_failure_changes_model_after_one_key(google, failure):
    calls = google(KEYS[:3], {KEYS[0]: failure})
    assert rec_llm._llm_text("hi") == "ok"
    assert len(calls) == 2
    assert calls[1][0] != MODEL


@pytest.mark.parametrize("keys", [KEYS[:1], KEYS[:2]])
def test_fallback_models_still_tried_when_every_key_is_resting(google, keys):
    def primary_limited(model):
        return 429 if model == MODEL else 200

    calls = google(keys, {key: primary_limited for key in keys})
    assert rec_llm._llm_text("hi") == "ok"
    assert len(calls) == len(keys) + 1
    assert rec_llm._llm_text("hi") == "ok"


def test_single_key_429_tries_every_model(google):
    calls = google((), {KEYS[0]: 429}, single=KEYS[0])
    with pytest.raises(httpx.HTTPStatusError):
        rec_llm._llm_text("hi")
    assert calls == [(model, KEYS[0]) for model in rec_llm._candidate_models(MODEL)]


@pytest.mark.parametrize("status", [401, 403])
def test_single_key_auth_failure_stops(google, status):
    calls = google((), {KEYS[0]: status}, single=KEYS[0])
    with pytest.raises(httpx.HTTPStatusError):
        rec_llm._llm_text("hi")
    assert calls == [(MODEL, KEYS[0])]


def test_proxy_never_uses_pool_keys(google):
    calls = google(KEYS, single="proxy-key", base_url="https://proxy.example/v1")
    for _ in range(3):
        assert rec_llm._llm_text("hi") == "ok"
    assert {key for _, key in calls} == {"proxy-key"}


def test_proxy_without_own_key_does_not_receive_a_pool_key(google):
    calls = google(KEYS, base_url="https://proxy.example/v1")
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        rec_llm._llm_text("hi")
    assert calls == []


def test_error_redacts_the_rotated_key_and_logs_no_keys(google, caplog):
    google(KEYS[:2], {KEYS[0]: 429, KEYS[1]: httpx.ConnectError(f"bad header {KEYS[1]}")})
    with pytest.raises(RuntimeError) as exc_info:
        rec_llm._llm_text("hi")
    assert "[REDACTED_API_KEY]" in str(exc_info.value)
    assert not any(key in str(exc_info.value) + caplog.text for key in KEYS)
