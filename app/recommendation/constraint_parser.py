"""Conservative hard-limit parser. Invalid and absent are distinct states."""

import re
import unicodedata

from app.schemas.study_intent import ConstraintParseResult, FieldUpdate

# A bare "tin" is only a candidate: _is_credit_word checks it against the accented text.
_UNIT_CREDITS = r"(?:tin chi|tc|credits?|tin)"
_UNIT_COUNT = r"(?:mon|hoc phan|courses?)"
_UNIT = rf"(?:{_UNIT_CREDITS}|{_UNIT_COUNT})"

# Folded (accent-free) number words accepted next to a credit/course unit.
_NUMBER_WORDS = {
    "mot": 1, "one": 1, "hai": 2, "two": 2, "ba": 3, "three": 3,
    "bon": 4, "tu": 4, "four": 4, "nam": 5, "five": 5,
    "sau": 6, "six": 6, "bay": 7, "seven": 7, "tam": 8, "eight": 8,
    "chin": 9, "nine": 9, "muoi": 10, "ten": 10,
    "muoi mot": 11, "eleven": 11, "muoi hai": 12, "twelve": 12,
    "muoi ba": 13, "thirteen": 13, "muoi bon": 14, "muoi tu": 14, "fourteen": 14,
    "muoi lam": 15, "fifteen": 15, "muoi sau": 16, "sixteen": 16,
    "muoi bay": 17, "seventeen": 17, "muoi tam": 18, "eighteen": 18,
    "muoi chin": 19, "nineteen": 19, "hai muoi": 20, "twenty": 20,
    "hai muoi mot": 21, "twenty one": 21, "hai muoi hai": 22, "twenty two": 22,
    "hai muoi ba": 23, "twenty three": 23, "hai muoi bon": 24, "hai muoi tu": 24,
    "twenty four": 24, "hai muoi lam": 25, "twenty five": 25,
    "hai muoi sau": 26, "twenty six": 26, "hai muoi bay": 27, "twenty seven": 27,
    "hai muoi tam": 28, "twenty eight": 28, "hai muoi chin": 29, "twenty nine": 29,
    "ba muoi": 30, "thirty": 30,
}

_WORD_ALT = "|".join(re.escape(word) for word in sorted(_NUMBER_WORDS, key=len, reverse=True))
_NUMBER_TOKEN = rf"(?:[+\-−]?\d+(?:[.,]\d+)?|(?:{_WORD_ALT})\b)"
_RANGE_PATTERN = rf"(?<![\w.,+\-−])([+\-−]?\d+)\s*[-–—]\s*([+\-−]?\d+)\s*({_UNIT})\b"
_PATTERN = rf"(?<![\w.,+\-−])({_NUMBER_TOKEN})(?:\s*|-(?=[a-z])|\s+(?:more|new)\s+)({_UNIT})\b"
# "từ 14 đến 18 tín", "14 tín đến 18 tín", "from 14 to 18 credits".
_SPAN_PATTERN = (rf"(?<![\w.,+\-−])({_NUMBER_TOKEN})(?:\s*{_UNIT}\b)?\s+(?:den|toi|to|(?<=between \d\d )and|(?<=between \d )and)\s+"
                 rf"({_NUMBER_TOKEN})\s*({_UNIT})\b")


_NEG = r"(?:khong|chua|tranh|not|avoid|don't|dont|never|can't|cant|cannot)"
# Only these words may stand between a negation and the figure it negates, so that a reason
# ("em không khỏe nên 15 tín thôi") does not cancel the limit.
_LINK = (r"(?:\s+(?:dc|muon|can|hoc|dang|ky|xep|lay|chon|phai|la|them|duoc|thich|nen|toi|den|cho|em|minh|"
         r"dua|vao|the|theo|noi|kham|handle|want|to|take|taking|need|do|be|study|have|register|for|schedule|give|me|put))*?")
