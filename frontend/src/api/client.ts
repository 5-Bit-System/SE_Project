/**
 * Cross-origin API client for the separated React frontend.
 * Always communicates with the FastAPI backend via VITE_API_BASE_URL,
 * sending credentials ('include') and X-CSRF-Token for mutating requests.
 */

export function resolveApiBaseUrl(rawBase: string | undefined, isDev: boolean): string {
  if (rawBase !== undefined) {
    return rawBase.trim().replace(/\/+$/, '');
  }
  return isDev ? 'http://127.0.0.1:8000' : '';
}

export const API_BASE_URL = resolveApiBaseUrl(
  import.meta.env.VITE_API_BASE_URL as string | undefined,
  Boolean(import.meta.env.DEV),
);

let currentCsrfToken: string | null = null;

export function setCsrfToken(token: string | null): void {
  currentCsrfToken = token;
}

export function getCsrfToken(): string | null {
  return currentCsrfToken;
}

export function apiUrl(path: string, baseUrl: string = API_BASE_URL): string {
  if (/^https?:\/\//i.test(path)) {
    return path;
  }
  const normalized = path.startsWith('/') ? path : `/${path}`;
  return `${baseUrl}${normalized}`;
}

export class ApiError extends Error {
  status: number;
  detail: string;
  payload: unknown;

  constructor(status: number, detail: string, payload?: unknown) {
    super(detail);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
    this.payload = payload;
  }
}

export interface ApiFetchOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  body?: unknown;
  signal?: AbortSignal;
  headers?: Record<string, string>;
}

export async function apiFetch<T>(path: string, options: ApiFetchOptions = {}): Promise<T> {
  const method = options.method ?? 'GET';
  const headers: Record<string, string> = {
    Accept: 'application/json',
    ...options.headers,
  };

  if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json';
  }

  if (method !== 'GET' && currentCsrfToken) {
    headers['X-CSRF-Token'] = currentCsrfToken;
  }

  const response = await fetch(apiUrl(path), {
    method,
    credentials: 'include',
    cache: 'no-store',
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
    signal: options.signal,
  });

  const text = await response.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = text;
    }
  }

  if (!response.ok) {
    const detail =
      typeof parsed === 'object' && parsed !== null && 'detail' in parsed
        ? String((parsed as { detail: unknown }).detail)
        : typeof parsed === 'string' && parsed
          ? parsed
          : `HTTP ${response.status}`;
    throw new ApiError(response.status, detail, parsed);
  }

  return parsed as T;
}
