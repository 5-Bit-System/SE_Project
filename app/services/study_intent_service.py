"""One resolver for form/text/model/history; no course facts or storage writes."""

import re
import unicodedata
from dataclasses import dataclass, field

from app.models import Catalog, StructuredPreference
from app.recommendation.constraint_parser import (
    CORRECTION_RE,
    FACT_RE,
    fold,
    fold_map,
    mark,
    minimum_question,
    parse_with_minimums,
    requested_figures,
)
from app.recommendation.preference import preference_updates
from app.recommendation.vocabulary import CAREER_ALIASES, TOPIC_ALIASES, preference_vocabulary
from app.schemas.study_intent import FieldUpdate, FormInput, IntentDiagnostics, StudyIntentState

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
# "chưa học X" is a fact; only "chưa muốn/cần X" turns the course down.
# "khoan học X" holds X off; "khoan" is also drilling and tolerance, so what follows matters.
_HOLD = r"khoan(?=(?: (?:voi|hay))?(?: (?:hoc|xep|them|dang ky|lay|dua|chon|cho|bo|loai|mon)\b|\s*$))"
_SHORT_NO = r"(?:ko|hok|k(?= (?:dc|duoc|muon|can|xep|hoc|them|dang ky)\b))"
_FORBID = r"(?:c_m|cam(?= (?:xep|them|dua|hoc|dang ky|chon)\b))"
_NEGATOR = (rf"(?:khong|{_SHORT_NO}|{_FORBID}|chua(?= (?:muon|can|nen|dinh|thich))|dont|don't|do not|never|not|"
            rf"{_HOLD})")
_DROP = (r"(?:bo|loai tru|loai|xoa|gat|rut|exclude|skip|drop|remove|leave out|omit|mien(?! (?:la|sao)\b)|khoi|"
         r"hoan(?! (?:thanh|tat)\b))")
# "đừng bỏ X", "don't miss X": the student wants the course.
_DOUBLE_NEGATION_RE = re.compile(
    rf"\b{_NEGATOR}(?:\s+\w+){{0,2}}?\s+(?:{_DROP}|khoan|quen|thieu|miss|forget|ngoai tru|tru)\b")
_NOT_ONLY_RE = re.compile(r"\b(?:khong chi|not only|not just)\b")
# Negative words that say nothing against the course that follows.
_HARMLESS_PHRASES = (
    r"khong (?:co )?(?:van de|tro ngai)(?: gi)?", r"khong sao", r"khong ngai", r"khong phan doi",
    r"no problems?", r"not a problem", r"don't mind", r"do not mind", r"not yet",
    r"(?:have not|haven't|has not|never|not) (?:yet )?(?:taken|studied|passed|done)",
)
_HARMLESS_RE = re.compile(r"\b(?:" + "|".join(_HARMLESS_PHRASES) + r")\b")
# A negated amount ("không quá 4 môn") is a limit, not a rejection of the course after it.
_NEGATED_LIMIT_RE = re.compile(
    rf"\b{_NEGATOR}(?:\s+\w+){{0,3}}?\s+(?:qua|vuot qua|hon|exceed|more than|over)\b")
_COURSE_NEGATION_RE = re.compile(
    rf"\b(?:{_NEGATOR}|tranh|avoid|without|ne|{_DROP})(?:\s+\w+){{0,5}}\s*$")
# "trừ X", "except X": only right before the course, "trừ" is too common elsewhere.
_EXCEPT_RE = re.compile(
    r"(?<!khong )(?<!dont )\b(?:ngoai tru|tru|except(?: for)?|(?:anything|everything|any (?:course|one|subject)) but|"
    r"(?:(?:bat (?:cu|ky)|mon (?:nao|gi) cung (?:duoc|ok))(?: (?:mon|hoc phan|nao|gi|cung|duoc))*,? )ngoai)"
    r"(?: (?:ra|di|ca|mon|hoc phan|course))*\s*:?\s*$")
# "X thì tuyệt đối không xếp", "X definitely not": an emphatic refusal after the course.
_EMPHATIC = (r":?\s*(?:(?:thi|em|minh|toi|se|la|(?:ky|ki) nay|i) )*(?:tuyet doi|nhat quyet|nhat dinh|chac chan|"
             r"absolutely|definitely)(?: la)? (?:khong|dont|don't|do not|chua|not|never)"
             r"(?: (?:duoc|nen|muon|can|phai|co|want to))*"
             r"(?:\s+(?:xep|them|dua|hoc|dang ky|chon|lay|cho|add|take|include|schedule|put)\b|"
             r"(?=\s*(?:$|[,.;!?]|(?:ky|ki) nay\b|this (?:term|semester)\b|nhe\b|nha\b|dau\b)))")
# A demand written after the course: "X phải có trong kỳ này".
_REQUIRED = (r"(?:(?:(?:nhat dinh|bat buoc|chac chan|nhat quyet)(?: la)? )?(?:phai (?:co|hoc|xep|dang ky|nam|duoc)|"
             r"bat buoc (?:co|hoc|xep)|(?:must be|must stay|has to be|have to be)(?! (?:excluded|removed|dropped|skipped|left out)))|"
             r"la mon (?:ma )?(?:em|minh|toi) (?:rat )?(?:muon|can|phai))\b")
_REQUIRED_AFTER_RE = re.compile(rf"^\s*(?:(?:thi|em|minh|toi) )*{_REQUIRED}")
_BACK_REQUIRED_RE = re.compile(
    rf"^(?:(?:nhung|ma|thi|em|minh|toi) )*(?:mon (?:do|nay|ay)|no|it|that course)(?: (?:thi|lai|van|cung))* {_REQUIRED}")