_OVER = rf"{_NEG}{_LINK}\s+(?:vuot qua|vuot|qua|nhieu hon|hon|exceed|more than|over)"
_UPPER = (rf"(?:{_OVER}|no more than|nhieu nhat|toi da|at most|maximum(?: of)?|max|up to|within|tr_n)")
_STRICT = r"(?:duoi|it hon|thap hon|nho hon|less than|fewer than|lower than|under|below)"
_NEGATED_STRICT = rf"(?:{_NEG}|no){_LINK}\s+{_STRICT}"
_LOWER = r"(?:s_n|it nhat|toi thieu|hon|at least|more than|minimum(?: of)?)"
_TAIL = r"(?:\s+(?:la|muc))?\s*$"
CORRECTION_RE = re.compile(
    r"\b(?:doi thanh|doi sang|doi lai|sua thanh|sua lai|thay bang|chuyen thanh|a thoi|a ma|ma thoi|hay thoi|a nham|nham|dung hon|doi y|nghi lai|on second thought|changed my mind|giam xuong|ha xuong|rut xuong|tang len|a khong(?=\s*(?:$|\d))|"
    r"gio la|lai la|y (?:em|minh|toi) la|instead|actually|i mean|sorry|correction|no wait|"
    r"scratch that|change (?:it |that )?to|make (?:it|that))\b")
# Numbers that report the student's record instead of asking for a next-term budget.
_PAST_TERM = (r"\b(?:(?:ky|ki) (?:truoc|vua (?:roi|qua))|nam (?:ngoai|truoc)|truoc day|"
              r"last (?:term|semester|year)|previous (?:term|semester))\b|"
              r"\bhoi (?:(?:hoc )?(?:ky|ki)|nam)\b|\b(?:ky|ki) \d(?= (?:(?:em|minh|toi) )?(?:da|moi|vua)\b)")
_STATUS = (r"\b(?:tich luy|da (?:hoc|hoan thanh|qua|dat|dang ky|lay)|dang (?:hoc|theo hoc)|n_|rot|truot|"
           r"thi lai|hoc lai|i (?:have to |must |need to )?retake|(?<!toi )thieu|tong|accumulated|earned|total|completed|finished|passed|failed|owed?|retaking|"
           r"(?<!vuot )qua duoc|chi qua|truot mat|pass duoc|"
           r"(?:am|i'm|im|currently) (?:taking|enrolled in)|still need|missing|short of|i took|i had)\b")
_STATUS_AFTER = (r"^\s*(?:(?:are|is) (?:still )?(?:left|remaining)\b|(?:(?:con|dang|bi|da|phai) )?(?:n_|thi lai|hoc lai|rot|truot|tich luy|thieu|dang hoc)\b|"
                 r"(?:(?:that )?i )?(?:already )?(?:failed|to retake|to repeat|left\b|remaining|short\b|"
                 r"missing|completed|earned|passed|owe)|nua (?:la|moi) (?:ra truong|tot nghiep|du)\b)")
# Wording that turns the sentence back to what the student wants now.
_NOW = r"\b(?:(?:ky|ki) (?:nay|toi|sau)|gio|this (?:term|semester)|next (?:term|semester)|now)\b"
_ASK = (rf"(?:{_UPPER}|\b(?:muon|want|xep|them|cho (?:em|minh|toi)|(?<!tin )chi|tam|"
        rf"(?:ky|ki) (?:nay|toi)|this term|next term)\b)")
FACT_RE = re.compile(rf"{_PAST_TERM}|{_STATUS}")
# Words allowed between a correction and a figure given without its unit.
_CORRECTION_FILLER = re.compile(
    rf"{CORRECTION_RE.pattern}|{_UPPER}|\b(?:la|thanh|con|chi|thoi|gio|em|toi|minh|a|ma|xuong|len|con|just|only|to)\b|\W+")
# What may follow a bare "tin" for it to mean credits ("tin hoc", "tin nhan" do not).
_AFTER_TIN = re.compile(
    r"\s*(?:$|\d|(?:thoi|thui|nhe|nha|a|va|and|thi|trong|cho|la|duoc|nua|de|hoac|hay|neu|vi|nen|roi|"
    r"instead|ky|ki|mot (?:ky|ki|hoc)|moi (?:ky|ki|hoc|mot))\b)")
