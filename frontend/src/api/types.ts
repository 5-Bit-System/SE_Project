export type Role = 'student' | 'admin';

export interface AccountPrincipal {
  account_id: string;
  session_id?: string;
  role: Role;
  vnu_subject?: string | null;
  username?: string;
  email?: string;
  display_name?: string;
  student_code?: string;
  must_change_password?: boolean;
  expires_in?: number;
}

export interface SessionResponse {
  authenticated: boolean;
  account?: AccountPrincipal;
  csrf_token?: string;
}

export interface PortalConnectionStatus {
  linked: boolean;
  connected: boolean;
}

export interface TranscriptAttempt {
  row_key?: string;
  code: string;
  name?: string;
  credits?: number | string;
  term?: string;
  semester?: string;
  grade4?: number | string | null;
  grade10?: number | string | null;
  letter?: string | null;
  status?: string;
}

export interface PortalProfileResponse {
  subject: string | null;
  profile: Record<string, unknown>;
  display_profile?: { name?: string };
  display_names?: Record<string, string>;
  snapshot: {
    digest?: string;
    completeness?: string;
    attempts?: TranscriptAttempt[];
    source_summary?: string[][];
    summary?: Record<string, unknown>;
    gpa4?: number | null;
    cumulative_gpa4?: number | null;
    [key: string]: unknown;
  } | null;
  fetched_at: string | null;
  last_synced_at: string | null;
  expires_in?: number;
  latest_collection?: Record<string, unknown> | null;
}

export interface PortalSyncJob {
  job_id?: string;
  state: string;
  stage?: string;
  detail?: string;
  error?: string;
  warning?: string | null;
}

export interface ProgramCatalogMetadata {
  program_id: string;
  name: string;
  total_credits: number;
  course_count?: number;
  catalog_status: string;
  catalog_revision?: string | null;
  cohort?: string | null;
  source_file?: string;
  source_pages?: string;
}

export interface ProgramBindingRecord {
  program_id: string;
  cohort: number;
  catalog_revision: string;
  verified?: boolean;
  policy_version?: string;
  confirmation_method?: string;
  source_scope?: string;
  evidence_ref?: string;
  confirmed_at?: string;
}

export interface AcademicProgramResponse {
  programs: Array<{
    program_id: string;
    name: string;
    total_credits: number;
    catalog_revision: string;
    catalog_status: string;
  }>;
  cohorts: number[];
  suggested_program_id: string | null;
  program_candidates: string[];
  suggested_cohort: number | null;
  source_program: string | null;
  source_cohort: string | null;
  source_scope: string;
  snapshot_digest: string | null;
  policy_version: string;
  policy_source?: string;
  binding: ProgramBindingRecord | null;
  resolved_binding: ProgramBindingRecord | null;
}

export interface ProgressItem {
  id: string;
  name: string;
  earned_credits: number;
  required_credits: number | null;
  remaining_credits: number | null;
}

export interface CurriculumProgress {
  program_id: string;
  total: ProgressItem;
  blocks: ProgressItem[];
  choice_groups: ProgressItem[];
  track?: ProgressItem | null;
  graduation_path?: ProgressItem | null;
  selected_track_id?: string | null;
  selected_graduation_path_id?: string | null;
  warnings?: string[];
}

export interface AcademicProgressResponse {
  context_revision: string;
  gpa: number | null;
  gpa_source: string;
  progress: CurriculumProgress;
}

export interface AcademicContextResponse {
  status: string;
  revision: string;
  blocking_reasons: string[];
  completed_course_codes?: string[];
  outcomes?: Array<{ code: string; state: string; letter?: string | null }>;
  [key: string]: unknown;
}

export interface GpaOutlookItem {
  code: string;
  name: string;
  credits: number;
  current_letter: string;
  current_grade4: number;
  min_letter: string | null;
  min_grade4: number | null;
  impact: number;
  needs_retake: boolean;
}

export interface GpaGateInfo {
  gate_kind?: string;
  label?: string;
  min_gpa4: number | null;
  status: string;
  verified?: boolean;
  user_configured?: boolean;
  note?: string;
}

export interface GpaOutlookResponse {
  context_revision: string;
  policy_version: string;
  outlook: {
    state: string;
    target: number;
    current_gpa4: number | null;
    counted_credits: number;
    future_credits: number;
    max_gpa4: number | null;
    required_level: string | null;
    max_gpa4_after_all_improvements?: number | null;
    notes?: string[];
    items: GpaOutlookItem[];
  };
  gates: Record<string, GpaGateInfo>;
}

