"""Tests for admin catalog revision import and validation endpoints."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.main import app
from tests.support.admin_database import admin_test_engine

pytestmark = pytest.mark.hus_postgres



@pytest.fixture(autouse=True)
def setup_engine(monkeypatch):
    eng = admin_test_engine()
    monkeypatch.setattr("app.api.admin.engine", lambda: eng)


@pytest.fixture
def admin(verified_client, fake_accounts):
    for session in fake_accounts.sessions.values():
        session["role"] = "admin"
    return verified_client


def test_import_anonymous_rejected():
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        client.headers["origin"] = "http://127.0.0.1:8000"
        response = client.post(
            "/admin/catalog-revisions/import",
            json={"program_id": "p", "version_title": "t", "csv_content": "code,name,credits\nM1,N1,3"},
        )
        assert response.status_code == 401


def test_import_student_forbidden(verified_client):
    response = verified_client.post(
        "/admin/catalog-revisions/import",
        json={"program_id": "p", "version_title": "t", "csv_content": "code,name,credits\nM1,N1,3"},
    )
    assert response.status_code == 403


def test_import_admin_authorized(verified_client, fake_accounts):
    # Promote session to admin
    for session in fake_accounts.sessions.values():
        session["role"] = "admin"

    csv_data = """code,name,credits,prerequisites,block
CME1000,Giải tích 1,3,,Đại cương
FLF1107,Giải tích 2,3,CME1000,Đại cương
"""
    payload = {
        "program_id": "khdl_7460108_2022",
        "version_title": "K68 Nhập khẩu thử nghiệm",
        "cohort": "2026",
        "csv_content": csv_data,
        "filename": "curriculum_k68.csv",
    }

    response = verified_client.post("/admin/catalog-revisions/import", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["revision_id"].startswith("rev_")
    assert data["status"] in ("draft", "validated")
    assert data["validation_summary"]["valid"] is True
    assert data["validation_summary"]["stats"]["course_count"] == 2

    rev_id = data["revision_id"]

    # Test validation detail endpoint
    val_resp = verified_client.get(f"/admin/catalog-revisions/{rev_id}/validation")
    assert val_resp.status_code == 200
    val_data = val_resp.json()
    assert val_data["revision_id"] == rev_id
    assert val_data["validation_summary"]["valid"] is True

    # Crucial assertion: Active catalog remains unchanged! (fixture has 14 courses, imported has 2)
    prog_resp = verified_client.get("/admin/programs")
    assert prog_resp.status_code == 200
    programs = prog_resp.json()
    khdl = next(p for p in programs if p["program_id"] == "khdl_7460108_2022")
    assert khdl["catalog_status"] == "draft_unverified"
    assert khdl["course_count"] == 14  # Still the fixture's 14 courses, NOT the imported 2!


@pytest.fixture
def programmes():
    """The running courses of each programme, by code."""
    with admin_test_engine().connect() as conn:
        rows = conn.execute(text('SELECT program_id,payload FROM hus_catalog_revisions WHERE active')).mappings()
        return {row['program_id']: (row['payload']['program']['name'],
                                    {c['code']: c for c in row['payload']['courses']}) for row in rows}


def import_csv(client, program_id, *lines, header='code,name,credits'):
    response = client.post('/admin/catalog-revisions/import', json={
        'program_id': program_id, 'version_title': 'Synthetic scope check', 'csv_content': '\n'.join([header, *lines])})
    assert response.status_code == 200
    return response.json()


def test_import_refuses_a_course_of_another_programme(admin, programmes):
    (own_id, (own_name, own)), (other_id, (other_name, other)) = list(programmes.items())[:2]
    code = next(code for code in other if code not in own)
    kept = next(iter(own.values()))
    data = import_csv(admin, own_id, f"{kept['code']},{kept['name']},{kept['credits']}",
                      f"{code},{other[code]['name']},{other[code]['credits']}", 'ABC9999,Synthetic,3')
    assert data['status'] == 'draft'
    wrong, unknown = data['validation_summary']['errors']
    assert wrong['row'] == 3 and unknown['row'] == 4
    assert wrong['message'].startswith(f'Mã {code} không có trong ngành {own_name}. Môn này thuộc ngành ')
    assert other_name in wrong['message']
    assert unknown['message'] == (f'Mã ABC9999 không có trong ngành {own_name}. '
                                  'Muốn thêm môn mới, hãy nhập gói nguồn HUS JSON đầy đủ.')
    # Validating the stored draft again must not turn it into an approvable one.
    url = f"/admin/catalog-revisions/{data['revision_id']}"
    again = admin.post(url + '/validate').json()
    assert again['status'] == 'draft' and again['validation_summary']['valid'] is False
    assert admin.post(url + '/approve', json={'reason': 'Synthetic'}).status_code == 400
    # The same course is accepted where it belongs.
    line = f"{code},{other[code]['name']},{other[code]['credits']}"
    assert import_csv(admin, other_id, line)['status'] == 'validated'


def test_import_shows_old_and_new_values_without_blocking(admin, programmes):
    program_id, (_, own) = next(iter(programmes.items()))
    course = next(c for c in own.values() if c['prerequisites'])
    same = next(c for c in own.values() if not c['prerequisites'])
    data = import_csv(admin, program_id, f"{same['code']},{same['name']},{same['credits']}",
                      f"{course['code']},Synthetic name,{course['credits'] + 1}")
    summary = data['validation_summary']
    assert data['status'] == 'validated' and summary['errors'] == []
    before = '; '.join(' | '.join(group) for group in course['prerequisites'])
    expected = [
        f"{course['code']} đổi tên: {course['name']} → Synthetic name",
        f"{course['code']} đổi số tín chỉ: {course['credits']} → {course['credits'] + 1}",
        f"{course['code']} đổi môn tiên quyết: {before} → không có",
    ]
    assert [w['message'] for w in summary['warnings']] == expected and {w['row'] for w in summary['warnings']} == {3}
    url = f"/admin/catalog-revisions/{data['revision_id']}"
    assert [w['message'] for w in admin.post(url + '/validate').json()['validation_summary']['warnings']] == expected
    # Editing the prerequisites by hand replaces what the CSV said about them.
    edited = admin.put(f"{url}/courses/{course['code']}/prerequisites",
                       json={'prerequisites': [[same['code']]], 'reason': 'Synthetic'})
    assert edited.status_code == 200
    assert [w['message'] for w in admin.post(url + '/validate').json()['validation_summary']['warnings']] == expected[:2]
