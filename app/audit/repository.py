"""Repository for privileged admin action audit logs."""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import text


def _safe_uuid(val: Any) -> uuid.UUID | None:
    if val is None:
        return None
    if isinstance(val, uuid.UUID):
        return val
    try:
        return uuid.UUID(str(val))
    except Exception:
        return None


def insert_audit_log(
    conn,
    actor_id: str | uuid.UUID | None,
    actor_email: str | None,
    action: str,
    target_type: str,
    target_id: str,
    result: str = "ok",
    summary: str = "",
    details: dict[str, Any] | None = None,
    ip_address: str | None = None,
) -> dict[str, Any]:
    """Insert an append-only privileged audit log entry."""
    details_json = json.dumps(details or {})
    row = (
        conn.execute(
            text("""
                INSERT INTO admin_audit_logs (
                    actor_id, actor_email, action, target_type, target_id,
                    result, summary, details, ip_address, created_at
                ) VALUES (
                    :actor_id, :actor_email, :action, :target_type, :target_id,
                    :result, :summary, CAST(:details AS jsonb), :ip_address, now()
                )
                RETURNING id, actor_id, actor_email, action, target_type, target_id,
                          result, summary, details, ip_address, created_at
            """),
            {
                "actor_id": _safe_uuid(actor_id),
                "actor_email": actor_email,
                "action": action,
                "target_type": target_type,
                "target_id": str(target_id),
                "result": result,
                "summary": summary,
                "details": details_json,
                "ip_address": ip_address,
            },
        )
        .mappings()
        .one()
    )
    result_dict = dict(row)
    if hasattr(result_dict.get("created_at"), "isoformat"):
        result_dict["created_at"] = result_dict["created_at"].isoformat()
    if result_dict.get("actor_id"):
        result_dict["actor_id"] = str(result_dict["actor_id"])
    return result_dict


# Administrator sign-in and account-security events kept in auth_audit_events.
# update_user is left out because it is already written to admin_audit_logs.
_ADMIN_SECURITY_EVENTS = {
    "login": "Administrator signed in",
    "logout": "Administrator signed out",
    "login_2fa_challenge": "Password accepted; two-factor code requested",
    "login_2fa_totp": "Two-factor sign-in completed with an authenticator code",
    "login_2fa_backup": "Two-factor sign-in completed with a backup code",
    "admin_login_alert": "Sign-in from a new IP address or device",
    "totp_setup_started": "Two-factor setup started",
    "totp_enabled": "Two-factor authentication enabled",
    "totp_disabled": "Two-factor authentication disabled",
    "totp_backup_codes_regenerated": "Two-factor backup codes regenerated",
    "revoke_session": "Administrator session revoked",
    "revoke_other_sessions": "Other administrator sessions revoked",
    "change_password": "Administrator password changed",
    "password_reset_requested": "Password reset code requested",
    "password_reset_completed": "Administrator password reset with an emailed code",
    "password_reset_server": "Administrator password reset from the server",
}
# These have no known account. Only the administrator sign-in and password reset forms write them.
_ADMIN_LOGIN_FAILURES = {
    "login_failed": "Administrator sign-in failed",
    "login_2fa_failed": "Administrator two-factor sign-in failed",
    "password_reset_failed": "Administrator password reset failed",
}


def _sql_list(values) -> str:
    return ", ".join(f"'{value}'" for value in values)


_SUMMARY_CASES = " ".join(
    f"WHEN '{action}' THEN '{summary}'"
    for action, summary in (_ADMIN_SECURITY_EVENTS | _ADMIN_LOGIN_FAILURES).items()
)

