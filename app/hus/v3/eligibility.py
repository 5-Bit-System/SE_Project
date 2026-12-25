""""Mình qua X rồi, học Y được chưa?": which courses the student has passed, has not passed, and wants, read by code.

The model often looks such a course up instead of checking it, and then judges the conditions from memory.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from app.hus.f2_lookup import title_norm
from app.hus.v2.direct import _is_name
from app.hus.v2.mentions import named_courses, plain
from app.hus.v3.contracts import Scope

# Courses are c0, c1, ... from here on: names such as "Học máy" hold words the rules below look for.
_FILLER = r"(?:c\d+|mon|do|nay|no|tiep|luon|them|va|voi|ca|hai|co|hay|da|vay|the)"
_VERB = r"(?<!chua )(?<!da )(?<!khong )(?:hoc|dang ki|lay)"
_END = r"(?:khong|chua|chu)\b"
# "Môn Y đăng ký được chưa": the course that opens the clause is the one asked about.
_SUBJECT = r"(?:^(?:(?:con|the) )?(?:mon )?c\d+(?: va c\d+)* (?:thi )?)?"
_ASKS = re.compile(
    rf"{_SUBJECT}(?:\b(?:co )?{_VERB}(?: {_FILLER})*? duoc(?: {_FILLER})*? {_END}"
    rf"|\b(?:co )?duoc {_VERB}(?: {_FILLER})*? {_END}"
    rf"|\b(?:co )?du dieu kien(?: de)?(?: hoc| dang ki| lay)?(?: {_FILLER})*? {_END}"
    rf"|(?<!lai )\bc\d+ (?:thi )?(?:co )?duoc {_END})")
# "..., có được không?" behind "muốn học Y".
_ASKS_AFTER = re.compile(rf"^(?:(?:thi|vay|the|nhu) )*(?:co )?duoc(?: {_FILLER})*? {_END}")
_WANTS = re.compile(r"\bmuon (?:hoc|dang ki|lay)\b.*\bc\d")
_MAY_ASK = re.compile(r"\b(?:duoc|dieu kien)\b.*\b(?:khong|chua|chu)\b")
# "Qua X, Y thì học được chưa": Y may be passed as well as wanted. "Còn Y", "môn Y" are wanted.
_UNSURE_SUBJECT = re.compile(r"c\d+(?: va c\d+)* ")
# Not "bỏ" or "thiếu" alone: without accents "toàn bộ" and "bộ môn" read the same.
_NOT = re.compile(r"\b(?:(?:chua|khong) (?:duoc |co )?(?:hoc|qua|xong|dat|pass)|rot|truot|tach|fail|thieu|no(?= (?:c\d|mon\b)))\b")
# Not the "qua" of "thông qua", "bỏ qua", "hiệu quả", "kết quả".
_DONE = re.compile(
    r"\b(?:da (?:hoc|qua|xong|dat|co)|hoc (?:xong|roi|qua)|moi hoc|xong|roi|(?<!thong )(?<!bo )(?<!hieu )(?<!ket )qua|pass|dat)\b")
_PASSED_WORD = re.compile(r"(?<!\w)(?:đậu|đỗ)(?!\w)", re.IGNORECASE)  # without accents these are "đâu", "đó"
_JOINT = re.compile(r"\b(nhung|neu|thi|ma|con|khi|vi)\b|(?<=roi )(?=(?:(?:bay )?gio )?muon )")
_LIST_ONLY = re.compile(rf"(?:(?:{_FILLER}|cac|cung|nua|minh|em|toi|la) ?)+")
_VERDICT = re.compile(
    r"(?:chưa|không) (?:được|thể|đủ điều kiện)(?: (?:đăng ký|học))?|(?:chưa|không) (?:học|đăng ký) được"
    r"|đủ điều kiện|có thể (?:đăng ký|học)|được (?:đăng ký|học)(?! trước)|(?:đăng ký|học) được", re.IGNORECASE)
_OPENING_VERDICT = re.compile(
    r"\W*(?:có|được|chưa|không|ok)(?: (?:được|bạn|em|nhé|nha|nhá|ạ|rồi|đâu|đủ|thể|đó|luôn|thôi))*\s*[,.!:]", re.IGNORECASE)


@dataclass
class _Clause:
    text: str
    codes: list[str]
    joint: str = ""  # the word that ends it: "thi", "nhung", ...; "" for punctuation
    status: str = ""  # "da_hoc" or "chua_hoc"
    before: bool = False  # the status word stands before the first course: "qua X"
    after: bool = False  # it stands behind a course: "X rồi"
    subject: list[str] = field(default_factory=list)  # of "Y thì học được chưa": courses that may end a list before it


def _one_name(phrase: str, courses: list[Any]) -> list[str]:
    """The course the phrase names and nothing else, or the courses of one series ("giải tích 1 và 2")."""
    codes = named_courses(phrase, courses)
    if not codes or not _is_name(phrase, courses):
        return []
    if len(codes) == 1:
        return codes
    bases = {re.sub(r" \d$", "", title_norm(c.course["course_name"])) for c in courses if c.course_code in codes}
    # Only the name and numbers: "giải tích 1 có học được giải tích 2" is not one name.
    return codes if len(bases) == 1 and re.fullmatch(r"[a-z ]+(?: (?:\d|va|voi|so))*", phrase) else []


def _masked(text: str, scope: Scope, found: list[list[str]]) -> str:
    """c0, c1, ... for the course names, each the longest run of words that is one name."""
    courses = list(scope.table.courses.values())

    def one_name(phrase: str) -> list[str]:
        if phrase not in scope.names:
            scope.names[phrase] = _one_name(phrase, courses)
        return scope.names[phrase]

    def names_any(phrase: str) -> bool:
        key = f"in {phrase}"
        if key not in scope.names:
            scope.names[key] = named_courses(phrase, courses)
        return bool(scope.names[key])

    words, out, start = text.split(), [], 0
    while start < len(words):
        last = min(len(words), start + 9)
        for end in range(last if names_any(" ".join(words[start:last])) else start, start, -1):
            if codes := one_name(" ".join(words[start:end])):
                out.append(f"c{len(found)}")
                found.append(codes)
                start = end
                break
        else:
            out.append(words[start])
            start += 1
    return " ".join(out)


def _clauses(question: str, scope: Scope) -> tuple[list[_Clause], list[str]] | None:
    """The question cut into clauses, and the courses inside "học ... được chưa"; None when it asks no such thing."""
    if not _MAY_ASK.search(plain(question)):
        return None
    found: list[list[str]] = []  # the codes behind c0, c1, ...

    def codes_of(text: str) -> list[str]:
        return [code for n in re.findall(r"\bc(\d+)\b", text) for code in found[int(n)]]

    clauses: list[_Clause] = []
    wanted: list[str] = []
    asks = False
    for segment in re.split(r"[,.;:?!\n()]+", question):
        text = _masked(plain(segment), scope, found)
        rest = 0
        after = _ASKS_AFTER.search(text) if any(_WANTS.search(c.text) for c in clauses) else None
        for match in [*([after] if after else _ASKS.finditer(text)), None]:
            pieces = _JOINT.split(text[rest:match.start() if match else len(text)])
            for piece, joint in zip(pieces[::2], [*pieces[1::2], ""], strict=True):
                if piece.strip():
                    clauses.append(_Clause(piece.strip(), codes_of(piece), joint or ""))
                elif joint and clauses:
                    clauses[-1].joint = joint
            if match:
                asks, rest = True, match.end()
                wanted += codes_of(match[0])
                # A list does not reach across the question.
                unsure = _UNSURE_SUBJECT.match(match[0]) if match.start() == 0 else None
                clauses.append(_Clause("", [], subject=codes_of(unsure[0]) if unsure else []))
    return (clauses, wanted) if asks else None


def _bare(clause: _Clause) -> bool:
    return not clause.status and bool(_LIST_ONLY.fullmatch(clause.text))


def asks_to_take(scope: Scope) -> bool:
    """The question tells what was passed or failed and asks to take a course, named or not."""
    read = _clauses(scope.question, scope)
    return bool(read) and any(_NOT.search(c.text) or _DONE.search(c.text) for c in read[0])


def asked(scope: Scope, looked_up: Sequence[str] = ()) -> dict[str, list[str]] | None:
    """Arguments of `prerequisites` when the question tells what was passed or failed and asks to take a course.

    `looked_up`, the courses the model looked up, settles what "qua X, Y thì học được chưa" asks about.
    "mon_muon_hoc" is empty when the question only points at the course ("học môn đó được chưa").
    None when there is no such question or the two sides cannot be told apart.
    """
    # "mấy" without its accent is "máy": "học mấy tín" is not about Học máy.
    question = re.sub(r"(?i)(?<!\w)mấy(?!\w)", "bao nhiêu", _PASSED_WORD.sub("pass", scope.question))
    read = _clauses(question, scope)
    if read is None:
        return None
    clauses, wanted = read

    for clause in clauses:
        failed = list(_NOT.finditer(clause.text))
        done = list(_DONE.finditer(_NOT.sub(lambda m: "_" * len(m[0]), clause.text)))
        if failed and (not clause.codes or any(m[0] not in ("roi", "xong") for m in done)):
            return None  # both in one clause, or what was failed is not named
        marks = failed or done
        if marks and clause.codes:
            first = re.search(r"\bc\d", clause.text).start()
            clause.status = "chua_hoc" if failed else "da_hoc"
            clause.before = any(m.start() < first for m in marks)
            clause.after = any(m.start() > first for m in marks)

    said: dict[str, list[str]] = {"da_hoc": [], "chua_hoc": []}
    named_in_question = bool(wanted)
    for i, clause in enumerate(clauses):
        if clause.subject and set(clause.subject) != set(looked_up):
            earlier = next((c for c in reversed(clauses[:i]) if not _bare(c)), None)
            if earlier and earlier.before and not earlier.after and not earlier.joint:
                return None
        if not clause.codes:
            continue
        status = clause.status
        if _bare(clause):
            # A bare item of a list takes the status of the list: "qua X, Y và Z rồi".
            later = next((c for c in clauses[i + 1:] if not _bare(c)), None)
            earlier = next((c for c in reversed(clauses[:i]) if not _bare(c)), None)
            if clause.joint != "thi" and later and later.after and re.match(r"c\d", later.text):
                status = later.status
            elif earlier and earlier.status and not earlier.after and not earlier.joint:
                if not named_in_question:
                    return None  # "qua X, Y thì học được chưa": is Y passed or wanted?
                status = earlier.status
        elif not status and named_in_question:
            continue  # "có cần X nữa không" beside it asks something else
        (said[status] if status else wanted).extend(clause.codes)

    done, failed, wanted = (list(dict.fromkeys(codes)) for codes in (said["da_hoc"], said["chua_hoc"], wanted))
    if not (done or failed) or set(done) & set(failed) or set(wanted) & {*done, *failed}:
        return None
    return {"mon_muon_hoc": wanted, "da_hoc": done, "chua_hoc": failed}


def only_verdict(text: str) -> bool:
    """"Được bạn nhé." and nothing more."""
    return bool(_OPENING_VERDICT.fullmatch(text.replace("*", "").strip()))


def gives_verdict(text: str) -> bool:
    """The text says that a course may or may not be taken."""
    text = text.replace("*", "")
    return bool(_OPENING_VERDICT.match(text) or _VERDICT.search(text))
