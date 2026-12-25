"""Deterministic intent updates; preserves negation, corrections and accented context."""

import re
import unicodedata
from typing import Protocol

from app.models import StructuredPreference
from app.recommendation.constraint_parser import clauses, fold, parse_constraints
from app.recommendation.vocabulary import CAREER_ALIASES, TOPIC_ALIASES
from app.schemas.study_intent import FieldUpdate

_SHORT_ASCII_ABBREVS = frozenset({"ai", "ml", "dl", "cv"})
_TRAILING_PUNCT = " \t\r\n.,;:!?\"'()[]{}"


def _clean_token(text: str) -> str:
    return (text or "").strip(_TRAILING_PUNCT)


def _match_alias_spans(alias: str, folded_clause: str, original_lower: str) -> list[re.Match[str]]:
    folded_alias = fold(alias)
    pattern = r"(?<!\w)" + re.escape(folded_alias) + r"(?!\w)"
    matches = list(re.finditer(pattern, folded_clause))
    if not matches:
        return []
    if folded_alias in _SHORT_ASCII_ABBREVS:
        # Guard against accented Vietnamese words (e.g. "ái", "ải", "ại") folding to "ai".
        if not re.search(pattern, original_lower):
            return []
    return matches


class PreferenceExtractor(Protocol):
    def extract(self, goal: str) -> StructuredPreference: ...


def _negated(prefix: str) -> bool:
    return bool(re.search(r"(?:khong con|khong|chua|tranh|not|avoid|don't)(?:\s+\w+){0,3}\s*$", prefix))


