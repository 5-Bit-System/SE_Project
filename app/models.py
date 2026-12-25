from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.study_intent import FormInput, IntentDiagnostics


class ChoiceGroup(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str
    name: str
    required_credits: int = Field(ge=0)


class Track(BaseModel):
    id: str
    name: str
    choice_group_ids: list[str] = Field(default_factory=list)


class TrackSelection(BaseModel):
    mode: Literal["not_applicable", "exactly_one_track"] = "not_applicable"
    tracks: list[Track] = Field(default_factory=list)


class GraduationPath(BaseModel):
    id: str
    name: str
    course_codes: list[str] = Field(default_factory=list)
    allowed_track_ids: list[str] = Field(default_factory=list)


class GraduationSelection(BaseModel):
    mode: Literal["not_applicable", "exactly_one_path"] = "not_applicable"
    required_credits: int = Field(default=0, ge=0)
    paths: list[GraduationPath] = Field(default_factory=list)


class Program(BaseModel):
    # Preserve curriculum blocks, tracks, graduation paths and source issues.
    model_config = ConfigDict(extra="allow")

    program_id: str
    name: str
    total_credits: int = Field(gt=0)
    catalog_status: Literal["draft_unverified", "verified"] = "draft_unverified"
    catalog_revision: str | None = None
    source_file: str
    source_pages: str
    notes: list[str] = Field(default_factory=list)
    choice_groups: list[ChoiceGroup] = Field(default_factory=list)
    track_selection: TrackSelection = Field(default_factory=TrackSelection)
    graduation_selection: GraduationSelection = Field(default_factory=GraduationSelection)


class Course(BaseModel):
    # Preserve source provenance and bilingual names while keeping the core API.
    model_config = ConfigDict(extra="allow")

    code: str
    name: str
    name_en: str | None = None
    credits: int = Field(gt=0)
    block: str
    requirement_type: Literal["required", "elective", "required_excluded", "graduation"] = (
        "required"
    )
    counted_in_total: bool = True
    hours: dict[str, int | None] | None = None
    instruction_language: str | None = None
    # Outer list = AND; each inner list = OR. [] means no prerequisite.
    prerequisites: list[list[str]] = Field(default_factory=list)
    prerequisites_raw: str | None = None
    prerequisite_status: Literal[
        "verified",
        "draft_unverified",
        "unresolved_external",
        "conflict",
        "unknown",
        "transcribed",
        "source_conflict",
    ] = "draft_unverified"
    prerequisite_variants: list[list[list[str]]] = Field(default_factory=list)
    external_prerequisite_codes: list[str] = Field(default_factory=list)
    choice_group_ids: list[str] = Field(default_factory=list)
    graduation_path_ids: list[str] = Field(default_factory=list)
    source_page: int | None = None
    source_rows: list[int] = Field(default_factory=list)
    year: int | None = Field(default=None, ge=1, description="Năm học có nguồn")
    suggested_term: int | None = Field(default=None, ge=1, description="Học kỳ đề xuất có nguồn")
    topics: list[str] | None = None
    orientation: Literal["theory", "practice", "research"] | None = None
    difficulty: Literal["easy", "moderate", "advanced"] | None = None
    workload: Literal["light", "moderate", "heavy"] | None = None
    description: str | None = None
    career_paths: list[str] | None = None
    source_status: Literal["verified", "draft_unverified"] = "draft_unverified"
    offering_status: Literal["unknown"] = "unknown"
    field_evidence: dict[str, list[dict]] = Field(default_factory=dict)


class Catalog(BaseModel):
    model_config = ConfigDict(extra="allow")

    program: Program
    courses: list[Course]
    metadata_schema_version: str | None = None
    vocabulary_version: str | None = None
    vocabulary: dict | None = None


class StructuredPreference(BaseModel):
    """Preference đã chuẩn hóa từ câu chat hoặc do client gửi trực tiếp.

    Các giá trị không có bằng chứng trong catalog được giữ ở dạng tùy chọn;
    chúng không được dùng để khẳng định một môn có workload hay độ khó cụ thể.
    """

    raw_goal: str = Field(default="", max_length=500)
    workload: Literal["light", "moderate", "heavy"] | None = None
    difficulty: Literal["easy", "moderate", "advanced"] | None = None
    orientation: Literal["theory", "practice", "research"] | None = None
    interest_topics: list[str] = Field(default_factory=list, max_length=20)
    career_paths: list[str] = Field(default_factory=list, max_length=20)
    career_goal: str | None = Field(default=None, max_length=200)
    target_credits: int | None = Field(default=None, ge=1, le=30)
    target_course_count: int | None = Field(default=None, ge=1, le=20)
    course_type: Literal["required", "elective"] | None = None
    course_type_mode: Literal["prefer", "only"] = "prefer"
    prerequisite_tolerance: Literal["low", "medium", "high"] | None = None


class RankingWeights(BaseModel):
    """Trọng số xếp hạng; tổng trọng số được chuẩn hóa khi chấm điểm."""

    topic: float = Field(default=0.6, ge=0, le=1)
    keyword: float = Field(default=0.25, ge=0, le=1)
    course_type: float = Field(default=0.15, ge=0, le=1)
    orientation: float = Field(default=0.1, ge=0, le=1)
    difficulty: float = Field(default=0.1, ge=0, le=1)
    workload: float = Field(default=0.1, ge=0, le=1)
    career: float = Field(default=0.1, ge=0, le=1)

    @model_validator(mode="after")
    def require_positive_total(self) -> "RankingWeights":
        if sum(self.model_dump().values()) <= 0:
            raise ValueError("Ít nhất một ranking weight phải lớn hơn 0")
        return self


class RecommendationRequest(BaseModel):
    program_id: str
    passed_course_codes: list[str] = Field(default_factory=list)
    failed_course_codes: list[str] = Field(default_factory=list)
    goal: str = Field(default="", max_length=500)
    max_credits: int = Field(default=18, ge=1, le=30)
    credit_tolerance: int = Field(default=2, ge=0, le=5)
    target_remaining_terms: int | None = Field(default=None, ge=1, le=20)
    limit: int = Field(default=5, ge=1, le=20)
    selected_track_id: str | None = None
    selected_graduation_path_id: str | None = None
    preference: StructuredPreference | None = None
    ranking_weights: RankingWeights | None = None
    form_input: FormInput | None = None
    include_narrative: bool = Field(default=False, strict=True)
    thesis_min_gpa4: float | None = Field(default=None, ge=0.01, le=4.0)
    allow_co_enrollment: bool = Field(default=False, strict=True)
    in_progress_course_codes: list[str] = Field(default_factory=list, max_length=30)
    improvement_course_codes: list[str] = Field(default_factory=list, max_length=30)
    include_improvements: bool = Field(default=False, strict=True)
    pinned_course_codes: list[str] = Field(default_factory=list, max_length=20)
    excluded_course_codes: list[str] = Field(default_factory=list, max_length=50)
    language: Literal["vi", "en"] = "vi"
    # Chỉ chatbot "Gợi ý kỳ tới" bật ba cờ này; mặc định giữ cách chọn cũ.
    required_first: bool = Field(default=False, strict=True)
    solo_thesis: Literal["keep_terms", "add_term"] | None = None
    # Sinh viên tự kéo thanh 10–30 tín chỉ, nên trần khung học kỳ chính chỉ còn là lời nhắc trên trang.
    wide_credit_range: bool = Field(default=False, strict=True)


class WhatIfRequest(RecommendationRequest):
    """Request xếp hạng lại trên cùng eligibility với bộ trọng số mới."""

    ranking_weights: RankingWeights = Field(default_factory=RankingWeights)


class PlanExplanation(BaseModel):
    """Giải thích tổng thể cho bộ môn học được đề xuất trong học kỳ."""

    model_config = ConfigDict(extra="forbid")

    headline: str = Field(min_length=1, max_length=200)
    bundle_rationale: str = Field(min_length=1, max_length=1000)
    highlights: list[str] = Field(default_factory=list, max_length=5)
    caveats: list[str] = Field(default_factory=list, max_length=5)
    explanation_source: Literal["deterministic_fallback", "llm_grounded"] = "deterministic_fallback"


class CourseRef(BaseModel):
    code: str
    name: str
    name_en: str | None = None


class RecommendedCourse(BaseModel):
    code: str
    name: str
    credits: int
    reason: str
    rank: int = Field(default=0, ge=0)
    score: float = Field(default=0.0, ge=0.0, le=1.0)
    fit_probability: float | None = Field(default=None, ge=0.0, le=1.0)
    match_score_pct: int | None = Field(default=None, ge=0, le=100)
    is_retake: bool = False
    is_improvement: bool = False
    is_pinned: bool = False
    transcript_signals: list[str] = Field(default_factory=list)
    eligibility_reason: list[str] = Field(default_factory=list)
    fit_reason: str = "Chưa có dữ liệu đủ để xác định mức độ phù hợp chi tiết."
    source_status: str = "unknown"
    offering_status: str = "unknown"
    name_en: str | None = None
    requirement_type: str | None = None
    # Tên nhóm tự chọn của môn; None với môn không phải tự chọn.
    group_name: str | None = None
    # Môn đang học mà tiên quyết của môn này đang dựa vào (chưa đạt thật).
    needs_in_progress: list[CourseRef] = Field(default_factory=list)
    # Môn chưa học trong hướng đã chọn mà môn này mở khóa trực tiếp.
    unlocks: list[CourseRef] = Field(default_factory=list)
    # Môn có thuộc hướng học đã chọn không; None khi chưa chọn hướng hoặc môn thiếu dữ liệu chủ đề.
    fits_direction: bool | None = None
    # Môn tiên quyết học cùng kỳ (chỉ chatbot); vắng mặt khi rỗng để trang khác nhận đúng dữ liệu cũ.
    studied_with: list[str] = Field(default_factory=list, exclude_if=lambda value: not value)


class PrerequisiteAlertCourse(BaseModel):
    code: str
    name: str
    name_en: str | None = None
    requirement: Literal["required", "graduation"]


PrerequisiteAlertReason = Literal[
    "prerequisite_unknown",
    "prerequisite_conflict",
    "prerequisite_unverified",
    "course_source_unverified",
    "prerequisite_not_in_catalog",
    "choice_group_full",
    "track_or_path_mismatch",
    "dependency_cycle",
]


class PrerequisiteAlert(BaseModel):
    severity: Literal["blocked", "extra_course"]
    root_code: str
    root_name: str
    root_name_en: str | None = None
    reason: PrerequisiteAlertReason
    chain: list[str]
    affected: list[PrerequisiteAlertCourse]
    alternative_path_ids: list[str] = Field(default_factory=list)


class RecommendationResponse(BaseModel):
    program_id: str
    catalog_status: str
    recommendations: list[RecommendedCourse]
    eligible_count: int
    target_credits: int | None = None
    selected_credits: int = 0
    credit_tolerance: int = 2
    warnings: list[str] = Field(default_factory=list)
    preference: StructuredPreference = Field(default_factory=StructuredPreference)
    ranking_backend: str = "deterministic-keyword-v1"
    ranking_version: str = "v1"
    blocked_summary: dict[str, int] = Field(default_factory=dict)
    ranking_weights: RankingWeights = Field(default_factory=RankingWeights)
    what_if: bool = False
    intent: IntentDiagnostics = Field(default_factory=IntentDiagnostics)
    plan_explanation: PlanExplanation | None = None
    prerequisite_alerts: list[PrerequisiteAlert] = Field(default_factory=list)


class BlockedReason(BaseModel):
    kind: Literal[
        "missing_prerequisites",
        "choice_group_full",
        "credits_exceeded",
        "source_conflict",
        "track_mismatch",
        "graduation_path_mismatch",
        "prerequisite_unknown",
        "prerequisite_unverified",
        "catalog_unverified",
        "course_source_unverified",
    ]
    message: str
    missing_prerequisites: list[list[str]] = Field(default_factory=list)


class BlockedCourse(BaseModel):
    code: str
    name: str
    credits: int
    block: str
    reasons: list[BlockedReason] = Field(default_factory=list)


class EligibilityResult(BaseModel):
    program_id: str
    eligible_courses: list[Course]
    blocked_courses: list[BlockedCourse]
    completed_course_codes: list[str]
    total_eligible: int
    total_blocked: int
    total_completed: int
    eligible_reasons: dict[str, list[str]] = Field(default_factory=dict)


class EligibilityRequest(BaseModel):
    program_id: str
    passed_course_codes: list[str] = Field(default_factory=list)
    max_credits: int = Field(default=30, ge=1, le=50)
    selected_track_id: str | None = None
    selected_graduation_path_id: str | None = None
