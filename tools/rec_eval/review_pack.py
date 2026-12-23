"""Prepare input-only profiles and blank forms for independent review of dataset B."""

from __future__ import annotations

import json
import random
from collections.abc import Mapping
from dataclasses import asdict, replace
from pathlib import Path

from tools.rec_eval.contract import Curriculum, StudentCase

_SITUATIONS = (
    "Tiến độ bình thường",
    "Trượt môn, chuỗi tiên quyết",
    "Tự chọn, chuyên ngành và hướng tốt nghiệp",
    "Sát biên tín chỉ hoặc kỳ cuối",
    "Sở thích phức tạp và yêu cầu xung đột",
)


def _profiles(curricula: Mapping[str, Curriculum], seed: int) -> list[tuple[str, StudentCase]]:
    from tools.rec_eval.cases import boundary_cases, generate_cases

    rng = random.Random(seed)
    generated = generate_cases(dict(curricula), 2, seed)
    boundary = boundary_cases(dict(curricula))
    result = []
    for program in sorted(curricula):
        sample = [c for c in generated if c.program_id == program]
        edges = [c for c in boundary if c.program_id == program]
        rng.shuffle(sample)
        normal = next(c for c in sample if "year_2" in c.tags)
        ordinary = {"pinned": frozenset(), "excluded": frozenset(), "improvement": frozenset()}
        clean = replace(normal, **ordinary)
        prereqs = {
            root
            for row in curricula[program].courses
            for clause in row.prerequisites or ()
            for root in clause
        }
        retry = next((c for c in sample if c.failed & prereqs), None)
        if retry is None:
            retry = next((c for c in edges if "many_failed" in c.tags), normal)
        elective = next(c for c in sample if "year_3" in c.tags)
        near_edge = next((c for c in edges if "final_few_credits" in c.tags), None)
        if near_edge is None:
            near_edge = next(c for c in edges if "regulatory_max" in c.tags)
        chosen = (clean.witness or tuple(sorted(normal.pinned)) or tuple(sorted(prereqs)))[0]
        examples = (
            replace(clean, goal="Em muốn theo tiến độ bình thường và cân đối khối lượng học."),
            replace(
                retry, **ordinary, goal="Em muốn học lại các môn trượt, ưu tiên môn tiên quyết."
            ),
            replace(elective, **ordinary, goal="Em muốn ưu tiên tự chọn đúng định hướng đã chọn."),
            replace(near_edge, goal="Em muốn giữ đúng số tín chỉ đã chọn cho kỳ này."),
            replace(
                clean,
                goal=(
                    f"Em thích học phân tích dữ liệu có thực hành. Em cần học {chosen}, "
                    f"nhưng kỳ này em lại không thể đăng ký {chosen}."
                ),
            ),
        )
        result.extend(zip(_SITUATIONS, examples, strict=True))
    rng.shuffle(result)
    return [
        (situation, replace(case, case_id=f"B-{index:02}", tags=(), witness=None))
        for index, (situation, case) in enumerate(result, 1)
    ]


def create_pack(curricula: Mapping[str, Curriculum], out_dir: Path, seed: int) -> None:
    if len(curricula) != 4:
        raise ValueError("Bộ hồ sơ B cần đủ bốn chương trình đào tạo.")
    profiles = _profiles(curricula, seed)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    inputs = []
    lines = [
        "# Phiếu duyệt bộ hồ sơ B",
        "",
        "Hai người duyệt độc lập dựa trên chương trình đào tạo gốc. Người phân xử tổng hợp "
        "ý kiến sau khi hai người hoàn tất. Ghi mọi tổ hợp chấp nhận được mà anh/chị tìm thấy.",
        "",
    ]
    for situation, case in profiles:
        item = asdict(case)
        item.pop("witness")
        item.pop("tags")
        inputs.append(
            {
                key: sorted(value) if isinstance(value, frozenset) else value
                for key, value in item.items()
            }
        )
        curriculum = curricula[case.program_id]

        def transcript(codes: frozenset[str]) -> str:
            return (
                "; ".join(
                    f"{code} · {curriculum.by_code[code].name} "
                    f"({curriculum.by_code[code].credits} TC)"
                    for code in sorted(codes)
                )
                or "—"
            )

        lines.extend(
            [
                f"## {case.case_id}",
                "",
                f"{situation}. Chương trình `{case.program_id}`.",
                "",
                f"- Chuyên ngành `{case.track_id or '—'}` · "
                f"Hướng tốt nghiệp `{case.path_id or '—'}`",
                f"- Đã đạt · {transcript(case.passed)}",
                f"- Đang học · {transcript(case.in_progress)}",
                f"- Chưa đạt · {transcript(case.failed)}",
                f"- Ghim · {transcript(case.pinned)}",
                f"- Loại khỏi gợi ý · {transcript(case.excluded)}",
                f"- Xin học cải thiện · {transcript(case.improvement)}",
                f"- Mục tiêu {case.target_credits} TC, biên ±{case.credit_tolerance} TC, "
                f"tối đa {case.max_courses} môn, còn {case.remaining_terms or '—'} kỳ, "
                f"kỳ cuối {'có' if case.is_final_term else 'không'}",
                f"- Nguyện vọng · {case.goal}",
                "",
            ]
        )
        for field in (
            "Môn bắt buộc phải có",
            "Môn bị cấm",
            "Khoảng tín chỉ hợp lệ",
            "Các tổ hợp chấp nhận được",
            "Lý do",
            "Người duyệt 1",
            "Người duyệt 2",
            "Người phân xử",
        ):
            lines.append(f"- {field} · ____________________")
        lines.append("")
    ids = [case.case_id for _, case in profiles]
    random.Random(f"split-{seed}").shuffle(ids)
    development, sealed = sorted(ids[:8]), sorted(ids[8:])
    (out_dir / "ho_so.json").write_text(
        json.dumps(inputs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "phieu_duyet.md").write_text("\n".join(lines), encoding="utf-8")
    (out_dir / "tap_phat_trien.json").write_text(
        json.dumps(development, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "tap_niem_phong.json").write_text(
        json.dumps(
            {
                "luu_y": "Giữ kín 12 hồ sơ này. Không sử dụng trong quá trình phát triển.",
                "ma_ho_so": sealed,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
