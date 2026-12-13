import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { academicApi } from '../api/academic';
import type {
  CourseStatusResponse,
  PortalProfileResponse,
  RecommendationResponse,
  RecommendationVariantsResponse,
} from '../api/types';
import { I18nProvider } from '../contexts/I18nContext';
import { RecommendationTab } from '../features/student/RecommendationTab';

const MOCK_PROFILE: PortalProfileResponse = {
  subject: '23001953',
  profile: { name: 'Nguyen Van A', cohort: 'K68' },
  snapshot: {
    source_summary: [['Điểm trung bình tích lũy hệ 4', '3.25']],
  },
  fetched_at: '2026-12-07T00:00:00Z',
  last_synced_at: '2026-12-07T00:00:00Z',
};

const MOCK_BOARD: CourseStatusResponse = {
  status: 'ready',
  context_revision: 'rev-123',
  program_id: 'khmtt_7480113qtd_2022',
  program_name: 'Khoa học máy tính và thông tin',
  plan_basis: 'basis-123',
  courses: {
    completed: [],
    eligible: [
      { code: 'MAT3374', name: 'Thực tập thực tế phát triển phần mềm', credits: 3 },
      { code: 'MAT3508', name: 'Nhập môn trí tuệ nhân tạo', credits: 4 },
    ],
    blocked: [],
  },
  progress: {
    program_id: 'khmtt_7480113qtd_2022',
    total: {
      id: 'total',
      name: 'Tổng',
      earned_credits: 90,
      required_credits: 130,
      remaining_credits: 40,
    },
    blocks: [],
    choice_groups: [],
  },
  selections: {
    tracks: [],
    paths: [
      { id: 'thesis', name: 'Khóa luận tốt nghiệp' },
      { id: 'courses', name: 'Học phần thay thế khóa luận' },
    ],
    track_required: false,
    path_required: true,
  },
};

function makeVariant(
  courses: RecommendationResponse['recommendations'],
  selectedCredits: number,
  intent?: RecommendationResponse['intent'],
): RecommendationResponse {
  return {
    program_id: 'khmtt_7480113qtd_2022',
    catalog_status: 'verified',
    recommendations: courses,
    eligible_count: 10,
    target_credits: 20,
    selected_credits: selectedCredits,
    credit_tolerance: 2,
    warnings: [],
    ranking_backend: 'hybrid',
    ranking_version: 'v2',
    blocked_summary: {},
    what_if: false,
    intent,
    plan_explanation: {
      headline: 'Phương án tối ưu cho kỳ tới',
      bundle_rationale: 'Kết hợp hài hòa giữa môn bắt buộc và định hướng AI.',
      highlights: ['Đạt đúng khung tín chỉ mục tiêu'],
      caveats: [],
      explanation_source: 'deterministic_fallback',
    },
  };
}

const READY_RESPONSE: RecommendationVariantsResponse = {
  context_revision: 'rev-123',
  variants: {
    balanced: makeVariant(
      [
        {
          code: 'MAT3508',
          name: 'Nhập môn trí tuệ nhân tạo',
          credits: 4,
          reason: 'Khớp định hướng Trí tuệ nhân tạo',
          rank: 1,
          score: 0.92,
          match_score_pct: 92,
          is_retake: false,
          is_improvement: false,
          is_pinned: false,
          transcript_signals: ['Hoàn thành tốt các môn nền tảng Toán'],
          eligibility_reason: ['Đủ điều kiện tiên quyết'],
          fit_reason: 'Phù hợp trực tiếp với định hướng AI',
          source_status: 'verified',
          offering_status: 'unconfirmed',
        },
      ],
      18,
    ),
    graduation: makeVariant(
      [
        {
          code: 'MAT3374',
          name: 'Thực tập thực tế phát triển phần mềm',
          credits: 3,
          reason: 'Bắt buộc trong nhóm thực tập',
          rank: 1,
          score: 0.88,
          match_score_pct: 88,
          is_retake: false,
          is_improvement: false,
          is_pinned: false,
          transcript_signals: ['Cần hoàn thành trước kỳ cuối'],
          eligibility_reason: ['Đủ điều kiện tiên quyết'],
          fit_reason: 'Giúp đảm bảo tiến độ tốt nghiệp đúng hạn',
          source_status: 'verified',
          offering_status: 'unconfirmed',
        },
      ],
      19,
    ),
    direction: makeVariant(
      [
        {
          code: 'MAT3508',
          name: 'Nhập môn trí tuệ nhân tạo',
          credits: 4,
          reason: 'Chuyên sâu AI',
          rank: 1,
          score: 0.96,
          match_score_pct: 96,
          is_retake: false,
          is_improvement: false,
          is_pinned: false,
          transcript_signals: [],
          eligibility_reason: ['Đủ điều kiện tiên quyết'],
          fit_reason: 'Chuyên sâu Trí tuệ nhân tạo',
          source_status: 'verified',
          offering_status: 'unconfirmed',
        },
      ],
      18,
    ),
  },
};

