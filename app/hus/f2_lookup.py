"""Deterministic F2 curriculum course and program lookup with verified citations."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from typing import Any

from app.hus.citations import CitationResolver, citation_line
from app.hus.course_aliases import DEFAULT_MAJOR_ALIASES
from app.hus.program_catalog import (
    UNVERIFIED_NOTE,
    catalog_answer,
    program_review_note,
    render_notes,
)
from app.hus.rag_loader import F2Course, HUSRAGData
from app.hus.text_utils import extract_group_keys, tokens
from app.schemas.hus import F2PrerequisiteStatus, HUSAnswer, HUSCitation, HUSDiagnostic, HUSQuestion

PROGRAM_FIELDS = frozenset(
    {"program_credits", "program_groups", "group_rules", "program_course_count", "program_course_list"}
)
CATALOG_FIELDS = frozenset({"program_course_count", "program_course_list"})
_GROUP_COURSE_LIST_TERMS = (
    "mon nao", "mon hoc nao", "hoc phan nao", "danh sach mon",
    "danh sach hoc phan", "cac mon", "nhung mon", "co nhung mon", "bao gom mon",
    "bao nhieu hoc phan", "bao nhieu mon", "ke ten", "lua chon nao",
)
# Thesis-replacement questions are about the replacement groups, never the thesis course itself (#255).
_GENERIC_TITLE_HEAD = frozenset({"cac", "hai", "nhung", "hoc", "phan", "mon"})
THESIS_ALTERNATIVE_TERMS = ("thay the khoa luan", "thay cho khoa luan")
_DOTTED_GROUP_KEY = re.compile(r"(?<![\w.])([ivx]+(?:\.[0-9]+)+)(?![\w.])", re.IGNORECASE)


_SPELLING = {"ky": "ki", "ly": "li"}  # "kĩ/kỹ", "lí/lý" are both used in titles and questions


@lru_cache(maxsize=16384)  # every course title is normalised again for each phrase looked for in a question
def title_norm(text: str) -> str:
    return " ".join(_SPELLING.get(t, t) for t in tokens(text))


def _full_title(row: dict) -> list[str]:
    title = title_norm(row.get("group_title") or "")
    return [title] if len(title.split()) >= 2 else []


def _title_part_starts(row: dict) -> list[str]:
    """Starts (>= 3 words) of each ';'/','-separated part: "Kiến thức chung; ngoại ngữ B1 chọn 1/7, ..."."""
    starts = []
    for part in re.split(r"[;,]", row.get("group_title") or ""):
        words = title_norm(part).split()
        while words and words[0] in _GENERIC_TITLE_HEAD:  # "Các/Hai học phần ..." names no group
            words = words[1:]
        starts += [" ".join(words[:n]) for n in range(3, len(words) + 1)]
    return starts


def match_group_by_title(question: str, rules: Any) -> dict | None:
    """Group whose full title, else the start of one part of its title, occurs in the question.

    None when absent or ambiguous (several groups tie for the longest match)."""
    asked = f" {title_norm(question)} "
    rules = list(rules)
    for phrases in (_full_title, _title_part_starts):
        hits = [(len(p.split()), row) for row in rules for p in phrases(row) if f" {p} " in asked]
        if hits:
            longest = max(size for size, _ in hits)
            rows = {row["group_key"]: row for size, row in hits if size == longest}
            return next(iter(rows.values())) if len(rows) == 1 else None
    return None


def asked_groups(question: str, rules: Any) -> list[dict]:
    """Groups a question is about: dotted keys (with "X đến Y" ranges), thesis replacements, else one title."""
    rules = list(rules)
    order = [row["group_key"] for row in rules]
    found = list(_DOTTED_GROUP_KEY.finditer(question))
    keys = [m.group(1).upper() for m in found]
    for left, right in zip(found, found[1:], strict=False):
        lo, hi = left.group(1).upper(), right.group(1).upper()
        if tokens(question[left.end():right.start()]) in {("den",), ("toi",)} and lo in order and hi in order:
            keys += order[order.index(lo) : order.index(hi) + 1]
    if keys := [k for k in order if k in keys]:
        return [row for row in rules if row["group_key"] in keys]
    if any(t in f" {title_norm(question)} " for t in THESIS_ALTERNATIVE_TERMS):
        return [row for row in rules if "thay the khoa luan" in title_norm(row.get("group_title") or "")]
    group = match_group_by_title(question, rules)
    return [group] if group else []


def prerequisite_status(course: F2Course) -> F2PrerequisiteStatus:
    """Interpret source rows without inventing missing values or altering review status."""
    raw = [row.get("prerequisite_source_text") for row in course.source_rows]
    variants = {" ".join(v.split()) for v in raw if v and v.strip()}
    parses = {row.get("prerequisite_parse_status") for row in course.source_rows}
    if course.has_prerequisite_conflict or "conflict" in parses or len(variants) > 1:
        return "conflict"
    if not raw or any(not v or not v.strip() for v in raw):
        return "unknown"
    if course.unresolved_prerequisites or parses - {"normalized", "parsed"}:
        return "unresolved"
    return "present"


def _course_name(data: HUSRAGData, code: str, *, major: str, version: str) -> str | None:
    """Release title of a course code: the selected program first, then any program in the release."""
    scopes = [(major, version), *data.program_scopes().values()]
    return next((c.course["course_name"] for m, v in scopes if (c := data.get_f2_course(code, major=m, version=v))), None)


def _with_course_names(text: str, data: HUSRAGData, *, major: str, version: str) -> str:
    """Append the release title after each course code, keeping the source text otherwise verbatim."""
    def named(match: re.Match[str]) -> str:
        name = _course_name(data, match.group(0), major=major, version=version)
        return f"{match.group(0)} ({name})" if name else match.group(0)

    return re.sub(r"\b[A-Z]{3}\d{4}[A-Z]?\b", named, text)


def _prerequisite_lines(text: str, data: HUSRAGData, *, major: str, version: str) -> list[str]:
    """One line per required condition. A cell lists one condition per line; a trailing "/" joins alternatives,
    exactly as the release's prerequisite groups do. "(A\\nB)/\\nC" means both A and B, or C."""
    def named(part: str) -> str:
        return _with_course_names(" ".join(part.split()), data, major=major, version=version)

    if "(" in text:
        joined = re.sub(r"\s*/\s*", " hoặc ", text.strip())
        return [named(re.sub(r"\s*\n\s*", " và ", joined))]
    lines = []
    for condition in re.sub(r"/\s*\n", "/", text).splitlines():
        options = [named(part) for part in condition.split("/") if part.strip()]
        if options:
            lines.append(options[0] if len(options) == 1 else "Một trong các môn: " + " hoặc ".join(options))
    return lines