# "kỳ này em không đăng ký môn đó": the term comes before the refusal.
_TERM_LEAD_RE = re.compile(r"^(?:(?:con|thi|nen|em|minh|toi) )*(?:(?:hoc )?(?:ky|ki) (?:nay|toi)|this (?:term|semester)),? ")
# "instead of X", "thay cho X": X is the course given up.
_REPLACED_RE = re.compile(
    r"\b(?:instead of|rather than|in place of|thay vi|thay cho|thay the cho)(?: (?:mon|hoc phan|course))?\s*$")
# "thay X bằng Y", "replace X with Y": both halves are needed.
_SWAP_BEFORE_RE = re.compile(r"\b(?:thay|doi|replace|swap|switch)(?: (?:mon|hoc phan|course))?\s*$")
_SWAP_AFTER_RE = re.compile(r"^\s*(?:bang|sang|thanh|lay|with|for|to)\b")
# Rejections written after the course, in the same clause.
_COURSE_REMOVAL_SUFFIX_RE = re.compile(
    r"^\s*thi\s+(?:(?:em|toi|minh|anh|chi)\s+)?(?:(?:khong|dont|chua)\s+(?:muon|can|thich|hoc|lay|dang ky)|"
    r"dont (?:xep|them|dua))\b|"
    r"^\s*(?:thi\s+)?(?:ra khoi\b|khoi (?:danh sach|ke hoach)\b|(?:de|hoan)(?: lai)?(?: sang| qua)? (?:ky|ki|hoc ky) "
    r"(?:sau|khac)\b|(?:bo|loai)(?:\s+(?:di|ra))?(?:\s+(?:nhe|nha|a))?\s*(?:$|[,.;!?]))|"
    # "X thì khoan đã", "X tạm khoan".
    r"^\s*(?:thi )?(?:(?:chac|de|em|minh|toi|xin|nen|cu|tam) )*khoan(?: lai)?(?: (?:da|hoc|xep))?"
    r"(?: (?:sang |qua )?(?:ky|ki|hoc ky) (?:sau|khac))?(?: (?:nhe|nha|a))?"
    r"\s*(?:$|[,.;!?])|"
    # "cả X lẫn Y em đều không muốn học".
    r"^\s*(?:(?:em|minh|toi) )?deu (?:khong|chua) (?:muon |can |thich )?(?:hoc|lay|dang ky)"
    r"(?: (?:nhe|nha|a))?\s*(?:$|[,.;!?])|"
    # "Em đã học X rồi đừng xếp lại": "lại" says the rejection is about X.
    r"^\s*(?:xong )?roi (?:nen )?(?:dont|khoi|khong (?:can )?) ?(?:xep|them|dua|hoc|dang ky) lai(?: (?:nhe|nha|a))?"
    r"\s*(?:$|[,.;!?])|"
    # "X em học rồi đừng xếp lại", with no comma before the rejection.
    r"^\s*(?:thi )?(?:(?:em|minh|toi) )?(?:da )?(?:hoc|qua|dat|thi)(?: (?:xong|qua))? (?:roi|xong) (?:nen )?"
    r"(?:dont|khoi|khong (?:can )?)(?: ?(?:xep|them|dua|hoc|dang ky))?(?: lai| nua)?(?: (?:nhe|nha|a))?"
    r"\s*(?:$|[,.;!?])|"
    rf"^\s*{_EMPHATIC}|"
    # "X thì kỳ này em không đăng ký môn đó", with no comma.
    r"^\s*(?:thi )?(?:(?:ky|ki) nay )?(?:(?:em|minh|toi) )?(?:khong|chua|dont) (?:(?:muon|can) )?"
    r"(?:dang ky|hoc|xep|them|chon) mon (?:do|nay|ay)\b|"
    # "riêng X thì thôi", "X thì không đời nào", "ngoài X ra môn nào cũng được".
    r"^\s*thi (?:thoi|khong doi nao)\b(?=[^,.;!?]*(?:$|[,.;!?]))(?! (?:cung|duoc))|"
    r"^\s*ra(?: thi)?,? (?:(?:cac )?mon )?(?:nao|gi) cung (?:duoc|ok|on)\b|"
    # "X để sang năm đi", "X dời qua kỳ khác", "X hoãn lại".
    r"^\s*(?:thi )?(?:(?:em|minh|toi) )?(?:(?:xin|cu|nen) )?"
    r"(?:(?:de|doi|lui|hoan|don)(?: lai)? (?:(?:sang|qua|den|toi) )?"
    r"(?:nam(?: (?:sau|toi|khac))?|(?:ky|ki|hoc ky|dot|lan) (?:khac|sau|he))\b|hoan lai\b)|"
    rf"^\s*(?:thi )?(?:(?:em|minh|toi) )?(?:{_SHORT_NO}|khong) (?:dc|duoc) (?:xep|them|dang ky|hoc|dua)\b|"
    r"^\s*(?:thi )?(?:gat|rut|go|xoa|bo|loai)(?: (?:di|ra))? ?(?:khoi (?:list|danh sach|ke hoach|lich)|ra)\b|"
    # "X must be excluded", "X phải bị loại".
    r"^\s*(?:(?:must|should|has to|needs to) (?:be (?:excluded|removed|dropped|left out|skipped)|"
    r"not be (?:included|added|scheduled|taken))|(?:phai|can) (?:bi )?(?:loai|bo)(?: (?:ra|di))?(?: nhe)?\s*(?:$|[,.;!?]))")
