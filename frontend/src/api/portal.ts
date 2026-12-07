import { apiFetch } from './client';
import type {
  PortalConnectionStatus,
  PortalProfileResponse,
  PortalSyncJob,
} from './types';

export const portalApi = {
  getConnection: () => apiFetch<PortalConnectionStatus>('/me/portal-connection'),
  connect: (payload: { username: string; password: string }) =>
    apiFetch<{ connected: boolean; warning?: string | null }>('/me/portal-connection', {
      method: 'POST',
      body: payload,
    }),
  disconnect: () => apiFetch<{ disconnected?: boolean }>('/me/portal-connection', { method: 'DELETE' }),
  getProfile: () => apiFetch<PortalProfileResponse>('/me/profile'),
  startSync: () => apiFetch<PortalSyncJob>('/me/portal-sync', { method: 'POST' }),
  startReauth: (payload: { username: string; password: string }) =>
    apiFetch<PortalSyncJob>('/me/portal-reauth', { method: 'POST', body: payload }),
  getSyncJob: (jobId: string) => apiFetch<PortalSyncJob>(`/me/portal-sync/${encodeURIComponent(jobId)}`),
  cancelSyncJob: (jobId: string) =>
    apiFetch<{ cancelled?: boolean }>(`/me/portal-sync/${encodeURIComponent(jobId)}`, {
      method: 'DELETE',
    }),
  clearData: () => apiFetch<{ cleared?: boolean }>('/me/portal-data', { method: 'DELETE' }),
};
