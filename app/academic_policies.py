"""Versioned interpretations of the published VNU 3626/2022 grade rules.

This is not a program binding, a source completeness declaration or a GPA
calculator. Those are separate decisions. See docs/policies/README.md.

The graduation GPA gate (2.00) is verified against VNU 3626/2022 Art. 46(1)(d).
The thesis GPA gate defaults to an advisory threshold (2.70, user-configurable)
because actual thesis thresholds are announced annually by each Faculty under
3585/HD-DHKHTN and must never block eligibility.
"""

from dataclasses import dataclass
from decimal import Decimal

from app.academic_context import AcademicPolicy
from app.catalog_contracts import EXPECTED_PROGRAM_IDS

POLICY_VERSION = "vnu-3626-2022-grades-v1"
POLICY_SOURCE = "docs/policies/vnu_3626_2022.pdf#page=42"
VNU_2022 = AcademicPolicy(
    version=POLICY_VERSION,
    source_ref=POLICY_SOURCE,
    program_ids=tuple(sorted(EXPECTED_PROGRAM_IDS)),
    letter_bands={
        "A+": (9, 10, 4), "A": (8.5, 8.9, 3.7), "B+": (8, 8.4, 3.5),
        "B": (7, 7.9, 3), "C+": (6.5, 6.9, 2.5), "C": (5.5, 6.4, 2),
        "D+": (5, 5.4, 1.5), "D": (4, 4.9, 1), "F": (0, 3.9, 0),
        "P": (5, 10, None),
    },
    min_cohort=67,
    # Article 21(4–5): F retakes and D/D+ improvements. Only a later, published
    # final grade in an unambiguous source term can replace an earlier result.
    retake_strategy="later_final_after_f_d_or_d_plus",
)
POLICIES = {POLICY_VERSION: VNU_2022}


@dataclass(frozen=True)
class GpaGate:
    """Ngưỡng GPA chính sách (xác minh theo văn bản hoặc tham khảo theo Khoa)."""

    gate_kind: str
    program_ids: tuple[str, ...]
    min_gpa4: Decimal
    source_ref: str
    verified: bool = False


DEFAULT_THESIS_MIN_GPA4 = Decimal("2.70")
GPA_GATE_POLICY_VERSION = "vnu-gpa-gate-v1"
GPA_GATE_GRADUATION_SOURCE = (
    "docs/policies/vnu_3626_2022.pdf#page=48 "
    "(Điều 46, khoản 1, điểm d - QĐ 3626/QĐ-ĐHQGHN ngày 21/10/2022)"
)
GPA_GATE_THESIS_SOURCE = (
    "3585/HD-DHKHTN (26/09/2025, Mục 1.1) & mim.hus.vnu.edu.vn/vi/cauhoi "
    "(ngưỡng KLTN do Khoa quy định hàng năm; mặc định 2,70 cho phép sinh viên tự nhập)"
)
GPA_GATES: dict[str, dict[str, GpaGate]] = {
    program_id: {
        "graduation": GpaGate(
            "graduation",
            (program_id,),
            Decimal("2.00"),
            GPA_GATE_GRADUATION_SOURCE,
            verified=True,
        ),
        "thesis": GpaGate(
            "thesis",
            (program_id,),
            DEFAULT_THESIS_MIN_GPA4,
            GPA_GATE_THESIS_SOURCE,
            verified=False,
        ),
    }
    for program_id in sorted(EXPECTED_PROGRAM_IDS)
}


def gpa_gates(program_id: str) -> dict[str, GpaGate]:
    """Trả các ngưỡng GPA của ngành, hoặc dict rỗng nếu chưa biết."""
    return GPA_GATES.get(program_id, {})


def gpa_gate_view(
    gate: GpaGate,
    *,
    min_gpa4: Decimal | None = None,
    user_configured: bool = False,
) -> dict:
    """Chuyển ngưỡng sang dạng JSON-safe cho giao diện, giữ rõ nguồn và phiên bản."""
    effective_min = gate.min_gpa4 if min_gpa4 is None else min_gpa4
    return {
        "gate_kind": gate.gate_kind,
        "min_gpa4": float(effective_min),
        "verified": gate.verified,
        "source_ref": gate.source_ref,
        "policy_version": GPA_GATE_POLICY_VERSION,
        "customizable": gate.gate_kind == "thesis",
        "user_configured": bool(user_configured),
    }