# A whole later clause that turns down the course named last ("..., đừng xếp lại").
_PLURAL = r"(?:ca (?:hai|2|ba|3)(?: mon)?|(?:2|3|hai|ba|may|nhung|cac) mon (?:do|nay|ay)|chung|them|both|those)"
_IT = rf"(?: (?:no|mon (?:do|nay|ay)|it|that(?: course| one)?|this one|{_PLURAL}))?"
_END = (r"(?: (?:lai|nua|vao|di|nhe|nha|a|dau|again|please|pls|yet|this (?:term|semester)|(?:ky|ki) (?:nay|toi)|"
        r"(?:giup|cho) (?:em|minh|toi)|giup))*\s*$")
_BACK_REJECTIONS = (
    rf"(?:dont|khong|{_SHORT_NO}|{_FORBID}|chua)(?: (?:muon|can|nen|duoc|dc))? (?:xep|them|dua|hoc|dang ky|chon){_IT}",
    rf"{_FORBID}{_IT}",
    rf"(?:gat|rut|go|xoa|bo|loai|dua|keo){_IT} ra(?: khoi(?: (?:list|danh sach|ke hoach|lich))?)?",
    rf"(?:gat|rut|go|xoa){_IT}(?: di)?",
    rf"(?:de|doi|lui|hoan|don){_IT}(?: lai)?(?: (?:sang|qua|den|toi))? nam(?: (?:sau|toi|khac))?",
    rf"(?:don't|dont|do not)(?: (?:want to|need to))? (?:add|include|schedule|take|put){_IT}",
    rf"(?:de|hoan){_IT}(?: lai)?(?: sang| qua)? (?:(?:ky|ki|hoc ky|lan) (?:sau|khac)|sau)",
    rf"(?:bo|loai|skip|drop|remove|leave|postpone){_IT}(?: (?:out|ra|for (?:later|now|next time)))?",
    rf"(?:thoi )?khoi(?: xep| hoc)?{_IT}",
    rf"(?:dont|khong)(?: can)? (?:cho|dua|xep|them){_IT}(?: vao)? (?:ke hoach|danh sach|lich)",
    rf"(?:tam khoan(?: (?:hoc|xep))?|khoan (?:hoc|xep)){_IT}(?: da)?",
)
_BACK_REJECTION_RE = re.compile(
    r"^\s*(?:(?:thi|nen|thoi|cu|em|minh|toi|please|so|i|let's) )*(?:" + "|".join(_BACK_REJECTIONS) + ")" + _END)
# A course reported as passed is not wanted again: "X học rồi", "em đã qua X".
_PASSED_BEFORE_RE = re.compile(
    r"(?:\bda (?:hoc(?: xong| qua)?|qua|pass|dat|hoan thanh)|\b(?:em|minh|toi) (?:moi |vua )?(?:qua|pass)|"
    r"\b(?:vua|moi|em|minh|toi) hoc (?:xong|qua)|\b(?:vua|moi) (?:xong|qua)|"
    r"\b(?:i|i've|i have) (?:already )?passed)(?: (?:duoc|ca|mon|hoc phan|course))*\s*$")
# "em học X rồi": only "rồi" after the course says it is over.
_STUDIED_BEFORE_RE = re.compile(r"\b(?:em|minh|toi) hoc(?: (?:ca|mon|hoc phan))*\s*$")
_STUDIED_AFTER_RE = re.compile(r"^\s*(?:xong )?roi\b")
_PASSED_AFTER_RE = re.compile(
    r"^\s*(?:thi )?(?:(?:em|minh|toi) )?(?:da (?:hoc|qua|pass|dat|hoan thanh)(?: xong| qua)?(?: roi)?|"
    r"(?:hoc|qua|pass|dat|hoan thanh)(?: xong| qua)? roi|xong roi)"
    r"(?=\s*(?:$|[,.;!?]|(?:nhung|but|con|nen|ma|va)\b))")
# A wish to take it again ("học lại", "cải thiện", "rớt"), unless that is itself turned down.
_RETAKE_RE = re.compile(
    r"(?<!dont )(?<!khong )(?<!khoi )(?<!can )\b(?:hoc lai|thi lai|cai thien|retake|rot|truot|van (?:muon|xep)|cu xep)\b")


def _reported_passed(text: str, start: int, end: int, previous_end: int, following: int, studied: bool) -> bool:
    before = _CLAUSE_SPLIT_RE.split(text[previous_end:start])[-1]
    after = text[end:following]
    if _RETAKE_RE.search(before) or _RETAKE_RE.search(after):
        return False
    return bool(_PASSED_BEFORE_RE.search(before) or _PASSED_AFTER_RE.match(after)
                or (studied and _STUDIED_AFTER_RE.match(after)))


# "chưa học X đâu, khoan đã": the pause is about X.
_NOT_YET_BEFORE_RE = re.compile(r"\bchua (?:voi )?(?:hoc|xep|them|dang ky|lay)(?: mon| hoc phan)?\s*$")
_PAUSE_AFTER_RE = re.compile(
    r"^(?: (?:dau|voi|nhe|nha))*\s*[,.;]?\s*(?:cu )?khoan(?: da)?(?: nhe| nha)?\s*(?:$|[,.;!?])")
_SINGLE_RE = re.compile(r"\b(?:no|it|(?<!hai )(?<!ba )(?<!may )(?<!nhung )(?<!cac )(?<!2 )(?<!3 )mon (?:do|nay|ay)|that(?: course| one)?|this one)\b")
# After a change of mind: "I do need it", "thôi cứ xếp đi".
_BACK_REQUEST_RE = re.compile(
    r"\b(?:need|want|include|keep|add|muon|can|phai|them|xep|giu)\b.*\b(?:it|that course|no|mon (?:do|nay|ay))\b|"
    r"\b(?:cu )?(?:xep|them|giu|dang ky)(?: lai)?(?: di| nhe| vao)?\s*$")
