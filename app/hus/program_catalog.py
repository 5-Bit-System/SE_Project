"""Backend-owned catalog arithmetic with explicit derivation and source locators."""
import re

from app.hus.citations import citation_line
from app.hus.text_utils import _tokens, requested_text
from app.schemas.hus import HUSAnswer

UNVERIFIED_NOTE = 'Dữ liệu chép từ PDF quyết định, chưa được xác minh; hãy đối chiếu nguồn trước khi đăng ký học.'


def _catalog_request_text(question, aliases):
    text = ' ' + requested_text(question) + ' '
    for alias in sorted((a for values in aliases.values() for a in values), key=len, reverse=True):
        text = text.replace(' ' + alias + ' ', ' ')
    text = re.sub(r'\b(?:qd\s*\d+\s+\d{4}|quyet dinh\s+\d+\s+\d{4})\b', ' ', text)
    text = re.sub(r'\b(?:he chuan|chuong trinh chuan)\b', ' ', text)
    return text


def catalog_request_is_unfiltered(question, aliases):
    # Fail closed on modifiers/conditions this aggregate does not implement.
    text = _catalog_request_text(question, aliases)
    text = re.sub(r'\btoan bo\b', ' ', text)
    # Explicit deduplication describes this operation, not a student's eligibility.
    # Consume only this complete prefix; any later filter/negation stays active.
    text = re.sub(r'^\s*(?:neu )?tinh moi ma (?:hoc phan|mon(?: hoc)?) mot lan\b', ' ', text)
    allowed = {'nganh', 'chuong', 'trinh', 'dao', 'tao', 'ctdt', 'danh', 'muc', 'liet', 'ke',
               'mon', 'hoc', 'phan', 'co', 'bao', 'nhieu', 'so', 'dem', 'tong', 'cong', 'tat',
               'ca', 'cac', 'nhung', 'nao', 'gom', 'trong', 'cua', 'la', 'cho', 'biet', 'toi',
               'minh', 'em', 'ban', 'hay', 'xin', 'vui', 'long', 'duoc', 'luu', 'nay',
               'dang', 'chon', 'theo', 'phien', 'ban', 'neu', 'tra', 'du', 'lieu', 'sach',
               'giup', 'xem', 'ma', 'hoi', 'nhi',
               'how', 'many', 'courses', 'course', 'codes', 'count', 'list', 'all',
               'the', 'are', 'there', 'is', 'in', 'this', 'of', 'program', 'curriculum',
               'catalog', 'catalogue', 'please', 'show', 'me', 'total'}
    return not (set(text.split()) - allowed)


def group_course_listing(answerer, request, group, aliases):
    key = group['group_key']
    text = _catalog_request_text(request.question, aliases)
    key_words = key.lower().replace('.', ' ')
    text = re.sub(r'\bnhom ' + re.escape(key_words) + r'\b', ' ', text)
    allowed = {'nhom', 'co', 'gom', 'bao', 'mon', 'hoc', 'phan', 'cac', 'nhung', 'nao', 'gi',
               'danh', 'sach', 'liet', 'ke', 'cua', 'nganh', 'chuong', 'trinh', 'dao', 'tao',
               'ctdt', 'trong', 'thuoc', 'cho', 'xem', 'biet', 'toi', 'minh', 'em', 'hay',
               'xin', 'vui', 'long', 'giup', 'theo', 'phien', 'ban', 'duoc', 'ghi'}
    if set(text.split()) - allowed:
        return answerer._missing(request, 'f2',
            'Chỉ có danh sách học phần ghi trong một nhóm. Hãy hỏi riêng nhóm, không kèm điều kiện lọc.',
            clarify=True, diagnostic_code='unsupported_operation')
    memberships = answerer.data.f2_courses_in_group(key, major=request.major, version=request.version)
    if not memberships:
        return [], None, 'Nguồn chưa liệt kê học phần cho nhóm này.'
    memberships = sorted(memberships, key=lambda course: course.course_code)
    courses = [{'course_code': course.course_code, 'course_name': course.course['course_name'],
                'credits': course.course.get('credits'), 'course_type': course.membership['course_type']}
               for course in memberships]
    pointers = sorted({course.provenance['portable_record']['citation']['json_pointer']
                       for course in memberships})
    citation = answerer.citation_resolver.program_record(group, {'group_key': key,
        'course_codes': [course['course_code'] for course in courses]}, 2)
    citation = citation.model_copy(update={
        'locator': {'evidence_path': citation.locator['evidence_path'], 'json_pointers': pointers},
    })
    labels = {'required': 'bắt buộc', 'compulsory': 'bắt buộc', 'elective': 'tự chọn'}
    rows = [f"- {course['course_code']} — {course['course_name']} "
            f"({course['credits'] if course['credits'] is not None else 'chưa rõ'} tín chỉ, "
            f"{labels.get(course['course_type'], 'chưa rõ loại')})" for course in courses]
    return courses, citation, '\n'.join([f'Danh sách học phần thuộc nhóm: {key} [2]', *rows])


