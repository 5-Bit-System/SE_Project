"""Persistent multi-session chat history repository partitioned by account and major.

Storage format (schema_version=2): data/hus_chat_history/{account_id}.json
Configurable via HUS_CHAT_HISTORY_DIR environment variable.

Existing flat legacy message lists under ``majors[major]`` are auto-migrated into
a ``legacy-default`` session per major so saved chats are preserved.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app.schemas.hus import HUSConversationTurnContext

ACCOUNT_ID_PATTERN = re.compile(r"^[a-zA-Z0-9_\-]+$")
SESSION_ID_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
VALID_MAJORS: frozenset[str] = frozenset(
    {"mathematics", "mathematics_informatics", "computer_science", "data_science"}
)
DEFAULT_SESSION_TITLE = "Đoạn chat mới"
LEGACY_SESSION_ID = "legacy-default"
MAX_TITLE_LENGTH = 60
MAX_PREVIEW_LENGTH = 120
MAX_MESSAGES_PER_SESSION = 200
MAX_SESSIONS_PER_MAJOR = 200

_LOCK = threading.Lock()


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _get_storage_dir() -> Path:
    env_dir = os.environ.get("HUS_CHAT_HISTORY_DIR")
    if env_dir:
        path = Path(env_dir)
    else:
        path = Path("data/hus_chat_history")
    path.mkdir(parents=True, exist_ok=True)
    return path


def _validate_account_id(account_id: str) -> str:
    if not isinstance(account_id, str) or not ACCOUNT_ID_PATTERN.fullmatch(account_id):
        raise ValueError("invalid_account_id")
    return account_id


def _validate_session_id(session_id: str) -> str:
    if not isinstance(session_id, str) or not SESSION_ID_PATTERN.fullmatch(session_id):
        raise ValueError("invalid_session_id")
    return session_id


def _validate_major(major: str, *, strict: bool = True) -> str:
    if not isinstance(major, str) or not major.strip():
        raise ValueError("invalid_major")
    clean = major.strip()
    if strict and clean not in VALID_MAJORS:
        raise ValueError("invalid_major")
    return clean


def _get_account_file(account_id: str) -> Path:
    validated_id = _validate_account_id(account_id)
    return _get_storage_dir() / f"{validated_id}.json"


def _truncate_text(text: str, max_len: int) -> str:
    collapsed = " ".join(str(text or "").split())
    if not collapsed:
        return ""
    if len(collapsed) <= max_len:
        return collapsed
    budget = max(1, max_len - 3)
    cut = collapsed[:budget]
    if " " in cut and cut.rfind(" ") >= budget // 2:
        cut = cut[: cut.rfind(" ")]
    cleaned = cut.rstrip(" ,;:-")
    if not cleaned:
        cleaned = collapsed[:budget]
    return f"{cleaned}..."


def _make_title(text: str | None) -> str:
    truncated = _truncate_text(text or "", MAX_TITLE_LENGTH)
    return truncated or DEFAULT_SESSION_TITLE


def _session_preview(messages: list[dict[str, Any]]) -> str:
    for msg in reversed(messages):
        if isinstance(msg, dict):
            raw = msg.get("text") if msg.get("text") is not None else msg.get("reply", "")
            preview = _truncate_text(str(raw), MAX_PREVIEW_LENGTH)
            if preview:
                return preview
    return ""


def _normalize_message(raw: dict[str, Any], *, default_ts: str | None = None) -> dict[str, Any]:
    role = raw.get("role")
    if role not in {"user", "assistant"}:
        role = "user"
    raw_text = raw.get("text") if raw.get("text") is not None else raw.get("reply", "")
    text = str(raw_text)
    raw_citations = raw.get("citations")
    citations = list(raw_citations) if isinstance(raw_citations, list) else []
    gen_mode = raw.get("generation_mode")
    generation_mode = gen_mode if isinstance(gen_mode, str) else None
    raw_ts = raw.get("timestamp")
    timestamp = (
        raw_ts.strip()
        if isinstance(raw_ts, str) and raw_ts.strip()
        else (default_ts or _utc_now())
    )
    result = {
        "role": role,
        "text": text,
        "citations": citations,
        "generation_mode": generation_mode,
        "timestamp": timestamp,
    }
    context = raw.get("context")
    if role == "assistant" and context is not None:
        try:
            result["context"] = HUSConversationTurnContext.model_validate(context).model_dump()
        except ValidationError:
            pass  # Old or malformed context must not prevent reading the message.
    return result


def _to_legacy_message(msg: dict[str, Any]) -> dict[str, Any]:
    return {
        "role": msg.get("role", "user"),
        "reply": str(msg.get("text") if msg.get("text") is not None else msg.get("reply", "")),
        "citations": list(msg.get("citations") or []),
        "generation_mode": msg.get("generation_mode"),
        "timestamp": msg.get("timestamp"),
    }


def _empty_account_data(account_id: str) -> dict[str, Any]:
    return {
        "schema_version": 2,
        "account_id": account_id,
        "updated_at": None,
        "sessions": {},
    }


def _write_account_data(account_id: str, data: dict[str, Any]) -> None:
    storage_dir = _get_storage_dir()
    target_file = _get_account_file(account_id)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=storage_dir,
            delete=False,
            suffix=".tmp",
            mode="w",
            encoding="utf-8",
        ) as tmp_file:
            tmp_path = Path(tmp_file.name)
            json.dump(data, tmp_file, ensure_ascii=False, indent=2)
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
        os.replace(tmp_path, target_file)
    except Exception:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def _read_and_migrate_account_data(account_id: str) -> dict[str, Any]:
    """Read account storage and auto-migrate legacy flat ``majors`` lists to sessions.

    Must be called while holding ``_LOCK``.
    """
    target_file = _get_account_file(account_id)
    if not target_file.exists():
        return _empty_account_data(account_id)
    try:
        content = target_file.read_text(encoding="utf-8")
        if not content.strip():
            return _empty_account_data(account_id)
        parsed = json.loads(content)
        if not isinstance(parsed, dict):
            return _empty_account_data(account_id)
    except (json.JSONDecodeError, OSError, UnicodeDecodeError):
        return _empty_account_data(account_id)

    sessions_root: dict[str, dict[str, dict[str, Any]]] = {}
    raw_sessions = parsed.get("sessions")
    if isinstance(raw_sessions, dict):
        for major_key, sess_map in raw_sessions.items():
            if not isinstance(major_key, str) or not major_key.strip() or not isinstance(sess_map, dict):
                continue
            clean_major = major_key.strip()
            clean_map: dict[str, dict[str, Any]] = {}
            for sid, sobj in sess_map.items():
                if (
                    not isinstance(sid, str)
                    or not SESSION_ID_PATTERN.fullmatch(sid)
                    or not isinstance(sobj, dict)
                ):
                    continue
                raw_msgs = sobj.get("messages")
                norm_msgs = (
                    [_normalize_message(m) for m in raw_msgs if isinstance(m, dict)]
                    if isinstance(raw_msgs, list)
                    else []
                )
                now = _utc_now()
                created_at = (
                    sobj.get("created_at")
                    if isinstance(sobj.get("created_at"), str) and sobj.get("created_at")
                    else (norm_msgs[0]["timestamp"] if norm_msgs else now)
                )
                updated_at = (
                    sobj.get("updated_at")
                    if isinstance(sobj.get("updated_at"), str) and sobj.get("updated_at")
                    else (norm_msgs[-1]["timestamp"] if norm_msgs else created_at)
                )
                title = (
                    _make_title(sobj.get("title"))
                    if isinstance(sobj.get("title"), str) and sobj.get("title").strip()
                    else DEFAULT_SESSION_TITLE
                )
                clean_map[sid] = {
                    "session_id": sid,
                    "major": clean_major,
                    "title": title,
                    "created_at": created_at,
                    "updated_at": updated_at,
                    "messages": norm_msgs,
                }
            sessions_root[clean_major] = clean_map

    migrated = False
    raw_majors = parsed.get("majors")
    if "majors" in parsed:
        if isinstance(raw_majors, dict):
            now = _utc_now()
            for major_key, legacy_msgs in raw_majors.items():
                if not isinstance(major_key, str) or not major_key.strip():
                    continue
                if not isinstance(legacy_msgs, list) or not legacy_msgs:
                    continue
                clean_major = major_key.strip()
                norm_msgs = [
                    _normalize_message(m, default_ts=now)
                    for m in legacy_msgs
                    if isinstance(m, dict)
                ]
                if not norm_msgs:
                    continue
                major_sessions = sessions_root.setdefault(clean_major, {})
                if LEGACY_SESSION_ID not in major_sessions:
                    first_user = next(
                        (m["text"] for m in norm_msgs if m["role"] == "user" and m["text"].strip()),
                        "",
                    )
                    major_sessions[LEGACY_SESSION_ID] = {
                        "session_id": LEGACY_SESSION_ID,
                        "major": clean_major,
                        "title": _make_title(first_user),
                        "created_at": norm_msgs[0]["timestamp"],
                        "updated_at": norm_msgs[-1]["timestamp"],
                        "messages": norm_msgs,
                    }
                    migrated = True
        elif raw_majors is not None:
            # Ignore malformed majors field without overwriting corrupt files.
            pass

    normalized = {
        "schema_version": 2,
        "account_id": account_id,
        "updated_at": parsed.get("updated_at"),
        "sessions": sessions_root,
    }
    if migrated:
        normalized["updated_at"] = parsed.get("updated_at") or _utc_now()
        _write_account_data(account_id, normalized)
    return normalized


def _session_summary(session: dict[str, Any]) -> dict[str, Any]:
    msgs = session.get("messages") if isinstance(session.get("messages"), list) else []
    created_at = session.get("created_at") or _utc_now()
    updated_at = session.get("updated_at") or created_at
    return {
        "session_id": session["session_id"],
        "major": session["major"],
        "title": session.get("title") or DEFAULT_SESSION_TITLE,
        "message_count": len(msgs),
        "created_at": created_at,
        "updated_at": updated_at,
        "preview": _session_preview(msgs),
    }


def _session_detail(account_id: str, session: dict[str, Any]) -> dict[str, Any]:
    msgs = session.get("messages") if isinstance(session.get("messages"), list) else []
    created_at = session.get("created_at") or _utc_now()
    updated_at = session.get("updated_at") or created_at
    return {
        "account_id": account_id,
        "session_id": session["session_id"],
        "major": session["major"],
        "title": session.get("title") or DEFAULT_SESSION_TITLE,
        "created_at": created_at,
        "updated_at": updated_at,
        "messages": [dict(m) for m in msgs if isinstance(m, dict)],
    }


def _prune_sessions(major_sessions: dict[str, dict[str, Any]]) -> None:
    if len(major_sessions) <= MAX_SESSIONS_PER_MAJOR:
        return
    ordered = sorted(
        major_sessions.items(),
        key=lambda item: (
            str(item[1].get("updated_at") or ""),
            str(item[1].get("created_at") or ""),
            item[0],
        ),
        reverse=True,
    )
    keep_ids = {sid for sid, _ in ordered[:MAX_SESSIONS_PER_MAJOR]}
    for sid in list(major_sessions):
        if sid not in keep_ids:
            del major_sessions[sid]


# --- Multi-session API ---


def list_sessions(account_id: str, major: str) -> list[dict[str, Any]]:
    """List session summaries for (account_id, major), ordered by updated_at desc."""
    _validate_account_id(account_id)
    clean_major = _validate_major(major, strict=True)
    with _LOCK:
        data = _read_and_migrate_account_data(account_id)
        major_sessions = data["sessions"].get(clean_major, {})
        summaries = [_session_summary(s) for s in major_sessions.values()]
        summaries.sort(
            key=lambda s: (s["updated_at"], s["created_at"], s["session_id"]),
            reverse=True,
        )
        return summaries


def get_session(account_id: str, session_id: str, major: str) -> dict[str, Any] | None:
    """Return full session detail (including messages), or None if not found."""
    _validate_account_id(account_id)
    clean_sid = _validate_session_id(session_id)
    clean_major = _validate_major(major, strict=True)
    with _LOCK:
        data = _read_and_migrate_account_data(account_id)
        session = data["sessions"].get(clean_major, {}).get(clean_sid)
        if session is None:
            return None
        return _session_detail(account_id, session)


def create_session(
    account_id: str,
    major: str,
    *,
    title: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Create a new chat session (or return existing one if session_id already exists)."""
    _validate_account_id(account_id)
    clean_major = _validate_major(major, strict=True)
    clean_sid = _validate_session_id(session_id) if session_id is not None else str(uuid.uuid4())
    explicit_title = _truncate_text(title, MAX_TITLE_LENGTH) if isinstance(title, str) and title.strip() else None

    with _LOCK:
        data = _read_and_migrate_account_data(account_id)
        major_sessions = data["sessions"].setdefault(clean_major, {})
        now = _utc_now()
        existing = major_sessions.get(clean_sid)
        if existing is not None:
            if explicit_title:
                existing["title"] = explicit_title
                existing["updated_at"] = now
                data["updated_at"] = now
                _write_account_data(account_id, data)
            return _session_summary(existing)

        session = {
            "session_id": clean_sid,
            "major": clean_major,
            "title": explicit_title or DEFAULT_SESSION_TITLE,
            "created_at": now,
            "updated_at": now,
            "messages": [],
        }
        major_sessions[clean_sid] = session
        _prune_sessions(major_sessions)
        data["account_id"] = account_id
        data["updated_at"] = now
        _write_account_data(account_id, data)
        return _session_summary(session)


