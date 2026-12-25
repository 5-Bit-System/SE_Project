"""Which courses can only be taken once their prerequisites are passed.

Project rule stated by the user on 2026-12-25: HUS lets students study ahead, so a course may be
taken before its prerequisites or in the same term. Internship courses are the exception. This is a
project-level rule, not a quotation from a regulation. Automatic suggestions still follow the
curriculum order; the rule only says what a student may choose or already be taking.
"""

import unicodedata

from app.models import BlockedReason, Course


def requires_passed_prerequisites(course: Course) -> bool:
    """Internship courses; every programme has exactly one ("Thực tập ...")."""
    return unicodedata.normalize("NFC", course.name).casefold().startswith("thực tập")


def may_study_ahead(course: Course, reasons: list[BlockedReason]) -> bool:
    """Only unmet prerequisites stand in the way, and this course does not insist on them."""
    return (
        bool(reasons)
        and all(reason.kind == "missing_prerequisites" for reason in reasons)
        and not requires_passed_prerequisites(course)
    )