_NOT_AFTER_ACCENTED_TIN = re.compile(r"\s*(?:hieu|dung|nhiem|do|nguong|dao|huu)\b")
_UNACCENTED_DUNG = re.compile(
    r"(?<!noi )(?<!su )(?<!ap )\bdung\b(?=\s+(?:xep|them|dua|cho|qua|co|hoc|chon|dang ky|lay|bo|loai|"
    r"quen|de|bat)\b)", re.IGNORECASE)


def mark(text: str) -> str:
    """Rewrite words that folding would confuse, without changing any character position."""
    text = re.sub(r"\bđừng\b", "dont", text, flags=re.IGNORECASE)
    text = re.sub(r"\bnợ\b|(?:(?<=\bdang )|(?<=\bcon )|(?<=\bbi ))no\b(?! (?:more|problem))", "n_", text,
                  flags=re.IGNORECASE)
    # "tôi thiếu" (I lack) folds like "tối thiểu" (minimum).
    text = re.sub(r"\btôi(?= thiếu\b)", "t_i", text, flags=re.IGNORECASE)
    # "sàn 14 trần 18" is a floor and a ceiling; "sẵn" folds like "sàn", so keep them apart.
    text = re.sub(r"\bsàn(?= (?:là )?\d)|\bsan(?= \d+\b.*\btran \d)", "s_n", text, flags=re.IGNORECASE)
    text = re.sub(r"\btrần(?= (?:là )?\d)|(?:(?<=s_n \d )|(?<=s_n \d\d ))tran(?= \d)", "tr_n", text,
                  flags=re.IGNORECASE)
    text = re.sub(r"\bthầy\b", "th_y", text, flags=re.IGNORECASE)
    text = _UNACCENTED_DUNG.sub("dont", text)
    text = re.sub(r"\b(?:b[ổộố]\b|bo(?=\s+(?:sung|mon)\b))", "b_", text, flags=re.IGNORECASE)
    # "cấm" (forbidden) folds like "cảm" (thanks, feel).
    text = re.sub(r"\bcấm\b", "c_m", text, flags=re.IGNORECASE)
    # "lưu trữ", "vũ trụ", "cư trú" fold like "trừ" (except).
    text = re.sub(r"\btr[ữụú]\b", "tr_", text, flags=re.IGNORECASE)
    return re.sub(r"\bkhối\b", "kho_", text, flags=re.IGNORECASE)


def fold(text: str) -> str:
    normalized = unicodedata.normalize("NFD", text.casefold())
    return "".join(c for c in normalized if unicodedata.category(c) != "Mn").replace("đ", "d")


def clauses(message: str):
    # Keep decimal separators inside number tokens.
    return re.split(r"(?<!\d)[,.;!?]|[,.;!?](?!\d)|\bnhung\b|\bbut\b", fold(message))


def _field_for(unit: str) -> str:
    return "target_credits" if re.fullmatch(_UNIT_CREDITS, fold(unit)) else "target_course_count"


def _number_value(token: str) -> int | None:
    folded = fold(token)
    if folded in _NUMBER_WORDS:
        return _NUMBER_WORDS[folded]
    return int(folded) if folded.isdigit() else None


def fold_map(text: str) -> list[int]:
    """Position in text of every character of fold(text)."""
    return [idx for idx, ch in enumerate(text) for _ in fold(ch)]


def _add_update(result: ConstraintParseResult, field: str, value: int, corrected: bool, evidence: str):
    previous = next((u for u in reversed(result.updates) if u.field == field), None)
    if previous and not corrected:
        value = min(previous.value, value)
    result.updates = [u for u in result.updates if u.field != field]
    result.updates.append(FieldUpdate(field=field, value=value, evidence=evidence))


def _is_credit_word(original: str, after: str) -> bool:
    if "tín" in original:
        return not _NOT_AFTER_ACCENTED_TIN.match(after)
    return bool(_AFTER_TIN.match(after))


def _last(pattern, text: str) -> int:
    return max((m.start() for m in re.finditer(pattern, text)), default=-1)


