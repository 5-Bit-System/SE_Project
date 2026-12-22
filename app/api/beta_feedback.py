"""Signed-in student submission and private admin triage."""

import asyncio
import base64
import binascii
import io
import json
import os
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Path, Query, Request, Response
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import text

from app.audit.service import log_admin_action
from app.auth import repository
from app.auth.dependencies import call, require_account

router = APIRouter(tags=["beta-feedback"])
MAX_IMAGE = 5 * 1024 * 1024
MAX_ENCODED = ((MAX_IMAGE + 2) // 3) * 4
MAX_BODY = MAX_ENCODED * 3 + 30_000
MAX_PIXELS = 12_000_000
PAGES = {"dashboard", "profile", "gpa", "rules", "recommend", "lookup", "other"}
STATUSES = {"new", "working", "done"}
ReportId = Annotated[int, Path(ge=1, le=2**63 - 1)]
upload_slots = asyncio.Semaphore(2)


def enabled():
    return os.environ.get("BETA_FEEDBACK_ENABLED", "true").lower() not in {"false", "0", "off"}


async def role(request, name):
    account = await require_account(request)
    if account["role"] != name:
        raise HTTPException(403, "forbidden")
    return account


async def json_payload(request, limit):
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "feedback_json_required")
    raw = bytearray()
    try:
        async with asyncio.timeout(25):
            async for chunk in request.stream():
                if len(raw) + len(chunk) > limit:
                    raise HTTPException(413, "feedback_too_large")
                raw.extend(chunk)
    except TimeoutError:
        raise HTTPException(408, "feedback_timeout") from None
    try:
        body = await asyncio.to_thread(json.loads, raw)
        if not isinstance(body, dict):
            raise ValueError
        return body
    except (ValueError, RecursionError):
        raise HTTPException(400, "invalid_feedback") from None


def normalize_image(encoded):
    if not isinstance(encoded, str) or len(encoded) > MAX_ENCODED:
        raise ValueError
    try:
        raw = base64.b64decode(encoded, validate=True)
        if not 0 < len(raw) <= MAX_IMAGE:
            raise ValueError
        with Image.open(io.BytesIO(raw), formats=["PNG", "JPEG", "WEBP"]) as original:
            if original.width * original.height > MAX_PIXELS or getattr(original, "is_animated", False):
                raise ValueError
            rotated = ImageOps.exif_transpose(original)
            rotated.thumbnail((2400, 2400))
            frame = rotated.convert("RGBA" if "A" in rotated.getbands() else "RGB")
            frame.info.clear()
            result = io.BytesIO()
            frame.save(result, format="WEBP", quality=88)
            if result.tell() > MAX_IMAGE:
                raise ValueError
            return result.getvalue()
    except (binascii.Error, Image.DecompressionBombError, UnidentifiedImageError, OSError, SyntaxError) as exc:
        raise ValueError from exc


def store_report(account, description, page, images):
    try:
        clean_images = [normalize_image(image) for image in images]
    except ValueError:
        raise repository.AuthFailure("feedback_invalid_image", 422) from None
    with repository.engine().begin() as conn:
        live = repository.current(conn, account["session_id"], lock=True)
        if live["role"] != "student":
            raise repository.AuthFailure("forbidden", 403)
        row = conn.execute(text("""
            INSERT INTO beta_feedback(account_id, page, description)
            VALUES (:account_id, :page, :description) RETURNING id
        """), {"account_id": account["account_id"], "page": page, "description": description}).scalar_one()
        if clean_images:
            conn.execute(text("""
                INSERT INTO beta_feedback_images(report_id, position, image)
                VALUES (:id, :position, :image)
            """), [{"id": row, "position": idx, "image": item}
                   for idx, item in enumerate(clean_images, 1)])
        return {"id": row}


def list_reports(q, page, status, offset):
    args = {"q": q, "pattern": "%" + q.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%",
            "page": page, "status": status, "offset": offset}
    with repository.engine().connect() as conn:
        rows = conn.execute(text("""
            SELECT r.id, r.page, r.status, r.created_at, left(r.description, 140) AS preview,
                   (SELECT count(*) FROM beta_feedback_images a WHERE a.report_id=r.id) AS image_count
            FROM beta_feedback r
            WHERE (:q = '' OR r.description ILIKE :pattern ESCAPE '!' OR ('#BL-' || lpad(r.id::text, greatest(3, length(r.id::text)), '0')) ILIKE :pattern ESCAPE '!'
                  OR r.id::text = :q)
              AND (:page = '' OR r.page = :page)
              AND (:status = '' OR r.status = :status)
            ORDER BY r.id DESC LIMIT 26 OFFSET :offset
        """), args).mappings().all()
        return {"reports": [dict(row) for row in rows[:25]], "has_more": len(rows) > 25}