export interface CourseStatusItem {
  code: string;
  name: string;
  name_en?: string | null;
  credits: number;
  requirement_type?: string;
  counted_in_total?: boolean;
  groups?: ProgressItem[];
  reasons?: Array<{ kind?: string; message?: string; missing_prerequisites?: string[][] }>;
  eligibility_basis?: string | null;
  is_retake?: boolean;
  is_improvable?: boolean;
  suggested?: boolean;
  [key: string]: unknown;
}

export interface CourseStatusResponse {
  status: string;
  context_revision?: string;
  program_id?: string;
  program_name?: string;
  catalog_status?: string;
  blocking_reasons?: string[];
  courses?: {
    completed: CourseStatusItem[];
    eligible: CourseStatusItem[];
    blocked: CourseStatusItem[];
  } | null;
  progress?: CurriculumProgress | null;
  plan?: {
    max_credits: number;
    suggested_credits: number;
    course_codes: string[];
    offering_status?: string;
  } | null;
  selections?: {
    tracks: Array<{ id: string; name: string }>;
    paths: Array<{ id: string; name: string }>;
    track_required: boolean;
    path_required: boolean;
  };
  prerequisite_courses?: Record<string, { name: string; name_en?: string | null }>;
  plan_basis?: string;
  [key: string]: unknown;
}

export interface SemesterPlan {
  id: string;
  title: string;
  academic_year_start: number;
  semester: number;
  max_credits: number;
  selected_track_id?: string | null;
  selected_graduation_path_id?: string | null;
  course_codes: string[];
  total_credits?: number;
  version: number;
  basis?: string;
  status?: string;
  warnings?: string[];
  updated_at?: string;
}

export interface PlanExplanation {
  headline: string;
  bundle_rationale: string;
  highlights: string[];
  caveats: string[];
  explanation_source: 'deterministic_fallback' | 'llm_grounded';
}

export interface RecommendedCourse {
  code: string;
  name: string;
  credits: number;
  reason: string;
  rank: number;
  score: number;
  fit_probability?: number | null;
  match_score_pct?: number | null;
  is_retake: boolean;
  is_improvement: boolean;
  is_pinned: boolean;
  transcript_signals: string[];
  eligibility_reason: string[];
  fit_reason: string;
  source_status: string;
  offering_status: string;
}

export interface RecommendationFormInput {
  values: Record<string, unknown>;
  explicit_fields: string[];
}

export interface RecommendationRequestPayload {
  program_id: string;
  expected_revision: string;
  selected_track_id?: string | null;
  selected_graduation_path_id?: string | null;
  goal?: string;
  form_input?: RecommendationFormInput;
  max_credits?: number;
  target_credits?: number | null;
  credit_tolerance?: number;
  target_term?: string | null;
  pinned_course_codes?: string[];
  excluded_course_codes?: string[];
  use_shared_intent?: boolean;
  scoring_weights?: Record<string, number>;
  [key: string]: unknown;
}

export interface RecommendationVariantsRequestPayload extends RecommendationRequestPayload {
  variants?: Record<string, Record<string, number>>;
  primary_variant?: string;
}

export interface RecommendationIntentInfo {
  status?: 'ready' | 'needs_clarification' | string;
  questions?: string[];
  needs_clarification?: boolean;
  clarification_question?: string | null;
  field_sources?: Record<string, string>;
  requested_course_codes?: string[];
  excluded_course_codes?: string[];
  interest_topics?: string[];
  [key: string]: unknown;
}

export interface RecommendationResponse {
  program_id: string;
  catalog_status: string;
  recommendations: RecommendedCourse[];
  eligible_count: number;
  target_credits?: number | null;
  selected_credits: number;
  credit_tolerance: number;
  warnings: string[];
  ranking_backend: string;
  ranking_version: string;
  blocked_summary: Record<string, number>;
  what_if: boolean;
  intent?: RecommendationIntentInfo;
  plan_explanation?: PlanExplanation | null;
}

export interface RecommendationVariantsResponse {
  context_revision: string;
  variants: Record<string, RecommendationResponse>;
}

export type HUSMajor =
  | 'mathematics'
  | 'mathematics_informatics'
  | 'computer_science'
  | 'data_science';

export interface HUSConfigResponse {
  majors: Array<{ id: HUSMajor; label: string; version: string }>;
  release_id?: string;
  release_sha256?: string;
  llm_rewrite_available: boolean;
  llm_rewrite_provider?: string | null;
  answer_policy?: string;
  llm_auto?: boolean;
  llm_quota_exhausted?: boolean;
}

export interface HUSQuestionCatalogItem {
  id: string;
  question: string;
  scope_label?: string;
  course_label?: string;
  request?: Record<string, unknown>;
}

