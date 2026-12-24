import httpx
import pytest

from app.config import get_settings
from app.services.advisor_service import call_gemini_api
from app.services.api_key_manager import _shared_pool

KEYS = ("synthetic-a", "synthetic-b", "synthetic-c", "synthetic-d")


@pytest.fixture
def google(monkeypatch, tmp_path):
    def configure(keys, statuses=None, *, single="", base_url=""):
        keys_file = tmp_path / "pool.txt"
        keys_file.write_text("\n".join(keys), encoding="utf-8")
        monkeypatch.setenv("GEMINI_API_KEYS_FILE", str(keys_file))
        monkeypatch.setenv("GEMINI_API_KEY", single)
        monkeypatch.setenv("GEMINI_BASE_URL", base_url)
        get_settings.cache_clear()
        calls = []

        def fake_post(_client, url, *, headers, json):
            key = headers.get("x-goog-api-key") or headers["Authorization"].removeprefix("Bearer ")
            assert key not in url
            calls.append(key)
            status = (statuses or {}).get(key, 200)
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

        monkeypatch.setattr(httpx.Client, "post", fake_post)
        return calls

    _shared_pool.cache_clear()
    yield configure
    _shared_pool.cache_clear()


def ask():
    return call_gemini_api("hi", get_settings().gemini_api_key)


def test_rotates_across_calls(google):
    calls = google(KEYS[:3])
    for _ in range(4):
        assert ask() == "ok"
    assert calls == [KEYS[i] for i in (0, 1, 2, 0)]


@pytest.mark.parametrize("status", [429, 401, 403, "invalid"])
def test_rejected_key_moves_to_next_key(google, status):
    calls = google(KEYS[:3], {KEYS[0]: status})
    assert ask() == "ok"
    assert calls == list(KEYS[:2])


def test_stops_after_three_keys(google):
    calls = google(KEYS, {key: 429 for key in KEYS})
    with pytest.raises(httpx.HTTPStatusError):
        ask()
    assert calls == list(KEYS[:3])


def test_server_error_does_not_rotate(google):
    calls = google(KEYS, {KEYS[0]: 503})
    with pytest.raises(httpx.HTTPStatusError):
        ask()
    assert calls == [KEYS[0]]


def test_single_key_is_called_even_while_resting(google):
    calls = google((), {KEYS[0]: 429}, single=KEYS[0])
    for _ in range(2):
        with pytest.raises(httpx.HTTPStatusError):
            ask()
    assert calls == [KEYS[0]] * 2


def test_explicit_key_is_honoured_without_rotation(google):
    calls = google(KEYS, {"caller-key": 429})
    with pytest.raises(httpx.HTTPStatusError):
        call_gemini_api("hi", "caller-key")
    assert calls == ["caller-key"]


def test_proxy_never_uses_pool_keys(google):
    calls = google(KEYS, single="proxy-key", base_url="https://proxy.example/v1")
    for _ in range(3):
        assert ask() == "ok"
    assert calls == ["proxy-key"] * 3


def test_proxy_without_own_key_does_not_receive_a_pool_key(google):
    calls = google(KEYS, base_url="https://proxy.example/v1")
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        ask()
    assert calls == []


def test_error_redacts_the_rotated_key(google):
    google(KEYS[:2], {KEYS[0]: 429, KEYS[1]: httpx.ConnectError(f"bad header {KEYS[1]}")})
    with pytest.raises(RuntimeError) as exc_info:
        ask()
    assert KEYS[1] not in str(exc_info.value)
    assert "[REDACTED_API_KEY]" in str(exc_info.value)