_EXPLICIT_REQUEST_RE = re.compile(r"\b(?:muon|them|xep|dang ky|want|add|need|include|mien (?:la|sao)|chi can|as long as)\b")
# A mention is understood as a request only with such wording beside it; otherwise the student is
# told that the stance was guessed. Deliberately narrow: a missed refusal must not look understood.
_ASKING_BEFORE_RE = re.compile(
    r"(?:\b(?:muon|them|xep|dang ky|hoc|chon|lay|giu|dua|uu tien|bo sung|b_ sung|can|co|gom|cho (?:em|minh|toi)|"
    r"mien (?:la|sao)|as long as|want|add|include|need|take|study|put|pick|keep|register(?: for)?|schedule|"
    r"enroll in|have|with|like)\b|\b(?:phai|bat buoc) (?:co|hoc|xep))"
    r"(?: (?:ca|mon|hoc phan|course|class|the|them|duoc|vao|lai|hoc|cho (?:em|minh|toi)|me|to))*\s*:?\s*$")
_ASKING_AFTER_RE = re.compile(
    r"^\s*(?:(?:thi|deu|cho (?:em|minh|toi)|giup (?:em|minh|toi)|(?:ky|ki) (?:nay|toi)|em|minh|toi) )*"
    r"(?:phai|bat buoc|nhat dinh|muon (?:hoc|lay)|cung muon|vao (?:ke hoach|lich|nhe|di|giup|cho)|xep|them|dang ky|"
    r"(?:(?:must|should|has to|needs to) be )?(?:included|added|scheduled|taken)|must|is a must|in the plan|"
    r"(?:is|la) (?:in|mandatory|required|bat buoc))\b")
# A wish that is only a preference, or a report of a result, needs no such notice.
_SOFT_OR_RECORD_RE = re.compile(
    r"\b(?:uu tien|neu (?:duoc|co the)|thich|quan tam|prefer|interested|if possible|rot|truot|n_|no mon|failed|"
    r"retake|hoc lai|thi lai|cai thien|diem (?:thap|kem))\b")
_LIST_GAP_RE = re.compile(r"(?:\s|[,/&+]|\b(?:va|and|voi|cung|hoac|or|ca|lan|mon|hoc phan|course)\b)*")


# "học ít thôi", "vừa sức", "càng nhiều càng tốt": an amount of study without a figure.
_UNITS = r"(?:mon|tin chi|tin|hoc phan)"
_AMOUNT_WISHES = (
    ("light",      rf"(?:hoc|dang ky|xep|lay) it(?: {_UNITS}(?: cho\b[^,.;!?]*)?| thoi| hon)(?: (?:thoi|nhe|nha|a))*"
              rf"(?=\s*(?:$|[,.;!?]|vi\b|do\b))|it {_UNITS} nhat co the"),
    ("moderate", r"(?:hoc|dang ky|xep|lay)(?: o muc| lich| ke hoach)? (?:vua phai|vua suc|vua vua)"),
    ("heavy", rf"cang nhieu(?: {_UNITS})? cang tot|(?:{_UNITS}|hoc) nhieu nhat co the|nhieu {_UNITS} nhat co the"),
)


def _amount_wish(message: str) -> list[FieldUpdate]:
    text = fold(mark(unicodedata.normalize("NFC", message)))
    found = [
        (match.start(), workload)
        for workload, pattern in _AMOUNT_WISHES
        for match in re.finditer(rf"\b(?:{pattern})", text)
        if not re.search(rf"\b{_NEGATOR}(?: (?:muon|can|nen|phai|duoc))?\s*$", text[:match.start()])
    ]
    if not found:
        return []
    return [FieldUpdate(field="workload", value=max(found)[1], evidence=message[:1000])]


# "để X sang kỳ sau", "chưa học X kỳ này": the verb and the term surround the course.
_LATER_BEFORE_RE = re.compile(
    r"^(?:\s|(?:thi|em|minh|toi|e|cu|xin|nen|ky nay|ki nay)\b)*(?:de|doi|chuyen|don)(?: (?:mon|hoc phan))?\s*$")
_LATER_AFTER_RE = re.compile(
    r"^\s*(?:(?:lai|sang|qua|cho|den|toi|vao) )*(?:hoc )?(?:(?:hoc )?(?:ky|ki)|nam) (?:sau|khac|toi nua)\b")
_NOT_NOW_BEFORE_RE = re.compile(r"\bchua (?:hoc|dang ky|lay|xep|chon)(?: (?:mon|hoc phan))?\s*$")
_NOT_NOW_AFTER_RE = re.compile(
    r"^\s*(?:(?:trong|o|vao) )?(?:hoc )?(?:ky|ki) (?:nay|toi)(?: (?:dau|nhe|nha|a|vay|thoi))*\s*(?:$|[,.;!?])")


def _is_put_off(gap: str, after: str) -> bool:
    clause = _CLAUSE_SPLIT_RE.split(gap)[-1]
    if _LATER_BEFORE_RE.search(clause) and _LATER_AFTER_RE.match(after):
        return True
    return bool(_NOT_NOW_BEFORE_RE.search(clause) and (
        _NOT_NOW_AFTER_RE.match(after) or re.search(r"\b(?:ky|ki) (?:nay|toi)\b", clause)))


