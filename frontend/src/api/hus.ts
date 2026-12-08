import { apiFetch } from './client';
import type {
  HUSChatReply,
  HUSChatSessionDetail,
  HUSChatSessionSummary,
  HUSConfigResponse,
  HUSConversationTurn,
  HUSConversationTurnContext,
  HUSCourseContext,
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
    recent_turns?: HUSConversationTurn[];
    course_context?: HUSCourseContext;
  }) => apiFetch<HUSChatReply>('/hus/chat', { method: 'POST', body: payload }),
  listSessions: (major: HUSMajor) =>
    apiFetch<{ account_id: string; major: HUSMajor; sessions: HUSChatSessionSummary[] }>(
      `/hus/chat/sessions?major=${encodeURIComponent(major)}`,
    ),
  getSession: (sessionId: string, major: HUSMajor) =>
    apiFetch<HUSChatSessionDetail>(
      `/hus/chat/sessions/${encodeURIComponent(sessionId)}?major=${encodeURIComponent(major)}`,
    ),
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
      context?: HUSConversationTurnContext | null;
    },
  ) =>
    apiFetch<{ status: string; session_id: string; title: string; count: number }>(
      `/hus/chat/sessions/${encodeURIComponent(sessionId)}/messages`,
      { method: 'POST', body: payload },
    ),
  deleteSession: (sessionId: string, major: HUSMajor) =>
    apiFetch<{ deleted?: boolean }>(
      `/hus/chat/sessions/${encodeURIComponent(sessionId)}?major=${encodeURIComponent(major)}`,
      { method: 'DELETE' },
    ),
};
