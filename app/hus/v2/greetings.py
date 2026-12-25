"""Greetings and openers answered without an AI call, only when every word of the message is understood."""

from __future__ import annotations

import re
import unicodedata

from app.hus.graph.nodes import basic_reply
from app.hus.text_utils import tokens

GREETING = basic_reply("chào") or ""
_OFFER = GREETING.removeprefix("Chào bạn! ")
SMALL_TALK = f"Mình vẫn ổn, cảm ơn bạn đã hỏi thăm! {_OFFER}"
ASK_AWAY = (
    "Bạn cứ hỏi nhé. Ví dụ:\n\n"
    "- Ngành này cần bao nhiêu tín chỉ?\n"
    "- Giải tích 1 cần học trước môn gì?\n"
    "- Đại số tuyến tính học những gì?")


def _collapse(text: str) -> str:
    """"chàooo" and "hello" are read as "chào" and "helo"; the vocabulary is collapsed the same way."""
    return re.sub(r"([^\W\d_])\1+", r"\1", text)


# Written with accents: a typed accent must be one of these, so "chào cờ" is not "chào cô".
_WORDS = frozenset(_collapse(word) for word in (
    "chào chòa choà chaò xin hi hí hii hey hello helo hallo halo alo alô lô hế lô yo good morning afternoon evening "
    "buổi sáng trưa chiều tối tốt lành chúc một ngày vui vẻ có ai ở đây đó không rất được gặp khỏe khoẻ dạo này thế nào "
    "bạn ad admin bot chatbot shop em anh chị thầy cô cậu mọi người trợ lý lí hus mình tôi tớ các cả nhà mn there "
    "cho hỏi chút tí xíu câu cần muốn hỗ trợ tư vấn giúp đỡ với ơi nhé nha nhá nhe ạ à dạ nè").split())
_BARE = frozenset("".join(tokens(word)) for word in _WORDS)
# "chòa" and Telex "chofa" lose their accent as "choa".
_SAME = {"choa": "chao", "ko": "khong", "k": "khong", "hok": "khong"}


def _word(raw: str) -> str:
    """The word without accents when it belongs to the vocabulary above, else "?"."""
    word = _collapse(raw)
    plain = "".join(tokens(word))
    known = _BARE if word == plain else _WORDS
    found = [word] if word in known or word in _SAME else []
    if not found and len(word) >= 4:  # Telex left a tone letter behind: "chaof", "chafo"; not "hix"
        found = [cut for i in range(1, len(word)) if word[i] in "sfrxj" and (i == len(word) - 1 or tokens(word[i - 1])[0] in "aeiouy")
                 if (cut := _collapse(word[:i] + word[i + 1:])) in known]
    if not found:
        return "?"
    plain = "".join(tokens(found[0]))
    return _SAME.get(plain, plain)


_WHO = r"(?:(?:cac|ca) )?(?:ban|admin|ad|bot|chatbot|shop|em|anh|chi|thay|co|cau|moi nguoi|mn|tro ly(?: hus)?|tro li(?: hus)?|there|nha|minh|toi|to)"
_DAY = r"buoi (?:sang|trua|chieu|toi)"
_PATTERNS = {kind: re.compile(rf"(?:{_collapse(pattern)})(?= |$)") for kind, pattern in {
    "greeting": "|".join((
        rf"(?:(?:xin|cho {_WHO}) )?chao(?: {_DAY})?", "hi|hey|helo|halo|alo|he lo|lo|yo",
        "good (?:morning|afternoon|evening)", rf"{_DAY} (?:tot lanh|vui ve)",
        rf"chuc(?: {_WHO})? (?:(?:mot )?ngay|{_DAY}) (?:tot lanh|vui ve)", rf"{_WHO} oi",
        r"co ai(?: (?:o )?(?:day|do))? khong", rf"{_WHO} co (?:o )?(?:day|do) khong",
        rf"rat vui duoc gap {_WHO}")),
    "small": rf"(?:{_WHO} )?(?:co )?khoe khong|(?:{_WHO} )?dao nay(?: {_WHO})?(?: the nao)?(?: roi)?|{_WHO} the nao roi",
    "ask": "|".join((
        rf"cho {_WHO} hoi(?: (?:mot )?(?:chut|ti|xiu))?",
        rf"{_WHO} (?:can|muon) (?:ho tro|tu van|giup do|giup|hoi)(?: (?:mot )?(?:chut|ti|xiu))?",
        rf"(?:tu van|ho tro|giup do)(?: giup| cho| ho tro)? {_WHO}", rf"giup {_WHO} voi", rf"{_WHO} co (?:mot )?cau hoi")),
    "address": _WHO,
    "filler": "nhe|nha|a|oi|da|ne|voi",
}.items()}


def _spans(question: str) -> list[re.Match[str]]:
    """The typed words of an NFC question and where they stand."""
    # ":D" is a face, not the word "d"; blanked in place so the positions still fit the question.
    text = re.sub(r"[:;=]-?[()dDpPvV3]+(?!\w)", lambda m: " " * len(m[0]), question)
    return list(re.finditer(r"\w+", text))


def _read(spans: list[re.Match[str]]) -> tuple[list[str], list[tuple[str, int]]]:
    """The canonical words, and the phrases understood from the start as (kind, words used so far)."""
    words = [_word(span[0].casefold()) for span in spans]
    joined, position, found = " ".join(words), 0, []
    while position < len(joined):
        matches = [(m.end(), kind) for kind, pattern in _PATTERNS.items() if (m := pattern.match(joined, position))]
        if not matches:
            break
        end, kind = max(matches, key=lambda match: match[0])
        found.append((kind, len(joined[:end].split())))
        position = end + 1
    return words, found


def greeting_reply(question: str) -> str | None:
    """The reply to a message that is only a greeting, small talk or an opener; None when it says anything else."""
    words, found = _read(_spans(unicodedata.normalize("NFC", question)))
    if not found or found[-1][1] != len(words):
        return None
    kinds = {kind for kind, _ in found}
    if "small" in kinds:
        return SMALL_TALK
    if "ask" in kinds:
        return ASK_AWAY
    return GREETING if "greeting" in kinds else None


def without_greeting(question: str) -> str:
    """The question after its leading greeting, for the rules that must understand every word."""
    text = unicodedata.normalize("NFC", question)
    spans = _spans(text)
    words, found = _read(spans)
    used, greeted = 0, False
    for kind, end in found:
        if words[used:end] == ["anh"] and end < len(spans) and tokens(spans[end][0]) == ("van",):  # "anh văn" is a course
            break
        used, greeted = end, greeted or kind in {"greeting", "small"}
    if not greeted or used >= len(words):
        return question
    return text[spans[used].start():]