def _is_fact(prefix: str, after: str, bounded: bool) -> bool:
    if _last(_PAST_TERM, prefix) > _last(rf"{_NOW}|\b(?:muon|want)\b", prefix):
        return True
    if bounded:
        return False
    if re.match(rf"\s*(?:(?:o|trong|in) )?{_PAST_TERM}", after) or re.match(_STATUS_AFTER, after):
        return True
    # "còn 47 tín chưa học" counts what is left of the programme.
    if re.search(r"\bcon(?: lai)?\s*$", prefix) and re.match(r"\s*(?:(?:la|ma) )?chua (?:hoc|hoan thanh|dat|tich luy|qua)\b", after):
        return True
    # "chương trình của em có 130 tín chỉ" states the size of the programme.
    if re.search(r"\b(?:chuong trinh|ctdt|toan khoa)\b(?:(?!\b(?:hoc|xep|dang ky|muon|can)\b).)*$", prefix):
        return True
    return _last(_STATUS, prefix) > _last(_ASK, prefix)


# A maximum or minimum written without its unit: "tối đa 18, tối thiểu 14".
_BARE_BOUND_RE = re.compile(
    rf"(?:^|(?<=[,.;!?])|(?<=\d )|\b(?=(?:va|and|nhung|but)\b))"
    rf"(?:\s|\b(?:va|and|nhung|but|thi|la|em|toi(?! (?:da|thieu))|minh|chi|hoc|xep|dang ky|lay|nhan|take|cho|"
    rf"(?:moi |mot )?(?:ky|ki)(?: nay| toi)?|i|need|want)\b)*"
    rf"\b(?P<cue>(?P<low>{_NEGATED_STRICT}|s_n|it nhat|toi thieu|at least|minimum(?: of)?)|{_UPPER})"
    rf"(?:\s+(?:la|muc))?\s+(?P<num>\d+|(?:{_WORD_ALT})\b)"
    rf"(?=\s*(?:$|[,.;!?]|(?:thoi|nhe|nha|a|va|and|nhung|but|toi da|toi thieu|it nhat|nhieu nhat|at most|at least|s_n|tr_n)\b))")


def minimum_question(field: str, minimum: int | None = None, cap: int | None = None) -> str:
    if minimum is not None and cap and minimum > cap:
        unit = "tín chỉ" if field == "target_credits" else "môn"
        return (f"{field}: mức tối thiểu {minimum} {unit} mâu thuẫn với mức tối đa {cap} {unit}; "
                "hãy sửa một trong hai.")
    return f"{field}: giới hạn dưới chưa được hỗ trợ; hãy nêu mức tối đa."


# The unit written before the figure: "số tín chỉ thấp hơn 19".
_UNIT_FIRST_RE = re.compile(
    rf"\b(?P<unit>tin chi|tong tin|tong so tin|so tin|so mon|so hoc phan|credits)(?: (?:(?:ky|ki) (?:nay|toi)|cua (?:em|minh|toi)|"
    rf"dang ky|phai|can|nen|se|o muc|(?:em|minh|toi)(?: muon)?|muon|la|is|must be|stays?))* "
    rf"(?P<cue>{_STRICT}|{_UPPER})(?: (?:la|muc))? (?P<num>\d+|(?:{_WORD_ALT})\b)"
    rf"(?![.,]\d)(?!\s*(?:{_UNIT})\b)")
_UNIT_WORDS = r"(?:(?:tong )?(?:so )?(?:tin chi|tin|tc)|so mon|so hoc phan|mon|hoc phan|(?:total )?(?:credits|courses))"
# "đừng để tổng tín vượt 20", "trần tín là 20", "don't let total credits exceed 20".
_UNIT_EXCEEDS_RE = re.compile(
    rf"(?:\b(?:dont|don't|cannot|can't|khong|chua|not|never)(?: (?:dc|duoc|de|cho|nen|let|the|my|muon))* (?P<unit>{_UNIT_WORDS})"
    rf"(?: (?:(?:ky|ki) (?:nay|toi)|cua (?:em|minh|toi)|to|go|be))* (?:vuot qua|vuot|qua|nhieu hon|exceed|go over|over|above)|"
    rf"\b(?:tran|tr_n|kich tran) (?P<unit2>{_UNIT_WORDS})(?: (?:la|o muc))?) (?P<num>\d+|(?:{_WORD_ALT})\b)"
    rf"(?![.,]\d)(?!\s*(?:{_UNIT})\b)")
