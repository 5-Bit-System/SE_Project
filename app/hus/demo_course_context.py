"""Resolve bounded follow-ups about a confirmed course in the local demo."""

import re

from pydantic import BaseModel, ConfigDict, Field

from app.hus.retrieval import _tokens
from app.schemas.hus import HUSMajor, HUSQuestion


class DemoCourseContext(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)

    major: HUSMajor
    version: str = Field(min_length=1, max_length=80)
    course_code: str = Field(pattern=r'^[A-Z]{3}\d{4}[A-Z]?$')


class DemoQuestion(HUSQuestion):
    course_context: DemoCourseContext | None = None


_REFERENCE = r'(?:(?:mon|hoc phan) (?:nay|do|day|ay|truoc)|no)'
_COUNT = r'(?:may|bao nhieu)'
_CONTINUATION = re.compile(r'^(?:con |(?:vay|the) (?:con )?)')
_POLITE_REQUEST = re.compile(r'^(?:cho|nhac lai giup) (?:em|minh|toi) (?:xem )?')
_CLOSING = re.compile(r' (?:thi sao|la gi vay|la gi|gi nhi)$')
_FIELD_PATTERNS = {
    'credits': rf'{_REFERENCE} (?:co )?{_COUNT} tin(?: chi)?|(?:so )?tin(?: chi)? (?:cua )?{_REFERENCE}',
    'hours': rf'{_REFERENCE} (?:co |hoc )?{_COUNT} (?:tiet(?: hoc)?|gio(?: hoc)?)'
             rf'|so (?:gio|tiet) (?:cua )?{_REFERENCE}',
    'prerequisites': rf'{_REFERENCE} (?:(?:co|can) )?(?:(?:nhung|cac) )?'
                     rf'(?:mon|dieu kien) tien quyet(?: (?:nao|gi))?'
                     rf'|(?:mon|dieu kien) tien quyet (?:cua )?{_REFERENCE}'
                     rf'|hoc truoc {_REFERENCE} (?:can |phai hoc )?(?:mon|hoc phan) nao',
    'name': rf'ten(?: day du)? (?:cua (?:cai )?)?{_REFERENCE}(?: viet day du)?',
    'content': rf'{_REFERENCE} (?:hoc|gom|co) (?:nhung |cac )?(?:(?:chu de|kien thuc|noi dung) )?(?:nao|gi)'
               rf'|noi dung (?:cua )?{_REFERENCE}',
    'objectives': rf'muc tieu(?: hoc tap)? (?:cua )?{_REFERENCE}',
}
_IMPLIED_FIELDS = {
    'tin chi': 'credits',
    'so tin chi': 'credits',
    'so tin chi la bao nhieu': 'credits',
    'mon tien quyet': 'prerequisites',
    'dieu kien tien quyet': 'prerequisites',
    'truoc do phai hoc mon nao': 'prerequisites',
    'hoc truoc mon nao thi duoc': 'prerequisites',
    'noi dung': 'content',
    'muc tieu': 'objectives',
}
_EXPLICIT_QUESTIONS = {
    'credits': '{} có bao nhiêu tín chỉ?',
    'hours': 'Số giờ của {}?',
    'prerequisites': '{} có môn tiên quyết nào?',
    'name': 'Tên học phần {}?',
    'content': 'Nội dung học phần {}?',
    'objectives': 'Mục tiêu học phần {}?',
}


def follow_up_field(request: HUSQuestion, *, has_course_context: bool = False) -> str | None:
    if request.dataset != 'auto' or any(
        (request.course_code, request.field, request.group_key, request.program_variant, request.source_id)
    ):
        return None
    # Match the whole request. Any named subject, condition, or extra field
    # stays with the normal router.
    text = ' '.join(_tokens(request.question))
    body = _CLOSING.sub('', _POLITE_REQUEST.sub('', _CONTINUATION.sub('', text)))
    if (has_course_context or _CONTINUATION.match(text)) and body in _IMPLIED_FIELDS:
        return _IMPLIED_FIELDS[body]
    return next((field for field, pattern in _FIELD_PATTERNS.items() if re.fullmatch(pattern, body)), None)


def explicit_course_question(request: HUSQuestion, context: DemoCourseContext, field: str) -> HUSQuestion:
    return request.model_copy(update={
        'question': _EXPLICIT_QUESTIONS[field].format(context.course_code),
        'course_code': context.course_code,
        'field': field,
        'dataset': 'f3' if field in {'content', 'objectives'} else 'f2',
    })
