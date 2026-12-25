"""Synthetic conversation payloads shared by the offline and PostgreSQL chat tests."""

import json

COURSE = {"code": "MAT1093", "credits": 3, "name": "Đại số", "name_en": None, "requirement_type": "required",
          "group_name": None, "needs_in_progress": None, "unlocks": [{"code": "MAT2400", "name": "Đại số 2",
                                                                      "name_en": None}],
          "is_retake": False, "is_improvement": False, "fits_direction": None}
SETTINGS = {"priority": "balanced", "credits": 16, "creditsTouched": False, "light": False,
            "topics": ["statistics"], "orientation": "", "track": "", "path": ""}


def chat_state(**changes):
    step = {"label": "Đã bỏ Đại số", "settings": SETTINGS, "studying": [], "list": [COURSE], "own": [],
            "removed": [], "revision": "r1"}
    return {
        "v": 1, "stage": "chat", "step": "", "answered": ["studying", "priority"], "queue": [],
        "settings": SETTINGS, "draft": None, "studying": ["PHI1006"], "list": [COURSE], "own": [],
        "removed": [], "revision": "r1", "saved": None, "history": [step],
        "messages": [{"who": "bot", "text": "Chào bạn", "items": [{"head": "Đại số", "text": "Bắt buộc"}],
                      "quiet": ["Ghi chú"], "card": True, "q": "Câu hỏi", "link": "lookup"},
                     {"who": "user", "text": "bỏ môn 1", "edit": "priority", "line": "Đã bỏ"}],
        **changes,
    }


def stored_bytes(state):
    return len(json.dumps(state, ensure_ascii=False).encode())


def state_of_size(size):
    """A valid state whose stored form is exactly `size` bytes; the compact request form is smaller."""
    awkward = 'Đ\n\t\u0001\x7f"\\/ '
    messages = [{"who": "bot", "text": awkward}] + [{"who": "bot", "text": "a" * 1900} for _ in range(67)]
    state = chat_state(messages=messages + [{"who": "bot", "text": ""}])
    state["messages"][-1]["text"] = "a" * (size - stored_bytes(state))
    assert stored_bytes(state) == size
    return state


def save_body(state=None, version=None, **changes):
    return {"academic_year_start": 2026, "semester": 2, "program_id": "khdl",
            "state": chat_state() if state is None else state, "expected_version": version, **changes}