def _is_negated(prefix: str) -> bool:
    segment = re.split(r"\b(?:va|and|ma)\b|\d+", _CLAUSE_SPLIT_RE.split(prefix)[-1])[-1]
    if _REPLACED_RE.search(segment) or _EXCEPT_RE.search(prefix):  # "anything but" holds a clause splitter.
        return True
    segment = _HARMLESS_RE.sub(" ", segment)
    if _NOT_ONLY_RE.search(segment) or _DOUBLE_NEGATION_RE.search(segment):
        return False
    return bool(_COURSE_NEGATION_RE.search(_NEGATED_LIMIT_RE.sub(" ", segment)))


def _read_mentions(text: str, mentions: list[tuple[int, int, str]]):
    """Polarity of each course; returns (requested, excluded, spans to blank, stance not understood)."""
    stances: dict[str, list[tuple[bool, bool]]] = {}  # code -> [(rejected, explicitly asked)]
    used_clauses: list[tuple[int, int]] = []
    group: list[str] = []  # Courses joined by "và" or commas, ending at the current one.
    previous_end, rejected, replaced, studied = 0, False, False, False
    understood: set[str] = set()
    for index, (start, end, code) in enumerate(mentions):
        gap = text[previous_end:start]
        # "X must be included, and X must be excluded" repeats a course, it is not a list.
        in_list = bool(index) and bool(_LIST_GAP_RE.fullmatch(gap)) and mentions[index - 1][2] != code
        # One negation covers the list that follows it, but "instead of X, Y" is not a list.
        if not in_list:
            group = []
            studied = bool(_STUDIED_BEFORE_RE.search(_CLAUSE_SPLIT_RE.split(gap)[-1]))
        if not (in_list and not (replaced and "," in gap)):
            listed: list[str] = []
            rejected = _is_negated(gap) or _is_put_off(gap, text[end:])
            replaced = bool(_REPLACED_RE.search(gap))
            if _SWAP_BEFORE_RE.search(gap) and _SWAP_AFTER_RE.match(text[end:]):
                rejected = replaced = True
        following = mentions[index + 1][0] if index + 1 < len(mentions) else len(text)
        if _NOT_YET_BEFORE_RE.search(text[:start]) and _PAUSE_AFTER_RE.match(text[end:]):
            rejected = True
        removed = bool(_COURSE_REMOVAL_SUFFIX_RE.match(text[end:]))
        passed = _reported_passed(text, start, end, previous_end, following, studied)
        if removed or passed:
            rejected = True
            # "thêm X, Y em học rồi" reports Y only; X opened the list as a request.
            if not removed and listed and stances[listed[0]][-1][1]:
                listed = []
            for other in listed:  # "X và Y ra khỏi danh sách" drops both.
                stances[other][-1] = (True, False)
        listed.append(code)
        group.append(code)
        clause_start = _CLAUSE_SPLIT_RE.split(gap)[-1]
        clause_end = _CLAUSE_SPLIT_RE.split(text[end:following])[0]
        if (_ASKING_BEFORE_RE.search(clause_start) or _ASKING_AFTER_RE.match(text[end:])
                or _DOUBLE_NEGATION_RE.search(clause_start) or _SOFT_OR_RECORD_RE.search(f"{clause_start} {clause_end}")
                or (in_list and len(group) > 1 and group[-2] in understood)):
            understood.add(code)
        if in_list and code in understood:  # "cả X và Y đều bắt buộc có"
            understood.update(group)
        asked = not rejected and bool(_EXPLICIT_REQUEST_RE.search(clause_start)
                                      or _REQUIRED_AFTER_RE.match(text[end:]))
        if code in stances and CORRECTION_RE.search(text[mentions_end(mentions, code, index):start]):
            stances[code] = []
        stances.setdefault(code, []).append((rejected, asked))
        previous_end = end
        # Later clauses that name no course refer back to this one.
        bounds = [end + m.end() for m in _CLAUSE_SPLIT_RE.finditer(text[end:following])]
        pieces = list(zip(bounds, [*(b - 1 for b in bounds[1:]), following]))
        if following < len(text):
            pieces = pieces[:-1]  # The last piece introduces the next course.
        changed_mind = False
        for piece_start, piece_end in pieces:
            piece = text[piece_start:piece_end].strip(" ,.;!?")
            changed_mind = changed_mind or bool(CORRECTION_RE.search(piece))
            piece = CORRECTION_RE.sub(" ", piece).strip()
            if _BACK_REQUEST_RE.search(piece) or _SOFT_OR_RECORD_RE.search(piece):
                understood.add(code)
            if _SINGLE_RE.search(piece):
                piece = _TERM_LEAD_RE.sub("", piece)
            if _BACK_REJECTION_RE.match(piece):
                # "X và Y em học rồi, đừng xếp lại" turns down both, unless the list
                # opened as a request or the clause points at a single course.
                targets = [code]
                if len(group) > 1 and not any(s[1] for s in stances[group[0]]) and not _SINGLE_RE.search(piece):
                    targets = group
                for target in targets:
                    if changed_mind:
                        stances[target] = []
                    else:  # A plain mention is replaced; an explicit request now conflicts.
                        stances[target] = [s for s in stances[target] if s[1]]
                    stances[target].append((True, False))
                used_clauses.append((end, piece_end))
            elif _BACK_REQUIRED_RE.match(piece):
                stances[code] = [(False, True)] if changed_mind else [*stances[code], (False, True)]
                used_clauses.append((end, piece_end))
            elif changed_mind and _BACK_REQUEST_RE.search(piece) and not _is_negated(piece):
                stances[code] = [(False, True)]
                used_clauses.append((end, piece_end))
    requested = [code for code, items in stances.items() if any(not r for r, _ in items)]
    excluded = [code for code, items in stances.items() if any(r for r, _ in items)]
    unclear = [code for code in requested if code not in understood and code not in excluded]
    return requested, excluded, used_clauses, unclear