function renderTab(selectedPathId = 'thesis') {
  return render(
    <I18nProvider>
      <RecommendationTab
        programId="khmtt_7480113qtd_2022"
        profile={MOCK_PROFILE}
        board={MOCK_BOARD}
        plans={[]}
        selectedPathId={selectedPathId}
        onSelectTrack={vi.fn()}
        onSelectPath={vi.fn()}
        onSavedPlan={vi.fn()}
        onOpenProfile={vi.fn()}
      />
    </I18nProvider>,
  );
}

function completeWizardToGenerate(note?: string) {
  // Step 1: Select AI direction -> Continue
  fireEvent.click(screen.getByRole('button', { name: /Trí tuệ nhân tạo/i }));
  fireEvent.click(document.getElementById('rec-step-next') as HTMLButtonElement);

  // Step 2: Workload -> Continue
  fireEvent.click(document.getElementById('rec-step-next') as HTMLButtonElement);

  // Step 3: Deadline -> Continue
  fireEvent.click(document.getElementById('rec-step-next') as HTMLButtonElement);

  // Step 4: Optional goal note
  if (note) {
    const input = document.getElementById('rec-goal-note') as HTMLInputElement;
    fireEvent.change(input, { target: { value: note } });
  }
}

describe('RecommendationTab (#recommend full parity)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    window.localStorage.clear();
  });

  it('opens #rec-results-modal on generate, switches course/compare/save sub-views and reopens via #rec-reopen-results', async () => {
    vi.spyOn(academicApi, 'getAcademicContext').mockResolvedValue({
      status: 'ready',
      revision: 'rev-123',
      blocking_reasons: [],
    });
    const variantsSpy = vi
      .spyOn(academicApi, 'recommendVariants')
      .mockResolvedValue(READY_RESPONSE);

    renderTab();
    completeWizardToGenerate();

    fireEvent.click(document.getElementById('rec-generate') as HTMLButtonElement);

    await waitFor(() => {
      expect(variantsSpy).toHaveBeenCalledTimes(1);
      expect(document.getElementById('rec-results-modal')).toHaveAttribute('open');
    });

    const dialog = document.getElementById('rec-results-modal') as HTMLDialogElement;
    expect(dialog).toBeInTheDocument();
    expect(dialog.hasAttribute('open')).toBe(true);
    expect(within(dialog).getByText('Nhập môn trí tuệ nhân tạo')).toBeInTheDocument();

    // Switch into Course Detail sub-view
    fireEvent.click(within(dialog).getByRole('button', { name: /Chi tiết/i }));
    expect(within(dialog).getByText(/Phù hợp trực tiếp với định hướng AI/i)).toBeInTheDocument();
    expect(document.getElementById('rec-subview-back')).toBeInTheDocument();

    // Return to 3 options list
    fireEvent.click(document.getElementById('rec-subview-back') as HTMLButtonElement);
    expect(within(dialog).getByRole('tablist')).toBeInTheDocument();

    // Switch into Compare sub-view
    fireEvent.click(document.getElementById('rec-compare') as HTMLButtonElement);
    expect(within(dialog).getByText(/môn chung/i)).toBeInTheDocument();
    expect(within(dialog).getByText('MAT3374')).toBeInTheDocument();

    // Return to list
    fireEvent.click(document.getElementById('rec-subview-back') as HTMLButtonElement);
    expect(within(dialog).getByRole('tablist')).toBeInTheDocument();

    // Switch into Save sub-view
    fireEvent.click(document.getElementById('rec-save') as HTMLButtonElement);
    expect(document.getElementById('save-plan-title')).toBeInTheDocument();

    // Escape from sub-view returns to list first
    fireEvent.keyDown(dialog, { key: 'Escape' });
    expect(dialog.hasAttribute('open')).toBe(true);
    expect(within(dialog).getByRole('tablist')).toBeInTheDocument();

    // Close modal via close button
    fireEvent.click(document.getElementById('rec-results-close') as HTMLButtonElement);
    expect(dialog.hasAttribute('open')).toBe(false);

    // Reopen button appears when modal is closed
    const reopenBtn = document.getElementById('rec-reopen-results') as HTMLButtonElement;
    expect(reopenBtn).toBeInTheDocument();
    fireEvent.click(reopenBtn);
    expect(dialog.hasAttribute('open')).toBe(true);
  });

  it('renders deduplicated Plan A clarification, roadmap action button, and 1-click conflict resolution buttons', async () => {
    vi.spyOn(academicApi, 'getAcademicContext').mockResolvedValue({
      status: 'ready',
      revision: 'rev-123',
      blocking_reasons: [],
    });

    const clarificationResponse: RecommendationVariantsResponse = {
      context_revision: 'rev-123',
      variants: {
        balanced: makeVariant([], 0, {
          status: 'needs_clarification',
          needs_clarification: true,
          questions: [
            'interest_topics: Bạn đang chọn Trí tuệ nhân tạo nhưng câu nhập bổ sung lựa chọn khác biểu mẫu (an toàn thông tin).',
            'interest_topics: Câu hỏi trùng lặp cùng field interest_topics nên cần lọc bỏ.',
          ],
          clarification_question:
            'interest_topics: Bạn đang chọn Trí tuệ nhân tạo nhưng câu nhập bổ sung lựa chọn khác biểu mẫu (an toàn thông tin).',
        }),
      },
    };

    const variantsSpy = vi
      .spyOn(academicApi, 'recommendVariants')
      .mockResolvedValueOnce(clarificationResponse)
      .mockResolvedValueOnce(clarificationResponse)
      .mockResolvedValueOnce(READY_RESPONSE);

    renderTab();
    completeWizardToGenerate('tôi muốn học an toàn thông tin');

    fireEvent.click(document.getElementById('rec-generate') as HTMLButtonElement);

    await waitFor(() => {
      expect(variantsSpy).toHaveBeenCalledTimes(1);
      expect(document.getElementById('rec-results-modal')).toHaveAttribute('open');
    });

    const dialog = document.getElementById('rec-results-modal') as HTMLDialogElement;
    expect(dialog.hasAttribute('open')).toBe(true);

    // Deduplicated question is rendered (duplicate interest_topics line filtered out)
    expect(
      within(dialog).getByText(/Chủ đề quan tâm: Bạn đang chọn Trí tuệ nhân tạo/i),
    ).toBeInTheDocument();
    expect(
      within(dialog).queryByText(/Câu hỏi trùng lặp cùng field/i),
    ).not.toBeInTheDocument();

    // 1-click conflict resolution buttons exist
    const combineBtn = document.getElementById('rec-resolve-combine') as HTMLButtonElement;
    const noteBtn = document.getElementById('rec-resolve-note') as HTMLButtonElement;
    expect(combineBtn).toBeInTheDocument();
    expect(noteBtn).toBeInTheDocument();

    // Close modal and verify clickable roadmap notice reopens it
    fireEvent.click(document.getElementById('rec-results-close') as HTMLButtonElement);
    expect(dialog.hasAttribute('open')).toBe(false);

    const roadmapAction = document.querySelector(
      '.rec-roadmap-empty-status.is-action',
    ) as HTMLButtonElement;
    expect(roadmapAction).toBeInTheDocument();
    fireEvent.click(roadmapAction);
    expect(dialog.hasAttribute('open')).toBe(true);

    // Click #rec-resolve-combine -> keeps interest_topics and prefixes goal with "Thêm: "
    fireEvent.click(document.getElementById('rec-resolve-combine') as HTMLButtonElement);
    await waitFor(() => {
      expect(variantsSpy).toHaveBeenCalledTimes(2);
    });
    const combineCallPayload = variantsSpy.mock.calls[1][0];
    expect(combineCallPayload.goal).toBe('Thêm: tôi muốn học an toàn thông tin');
    expect(combineCallPayload.form_input?.values?.interest_topics).toEqual([
      'artificial_intelligence',
    ]);

    // Click #rec-resolve-note -> switches to custom direction (clears interest_topics) and keeps note
    fireEvent.click(document.getElementById('rec-resolve-note') as HTMLButtonElement);
    await waitFor(() => {
      expect(variantsSpy).toHaveBeenCalledTimes(3);
    });
    const noteCallPayload = variantsSpy.mock.calls[2][0];
    expect(noteCallPayload.form_input?.values?.interest_topics).toEqual([]);
    expect(noteCallPayload.form_input?.explicit_fields).not.toContain('interest_topics');
    expect(noteCallPayload.goal).toBe('Thêm: tôi muốn học an toàn thông tin');

    // Final ready response renders 3 options
    await waitFor(() => {
      expect(within(dialog).getByText('Nhập môn trí tuệ nhân tạo')).toBeInTheDocument();
    });
  });
});