# "20 là kịch trần", "18 credits is my ceiling": the figure comes first.
_IS_MAX_RE = re.compile(
    rf"(?<![\w.,])(?P<num>\d+)(?![.,]\d)(?:\s*(?P<unit>{_UNIT})\b)? (?:la|is)(?: (?:my|the|muc))? "
    rf"(?:kich tran|tran|tr_n|toi da|max|maximum|cap|ceiling|limit|gioi han)\b")


def _read_unit_first(clause: str, carried: str, result: ConstraintParseResult) -> bool:
    found = False
    matches = [*_UNIT_FIRST_RE.finditer(clause), *_UNIT_EXCEEDS_RE.finditer(clause),
               *_IS_MAX_RE.finditer(clause)]
    for match in matches:
        groups = match.groupdict()
        unit = groups.get("unit") or groups.get("unit2")
        prefix = clause[:match.start()]
        if _is_fact(carried + prefix, clause[match.end():], True) or re.search(r"\b(?:da|tich luy)\b", prefix):
            continue
        value = _number_value(match.group("num"))
        # Without a unit, only a figure too large for a number of courses is a credit cap.
        if not unit and not (value and 8 <= value <= 30):
            continue
        field = "target_course_count" if unit and re.search(r"mon|hoc phan|courses", unit) else "target_credits"
        if value is not None and groups.get("cue") and re.fullmatch(_STRICT, groups["cue"]):
            value -= 1
        maximum = 30 if field == "target_credits" else 20
        if value is None or not 1 <= value <= maximum:
            result.questions.append(f"{field}: cần số nguyên từ 1 đến {maximum}; hãy sửa yêu cầu không hợp lệ.")
        else:
            _add_update(result, field, value, bool(CORRECTION_RE.search(prefix)), clause.strip())
        found = True
    return found


# A lone maximum is a credit limit when it says what is being taken: "kỳ tới em chỉ nhận tối đa 16".
_TAKING_RE = re.compile(r"\b(?:nhan|hoc|dang ky|lay|xep|take)\b")


def _read_bare_bounds(text: str, result: ConstraintParseResult, minimums: list[tuple[str, int]]):
    bare = list(_BARE_BOUND_RE.finditer(text))
    lows = [_number_value(m.group("num")) for m in bare if m.group("low")]
    highs = [_number_value(m.group("num")) for m in bare if not m.group("low")]
    fields = {u.field for u in result.updates} | {field for field, _ in minimums}
    if len(fields) == 1:
        field = fields.pop()
    elif not fields and lows and highs and 8 <= highs[-1] <= 30:
        field = "target_credits"  # Too large to be a number of courses.
    elif not fields and not lows and highs and 8 <= highs[-1] <= 30 and any(
            _TAKING_RE.search(m.group()) for m in bare):
        field = "target_credits"
        _add_update(result, field, highs[-1], False, text.strip())
        return
    else:
        return
    # A lone "tối đa 18" stays ignored; it only counts next to a minimum for the same thing.
    if highs and (lows or any(f == field for f, _ in minimums)) and not any(u.field == field for u in result.updates):
        if 1 <= highs[-1] <= (30 if field == "target_credits" else 20):
            _add_update(result, field, highs[-1], False, text.strip())
    minimums.extend((field, low) for low in lows)


# A figure beside a unit, on either side, for reporting the ones no rule applied.
_FIGURE_UNIT_RE = re.compile(
    rf"(?<![\w.,+\-−/])(?P<num>\d+)(?![.,/]\d)\s*(?P<unit>{_UNIT})\b|"
    rf"\b(?P<unit2>tin chi|so tin|tong tin|tong so tin|credits|so mon)(?: [a-z']+){{0,4}}? "
    rf"(?P<num2>\d+)(?![\w.,/])(?!\s*(?:{_UNIT})\b)")
_APPROXIMATE = r"\b(?:khoang|tam|chung|around|about|roughly)\s*$"


