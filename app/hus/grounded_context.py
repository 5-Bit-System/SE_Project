"""Retrieve-first scoped evidence and verified citation assembly for grounded_rag.

All data access is strictly confined to the user-selected major (and curriculum
version / F3 consent). No phrasing regexes reject questions before the model, and
no F3 text is ever loaded into context when allow_generated_reference is False.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any

from app.hus.answer_support import F3_CONTENT_EQUIVALENTS
from app.hus.answering import (
    MAJOR_NAMES,
    _f2_course_names,
    prerequisite_status,
)
from app.hus.citations import citation_line
from app.hus.diagnostics import MAJOR_LABELS
from app.hus.focused import source_id as chunk_source_id
from app.hus.question_routing import (
    PROGRAM_FIELDS,
    question_group_keys,
    question_intent,
    requested_program_fields,
    requested_program_variants,
    requested_text,
)
from app.hus.rag_loader import F2Course, RAGChunk
from app.hus.release_text import display_text
from app.hus.retrieval import COURSE_CODE, STOP_WORDS, RetrievalHit, _body, _tokens
from app.schemas.hus import (
    HUSAnswer,
    HUSCitation,
    HUSDiagnostic,
    HUSQuestion,
    HUSSourceChoice,
)

# Stop words for weak candidate ranking. Title confirmation keeps every word.
_GENERIC_QUERY_WORDS = frozenset(
    "mon hoc phan ma so ten tin chi tc gio tiet tien quyet dieu kien "
    "noi dung muc tieu chu de cua trong nganh chuong trinh ctdt la gi "
    "co bao nhieu may nao nhung cac va hay hoac theo ve cho em minh toi "
    "biet hoi xem can phai truoc khi sau neu".split()
)
_COURSE_TITLE_PREFIXES = (
    "nhap mon ", "nguyen li ", "nguyen ly ", "introduction to ", "principles of ",
)
_COURSE_TITLE_ALIASES = {"hoc may": "may hoc"}
_STUDY_QUANTITY = re.compile(r"\bh[ọo]c\s+(?:mấy|may(?=\s+(?:gi[ờo]|ti[ếe]t|t[íi]n|tc)\b))\b")
_COURSE_REFERENCE = re.compile(r"\b(?:mon|hoc phan) (?:nay|do|day|ay|truoc)\b")
_F3_TOPIC_ALIASES = {
    "phep noi": (
        "join",
        "noi hai bang",
        "noi cac bang",
        "ghep hai bang",
        "ghep cac bang",
        "ket hop hai bang",
        "ket hop cac ban ghi tu hai bang",
    ),
}
_F1_SIGNAL_RE = re.compile(
    r"\b(?:gioi thieu|muc tieu(?: chung| dao tao| nganh| chuong trinh)?|chuan dau ra|"
    r"nghe nghiep|viec lam|co hoi|ra truong|hoc tiep|cao hoc|thac si|tien si|sau dai hoc|"
    r"vua lam vua hoc|tu xa|he chuan|he tai nang|he tien tien|chat luong cao|clc|"
    r"career|careers|overview)\b"
)
_F3_SIGNAL_RE = re.compile(
    r"\b(?:noi dung|chu de|tom tat|giai thich|khai niem|phan biet|muc tieu|"
    r"topic|topics|content|contents|syllabus|summary|summarize|covered)\b"
)
_F2_COURSE_ATTR_RE = re.compile(
    r"\b(?:tin chi|tc|may tin|bao nhieu tin|tien quyet|hoc truoc|hoan thanh|"
    r"gio|tiet|ly thuyet|thuc hanh|tu hoc|tieng anh|tieng viet|ten day du|ten goi|"
    r"viet nhu the nao|ma mon|ma hoc phan|ma la gi|loai hoc phan|nhom hoc phan|full info|"
    r"credit|credits|hour|hours|prerequisite|prerequisites|english name|code)\b"
)
_GUARD_BYPASS_TERMS = re.compile(
    r"\b(?:grounded_rag_v1|allow_generated_reference|api_key|update|select|delete|insert|"
    r"bang diem|lich thi|co van)\b"
)


@dataclass(frozen=True)
class GroundedChunkItem:
    ref_id: str
    hit: RetrievalHit
    source_id: str
    scope_key: tuple[str, str | None, str, str]


@dataclass(frozen=True)
class GroundedEvidenceContext:
    request: HUSQuestion
    curriculum_version: str | None
    active_course_code: str | None
    active_course_has_f3_profile: bool | None
    program: dict[str, Any] | None
    group_records: dict[str, dict[str, Any]]
    requested_group_keys: frozenset[str]
    all_courses: dict[str, F2Course]
    candidate_courses: dict[str, F2Course]
    identified_course_codes: frozenset[str]
    course_payloads: dict[str, dict[str, Any]]
    chunks: dict[str, GroundedChunkItem]
    f3_topic_evidence: dict[str, tuple[str, ...]]
    f1_choices: tuple[HUSSourceChoice, ...]
    unmatched_codes: tuple[dict[str, Any], ...]
    f3_locked_courses: tuple[str, ...]
    has_locked_f3_hits: bool
    wire_payload: dict[str, Any]


def _resolve_curriculum_version(request: HUSQuestion, answerer) -> str | None:
    valid = {version for major, version in answerer.programs.values() if major == request.major}
    if request.version in valid:
        return request.version
    return sorted(valid)[0] if len(valid) == 1 else None


def _requested_group_keys(request: HUSQuestion, records: dict[str, dict[str, Any]]) -> frozenset[str]:
    keys = question_group_keys(request.question)
    if request.group_key:
        keys.add(request.group_key)
    if request.dataset not in {"auto", "f2"}:
        return frozenset(keys)

    text = requested_text(request.question)
    names_by_span: dict[tuple[int, int], set[str]] = {}
    for key, record in records.items():
        title = " ".join(_tokens(record["group_title"]))
        if title:
            for match in re.finditer(r"\b" + re.escape(title) + r"\b", text):
                names_by_span.setdefault(match.span(), set()).add(key)

    # A specific title can overlap a shorter title from the same curriculum.
    matched_spans: list[tuple[int, int]] = []
    for start, end in sorted(names_by_span, key=lambda span: (span[0] - span[1], span[0])):
        if any(start < right and left < end for left, right in matched_spans):
            continue
        keys.update(names_by_span[start, end])
        matched_spans.append((start, end))
    return frozenset(keys)


def _score_course(course: F2Course, q_norm: str, q_words: tuple[str, ...]) -> int:
    score = 0
    for alias in _f2_course_names(course):
        if alias and f" {alias} " in f" {q_norm} ":
            score = max(score, 100 + len(alias))
    meaningful_q = [w for w in q_words if w not in _GENERIC_QUERY_WORDS and len(w) >= 2]
    if not meaningful_q:
        return score
    title_words = [w for w in _tokens(course.course["course_name"]) if w not in _GENERIC_QUERY_WORDS]
    en_meta = course.course_metadata.get("values", {}) if isinstance(course.course_metadata, dict) else {}
    if isinstance(en_meta.get("name_en"), str):
        title_words.extend(w for w in _tokens(en_meta["name_en"]) if w not in _GENERIC_QUERY_WORDS)
    if not title_words:
        return score
    matched = 0
    for qw in meaningful_q:
        if qw in title_words:
            matched += 12
        elif len(qw) >= 4 and any(
            len(tw) >= 4 and SequenceMatcher(None, qw, tw).ratio() >= 0.84 for tw in title_words
        ):
            matched += 9
    if matched:
        # Reward covering most of a course's distinctive title words.
        distinct = len(set(title_words))
        coverage_bonus = 20 if distinct and matched >= distinct * 9 else 0
        score = max(score, matched + coverage_bonus)
    return score


def _course_title_forms(course: F2Course) -> set[tuple[str, ...]]:
    names = _f2_course_names(course) - {""}
    forms = {tuple(name.split()) for name in names}
    for name in names:
        core = next((name.removeprefix(prefix) for prefix in _COURSE_TITLE_PREFIXES if name.startswith(prefix)), name)
        core = tuple(re.split(r" (?:va|and) ", core, maxsplit=1)[0].split())
        if len(core) >= 3:
            forms.add(core)
        if alias := _COURSE_TITLE_ALIASES.get(name):
            forms.add(tuple(alias.split()))
    return forms


def _is_title_typo(title: tuple[str, ...], phrase: tuple[str, ...]) -> bool:
    changes = [(word, typed) for word, typed in zip(title, phrase, strict=True) if word != typed]
    if len(changes) != 1:
        return False
    word, typed = changes[0]
    if not (word.isalpha() and typed.isalpha()):
        return False
    if len(title) == 1:
        return min(len(word), len(typed)) >= 7 and SequenceMatcher(None, word, typed).ratio() >= 0.82
    if len(title) >= 3 and len(word) == len(typed) == 3:
        return sum(left != right for left, right in zip(word, typed, strict=True)) == 1
    return min(len(word), len(typed)) >= 4 and SequenceMatcher(None, word, typed).ratio() >= 0.84


def _identified_title_codes(
    courses: dict[str, F2Course], words: tuple[str, ...], *, allow_typos: bool,
) -> list[str]:
    matches: dict[tuple[bool, int, int], set[str]] = {}
    for code, course in courses.items():
        for title in _course_title_forms(course):
            for start in range(len(words) - len(title) + 1):
                end = start + len(title)
                phrase = words[start:end]
                exact = phrase == title
                if exact or (allow_typos and _is_title_typo(title, phrase)):
                    matches.setdefault((exact, start, end), set()).add(code)

    # Prefer exact and more specific overlapping mentions. Ambiguous spans
    # still occupy their position so a weaker match cannot decide the course.
    occupied: set[int] = set()
    identified: list[str] = []
    for exact, start, end in sorted(matches, key=lambda span: (not span[0], span[1] - span[2], span[1])):
        positions = range(start, end)
        if occupied.isdisjoint(positions):
            occupied.update(positions)
            codes = matches[exact, start, end]
            if len(codes) == 1:
                identified.extend(codes)
    return list(dict.fromkeys(identified))


def _f3_topic_terms(q_words: tuple[str, ...]) -> set[str]:
    text = f" {' '.join(q_words)} "
    topics = {
        topic for topic in set(F3_CONTENT_EQUIVALENTS.values())
        if any(f" {phrase} " in text for phrase in (topic, *_F3_TOPIC_ALIASES.get(topic, ())))
    }
    for description, topic in F3_CONTENT_EQUIVALENTS.items():
        words = description.split()
        if topic in topics:
            continue
        terms = set(words) - STOP_WORDS - {"theo"}
        window = len(words) + 6
        if any(terms.issubset(q_words[start:start + window]) for start in range(len(q_words))):
            topics.add(topic)
    word_set = set(q_words)
    if (
        "phep noi" not in topics
        and "bang" in word_set
        and word_set & {"hai", "cac"}
        and word_set & {"cot", "khoa"}
        and (word_set & {"noi", "ghep"} or {"ket", "hop"} <= word_set)
    ):
        topics.add("phep noi")
    return topics


def _f3_title(chunk: RAGChunk) -> str:
    heading = _body(chunk).partition("\n")[0]
    return " " + " ".join(_tokens(heading)) + " "


def _f3_topic_hits(request: HUSQuestion, answerer, version: str,
                   topics: set[str], course_codes: list[str]) -> list[RetrievalHit]:
    if not topics:
        return []
    hits = []
    for chunk in answerer.data.chunks(
        "f3", major=request.major, version=version, field="content", allow_generated=True,
    ):
        if course_codes and chunk.metadata.get("course_code") not in course_codes:
            continue
        title = _f3_title(chunk)
        if any(f" {topic} " in title for topic in topics):
            hits.append(RetrievalHit(chunk, 0.0, ()))
            if len(hits) == 2:
                break
    return hits


def _serialize_course(course: F2Course, answerer, program_scope: dict[str, Any] | None) -> dict[str, Any]:
    resolver = answerer.citation_resolver
    name_en_res = resolver.course_metadata(course, "name_en", program_scope=program_scope)
    hours_res = resolver.course_metadata(course, "hours", program_scope=program_scope)
    raw_credits = [r.get("credits_in_source") for r in course.source_rows]
    credits = raw_credits[0] if raw_credits and all(v == raw_credits[0] for v in raw_credits) else None
    return {
        "course_code": course.course_code,
        "course_name": course.course["course_name"],
        "name_en": name_en_res[0] if name_en_res is not None else None,
        "credits": credits,
        "hours": hours_res[0] if hours_res is not None else None,
        "course_group": course.membership.get("course_group"),
        "course_type": course.membership.get("course_type"),
        "prerequisite_status": prerequisite_status(course),
        "prerequisite_source_rows": [r.get("prerequisite_source_text") for r in course.source_rows],
        "unresolved_prerequisites": list(course.unresolved_prerequisites),
        "review_status": course.review_status,
    }


def _f1_choices_from_chunks(chunks) -> tuple[HUSSourceChoice, ...]:
    groups: dict[tuple[str, str | None, str, str], HUSSourceChoice] = {}
    for chunk in chunks:
        meta = chunk.metadata
        sid = chunk_source_id(chunk)
        key = (chunk.version, meta.get("program_variant"), sid, meta["review_status"])
        if key not in groups:
            groups[key] = HUSSourceChoice(
                source_id=sid,
                version=chunk.version,
                program_variant=meta.get("program_variant"),
                label=meta.get("citation", {}).get("title") or meta.get("title") or sid,
                review_status=meta["review_status"],
            )
    return tuple(sorted(groups.values(), key=lambda c: (
        c.version, c.program_variant or "", c.source_id, c.review_status,
    )))


def build_grounded_context(
    request: HUSQuestion,
    answerer,
    *,
    active_course_code: str | None = None,
) -> GroundedEvidenceContext:
    curriculum_version = _resolve_curriculum_version(request, answerer)
    q_words = _tokens(request.question)
    q_norm = " ".join(q_words)
    surface = unicodedata.normalize("NFC", request.question.casefold())
    title_words = _tokens(_STUDY_QUANTITY.sub("học bao nhiêu", surface))

    all_courses: dict[str, F2Course] = {}
    if curriculum_version:
        all_courses = {
            c.course_code: c
            for c in answerer.data.f2_courses(major=request.major, version=curriculum_version)
        }

    verified_active = active_course_code if active_course_code in all_courses else None
    explicit_codes = list(dict.fromkeys(
        ([request.course_code] if request.course_code else [])
        + [t.upper() for t in q_words if COURSE_CODE.fullmatch(t)]
    ))

    scopes = sorted(set(answerer.programs.values()))
    unmatched_codes = []
    for code in explicit_codes:
        if code not in all_courses:
            other_majors = [
                major for major, ver in scopes
                if major != request.major and answerer.data.get_f2_course(code, major=major, version=ver) is not None
            ]
            unmatched_codes.append({"course_code": code, "exists_in_majors": other_majors})

    title_codes = _identified_title_codes(all_courses, title_words, allow_typos=not unmatched_codes)
    title_text = " ".join(title_words)
    scored = sorted(
        ((score, code) for code, c in all_courses.items() if (score := _score_course(c, title_text, title_words)) > 0),
        key=lambda item: (-item[0], item[1]),
    )
    verified_explicit = [code for code in explicit_codes if code in all_courses]
    active_codes = [verified_active] if verified_active else []
    ranked_codes = [*verified_explicit, *active_codes, *title_codes, *(code for _, code in scored[:6])]
    selected_codes = list(dict.fromkeys(ranked_codes))[:8]

    program = (
        answerer.data.get_f2_program(major=request.major, version=curriculum_version)
        if curriculum_version else None
    )
    program_scope = program["scope"] if program else None
    candidate_courses = {code: all_courses[code] for code in selected_codes}
    identified_codes = set(selected_codes).intersection([*verified_explicit, *title_codes])
    refers_to_previous_course = bool(_COURSE_REFERENCE.search(q_norm) or re.search(r"\bnó\b", surface))
    if verified_active in candidate_courses and (
        refers_to_previous_course or (not explicit_codes and not identified_codes)
    ):
        identified_codes.add(verified_active)
    course_payloads = {
        code: _serialize_course(course, answerer, program_scope)
        for code, course in candidate_courses.items()
    }

    group_rows = (
        list(answerer.data.f2_group_rules(major=request.major, version=curriculum_version))
        if curriculum_version else []
    )
    group_records = {row["group_key"]: row for row in group_rows}
    counts_by_group: dict[str, int] = {}
    for c in all_courses.values():
        gk = c.membership.get("course_group")
        if gk:
            counts_by_group[gk] = counts_by_group.get(gk, 0) + 1

    mentioned_groups = _requested_group_keys(request, group_records)
    wants_group_members = bool(mentioned_groups) or (
        "nhom" in q_words and any(w in q_words for w in ("mon", "hoc", "danh", "liet"))
    )
    group_courses_payload = {}
    if wants_group_members:
        target_keys = mentioned_groups or set(group_records)
        for gk in sorted(target_keys):
            members = sorted(
                (c for c in all_courses.values() if c.membership.get("course_group") == gk),
                key=lambda c: c.course_code,
            )
            if members:
                group_courses_payload[gk] = [
                    {
                        "course_code": c.course_code,
                        "course_name": c.course["course_name"],
                        "course_type": c.membership.get("course_type"),
                    }
                    for c in members
                ]

    wants_full_catalog_list = (
        request.field == "program_course_list"
        or (any(p in q_norm for p in ("liet ke", "danh sach"))
            and any(p in q_norm for p in ("nganh", "chuong trinh", "ctdt", "danh muc", "toan bo", "tat ca")))
    )

    program_payload = None
    if program is not None:
        program_payload = {
            "program_id": program["program_id"],
            "major_name": program["major_name"],
            "curriculum_version": curriculum_version,
            "program_variant": program["scope"].get("program_variant"),
            "credits_required": program.get("credits_required"),
            "source_note": program.get("source_note"),
            "catalog_course_count": len(all_courses),
            "student_required_course_count": None,
            "review_status": program["catalog_review"]["status"],
            "groups": [
                {
                    "group_key": row["group_key"],
                    "group_title": row.get("group_title"),
                    "min_credits_if_selected": row.get("min_credits_if_selected"),
                    "offered_credits": row.get("offered_credits"),
                    "group_note": row.get("group_note"),
                    "direct_course_count": counts_by_group.get(row["group_key"], 0),
                }
                for row in group_rows
            ],
        }
        if group_courses_payload:
            program_payload["group_courses"] = group_courses_payload
        if wants_full_catalog_list:
            program_payload["catalog_courses"] = [
                {
                    "course_code": code,
                    "course_name": all_courses[code].course["course_name"],
                }
                for code in sorted(all_courses)
            ]

    # Skip expensive F1/F3 Hybrid vector searches when the question is unambiguously F2
    # (or skip F1 when the question is unambiguously course-level F3).
    remainder = f" {q_norm} "
    for code in identified_codes:
        remainder = remainder.replace(f" {code.lower()} ", " ")
        for alias in sorted(_f2_course_names(all_courses[code]) - {""}, key=len, reverse=True):
            remainder = remainder.replace(f" {alias} ", " ")
    remainder_clean = " ".join(remainder.split())
    intent_ds, intent_field = question_intent(request.question)
    has_f1_signal = (
        (intent_ds == "f1" and intent_field is not None)
        or bool(requested_program_variants(request.question))
        or bool(_F1_SIGNAL_RE.search(remainder_clean))
    )
    has_f3_signal = (
        intent_ds == "f3"
        or bool(_f3_topic_terms(q_words))
        or bool(_F3_SIGNAL_RE.search(remainder_clean))
    )
    has_f2_course_attr = (
        request.field in {"credits", "prerequisites", "name", "hours", "course_info", "credits_and_prerequisites"}
        or bool(_F2_COURSE_ATTR_RE.search(remainder_clean))
        or (bool(identified_codes) and set(remainder_clean.split()) <= {"mon", "hoc", "phan"})
    )
    has_f2_program_attr = (
        bool(mentioned_groups)
        or wants_full_catalog_list
        or request.field in PROGRAM_FIELDS
        or bool(requested_program_fields(request.question))
        or bool(re.search(r"\b(?:bao nhieu|tong cong|tat ca|dem|how many)\b.*\b(?:ma )?(?:hoc phan|mon|courses)\b", q_norm))
    )
    can_fast_route = (
        request.dataset == "auto"
        and request.source_id is None
        and request.program_variant is None
        and curriculum_version is not None
        and not unmatched_codes
        and not _GUARD_BYPASS_TERMS.search(q_norm)
    )
    pure_f2 = (
        can_fast_route
        and not has_f1_signal
        and not has_f3_signal
        and (has_f2_program_attr or (bool(identified_codes) and has_f2_course_attr))
    )
    skip_f1 = pure_f2 or (can_fast_route and not has_f1_signal and has_f3_signal and bool(identified_codes))

    # Retrieve F1 chunks within selected major
    chunks: dict[str, GroundedChunkItem] = {}
    f1_choices: tuple[HUSSourceChoice, ...] = ()
    if request.dataset == "f1" or (request.dataset == "auto" and not skip_f1):
        all_f1 = [
            c for c in answerer.data.chunks("f1", major=request.major)
            if c.metadata.get("review_status") in {"include", "include_markdown"}
        ]
        f1_version = (
            request.version
            if (request.dataset == "f1" or request.source_id is not None)
            and request.version != curriculum_version
            else None
        )
        pinned_ids: tuple[str, ...] | None = None
        hint_version = f1_version
        hint_variant = request.program_variant
        hint_ids: tuple[str, ...] | None = None
        if request.source_id is not None:
            matched_f1 = [
                c for c in all_f1
                if chunk_source_id(c) == request.source_id
                and (not f1_version or c.version == f1_version)
                and (not request.program_variant or c.metadata.get("program_variant") == request.program_variant)
            ]
            pinned_ids = tuple(c.chunk_id for c in matched_f1)
        else:
            avail_versions = {c.version for c in all_f1 if c.version and c.version != "unknown"}
            req_clause_text = requested_text(request.question)
            matched_years = {y for y in re.findall(r"\b(?:19|20)\d{2}\b", req_clause_text) if y in avail_versions}
            matched_variants = requested_program_variants(request.question)
            matched_formats = set(re.findall(r"\b(?:ban|tai lieu|nguon|tep|file) (pdf|docx)\b", req_clause_text))
            if len(matched_years) <= 1 and len(matched_variants) <= 1 and len(matched_formats) <= 1:
                if hint_version is None and matched_years:
                    hint_version = next(iter(matched_years))
                if hint_variant is None and matched_variants:
                    hint_variant = next(iter(matched_variants))
                hint_fmt = next(iter(matched_formats)) if matched_formats else None
                if hint_version or hint_variant or hint_fmt:
                    sources_meta = answerer.data.citation_context.get("sources", {})
                    narrowed = []
                    for c in all_f1:
                        if hint_version and c.version != hint_version:
                            continue
                        if hint_variant and c.metadata.get("program_variant") != hint_variant:
                            continue
                        if hint_fmt:
                            doc_id = c.metadata.get("document_id")
                            src_rec = sources_meta.get(doc_id, c.metadata.get("source_record", {}))
                            cap_type = (src_rec.get("recovered_capture") or {}).get("file_type")
                            src_url = str(c.metadata.get("source_url") or "").casefold()
                            if cap_type != hint_fmt and not src_url.endswith(f".{hint_fmt}"):
                                continue
                        narrowed.append(c)
                    if narrowed:
                        hint_ids = tuple(c.chunk_id for c in narrowed)

        f1_hits: list[RetrievalHit] = []
        active_parent_ids = pinned_ids if pinned_ids is not None else hint_ids
        if pinned_ids is None or pinned_ids:
            f1_hits = list(answerer.retriever.search(
                request.question,
                dataset="f1",
                major=request.major,
                version=hint_version,
                field=request.field if request.dataset == "f1" else None,
                program_variant=hint_variant,
                top_k=5,
                parent_ids=active_parent_ids,
            ))
            scope_pool = (
                [c for c in all_f1 if c.chunk_id in set(active_parent_ids)]
                if active_parent_ids is not None else []
            )
            if scope_pool and len(f1_hits) < 2 and len({chunk_source_id(c) for c in scope_pool}) == 1:
                seen_ids = {h.chunk.chunk_id for h in f1_hits}
                for c in scope_pool:
                    if c.chunk_id not in seen_ids and len(f1_hits) < 4:
                        f1_hits.append(RetrievalHit(c, 0.0, ()))

        for idx, hit in enumerate(f1_hits, 1):
            c = hit.chunk
            sid = chunk_source_id(c)
            scope_key = (c.version, c.metadata.get("program_variant"), sid, c.metadata["review_status"])
            chunks[f"f1_{idx}"] = GroundedChunkItem(f"f1_{idx}", hit, sid, scope_key)

        choice_pool = (
            [item.hit.chunk for item in chunks.values()]
            if pinned_ids is not None and chunks
            else ([item.hit.chunk for item in chunks.values()] if len({item.scope_key[:3] for item in chunks.values()}) > 1 else all_f1)
        )
        f1_choices = _f1_choices_from_chunks(choice_pool)

    # Availability is safe to expose without sending any generated text.
    active_course_has_f3_profile = None
    if verified_active and request.version in {None, curriculum_version}:
        active_course_has_f3_profile = bool(answerer.data.chunks(
            "f3", major=request.major, version=curriculum_version,
            course_code=verified_active, allow_generated=True,
        ))

    # Retrieve F3 chunks (ONLY if allow_generated_reference is True!)
    f3_locked_courses: list[str] = []
    has_locked_f3_hits = False
    f3_topic_evidence: dict[str, tuple[str, ...]] = {}
    if curriculum_version and (request.dataset == "f3" or (request.dataset == "auto" and not pure_f2)):
        referenced_course = (
            verified_active if refers_to_previous_course and not explicit_codes
            and identified_codes == {verified_active} else None
        )
        if referenced_course:
            # Weak title overlaps cannot replace the established subject of a follow-up.
            target_f3_codes = [referenced_course]
        elif identified_codes:
            target_f3_codes = [c for c in selected_codes if c in identified_codes][:3]
        else:
            target_f3_codes = list(dict.fromkeys(
                verified_explicit + [c for _, c in scored[:3]]
                + ([verified_active] if verified_active and not explicit_codes and not scored else [])
            ))[:3]

        if request.allow_generated_reference:
            topics = _f3_topic_terms(q_words)
            topic_codes = [referenced_course] if referenced_course else explicit_codes
            if topics and not topic_codes:
                topic_codes = [
                    code for _, code in scored if any(
                        name and f" {name} " in f" {q_norm} " for name in _f2_course_names(all_courses[code])
                    )
                ][:1]
                if not topic_codes and verified_active:
                    topic_codes = [verified_active]
            f3_hits = _f3_topic_hits(request, answerer, curriculum_version, topics, topic_codes)
            seen_f3 = {hit.chunk.chunk_id for hit in f3_hits}
            for topic in sorted(topics):
                refs = tuple(f"f3_{idx}" for idx, hit in enumerate(f3_hits, 1)
                             if f" {topic} " in _f3_title(hit.chunk))
                if refs:
                    f3_topic_evidence[topic] = refs
            per_course_cap = (
                2 if len(target_f3_codes) > 1 and not verified_explicit and not referenced_course else 6
            )
            for code in target_f3_codes:
                if code == referenced_course and active_course_has_f3_profile is False:
                    continue
                query = f"{request.question} {code}"
                added_for_code = 0
                for hit in answerer.retriever.search(
                    query,
                    dataset="f3",
                    major=request.major,
                    version=curriculum_version,
                    course_code=code,
                    top_k=5,
                    allow_generated=True,
                ):
                    if hit.chunk.chunk_id not in seen_f3 and len(f3_hits) < 6 and added_for_code < per_course_cap:
                        seen_f3.add(hit.chunk.chunk_id)
                        f3_hits.append(hit)
                        added_for_code += 1
                if not f3_hits and code:
                    # Ensure overview/objectives are visible when phrasing is abstract
                    for c in answerer.data.chunks(
                        "f3", major=request.major, version=curriculum_version,
                        course_code=code, allow_generated=True,
                    )[:4]:
                        if c.chunk_id not in seen_f3 and len(f3_hits) < 6:
                            seen_f3.add(c.chunk_id)
                            f3_hits.append(RetrievalHit(c, 0.0, ()))
            if not target_f3_codes:
                for hit in answerer.retriever.search(
                    request.question,
                    dataset="f3",
                    major=request.major,
                    version=curriculum_version,
                    top_k=5,
                    allow_generated=True,
                ):
                    if hit.chunk.chunk_id not in seen_f3 and len(f3_hits) < 6:
                        seen_f3.add(hit.chunk.chunk_id)
                        f3_hits.append(hit)
            for idx, hit in enumerate(f3_hits, 1):
                c = hit.chunk
                sid = chunk_source_id(c)
                scope_key = (c.version, c.metadata.get("program_variant"), sid, c.metadata["review_status"])
                chunks[f"f3_{idx}"] = GroundedChunkItem(f"f3_{idx}", hit, sid, scope_key)
        else:
            # Never load F3 prose when consent is off; only record boolean availability.
            for code in target_f3_codes:
                has_profile = active_course_has_f3_profile if code == verified_active else None
                if has_profile is None:
                    has_profile = bool(answerer.data.chunks(
                        "f3", major=request.major, version=curriculum_version,
                        course_code=code, allow_generated=True,
                    ))
                if has_profile:
                    f3_locked_courses.append(code)
            if not f3_locked_courses and not referenced_course:
                topics = _f3_topic_terms(q_words)
                if topics and _f3_topic_hits(request, answerer, curriculum_version, topics, []):
                    has_locked_f3_hits = True
                else:
                    probe = answerer.retriever.search(
                        request.question,
                        dataset="f3",
                        major=request.major,
                        version=curriculum_version,
                        top_k=5,
                        allow_generated=True,
                    )
                    has_locked_f3_hits = bool(probe)

    wire_chunks = []
    for ref_id, item in chunks.items():
        c = item.hit.chunk
        meta = c.metadata
        entry: dict[str, Any] = {
            "chunk_id": ref_id,
            "dataset": c.dataset,
            "version": c.version,
            "program_variant": meta.get("program_variant"),
            "field": meta.get("field"),
            "source_id": item.source_id,
            "title": meta.get("citation_title") or meta.get("title") or meta.get("course_name"),
            "review_status": meta.get("review_status"),
            "quote": display_text(item.hit.quote)[0] if c.dataset == "f1" else _body(c),
        }
        if c.dataset == "f3":
            entry["course_code"] = meta.get("course_code")
            entry["course_name"] = meta.get("course_name")
            entry["content_origin"] = "generated"
        wire_chunks.append(entry)

    wire_payload: dict[str, Any] = {
        "question": request.question,
        "selected_scope": {
            "major": request.major,
            "major_label": MAJOR_LABELS[request.major],
            "curriculum_version": curriculum_version,
            "requested_dataset": request.dataset,
            "requested_field": request.field,
            "requested_program_variant": request.program_variant,
            "pinned_source_id": request.source_id,
            "allow_generated_reference": request.allow_generated_reference,
        },
        "available_majors": MAJOR_LABELS,
        "major_aliases": {k: list(v[:4]) for k, v in MAJOR_NAMES.items()},
        "active_course_context": verified_active,
        "active_course_has_f3_profile": active_course_has_f3_profile,
        "unmatched_course_codes": list(unmatched_codes),
        "f2_program": program_payload,
        "f2_candidate_courses": list(course_payloads.values()),
        "retrieved_chunks": wire_chunks,
        "f1_available_sources": [c.model_dump(mode="json") for c in f1_choices],
        "f3_consent_state": {
            "allow_generated_reference": request.allow_generated_reference,
            "locked_courses_with_ai_profile": f3_locked_courses,
            "has_locked_ai_topic_match": has_locked_f3_hits,
        },
    }

    if f3_topic_evidence:
        wire_payload["f3_topic_evidence"] = f3_topic_evidence

    return GroundedEvidenceContext(
        request=request,
        curriculum_version=curriculum_version,
        active_course_code=verified_active,
        active_course_has_f3_profile=active_course_has_f3_profile,
        program=program,
        group_records=group_records,
        requested_group_keys=mentioned_groups,
        all_courses=all_courses,
        candidate_courses=candidate_courses,
        identified_course_codes=frozenset(identified_codes),
        course_payloads=course_payloads,
        chunks=chunks,
        f3_topic_evidence=f3_topic_evidence,
        f1_choices=tuple(f1_choices),
        unmatched_codes=tuple(unmatched_codes),
        f3_locked_courses=tuple(f3_locked_courses),
        has_locked_f3_hits=has_locked_f3_hits,
        wire_payload=wire_payload,
    )


_COURSE_FIELD_LABELS = {
    "hours": "Số giờ học",
    "name_en": "Tên tiếng Anh",
    "course_group": "Nhóm học phần",
    "course_type": "Loại học phần",
}
_MISSING_COURSE_VALUE = "chưa có dữ kiện trong nguồn đã lưu."


def _render_course_fields(course: dict[str, Any], fields: tuple[str, ...]) -> tuple[dict[str, Any], str]:
    values = {}
    lines = [f"{course['course_code']} — {course['course_name']}"]
    for field in fields:
        if field in _COURSE_FIELD_LABELS and course[field] is None:
            values[field] = None
            lines.append(f"{_COURSE_FIELD_LABELS[field]}: {_MISSING_COURSE_VALUE}")
        elif field == "prerequisites":
            values[field] = course["prerequisite_source_rows"]
            rows = list(dict.fromkeys(values[field]))
            lines.append("Điều kiện tiên quyết theo dòng nguồn:")
            lines.extend(f"- {row or 'Dòng nguồn không ghi điều kiện tiên quyết'}" for row in rows)
        elif field == "hours":
            values[field] = course["hours"]
            for key, label in (("lecture", "Lý thuyết"), ("practice", "Thực hành"), ("self_study", "Tự học")):
                number = values[field].get(key)
                lines.append(f"{label}: {number} giờ" if number is not None else f"{label}: chưa ghi")
        elif field == "name_en":
            values[field] = course["name_en"]
            lines.append(f"Tên tiếng Anh: {values[field]}")
        elif field == "name":
            values[field] = course["course_name"]
        elif field == "course_group":
            values[field] = course[field]
            lines.append(f"Nhóm học phần: {values[field]}")
        elif field == "course_type":
            values[field] = course[field]
            labels = {"required": "Bắt buộc", "elective": "Tự chọn", "thesis": "Khóa luận"}
            lines.append(f"Loại học phần: {labels.get(values[field], values[field])}")
        elif field == "course_info":
            values[field] = {"course_name": course["course_name"], "credits": course["credits"]}
        else:
            values[field] = course[field]
    if "credits" in fields or "course_info" in fields:
        credits = course["credits"]
        lines.append(f"Số tín chỉ: {credits if credits is not None else _MISSING_COURSE_VALUE}")
    return values, "\n".join(lines)


def assemble_grounded_answer(
    ctx: GroundedEvidenceContext,
    answerer,
    *,
    decision: str,
    dataset: str | None,
    used_chunk_ids: list[str],
    course_plan: dict[str, tuple[str, ...]],
    program_field: str | None,
    suggested_major: str | None,
    active_course_code: str | None,
    reply_vi: str,
) -> HUSAnswer:
    identity = answerer.data.release_identity
    resolver = answerer.citation_resolver
    base_kwargs = {
        "major": ctx.request.major,
        "version": ctx.curriculum_version if dataset in {"f2", "f3"} else ctx.request.version,
        "release_id": identity["release_id"],
        "release_sha256": identity["release_sha256"],
        "generated_reference_allowed": ctx.request.allow_generated_reference,
    }

    if decision != "answered":
        status_map = {
            "no_information": ("no_information", "evidence_unavailable"),
            "out_of_scope": ("no_information", "unsupported_operation"),
            "scope_conflict": ("no_information", "scope_conflict"),
            "permission_required": ("needs_clarification", "permission_required"),
            "needs_clarification": ("needs_clarification", "clarification_required"),
        }
        status, diag_code = status_map[decision]
        suggested_code = (
            active_course_code
            if status == "needs_clarification"
            and diag_code == "clarification_required"
            and active_course_code in ctx.all_courses
            else None
        )
        choices: list[HUSSourceChoice] = []
        if (
            decision == "needs_clarification"
            and dataset == "f1"
            and ctx.request.source_id is None
            and len(ctx.f1_choices) > 1
        ):
            choices = list(ctx.f1_choices)
        prefix = "Chưa có thông tin đủ căn cứ để trả lời. "
        clean_reply = reply_vi.strip()
        if not clean_reply.startswith("Chưa có thông tin"):
            clean_reply = prefix + clean_reply
        return HUSAnswer(
            reply=clean_reply,
            status=status,
            dataset=dataset,
            diagnostic=HUSDiagnostic(
                code=diag_code,
                suggested_major=suggested_major if diag_code == "scope_conflict" else None,
                suggested_course_code=suggested_code,
            ),
            source_choices=choices,
            **base_kwargs,
        )

    citations: list[HUSCitation] = []
    warnings: list[str] = []
    facts: dict[str, Any] = {}
    body = reply_vi.strip()

    if dataset in {"f1", "f3"}:
        for number, ref_id in enumerate(used_chunk_ids, 1):
            item = ctx.chunks[ref_id]
            chunk = item.hit.chunk
            meta = chunk.metadata
            quote = item.hit.quote if chunk.dataset == "f1" else _body(chunk)
            citations.append(resolver.chunk(chunk, quote, number, quote_span=item.hit.quote_span))
            if dataset == "f3" and meta.get("warning"):
                warnings.append(meta["warning"])
            elif meta.get("review_status") == "include_markdown":
                warnings.append("Nguồn được duyệt trên Markdown; chưa đối chiếu PDF/DOCX gốc.")
        warnings = list(dict.fromkeys(warnings))
        if dataset == "f1":
            warnings.append("Chỉ mô tả theo nguồn đã lưu; chưa xác minh hiệu lực hiện tại.")
            used_versions = {ctx.chunks[cid].hit.chunk.version for cid in used_chunk_ids}
            base_kwargs["version"] = next(iter(used_versions)) if len(used_versions) == 1 else None
    else:
        program = ctx.program
        program_scope = program["scope"] if program else None
        next_num = 1
        sections = []
        course_values = {}

        for code, course_fields in course_plan.items():
            course = ctx.candidate_courses[code]
            course_values[code], rendered = _render_course_fields(ctx.course_payloads[code], course_fields)
            sections.append(rendered)
            if all(value is None for value in course_values[code].values()):
                continue
            added_course_row = False
            for f in course_fields:
                if course_values[code][f] is None:
                    continue
                if f in {"name_en", "hours"}:
                    selected = resolver.course_metadata(course, f, program_scope=program_scope)
                    if selected is not None:
                        _, meta_cites = selected
                        for mc in meta_cites:
                            citations.append(mc.model_copy(update={"citation_id": str(next_num)}))
                            next_num += 1
                elif not added_course_row:
                    for idx, row in enumerate(course.source_rows, 1):
                        cite = resolver.course_row(course, row, idx, json.dumps(row, ensure_ascii=False))
                        citations.append(cite.model_copy(update={
                            "citation_id": str(next_num), "metadata": {**cite.metadata, "course_code": code},
                        }))
                        next_num += 1
                    added_course_row = True
            if course.review_status == "verified":
                warnings.append(
                    "Trạng thái: verified theo sign-off cấp dự án đã ghi trong nguồn; không phải chứng nhận của trường."
                )
            else:
                warnings.append(
                    f"Trạng thái xác minh: {course.review_status}; dữ kiện chép từ nguồn, chưa xác minh học vụ."
                )
            p_status = prerequisite_status(course)
            if p_status == "conflict":
                warnings.append("Có mâu thuẫn điều kiện tiên quyết giữa các dòng nguồn; chưa kết luận điều kiện đúng.")
            if course.unresolved_prerequisites:
                warnings.append("Mã tiên quyết chưa giải quyết: " + ", ".join(course.unresolved_prerequisites))
            if "prerequisites" in course_fields:
                if p_status == "unknown":
                    warnings.append("Chưa đủ căn cứ để kết luận “không có tiên quyết”: ô nguồn trống vẫn là chưa rõ.")
                elif p_status == "unresolved":
                    warnings.append("Điều kiện chưa giải quyết đầy đủ; giữ nguyên dòng nguồn, không suy diễn quan hệ tiên quyết.")
                warnings.append("Thông tin theo nguồn không kết luận bạn đủ điều kiện đăng ký học phần.")

        if program_field is None and not any(
            value is not None for selection in course_values.values() for value in selection.values()
        ):
            return HUSAnswer(
                reply="\n\n".join(sections),
                status="no_information",
                dataset=dataset,
                diagnostic=HUSDiagnostic(code="evidence_unavailable"),
                **base_kwargs,
            )

        if len(course_plan) == 1 and program_field is None:
            code, = course_plan
            course = ctx.candidate_courses[code]
            payload_c = ctx.course_payloads[code]
            course_fields = course_plan[code]
            primary_field = course_fields[0] if len(course_fields) == 1 else "course_info"
            val: Any = course_values[code].get(
                primary_field, {"course_name": payload_c["course_name"], "credits": payload_c["credits"]},
            )
            facts = {
                "course_code": code,
                "course_name": course.course["course_name"],
                "field": "name" if primary_field == "name_en" else primary_field,
                "value": val,
                "review_status": course.review_status,
                "prerequisite_status": payload_c["prerequisite_status"],
                "has_prerequisite_conflict": course.has_prerequisite_conflict,
                "unresolved_prerequisites": payload_c["unresolved_prerequisites"],
            }
        elif program is not None and program_field:
            pfield = program_field
            if pfield in {"program_course_count", "program_course_list"}:
                codes = sorted(ctx.all_courses)
                val = {"catalog_course_count": len(codes), "student_required_course_count": None}
                if pfield == "program_course_list":
                    val["courses"] = [
                        {"course_code": c, "course_name": ctx.all_courses[c].course["course_name"]}
                        for c in codes
                    ]
                sections.append(f"{program['major_name']} ({ctx.curriculum_version}): danh mục có {len(codes)} học phần.")
                if pfield == "program_course_list":
                    sections.append("\n".join(f"- {row['course_code']} — {row['course_name']}" for row in val["courses"]))
                cite = resolver.program_record(program, {"course_codes": codes}, next_num)
                pointers = sorted({p for c in ctx.all_courses.values() for p in c.provenance["source_row_pointers"]})
                cite = cite.model_copy(update={
                    "locator": {"evidence_path": "evidence/canonical_f2.json", "json_pointers": pointers},
                })
                citations.append(cite)
                next_num += 1
                warnings.append(
                    "Đếm mỗi mã học phần một lần trong danh mục ngành/phiên bản đã chọn; "
                    "không có nghĩa mỗi sinh viên phải học toàn bộ số môn này."
                )
            elif pfield == "program_credits":
                val = {"credits_required": program.get("credits_required")}
                sections.append(f"Tổng tín chỉ yêu cầu theo chương trình: {val['credits_required']}.")
                if note := program.get("source_note"):
                    sections.append(f"Ghi chú nguồn: {note}")
                citations.append(
                    resolver.program_record(program, {**val, "note": program.get("source_note")}, next_num)
                )
                next_num += 1
            else:
                mentioned = sorted(ctx.requested_group_keys)
                target_rows = (
                    [ctx.group_records[k] for k in mentioned if k in ctx.group_records]
                    if mentioned else list(ctx.group_records.values())
                )
                vals = [
                    {k: row.get(k) for k in (
                        "group_key", "group_title", "source_heading", "group_note",
                        "min_credits_if_selected", "offered_credits",
                    )}
                    for row in target_rows
                ]
                val = vals[0] if len(vals) == 1 and pfield == "group_rules" else vals
                for row, row_val in zip(target_rows, vals, strict=True):
                    sections.append(
                        f"Nhóm {row['group_key']} — {row['group_title']}\n"
                        f"Tín chỉ tối thiểu nếu chọn: {row['min_credits_if_selected'] if row['min_credits_if_selected'] is not None else 'chưa ghi'}.\n"
                        f"Tín chỉ được liệt kê: {row['offered_credits'] if row['offered_credits'] is not None else 'chưa ghi'}."
                    )
                    if note := row.get("group_note"):
                        sections.append(f"Ghi chú nguồn: {note}")
                    citations.append(resolver.program_record(row, row_val, next_num))
                    next_num += 1
                    gk = row["group_key"]
                    group_map = (ctx.wire_payload.get("f2_program") or {}).get("group_courses") or {}
                    if gk in group_map:
                        members = [c for c in ctx.all_courses.values() if c.membership.get("course_group") == gk]
                        pointers = sorted({
                            c.provenance["portable_record"]["citation"]["json_pointer"] for c in members
                        })
                        m_cite = resolver.program_record(
                            row,
                            {"group_key": gk, "course_codes": [m["course_code"] for m in group_map[gk]]},
                            next_num,
                        ).model_copy(update={
                            "locator": {"evidence_path": "evidence/canonical_f2.json", "json_pointers": pointers},
                        })
                        citations.append(m_cite)
                        next_num += 1
                        facts.setdefault("courses", []).extend(group_map[gk])
                        sections.append("\n".join(
                            f"- {member['course_code']} — {member['course_name']}" for member in group_map[gk]
                        ))
            warnings.append(
                f"Trạng thái review: {program['catalog_review']['status']}; "
                "chưa xác minh hiệu lực hiện tại hoặc áp dụng cho từng sinh viên."
            )
            facts.update({
                "program_id": program["program_id"],
                "scope": program["scope"],
                "field": pfield,
                "value": val,
                "review_status": program["catalog_review"]["status"],
                "catalog_review": program["catalog_review"],
            })
        else:
            facts = {
                "used_course_codes": list(course_plan),
                "fields": list(dict.fromkeys(field for fields in course_plan.values() for field in fields)),
            }

        if course_values and (len(course_plan) > 1 or program_field or len(next(iter(course_plan.values()))) > 1):
            facts["course_values"] = course_values
        body = "\n\n".join(sections)
        warnings = list(dict.fromkeys(warnings))

    if dataset == "f1" and citations and not re.search(r"\[\d+\]", body):
        body = f"{body} [{citations[0].citation_id}]"
    full_reply = "\n\n".join([body, *warnings, *(citation_line(c) for c in citations)])
    return HUSAnswer(
        reply=full_reply,
        status="answered",
        dataset=dataset,
        citations=citations,
        facts=facts,
        warnings=warnings,
        **base_kwargs,
    )
