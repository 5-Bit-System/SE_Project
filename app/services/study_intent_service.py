"""One resolver for form/text/model/history; no course facts or storage writes."""

import re
import unicodedata
from dataclasses import dataclass, field

from app.models import Catalog, StructuredPreference
from app.recommendation.constraint_parser import fold, parse_constraints
from app.recommendation.preference import preference_updates
from app.recommendation.vocabulary import CAREER_ALIASES, TOPIC_ALIASES, preference_vocabulary
from app.schemas.study_intent import FormInput, IntentDiagnostics, StudyIntentState

LIMITS = {"target_credits": 30, "target_course_count": 20}
WORKLOAD_RANGES = {"light": (14, 17), "moderate": (18, 20), "heavy": (21, 30)}
_TOKEN_PUNCT = " \t\r\n.,;:!?\"'()[]{}"


def _normalize_label_tokens(values: list[str] | None) -> list[str]:
    cleaned: list[str] = []
    for item in values or ():
        token = str(item).strip(_TOKEN_PUNCT)
        if token and token not in cleaned:
            cleaned.append(token)
    return cleaned
# Folded text that does not, by itself, carry a study goal.
_NOOP_PREFIX = re.compile(
    r"^\s*(?:chao|cam on|thanks|thank you|ok|oke|uh|u|vang|da|duoc|hello|hi|hey|help|giup)\b")
_GENERIC_REQUEST = re.compile(r"\b(?:goi y|recommend|suggest|tu van|help|giup)\b")
_STUDY_HINT = re.compile(
    r"\b(?:hoc|mon|tin chi|ky toi|ki toi|dinh huong|nganh|chuong trinh|"
    r"xay dung|he thong|muon|thich|career|course|credit|study|learn|build|system)\b")

_BARE_ALIASES = {
    fold(a) for vals in (*TOPIC_ALIASES.values(), *CAREER_ALIASES.values()) for a in vals
} | {fold(k) for k in (*TOPIC_ALIASES, *CAREER_ALIASES)}
_EXPLICIT_COURSE_CODE_RE = re.compile(r"[a-z]{2,}\d{2,}[a-z0-9]*")
_GENERIC_COURSE_TITLES = frozenset({
    "tu chon", "bat buoc", "elective", "required",
    "co ban", "nang cao", "thuc hanh", "ly thuyet", "nghien cuu",
})
_COURSE_PREFIX_RE = re.compile(r"(?<!\w)(?:mon|hoc\s+phan|course)\s+$")
_CLAUSE_SPLIT_RE = re.compile(r"[,.;!?]|\bnhung\b|\bbut\b")
_COURSE_NEGATION_RE = re.compile(
    r"(?:khong con|khong|chua|tranh|bo|loai tru|loai|not|avoid|don't|exclude|skip|drop)(?:\s+\w+){0,3}\s*$"
)
_SUBSTANTIVE_FILLER_WORDS = frozenset({
    "toi", "minh", "em", "ban", "muon", "can", "thich", "hoc", "dang", "ky",
    "uu", "tien", "mon", "phan", "bo", "loai", "tru", "tranh", "khong",
    "chua", "va", "them", "cung", "cho", "voi", "di", "nhe", "nha", "a",
    "i", "want", "to", "take", "study", "learn", "course", "courses",
    "prefer", "exclude", "skip", "drop", "avoid", "not", "and", "also", "please",
})


def _fold_with_index_map(text: str) -> tuple[str, list[int]]:
    nfc = unicodedata.normalize("NFC", text)
    folded_chars: list[str] = []
    index_map: list[int] = []
    for idx, ch in enumerate(nfc):
        for out_ch in fold(ch):
            folded_chars.append(out_ch)
            index_map.append(idx)
    return "".join(folded_chars), index_map