def render_program_group(
    row: dict,
    citation_id: int,
    *,
    overview: bool,
    course_count: int | None = None,
    dedupe_note: bool = False,
) -> str:
    title = row['group_title']
    lines = [f"Nhóm {row['group_key']} — {title} [{citation_id}]"]
    credits = []
    for label, value in (
        ('Tín chỉ tối thiểu nếu chọn', row['min_credits_if_selected']),
        ('Tín chỉ được liệt kê', row['offered_credits']),
    ):
        if value is not None or not overview:
            credits.append(f"{label}: {value if value is not None else 'chưa ghi'}.")
    if course_count is not None:
        credits.append(f"Số học phần trong nhóm: {course_count}.")
    if credits:
        lines.append(' '.join(credits))
    note = row.get('group_note') or ('chưa ghi' if not overview else '')
    if note and (not (overview or dedupe_note) or _tokens(note) != _tokens(title)):
        lines.append(f'Ghi chú nguồn: {note}')
    return '\n\n'.join(lines)


# Boilerplate the chat hides; it must stay on lines of its own (displayReply in hus-lookup.js).
_AUDIT_NOTES = frozenset({
    'Chỉ mô tả theo nguồn; không kết luận đủ điều kiện tốt nghiệp hoặc đăng ký học phần.',
    'Các nhóm cha/con và số liệu khác nhau được giữ riêng; không cộng hoặc tự sửa số liệu.',
})


def render_notes(warnings):
    """Reply blocks for warnings: notes worth reading as one list, audit lines as plain paragraphs."""
    audit = [w for w in warnings if w in _AUDIT_NOTES or w.startswith('Trạng thái')]
    notes = [f'- {w}' for w in warnings if w not in audit]
    return ['\n'.join(['**Lưu ý**', *notes])] * bool(notes) + audit


def program_review_note(program):
    status = program['catalog_review']['status']
    if status == 'verified':
        return (f'Trạng thái review: {status}; chưa xác minh hiệu lực hiện tại '
                'hoặc áp dụng cho từng sinh viên.')
    return UNVERIFIED_NOTE


def catalog_answer(answerer, request, program, field, aliases):
    if not catalog_request_is_unfiltered(request.question, aliases):
        return answerer._missing(request, 'f2',
            'Bạn muốn đếm/liệt kê toàn bộ danh mục hay số môn phải học/bắt buộc/tự chọn theo điều kiện? '
            'Hiện chỉ hỗ trợ toàn bộ danh mục; chưa tính số môn mỗi sinh viên phải học hoặc lọc theo điều kiện.',
            clarify=True, diagnostic_code='unsupported_operation')
    courses = {c.course_code: c for c in answerer.data.f2_courses(major=request.major, version=request.version)}
    if not courses:
        return answerer._missing(request, 'f2', 'Chưa có danh mục môn cho phạm vi đã chọn.')
    codes = sorted(courses)
    value = {'catalog_course_count': len(codes), 'student_required_course_count': None}
    if field == 'program_course_list':
        value['courses'] = [{'course_code': code, 'course_name': courses[code].course['course_name']}
                            for code in codes]
    # Quote source identities, not a fabricated verbatim statement of the result.
    citation = answerer.citation_resolver.program_record(program, {'course_codes': codes}, 1)
    pointers = sorted({p for c in courses.values() for p in c.provenance['source_row_pointers']})
    citation = citation.model_copy(update={
        'locator': {'evidence_path': 'evidence/canonical_f2.json', 'json_pointers': pointers},
        'metadata': {**citation.metadata, 'calculation': {
            'operation': 'count_unique_course_code', 'course_codes': codes,
            'source_row_pointers': pointers, 'basis': 'scoped_curriculum_membership'}}})
    warnings = [
        'Đếm mỗi mã học phần một lần trong danh mục ngành/phiên bản đã chọn; '
        'không có nghĩa mỗi sinh viên phải học toàn bộ số môn này.',
        program_review_note(program)]
    rendered = (f"### {program['major_name']} ({request.version})\n"
                f"Danh mục có **{len(codes)} học phần** [1]")
    if 'courses' in value:
        rendered += '\n' + '\n'.join(f"- **{row['course_code']}** — {row['course_name']}" for row in value['courses'])
    return HUSAnswer(status='answered', dataset='f2', major=request.major, version=request.version,
        reply='\n\n'.join([rendered, *render_notes(warnings), citation_line(citation)]), warnings=warnings,
        citations=[citation], facts={'program_id': program['program_id'], 'scope': program['scope'],
            'field': field, 'value': value, 'review_status': program['catalog_review']['status'],
            'catalog_review': program['catalog_review']})