def _missing(
    data: HUSRAGData,
    request: HUSQuestion,
    message: str,
    *,
    clarify: bool = False,
    diagnostic_code: str | None = None,
) -> HUSAnswer:
    identity = data.release_identity
    diag = (
        HUSDiagnostic(code=diagnostic_code)
        if diagnostic_code
        else (HUSDiagnostic(code="clarification_required") if clarify else None)
    )
    return HUSAnswer(
        reply=message,
        status="needs_clarification" if clarify else "no_information",
        dataset="f2",
        major=request.major,
        version=request.version,
        release_id=identity["release_id"],
        release_sha256=identity["release_sha256"],
        generated_reference_allowed=request.allow_generated_reference,
        diagnostic=diag,
    )


def lookup_f2_course_facts(
    data: HUSRAGData, *, course_code: str, major: str, version: str
) -> dict[str, Any] | None:
    """Return exact structured F2 facts for a scoped course."""
    course = data.get_f2_course(course_code, major=major, version=version)
    if course is None:
        return None
    credits_rows = [r.get("credits_in_source") for r in course.source_rows]
    credits_val = (
        credits_rows[0]
        if credits_rows and all(v is not None for v in credits_rows) and len(set(credits_rows)) == 1
        else course.course.get("credits")
    )
    prereqs_named = []
    for p in course.prerequisites:
        p_code = p.get("prerequisite_course_code") if isinstance(p, dict) else str(p)
        if p_code:
            p_course = data.get_f2_course(p_code, major=major, version=version)
            prereqs_named.append(
                {"course_code": p_code, "course_name": p_course.course.get("course_name") if p_course else None}
            )
    dependent_courses = []
    for scoped in data.f2_courses(major=major, version=version):
        if any(course.course_code in (r.get("prerequisite_source_text") or "") for r in scoped.source_rows):
            dependent_courses.append(
                {"course_code": scoped.course_code, "course_name": scoped.course.get("course_name")}
            )
    return {
        "course_code": course.course_code,
        "course_name": course.course.get("course_name"),
        "credits": credits_val,
        "hours": course.course_metadata.get("values", {}).get("hours"),
        "prerequisites_raw": [r.get("prerequisite_source_text") for r in course.source_rows],
        "prerequisite_groups": list(course.prerequisites),
        "prerequisites_named": prereqs_named,
        "prerequisite_status": prerequisite_status(course),
        "has_prerequisite_conflict": course.has_prerequisite_conflict,
        "unresolved_prerequisites": list(course.unresolved_prerequisites),
        "dependent_courses": dependent_courses,
        "review_status": course.review_status,
    }


