import { apiFetch } from './client';
import type {
  HUSChatHistoryResponse,
  HUSChatReply,
  HUSConfigResponse,
  HUSMajor,
  HUSQuestionCatalogResponse,
  HUSQuestionPayload,
} from './types';

export const husApi = {
  getConfig: () => apiFetch<HUSConfigResponse>('/hus/config'),
  getQuestions: (major: HUSMajor, version: string, options?: { signal?: AbortSignal }) => {
    const sp = new URLSearchParams({ major, version });
    return apiFetch<HUSQuestionCatalogResponse>(`/hus/questions?${sp.toString()}`, {
      signal: options?.signal,
    });
  },
  chat: (payload: HUSQuestionPayload, options?: { signal?: AbortSignal }) =>
    apiFetch<HUSChatReply>('/hus/chat', {
      method: 'POST',
      body: payload,
      signal: options?.signal,
    }),
  getHistory: (major: HUSMajor, options?: { signal?: AbortSignal }) =>
    apiFetch<HUSChatHistoryResponse>(`/hus/chat/history?major=${encodeURIComponent(major)}`, {
      signal: options?.signal,
    }),
  clearHistory: (major?: HUSMajor) =>
    apiFetch<{ status: string }>(
      major ? `/hus/chat/history?major=${encodeURIComponent(major)}` : '/hus/chat/history',
      { method: 'DELETE' },
    ),
};
