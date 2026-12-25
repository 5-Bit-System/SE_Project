"""English names of elective groups, tracks and graduation options; the curricula only have Vietnamese ones."""

import re
import unicodedata

_NAMES = {
    # Elective groups
    "Ngoại ngữ B1": "Foreign language (B1)",
    "Ngoại ngữ B1: chọn một trong bảy": "Foreign language (B1): choose one of seven",
    "Kiến thức theo lĩnh vực": "Knowledge of the field",
    "Khối kiến thức theo lĩnh vực": "Knowledge of the field",
    "Kỹ năng phần mềm": "Software skills",
    "Khoa học máy tính": "Computer science",
    "Thống kê và Khai phá dữ liệu": "Statistics and data mining",
    "Ứng dụng Khoa học dữ liệu": "Data science applications",
    "Tự chọn về kỹ năng phần mềm": "Electives in software skills",
    "Tự chọn về Khoa học máy tính": "Electives in computer science",
    "Tự chọn về Thống kê và Khai phá dữ liệu": "Electives in statistics and data mining",
    "Tự chọn về ứng dụng Khoa học dữ liệu": "Electives in data science applications",
    "Tự chọn về trí tuệ nhân tạo và phát triển phần mềm":
        "Electives in artificial intelligence and software development",
    "Nhóm ngành tự chọn; chọn 1 trong 4 học phần lập trình":
        "Major-group electives: choose one of four programming courses",
    # Tracks (also used as group names)
    "Định hướng Toán lý thuyết": "Theoretical mathematics track",
    "Định hướng Toán ứng dụng": "Applied mathematics track",
    "Định hướng Cơ học": "Mechanics track",
    "Học phần tự chọn định hướng Tin học": "Electives for the informatics track",
    "Các học phần chuyên sâu và bổ trợ định hướng Tính toán khoa học":
        "Advanced and supporting courses for the scientific computing track",
    # Graduation options
    "Khóa luận tốt nghiệp": "Graduation thesis",
    "Các học phần thay thế khóa luận": "Courses replacing the thesis",
    "Hai học phần thay thế khóa luận": "Two courses replacing the thesis",
    "Hai học phần thay thế khóa luận định hướng Toán": "Two courses replacing the thesis (mathematics tracks)",
    "Hai học phần thay thế khóa luận định hướng Cơ học": "Two courses replacing the thesis (mechanics track)",
}

_TONES = "\u0300\u0301\u0303\u0309\u0323"
# Section numbers such as "V.2.3" or "2)" in front of a name.
_NUMBERING = re.compile(r"^(?:[ivx]+|\d+)(?:(?:\.\d+)+[.):]?|[.):])\s*(?:[-–]\s*)?")


def _word(word: str) -> str:
    # The tone mark may sit on either vowel ("hóa", "hoá"), so it is moved to the end of the word.
    letters = unicodedata.normalize("NFD", word)
    tones = "".join(char for char in letters if char in _TONES)
    base = "".join(char for char in letters if char not in _TONES)
    # "kĩ"/"kỹ" and "lí"/"lý" are the same word.
    return re.sub(r"^(h|k|l|m|s|t|qu)y\b", r"\1i", base) + tones


def _key(name: str) -> str:
    text = " ".join(unicodedata.normalize("NFC", name).casefold().split())
    return " ".join(_word(word) for word in _NUMBERING.sub("", text).rstrip(" .").split())


_ENGLISH: dict[str, str] = {_key(vietnamese): english for vietnamese, english in _NAMES.items()}


def english_name(name: str) -> str:
    """The English name, or the given name when there is no translation."""
    return _ENGLISH.get(_key(name), name)