def append_session_message(
    account_id: str,
    session_id: str,
    major: str,
    message: dict[str, Any],
    *,
    max_messages_per_session: int = MAX_MESSAGES_PER_SESSION,
) -> dict[str, Any]:
    """Append a message to a session (auto-creating it if missing) and auto-title on first user message."""
    _validate_account_id(account_id)
    clean_sid = _validate_session_id(session_id)
    clean_major = _validate_major(major, strict=True)

    now = _utc_now()
    has_explicit_ts = isinstance(message.get("timestamp"), str) and bool(message["timestamp"].strip())
    msg = _normalize_message(message, default_ts=now)
    if "context" in msg and msg["context"]["major"] != clean_major:
        msg.pop("context")

    with _LOCK:
        data = _read_and_migrate_account_data(account_id)
        major_sessions = data["sessions"].setdefault(clean_major, {})
        session = major_sessions.get(clean_sid)
        if session is None:
            session = {
                "session_id": clean_sid,
                "major": clean_major,
                "title": DEFAULT_SESSION_TITLE,
                "created_at": msg["timestamp"],
                "updated_at": msg["timestamp"],
                "messages": [],
            }
            major_sessions[clean_sid] = session

        session["messages"].append(msg)
        if (
            msg["role"] == "user"
            and msg["text"].strip()
            and (not session.get("title") or session.get("title") == DEFAULT_SESSION_TITLE)
        ):
            session["title"] = _make_title(msg["text"])

        if max_messages_per_session > 0 and len(session["messages"]) > max_messages_per_session:
            session["messages"] = session["messages"][-max_messages_per_session:]

        session["updated_at"] = msg["timestamp"] if has_explicit_ts else now
        _prune_sessions(major_sessions)
        data["account_id"] = account_id
        data["updated_at"] = now
        _write_account_data(account_id, data)
        return {
            "status": "saved",
            "session_id": clean_sid,
            "title": session["title"],
            "count": len(session["messages"]),
        }


