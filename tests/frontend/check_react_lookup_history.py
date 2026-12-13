"""Standalone synthetic Chrome Playwright smoke for React HUS Lookup (#229).

Serves built ``frontend/dist`` and mocks session + HUS API strictly in memory
(no real network, no user data). Verifies:
  ask course -> follow-up credits -> open source -> reload -> switch major -> clear
and asserts strict LangGraph payloads with zero stale course context.
"""

from __future__ import annotations

import json
import mimetypes
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import sync_playwright

from tests.frontend.auth_fixture import EMPTY_PROFILE, session_payload

ORIGIN = "http://127.0.0.1:4173"
DIST_DIR = Path(__file__).resolve().parents[2] / "frontend" / "dist"
VALID_SHA = "a" * 64
CSRF_TOKEN = "synthetic-browser-csrf"
LEGACY_KEYS = ("allow_llm_rewrite", "recent_turns", "course_context", "source_id")


def make_citation() -> dict:
    return {
        "citation_id": "1",
        "dataset": "f2",
        "label": "QĐ 3568 CTĐT KHMT&TT",
        "display_label": "QĐ 3568 CTĐT KHMT&TT",
        "quote": "MAT3507 - 4 tín chỉ",
        "evidence_kind": "pdf",
        "source_id": "canonical_f2",
        "open_url": f"/hus/sources/{VALID_SHA}?page=12#page=12",
        "source_url": None,
        "document_sha256": VALID_SHA,
        "pdf_page": 12,
        "pdf_pages": [12],
        "availability": "available",
        "availability_note": None,
        "review_status": "verified",
        "content_origin": "official",
        "metadata": {
            "chunk_id": "f2_cs_mat3507",
            "course_code": "MAT3507",
            "source_page_url": "https://mim.hus.vnu.edu.vn/vi/khmt-tt",
        },
    }


def serve_dist_file(route, path: str) -> bool:
    rel = "index.html" if path in ("", "/") else path.lstrip("/")
    target = (DIST_DIR / rel).resolve()
    if not target.is_relative_to(DIST_DIR) or not target.is_file():
        return False
    mime, _ = mimetypes.guess_type(target.name)
    route.fulfill(
        status=200,
        content_type=mime or "application/octet-stream",
        body=target.read_bytes(),
    )
    return True


def open_lookup_tab(page) -> None:
    tab = page.get_by_role("tab", name="Tra cứu thông tin")
    tab.wait_for(state="visible", timeout=10000)
    tab.click()
    page.get_by_label("Chọn ngành học").wait_for(state="visible", timeout=10000)