export interface HUSQuestionCatalogGroup {
  id: string;
  title: string;
  note?: string;
  questions: HUSQuestionCatalogItem[];
}

export interface HUSQuestionCatalogResponse {
  groups: HUSQuestionCatalogGroup[];
}

export type HUSDataset = 'f1' | 'f2' | 'f3';

export interface HUSCitation {
  citation_id: string;
  dataset: HUSDataset | string;
  label: string;
  display_label: string;
  quote: string;
  evidence_kind: string;
  source_id?: string | null;
  open_url?: string | null;
  source_url?: string | null;
  document_sha256?: string | null;
  pdf_page?: number | null;
  pdf_pages?: number[];
  availability: string;
  availability_note?: string | null;
  review_status?: string;
  content_origin?: string;
  locator?: Record<string, unknown>;
  metadata?: Record<string, unknown>;
  media_type?: string | null;
}

export interface HUSSourceChoice {
  source_id: string;
  version: string;
  program_variant?: string | null;
  label: string;
  review_status: string;
}

export interface HUSConversationTurnContext {
  major: HUSMajor;
  version: string;
  release_id: string;
  dataset?: HUSDataset | null;
  course_code?: string | null;
  evidence_ids?: string[];
}

export interface HUSConversationTurn {
  question: string;
  reply: string;
  context: HUSConversationTurnContext;
}

export interface HUSCourseContext {
  major: HUSMajor;
  version: string;
  course_code: string;
}

export interface HUSAnswer {
  reply: string;
  status: 'answered' | 'no_information' | 'needs_clarification';
  dataset?: HUSDataset | null;
  major: HUSMajor;
  version?: string | null;
  citations: HUSCitation[];
  facts?: Record<string, unknown>;
  warnings: string[];
  release_id?: string | null;
  release_sha256?: string | null;
  generated_reference_allowed?: boolean;
  diagnostic?: Record<string, unknown> | null;
  source_choices?: HUSSourceChoice[];
}

export interface HUSChatReply {
  mode?: 'basic_chat' | 'hus_rag';
  reply: string;
  hus_answer?: HUSAnswer | null;
  generation?: {
    mode?: string;
    provider?: string | null;
    model?: string | null;
    fallback_reason?: string | null;
    [key: string]: unknown;
  } | null;
  interpretation?: Record<string, unknown> | null;
  status?: 'answered' | 'no_information' | 'needs_clarification';
  dataset?: HUSDataset | null;
  major?: HUSMajor;
  version?: string | null;
  citations?: HUSCitation[];
  facts?: Record<string, unknown>;
  warnings?: string[];
  release_id?: string | null;
  generation_mode?: string | null;
  source_choices?: HUSSourceChoice[];
  turn_context?: HUSConversationTurnContext | null;
}

export interface HUSChatSessionSummary {
  session_id: string;
  major: HUSMajor;
  title: string;
  message_count: number;
  created_at: string;
  updated_at: string;
  preview: string;
}

export interface HUSChatSessionMessage {
  role: 'user' | 'assistant';
  text: string;
  citations: HUSCitation[];
  generation_mode?: string | null;
  timestamp?: string | null;
  context?: HUSConversationTurnContext | null;
}

export interface HUSChatSessionDetail {
  account_id: string;
  session_id: string;
  major: HUSMajor;
  title: string;
  created_at: string;
  updated_at: string;
  messages: HUSChatSessionMessage[];
}

export interface AnnouncementItem {
  id: string;
  title: string;
  content: string;
  audience: string;
  status: string;
  source_label?: string;
  source_url?: string;
  published_at?: string | null;
  expires_at?: string | null;
  created_at?: string;
}

export interface AdminUserSummary {
  account_id: string;
  vnu_subject?: string | null;
  username?: string;
  email?: string;
  display_name?: string;
  role: Role;
  is_active: boolean;
  created_at?: string;
  last_login_at?: string | null;
  student_code?: string | null;
}

export interface CatalogRevisionSummary {
  revision_id: string;
  program_id: string;
  cohort?: string | null;
  version_title: string;
  status: string;
  is_active: boolean;
  created_at: string;
  source_filename?: string | null;
}

export interface CrawledDocumentItem {
  id: string;
  title: string;
  major?: string | null;
  doc_type?: string | null;
  status: string;
  source_url?: string | null;
  created_at?: string;
  updated_at?: string;
  metadata_json?: Record<string, unknown>;
}

export interface AuditLogItem {
  id: string;
  action: string;
  actor_id?: string;
  actor_email?: string;
  target_type?: string;
  target_id?: string;
  reason?: string;
  created_at: string;
  details?: Record<string, unknown>;
}
