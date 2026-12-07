import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { API_BASE_URL } from '../api/client';
import { husApi } from '../api/hus';
import type {
  HUSChatReply,
  HUSChatSessionMessage,
  HUSCitation,
  HUSConfigResponse,
} from '../api/types';
import { I18nProvider } from '../contexts/I18nContext';
import { HusLookupTab } from '../features/student/HusLookupTab';
import {
  buildRecentTurns,
  buildTurnContextFromResponse,
  citationSourcePageURL,
  citationURL,
  displayReply,
  groupCitations,
  normalizeChatResponse,
} from '../features/student/husLookupUtils';

const VALID_SHA = 'a'.repeat(64);

function makeCitation(overrides: Partial<HUSCitation> = {}): HUSCitation {
  return {
    citation_id: '1',
    dataset: 'f2',
    label: 'QĐ 3568 CTĐT KHMT&TT',
    display_label: 'QĐ 3568 CTĐT KHMT&TT',
    quote: 'MAT3507 - 3 tín chỉ',
    evidence_kind: 'pdf',
    source_id: 'canonical_f2',
    open_url: `/hus/sources/${VALID_SHA}?page=12#page=12`,
    source_url: null,
    document_sha256: VALID_SHA,
    pdf_page: 12,
    pdf_pages: [12],
    availability: 'available',
    availability_note: null,
    review_status: 'verified',
    content_origin: 'official',
    metadata: {
      chunk_id: 'f2_cs_mat3507',
      course_code: 'MAT3507',
      source_page_url: 'https://mim.hus.vnu.edu.vn/vi/khmt-tt',
    },
    ...overrides,
  };
}