def detail_report(report_id):
    with repository.engine().connect() as conn:
        row = conn.execute(text("""
            SELECT id, page, description, status, created_at, updated_at FROM beta_feedback WHERE id=:id
        """), {"id": report_id}).mappings().one_or_none()
        if row is None:
            raise repository.AuthFailure("feedback_not_found", 404)
        rows = conn.execute(text("""
            SELECT id, position, octet_length(image) AS size FROM beta_feedback_images
            WHERE report_id=:id ORDER BY position
        """), {"id": report_id}).mappings().all()
        return {**row, "images": [dict(item) for item in rows]}


def change_status(account, report_id, status):
    with repository.engine().begin() as conn:
        live = repository.current(conn, account["session_id"], lock=True)
        if live["role"] != "admin":
            raise repository.AuthFailure("forbidden", 403)
        previous = conn.execute(text("SELECT status FROM beta_feedback WHERE id=:id FOR UPDATE"),
                                {"id": report_id}).scalar_one_or_none()
        if previous is None:
            raise repository.AuthFailure("feedback_not_found", 404)
        row = conn.execute(text("""
            UPDATE beta_feedback SET status=:status, updated_at=now()
            WHERE id=:id RETURNING id, status, updated_at
        """), {"id": report_id, "status": status}).mappings().one()
        if previous != status:
            # Identifiers and statuses only: never the report text, images or student.
            log_admin_action(
                conn,
                actor_id=live["account_id"],
                actor_email=live.get("email"),
                action="feedback.update_status",
                target_type="beta_feedback",
                target_id=str(report_id),
                summary=f"Changed beta feedback #BL-{report_id:03} status from {previous} to {status}",
                details={"old_status": previous, "new_status": status},
            )
        return dict(row)


def stored_image(report_id, image_id):
    with repository.engine().connect() as conn:
        value = conn.execute(text("""
            SELECT image FROM beta_feedback_images WHERE report_id=:report AND id=:image
        """), {"report": report_id, "image": image_id}).scalar_one_or_none()
        if value is None:
            raise repository.AuthFailure("feedback_not_found", 404)
        return bytes(value)


@router.get("/me/beta-feedback/config")
async def feedback_config(request: Request):
    await role(request, "student")
    return {"enabled": enabled()}


@router.post("/me/beta-feedback", status_code=201)
async def submit_feedback(request: Request):
    account = await role(request, "student")
    if not enabled():
        raise HTTPException(404, "feedback_disabled")
    await call(repository.rate, "beta_feedback", account["account_id"], 8, 3600)
    if upload_slots.locked():
        raise HTTPException(429, "feedback_busy")
    async with upload_slots:
        body = await json_payload(request, MAX_BODY)
        if set(body) != {"description", "page", "images"}:
            raise HTTPException(422, "invalid_feedback")
        description, page, images = (body[k] for k in ("description", "page", "images"))
        if (not isinstance(description, str) or not 1 <= len(description.strip()) <= 3000
                or "\x00" in description or any(0xD800 <= ord(ch) <= 0xDFFF for ch in description)
                or not isinstance(page, str) or page not in PAGES
                or not isinstance(images, list) or len(images) > 3):
            raise HTTPException(422, "invalid_feedback")
        return await call(store_report, account, description.strip(), page, images)


@router.get("/admin/beta-feedback")
async def feedback_inbox(
    request: Request,
    q: Annotated[str, Query(max_length=100)] = "",
    page: Annotated[str, Query(max_length=16)] = "",
    status: Literal["", "new", "working", "done"] = "",
    offset: Annotated[int, Query(ge=0, le=100000)] = 0,
):
    await role(request, "admin")
    if page and page not in PAGES:
        raise HTTPException(422, "invalid_feedback")
    return await call(list_reports, q.strip(), page, status, offset)


@router.get("/admin/beta-feedback/{report_id}")
async def feedback_detail(request: Request, report_id: ReportId):
    await role(request, "admin")
    return await call(detail_report, report_id)


@router.patch("/admin/beta-feedback/{report_id}")
async def feedback_status(request: Request, report_id: ReportId):
    account = await role(request, "admin")
    value = await json_payload(request, 512)
    status = value.get("status")
    if set(value) != {"status"} or not isinstance(status, str) or status not in STATUSES:
        raise HTTPException(422, "invalid_feedback")
    return await call(change_status, account, report_id, status)


@router.get("/admin/beta-feedback/{report_id}/images/{image_id}")
async def feedback_image(request: Request, report_id: ReportId, image_id: ReportId):
    await role(request, "admin")
    payload = await call(stored_image, report_id, image_id)
    return Response(payload, media_type="image/webp", headers={
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
        "Content-Disposition": "inline",
    })
