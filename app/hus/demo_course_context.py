"""Resolve bounded follow-ups about a confirmed course in the local demo."""

import re
import unicodedata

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
_COURSE_REFERENCE = re.compile(r'\b(?:mon|hoc phan) (?:nay|do|day|ay|truoc)\b')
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
    'name_en': rf'ten(?: day du)? (?:bang )?tieng anh(?: day du)? (?:cua )?{_REFERENCE}'
               rf'|{_REFERENCE} co ten(?: day du)? (?:bang )?tieng anh',
    'content': rf'{_REFERENCE} (?:hoc|gom|co) (?:nhung |cac )?(?:(?:chu de|kien thuc|noi dung) )?(?:nao|gi)'
               rf'|noi dung (?:cua )?{_REFERENCE}',
    'objectives': rf'muc tieu(?: hoc tap)? (?:cua )?{_REFERENCE}',
    'credits_and_prerequisites': rf'{_REFERENCE} (?:co )?{_COUNT} (?:tin(?: chi)?|tc) va '
                                 r'(?:(?:co|can) )?(?:mon |dieu kien )?tien quyet(?: (?:nao|gi))?',
    'difficulty': rf'{_REFERENCE} (?:co )?kho khong(?: a| vay| nhi)?',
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
    'name_en': 'Tên tiếng Anh của học phần {} là gì?',
    'content': 'Nội dung học phần {}?',
    'objectives': 'Mục tiêu học phần {}?',
    'credits_and_prerequisites': '{} có bao nhiêu tín chỉ và có môn tiên quyết nào?',
    'difficulty': '{} có khó không?',
}
_MAJOR_QUESTIONS = {
    'major_objectives': 'Mục tiêu đào tạo của ngành là gì?',
    'major_careers': 'Ra trường làm nghề gì?',
    'major_further_study': 'Khả năng học tiếp của sinh viên sau tốt nghiệp là gì?',
}
_MAJOR_FIELDS = {
    'muc tieu': 'major_objectives',
    'nghe nghiep': 'major_careers',
    'co hoi viec lam': 'major_careers',
    'hoc tiep': 'major_further_study',
    'kha nang hoc tiep': 'major_further_study',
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
    if not has_course_context and body in _MAJOR_FIELDS:
        return _MAJOR_FIELDS[body]
    if (has_course_context or _CONTINUATION.match(text)) and body in _IMPLIED_FIELDS:
        return _IMPLIED_FIELDS[body]
    return next((field for field, pattern in _FIELD_PATTERNS.items() if re.fullmatch(pattern, body)), None)


def course_reference_requested(request: HUSQuestion) -> bool:
    text = ' '.join(_tokens(request.question))
    surface = unicodedata.normalize('NFC', request.question.casefold())
    return bool(_COURSE_REFERENCE.search(text) or re.search(r'\bnó\b', surface)
                or follow_up_field(request, has_course_context=True))


def explicit_course_question(request: HUSQuestion, context: DemoCourseContext, field: str) -> HUSQuestion:
    dataset = ('auto' if field == 'difficulty' else
               'f3' if field in {'content', 'objectives'} else 'f2')
    return request.model_copy(update={
        'question': _EXPLICIT_QUESTIONS[field].format(context.course_code),
        'course_code': context.course_code,
        'field': {'credits_and_prerequisites': None, 'difficulty': None, 'name_en': 'name'}.get(field, field),
        'dataset': dataset,
    })


def explicit_major_question(request: HUSQuestion, field: str | None) -> HUSQuestion | None:
    if field is not None and (question := _MAJOR_QUESTIONS.get(field)):
        return request.model_copy(update={'question': question})
    return None
