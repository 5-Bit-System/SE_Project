"""Deterministic offline unit tests for HUS Lookup P1/P1b fuzzy matching and P3 evidence coverage."""

from __future__ import annotations

from typing import Any

import pytest

from app.hus.answer_support import (
    F1_CAREER_SYNONYM_PHRASES,
    MIN_RELAXED_SPECIFIC_TOKENS,
    RELAXED_F1_COVERAGE,
    STRICT_SPECIFIC_TOKENS,
    _specific_covered,
    _strict_specific,
    supported_hits,
)
from app.hus.answering import MAJOR_NAMES, HUSAnswerer
from app.hus.course_aliases import (
    DEFAULT_MAJOR_ALIASES,
    FUZZY_MIN_COMPACT_CHARS,
    FUZZY_MIN_TOKENS,
    FUZZY_MIN_TOKENS_WITH_NUMERAL,
    ROMAN_NUMERALS,
    TOPIC_PREPOSITIONS,
    _compact_length,
    _foreign_major_alias,
    _numerals,
    _prefix_candidates,
    match_fuzzy_courses,
    match_scoped_courses,
    resolve_course_details,
)
from app.hus.question_routing import PREREQUISITE_PATTERNS
from app.hus.question_routing import question_intent as route_question_intent
from app.hus.rag_loader import F2Course, RAGChunk
from app.hus.retrieval import RetrievalHit
from app.hus.workspace_answering import (
    WorkspaceAnswerer,
    _workspace_evidence,
    _workspace_intent,
)
from app.schemas.hus import HUSQuestion


def _make_course(
    code: str,
    name: str,
    *,
    major: str = "mathematics",
    version: str = "QD3565-2023",
    credits: int = 3,
) -> F2Course:
    row = {
        "credits_in_source": credits,
        "prerequisite_source_text": None,
        "prerequisite_parse_status": "normalized",
        "pdf_document": "test_curriculum.pdf",
        "pdf_page": 1,
    }
    return F2Course(
        course_code=code,
        major=major,
        version=version,
        review_status="verified",
        course={"course_code": code, "course_name": name, "credits": credits},
        curriculum={"major": major, "version": version},
        membership={"group_key": "I"},
        source_rows=(row,),
        groups=(),
        prerequisites=(),
        course_metadata={"values": {"hours": {"theory": 30, "practice": 15}}},
        unresolved_prerequisites=(),
        has_prerequisite_conflict=False,
        provenance={
            "source_row_pointers": ["/courses/0"],
            "portable_record": {"citation": {"pdf_locators": []}},
        },
    )


def _make_chunk(
    body: str,
    *,
    dataset: str = "f1",
    major: str = "mathematics",
    version: str = "QD3565-2023",
    field: str = "careers",
    variant: str | None = "standard",
    course_code: str | None = None,
    course_name: str | None = None,
    chunk_id: str = "chunk-1",
    source: str = "src-1",
) -> RAGChunk:
    if dataset == "f3":
        warning = "Nội dung AI tham khảo."
        metadata: dict[str, Any] = {
            "field": field,
            "course_code": course_code,
            "course_name": course_name,
            "content_origin": "generated",
            "review_status": "needs_review",
            "warning": warning,
            "record_id": f"rec-{chunk_id}",
            "citation": {"source_id": source, "source_sha256": "a" * 64},
            "locator": {"start_char": 0, "end_char": len(body)},
        }
        text = f"{warning}\n{body}"
    else:
        metadata = {
            "source_quote": body,
            "field": field,
            "program_variant": variant,
            "content_origin": "crawled_source_quote",
            "review_status": "include",
            "title": "Cơ hội nghề nghiệp",
            "citation": {"source_id": source, "source_sha256": "a" * 64},
            "locator": {"start_char": 0, "end_char": len(body)},
        }
        text = body
    return RAGChunk(
        dataset=dataset,  # type: ignore[arg-type]
        chunk_id=chunk_id,
        text=text,
        major=major,
        version=version,
        metadata=metadata,
        package_path="test/chunks.jsonl",
        package_sha256="a" * 64,
    )


def _make_hit(body: str, **kwargs: Any) -> RetrievalHit:
    return RetrievalHit(_make_chunk(body, **kwargs), 1.0, ())


class _StubRAGData:
    """Minimal in-memory HUSRAGData stand-in for fast deterministic answerer tests."""

    def __init__(
        self,
        *,
        courses: tuple[F2Course, ...] = (),
        chunks: tuple[RAGChunk, ...] = (),
        major: str = "mathematics",
        version: str = "QD3565-2023",
    ):
        self._courses = courses
        self._chunks = chunks
        self._major = major
        self._version = version
        self.release_identity = {
            "release_id": "test-release",
            "release_sha256": "a" * 64,
        }
        self.citation_context: dict[str, Any] = {
            "sources": {},
            "canonical_pdfs": [],
            "recovered_pages": [],
        }

    def program_scopes(self) -> dict[str, tuple[str, str]]:
        return {f"{self._major}:{self._version}": (self._major, self._version)}

    def f2_courses(self, *, major: str, version: str) -> tuple[F2Course, ...]:
        return tuple(c for c in self._courses if c.major == major and c.version == version)

    def get_f2_course(self, code: str, *, major: str, version: str) -> F2Course | None:
        for course in self._courses:
            if course.course_code == code and course.major == major and course.version == version:
                return course
        return None

    def get_f2_program(self, *, major: str, version: str) -> dict[str, Any] | None:
        if major != self._major or version != self._version:
            return None
        return {
            "scope": {"major": major, "version": version, "program_variant": "standard"},
            "credits_required": 130,
            "source_note": "Tổng 130 tín chỉ theo bản chép nguồn.",
            "catalog_review": {"status": "verified"},
            "citation": {
                "title": "CTĐT Toán học",
                "source_id": "prog-math",
                "url": None,
                "evidence_path": "test/program.json",
                "json_pointer": "/program",
                "source_sha256": "a" * 64,
                "source_git_blob": "b" * 40,
            },
        }

    def chunks(
        self,
        dataset: str,
        *,
        major: str,
        version: str | None = None,
        course_code: str | None = None,
        field: str | None = None,
        program_variant: str | None = None,
        allow_generated: bool = False,
    ) -> tuple[RAGChunk, ...]:
        result: list[RAGChunk] = []
        for chunk in self._chunks:
            if chunk.dataset != dataset or chunk.major != major:
                continue
            if dataset == "f3" and not allow_generated:
                continue
            if version is not None and chunk.version != version:
                continue
            if course_code is not None and chunk.metadata.get("course_code") != course_code:
                continue
            if field is not None and chunk.metadata.get("field") != field:
                continue
            if program_variant is not None and chunk.metadata.get("program_variant") != program_variant:
                continue
            result.append(chunk)
        return tuple(result)


