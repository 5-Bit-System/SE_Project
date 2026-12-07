import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowRight,
  Ban,
  BookmarkPlus,
  Check,
  Columns2,
  Compass,
  GitBranch,
  Info,
  Layers,
  Pin,
  RotateCcw,
  Sparkles,
  Wand2,
  Waves,
} from 'lucide-react';
import { academicApi } from '../../api/academic';
import { ApiError } from '../../api/client';
import type {
  CourseStatusResponse,
  PlanExplanation,
  PortalProfileResponse,
  RecommendationResponse,
  RecommendedCourse,
  SemesterPlan,
} from '../../api/types';
import { Modal } from '../../components/common/Modal';
import { StatusBadge } from '../../components/common/StatusBadge';
import { useI18n } from '../../contexts/I18nContext';
import {
  comparePlans,
  CREDIT_LIMITS,
  creditsForWorkload,
  defaultGraduationGoal,
  estimateRemainingTerms,
  graduationWindow,
  isThesisPath,
  VARIANT_WEIGHTS,
  VARIANTS,
  type VariantId,
  type WorkloadKind,
} from './recommendationModel';

interface RecommendationTabProps {
  programId: string | null;
  profile: PortalProfileResponse | null;
  board: CourseStatusResponse | null;
  plans: SemesterPlan[];
  selectedTrackId?: string;
  selectedPathId?: string;
  onSelectTrack: (trackId: string) => void;
  onSelectPath: (pathId: string) => void;
  onSavedPlan: () => void;
  onOpenProfile: () => void;
}

type StepKey = 'direction' | 'workload' | 'deadline' | 'graduation';

const VARIANT_META: Record<
  VariantId,
  { viTitle: string; enTitle: string; viDesc: string; enDesc: string }
> = {
  balanced: {
    viTitle: 'Cân bằng',
    enTitle: 'Balanced',
    viDesc: 'Hài hòa định hướng và tiến độ',
    enDesc: 'Balance interest and progress',
  },
  graduation: {
    viTitle: 'Ưu tiên tốt nghiệp',
    enTitle: 'Graduation priority',
    viDesc: 'Ưu tiên môn bắt buộc & đúng hạn',
    enDesc: 'Prioritize required courses',
  },
  direction: {
    viTitle: 'Theo định hướng',
    enTitle: 'Direction focus',
    viDesc: 'Ưu tiên chủ đề bạn chọn',
    enDesc: 'Focus on your direction',
  },
};

function extractGpa4Num(profile: PortalProfileResponse | null): number | null {
  const rows = profile?.snapshot?.source_summary;
  if (!Array.isArray(rows)) return null;
  const label = 'Điểm trung bình tích lũy hệ 4';
  for (const row of rows) {
    if (!Array.isArray(row)) continue;
    for (let i = 0; i < row.length; i++) {
      const cell = String(row[i] ?? '').trim();
      if (cell.toLowerCase().startsWith(label.toLowerCase())) {
        const suffix = cell.slice(label.length).replace(/^[\s:：]+/, '').trim();
        const candidate = suffix || String(row[i + 1] ?? '').trim();
        const parsed = Number(candidate.replace(',', '.'));
        if (Number.isFinite(parsed) && parsed >= 0 && parsed <= 4) return parsed;
      }
    }
  }
  return null;
}

