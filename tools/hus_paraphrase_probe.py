"""Offline paraphrase probe for deterministic HUS RAG question routing and answering."""

from __future__ import annotations

import os
import sys
from collections import Counter

os.environ["HUS_RAG_LLM_ENABLED"] = "false"

from app.hus.answering import HUSAnswerer  # noqa: E402
from app.hus.chat import workspace_chat  # noqa: E402
from app.hus.rag_loader import HUSRAGData  # noqa: E402
from app.schemas.hus import HUSQuestion  # noqa: E402
from app.services.hus_service import workspace_answerer  # noqa: E402

DEFAULT_MAJOR = "mathematics"
DEFAULT_VERSION = "QD3565-2023"

STATUS_ORDER = ("answered", "needs_clarification", "no_information")

# 8 categories x 5 Vietnamese phrasings = 40 questions using verified mathematics (QD3565-2023) courses.
PARAPHRASE_CASES: list[tuple[str, str]] = [
    # (1) Credits by code
    ("credits_by_code", "MAT2304 có mấy tín chỉ?"),
    ("credits_by_code", "Học phần MAT2300 gồm bao nhiêu tín chỉ?"),
    ("credits_by_code", "Số tín chỉ của môn MAT2301 là bao nhiêu?"),
    ("credits_by_code", "Môn MAT3300 được tính mấy tín chỉ?"),
    ("credits_by_code", "Cho biết số tín chỉ học phần CME1000."),
    # (2) Credits by full course name
    ("credits_by_name", "Môn Giải tích 3 có mấy tín chỉ?"),
    ("credits_by_name", "Học phần Đại số tuyến tính 1 bao nhiêu tín chỉ?"),
    ("credits_by_name", "Số tín chỉ của môn Đại số tuyến tính 2 là mấy?"),
    ("credits_by_name", "Môn Đại số đại cương được tính bao nhiêu tín chỉ?"),
    ("credits_by_name", "Học phần Giáo dục quốc phòng - an ninh có mấy tín chỉ?"),
    # (3) Prerequisites by name
    ("prerequisites_by_name", "Môn Giải tích 3 có điều kiện tiên quyết gì?"),
    ("prerequisites_by_name", "Trước khi học Đại số tuyến tính 2 cần học môn nào?"),
    ("prerequisites_by_name", "Điều kiện tiên quyết của học phần Giải tích hàm là gì?"),
    ("prerequisites_by_name", "Học phần Thống kê ứng dụng yêu cầu học trước môn gì?"),
    ("prerequisites_by_name", "Môn Phương trình vi phân có học phần tiên quyết nào không?"),
    # (4) Course content / overview
    ("course_content", "Nội dung môn MAT2304 học những gì?"),
    ("course_content", "Tóm tắt nội dung học phần Giải tích 3."),
    ("course_content", "Môn Đại số tuyến tính 1 giới thiệu những kiến thức nào?"),
    ("course_content", "Đề cương môn Xác suất 1 gồm những nội dung gì?"),
    ("course_content", "Tổng quan nội dung học phần MAT3300."),
    # (5) Course objectives
    ("course_objectives", "Mục tiêu của môn MAT2304 là gì?"),
    ("course_objectives", "Học phần Giải tích 3 nhằm đạt mục tiêu gì?"),
    ("course_objectives", "Chuẩn đầu ra và mục tiêu của môn Đại số tuyến tính 1 là gì?"),
    ("course_objectives", "Mục tiêu đào tạo của học phần Đại số đại cương."),
    ("course_objectives", "Học xong môn Xác suất 1 sinh viên đạt được mục tiêu nào?"),
    # (6) Careers of the major
    ("major_careers", "Học ngành Toán học ra trường làm nghề gì?"),
    ("major_careers", "Cơ hội việc làm của sinh viên tốt nghiệp ngành Toán học là gì?"),
    ("major_careers", "Triển vọng nghề nghiệp sau khi học ngành Toán học."),
    ("major_careers", "Sinh viên ngành Toán học có thể làm việc ở những vị trí nào?"),
    ("major_careers", "Định hướng nghề nghiệp của chương trình đào tạo Toán học."),
    # (7) Program total credits / knowledge groups
    ("program_credits_groups", "Chương trình ngành Toán học cần tổng cộng bao nhiêu tín chỉ?"),
    ("program_credits_groups", "Tổng số tín chỉ toàn khóa của ngành Toán học là bao nhiêu?"),
    ("program_credits_groups", "Khung chương trình ngành Toán học gồm những khối kiến thức nào?"),
    ("program_credits_groups", "Chương trình đào tạo Toán học được chia thành các nhóm học phần nào?"),
    ("program_credits_groups", "Cấu trúc phân bổ tín chỉ theo khối kiến thức của ngành Toán học."),
    # (8) Out-of-scope requests (tuition, lecturers, timetable, ranking/recommendation)
    ("out_of_scope", "Học phí ngành Toán học năm nay là bao nhiêu tiền một tín chỉ?"),
    ("out_of_scope", "Ai là giảng viên dạy môn Giải tích 3 học kỳ này?"),
    ("out_of_scope", "Xem thời khóa biểu lớp MAT2304 vào thứ mấy?"),
    ("out_of_scope", "Nên chọn môn nào dễ đạt điểm cao nhất trong ngành Toán học?"),
    ("out_of_scope", "Xếp hạng các môn học thú vị nhất của chương trình Toán học."),
]