# ---------------------------------------------------------------------------
# P1: course_aliases helpers, _prefix_candidates, _foreign_major_alias, precedence
# ---------------------------------------------------------------------------


def test_fuzzy_policy_constants():
    assert FUZZY_MIN_TOKENS == 3
    assert FUZZY_MIN_TOKENS_WITH_NUMERAL == 2
    assert FUZZY_MIN_COMPACT_CHARS == 8
    assert ROMAN_NUMERALS == {"i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5"}
    assert {"ve", "cua", "trong", "theo", "bang", "boi", "den", "tu", "gom"} <= TOPIC_PREPOSITIONS


@pytest.mark.parametrize(
    ("tokens", "expected"),
    [
        (("giai", "tich", "i"), frozenset({"1"})),
        (("giai", "tich", "ii"), frozenset({"2"})),
        (("giai", "tich", "iii"), frozenset({"3"})),
        (("giai", "tich", "iv"), frozenset({"4"})),
        (("giai", "tich", "v"), frozenset({"5"})),
        (("giai", "tich", "2"), frozenset({"2"})),
        (("mon", "12"), frozenset({"12"})),
        (("giai", "tich", "ii", "va", "3"), frozenset({"2", "3"})),
        (("nam", "2023", "0", "01", "100", "mat2501"), frozenset()),
    ],
)
def test_numerals_normalizes_roman_and_bounded_arabic(tokens: tuple[str, ...], expected: frozenset[str]):
    assert _numerals(tokens) == expected


def test_compact_length_ignores_spaces():
    assert _compact_length("giai tich") == 8
    assert _compact_length("toan 2") == 5
    assert _compact_length("phan tich va thiet ke") == 17


def test_prefix_candidates_matches_valid_three_token_prefix_and_rejects_short_unnumbered():
    courses = (
        _make_course("MAT9001", "Phân tích và thiết kế hệ thống thông tin"),
        _make_course("MAT9002", "Phân tích thống kê nhiều chiều"),
        _make_course("MAT9003", "Đại số tuyến tính 1"),
    )
    assert _prefix_candidates(" mon phan tich va thiet ke co may tin ", courses) == {"MAT9001"}
    # Fewer than FUZZY_MIN_TOKENS without a numeral must not guess.
    assert _prefix_candidates(" mon phan tich co may tin ", courses) == set()
    assert _prefix_candidates(" mon dai so co may tin ", courses) == set()


def test_prefix_candidates_allows_two_token_prefix_only_with_matching_numeral():
    courses = (
        _make_course("MAT2302", "Giải tích 1 nâng cao"),
        _make_course("MAT2303", "Giải tích 2 nâng cao"),
        _make_course("MAT2304", "Giải tích 3"),
        _make_course("MAT2305", "Giải tích hàm"),
    )
    # Without a numeral, the 2-token prefix "giai tich" is rejected.
    assert _prefix_candidates(" mon giai tich may tin ", courses) == set()
    # With numeral "2", only the matching numeral course qualifies; 1, 3, and unnumbered are rejected.
    assert _prefix_candidates(" mon giai tich 2 may tin ", courses) == {"MAT2303"}
    assert _prefix_candidates(" mon giai tich 3 may tin ", courses) == {"MAT2304"}
    assert "MAT2304" not in _prefix_candidates(" mon giai tich 2 ", courses)


@pytest.mark.parametrize(
    ("roman", "expected_code"),
    [
        ("i", "MAT1001"),
        ("ii", "MAT1002"),
        ("iii", "MAT1003"),
        ("iv", "MAT1004"),
        ("v", "MAT1005"),
    ],
)
def test_prefix_candidates_roman_numeral_normalization(roman: str, expected_code: str):
    courses = (
        _make_course("MAT1001", "Giải tích 1 nâng cao"),
        _make_course("MAT1002", "Giải tích 2 nâng cao"),
        _make_course("MAT1003", "Giải tích 3 nâng cao"),
        _make_course("MAT1004", "Giải tích 4 nâng cao"),
        _make_course("MAT1005", "Giải tích 5 nâng cao"),
    )
    assert _prefix_candidates(f" mon giai tich {roman} co may tin ", courses) == {expected_code}


def test_prefix_candidates_rejects_mid_title_fragment_and_short_compact_phrase():
    courses = (
        _make_course("MAT9001", "Phân tích và thiết kế hệ thống thông tin"),
        _make_course("MAT9004", "Khóa luận tốt nghiệp"),
        _make_course("MAT9005", "Lý số 1 nâng cao"),
    )
    # Mid-title fragments (>=3 tokens, >=8 chars) must never borrow an unrelated course.
    assert _prefix_candidates(" thiet ke he thong thong tin ", courses) == set()
    assert _prefix_candidates(" he thong thong tin ", courses) == set()
    assert _prefix_candidates(" luan tot nghiep ", courses) == set()
    # Compact length of "ly so 1" is 5 (< FUZZY_MIN_COMPACT_CHARS = 8).
    assert _prefix_candidates(" mon ly so 1 may tin ", courses) == set()