describe('husLookupUtils', () => {
  it('displayReply filters verified audit boilerplate and duplicate footer while preserving draft notices', () => {
    const citations = [makeCitation({ citation_id: '1' })];
    const raw = [
      'Môn MAT3507 có 3 tín chỉ [1].',
      'Trạng thái: verified theo sign-off cấp dự án đã ghi trong nguồn; không phải chứng nhận của trường.',
      'Trạng thái xác minh: verified (2026-11-11).',
      'Chỉ mô tả theo nguồn; không kết luận đủ điều kiện tốt nghiệp hoặc đăng ký học phần.',
      'Trạng thái xác minh: draft — cần đối chiếu thêm với phòng đào tạo.',
      '',
      'Nguồn [1]: QĐ 3568 CTĐT KHMT&TT',
    ].join('\n');

    const cleaned = displayReply(raw, citations);
    expect(cleaned).toContain('Môn MAT3507 có 3 tín chỉ [1].');
    expect(cleaned).toContain('Trạng thái xác minh: draft — cần đối chiếu thêm với phòng đào tạo.');
    expect(cleaned).not.toContain('sign-off cấp dự án');
    expect(cleaned).not.toContain('Trạng thái xác minh: verified');
    expect(cleaned).not.toContain('Nguồn [1]:');
  });

  it('citationURL allows valid /hus/sources/{64-hex} PDF and blocks github.com canonical_f2 and AI citations', () => {
    const validPdf = makeCitation();
    expect(citationURL(validPdf)).toBe(
      `${API_BASE_URL}/hus/sources/${VALID_SHA}?page=12#page=12`,
    );

    const unavailablePdf = makeCitation({ availability: 'missing' });
    expect(citationURL(unavailablePdf)).toBeNull();

    const badHashPdf = makeCitation({ document_sha256: 'not-a-sha' });
    expect(citationURL(badHashPdf)).toBeNull();

    const githubF2 = makeCitation({
      evidence_kind: 'web',
      dataset: 'f2',
      source_id: 'canonical_f2',
      open_url: 'https://github.com/org/repo/blob/main/hus_source.json',
      source_url: 'https://github.com/org/repo/blob/main/hus_source.json',
      document_sha256: null,
      pdf_page: null,
    });
    expect(citationURL(githubF2)).toBeNull();

    const validWeb = makeCitation({
      evidence_kind: 'web',
      dataset: 'f1',
      source_id: 'mim_web',
      open_url: 'https://mim.hus.vnu.edu.vn/vi/khmt-tt',
      source_url: 'https://mim.hus.vnu.edu.vn/vi/khmt-tt',
      document_sha256: null,
      pdf_page: null,
    });
    expect(citationURL(validWeb)).toBe('https://mim.hus.vnu.edu.vn/vi/khmt-tt');

    const aiCit = makeCitation({
      evidence_kind: 'ai',
      content_origin: 'generated',
      open_url: `/hus/sources/${VALID_SHA}`,
    });
    expect(citationURL(aiCit)).toBeNull();
  });

  it('citationSourcePageURL allows only allowlisted MIM faculty HTTPS paths and blocks others', () => {
    const allowedPaths = [
      'https://mim.hus.vnu.edu.vn/vi/toanhoc',
      'https://mim.hus.vnu.edu.vn/vi/toantin',
      'https://mim.hus.vnu.edu.vn/vi/khmt-tt',
      'https://mim.hus.vnu.edu.vn/vi/khoa-hoc-du-lieu',
    ];
    for (const url of allowedPaths) {
      expect(
        citationSourcePageURL(makeCitation({ metadata: { source_page_url: url } })),
      ).toBe(url);
    }

    const blockedUrls = [
      'http://mim.hus.vnu.edu.vn/vi/khmt-tt',
      'https://mim.hus.vnu.edu.vn/vi/khmt-tt?ref=1',
      'https://mim.hus.vnu.edu.vn/vi/khmt-tt#top',
      'https://mim.hus.vnu.edu.vn:8443/vi/khmt-tt',
      'https://mim.hus.vnu.edu.vn/vi/other-page',
      'https://evil.example.com/vi/khmt-tt',
    ];
    for (const url of blockedUrls) {
      expect(
        citationSourcePageURL(makeCitation({ metadata: { source_page_url: url } })),
      ).toBeNull();
    }

    expect(
      citationSourcePageURL(
        makeCitation({
          evidence_kind: 'ai',
          content_origin: 'generated',
          metadata: { source_page_url: 'https://mim.hus.vnu.edu.vn/vi/khmt-tt' },
        }),
      ),
    ).toBeNull();
  });

  it('groupCitations merges duplicate citations and combines citation_ids', () => {
    const grouped = groupCitations([
      makeCitation({ citation_id: '1' }),
      makeCitation({ citation_id: '2' }),
    ]);
    expect(grouped).toHaveLength(1);
    expect(grouped[0].citation_ids).toEqual(['1', '2']);
    expect(grouped[0].citation_id).toBe('1, 2');
  });

  it('buildRecentTurns caps at 2 turns, strips verified boilerplate, and excludes f3_* evidence_ids', () => {
    const mkTurn = (idx: number): HUSChatSessionMessage[] => [
      {
        role: 'user',
        text: `Câu hỏi ${idx}`,
        citations: [],
      },
      {
        role: 'assistant',
        text: `Trả lời ${idx}\nTrạng thái xác minh: verified`,
        citations: [],
        context: {
          major: 'computer_science',
          version: '2022',
          release_id: 'hus-data-v4',
          dataset: 'f2',
          course_code: 'MAT3507',
          evidence_ids: [
            `f3_${idx}`,
            'f2_chunk_1',
            'f2_chunk_2',
            'f2_chunk_3',
            'f2_chunk_4',
            'f2_chunk_5',
            'f2_chunk_6',
            'f2_chunk_7',
          ],
        },
      },
    ];

    const history: HUSChatSessionMessage[] = [...mkTurn(1), ...mkTurn(2), ...mkTurn(3)];
    const recent = buildRecentTurns(history, 'computer_science', '2022', 'hus-data-v4');

    expect(recent).toHaveLength(2);
    expect(recent[0].question).toBe('Câu hỏi 2');
    expect(recent[1].question).toBe('Câu hỏi 3');
    expect(recent[1].reply).toBe('Trả lời 3');
    expect(recent[1].context.evidence_ids).toEqual([
      'f2_chunk_1',
      'f2_chunk_2',
      'f2_chunk_3',
      'f2_chunk_4',
      'f2_chunk_5',
      'f2_chunk_6',
    ]);
  });

  it('normalizeChatResponse and buildTurnContextFromResponse extract wrapped hus_answer safely', () => {
    const wrapped: HUSChatReply = {
      mode: 'hus_rag',
      reply: 'Dòng 1\nDòng 2',
      generation: { mode: 'grounded_llm', used: true },
      hus_answer: {
        reply: 'Dòng 1\nDòng 2',
        status: 'answered',
        dataset: 'f2',
        major: 'computer_science',
        version: '2022',
        release_id: 'hus-data-v4',
        citations: [
          makeCitation({ metadata: { chunk_id: 'f3_9', course_code: 'MAT3507' } }),
          makeCitation({ metadata: { chunk_id: 'f2_mat3507_main', course_code: 'MAT3507' } }),
        ],
        facts: { course_code: 'MAT3507' },
        warnings: [],
      },
    };

    const norm = normalizeChatResponse(wrapped);
    expect(norm.generation_mode).toBe('grounded_llm');
    expect(norm.citations).toHaveLength(2);

    const ctx = buildTurnContextFromResponse(wrapped, {
      major: 'computer_science',
      version: '2022',
      release_id: 'hus-data-v4',
    });
    expect(ctx).toEqual({
      major: 'computer_science',
      version: '2022',
      release_id: 'hus-data-v4',
      dataset: 'f2',
      course_code: 'MAT3507',
      evidence_ids: ['f2_mat3507_main'],
    });
  });
});

