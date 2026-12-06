"""Conservative, extractive HUS answers. No provider calls or invented missing facts."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.hus.rag_loader import F2Course, HUSRAGData, RAGDataError
from app.hus.citations import CitationResolver, citation_line
from app.hus.course_aliases import (
    COURSE_ALIAS_MAP,
    match_fuzzy_courses,
    match_scoped_courses,
    match_scoped_courses_detailed,
    resolve_course_details,
)
from app.hus.retrieval import COURSE_CODE, HUSRAGRetriever, _body, _tokens
from app.hus.question_routing import (
    has as _has, assessment_fact_request as assessment_fact_request,
    is_hus_question as is_hus_question, question_intent as _rule_question_intent,
    out_of_scope, requested_text, requested_course_fields, unsupported_request, verified_requested as _verified_requested,
    PROGRAM_FIELDS, CATALOG_FIELDS, CAREER_TERMS, COURSE_FIELD_TERMS, course_overview_requested, requested_program_fields, question_group_keys, program_total_request,
    requested_program_variants, requested_program_years, requested_name_languages, variant_enumeration_requested,
    ambiguous_major_request, credit_count_negated, group_course_list_requested, prerequisite_pair,
    scoped_f2_fields, scoped_f2_has_unsupported_qualifier, scoped_f2_text, study_guidance_request,
)
from app.hus.answer_support import supported_hits, training_purpose_requested
from app.hus.diagnostics import MAJOR_LABELS
from app.hus.program_catalog import render_program_group
from app.hus.semantic_routing import rank_top_k_chunks, semantic_question_intent
from app.schemas.hus import (
    F2PrerequisiteStatus, HUSAnswer, HUSDiagnostic, HUSQuestion, HUSRetrievalBundle, HUSRetrievedChunk,
)


def question_intent(question: str, *, rule=_rule_question_intent) -> tuple[str | None, str | None]:
    """Route question intent with curriculum-framework and course-alias awareness."""
    dataset, field = rule(question)
    if out_of_scope(question):
        return None, None
    req_text = requested_text(question)
    if not req_text:
        return dataset, field
    has_alias = _has(req_text, *COURSE_ALIAS_MAP.keys())
    has_code = any(COURSE_CODE.fullmatch(t) for t in _tokens(req_text))
    if (
        dataset == "f1"
        and field == "objectives"
        and (has_alias or has_code)
        and not _has(
            req_text,
            "muc tieu nganh",
            "muc tieu chuong trinh",
            "muc tieu dao tao cua nganh",
            "chuan dau ra cua nganh",
        )
    ):
        return "f3", "objectives"
    if (
        (
            dataset is None
            or (
                dataset == "f1"
                and field == "introduction"
                and not _has(req_text, "nganh", "chuong trinh", "ctdt", "khoa")
            )
        )
        and (has_alias or has_code)
        and course_overview_requested(req_text)
    ):
        return "f3", "content"
    if (
        not has_alias
        and not has_code
        and _has(req_text, "khung chuong trinh", "khung dao tao")
        and _has(req_text, "khoi", "nhom", "cau truc", "phan bo", "chia thanh")
        and not _has(req_text, *CAREER_TERMS)
    ):
        return "f2", "program_groups"
    return dataset, field


def prerequisite_status(course: F2Course) -> F2PrerequisiteStatus:
    """Interpret source rows without replacing missing raw values or review."""
    raw = [row.get("prerequisite_source_text") for row in course.source_rows]
    variants = {" ".join(value.split()) for value in raw if value and value.strip()}
    parses = {row.get("prerequisite_parse_status") for row in course.source_rows}
    if course.has_prerequisite_conflict or "conflict" in parses or len(variants) > 1:
        return "conflict"
    if not raw or any(not value or not value.strip() for value in raw):
        return "unknown"
    if course.unresolved_prerequisites or parses - {"normalized", "parsed"}:
        return "unresolved"
    return "present"


MAJOR_NAMES = {
    "mathematics": ("toan hoc", "toanhoc", "nganh toan", "mathematics"),
    "mathematics_informatics": ("toan tin", "toantin", "toan hoc va tin hoc", "mathematics informatics"),
    "computer_science": ("khoa hoc may tinh va thong tin", "khoa hoc may tinh", "may tinh va khoa hoc thong tin", "may tinh va thong tin",
                         "khmttt", "khmtt", "khmt tt", "khmt", "computer science"),
    "data_science": ("khoa hoc du lieu", "khdl", "data science"),
}
ASSESSMENT_NOT_FOUND = (
    'Chưa tìm thấy dữ liệu đánh giá cho học phần trong phạm vi đã chọn. '
    'Nếu muốn biết cách thi chính thức, hãy đối chiếu đề cương của học phần.'
)
_F2_COURSE_ABBREVIATIONS = {
    "co so du lieu": "csdl",
    "co so du lieu web va he thong thong tin": "csdl web",
    "nguyen li he dieu hanh": "hdh",
}
_F2_NON_COURSE_PHRASES = {
    phrase for phrases in (*MAJOR_NAMES.values(), *COURSE_FIELD_TERMS.values()) for phrase in phrases
}


@dataclass(frozen=True)
class _F2CourseMatch:
    codes: set[str]
    foreign_title: bool
    text_without_titles: str


def _f2_course_names(course: F2Course) -> set[str]:
    title = " ".join(_tokens(course.course["course_name"]))
    names = {title}
    if title in _F2_COURSE_ABBREVIATIONS:
        names.add(_F2_COURSE_ABBREVIATIONS[title])
    metadata = course.course_metadata
    if isinstance(metadata, dict):
        values, evidence = metadata.get("values"), metadata.get("field_evidence")
        if isinstance(values, dict) and isinstance(evidence, dict) and evidence.get("name_en"):
            english = values.get("name_en")
            if isinstance(english, str):
                names.add(" ".join(_tokens(english)))
    return names


@dataclass(frozen=True)
class HUSPreparedAnswer:
    """Scoped evidence and a deferred canonical presentation, with no provider I/O."""

    evidence: HUSAnswer
    render_reply: Callable[[], str]

    def materialize(self) -> HUSAnswer:
        return self.evidence.model_copy(update={'reply': self.render_reply()})


class HUSAnswerer:
    route_question = staticmethod(question_intent)
    course_fields = staticmethod(requested_course_fields)
    select_evidence = staticmethod(supported_hits)

    def combined_course_field(self, request: HUSQuestion, dataset: str | None,
                              question: str, code: str | None) -> str | None:
        """Standalone answers retain the one-field policy."""
        return None

    def __init__(self, data: HUSRAGData, *, asset_root=None, retriever=None, answer_policy='legacy',
                 evidence_min_coverage: float = 1.0):
        if answer_policy not in {'legacy', 'focused', 'grounded_rag'}:
            raise ValueError('Unknown answer policy')
        if not 0.0 < evidence_min_coverage <= 1.0:
            raise ValueError('evidence_min_coverage must be in (0, 1]')
        self.answer_policy = answer_policy
        self.evidence_min_coverage = evidence_min_coverage
        self.data = data
        self.citation_resolver = CitationResolver(data, **({"asset_root": asset_root} if asset_root is not None else {}))
        self.retriever = HUSRAGRetriever(data) if retriever is None else retriever
        self.programs = data.program_scopes()

    def answer(self, request: HUSQuestion) -> HUSAnswer:
        return self.prepare_evidence(request).materialize()

    def prepare_evidence(self, request: HUSQuestion, *, study_overview: bool = False) -> HUSPreparedAnswer:
        """Select checked sources before constructing extractive F1/F3 prose."""
        selected = self._answer(request, study_overview=study_overview)
        if isinstance(selected, HUSPreparedAnswer):
            answer, render = selected.evidence, selected.render_reply
        else:
            answer, render = selected, lambda: selected.reply
        identity = self.data.release_identity
        evidence = answer.model_copy(update={"release_id": identity["release_id"],
                                            "release_sha256": identity["release_sha256"],
                                            "generated_reference_allowed": request.allow_generated_reference})
        return HUSPreparedAnswer(evidence, render)

    def _f2_course_matches(self, request: HUSQuestion, text: str, courses: tuple[F2Course, ...], *,
                           include_codes: bool = False) -> _F2CourseMatch:
        if request.version is None:
            return _F2CourseMatch(set(), False, text)
        scope = (request.major, request.version)
        scopes = {scope}
        if include_codes or _has(text, *_F2_COURSE_ABBREVIATIONS.values()):
            scopes.update(self.programs.values())
        spans: dict[tuple[int, int], set[str]] = defaultdict(set)
        codes: set[str] = set()
        non_course_spans = [
            match.span() for phrase in _F2_NON_COURSE_PHRASES if _has(text, phrase)
            for match in re.finditer(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", text)
        ]
        for major, version in scopes:
            in_scope = (major, version) == scope
            for course in courses if in_scope else self.data.f2_courses(major=major, version=version):
                for name in _f2_course_names(course):
                    if name and _has(text, name):
                        for match in re.finditer(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text):
                            candidates = spans[match.span()]
                            if in_scope:
                                candidates.add(course.course_code)
                if in_scope and include_codes and (course.course_code == request.course_code
                                                    or _has(text, course.course_code.lower())):
                    codes.add(course.course_code)
        # A longer name, major or field phrase can contain a short course name.
        # A foreign-only mention can block a match but cannot supply a code.
        residual = list(text)
        foreign_title = False
        containing_spans = [*spans, *non_course_spans]
        for (start, end), candidates in spans.items():
            if any(a <= start and end <= b and (a, b) != (start, end) for a, b in containing_spans):
                continue
            foreign_title |= not candidates
            codes.update(candidates)
            residual[start:end] = " " * (end - start)
        return _F2CourseMatch(codes, foreign_title, " ".join("".join(residual).split()))

    def scoped_f2_match(
        self, request: HUSQuestion, courses: tuple[F2Course, ...] | None = None,
    ) -> tuple[tuple[str, ...], _F2CourseMatch | None]:
        """Resolve supplemental F2 phrasing against the selected curriculum."""
        if not request.version:
            return (), None
        fields = scoped_f2_fields(request.question)
        if not fields:
            return (), None
        if courses is None:
            courses = self.data.f2_courses(major=request.major, version=request.version)
        return fields, self._f2_course_matches(request, scoped_f2_text(request.question), courses, include_codes=True)

    def _answer(self, request: HUSQuestion, *, study_overview: bool = False) -> HUSAnswer | HUSPreparedAnswer:
        if request.source_id and self.answer_policy not in {'focused', 'grounded_rag'}:
            return self._missing(request, None, 'Chọn nguồn cụ thể cần chế độ trả lời focused.', clarify=True)
        dataset, field = self.route_question(request.question)
        if self.answer_policy == 'focused' and dataset is None:
            from app.hus.focused import focused_content_request

            if focused_content_request(request.question):
                dataset, field = 'f3', 'content'
        # Request hints never authorize actions outside the standalone Q&A scope.
        if out_of_scope(request.question):
            return self._missing(request, dataset, "Phạm vi hỏi đáp không hỗ trợ xếp hạng, chọn môn hoặc thao tác bên ngoài.",
                                 diagnostic_code='unsupported_operation')
        dataset = dataset if request.dataset == "auto" else request.dataset
        field = request.field or field
        if dataset in {None, "f2"} and not scoped_f2_text(request.question):
            return self._missing(request, dataset, "Chưa có dữ kiện học phần nào được yêu cầu.",
                                 diagnostic_code="unsupported_operation")
        text = " ".join(_tokens(request.question))
        editions = {f"qd{number} {year}" for number, year in
                    re.findall(r"\b(?:qd\s*|quyet dinh\s+)(\d{3,6})\s+(\d{4})\b", text)}
        if editions and (len(editions) > 1 or
                         (request.version and editions != {" ".join(_tokens(request.version))})):
            return self._missing(request, dataset, "Phiên bản trong câu hỏi không khớp phiên bản đã chọn.", diagnostic_code='scope_conflict')
        codes = {t.upper() for t in _tokens(request.question) if COURSE_CODE.fullmatch(t)}
        pair = (prerequisite_pair(request.question) if dataset == 'f2' and field == 'prerequisites'
                and not request.group_key else None)
        if pair and (pair[0] == pair[1] or request.course_code not in {None, pair[0]}):
            return self._missing(request, "f2", "Cần phân biệt mã môn chính và mã môn tiên quyết.",
                                 clarify=True, diagnostic_code='unsupported_operation')
        if not pair and (len(codes) > 1 or (codes and request.course_code and request.course_code not in codes)):
            return self._missing(request, dataset, "Cần một mã học phần thống nhất cho mỗi câu hỏi.",
                                 clarify=True, diagnostic_code='unsupported_operation')
        code = pair[0] if pair else request.course_code or next(iter(codes), None)
        courses = self.data.f2_courses(major=request.major, version=request.version) if request.version else ()
        scoped_fields, scoped_match = self.scoped_f2_match(request, courses)
        scoped_codes = scoped_match.codes if scoped_match else set()
        program_fields = requested_program_fields(request.question)
        program_request = bool(program_fields or request.group_key or request.field in PROGRAM_FIELDS)
        name_match = scoped_match
        if name_match is None and dataset == "f2" and request.version and not program_request:
            name_match = self._f2_course_matches(request, requested_text(request.question), courses)
        if scoped_match and scoped_match.foreign_title:
            return self._missing(request, dataset, "Tên học phần không khớp ngành và phiên bản đã chọn.",
                                 diagnostic_code="scope_conflict")
        if scoped_codes and not program_request and request.dataset in {"auto", "f2"}:
            dataset, field = "f2", request.field or scoped_fields[0]
        if request.version and (dataset == 'f2' or (dataset is None and code)):
            program = self.data.get_f2_program(major=request.major, version=request.version)
            variants = requested_program_variants(request.question)
            selected = request.program_variant
            if program and ((selected and selected != program['scope']['program_variant'])
                    or (variants and variants != {program['scope']['program_variant']})):
                return self._missing(request, dataset, 'Hệ trong câu hỏi/phạm vi đã chọn không khớp '
                                     'chương trình của ngành và phiên bản đang tra cứu.',
                                     diagnostic_code='scope_conflict')
            if scoped_codes and program:
                cohorts = {int(year) for year in re.findall(
                    r"\b(?:khoa(?: tuyen sinh)?|cohort) (?:nam )?(\d{4})\b", text)}
                if cohorts and cohorts != {program['scope']['cohort_year']}:
                    return self._missing(request, dataset, "Khóa trong câu hỏi không khớp chương trình đã chọn.",
                                         diagnostic_code="scope_conflict")
        # Consume longer names first: Toan hoc va Tin hoc is not a second Math major.
        major_text = name_match.text_without_titles if name_match else text
        named, mentioned = f" {major_text} ", set()
        aliases = sorted(((name, major) for major, names in MAJOR_NAMES.items() for name in names),
                         key=lambda item: (item[0].startswith("nganh "), -len(item[0])))
        for name, major in aliases:
            if f" {name} " in named:
                mentioned.add(major)
                named = named.replace(f" {name} ", " ")
        if mentioned and mentioned != {request.major}:
            target = next(iter(mentioned)) if len(mentioned) == 1 else None
            reason = (f"Bạn đang chọn {MAJOR_LABELS[request.major]} nhưng câu hỏi nhắc đến "
                      f"{MAJOR_LABELS[target]}. Hãy chọn {MAJOR_LABELS[target]} ở ô ngành rồi hỏi lại."
                      if target else 'Câu hỏi nhắc đến nhiều ngành. Hãy chọn và hỏi một ngành mỗi lượt.')
            return self._missing(request, dataset, reason, diagnostic_code='scope_conflict', suggested_major=target)
        if unsupported_request(request.question):
            return self._missing(request, dataset, "Chưa có bằng chứng phù hợp về nội dung hoặc thời điểm được hỏi.")
        if guidance := study_guidance_request(request.question):
            if request.dataset == 'auto' and not (request.field or program_request or request.source_id):
                return self._study_guidance(request, code, *guidance)
        if dataset in {None, 'f3'} and request.dataset == 'auto' and request.field is None and request.version and not (
                request.course_code or request.group_key or request.program_variant or request.source_id):
            short = self._short_course_answer(request)
            if short is not None:
                return short
        if request.dataset == 'auto' and request.field is None and ambiguous_major_request(request.question):
            return self._missing(request, 'f1',
                'Bạn muốn hỏi giới thiệu/mục tiêu ngành, định hướng nghề nghiệp hay danh mục môn trong chương trình? '
                'Nếu hỏi một môn, hãy ghi tên đầy đủ hoặc mã môn.', clarify=True)
        major_intro = re.match(r"(?:(?:hay|xin|vui long) )*(?:gioi thieu|tong quan) (?:ve )?nganh\b",
                               major_text)
        if scoped_codes and (program_request or major_intro):
            return self._missing(request, "f2", "Cần hỏi dữ kiện chương trình hoặc học phần riêng từng lượt.",
                                 clarify=True, diagnostic_code="unsupported_operation")
        scoped_courses = courses
        alias_matches, alias_tokens, fuzzy_matches = (
            match_scoped_courses_detailed(
                request.question,
                courses,
                major_aliases=MAJOR_NAMES,
                field_terms=COURSE_FIELD_TERMS,
            )
            if (courses and dataset != "f2")
            else (set(), set(), set())
        )
        if request.dataset == "auto" and request.field is None and (code or alias_matches):
            if dataset == "f1" and field == "objectives" and not _has(
                requested_text(request.question), "muc tieu nganh", "muc tieu chuong trinh",
                "muc tieu dao tao cua nganh", "chuan dau ra cua nganh",
            ):
                dataset, field = "f3", "objectives"
            elif (dataset is None and not _verified_requested(request.question)
                    and course_overview_requested(requested_text(request.question))):
                dataset, field, _ = semantic_question_intent(
                    request.question, has_course=True, threshold=0.52,
                )
                if dataset is None:
                    dataset, field = "f3", "content"
        if dataset == "f2" and program_fields and request.field and field not in program_fields:
            return self._missing(request, "f2", "Loại dữ kiện đã chọn không khớp câu hỏi cấp chương trình/nhóm.", clarify=True)
        if code and dataset == "f2" and program_total_request(request.question):
            return self._missing(request, "f2", "Cần hỏi tổng chương trình hoặc dữ kiện một môn riêng.", clarify=True)
        if dataset == "f2" and (field in PROGRAM_FIELDS or request.group_key is not None):
            return self._program(request, code, field)
        if dataset in {"f2", "f3"} and request.version:
            # Full names, scoped aliases, and title-prefix fuzzy matches are
            # scoped to this exact major/version; ambiguous matches require clarification.
            matches = alias_matches
            if dataset == "f2":
                match = name_match or self._f2_course_matches(request, requested_text(request.question), courses)
                if match.foreign_title:
                    return self._missing(request, dataset, "Tên học phần không khớp ngành và phiên bản đã chọn.",
                                         diagnostic_code="scope_conflict")
                alias_matches, alias_tokens, fuzzy_matches = match_scoped_courses_detailed(
                    match.text_without_titles, courses, major_aliases=MAJOR_NAMES, field_terms=COURSE_FIELD_TERMS,
                )
                matches = match.codes | alias_matches
            if code and matches and code not in matches:
                return self._missing(request, dataset, "Tên và mã học phần không khớp; cần làm rõ môn được hỏi.", clarify=True)
            if len(matches) > 1:
                explicit_matches = matches - fuzzy_matches
                if not code and len(fuzzy_matches) > 1 and not explicit_matches:
                    names = ", ".join(
                        course.course["course_name"] for course in scoped_courses
                        if course.course_code in fuzzy_matches
                    )
                    return self._missing(
                        request,
                        dataset,
                        f"Có nhiều học phần khớp với tên bạn nêu ({names}); cần mã môn để trả lời đúng.",
                        clarify=True,
                    )
                return self._missing(request, dataset, "Tên học phần chưa xác định duy nhất; cần mã môn.", clarify=True)
            code = code or next(iter(matches), None)
        routing_question = self._content_topic_question(request, code)
        if routing_question != request.question and not scoped_codes:
            topic_dataset, topic_field = self.route_question(routing_question)
            dataset = topic_dataset if request.dataset == 'auto' else request.dataset
            field = request.field or topic_field
        course_fields = set(self.course_fields(routing_question)) if dataset in {"f2", "f3"} else set()
        if scoped_codes:
            course_fields.update(scoped_fields)
        combined_field = self.combined_course_field(request, dataset, routing_question, code)
        if combined_field:
            field = combined_field
        # Both fields use the same source rows. Other combinations still need clarification.
        if dataset == "f2" and request.field is None and (
                course_fields == {"credits", "prerequisites"} or combined_field == "credits_and_prerequisites"):
            return self._f2(request, code, "credits_and_prerequisites")
        if field == 'credits_and_prerequisites':
            return self._missing(request, dataset, 'Trường dữ liệu kết hợp cần một câu hỏi tín chỉ và tiên quyết phù hợp.')
        if dataset in {"f2", "f3"} and len(course_fields) > 1:
            if _verified_requested(request.question):
                return self._missing(request, dataset, "Chưa có thông tin đã xác minh cho yêu cầu chính thức/hiện hành.")
            return self._missing(request, dataset,
                                 "Mỗi lượt hỏi một loại thông tin của một môn. Bạn muốn hỏi tên, tín chỉ, "
                                 "tiên quyết, số giờ, nội dung, mục tiêu hay gợi ý đánh giá?", clarify=True,
                                 diagnostic_code='unsupported_operation')
        if scoped_codes and (request.dataset == "f3" or (request.field and request.field not in course_fields)):
            return self._missing(request, dataset, "Loại dữ kiện đã chọn không khớp câu hỏi học phần.", clarify=True)
        if dataset == "f2":
            if field is None and not _has(text, "thong tin", "la mon gi", "la gi"):
                return self._missing(request, dataset, "Chưa xác định được trường dữ kiện được hỏi.", diagnostic_code='routing_unknown')
            return self._f2(request, code, field or "course_info", related_code=pair[1] if pair else None)
        if dataset not in {"f1", "f3"}:
            count = _has(text, 'nganh', 'chuong trinh', 'ctdt') and _has(
                text, 'bao nhieu mon', 'so mon hoc', 'so hoc phan', 'dem mon', 'dem hoc phan')
            return self._missing(request, None,
                'Hiện chưa hỗ trợ đếm môn trong chương trình; đây không phải lỗi Gemini hoặc thiếu lượt gọi.' if count
                else 'Chưa hiểu loại thông tin bạn muốn hỏi. Hãy nêu rõ ngành/môn và nội dung cần biết.',
                diagnostic_code='unsupported_operation' if count else 'routing_unknown')
        if _verified_requested(request.question) or field == "official_assessment":
            return self._missing(request, dataset, "Chưa có thông tin đã xác minh cho yêu cầu chính thức/hiện hành."
                                 + (" F3 hiện có là nội dung tham khảo do AI sinh." if dataset == "f3" else ""))
        if dataset == "f3" and not code:
            return self._missing(request, dataset, "Cần mã học phần để tránh nhầm nội dung giữa các môn.", clarify=True)
        if dataset == "f3":
            if request.version and self.data.get_f2_course(code, major=request.major, version=request.version) is None:
                return self._missing(request, dataset, "Không có môn này trong ngành và phiên bản đã chọn.")
            if not request.allow_generated_reference:
                return self._missing(request, dataset, "Cần bật cho phép kiến thức AI tham khảo để dùng dữ liệu F3 AI sinh.",
                                     clarify=True, diagnostic_code='permission_required')
        allowed = {"introduction", "careers", "further_study", "objectives"} if dataset == "f1" else {
            "content", "objectives", "suggested_assessment"}
        if field not in allowed:
            return self._missing(request, dataset, "Chưa xác định được loại thông tin phù hợp trong dữ liệu.")
        variant = request.program_variant
        if dataset == 'f1':
            variants = requested_program_variants(request.question)
            enumeration = (field == 'introduction' and variant is None
                           and variant_enumeration_requested(request.question))
            if not enumeration and (len(variants) > 1 or (variants and variant and variant not in variants)):
                return self._missing(request, dataset, "Cần một hệ đào tạo thống nhất giữa câu hỏi và phạm vi đã chọn.",
                                     clarify=True)
            if not enumeration:
                variant = next(iter(variants), variant)
        query = request.question
        focus, selected_source = None, None
        if self.answer_policy == 'focused' or (self.answer_policy == 'grounded_rag' and request.source_id):
            from app.hus.focused import focus_request, resolve_sources

            inventory = self.data.chunks(dataset, major=request.major, version=request.version,
                course_code=code, field=field, program_variant=variant,
                allow_generated=request.allow_generated_reference)
            selection = resolve_sources(inventory, request, variant, self._source_format_supported)
            if selection.choices:
                answer = self._missing(request, dataset,
                    'Có nhiều nguồn/phiên bản/hệ phù hợp. Hãy chọn một nguồn để tránh trộn thông tin.', clarify=True)
                return answer.model_copy(update={'source_choices': list(selection.choices)})
            if not selection.chunks:
                if field == 'suggested_assessment' and not inventory:
                    return self._missing(request, dataset, ASSESSMENT_NOT_FOUND, diagnostic_code='retrieval_empty')
                return self._missing(request, dataset, 'Không có nguồn đúng phiên bản/hệ/nguồn đã chọn.')
            selected_source = selection.chunks
            focus = focus_request(request, selected_source, field)
            if not focus.valid:
                return self._missing(request, dataset, 'Chưa đủ bằng chứng cho mọi ý hoặc điều kiện được hỏi.',
                                     diagnostic_code='evidence_rejected')
            query = focus.guard_question
            if focus.related_only:
                query += ' quá khớp điều chuẩn ghi nhớ nhiễu'
        if dataset == 'f1' and field == 'objectives' and training_purpose_requested(query):
            query += ' nhằm mục tiêu chung'
        selection_options = {}
        search_version, search_variant = request.version, variant
        if selected_source is not None:
            selection_options['parent_ids'] = tuple(c.chunk_id for c in selected_source)
            search_version = selected_source[0].version
            search_variant = selected_source[0].metadata.get('program_variant')
        hits = self.retriever.search(query, dataset=dataset, major=request.major,
                                     version=search_version, course_code=code, field=field,
                                     program_variant=search_variant, top_k=5,
                                     allow_generated=request.allow_generated_reference, **selection_options)
        if not hits and alias_tokens and code and selected_source is None:
            hits = self.retriever.search(f"{query} {code}", dataset=dataset, major=request.major,
                version=search_version, course_code=code, field=field, program_variant=search_variant,
                allow_generated=request.allow_generated_reference, top_k=5)
        retrieved_any = bool(hits)
        if selected_source is not None:
            canonical = {c.chunk_id: c for c in selected_source}
            if any(h.chunk.chunk_id not in canonical or h.chunk != canonical[h.chunk.chunk_id] for h in hits):
                raise RAGDataError('Retriever changed the selected canonical source')
        def source_catalog():
            if selected_source is not None:
                return selected_source
            return self.data.chunks(dataset, major=request.major, version=request.version,
                course_code=code, field=field, program_variant=variant,
                allow_generated=request.allow_generated_reference)

        if focus and focus.whole:
            from app.hus.retrieval import RetrievalHit

            hits = tuple(RetrievalHit(c, 0.0, ()) for c in selected_source)
        guard_question = focus.guard_question if focus else request.question
        evidence_options = {
            'aliases': MAJOR_NAMES,
            'codes': codes | ({code} if code else set()),
            'format_supported': self._source_format_supported,
            'source_catalog': source_catalog,
            'extra_neutral': alias_tokens,
            # Only F1 program-level prose may use a relaxed coverage threshold.
            'min_specific_coverage': self.evidence_min_coverage if dataset == 'f1' else 1.0,
        }
        if focus and focus.topics:
            from app.hus.focused import select_focus_hits

            hits = select_focus_hits(hits, focus)
        else:
            hits = self.select_evidence(guard_question, hits, **evidence_options)
        if not hits:
            if field == 'suggested_assessment' and not retrieved_any:
                return self._missing(request, dataset, ASSESSMENT_NOT_FOUND, diagnostic_code='retrieval_empty')
            return self._missing(request, dataset,
                'Đã tìm thấy đoạn liên quan nhưng chưa đủ căn cứ cho đúng yêu cầu/điều kiện trong câu hỏi. Hãy làm rõ ý cần hỏi.'
                if retrieved_any else 'Chưa tìm thấy đoạn dữ liệu phù hợp. Hãy kiểm tra tên/mã môn hoặc hỏi cụ thể hơn.',
                diagnostic_code='evidence_rejected' if retrieved_any else 'retrieval_empty')
        if study_overview and dataset == 'f3' and field == 'content' and not (focus and focus.topics):
            # The overview lists the topics without repeating every unit's details.
            overview = next((hit for hit in hits
                             if 'unit_index' in hit.chunk.metadata
                             and hit.chunk.metadata['unit_index'] is None
                             and hit.chunk.metadata.get('locator', {}).get('start_char') == 0), None)
            if overview is not None and self.select_evidence(guard_question, (overview,), **evidence_options):
                hits = (overview,)
        citations, warnings = [], []
        for i, hit in enumerate(hits, 1):
            chunk, meta = hit.chunk, hit.chunk.metadata
            citations.append(self.citation_resolver.chunk(chunk, hit.quote, i, quote_span=hit.quote_span))
            if dataset == "f3":
                warnings.append(meta["warning"])
            elif meta["review_status"] == "include_markdown":
                warnings.append("Nguồn được duyệt trên Markdown; chưa đối chiếu PDF/DOCX gốc.")
        warnings = list(dict.fromkeys(warnings))
        if dataset == "f1":
            warnings.append("Chỉ mô tả theo nguồn đã lưu; chưa xác minh hiệu lực hiện tại.")
        focus_plan = None
        if focus is not None:
            from app.hus.focused import build_plan

            focus_plan = build_plan(request, hits, focus, self.data.release_identity)
        def render_reply():
            if focus_plan is not None:
                from app.hus.focused import render_plan

                return '\n\n'.join([*warnings, render_plan(focus_plan),
                    *(citation_line(c) for c in citations)])
            excerpts = []
            for hit, citation in zip(hits, citations, strict=True):
                source = citation_line(citation) + f"; phiên bản: {hit.chunk.version}"
                if hit.chunk.metadata.get('program_variant'):
                    source += f"; hệ: {hit.chunk.metadata['program_variant']}"
                excerpts.append(f"[{citation.citation_id}] {citation.quote}\n{source}")
            return '\n\n'.join(warnings + excerpts)

        evidence = HUSAnswer(reply='', status="answered", dataset=dataset, major=request.major,
                             version=request.version, citations=citations, warnings=warnings, focus_plan=focus_plan)
        return HUSPreparedAnswer(evidence, render_reply)

    def _matched_courses_with_aliases(self, request: HUSQuestion) -> tuple[set[str], set[str]]:
        """Match exact scoped course names and abbreviations longest-first alongside major aliases."""
        if not request.version:
            return set(), set()
        return match_scoped_courses(
            request.question,
            self.data.f2_courses(major=request.major, version=request.version),
            major_aliases=MAJOR_NAMES,
            field_terms=COURSE_FIELD_TERMS,
        )

    def _matched_fuzzy_courses(self, request: HUSQuestion) -> set[str]:
        """Return only title-prefix (fuzzy) matches so ambiguity can be surfaced."""
        if not request.version:
            return set()
        return match_fuzzy_courses(
            request.question,
            self.data.f2_courses(major=request.major, version=request.version),
            major_aliases=MAJOR_NAMES,
            field_terms=COURSE_FIELD_TERMS,
        )

    def _matched_course_codes(self, request: HUSQuestion) -> set[str]:
        """Match exact scoped course names and abbreviations longest-first alongside major aliases."""
        return self._matched_courses_with_aliases(request)[0]

    def _study_guidance(self, request: HUSQuestion, code: str | None,
                        kind: str, subject: str) -> HUSAnswer:
        use_ai = request.allow_generated_reference
        dataset = 'f2' if kind == 'difficulty' and not use_ai else 'f3'
        if not request.version:
            return self._missing(request, dataset, 'Hãy chọn phiên bản chương trình để tra đúng học phần.',
                                 clarify=True)
        if request.program_variant:
            program = self.data.get_f2_program(major=request.major, version=request.version)
            if not program or request.program_variant != program['scope']['program_variant']:
                return self._missing(request, dataset, 'Hệ đã chọn không khớp chương trình của học phần.',
                                     diagnostic_code='scope_conflict')
        courses = self.data.f2_courses(major=request.major, version=request.version)
        subjects = {subject, *(subject.removeprefix(prefix) for prefix in ('mon ', 'mon hoc ', 'hoc phan '))}
        matches = [course for course in courses
                   if course.course_code.lower() in subjects or subjects & _f2_course_names(course)]
        if len(matches) != 1 or (code is not None and code != matches[0].course_code):
            return self._missing(request, dataset, 'Hãy ghi mã hoặc tên học phần trong phạm vi đang chọn.',
                                 clarify=True)
        course, = matches
        if dataset == 'f2':
            answer = self._f2(request, course.course_code, 'course_info')
            if answer.status != 'answered':
                return answer
            limit = 'Từ số tín chỉ, chưa thể kết luận môn dễ hay khó.'
            return answer.model_copy(update={'reply': answer.reply + '\n\n' + limit})
        if not use_ai:
            return self._missing(request, dataset, 'Bật cho phép kiến thức AI tham khảo để xem gợi ý bắt đầu học.',
                                 clarify=True, diagnostic_code='permission_required')
        chunks = self.data.chunks('f3', major=request.major, version=request.version, course_code=course.course_code,
                                  field='content', program_variant=request.program_variant, allow_generated=True)
        overview = [chunk for chunk in chunks if chunk.metadata.get('content_origin') == 'generated'
                    and chunk.metadata.get('locator', {}).get('start_char') == 0
                    and _body(chunk).startswith('Tổng quan tham khảo:')]
        if len(overview) != 1:
            return self._missing(request, dataset, 'Chưa có phần tổng quan thích hợp cho học phần đã chọn.',
                                 diagnostic_code='retrieval_empty')
        chunk, = overview
        quote = _body(chunk)
        if kind == 'difficulty':
            lead = 'Độ khó tùy vào nền tảng của bạn. Hồ sơ này mô tả chủ đề học và chưa có thang đo độ khó.'
        else:
            _, _, topics = quote.partition('Các chủ đề tham khảo:\n')
            topic = next((line[2:].strip() for line in topics.splitlines() if line.startswith('- ')), None)
            lead = (f'Bạn có thể bắt đầu với “{topic}”, chủ đề đầu tiên trong hồ sơ tham khảo.' if topic
                    else 'Bạn có thể bắt đầu với phần tổng quan trong hồ sơ tham khảo.')
        citation = self.citation_resolver.chunk(chunk, quote, 1)
        warnings = [chunk.metadata['warning'], lead]
        reply = '\n\n'.join([*warnings, f'[1] {quote}', citation_line(citation)])
        return HUSAnswer(reply=reply, status='answered', dataset='f3', major=request.major,
                         version=request.version, citations=[citation], warnings=warnings)

    def _content_topic_question(self, request: HUSQuestion, code: str | None) -> str:
        """A known unit title is data; leave any additional request intact."""
        if (not code or not request.allow_generated_reference
                or not _has(requested_text(request.question), 'noi dung', 'chu de')):
            return request.question
        question = request.question
        for chunk in self.data.chunks('f3', major=request.major, version=request.version,
                                      course_code=code, field='content', allow_generated=True):
            if type(chunk.metadata.get('unit_index')) is not int:
                continue
            title = _body(chunk).splitlines()[0].strip()
            if title:
                question = re.sub(r'(?<!\w)' + re.escape(title) + r'(?!\w)',
                                  'chủ đề đã chọn', question, flags=re.IGNORECASE)
        return question

    def _source_format_supported(self, hit, kind: str) -> bool:
        """Source selectors require available resolver evidence, not a filename."""
        meta = hit.chunk.metadata
        locator = meta.get('locator')
        if not meta.get('document_id') or not isinstance(locator, dict) or not locator.get('evidence_path'):
            return False
        citation = self.citation_resolver.chunk(hit.chunk, _body(hit.chunk), 1)
        if (citation.availability != 'available' or citation.source_id != meta['document_id']
                or not citation.document_sha256):
            return False
        if kind == 'pdf':
            return (citation.evidence_kind == 'pdf' and citation.media_type == 'application/pdf'
                    and citation.pdf_page is not None and bool(citation.pdf_pages))
        return (kind == 'docx' and citation.evidence_kind == 'file'
                and citation.media_type == 'application/vnd.openxmlformats-officedocument.wordprocessingml.document')

    def _short_course_answer(self, request: HUSQuestion) -> HUSAnswer | None:
        subject = re.sub(r'^(?:mon|hoc phan) ', '', requested_text(request.question))
        vague = re.search(r' sao(?: nhi)?$', subject)
        if vague:
            subject = subject[:vague.start()]
        matches = [course for course in self.data.f2_courses(major=request.major, version=request.version)
                   if subject == course.course_code.lower() or subject in _f2_course_names(course)]
        if len(matches) != 1:
            return None
        course, = matches
        if vague:
            return self._missing(request, None, f"Về môn {course.course['course_name']}, bạn muốn hỏi "
                                 "nội dung, tín chỉ hay môn tiên quyết?", clarify=True,
                                 suggested_course_code=course.course_code)
        return self._f2(request, course.course_code, 'course_info')

    @staticmethod
    def _missing(request, dataset, reason, *, clarify=False, diagnostic_code=None, suggested_major=None,
                 suggested_course_code=None):
        return HUSAnswer(reply="Chưa có thông tin đủ căn cứ để trả lời. " + reason,
                         status="needs_clarification" if clarify else "no_information",
                         dataset=dataset, major=request.major, version=request.version,
                         diagnostic=HUSDiagnostic(code=diagnostic_code or (
                             'clarification_required' if clarify else 'evidence_unavailable'),
                             suggested_major=suggested_major, suggested_course_code=suggested_course_code))

    def _program(self, request: HUSQuestion, code: str | None, field: str) -> HUSAnswer:
        if _verified_requested(request.question):
            return self._missing(request, "f2", "Bản chép chương trình chưa xác nhận hiệu lực hiện hành hoặc chứng nhận của trường.")
        if code or field not in PROGRAM_FIELDS:
            return self._missing(request, "f2", "Cần chọn hỏi cấp chương trình/nhóm hoặc cấp môn riêng.", clarify=True)
        requested_fields = requested_program_fields(request.question)
        text = requested_text(request.question)
        if (
            not requested_fields
            and field == "program_groups"
            and _has(text, "khung chuong trinh", "khung dao tao")
            and _has(text, "khoi", "nhom", "cau truc", "phan bo", "chia thanh")
        ):
            requested_fields = ("program_groups",)
        if ((not requested_fields and field not in CATALOG_FIELDS) or len(requested_fields) > 1
                or (requested_fields and field not in requested_fields)
                or (field not in CATALOG_FIELDS and set(requested_course_fields(request.question)) - {"credits"})
                or _has(text, *CAREER_TERMS, "hoc tiep", "sau dai hoc",
                        "gioi thieu", "tong quan", "nen tang", "lich su hinh thanh")
                or (field == "program_credits" and _has(text.replace("ma mon", ""), "mon", "hoc phan"))):
            return self._missing(request, "f2", "Mỗi lượt hỏi một loại thông tin: tổng tín chỉ hoặc các nhóm kiến thức.", clarify=True)
        if not request.version:
            return self._missing(request, "f2", "Cần phiên bản chương trình; không cần mã môn cho câu hỏi cấp chương trình.", clarify=True)
        program = self.data.get_f2_program(major=request.major, version=request.version)
        if program is None or (request.program_variant and program["scope"]["program_variant"] != request.program_variant):
            return self._missing(request, "f2", "Không có chương trình đúng ngành/phiên bản/hệ đã chọn.")
        if field == "program_credits" and self._matched_course_codes(request):
            return self._missing(request, "f2", "Cần hỏi tổng chương trình hoặc số tín chỉ một môn riêng.", clarify=True)
        variants = {variant for variant, terms in {"standard": ("he chuan", "chuong trinh chuan"),
                    "talent": ("tai nang",), "advanced": ("tien tien",), "high_quality": ("chat luong cao",)}.items()
                    if _has(text, *terms)}
        if variants and variants != {program["scope"]["program_variant"]}:
            return self._missing(request, "f2", "Hệ nêu trong câu hỏi không khớp chương trình đã chọn.")
        requested_years = requested_program_years(request.question)
        if requested_years:
            supported_years = set(re.findall(r"\b(?:19|20)\d{2}\b", request.version))
            if not supported_years:
                cohort_year = program["scope"].get("cohort_year")
                if cohort_year is not None:
                    supported_years.add(str(cohort_year))
            mismatched = requested_years - supported_years
            if mismatched:
                return self._missing(
                    request,
                    "f2",
                    f"Hệ thống hiện chỉ lưu khung chương trình phiên bản {request.version} "
                    f"cho ngành {MAJOR_LABELS[request.major]}, chưa có dữ liệu khung chương trình năm "
                    f"{', '.join(sorted(mismatched))}.",
                )
        keys = question_group_keys(request.question)
        if len(keys) > 1 or (keys and request.group_key and request.group_key not in keys):
            return self._missing(request, "f2", "Cần một mã nhóm thống nhất, giữ đủ mã nhóm con như V.2.1.", clarify=True)
        key = request.group_key or next(iter(keys), None)
        if field != "group_rules" and key:
            return self._missing(request, "f2", "Cần chọn tổng chương trình, danh sách nhóm hoặc quy định một nhóm riêng.", clarify=True)
        if field in CATALOG_FIELDS:
            from app.hus.program_catalog import catalog_answer

            return catalog_answer(self, request, program, field, MAJOR_NAMES)
        warnings = [f"Trạng thái review: {program['catalog_review']['status']}; chưa xác minh hiệu lực hiện tại hoặc áp dụng cho từng sinh viên.",
                    "Chỉ mô tả theo nguồn; không kết luận đủ điều kiện tốt nghiệp hoặc đăng ký học phần."]
        if field == "program_credits":
            if program["credits_required"] is None:
                return self._missing(request, "f2", "Nguồn chưa ghi tổng tín chỉ yêu cầu của chương trình.")
            value = {"credits_required": program["credits_required"]}
            records, values = [program], [{**value, "note": program.get("source_note")}]
            rendered = f"Tổng tín chỉ yêu cầu theo chương trình: {value['credits_required']}."
            rendered += "\nGhi chú nguồn: " + (program.get("source_note") or "chưa ghi")
        else:
            records = list(self.data.f2_group_rules(major=request.major, version=request.version))
            if field == "group_rules":
                if not key:
                    return self._missing(request, "f2", "Cần mã nhóm, ví dụ II hoặc V.2.1; có thể hỏi danh sách các nhóm trước.", clarify=True)
                records = [row for row in records if row["group_key"] == key]
            if not records:
                return self._missing(request, "f2", "Không có nhóm này trong ngành và phiên bản đã chọn.")
            values = [{k: row.get(k) for k in ("group_key", "group_title", "source_heading", "group_note",
                                             "min_credits_if_selected", "offered_credits")} for row in records]
            value = values[0] if field == "group_rules" else values
            rendered = "\n\n".join(
                render_program_group(row, i, overview=field == 'program_groups')
                for i, row in enumerate(values, 1))
            warnings.append("Các nhóm cha/con và số liệu khác nhau được giữ riêng; không cộng hoặc tự sửa số liệu.")
        citations = [self.citation_resolver.program_record(row, val, i)
                     for i, (row, val) in enumerate(zip(records, values, strict=True), 1)]
        facts = {"program_id": program["program_id"], "scope": program["scope"], "field": field, "value": value,
                 "review_status": program["catalog_review"]["status"], "catalog_review": program["catalog_review"]}
        if field == "group_rules" and group_course_list_requested(text):
            from app.hus.program_catalog import group_course_listing

            listing = group_course_listing(self, request, records[0], MAJOR_NAMES)
            if isinstance(listing, HUSAnswer):
                return listing
            courses, membership_citation, membership_text = listing
            if courses:
                value.update(course_count=len(courses), courses=courses)
                facts['courses'] = courses
                citations.append(membership_citation)
            rendered += '\n\n' + membership_text
        reply = "\n\n".join([f"{program['major_name']} ({request.version})", rendered] + warnings
                              + [citation_line(citation) for citation in citations])
        return HUSAnswer(reply=reply, status="answered", dataset="f2", major=request.major,
                         version=request.version, facts=facts, warnings=warnings, citations=citations)

    def _f2(self, request: HUSQuestion, code: str | None, field: str, *,
            related_code: str | None = None) -> HUSAnswer:
        if not code or not request.version:
            return self._missing(request, "f2", "Cần mã học phần và phiên bản chương trình.", clarify=True)
        course = self.data.get_f2_course(code, major=request.major, version=request.version)
        if course is None:
            return self._missing(request, "f2", "Không có môn này trong ngành và phiên bản đã chọn.")
        if (scoped_f2_has_unsupported_qualifier(request.question, field, course_names=_f2_course_names(course))
                or credit_count_negated(request.question)):
            return self._missing(request, "f2", "Chưa có dữ kiện cho điều kiện được hỏi.")
        if _verified_requested(request.question):
            if course.review_status == "verified":
                return self._missing(request, "f2", "Nguồn có sign-off cấp dự án; chưa có chứng cứ xác nhận hiện hành/chứng nhận của trường.")
            return self._missing(request, "f2", f"Nguồn hiện có mang trạng thái {course.review_status}; chưa xác minh học vụ.")
        languages = requested_name_languages(request.question) if field in {"name", "course_info"} else set()
        if len(languages) > 1:
            return self._missing(request, "f2", "Bạn muốn hỏi tên tiếng Việt hay tiếng Anh của học phần?",
                                 clarify=True)
        english = "anh" in languages
        if english and field != "name":
            return self._missing(request, "f2", "Hãy chọn trường tên học phần để tra tên tiếng Anh.", clarify=True)
        values = {
            "name": course.course.get("course_name"),
            "credits": [r.get("credits_in_source") for r in course.source_rows],
            "prerequisites": [r.get("prerequisite_source_text") for r in course.source_rows],
            "course_info": {k: course.course.get(k) for k in ("course_name", "credits")},
        }
        combined = field == "credits_and_prerequisites"
        includes_prerequisites = combined or field == "prerequisites"
        citations = []
        review_status = course.review_status
        if english or field == "hours":
            program = self.data.get_f2_program(major=request.major, version=request.version)
            scope = program["scope"] if program else None
            variants = requested_program_variants(request.question) | (
                {request.program_variant} if request.program_variant else set()
            )
            if (variants and (scope is None or variants != {scope["program_variant"]})
                    or (course.course_code, course.major, course.version) != (code, request.major, request.version)):
                return self._missing(request, "f2", "Trường dữ liệu không khớp phạm vi học phần được chọn.")
            selected = self.citation_resolver.course_metadata(course, "name_en" if english else "hours",
                                                              program_scope=scope)
            if selected is None:
                return self._missing(request, "f2", "Trường dữ liệu được hỏi chưa có thông tin nguồn.")
            value, citations = selected
            if any(citation.review_status != "verified" for citation in citations):
                review_status = "draft_unverified"
        else:
            lookup = "credits" if combined else field
            if lookup not in values or values[lookup] is None:
                return self._missing(request, "f2", "Trường dữ liệu được hỏi chưa có thông tin nguồn.")
            value = values[lookup]
        if combined or field == "credits":
            if any(v is None for v in value) or len(set(value)) != 1:
                return self._missing(request, "f2", "Số tín chỉ thiếu hoặc không thống nhất giữa các dòng nguồn.")
            value = value[0]
        facts = {"course_code": code, "course_name": course.course["course_name"], "field": field,
                 "value": value, "review_status": review_status,
                 "prerequisite_status": prerequisite_status(course),
                 "has_prerequisite_conflict": course.has_prerequisite_conflict,
                 "unresolved_prerequisites": list(course.unresolved_prerequisites)}
        if "catalog_review" in course.provenance:
            facts["catalog_review"] = course.provenance["catalog_review"]
        if combined:
            facts["credits"] = facts.pop("value")
            facts["prerequisites"] = values["prerequisites"]
        if not citations:
            citations = [self.citation_resolver.course_row(course, row, i, json.dumps(row, ensure_ascii=False))
                         for i, row in enumerate(course.source_rows, 1)]
        if includes_prerequisites:
            facts["prerequisite_groups"] = list(course.prerequisites)
            rendered = "\n".join(f"[{i}] {v if v else 'Dòng nguồn không ghi điều kiện tiên quyết'}"
                                 for i, v in enumerate(values["prerequisites"], 1))
            state_label = {"unknown": "Chưa rõ từ nguồn", "present": "Có ghi điều kiện trong nguồn",
                           "conflict": "Mâu thuẫn giữa các dòng nguồn", "unresolved": "Chưa giải quyết mã hoặc cách đọc điều kiện"}
            rendered = state_label[facts["prerequisite_status"]] + "\n" + rendered
            if related_code:
                relation = "unknown"
                if (facts["prerequisite_status"] == "present"
                        and self.data.get_f2_course(related_code, major=request.major, version=request.version)):
                    raw_codes = {token.upper() for row in values["prerequisites"]
                                 for token in _tokens(row or "") if COURSE_CODE.fullmatch(token)}
                    relation = "listed" if related_code in raw_codes else "not_listed"
                facts.update(related_course_code=related_code, prerequisite_relation=relation)
                lead = {"listed": f"Nguồn có ghi {related_code} trong dòng điều kiện của {code}.",
                        "not_listed": f"Dòng điều kiện của {code} không ghi {related_code}.",
                        "unknown": f"Chưa đủ căn cứ xác định quan hệ của {related_code} với {code}."}
                rendered = lead[relation] + "\n" + rendered
            prereq_codes = list(dict.fromkeys(
                token.upper() for v in values["prerequisites"] if v
                for token in _tokens(v) if COURSE_CODE.fullmatch(token) and token.upper() != code
            ))
            if prereq_codes:
                rendered += "\n\nHọc phần tương ứng trong chương trình đang chọn:\n" + "\n".join(
                    f"- {pcode} — {resolved.course['course_name']}"
                    if (resolved := self.data.get_f2_course(pcode, major=request.major, version=request.version)) is not None
                    and resolved.course_code == pcode
                    else f"- {pcode} — chưa có trong danh mục ngành/phiên bản đang chọn"
                    for pcode in prereq_codes
                )
        elif field == "course_info":
            rendered = f"Tên: {value['course_name']}; số tín chỉ: {value['credits']}"
        elif field == "hours":
            hours = (("lecture", "Lý thuyết"), ("practice", "Thực hành"), ("self_study", "Tự học"))
            rendered = ", ".join(f"{label}: {value[key]} giờ" if value.get(key) is not None
                                 else f"{label}: chưa ghi" for key, label in hours)
        else:
            rendered = str(value)
        if review_status == "verified":
            warnings = ["Trạng thái: verified theo sign-off cấp dự án đã ghi trong nguồn; không phải chứng nhận của trường."]
        else:
            warnings = [f"Trạng thái xác minh: {review_status}; dữ kiện chép từ nguồn, chưa xác minh học vụ."]
        if facts["prerequisite_status"] == "conflict":
            warnings.append("Có mâu thuẫn điều kiện tiên quyết giữa các dòng nguồn; chưa kết luận điều kiện đúng.")
        if course.unresolved_prerequisites:
            warnings.append("Mã tiên quyết chưa giải quyết: " + ", ".join(course.unresolved_prerequisites))
        if includes_prerequisites:
            if facts["prerequisite_status"] == "unknown":
                warnings.append('Chưa đủ căn cứ để kết luận “không có tiên quyết”: ô nguồn trống vẫn là chưa rõ.')
            elif facts["prerequisite_status"] == "unresolved":
                warnings.append("Điều kiện chưa giải quyết đầy đủ; giữ nguyên dòng nguồn, không suy diễn quan hệ tiên quyết.")
            warnings.append("Thông tin theo nguồn không kết luận bạn đủ điều kiện đăng ký học phần.")
        source_lines = [citation_line(c) for c in citations]
        labels = {"credits": "Số tín chỉ", "prerequisites": "Điều kiện tiên quyết theo dòng nguồn",
                  "name": "Tên học phần", "hours": "Số giờ theo nguồn", "course_info": "Thông tin học phần"}
        if combined:
            rendered = f"{labels['credits']}: {value}\n{labels['prerequisites']}: {rendered}"
        else:
            label = "Tên tiếng Anh" if english else labels[field]
            rendered = f"{label}: {rendered}"
        reply = "\n\n".join([f"{code} — {course.course['course_name']} ({request.version})\n{rendered}"]
                                + warnings + source_lines)
        return HUSAnswer(reply=reply, status="answered", dataset="f2", major=request.major,
                         version=request.version, facts=facts, citations=citations, warnings=warnings)

    def retrieve_context(self, request: HUSQuestion, *, top_k: int = 5) -> HUSRetrievalBundle:
        """Retrieve ranked Top-K evidence chunks alongside structured F2 facts and intent metadata."""
        if type(top_k) is not int or not 1 <= top_k <= 20:
            raise ValueError("top_k must be an integer between 1 and 20")

        norm_q = requested_text(request.question) or " ".join(_tokens(request.question))
        default_versions = {ver for maj, ver in self.programs.values() if maj == request.major}
        version = request.version or next(
            (ver for maj, ver in self.programs.values() if maj == request.major),
            None,
        )

        scoped_courses = self.data.f2_courses(major=request.major, version=version) if version else ()
        resolved_courses = resolve_course_details(
            request.question,
            scoped_courses,
            major_aliases=MAJOR_NAMES,
            field_terms=COURSE_FIELD_TERMS,
        )
        _, alias_tokens = match_scoped_courses(
            request.question,
            scoped_courses,
            major_aliases=MAJOR_NAMES,
            field_terms=COURSE_FIELD_TERMS,
        )
        if request.course_code:
            existing_codes = {item["course_code"] for item in resolved_courses}
            if request.course_code not in existing_codes and version:
                explicit_course = self.data.get_f2_course(
                    request.course_code, major=request.major, version=version
                )
                if explicit_course is not None:
                    resolved_courses.append(
                        {
                            "course_code": explicit_course.course_code,
                            "course_name": explicit_course.course["course_name"],
                            "match_type": "code",
                        }
                    )
                    resolved_courses.sort(key=lambda item: item["course_code"])

        if request.course_code and (
            not resolved_courses
            or (len(resolved_courses) == 1 and resolved_courses[0]["course_code"] == request.course_code)
        ):
            resolved_course_code = request.course_code
        elif len(resolved_courses) == 1:
            resolved_course_code = resolved_courses[0]["course_code"]
        else:
            resolved_course_code = None

        has_course = bool(resolved_course_code or resolved_courses)
        if out_of_scope(request.question):
            dataset, field, intent_source, intent_confidence = None, None, "none", 0.0
        elif request.dataset != "auto" or request.field is not None:
            rule_ds, rule_field = self.route_question(request.question)
            if request.dataset != "auto":
                dataset = request.dataset
                field = request.field or (rule_field if rule_ds == dataset else None)
            else:
                field = request.field
                if field in PROGRAM_FIELDS or field in {"credits", "prerequisites", "name", "hours", "course_info"}:
                    dataset = "f2"
                elif field in {"introduction", "careers", "further_study"}:
                    dataset = "f1"
                elif field in {"content", "suggested_assessment", "official_assessment"}:
                    dataset = "f3"
                elif field == "objectives":
                    dataset = "f3" if has_course else "f1"
                else:
                    dataset = rule_ds
            intent_source = "explicit"
            intent_confidence = 1.0
        else:
            rule_ds, rule_field = self.route_question(request.question)
            if (
                rule_ds == "f1"
                and rule_field == "objectives"
                and has_course
                and not _has(
                    norm_q,
                    "muc tieu nganh",
                    "muc tieu chuong trinh",
                    "muc tieu dao tao cua nganh",
                    "chuan dau ra cua nganh",
                )
            ):
                rule_ds, rule_field = "f3", "objectives"
            elif (
                not has_course
                and _has(norm_q, "khung chuong trinh", "khung dao tao")
                and _has(norm_q, "khoi", "nhom", "cau truc", "phan bo", "chia thanh")
                and not _has(norm_q, *CAREER_TERMS)
            ):
                rule_ds, rule_field = "f2", "program_groups"

            bare_intro_fallback = (
                rule_ds == "f1"
                and rule_field == "introduction"
                and not _has(norm_q, "gioi thieu", "tong quan", "nen tang", "lich su hinh thanh")
            )
            if rule_ds is not None and not bare_intro_fallback:
                dataset, field = rule_ds, rule_field
                intent_source = "rule"
                intent_confidence = 1.0
            else:
                sem_ds, sem_field, sem_score = semantic_question_intent(
                    request.question,
                    has_course=has_course,
                    threshold=0.38,
                )
                if sem_ds is not None:
                    dataset, field = sem_ds, sem_field
                    intent_source = "semantic"
                    intent_confidence = sem_score
                elif rule_ds is not None:
                    dataset, field = rule_ds, rule_field
                    intent_source = "rule"
                    intent_confidence = 1.0
                else:
                    dataset = "f3" if (resolved_course_code and request.allow_generated_reference) else "f1"
                    field = None
                    intent_source = "broad_fallback"
                    intent_confidence = round(sem_score, 4)

        structured_data: dict[str, Any] = {}
        if resolved_course_code and version:
            course = self.data.get_f2_course(resolved_course_code, major=request.major, version=version)
            if course is not None:
                credits_rows = [r.get("credits_in_source") for r in course.source_rows]
                credits_val = (
                    credits_rows[0]
                    if credits_rows and all(v is not None for v in credits_rows) and len(set(credits_rows)) == 1
                    else course.course.get("credits")
                )
                prereqs_named = []
                for p in course.prerequisites:
                    p_code = p.get("prerequisite_course_code") if isinstance(p, dict) else str(p)
                    if p_code:
                        p_course = self.data.get_f2_course(p_code, major=request.major, version=version)
                        p_name = p_course.course.get("course_name") if p_course else None
                        prereqs_named.append({"course_code": p_code, "course_name": p_name})

                dependent_courses = []
                for scoped_c in self.data.f2_courses(major=request.major, version=version):
                    for r in scoped_c.source_rows:
                        prereq_text = r.get("prerequisite_source_text") or ""
                        if course.course_code in prereq_text:
                            dependent_courses.append({
                                "course_code": scoped_c.course_code,
                                "course_name": scoped_c.course.get("course_name"),
                            })
                            break

                structured_data["course"] = {
                    "course_code": course.course_code,
                    "course_name": course.course.get("course_name"),
                    "credits": credits_val,
                    "hours": course.course_metadata.get("values", {}).get("hours"),
                    "prerequisites_raw": [r.get("prerequisite_source_text") for r in course.source_rows],
                    "prerequisite_groups": list(course.prerequisites),
                    "prerequisites_named": prereqs_named,
                    "prerequisite_status": prerequisite_status(course),
                    "dependent_courses": dependent_courses,
                    "review_status": course.review_status,
                }
        elif len(resolved_courses) > 1:
            structured_data["candidate_courses"] = resolved_courses

        if version and ((dataset == "f2" and field in PROGRAM_FIELDS) or resolved_course_code is None):
            program = self.data.get_f2_program(major=request.major, version=version)
            if program is not None:
                groups = list(self.data.f2_group_rules(major=request.major, version=version))
                group_keys = question_group_keys(request.question)
                if request.group_key:
                    group_keys = {request.group_key}
                filtered_groups = (
                    [g for g in groups if g.get("group_key") in group_keys]
                    if (field == "group_rules" and group_keys)
                    else groups
                )
                program_summary: dict[str, Any] = {
                    "program_id": program.get("program_id"),
                    "major_name": program.get("major_name"),
                    "version": version,
                    "credits_required": program.get("credits_required"),
                    "source_note": program.get("source_note"),
                    "review_status": program.get("catalog_review", {}).get("status"),
                }
                if field in {"program_groups", "group_rules"} or group_keys:
                    program_summary["group_rules"] = [
                        {
                            k: row.get(k)
                            for k in (
                                "group_key",
                                "group_title",
                                "source_heading",
                                "group_note",
                                "min_credits_if_selected",
                                "offered_credits",
                            )
                        }
                        for row in filtered_groups
                    ]
                structured_data["program"] = program_summary

        top_k_chunks: list[HUSRetrievedChunk] = []
        if intent_source != "none":
            if dataset == "f3" and request.allow_generated_reference:
                search_dataset = "f3"
                search_field = field if field in {"content", "objectives", "suggested_assessment"} else None
                chunk_version = version
                chunk_course = resolved_course_code
            elif dataset == "f1":
                search_dataset = "f1"
                search_field = field if field in {"introduction", "careers", "further_study", "objectives"} else None
                chunk_version = None if version in default_versions else version
                chunk_course = None
            elif resolved_course_code and request.allow_generated_reference:
                search_dataset = "f3"
                search_field = None
                chunk_version = version
                chunk_course = resolved_course_code
            else:
                search_dataset = "f1"
                search_field = None
                chunk_version = None if version in default_versions else version
                chunk_course = None

            search_query = (
                f"{request.question} {chunk_course}"
                if (chunk_course and alias_tokens)
                else request.question
            )
            retriever_top_k = top_k if isinstance(self.retriever, HUSRAGRetriever) else 5
            base_hits = self.retriever.search(
                search_query,
                dataset=search_dataset,
                major=request.major,
                version=chunk_version,
                course_code=chunk_course,
                field=search_field,
                program_variant=request.program_variant,
                top_k=retriever_top_k,
                allow_generated=request.allow_generated_reference,
            )
            primary_candidates = self.data.chunks(
                search_dataset,
                major=request.major,
                version=chunk_version,
                course_code=chunk_course,
                field=search_field,
                program_variant=request.program_variant,
                allow_generated=request.allow_generated_reference,
            )
            ranked_hits = rank_top_k_chunks(
                search_query,
                primary_candidates,
                top_k=top_k,
                base_hits=base_hits,
            )
            if search_field is not None and len(ranked_hits) < top_k:
                broader_candidates = self.data.chunks(
                    search_dataset,
                    major=request.major,
                    version=chunk_version,
                    course_code=chunk_course,
                    field=None,
                    program_variant=request.program_variant,
                    allow_generated=request.allow_generated_reference,
                )
                ranked_hits = rank_top_k_chunks(
                    search_query,
                    broader_candidates,
                    top_k=top_k,
                    base_hits=ranked_hits,
                )

            codes_set = {t.upper() for t in _tokens(request.question) if COURSE_CODE.fullmatch(t)}
            if resolved_course_code:
                codes_set.add(resolved_course_code)
            gate_candidates = (
                tuple(h for h in ranked_hits if h.chunk.metadata.get("field") == search_field)
                if search_field is not None
                else ranked_hits
            )
            supported = (
                supported_hits(
                    request.question,
                    gate_candidates,
                    aliases=MAJOR_NAMES,
                    codes=codes_set,
                    extra_neutral=alias_tokens,
                )
                if dataset in {"f1", "f3"}
                else ()
            )
            supported_ids = {h.chunk.chunk_id for h in supported}

            for idx, hit in enumerate(ranked_hits, 1):
                chunk = hit.chunk
                meta = chunk.metadata
                body_str = _body(chunk)
                citation = self.citation_resolver.chunk(chunk, body_str, idx)
                top_k_chunks.append(
                    HUSRetrievedChunk(
                        rank=idx,
                        chunk_id=chunk.chunk_id,
                        dataset=chunk.dataset,
                        major=chunk.major,
                        version=chunk.version,
                        field=meta.get("field"),
                        course_code=meta.get("course_code"),
                        course_name=meta.get("course_name"),
                        title=meta.get("title"),
                        body=body_str,
                        score=round(float(hit.score), 6),
                        matched_terms=list(hit.matched_terms),
                        passed_support_gate=chunk.chunk_id in supported_ids,
                        review_status=meta.get("review_status"),
                        content_origin=meta.get("content_origin"),
                        citation=citation,
                    )
                )

        identity = self.data.release_identity
        return HUSRetrievalBundle(
            question=request.question,
            normalized_question=norm_q,
            major=request.major,
            version=version,
            dataset=dataset,
            field=field,
            intent_source=intent_source,
            intent_confidence=intent_confidence,
            resolved_course_code=resolved_course_code,
            resolved_courses=resolved_courses,
            top_k=top_k,
            top_k_chunks=top_k_chunks,
            structured_data=structured_data,
            release_id=identity["release_id"],
            release_sha256=identity["release_sha256"],
        )
