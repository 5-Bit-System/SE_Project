import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowLeft,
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
  X,
} from 'lucide-react';
import { academicApi } from '../../api/academic';
import { ApiError } from '../../api/client';
import type {
  CourseStatusResponse,
  PlanExplanation,
  PortalProfileResponse,
  RecommendationIntentInfo,
  RecommendationResponse,
  RecommendationVariantsResponse,
  RecommendedCourse,
  SemesterPlan,
} from '../../api/types';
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
type ModalSubView = 'list' | 'course' | 'compare' | 'save';

interface ClarificationState {
  questions: string[];
  formatted: string[];
  isConflict: boolean;
}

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

const TOPIC_MAP: Record<string, string[]> = {
  ai: ['artificial_intelligence'],
  software: ['software_engineering'],
  data: ['data_science'],
  applied: ['mathematics'],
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

function isIntentNeedsClarification(intent?: RecommendationIntentInfo | null): boolean {
  if (!intent) return false;
  return intent.status === 'needs_clarification' || intent.needs_clarification === true;
}

function formatClarificationLine(raw: string, lang: 'vi' | 'en'): string {
  const fieldLabels: Record<string, string> = {
    interest_topics: lang === 'vi' ? 'Chủ đề quan tâm' : 'Focus topics',
    career_paths: lang === 'vi' ? 'Định hướng nghề nghiệp' : 'Career paths',
    workload: lang === 'vi' ? 'Tải học' : 'Study load',
    orientation: lang === 'vi' ? 'Phong cách học' : 'Study orientation',
    difficulty: lang === 'vi' ? 'Độ khó' : 'Content depth',
    target_credits: lang === 'vi' ? 'Số tín chỉ mục tiêu' : 'Target credits',
    course_type: lang === 'vi' ? 'Loại môn' : 'Course type',
  };
  const text = String(raw || '').trim();
  const match = /^([a-z_]+):\s*(.+)$/.exec(text);
  if (!match) return text;
  const label = fieldLabels[match[1]];
  return label ? `${label}: ${match[2]}` : text;
}

function extractClarification(
  res: RecommendationVariantsResponse & { intent?: RecommendationIntentInfo },
  lang: 'vi' | 'en',
): ClarificationState | null {
  const candidateIntents: RecommendationIntentInfo[] = [];
  if (isIntentNeedsClarification(res.intent)) {
    candidateIntents.push(res.intent!);
  }
  const primary = res.variants?.balanced;
  if (primary && isIntentNeedsClarification(primary.intent)) {
    candidateIntents.push(primary.intent!);
  }
  for (const variant of Object.values(res.variants ?? {})) {
    if (variant && variant !== primary && isIntentNeedsClarification(variant.intent)) {
      candidateIntents.push(variant.intent!);
    }
  }
  if (candidateIntents.length === 0) return null;

  const seenExact = new Set<string>();
  const seenFields = new Set<string>();
  const deduped: string[] = [];

  for (const intent of candidateIntents) {
    const rawItems: string[] = [];
    if (Array.isArray(intent.questions)) {
      for (const q of intent.questions) {
        if (typeof q === 'string' && q.trim()) rawItems.push(q.trim());
      }
    }
    if (typeof intent.clarification_question === 'string' && intent.clarification_question.trim()) {
      rawItems.push(intent.clarification_question.trim());
    }
    for (const item of rawItems) {
      if (seenExact.has(item)) continue;
      const fieldMatch = /^([a-z_]+):/.exec(item);
      if (fieldMatch) {
        const fieldKey = fieldMatch[1];
        if (seenFields.has(fieldKey)) continue;
        seenFields.add(fieldKey);
      }
      seenExact.add(item);
      deduped.push(item);
    }
  }

  if (deduped.length === 0) {
    deduped.push(
      lang === 'vi'
        ? 'Cần xác nhận lại định hướng học tập trước khi tạo phương án.'
        : 'Please clarify your study direction before generating options.',
    );
  }

  const isConflict = deduped.some((q) => {
    const text = String(q);
    return (
      /^(?:interest_topics|career_paths|orientation):/.test(text) &&
      (text.includes('bổ sung lựa chọn khác biểu mẫu') ||
        text.includes('lựa chọn biểu mẫu khác nhau') ||
        text.includes('lựa chọn biểu mẫu mâu thuẫn câu nhập'))
    );
  });

  return {
    questions: deduped,
    formatted: deduped.map((q) => formatClarificationLine(q, lang)),
    isConflict,
  };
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

  // Unified 4-step wizard state
  const [stepIndex, setStepIndex] = useState(0);

  const [directionId, setDirectionId] = useState('');
  const [directionLabel, setDirectionLabel] = useState('');
  const [customDirection, setCustomDirection] = useState('');
  const [showCustomForm, setShowCustomForm] = useState(false);
  const [confirmedDirection, setConfirmedDirection] = useState(false);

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

  // Results & Clarification state
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [stale, setStale] = useState(false);

  const [variants, setVariants] = useState<Record<string, RecommendationResponse>>({});
  const [clarification, setClarification] = useState<ClarificationState | null>(null);
  const [activeVariant, setActiveVariant] = useState<VariantId>('balanced');
  const [contextRevision, setContextRevision] = useState<string | null>(null);
  const [enhancing, setEnhancing] = useState(false);
  const [enhancedExplanations, setEnhancedExplanations] = useState<Record<string, PlanExplanation>>(
    {},
  );

  // Wide native <dialog id="rec-results-modal"> + in-modal sub-views
  const [resultsModalOpen, setResultsModalOpen] = useState(false);
  const [subView, setSubView] = useState<ModalSubView>('list');
  const [selectedCourse, setSelectedCourse] = useState<RecommendedCourse | null>(null);
  const [compareLeft, setCompareLeft] = useState<VariantId>('balanced');
  const [compareRight, setCompareRight] = useState<VariantId>('graduation');
  const [saveTitle, setSaveTitle] = useState('');
  const [saveYear, setSaveYear] = useState(new Date().getFullYear());
  const [saveSemester, setSaveSemester] = useState(1);
  const [savingPlan, setSavingPlan] = useState(false);

  const abortRef = useRef<AbortController | null>(null);
  const resultsDialogRef = useRef<HTMLDialogElement | null>(null);

  // Safely sync React open state with native <dialog> (including jsdom fallback)
  useEffect(() => {
    const dialogEl = resultsDialogRef.current;
    if (!dialogEl) return;
    if (resultsModalOpen) {
      if (!dialogEl.open) {
        if (typeof dialogEl.showModal === 'function') {
          try {
            dialogEl.showModal();
          } catch {
            dialogEl.setAttribute('open', '');
          }
        } else {
          dialogEl.setAttribute('open', '');
        }
      }
    } else if (dialogEl.open || dialogEl.hasAttribute('open')) {
      if (typeof dialogEl.close === 'function') {
        try {
          dialogEl.close();
        } catch {
          dialogEl.removeAttribute('open');
        }
      } else {
        dialogEl.removeAttribute('open');
      }
    }
  }, [resultsModalOpen]);

  // Keep closedby policy synced so sub-views / pending saves don't force-close prematurely
  useEffect(() => {
    const dialogEl = resultsDialogRef.current;
    if (!dialogEl) return;
    dialogEl.setAttribute('closedby', savingPlan || subView !== 'list' ? 'none' : 'any');
  }, [savingPlan, subView]);

  // Ensure Escape returns from an in-modal sub-view even when focus is outside <dialog> under closedby="none"
  useEffect(() => {
    if (!resultsModalOpen || subView === 'list') return;
    const handleDocumentKeyDown = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      e.preventDefault();
      if (savingPlan) return;
      setSubView('list');
    };
    document.addEventListener('keydown', handleDocumentKeyDown);
    return () => document.removeEventListener('keydown', handleDocumentKeyDown);
  }, [resultsModalOpen, subView, savingPlan]);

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
      return (
        confirmedDirection &&
        Boolean(directionId) &&
        (directionId !== 'custom' || Boolean(customDirection.trim() || directionLabel.trim())) &&
        (!board?.selections?.track_required || Boolean(selectedTrackId))
      );
    }
    if (key === 'workload') return confirmedWorkload;
    if (key === 'deadline') return confirmedDeadline;
    if (key === 'graduation') return Boolean(selectedPathId);
    return false;
  };

  const readyToGenerate = steps.every(isAnswered);
  const clampedStepIndex = Math.min(stepIndex, steps.length - 1);
  const currentStep: StepKey = steps[clampedStepIndex];
  const isLastStep = clampedStepIndex === steps.length - 1;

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
            hint:
              lang === 'vi'
                ? 'Mô hình hóa và bài toán thực tế'
                : 'Models and real-world problems',
            icon: <GitBranch size={17} />,
          },
          {
            id: 'research',
            track: undefined,
            label: lang === 'vi' ? 'Nghiên cứu' : 'Research',
            hint:
              lang === 'vi'
                ? 'Lý thuyết và nền tảng chuyên sâu'
                : 'Theory and deeper foundations',
            icon: <Sparkles size={17} />,
          },
          {
            id: 'data',
            track: undefined,
            label: lang === 'vi' ? 'Dữ liệu & thống kê' : 'Data & statistics',
            hint:
              lang === 'vi'
                ? 'Xác suất và phân tích dữ liệu'
                : 'Probability and data analysis',
            icon: <Layers size={17} />,
          },
          custom,
        ]
      : [
          {
            id: 'ai',
            track: undefined,
            label: lang === 'vi' ? 'Trí tuệ nhân tạo' : 'Artificial intelligence',
            hint:
              lang === 'vi'
                ? 'Học máy, dữ liệu và ứng dụng AI'
                : 'Machine learning, data and AI',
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
            hint:
              lang === 'vi'
                ? 'Phân tích, thống kê và mô hình'
                : 'Analysis, statistics and models',
            icon: <Layers size={17} />,
          },
          custom,
        ];
  }, [board?.selections?.track_required, tracks, programId, lang]);

  const gpa4 = useMemo(() => extractGpa4Num(profile), [profile]);
  const thesisThreshold = 2.7;

  const availableVariants = VARIANTS.filter((id) => variants[id]);
  const hasModalResults = availableVariants.length > 0 || clarification !== null;

  const markStaleIfNeeded = () => {
    if (availableVariants.length > 0 || clarification !== null) setStale(true);
  };

  const jumpToStep = (key: StepKey) => {
    const idx = steps.indexOf(key);
    if (idx !== -1) {
      setStepIndex(idx);
    }
  };

  const handleStepBack = () => {
    setStepIndex((prev) => Math.max(0, prev - 1));
  };

  const handleStepNext = () => {
    if (currentStep === 'direction') {
      if (!directionId) return;
      if (directionId === 'custom') {
        const cleaned = customDirection.trim();
        if (!cleaned && !directionLabel.trim()) return;
        if (cleaned) setDirectionLabel(cleaned);
      }
      setConfirmedDirection(true);
      if (clampedStepIndex + 1 < steps.length) setStepIndex(clampedStepIndex + 1);
      return;
    }
    if (currentStep === 'workload') {
      setConfirmedWorkload(true);
      if (clampedStepIndex + 1 < steps.length) setStepIndex(clampedStepIndex + 1);
      return;
    }
    if (currentStep === 'deadline') {
      setConfirmedDeadline(true);
      if (clampedStepIndex + 1 < steps.length) setStepIndex(clampedStepIndex + 1);
      return;
    }
  };

  const selectDirectionCard = (opt: (typeof directionOptions)[number]) => {
    setDirectionId(opt.id);
    if (opt.id === 'custom') {
      setShowCustomForm(true);
      setDirectionLabel(customDirection.trim() || opt.label);
    } else {
      setShowCustomForm(false);
      setDirectionLabel(opt.label);
      if (opt.track) onSelectTrack(opt.track);
    }
    markStaleIfNeeded();
  };

  const chooseWorkload = (kind: WorkloadKind) => {
    setWorkload(kind);
    setCredits(creditsForWorkload(kind, credits));
    markStaleIfNeeded();
  };

  const workloadLabel = () => {
    if (workload === 'light') return lang === 'vi' ? 'Nhẹ nhàng' : 'Light';
    if (workload === 'heavy') return lang === 'vi' ? 'Tập trung' : 'Intensive';
    return lang === 'vi' ? 'Cân bằng' : 'Moderate';
  };

  const openResultsModal = (targetSubView: ModalSubView = 'list') => {
    setSubView(targetSubView);
    setResultsModalOpen(true);
  };

  const closeResultsModal = () => {
    if (savingPlan) return;
    setResultsModalOpen(false);
    setSubView('list');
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

  const runGenerate = async (opts?: {
    overridePins?: string[];
    overrideExcludes?: string[];
    goalOverride?: string;
    directionIdOverride?: string;
    customDirectionOverride?: string;
    forceReady?: boolean;
  }) => {
    if (!opts?.forceReady && !readyToGenerate) return;
    const effectivePins = opts?.overridePins ?? pinnedCodes;
    const effectiveExcludes = opts?.overrideExcludes ?? excludedCodes;
    const effectiveDirectionId = opts?.directionIdOverride ?? directionId;
    const effectiveCustomDirection = opts?.customDirectionOverride ?? customDirection;
    const effectiveGoalNote = opts?.goalOverride ?? goalNote;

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

      const interestTopics = TOPIC_MAP[effectiveDirectionId] ?? [];
      const combinedGoal = [
        effectiveGoalNote.trim(),
        effectiveDirectionId === 'custom' ? effectiveCustomDirection.trim() : '',
      ]
        .filter(Boolean)
        .join('. ')
        .slice(0, 500);
      const remainingTerms = estimateRemainingTerms(targetYear, targetSemester);
      const formInputPayload = {
        values: {
          workload,
          target_credits: credits,
          interest_topics: interestTopics,
          orientation: effectiveDirectionId === 'research' ? 'research' : null,
        },
        explicit_fields: [
          ...(confirmedWorkload ? ['workload', 'target_credits'] : []),
          ...(interestTopics.length ? ['interest_topics'] : []),
          ...(effectiveDirectionId === 'research' ? ['orientation'] : []),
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
          pinned_course_codes: effectivePins.length ? effectivePins : undefined,
          excluded_course_codes: effectiveExcludes.length ? effectiveExcludes : undefined,
          base_plan_ids: basePlanIds.length ? basePlanIds : undefined,
          language: lang,
        },
        controller.signal,
      );

      setContextRevision(res.context_revision || rev);
      const detectedClarification = extractClarification(res, lang);
      if (detectedClarification) {
        setClarification(detectedClarification);
        setVariants({});
        openResultsModal('list');
        return;
      }

      setClarification(null);
      setVariants(res.variants ?? {});
      setActiveVariant('balanced');
      openResultsModal('list');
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

  const resolveConflictKeepBoth = () => {
    const note = goalNote.trim();
    let nextGoal: string;
    if (!note) {
      nextGoal = lang === 'vi' ? 'Thêm theo ghi chú đã nhập' : 'Also keep my note';
    } else if (!/\b(?:thêm|cũng|và|them|cung|va|also|and)\b/i.test(note)) {
      nextGoal = lang === 'vi' ? `Thêm: ${note}` : `Also: ${note}`;
    } else {
      nextGoal = note;
    }
    setGoalNote(nextGoal);
    void runGenerate({ goalOverride: nextGoal, forceReady: true });
  };

  const resolveConflictUseNote = () => {
    const note = goalNote.trim();
    setGoalNote(note);
    setDirectionId('custom');
    setDirectionLabel(lang === 'vi' ? 'Tự chọn (theo ghi chú)' : 'Custom (from note)');
    setCustomDirection('');
    setConfirmedDirection(true);
    setShowCustomForm(false);
    void runGenerate({
      directionIdOverride: 'custom',
      customDirectionOverride: '',
      goalOverride: note,
      forceReady: true,
    });
  };

  const handleEnhanceExplanation = async () => {
    const currentPlan = variants[activeVariant];
    if (!currentPlan || currentPlan.recommendations.length === 0 || !contextRevision) return;
    setEnhancing(true);
    setError(null);
    try {
      const interestTopics = TOPIC_MAP[directionId] ?? [];
      const combinedGoal = [
        goalNote.trim(),
        directionId === 'custom' ? customDirection.trim() : '',
      ]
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
    setPinnedCodes((prev) =>
      prev.includes(code) ? prev.filter((c) => c !== code) : [...prev, code],
    );
    markStaleIfNeeded();
  };

  const toggleExclude = (code: string) => {
    setPinnedCodes((prev) => prev.filter((c) => c !== code));
    setExcludedCodes((prev) =>
      prev.includes(code) ? prev.filter((c) => c !== code) : [...prev, code],
    );
    markStaleIfNeeded();
  };

  const openCourseSubView = (course: RecommendedCourse) => {
    setSelectedCourse(course);
    openResultsModal('course');
  };

  const openCompareSubView = () => {
    if (availableVariants.length < 2) return;
    setCompareLeft(availableVariants[0]);
    setCompareRight(availableVariants[1] ?? availableVariants[0]);
    openResultsModal('compare');
  };

  const openSaveSubView = () => {
    const plan = variants[activeVariant];
    if (!plan) return;
    const meta = VARIANT_META[activeVariant];
    setSaveTitle(
      `${lang === 'vi' ? 'Phương án' : 'Plan'}: ${lang === 'vi' ? meta.viTitle : meta.enTitle}`,
    );
    openResultsModal('save');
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
      setSubView('list');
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

  const directionNextDisabled =
    !directionId ||
    (directionId === 'custom' && !customDirection.trim() && !directionLabel.trim()) ||
    Boolean(board?.selections?.track_required && !selectedTrackId);

  const comparison =
    subView === 'compare' && variants[compareLeft] && variants[compareRight]
      ? comparePlans(variants[compareLeft], variants[compareRight])
      : null;

  const modalTitle =
    subView === 'course' && selectedCourse
      ? `${selectedCourse.code} — ${selectedCourse.name}`
      : subView === 'compare'
        ? lang === 'vi'
          ? 'Đặt hai phương án cạnh nhau'
          : 'Compare two alternatives'
        : subView === 'save'
          ? lang === 'vi'
            ? 'Lưu phương án vào Kế hoạch học kỳ'
            : 'Save to Semester Plans'
          : clarification
            ? lang === 'vi'
              ? 'Cần xác nhận lại định hướng học tập'
              : 'Clarify your study direction'
            : lang === 'vi'
              ? 'Ba phương án gợi ý cho học kỳ tới'
              : 'Three study plans for next semester';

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
        {/* Left: Unified 4-Step Wizard */}
        <section className="card rec-conversation stack">
          {/* Step Progress Pills */}
          <div className="rec-step-bar">
            {steps.map((key) => {
              const done = isAnswered(key);
              const active = currentStep === key;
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
          </div>

          <div className="rec-wizard-body stack">
            {/* Step 1: Direction */}
            {currentStep === 'direction' && (
              <div className="stack panel-enter">
                <div>
                  <h3 className="card-title" style={{ fontSize: 17 }}>
                    {lang === 'vi'
                      ? 'Kỳ tới bạn muốn nghiêng về hướng nào?'
                      : 'Which direction do you want to focus on next semester?'}
                  </h3>
                  <p className="card-subtitle">
                    {lang === 'vi'
                      ? 'Chọn một hướng phù hợp rồi bấm Tiếp tục, hoặc tự nhập chủ đề quan tâm của bạn.'
                      : 'Choose a direction and click Continue, or describe your own topic.'}
                  </p>
                </div>

                <div className="rec-choice-grid">
                  {directionOptions.map((opt) => {
                    const selected = directionId === opt.id;
                    return (
                      <button
                        key={opt.id}
                        type="button"
                        aria-pressed={selected}
                        className={`rec-choice-card ${selected ? 'is-selected' : ''}`}
                        onClick={() => selectDirectionCard(opt)}
                      >
                        <div className="row" style={{ gap: 11, flexWrap: 'nowrap' }}>
                          <span className="rec-choice-icon">{opt.icon}</span>
                          <div>
                            <strong style={{ display: 'block', fontSize: 13.5 }}>{opt.label}</strong>
                            <span className="muted" style={{ fontSize: 12 }}>
                              {opt.hint}
                            </span>
                          </div>
                        </div>
                        {selected ? (
                          <Check size={15} color="var(--primary)" />
                        ) : (
                          <ArrowRight size={15} color="var(--text-muted)" />
                        )}
                      </button>
                    );
                  })}
                </div>

                {(showCustomForm || directionId === 'custom') && (
                  <div className="card-soft stack">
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
                        onChange={(e) => {
                          setCustomDirection(e.target.value);
                          setDirectionLabel(
                            e.target.value.trim() ||
                              (lang === 'vi' ? 'Tự chọn' : 'Your own direction'),
                          );
                          markStaleIfNeeded();
                        }}
                        placeholder={
                          lang === 'vi'
                            ? 'Ví dụ: an toàn thông tin, phát triển game, học sâu…'
                            : 'e.g. cybersecurity, game development, deep learning…'
                        }
                      />
                    </div>
                  </div>
                )}
              </div>
            )}

            {/* Step 2: Workload */}
            {currentStep === 'workload' && (
              <div className="stack panel-enter">
                <div>
                  <h3 className="card-title" style={{ fontSize: 17 }}>
                    {lang === 'vi'
                      ? 'Bạn muốn tải học kỳ tới ở mức nào?'
                      : 'What study load do you prefer next semester?'}
                  </h3>
                  <p className="card-subtitle">
                    {lang === 'vi'
                      ? 'Chọn nhịp học và điều chỉnh số tín chỉ mục tiêu (±2 TC) rồi bấm Tiếp tục.'
                      : 'Choose a study load and target credits (±2 cr), then click Continue.'}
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
                      aria-pressed={workload === kind}
                      className={`rec-choice-card ${workload === kind ? 'is-selected' : ''}`}
                      onClick={() => chooseWorkload(kind)}
                    >
                      <div>
                        <strong style={{ display: 'block', fontSize: 14 }}>{title}</strong>
                        <span className="muted" style={{ fontSize: 12 }}>
                          {range}
                        </span>
                      </div>
                      {workload === kind ? (
                        <Check size={14} color="var(--primary)" />
                      ) : (
                        <ArrowRight size={14} color="var(--text-muted)" />
                      )}
                    </button>
                  ))}
                </div>

                <div className="card-soft stack" style={{ gap: 8 }}>
                  <div className="row-between" style={{ fontSize: 13 }}>
                    <span>
                      {lang === 'vi' ? 'Số tín chỉ mục tiêu (T):' : 'Target credits (T):'}
                    </span>
                    <strong className="badge badge-primary">{credits} TC</strong>
                  </div>
                  <input
                    type="range"
                    aria-label={lang === 'vi' ? 'Số tín chỉ mục tiêu' : 'Target credits'}
                    min={CREDIT_LIMITS[workload].min}
                    max={CREDIT_LIMITS[workload].max}
                    value={credits}
                    onChange={(e) => {
                      setCredits(Number(e.target.value));
                      markStaleIfNeeded();
                    }}
                  />
                </div>
              </div>
            )}

            {/* Step 3: Deadline */}
            {currentStep === 'deadline' && (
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
                        setConfirmedDeadline(true);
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
                        setConfirmedDeadline(true);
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
                </div>
              </div>
            )}

            {/* Step 4: Graduation Path */}
            {currentStep === 'graduation' && (
              <div className="stack panel-enter">
                <div>
                  <h3 className="card-title" style={{ fontSize: 17 }}>
                    {lang === 'vi'
                      ? 'Bạn dự định hoàn thành tốt nghiệp theo hướng nào?'
                      : 'Which graduation track do you plan to take?'}
                  </h3>
                  <p className="card-subtitle">
                    {lang === 'vi'
                      ? 'Chọn một nhánh tốt nghiệp phù hợp để hoàn tất tiêu chí.'
                      : 'Choose a graduation path to complete your preferences.'}
                  </p>
                </div>

                <div className="rec-choice-grid">
                  {paths.map((p) => {
                    const thesis = isThesisPath(p);
                    const recForGpa =
                      gpa4 !== null &&
                      ((thesis && gpa4 >= thesisThreshold) || (!thesis && gpa4 < thesisThreshold));
                    const selected = selectedPathId === p.id;
                    return (
                      <button
                        key={p.id}
                        type="button"
                        aria-pressed={selected}
                        className={`rec-choice-card ${selected ? 'is-selected' : ''} ${recForGpa ? 'is-recommended' : ''}`}
                        onClick={() => {
                          onSelectPath(p.id);
                          markStaleIfNeeded();
                        }}
                      >
                        <div className="stack" style={{ gap: 4 }}>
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
                        {selected ? (
                          <Check size={15} color="var(--primary)" />
                        ) : (
                          <ArrowRight size={15} color="var(--text-muted)" />
                        )}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}

            {/* Compact Note + Advanced Options when ready (or on final step) */}
            {(readyToGenerate || isLastStep) && (
              <div
                className="stack"
                style={{ borderTop: '1px solid var(--border-subtle)', paddingTop: 14 }}
              >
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
                    {lang === 'vi'
                      ? 'Tùy chọn nâng cao & Kế hoạch đang học'
                      : 'Advanced options'}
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
                          {lang === 'vi'
                            ? 'Gợi ý thêm môn cải thiện (D/D+)'
                            : 'Include grade improvements'}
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
              </div>
            )}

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
          </div>

          {/* Unified Wizard Footer: Quay lại / Tiếp tục & Generate / Reopen */}
          <div className="rec-step-footer">
            <div>
              {clampedStepIndex > 0 && (
                <button
                  id="rec-step-back"
                  type="button"
                  className="btn"
                  onClick={handleStepBack}
                >
                  <ArrowLeft size={14} />
                  <span>{lang === 'vi' ? 'Quay lại' : 'Back'}</span>
                </button>
              )}
            </div>

            <div className="row" style={{ gap: 8, marginLeft: 'auto' }}>
              {hasModalResults && !resultsModalOpen && (
                <button
                  id="rec-reopen-results"
                  type="button"
                  className="btn rec-reopen-results"
                  onClick={() => openResultsModal('list')}
                >
                  <Layers size={14} />
                  <span>
                    {lang === 'vi'
                      ? 'Xem lại 3 phương án vừa tạo'
                      : 'Reopen generated options'}
                  </span>
                </button>
              )}

              {!isLastStep ? (
                <button
                  id="rec-step-next"
                  type="button"
                  className="btn btn-primary"
                  disabled={currentStep === 'direction' && directionNextDisabled}
                  onClick={handleStepNext}
                >
                  <span>{lang === 'vi' ? 'Tiếp tục' : 'Continue'}</span>
                  <ArrowRight size={14} />
                </button>
              ) : (
                <button
                  id="rec-generate"
                  type="button"
                  className="btn btn-primary"
                  disabled={busy || !readyToGenerate}
                  onClick={() => {
                    if (currentStep === 'deadline' && !confirmedDeadline) {
                      setConfirmedDeadline(true);
                    }
                    void runGenerate({ forceReady: readyToGenerate });
                  }}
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
              )}
            </div>
          </div>
        </section>

        {/* Right Interactive Study Path Roadmap Sidebar (.rec-roadmap) */}
        <aside id="rec-roadmap" className="card rec-roadmap stack">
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
              {clarification ? (
                <button
                  type="button"
                  className="rec-roadmap-empty-status is-action"
                  onClick={() => openResultsModal('list')}
                >
                  {lang === 'vi'
                    ? 'Cần xác nhận lại trong cửa sổ kết quả để hoàn tất lựa chọn.'
                    : 'Review the notice in the results window to complete your choices.'}
                </button>
              ) : (
                <>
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
                ~
                {estimateRemainingTerms(targetYear, targetSemester) ??
                  Math.max(1, Math.ceil(afterNextRemaining / Math.max(12, credits)))}{' '}
                {lang === 'vi' ? 'kỳ tới mục tiêu' : 'terms to goal'}
              </small>
            </div>
          </div>

          <p className="rec-roadmap-note muted">
            {lang === 'vi'
              ? 'Mốc tương lai chỉ mang tính tham khảo; đối chiếu lịch mở lớp với nhà trường.'
              : 'Future milestones are advisory; confirm course offerings with the university.'}
          </p>
        </aside>
      </div>

      {/* Wide Native <dialog id="rec-results-modal"> hosting #rec-results & in-modal sub-views */}
      <dialog
        ref={resultsDialogRef}
        id="rec-results-modal"
        className="rec-results-modal"
        aria-labelledby="rec-results-modal-title"
        onCancel={(e) => {
          e.preventDefault();
          if (savingPlan) return;
          if (subView !== 'list') {
            setSubView('list');
            return;
          }
          setResultsModalOpen(false);
        }}
        onClose={() => {
          setResultsModalOpen(false);
          setSubView('list');
        }}
        onKeyDown={(e) => {
          if (e.key !== 'Escape') return;
          e.preventDefault();
          e.stopPropagation();
          if (savingPlan) return;
          if (subView !== 'list') {
            setSubView('list');
            return;
          }
          setResultsModalOpen(false);
        }}
        onClick={(e) => {
          if (e.target === resultsDialogRef.current && !savingPlan) {
            setResultsModalOpen(false);
          }
        }}
      >
        <section id="rec-results" className="rec-results">
          {/* Sticky Modal Header */}
          <header className="rec-results-modal-header">
            {subView !== 'list' ? (
              <div className="row" style={{ gap: 12, minWidth: 0, flex: 1 }}>
                <button
                  id="rec-subview-back"
                  type="button"
                  className="btn btn-sm"
                  disabled={savingPlan}
                  onClick={() => setSubView('list')}
                >
                  {lang === 'vi' ? '← Quay lại 3 phương án' : '← Back to 3 options'}
                </button>
                <h2 id="rec-results-modal-title" className="card-title" style={{ fontSize: 18 }}>
                  {modalTitle}
                </h2>
              </div>
            ) : (
              <div style={{ minWidth: 0, flex: 1 }}>
                <h2 id="rec-results-modal-title" className="card-title" style={{ fontSize: 18 }}>
                  {modalTitle}
                </h2>
                {!clarification && (
                  <p className="card-subtitle">
                    {lang === 'vi'
                      ? 'Cùng lọc từ các môn bạn đủ điều kiện học, khác nhau ở mức ưu tiên giữa định hướng cá nhân và tiến độ tốt nghiệp.'
                      : 'All filtered by prerequisite eligibility, differing in balance between interest and graduation pace.'}
                  </p>
                )}
              </div>
            )}

            <div className="rec-results-modal-actions">
              {subView === 'list' && !clarification && availableVariants.length > 0 && (
                <>
                  <button
                    id="rec-compare"
                    type="button"
                    className="btn btn-sm"
                    disabled={availableVariants.length < 2}
                    onClick={openCompareSubView}
                  >
                    <Columns2 size={14} />
                    <span>{lang === 'vi' ? 'So sánh phương án' : 'Compare alternatives'}</span>
                  </button>
                  <button
                    id="rec-save"
                    type="button"
                    className="btn btn-primary btn-sm"
                    disabled={!currentPlan || currentPlan.recommendations.length === 0 || savingPlan}
                    onClick={openSaveSubView}
                  >
                    <BookmarkPlus size={14} />
                    <span>{lang === 'vi' ? 'Lưu phương án này' : 'Save this plan'}</span>
                  </button>
                </>
              )}
              <button
                id="rec-results-close"
                type="button"
                className="btn btn-sm"
                aria-label={lang === 'vi' ? 'Đóng' : 'Close'}
                disabled={savingPlan}
                onClick={closeResultsModal}
              >
                <X size={16} />
              </button>
            </div>
          </header>

          {/* Scrollable Modal Body */}
          <div className="rec-results-modal-body stack">
            {/* In-modal Sub-view: Course Detail */}
            {subView === 'course' && selectedCourse && (
              <div className="rec-subview stack" data-rec-subview="course">
                <div className="row">
                  <StatusBadge tone="primary">{selectedCourse.credits} TC</StatusBadge>
                  <StatusBadge tone="neutral">{selectedCourse.source_status}</StatusBadge>
                  {selectedCourse.is_retake && (
                    <StatusBadge tone="danger">
                      {lang === 'vi' ? 'Học lại (F)' : 'Retake (F)'}
                    </StatusBadge>
                  )}
                  {selectedCourse.is_improvement && (
                    <StatusBadge tone="warning">
                      {lang === 'vi' ? 'Cải thiện' : 'Improve'}
                    </StatusBadge>
                  )}
                </div>
                <div>
                  <strong>{lang === 'vi' ? 'Lý do phù hợp' : 'Fit Rationale'}:</strong>
                  <p style={{ margin: '4px 0 0', fontSize: 13 }}>
                    {selectedCourse.fit_reason || selectedCourse.reason}
                  </p>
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
                    <strong>
                      {lang === 'vi' ? 'Tín hiệu từ bảng điểm' : 'Transcript Signals'}:
                    </strong>
                    <ul style={{ margin: '4px 0 0', paddingLeft: 18, fontSize: 13 }}>
                      {selectedCourse.transcript_signals.map((s, i) => (
                        <li key={i}>{s}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            )}

            {/* In-modal Sub-view: Compare Two Variants */}
            {subView === 'compare' && comparison && (
              <div className="rec-subview stack" data-rec-subview="compare">
                <div className="grid grid-2">
                  <div className="field">
                    <label htmlFor="rec-compare-left">
                      {lang === 'vi' ? 'Phương án bên trái' : 'Left alternative'}
                    </label>
                    <select
                      id="rec-compare-left"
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
                    <label htmlFor="rec-compare-right">
                      {lang === 'vi' ? 'Phương án bên phải' : 'Right alternative'}
                    </label>
                    <select
                      id="rec-compare-right"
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
                        <th>
                          {lang === 'vi'
                            ? VARIANT_META[compareLeft].viTitle
                            : VARIANT_META[compareLeft].enTitle}
                        </th>
                        <th>
                          {lang === 'vi'
                            ? VARIANT_META[compareRight].viTitle
                            : VARIANT_META[compareRight].enTitle}
                        </th>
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
                        const inLeft = variants[compareLeft].recommendations.some(
                          (x) => x.code === c.code,
                        );
                        const inRight = variants[compareRight].recommendations.some(
                          (x) => x.code === c.code,
                        );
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

            {/* In-modal Sub-view: Save Plan */}
            {subView === 'save' && (
              <div className="rec-subview stack" data-rec-subview="save">
                <form className="stack" style={{ maxWidth: 560 }} onSubmit={handleConfirmSavePlan}>
                  <div className="field">
                    <label htmlFor="save-plan-title">
                      {lang === 'vi' ? 'Tên kế hoạch' : 'Plan title'}
                    </label>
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
                      <label htmlFor="save-plan-year">
                        {lang === 'vi' ? 'Năm học' : 'Academic year'}
                      </label>
                      <input
                        id="save-plan-year"
                        type="number"
                        className="input"
                        value={saveYear}
                        onChange={(e) => setSaveYear(Number(e.target.value) || 2026)}
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="save-plan-sem">
                        {lang === 'vi' ? 'Học kỳ' : 'Semester'}
                      </label>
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
                      <span>
                        {savingPlan ? '…' : lang === 'vi' ? 'Lưu kế hoạch' : 'Save Plan'}
                      </span>
                    </button>
                  </div>
                </form>
              </div>
            )}

            {/* Main List View: Plan A Clarification Panel OR 3 Variants */}
            {subView === 'list' && clarification && (
              <div className="rec-clarification-panel stack" role="alert">
                <div className="stack" style={{ gap: 6 }}>
                  {clarification.formatted.map((line, i) => (
                    <p key={i} style={{ margin: 0, fontSize: 13.5 }}>
                      {line}
                    </p>
                  ))}
                  {clarification.isConflict && (
                    <p className="muted" style={{ margin: 0, fontSize: 12.5 }}>
                      {lang === 'vi'
                        ? 'Gợi ý: Chọn một trong hai cách xử lý nhanh bên dưới để hệ thống tạo lại 3 phương án ngay.'
                        : 'Tip: Pick one of the quick options below to regenerate your 3 study plans immediately.'}
                    </p>
                  )}
                </div>
                {clarification.isConflict && (
                  <div className="rec-error-actions">
                    <button
                      id="rec-resolve-combine"
                      type="button"
                      className="btn btn-primary"
                      disabled={busy}
                      onClick={resolveConflictKeepBoth}
                    >
                      {lang === 'vi'
                        ? 'Giữ cả 2 định hướng & tạo lại'
                        : 'Keep both directions & regenerate'}
                    </button>
                    <button
                      id="rec-resolve-note"
                      type="button"
                      className="btn"
                      disabled={busy}
                      onClick={resolveConflictUseNote}
                    >
                      {lang === 'vi'
                        ? 'Ưu tiên theo câu ghi chú mới'
                        : 'Prioritize note & regenerate'}
                    </button>
                  </div>
                )}
              </div>
            )}

            {subView === 'list' && !clarification && availableVariants.length > 0 && currentPlan && (
              <>
                {stale && (
                  <div className="alert alert-warning">
                    <span>
                      {lang === 'vi'
                        ? 'Tùy chọn vừa thay đổi — bấm cập nhật để đồng bộ lại 3 phương án.'
                        : 'Preferences changed — refresh to update the 3 options.'}
                    </span>
                    <button
                      type="button"
                      className="btn btn-sm btn-primary"
                      disabled={busy || !readyToGenerate}
                      onClick={() => void runGenerate()}
                    >
                      {lang === 'vi' ? 'Cập nhật gợi ý' : 'Refresh options'}
                    </button>
                  </div>
                )}

                {/* 3 Variant Tabs */}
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
                        onClick={() =>
                          void runGenerate({
                            overridePins: pinnedCodes,
                            overrideExcludes: excludedCodes,
                          })
                        }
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
                          void runGenerate({ overridePins: [], overrideExcludes: [] });
                        }}
                      >
                        <RotateCcw size={12} />
                        <span>{lang === 'vi' ? 'Xóa ràng buộc' : 'Clear'}</span>
                      </button>
                    </div>
                  </div>
                )}

                {/* Summary + Enhance Action */}
                <div className="row-between">
                  <StatusBadge tone="neutral">
                    {currentPlan.recommendations.length} {lang === 'vi' ? 'môn' : 'courses'} ·{' '}
                    {currentPlan.selected_credits} TC
                  </StatusBadge>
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
                      <div
                        className="alert alert-warning"
                        style={{ padding: '8px 12px', fontSize: 12 }}
                      >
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

                {/* Course Cards */}
                <div className="stack">
                  {currentPlan.recommendations.map((item, idx) => {
                    const isPinned = Boolean(item.is_pinned) || pinnedCodes.includes(item.code);
                    return (
                      <article
                        key={item.code}
                        className="rec-course-card card-lift"
                        style={{ animationDelay: `${Math.min(idx * 55, 240)}ms` }}
                      >
                        <div className="row-between">
                          <div className="row" style={{ gap: 10 }}>
                            <span className="rec-rank-badge">{idx + 1}</span>
                            <div>
                              <div className="row" style={{ gap: 8 }}>
                                <span className="mono" style={{ fontWeight: 700, fontSize: 13 }}>
                                  {item.code}
                                </span>
                                <strong>{item.name}</strong>
                              </div>
                            </div>
                          </div>
                          <div className="row" style={{ gap: 6 }}>
                            <StatusBadge tone="neutral">{item.credits} TC</StatusBadge>
                            <StatusBadge tone="primary">
                              {item.match_score_pct !== null && item.match_score_pct !== undefined
                                ? `${item.match_score_pct}%`
                                : item.fit_probability !== null &&
                                    item.fit_probability !== undefined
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
                        <div className="row" style={{ gap: 6 }}>
                          <button
                            type="button"
                            className={`btn btn-sm ${isPinned ? 'btn-primary' : ''}`}
                            onClick={() => togglePin(item.code)}
                          >
                            <Pin size={12} />
                            <span>
                              {isPinned
                                ? lang === 'vi'
                                  ? 'Đã ghim'
                                  : 'Pinned'
                                : lang === 'vi'
                                  ? 'Ghim'
                                  : 'Pin'}
                            </span>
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
                            onClick={() => openCourseSubView(item)}
                          >
                            <Info size={12} />
                            <span>{lang === 'vi' ? 'Chi tiết' : 'Details'}</span>
                          </button>
                        </div>
                      </article>
                    );
                  })}
                </div>
              </>
            )}
          </div>
        </section>
      </dialog>
    </div>
  );
}
