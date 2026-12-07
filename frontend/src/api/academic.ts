import { apiFetch } from './client';
import type {
  AcademicContextResponse,
  AcademicProgramResponse,
  AcademicProgressResponse,
  AnnouncementItem,
  CourseStatusResponse,
  GpaOutlookResponse,
  PlanExplanation,
  ProgramCatalogMetadata,
  RecommendationRequestPayload,
  RecommendationResponse,
  RecommendationVariantsRequestPayload,
  RecommendationVariantsResponse,
  SemesterPlan,
} from './types';

function qs(params: Record<string, string | number | boolean | null | undefined>): string {
  const sp = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== '') {
      sp.set(key, String(value));
    }
  }
  const s = sp.toString();
  return s ? `?${s}` : '';
}

export const academicApi = {
  listPrograms: () => apiFetch<ProgramCatalogMetadata[]>('/programs'),
  getAcademicProgram: () => apiFetch<AcademicProgramResponse>('/me/academic-program'),
  confirmAcademicProgram: (payload: {
    program_id: string;
    cohort: number;
    expected_catalog_revision: string;
    expected_snapshot_digest: string;
    expected_source_scope: string;
    confirm: true;
  }) =>
    apiFetch<{ confirmed: boolean; program_id: string; cohort: number }>('/me/academic-program', {
      method: 'POST',
      body: payload,
    }),
  getAcademicContext: (params: {
    program_id: string;
    selected_track_id?: string;
    selected_graduation_path_id?: string;
  }) => apiFetch<AcademicContextResponse>(`/me/academic-context${qs(params)}`),
  getProgress: (params: {
    program_id: string;
    selected_track_id?: string;
    selected_graduation_path_id?: string;
  }) => apiFetch<AcademicProgressResponse>(`/me/academic-progress${qs(params)}`),
  getCourseStatus: (params?: {
    max_credits?: number;
    selected_track_id?: string;
    selected_graduation_path_id?: string;
  }) => apiFetch<CourseStatusResponse>(`/me/course-status${qs(params ?? {})}`),
  getGpaOutlook: (params: {
    program_id: string;
    target: number;
    future_credits?: number;
    improve_failed?: boolean;
    thesis_min_gpa4?: number;
    selected_track_id?: string;
    selected_graduation_path_id?: string;
  }) => apiFetch<GpaOutlookResponse>(`/me/gpa-outlook${qs(params)}`),
  runGpaWhatIf: (payload: {
    program_id: string;
    expected_revision: string;
    target: number;
    assumptions: Record<string, string>;
    future_credits?: number;
    future_pinned?: Array<{ code: string; name?: string; credits: number; letter: string }>;
    improve_failed?: boolean;
    thesis_min_gpa4?: number;
    selected_track_id?: string;
    selected_graduation_path_id?: string;
  }) => apiFetch<Record<string, unknown>>('/me/gpa-what-if', { method: 'POST', body: payload }),
  recommend: (payload: RecommendationRequestPayload, signal?: AbortSignal) =>
    apiFetch<{ context_revision?: string } & RecommendationResponse>('/me/recommendations', {
      method: 'POST',
      body: payload,
      signal,
    }),
  recommendVariants: (payload: RecommendationVariantsRequestPayload, signal?: AbortSignal) =>
    apiFetch<RecommendationVariantsResponse>('/me/recommendations/variants', {
      method: 'POST',
      body: payload,
      signal,
    }),
  explainBundle: (payload: Record<string, unknown>, signal?: AbortSignal) =>
    apiFetch<{ context_revision?: string; plan_explanation: PlanExplanation }>(
      '/me/recommendations/explain',
      { method: 'POST', body: payload, signal },
    ),
  listSemesterPlans: () => apiFetch<{ plans: SemesterPlan[] }>('/me/semester-plans'),
  createSemesterPlan: (payload: {
    title: string;
    academic_year_start: number;
    semester: number;
    max_credits: number;
    selected_track_id?: string | null;
    selected_graduation_path_id?: string | null;
    course_codes: string[];
    expected_basis: string;
  }) => apiFetch<SemesterPlan>('/me/semester-plans', { method: 'POST', body: payload }),
  updateSemesterPlan: (
    planId: string,
    payload: {
      title: string;
      academic_year_start: number;
      semester: number;
      max_credits: number;
      selected_track_id?: string | null;
      selected_graduation_path_id?: string | null;
      course_codes: string[];
      expected_basis: string;
      expected_version: number;
    },
  ) =>
    apiFetch<SemesterPlan>(`/me/semester-plans/${encodeURIComponent(planId)}`, {
      method: 'PUT',
      body: payload,
    }),
  deleteSemesterPlan: (planId: string, expectedVersion: number) =>
    apiFetch<{ deleted: boolean }>(
      `/me/semester-plans/${encodeURIComponent(planId)}?expected_version=${expectedVersion}`,
      { method: 'DELETE' },
    ),
  listAnnouncements: () => apiFetch<AnnouncementItem[]>('/academic/announcements'),
};
