"""Server-side Cloudflare Turnstile verification (disabled automatically offline/local)."""

from __future__ import annotations

import httpx
from fastapi import HTTPException

from app.auth.settings import settings


async def verify_turnstile(token: str | None, *, remote_ip: str | None = None) -> None:
    """Verify a Cloudflare Turnstile token when Turnstile is enabled via environment config."""
    config = settings()
    if not config.turnstile_enabled:
        return

    cleaned = token.strip() if isinstance(token, str) else ""
    if not cleaned or len(cleaned) > 2048:
        raise HTTPException(400, "turnstile_required")

    payload = {
        "secret": config.turnstile_secret_key,
        "response": cleaned,
    }
    if remote_ip and remote_ip != "unknown":
        payload["remoteip"] = remote_ip

    try:
        async with httpx.AsyncClient(timeout=5.0, follow_redirects=False) as client:
            response = await client.post(config.turnstile_verify_url, data=payload)
        if response.status_code != 200:
            raise HTTPException(503, "turnstile_unavailable")
        result = response.json()
    except HTTPException:
        raise
    except (httpx.HTTPError, ValueError):
        raise HTTPException(503, "turnstile_unavailable") from None

    if not isinstance(result, dict) or result.get("success") is not True:
        raise HTTPException(403, "turnstile_failed")
