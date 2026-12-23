"""Administrator on/off switches for optional modules.

The newest `system.module_switch` entry per module in the append-only admin audit log is the
state. That keeps every change audited in the same transaction, survives restarts and needs
no schema change, so an automatic rollback to the previous release stays possible.
The app runs as one process, so the loaded state is cached in memory.
"""

import logging
import threading
import time
from typing import Any

from fastapi import HTTPException
from sqlalchemy import text

from app.audit.service import log_admin_action
from app.config import get_settings

logger = logging.getLogger(__name__)

MODULES = ("lookup", "recommendation", "vnu_portal")
ACTION = "system.module_switch"
RETRY_SECONDS = 30.0

_lock = threading.Lock()
_state: dict[str, dict[str, Any]] | None = None
_retry_at = 0.0


def _engine():
    from app.integrations.daotao import store

    return store.engine()


def _default() -> dict[str, dict[str, Any]]:
    return {module: {"enabled": True, "reason": None, "changed_at": None} for module in MODULES}


def _read(conn) -> dict[str, dict[str, Any]]:
    state = _default()
    rows = conn.execute(text("""
        SELECT DISTINCT ON (target_id) target_id, details, created_at
        FROM admin_audit_logs
        WHERE action = :action AND target_type = 'module' AND result = 'ok'
        ORDER BY target_id, id DESC
    """), {"action": ACTION}).mappings().all()
    for row in rows:
        if row["target_id"] in state:
            state[row["target_id"]] = {
                "enabled": row["details"].get("enabled") is not False,
                "reason": row["details"].get("reason"),
                "changed_at": row["created_at"].isoformat(),
            }
    return state


def _current() -> dict[str, dict[str, Any]]:
    """Loaded state. A module stays on when its switch cannot be read."""
    global _state, _retry_at
    if _state is not None:
        return _state
    if get_settings().storage_backend != "postgres" or time.monotonic() < _retry_at:
        return _default()
    with _lock:
        if _state is None and time.monotonic() >= _retry_at:
            try:
                with _engine().connect() as conn:
                    _state = _read(conn)
            except Exception as exc:
                _retry_at = time.monotonic() + RETRY_SECONDS
                logger.warning("Module switches could not be read: %s", type(exc).__name__)
        return _state if _state is not None else _default()


def reset() -> None:
    """Forget the cached state; the next check reads the database again."""
    global _state, _retry_at
    with _lock:
        _state, _retry_at = None, 0.0


def is_enabled(module: str) -> bool:
    return _current()[module]["enabled"]


def require_module(module: str):
    """Route dependency: answer 503 `<module>_disabled` while an administrator has it off."""
    if module not in MODULES:
        raise ValueError(module)

    def check() -> None:
        if not is_enabled(module):
            raise HTTPException(503, f"{module}_disabled")

    return check


def set_enabled(module: str, enabled: bool, *, reason: str, actor_id: str | None) -> None:
    """Audit and apply one change; nothing changes unless the audit entry is stored."""
    global _state
    if module not in MODULES:
        raise ValueError(module)
    with _lock:
        with _engine().begin() as conn:
            log_admin_action(
                conn, actor_id=actor_id, action=ACTION, target_type="module", target_id=module,
                summary=f"Module {module} {'enabled' if enabled else 'disabled'}",
                details={"enabled": enabled, "reason": reason},
            )
            state = _read(conn)
        _state = state  # Only after the transaction has committed.
    logger.warning("Module %s %s by an administrator", module, "enabled" if enabled else "disabled")


def overview() -> list[dict[str, Any]]:
    """Switch and automatic-protection state for the admin page. Holds no account data."""
    from app.integrations.daotao.runtime import breaker_status
    from app.services.hus_service import runtime_status

    state = _current()
    loaded, _ = runtime_status()
    breaker = breaker_status()
    health = {
        "lookup": "failed" if loaded is False else "ok" if loaded else "not_loaded",
        "recommendation": "ok",
        "vnu_portal": {"closed": "ok", "open": "paused", "half_open": "retrying"}[breaker["state"]],
    }
    return [
        {"id": module, **state[module], "health": health[module],
         "retry_after_seconds": breaker["retry_after_seconds"] if module == "vnu_portal" else 0}
        for module in MODULES
    ]