def mentions_end(mentions, code: str, before: int) -> int:
    """End of the previous mention of code."""
    return next(end for _, end, other in reversed(mentions[:before]) if other == code)


_SUBSTANTIVE_FILLER_WORDS = frozenset({
    "toi", "minh", "em", "ban", "muon", "can", "thich", "hoc", "dang", "ky",
    "uu", "tien", "mon", "phan", "bo", "loai", "tru", "tranh", "khong",
    "chua", "va", "them", "cung", "cho", "voi", "di", "nhe", "nha", "a",
    "i", "want", "to", "take", "study", "learn", "course", "courses",
    "prefer", "exclude", "skip", "drop", "avoid", "not", "and", "also", "please",
})


def _extract_course_mentions(message: str, catalog: Catalog) -> tuple[list[str], list[str], str, list[str]]:
    if not message or not catalog.courses:
        return [], [], message, []
    nfc_message = unicodedata.normalize("NFC", message)
    folded_message, index_map = fold(nfc_message), fold_map(nfc_message)
    marked_message = fold(mark(nfc_message))
    if not folded_message:
        return [], [], message, []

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

    matched_spans: list[tuple[int, int]] = []
    remove_spans: list[tuple[int, int]] = []
    mentions: list[tuple[int, int, str]] = []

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

            mentions.append((remove_start, span_end, course_code))

    mentions.sort()
    requested_course_codes, excluded_course_codes, used_clauses, unclear = _read_mentions(marked_message, mentions)
    # "X khó quá, để kỳ sau" is about X, not a wish for hard courses.
    remove_spans.extend(used_clauses)

    if not remove_spans:
        return [], [], message, []

    nfc_chars = list(nfc_message)
    for f_start, f_end in remove_spans:
        if f_start < f_end:
            nfc_start = index_map[f_start]
            nfc_end = index_map[f_end - 1] + 1
            for idx in range(nfc_start, nfc_end):
                nfc_chars[idx] = " "
    return requested_course_codes, excluded_course_codes, "".join(nfc_chars), unclear


# A clause made only of these words asks for a plan without stating a preference.
_PLAN_REQUEST_WORDS = frozenset(
    "em toi minh anh chi ad gio bay muon can xem cac nhung phuong an ke hoach lo trinh goi y tu van de xuat "
    "cho ky ki hoc mon tin toi tiep theo sau nay voi nhe nha a roi thi va lap len mot vai giup dang show me "
    "see want to the plan plans options next term semester my for i would like please suggest recommend "
    "course courses now lai retake".split())
_STUDENT_FACT_RE = re.compile(
    r"\b(?:(?:vua|moi) (?:hoc|hoan thanh|qua|dat|xong|thi|rot|truot)|da (?:thi|xong)|gpa|"
    r"nam (?:thu )?(?:nhat|hai|ba|tu|bon|cuoi|[1-6])|(?:first|second|third|fourth|final)[ -]year|"
    r"i(?: have|'ve)? (?:already )?(?:taken)|nhap hoc (?:nam|khoa|tu)|trong (?:so )?do (?:co )?\d+|"
    r"con(?: lai)? \d+ (?:tin chi|tin|mon|hoc phan) (?:(?:la|ma) )?(?:chua|nua)|"
    r"(?:chuong trinh|ctdt)(?: (?:cua )?(?:em|minh|toi))? (?:co|gom|tong(?: cong)?|la) \d+)\b")
_WISH_RE = re.compile(r"\b(?:muon|can|thich|want|would like|prefer)\b")


def _states_a_wish(folded: str) -> bool:
    """False when the note only reports facts about the student or asks to see a plan."""
    for part in re.split(r"[,.;!?]|\b(?:nhung|but|nen|so)\b", folded):
        part = re.sub(r"\bduoc (?:khong|ko)\b", " ", part)
        if (_STUDENT_FACT_RE.search(part) or FACT_RE.search(part)) and not _WISH_RE.search(part):
            continue
        words = re.findall(r"\w+", part)
        if _STUDY_HINT.search(part) and not set(words) <= _PLAN_REQUEST_WORDS:
            return True
    return False


def _has_substantive_intent_text(text: str) -> bool:
    cleaned = re.sub(r"[^\w\s]", " ", fold(text))
    tokens = [tok for tok in cleaned.split() if tok]
    return any(tok not in _SUBSTANTIVE_FILLER_WORDS for tok in tokens)