export function RecommendationTab({
  programId,
  profile,
  board,
  plans,
  selectedTrackId,
  selectedPathId,
  onSelectTrack,
  onSelectPath,
  onSavedPlan,
  onOpenProfile,
}: RecommendationTabProps) {
  const { lang } = useI18n();

  const cohortRaw = profile?.profile?.cohort ? String(profile.profile.cohort) : '';
  const remainingCredits = board?.progress?.total?.remaining_credits ?? null;
  const gradWin = useMemo(() => graduationWindow(cohortRaw), [cohortRaw]);
  const defaultGoal = useMemo(
    () => defaultGraduationGoal(cohortRaw, remainingCredits, 20),
    [cohortRaw, remainingCredits],
  );

  // Wizard step & answers state (matches recommendation-workspace.js initialAnswers)
  const [stepIndex, setStepIndex] = useState(0);
  const [reviewMode, setReviewMode] = useState(false);

  const [directionId, setDirectionId] = useState('');
  const [directionLabel, setDirectionLabel] = useState('');
  const [customDirection, setCustomDirection] = useState('');
  const [showCustomForm, setShowCustomForm] = useState(false);

  const [workload, setWorkload] = useState<WorkloadKind>('moderate');
  const [credits, setCredits] = useState(20);
  const [confirmedWorkload, setConfirmedWorkload] = useState(false);

  const [targetYear, setTargetYear] = useState<number>(defaultGoal.targetYear);
  const [targetSemester, setTargetSemester] = useState<1 | 2>(defaultGoal.targetSemester);
  const [confirmedDeadline, setConfirmedDeadline] = useState(false);

  const [goalNote, setGoalNote] = useState('');
  const [allowCoEnrollment, setAllowCoEnrollment] = useState(true);
  const [includeImprovements, setIncludeImprovements] = useState(false);
  const [includeNarrative, setIncludeNarrative] = useState(false);
  const [basePlanIds, setBasePlanIds] = useState<string[]>([]);
  const [pinnedCodes, setPinnedCodes] = useState<string[]>([]);
  const [excludedCodes, setExcludedCodes] = useState<string[]>([]);

  useEffect(() => {
    if (!confirmedDeadline) {
      setTargetYear(defaultGoal.targetYear);
      setTargetSemester(defaultGoal.targetSemester);
    }
  }, [defaultGoal.targetYear, defaultGoal.targetSemester, confirmedDeadline]);

  // Results state
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [stale, setStale] = useState(false);

  const [variants, setVariants] = useState<Record<string, RecommendationResponse>>({});
  const [activeVariant, setActiveVariant] = useState<VariantId>('balanced');
  const [contextRevision, setContextRevision] = useState<string | null>(null);
  const [enhancing, setEnhancing] = useState(false);
  const [enhancedExplanations, setEnhancedExplanations] = useState<Record<string, PlanExplanation>>({});

  // Modals
  const [selectedCourse, setSelectedCourse] = useState<RecommendedCourse | null>(null);
  const [compareOpen, setCompareOpen] = useState(false);
  const [compareLeft, setCompareLeft] = useState<VariantId>('balanced');
  const [compareRight, setCompareRight] = useState<VariantId>('graduation');
  const [saveModalOpen, setSaveModalOpen] = useState(false);
  const [saveTitle, setSaveTitle] = useState('');
  const [saveYear, setSaveYear] = useState(new Date().getFullYear());
  const [saveSemester, setSaveSemester] = useState(1);
  const [savingPlan, setSavingPlan] = useState(false);

  const abortRef = useRef<AbortController | null>(null);
  const resultsRef = useRef<HTMLDivElement | null>(null);

  const tracks = board?.selections?.tracks ?? [];
  const paths = board?.selections?.paths ?? [];
  const hasPaths = Boolean(board?.selections?.path_required || paths.length > 0);

  const steps: StepKey[] = useMemo(() => {
    const list: StepKey[] = ['direction', 'workload', 'deadline'];
    if (hasPaths) list.push('graduation');
    return list;
  }, [hasPaths]);

  const isAnswered = (key: StepKey): boolean => {
    if (key === 'direction') {
      return Boolean(directionId) && (!board?.selections?.track_required || Boolean(selectedTrackId));
    }
    if (key === 'workload') return confirmedWorkload;
    if (key === 'deadline') return confirmedDeadline;
    if (key === 'graduation') return Boolean(selectedPathId);
    return false;
  };

  const readyToGenerate = steps.every(isAnswered);
  const currentStep: StepKey = steps[Math.min(stepIndex, steps.length - 1)];

  const directionOptions = useMemo(() => {
    const custom = {
      id: 'custom',
      track: undefined as string | undefined,
      label: lang === 'vi' ? 'Tự chọn' : 'Your own direction',
      hint:
        lang === 'vi'
          ? 'Nhập định hướng bạn muốn theo đuổi'
          : 'Describe the direction you want to pursue',
      icon: <Waves size={17} />,
    };
    if (board?.selections?.track_required && tracks.length > 0) {
      return [
        ...tracks.map((tr) => ({
          id: tr.id,
          track: tr.id,
          label: tr.name,
          hint: lang === 'vi' ? 'Hướng trong chương trình của bạn' : 'A track in your curriculum',
          icon: <GitBranch size={17} />,
        })),
        custom,
      ];
    }
    const isMath = (programId ?? '').startsWith('toan_hoc');
    return isMath
      ? [
          {
            id: 'applied',
            track: undefined,
            label: lang === 'vi' ? 'Toán ứng dụng' : 'Applied mathematics',
            hint: lang === 'vi' ? 'Mô hình hóa và bài toán thực tế' : 'Models and real-world problems',
            icon: <GitBranch size={17} />,
          },
          {
            id: 'research',
            track: undefined,
            label: lang === 'vi' ? 'Nghiên cứu' : 'Research',
            hint: lang === 'vi' ? 'Lý thuyết và nền tảng chuyên sâu' : 'Theory and deeper foundations',
            icon: <Sparkles size={17} />,
          },
          {
            id: 'data',
            track: undefined,
            label: lang === 'vi' ? 'Dữ liệu & thống kê' : 'Data & statistics',
            hint: lang === 'vi' ? 'Xác suất và phân tích dữ liệu' : 'Probability and data analysis',
            icon: <Layers size={17} />,
          },
          custom,
        ]
      : [
          {
            id: 'ai',
            track: undefined,
            label: lang === 'vi' ? 'Trí tuệ nhân tạo' : 'Artificial intelligence',
            hint: lang === 'vi' ? 'Học máy, dữ liệu và ứng dụng AI' : 'Machine learning, data and AI',
            icon: <Sparkles size={17} />,
          },
          {
            id: 'software',
            track: undefined,
            label: lang === 'vi' ? 'Phát triển phần mềm' : 'Software development',
            hint: lang === 'vi' ? 'Xây dựng sản phẩm và hệ thống' : 'Build products and systems',
            icon: <GitBranch size={17} />,
          },
          {
            id: 'data',
            track: undefined,
            label: lang === 'vi' ? 'Khoa học dữ liệu' : 'Data science',
            hint: lang === 'vi' ? 'Phân tích, thống kê và mô hình' : 'Analysis, statistics and models',
            icon: <Layers size={17} />,
          },
          custom,
        ];
  }, [board?.selections?.track_required, tracks, programId, lang]);

  const gpa4 = useMemo(() => extractGpa4Num(profile), [profile]);
  const thesisThreshold = 2.7;

  const markStaleIfNeeded = () => {
    if (Object.keys(variants).length > 0) setStale(true);
  };

  const jumpToStep = (key: StepKey) => {
    const idx = steps.indexOf(key);
    if (idx !== -1) {
      setStepIndex(idx);
      setReviewMode(false);
    }
  };

  const advanceAfter = (idx: number) => {
    if (idx + 1 < steps.length) {
      setStepIndex(idx + 1);
      setReviewMode(false);
    } else {
      setReviewMode(true);
    }
  };

  const chooseDirection = (opt: (typeof directionOptions)[number]) => {
    if (opt.id === 'custom') {
      setShowCustomForm(true);
      return;
    }
    setShowCustomForm(false);
    setDirectionId(opt.id);
    setDirectionLabel(opt.label);
    if (opt.track) onSelectTrack(opt.track);
    markStaleIfNeeded();
    advanceAfter(0);
  };

  const confirmCustomDirection = (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = customDirection.trim();
    if (!cleaned) return;
    setDirectionId('custom');
    setDirectionLabel(cleaned);
    setShowCustomForm(false);
    markStaleIfNeeded();
    advanceAfter(0);
  };

  const chooseWorkload = (kind: WorkloadKind) => {
    setWorkload(kind);
    setCredits(creditsForWorkload(kind, credits));
    setConfirmedWorkload(true);
    markStaleIfNeeded();
  };

  const workloadLabel = () => {
    if (workload === 'light') return lang === 'vi' ? 'Nhẹ nhàng' : 'Light';
    if (workload === 'heavy') return lang === 'vi' ? 'Tập trung' : 'Intensive';
    return lang === 'vi' ? 'Cân bằng' : 'Moderate';
  };

  if (!programId) {
    return (
      <div className="alert alert-warning">
        <span>
          {lang === 'vi'
            ? 'Chưa xác định được CTĐT từ hồ sơ VNU. Vào tab Hồ sơ của tôi để đồng bộ bảng điểm và xác nhận CTĐT.'
            : 'Academic program not resolved yet. Open My Profile to sync your transcript and confirm your program.'}
        </span>
        <button type="button" className="btn btn-sm btn-primary" onClick={onOpenProfile}>
          {lang === 'vi' ? 'Mở Hồ sơ' : 'Open Profile'}
        </button>
      </div>
    );
  }

  const runGenerate = async (
    overridePins = pinnedCodes,
    overrideExcludes = excludedCodes,
  ) => {
    if (!readyToGenerate) return;
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    setBusy(true);
    setError(null);
    setNotice(null);
    setStale(false);
    setEnhancedExplanations({});

    try {
      const ctx = await academicApi.getAcademicContext({
        program_id: programId,
        selected_track_id: selectedTrackId,
        selected_graduation_path_id: selectedPathId,
      });
      const rev = ctx.revision || board?.context_revision;
      if (!rev) throw new Error('missing_context_revision');

      const topicMap: Record<string, string[]> = {
        ai: ['artificial_intelligence'],
        software: ['software_engineering'],
        data: ['data_science'],
        applied: ['mathematics'],
      };
      const interestTopics = topicMap[directionId] ?? [];
      const combinedGoal = [goalNote.trim(), directionId === 'custom' ? customDirection.trim() : '']
        .filter(Boolean)
        .join('. ')
        .slice(0, 500);
      const remainingTerms = estimateRemainingTerms(targetYear, targetSemester);
      const formInputPayload = {
        values: {
          workload,
          target_credits: credits,
          interest_topics: interestTopics,
          orientation: directionId === 'research' ? 'research' : null,
        },
        explicit_fields: [
          ...(confirmedWorkload ? ['workload', 'target_credits'] : []),
          ...(interestTopics.length ? ['interest_topics'] : []),
          ...(directionId === 'research' ? ['orientation'] : []),
        ],
      };

      const res = await academicApi.recommendVariants(
        {
          program_id: programId,
          expected_revision: rev,
          selected_track_id: selectedTrackId || null,
          selected_graduation_path_id: selectedPathId || null,
          max_credits: credits,
          credit_tolerance: 2,
          target_remaining_terms: remainingTerms,
          limit: 20,
          goal: combinedGoal,
          form_input: formInputPayload,
          variants: VARIANT_WEIGHTS,
          primary_variant: 'balanced',
          allow_co_enrollment: allowCoEnrollment,
          include_improvements: includeImprovements,
          include_narrative: includeNarrative,
          pinned_course_codes: overridePins.length ? overridePins : undefined,
          excluded_course_codes: overrideExcludes.length ? overrideExcludes : undefined,
          base_plan_ids: basePlanIds.length ? basePlanIds : undefined,
          language: lang,
        },
        controller.signal,
      );

      setVariants(res.variants ?? {});
      setContextRevision(res.context_revision || rev);
      setActiveVariant('balanced');
      setTimeout(() => {
        resultsRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }, 60);
    } catch (err) {
      if ((err as Error).name === 'AbortError') return;
      setError(
        err instanceof ApiError
          ? err.detail
          : lang === 'vi'
            ? 'Không tạo được gợi ý học phần.'
            : 'Failed to generate recommendations.',
      );
    } finally {
      setBusy(false);
    }
  };

  const handleEnhanceExplanation = async () => {
    const currentPlan = variants[activeVariant];
    if (!currentPlan || currentPlan.recommendations.length === 0 || !contextRevision) return;
    setEnhancing(true);
    setError(null);
    try {
      const topicMap: Record<string, string[]> = {
        ai: ['artificial_intelligence'],
        software: ['software_engineering'],
        data: ['data_science'],
        applied: ['mathematics'],
      };
      const interestTopics = topicMap[directionId] ?? [];
      const combinedGoal = [goalNote.trim(), directionId === 'custom' ? customDirection.trim() : '']
        .filter(Boolean)
        .join('. ')
        .slice(0, 500);
      const res = await academicApi.explainBundle({
        program_id: programId,
        expected_revision: contextRevision,
        selected_track_id: selectedTrackId || null,
        selected_graduation_path_id: selectedPathId || null,
        goal: combinedGoal,
        max_credits: credits,
        credit_tolerance: 2,
        form_input: {
          values: {
            workload,
            target_credits: credits,
            interest_topics: interestTopics,
            orientation: directionId === 'research' ? 'research' : null,
          },
          explicit_fields: [
            ...(confirmedWorkload ? ['workload', 'target_credits'] : []),
            ...(interestTopics.length ? ['interest_topics'] : []),
            ...(directionId === 'research' ? ['orientation'] : []),
          ],
        },
        course_codes: currentPlan.recommendations.map((c) => c.code),
        include_improvements: includeImprovements,
        include_narrative: true,
        allow_co_enrollment: allowCoEnrollment,
        ranking_weights: VARIANT_WEIGHTS[activeVariant],
        language: lang,
      });
      if (res.plan_explanation) {
        setEnhancedExplanations((prev) => ({
          ...prev,
          [activeVariant]: res.plan_explanation,
        }));
      }
    } catch (err) {
      setError(
        err instanceof ApiError
          ? `${lang === 'vi' ? 'Chưa bật hoặc không kết nối được AI (giữ nguyên danh sách môn): ' : 'AI explanation unavailable (courses preserved): '}${err.detail}`
          : 'AI explanation unavailable',
      );
    } finally {
      setEnhancing(false);
    }
  };

  const togglePin = (code: string) => {
    setExcludedCodes((prev) => prev.filter((c) => c !== code));
    setPinnedCodes((prev) => (prev.includes(code) ? prev.filter((c) => c !== code) : [...prev, code]));
    markStaleIfNeeded();
  };

  const toggleExclude = (code: string) => {
    setPinnedCodes((prev) => prev.filter((c) => c !== code));
    setExcludedCodes((prev) =>
      prev.includes(code) ? prev.filter((c) => c !== code) : [...prev, code],
    );
    markStaleIfNeeded();
  };

  const openSaveDialog = () => {
    const plan = variants[activeVariant];
    if (!plan) return;
    const meta = VARIANT_META[activeVariant];
    setSaveTitle(
      `${lang === 'vi' ? 'Phương án' : 'Plan'}: ${lang === 'vi' ? meta.viTitle : meta.enTitle}`,
    );
    setSaveModalOpen(true);
  };

  const handleConfirmSavePlan = async (e: React.FormEvent) => {
    e.preventDefault();
    const currentPlan = variants[activeVariant];
    if (!currentPlan || currentPlan.recommendations.length === 0) return;
    setSavingPlan(true);
    setError(null);
    setNotice(null);
    try {
      const freshBoard = board?.plan_basis
        ? board
        : await academicApi.getCourseStatus({
            selected_track_id: selectedTrackId,
            selected_graduation_path_id: selectedPathId,
          });
      if (!freshBoard.plan_basis) {
        setError('Missing plan basis from /me/course-status');
        return;
      }
      await academicApi.createSemesterPlan({
        title: saveTitle.trim() || 'Kế hoạch kỳ tới',
        academic_year_start: saveYear,
        semester: saveSemester,
        max_credits: Math.min(30, Math.max(credits, currentPlan.selected_credits || credits)),
        selected_track_id: selectedTrackId || null,
        selected_graduation_path_id: selectedPathId || null,
        course_codes: currentPlan.recommendations.map((c) => c.code),
        expected_basis: freshBoard.plan_basis,
      });
      setSaveModalOpen(false);
      setNotice(
        lang === 'vi'
          ? 'Đã lưu phương án gợi ý vào Kế hoạch học kỳ!'
          : 'Saved recommended bundle to Semester Plans!',
      );
      onSavedPlan();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to save plan');
    } finally {
      setSavingPlan(false);
    }
  };

  const currentPlan = variants[activeVariant] ?? null;
  const activeExplanation = currentPlan
    ? enhancedExplanations[activeVariant] ?? currentPlan.plan_explanation ?? null
    : null;
  const availableVariants = VARIANTS.filter((id) => variants[id]);

  const earnedCredits = board?.progress?.total?.earned_credits ?? 0;
  const requiredCredits = board?.progress?.total?.required_credits ?? 130;
  const nextCredits = currentPlan?.selected_credits ?? 0;
  const projectedEarned = earnedCredits + nextCredits;
  const afterNextRemaining = Math.max(0, requiredCredits - projectedEarned);
  const currentPct =
    requiredCredits > 0 ? Math.min(100, Math.round((earnedCredits / requiredCredits) * 100)) : 0;
  const projectedPct =
    requiredCredits > 0 ? Math.min(100, Math.round((projectedEarned / requiredCredits) * 100)) : 0;

  const chosenPath = paths.find((p) => p.id === selectedPathId);
  const hasThesis = paths.some(isThesisPath);

  const stepLabels: Record<StepKey, string> = {
    direction: lang === 'vi' ? '1. Định hướng' : '1. Direction',
    workload: lang === 'vi' ? '2. Tải học' : '2. Workload',
    deadline: lang === 'vi' ? '3. Mục tiêu' : '3. Goal',
    graduation: lang === 'vi' ? '4. Tốt nghiệp' : '4. Graduation',
  };

  const comparison =
    compareOpen && variants[compareLeft] && variants[compareRight]
      ? comparePlans(variants[compareLeft], variants[compareRight])
      : null;

  return (
    <div className="stack">
      <div>
        <h2 className="card-title" style={{ fontSize: 22 }}>
          {lang === 'vi' ? 'Gợi ý học phần cho kỳ tới' : 'Course recommendations for next semester'}
        </h2>
        <p className="card-subtitle">
          {lang === 'vi'
            ? 'Trả lời vài câu hỏi ngắn để hệ thống đối chiếu điều kiện tiên quyết và xếp 3 phương án đăng ký phù hợp nhất.'
            : 'Answer a few short questions to filter prerequisites and compare 3 tailored semester bundles.'}
        </p>
      </div>

      <div className="rec-shell">
        {/* Left: Guided Conversational Intake + Results */}
        <div className="stack">
          <section className="card stack">
            {/* Step Progress & Answered Transcript Pills */}
            <div className="rec-step-bar">
              {steps.map((key, idx) => {
                const done = isAnswered(key);
                const active = !reviewMode && currentStep === key;
                return (
                  <button
                    key={key}
                    type="button"
                    className={`rec-step-pill ${active ? 'is-current' : done ? 'is-done' : ''}`}
                    onClick={() => jumpToStep(key)}
                  >
                    {done && <Check size={12} />}
                    <span>{stepLabels[key]}</span>
                  </button>
                );
              })}
              {readyToGenerate && (
                <button
                  type="button"
                  className={`rec-step-pill ${reviewMode ? 'is-current' : ''}`}
                  onClick={() => setReviewMode(true)}
                >
                  <Sparkles size={12} />
                  <span>{lang === 'vi' ? 'Tìm phương án' : 'Generate'}</span>
                </button>
              )}
            </div>

            {/* Active Wizard Question */}
            {!reviewMode && currentStep === 'direction' && (
              <div className="stack panel-enter">
                <div>
                  <h3 className="card-title" style={{ fontSize: 17 }}>
                    {lang === 'vi'
                      ? 'Kỳ tới bạn muốn nghiêng về hướng nào?'
                      : 'Which direction do you want to focus on next semester?'}
                  </h3>
                  <p className="card-subtitle">
                    {lang === 'vi'
                      ? 'Chọn một hướng gợi ý hoặc tự nhập chủ đề quan tâm của bạn.'
                      : 'Choose a suggested direction or enter your own topic.'}
                  </p>
                </div>

                <div className="rec-choice-grid">
                  {directionOptions.map((opt) => {
                    const selected = directionId === opt.id;
                    return (
                      <button
                        key={opt.id}
                        type="button"
                        className={`rec-choice-card ${selected ? 'is-selected' : ''}`}
                        onClick={() => chooseDirection(opt)}
                      >
                        <div className="row" style={{ gap: 11, flexWrap: 'nowrap', minWidth: 0, flex: 1 }}>
                          <span className="rec-choice-icon">{opt.icon}</span>
                          <div style={{ minWidth: 0 }}>
                            <strong style={{ display: 'block', fontSize: 13.5 }}>{opt.label}</strong>
                            <span className="muted" style={{ fontSize: 12 }}>
                              {opt.hint}
                            </span>
                          </div>
                        </div>
                        <ArrowRight size={15} color="var(--text-muted)" style={{ flexShrink: 0 }} />
                      </button>
                    );
                  })}
                </div>

                {showCustomForm && (
                  <form className="card-soft stack" onSubmit={confirmCustomDirection}>
                    <div className="field">
                      <label htmlFor="rec-custom-dir">
                        {lang === 'vi'
                          ? 'Định hướng bạn muốn theo đuổi'
                          : 'The direction you want to pursue'}
                      </label>
                      <input
                        id="rec-custom-dir"
                        className="input"
                        value={customDirection}
                        onChange={(e) => setCustomDirection(e.target.value)}
                        placeholder={
                          lang === 'vi'
                            ? 'Ví dụ: an toàn thông tin, phát triển game, học sâu…'
                            : 'e.g. cybersecurity, game development, deep learning…'
                        }
                        required
                      />
                    </div>
                    <div className="row">
                      <button type="submit" className="btn btn-primary btn-sm">
                        {lang === 'vi' ? 'Dùng định hướng này' : 'Use this direction'}
                      </button>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => setShowCustomForm(false)}
                      >
                        {lang === 'vi' ? 'Hủy' : 'Cancel'}
                      </button>
                    </div>
                  </form>
                )}
              </div>
            )}

            {!reviewMode && currentStep === 'workload' && (
              <div className="stack panel-enter">
                <div>
                  <h3 className="card-title" style={{ fontSize: 17 }}>
                    {lang === 'vi'
                      ? 'Bạn muốn tải học kỳ tới ở mức nào?'
                      : 'What study load do you prefer next semester?'}
                  </h3>
                  <p className="card-subtitle">
                    {lang === 'vi'
                      ? 'Hệ thống tối ưu tổ hợp môn trong biên độ ±2 tín chỉ quanh mức bạn chọn.'
                      : 'The optimizer targets within ±2 credits around your chosen load.'}
                  </p>
                </div>

                <div className="rec-choice-grid rec-choice-grid-3">
                  {(
                    [
                      ['light', lang === 'vi' ? 'Nhẹ nhàng' : 'Light', '14–17 TC'],
                      ['moderate', lang === 'vi' ? 'Cân bằng' : 'Moderate', '18–20 TC'],
                      ['heavy', lang === 'vi' ? 'Tập trung' : 'Intensive', '21–30 TC'],
                    ] as Array<[WorkloadKind, string, string]>
                  ).map(([kind, title, range]) => (
                    <button
                      key={kind}
                      type="button"
                      className={`rec-choice-card ${workload === kind && confirmedWorkload ? 'is-selected' : ''}`}
                      onClick={() => chooseWorkload(kind)}
                    >
                      <div>
                        <strong style={{ display: 'block', fontSize: 14 }}>{title}</strong>
                        <span className="muted" style={{ fontSize: 12 }}>
                          {range}
                        </span>
                      </div>
                      <ArrowRight size={14} color="var(--text-muted)" />
                    </button>
                  ))}
                </div>

                <div className="card-soft stack" style={{ gap: 8 }}>
                  <div className="row-between" style={{ fontSize: 13 }}>
                    <span>{lang === 'vi' ? 'Số tín chỉ mục tiêu (T):' : 'Target credits (T):'}</span>
                    <strong className="badge badge-primary">{credits} TC</strong>
                  </div>
                  <input
                    type="range"
                    min={CREDIT_LIMITS[workload].min}
                    max={CREDIT_LIMITS[workload].max}
                    value={credits}
                    onChange={(e) => {
                      setCredits(Number(e.target.value));
                      setConfirmedWorkload(true);
                      markStaleIfNeeded();
                    }}
                  />
                  <div>
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      onClick={() => {
                        setConfirmedWorkload(true);
                        advanceAfter(1);
                      }}
                    >
                      {lang === 'vi' ? `Xác nhận ${credits} TC & tiếp tục` : `Confirm ${credits} credits`}
                    </button>
                  </div>
                </div>
              </div>
            )}

            {!reviewMode && currentStep === 'deadline' && (
              <div className="stack panel-enter">
                <div>
                  <h3 className="card-title" style={{ fontSize: 17 }}>
                    {lang === 'vi'
                      ? 'Bạn dự kiến hoàn thành chương trình vào mốc nào?'
                      : 'When do you aim to complete your degree?'}
                  </h3>
                  <p className="card-subtitle">
                    {lang === 'vi'
                      ? 'Dùng để tính số học kỳ còn lại và ưu tiên nhịp độ môn bắt buộc.'
                      : 'Used to estimate remaining terms and pace required courses.'}
                  </p>
                </div>

                <div className="grid grid-2">
                  <div className="field">
                    <label htmlFor="rec-target-sem">
                      {lang === 'vi' ? 'Học kỳ mục tiêu' : 'Target semester'}
                    </label>
                    <select
                      id="rec-target-sem"
                      className="select"
                      value={targetSemester}
                      onChange={(e) => {
                        setTargetSemester(Number(e.target.value) as 1 | 2);
                        markStaleIfNeeded();
                      }}
                    >
                      <option value={1}>HK 1</option>
                      <option value={2}>HK 2</option>
                    </select>
                  </div>
                  <div className="field">
                    <label htmlFor="rec-target-year">
                      {lang === 'vi' ? 'Năm học mục tiêu' : 'Target academic year'}
                    </label>
                    <select
                      id="rec-target-year"
                      className="select"
                      value={targetYear}
                      onChange={(e) => {
                        setTargetYear(Number(e.target.value));
                        markStaleIfNeeded();
                      }}
                    >
                      {gradWin.years.map((y) => (
                        <option key={y} value={y}>
                          {y}–{y + 1}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div className="row-between card-soft" style={{ fontSize: 13 }}>
                  <span className="muted">
                    {lang === 'vi' ? 'Số học kỳ còn lại ước tính:' : 'Estimated remaining terms:'}{' '}
                    <strong>{estimateRemainingTerms(targetYear, targetSemester) ?? '—'}</strong>
                  </span>
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    onClick={() => {
                      setConfirmedDeadline(true);
                      advanceAfter(2);
                    }}
                  >
                    {lang === 'vi' ? 'Xác nhận mốc tốt nghiệp' : 'Confirm milestone'}
                  </button>
                </div>
              </div>
            )}

            {!reviewMode && currentStep === 'graduation' && (
              <div className="stack panel-enter">
                <div>
                  <h3 className="card-title" style={{ fontSize: 17 }}>
                    {lang === 'vi'
                      ? 'Bạn dự định hoàn thành tốt nghiệp theo hướng nào?'
                      : 'Which graduation track do you plan to take?'}
                  </h3>
                </div>

                <div className="rec-choice-grid">
                  {paths.map((p) => {
                    const thesis = isThesisPath(p);
                    const recForGpa =
                      gpa4 !== null &&
                      ((thesis && gpa4 >= thesisThreshold) || (!thesis && gpa4 < thesisThreshold));
                    return (
                      <button
                        key={p.id}
                        type="button"
                        className={`rec-choice-card ${selectedPathId === p.id ? 'is-selected' : ''} ${recForGpa ? 'is-recommended' : ''}`}
                        onClick={() => {
                          onSelectPath(p.id);
                          markStaleIfNeeded();
                          setReviewMode(true);
                        }}
                      >
                        <div className="stack" style={{ gap: 4, minWidth: 0, flex: 1 }}>
                          <div className="row" style={{ gap: 8 }}>
                            <strong style={{ fontSize: 13.5 }}>{p.name}</strong>
                            {recForGpa && (
                              <StatusBadge tone="success">
                                {thesis
                                  ? `Đề xuất · GPA ${gpa4?.toFixed(2)} ≥ 2.70`
                                  : 'Phù hợp GPA hiện tại'}
                              </StatusBadge>
                            )}
                          </div>
                          <span className="muted" style={{ fontSize: 12 }}>
                            {thesis && gpa4 !== null && gpa4 < thesisThreshold
                              ? `GPA ${gpa4.toFixed(2)} < 2.70 (tham khảo quy định Khoa)`
                              : lang === 'vi'
                                ? 'Xem môn phù hợp với nhánh này'
                                : 'Find courses for this path'}
                          </span>
                        </div>
                        <ArrowRight size={15} color="var(--text-muted)" style={{ flexShrink: 0 }} />
                      </button>
                    );
                  })}
                </div>
              </div>
            )}

            {/* Final Ready / Review Panel */}
            {(reviewMode || readyToGenerate) && (
              <div className="stack" style={{ borderTop: '1px solid var(--border-subtle)', paddingTop: 14 }}>
                <div className="field">
                  <label htmlFor="rec-goal-note">
                    {lang === 'vi'
                      ? 'Ghi chú mục tiêu bổ sung (tùy chọn)'
                      : 'Optional extra goal note'}
                  </label>
                  <input
                    id="rec-goal-note"
                    className="input"
                    value={goalNote}
                    onChange={(e) => {
                      setGoalNote(e.target.value);
                      markStaleIfNeeded();
                    }}
                    placeholder={
                      lang === 'vi'
                        ? 'Ví dụ: ưu tiên môn thực hành, tránh học quá nặng lý thuyết…'
                        : 'e.g. prefer hands-on practice, avoid heavy theory…'
                    }
                  />
                </div>

                <details>
                  <summary style={{ cursor: 'pointer', fontSize: 13, fontWeight: 600 }}>
                    {lang === 'vi' ? 'Tùy chọn nâng cao & Kế hoạch đang học' : 'Advanced options'}
                  </summary>
                  <div className="stack" style={{ marginTop: 10 }}>
                    <div className="row" style={{ gap: 18 }}>
                      <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 13 }}>
                        <input
                          type="checkbox"
                          checked={allowCoEnrollment}
                          onChange={(e) => {
                            setAllowCoEnrollment(e.target.checked);
                            markStaleIfNeeded();
                          }}
                        />
                        <span>
                          {lang === 'vi'
                            ? 'Cho phép học song hành tiên quyết hợp lệ'
                            : 'Allow valid co-enrollment'}
                        </span>
                      </label>
                      <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 13 }}>
                        <input
                          type="checkbox"
                          checked={includeImprovements}
                          onChange={(e) => {
                            setIncludeImprovements(e.target.checked);
                            markStaleIfNeeded();
                          }}
                        />
                        <span>
                          {lang === 'vi' ? 'Gợi ý thêm môn cải thiện (D/D+)' : 'Include grade improvements'}
                        </span>
                      </label>
                    </div>

                    {plans.length > 0 && (
                      <div className="stack" style={{ gap: 5 }}>
                        <span className="kpi-label">
                          {lang === 'vi'
                            ? 'Xem như đang học các kế hoạch đã lưu:'
                            : 'Treat saved plans as in-progress:'}
                        </span>
                        <div className="row">
                          {plans.map((p) => (
                            <label
                              key={p.id}
                              className="badge badge-neutral"
                              style={{ cursor: 'pointer' }}
                            >
                              <input
                                type="checkbox"
                                checked={basePlanIds.includes(p.id)}
                                onChange={(e) => {
                                  setBasePlanIds((prev) =>
                                    e.target.checked
                                      ? [...prev, p.id]
                                      : prev.filter((id) => id !== p.id),
                                  );
                                  markStaleIfNeeded();
                                }}
                              />
                              <span>{p.title}</span>
                            </label>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                </details>

                <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13 }}>
                  <input
                    type="checkbox"
                    checked={includeNarrative}
                    onChange={(e) => {
                      setIncludeNarrative(e.target.checked);
                      markStaleIfNeeded();
                    }}
                  />
                  <span>
                    {lang === 'vi'
                      ? 'Tự động viết nhận xét tổng thể bằng AI cho phương án chính (giữ nguyên môn đã chọn)'
                      : 'Automatically write an AI summary for the primary option'}
                  </span>
                </label>

                <div className="row">
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={busy || !readyToGenerate}
                    onClick={() => void runGenerate()}
                  >
                    <Sparkles size={15} />
                    <span>
                      {busy
                        ? lang === 'vi'
                          ? 'Đang đối chiếu & tối ưu…'
                          : 'Optimizing options…'
                        : lang === 'vi'
                          ? 'Tìm phương án cho mình'
                          : 'Find my study options'}
                    </span>
                  </button>
                  {!readyToGenerate && (
                    <span className="muted" style={{ fontSize: 12 }}>
                      {lang === 'vi'
                        ? 'Hoàn tất các bước phía trên để mở nút gợi ý.'
                        : 'Complete the steps above to generate options.'}
                    </span>
                  )}
                </div>
              </div>
            )}
          </section>

          {error && <div className="alert alert-danger">{error}</div>}
          {notice && <div className="alert alert-success">{notice}</div>}
          {stale && (
            <div className="alert alert-warning">
              <span>
                {lang === 'vi'
                  ? 'Tiêu chí hoặc ràng buộc vừa thay đổi — bấm "Tìm phương án cho mình" để cập nhật kết quả.'
                  : 'Preferences or constraints changed — re-run to refresh suggestions.'}
              </span>
              <button
                type="button"
                className="btn btn-sm btn-primary"
                onClick={() => void runGenerate()}
                disabled={busy || !readyToGenerate}
              >
                {lang === 'vi' ? 'Cập nhật lại' : 'Refresh options'}
              </button>
            </div>
          )}

          {/* 3-Plan Results Section (#rec-results) */}
          {availableVariants.length > 0 && currentPlan && (
            <section ref={resultsRef} className="card stack panel-enter">
              <div className="row-between">
                <div>
                  <h3 className="card-title" style={{ fontSize: 18 }}>
                    {lang === 'vi'
                      ? 'Ba phương án gợi ý cho học kỳ tới'
                      : 'Three study plans for next semester'}
                  </h3>
                  <p className="card-subtitle">
                    {lang === 'vi'
                      ? 'Cùng lọc từ các môn bạn đủ điều kiện học, khác nhau ở mức ưu tiên giữa định hướng cá nhân và tiến độ tốt nghiệp.'
                      : 'All filtered by prerequisite eligibility, differing in balance between interest and graduation pace.'}
                  </p>
                </div>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={availableVariants.length < 2}
                  onClick={() => {
                    setCompareLeft(availableVariants[0]);
                    setCompareRight(availableVariants[1] ?? availableVariants[0]);
                    setCompareOpen(true);
                  }}
                >
                  <Columns2 size={14} />
                  <span>{lang === 'vi' ? 'So sánh phương án' : 'Compare alternatives'}</span>
                </button>
              </div>

              {/* 3 Variant Tabs matching .rec-variant-tabs */}
              <div className="rec-variant-tabs" role="tablist">
                {availableVariants.map((id) => {
                  const v = variants[id];
                  const meta = VARIANT_META[id];
                  const isActive = activeVariant === id;
                  return (
                    <button
                      key={id}
                      type="button"
                      role="tab"
                      aria-selected={isActive}
                      className={`rec-variant-tab ${isActive ? 'active' : ''}`}
                      onClick={() => setActiveVariant(id)}
                    >
                      <div className="row-between" style={{ width: '100%' }}>
                        <strong style={{ fontSize: 14 }}>
                          {lang === 'vi' ? meta.viTitle : meta.enTitle}
                        </strong>
                        <StatusBadge tone={isActive ? 'primary' : 'neutral'}>
                          {v.selected_credits} TC
                        </StatusBadge>
                      </div>
                      <span className="muted" style={{ fontSize: 11.5 }}>
                        {lang === 'vi' ? meta.viDesc : meta.enDesc}
                      </span>
                    </button>
                  );
                })}
              </div>

              {/* Pinned / Excluded Constraint Bar */}
              {(pinnedCodes.length > 0 || excludedCodes.length > 0) && (
                <div className="rec-constraint-bar">
                  <div className="row" style={{ gap: 6 }}>
                    {pinnedCodes.map((code) => (
                      <button
                        key={`pin-${code}`}
                        type="button"
                        className="badge badge-primary mono"
                        style={{ border: 0, cursor: 'pointer' }}
                        onClick={() => togglePin(code)}
                      >
                        <Pin size={11} /> {code} ×
                      </button>
                    ))}
                    {excludedCodes.map((code) => (
                      <button
                        key={`ex-${code}`}
                        type="button"
                        className="badge badge-danger mono"
                        style={{ border: 0, cursor: 'pointer' }}
                        onClick={() => toggleExclude(code)}
                      >
                        <Ban size={11} /> {code} ×
                      </button>
                    ))}
                  </div>
                  <div className="row">
                    <button
                      type="button"
                      className="btn btn-sm btn-primary"
                      onClick={() => void runGenerate(pinnedCodes, excludedCodes)}
                      disabled={busy}
                    >
                      {lang === 'vi' ? 'Chạy lại theo ràng buộc' : 'Re-run with constraints'}
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => {
                        setPinnedCodes([]);
                        setExcludedCodes([]);
                        void runGenerate([], []);
                      }}
                    >
                      <RotateCcw size={12} />
                      <span>{lang === 'vi' ? 'Xóa ràng buộc' : 'Clear'}</span>
                    </button>
                  </div>
                </div>
              )}

              {/* Actions + PlanExplanation */}
              <div className="row-between">
                <StatusBadge tone="neutral">
                  {currentPlan.recommendations.length} {lang === 'vi' ? 'môn' : 'courses'} ·{' '}
                  {currentPlan.selected_credits} TC
                </StatusBadge>
                <div className="row">
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => void handleEnhanceExplanation()}
                    disabled={enhancing || currentPlan.recommendations.length === 0}
                  >
                    <Wand2 size={14} />
                    <span>
                      {enhancing
                        ? lang === 'vi'
                          ? 'Đang gọi AI…'
                          : 'Enhancing…'
                        : lang === 'vi'
                          ? 'Giải thích bằng AI'
                          : 'Enhance with AI'}
                    </span>
                  </button>
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    onClick={openSaveDialog}
                    disabled={currentPlan.recommendations.length === 0}
                  >
                    <BookmarkPlus size={14} />
                    <span>{lang === 'vi' ? 'Lưu phương án này' : 'Save this plan'}</span>
                  </button>
                </div>
              </div>

              {activeExplanation && (
                <div className="card-soft stack" style={{ gap: 8 }}>
                  <div className="row-between">
                    <strong>{activeExplanation.headline}</strong>
                    <StatusBadge
                      tone={
                        activeExplanation.explanation_source === 'llm_grounded'
                          ? 'primary'
                          : 'neutral'
                      }
                    >
                      {activeExplanation.explanation_source === 'llm_grounded'
                        ? 'AI Grounded'
                        : 'Data Grounded'}
                    </StatusBadge>
                  </div>
                  <p style={{ margin: 0, fontSize: 13 }}>{activeExplanation.bundle_rationale}</p>
                  {activeExplanation.highlights.length > 0 && (
                    <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13 }}>
                      {activeExplanation.highlights.map((h, i) => (
                        <li key={i}>{h}</li>
                      ))}
                    </ul>
                  )}
                  {activeExplanation.caveats.length > 0 && (
                    <div className="alert alert-warning" style={{ padding: '8px 12px', fontSize: 12 }}>
                      <div>
                        {activeExplanation.caveats.map((c, i) => (
                          <div key={i}>• {c}</div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}

              {currentPlan.warnings.length > 0 && (
                <div className="alert alert-warning">
                  <div>
                    {currentPlan.warnings.map((w, i) => (
                      <div key={i}>• {w}</div>
                    ))}
                  </div>
                </div>
              )}

              {/* Staggered Course Cards with Pin / Exclude / Details */}
              <div className="stack">
                {currentPlan.recommendations.map((item, idx) => {
                  const isPinned = pinnedCodes.includes(item.code);
                  return (
                    <article
                      key={item.code}
                      className="rec-course-card card-lift"
                      style={{ animationDelay: `${Math.min(idx * 55, 240)}ms` }}
                    >
                      <div className="row-between">
                        <div className="row" style={{ gap: 10, minWidth: 0, flex: '1 1 200px' }}>
                          <span className="rec-rank-badge">{idx + 1}</span>
                          <div style={{ minWidth: 0 }}>
                            <div className="row" style={{ gap: 8 }}>
                              <span className="mono" style={{ fontWeight: 700, fontSize: 13 }}>
                                {item.code}
                              </span>
                              <strong>{item.name}</strong>
                            </div>
                          </div>
                        </div>
                        <div className="row rec-course-actions" style={{ gap: 6 }}>
                          <StatusBadge tone="neutral">{item.credits} TC</StatusBadge>
                          <StatusBadge tone="primary">
                            {item.match_score_pct !== null && item.match_score_pct !== undefined
                              ? `${item.match_score_pct}%`
                              : item.fit_probability !== null && item.fit_probability !== undefined
                                ? `~${Math.round(item.fit_probability * 100)}%`
                                : `${Math.round(item.score * 100)}%`}
                          </StatusBadge>
                          {item.is_retake && (
                            <StatusBadge tone="danger">
                              {lang === 'vi' ? 'Học lại (F)' : 'Retake (F)'}
                            </StatusBadge>
                          )}
                          {item.is_improvement && (
                            <StatusBadge tone="warning">
                              {lang === 'vi' ? 'Cải thiện' : 'Improve'}
                            </StatusBadge>
                          )}
                        </div>
                      </div>
                      <p style={{ margin: 0, fontSize: 13 }} className="muted">
                        {item.reason}
                      </p>
                      <div className="row rec-course-actions" style={{ gap: 6 }}>
                        <button
                          type="button"
                          className={`btn btn-sm ${isPinned ? 'btn-primary' : ''}`}
                          onClick={() => togglePin(item.code)}
                        >
                          <Pin size={12} />
                          <span>{isPinned ? (lang === 'vi' ? 'Đã ghim' : 'Pinned') : lang === 'vi' ? 'Ghim' : 'Pin'}</span>
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => toggleExclude(item.code)}
                        >
                          <Ban size={12} />
                          <span>{lang === 'vi' ? 'Loại trừ' : 'Exclude'}</span>
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => setSelectedCourse(item)}
                        >
                          <Info size={12} />
                          <span>{lang === 'vi' ? 'Chi tiết' : 'Details'}</span>
                        </button>
                      </div>
                    </article>
                  );
                })}
              </div>
            </section>
          )}
        </div>

        {/* Right Interactive Study Path Roadmap Sidebar (.rec-roadmap) */}
        <aside className="card stack rec-roadmap-aside">
          <div className="row" style={{ gap: 8 }}>
            <Compass size={18} color="var(--primary)" />
            <h3 className="card-title">
              {lang === 'vi' ? 'Lộ trình của bạn' : 'Your study path'}
            </h3>
          </div>

          <div
            className="stack"
            style={{ gap: 2, paddingBottom: 10, borderBottom: '1px solid var(--border-subtle)' }}
          >
            <button
              type="button"
              className="rec-summary-choice"
              onClick={() => jumpToStep('direction')}
            >
              <span className="muted" style={{ fontSize: 12 }}>
                {lang === 'vi' ? 'Định hướng' : 'Direction'}
              </span>
              <strong style={{ fontSize: 12.5 }}>
                {directionLabel || (lang === 'vi' ? 'Cùng khám phá' : 'Let’s explore')}
              </strong>
            </button>

            <button
              type="button"
              className="rec-summary-choice"
              onClick={() => jumpToStep('workload')}
            >
              <span className="muted" style={{ fontSize: 12 }}>
                {lang === 'vi' ? 'Tải học' : 'Study load'}
              </span>
              <strong style={{ fontSize: 12.5 }}>
                {workloadLabel()} · {credits} TC
              </strong>
            </button>

            <button
              type="button"
              className="rec-summary-choice"
              onClick={() => jumpToStep('deadline')}
            >
              <span className="muted" style={{ fontSize: 12 }}>
                {lang === 'vi' ? 'Mục tiêu' : 'Goal'}
              </span>
              <strong style={{ fontSize: 12.5 }}>
                {confirmedDeadline
                  ? `HK${targetSemester} · ${targetYear}–${targetYear + 1}`
                  : lang === 'vi'
                    ? 'Chọn mốc của bạn'
                    : 'Choose milestone'}
              </strong>
            </button>

            {paths.length > 0 && (
              <button
                type="button"
                className="rec-summary-choice"
                onClick={() => jumpToStep('graduation')}
              >
                <span className="muted" style={{ fontSize: 12 }}>
                  {lang === 'vi' ? 'Hướng tốt nghiệp' : 'Graduation path'}
                </span>
                <strong style={{ fontSize: 12.5 }}>
                  {chosenPath?.name ||
                    (!selectedPathId && gpa4 !== null && gpa4 >= thesisThreshold && hasThesis
                      ? lang === 'vi'
                        ? 'Đề xuất: Khóa luận'
                        : 'Suggested: Thesis'
                      : lang === 'vi'
                        ? 'Chưa chọn'
                        : 'Not selected')}
                </strong>
              </button>
            )}
          </div>

          {/* Paper Study Path Timeline */}
          <div className="rec-timeline">
            <div className="rec-milestone rec-milestone-start">
              <span className="rec-milestone-dot" aria-hidden="true" />
              <span className="kpi-label">{lang === 'vi' ? 'Hiện tại' : 'Current'}</span>
              <strong>
                {earnedCredits} / {requiredCredits} TC ({currentPct}%)
              </strong>
              <div className="progress-track" style={{ height: 6, marginTop: 2 }}>
                <div
                  className="progress-fill"
                  style={{ width: `${currentPct}%`, background: 'var(--success)' }}
                />
              </div>
              <small className="muted">
                {board?.courses?.eligible?.length ?? '—'}{' '}
                {lang === 'vi' ? 'môn đủ điều kiện' : 'eligible courses'}
              </small>
            </div>

            <div className="rec-milestone">
              <span className="rec-milestone-dot" aria-hidden="true" />
              <span className="kpi-label">{lang === 'vi' ? 'Kỳ tới' : 'Next semester'}</span>
              <strong>
                {currentPlan
                  ? `${lang === 'vi' ? VARIANT_META[activeVariant].viTitle : VARIANT_META[activeVariant].enTitle} · +${nextCredits} TC`
                  : `${credits} ± 2 TC`}
              </strong>
              {currentPlan && (
                <>
                  <div className="progress-track" style={{ height: 6, marginTop: 2 }}>
                    <div className="progress-fill" style={{ width: `${projectedPct}%` }} />
                  </div>
                  <small className="muted">{projectedPct}% CTĐT</small>
                </>
              )}
            </div>

            <div className="rec-milestone">
              <span className="rec-milestone-dot" aria-hidden="true" />
              <span className="kpi-label">{lang === 'vi' ? 'Tốt nghiệp' : 'Graduation'}</span>
              <strong>
                {afterNextRemaining} TC {lang === 'vi' ? 'còn lại sau kỳ tới' : 'remaining'}
              </strong>
              <small className="muted">
                ~{estimateRemainingTerms(targetYear, targetSemester) ?? Math.max(1, Math.ceil(afterNextRemaining / Math.max(12, credits)))}{' '}
                {lang === 'vi' ? 'kỳ tới mục tiêu' : 'terms to goal'}
              </small>
            </div>
          </div>
        </aside>
      </div>

      {/* Collapsible Algorithm Guide */}
      <details className="card">
        <summary style={{ cursor: 'pointer', fontSize: 13.5, fontWeight: 700 }}>
          {lang === 'vi'
            ? 'Cách hệ thống tính và giải thích gợi ý học phần'
            : 'How recommendations are calculated and explained'}
        </summary>
        <div className="grid grid-3" style={{ marginTop: 12, fontSize: 12.5 }}>
          <div className="card-soft">
            <strong>1. Rule Engine Tiên quyết</strong>
            <p className="muted" style={{ margin: '4px 0 0' }}>
              Loại bỏ môn đã đạt hoặc chưa thỏa mãn điều kiện tiên quyết AND/OR theo đúng CTĐT.
            </p>
          </div>
          <div className="card-soft">
            <strong>2. Tối ưu tổ hợp (Branch & Bound)</strong>
            <p className="muted" style={{ margin: '4px 0 0' }}>
              Chọn tổ hợp môn đạt tổng tín chỉ trong biên độ T ± 2, ưu tiên học lại môn F và khớp mục tiêu.
            </p>
          </div>
          <div className="card-soft">
            <strong>3. Giải thích có kiểm chứng</strong>
            <p className="muted" style={{ margin: '4px 0 0' }}>
              Mỗi môn đều hiển thị tín hiệu bảng điểm, điều kiện mở lớp và nhận xét dựa trên dữ liệu gốc.
            </p>
          </div>
        </div>
      </details>

      {/* Course Detail Modal */}
      <Modal
        open={selectedCourse !== null}
        title={selectedCourse ? `${selectedCourse.code} — ${selectedCourse.name}` : ''}
        onClose={() => setSelectedCourse(null)}
      >
        {selectedCourse && (
          <div className="stack">
            <div className="row">
              <StatusBadge tone="primary">{selectedCourse.credits} TC</StatusBadge>
              <StatusBadge tone="neutral">{selectedCourse.source_status}</StatusBadge>
              {selectedCourse.is_retake && <StatusBadge tone="danger">Học lại (F)</StatusBadge>}
            </div>
            <div>
              <strong>{lang === 'vi' ? 'Lý do phù hợp' : 'Fit Rationale'}:</strong>
              <p style={{ margin: '4px 0 0', fontSize: 13 }}>{selectedCourse.fit_reason}</p>
            </div>
            {selectedCourse.eligibility_reason.length > 0 && (
              <div>
                <strong>{lang === 'vi' ? 'Điều kiện học' : 'Eligibility Reasons'}:</strong>
                <ul style={{ margin: '4px 0 0', paddingLeft: 18, fontSize: 13 }}>
                  {selectedCourse.eligibility_reason.map((r, i) => (
                    <li key={i}>{r}</li>
                  ))}
                </ul>
              </div>
            )}
            {selectedCourse.transcript_signals.length > 0 && (
              <div>
                <strong>{lang === 'vi' ? 'Tín hiệu từ bảng điểm' : 'Transcript Signals'}:</strong>
                <ul style={{ margin: '4px 0 0', paddingLeft: 18, fontSize: 13 }}>
                  {selectedCourse.transcript_signals.map((s, i) => (
                    <li key={i}>{s}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
      </Modal>

      {/* Compare Two Alternatives Modal */}
      <Modal
        open={compareOpen}
        title={lang === 'vi' ? 'Đặt hai phương án cạnh nhau' : 'Compare two alternatives'}
        onClose={() => setCompareOpen(false)}
      >
        {comparison && (
          <div className="stack">
            <div className="grid grid-2">
              <div className="field">
                <label>{lang === 'vi' ? 'Phương án bên trái' : 'Left alternative'}</label>
                <select
                  className="select"
                  value={compareLeft}
                  onChange={(e) => setCompareLeft(e.target.value as VariantId)}
                >
                  {availableVariants.map((id) => (
                    <option key={id} value={id}>
                      {lang === 'vi' ? VARIANT_META[id].viTitle : VARIANT_META[id].enTitle}
                    </option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label>{lang === 'vi' ? 'Phương án bên phải' : 'Right alternative'}</label>
                <select
                  className="select"
                  value={compareRight}
                  onChange={(e) => setCompareRight(e.target.value as VariantId)}
                >
                  {availableVariants.map((id) => (
                    <option key={id} value={id}>
                      {lang === 'vi' ? VARIANT_META[id].viTitle : VARIANT_META[id].enTitle}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <p className="muted" style={{ margin: 0, fontSize: 13 }}>
              {comparison.shared.length} {lang === 'vi' ? 'môn chung' : 'shared'} ·{' '}
              {comparison.leftOnly.length + comparison.rightOnly.length}{' '}
              {lang === 'vi' ? 'môn khác biệt' : 'different'}
            </p>

            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>{lang === 'vi' ? 'Học phần' : 'Course'}</th>
                    <th>{lang === 'vi' ? VARIANT_META[compareLeft].viTitle : VARIANT_META[compareLeft].enTitle}</th>
                    <th>{lang === 'vi' ? VARIANT_META[compareRight].viTitle : VARIANT_META[compareRight].enTitle}</th>
                  </tr>
                </thead>
                <tbody>
                  {Array.from(
                    new Map(
                      [
                        ...variants[compareLeft].recommendations,
                        ...variants[compareRight].recommendations,
                      ].map((c) => [c.code, c]),
                    ).values(),
                  ).map((c) => {
                    const inLeft = variants[compareLeft].recommendations.some((x) => x.code === c.code);
                    const inRight = variants[compareRight].recommendations.some((x) => x.code === c.code);
                    return (
                      <tr key={c.code}>
                        <td>
                          <span className="mono">{c.code}</span> · {c.name}
                        </td>
                        <td className={inLeft ? 'rec-compare-included' : ''}>
                          {inLeft ? `${c.credits} TC` : '—'}
                        </td>
                        <td className={inRight ? 'rec-compare-included' : ''}>
                          {inRight ? `${c.credits} TC` : '—'}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
                <tfoot>
                  <tr>
                    <th>{lang === 'vi' ? 'Tổng tín chỉ' : 'Total credits'}</th>
                    <th>{variants[compareLeft].selected_credits} TC</th>
                    <th>{variants[compareRight].selected_credits} TC</th>
                  </tr>
                </tfoot>
              </table>
            </div>
          </div>
        )}
      </Modal>

      {/* Save Plan Modal */}
      <Modal
        open={saveModalOpen}
        title={lang === 'vi' ? 'Lưu phương án vào Kế hoạch học kỳ' : 'Save to Semester Plans'}
        onClose={() => setSaveModalOpen(false)}
      >
        <form className="stack" onSubmit={handleConfirmSavePlan}>
          <div className="field">
            <label htmlFor="save-plan-title">{lang === 'vi' ? 'Tên kế hoạch' : 'Plan title'}</label>
            <input
              id="save-plan-title"
              className="input"
              value={saveTitle}
              onChange={(e) => setSaveTitle(e.target.value)}
              required
            />
          </div>
          <div className="grid grid-2">
            <div className="field">
              <label htmlFor="save-plan-year">{lang === 'vi' ? 'Năm học' : 'Academic year'}</label>
              <input
                id="save-plan-year"
                type="number"
                className="input"
                value={saveYear}
                onChange={(e) => setSaveYear(Number(e.target.value) || 2026)}
              />
            </div>
            <div className="field">
              <label htmlFor="save-plan-sem">{lang === 'vi' ? 'Học kỳ' : 'Semester'}</label>
              <select
                id="save-plan-sem"
                className="select"
                value={saveSemester}
                onChange={(e) => setSaveSemester(Number(e.target.value))}
              >
                <option value={1}>HK 1</option>
                <option value={2}>HK 2</option>
                <option value={3}>HK Hè</option>
              </select>
            </div>
          </div>
          <div className="row">
            <button type="submit" className="btn btn-primary" disabled={savingPlan}>
              <BookmarkPlus size={14} />
              <span>{savingPlan ? '…' : lang === 'vi' ? 'Lưu kế hoạch' : 'Save Plan'}</span>
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
