import { describe, test } from '@e2e-dev/web';
import { expect } from 'e2e';
import type { Browser } from '@e2e-dev/web';
import type { APIRequest } from 'e2e';

type ChatReply = {
  mode: string;
  reply: string;
  hus_answer: { status: string; dataset: string; facts: Record<string, unknown> } | null;
};

// The browser holds the httpOnly session cookie; API calls reuse it plus the CSRF token the app hands out.
async function signedHeaders(browser: Browser, baseUrl: string, request: APIRequest): Promise<Record<string, string>> {
  const cookies = await browser.cookies(baseUrl);
  if (cookies.length === 0) throw new Error('not signed in: the app has no cookies');
  const cookie = cookies.map((c) => `${c.name}=${c.value}`).join('; ');
  const session = await request.get(`${baseUrl}/auth/session`, { headers: { cookie } });
  const { csrf_token } = (await session.json()) as { csrf_token: string };
  return { cookie, 'x-csrf-token': csrf_token, origin: baseUrl, 'content-type': 'application/json' };
}

describe('backend API', { tags: ['api'] }, () => {
  test('health endpoint answers ok', async ({ app, request }) => {
    const response = await request.get(`${app.baseUrl}/health`);

    expect(response.status).toBe(200);
  });

  test('readiness reports the RAG data and the LLM as ready', async ({ app, request }) => {
    const response = await request.get(`${app.baseUrl}/ready/details`);
    const body = (await response.json()) as { ready: boolean; subsystems: Record<string, any> };

    expect(response.status).toBe(200);
    expect(body.ready).toBe(true);
    expect(body.subsystems.hus_rag.ready).toBe(true);
    expect(body.subsystems.llm.llm_auto).toBe(true);
  });

  test('chat refuses a request without a session', async ({ app, request }) => {
    const response = await request.post(`${app.baseUrl}/hus/chat`, {
      json: { question: 'Giải tích 3 mấy tín chỉ?', major: 'computer_science' },
      headers: { origin: app.baseUrl },
    });

    expect(response.status).toBe(401);
  });

  describe('signed in', { session: 'student' }, () => {
    test('chat answers course credits from the F2 catalog', async ({ app, browser, request }) => {
      await app.open('/');
      const headers = await signedHeaders(browser, app.baseUrl, request);

      const response = await request.post(`${app.baseUrl}/hus/chat`, {
        json: { question: 'Giải tích 3 mấy tín chỉ?', major: 'computer_science' },
        headers,
      });
      const body = (await response.json()) as ChatReply;

      expect(response.status).toBe(200);
      expect(body.hus_answer?.status).toBe('answered');
      expect(body.hus_answer?.dataset).toBe('f2');
      expect(body.hus_answer?.facts.course_code).toBe('MAT2503');
      expect(body.reply).toContain('Số tín chỉ: 2 tín chỉ');
    });

    test('chat rejects an unknown major', async ({ app, browser, request }) => {
      await app.open('/');
      const headers = await signedHeaders(browser, app.baseUrl, request);

      const response = await request.post(`${app.baseUrl}/hus/chat`, {
        json: { question: 'Giải tích 3 mấy tín chỉ?', major: 'physics' },
        headers,
      });

      expect(response.status).toBe(422);
    });
  });
});
