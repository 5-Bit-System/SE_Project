"""Thread-safe round-robin pool of Gemini API keys with per-key cooldown."""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Collection
from functools import lru_cache
from typing import Any

BLOCKED_KEY_COOLDOWN_SECONDS = 3600.0


def key_status(status_code: int | None, body: str) -> int | None:
    """Google reports an invalid or expired key as 400; treat it as 401."""
    return 401 if "API_KEY_INVALID" in body else status_code


class ApiKeyPool:
    def __init__(self, keys: Collection[str], cooldown_seconds: float = 60.0) -> None:
        self._queue = deque(dict.fromkeys(keys))
        self._cooldown_seconds = cooldown_seconds
        self._cooling_until: dict[str, float] = {}
        self._lock = threading.Lock()

    def __len__(self) -> int:
        return len(self._queue)

    def acquire(self, exclude: Collection[str] = ()) -> str | None:
        """Return the next usable key and move it to the back, or None if there is none."""
        with self._lock:
            now = time.monotonic()
            for key in self._queue:
                if key not in exclude and self._cooling_until.get(key, 0.0) <= now:
                    self._queue.remove(key)
                    self._queue.append(key)
                    return key
            return None

    def penalize(self, key: str, seconds: float | None = None) -> None:
        """Rest this exact key; callers pass the key because other threads rotate the queue."""
        with self._lock:
            duration = self._cooldown_seconds if seconds is None else seconds
            until = time.monotonic() + duration
            self._cooling_until[key] = max(self._cooling_until.get(key, 0.0), until)

    def report_status(self, key: str, status_code: int | None) -> bool:
        """Rest a key rejected by Google; True means another key is worth trying."""
        if status_code == 429:
            self.penalize(key)
            return True
        if status_code in {401, 403}:
            self.penalize(key, BLOCKED_KEY_COOLDOWN_SECONDS)
            return True
        return False


@lru_cache(maxsize=8)
def _shared_pool(keys: tuple[str, ...], cooldown_seconds: float) -> ApiKeyPool:
    return ApiKeyPool(keys, cooldown_seconds)


def get_key_pool(settings: Any) -> ApiKeyPool:
    """Return the process-wide pool, shared by every feature using the same keys."""
    keys = tuple(getattr(settings, "gemini_api_keys", ()) or ())
    if not keys:
        single = (getattr(settings, "gemini_api_key", "") or "").strip()
        keys = (single,) if single else ()
    return _shared_pool(keys, float(getattr(settings, "api_key_cooldown_seconds", 60.0)))