@pytest.mark.parametrize("preposition", sorted(TOPIC_PREPOSITIONS))
def test_prefix_candidates_topic_prepositions_block_subject_modifiers(preposition: str):
    courses = (_make_course("MAT9001", "Phân tích và thiết kế hệ thống thông tin"),)
    assert _prefix_candidates(f" co hoi {preposition} phan tich va thiet ke ", courses) == set()


def test_prefix_candidates_allows_non_preposition_lead_and_start_of_text():
    courses = (_make_course("MAT9001", "Phân tích và thiết kế hệ thống thông tin"),)
    assert _prefix_candidates(" mon phan tich va thiet ke ", courses) == {"MAT9001"}
    assert _prefix_candidates(" phan tich va thiet ke ", courses) == {"MAT9001"}


def test_foreign_major_alias_blocks_inactive_majors_and_allows_active_major():
    active_math = {"mathematics": DEFAULT_MAJOR_ALIASES["mathematics"]}
    assert _foreign_major_alias(" nganh khoa hoc du lieu co gi ", active_math) is True
    assert _foreign_major_alias(" khdl va phan tich ", active_math) is True
    assert _foreign_major_alias(" khmttt hoc mon nao ", active_math) is True
    assert _foreign_major_alias(" toan tin co may tin ", active_math) is True
    assert _foreign_major_alias(" toan hoc phan tich va thiet ke ", active_math) is False
    assert _foreign_major_alias(" mon phan tich va thiet ke ", active_math) is False

    courses = (_make_course("MAT9001", "Phân tích và thiết kế hệ thống thông tin"),)
    # Foreign major alias in leftover text suppresses fuzzy guessing.
    assert match_fuzzy_courses(
        "Ngành Khoa học dữ liệu học môn Phân tích và thiết kế mấy tín?",
        courses,
        major_aliases=active_math,
    ) == set()
    # Active major alias is consumed before fuzzy fallback, so the course prefix still matches.
    assert match_fuzzy_courses(
        "Ngành Toán học học môn Phân tích và thiết kế mấy tín?",
        courses,
        major_aliases=active_math,
    ) == {"MAT9001"}


def test_resolve_course_details_match_type_precedence_and_fuzzy_isolation():
    courses = (
        _make_course("MAT3507", "Cơ sở dữ liệu"),
        _make_course("MAT3506", "Mạng máy tính"),
        _make_course("MAT9001", "Phân tích và thiết kế hệ thống thông tin"),
        _make_course("MAT9006", "Học máy ứng dụng trong khoa học"),
    )

    # Precedence for a single course: code > name > alias > fuzzy.
    by_code = resolve_course_details("MAT3507 Cơ sở dữ liệu CSDL mấy tín?", courses)
    assert by_code == [{"course_code": "MAT3507", "course_name": "Cơ sở dữ liệu", "match_type": "code"}]

    by_name = resolve_course_details("Môn Cơ sở dữ liệu CSDL mấy tín?", courses)
    assert by_name == [{"course_code": "MAT3507", "course_name": "Cơ sở dữ liệu", "match_type": "name"}]

    by_alias = resolve_course_details("Môn CSDL mấy tín?", courses)
    assert by_alias == [{"course_code": "MAT3507", "course_name": "Cơ sở dữ liệu", "match_type": "alias"}]

    by_fuzzy = resolve_course_details("Môn Phân tích và thiết kế mấy tín?", courses)
    assert by_fuzzy == [
        {
            "course_code": "MAT9001",
            "course_name": "Phân tích và thiết kế hệ thống thông tin",
            "match_type": "fuzzy",
        }
    ]

    # Combined query verifying all 4 match_types simultaneously and sorted by course_code.
    combined = resolve_course_details(
        "MAT3506, Cơ sở dữ liệu, CSDL, Phân tích và thiết kế, và Học máy ứng dụng",
        courses,
    )
    assert combined == [
        {"course_code": "MAT3506", "course_name": "Mạng máy tính", "match_type": "code"},
        {"course_code": "MAT3507", "course_name": "Cơ sở dữ liệu", "match_type": "name"},
        {
            "course_code": "MAT9001",
            "course_name": "Phân tích và thiết kế hệ thống thông tin",
            "match_type": "fuzzy",
        },
        {
            "course_code": "MAT9006",
            "course_name": "Học máy ứng dụng trong khoa học",
            "match_type": "fuzzy",
        },
    ]

    # match_fuzzy_courses returns ONLY fuzzy matches; match_scoped_courses returns union.
    assert match_fuzzy_courses("Môn Cơ sở dữ liệu mấy tín?", courses) == set()
    assert match_fuzzy_courses("Môn CSDL mấy tín?", courses) == set()
    assert match_fuzzy_courses("Môn Phân tích và thiết kế mấy tín?", courses) == {"MAT9001"}
    assert match_fuzzy_courses("Môn CSDL và Phân tích và thiết kế mấy tín?", courses) == {"MAT9001"}

    scoped_codes, alias_tokens = match_scoped_courses("Môn CSDL và Phân tích và thiết kế mấy tín?", courses)
    assert scoped_codes == {"MAT3507", "MAT9001"}
    assert alias_tokens == {"csdl"}

    # Empty course scope returns empty results cleanly.
    assert match_fuzzy_courses("Môn Phân tích và thiết kế mấy tín?", ()) == set()
    assert match_scoped_courses("Môn Phân tích và thiết kế mấy tín?", ()) == (set(), set())
    assert resolve_course_details("MAT3507", ()) == []


# ---------------------------------------------------------------------------
# P1b: Ambiguous fuzzy clarification vs explicit match override in HUSAnswerer
# ---------------------------------------------------------------------------


def _ambiguous_stub() -> _StubRAGData:
    courses = (
        _make_course("MAT9001", "Phân tích và thiết kế hệ thống thông tin", credits=4),
        _make_course("MAT9002", "Phân tích và thiết kế thuật toán nâng cao", credits=3),
        _make_course("MAT3507", "Cơ sở dữ liệu", credits=4),
    )
    return _StubRAGData(courses=courses)