def preference_updates(message: str) -> list[FieldUpdate]:
    updates = []
    original = unicodedata.normalize("NFC", message.casefold())
    for clause in clauses(message):
        evidence = _clean_token(clause)
        switch = re.search(r"(?:gio\s+)?(?:chuyen sang|doi thanh|doi sang|switch to|instead)\s+", clause)
        effective = clause[switch.end():] if switch else clause
        topic_events = []
        for topic, aliases in TOPIC_ALIASES.items():
            for alias in [topic, *aliases]:
                for match in _match_alias_spans(alias, effective, original):
                    topic_events.append((match.start(), topic, _negated(effective[:match.start()])))
        if topic_events:
            positive = list(dict.fromkeys(topic for _, topic, negative in sorted(topic_events) if not negative))
            negative = list(dict.fromkeys(topic for _, topic, neg in sorted(topic_events) if neg))
            if positive:
                updates.append(FieldUpdate(field="interest_topics", operation="set" if switch else "add", value=positive, evidence=evidence))
            if negative:
                updates.append(FieldUpdate(field="interest_topics", operation="remove", value=negative, evidence=evidence))
        career_events = []
        for career_id, aliases in CAREER_ALIASES.items():
            for alias in [career_id, *aliases]:
                for match in _match_alias_spans(alias, effective, original):
                    career_events.append((match.start(), career_id, _negated(effective[:match.start()])))
        if career_events:
            pos_careers = list(dict.fromkeys(cid for _, cid, neg in sorted(career_events) if not neg))
            neg_careers = list(dict.fromkeys(cid for _, cid, neg in sorted(career_events) if neg))
            if pos_careers:
                updates.append(FieldUpdate(field="career_paths", operation="set" if switch else "add", value=pos_careers, evidence=evidence))
            if neg_careers:
                updates.append(FieldUpdate(field="career_paths", operation="remove", value=neg_careers, evidence=evidence))
        types = {"tu chon": "elective", "elective": "elective", "bat buoc": "required", "required": "required"}
        type_events = []
        negated_type = False
        # "trong đó có 12 tín chỉ tự chọn" reports the record, it asks for nothing.
        breakdown = re.match(r"\s*trong (?:do|so do)\b", effective)
        for phrase, value in ({} if breakdown else types).items():
            for match in re.finditer(r"(?<!\w)" + phrase + r"(?!\w)", effective):
                if not _negated(effective[:match.start()]):
                    type_events.append((match.start(), value))
                else:
                    negated_type = True
        if type_events:
            updates.append(FieldUpdate(field="course_type", value=sorted(type_events)[-1][1], evidence=evidence))
            only = bool(re.search(r"\b(?:chi|only)\s+(?:chon\s+)?(?:mon\s+|courses?\s+)?(?:tu chon|bat buoc|elective|required)\b", effective))
            updates.append(FieldUpdate(field="course_type_mode", value="only" if only else "prefer", evidence=evidence))
        elif negated_type:
            updates.append(FieldUpdate(field="course_type", operation="clear", evidence=evidence))

    accented = any(ord(c) > 127 for c in original)
    # Accented text keeps để/dễ and nhé/nhẹ distinct. Unaccented text requires context.
    soft = {
        "difficulty": ({"dễ": "easy", "cơ bản": "easy", "khó": "advanced", "nâng cao": "advanced"}
                       if accented else {"mon de": "easy", "co ban": "easy", "mon kho": "advanced", "nang cao": "advanced"}),
        "workload": ({"nhẹ": "light", "ít áp lực": "light", "nặng": "heavy", "nhiều áp lực": "heavy"}
                     if accented else {"hoc nhe": "light", "khoi luong nhe": "light", "it ap luc": "light", "hoc nang": "heavy"}),
        "orientation": {
            "thuc hanh": "practice",
            "huong ung dung": "practice",
            "dinh huong ung dung": "practice",
            "thien ve ung dung": "practice",
            "tinh ung dung": "practice",
            "application-oriented": "practice",
            "practice-oriented": "practice",
            "practical": "practice",
            "hands-on": "practice",
            "ly thuyet": "theory",
            "theory-oriented": "theory",
            "theoretical": "theory",
            "nghien cuu": "research",
            "research-oriented": "research",
        },
    }
    for field, aliases in soft.items():
        text = fold(message) if field == "orientation" or not accented else original
        events = []
        for phrase, value in aliases.items():
            for match in re.finditer(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", text):
                prefix = re.split(r"[,;.!?]", fold(text[:match.start()]))[-1]
                events.append((match.start(), value, _negated(prefix)))
        if events:
            _, value, negative = sorted(events)[-1]
            updates.append(FieldUpdate(field=field, operation="remove" if negative else "set", value=value, evidence=_clean_token(message)))
    text = fold(message)
    for field, pattern in {
        "interest_topics": r"(?:xoa|bo|clear|remove)\s+(?:tat ca\s+)?(?:chu de|topics|so thich)",
        "career_paths": r"(?:xoa|bo|clear|remove)\s+(?:tat ca\s+)?(?:nghe nghiep|career(?: paths?)?)",
        "orientation": r"(?:xoa|bo|clear|remove)\s+(?:thien huong|orientation)",
        "course_type": r"(?:xoa|bo|clear|remove)\s+(?:loai mon|course type)",
    }.items():
        if re.search(pattern, text):
            updates.append(FieldUpdate(field=field, operation="clear", evidence=_clean_token(message)))
    career = re.search(r"\b(?:muon|want to|aim to)\s+(?:lam|tro thanh|become|be)\s+([^,;.!?]+)", text)
    if career and not _negated(text[:career.start()]):
        career_phrase = _clean_token(career.group(1))
        if re.search(
            r"ky su|lap trinh vien|chuyen gia|nha khoa hoc|nha toan hoc|chuyen vien|nghien cuu vien|"
            r"engineer|scientist|analyst|researcher|developer|mathematician|toan ung dung|phan tich du lieu",
            career_phrase,
        ):
            updates.append(FieldUpdate(field="career_goal", value=_clean_token(message)[:200], evidence=_clean_token(message)))
            matched_careers: list[str] = []
            for career_id, aliases in CAREER_ALIASES.items():
                for alias in [career_id, *aliases]:
                    if _match_alias_spans(alias, career_phrase, original):
                        if career_id not in matched_careers:
                            matched_careers.append(career_id)
            for domain_phrase, cid in (
                ("toan ung dung", "applied_mathematician"),
                ("applied mathematics", "applied_mathematician"),
                ("applied math", "applied_mathematician"),
                ("phan tich du lieu", "data_analyst"),
            ):
                if re.search(r"(?<!\w)" + re.escape(domain_phrase) + r"(?!\w)", career_phrase):
                    if cid not in matched_careers:
                        matched_careers.append(cid)
            if matched_careers:
                updates.append(FieldUpdate(field="career_paths", operation="add", value=matched_careers, evidence=_clean_token(message)))
    return updates


def extract_structured_preference(goal: str) -> StructuredPreference:
    values = {"raw_goal": goal.strip()[:500]}
    for update in [*preference_updates(goal), *parse_constraints(goal).updates]:
        field, value = update.field, update.value
        if update.operation == "clear":
            values[field] = [] if field in {"interest_topics", "career_paths"} else None
        elif update.operation == "add":
            values[field] = list(dict.fromkeys([*(values.get(field) or []), *value]))
        elif update.operation == "remove":
            if isinstance(value, list):
                values[field] = [v for v in (values.get(field) or []) if v not in value]
            elif values.get(field) == value:
                values[field] = None
        else:
            values[field] = value
    return StructuredPreference.model_validate(values)