def requested_figures(message: str) -> list[tuple[str, int]]:
    """Credit and course figures that read as a request: not a record, a course size or "about N"."""
    text = fold(mark(unicodedata.normalize("NFC", message.casefold())))
    found, carried, reported = [], "", False
    for clause in re.split(r"(?<!\d)[,.;!?]|[,.;!?](?!\d)|\bnhung\b|\bbut\b", text):
        breakdown = reported and bool(re.match(r"\s*trong (?:do|so do)\b", clause))
        facts = []
        for match in _FIGURE_UNIT_RE.finditer(clause):
            prefix, unit = clause[:match.start()], match.group("unit") or match.group("unit2")
            value = int(match.group("num") or match.group("num2"))
            fact = breakdown or _is_fact(carried + prefix, clause[match.end():], False)
            facts.append(fact)
            field = "target_course_count" if re.search(r"mon|hoc phan|course", unit) else "target_credits"
            if (fact or re.search(_APPROXIMATE, prefix) or not 1 <= value <= (30 if field == "target_credits" else 20)
                    # "môn 3 tín", "mỗi môn 3 tín" describe a course.
                    or (field == "target_credits" and re.search(r"\b(?:mon|course|hoc phan)(?: \w+)?\s*$", prefix))
                    or re.match(r"\s*(?:moi|mot|/|each|per) ?(?:mon|course)", clause[match.end():])):
                continue
            found.append((field, value))
        reported = breakdown or bool(facts) and all(facts)
        carried = f"{clause} " if not facts and re.search(_PAST_TERM, clause) else ""
    return found


def parse_constraints(message: str) -> ConstraintParseResult:
    """Hard limits; a minimum is asked about unless a maximum at or above it was given."""
    result, minimums = parse_with_minimums(message)
    caps = {u.field: u.value for u in result.updates if u.operation == "set"}
    # With a maximum for the other unit, the minimum is only unenforced, not a reason to ask.
    result.questions.extend(dict.fromkeys(
        minimum_question(field, value, caps.get(field)) for field, value in minimums
        if (value > caps[field] if field in caps else not caps)))
    return result