describe('HusLookupTab component', () => {
  const mockConfig: HUSConfigResponse = {
    majors: [
      { id: 'computer_science', label: 'Khoa học máy tính và thông tin', version: '2022' },
      { id: 'data_science', label: 'Khoa học dữ liệu', version: '2022' },
    ],
    release_id: 'hus-data-v4',
    llm_rewrite_available: true,
    llm_rewrite_provider: 'Gemini',
    answer_policy: 'grounded_rag',
  };

  beforeEach(() => {
    HTMLElement.prototype.scrollTo = vi.fn();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('passes major to getSession/deleteSession, renders wrapped hus_answer with <br> and dual links, and sends recent_turns on follow-up', async () => {
    vi.spyOn(husApi, 'getConfig').mockResolvedValue(mockConfig);
    vi.spyOn(husApi, 'getQuestions').mockResolvedValue({ groups: [] });
    vi.spyOn(husApi, 'listSessions').mockResolvedValue({
      account_id: 'acc-1',
      major: 'computer_science',
      sessions: [
        {
          session_id: 'sess-existing',
          major: 'computer_science',
          title: 'Hỏi về MAT3507',
          message_count: 2,
          created_at: '2026-12-07T00:00:00Z',
          updated_at: '2026-12-07T00:00:00Z',
          preview: 'MAT3507',
        },
      ],
    });

    const getSessionSpy = vi.spyOn(husApi, 'getSession').mockResolvedValue({
      account_id: 'acc-1',
      session_id: 'sess-existing',
      major: 'computer_science',
      title: 'Hỏi về MAT3507',
      created_at: '2026-12-07T00:00:00Z',
      updated_at: '2026-12-07T00:00:00Z',
      messages: [],
    });
    const deleteSessionSpy = vi
      .spyOn(husApi, 'deleteSession')
      .mockResolvedValue({ deleted: true });
    vi.spyOn(husApi, 'createSession').mockResolvedValue({
      session: {
        session_id: 'sess-new',
        major: 'computer_science',
        title: 'MAT3507 có mấy tín chỉ?',
        message_count: 0,
        created_at: '2026-12-07T00:00:00Z',
        updated_at: '2026-12-07T00:00:00Z',
        preview: '',
      },
    });
    const appendSpy = vi.spyOn(husApi, 'appendSessionMessage').mockResolvedValue({
      status: 'saved',
      session_id: 'sess-new',
      title: 'MAT3507 có mấy tín chỉ?',
      count: 2,
    });

    const chatSpy = vi
      .spyOn(husApi, 'chat')
      .mockResolvedValueOnce({
        mode: 'hus_rag',
        reply: [
          'Học phần MAT3507 gồm 3 tín chỉ [1].',
          'Không yêu cầu môn tiên quyết.',
          'Trạng thái xác minh: verified',
          'Nguồn [1]: QĐ 3568 CTĐT KHMT&TT',
        ].join('\n'),
        generation: { mode: 'grounded_llm', used: true },
        hus_answer: {
          reply: [
            'Học phần MAT3507 gồm 3 tín chỉ [1].',
            'Không yêu cầu môn tiên quyết.',
            'Trạng thái xác minh: verified',
            'Nguồn [1]: QĐ 3568 CTĐT KHMT&TT',
          ].join('\n'),
          status: 'answered',
          dataset: 'f2',
          major: 'computer_science',
          version: '2022',
          release_id: 'hus-data-v4',
          citations: [makeCitation()],
          facts: { course_code: 'MAT3507' },
          warnings: [],
        },
      })
      .mockResolvedValueOnce({
        mode: 'hus_rag',
        reply: 'Môn đó thuộc khối cơ sở ngành.',
        hus_answer: {
          reply: 'Môn đó thuộc khối cơ sở ngành.',
          status: 'answered',
          dataset: 'f2',
          major: 'computer_science',
          version: '2022',
          release_id: 'hus-data-v4',
          citations: [],
          facts: { course_code: 'MAT3507' },
          warnings: [],
        },
      });

    render(
      <I18nProvider>
        <HusLookupTab />
      </I18nProvider>,
    );

    // Wait for existing session to appear and verify getSession/deleteSession pass major
    const existingBtn = await screen.findByRole('button', { name: 'Hỏi về MAT3507' });
    fireEvent.click(existingBtn);
    await waitFor(() => {
      expect(getSessionSpy).toHaveBeenCalledWith('sess-existing', 'computer_science');
    });

    const deleteBtn = screen.getByRole('button', { name: 'Delete session' });
    fireEvent.click(deleteBtn);
    await waitFor(() => {
      expect(deleteSessionSpy).toHaveBeenCalledWith('sess-existing', 'computer_science');
    });

    // Turn 1: send a question
    const textarea = screen.getByRole('textbox');
    fireEvent.change(textarea, { target: { value: 'MAT3507 có mấy tín chỉ?' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));

    // Verify wrapped hus_answer rendered with <br> soft break, boilerplate stripped, and dual links
    await waitFor(() => {
      expect(screen.getByText(/Học phần MAT3507 gồm 3 tín chỉ/)).toBeInTheDocument();
    });

    const para = screen.getByText(/Học phần MAT3507 gồm 3 tín chỉ/).closest('p');
    expect(para).not.toBeNull();
    expect(para?.querySelector('br')).not.toBeNull();
    expect(para?.textContent).toContain('Không yêu cầu môn tiên quyết.');
    expect(screen.queryByText(/Trạng thái xác minh: verified/)).not.toBeInTheDocument();

    const pdfLink = screen.getByRole('link', { name: /Mở nguồn/i });
    expect(pdfLink).toHaveAttribute(
      'href',
      `${API_BASE_URL}/hus/sources/${VALID_SHA}?page=12#page=12`,
    );
    const facultyLink = screen.getByRole('link', {
      name: /Trang chương trình trên website Khoa/i,
    });
    expect(facultyLink).toHaveAttribute('href', 'https://mim.hus.vnu.edu.vn/vi/khmt-tt');

    // Verify assistant context saved via appendSessionMessage
    await waitFor(() => {
      expect(appendSpy).toHaveBeenCalledWith(
        'sess-new',
        expect.objectContaining({
          role: 'assistant',
          major: 'computer_science',
          context: expect.objectContaining({
            major: 'computer_science',
            version: '2022',
            release_id: 'hus-data-v4',
            course_code: 'MAT3507',
            evidence_ids: ['f2_cs_mat3507'],
          }),
        }),
      );
    });

    // Turn 2: send follow-up question and verify recent_turns + course_context
    fireEvent.change(textarea, { target: { value: 'Môn đó thuộc khối nào?' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));

    await waitFor(() => {
      expect(chatSpy).toHaveBeenCalledTimes(2);
    });

    const secondCallPayload = chatSpy.mock.calls[1][0];
    expect(secondCallPayload.course_context).toEqual({
      major: 'computer_science',
      version: '2022',
      course_code: 'MAT3507',
    });
    expect(secondCallPayload.recent_turns).toHaveLength(1);
    expect(secondCallPayload.recent_turns?.[0]).toMatchObject({
      question: 'MAT3507 có mấy tín chỉ?',
      reply: 'Học phần MAT3507 gồm 3 tín chỉ [1].\nKhông yêu cầu môn tiên quyết.',
      context: {
        major: 'computer_science',
        version: '2022',
        release_id: 'hus-data-v4',
        course_code: 'MAT3507',
        evidence_ids: ['f2_cs_mat3507'],
      },
    });
  });

  it('ignores stale getSession responses after handleNewChat and disables context switches while sending', async () => {
    vi.spyOn(husApi, 'getConfig').mockResolvedValue(mockConfig);
    vi.spyOn(husApi, 'getQuestions').mockResolvedValue({ groups: [] });
    vi.spyOn(husApi, 'listSessions').mockResolvedValue({
      account_id: 'acc-1',
      major: 'computer_science',
      sessions: [
        {
          session_id: 'sess-slow',
          major: 'computer_science',
          title: 'Phiên chậm',
          message_count: 1,
          created_at: '2026-12-07T00:00:00Z',
          updated_at: '2026-12-07T00:00:00Z',
          preview: 'MAT3507',
        },
      ],
    });

    let resolveSlowSession!: (val: Awaited<ReturnType<typeof husApi.getSession>>) => void;
    vi.spyOn(husApi, 'getSession').mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveSlowSession = resolve;
        }),
    );

    render(
      <I18nProvider>
        <HusLookupTab />
      </I18nProvider>,
    );

    const slowBtn = await screen.findByRole('button', { name: 'Phiên chậm' });
    fireEvent.click(slowBtn);
    fireEvent.click(screen.getByRole('button', { name: /\+ Đoạn chat mới/i }));

    resolveSlowSession({
      account_id: 'acc-1',
      session_id: 'sess-slow',
      major: 'computer_science',
      title: 'Phiên chậm',
      created_at: '2026-12-07T00:00:00Z',
      updated_at: '2026-12-07T00:00:00Z',
      messages: [
        {
          role: 'assistant',
          text: 'Nội dung cũ không được ghi đè',
          citations: [],
        },
      ],
    });

    await waitFor(() => {
      expect(screen.queryByText('Nội dung cũ không được ghi đè')).not.toBeInTheDocument();
    });
  });
});
