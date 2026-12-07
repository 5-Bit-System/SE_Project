import { apiFetch } from './client';
import type {
  HUSChatReply,
  HUSChatSessionDetail,
  HUSChatSessionSummary,
  HUSConfigResponse,
  HUSMajor,
  HUSQuestionCatalogResponse,
} from './types';

export const husApi = {
  getConfig: () => apiFetch<HUSConfigResponse>('/hus/config'),
  getQuestions: (major: HUSMajor, version: string) => {
    const sp = new URLSearchParams({ major, version });
    return apiFetch<HUSQuestionCatalogResponse>(`/hus/questions?${sp.toString()}`);
  },
  chat: (payload: {
    question: string;
    major: HUSMajor;
    dataset?: 'auto' | 'f1' | 'f2' | 'f3';
    version?: string;
    course_code?: string;
    field?: string;
    group_key?: string;
    program_variant?: string;
    allow_generated_reference?: boolean;
    allow_llm_rewrite?: boolean;
    source_id?: string;
    conversation_history?: unknown[];
  }) => apiFetch<HUSChatReply>('/hus/chat', { method: 'POST', body: payload }),
  listSessions: (major: HUSMajor) =>
    apiFetch<{ account_id: string; major: HUSMajor; sessions: HUSChatSessionSummary[] }>(
      `/hus/chat/sessions?major=${encodeURIComponent(major)}`,
    ),
  getSession: (sessionId: string) =>
    apiFetch<HUSChatSessionDetail>(`/hus/chat/sessions/${encodeURIComponent(sessionId)}`),
  createSession: (payload: { major: HUSMajor; title?: string }) =>
    apiFetch<{ session: HUSChatSessionSummary }>('/hus/chat/sessions', {
      method: 'POST',
      body: payload,
    }),
  appendSessionMessage: (
    sessionId: string,
    payload: {
      major: HUSMajor;
      role: 'user' | 'assistant';
      text: string;
      citations?: unknown[];
      generation_mode?: string | null;
      context?: Record<string, unknown> | null;
    },
  ) =>
    apiFetch<{ status: string; session_id: string; title: string; count: number }>(
      `/hus/chat/sessions/${encodeURIComponent(sessionId)}/messages`,
      { method: 'POST', body: payload },
    ),
  deleteSession: (sessionId: string) =>
    apiFetch<{ deleted?: boolean }>(`/hus/chat/sessions/${encodeURIComponent(sessionId)}`, {
      method: 'DELETE',
    }),
};
