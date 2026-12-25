"""Questions about the student's own grades or next term: another page of the site answers them. No AI call."""

from __future__ import annotations

import re

from app.hus.f2_lookup import title_norm

_ME = r"(?:minh|em|toi|to|tui)"
# Tested on the question without accents.
_GRADES = r"(?:gpa|cpa|bang diem|diem (?:trung binh|tich luy|so|tong ket))"
_OWN_GRADES = re.compile(
    rf"\b{_GRADES}(?: (?:trung binh|tich luy|hoc tap|mon \w+(?: \w+){{0,4}}?))* (?:cua |hien tai cua )?{_ME}\b"
    rf"|\b{_ME}\b.*\b(?:bao nhieu|may|xem)\b.*\b{_GRADES}\b|\b{_ME}\b.*\b{_GRADES}\b.*\b(?:bao nhieu|may|dau)\b")
# A rule about grades ("GPA bao nhiêu thì được làm khóa luận", "cách tính") stays with the lookup.
_RULE = re.compile(r"\b(?:thi|khoa luan|tot nghiep|cach tinh|tinh the nao|dieu kien|quy che|xep loai|hoc bong|canh bao"
                   r"|de|can|toi thieu|yeu cau|tin chi|tien quyet|hoc truoc|nganh)\b(?! cua)")
_NEXT_TERM = re.compile(r"\b(?:hoc )?(?:ky|ki) (?:toi|sau|tiep theo)\b")
_ADVICE = re.compile(
    rf"\b(?:nen (?:hoc|dang k[yi]|chon|lay)|goi y|tu van)\b|\b{_ME}\b.*\b(?:hoc|dang k[yi]|chon) (?:mon |hoc phan )?(?:gi|nao)\b"
    r"|\b(?:hoc|dang k[yi]) (?:mon |hoc phan )?(?:gi|nao) (?:vao |trong )?(?:hoc )?(?:ky|ki) (?:toi|sau)\b")
# These ask what the rules allow, which the lookup can check.
_ELIGIBILITY = re.compile(r"\b(?:truot|rot|chua qua|da qua|qua mon|chua hoc|da hoc|duoc khong|duoc chua|tien quyet|hoc truoc)\b")

_GRADES_EN = re.compile(r"\b(?:my (?:current |cumulative )?(?:gpa|cpa|grades?|transcript|scores?))\b", re.IGNORECASE)
_RULE_EN = re.compile(
    r"\b(?:need|require|graduat|thesis|calculat|comput|convert|minimum|enough|scholarship|warning|rule|rank|classif)",
    re.IGNORECASE)
_NEXT_TERM_EN = re.compile(
    r"\b(?:what|which)\b.*\bshould i\b.*\bnext (?:semester|term)\b|\b(?:recommend|suggest)\b.*\bnext (?:semester|term)\b",
    re.IGNORECASE)

GRADES_REPLY = (
    "Mình không xem được điểm của bạn. Bạn mở trang **Dashboard** để xem tổng quan học tập, "
    "hoặc **Hồ sơ của tôi** để xem và cập nhật bảng điểm VNU.")
NEXT_TERM_REPLY = (
    "Việc chọn môn cho kỳ tới có trang riêng: bạn mở **Gợi ý kỳ tới** để nhận gợi ý theo mục tiêu "
    "và bảng điểm của bạn.")
GRADES_REPLY_EN = (
    "I cannot see your grades. Open **Dashboard** for your study overview, "
    "or **My profile** to view and update your VNU transcript.")
NEXT_TERM_REPLY_EN = (
    "Choosing courses for next term has its own page: open **Next semester** to get suggestions based on "
    "your goal and transcript.")


def page_reply(question: str) -> str | None:
    """The reply that names the page, or None when the lookup should answer."""
    if _GRADES_EN.search(question) and not _RULE_EN.search(question):
        return GRADES_REPLY_EN
    if _NEXT_TERM_EN.search(question):
        return NEXT_TERM_REPLY_EN
    words = " ".join(re.findall(r"\w+", title_norm(question)))
    if _OWN_GRADES.search(words) and not _RULE.search(words):
        return GRADES_REPLY
    if _NEXT_TERM.search(words) and _ADVICE.search(words) and not _ELIGIBILITY.search(words):
        return NEXT_TERM_REPLY
    return None
