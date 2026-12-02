"""Bộ giải GPA thuần số nguyên: dự báo, phân tích cải thiện điểm và what-if.

Mọi phép tính dùng đơn vị 1/10.000 điểm hệ 4 (``SCALE = 10_000``, A+ = ``40_000``)
và tín chỉ nguyên, không dùng số thực trong tích luỹ để tránh sai số làm tròn.

Ngưỡng đạt mục tiêu khớp ``app/static/gpa-planner.mjs``: GPA hiển thị là
``floor((P + 50*credits) / (100*credits)) / 100`` nên mục tiêu hai chữ số ``t``
đạt khi ``P >= (t*100 - 50) * credits``.

Theo Quy chế VNU 3626/2022 Điều 21(4-5), chỉ học phần D và D+ được học cải
thiện; F là học lại. Module này chỉ mô hình hoá điểm số, không kiểm tra lịch
mở lớp hay quyết định học vụ. Mọi ngưỡng GPA do tầng chính sách truyền vào.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

SCALE = 10_000
MAX_GPA = 40_000

LETTER_UNITS: dict[str, int] = {
    "A+": 40_000,
    "A": 37_000,
    "B+": 35_000,
    "B": 30_000,
    "C+": 25_000,
    "C": 20_000,
    "D+": 15_000,
    "D": 10_000,
    "F": 0,
}
IMPROVABLE_LETTERS = frozenset({"D", "D+"})
# Mức tối thiểu có thể đạt khi cải thiện D/D+ hoặc học lại F, tăng dần.
LADDER: tuple[str, ...] = ("D+", "C", "C+", "B", "B+", "A", "A+")
LADDER_UNITS: tuple[int, ...] = tuple(LETTER_UNITS[letter] for letter in LADDER)
_UNITS_TO_LETTER = {units: letter for letter, units in LETTER_UNITS.items()}


def letter_at(units: int) -> str:
    """Trả chữ điểm ứng với mức điểm hệ 4 cho trước (đơn vị 1/10.000)."""
    try:
        return _UNITS_TO_LETTER[units]
    except KeyError:
        raise ValueError("grade_units_invalid") from None


@dataclass(frozen=True)
class GpaAttempt:
    """Một lượt học đã công bố của một học phần."""

    code: str
    name: str
    credits: int
    letter: str
    grade4_units: int | None
    term: str = ""


@dataclass(frozen=True)
class GpaLedger:
    """Tổng hợp số liệu GPA từ các lượt học cuối cùng của từng học phần."""

    points_units: int
    counted_credits: int
    future_credits: int
    failed_credits: int
    applicable_attempts: tuple[GpaAttempt, ...] = ()
    improvable_attempts: tuple[GpaAttempt, ...] = ()
    failed_attempts: tuple[GpaAttempt, ...] = ()
    future_pinned: tuple[GpaAttempt, ...] = ()


@dataclass(frozen=True)
class ImprovementItem:
    """Một học phần D/D+ cần (hoặc có thể) học cải thiện."""

    code: str
    name: str
    credits: int
    current_letter: str
    current_grade4: Decimal
    min_letter: str | None
    min_grade4: Decimal | None
    impact: Decimal
    needs_retake: bool = False


@dataclass(frozen=True)
class GpaOutlook:
    """Kết quả dự báo GPA theo mục tiêu và phương án cải thiện."""

    state: str
    target: Decimal
    current_gpa4: Decimal | None
    counted_credits: int
    future_credits: int
    max_gpa4: Decimal | None
    required_level: str | None
    items: tuple[ImprovementItem, ...] = ()
    max_gpa4_after_all_improvements: Decimal | None = None
    notes: tuple[str, ...] = ()


def displayed_gpa(points_units: int, credits: int) -> Decimal | None:
    """GPA hiển thị (làm tròn xuống 2 chữ số) từ tổng điểm và tín chỉ tích luỹ."""
    if credits <= 0:
        return None
    hundredths = (points_units + 50 * credits) // (100 * credits)
    return Decimal(hundredths) / 100


def build_ledger(
    attempts: object,
    future_credits: int = 0,
    future_pinned: tuple[GpaAttempt, ...] = (),
) -> GpaLedger:
    """Dựng sổ GPA từ các lượt học; giữ lượt công bố cuối cùng của mỗi mã.

    ``future_credits`` là tín chỉ GPA còn lại sẽ học (không gồm tín chỉ học lại
    của học phần F). ``future_pinned`` là các học phần mới đã ghim điểm giả định;
    tín chỉ của chúng phải nằm trong ``future_credits``. Học phần điểm chữ P hoặc
    thiếu điểm hệ 4 không được tính GPA.
    """
    if future_credits < 0:
        raise ValueError("future_credits_negative")
    latest: dict[str, GpaAttempt] = {}
    for attempt in attempts:  # type: ignore[union-attr]
        code = str(attempt.code or "").strip().upper()
        if not code:
            continue
        latest[code] = GpaAttempt(
            code=code,
            name=attempt.name,
            credits=int(attempt.credits),
            letter=str(attempt.letter or "").strip().upper(),
            grade4_units=attempt.grade4_units,
            term=attempt.term,
        )
    points = 0
    counted = 0
    failed = 0
    applicable: list[GpaAttempt] = []
    improvable: list[GpaAttempt] = []
    failed_attempts: list[GpaAttempt] = []
    for attempt in latest.values():
        if attempt.letter == "P" or attempt.grade4_units is None:
            continue
        if attempt.credits <= 0:
            continue
        applicable.append(attempt)
        if attempt.letter == "F" or attempt.grade4_units <= 0:
            failed += attempt.credits
            failed_attempts.append(attempt)
            continue
        points += attempt.grade4_units * attempt.credits
        counted += attempt.credits
        if attempt.letter in IMPROVABLE_LETTERS:
            improvable.append(attempt)
    pinned = tuple(future_pinned)
    pinned_credits = sum(attempt.credits for attempt in pinned)
    if pinned_credits > future_credits:
        raise ValueError("future_credits_conflict")
    for attempt in pinned:
        if attempt.letter not in LETTER_UNITS:
            raise ValueError("future_letter_invalid")
    return GpaLedger(
        points_units=points,
        counted_credits=counted,
        future_credits=future_credits,
        failed_credits=failed,
        applicable_attempts=tuple(applicable),
        improvable_attempts=tuple(improvable),
        failed_attempts=tuple(failed_attempts),
        future_pinned=pinned,
    )


def gate_status(
    gpa4: Decimal | float | None,
    gate_min_gpa4: Decimal | float,
    verified: bool = True,
) -> str:
    """So GPA với ngưỡng chính sách: ``ok``/``below``/``unknown``.

    ``verified`` chỉ được ghi nhận để tầng gọi hiển thị nhãn; hàm thuần này
    không chặn hành vi nào dựa trên ngưỡng chưa đối chiếu.
    """
    del verified
    if gpa4 is None:
        return "unknown"
    return "ok" if Decimal(str(gpa4)) >= Decimal(str(gate_min_gpa4)) else "below"


def _target_hundredths(target: Decimal | int | float | str) -> int:
    if isinstance(target, bool):
        raise ValueError("target_invalid")
    if isinstance(target, int):
        hundredths = target
    else:
        try:
            value = Decimal(str(target))
        except InvalidOperation:
            raise ValueError("target_invalid") from None
        if not value.is_finite():
            raise ValueError("target_invalid")
        try:
            hundredths = int((value * 100).to_integral_value(rounding=ROUND_HALF_UP))
        except (InvalidOperation, ValueError, OverflowError):
            raise ValueError("target_invalid") from None
    if not 0 < hundredths <= 400:
        raise ValueError("target_invalid")
    return hundredths


def _future_points(ledger: GpaLedger, future_units: int) -> tuple[int, int]:
    pinned_points = sum(
        int(attempt.grade4_units or 0) * attempt.credits for attempt in ledger.future_pinned
    )
    pinned_credits = sum(attempt.credits for attempt in ledger.future_pinned)
    open_credits = ledger.future_credits - pinned_credits
    return future_units * open_credits + pinned_points, ledger.future_credits


def _evaluate(
    ledger: GpaLedger,
    threshold: int,
    level_units: int,
    *,
    include_failed: bool,
    future_units: int,
) -> tuple[int, int, bool]:
    delta = sum(
        max(0, level_units - int(attempt.grade4_units or 0)) * attempt.credits
        for attempt in ledger.improvable_attempts
    )
    future_points, future_credits = _future_points(ledger, future_units)
    points = ledger.points_units + delta + future_points
    credits = ledger.counted_credits + future_credits
    if include_failed and ledger.failed_credits > 0:
        points += level_units * ledger.failed_credits
        credits += ledger.failed_credits
    return points, credits, points >= threshold * credits


def _impact(attempt: GpaAttempt, total_credits: int) -> Decimal:
    if total_credits <= 0:
        return Decimal("0")
    value = Decimal((MAX_GPA - int(attempt.grade4_units or 0)) * attempt.credits) / (
        SCALE * total_credits
    )
    return value.quantize(Decimal("0.0001"))


def _sorted_items(items: list[ImprovementItem]) -> tuple[ImprovementItem, ...]:
    return tuple(sorted(items, key=lambda item: (-item.impact, item.code)))


def solve_outlook(
    ledger: GpaLedger,
    target: Decimal | int | float | str,
    *,
    future_units: int = MAX_GPA,
    improve_failed: bool = True,
) -> GpaOutlook:
    """Xác định mục tiêu đạt được, cần cải thiện tối thiểu bao nhiêu, hay bất khả thi.

    Tìm mức trần ``L`` nhỏ nhất trên :data:`LADDER` sao cho mọi học phần D/D+
    đạt ít nhất ``L`` (và, nếu cần, học phần F được học lại ở ``L``) đưa GPA đạt
    mục tiêu. Future credits được giả định ở ``future_units`` (mặc định A+).
    Biến thể học lại F chỉ được chọn khi biến thể không học lại không khả thi ở
    cùng ``L``; một mức dưới điểm trung bình không thể tự nó đảo ngược khả thi.
    """
    hundredths = _target_hundredths(target)
    threshold = hundredths * 100 - 50
    target_value = Decimal(hundredths) / 100
    current = displayed_gpa(ledger.points_units, ledger.counted_credits)
    if future_units not in LETTER_UNITS.values():
        raise ValueError("future_units_invalid")
    total_known = ledger.counted_credits + ledger.future_credits
    if total_known == 0 and ledger.failed_credits == 0:
        return GpaOutlook(
            state="unknown",
            target=target_value,
            current_gpa4=current,
            counted_credits=0,
            future_credits=ledger.future_credits,
            max_gpa4=None,
            required_level=None,
            notes=("policy_is_advisory", "no_gpa_credits"),
        )

    notes: list[str] = ["policy_is_advisory", "improve_only_d_or_d_plus"]
    _, _, reachable_now = _evaluate(
        ledger, threshold, 0, include_failed=False, future_units=future_units
    )
    max_gpa4 = displayed_gpa(
        **_maximum(
            ledger,
            future_units,
            include_failed=False,
            improve=False,
        )
    )
    max_all = displayed_gpa(**_maximum(ledger, future_units, include_failed=True))
    if ledger.failed_credits > 0:
        notes.append("failed_courses_pending_retake")

    if reachable_now:
        items = [
            ImprovementItem(
                code=attempt.code,
                name=attempt.name,
                credits=attempt.credits,
                current_letter=attempt.letter,
                current_grade4=Decimal(int(attempt.grade4_units or 0)) / SCALE,
                min_letter=None,
                min_grade4=None,
                impact=_impact(attempt, total_known),
            )
            for attempt in ledger.improvable_attempts
        ]
        return GpaOutlook(
            state="reachable",
            target=target_value,
            current_gpa4=current,
            counted_credits=ledger.counted_credits,
            future_credits=ledger.future_credits,
            max_gpa4=max_gpa4,
            required_level=None,
            items=_sorted_items(items),
            max_gpa4_after_all_improvements=max_all,
            notes=tuple(notes),
        )

    chosen: tuple[int, bool, int] | None = None
    for level_units in LADDER_UNITS:
        _, total_excl, ok_excl = _evaluate(
            ledger, threshold, level_units, include_failed=False, future_units=future_units
        )
        if ok_excl:
            chosen = (level_units, False, total_excl)
            break
        if ledger.failed_credits > 0 and improve_failed:
            _, total_incl, ok_incl = _evaluate(
                ledger, threshold, level_units, include_failed=True, future_units=future_units
            )
            if ok_incl:
                chosen = (level_units, True, total_incl)
                break

    if chosen is None:
        items = [
            ImprovementItem(
                code=attempt.code,
                name=attempt.name,
                credits=attempt.credits,
                current_letter=attempt.letter,
                current_grade4=Decimal(int(attempt.grade4_units or 0)) / SCALE,
                min_letter=None,
                min_grade4=None,
                impact=_impact(attempt, total_known),
            )
            for attempt in ledger.improvable_attempts
        ]
        return GpaOutlook(
            state="unreachable",
            target=target_value,
            current_gpa4=current,
            counted_credits=ledger.counted_credits,
            future_credits=ledger.future_credits,
            max_gpa4=max_gpa4,
            required_level=None,
            items=_sorted_items(items),
            max_gpa4_after_all_improvements=max_all,
            notes=tuple(notes),
        )

    level_units, include_failed, total_credits = chosen
    required_letter = letter_at(level_units)
    if include_failed:
        notes.append("retake_variant_included")
    elif ledger.failed_credits > 0:
        notes.append("retake_variant_excluded")
    items = []
    for attempt in ledger.improvable_attempts:
        current_units = int(attempt.grade4_units or 0)
        if current_units >= level_units:
            continue
        items.append(
            ImprovementItem(
                code=attempt.code,
                name=attempt.name,
                credits=attempt.credits,
                current_letter=attempt.letter,
                current_grade4=Decimal(current_units) / SCALE,
                min_letter=required_letter,
                min_grade4=Decimal(level_units) / SCALE,
                impact=_impact(attempt, total_credits),
                needs_retake=False,
            )
        )
    return GpaOutlook(
        state="needs_improvement",
        target=target_value,
        current_gpa4=current,
        counted_credits=ledger.counted_credits,
        future_credits=ledger.future_credits,
        max_gpa4=max_gpa4,
        required_level=required_letter,
        items=_sorted_items(items),
        max_gpa4_after_all_improvements=max_all,
        notes=tuple(notes),
    )


def _maximum(
    ledger: GpaLedger, future_units: int, *, include_failed: bool, improve: bool = True
) -> dict[str, int]:
    delta = (
        sum(
            (MAX_GPA - int(attempt.grade4_units or 0)) * attempt.credits
            for attempt in ledger.improvable_attempts
        )
        if improve
        else 0
    )
    future_points, future_credits = _future_points(ledger, future_units)
    points = ledger.points_units + delta + future_points
    credits = ledger.counted_credits + future_credits
    if include_failed and ledger.failed_credits > 0:
        points += MAX_GPA * ledger.failed_credits
        credits += ledger.failed_credits
    return {"points_units": points, "credits": credits}


def what_if(
    attempts: object,
    *,
    target: Decimal | int | float | str,
    assumptions: dict[str, str],
    future_credits: int = 0,
    future_units: int = MAX_GPA,
    future_pinned: tuple[GpaAttempt, ...] = (),
    improve_failed: bool = True,
) -> GpaOutlook:
    """Ghim điểm giả định cho các mã học phần rồi giải lại mục tiêu.

    ``assumptions`` ánh xạ mã học phần sang chữ điểm giả định (thang
    :data:`LETTER_UNITS`). Mã không có trong bảng điểm hoặc chữ điểm lạ sẽ
    ném ``ValueError`` thay vì âm thầm bỏ qua.
    """
    rows = list(attempts)  # type: ignore[call-overload]
    known = {str(attempt.code or "").strip().upper() for attempt in rows}
    replaced: dict[str, tuple[str, int]] = {}
    for code, letter in assumptions.items():
        key = str(code or "").strip().upper()
        letter_key = str(letter or "").strip().upper()
        if letter_key not in LETTER_UNITS:
            raise ValueError("assumption_letter_invalid")
        if key not in known:
            raise ValueError("unknown_assumption_course")
        replaced[key] = (letter_key, LETTER_UNITS[letter_key])
    updated: list[GpaAttempt] = []
    for attempt in rows:
        key = str(attempt.code or "").strip().upper()
        if key in replaced:
            letter_key, units = replaced[key]
            updated.append(
                GpaAttempt(
                    code=attempt.code,
                    name=attempt.name,
                    credits=attempt.credits,
                    letter=letter_key,
                    grade4_units=units,
                    term=attempt.term,
                )
            )
        else:
            updated.append(attempt)
    ledger = build_ledger(updated, future_credits=future_credits, future_pinned=future_pinned)
    return solve_outlook(
        ledger, target, future_units=future_units, improve_failed=improve_failed
    )