def lookup_f2_program_facts(
    data: HUSRAGData,
    *,
    major: str,
    version: str,
    group_key: str | None = None,
    field: str | None = None,
    include_group_courses: bool = False,
) -> dict[str, Any] | None:
    """Return exact structured F2 facts for a scoped program and its knowledge groups."""
    program = data.get_f2_program(major=major, version=version)
    if program is None:
        return None
    groups = list(data.f2_group_rules(major=major, version=version))
    filtered = [g for g in groups if g.get("group_key") == group_key] if group_key else groups
    summary: dict[str, Any] = {
        "program_id": program.get("program_id"),
        "major_name": program.get("major_name"),
        "version": version,
        "credits_required": program.get("credits_required"),
        "source_note": program.get("source_note"),
        "review_status": program.get("catalog_review", {}).get("status"),
    }
    if field in {"program_groups", "group_rules"} or group_key:
        summary["group_rules"] = [
            {
                k: row.get(k)
                for k in (
                    "group_key",
                    "group_title",
                    "source_heading",
                    "group_note",
                    "min_credits_if_selected",
                    "offered_credits",
                )
            }
            for row in filtered
        ]
    if group_key and include_group_courses:
        courses = data.f2_courses_in_group(group_key, major=major, version=version)
        summary["group_courses"] = [
            {
                "course_code": c.course_code,
                "course_name": c.course.get("course_name"),
                "credits": c.course.get("credits"),
                "course_type": c.membership.get("course_type"),
            }
            for c in courses
        ]
    return summary


def resolve_f2_citations(
    data: HUSRAGData,
    resolver: CitationResolver,
    *,
    major: str,
    version: str,
    course_code: str | None = None,
    group_key: str | None = None,
    field: str | None = None,
) -> list[HUSCitation]:
    """Build verified F2 PDF or canonical JSON-pointer citations."""
    if course_code:
        course = data.get_f2_course(course_code, major=major, version=version)
        if course is not None:
            return [
                resolver.course_row(course, row, idx, json.dumps(row, ensure_ascii=False))
                for idx, row in enumerate(course.source_rows, 1)
            ]
    program = data.get_f2_program(major=major, version=version)
    if program is None:
        return []
    if field in {"program_groups", "group_rules"} or group_key:
        rows = list(data.f2_group_rules(major=major, version=version))
        if group_key:
            rows = [r for r in rows if r.get("group_key") == group_key]
        return [
            resolver.program_record(
                row,
                {k: row.get(k) for k in ("group_key", "group_title", "min_credits_if_selected", "offered_credits")},
                idx,
            )
            for idx, row in enumerate(rows, 1)
        ]
    source_note = program.get("source_note", "")
    for pdf_name, pdf_info in resolver.pdfs.items():
        if pdf_name in source_note:
            base = {
                "citation_id": "1",
                "dataset": "f2",
                "label": pdf_name,
                "source_id": f"canonical_f2:{pdf_name}",
                "source_url": None,
                "quote": f"Quyết định ban hành CTĐT ngành {program.get('major_name', '')} ({program.get('credits_required', '')} tín chỉ)",
                "locator": {"evidence_path": f"docs/pdf/{pdf_name}"},
                "review_status": program.get("catalog_review", {}).get("status", "draft_unverified"),
                "content_origin": "structured_source_draft",
                "metadata": {"program_id": program.get("program_id"), **resolver.release_identity},
            }
            return [resolver._file(base, pdf_info.get("sha256"), "pdf", [1], "Quyết định ban hành CTĐT chính thức (PDF).")]
    return [resolver.program_record(program, {"credits_required": program.get("credits_required")}, 1)]