# Every read uses this one relation so rows, totals and metrics always agree.
# Only constants from this module are interpolated; user input is always bound.
# IP address and user agent of auth events are deliberately not selected.
_AUDIT_EVENTS = f"""(
    SELECT 'admin' AS source, id AS event_id, CAST(id AS text) AS display_id,
           actor_id, actor_email, action, target_type, target_id,
           result, summary, details, ip_address, created_at
    FROM admin_audit_logs
    UNION ALL
    SELECT 'auth', e.id, 'auth-' || e.id,
           e.actor_id, actor.email, 'auth.' || e.action, 'account',
           COALESCE(CAST(e.target_id AS text), 'unknown'),
           CASE WHEN e.action = 'admin_login_alert' AND e.result = 'ok'
                THEN 'warn' ELSE e.result END,
           CASE e.action {_SUMMARY_CASES} END,
           jsonb_strip_nulls(jsonb_build_object('failure_reason', e.failure_reason)),
           CAST(NULL AS text), e.created_at
    FROM auth_audit_events e
    LEFT JOIN accounts actor ON actor.id = e.actor_id
    LEFT JOIN accounts target ON target.id = e.target_id
    WHERE e.action IN ({_sql_list(_ADMIN_LOGIN_FAILURES)})
       OR (e.action IN ({_sql_list(_ADMIN_SECURITY_EVENTS)})
           AND (actor.role = 'admin' OR target.role = 'admin'))
) AS audit_events"""


def _escape_like(value: str) -> str:
    return value.replace("!", "!!").replace("%", "!%").replace("_", "!_")


def query_audit_logs(
    conn,
    action_group: str | None = None,
    target_type: str | None = None,
    actor_id: str | None = None,
    query: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    """Query admin actions and administrator security events as one paginated list."""
    where_clauses = ["1=1"]
    params: dict[str, Any] = {}

    if action_group and action_group != "all":
        # Announcement actions are stored as "admin:announcement:<verb>".
        where_clauses.append(
            "(action = :action_group OR action LIKE :action_prefix ESCAPE '!'"
            " OR action LIKE :legacy_prefix ESCAPE '!')"
        )
        params["action_group"] = action_group
        params["action_prefix"] = f"{_escape_like(action_group)}.%"
        params["legacy_prefix"] = f"admin:{_escape_like(action_group)}:%"

    if target_type and target_type != "all":
        where_clauses.append("target_type = :target_type")
        params["target_type"] = target_type

    if actor_id:
        safe_act = _safe_uuid(actor_id)
        if safe_act:
            where_clauses.append("actor_id = :actor_id")
            params["actor_id"] = safe_act

    if query and query.strip():
        where_clauses.append(
            "(summary ILIKE :q ESCAPE '!' OR target_id ILIKE :q ESCAPE '!'"
            " OR actor_email ILIKE :q ESCAPE '!' OR action ILIKE :q ESCAPE '!'"
            " OR display_id = :event_ref)"
        )
        params["q"] = f"%{_escape_like(query.strip())}%"
        params["event_ref"] = query.strip().lstrip("#").lower()

    where_sql = " AND ".join(where_clauses)

    total = conn.execute(
        text(f"SELECT count(*) FROM {_AUDIT_EVENTS} WHERE {where_sql}"), params
    ).scalar_one()

    data_sql = f"""
        SELECT source, event_id, display_id, actor_id, actor_email, action, target_type,
               target_id, result, summary, details, ip_address, created_at
        FROM {_AUDIT_EVENTS}
        WHERE {where_sql}
        ORDER BY created_at DESC, source, event_id DESC
        LIMIT :limit OFFSET :offset
    """
    rows = (
        conn.execute(text(data_sql), {**params, "limit": limit, "offset": offset})
        .mappings()
        .all()
    )

    items = []
    for r in rows:
        d = dict(r)
        source, event_id, display_id = d.pop("source"), d.pop("event_id"), d.pop("display_id")
        # Admin rows keep their numeric id; auth rows get a prefix so ids never collide.
        d = {"id": event_id if source == "admin" else display_id, **d}
        if hasattr(d.get("created_at"), "isoformat"):
            d["created_at"] = d["created_at"].isoformat()
        if d.get("actor_id"):
            d["actor_id"] = str(d["actor_id"])
        items.append(d)

    return items, total


def get_audit_summary_metrics(conn) -> dict[str, Any]:
    """Compute high-level summary KPIs over the same events as the list."""
    row = (
        conn.execute(
            text(f"""
                SELECT count(*) AS total_events,
                       count(*) FILTER (WHERE created_at >= now() - interval '24 hours')
                           AS events_last_24h,
                       count(*) FILTER (WHERE result != 'ok') AS failed_or_warn_count
                FROM {_AUDIT_EVENTS}
            """)
        )
        .mappings()
        .one()
    )
    return dict(row)