def test_p1b_ambiguous_fuzzy_matches_yield_needs_clarification_with_candidate_names():
    answerer = HUSAnswerer(_ambiguous_stub())
    answer = answerer.answer(
        HUSQuestion(
            question="Môn Phân tích và thiết kế có mấy tín chỉ?",
            major="mathematics",
            version="QD3565-2023",
        )
    )
    assert answer.status == "needs_clarification"
    assert answer.citations == []
    assert answer.diagnostic is not None
    assert answer.diagnostic.code == "clarification_required"
    assert "Phân tích và thiết kế hệ thống thông tin" in answer.reply
    assert "Phân tích và thiết kế thuật toán nâng cao" in answer.reply


def test_p1b_explicit_code_and_course_code_override_fuzzy_ambiguity():
    answerer = HUSAnswerer(_ambiguous_stub())

    # Explicit code alone resolves directly to the requested course.
    by_code_only = answerer.answer(
        HUSQuestion(
            question="MAT9001 có mấy tín chỉ?",
            major="mathematics",
            version="QD3565-2023",
        )
    )
    assert by_code_only.status == "answered"
    assert by_code_only.facts is not None
    assert by_code_only.facts["course_code"] == "MAT9001"

    # When an explicit code or course_code accompanies an ambiguous fuzzy prefix,
    # P1b's fuzzy-only ambiguity branch must NOT trigger.
    by_inline_code = answerer.answer(
        HUSQuestion(
            question="MAT9001 Phân tích và thiết kế có mấy tín chỉ?",
            major="mathematics",
            version="QD3565-2023",
        )
    )
    assert "Có nhiều học phần khớp với tên bạn nêu" not in by_inline_code.reply

    by_request_code = answerer.answer(
        HUSQuestion(
            question="Môn Phân tích và thiết kế có mấy tín chỉ?",
            major="mathematics",
            version="QD3565-2023",
            course_code="MAT9002",
        )
    )
    assert "Có nhiều học phần khớp với tên bạn nêu" not in by_request_code.reply


def test_p1b_explicit_full_name_and_alias_override_fuzzy_ambiguity_branch():
    answerer = HUSAnswerer(_ambiguous_stub())

    by_full_name = answerer.answer(
        HUSQuestion(
            question="Môn Phân tích và thiết kế hệ thống thông tin có mấy tín chỉ?",
            major="mathematics",
            version="QD3565-2023",
        )
    )
    assert by_full_name.status == "answered"
    assert by_full_name.facts is not None
    assert by_full_name.facts["course_code"] == "MAT9001"

    by_alias = answerer.answer(
        HUSQuestion(
            question="Môn CSDL có mấy tín chỉ?",
            major="mathematics",
            version="QD3565-2023",
        )
    )
    assert by_alias.status == "answered"
    assert by_alias.facts is not None
    assert by_alias.facts["course_code"] == "MAT3507"

    # When an explicit alias also matches, the fuzzy-only ambiguity branch must not fire.
    with_alias = answerer.answer(
        HUSQuestion(
            question="Môn CSDL và Phân tích và thiết kế có mấy tín chỉ?",
            major="mathematics",
            version="QD3565-2023",
        )
    )
    assert "Có nhiều học phần khớp với tên bạn nêu" not in with_alias.reply


def test_matched_fuzzy_courses_returns_empty_without_version():
    answerer = HUSAnswerer(_ambiguous_stub())
    req = HUSQuestion(
        question="Môn Phân tích và thiết kế có mấy tín chỉ?",
        major="mathematics",
        version=None,
    )
    assert answerer._matched_fuzzy_courses(req) == set()


# ---------------------------------------------------------------------------
# P3: _strict_specific, _specific_covered, supported_hits, HUSAnswerer & WorkspaceAnswerer
# ---------------------------------------------------------------------------


def test_p3_constants_and_strict_specific_classification():
    assert RELAXED_F1_COVERAGE == 0.75
    assert MIN_RELAXED_SPECIFIC_TOKENS == 4

    sample = {
        "alpha",
        "beta",
        "2024",
        "135",
        "mat2501",
        "chuan",
        "tai",
        "nang",
        "clc",
        "khong",
        "bat",
        "buoc",
    }
    strict = _strict_specific(sample)
    assert strict == {"2024", "135", "mat2501", "chuan", "tai", "nang", "clc", "khong", "bat", "buoc"}
    assert "alpha" not in strict
    assert "beta" not in strict


@pytest.mark.parametrize(
    "specific",
    [
        {"alpha"},
        {"alpha", "beta"},
        {"alpha", "beta", "gamma"},
    ],
)
def test_specific_covered_under_four_tokens_requires_full_coverage(specific: set[str]):
    assert _specific_covered(specific, set(specific), RELAXED_F1_COVERAGE) is True
    missing_one = set(specific) - {"alpha"}
    assert _specific_covered(specific, missing_one, RELAXED_F1_COVERAGE) is False
    assert _specific_covered(specific, missing_one, 0.5) is False


def test_specific_covered_relaxed_threshold_boundaries():
    assert _specific_covered(set(), set(), 1.0) is True
    four = {"alpha", "beta", "gamma", "delta"}
    three_present = {"alpha", "beta", "gamma"}
    two_present = {"alpha", "beta"}

    # Strict 1.0 always demands 100%.
    assert _specific_covered(four, three_present, 1.0) is False
    assert _specific_covered(four, four, 1.0) is True

    # Relaxed 0.75 accepts 3/4 (0.75) and rejects 2/4 (0.50).
    assert _specific_covered(four, three_present, RELAXED_F1_COVERAGE) is True
    assert _specific_covered(four, two_present, RELAXED_F1_COVERAGE) is False

    # 5 tokens: 4/5 (0.80) passes, 3/5 (0.60) fails.
    five = {"alpha", "beta", "gamma", "delta", "epsilon"}
    assert _specific_covered(five, {"alpha", "beta", "gamma", "delta"}, RELAXED_F1_COVERAGE) is True
    assert _specific_covered(five, {"alpha", "beta", "gamma"}, RELAXED_F1_COVERAGE) is False