class _CatalogAdapter:
    """Minimal adapter expected by program_catalog.catalog_answer."""

    def __init__(self, data: HUSRAGData, resolver: CitationResolver):
        self.data = data
        self.citation_resolver = resolver

    def _missing(self, request, _dataset, message, *, clarify=False, diagnostic_code=None):
        return _missing(self.data, request, message, clarify=clarify, diagnostic_code=diagnostic_code)


def _with_release(data: HUSRAGData, request: HUSQuestion, answer: HUSAnswer) -> HUSAnswer:
    identity = data.release_identity
    return answer.model_copy(
        update={
            "release_id": identity["release_id"],
            "release_sha256": identity["release_sha256"],
            "generated_reference_allowed": request.allow_generated_reference,
        }
    )


def build_f2_extractive_answer(
    data: HUSRAGData,
    resolver: CitationResolver,
    request: HUSQuestion,
    *,
    course_code: str | None,
    field: str,
    group_key: str | None = None,
) -> HUSAnswer:
    """Render a deterministic, verified F2 answer (used both directly and as LLM fallback)."""
    version = request.version or next((v for m, v in data.program_scopes().values() if m == request.major), None)
    scoped_req = request.model_copy(update={"version": version}) if version != request.version else request
    if not version:
        return _missing(data, scoped_req, "Cần phiên bản chương trình cho câu hỏi dữ kiện F2.", clarify=True)

    if field in PROGRAM_FIELDS or group_key is not None:
        program = data.get_f2_program(major=scoped_req.major, version=version)
        if program is None:
            return _missing(data, scoped_req, "Chưa có dữ liệu chương trình cho ngành và phiên bản đã chọn.")
        key = group_key or next(iter(extract_group_keys(scoped_req.question)), None)
        if key and field in CATALOG_FIELDS:
            field = "group_rules"
        if field in CATALOG_FIELDS:
            return _with_release(
                data,
                scoped_req,
                catalog_answer(_CatalogAdapter(data, resolver), scoped_req, program, field, DEFAULT_MAJOR_ALIASES),
            )
        warnings = [
            program_review_note(program),
            "Chỉ mô tả theo nguồn; không kết luận đủ điều kiện tốt nghiệp hoặc đăng ký học phần.",
        ]
        if field == "program_credits":
            if program["credits_required"] is None:
                return _missing(data, scoped_req, "Nguồn chưa ghi tổng tín chỉ yêu cầu của chương trình.")
            value: Any = {"credits_required": program["credits_required"]}
            records, values = [program], [{**value, "note": program.get("source_note")}]
            rendered = (
                f"- **Tổng tín chỉ yêu cầu:** {value['credits_required']} tín chỉ [1]\n"
                f"- **Ghi chú nguồn:** {program.get('source_note') or 'chưa ghi'}"
            )
        else:
            records = list(data.f2_group_rules(major=scoped_req.major, version=version))
            if field == "group_rules":
                if not key:
                    return _missing(data, scoped_req, "Cần mã nhóm, ví dụ II hoặc V.2.1; có thể hỏi danh sách các nhóm trước.", clarify=True)
                asked = [row["group_key"] for row in asked_groups(scoped_req.question, records)]
                records = [row for row in records if row["group_key"] in (asked if key in asked else [key])]
            if not records:
                return _missing(
                    data,
                    scoped_req,
                    "Không có nhóm này trong ngành và phiên bản đã chọn.",
                    diagnostic_code="evidence_unavailable",
                )
            values = [
                {k: row.get(k) for k in ("group_key", "group_title", "source_heading", "group_note", "min_credits_if_selected", "offered_credits")}
                for row in records
            ]
            value = values[0] if field == "group_rules" and len(values) == 1 else values
            shown = lambda n: "chưa ghi" if n is None else f"{n} tín chỉ"  # noqa: E731
            rendered = "\n\n".join(
                f"Nhóm {row['group_key']} — {row['group_title']} [{i}]\n"
                f"Tín chỉ tối thiểu nếu chọn: {shown(row['min_credits_if_selected'])}. "
                f"Tín chỉ được liệt kê: {shown(row['offered_credits'])}.\n"
                f"Ghi chú nguồn: {row['group_note'] or 'chưa ghi'}."
                for i, row in enumerate(values, 1)
            )
            norm_q = " ".join(tokens(scoped_req.question))
            if field == "group_rules" and key and any(f" {t} " in f" {norm_q} " for t in _GROUP_COURSE_LIST_TERMS):
                for group in values:
                    courses = data.f2_courses_in_group(group["group_key"], major=scoped_req.major, version=version)
                    if not courses:
                        continue
                    lines = [
                        f"- **{c.course_code}** — {c.course.get('course_name') or c.course_code} ({shown(c.course.get('credits'))}"
                        + ("; tự chọn)" if c.membership.get("course_type") == "elective" else ")")
                        for c in courses
                    ]
                    rendered += (
                        f"\n\n**Danh sách học phần thuộc nhóm: {group['group_key']}** ({len(courses)} học phần)\n"
                        + "\n".join(lines)
                    )
                    group["course_count"] = len(courses)
                    group["courses"] = [
                        {
                            "course_code": c.course_code,
                            "course_name": c.course.get("course_name"),
                            "credits": c.course.get("credits"),
                            "course_type": c.membership.get("course_type"),
                        }
                        for c in courses
                    ]
            mins = [row["min_credits_if_selected"] for row in values]
            if field == "group_rules" and len(values) > 1 and "tong" in norm_q.split() and None not in mins:
                # Only the groups the student named are added, each shown above with its own source (#255).
                rendered += f"\n\n**Tổng tín chỉ tối thiểu của {len(values)} nhóm:** {' + '.join(map(str, mins))} = **{sum(mins)} tín chỉ**"
            warnings.append("Các nhóm cha/con và số liệu khác nhau được giữ riêng; không cộng hoặc tự sửa số liệu.")
        citations = [resolver.program_record(r, v, i) for i, (r, v) in enumerate(zip(records, values, strict=True), 1)]
        facts = {
            "program_id": program["program_id"],
            "scope": program["scope"],
            "field": field,
            "value": value,
            "review_status": program["catalog_review"]["status"],
            "catalog_review": program["catalog_review"],
        }
        reply = "\n\n".join([f"### {program['major_name']} ({version})\n{rendered}", *render_notes(warnings), *(citation_line(c) for c in citations)])
        return _with_release(
            data,
            scoped_req,
            HUSAnswer(
                reply=reply,
                status="answered",
                dataset="f2",
                major=scoped_req.major,
                version=version,
                facts=facts,
                warnings=warnings,
                citations=citations,
            ),
        )

    if not course_code:
        return _missing(data, scoped_req, "Cần mã học phần và phiên bản chương trình.", clarify=True)
    course = data.get_f2_course(course_code, major=scoped_req.major, version=version)
    if course is None:
        return _missing(
            data,
            scoped_req,
            "Không có môn này trong ngành và phiên bản đã chọn.",
            diagnostic_code="evidence_unavailable",
        )
    p_status = prerequisite_status(course)
    raw_credits = [r.get("credits_in_source") for r in course.source_rows]
    credits_val = raw_credits[0] if raw_credits and all(v is not None for v in raw_credits) and len(set(raw_credits)) == 1 else course.course.get("credits")
    values_map = {
        "name": course.course.get("course_name"),
        "credits": credits_val,
        "prerequisites": [r.get("prerequisite_source_text") for r in course.source_rows],
        "hours": course.course_metadata.get("values", {}).get("hours"),
        "course_info": {"course_name": course.course.get("course_name"), "credits": credits_val},
    }
    dependents = sorted(
        (c for c in data.f2_courses(major=scoped_req.major, version=version)
         if any(p.get("prerequisite_course_code") == course_code for p in c.prerequisites)),
        key=lambda c: c.course_code,
    ) if field == "dependents" else []
    values_map["dependents"] = [c.course_code for c in dependents]
    values_map["credits_and_prerequisites"] = {
        "credits": credits_val, "prerequisites": values_map["prerequisites"],
    }
    target_field = field if field in values_map else "course_info"
    val = values_map[target_field]
    if val is None:
        return _missing(
            data,
            scoped_req,
            "Trường dữ liệu được hỏi chưa có thông tin nguồn.",
            diagnostic_code="evidence_unavailable",
        )
    citations = resolve_f2_citations(data, resolver, major=scoped_req.major, version=version, course_code=course_code)
    for dep in dependents:  # each "X requires this course" fact lives in X's own source row
        citations += [c for c in resolve_f2_citations(data, resolver, major=scoped_req.major, version=version,
                                                      course_code=dep.course_code) if c not in citations]
    credits_text = f"{credits_val} tín chỉ" if credits_val is not None else "chưa rõ từ nguồn"
    refs = "".join(f" [{i}]" for i in range(1, len(course.source_rows) + 1))
    credits_line = f"- **Số tín chỉ:** {credits_text}{refs}"
    if target_field in {"prerequisites", "credits_and_prerequisites"}:
        if p_status == "unknown":
            body = [f"- **Tiên quyết:** Chưa rõ từ nguồn (ô tiên quyết trống, chưa kết luận là không có tiên quyết){refs}"]
        else:
            # Identical source rows are one statement with several sources; different ones stay apart.
            by_text: dict[tuple[str, ...], list[int]] = {}
            for i, text in enumerate(values_map["prerequisites"], 1):
                conditions = _prerequisite_lines(text or "", data, major=scoped_req.major, version=version)
                by_text.setdefault(tuple(conditions), []).append(i)
            body = []
            for conditions, rows in by_text.items():
                cited = "".join(f" [{i}]" for i in rows)
                title = "Tiên quyết" if len(by_text) == 1 else "Tiên quyết theo dòng nguồn " + ", ".join(map(str, rows))
                if len(conditions) == 1:
                    body.append(f"- **{title}:** {conditions[0]}{cited}")
                elif conditions:
                    body.append(f"- **{title}** (cần đủ {len(conditions)} điều kiện){cited}")
                    body += [f"  - {condition}" for condition in conditions]
                else:
                    body.append(f"- **{title}:** Dòng nguồn không ghi điều kiện tiên quyết{cited}")
        if target_field == "credits_and_prerequisites":
            body.insert(0, credits_line)
    elif target_field == "credits":
        body = [credits_line]
    elif target_field == "dependents":
        body = ["**Các học phần có điều kiện tiên quyết là môn này:**" if dependents
                else "Không có học phần nào trong chương trình ghi môn này là tiên quyết."]
        body += [f"- **{c.course_code}** — {c.course['course_name']}" for c in dependents]
    elif target_field == "course_info":
        body = [f"- **Tên học phần:** {val['course_name']}{refs}", credits_line]
    elif target_field == "hours" and isinstance(val, dict):
        body = [f"- **Số giờ theo nguồn:** {json.dumps(val, ensure_ascii=False)}{refs}"]
    else:
        title = "Số giờ theo nguồn" if target_field == "hours" else "Tên học phần"
        body = [f"- **{title}:** {val}{refs}"]
    warnings = [
        "Trạng thái: verified theo sign-off cấp dự án đã ghi trong nguồn; không phải chứng nhận của trường."
        if course.review_status == "verified"
        else UNVERIFIED_NOTE
    ]
    if p_status == "conflict":
        warnings.append("Có mâu thuẫn điều kiện tiên quyết giữa các dòng nguồn; chưa kết luận điều kiện đúng.")
    if course.unresolved_prerequisites:
        warnings.append(
            f"{', '.join(course.unresolved_prerequisites)} không có trong danh mục môn của ngành đang chọn; "
            "hãy hỏi Khoa nếu bạn định dùng để xét tiên quyết."
        )
    facts = {
        "course_code": course_code,
        "course_name": course.course["course_name"],
        "field": target_field,
        "value": val,
        "review_status": course.review_status,
        "prerequisite_status": p_status,
        "has_prerequisite_conflict": course.has_prerequisite_conflict,
        "unresolved_prerequisites": list(course.unresolved_prerequisites),
        "prerequisite_groups": list(course.prerequisites),
    }
    reply = "\n\n".join(
        ["\n".join([f"### {course_code} — {course.course['course_name']} ({version})", *body]), *render_notes(warnings), *(citation_line(c) for c in citations)]
    )
    return _with_release(
        data,
        scoped_req,
        HUSAnswer(
            reply=reply,
            status="answered",
            dataset="f2",
            major=scoped_req.major,
            version=version,
            facts=facts,
            citations=citations,
            warnings=warnings,
        ),
    )