# Requests about data the catalog does not hold. Written accented; an unaccented note is matched
# against the folded form, so patterns that become ambiguous without accents are listed per form.
_WEEKDAY = r"thứ (?:[2-7]|hai|ba|tư|năm|sáu|bảy)(?!\w)"
_NO_DATA = {
    "giờ học": (
        (r"buổi (?:sáng|chiều|tối|trưa)", r"giờ học", r"khung giờ",
         rf"(?:vào|nghỉ|trống|rảnh|bận|sáng|chiều|tối|trừ|tránh|ngày|lịch|(?<!môn )học)(?: các)? {_WEEKDAY}",
         rf"{_WEEKDAY} (?:hàng tuần|em (?:bận|rảnh))", r"chủ nhật", r"cuối tuần",
         r"(?<!chi )tiết (?:\d+|đầu|cuối)(?:\s*(?:-|đến|tới)\s*\d+)?",
         r"(?:mon|tues|wednes|thurs|fri|satur|sun)days?", r"(?:morning|afternoon|evening|night)s?(?! shift)",
         r"weekends?", r"class (?:time|hour)s?", r"time slots?", r"(?:một|mỗi) (?:buổi|ngày)"),
        (r"(?:học|lớp|ca) (?:sáng|chiều|tối(?! (?:đa|thiểu|ưu)))", r"ca (?:học|[1-6])", r"ban (?:ngày|đêm)"),
        (r"ca (?:sang|chieu|toi(?! (?:da|thieu)))", r"ca hoc (?:buoi|sang|chieu|toi|som|muon)", r"ban ngay"),
    ),
    "thời khóa biểu": (
        (r"thời khóa biểu", r"trùng (?:lịch(?! thi)|giờ|tiết|ca)(?: học)?", r"lịch(?: học)? (?:bị )?trùng",
         r"(?:schedule|timetable|time) (?:conflict|clash|overlap)s?", r"timetables?", r"(?:overlapping|clashing) classes"),
        (r"thời khoá biểu",), (),
    ),
    "giảng viên": (
        (r"giảng viên", r"giáo viên", r"lecturers?", r"professors?", r"instructors?", r"teachers?", r"taught by"),
        (r"(?<!thưa )(?<!chào )(?<!dạ )(?<!mong )(?<!nhờ )(?:thầy cô|thầy(?! cô)|cô giáo|cô(?! (?:đọng|lập|đặc|đơn)))"
         r"(?! (?:ơi|ạ|tư vấn|giúp|cho (?:em|mình)))",),
        (r"(?<!thua )(?<!chao )thay co(?! (?:oi|a|tu van|giup)\b)", r"thay (?:day|giao)", r"co giao", r"(?:gap|cua) thay(?! (?:doi|the))"),
    ),
    "phòng học": (
        (r"(?<!quốc )(?<!đề )(?<!dự )phòng (?:học(?! (?:kỳ|kì))|máy lạnh|[a-z]?\d{3})", r"giảng đường", r"gần cổng",
         r"điều hòa", r"máy lạnh", r"máy chiếu", r"tòa(?: nhà)? [a-z]\d*", r"classrooms?", r"(?:class )?rooms?",
         r"air[- ]?condition\w*", r"buildings?"),
        (r"điều hoà", r"toà(?: nhà)? [a-z]\d*"), (),
    ),
    "lịch thi": (
        (r"lịch thi", r"ngày thi", r"(?<!vừa )(?<!mới )(?<!đã )thi (?:cuối|giữa) (?:kỳ|kì)(?! (?:xong|rồi|trượt|rớt))",
         r"thi (?:sau|trước) ngày(?: \d+(?:/\d+)?)?", r"(?:final|midterm)(?: exam)?s? (?:after|before|on|date|schedule)\w*",
         r"exam (?:schedule|date|timetable|week)s?", r"exams? (?:after|before)"),
        (), (),
    ),
    "sĩ số": (
        (r"sĩ số", r"lớp(?: học)? (?:quá |thật |rất )?(?:đông|vắng|nhỏ|ít người|ít sinh viên)",
         r"(?:ít|đông) (?:sinh viên|người)(?: học)?",
         r"lớp (?:dưới|trên|không quá|ít hơn) \d+(?: (?:người|sinh viên|sv|bạn))?",
         r"class sizes?", r"(?:small|large|big) class(?:es)?", r"crowded(?: class(?:es)?)?", r"students? (?:per|in (?:a|the)) class"),
        (), (),
    ),
}
_INDIFFERENT_RE = re.compile(
    r"\b(?:(?:sao|the nao|luc nao|khi nao|gio nao|ai|dau) cung (?:duoc|ok|on)|khong (?:quan trong|quan tam|thanh van de)|"
    r"(?:don't|dont|do not) (?:care|mind)|(?:does not|doesn't) matter|any(?:time| time| day) is (?:fine|ok))\b")
_SEGMENT_SPLIT_RE = re.compile(r"(?<!\d)[,.;!?]|[,.;!?](?!\d)|\b(?:nhưng|và|còn|nhung|va|con|but|and)\b")
_FIGURE_RE = re.compile(
    r"(?<![\w])\d+(?:[.,/]\d+)?(?!\w)(?!\s*(?:tín|tin|tc\b|credits?))")
_COUNT_AFTER_RE = re.compile(r"\s*(?:môn|mon|học phần|hoc phan|courses?)\b")