@pytest.mark.parametrize(
    "strict_token",
    [
        # Numerals, years, alphanumeric codes
        "2024",
        "135",
        "4",
        "mat2501",
        # Program variants & Vietnamese number words
        "chuan",
        "tai",
        "nang",
        "tien",
        "chat",
        "luong",
        "clc",
        "mot",
        "hai",
        "ba",
        "bon",
        "nam",
        # Negations, conditionals, mandatory markers
        "khong",
        "chua",
        "dung",
        "neu",
        "khi",
        "tuy",
        "thuoc",
        "dieu",
        "kien",
        "bat",
        "buoc",
    ],
)
def test_specific_covered_never_relaxes_strict_or_numeric_tokens(strict_token: str):
    if not any(ch.isdigit() for ch in strict_token):
        assert strict_token in STRICT_SPECIFIC_TOKENS
    specific = {"alpha", "beta", "gamma", strict_token}
    # 3/4 (0.75) matched, but the missing token is strict -> must fail.
    assert _specific_covered(specific, {"alpha", "beta", "gamma"}, RELAXED_F1_COVERAGE) is False
    # If the strict token IS present and a non-strict wording token is missing -> 3/4 passes.
    assert _specific_covered(specific, {"alpha", "beta", strict_token}, RELAXED_F1_COVERAGE) is True


def test_supported_hits_relaxed_coverage_and_strict_guards():
    f1_hit = _make_hit("Giảng dạy alpha beta gamma trong lĩnh vực chuyên môn.", field="careers")

    # 4 non-strict specific tokens (alpha, beta, gamma, delta), 3/4 present:
    q_four = "Cơ hội nghề nghiệp alpha beta gamma delta?"
    assert supported_hits(q_four, (f1_hit,), aliases=MAJOR_NAMES, codes=set()) == ()
    assert supported_hits(
        q_four,
        (f1_hit,),
        aliases=MAJOR_NAMES,
        codes=set(),
        min_specific_coverage=RELAXED_F1_COVERAGE,
    ) == (f1_hit,)

    # Only 2/4 present (0.50 < 0.75) -> rejected even when relaxed.
    q_half = "Cơ hội nghề nghiệp alpha beta delta epsilon?"
    assert supported_hits(
        q_half,
        (f1_hit,),
        aliases=MAJOR_NAMES,
        codes=set(),
        min_specific_coverage=RELAXED_F1_COVERAGE,
    ) == ()

    # Fewer than 4 specific tokens (alpha, beta, delta -> 2/3) -> rejected even at 0.75.
    q_three = "Cơ hội nghề nghiệp alpha beta delta?"
    assert supported_hits(
        q_three,
        (f1_hit,),
        aliases=MAJOR_NAMES,
        codes=set(),
        min_specific_coverage=RELAXED_F1_COVERAGE,
    ) == ()

    # Missing numeric/year, variant, conditional, or strict tokens must still fail at 0.75.
    for strict_question in (
        "Cơ hội nghề nghiệp alpha beta gamma 2025?",
        "Cơ hội nghề nghiệp alpha beta gamma 999?",
        "Cơ hội nghề nghiệp alpha beta gamma bắt buộc?",
        "Cơ hội nghề nghiệp alpha beta gamma tùy thuộc?",
        "Cơ hội nghề nghiệp alpha beta gamma chất lượng?",
        "Cơ hội nghề nghiệp alpha beta gamma hệ tiên tiến?",
        "Cơ hội nghề nghiệp alpha beta gamma bốn?",
        "Cơ hội nghề nghiệp alpha beta gamma clc?",
        "Cơ hội nghề nghiệp alpha beta gamma hệ tài năng?",
        "Cơ hội nghề nghiệp alpha beta gamma 4 năm?",
        "Nếu không giảng dạy thì cơ hội nghề nghiệp alpha beta gamma thế nào?",
    ):
        assert supported_hits(
            strict_question,
            (f1_hit,),
            aliases=MAJOR_NAMES,
            codes=set(),
            min_specific_coverage=RELAXED_F1_COVERAGE,
        ) == (), strict_question


def _f1_f2_f3_stub() -> _StubRAGData:
    courses = (_make_course("MAT3507", "Cơ sở dữ liệu", credits=4),)
    chunks = (
        _make_chunk(
            "Sinh viên tốt nghiệp làm việc alpha beta gamma.",
            dataset="f1",
            field="careers",
            chunk_id="f1-careers-1",
        ),
        _make_chunk(
            "Học phần trình bày alpha beta gamma trong thực tế.",
            dataset="f3",
            field="content",
            course_code="MAT3507",
            course_name="Cơ sở dữ liệu",
            chunk_id="f3-content-1",
        ),
    )
    return _StubRAGData(courses=courses, chunks=chunks)


@pytest.mark.parametrize("bad_value", [0.0, -0.01, -1.0, 1.01, 2.0, float("nan")])
def test_hus_answerer_and_workspace_answerer_reject_invalid_coverage(bad_value: float):
    stub = _f1_f2_f3_stub()
    with pytest.raises(ValueError, match="evidence_min_coverage"):
        HUSAnswerer(stub, evidence_min_coverage=bad_value)
    with pytest.raises(ValueError, match="evidence_min_coverage"):
        WorkspaceAnswerer(stub, evidence_min_coverage=bad_value)


