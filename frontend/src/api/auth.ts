import { apiFetch } from './client';
import type { SessionResponse } from './types';

export const authApi = {
  getSession: () => apiFetch<SessionResponse>('/auth/session'),
  signIn: (payload: { username: string; password: string }) =>
    apiFetch<{
      authenticated: boolean;
      role: 'admin' | 'student';
      requires_2fa?: boolean;
      warning?: string | null;
    }>('/auth/signin', { method: 'POST', body: payload }),
  logout: () => apiFetch<{ logged_out: boolean }>('/auth/logout', { method: 'POST' }),
  changePassword: (payload: { current_password: string; new_password: string }) =>
    apiFetch<{ changed: boolean }>('/me/password', { method: 'POST', body: payload }),
};
