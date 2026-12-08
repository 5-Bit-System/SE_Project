import { apiFetch } from './client';
import type { SessionResponse } from './types';

export const authApi = {
  getSession: () => apiFetch<SessionResponse>('/auth/session'),
  loginAdmin: (payload: { username?: string; email?: string; password: string }) =>
    apiFetch<{ authenticated: boolean }>('/auth/login', { method: 'POST', body: payload }),
  loginVnu: (payload: { username: string; password: string }) =>
    apiFetch<{ authenticated: boolean; warning?: string | null }>('/auth/vnu', {
      method: 'POST',
      body: payload,
    }),
  logout: () => apiFetch<{ logged_out: boolean }>('/auth/logout', { method: 'POST' }),
  changePassword: (payload: { current_password: string; new_password: string }) =>
    apiFetch<{ changed: boolean }>('/me/password', { method: 'POST', body: payload }),
};