def parse_with_minimums(message: str) -> tuple[ConstraintParseResult, list[tuple[str, int]]]:
    """Like parse_constraints, but hands back the minimums, which no field can enforce."""
    result = ConstraintParseResult()
    minimums: list[tuple[str, int]] = []
    nfc = unicodedata.normalize("NFC", message.casefold())
    text = fold(mark(nfc))
    accented = fold_map(nfc)
    correcting = False
    carried = ""  # "Kỳ trước, em học 18 tín": a time marker set off by a comma.
    reported = False
    # Keep decimal separators inside number tokens.
    separator = r"(?<!\d)[,.;!?]|[,.;!?](?!\d)|\bnhung\b|\bbut\b"
    start = 0
    bounds = [(m.start(), m.end()) for m in re.finditer(separator, text)] + [(len(text), len(text))]
    for end, next_start in bounds:
        clause, offset = text[start:end], start
        start = next_start
        done = 0
        # A range such as "1-2 môn" only has an enforceable upper bound here.
        matches = [(m, True) for m in re.finditer(_RANGE_PATTERN, clause)]
        matches += [(m, True) for m in re.finditer(_SPAN_PATTERN, clause)
                    if not any(m.start() < r.end() and r.start() < m.end() for r, _ in matches)]
        matches += [(m, False) for m in re.finditer(_PATTERN, clause)
                    if not any(r.start() <= m.start() < r.end() for r, _ in matches)]
        # "trong đó có 12 tín" breaks down the record reported just before.
        if reported and re.match(r"\s*trong (?:do|so do)\b", clause):
            matches = []
        reported = bool(matches) and all(
            _is_fact(carried + clause[:m.start()], clause[m.end():], False) for m, _ in matches
        ) or (reported and bool(re.match(r"\s*trong (?:do|so do)\b", clause)))
        # "20 tín là trần" has its unit already; _IS_MAX_RE then only repeats the same cap.
        unit_first = (not matches or bool(_IS_MAX_RE.search(clause))) and _read_unit_first(clause, carried, result)
        for match, is_range in sorted(matches, key=lambda item: item[0].start()):
            unit = match.group(match.lastindex)
            if unit == "tin":
                first = accented[offset + match.start(match.lastindex)]
                last = accented[offset + match.end(match.lastindex) - 1]
                if not _is_credit_word(nfc[first:last + 1], clause[match.end():]):
                    continue
            field = _field_for(unit)
            maximum = 30 if field == "target_credits" else 20
            invalid = f"{field}: cần số nguyên từ 1 đến {maximum}; hãy sửa yêu cầu không hợp lệ."
            prefix = clause[:match.start()]
            segment = clause[done:match.start()]
            done = match.end()
            corrected = bool(correcting or CORRECTION_RE.search(segment)
                             or re.match(r"\s*instead\b", clause[match.end():]))
            if is_range:
                if _is_fact(carried + prefix, clause[match.end():], False):
                    continue
                low, high = _number_value(match.group(1)), _number_value(match.group(2))
                if low is None or high is None or not (1 <= low <= high <= maximum):
                    result.questions.append(invalid)
                    continue
                correcting = False
                _add_update(result, field, high, corrected, clause.strip())
                if low < high:
                    minimums.append((field, low))
                continue
            lower = bool(re.search(_NEGATED_STRICT + _TAIL, prefix))
            upper = not lower and bool(re.search(_UPPER + _TAIL, prefix))
            strict = not lower and not upper and bool(re.search(_STRICT + _TAIL, prefix))
            lower = lower or (not upper and not strict and bool(re.search(_LOWER + _TAIL, prefix)))
            # Facts about earned/total credits cannot set or erase next-term budgets.
            if _is_fact(carried + prefix, clause[match.end():], upper or strict):
                continue
            if lower:
                low = _number_value(match.group(1))
                if low is None or not 1 <= low <= maximum:
                    result.questions.append(invalid)
                else:
                    minimums.append((field, low))
                continue
            if not upper and re.search(_NEG + _LINK + r"\s*$", segment):
                continue
            value = _number_value(match.group(1))
            if value is None:
                result.questions.append(invalid)
                continue
            if strict:
                value -= 1
            if not 1 <= value <= maximum:
                result.questions.append(invalid)
                continue
            correcting = False
            _add_update(result, field, value, corrected, clause.strip())
        if unit_first:
            correcting = False
        carried = f"{clause} " if not matches and re.search(_PAST_TERM, clause) else ""
        rest = clause[done:]
        correcting = correcting or bool(CORRECTION_RE.search(rest) and not re.match(r"\s*instead\b", rest))
        bare = re.search(rf"(?<![\w.,+\-−])({_NUMBER_TOKEN})(?=(?:\s+(?:thoi|thui|nhe|nha|a|di|please))*(?:\s*$|\s+(?:cho|vi|de|because|so)\b))", clause)
        if (correcting and result.updates and bare and bare.start() >= done
                and not _CORRECTION_FILLER.sub("", clause[done:bare.start()])):
            correcting = False
            fields = {u.field for u in result.updates}
            if len(fields) > 1:
                result.questions.append(
                    "target_credits: con số sửa lại chưa có đơn vị; hãy ghi rõ số tín chỉ hoặc số môn.")
                continue
            field = fields.pop()
            maximum = 30 if field == "target_credits" else 20
            value = _number_value(bare.group(1))
            if value is not None and re.search(_STRICT + _TAIL, clause[:bare.start()]):
                value -= 1
            if value is None or not 1 <= value <= maximum:
                result.questions.append(f"{field}: cần số nguyên từ 1 đến {maximum}; hãy sửa yêu cầu không hợp lệ.")
                continue
            _add_update(result, field, value, True, clause.strip())
    _read_bare_bounds(text, result, minimums)
    for field, phrase in (("target_credits", r"(?:gioi han tin chi|credit limit)"),
                          ("target_course_count", r"(?:gioi han so mon|course limit)")):
        if re.search(r"(?:xoa|bo|clear|remove)\s+" + phrase, fold(message)):
            result.updates.append(FieldUpdate(field=field, operation="clear", evidence=message))
    return result, minimums