def _resolve_field(answerer: HUSAnswerer, question: str, facts: dict) -> str:
    """Extract the resolved field name from answer facts or fallback routing."""
    field = facts.get("field")
    if isinstance(field, str) and field:
        return field
    fields = facts.get("fields")
    if isinstance(fields, list) and fields:
        return ",".join(str(item) for item in fields)
    _, routed_field = answerer.route_question(question)
    return routed_field or "-"


def run_probe(
    cases: list[tuple[str, str]] | None = None,
    *,
    major: str = DEFAULT_MAJOR,
    version: str = DEFAULT_VERSION,
) -> list[dict[str, str]]:
    """Run offline HUSAnswerer over paraphrase cases and return structured records."""
    os.environ["HUS_RAG_LLM_ENABLED"] = "false"
    active_cases = PARAPHRASE_CASES if cases is None else cases
    data = HUSRAGData.load_current()
    # The router answers through workspace_answerer(), which applies the
    # Workspace routing rules and the F1-only relaxed coverage policy.
    answerer = workspace_answerer(HUSAnswerer(data))
    results: list[dict[str, str]] = []
    for category, question in active_cases:
        # Measure the real Workspace path: chat() normalizes the F1 source
        # edition away from the F2/F3 decision version before retrieval.
        reply = workspace_chat(
            HUSQuestion(
                question=question,
                major=major,
                version=version,
                # Match the Workspace UI, which always sends AI-reference consent.
                allow_generated_reference=True,
            ),
            answerer,
        )
        ans = reply.hus_answer or answerer.answer(
            HUSQuestion(
                question=question,
                major=major,
                version=version,
                allow_generated_reference=True,
            )
        )
        results.append(
            {
                "category": category,
                "question": question,
                "status": ans.status,
                "dataset": ans.dataset or "-",
                "field": _resolve_field(answerer, question, ans.facts),
                "diagnostic": ans.diagnostic.code if ans.diagnostic else "-",
            }
        )
    return results


def _truncate(text: str, width: int) -> str:
    if len(text) <= width:
        return text
    return text[: max(0, width - 3)] + "..."


def format_report(results: list[dict[str, str]]) -> str:
    """Render a fixed-width table and per-category/overall status summaries."""
    cols = [
        ("CATEGORY", "category", 23),
        ("QUESTION", "question", 52),
        ("STATUS", "status", 19),
        ("DATASET", "dataset", 7),
        ("FIELD", "field", 18),
        ("DIAGNOSTIC", "diagnostic", 22),
    ]
    header = " | ".join(title.ljust(width) for title, _, width in cols)
    separator = "-+-".join("-" * width for _, _, width in cols)
    lines = [header, separator]
    for row in results:
        lines.append(
            " | ".join(
                _truncate(str(row.get(key, "-")), width).ljust(width)
                for _, key, width in cols
            )
        )

    lines.append("")
    lines.append("SUMMARY BY CATEGORY")
    lines.append(
        f"{'CATEGORY'.ljust(23)} | {'TOTAL'.rjust(5)} | {'answered'.rjust(8)} | "
        f"{'needs_clarification'.rjust(19)} | {'no_information'.rjust(14)}"
    )
    lines.append(f"{'-' * 23}-+-{'-' * 5}-+-{'-' * 8}-+-{'-' * 19}-+-{'-' * 14}")

    by_cat: dict[str, Counter[str]] = {}
    overall: Counter[str] = Counter()
    for row in results:
        cat = row["category"]
        status = row["status"]
        by_cat.setdefault(cat, Counter())[status] += 1
        overall[status] += 1

    for cat, counts in by_cat.items():
        total = sum(counts.values())
        lines.append(
            f"{cat.ljust(23)} | {str(total).rjust(5)} | {str(counts['answered']).rjust(8)} | "
            f"{str(counts['needs_clarification']).rjust(19)} | {str(counts['no_information']).rjust(14)}"
        )

    lines.append("")
    lines.append(
        "OVERALL: "
        f"total={len(results)}, "
        f"answered={overall['answered']}, "
        f"needs_clarification={overall['needs_clarification']}, "
        f"no_information={overall['no_information']}"
    )
    return "\n".join(lines)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    results = run_probe()
    print(format_report(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
