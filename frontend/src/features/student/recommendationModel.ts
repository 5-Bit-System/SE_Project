import type { RecommendationResponse, RecommendedCourse } from '../../api/types';

export const VARIANTS = ['balanced', 'graduation', 'direction'] as const;
export type VariantId = (typeof VARIANTS)[number];

export type WorkloadKind = 'light' | 'moderate' | 'heavy';

export const VARIANT_WEIGHTS: Record<
  VariantId,
  {
    topic: number;
    keyword: number;
    course_type: number;
    workload: number;
    orientation: number;
    difficulty: number;
    career: number;
  }
> = {
  balanced: {
    topic: 0.245,
    keyword: 0.14,
    course_type: 0.245,
    workload: 0.07,
    orientation: 0.1,
    difficulty: 0.1,
    career: 0.1,
  },
  graduation: {
    topic: 0.05,
    keyword: 0.05,
    course_type: 0.78,
    workload: 0.03,
    orientation: 0.03,
    difficulty: 0.03,
    career: 0.03,
  },
  direction: {
    topic: 0.455,
    keyword: 0.175,
    course_type: 0.035,
    workload: 0.035,
    orientation: 0.1,
    difficulty: 0.1,
    career: 0.1,
  },
};

export const CREDIT_LIMITS: Record<WorkloadKind, { min: number; max: number }> = {
  light: { min: 14, max: 17 },
  moderate: { min: 18, max: 20 },
  heavy: { min: 21, max: 30 },
};

export function creditsForWorkload(workload: WorkloadKind, credits = 20): number {
  const { min, max } = CREDIT_LIMITS[workload];
  const n = Number(credits);
  return Math.min(max, Math.max(min, Number.isInteger(n) ? n : min));
}

export function graduationWindow(cohort: string | number | null | undefined, date = new Date()) {
  const source = String(cohort ?? '').trim();
  const numbered = source.match(/^[Kk]?\s*(\d{2})$/);
  const admissionYear = numbered
    ? 2022 + Number(numbered[1]) - 67
    : /^20\d{2}$/.test(source)
      ? Number(source)
      : null;

  if (!admissionYear || admissionYear < 2022 || admissionYear > date.getFullYear()) {
    const fallbackStart = date.getFullYear();
    return {
      admissionYear: null,
      cohort: null,
      lastYear: fallbackStart + 4,
      years: [fallbackStart, fallbackStart + 1, fallbackStart + 2, fallbackStart + 3],
    };
  }

  const currentYear = date.getFullYear() - (date.getMonth() < 7 ? 1 : 0);
  const firstYear = Math.max(admissionYear, currentYear);
  const lastYear = admissionYear + 5;
  return {
    admissionYear,
    cohort: admissionYear - 2022 + 67,
    lastYear,
    years: Array.from(
      { length: Math.max(1, lastYear - firstYear + 1) },
      (_, index) => firstYear + index,
    ),
  };
}

export function defaultTerm(date = new Date()): { year: number; semester: 1 | 2 } {
  const month = date.getMonth();
  const year = date.getFullYear();
  if (month === 0) return { year: year - 1, semester: 2 };
  if (month >= 8) return { year, semester: 2 };
  return { year, semester: 1 };
}

export function estimateRemainingTerms(
  targetYear: number | null | undefined,
  targetSemester: number | null | undefined,
  date = new Date(),
): number | null {
  if (!targetYear || !targetSemester) return null;
  const nowTerm = defaultTerm(date);
  const diff = (targetYear - nowTerm.year) * 2 + (targetSemester - nowTerm.semester) + 1;
  if (diff < 0 || diff > 20) return null;
  return Math.max(1, diff);
}

export function defaultGraduationGoal(
  cohort: string | number | null | undefined,
  remainingCredits: number | null = null,
  budget = 20,
  date = new Date(),
): { targetYear: number; targetSemester: 1 | 2 } {
  const win = graduationWindow(cohort, date);
  const nominalYear =
    win.admissionYear && win.years.includes(win.admissionYear + 3)
      ? win.admissionYear + 3
      : win.years[0];
  let targetYear = nominalYear;
  let targetSemester: 1 | 2 = 2;
  const remaining = Number(remainingCredits);
  const perTerm = Math.max(1, Number(budget) || 20);

  if (Number.isFinite(remaining) && remaining > 0) {
    const nowTerm = defaultTerm(date);
    const nominalTerms = (nominalYear - nowTerm.year) * 2 + (2 - nowTerm.semester) + 1;
    const neededTerms = Math.max(1, Math.ceil(remaining / perTerm));
    const goalTerms = Math.max(nominalTerms, neededTerms);
    if (goalTerms > nominalTerms) {
      const zeroBased = nowTerm.year * 2 + (nowTerm.semester - 1) + (goalTerms - 1);
      const computedYear = Math.floor(zeroBased / 2);
      const computedSemester = ((zeroBased % 2) + 1) as 1 | 2;
      if (win.lastYear && computedYear > win.lastYear) {
        targetYear = win.lastYear;
        targetSemester = 2;
      } else if (win.years.includes(computedYear)) {
        targetYear = computedYear;
        targetSemester = computedSemester;
      }
    }
  }
  return { targetYear, targetSemester };
}

export function isThesisPath(path: { id?: string; name?: string } | null | undefined): boolean {
  const text = `${path?.id ?? ''} ${path?.name ?? ''}`.toLowerCase();
  return text.includes('khóa luận') || text.includes('khoa luan') || text.includes('thesis') || text.includes('kltn');
}

export function comparePlans(
  left: RecommendationResponse,
  right: RecommendationResponse,
): {
  shared: RecommendedCourse[];
  leftOnly: RecommendedCourse[];
  rightOnly: RecommendedCourse[];
} {
  const rightCodes = new Set(right.recommendations.map((c) => c.code));
  const leftCodes = new Set(left.recommendations.map((c) => c.code));
  const shared = left.recommendations.filter((c) => rightCodes.has(c.code));
  const leftOnly = left.recommendations.filter((c) => !rightCodes.has(c.code));
  const rightOnly = right.recommendations.filter((c) => !leftCodes.has(c.code));
  return { shared, leftOnly, rightOnly };
}