def delete_session(account_id: str, session_id: str, major: str) -> bool:
    """Delete a specific session for (account_id, major). Returns True if deleted, False if not found."""
    _validate_account_id(account_id)
    clean_sid = _validate_session_id(session_id)
    clean_major = _validate_major(major, strict=True)
    with _LOCK:
        data = _read_and_migrate_account_data(account_id)
        major_sessions = data["sessions"].get(clean_major)
        if not isinstance(major_sessions, dict) or clean_sid not in major_sessions:
            return False
        del major_sessions[clean_sid]
        data["updated_at"] = _utc_now()
        _write_account_data(account_id, data)
        return True


def clear_sessions(account_id: str, major: str) -> bool:
    """Clear all sessions for (account_id, major)."""
    _validate_account_id(account_id)
    clean_major = _validate_major(major, strict=True)
    with _LOCK:
        data = _read_and_migrate_account_data(account_id)
        if clean_major in data["sessions"] and data["sessions"][clean_major]:
            data["sessions"][clean_major] = {}
            data["updated_at"] = _utc_now()
            _write_account_data(account_id, data)
        return True


# --- Legacy flat history API (preserved for backwards compatibility) ---


def get_history(account_id: str, major: str | None = None) -> list[dict[str, Any]]:
    """Retrieve chat history messages for an account, filtered by major if specified."""
    _validate_account_id(account_id)
    with _LOCK:
        data = _read_and_migrate_account_data(account_id)
        sessions_root = data.get("sessions") if isinstance(data.get("sessions"), dict) else {}
        if major is not None:
            clean_major = major.strip()
            major_sessions = sessions_root.get(clean_major, {})
            if not isinstance(major_sessions, dict) or not major_sessions:
                return []
            if len(major_sessions) == 1:
                only_session = next(iter(major_sessions.values()))
                return [_to_legacy_message(m) for m in only_session.get("messages", []) if isinstance(m, dict)]
            combined: list[dict[str, Any]] = []
            for session in major_sessions.values():
                if isinstance(session, dict) and isinstance(session.get("messages"), list):
                    combined.extend(_to_legacy_message(m) for m in session["messages"] if isinstance(m, dict))
            combined.sort(key=lambda m: str(m.get("timestamp") or ""))
            return combined

        all_msgs: list[dict[str, Any]] = []
        for major_sessions in sessions_root.values():
            if not isinstance(major_sessions, dict):
                continue
            for session in major_sessions.values():
                if isinstance(session, dict) and isinstance(session.get("messages"), list):
                    all_msgs.extend(_to_legacy_message(m) for m in session["messages"] if isinstance(m, dict))
        all_msgs.sort(key=lambda m: str(m.get("timestamp") or ""))
        return all_msgs