def _set_aside_unavailable(message: str) -> tuple[str, str, list[str]]:
    """Returns (text to read, text stating a study goal, topics without data).

    The first keeps every position but loses the unavailable phrases and their figures, so
    "sĩ số dưới 40" cannot become a limit; the second drops those segments altogether.
    """
    text = unicodedata.normalize("NFC", message)
    lowered = text.lower()
    if len(lowered) != len(text):
        return message, message, []
    accented = any(ord(c) > 127 and c.isalpha() for c in lowered)
    chars, topics, goal = list(text), set(), []
    start = 0
    for bound in [*_SEGMENT_SPLIT_RE.finditer(lowered), None]:
        end = bound.start() if bound else len(lowered)
        segment = lowered[start:end]
        found = []
        for topic, (common, with_accents, without) in _NO_DATA.items():
            if accented:
                patterns = [*common, *with_accents]
            else:  # Folded "thầy", "cô", "tối", "cả" read as other words.
                patterns = [*map(fold, common), *without]
                if topic in ("thời khóa biểu", "phòng học"):
                    patterns += map(fold, with_accents)
            for pattern in patterns:
                found += [(topic, m.start(), m.end()) for m in re.finditer(rf"(?<!\w)(?:{pattern})(?!\w)", segment)]
        careless = bool(_INDIFFERENT_RE.search(fold(segment)))
        separator = lowered[end:bound.end()] if bound else ""
        if found and not careless:
            names = {topic for topic, _, _ in found}
            topics |= names
            for _, first, last in found:
                chars[start + first:start + last] = ";" + " " * (last - first - 1)
            for figure in _FIGURE_RE.finditer(segment):
                # "4 môn không trùng lịch" still counts the courses of the term.
                if names == {"thời khóa biểu"} and _COUNT_AFTER_RE.match(segment[figure.end():]):
                    continue
                chars[start + figure.start():start + figure.end()] = " " * len(figure.group())
            if "giảng viên" in names:  # "thầy dạy dễ hiểu" says nothing about course difficulty.
                first = min(first for topic, first, _ in found if topic == "giảng viên")
                for word in re.finditer(r"(?<!\w)(?:dễ|khó|de|kho)(?!\w)", segment[first:]):
                    a = start + first + word.start()
                    chars[a:a + len(word.group())] = " " * len(word.group())
        kept = segment + separator
        indifferent = careless or bool(re.search(r"\bnao cung (?:duoc|ok)\b", fold(segment)))
        goal.append((". " if found else kept, indifferent))
        start = bound.end() if bound else end
    if not topics:
        return message, message, []
    stated = "".join(". " if indifferent else part for part, indifferent in goal)
    return "".join(chars), stated, [topic for topic in _NO_DATA if topic in topics]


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
    readable, goal_text, no_data = _set_aside_unavailable(message)
    if no_data:
        diagnostics.warnings.append(
            f"Hệ thống chưa có dữ liệu về {', '.join(no_data)} nên chưa xét được yêu cầu này; "
            "hãy kiểm tra trên cổng đăng ký.")
    requested_courses, excluded_courses, remaining_message, unclear = _extract_course_mentions(readable, catalog)
    if unclear:
        diagnostics.warnings.append(
            f"Hệ thống hiểu bạn quan tâm {', '.join(unclear)} nhưng chưa chắc bạn muốn học hay bỏ môn này; "
            "hãy kiểm tra lại lựa chọn.")
    both = sorted(set(requested_courses) & set(excluded_courses))
    if both:
        requested_courses = [code for code in requested_courses if code not in both]
        diagnostics.warnings.append(
            f"Yêu cầu mâu thuẫn: học phần {', '.join(both)} vừa được yêu cầu học vừa được yêu cầu bỏ; "
            "hệ thống ưu tiên loại trừ.")
    has_course_mentions = bool(requested_courses or excluded_courses)
    parse_text = remaining_message if has_course_mentions else readable
    rules = preference_updates(parse_text)
    constraints, minimums = parse_with_minimums(parse_text)
    if not any(u.field == "workload" for u in rules):
        rules += _amount_wish(parse_text)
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
    for field, minimum in dict.fromkeys(minimums):
        cap, unit = state.values.get(field), "tín chỉ" if field == "target_credits" else "môn"
        other = "target_course_count" if field == "target_credits" else "target_credits"
        kept, kept_unit = (cap, unit) if cap else (
            state.values.get(other), "môn" if other == "target_course_count" else "tín chỉ")
        if kept and (not cap or minimum <= cap):
            diagnostics.warnings.append(
                f"Chưa áp dụng mức tối thiểu {minimum} {unit}: "
                f"hệ thống chỉ giới hạn được mức tối đa ({kept} {kept_unit}).")
            applied_any = True
        else:
            state.questions.append(minimum_question(field, minimum, cap))
    # A stated figure that set nothing must not disappear silently.
    for field, value in dict.fromkeys(requested_figures(parse_text)):
        cap = state.values.get(field)
        if (cap and cap <= value) or (field, value) in minimums or any(
                q.startswith(f"{field}:") for q in [*state.questions, *diagnostics.questions]):
            continue
        # "thấp hơn 19" is applied as 18; a corrected figure is replaced on purpose.
        if cap and (cap == value - 1 or CORRECTION_RE.search(fold(mark(parse_text)))
                    or re.search(r"\ba khong\b", fold(parse_text))):
            continue
        unit, limit = ("tín chỉ", "mức tối đa") if field == "target_credits" else ("môn", "số môn tối đa")
        diagnostics.warnings.append(
            f"Chưa áp dụng số {value} {unit} trong ghi chú; hãy nhập giới hạn ở biểu mẫu nếu bạn muốn đặt {limit}.")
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
            and _states_a_wish(fold(mark(goal_text)))):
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
    credit_cap = min(max_credits, preference.target_credits or max_credits)
    course_cap = min(max_courses, preference.target_course_count or max_courses)
    credits_by_code = {course.code: course.credits for course in catalog.courses}
    requested_credits = sum(credits_by_code[code] for code in requested_courses)
    over = []
    if len(requested_courses) > course_cap:
        over.append(f"{len(requested_courses)} môn, vượt giới hạn {course_cap} môn")
    if requested_credits > credit_cap:
        over.append(f"{requested_credits} tín chỉ, vượt giới hạn {credit_cap} tín chỉ")
    if over:
        diagnostics.warnings.append(
            f"Yêu cầu mâu thuẫn: các học phần {', '.join(requested_courses)} gồm {' và '.join(over)}; "
            "không thể giữ tất cả trong giới hạn đã nêu.")
    return ResolvedStudyIntent(
        preference,
        credit_cap,
        course_cap,
        diagnostics,
        state,
        requested_course_codes=requested_courses,
        excluded_course_codes=excluded_courses,
    )
