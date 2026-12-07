"""Ephemeral normalized state attached to an existing authenticated runtime session.

No raw history or cross-session database state. Restarts/context changes require
confirmation instead of treating lost limits as unlimited. CAS rejects late turns.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path

from app.schemas.study_intent import StudyIntentState

_DEFAULT_STATE_PATH = Path(tempfile.gettempdir()) / "se_project_study_intent_state.json"
_LOCK = threading.Lock()


class IntentStateConflict(ValueError):
    pass


def _state_path() -> Path:
    configured = os.environ.get("STUDY_INTENT_STATE_PATH", "").strip()
    return Path(configured) if configured else _DEFAULT_STATE_PATH


def _session_id(value) -> str | None:
    sid = getattr(value, "session_id", None) or getattr(value, "app_session_id", None)
    if isinstance(sid, str):
        cleaned = sid.strip()
        if cleaned:
            return cleaned
    return None


def _store_key(session_id: str, context_key: str) -> str:
    return f"{session_id}:{context_key}"


def _read_store_unlocked(path: Path) -> dict:
    try:
        if not path.exists():
            return {}
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _load_persisted(session_id: str, context_key: str) -> dict | None:
    path = _state_path()
    key = _store_key(session_id, context_key)
    with _LOCK:
        data = _read_store_unlocked(path)
        entry = data.get(key)
    if not isinstance(entry, dict):
        return None
    entry_context = entry.get("context_key")
    if entry_context is None:
        entry_context = entry.get("context")
    version = entry.get("version")
    if entry_context != context_key or not isinstance(version, int) or isinstance(version, bool) or version < 0:
        return None
    try:
        state = StudyIntentState.model_validate(entry.get("state") or {})
    except Exception:
        return None
    return {"context": context_key, "version": version, "state": state}


def _save_persisted(session_id: str, context_key: str, version: int, state: StudyIntentState) -> None:
    path = _state_path()
    key = _store_key(session_id, context_key)
    payload = {
        "context_key": context_key,
        "version": version,
        "state": state.model_copy(deep=True).model_dump(mode="json"),
    }
    tmp_path: Path | None = None
    try:
        with _LOCK:
            path.parent.mkdir(parents=True, exist_ok=True)
            data = _read_store_unlocked(path)
            data[key] = payload
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=path.parent,
                prefix=".study_intent_",
                suffix=".tmp",
                delete=False,
            ) as handle:
                tmp_path = Path(handle.name)
                json.dump(data, handle, ensure_ascii=False, sort_keys=True)
                handle.flush()
            os.replace(tmp_path, path)
            tmp_path = None
    except Exception:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except Exception:
                pass


def begin(value, context_key: str, *, expected_version=None, reset=False, has_history=False):
    record = getattr(value, "study_intent", None)
    if record is None:
        sid = _session_id(value)
        if sid:
            persisted = _load_persisted(sid, context_key)
            if persisted is not None:
                record = persisted
                value.study_intent = {
                    "context": context_key,
                    "version": persisted["version"],
                    "state": persisted["state"].model_copy(deep=True),
                }
    version = record["version"] if record else 0
    if expected_version is not None and expected_version != version:
        raise IntentStateConflict("intent_version_changed")
    if reset:
        state = StudyIntentState()
    elif record and record["context"] == context_key:
        state = record["state"].model_copy(deep=True)
    elif record or has_history or expected_version:
        state = StudyIntentState(questions=["context: trạng thái cũ không còn hợp lệ; hãy bắt đầu lại hội thoại và xác nhận giới hạn."])
    else:
        state = StudyIntentState()
    return version, state


def commit(value, context_key: str, version: int, state: StudyIntentState):
    current = getattr(value, "study_intent", None)
    sid = _session_id(value)
    if current is None and sid:
        current = _load_persisted(sid, context_key)
    if (current["version"] if current else 0) != version:
        raise IntentStateConflict("intent_version_changed")
    new_version = version + 1
    state_copy = state.model_copy(deep=True)
    value.study_intent = {
        "context": context_key,
        "version": new_version,
        "state": state_copy,
    }
    if sid:
        _save_persisted(sid, context_key, new_version, state_copy)
    return new_version


def read_shared(value, context_key: str) -> dict | None:
    record = getattr(value, "study_intent", None)
    if isinstance(record, dict) and record.get("context") == context_key:
        state = record.get("state")
        version = record.get("version")
        if isinstance(state, StudyIntentState) and isinstance(version, int):
            return {"version": version, "state": state.model_copy(deep=True)}
    sid = _session_id(value)
    if not sid:
        return None
    persisted = _load_persisted(sid, context_key)
    if persisted is None:
        return None
    return {
        "version": persisted["version"],
        "state": persisted["state"].model_copy(deep=True),
    }