def test_hus_answerer_applies_relaxed_coverage_only_to_f1_never_f2_or_f3():
    stub = _f1_f2_f3_stub()
    strict_answerer = HUSAnswerer(stub)
    assert strict_answerer.evidence_min_coverage == 1.0

    relaxed_answerer = HUSAnswerer(stub, evidence_min_coverage=RELAXED_F1_COVERAGE)
    assert relaxed_answerer.evidence_min_coverage == RELAXED_F1_COVERAGE

    recorded_coverages: list[float] = []
    original_select = relaxed_answerer.select_evidence

    def spy_select(*args: Any, **kwargs: Any):
        recorded_coverages.append(kwargs["min_specific_coverage"])
        return original_select(*args, **kwargs)

    relaxed_answerer.select_evidence = spy_select  # type: ignore[method-assign]

    # F1 query with 4 non-strict specific tokens (3/4 present in chunk).
    f1_req = HUSQuestion(
        question="Cơ hội nghề nghiệp alpha beta gamma delta?",
        major="mathematics",
        version="QD3565-2023",
    )
    strict_f1 = strict_answerer.answer(f1_req)
    assert strict_f1.status == "no_information"
    assert strict_f1.diagnostic is not None
    assert strict_f1.diagnostic.code == "evidence_rejected"

    relaxed_f1 = relaxed_answerer.answer(f1_req)
    assert relaxed_f1.status == "answered"
    assert relaxed_f1.dataset == "f1"
    assert recorded_coverages[-1] == RELAXED_F1_COVERAGE

    # F3 query with 4 non-strict specific tokens (3/4 present): must STILL enforce 1.0.
    f3_req = HUSQuestion(
        question="Nội dung môn MAT3507 về alpha beta gamma delta?",
        major="mathematics",
        version="QD3565-2023",
        allow_generated_reference=True,
    )
    relaxed_f3 = relaxed_answerer.answer(f3_req)
    assert relaxed_f3.status == "no_information"
    assert relaxed_f3.dataset == "f3"
    assert relaxed_f3.diagnostic is not None
    assert relaxed_f3.diagnostic.code == "evidence_rejected"
    assert recorded_coverages[-1] == 1.0

    # F2 structured lookup never invokes relaxed evidence selection.
    before_f2 = len(recorded_coverages)
    f2_req = HUSQuestion(
        question="MAT3507 có bao nhiêu tín chỉ?",
        major="mathematics",
        version="QD3565-2023",
    )
    f2_ans = relaxed_answerer.answer(f2_req)
    assert f2_ans.status == "answered"
    assert f2_ans.dataset == "f2"
    assert len(recorded_coverages) == before_f2


def test_workspace_answerer_defaults_to_relaxed_f1_and_allows_explicit_override():
    stub = _f1_f2_f3_stub()
    assert WorkspaceAnswerer.default_evidence_min_coverage == RELAXED_F1_COVERAGE

    default_ws = WorkspaceAnswerer(stub)
    assert default_ws.evidence_min_coverage == RELAXED_F1_COVERAGE

    strict_ws = WorkspaceAnswerer(stub, evidence_min_coverage=1.0)
    assert strict_ws.evidence_min_coverage == 1.0

    custom_ws = WorkspaceAnswerer(stub, evidence_min_coverage=0.85)
    assert custom_ws.evidence_min_coverage == 0.85

    f1_req = HUSQuestion(
        question="Cơ hội nghề nghiệp alpha beta gamma delta?",
        major="mathematics",
        version="QD3565-2023",
    )
    assert default_ws.answer(f1_req).status == "answered"
    strict_res = strict_ws.answer(f1_req)
    assert strict_res.status == "no_information"
    assert strict_res.diagnostic is not None
    assert strict_res.diagnostic.code == "evidence_rejected"

    # WorkspaceAnswerer must still keep F3 strict (1.0).
    f3_req = HUSQuestion(
        question="Nội dung môn MAT3507 về alpha beta gamma delta?",
        major="mathematics",
        version="QD3565-2023",
        allow_generated_reference=True,
    )
    f3_res = default_ws.answer(f3_req)
    assert f3_res.status == "no_information"
    assert f3_res.diagnostic is not None
    assert f3_res.diagnostic.code == "evidence_rejected"


def test_workspace_evidence_forwards_min_specific_coverage():
    f1_hit = _make_hit("Giảng dạy alpha beta gamma trong lĩnh vực chuyên môn.", field="careers")

    q_four = "Cơ hội nghề nghiệp alpha beta gamma delta?"
    assert _workspace_evidence(q_four, (f1_hit,), aliases=MAJOR_NAMES, codes=set()) == ()
    assert _workspace_evidence(
        q_four,
        (f1_hit,),
        aliases=MAJOR_NAMES,
        codes=set(),
        min_specific_coverage=RELAXED_F1_COVERAGE,
    ) == (f1_hit,)

    # Strict numeric token and <4 specific tokens remain rejected even when relaxed.
    assert _workspace_evidence(
        "Cơ hội nghề nghiệp alpha beta gamma 2025?",
        (f1_hit,),
        aliases=MAJOR_NAMES,
        codes=set(),
        min_specific_coverage=RELAXED_F1_COVERAGE,
    ) == ()
    assert _workspace_evidence(
        "Cơ hội nghề nghiệp alpha beta delta?",
        (f1_hit,),
        aliases=MAJOR_NAMES,
        codes=set(),
        min_specific_coverage=RELAXED_F1_COVERAGE,
    ) == ()


# ---------------------------------------------------------------------------
# Wave 2: Routing (#16), F1/F3 evidence framing (#17), and P1/P1b polish (#19)
# ---------------------------------------------------------------------------


def test_wave2_prerequisite_patterns_and_negation_guard():
    assert len(PREREQUISITE_PATTERNS) >= 2
    for q in (
        "Trước khi học Đại số tuyến tính 2 cần học môn nào?",
        "Trước khi đăng ký MAT2301 phải hoàn thành môn nào?",
    ):
        assert route_question_intent(q) == ("f2", "prerequisites")
        assert _workspace_intent(q) == ("f2", "prerequisites")

    # Negated phrasing must not trigger prerequisite routing.
    for negated in (
        "Trước khi học Đại số tuyến tính 2 chưa cần học môn nào?",
        "Trước khi học Đại số tuyến tính 2 không cần học môn nào?",
    ):
        assert route_question_intent(negated) != ("f2", "prerequisites")
        assert _workspace_intent(negated) != ("f2", "prerequisites")


