"""Course search on Eligibility and Profile accepts what students really type."""

import pytest
from playwright.sync_api import expect

from tests.frontend.test_mobile_layout_ui import DESKTOP, open_app

pytestmark = pytest.mark.ui

QUERIES = [
    ("Thị giác", 1), ("thi giac", 1), ("THI GIAC", 1), ("  Thị   giác ", 1),
    ("đồ thị", 1), ("do thi", 1), ("mat 3562", 1), ("MAT3562E", 1),
    ("khong co mon nay", 0), ("", 2),
    ("mat", 2), ("MAT35", 2), ("mat 35", 2), ("3562", 1), ("35 62", 1),
    ("ma t", 0), ("t 3", 0), ("at 35", 0),
]


def _course(code, name):
    return {"code": code, "name": name, "name_en": None, "credits": 3, "requirement_type": "required",
            "counted_in_total": True, "groups": [], "reasons": [], "suggested": False}


COURSES = {"MAT3562E": "Thị giác máy tính", "MAT3508": "Lý thuyết đồ thị"}
REPLIES = {
    "/me/profile": {
        "subject": "synthetic-only", "expires_in": 7200,
        "profile": {"program": "Synthetic program", "cohort": "79"},
        "snapshot": {"completeness": "complete", "source_summary": [], "unknown_rows": [], "attempts": [
            {"row_key": code, "code": code, "name": name, "credits": "3", "grade10": "8,5",
             "letter": "A", "grade4": "3,7", "term": "HỌC KỲ 1 - 2099-2100"}
            for code, name in COURSES.items()]},
    },
    "/me/course-status": {
        "status": "ready", "context_revision": "synthetic", "blocking_reasons": [], "catalog_status": "verified",
        "selections": {"track_required": False, "tracks": [], "path_required": False, "paths": []},
        "prerequisite_courses": {},
        "courses": {"completed": [], "blocked": [],
                    "eligible": [_course(code, name) for code, name in COURSES.items()]},
        "progress": {"total": {"earned_credits": 3, "required_credits": 120, "remaining_credits": 117},
                     "blocks": [], "choice_groups": []},
        "plan": {"max_credits": 20, "suggested_credits": 0, "course_codes": [], "offering_status": "unknown"},
    },
}


@pytest.mark.parametrize("tab,search,rows", [
    ("rules", "#course-status-board input[type=search]", "#course-status-board .course-status-card"),
    ("profile", "#portal-search", "#portal-table tbody tr:not(.portal-term)"),
])
def test_search_ignores_accents_case_and_extra_spaces(tab, search, rows):
    with open_app("student", DESKTOP, replies=REPLIES) as page:
        page.locator(f"#tab-btn-{tab}").click()
        expect(page.locator(rows)).to_have_count(2)
        found = {}
        for query, _ in QUERIES:
            page.locator(search).fill(query)
            found[query] = page.locator(rows).filter(has_text="MAT").count()
        assert found == dict(QUERIES)