def main() -> None:
    assert (DIST_DIR / "index.html").is_file(), f"Missing built React dist at {DIST_DIR}"

    config_payload = {
        "majors": [
            {
                "id": "computer_science",
                "label": "Khoa học máy tính và thông tin",
                "version": "QD3568-2023",
            },
            {
                "id": "data_science",
                "label": "Khoa học dữ liệu",
                "version": "QD3569-2023",
            },
        ],
        "release_id": "hus-data-v4",
        "release_sha256": "b" * 64,
    }
    history_by_major: dict[str, list[dict]] = {
        "computer_science": [],
        "data_science": [
            {
                "role": "assistant",
                "reply": "Ngành Khoa học dữ liệu có 138 tín chỉ.",
                "citations": [],
            }
        ],
    }
    chat_payloads: list[dict] = []
    clear_calls: list[str] = []
    source_requests: list[str] = []
    blocked_external: list[str] = []
    unexpected_requests: list[str] = []

    def intercept(route) -> None:
        req = route.request
        url = req.url
        parsed = urlparse(url)
        if f"{parsed.scheme}://{parsed.netloc}" != ORIGIN:
            blocked_external.append(url)
            route.abort()
            return

        path = parsed.path
        qs = parse_qs(parsed.query)
        method = req.method.upper()

        if path == "/auth/session":
            route.fulfill(json=session_payload())
            return
        if path == "/me/profile":
            route.fulfill(json=EMPTY_PROFILE)
            return
        if path == "/me/academic-program":
            route.fulfill(status=404, json={"detail": "not_found"})
            return
        if path == "/me/course-status":
            route.fulfill(
                json={
                    "status": "needs_program_binding",
                    "can_plan": False,
                    "blocking_reasons": ["source_incomplete"],
                    "courses": None,
                    "progress": None,
                    "plan": None,
                }
            )
            return
        if path == "/me/semester-plans":
            route.fulfill(json={"plans": []})
            return
        if path == "/academic/announcements":
            route.fulfill(json=[])
            return
        if path == "/hus/config":
            route.fulfill(json=config_payload)
            return
        if path == "/hus/questions":
            route.fulfill(json={"groups": []})
            return
        if path == "/hus/chat/history" and method == "GET":
            major = qs.get("major", ["computer_science"])[0]
            route.fulfill(
                json={
                    "account_id": "00000000-0000-4000-8000-000000000001",
                    "major": major,
                    "messages": list(history_by_major.get(major, [])),
                }
            )
            return
        if path == "/hus/chat/history" and method == "DELETE":
            assert req.headers.get("x-csrf-token") == CSRF_TOKEN, "Missing CSRF on DELETE"
            major = qs.get("major", ["computer_science"])[0]
            clear_calls.append(major)
            history_by_major[major] = []
            route.fulfill(json={"status": "cleared"})
            return
        if path == "/hus/chat" and method == "POST":
            assert req.headers.get("x-csrf-token") == CSRF_TOKEN, "Missing CSRF on POST"
            payload = json.loads(req.post_data or "{}")
            chat_payloads.append(payload)
            major = payload["major"]
            question = payload["question"]
            cit = make_citation()

            if major == "computer_science" and "MAT3507" in question:
                reply = "MAT3507 là Cơ sở dữ liệu [1]."
                body = {
                    "mode": "hus_rag",
                    "generation_mode": "extractive",
                    "reply": reply,
                    "hus_answer": {
                        "reply": reply,
                        "status": "answered",
                        "dataset": "f2",
                        "major": major,
                        "version": "QD3568-2023",
                        "release_id": "hus-data-v4",
                        "citations": [cit],
                        "facts": {"course_code": "MAT3507"},
                        "warnings": [],
                    },
                }
                cits = [cit]
            elif (
                major == "computer_science"
                and question == "Môn đó mấy tín chỉ?"
                and history_by_major.get(major)
                and "MAT3507" in history_by_major[major][-1]["reply"]
            ):
                reply = (
                    "Học phần MAT3507 gồm 4 tín chỉ [1].\n"
                    "Môn tiên quyết là MAT2505.\n"
                    "Trạng thái xác minh: verified"
                )
                body = {
                    "mode": "hus_rag",
                    "generation_mode": "extractive",
                    "reply": reply,
                    "hus_answer": {
                        "reply": reply,
                        "status": "answered",
                        "dataset": "f2",
                        "major": major,
                        "version": "QD3568-2023",
                        "release_id": "hus-data-v4",
                        "citations": [cit],
                        "facts": {"course_code": "MAT3507", "field": "credits"},
                        "warnings": [],
                    },
                }
                cits = [cit]
            else:
                reply = "Hãy nêu rõ mã hoặc tên học phần cần hỏi."
                body = {
                    "mode": "hus_rag",
                    "generation_mode": "extractive",
                    "reply": reply,
                    "hus_answer": {
                        "reply": reply,
                        "status": "needs_clarification",
                        "major": major,
                        "citations": [],
                        "facts": {},
                        "warnings": [],
                    },
                }
                cits = []

            history_by_major.setdefault(major, []).extend(
                [
                    {"role": "user", "reply": question, "citations": []},
                    {
                        "role": "assistant",
                        "reply": reply,
                        "citations": cits,
                        "generation_mode": "extractive",
                    },
                ]
            )
            route.fulfill(json=body)
            return
        if path == "/static/beta-feedback.mjs":
            route.fulfill(
                status=200,
                content_type="application/javascript; charset=utf-8",
                body="export function mountBetaStudent() { return () => {}; }",
            )
            return
        if path == "/favicon.ico":
            route.fulfill(status=204, body=b"")
            return
        if path == f"/hus/sources/{VALID_SHA}":
            source_requests.append(url)
            route.fulfill(
                status=200,
                content_type="text/html; charset=utf-8",
                body="<!doctype html><title>Synthetic PDF Source</title><p>Synthetic QĐ 3568 p.12</p>",
            )
            return
        if serve_dist_file(route, path):
            return
        unexpected_requests.append(f"{method} {url}")
        route.abort()

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 1000})
        context.route("**/*", intercept)
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda err: errors.append(str(err)))

        page.goto(f"{ORIGIN}/")
        open_lookup_tab(page)
        assert page.get_by_role("checkbox").count() == 0, "Legacy rewrite checkbox must not exist"

        textbox = page.locator("textarea")
        send_btn = page.get_by_role("button", name="Send")

        # 1) Ask course
        textbox.fill("Học phần MAT3507 tên là gì?")
        send_btn.click()
        page.get_by_text("MAT3507 là Cơ sở dữ liệu").wait_for(timeout=10000)
        assert len(chat_payloads) == 1
        assert chat_payloads[0] == {
            "question": "Học phần MAT3507 tên là gì?",
            "major": "computer_science",
            "dataset": "auto",
            "version": "QD3568-2023",
            "allow_generated_reference": True,
        }

        # 2) Follow-up credits (the server resolves MAT3507 from its own history)
        textbox.fill("Môn đó mấy tín chỉ?")
        send_btn.click()
        page.get_by_text("Học phần MAT3507 gồm 4 tín chỉ").wait_for(timeout=10000)
        assert len(chat_payloads) == 2
        assert chat_payloads[1] == {
            "question": "Môn đó mấy tín chỉ?",
            "major": "computer_science",
            "dataset": "auto",
            "version": "QD3568-2023",
            "allow_generated_reference": True,
        }
        assert page.get_by_text("Trạng thái xác minh: verified").count() == 0
        assert page.locator(".chat-bubble.assistant p br").count() >= 1

        # 3) Open source link in new tab via in-memory mock (no real network)
        source_link = page.get_by_role("link", name="Mở nguồn").last
        assert source_link.get_attribute("href") == f"/hus/sources/{VALID_SHA}?page=12#page=12"
        with page.expect_popup() as popup_info:
            source_link.click()
        popup = popup_info.value
        popup.wait_for_load_state("domcontentloaded")
        assert popup.url == f"{ORIGIN}/hus/sources/{VALID_SHA}?page=12#page=12"
        assert "Synthetic QĐ 3568 p.12" in popup.content()
        popup.close()
        assert len(source_requests) == 1

        # 4) Reload and verify restored history
        page.reload()
        open_lookup_tab(page)
        page.get_by_text("MAT3507 là Cơ sở dữ liệu").wait_for(timeout=10000)
        page.get_by_text("Học phần MAT3507 gồm 4 tín chỉ").wait_for(timeout=10000)

        # 5) Switch major -> isolated history and no stale MAT3507 context
        major_select = page.get_by_label("Chọn ngành học")
        major_select.select_option("data_science")
        page.get_by_text("Ngành Khoa học dữ liệu có 138 tín chỉ.").wait_for(timeout=10000)
        assert page.get_by_text("Học phần MAT3507 gồm 4 tín chỉ").count() == 0
        assert clear_calls == []

        textbox = page.locator("textarea")
        send_btn = page.get_by_role("button", name="Send")
        textbox.fill("Môn đó mấy tín chỉ?")
        send_btn.click()
        page.get_by_text("Hãy nêu rõ mã hoặc tên học phần cần hỏi.").wait_for(timeout=10000)
        assert len(chat_payloads) == 3
        assert chat_payloads[2] == {
            "question": "Môn đó mấy tín chỉ?",
            "major": "data_science",
            "dataset": "auto",
            "version": "QD3569-2023",
            "allow_generated_reference": True,
        }

        # 6) Switch back to computer_science, clear chat -> no stale MAT3507 after clear
        major_select.select_option("computer_science")
        page.get_by_text("Học phần MAT3507 gồm 4 tín chỉ").wait_for(timeout=10000)
        page.get_by_role("button", name="+ Đoạn chat mới").click()
        page.get_by_text("Hỏi Trợ lý HUS về bất kỳ môn học").wait_for(timeout=10000)
        assert clear_calls == ["computer_science"]
        assert page.get_by_text("Học phần MAT3507 gồm 4 tín chỉ").count() == 0

        textbox.fill("Môn đó mấy tín chỉ?")
        send_btn.click()
        page.get_by_text("Hãy nêu rõ mã hoặc tên học phần cần hỏi.").wait_for(timeout=10000)
        assert len(chat_payloads) == 4
        assert chat_payloads[3] == {
            "question": "Môn đó mấy tín chỉ?",
            "major": "computer_science",
            "dataset": "auto",
            "version": "QD3568-2023",
            "allow_generated_reference": True,
        }

        for payload in chat_payloads:
            for forbidden in LEGACY_KEYS:
                assert forbidden not in payload, f"Legacy key leaked: {forbidden}"

        assert not blocked_external, f"Unexpected external requests: {blocked_external}"
        assert not unexpected_requests, f"Unexpected unmocked requests: {unexpected_requests}"
        assert not errors, f"Page errors: {errors}"
        browser.close()

    print(
        "React HUS Lookup (#229) smoke passed: "
        f"chat_calls={len(chat_payloads)}, source_opens={len(source_requests)}, "
        f"clears={clear_calls}, zero stale context/network/pageerrors"
    )


if __name__ == "__main__":
    main()