def test_wave2_bare_mon_course_intro_routing_vs_program_intro():
    course_q = "Môn Đại số tuyến tính 1 giới thiệu những kiến thức nào?"
    assert route_question_intent(course_q) == ("f3", "content")
    assert _workspace_intent(course_q) == ("f3", "content")

    for prog_q, expected in (
        ("Giới thiệu ngành Toán học", ("f1", "introduction")),
        ("Giới thiệu chương trình đào tạo Toán học", ("f1", "introduction")),
        ("Mục tiêu chuyên môn của ngành Toán học là gì?", ("f1", "objectives")),
        ("Giới thiệu bộ môn Toán học", ("f1", "introduction")),
    ):
        assert route_question_intent(prog_q) == expected, prog_q
        assert _workspace_intent(prog_q) == expected, prog_q


def test_wave2_workspace_evidence_forwards_coverage_when_delegating_pdf_docx_clc():
    f1_hit = _make_hit("Giảng dạy alpha beta gamma trong lĩnh vực chuyên môn.", field="careers")

    for kind, q in (
        ("pdf", "Theo bản pdf, cơ hội nghề nghiệp alpha beta gamma delta?"),
        ("docx", "Theo bản docx, cơ hội nghề nghiệp alpha beta gamma delta?"),
    ):
        fmt_ok = lambda _hit, fmt, expected=kind: fmt == expected  # noqa: E731
        assert _workspace_evidence(
            q,
            (f1_hit,),
            aliases=MAJOR_NAMES,
            codes=set(),
            format_supported=fmt_ok,
            min_specific_coverage=1.0,
        ) == ()
        assert _workspace_evidence(
            q,
            (f1_hit,),
            aliases=MAJOR_NAMES,
            codes=set(),
            format_supported=fmt_ok,
            min_specific_coverage=RELAXED_F1_COVERAGE,
        ) == (f1_hit,)

    hq_hit = _make_hit(
        "Chương trình clc giảng dạy alpha beta gamma.",
        field="careers",
        variant="high_quality",
    )
    clc_q = "Cơ hội nghề nghiệp chương trình clc alpha beta gamma delta?"
    assert _workspace_evidence(
        clc_q,
        (hq_hit,),
        aliases=MAJOR_NAMES,
        codes=set(),
        min_specific_coverage=1.0,
    ) == ()
    assert _workspace_evidence(
        clc_q,
        (hq_hit,),
        aliases=MAJOR_NAMES,
        codes=set(),
        min_specific_coverage=RELAXED_F1_COVERAGE,
    ) == (hq_hit,)
    # Missing "clc" on a standard-variant hit still fails even when relaxed.
    assert _workspace_evidence(
        clc_q,
        (f1_hit,),
        aliases=MAJOR_NAMES,
        codes=set(),
        min_specific_coverage=RELAXED_F1_COVERAGE,
    ) == ()


def test_wave2_f1_career_synonyms_and_non_career_guards():
    assert "trien vong nghe nghiep" in F1_CAREER_SYNONYM_PHRASES
    assert "dinh huong nghe nghiep" in F1_CAREER_SYNONYM_PHRASES

    career_hit = _make_hit(
        "Cử nhân ngành Toán học có cơ hội việc làm giảng dạy và nghiên cứu.",
        field="careers",
    )
    for q in (
        "Triển vọng nghề nghiệp sau khi học ngành Toán học.",
        "Định hướng nghề nghiệp của chương trình đào tạo Toán học.",
    ):
        assert supported_hits(q, (career_hit,), aliases=MAJOR_NAMES, codes=set()) == (career_hit,)

    # Non-career F1 field and career chunks lacking career evidence terms must reject.
    intro_hit = _make_hit("Chương trình ngành Toán học có cơ hội việc làm đa dạng.", field="introduction")
    weak_career_hit = _make_hit("Thông tin chung về ngành Toán học.", field="careers")
    assert supported_hits(
        "Triển vọng nghề nghiệp sau khi học ngành Toán học.",
        (intro_hit,),
        aliases=MAJOR_NAMES,
        codes=set(),
    ) == ()
    assert supported_hits(
        "Triển vọng nghề nghiệp sau khi học ngành Toán học.",
        (weak_career_hit,),
        aliases=MAJOR_NAMES,
        codes=set(),
    ) == ()

    # Bare "định lý" / "quy định" must stay factual and never be neutralized.
    for strict_q in (
        "Định lý nghề nghiệp ngành Toán học?",
        "Quy định nghề nghiệp ngành Toán học?",
    ):
        assert supported_hits(strict_q, (career_hit,), aliases=MAJOR_NAMES, codes=set()) == ()


def test_wave2_clause_initial_tom_tat_vs_mid_clause_skill():
    f3_hit = _make_hit(
        "Học phần giới thiệu chuỗi số và tích phân bội.",
        dataset="f3",
        field="content",
        course_code="MAT2304",
        course_name="Giải tích 3",
    )
    assert supported_hits(
        "Tóm tắt nội dung học phần Giải tích 3.",
        (f3_hit,),
        aliases=MAJOR_NAMES,
        codes={"MAT2304"},
    ) == (f3_hit,)

    # Mid-clause "năng lực tóm tắt" remains a factual requirement.
    no_skill = _make_hit("Giảng dạy và nghiên cứu.", field="objectives")
    with_skill = _make_hit("Rèn luyện năng lực tóm tắt tài liệu.", field="objectives")
    assert supported_hits("Mục tiêu về năng lực tóm tắt?", (no_skill,), aliases=MAJOR_NAMES, codes=set()) == ()
    assert supported_hits("Mục tiêu về năng lực tóm tắt?", (with_skill,), aliases=MAJOR_NAMES, codes=set()) == (
        with_skill,
    )


