from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from app import config
from app.services import api_key_manager
from app.services.api_key_manager import ApiKeyPool, get_key_pool


def test_keys_rotate_in_order_and_duplicates_are_dropped():
    pool = ApiKeyPool(["a", "b", "a", "c"])
    assert [pool.acquire() for _ in range(5)] == ["a", "b", "c", "a", "b"]


def test_rate_limited_key_rests_then_returns(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(api_key_manager.time, "monotonic", lambda: now[0])
    pool = ApiKeyPool(["a", "b"], cooldown_seconds=60)
    assert pool.report_status("a", 429)
    assert [pool.acquire() for _ in range(3)] == ["b", "b", "b"]
    now[0] += 61
    assert {pool.acquire(), pool.acquire()} == {"a", "b"}


def test_blocked_key_rests_longer_than_rate_limited_key(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(api_key_manager.time, "monotonic", lambda: now[0])
    pool = ApiKeyPool(["a"], cooldown_seconds=60)
    assert pool.report_status("a", 403)
    now[0] += 61
    assert pool.acquire() is None


def test_other_errors_do_not_rest_the_key():
    pool = ApiKeyPool(["a"])
    assert not pool.report_status("a", 503)
    assert pool.acquire() == "a"


def test_acquire_skips_excluded_and_returns_none_when_exhausted():
    pool = ApiKeyPool(["a", "b"])
    assert pool.acquire(exclude={"a"}) == "b"
    assert pool.acquire(exclude={"a", "b"}) is None


def test_concurrent_acquire_shares_load_evenly():
    keys = [f"k{i}" for i in range(10)]
    pool = ApiKeyPool(keys)
    with ThreadPoolExecutor(20) as executor:
        used = list(executor.map(lambda _: pool.acquire(), range(200)))
    assert all(used.count(key) == 20 for key in keys)


def test_pool_is_shared_and_falls_back_to_single_key():
    many = SimpleNamespace(gemini_api_keys=("x", "y"), gemini_api_key="z")
    assert get_key_pool(many) is get_key_pool(many)
    assert len(get_key_pool(many)) == 2
    assert get_key_pool(SimpleNamespace(gemini_api_key="z")).acquire() == "z"
    assert len(get_key_pool(SimpleNamespace(gemini_api_key=""))) == 0


@pytest.fixture
def fresh_settings():
    config.get_settings.cache_clear()
    yield
    config.get_settings.cache_clear()


def test_settings_read_keys_file(tmp_path, monkeypatch, fresh_settings):
    path = tmp_path / "keys.txt"
    path.write_text("\ufeff# note\n\n k1 \nk2\nk1\n", encoding="utf-8")
    monkeypatch.setenv("GEMINI_API_KEYS_FILE", str(path))
    settings = config.get_settings()
    assert settings.gemini_api_keys == ("k1", "k2")
    assert settings.gemini_api_key == "k1"


def test_settings_read_inline_keys_without_a_file(monkeypatch, fresh_settings):
    monkeypatch.setenv("GEMINI_API_KEYS", "k1, k2,,k1")
    assert config.get_settings().gemini_api_keys == ("k1", "k2")


def test_missing_keys_file_keeps_single_key(tmp_path, monkeypatch, fresh_settings):
    monkeypatch.setenv("GEMINI_API_KEYS_FILE", str(tmp_path / "none.txt"))
    monkeypatch.setenv("GEMINI_API_KEY", "single")
    settings = config.get_settings()
    assert settings.gemini_api_keys == ()
    assert settings.gemini_api_key == "single"
