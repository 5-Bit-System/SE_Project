import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { API_BASE_URL } from '../api/client';
import { husApi } from '../api/hus';
import type {
  HUSChatHistoryResponse,
  HUSChatMessage,
  HUSChatReply,
  HUSCitation,
  HUSConfigResponse,
} from '../api/types';
import { I18nProvider } from '../contexts/I18nContext';
import { HusLookupTab } from '../features/student/HusLookupTab';
import {
  citationSourcePageURL,
  citationURL,
  confirmedCourse,
  displayReply,
  groupCitations,
  isFollowUpCourseQuery,
  lastResolvedCourseFromMessages,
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
    expect(citationURL(validPdf, '')).toBe(`/hus/sources/${VALID_SHA}?page=12#page=12`);

    expect(citationURL(makeCitation({ availability: 'missing' }))).toBeNull();
    expect(citationURL(makeCitation({ document_sha256: 'not-a-sha' }))).toBeNull();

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

  it('citationSourcePageURL allows only allowlisted MIM faculty HTTP/HTTPS paths and blocks others', () => {
    const allowedPaths = [
      'https://mim.hus.vnu.edu.vn/vi/toanhoc',
      'https://mim.hus.vnu.edu.vn/vi/toantin',
      'https://mim.hus.vnu.edu.vn/vi/khmt-tt',
      'https://mim.hus.vnu.edu.vn/vi/khoa-hoc-du-lieu',
      'http://mim.hus.vnu.edu.vn/vi/khmt-tt',
    ];
    for (const url of allowedPaths) {
      expect(
        citationSourcePageURL(makeCitation({ metadata: { source_page_url: url } })),
      ).toBe(url);
    }

    const blockedUrls = [
      'ftp://mim.hus.vnu.edu.vn/vi/khmt-tt',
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

  it('normalizeChatResponse and confirmedCourse extract LangGraph HUSChatReply safely', () => {
    const wrapped: HUSChatReply = {
      mode: 'hus_rag',
      reply: 'Dòng 1\nDòng 2',
      generation_mode: 'grounded_llm',
      hus_answer: {
        reply: 'Dòng 1\nDòng 2',
        status: 'answered',
        dataset: 'f2',
        major: 'computer_science',
        version: 'QD3568-2023',
        release_id: 'hus-data-v4',
        citations: [makeCitation()],
        facts: { course_code: 'MAT3507' },
        warnings: [],
      },
    };

    const norm = normalizeChatResponse(wrapped);
    expect(norm.generation_mode).toBe('grounded_llm');
    expect(norm.citations).toHaveLength(1);
    expect(confirmedCourse(norm)).toBe('MAT3507');
    expect(
      confirmedCourse({
        status: 'answered',
        dataset: 'f1',
        facts: { program_id: 'khmtt' },
        citations: [makeCitation()],
      }),
    ).toBeNull();
  });

  it('lastResolvedCourseFromMessages restores single course and resets after F1 or multi-course turns', () => {
    const f2History: HUSChatMessage[] = [
      { role: 'user', reply: 'Giới thiệu MAT3507', citations: [] },
      { role: 'assistant', reply: 'MAT3507 là Lập trình hướng đối tượng [1].', citations: [makeCitation()] },
    ];
    expect(lastResolvedCourseFromMessages(f2History)).toBe('MAT3507');

    const courseRowHistory: HUSChatMessage[] = [
      { role: 'user', reply: 'MAT3507 là môn gì?', citations: [] },
      {
        role: 'assistant',
        reply: 'MAT3507 — Cơ sở dữ liệu. Tiên quyết: MAT2400.',
        citations: [
          makeCitation({
            metadata: {
              course_metadata: { code: 'MAT3507' },
              provenance: { portable_record: { course_code: 'MAT3507' } },
            },
          }),
        ],
      },
    ];
    expect(lastResolvedCourseFromMessages(courseRowHistory)).toBe('MAT3507');

    const switchedToF1: HUSChatMessage[] = [
      ...f2History,
      { role: 'user', reply: 'Giới thiệu ngành KHMT&TT', citations: [] },
      {
        role: 'assistant',
        reply: 'Ngành KHMT&TT đào tạo về khoa học máy tính [1].',
        citations: [makeCitation({ dataset: 'f1', metadata: { program_id: 'khmtt' } })],
      },
    ];
    expect(lastResolvedCourseFromMessages(switchedToF1)).toBeNull();

    expect(isFollowUpCourseQuery('Môn đó mấy tín chỉ?')).toBe(false);
    expect(isFollowUpCourseQuery('Môn đó học như thế nào?')).toBe(true);
    expect(isFollowUpCourseQuery('MAT3507 mấy tín chỉ?')).toBe(false);
  });
});

describe('HusLookupTab component', () => {
  const mockConfig: HUSConfigResponse = {
    majors: [
      { id: 'computer_science', label: 'Khoa học máy tính và thông tin', version: 'QD3568-2023' },
      { id: 'data_science', label: 'Khoa học dữ liệu', version: 'QD3569-2023' },
    ],
    release_id: 'hus-data-v4',
    release_sha256: 'b'.repeat(64),
  };

  beforeEach(() => {
    HTMLElement.prototype.scrollTo = vi.fn();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('loads single-thread history, sends strict LangGraph payload, renders <br> + dual links, and clears on + New Chat', async () => {
    vi.spyOn(husApi, 'getConfig').mockResolvedValue(mockConfig);
    vi.spyOn(husApi, 'getQuestions').mockResolvedValue({ groups: [] });
    vi.spyOn(husApi, 'getHistory').mockResolvedValue({
      account_id: 'acc-1',
      major: 'computer_science',
      messages: [
        { role: 'user', reply: 'Học phần MAT3507 tên là gì?', citations: [] },
        {
          role: 'assistant',
          reply: 'MAT3507 là Lập trình hướng đối tượng [1].',
          citations: [makeCitation()],
          generation_mode: 'extractive',
        },
      ],
    });
    const clearHistorySpy = vi
      .spyOn(husApi, 'clearHistory')
      .mockResolvedValue({ status: 'cleared' });

    const chatSpy = vi
      .spyOn(husApi, 'chat')
      .mockResolvedValueOnce({
        mode: 'hus_rag',
        generation_mode: 'extractive',
        reply:
          'Học phần MAT3507 gồm 3 tín chỉ [1].\nKhông yêu cầu môn tiên quyết.\nTrạng thái xác minh: verified',
        hus_answer: {
          reply:
            'Học phần MAT3507 gồm 3 tín chỉ [1].\nKhông yêu cầu môn tiên quyết.\nTrạng thái xác minh: verified',
          status: 'answered',
          dataset: 'f2',
          major: 'computer_science',
          version: 'QD3568-2023',
          release_id: 'hus-data-v4',
          citations: [makeCitation()],
          facts: { course_code: 'MAT3507', field: 'credits' },
          warnings: [],
        },
      })
      .mockResolvedValueOnce({
        mode: 'hus_rag',
        generation_mode: 'extractive',
        reply: 'Hãy nêu rõ mã hoặc tên học phần cần hỏi.',
        hus_answer: {
          reply: 'Hãy nêu rõ mã hoặc tên học phần cần hỏi.',
          status: 'needs_clarification',
          major: 'computer_science',
          citations: [],
          facts: {},
          warnings: [],
        },
      });

    render(
      <I18nProvider>
        <HusLookupTab />
      </I18nProvider>,
    );

    // Restored history from GET /hus/chat/history is displayed
    expect(await screen.findByText(/MAT3507 là Lập trình hướng đối tượng/)).toBeInTheDocument();
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();

    // Follow-up immediately after page load uses restored MAT3507 without legacy extra fields
    const textarea = screen.getByRole('textbox');
    fireEvent.change(textarea, { target: { value: 'Môn đó mấy tín chỉ?' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));

    await waitFor(() => {
      expect(screen.getByText(/Học phần MAT3507 gồm 3 tín chỉ/)).toBeInTheDocument();
    });

    const firstPayload = chatSpy.mock.calls[0][0];
    expect(firstPayload).toMatchObject({
      question: 'Môn đó mấy tín chỉ?',
      major: 'computer_science',
      dataset: 'auto',
      version: 'QD3568-2023',
      allow_generated_reference: true,
    });
    expect(firstPayload).not.toHaveProperty('course_code');
    expect(firstPayload).not.toHaveProperty('allow_llm_rewrite');
    expect(firstPayload).not.toHaveProperty('recent_turns');
    expect(firstPayload).not.toHaveProperty('course_context');
    expect(firstPayload).not.toHaveProperty('source_id');

    // Verify <br> soft break, boilerplate stripped, and dual PDF + Faculty links
    const para = screen.getByText(/Học phần MAT3507 gồm 3 tín chỉ/).closest('p');
    expect(para?.querySelector('br')).not.toBeNull();
    expect(para?.textContent).toContain('Không yêu cầu môn tiên quyết.');
    expect(screen.queryByText(/Trạng thái xác minh: verified/)).not.toBeInTheDocument();

    const pdfLinks = screen.getAllByRole('link', { name: /Mở nguồn/i });
    expect(pdfLinks).toHaveLength(2);
    for (const pdfLink of pdfLinks) {
      expect(pdfLink).toHaveAttribute(
        'href',
        `${API_BASE_URL}/hus/sources/${VALID_SHA}?page=12#page=12`,
      );
    }
    const facultyLinks = screen.getAllByRole('link', {
      name: /Trang chương trình trên website Khoa/i,
    });
    expect(facultyLinks).toHaveLength(2);
    for (const facultyLink of facultyLinks) {
      expect(facultyLink).toHaveAttribute('href', 'https://mim.hus.vnu.edu.vn/vi/khmt-tt');
    }

    // Click + Đoạn chat mới -> DELETE /hus/chat/history?major=computer_science and resets course context
    fireEvent.click(screen.getByRole('button', { name: /\+ Đoạn chat mới/i }));
    await waitFor(() => {
      expect(clearHistorySpy).toHaveBeenCalledWith('computer_science');
    });
    expect(screen.queryByText(/Học phần MAT3507 gồm 3 tín chỉ/)).not.toBeInTheDocument();

    // Next pronoun question after clearing must NOT carry over MAT3507
    fireEvent.change(textarea, { target: { value: 'Môn đó mấy tín chỉ?' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    await waitFor(() => {
      expect(chatSpy).toHaveBeenCalledTimes(2);
    });
    expect(chatSpy.mock.calls[1][0].course_code).toBeUndefined();
  });

  it('renders bold labels and indents nested conditions', async () => {
    vi.spyOn(husApi, 'getConfig').mockResolvedValue(mockConfig);
    vi.spyOn(husApi, 'getQuestions').mockResolvedValue({ groups: [] });
    vi.spyOn(husApi, 'getHistory').mockResolvedValue({
      account_id: 'acc-1',
      major: 'computer_science',
      messages: [
        {
          role: 'assistant',
          reply: '### MAT2407 — Tối ưu hóa\n- **Tiên quyết** (cần đủ 2 điều kiện) [1]\n  - MAT2301\n  - MAT2303',
          citations: [makeCitation()],
          generation_mode: 'extractive',
        },
      ],
    });
    render(
      <I18nProvider>
        <HusLookupTab />
      </I18nProvider>,
    );

    expect((await screen.findByText('Tiên quyết')).tagName).toBe('STRONG');
    expect(screen.getByText('MAT2301').closest('li')).toHaveStyle({ marginLeft: '18px' });
    expect(screen.getByText('Tiên quyết').closest('li')).not.toHaveStyle({ marginLeft: '18px' });
  });

  it('switches majors cleanly, ignores stale history responses, and isolates course context', async () => {
    vi.spyOn(husApi, 'getConfig').mockResolvedValue(mockConfig);
    vi.spyOn(husApi, 'getQuestions').mockResolvedValue({ groups: [] });
    const clearSpy = vi.spyOn(husApi, 'clearHistory').mockResolvedValue({ status: 'cleared' });

    let resolveSlowCsHistory!: (val: HUSChatHistoryResponse) => void;
    vi.spyOn(husApi, 'getHistory').mockImplementation((major) => {
      if (major === 'computer_science') {
        return new Promise((resolve) => {
          resolveSlowCsHistory = resolve;
        });
      }
      return Promise.resolve({
        account_id: 'acc-1',
        major: 'data_science',
        messages: [
          {
            role: 'assistant',
            reply: 'Ngành Khoa học dữ liệu có 138 tín chỉ.',
            citations: [],
          },
        ],
      });
    });
    const chatSpy = vi.spyOn(husApi, 'chat').mockResolvedValue({
      mode: 'hus_rag',
      generation_mode: 'extractive',
      reply: 'Hãy nêu rõ tên hoặc mã học phần cần hỏi.',
      hus_answer: {
        reply: 'Hãy nêu rõ tên hoặc mã học phần cần hỏi.',
        status: 'needs_clarification',
        major: 'data_science',
        citations: [],
        facts: {},
        warnings: [],
      },
    });

    render(
      <I18nProvider>
        <HusLookupTab />
      </I18nProvider>,
    );

    const majorSelect = await screen.findByLabelText('Chọn ngành học');
    fireEvent.change(majorSelect, { target: { value: 'data_science' } });

    expect(await screen.findByText(/Ngành Khoa học dữ liệu có 138 tín chỉ/)).toBeInTheDocument();
    expect(clearSpy).not.toHaveBeenCalled();

    // Late computer_science response must not overwrite data_science state
    resolveSlowCsHistory({
      account_id: 'acc-1',
      major: 'computer_science',
      messages: [
        {
          role: 'assistant',
          reply: 'Nội dung cũ của KHMT&TT không được ghi đè',
          citations: [makeCitation()],
        },
      ],
    });

    await waitFor(() => {
      expect(screen.queryByText(/Nội dung cũ của KHMT&TT/)).not.toBeInTheDocument();
    });

    // Follow-up in data_science must not bleed MAT3507 from computer_science
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Môn đó mấy tín chỉ?' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    await waitFor(() => {
      expect(chatSpy).toHaveBeenCalledTimes(1);
    });
    expect(chatSpy.mock.calls[0][0].major).toBe('data_science');
    expect(chatSpy.mock.calls[0][0].course_code).toBeUndefined();
  });
});
