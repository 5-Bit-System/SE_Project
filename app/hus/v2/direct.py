"""Questions about named or just-listed courses that code settles before any AI call: which has more credits, which
comes first, what a failed course blocks, what two courses share. Anything less clear returns None and goes on."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.hus.course_aliases import DEFAULT_MAJOR_ALIASES
from app.hus.diagnostics import MAJOR_LABELS
from app.hus.f2_lookup import title_norm
from app.hus.v2.contracts import FlagPart, QuestionFlag
from app.hus.v2.mentions import named_courses, plain
from app.hus.v2.program_table import ProgramTable
from app.hus.v2.table_answer import (
    BLANK_NOTE,
    TableAnswer,
    course_lines,
    course_names,
    eligibility_answer,
    filter_courses,
    open_courses,
    order_sentence,
    path_answer,
    verdict_sentence,
)
from app.hus.v2.turns import last_pair, points_at_list

MAX_WORDS = 26
_WHICH = r"(?:mon|cai)(?: \w+){0,2}? nao"
_MORE_CREDITS = re.compile(r"\b(nhieu|it) (?:so )?tin (?:hon|nhat)\b|\b(nhieu|it) hon\b(?=.*\btin\b)")
_OPENS_MORE = re.compile(r"\bmo (?:ra |them )?(?:duoc )?nhieu\b")
_HARDER = re.compile(r"\b(?:kho|de|kho nhan|nang) (?:hon|nhat)\b")
_FIRST = re.compile(r"\bnao (?:nen |phai |can )?(?:hoc )?truoc\b|\bnen hoc (?:mon |cai )?nao\b|\bhoc (?:mon |cai )?nao truoc\b")
_BOTH = re.compile(r"\bchung\b|\bca (?:hai|2)\b")
_OPENS = re.compile(rf"\bmo (?:ra|them|duoc)\b|\b{_WHICH} (?:\w+ )?can\b|\bcan ca\b|\btien quyet (?:chung )?(?:cua|cho)\b")
_BEFORE = re.compile(r"\b(?:tien quyet|hoc truoc|dieu kien)\b")
_FAILED = re.compile(r"\b(?:rot|truot|no mon|chua (?:hoc|qua)|tach)\b")
_DONE = re.compile(r"\b(?:xong|da hoc|hoc roi|qua|moi hoc|da qua)\b")
_CAN_STILL = re.compile(r"\b(?:con|van)(?: \w+)? (?:dang ki|hoc|lay)\b(?!.*\bkhong duoc\b)")
_ASKS_BLOCKED = re.compile(r"\b(?:thi sao|mat|anh huong|chan|khong (?:duoc )?(?:hoc|dang ki)|sao)\b|\b(?:mon|cai) (?:nao|gi)\b")
_THESE = re.compile(r"\b(?:mon|cai|so|dam)(?: \w+)? (?:do|nay|kia|tren)\b|\btrong (?:do|so do)\b|\bhet\b")
_TEACHING_LANGUAGE = re.compile(
    r"\b(?:co phai|hoc|day|giang|giang day)(?: \w+)? (?:bang )?tieng anh\b|\bbang tieng anh\b")
_HOW_MANY_NAMED = re.compile(r"\bco (?:moi |dung |tong )?(?:\d|mot|hai|ba|may|bao nhieu) mon\b")
_LIST_WORDS = re.compile(r"\b(?:bat buoc|tu chon|can|truoc|khoi|nhom|tin|ve|mo)\b")
_FILLERS = r"(?:the|vay|con|roi|neu|a|ua|mon|cai|thi|la|e|em|minh)"
_TAIL = r"(?:thi sao|thi|sao|a|nhe|nha|nhi|nua|vay|co|ma)"
_QUESTION_WORDS = re.compile(r"\b(?:gi|nao|may|bao nhieu|khong|hoc|tin|khac|kho|mo|can|truoc|rot|xong|them)\b")
_NEEDED_BEFORE = re.compile(r"\bcan (?:phai )?(?:hoc )?(?:truoc )?(?:khong)\b|\bcan (?:phai )?hoc .+ (?:truoc )?khong\b")


@dataclass
class DirectAnswer:
    """`codes`: the courses shown. `focus`: what "môn đó" and "mấy môn đó" mean next, when not simply `codes`."""

    text: str
    codes: list[str]
    named: list[str] = field(default_factory=list)
    focus: list[str] | None = None
    fields: dict[str, Any] = field(default_factory=dict)
    compare_content: bool = False


def answer_directly(
    question: str, turns: list[dict[str, Any]], table: ProgramTable, refers_to: list[str],
) -> DirectAnswer | None:
    text = plain(question)
    if len(text.split()) > MAX_WORDS:
        return None
    named = [c for c in named_courses(question, list(table.courses.values())) if c in table.courses]
    last = turns[-1] if turns else {}
    refs = [c for c in refers_to if c in table.courses]
    pair = [c for c in last_pair(turns) if c in table.courses]
    if len(pair) != 2:
        pair = []
    if found := _simple_filter(text, table, refs):
        return found
    if re.search(r"\b(?:tru|ngoai|khong (?:tinh|ke))\b", text):
        return None
    for step in (_language, _own_count, _chain, _whole_path, _compare, _shared, _replacements, _after_failing, _after_passing,
                 _need_before, _another_course):
        if found := step(text, table, named, refs, pair, last):
            found.named = found.named or named[:8]
            return found
    return None


_COUNT = {"mot": 1, "hai": 2, "ba": 3, "bon": 4, "nam": 5}
_SMALL = r"(\d|mot|hai|ba|bon|nam)"
_NOTHING_BEFORE = re.compile(
    r"\b(?:khong|chua) (?:can|co|phai|ghi|yeu cau|doi hoi)(?: co| hoc| phai)* (?:mon )?(?:tien quyet|hoc truoc|dieu kien)(?: gi| nao)?(?: het| ca)?\b"
    r"|\bkhong can (?:hoc )?(?:truoc )?(?:mon )?gi(?: truoc)?(?: het| ca)?\b")
_LEAVE_OUT = re.compile(r"\b(?:tru|bo|loai|khong tinh|khong ke|ngoai)(?: may| cac| nhung)?(?: mon)? (<[^<>]+>)(?: ra| di)?")
_NOT_NEEDING = re.compile(
    r"\bkhong (?:can|dinh|lien quan|dung|yeu cau|phai)(?: toi| den| gi| gi toi| phai| hoc| qua)*(?: mon)? (<[^<>]+>)(?: truoc)?")
_NEEDING = re.compile(r"\b(?:can|yeu cau|doi hoi|phai)(?: phai| hoc| qua| co| biet)*(?: mon)? (<[^<>]+>)(?: truoc)?")
# Words that carry no condition. A question with any other word left over goes to the model.
_NEUTRAL = frozenset(
    "the vay thi la mon cai nao nhung cac may trong o do day so nay kia vua minh cho em e a anh chi ra di thoi xem liet ke co "
    "nganh cua hoc nua voi va ma con lai tat ca moi ad ban bot oi nhe nha hoi khoi nhom chuong trinh danh sach list bao nhieu hien roi "
    "xin muon biet duoc gi het nhi luon han vao ay nhu toan bo".split())


def _simple_filter(text: str, table: ProgramTable, refs: list[str]) -> DirectAnswer | None:
    """A list question whose every word is understood: "trong đó môn nào bắt buộc", "môn nào cần csdl trước"."""
    courses = list(table.courses.values())
    asked: dict[str, Any] = {}
    own = "|".join(sorted(map(re.escape, DEFAULT_MAJOR_ALIASES.get(table.major, ())), key=len, reverse=True))
    text = re.sub(rf"\bnganh (?:{own})\b", "nganh", text) if own else text
    rest = _mark_names(text, courses)
    marks: dict[str, list[str]] = {}
    for mark in re.findall(r"<[^<>]+>", rest):
        marks[mark] = [c for c in named_courses(mark.strip("<>"), courses) if c in table.courses]

    def take(pattern: re.Pattern[str], use: Any) -> None:
        nonlocal rest
        while match := pattern.search(rest):
            use(match)
            rest = f"{rest[:match.start()]} {rest[match.end():]}"

    def add(name: str) -> Any:
        return lambda m: asked.setdefault(name, []).extend(marks[m[1]])

    take(_LEAVE_OUT, add("exclude"))
    take(_NOT_NEEDING, add("not_needs"))
    take(_NOTHING_BEFORE, lambda m: asked.update(prerequisites="none"))
    take(_NEEDING, add("needs"))
    if len(asked.get("needs", [])) > 1 or "<" in rest:
        return None
    take(re.compile(rf"\b(?:cho|xin|lay|chi)(?: minh| em| xin| lay)* {_SMALL} (?:mon|cai)\b|^{_SMALL} (?:mon|cai) thoi\b"),
         lambda m: asked.update(limit=_COUNT.get(m[1] or m[2]) or int(m[1] or m[2])))
    take(re.compile(r"\b(nhieu|it) tin nhat\b"), lambda m: asked.update(credits_rank="most" if m[1] == "nhieu" else "least"))
    take(re.compile(r"\b(?:tong|cong)(?: \w+)?? (?:(?:bao nhieu|may|so) )?tin\b|\b(?:tong|cong)(?: lai| het| cong)*\b|\bbao nhieu tin\b|\bmay tin\b"),
         lambda m: asked.update(show_total=True))
    take(re.compile(rf"\b{_SMALL} tin\b"), lambda m: asked.update(credits=_COUNT.get(m[1]) or int(m[1])))
    take(re.compile(r"\bkhong bat buoc\b|\btu chon\b"), lambda m: asked.update(course_type="elective"))
    take(re.compile(r"\bbat buoc\b"), lambda m: asked.update(
        course_type="all" if asked.get("course_type") == "elective" else "required"))
    blocks: list[str] = []
    take(re.compile(r"\b(?:khoi |nhom )(iv|v|i{1,3})((?: \d){0,2})\b|\b(iv|v)((?: \d){1,2})\b"), lambda m: blocks.append(
        ".".join([(m[1] or m[3]).upper(), *(m[2] or m[4] or "").split()])))
    wants_before = bool(refs) and re.search(r"\bcan (?:phai )?(?:hoc )?(?:truoc )?(?:nhung )?(?:mon )?(?:gi|nao)(?: truoc)?\b", rest)
    if wants_before:
        rest = f"{rest[:wants_before.start()]} {rest[wants_before.end():]}"
    if any(word not in _NEUTRAL and not (refs and re.fullmatch(r"\d|hai|ba|bon|nam", word)) for word in rest.split()):
        return None
    if blocks and not set(blocks) <= {*table.rules, *(k.rsplit(".", 1)[0] for k in table.rules)}:
        return None
    if len(refs) < 2 and (points_at_list(text) or asked.get("show_total") or not (
            set(asked) & {"credits", "needs", "not_needs", "prerequisites", "credits_rank", "exclude"})):
        return None  # whole blocks and the programme total have their own answers
    if len(refs) < 2 and (set(asked) == {"exclude"} or not re.search(r"\b(?:mon|cai)\b", text)):
        return None
    if not asked and not blocks and not wants_before:
        return None
    answer = TableAnswer(kind="filter", blocks=blocks, from_previous=len(refs) > 1, **asked)
    shown, codes = filter_courses(answer, table, refs, show_before=bool(wants_before))
    return DirectAnswer(shown, codes, named=asked.get("needs") or asked.get("not_needs") or [], fields=answer.model_dump(
        exclude_defaults=True, include={"kind", "blocks", "course_type", "needs", "not_needs"}))


def _mark_names(text: str, courses: list[Any]) -> str:
    """Put <...> around every run of words that names courses, joined ones ("X với Y") together."""
    words = text.split()
    spans: list[tuple[int, int]] = []
    start = 0
    while start < len(words):
        end = next((e for e in range(min(len(words), start + 9), start, -1)
                    if _is_name(" ".join(words[start:e]), courses)), None)
        if end:
            spans.append((start, end))
        start = end or start + 1
    joined: list[tuple[int, int]] = []
    for span in spans:
        if joined and words[joined[-1][1]:span[0]] in (["voi"], ["va"], ["voi", "khong", "can"], ["mon"], ["voi", "mon"]):
            joined[-1] = (joined[-1][0], span[1])
        else:
            joined.append(span)
    for a, b in reversed(joined):
        words[a:b] = [f"<{' '.join(words[a:b])}>"]
    return " ".join(words)


# Short names whose last word would otherwise be read as a plain "ngành".
_ENDS_IN_OBJECT_WORD = re.compile(r"(?:(?:tieng anh|anh van|ta) chuyen nganh)")


def _is_name(phrase: str, courses: list[Any]) -> bool:
    """The phrase is a course name or a short name with nothing around it."""
    titles = {plain(c.course["course_name"]) for c in courses}
    if phrase in titles:
        return True
    if _ENDS_IN_OBJECT_WORD.fullmatch(phrase):
        return bool(named_courses(phrase, courses))
    first, *_, last = [*phrase.split(), ""][:-1] * 2
    if first in _NEUTRAL - {"toan"} or last in _NEUTRAL or first in _COUNT or first.isdigit():
        return False
    found = named_courses(phrase, courses)
    if not found:
        return False
    # Dropping an end word must lose the name, otherwise that word is not part of it.
    inner = phrase.split()
    if len(inner) == 1:
        return True
    return named_courses(" ".join(inner[1:]), courses) != found and named_courses(" ".join(inner[:-1]), courses) != found


_NEED_WHAT = re.compile(
    r"\b(?:can|phai|yeu cau|doi hoi)(?: phai| hoc| qua| biet)*(?: truoc)? (?:nhung |may )?(?:mon )?(?:gi|nao)(?: truoc)?\b"
    r"|\b(?:mon )?(?:tien quyet|hoc truoc|dieu kien)(?: cua)?(?: la)?(?: (?:mon )?(?:gi|nao))?\b"
    r"|\bhoc (?:mon )?(?:gi|nao) truoc\b")
_HOW_MANY_CREDITS = re.compile(r"\b(?:may|bao nhieu) tin\b")
_OPENS_WHAT = re.compile(r"\bla (?:mon )?(?:tien quyet|hoc truoc)(?: cua| cho)? (?:nhung |may |cac )?(?:mon )?(?:gi|nao)\b|\bmo (?:ra |them |duoc )*(?:nhung |may |cac |bao nhieu )?(?:mon )?(?:gi|nao|mon)(?: tiep| nua)?\b")
_WHERE_IN_TABLE = re.compile(
    r"\bbat buoc hay (?:la )?(?:tu chon|khong)\b|\bco (?:phai )?(?:mon )?(?:bat buoc|tu chon) khong\b"
    r"|\b(?:thuoc|nam (?:o|trong)|o) (?:khoi|nhom)(?: kien thuc)? (?:nao|may|gi)\b")
_TEACHES_WHAT = re.compile(r"\b(?:hoc|day)(?: ve)? (?:nhung |cai )?gi\b|\bnoi dung(?: mon hoc| chinh)?(?: la)?(?: gom)?(?: nhung)? gi\b")
_IT = re.compile(r"\b(?:no|mon (?:do|nay|ay)|cai (?:do|nay)|hoc phan nay)\b")


# The parts a one-course question is made of, besides the course name and what _NEED_WHAT and friends match.
# Polite and object words change nothing. không, chưa, khác, ngoài, trừ, miễn, thay, nếu, rớt must never be here.
_POLITE = frozenset(
    "cho toi minh em e tui ban ad bot xin hoi biet giup ho voi di nhe nha a oi ah uh da vang the vay thi la mon cai "
    "nay do ay co con roi anh chi nhi ha ma cua".split())
_HOW = r"(?:nhu the nao|nhu nao|the nao|ra lam sao|ra sao|lam sao|kieu gi|sao)"
_GOOD = r"(?:tot|hieu qua|gioi)(?: (?:nhat|hon))?"
_CODE_WHAT = re.compile(
    r"\bma (?:so )?(?:mon|hp)(?: cua)?(?: (?:la )?(?:gi|bao nhieu|so may))?\b"
    r"|\bma (?:cua )?(?:la )?(?:gi|bao nhieu|so may)\b|\bma cua\b|(?<=\bxin )ma\b")
_TIPS = re.compile(
    rf"\b(?:cach|meo|bi quyet|phuong phap|kinh nghiem)(?: de)? (?:hoc|on)(?: tap| thi)?(?:(?: sao)?(?: cho)? {_GOOD})?\b"
    rf"|\b(?:lam {_HOW} (?:de )?)?hoc(?: tap)?(?: {_HOW})?(?: de)?(?: cho)? {_GOOD}(?: {_HOW})?(?!\w)"
    rf"|\bon(?: tap| thi)? {_HOW}(?:(?: cho)? {_GOOD})?(?!\w)")
# "học như nào" with nothing more: content and tips both fit, and the course brief shows both.
_HOW_GENERAL = re.compile(rf"\bhoc(?: thi)? {_HOW}\b")
_ABOUT = re.compile(
    r"\b(?:gioi thieu|noi|chia se|tim hieu|biet|hoi)(?: (?:so|chut|them|cho|minh|toi|em))* ve(?: (?:cai )?gi)?\b"
    r"|\bgioi thieu(?: (?:so|chut|them))*\b"
    r"|\bla (?:mon |cai )?(?:hoc )?(?:ve )?(?:cai )?gi\b")
# "ngành khoa học dữ liệu" is the programme, although a course has the same words.
_PROGRAMMES = frozenset(
    plain(name) for name in [*MAJOR_LABELS.values(), *(n for names in DEFAULT_MAJOR_ALIASES.values() for n in names)])
_ASK_CONTENT, _ASK_TIPS = "Môn {name} học những gì?", "Học môn {name} thế nào cho tốt?"


def plain_course_question(
    question: str, courses: list[Any], last_course: str | None, *, pointed: bool = False,
) -> QuestionFlag | None:
    """The flag of a question about one course whose every word is understood: "csdl mấy tín, cần học gì trước".

    `pointed`: `last_course` is the very course that "môn đầu tiên đó" or "môn kia" stands for.
    """
    text = re.sub(r"\b(gioi thieu|noi)(?: so)? qua\b", r"\1", plain(question))  # "nói qua về" is not "qua môn"
    if len(text.split()) > MAX_WORDS:
        return None
    rest = _mark_names(re.sub(r"\bmon hoc\b(?! may\b)", "mon", text), courses)  # not "môn Học máy"
    marks = re.findall(r"<[^<>]+>", rest)
    if len(marks) > 1 or _FAILED.search(text) or _DONE.search(text.replace("hieu qua", "")):
        return None  # "qua" in "hiệu quả" is not "đã qua môn"
    if any(f"nganh <{name}>" in rest for name in _PROGRAMMES):
        return None
    named = named_courses(marks[0].strip("<>"), courses) if marks else []
    if not named and not pointed and (points_at_list(question) or re.search(r"\b(?:nganh|chuong trinh|kia|con lai|trong do|mon nao)\b", _OPENS_WHAT.sub(
            " ", _NEED_WHAT.sub(" ", text)))):
        return None
    if len(named) > 1 or (not named and not last_course) or (named and re.search(r"\bno\b", rest)):
        return None
    kinds: set[str] = set()
    for kind, pattern in (("dependents", _OPENS_WHAT), ("prerequisites", _NEED_WHAT), ("credits", _HOW_MANY_CREDITS),
                          ("course_info", _WHERE_IN_TABLE), ("course_content", _TEACHES_WHAT)):
        rest, found = pattern.subn(" ", rest)
        if found > 1:
            return None  # "ngành bao nhiêu tín, học máy mấy tín" asks about two things
        if found:
            kinds.add(kind)
    code_only = re.fullmatch(r"<[a-z]{3}\d{4}[a-z]?>", rest.strip())
    if pointed and not named:
        rest = re.sub(r"\b(?:dau tien|dau|cuoi cung|cuoi|thu (?:\d|hai|ba|tu|nam)|so \d)\b", " ", rest)
    referred = bool(named) or pointed or bool(_IT.search(rest))
    # Students also call a course "ngành", and may add whose programme it is in.
    rest = re.sub(r"\bnganh (?=<)|\b(?:cua|trong|o) nganh(?: (?:nay|minh|em|toi))?\b", " ", rest)
    rest = " ".join(_IT.sub(" ", re.sub(r"<[^<>]+>", " ", rest)).split())
    new_words = False
    for kind, pattern in (("course_code", _CODE_WHAT), ("how_to_study", _TIPS), ("course_content", _HOW_GENERAL)):
        rest, found = pattern.subn(" ", rest)
        if found:
            kinds.add(kind)
            new_words = True
    if not kinds and referred:  # "là gì" about nothing named or pointed at may be about an unknown word
        rest, found = _ABOUT.subn(" ", rest)
        if found:
            kinds.add("course_content")
            new_words = True
    if not named and not kinds:
        return None
    if not kinds and not code_only:
        return None
    if new_words:
        rest = re.sub(r"\bduoc khong$", " ", rest.strip())
    if kinds == {"course_content"}:
        rest = re.sub(r"\bva\b", " ", rest)  # "học gì và học như nào": one brief answers both
    allowed = _POLITE if new_words else _POLITE | _NEUTRAL | {"khong", "ca", "voi", "can"}
    if any(word not in allowed for word in rest.split()):
        return None
    if len(kinds) > 1 and kinds & {"dependents", "how_to_study"}:
        return None
    codes = named or [last_course]
    name = next((c.course["course_name"] for c in courses if c.course_code == codes[0]), "")
    if not name:
        return None
    if kinds == {"how_to_study"}:
        return QuestionFlag(dataset="f3", intent="how_to_study", course_codes=codes, overview=True,
                            standalone_question=_ASK_TIPS.format(name=name))
    table_kinds = kinds - {"course_content"}
    intent = next(iter(table_kinds)) if len(table_kinds) == 1 else "course_info"
    content = FlagPart(dataset="f3", intent="course_content", course_codes=codes, overview=True,
                       standalone_question=_ASK_CONTENT.format(name=name))
    if kinds == {"course_content"}:
        return QuestionFlag(**content.model_dump())
    return QuestionFlag(dataset="f2", intent=intent, course_codes=codes, standalone_question=f"{question} (môn {name})",
                        second=content if "course_content" in kinds else None)


# The parts of a question about the whole curriculum.
_CURRICULUM = re.compile(r"\b(?:khung )?(?:chuong trinh(?: dao tao| hoc)?|ctdt)\b|\bkhung dao tao\b")
_PROGRAMME = re.compile(r"\bnganh(?: (?:nay|minh|em|toi|hoc))?\b")
# "khối ngành" alone is one block of the table, so a block word needs "từng", "các", "những"...
_BLOCKS = re.compile(
    r"\b(?:tung|cac|moi|nhung|may|bao nhieu) (?:khoi|nhom)(?: kien thuc| nganh| mon)?(?: (?:nao|gi))?\b"
    r"|\b(?:khoi|nhom) kien thuc(?: (?:nao|gi))?\b")
_FULL = re.compile(
    r"\b(?:noi |ke |trinh bay |xem )?(?:chi tiet|cu the|day du|ro rang|ro|ky)(?: (?:hon|nhat|them))?\b|\btung (?:khoi|nhom)\b")
_TOTAL_CREDITS = re.compile(r"\b(?:tong(?: cong| so)? )?(?:(?:co|can|la) )?(?:bao nhieu|may) tin\b|\btong(?: so)? tin\b")
_PROGRAMME_FILLER = _POLITE - {"mon"} | frozenset(
    "xem gom gi nao nhung cac nhu ra sao duoc ve can phai tat ca toan bo het luon hon nua them".split())
_COMPARE_FILLER = _POLITE | frozenset(
    "noi dung ve gi nao the nhu cho diem giua va voi o hoc khong biet duoc ra sao chi nhau so".split())
_SECTION_FILLER = _POLITE - {"mon"} | frozenset("khong duoc co the se thuong di nhung cac ve them".split())


# The parts of a general question about one section of the programme's description.
_OUR_PROGRAMME = re.compile(r"\b(?:hoc )?nganh(?: hoc(?= nay))?(?: (?:nay|minh|em|toi))?\b")
_AFTERWARDS = re.compile(r"\b(?:(?:sau khi |khi )?(?:hoc xong|tot nghiep(?: xong)?|ra truong|ra)|sau nay)\b")
_HOW_IS_IT = re.compile(r"\b(?:nhu the nao|nhu nao|the nao|ra sao)\b")
_DEGREES = r"(?:thac si|tien si|cao hoc|sau dai hoc|ths)"
_SECTIONS = {
    "careers": re.compile(
        r"\b(?:lam (?:duoc )?(?:(?:nhung |cac )?(?:cong )?(?:viec|nghe) )?(?:gi|nao)|xin(?: duoc)? viec gi"
        r"|(?:(?:co hoi|vi tri|dau ra) )?(?:viec lam|nghe nghiep)(?: (?:gi|nao))?)\b"),
    "further_study": re.compile(
        rf"\bhoc (?:tiep(?: (?:len )?{_DEGREES})?|len(?: cao)?(?: hon)?(?: {_DEGREES})?|{_DEGREES})\b"),
    "program_objectives": re.compile(r"\bmuc tieu(?: dao tao)?(?: (?:la )?(?:gi|nao))?\b"),
    "introduction": re.compile(
        r"\b(?:(?:gioi thieu|noi|tim hieu)(?: (?:so|qua|chut|them))*(?: ve)?|(?:la|hoc ve|day ve)(?: cai)? gi"
        r"|la (?:nhu )?the nao)\b"),
}
_SECTION_QUESTIONS = {
    "introduction": "Giới thiệu chung về ngành đang chọn.",
    "careers": "Sinh viên tốt nghiệp ngành này có thể làm những công việc gì?",
    "further_study": "Tốt nghiệp ngành này có thể học tiếp lên bậc nào?",
    "program_objectives": "Mục tiêu đào tạo của ngành là gì?",
}


def _section_question(text: str) -> QuestionFlag | None:
    """"ra trường làm gì", "học lên thạc sĩ được không": the whole section, nothing narrower."""
    rest, programme = _OUR_PROGRAMME.subn(" ", text)
    rest, afterwards = _AFTERWARDS.subn(" ", rest)
    found: list[tuple[str, str]] = []
    for intent, pattern in _SECTIONS.items():
        # "mục tiêu của ngành là gì" ends like an introduction question; that one is tried last.
        if (intent != "introduction" or not found) and (match := pattern.search(rest)):
            found.append((intent, match[0]))
            rest = f"{rest[:match.start()]} {rest[match.end():]}"
    if len(found) != 1:
        return None
    intent, words = found[0]
    # Without these, "làm gì", "học tiếp" or "giới thiệu" may be about anything.
    anchored = {
        "introduction": programme,
        "careers": programme or afterwards or words.startswith(("co hoi", "vi tri", "dau ra")),
        "further_study": programme or afterwards or words != "hoc tiep",
        "program_objectives": programme or "dao tao" in words,
    }[intent]
    rest = re.sub(r"\bla (?:nhung )?(?:gi|nao)\b", " ", _HOW_IS_IT.sub(" ", rest))
    if not anchored or any(word not in _SECTION_FILLER for word in rest.split()):
        return None
    return QuestionFlag(dataset="f1", intent=intent, overview=True, standalone_question=_SECTION_QUESTIONS[intent])


def plain_program_question(question: str, last_flag: dict[str, Any] | None) -> QuestionFlag | None:
    """The flag of a question about the programme whose every word is understood: "khung chương trình là gì"."""
    text = plain(question)
    if len(text.split()) <= MAX_WORDS and (flag := _section_question(text)):
        return flag
    # "khối V" reads as "khối vậy" once chat spellings are written out, so look before that.
    if len(text.split()) > MAX_WORDS or re.search(r"\b(?:khoi|nhom) (?:[ivx]+|\d)\b", title_norm(question)):
        return None
    last = last_flag or {}
    follows = last.get("intent") == "program_structure" and not last.get("other_major")
    rest, curriculum = _CURRICULUM.subn(" ", re.sub(r"\bduoc khong$", " ", text))
    full = bool(_FULL.search(rest))
    rest, blocks = _BLOCKS.subn(" ", rest)
    rest = _FULL.sub(" ", rest)
    rest, programme = _PROGRAMME.subn(" ", rest)
    rest, credits = _TOTAL_CREDITS.subn(" ", rest)
    rest = re.sub(r"\btra loi\b", " ", rest)
    if any(word not in _PROGRAMME_FILLER for word in rest.split()):
        return None
    if credits:
        if blocks or full or not (curriculum or programme):
            return None
        return QuestionFlag(dataset="f2", intent="program_credits",
                            standalone_question="Chương trình đào tạo của ngành có tổng bao nhiêu tín chỉ?")
    if not (curriculum or (blocks and programme) or (full and follows)):
        return None
    return QuestionFlag(
        dataset="f2", intent="program_structure", detail="full" if full else "brief",
        group_key=last.get("group_key") if follows and not curriculum else None,
        standalone_question="Khung chương trình đào tạo của ngành chi tiết từng khối" if full
        else "Khung chương trình đào tạo của ngành gồm những khối nào?")


_COMPARES = re.compile(r"\bso sanh\b|\bkhac(?: nhau| biet)?\b|\bgiong(?: nhau)?\b")
_BOTH_OF_THEM = re.compile(r"\b(?:ca )?(?:hai|2) (?:mon|cai|hoc phan|dua)\b|\b(?:khac|giong) nhau\b|\bkhac gi\b")
# "còn 2 môn khác" asks for other courses, not for a difference.
_OTHER_COURSES = re.compile(r"\b(?:mon|cai|hoc phan) khac\b(?! (?:nhau|gi|cho|o|the|ve|biet)\b)")


def plain_compare_question(
    question: str, courses: list[Any], refs: list[str], pair: list[str],
) -> QuestionFlag | None:
    """The flag of "so sánh nội dung hai môn đó" whose every word is understood, so no AI call has to read it.

    `refs`: the courses "2 môn đó" points to. `pair`: the two courses the conversation is about.
    """
    text = plain(question)
    if len(text.split()) > MAX_WORDS or not _COMPARES.search(text):
        return None
    rest = re.sub(r"\bmon hoc\b(?! may\b)", "mon", text)
    # Marking the names is slow, and there is nothing to mark when the sentence has no course in it.
    if named_courses(question, courses):
        rest = _mark_names(rest, courses)
    named = list(dict.fromkeys(
        code for mark in re.findall(r"<[^<>]+>", rest) for code in named_courses(mark.strip("<>"), courses)))
    rest, pointed = _BOTH_OF_THEM.subn(" ", re.sub(r"<[^<>]+>", " ", rest))
    rest = _COMPARES.sub(" ", rest)
    if any(word not in _COMPARE_FILLER for word in rest.split()):
        return None
    # "so sánh" alone is unfinished: something must say which two.
    codes = named or (refs or pair if pointed and not _OTHER_COURSES.search(text) else [])
    names = {c.course_code: c.course["course_name"] for c in courses}
    if len(codes) != 2 or not set(codes) <= set(names):
        return None
    first, second = (names[code] for code in codes)
    return QuestionFlag(
        dataset="f3", intent="course_content", course_codes=list(codes), overview=False,
        standalone_question=f"So sánh nội dung môn {first} và môn {second}: hai môn khác và giống nhau ở đâu?")


def _group(text: str, named: list[str], refs: list[str], pair: list[str]) -> list[str]:
    if len(named) > 1:
        return named
    if named:
        return []
    return refs if len(refs) > 1 else pair if re.search(rf"\b{_WHICH}\b|\b(?:hai|2) (?:mon|cai)\b|\bnao\b", text) else []


def _focus(last: dict[str, Any]) -> str | None:
    codes = last.get("codes") or []
    return codes[0] if len(codes) == 1 else None


def _language(text, table, named, refs, pair, last) -> DirectAnswer | None:
    if not _TEACHING_LANGUAGE.search(text):
        return None
    codes = [c for c in named if not c.startswith("FLF") and "tieng anh" not in title_norm(table.name(c))]
    code = codes[0] if codes else _focus(last) if len(named) < 2 else None
    if code not in table.courses:
        return None
    return DirectAnswer(
        f"Dữ liệu không ghi môn {table.name(code)} dạy bằng tiếng Việt hay tiếng Anh. Bạn xem thông báo lớp học phần "
        f"của Khoa. [1]\n\n{course_lines(table, [code], before=False)}", [code], named=[code])


def _own_count(text, table, named, refs, pair, last) -> DirectAnswer | None:
    """'ngành mình có mấy môn giải tích', 'chỉ có 1 môn đstt thôi đúng không'."""
    if not named or refs or not _HOW_MANY_NAMED.search(text) or _LIST_WORDS.search(text):
        return None
    bases = {re.sub(r" \d$", "", title_norm(table.name(c))) for c in named}
    if len(bases) != 1:
        return None
    base = bases.pop()
    codes = [c for c in table.courses if re.fullmatch(rf"{re.escape(base)}(?: \d)?", title_norm(table.name(c)))]
    name = re.sub(r"\s+\d$", "", table.name(codes[0]))
    head = f"Ngành này có {len(codes)} môn {name}" if len(codes) > 1 else f"Ngành này chỉ có 1 môn {name}"
    return DirectAnswer(f"**{head}:** [1]\n\n{course_lines(table, codes, before=False)}", codes)


def _chain(text, table, named, refs, pair, last) -> DirectAnswer | None:
    """'cái nào trong chuỗi đó học đầu tiên', 'tổng mấy tín cả chuỗi' after a whole path was shown."""
    fields, listed = last.get("fields") or {}, [c for c in last.get("listed") or [] if c in table.courses]
    if named or "chuoi" not in text or fields.get("kind") != "path" or len(listed) < 2:
        return None
    *before, target = listed
    credits = {c: table.courses[c].course.get("credits") or 0 for c in listed}
    if re.search(r"\b(?:dau tien|dau|truoc nhat|truoc tien)\b", text):
        answer = f"Môn đầu tiên trong chuỗi là {table.name(before[0])}. [1]\n\n{course_lines(table, before[:1], before=True)}"
    elif re.search(r"\b(?:tong|tin|may mon|bao nhieu)\b", text):
        total = sum(credits[c] for c in before)
        answer = (f"**Chuỗi trước {table.name(target)} có {len(before)} môn, tổng {total} tín chỉ; "
                  f"tính cả {table.name(target)} là {total + credits[target]} tín chỉ.** [1]\n\n"
                  f"{course_lines(table, listed, before=False)}")
    else:
        return None
    return DirectAnswer(answer, listed, named=[target], focus=[target], fields=fields)


# "chuỗi" is also a topic: "có học chuỗi Fourier không", "chuỗi thời gian".
_WHOLE_PATH = re.compile(
    r"\b(?:ca|nguyen|het|toan bo) (?:cai )?chuoi\b(?! (?:so|ham|luy|thoi|ky|ki)\b)"
    r"|\bchuoi (?:(?:cac|nhung) )?(?:mon|hoc phan|hoc truoc|tien quyet|phai hoc|can hoc|tu dau)\b|\btu (?:mon )?dau\b|\bphai (?:hoc )?qua (?:nhung |cac |may )?mon\b|\bqua nhung mon nao\b")


def _whole_path(text, table, named, refs, pair, last) -> DirectAnswer | None:
    """'muốn học X phải qua những môn nào, kể cả chuỗi'; 'cả chuỗi từ đầu luôn' about the course just discussed."""
    if len(named) > 1 or len(refs) > 1 or not _WHOLE_PATH.search(text) or _DONE.search(re.sub(r"\bqua (?:nhung|cac|may|mon)\b", "", text)) or (
            _FAILED.search(text)) or re.search(r"\btin\b", text):
        return None
    target = named[0] if named else _focus(last)
    if target not in table.courses:
        return None
    text, codes = path_answer(TableAnswer(kind="path", targets=[target]), table)
    return DirectAnswer(text, codes, named=[target], focus=[target], fields={"kind": "path", "targets": [target]})


def _credits_text(table: ProgramTable, codes: list[str], *, least: bool) -> tuple[str, list[str]]:
    credits = {c: table.courses[c].course.get("credits") or 0 for c in codes}
    best = (min if least else max)(credits.values())
    winners = [c for c in codes if credits[c] == best]
    if len(winners) == len(codes):
        head = f"Bằng nhau: {course_names(table, codes, ' và ')} đều {best} tín chỉ."
    else:
        rest = "; ".join(f"{table.name(c)} {credits[c]} tín chỉ" for c in codes if c not in winners)
        head = f"{course_names(table, winners, ' và ')} {'ít' if least else 'nhiều'} tín chỉ hơn: {best} tín chỉ, còn {rest}."
    return head, winners


def _compare(text, table, named, refs, pair, last) -> DirectAnswer | None:
    group = _group(text, named, refs, pair)
    if len(group) < 2 or len(group) > 8:
        return None
    lines = course_lines(table, group, before=True)
    if _HARDER.search(text):
        return DirectAnswer(
            "Dữ liệu không có đánh giá môn nào khó hơn. Bạn có thể tự ước lượng qua số tín chỉ và các môn phải học trước: "
            f"[1]\n\n{lines}", group, named=group)
    if _OPENS_MORE.search(text):
        opened = {c: len(table.needed_directly(c)) for c in group}
        best = max(opened.values())
        winners = [c for c in group if opened[c] == best]
        counts = "\n".join(f"- **{c}** — {table.name(c)}: {opened[c]} môn cần học môn này trước" for c in group)
        head = (f"{table.name(winners[0])} mở ra nhiều môn hơn." if len(winners) == 1
                else f"{course_names(table, winners, ' và ')} mở ra số môn bằng nhau.")
        return DirectAnswer(f"**{head}** [1]\n\n{counts}", group, named=winners if len(winners) == 1 else group, focus=winners)
    if (more := _MORE_CREDITS.search(text)) and not (named and refs) and (len(group) == 2 or named):
        head, _ = _credits_text(table, group, least="it" in more.groups())
        return DirectAnswer(f"**{head}** [1]\n\n{course_lines(table, group, before=False)}", group, named=group)
    if _FIRST.search(text) and len(group) == 2:
        order = order_sentence(table, group)
        if re.search(r"\b(?:cung (?:luc|ki|mot ki)|dang ki ca|hoc ca)\b", text) and "phải học trước" in order:
            order += " Vì vậy bạn không học hai môn trong cùng một kỳ."
        return DirectAnswer(f"{order} [1]\n\n{lines}", group, named=group,
                            fields={"kind": "eligibility", "targets": group},
                            compare_content=bool(re.search(r"\b(?:khac|so sanh)\b", text)))
    return None


def _shared(text, table, named, refs, pair, last) -> DirectAnswer | None:
    group = named if len(named) == 2 else [] if named else refs if len(refs) == 2 else pair
    if len(group) != 2 or not _BOTH.search(text):
        return None
    names = course_names(table, group, " và ")
    if _OPENS.search(text) and not re.search(r"\bchung tien quyet\b", text):
        codes = [c for c in table.courses if set(group) <= table.direct(c)]
        head = f"Có {len(codes)} học phần cần học trước cả {names}:" if codes else ""
    elif _BEFORE.search(text):
        first, second = (table.direct(c) for c in group)
        codes = [c for c in table.courses if c in first & second]
        head = f"{names} cùng cần học trước {len(codes)} môn:" if codes else ""
        if not codes:
            return DirectAnswer(f"{names} không có môn học trước nào chung. [1]\n\n{course_lines(table, group, before=True)}",
                                group, named=group)
    else:
        return None
    if not codes:
        return DirectAnswer(f"Không có học phần nào ghi cần học trước cả {names}. [1]", [], named=group)
    return DirectAnswer(f"**{head}** [1]\n\n{course_lines(table, codes, before=True)}", codes, named=group)


def _replacements(text, table, named, refs, pair, last) -> DirectAnswer | None:
    """'mình chọn 2 môn thay thế, mỗi môn cần học gì trước'."""
    if not re.search(r"\bmon thay the\b|\bthay (?:the )?khoa luan\b", text) or not re.search(
            r"\bcan (?:hoc )?(?:truoc )?(?:gi|mon|nhung)\b|\bhoc truoc\b|\btien quyet\b", text):
        return None
    keys = [k for k in table.rules if "thay the khoa luan" in title_norm(table.title(k)) or
            "thay the khoa luan" in title_norm(table.rules[k]["group_title"])]
    codes = [c.course_code for k in keys for c in table.in_group(k)]
    if not codes:
        return None
    parts = [f"**{table.title(k)} ({k}):**\n{course_lines(table, [c.course_code for c in table.in_group(k)], before=True)}"
             for k in keys]
    blank = [] if all(table.conditions(c) for c in codes) else [BLANK_NOTE]
    return DirectAnswer("\n\n".join(["Các môn thay thế khóa luận và môn cần học trước: [1]", *parts, *blank]), codes)


def _which_of_these(table: ProgramTable, codes: list[str], *, failed: list[str], learned: list[str]) -> str:
    """The verdict for each course of a list the student points at."""
    codes = [c for c in codes if c not in {*failed, *learned}]
    if failed:
        blocked = table.blocked_by(set(failed))
        name = course_names(table, failed, " và ")
        stuck, free = [c for c in codes if c in blocked], [c for c in codes if c not in blocked]
        if not stuck:
            return f"Rớt {name} không chặn môn nào trong số này. [1]\n\n{course_lines(table, codes, before=True)}"
        count = f"cả {len(codes)} môn" if len(stuck) == len(codes) else f"{len(stuck)} trong {len(codes)} môn"
        text = f"**Chưa qua {name} thì bạn chưa học được {count} này:** [1]\n\n{course_lines(table, stuck, before=True)}"
        return text + (f"\n\nKhông bị ảnh hưởng: {course_names(table, free)}." if free else "")
    done, name = table.with_earlier(set(learned)), course_names(table, learned, " và ")
    blank = [c for c in codes if not table.conditions(c)]
    missing = {c: [g for g in table.conditions(c) if not g & done] for c in codes}
    ready = [c for c in codes if c not in blank and not missing[c]]
    rest = [c for c in codes if missing[c]]
    if ready and not rest and not blank:
        text = f"**Được. Học xong {name}, bạn đủ môn học trước cho cả {len(ready)} môn này:** [1]\n\n"
        return text + course_lines(table, ready, before=True)
    blocks = [f"**Học xong {name}, bạn đủ môn học trước cho {len(ready)} trong {len(codes)} môn này{':' if ready else '.'}** [1]"]
    if ready:
        blocks.append(course_lines(table, ready, before=True))
    if rest:
        blocks.append("**Còn thiếu môn học trước:**\n" + "\n".join(
            f"- **{c}** — {table.name(c)} (còn thiếu {table.condition_text(missing[c])})" for c in rest))
    if blank:
        blocks.append(f"Không ghi môn học trước: {course_names(table, blank)}. {BLANK_NOTE}")
    return "\n\n".join(blocks)


def still_open(table: ProgramTable, failed: list[str]) -> tuple[str, list[str]]:
    """The major courses that do not wait for the failed ones."""
    blocked = table.blocked_by(set(failed))
    major = [c.course_code for k in table.rules if k.startswith("V") and "khoa luan" not in title_norm(table.title(k))
             for c in table.members[k]]
    major = list(dict.fromkeys(major))
    free = [c for c in major if c not in blocked]
    name = course_names(table, failed, " và ")
    body = (f"**Chưa qua {name}, bạn vẫn học được {len(free)} trong {len(major)} môn của phần kiến thức ngành, nếu đã học đủ "
            f"các môn ghi trong ngoặc:** [1]\n\n{course_lines(table, free, before=True)}\n\n"
            f"Phải chờ qua {name}: {course_names(table, [c for c in major if c in blocked])}.")
    return body, free


def _after_failing(text, table, named, refs, pair, last) -> DirectAnswer | None:
    if not named or not _FAILED.search(text) or re.search(r"\b(?:xong|da hoc|hoc roi)\b", text):
        return None
    before, split, after = text.partition(" thi ")
    courses = list(table.courses.values())
    targets = [c for c in named_courses(after, courses) if c in table.courses] if split else []
    if targets:
        failed = [c for c in named if c not in targets]
        found = eligibility_answer(TableAnswer(kind="eligibility", targets=targets[:6], not_learned=failed), table) if (
            failed and _FAILED.search(before)) else None
        return DirectAnswer(*found, named=targets, focus=targets[:6], fields={
            "kind": "eligibility", "targets": targets[:6], "not_learned": failed}) if found else None
    if len(named) > 1 and not re.search(r"\b(?:rot|truot|no mon)\b(?!.*\b(?:hoc|dang ki) duoc .*khong\b)", text):
        return None
    fields = {"kind": "eligibility", "not_learned": named}
    if len(refs) > 1 and _THESE.search(text):
        return DirectAnswer(_which_of_these(table, refs, failed=named, learned=[]), refs, fields=fields)
    if _CAN_STILL.search(text) and re.search(rf"\b{_WHICH}\b|\bnhung mon\b|\bmon gi\b", text):
        body, free = still_open(table, named)
        return DirectAnswer(body, free, fields=fields)
    if _ASKS_BLOCKED.search(text) or re.fullmatch(rf"(?:{_FILLERS} )*(?:rot|truot|no mon) .+", text):
        if found := eligibility_answer(TableAnswer(kind="eligibility", not_learned=named), table):
            return DirectAnswer(*found, fields=fields)
    return None


def _after_passing(text, table, named, refs, pair, last) -> DirectAnswer | None:
    fields = last.get("fields") or {}
    if _FAILED.search(text):
        return None
    if named and re.search(r"\bthem\b", text) and fields.get("kind") == "eligibility" and fields.get("learned"):
        learned = list(dict.fromkeys([*fields["learned"], *named]))
        targets = [c for c in fields.get("targets") or [] if c not in learned]
        answer = TableAnswer(kind="eligibility", targets=targets, learned=learned)
        if found := eligibility_answer(answer, table):
            return DirectAnswer(*found, focus=targets or None, fields={
                "kind": "eligibility", "targets": targets, "learned": learned})
    if not _DONE.search(text):
        return None
    opens = re.search(rf"\bmo\b|\b(?:hoc|dang ki|lay) (?:tiep )?(?:duoc )?(?:{_WHICH}|nhung mon|mon gi|gi)\b|\bduoc (?:hoc )?(?:{_WHICH}|nhung mon|mon gi)\b", text)
    pointed = [_focus(last)] if not named and re.search(r"\b(?:no|mon (?:do|nay))\b", text) else named
    if opens and pointed and pointed[0] in table.courses and len(refs) < 2 and not re.search(
            r"\b(?:chua|khoi|nhom|huong|tin|khong (?:hoc|dang ki|duoc))\b", text):
        kind = ("elective" if "tu chon" in text else "required") if re.search(r"\btu chon\b|\bbat buoc\b", text) else "all"
        return DirectAnswer(*open_courses(TableAnswer(kind="eligibility", course_type=kind), table, set(pointed)),
                            named=pointed, fields={"kind": "eligibility", "learned": pointed})
    # "học xong X thì đăng ký Y được chưa": both sides are named, so nothing has to be guessed.
    if len(named) > 1 and re.search(r"\bduoc\b", text) and not re.search(rf"\b{_WHICH}\b", text) and (
            sides := re.match(r"(.*\b(?:xong|da hoc|hoc roi|moi hoc|da qua|qua)\b.*?) (?:thi|dang ki) (.+)", text)):
        courses = list(table.courses.values())
        learned, targets = ([c for c in named_courses(side, courses) if c in named] for side in sides.groups())
        if learned and targets and not set(learned) & set(targets) and set(learned) | set(targets) == set(named):
            if found := eligibility_answer(TableAnswer(kind="eligibility", targets=targets[:6], learned=learned), table):
                return DirectAnswer(*found, focus=targets[:6], fields={
                    "kind": "eligibility", "targets": targets[:6], "learned": learned})
    if named and len(refs) > 1 and _THESE.search(text) and set(refs) - set(named):
        return DirectAnswer(_which_of_these(table, refs, failed=[], learned=named), refs, fields={
            "kind": "eligibility", "learned": named})
    group = refs if len(refs) == 2 else pair
    if not named and len(group) == 2 and re.search(r"\b(?:hai|2) (?:mon|cai)\b|\bca (?:hai|2)\b", text) and re.search(
            rf"\bmo\b|\b{_WHICH}\b|\bnhung mon\b", text):
        return DirectAnswer(*open_courses(TableAnswer(kind="eligibility"), table, set(group)), named=group, fields={
            "kind": "eligibility", "learned": group})
    return None


def _need_before(text, table, named, refs, pair, last) -> DirectAnswer | None:
    """'mình học toán rời rạc có cần trước ko' while another course is being discussed."""
    target = _focus(last)
    if len(named) != 1 or target not in table.courses or target == named[0] or not _NEEDED_BEFORE.search(text):
        return None
    if re.search(r"\b(?:gi|nao)\b", text) or re.match(r"(?:mon )?" + re.escape(title_norm(table.name(named[0]))), text):
        return None
    sentence, _ = verdict_sentence(table, target, set(), {named[0]}, asks_need=True)
    return DirectAnswer(f"{sentence} [1]\n\n{course_lines(table, [target], before=True, facts=False)}", [target],
                        named=[target], fields={"kind": "eligibility", "targets": [target], "not_learned": named})


def bare_course(text: str, table: ProgramTable, named: list[str]) -> str | None:
    """The course of 'thế học máy', 'còn X thì sao': a message that is nothing but its name."""
    if len(named) != 1:
        return None
    title = plain(table.name(named[0]))
    if title in text and re.fullmatch(rf"(?:{_FILLERS} )*{re.escape(title)}(?: {_TAIL})*", text):
        return named[0]
    match = re.fullmatch(rf"(?:{_FILLERS} )*(.+?)(?: {_TAIL})*", text)
    if not match or len(match[1].split()) > 9:
        return None
    return named[0] if not _QUESTION_WORDS.search(match[1]) else None


def _another_course(text, table, named, refs, pair, last) -> DirectAnswer | None:
    """The next course for the last what-if or filter."""
    code, fields = bare_course(text, table, named), last.get("fields") or {}
    if code is None:
        return None
    kind = fields.get("kind")
    if kind == "eligibility" and not fields.get("targets"):
        key = "not_learned" if fields.get("not_learned") else "learned"
        if found := eligibility_answer(TableAnswer(kind="eligibility", **{key: [code]}), table):
            return DirectAnswer(*found, fields={"kind": "eligibility", key: [code]})
    if kind == "path":
        shown, codes = path_answer(TableAnswer(kind="path", targets=[code]), table)
        return DirectAnswer(shown, codes, focus=[code], fields={"kind": "path", "targets": [code]})
    unwanted = [c for c in fields.get("not_needs") or [] if c in table.courses]
    if kind == "filter" and unwanted and code not in unwanted:
        needed = [c for c in unwanted if c in table.path_to(code)]
        names = course_names(table, needed or unwanted, " và ")
        verdict = (f"Không, {table.name(code)} cần học trước {names}, nên không nằm trong nhóm vừa lọc." if needed
                   else f"{table.name(code)} không cần học trước {names}.")
        return DirectAnswer(f"{verdict} [1]\n\n{course_lines(table, [code], before=True)}", [code], fields=fields)
    return None