def _extract_course_mentions(message: str, catalog: Catalog) -> tuple[list[str], list[str], str]:
    if not message or not catalog.courses:
        return [], [], message
    nfc_message = unicodedata.normalize("NFC", message)
    folded_message, index_map = _fold_with_index_map(nfc_message)
    if not folded_message:
        return [], [], message

    candidates: list[tuple[int, str, str, bool]] = []
    seen_candidates: set[tuple[str, str, bool]] = set()
    for course in catalog.courses:
        folded_code = fold(course.code).strip()
        if _EXPLICIT_COURSE_CODE_RE.fullmatch(folded_code):
            pattern = rf"(?<!\w){re.escape(folded_code)}(?!\w)"
            key = (pattern, course.code, False)
            if key not in seen_candidates:
                seen_candidates.add(key)
                candidates.append((len(folded_code), pattern, course.code, False))

        for raw_name in (course.name, course.name_en):
            if not raw_name:
                continue
            words = [w for w in fold(raw_name).split() if w]
            folded_name = " ".join(words)
            if (
                course.requirement_type != "graduation"
                and len(words) >= 3
                and len(folded_name) >= 12
                and folded_name not in _BARE_ALIASES
            ):
                pattern = r"(?<!\w)" + r"\s+".join(re.escape(w) for w in words) + r"(?!\w)"
                key = (pattern, course.code, False)
                if key not in seen_candidates:
                    seen_candidates.add(key)
                    candidates.append((len(folded_name), pattern, course.code, False))
            elif len(words) >= 2 and len(folded_name) >= 6 and folded_name not in _GENERIC_COURSE_TITLES:
                pattern = (
                    r"(?<!\w)(?:mon|hoc\s+phan|course)\s+("
                    + r"\s+".join(re.escape(w) for w in words)
                    + r")(?!\w)"
                )
                key = (pattern, course.code, True)
                if key not in seen_candidates:
                    seen_candidates.add(key)
                    candidates.append((len(folded_name), pattern, course.code, True))

    candidates.sort(key=lambda item: (-item[0], item[3], item[2]))

    requested_course_codes: list[str] = []
    excluded_course_codes: list[str] = []
    matched_spans: list[tuple[int, int]] = []
    remove_spans: list[tuple[int, int]] = []

    for _, pattern, course_code, requires_prefix in candidates:
        for match in re.finditer(pattern, folded_message):
            span_start, span_end = (match.start(1), match.end(1)) if requires_prefix else match.span()
            if any(not (span_end <= ms or span_start >= me) for ms, me in matched_spans):
                continue
            matched_spans.append((span_start, span_end))

            remove_start = span_start
            prefix_match = _COURSE_PREFIX_RE.search(folded_message[:span_start])
            if prefix_match:
                remove_start = prefix_match.start()
            elif requires_prefix:
                remove_start = match.start(0)
            remove_spans.append((remove_start, span_end))

            clause_prefix = _CLAUSE_SPLIT_RE.split(folded_message[:remove_start])[-1]
            if _COURSE_NEGATION_RE.search(clause_prefix):
                if course_code not in excluded_course_codes:
                    excluded_course_codes.append(course_code)
            elif course_code not in requested_course_codes:
                requested_course_codes.append(course_code)

    if not remove_spans:
        return [], [], message

    nfc_chars = list(nfc_message)
    for f_start, f_end in remove_spans:
        if f_start < f_end:
            nfc_start = index_map[f_start]
            nfc_end = index_map[f_end - 1] + 1
            for idx in range(nfc_start, nfc_end):
                nfc_chars[idx] = " "
    return requested_course_codes, excluded_course_codes, "".join(nfc_chars)


def _has_substantive_intent_text(text: str) -> bool:
    cleaned = re.sub(r"[^\w\s]", " ", fold(text))
    tokens = [tok for tok in cleaned.split() if tok]
    return any(tok not in _SUBSTANTIVE_FILLER_WORDS for tok in tokens)


@dataclass
class ResolvedStudyIntent:
    preference: StructuredPreference
    max_credits: int
    max_courses: int
    diagnostics: IntentDiagnostics
    state: StudyIntentState
    requested_course_codes: list[str] = field(default_factory=list)
    excluded_course_codes: list[str] = field(default_factory=list)