def test_wave2_course_syllabus_framing_vs_official_syllabus_guards():
    f3_hit = _make_hit(
        "Học phần trình bày không gian xác suất và biến ngẫu nhiên.",
        dataset="f3",
        field="content",
        course_code="MAT2308",
        course_name="Xác suất 1",
    )
    assert supported_hits(
        "Đề cương môn Xác suất 1 gồm những nội dung gì?",
        (f3_hit,),
        aliases=MAJOR_NAMES,
        codes={"MAT2308"},
    ) == (f3_hit,)
    assert supported_hits(
        "Đề cương học phần MAT2308 gồm những nội dung gì?",
        (f3_hit,),
        aliases=MAJOR_NAMES,
        codes={"MAT2308"},
    ) == (f3_hit,)

    # Official / original syllabus requests must stay guarded.
    for guarded_q in (
        "Đề cương chính thức môn Xác suất 1 gồm những nội dung gì?",
        "Đề cương gốc môn Xác suất 1 gồm những nội dung gì?",
        "Đề cương môn gốc Xác suất 1 gồm những nội dung gì?",
    ):
        assert supported_hits(
            guarded_q,
            (f3_hit,),
            aliases=MAJOR_NAMES,
            codes={"MAT2308"},
        ) == (), guarded_q

    # Post-positioned "chính thức" is refused at the answerer verification gate for F3.
    stub = _StubRAGData(
        courses=(_make_course("MAT2308", "Xác suất 1", credits=3),),
        chunks=(f3_hit.chunk,),
    )
    official_ans = HUSAnswerer(stub).answer(
        HUSQuestion(
            question="Đề cương môn Xác suất 1 chính thức gồm những nội dung gì?",
            major="mathematics",
            version="QD3565-2023",
            allow_generated_reference=True,
        )
    )
    assert official_ans.status == "no_information"
    assert official_ans.citations == []

    # Syllabus framing only applies to F3 content, never F1.
    f1_obj = _make_hit("Mục tiêu không gian xác suất và biến ngẫu nhiên.", field="objectives")
    assert supported_hits(
        "Đề cương môn Xác suất 1 có mục tiêu gì?",
        (f1_obj,),
        aliases=MAJOR_NAMES,
        codes={"MAT2308"},
    ) == ()


def test_wave2_prefix_candidates_local_numeral_scoping_and_multi_occurrence():
    courses = (
        _make_course("MAT2302", "Giải tích 1"),
        _make_course("MAT9001", "Phân tích và thiết kế hệ thống thông tin"),
        _make_course("MAT9010", "Phương trình vi phân 1"),
    )
    # Stray numeral ("học kỳ 1") must NOT lower min_tokens to 2 for "giai tich".
    assert _prefix_candidates(" trong hoc ky 1 cac mon giai tich the nao ", courses) == set()
    # Stray numeral elsewhere must NOT reject a valid non-numbered >=3-token course prefix.
    assert _prefix_candidates(" trong hoc ky 1 mon phan tich va thiet ke ", courses) == {"MAT9001"}
    # Numeral mismatch at a position must NOT fall back to a shorter unnumbered prefix at that position.
    assert _prefix_candidates(" mon phuong trinh vi phan 2 ", courses) == set()
    # Multi-occurrence scan: preposition blocks the first occurrence, second valid occurrence still matches.
    assert _prefix_candidates(
        " ve phan tich va thiet ke va mon phan tich va thiet ke ",
        courses,
    ) == {"MAT9001"}


def test_wave2_ambiguous_fuzzy_non_hijack_f1_program_and_f3_dataset():
    courses = (
        _make_course("MAT9001", "Phân tích và thiết kế hệ thống thông tin", credits=4),
        _make_course("MAT9002", "Phân tích và thiết kế thuật toán nâng cao", credits=3),
    )
    f1_chunk = _make_chunk(
        "Cử nhân làm việc phân tích và thiết kế phần mềm tại doanh nghiệp.",
        dataset="f1",
        field="careers",
        chunk_id="f1-careers-fuzzy",
    )
    stub = _StubRAGData(courses=courses, chunks=(f1_chunk,))
    answerer = HUSAnswerer(stub)

    # F1 careers query mentioning the shared course prefix must NOT be hijacked by ambiguous_fuzzy.
    f1_ans = answerer.answer(
        HUSQuestion(
            question="Cơ hội nghề nghiệp phân tích và thiết kế phần mềm?",
            major="mathematics",
            version="QD3565-2023",
        )
    )
    assert f1_ans.status == "answered"
    assert f1_ans.dataset == "f1"

    # Program-level query mentioning the shared course prefix must NOT be hijacked by ambiguous_fuzzy.
    prog_ans = answerer.answer(
        HUSQuestion(
            question="Tổng tín chỉ chương trình đào tạo phân tích và thiết kế là bao nhiêu?",
            major="mathematics",
            version="QD3565-2023",
        )
    )
    assert "Có nhiều học phần khớp với tên bạn nêu" not in prog_ans.reply
    assert prog_ans.dataset == "f2"

    # Auto-routed F3 query with ambiguous fuzzy matches preserves dataset="f3" (not hardcoded "f2").
    f3_ans = answerer.answer(
        HUSQuestion(
            question="Nội dung môn Phân tích và thiết kế gồm những gì?",
            major="mathematics",
            version="QD3565-2023",
            allow_generated_reference=True,
        )
    )
    assert f3_ans.status == "needs_clarification"
    assert f3_ans.dataset == "f3"
    assert "Phân tích và thiết kế hệ thống thông tin" in f3_ans.reply
    assert "Phân tích và thiết kế thuật toán nâng cao" in f3_ans.reply


def test_wave2_single_pass_f2_courses_lookup_per_request():
    stub = _ambiguous_stub()
    calls: list[tuple[str, str]] = []
    original_f2_courses = stub.f2_courses

    def counting_f2_courses(*, major: str, version: str):
        calls.append((major, version))
        return original_f2_courses(major=major, version=version)

    stub.f2_courses = counting_f2_courses  # type: ignore[method-assign]
    answerer = HUSAnswerer(stub)
    ans = answerer.answer(
        HUSQuestion(
            question="Môn CSDL có mấy tín chỉ?",
            major="mathematics",
            version="QD3565-2023",
        )
    )
    assert ans.status == "answered"
    assert calls == [("mathematics", "QD3565-2023")]
