import json

import pytest

from app.config import PROJECT_ROOT
from app.curriculum_names import english_name
from app.infrastructure.json_catalog_repository import list_catalogs
from app.models import ChoiceGroup
from app.services.course_status_service import course_board
from database.hus_db.catalog_builder import build_catalogs


def _catalogs():
    source = PROJECT_ROOT / "database" / "data" / "hus_source.json"
    return [*list_catalogs(), *build_catalogs(json.loads(source.read_text(encoding="utf-8")))]


def test_every_curriculum_name_has_an_english_name():
    names = set()
    for catalog in _catalogs():
        program = catalog.program
        names.update(item.name for item in [*program.choice_groups, *program.track_selection.tracks,
                                            *program.graduation_selection.paths])
    assert names
    for name in sorted(names):
        english = english_name(name)
        assert english != name, name
        # English names here need no accented letters at all.
        assert english.isascii(), name


@pytest.mark.parametrize("name", [
    "Tự chọn về kĩ năng phần mềm",
    "Tự chọn về kỹ năng phần mềm",
    "  tự chọn về  Kỹ Năng phần mềm ",
    "V.2.1 Tự chọn về kĩ năng phần mềm",
    "V.2.1. Tự chọn về kĩ năng phần mềm.",
])
def test_spelling_variants_share_one_name(name):
    assert english_name(name) == "Electives in software skills"


def test_tone_placement_does_not_matter():
    assert english_name("Khoá luận tốt nghiệp") == english_name("Khóa luận tốt nghiệp") == "Graduation thesis"


def test_unknown_name_is_returned_unchanged():
    assert english_name("V.9  Nhóm chưa có tên") == "V.9  Nhóm chưa có tên"


def test_course_board_groups_carry_the_english_name():
    catalog = list_catalogs()[0]
    board = course_board(catalog, {"status": "ready", "revision": "r", "outcomes": [],
                                   "completed_course_codes": [],
                                   "blocking_reasons": []})
    groups = [group for rows in board["courses"].values() for row in rows for group in row["groups"]]
    assert groups
    for group in groups:
        assert group["name_en"] == english_name(group["name"])
        assert ChoiceGroup.model_validate(group)
