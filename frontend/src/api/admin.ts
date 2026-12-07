import { apiFetch } from './client';
import type {
  AdminUserSummary,
  AnnouncementItem,
  AuditLogItem,
  CatalogRevisionSummary,
  CrawledDocumentItem,
  ProgramCatalogMetadata,
} from './types';

export const adminApi = {
  getOverview: () => apiFetch<Record<string, unknown>>('/admin/overview'),
  getInsights: () => apiFetch<Record<string, unknown>>('/admin/insights'),
  getHealthMetrics: (window = '24h') =>
    apiFetch<Record<string, unknown>>(`/admin/metrics/health?window=${encodeURIComponent(window)}`),
  listPrograms: () => apiFetch<ProgramCatalogMetadata[]>('/admin/programs'),
  listCourses: (programId: string) =>
    apiFetch<Array<Record<string, unknown>>>(
      `/admin/courses?program_id=${encodeURIComponent(programId)}`,
    ),
  listRevisions: (params?: { program_id?: string; status?: string }) => {
    const sp = new URLSearchParams();
    if (params?.program_id) sp.set('program_id', params.program_id);
    if (params?.status) sp.set('status', params.status);
    const q = sp.toString();
    return apiFetch<CatalogRevisionSummary[]>(`/admin/catalog-revisions${q ? `?${q}` : ''}`);
  },
  getRevisionValidation: (revisionId: string) =>
    apiFetch<Record<string, unknown>>(
      `/admin/catalog-revisions/${encodeURIComponent(revisionId)}/validation`,
    ),
  validateRevision: (revisionId: string) =>
    apiFetch<Record<string, unknown>>(
      `/admin/catalog-revisions/${encodeURIComponent(revisionId)}/validate`,
      { method: 'POST' },
    ),
  getRevisionDiff: (revisionId: string) =>
    apiFetch<Record<string, unknown>>(
      `/admin/catalog-revisions/${encodeURIComponent(revisionId)}/diff`,
    ),
  getRevisionProvenance: (revisionId: string) =>
    apiFetch<Record<string, unknown>>(
      `/admin/catalog-revisions/${encodeURIComponent(revisionId)}/provenance`,
    ),
  approveRevision: (revisionId: string, reason: string) =>
    apiFetch<Record<string, unknown>>(
      `/admin/catalog-revisions/${encodeURIComponent(revisionId)}/approve`,
      { method: 'POST', body: { reason } },
    ),
  publishRevision: (revisionId: string, reason: string) =>
    apiFetch<Record<string, unknown>>(
      `/admin/catalog-revisions/${encodeURIComponent(revisionId)}/publish`,
      { method: 'POST', body: { reason, linked_document_ids: [] } },
    ),
  rollbackRevision: (revisionId: string, reason: string) =>
    apiFetch<Record<string, unknown>>(
      `/admin/catalog-revisions/${encodeURIComponent(revisionId)}/rollback`,
      { method: 'POST', body: { reason } },
    ),
  previewRecommendations: (payload: {
    program_id: string;
    passed_course_codes: string[];
    max_credits: number;
    goal: string;
  }) =>
    apiFetch<Record<string, unknown>>('/admin/recommendations/preview', {
      method: 'POST',
      body: payload,
    }),
  listCrawlerDocuments: (status?: string) =>
    apiFetch<CrawledDocumentItem[]>(
      `/admin/crawler/documents${status ? `?status=${encodeURIComponent(status)}` : ''}`,
    ),
  approveCrawlerDocument: (docId: string, reason: string) =>
    apiFetch<Record<string, unknown>>(
      `/admin/crawler/documents/${encodeURIComponent(docId)}/approve`,
      { method: 'POST', body: { reason } },
    ),
  rejectCrawlerDocument: (docId: string, reason: string) =>
    apiFetch<Record<string, unknown>>(
      `/admin/crawler/documents/${encodeURIComponent(docId)}/reject`,
      { method: 'POST', body: { reason } },
    ),
  listUsers: () => apiFetch<{ users?: AdminUserSummary[] } | AdminUserSummary[]>('/admin/users'),
  patchUser: (accountId: string, payload: { is_active?: boolean; role?: string }) =>
    apiFetch<Record<string, unknown>>(`/admin/users/${encodeURIComponent(accountId)}`, {
      method: 'PATCH',
      body: payload,
    }),
  listAuditLogs: (limit = 50) =>
    apiFetch<{ logs?: AuditLogItem[]; items?: AuditLogItem[] } | AuditLogItem[]>(
      `/admin/audit-logs?limit=${limit}`,
    ),
  listAnnouncements: () => apiFetch<AnnouncementItem[]>('/admin/announcements'),
  createAnnouncement: (payload: {
    title: string;
    content: string;
    audience: string;
    source_label?: string;
    source_url?: string;
  }) => apiFetch<AnnouncementItem>('/admin/announcements', { method: 'POST', body: payload }),
  publishAnnouncement: (id: string) =>
    apiFetch<Record<string, unknown>>(`/admin/announcements/${encodeURIComponent(id)}/publish`, {
      method: 'POST',
    }),
  expireAnnouncement: (id: string) =>
    apiFetch<Record<string, unknown>>(`/admin/announcements/${encodeURIComponent(id)}/expire`, {
      method: 'POST',
    }),
  deleteAnnouncement: (id: string) =>
    apiFetch<Record<string, unknown>>(`/admin/announcements/${encodeURIComponent(id)}`, {
      method: 'DELETE',
    }),
};