def resolve_study_intent(message: str, catalog: Catalog, *, form_input: FormInput | None = None,
                         legacy_preference: StructuredPreference | None = None,
                         previous_state: StudyIntentState | None = None,
                         history=(), extractor=None, max_credits=18, max_courses=5) -> ResolvedStudyIntent:
    state = previous_state.model_copy(deep=True) if previous_state else StudyIntentState()
    diagnostics = IntentDiagnostics()
    # Compatibility for standalone callers: bounded ordered user-only replay.
    # Authenticated APIs supply server state instead, never trust client history as state.
    if previous_state is None:
        if len(history) >= 20:
            state.questions.append("history: lịch sử bị giới hạn; hãy xác nhận lại giới hạn học kỳ.")
        for item in history[-20:]:
            if item.role != "user":
                continue
            replay = resolve_study_intent(item.content[:1000], catalog, previous_state=state,
                                          max_credits=max_credits, max_courses=max_courses)
            state = replay.state
    previous = StructuredPreference.model_validate(state.values)
    requested_courses, excluded_courses, remaining_message = _extract_course_mentions(message, catalog)
    has_course_mentions = bool(requested_courses or excluded_courses)
    parse_text = remaining_message if has_course_mentions else message
    rules = preference_updates(parse_text)
    constraints = parse_constraints(parse_text)
    ruled_fields = {u.field for u in [*rules, *constraints.updates]}
    excluded = set(state.excluded_topics)
    if legacy_preference is not None and previous_state is None:
        # Legacy preference is an input, never a reason to skip the current text.
        for field in legacy_preference.model_fields_set - {"raw_goal", "career_goal"}:
            value = getattr(legacy_preference, field)
            if value is not None and value != []:
                state.values[field] = value
                state.field_sources[field] = "legacy_form"
    if form_input:
        state.workload_policy = state.workload_policy or form_input.values.workload is not None
        for field in form_input.explicit_fields:
            value = getattr(form_input.values, field)
            state.values[field] = value
            state.field_sources[field] = "explicit_form"
            state.questions = [q for q in state.questions if not q.startswith(field + ":")]

    applied_any = False
    if extractor and ((not has_course_mentions) or _has_substantive_intent_text(remaining_message)):
        before_proposal = state.model_copy(deep=True)
        try:
            proposed = (extractor.extract_update(parse_text, previous) if hasattr(extractor, "extract_update")
                        else extractor.extract(parse_text))
            if isinstance(proposed, dict):
                from app.recommendation.feature_extractor import ChatFeatures
                proposed = ChatFeatures.model_validate(proposed)
            if not isinstance(proposed, StructuredPreference):
                raise ValueError("Invalid extractor contract")
            diagnostics.extraction_source = "llm"
            for field in proposed.model_fields_set - {"raw_goal"}:
                value = getattr(proposed, field)
                if field in LIMITS:
                    if value is not None and field not in ruled_fields:
                        state.questions.append(f"{field}: hãy xác nhận giới hạn bằng số nguyên và đơn vị rõ ràng.")
                    continue  # A model never sets or removes a hard limit.
                if field == "course_type_mode" and value == "only" and field not in ruled_fields:
                    diagnostics.questions.append("course_type: hãy xác nhận bạn chỉ muốn loại môn này hay chỉ ưu tiên.")
                    continue
                if value is None or value == []:
                    continue
                if field in {"interest_topics", "career_paths"}:
                    value = _normalize_label_tokens(value)
                    allowed = preference_vocabulary(catalog)["topics" if field == "interest_topics" else "career_paths"]
                    if not set(value) <= set(allowed):
                        raise ValueError("Unknown label")
                    if field == "interest_topics":
                        value = [v for v in value if v not in excluded]
                    if not value:
                        continue
                    if form_input and field in form_input.explicit_fields:
                        form_value = getattr(form_input.values, field) or []
                        extra = [v for v in value if v not in form_value]
                        if extra and not re.search(r"\b(?:thêm|cũng|và|them|cung|va|also|and)\b", parse_text.casefold()):
                            if not any(q.startswith(f"{field}:") for q in diagnostics.questions):
                                diagnostics.questions.append(
                                    f"{field}: câu nhập bổ sung lựa chọn khác biểu mẫu; hãy xác nhận lại.")
                            continue
                    merged = list(dict.fromkeys([*(state.values.get(field) or []), *value]))[:20]
                    if merged != (state.values.get(field) or []):
                        state.values[field] = merged
                        state.field_sources[field] = "llm"
                        applied_any = True
                    continue
                if field in ruled_fields:
                    continue
                if form_input and field in form_input.explicit_fields and getattr(form_input.values, field) != value:
                    if not any(q.startswith(f"{field}:") for q in diagnostics.questions):
                        diagnostics.questions.append(f"{field}: câu nhập và lựa chọn biểu mẫu khác nhau; hãy chọn lại.")
                    continue
                state.values[field] = value
                state.field_sources[field] = "llm"
                applied_any = True
        except Exception as exc:
            # Roll back the entire proposal, including partial valid fields.
            state = before_proposal
            applied_any = False
            diagnostics.extraction_source = "fallback"
            diagnostics.warnings.append(f"Bộ trích xuất không khả dụng ({type(exc).__name__}); đã dùng quy tắc và trạng thái trước.")

    if has_course_mentions:
        applied_any = True

    for update in [*rules, *constraints.updates]:
        field, value = update.field, update.value
        if form_input and field in form_input.explicit_fields:
            form_value = getattr(form_input.values, field)
            conflict = update.operation != "add" and form_value != value
            if update.operation == "remove":
                conflict = bool(set(form_value or []) & set(value)) if isinstance(value, list) else form_value == value
            if update.operation == "add" and form_value and set(value) != set(form_value):
                conflict = not bool(re.search(r"\b(?:thêm|cũng|và|them|cung|va|also|and)\b", parse_text.casefold()))
            if conflict and not any(q.startswith(f"{field}:") for q in diagnostics.questions):
                diagnostics.questions.append(f"{field}: lựa chọn biểu mẫu mâu thuẫn câu nhập; hãy xác nhận lại.")
        before = state.values.get(field)
        if update.operation == "clear":
            state.values[field] = [] if field in {"interest_topics", "career_paths"} else None
            if field == "interest_topics":
                excluded.update(preference_vocabulary(catalog)["topics"])
        elif update.operation == "remove":
            if isinstance(value, list):
                state.values[field] = [v for v in (state.values.get(field) or []) if v not in value]
            elif state.values.get(field) == value:
                state.values[field] = None
            if field == "interest_topics":
                excluded.update(value)
        elif update.operation == "add":
            state.values[field] = list(dict.fromkeys([*(state.values.get(field) or []), *value]))[:20]
            excluded.difference_update(value)
        else:
            state.values[field] = value
            if field == "interest_topics":
                excluded.difference_update(value)
        if state.values.get(field) != before or field not in state.field_sources:
            state.field_sources[field] = "text_rule"
        applied_any = True
        state.questions = [q for q in state.questions if not q.startswith(field + ":")]
    state.questions.extend(constraints.questions)
    policy_workload = state.values.get("workload") or (form_input.values.workload if form_input else None)
    if state.workload_policy and policy_workload and state.values.get("target_credits"):
        low, high = WORKLOAD_RANGES[policy_workload]
        if not low <= state.values["target_credits"] <= high:
            diagnostics.questions.append("target_credits: yêu cầu nằm ngoài khoảng tải học đã chọn; hãy sửa tải học hoặc số tín chỉ.")
    if form_input:
        for field, value in form_input.values.model_dump().items():
            if field not in state.values and value is not None and value != []:
                state.values[field] = value
                state.field_sources[field] = "form_default"
    vocab = preference_vocabulary(catalog)
    for field, key in (("interest_topics", "topics"), ("career_paths", "career_paths")):
        normalized_vals = _normalize_label_tokens(state.values.get(field, []) or [])
        unknown = set(normalized_vals) - set(vocab[key])
        if unknown and state.field_sources.get(field) == "explicit_form":
            diagnostics.questions.append(f"{field}: lựa chọn có nhãn chưa được hỗ trợ; hãy chọn lại hoặc mô tả bằng câu nhập.")
        elif unknown:
            diagnostics.warnings.append(f"{field}: đã bỏ nhãn không thuộc từ điển hiện tại.")
        state.values[field] = list(dict.fromkeys(v for v in normalized_vals if v in vocab[key]))[:20]
    folded_message = fold(message).strip(_TOKEN_PUNCT)
    if (not applied_any and not state.values.get("interest_topics")
            and not state.values.get("career_paths") and folded_message
            and not _NOOP_PREFIX.match(folded_message)
            and not _GENERIC_REQUEST.search(folded_message)
            and _STUDY_HINT.search(folded_message)):
        diagnostics.questions.append(
            "goal: chưa nhận diện được chủ đề, môn học, tải học hoặc giới hạn cụ thể từ câu nhập; "
            "hãy nêu rõ mong muốn hoặc chọn từ biểu mẫu.")
    state.excluded_topics = sorted(excluded)
    state.questions = list(dict.fromkeys([*state.questions, *diagnostics.questions]))
    diagnostics.questions = state.questions.copy()
    diagnostics.status = "needs_clarification" if diagnostics.questions else "ready"
    diagnostics.field_sources = state.field_sources.copy()
    preference = StructuredPreference.model_validate({**state.values, "raw_goal": message[:500]})
    missing = [metadata for pref, metadata in (("interest_topics", "topics"), ("career_paths", "career_paths"),
               ("orientation", "orientation"), ("difficulty", "difficulty"), ("workload", "workload"))
               if getattr(preference, pref) and not any(getattr(c, metadata) for c in catalog.courses)]
    if missing:
        diagnostics.warnings.append("Catalog thiếu metadata tư vấn cho các trường: " + ", ".join(missing)
                                    + "; chưa đủ căn cứ đánh giá mức phù hợp theo các trường này.")
    return ResolvedStudyIntent(
        preference,
        min(max_credits, preference.target_credits or max_credits),
        min(max_courses, preference.target_course_count or max_courses),
        diagnostics,
        state,
        requested_course_codes=requested_courses,
        excluded_course_codes=excluded_courses,
    )
