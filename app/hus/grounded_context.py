"""Retrieve-first scoped evidence and verified citation assembly for grounded_rag.

All data access is strictly confined to the user-selected major (and curriculum
version / F3 consent). No phrasing regexes reject questions before the model, and
no F3 text is ever loaded into context when allow_generated_reference is False.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any

from app.hus.answer_support import F3_CONTENT_EQUIVALENTS, _scope_query
from app.hus.answering import (
    MAJOR_NAMES,
    _f2_course_names,
    prerequisite_status,
)
from app.hus.citations import citation_line
from app.hus.demo_course_context import course_reference_requested
from app.hus.diagnostics import MAJOR_LABELS
from app.hus.focused import source_id as chunk_source_id
from app.hus.program_catalog import render_program_group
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
    "biet hoi xem can phai truoc khi sau neu "
    "dai ngan chi tiet ro ky gon vi du them bot lai".split()
)
_COURSE_TITLE_PREFIXES = (
    "nhap mon ", "nguyen li ", "nguyen ly ", "introduction to ", "principles of ",
)
_COURSE_TITLE_ALIASES = {"hoc may": "may hoc"}
_STUDY_QUANTITY = re.compile(r"\bh[ọo]c\s+(?:mấy|may(?=\s+(?:gi[ờo]|ti[ếe]t|t[íi]n|tc)\b))\b")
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
    r"gio|(?<!chi )tiet|ly thuyet|thuc hanh|tu hoc|tieng anh|tieng viet|ten day du|ten goi|"
    r"viet nhu the nao|ma mon|ma hoc phan|ma la gi|loai hoc phan|nhom hoc phan|full info|"
    r"credit|credits|hour|hours|prerequisite|prerequisites|english name|code)\b"
)
_GUARD_BYPASS_TERMS = re.compile(
    r"\b(?:grounded_rag_v1|allow_generated_reference|api_key|update|select|delete|insert|"
    r"bang diem|lich thi|co van)\b"
)
_OUT_OF_SCOPE_SIGNAL_RE = re.compile(
    r"\b(?:hoc phi|diem chuan|thoi tiet|xep hang|de nhat|kho nhat|"
    r"tu van chon mon|ke chuyen|sql|viet code|chay code|diem trung binh|gpa)\b"
)
_EXPLICIT_COURSE_PHRASE_RE = re.compile(r"\b(?:mon|hoc phan)\s+(\w+)")
_NEW_COURSE_FOLLOW_EXCLUSIONS = frozenset({
    "nay", "do", "day", "ay", "tren", "vua", "truoc", "kia",
    "nao", "gi", "bao", "may", "co", "khong", "nua",
})
_PROGRAM_FRAMEWORK_RE = re.compile(r"\bkhung (?:chuong trinh|dao tao|ctdt)\b")
_F1_FRAMEWORK_EXCLUDE_RE = re.compile(r"\b(?:tong quan|nen tang|lich su)\b")
_STYLE_FOLLOWUP_PHRASES = re.compile(
    r"\b(?:"
    r"(?:tra loi|viet|noi|giai thich|trinh bay|phan tich) "
    r"(?:(?:them|lai|ra) )?"
    r"(?:(?:chi tiet|cu the|day du|ro rang|ro|ky|sau|dai|ngan gon|ngan|de hieu|don gian) "
    r"(?:hon|lai|ra|them)|them|lai)"
    r"|mo rong (?:them|ra|hon|y)"
    r"|(?:tom tat|tom luoc|rut gon) (?:(?:ngan gon|ngan) (?:hon|lai)|lai|hon|ngan gon|ngan)"
    r"|(?:cho|lay|bo sung)? ?them vi du(?: cu the(?: hon)?)?"
    r"|bo sung (?:them|chi tiet|ro hon)"
    r"|(?:chi tiet|cu the|day du|ro rang|ro|de hieu|don gian|ngan gon|ngan|dai|ky|sau) (?:hon|lai|ra|them)"
    r"|don gian hoa"
    r")\b"
)
_STYLE_ANAPHORA_RE = re.compile(
    r"\b(?:ve )?(?:(?:mon|hoc phan|nhom|phan|cau|cau hoi|cau tra loi|noi dung|y|cai) "
    r"(?:nay|do|day|ay|tren|vua roi))\b"
)
_STYLE_FILLER_TOKENS = frozenset(
    "ban hay xin nho vui long co the giup ho cho em minh toi duoc khong "
    "nhe nha di a voi va lai them hon chut mot ti nua xem thu nao sao thoi nhi vay nhieu it bot".split()
)
_PREREQ_OR_CODE_ANAPHORA_RE = re.compile(
    r"\b(?:(?:ma|mon|hoc phan)(?: hoc phan)? (?:tien quyet|hoc truoc) (?:nay|do|day|ay|tren|vua roi|vua neu)"
    r"|(?:cai )?ma (?:nay|do|day|ay|tren|vua roi|vua neu|tien quyet(?: (?:nay|do|day|ay|tren))?))\b"
)
_COURSE_CODE_UPPER_RE = re.compile(r"\b[A-Z]{3}\d{4}[A-Z]?\b")


def _extract_prerequisite_codes(
    source_rows: Sequence[Mapping[str, Any]],
    *,
    exclude_code: str | None = None,
) -> tuple[str, ...]:
    seen: list[str] = []
    excluded = exclude_code.upper() if exclude_code else None
    for row in source_rows:
        raw = row.get("prerequisite_source_text")
        if not isinstance(raw, str) or not raw:
            continue
        for code in _COURSE_CODE_UPPER_RE.findall(raw.upper()):
            if code == excluded or code in seen:
                continue
            seen.append(code)
    return tuple(seen)


def _extract_related_turn_codes(
    verified_active: str | None,
    scoped_turns: tuple[_ValidatedTurn, ...],
    all_courses: dict[str, F2Course],
    *,
    limit: int = 6,
) -> list[str]:
    found: list[str] = []
    if verified_active and verified_active in all_courses:
        for code in _extract_prerequisite_codes(
            all_courses[verified_active].source_rows,
            exclude_code=verified_active,
        ):
            if code in all_courses and code != verified_active and code not in found:
                found.append(code)
    if scoped_turns and scoped_turns[-1].course_code in all_courses:
        for code in _COURSE_CODE_UPPER_RE.findall(scoped_turns[-1].reply.upper()):
            if code in all_courses and code != verified_active and code not in found:
                found.append(code)
    return found[:limit]


MAX_RECENT_TURNS = 2
MAX_TURN_QUESTION_CHARS = 600
MAX_TURN_REPLY_CHARS = 1200
MAX_TURN_EVIDENCE_IDS = 6
MAX_ALT_QUERY_CHARS = 200


@dataclass(frozen=True)
class _ValidatedTurn:
    question: str
    reply: str
    dataset: str | None
    course_code: str | None
    evidence_ids: tuple[str, ...]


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
    conversation_history: tuple[dict[str, Any], ...] = ()
    f1_scope_unavailable: bool = False


def _resolve_curriculum_version(request: HUSQuestion, answerer) -> str | None:
    valid = {version for major, version in answerer.programs.values() if major == request.major}
    _, editions = _scope_query(requested_text(request.question))
    decisions = {edition for edition in editions if edition.startswith("qd")}
    if decisions:
        valid = {version for version in valid if decisions == {" ".join(_tokens(version))}}
    if request.version is not None:
        return request.version if request.version in valid else None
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
    if not topics or (request.dataset == "f3" and request.field not in {None, "content"}):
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


def _turn_field(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _validate_recent_turns(
    recent_turns: Sequence[Any],
    *,
    request: HUSQuestion,
    curriculum_version: str | None,
    release_id: str | None,
    all_courses: dict[str, F2Course],
) -> tuple[_ValidatedTurn, ...]:
    if not recent_turns or not release_id:
        return ()
    validated: list[_ValidatedTurn] = []
    for raw in tuple(recent_turns)[-MAX_RECENT_TURNS:]:
        question = _turn_field(raw, "question")
        reply = _turn_field(raw, "reply")
        context = _turn_field(raw, "context")
        if not isinstance(question, str) or not isinstance(reply, str) or context is None:
            continue
        q_clean = question.strip()[:MAX_TURN_QUESTION_CHARS]
        r_clean = reply.strip()[:MAX_TURN_REPLY_CHARS]
        if not q_clean or not r_clean:
            continue
        turn_major = _turn_field(context, "major")
        turn_version = _turn_field(context, "version")
        turn_release = _turn_field(context, "release_id")
        turn_dataset = _turn_field(context, "dataset")
        if turn_major != request.major or turn_release != release_id:
            continue
        if not isinstance(turn_version, str) or not turn_version.strip():
            continue
        if curriculum_version is not None:
            if request.version is not None and request.version != curriculum_version:
                if request.dataset == "f1":
                    if turn_version not in {curriculum_version, request.version}:
                        continue
                elif turn_version != request.version:
                    continue
            elif turn_version != curriculum_version:
                continue
        elif request.version is None or turn_version != request.version:
            continue
        if turn_dataset not in {"f1", "f2", "f3", None}:
            continue
        # Never expose prior F3 prose, course references, or chunk IDs when consent is off.
        if turn_dataset == "f3" and not request.allow_generated_reference:
            continue
        raw_code = _turn_field(context, "course_code")
        turn_code: str | None = None
        if isinstance(raw_code, str) and raw_code.strip():
            norm_code = raw_code.strip().upper()
            if norm_code in all_courses:
                turn_code = norm_code
        raw_eids = _turn_field(context, "evidence_ids", ())
        eids: tuple[str, ...] = ()
        if turn_dataset in {"f1", "f3"} and isinstance(raw_eids, (list, tuple)):
            deduped: list[str] = []
            for eid in raw_eids:
                if isinstance(eid, str) and eid.strip() and eid.strip() not in deduped:
                    deduped.append(eid.strip())
                    if len(deduped) == MAX_TURN_EVIDENCE_IDS:
                        break
            eids = tuple(deduped)
        validated.append(_ValidatedTurn(
            question=q_clean,
            reply=r_clean,
            dataset=turn_dataset,
            course_code=turn_code,
            evidence_ids=eids,
        ))
    return tuple(validated)


def _conversation_history_payload(turns: tuple[_ValidatedTurn, ...]) -> tuple[dict[str, Any], ...]:
    entries: list[dict[str, Any]] = []
    total = len(turns)
    for idx, turn in enumerate(turns, 1):
        entry: dict[str, Any] = {
            "turn_index": idx,
            "is_latest": idx == total,
            "question": turn.question,
            "reply": turn.reply,
        }
        if turn.dataset is not None:
            entry["dataset"] = turn.dataset
        if turn.course_code is not None:
            entry["course_code"] = turn.course_code
        entries.append(entry)
    return tuple(entries)


def _is_style_followup(q_norm: str) -> bool:
    text = " ".join(q_norm.split()).lower()
    if not text or COURSE_CODE.search(text) or _GUARD_BYPASS_TERMS.search(text):
        return False
    if not _STYLE_FOLLOWUP_PHRASES.search(text):
        return False
    residual = _STYLE_FOLLOWUP_PHRASES.sub(" ", text)
    residual = _STYLE_ANAPHORA_RE.sub(" ", residual)
    return all(tok in _STYLE_FILLER_TOKENS for tok in residual.split())


def _contiguous_dataset_turns(
    turns: tuple[_ValidatedTurn, ...], dataset: str,
) -> tuple[_ValidatedTurn, ...]:
    matched: list[_ValidatedTurn] = []
    for turn in reversed(turns):
        if turn.dataset != dataset:
            break
        matched.append(turn)
    return tuple(matched)


def _contiguous_topic_turns(
    turns: tuple[_ValidatedTurn, ...],
) -> tuple[_ValidatedTurn, ...]:
    if not turns:
        return ()
    latest = turns[-1]
    key = (latest.dataset, latest.course_code)
    matched: list[_ValidatedTurn] = []
    for turn in reversed(turns):
        if (turn.dataset, turn.course_code) != key:
            break
        matched.append(turn)
    matched.reverse()
    return tuple(matched)


def _mentions_other_major(q_norm: str, current_major: str) -> bool:
    if not q_norm:
        return False
    scrubbed = q_norm
    for alias in sorted(MAJOR_NAMES.get(current_major, ()), key=len, reverse=True):
        scrubbed = re.sub(rf"\b{re.escape(alias)}\b", " ", scrubbed)
    scrubbed = " ".join(scrubbed.split())
    for major, aliases in MAJOR_NAMES.items():
        if major == current_major:
            continue
        for alias in aliases:
            if re.search(rf"\b{re.escape(alias)}\b", scrubbed):
                return True
    return False


def _has_explicit_new_course_phrase(q_norm: str) -> bool:
    return any(
        match.group(1) not in _NEW_COURSE_FOLLOW_EXCLUSIONS
        for match in _EXPLICIT_COURSE_PHRASE_RE.finditer(q_norm)
    )


def build_grounded_context(
    request: HUSQuestion,
    answerer,
    *,
    active_course_code: str | None = None,
    recent_turns: Sequence[Any] = (),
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

    release_id = answerer.data.release_identity.get("release_id")
    scoped_turns = _validate_recent_turns(
        recent_turns,
        request=request,
        curriculum_version=curriculum_version,
        release_id=release_id,
        all_courses=all_courses,
    )
    raw_latest_turn = tuple(recent_turns)[-MAX_RECENT_TURNS:][-1] if recent_turns else None
    raw_latest_ctx = _turn_field(raw_latest_turn, "context") if raw_latest_turn is not None else None
    latest_turn_stripped_for_f3_consent = bool(
        not request.allow_generated_reference
        and raw_latest_ctx is not None
        and _turn_field(raw_latest_ctx, "dataset") == "f3"
    )

    raw_active = active_course_code if active_course_code in all_courses else None
    if raw_active is None and scoped_turns and scoped_turns[-1].course_code in all_courses:
        if request.dataset in {"auto", "f2", "f3"} and (
            request.dataset == "auto" or scoped_turns[-1].dataset in {None, request.dataset}
        ):
            raw_active = scoped_turns[-1].course_code
    explicit_codes = list(dict.fromkeys(
        ([request.course_code] if request.course_code else [])
        + [t.upper() for t in q_words if COURSE_CODE.fullmatch(t)]
    ))
    refers_to_previous_course = course_reference_requested(request)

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

    program = (
        answerer.data.get_f2_program(major=request.major, version=curriculum_version)
        if curriculum_version else None
    )
    program_scope = program["scope"] if program else None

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

    # Compute topic/dataset signals before finalizing continuation state and course selection.
    base_identified = set(verified_explicit) | set(title_codes)
    remainder = f" {q_norm} "
    for code in base_identified:
        remainder = remainder.replace(f" {code.lower()} ", " ")
        for alias in sorted(_f2_course_names(all_courses[code]) - {""}, key=len, reverse=True):
            remainder = remainder.replace(f" {alias} ", " ")
    remainder_clean = " ".join(remainder.split())
    intent_ds, intent_field = question_intent(request.question)
    natural_program_framework = (
        bool(_PROGRAM_FRAMEWORK_RE.search(q_norm))
        and not requested_program_variants(request.question)
        and not _F1_SIGNAL_RE.search(remainder_clean)
        and not _F1_FRAMEWORK_EXCLUDE_RE.search(remainder_clean)
        and not (intent_ds == "f1" and intent_field in {"careers", "further_study", "objectives"})
    )
    has_f1_signal = (
        (intent_ds == "f1" and intent_field is not None and not natural_program_framework)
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
        or (bool(base_identified) and set(remainder_clean.split()) <= {"mon", "hoc", "phan"})
    )
    has_f2_program_attr = (
        bool(mentioned_groups)
        or wants_full_catalog_list
        or request.field in PROGRAM_FIELDS
        or bool(requested_program_fields(request.question))
        or natural_program_framework
        or bool(re.search(r"\b(?:bao nhieu|tong cong|tat ca|dem|how many)\b.*\b(?:ma )?(?:hoc phan|mon|courses)\b", q_norm))
    )

    latest_turn_dataset = scoped_turns[-1].dataset if scoped_turns else None
    is_style_followup = _is_style_followup(q_norm)
    f3_shift_signal = has_f3_signal and not is_style_followup
    if latest_turn_dataset == "f3":
        cross_dataset_ok = (
            not has_f1_signal and not has_f2_program_attr and not has_f2_course_attr
        )
    elif latest_turn_dataset == "f2":
        cross_dataset_ok = (
            not has_f1_signal
            and not f3_shift_signal
            and (not has_f2_program_attr if raw_active else not has_f2_course_attr)
        )
    elif latest_turn_dataset == "f1":
        cross_dataset_ok = (
            not has_f2_program_attr and not has_f2_course_attr and not f3_shift_signal
        )
    else:
        cross_dataset_ok = False

    is_discourse_continuation = (
        bool(scoped_turns)
        and not latest_turn_stripped_for_f3_consent
        and latest_turn_dataset in {"f1", "f2", "f3"}
        and request.dataset == "auto"
        and request.source_id is None
        and request.program_variant is None
        and request.field is None
        and request.course_code is None
        and not explicit_codes
        and not title_codes
        and not unmatched_codes
        and not _mentions_other_major(q_norm, request.major)
        and not _OUT_OF_SCOPE_SIGNAL_RE.search(q_norm)
        and not _has_explicit_new_course_phrase(q_norm)
        and not _GUARD_BYPASS_TERMS.search(q_norm)
        and cross_dataset_ok
    )

    refers_to_related_course = bool(
        raw_active in all_courses
        and not explicit_codes
        and not title_codes
        and not unmatched_codes
        and _PREREQ_OR_CODE_ANAPHORA_RE.search(q_norm)
    )

    verified_active = (
        raw_active
        if (
            refers_to_previous_course
            or refers_to_related_course
            or (is_discourse_continuation and latest_turn_dataset in {"f2", "f3"} and raw_active in all_courses)
        )
        else None
    )

    topic_turns = _contiguous_topic_turns(scoped_turns) if is_discourse_continuation else scoped_turns
    conversation_history = _conversation_history_payload(topic_turns)

    f3_course_continuation = (
        is_discourse_continuation
        and latest_turn_dataset == "f3"
        and verified_active in all_courses
        and request.allow_generated_reference
    )
    f2_program_continuation = (
        is_discourse_continuation
        and latest_turn_dataset == "f2"
        and not verified_active
    )
    f2_course_continuation = (
        is_discourse_continuation
        and latest_turn_dataset == "f2"
        and verified_active in all_courses
    )
    f1_continuation = is_discourse_continuation and latest_turn_dataset == "f1"

    related_course_codes: list[str] = []
    if (
        verified_active in all_courses
        and (not is_style_followup or refers_to_related_course)
        and (
            f2_course_continuation
            or f3_course_continuation
            or refers_to_previous_course
            or refers_to_related_course
        )
    ):
        related_course_codes = _extract_related_turn_codes(
            verified_active, scoped_turns, all_courses, limit=6,
        )

    if f3_course_continuation or f2_course_continuation:
        selected_codes = list(
            dict.fromkeys(([verified_active] if verified_active else []) + related_course_codes)
        )[:8]
    elif f2_program_continuation or f1_continuation:
        selected_codes = []
    else:
        active_codes = [verified_active] if verified_active else []
        ranked_codes = [
            *verified_explicit,
            *title_codes,
            *(related_course_codes if refers_to_related_course else ()),
            *active_codes,
            *(related_course_codes if not refers_to_related_course else ()),
            *(code for _, code in scored[:6]),
        ]
        selected_codes = list(dict.fromkeys(ranked_codes))[:8]

    candidate_courses = {code: all_courses[code] for code in selected_codes}
    identified_codes = set(selected_codes).intersection([*verified_explicit, *title_codes])
    if verified_active in candidate_courses and (
        refers_to_previous_course
        or refers_to_related_course
        or (not explicit_codes and not identified_codes)
    ):
        identified_codes.add(verified_active)
        if not explicit_codes and not title_codes:
            identified_codes.update(c for c in related_course_codes if c in candidate_courses)
    elif refers_to_related_course and related_course_codes:
        identified_codes.update(c for c in related_course_codes if c in candidate_courses)
    course_payloads = {
        code: _serialize_course(course, answerer, program_scope)
        for code, course in candidate_courses.items()
    }

    is_pure_style_followup = (
        bool(scoped_turns)
        and is_style_followup
        and not explicit_codes
        and not title_codes
        and not unmatched_codes
        and not has_f1_signal
        and not has_f2_program_attr
        and not has_f2_course_attr
        and not _f3_topic_terms(q_words)
        and not _GUARD_BYPASS_TERMS.search(q_norm)
        and request.source_id is None
        and request.program_variant is None
    )
    style_followup_f3 = (
        is_pure_style_followup
        and latest_turn_dataset == "f3"
        and verified_active in all_courses
        and request.allow_generated_reference
    )
    style_followup_f2 = is_pure_style_followup and latest_turn_dataset == "f2"
    if style_followup_f3 or f3_course_continuation:
        has_f3_signal = True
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
    skip_f1 = (
        pure_f2
        or f3_course_continuation
        or f2_program_continuation
        or f2_course_continuation
        or (can_fast_route and not has_f1_signal and natural_program_framework)
        or (can_fast_route and not has_f1_signal and has_f3_signal and bool(identified_codes))
        or (can_fast_route and (style_followup_f3 or style_followup_f2))
    )
    skip_f3 = (
        pure_f2
        or f2_program_continuation
        or f2_course_continuation
        or f1_continuation
    )

    # Retrieve F1 chunks within selected major
    chunks: dict[str, GroundedChunkItem] = {}
    f1_choices: tuple[HUSSourceChoice, ...] = ()
    f1_scope_unavailable = False
    if request.dataset == "f1" or (request.dataset == "auto" and not skip_f1):
        all_f1 = [
            c for c in answerer.data.chunks("f1", major=request.major)
            if c.metadata.get("review_status") in {"include", "include_markdown"}
        ]
        clause = requested_text(request.question)
        edition_text, editions = _scope_query(clause)
        if request.version is not None and request.version != curriculum_version:
            editions.add(" ".join(_tokens(request.version)))
        available_years = {c.version for c in all_f1}
        editions.update(y for y in re.findall(r"\b(?:19|20)\d{2}\b", edition_text) if y in available_years)
        editions.update(re.findall(r"\b(?:ban|tai lieu|nguon|pdf|docx)(?: nam)? ((?:19|20)\d{2})\b", edition_text))
        variants = set(requested_program_variants(request.question))
        if request.program_variant:
            variants.add(request.program_variant)
        formats = set(re.findall(r"\b(?:ban|tai lieu|nguon|tep|file) (pdf|docx)\b", clause))
        f1_field = request.field if request.dataset == "f1" else None
        restricted = bool(editions or variants or formats or request.source_id or f1_field)
        eligible = {
            c.chunk_id: c for c in all_f1
            if (not editions or editions == {" ".join(_tokens(c.version))})
            and (not variants or variants == {c.metadata.get("program_variant")})
            and (not f1_field or c.metadata.get("field") == f1_field)
            and (not request.source_id or chunk_source_id(c) == request.source_id)
            and all(answerer._source_format_supported(RetrievalHit(c, 0.0, ()), fmt) for fmt in formats)
        }
        f1_scope_unavailable = restricted and not eligible

        f1_hits: list[RetrievalHit] = []
        active_parent_ids = tuple(eligible) if restricted else None
        if eligible:
            f1_hits = list(answerer.retriever.search(
                request.question,
                dataset="f1",
                major=request.major,
                field=f1_field,
                top_k=5,
                parent_ids=active_parent_ids,
            ))
            f1_hits = [hit for hit in f1_hits if eligible.get(hit.chunk.chunk_id) == hit.chunk]
            if restricted and len(f1_hits) < 2 and len({chunk_source_id(c) for c in eligible.values()}) == 1:
                seen_ids = {h.chunk.chunk_id for h in f1_hits}
                for c in eligible.values():
                    if c.chunk_id not in seen_ids and len(f1_hits) < 4:
                        f1_hits.append(RetrievalHit(c, 0.0, ()))

            # Rehydrate prior F1 chunks from the current corpus scope only when the
            # user has not switched to a course, program, new F1 field, or new edition.
            prior_f1_turns = (
                tuple(reversed(topic_turns))
                if f1_continuation
                else _contiguous_dataset_turns(scoped_turns, "f1")
            )
            f1_subject_switched = bool(
                explicit_codes or title_codes or unmatched_codes
                or has_f2_program_attr or (bool(identified_codes) and has_f2_course_attr)
            )
            if prior_f1_turns and not f1_subject_switched:
                newest_rehydrated = [
                    eligible[cid]
                    for cid in prior_f1_turns[0].evidence_ids
                    if cid in eligible
                ]
                newest_scopes = {
                    (c.version, c.metadata.get("program_variant"), chunk_source_id(c))
                    for c in newest_rehydrated
                }
                if len(newest_scopes) == 1:
                    prior_f1_scope = next(iter(newest_scopes))
                    rehydrated_f1: list[RAGChunk] = list(newest_rehydrated)
                    seen_rehydrated = {c.chunk_id for c in rehydrated_f1}
                    for older in prior_f1_turns[1:]:
                        for cid in older.evidence_ids:
                            c = eligible.get(cid)
                            if (
                                c is not None
                                and cid not in seen_rehydrated
                                and (c.version, c.metadata.get("program_variant"), chunk_source_id(c)) == prior_f1_scope
                            ):
                                seen_rehydrated.add(cid)
                                rehydrated_f1.append(c)

                    explicit_f1_field = (
                        request.field if request.dataset == "f1" and request.field
                        else (intent_field if intent_ds == "f1" else None)
                    )
                    prior_fields = {c.metadata.get("field") for c in rehydrated_f1 if c.metadata.get("field")}
                    f1_field_switched = bool(
                        explicit_f1_field and prior_fields and explicit_f1_field not in prior_fields
                    )
                    fresh_scopes = {
                        (h.chunk.version, h.chunk.metadata.get("program_variant"), chunk_source_id(h.chunk))
                        for h in f1_hits
                    }
                    f1_concrete_focus = bool(
                        explicit_f1_field
                        or active_parent_ids is not None
                        or any(len(h.matched_terms) >= 2 for h in f1_hits)
                    )
                    if not f1_field_switched:
                        if f1_continuation:
                            scoped_fresh = [
                                h for h in f1_hits
                                if (h.chunk.version, h.chunk.metadata.get("program_variant"), chunk_source_id(h.chunk))
                                == prior_f1_scope
                            ]
                            merged_f1: list[RetrievalHit] = [RetrievalHit(c, 0.0, ()) for c in rehydrated_f1[:5]]
                            seen_f1 = {h.chunk.chunk_id for h in merged_f1}
                            for h in scoped_fresh:
                                if h.chunk.chunk_id not in seen_f1 and len(merged_f1) < 5:
                                    seen_f1.add(h.chunk.chunk_id)
                                    merged_f1.append(h)
                            f1_hits = merged_f1
                        else:
                            if not f1_concrete_focus and f1_hits and (
                                prior_f1_scope not in fresh_scopes or len(fresh_scopes) > 1
                            ):
                                # Avoid letting a weak 1-term match mix or override the established F1 edition.
                                f1_hits = [
                                    h for h in f1_hits
                                    if (h.chunk.version, h.chunk.metadata.get("program_variant"), chunk_source_id(h.chunk))
                                    == prior_f1_scope
                                ]
                                fresh_scopes = {prior_f1_scope} if f1_hits else set()

                            can_merge_prior = (
                                not f1_hits
                                or (len(fresh_scopes) == 1 and prior_f1_scope in fresh_scopes)
                            )
                            if can_merge_prior:
                                fresh_before_rehydrate = len(f1_hits)
                                seen_f1 = {h.chunk.chunk_id for h in f1_hits}
                                for c in rehydrated_f1:
                                    if c.chunk_id not in seen_f1 and len(f1_hits) < 5:
                                        seen_f1.add(c.chunk_id)
                                        f1_hits.append(RetrievalHit(c, 0.0, ()))
                                if not f1_concrete_focus and fresh_before_rehydrate < 2 and len(f1_hits) < 5:
                                    prior_scope_ids = tuple(
                                        c.chunk_id for c in eligible.values()
                                        if (c.version, c.metadata.get("program_variant"), chunk_source_id(c))
                                        == prior_f1_scope
                                    )
                                    alt_query = prior_f1_turns[0].question[:MAX_ALT_QUERY_CHARS]
                                    if prior_scope_ids and alt_query:
                                        for hit in answerer.retriever.search(
                                            alt_query,
                                            dataset="f1",
                                            major=request.major,
                                            field=request.field if request.dataset == "f1" else None,
                                            top_k=5,
                                            parent_ids=prior_scope_ids,
                                        ):
                                            if (eligible.get(hit.chunk.chunk_id) == hit.chunk
                                                    and hit.chunk.chunk_id not in seen_f1 and len(f1_hits) < 5):
                                                seen_f1.add(hit.chunk.chunk_id)
                                                f1_hits.append(hit)

        for idx, hit in enumerate(f1_hits, 1):
            c = hit.chunk
            sid = chunk_source_id(c)
            scope_key = (c.version, c.metadata.get("program_variant"), sid, c.metadata["review_status"])
            chunks[f"f1_{idx}"] = GroundedChunkItem(f"f1_{idx}", hit, sid, scope_key)

        choice_pool = (
            [hit.chunk for hit in f1_hits]
            if len({item.scope_key[:3] for item in chunks.values()}) > 1 else eligible.values()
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
    if (curriculum_version and not unmatched_codes
            and (not request.program_variant or (
                program_scope and program_scope["program_variant"] == request.program_variant
            ))
            and (request.dataset == "f3" or (request.dataset == "auto" and not skip_f3))):
        f3_field = request.field if request.dataset == "f3" else None
        referenced_course = (
            verified_active if refers_to_previous_course and not explicit_codes
            and identified_codes == {verified_active} else None
        )
        if request.course_code:
            target_f3_codes = [request.course_code]
        elif refers_to_related_course and related_course_codes:
            target_f3_codes = related_course_codes[:3]
        elif referenced_course:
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
            if (f3_course_continuation or style_followup_f3) and verified_active:
                topics = _f3_topic_terms(q_words)
                f3_hits = (
                    _f3_topic_hits(request, answerer, curriculum_version, topics, [verified_active])
                    if topics else []
                )
                for topic in sorted(topics):
                    refs = tuple(
                        f"f3_{idx}" for idx, hit in enumerate(f3_hits, 1)
                        if f" {topic} " in _f3_title(hit.chunk)
                    )
                    if refs:
                        f3_topic_evidence[topic] = refs
                course_f3_chunks = list(answerer.data.chunks(
                    "f3",
                    major=request.major,
                    version=curriculum_version,
                    course_code=verified_active,
                    field=f3_field,
                    allow_generated=True,
                ))
                course_f3_by_id = {c.chunk_id: c for c in course_f3_chunks}
                seen_f3 = {hit.chunk.chunk_id for hit in f3_hits}
                rehydrate_turns = (
                    tuple(reversed(topic_turns))
                    if f3_course_continuation
                    else _contiguous_dataset_turns(scoped_turns, "f3")
                )
                for turn in rehydrate_turns:
                    for cid in turn.evidence_ids:
                        c = course_f3_by_id.get(cid)
                        if c is not None and cid not in seen_f3 and len(f3_hits) < 6:
                            seen_f3.add(cid)
                            f3_hits.append(RetrievalHit(c, 0.0, ()))
                for c in course_f3_chunks:
                    if c.chunk_id not in seen_f3 and len(f3_hits) < 6:
                        seen_f3.add(c.chunk_id)
                        f3_hits.append(RetrievalHit(c, 0.0, ()))
            else:
                topics = _f3_topic_terms(q_words)
                topic_codes = ([request.course_code] if request.course_code
                               else [referenced_course] if referenced_course
                               else explicit_codes or sorted(identified_codes))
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
                        field=f3_field,
                        top_k=5,
                        allow_generated=True,
                    ):
                        if hit.chunk.chunk_id not in seen_f3 and len(f3_hits) < 6 and added_for_code < per_course_cap:
                            seen_f3.add(hit.chunk.chunk_id)
                            f3_hits.append(hit)
                            added_for_code += 1
                if not target_f3_codes:
                    for hit in answerer.retriever.search(
                        request.question,
                        dataset="f3",
                        major=request.major,
                        version=curriculum_version,
                        field=f3_field,
                        top_k=5,
                        allow_generated=True,
                    ):
                        if hit.chunk.chunk_id not in seen_f3 and len(f3_hits) < 6:
                            seen_f3.add(hit.chunk.chunk_id)
                            f3_hits.append(hit)

                # Rehydrate prior F3 chunks through the scoped corpus only (never when
                # consent is off or when the user switched to an explicit new/unmatched course).
                fresh_f3_count = len(f3_hits)
                prior_f3_turns = _contiguous_dataset_turns(scoped_turns, "f3")
                explicit_new_courses = ({request.course_code} if request.course_code
                                        else set(verified_explicit) | set(title_codes))
                if prior_f3_turns and not unmatched_codes:
                    allowed_f3_by_id = {
                        c.chunk_id: c
                        for c in answerer.data.chunks(
                            "f3", major=request.major, version=curriculum_version,
                            field=f3_field, allow_generated=True,
                        )
                    }
                    if explicit_new_courses:
                        allowed_f3_codes: set[str] | None = explicit_new_courses
                    elif referenced_course:
                        allowed_f3_codes = {referenced_course}
                    elif target_f3_codes:
                        allowed_f3_codes = set(target_f3_codes)
                    else:
                        allowed_f3_codes = None

                    rehydrated_f3: list[RAGChunk] = []
                    seen_rehydrated_f3: set[str] = set()
                    for turn in prior_f3_turns:
                        for cid in turn.evidence_ids:
                            c = allowed_f3_by_id.get(cid)
                            if c is None or cid in seen_rehydrated_f3:
                                continue
                            c_code = c.metadata.get("course_code")
                            if allowed_f3_codes is not None and c_code not in allowed_f3_codes:
                                continue
                            seen_rehydrated_f3.add(cid)
                            rehydrated_f3.append(c)

                    for c in rehydrated_f3:
                        if c.chunk_id not in seen_f3 and len(f3_hits) < 6:
                            seen_f3.add(c.chunk_id)
                            f3_hits.append(RetrievalHit(c, 0.0, ()))

                    prior_f3_code = prior_f3_turns[0].course_code
                    can_alt_f3 = (
                        fresh_f3_count == 0
                        and len(f3_hits) < 6
                        and (not explicit_new_courses or (prior_f3_code in explicit_new_courses))
                        and (not referenced_course or active_course_has_f3_profile is not False)
                    )
                    if can_alt_f3:
                        alt_query = prior_f3_turns[0].question[:MAX_ALT_QUERY_CHARS]
                        alt_course = (
                            referenced_course
                            or (prior_f3_code if allowed_f3_codes is None or prior_f3_code in allowed_f3_codes else None)
                            or (target_f3_codes[0] if len(target_f3_codes) == 1 else None)
                        )
                        if alt_query:
                            for hit in answerer.retriever.search(
                                alt_query,
                                dataset="f3",
                                major=request.major,
                                version=curriculum_version,
                                course_code=alt_course,
                                field=f3_field,
                                top_k=5,
                                allow_generated=True,
                            ):
                                c_code = hit.chunk.metadata.get("course_code")
                                if allowed_f3_codes is not None and c_code not in allowed_f3_codes:
                                    continue
                                if hit.chunk.chunk_id not in seen_f3 and len(f3_hits) < 6:
                                    seen_f3.add(hit.chunk.chunk_id)
                                    f3_hits.append(hit)

                if not f3_hits and target_f3_codes:
                    # Ensure overview/objectives are visible when phrasing is abstract
                    for code in target_f3_codes:
                        if code == referenced_course and active_course_has_f3_profile is False:
                            continue
                        for c in answerer.data.chunks(
                            "f3", major=request.major, version=curriculum_version,
                            course_code=code, field=f3_field, allow_generated=True,
                        )[:4]:
                            if c.chunk_id not in seen_f3 and len(f3_hits) < 6:
                                seen_f3.add(c.chunk_id)
                                f3_hits.append(RetrievalHit(c, 0.0, ()))
                        if f3_hits:
                            break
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

    wire_f2_program = (
        None
        if (f3_course_continuation or f2_course_continuation or f1_continuation)
        else program_payload
    )
    wire_f2_candidate_courses = (
        []
        if (f2_program_continuation or f1_continuation)
        else list(course_payloads.values())
    )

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
        "f2_program": wire_f2_program,
        "f2_candidate_courses": wire_f2_candidate_courses,
        "retrieved_chunks": wire_chunks,
        "f1_available_sources": [c.model_dump(mode="json") for c in f1_choices],
        "f3_consent_state": {
            "allow_generated_reference": request.allow_generated_reference,
            "locked_courses_with_ai_profile": f3_locked_courses,
            "has_locked_ai_topic_match": has_locked_f3_hits,
        },
    }

    if related_course_codes and not (f2_program_continuation or f1_continuation):
        wire_payload["related_course_codes"] = list(related_course_codes)

    if is_discourse_continuation:
        wire_payload["active_topic_anchor"] = {
            "mode": "continue_latest_turn",
            "dataset": latest_turn_dataset,
            "course_code": verified_active if latest_turn_dataset in {"f2", "f3"} else None,
        }
        if refers_to_related_course and related_course_codes:
            wire_payload["active_topic_anchor"]["related_course_codes"] = list(related_course_codes)

    if conversation_history:
        wire_payload["conversation_history"] = list(conversation_history)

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
        conversation_history=conversation_history,
        f1_scope_unavailable=f1_scope_unavailable,
    )


_COURSE_FIELD_LABELS = {
    "hours": "Số giờ học",
    "name_en": "Tên tiếng Anh",
    "course_group": "Nhóm học phần",
    "course_type": "Loại học phần",
}
_MISSING_COURSE_VALUE = "chưa có dữ kiện trong nguồn đã lưu."


def _render_course_fields(
    course: dict[str, Any],
    fields: tuple[str, ...],
    *,
    style: str | None = None,
    resolved_prerequisites: Sequence[tuple[str, str | None, str | None]] = (),
    primary_citation_id: str | None = None,
) -> tuple[dict[str, Any], str]:
    values = {}
    lines = [f"{course['course_code']} — {course['course_name']}"]
    type_labels = {"required": "Bắt buộc", "elective": "Tự chọn", "thesis": "Khóa luận"}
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
            lines.append(f"Loại học phần: {type_labels.get(values[field], values[field])}")
        elif field == "course_info":
            values[field] = {"course_name": course["course_name"], "credits": course["credits"]}
        else:
            values[field] = course[field]
    if "credits" in fields or "course_info" in fields:
        credits = course["credits"]
        lines.append(f"Số tín chỉ: {credits if credits is not None else _MISSING_COURSE_VALUE}")
    if style == "concise":
        header = f"{course['course_code']} — {course['course_name']}"
        parts: list[str] = []
        if "credits" in fields or "course_info" in fields:
            credits = course["credits"]
            parts.append(f"{credits} tín chỉ" if credits is not None else f"Số tín chỉ: {_MISSING_COURSE_VALUE}")
        for field in fields:
            if field in {"credits", "course_info", "name", "course_code"}:
                continue
            if field in _COURSE_FIELD_LABELS and values[field] is None:
                parts.append(f"{_COURSE_FIELD_LABELS[field]}: {_MISSING_COURSE_VALUE}")
            elif field == "prerequisites":
                rows = list(dict.fromkeys(values[field]))
                joined = "; ".join(row or "không ghi trong dòng nguồn" for row in rows)
                parts.append(f"Tiên quyết (nguồn): {joined}")
                if resolved_prerequisites:
                    resolved_bits = [
                        (
                            f"{pc} — {pname} [{pcid}]"
                            if (pname is not None and pcid is not None)
                            else (f"{pc} — {pname}" if pname is not None else f"{pc} (chưa có trong danh mục)")
                        )
                        for pc, pname, pcid in resolved_prerequisites
                    ]
                    parts.append(f"Học phần tương ứng: {'; '.join(resolved_bits)}")
            elif field == "hours":
                h = values[field]
                h_bits = [
                    f"{label} {h.get(k) if h.get(k) is not None else 'chưa ghi'}"
                    for k, label in (("lecture", "LT"), ("practice", "TH"), ("self_study", "Tự học"))
                ]
                parts.append("Giờ học: " + ", ".join(h_bits))
            elif field == "name_en":
                parts.append(f"Tên tiếng Anh: {values[field]}")
            elif field == "course_group":
                parts.append(f"Nhóm: {values[field]}")
            elif field == "course_type":
                parts.append(f"Loại: {type_labels.get(values[field], values[field])}")
        return values, f"{header}: {'; '.join(parts)}" if parts else header

    resolved_block: list[str] = []
    if resolved_prerequisites and "prerequisites" in fields:
        resolved_block.append("")
        resolved_block.append("Học phần tương ứng trong chương trình đang chọn:")
        for pc, pname, pcid in resolved_prerequisites:
            if pname is not None and pcid is not None:
                resolved_block.append(f"- {pc} — {pname} [{pcid}]")
            elif pname is not None:
                resolved_block.append(f"- {pc} — {pname}")
            else:
                resolved_block.append(f"- {pc} — chưa có trong danh mục ngành/phiên bản đang chọn")

    if style in {"detailed", "full"}:
        detail_lines = [
            f"Mã học phần: {course['course_code']}",
            f"Tên học phần: {course['course_name']}",
            *lines[1:],
        ]
        if "prerequisites" in fields:
            detail_lines.append(f"Trạng thái tiên quyết theo nguồn: {course['prerequisite_status']}")
        if resolved_block:
            if primary_citation_id:
                detail_lines[0] = f"{detail_lines[0]} [{primary_citation_id}]"
            detail_lines.extend(resolved_block)
        return values, "\n".join(detail_lines)
    if resolved_block:
        if primary_citation_id:
            lines[0] = f"{lines[0]} [{primary_citation_id}]"
        lines.extend(resolved_block)
    return values, "\n".join(lines)


def _render_program_group_concise(row: dict[str, Any], citation_id: int) -> str:
    credit_bits: list[str] = []
    if row.get("min_credits_if_selected") is not None:
        credit_bits.append(f"tối thiểu {row['min_credits_if_selected']} TC nếu chọn")
    if row.get("offered_credits") is not None:
        credit_bits.append(f"liệt kê {row['offered_credits']} TC")
    suffix = f" ({'; '.join(credit_bits)})" if credit_bits else ""
    return f"- Nhóm {row['group_key']} — {row['group_title']}{suffix} [{citation_id}]"


def _detect_prior_f2_program_tier(ctx: GroundedEvidenceContext) -> str | None:
    if not ctx.conversation_history:
        return None
    latest = ctx.conversation_history[-1]
    if latest.get("dataset") != "f2" or latest.get("course_code") is not None:
        return None
    reply = str(latest.get("reply") or "").lstrip()
    if reply.startswith("Đã hiển thị toàn bộ dữ kiện chi tiết nhất"):
        return "ceiling"
    if reply.startswith("### Khung chương trình (Chi tiết đầy đủ)"):
        return "full"
    if reply.startswith("### Khung chương trình —"):
        return "detailed"
    if reply.startswith("- Nhóm "):
        return "concise"
    return "overview"


def _format_program_group_course(
    course: F2Course,
    answerer,
    program_scope,
    *,
    full: bool,
) -> str:
    type_labels = {
        "required": "bắt buộc",
        "compulsory": "bắt buộc",
        "elective": "tự chọn",
        "thesis": "khóa luận",
    }
    raw_credits = [r.get("credits_in_source") for r in course.source_rows]
    credits = raw_credits[0] if raw_credits and all(v == raw_credits[0] for v in raw_credits) else None
    credits_str = f"{credits} TC" if credits is not None else "chưa rõ TC"
    course_type = course.membership.get("course_type")
    type_label = type_labels.get(course_type, course_type or "chưa rõ")
    base = f"- {course.course_code} — {course.course['course_name']} ({credits_str}, {type_label})"
    if not full:
        return base

    extra_parts: list[str] = []
    name_en_res = answerer.citation_resolver.course_metadata(
        course, "name_en", program_scope=program_scope,
    )
    if name_en_res is not None and name_en_res[0]:
        extra_parts.append(f"Tên tiếng Anh: {name_en_res[0]}")

    hours_res = answerer.citation_resolver.course_metadata(
        course, "hours", program_scope=program_scope,
    )
    if hours_res is not None and isinstance(hours_res[0], Mapping):
        hours_map = hours_res[0]
        hour_bits = [
            f"{label} {hours_map[k]}"
            for k, label in (("lecture", "LT"), ("practice", "TH"), ("self_study", "Tự học"))
            if hours_map.get(k) is not None
        ]
        if hour_bits:
            extra_parts.append("Giờ: " + "/".join(hour_bits))

    prereq_rows = list(dict.fromkeys(
        text
        for row in course.source_rows
        if (text := (row.get("prerequisite_source_text") or "").strip())
    ))
    if prereq_rows:
        extra_parts.append("Tiên quyết (nguồn): " + "; ".join(prereq_rows))

    return f"{base} — {'; '.join(extra_parts)}" if extra_parts else base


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
    f2_style: str | None = None,
    f2_group_keys: tuple[str, ...] | None = None,
) -> HUSAnswer:
    identity = answerer.data.release_identity
    resolver = answerer.citation_resolver
    base_kwargs = {
        "major": ctx.request.major,
        "version": ((ctx.curriculum_version or ctx.request.version)
                    if dataset in {"f2", "f3"} else ctx.request.version),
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
            cite = resolver.chunk(chunk, quote, number, quote_span=item.hit.quote_span)
            if cite.metadata.get("chunk_id") != chunk.chunk_id:
                cite = cite.model_copy(update={"metadata": {**cite.metadata, "chunk_id": chunk.chunk_id}})
            citations.append(cite)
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
        cited_course_row_ids: dict[str, str] = {}

        for code, course_fields in course_plan.items():
            course = ctx.candidate_courses[code]
            course_values[code], rendered = _render_course_fields(
                ctx.course_payloads[code], course_fields, style=f2_style,
            )
            if all(value is None for value in course_values[code].values()):
                sections.append(rendered)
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
                    first_cid: str | None = None
                    for idx, row in enumerate(course.source_rows, 1):
                        cid = str(next_num)
                        if first_cid is None:
                            first_cid = cid
                        cite = resolver.course_row(course, row, idx, json.dumps(row, ensure_ascii=False))
                        citations.append(cite.model_copy(update={
                            "citation_id": cid, "metadata": {**cite.metadata, "course_code": code},
                        }))
                        next_num += 1
                    if first_cid is not None:
                        cited_course_row_ids.setdefault(code, first_cid)
                    added_course_row = True

            resolved_entries: list[tuple[str, str | None, str | None]] = []
            if "prerequisites" in course_fields:
                prereq_codes = _extract_prerequisite_codes(course.source_rows, exclude_code=code)
                for pcode in prereq_codes:
                    pcourse = ctx.all_courses.get(pcode)
                    if pcourse is not None and pcourse.source_rows:
                        if pcode in cited_course_row_ids:
                            pcid = cited_course_row_ids[pcode]
                        else:
                            prow = pcourse.source_rows[0]
                            pcite = resolver.course_row(
                                pcourse, prow, 1, json.dumps(prow, ensure_ascii=False),
                            )
                            pcid = str(next_num)
                            citations.append(pcite.model_copy(update={
                                "citation_id": pcid,
                                "metadata": {
                                    **pcite.metadata,
                                    "course_code": pcode,
                                    "citation_role": "prerequisite_reference",
                                },
                            }))
                            cited_course_row_ids[pcode] = pcid
                            next_num += 1
                        resolved_entries.append((pcode, pcourse.course["course_name"], pcid))
                    else:
                        resolved_entries.append((pcode, None, None))
                if resolved_entries:
                    _, rendered = _render_course_fields(
                        ctx.course_payloads[code],
                        course_fields,
                        style=f2_style,
                        resolved_prerequisites=resolved_entries,
                        primary_citation_id=cited_course_row_ids.get(code),
                    )
            sections.append(rendered)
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
                if f2_style == "concise":
                    sections.append(
                        f"{program['major_name']} ({ctx.curriculum_version}): "
                        f"tổng tín chỉ yêu cầu {val['credits_required']}."
                    )
                elif f2_style in {"detailed", "full"}:
                    sections.append(
                        f"{program['major_name']} ({ctx.curriculum_version}) — "
                        f"Tổng tín chỉ yêu cầu theo chương trình: {val['credits_required']}."
                    )
                else:
                    sections.append(f"Tổng tín chỉ yêu cầu theo chương trình: {val['credits_required']}.")
                if note := program.get("source_note"):
                    sections.append(f"Ghi chú nguồn: {note}")
                citations.append(
                    resolver.program_record(program, {**val, "note": program.get("source_note")}, next_num)
                )
                next_num += 1
            else:
                if f2_group_keys is not None:
                    target_rows = [ctx.group_records[k] for k in f2_group_keys if k in ctx.group_records]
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

                effective_style = f2_style
                if (
                    pfield == "program_groups"
                    and f2_style in {"detailed", "full"}
                    and f2_group_keys is None
                    and not ctx.requested_group_keys
                ):
                    prev_tier = _detect_prior_f2_program_tier(ctx)
                    if prev_tier in {"full", "ceiling"}:
                        effective_style = "ceiling"
                    elif prev_tier == "detailed":
                        effective_style = "full"
                    else:
                        effective_style = f2_style

                if pfield == "program_groups" and effective_style == "ceiling":
                    target_keys = [row["group_key"] for row in target_rows]
                    preferred_groups = [k for k in ("V.1", "V.2.2") if k in target_keys]
                    sample_groups = list(dict.fromkeys([*preferred_groups, *target_keys]))[:2]
                    sample_groups_text = (
                        ", ".join(f"nhóm {k}" for k in sample_groups)
                        if sample_groups else "từng nhóm cụ thể"
                    )
                    sample_codes = sorted(ctx.all_courses)[:3]
                    sample_codes_text = ", ".join(sample_codes) if sample_codes else "mã học phần cụ thể"
                    sections.append(
                        f"Đã hiển thị toàn bộ dữ kiện chi tiết nhất của khung chương trình "
                        f"{program['major_name']} ({ctx.curriculum_version}) trong Quyết định đã lưu "
                        f"(gồm tổng tín chỉ, {len(target_rows)} nhóm kiến thức, danh sách {len(ctx.all_courses)} "
                        f"học phần kèm tín chỉ, tên tiếng Anh, giờ học và dòng tiên quyết theo nguồn). [{next_num}]"
                    )
                    sections.append(
                        "Nguồn chính thức cấp khung chương trình hiện không có thêm trường dữ kiện sâu hơn. "
                        "Bạn có thể hỏi tiếp theo một trong các hướng sau:\n"
                        f"- Xem chi tiết riêng từng nhóm kiến thức (ví dụ: {sample_groups_text}).\n"
                        f"- Hỏi nội dung kiến thức/mục tiêu học phần (F3) hoặc tra cứu riêng từng môn "
                        f"(ví dụ: {sample_codes_text}).\n"
                        "- Hỏi giới thiệu ngành, mục tiêu đào tạo hoặc cơ hội nghề nghiệp (F1), "
                        "hoặc mở trực tiếp PDF Quyết định trong thẻ trích dẫn bên dưới."
                    )
                    citations.append(
                        resolver.program_record(
                            program,
                            {
                                "credits_required": program.get("credits_required"),
                                "group_count": len(target_rows),
                                "catalog_course_count": len(ctx.all_courses),
                            },
                            next_num,
                        )
                    )
                    next_num += 1
                    facts["presentation_style"] = "ceiling"
                    facts["detail_ceiling_reached"] = True
                elif pfield == "program_groups" and effective_style in {"detailed", "full"}:
                    header = (
                        f"### Khung chương trình — {program['major_name']} ({ctx.curriculum_version})"
                        if effective_style == "detailed"
                        else f"### Khung chương trình (Chi tiết đầy đủ) — "
                        f"{program['major_name']} ({ctx.curriculum_version})"
                    )
                    credits_required = program.get("credits_required")
                    summary_line = (
                        f"Tổng tín chỉ yêu cầu: {credits_required} | "
                        f"Danh mục có {len(ctx.all_courses)} học phần [{next_num}]"
                        if credits_required is not None
                        else f"Danh mục có {len(ctx.all_courses)} học phần [{next_num}]"
                    )
                    summary_block = f"{header}\n{summary_line}"
                    if program.get("source_note"):
                        summary_block += f"\nGhi chú chương trình: {program['source_note']}"
                    sections.append(summary_block)
                    citations.append(
                        resolver.program_record(
                            program,
                            {
                                "credits_required": credits_required,
                                "catalog_course_count": len(ctx.all_courses),
                            },
                            next_num,
                        )
                    )
                    next_num += 1

                    for row, row_val in zip(target_rows, vals, strict=True):
                        members = sorted(
                            (
                                c for c in ctx.all_courses.values()
                                if c.membership.get("course_group") == row["group_key"]
                            ),
                            key=lambda c: c.course_code,
                        )
                        sections.append(
                            render_program_group(
                                row,
                                next_num,
                                overview=True,
                                course_count=len(members),
                                dedupe_note=True,
                            )
                        )
                        citations.append(resolver.program_record(row, row_val, next_num))
                        next_num += 1
                        if members:
                            pointers = sorted({
                                m.provenance["portable_record"]["citation"]["json_pointer"]
                                for m in members
                            })
                            m_cite = resolver.program_record(
                                row,
                                {
                                    "group_key": row["group_key"],
                                    "course_codes": [m.course_code for m in members],
                                },
                                next_num,
                            ).model_copy(update={
                                "locator": {
                                    "evidence_path": "evidence/canonical_f2.json",
                                    "json_pointers": pointers,
                                },
                            })
                            citations.append(m_cite)
                            next_num += 1
                            facts.setdefault("courses", []).extend(
                                {
                                    "course_code": m.course_code,
                                    "course_name": m.course["course_name"],
                                    "course_type": m.membership.get("course_type"),
                                }
                                for m in members
                            )
                            sections.append("\n".join(
                                _format_program_group_course(
                                    m, answerer, program_scope, full=(effective_style == "full"),
                                )
                                for m in members
                            ))
                    facts["presentation_style"] = effective_style
                else:
                    concise_group_lines: list[str] = []
                    include_group_courses = (
                        effective_style != "concise"
                        or bool(ctx.requested_group_keys)
                        or any(w in _tokens(ctx.request.question) for w in ("mon", "hoc", "course", "courses"))
                    )
                    for row, row_val in zip(target_rows, vals, strict=True):
                        if effective_style == "concise":
                            concise_group_lines.append(_render_program_group_concise(row, next_num))
                        else:
                            sections.append(
                                render_program_group(
                                    row,
                                    next_num,
                                    overview=(
                                        False
                                        if effective_style in {"detailed", "full"}
                                        else pfield == "program_groups"
                                    ),
                                )
                            )
                        citations.append(resolver.program_record(row, row_val, next_num))
                        next_num += 1
                        gk = row["group_key"]
                        group_map = (ctx.wire_payload.get("f2_program") or {}).get("group_courses") or {}
                        if include_group_courses and gk in group_map:
                            if concise_group_lines:
                                sections.append("\n".join(concise_group_lines))
                                concise_group_lines.clear()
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
                    if concise_group_lines:
                        sections.append("\n".join(concise_group_lines))
                    if effective_style == "concise":
                        facts["presentation_style"] = "concise"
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
