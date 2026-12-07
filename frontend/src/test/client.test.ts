import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  API_BASE_URL,
  ApiError,
  apiFetch,
  apiUrl,
  resolveApiBaseUrl,
  setCsrfToken,
} from '../api/client';

describe('cross-origin API client', () => {
  afterEach(() => {
    setCsrfToken(null);
    vi.restoreAllMocks();
  });

  it('resolves relative paths against API_BASE_URL and preserves absolute URLs', () => {
    expect(apiUrl('/auth/session')).toBe(`${API_BASE_URL}/auth/session`);
    expect(apiUrl('health')).toBe(`${API_BASE_URL}/health`);
    expect(apiUrl('https://example.org/file.pdf')).toBe('https://example.org/file.pdf');
  });

  it('resolves same-origin empty base in production and defaults to localhost in dev', () => {
    expect(resolveApiBaseUrl('', false)).toBe('');
    expect(resolveApiBaseUrl(undefined, false)).toBe('');
    expect(resolveApiBaseUrl('', true)).toBe('');
    expect(resolveApiBaseUrl(undefined, true)).toBe('http://127.0.0.1:8000');
    expect(resolveApiBaseUrl('https://api.example.com///', false)).toBe('https://api.example.com');
    expect(apiUrl('/auth/session', '')).toBe('/auth/session');
    expect(apiUrl('hus/sources/abc', '')).toBe('/hus/sources/abc');
  });

  it('sends credentials: include and attaches X-CSRF-Token on POST', async () => {
    const mockFetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      text: async () => JSON.stringify({ ok: true }),
    });
    vi.stubGlobal('fetch', mockFetch);
    setCsrfToken('test-csrf-token');

    const result = await apiFetch<{ ok: boolean }>('/me/recommendations', {
      method: 'POST',
      body: { max_credits: 18 },
    });

    expect(result).toEqual({ ok: true });
    expect(mockFetch).toHaveBeenCalledTimes(1);
    const [calledUrl, init] = mockFetch.mock.calls[0];
    expect(calledUrl).toBe(`${API_BASE_URL}/me/recommendations`);
    expect(init.credentials).toBe('include');
    expect(init.headers['X-CSRF-Token']).toBe('test-csrf-token');
    expect(init.headers['Content-Type']).toBe('application/json');
  });

  it('throws ApiError with detail on HTTP error', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: false,
        status: 403,
        text: async () => JSON.stringify({ detail: 'origin_rejected' }),
      }),
    );

    await expect(apiFetch('/auth/session')).rejects.toMatchObject({
      name: 'ApiError',
      status: 403,
      detail: 'origin_rejected',
    } satisfies Partial<ApiError>);
  });
});