def append_message(
    account_id: str,
    major: str,
    message: dict[str, Any],
    max_messages_per_major: int = 100,
) -> list[dict[str, Any]]:
    """Append a chat message to the legacy-default session for a given account and major.

    Bounds history to max_messages_per_major to prevent unbounded file growth.
    Writes atomically to disk.
    """
    _validate_account_id(account_id)
    clean_major = _validate_major(major, strict=False)
    now = _utc_now()
    msg = _normalize_message(message, default_ts=now)

    with _LOCK:
        data = _read_and_migrate_account_data(account_id)
        major_sessions = data["sessions"].setdefault(clean_major, {})
        session = major_sessions.get(LEGACY_SESSION_ID)
        if session is None:
            session = {
                "session_id": LEGACY_SESSION_ID,
                "major": clean_major,
                "title": DEFAULT_SESSION_TITLE,
                "created_at": msg["timestamp"],
                "updated_at": msg["timestamp"],
                "messages": [],
            }
            major_sessions[LEGACY_SESSION_ID] = session

        session["messages"].append(msg)
        if (
            msg["role"] == "user"
            and msg["text"].strip()
            and (not session.get("title") or session.get("title") == DEFAULT_SESSION_TITLE)
        ):
            session["title"] = _make_title(msg["text"])

        if max_messages_per_major > 0 and len(session["messages"]) > max_messages_per_major:
            session["messages"] = session["messages"][-max_messages_per_major:]

        session["updated_at"] = now
        data["account_id"] = account_id
        data["updated_at"] = now
        _write_account_data(account_id, data)
        return [_to_legacy_message(m) for m in session["messages"]]


def clear_history(account_id: str, major: str | None = None) -> bool:
    """Clear chat history for a specific major or the entire account."""
    target_file = _get_account_file(account_id)
    with _LOCK:
        if major is None:
            if target_file.exists():
                try:
                    target_file.unlink()
                except OSError:
                    return False
            return True

        clean_major = major.strip()
        data = _read_and_migrate_account_data(account_id)
        if clean_major in data["sessions"]:
            data["sessions"][clean_major] = {}
            data["updated_at"] = _utc_now()
            _write_account_data(account_id, data)
        return True
