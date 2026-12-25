/* Pure presentation/request helpers. Academic decisions remain server-owned. */
export const VARIANTS = ['balanced', 'graduation', 'direction'];
const WEIGHTS = {
  balanced: {topic: .245, keyword: .14, course_type: .245, workload: .07, orientation: .1, difficulty: .1, career: .1},
  graduation: {topic: .05, keyword: .05, course_type: .78, workload: .03, orientation: .03, difficulty: .03, career: .03},
  direction: {topic: .455, keyword: .175, course_type: .035, workload: .035, orientation: .1, difficulty: .1, career: .1},
};
const CREDIT_LIMITS = {
  light: {min: 14, max: 17},
  moderate: {min: 18, max: 20},
  heavy: {min: 21, max: 30},
};

export function creditLimits(workload, totalCredits = null) {
  const limits = Object.hasOwn(CREDIT_LIMITS, workload) ? CREDIT_LIMITS[workload] : null;
  if (!limits) throw new Error('invalid_workload');
  // Display cap only: floor(3/2 * total / 8), provisional like the server, which stays the authority.
  const total = Number(totalCredits);
  const ceiling = Number.isInteger(total) && total > 0 ? Math.floor(3 * total / 16) : limits.max;
  return {min: limits.min, max: Math.max(limits.min, Math.min(limits.max, ceiling))};
}

export function creditsForWorkload(workload, credits = 20, totalCredits = null) {
  const {min, max} = creditLimits(workload, totalCredits);
  return Math.min(max, Math.max(min, Number.isInteger(Number(credits)) ? Number(credits) : min));
}

export function graduationWindow(cohort, date = new Date()) {
  const source = String(cohort ?? '').trim();
  const numbered = source.match(/^[Kk]?\s*(\d{2})$/);
  const admissionYear = numbered ? 2022 + Number(numbered[1]) - 67
    : /^20\d{2}$/.test(source) ? Number(source) : null;
  if (!admissionYear || admissionYear < 2022 || admissionYear > date.getFullYear()) {
    return {admissionYear: null, cohort: null, years: [], lastYear: null};
  }
  // UI academic-year rollover in August; this is a goal selector, not an exact legal deadline.
  const currentYear = date.getFullYear() - (date.getMonth() < 7 ? 1 : 0);
  const firstYear = Math.max(admissionYear, currentYear), lastYear = admissionYear + 5;
  return {admissionYear, cohort: admissionYear - 2022 + 67, lastYear,
    years: Array.from({length: Math.max(0, lastYear - firstYear + 1)}, (_, index) => firstYear + index)};
}

export function validGraduationGoal(cohort, year, semester, date = new Date()) {
  return [1, 2].includes(Number(semester)) && graduationWindow(cohort, date).years.includes(Number(year));
}

export function defaultTerm(date = new Date()) {
  const month = date.getMonth();
  const year = date.getFullYear();
  if (month === 0) return {year: year - 1, semester: 2};
  if (month >= 8) return {year, semester: 2};
  return {year, semester: 1};
}

export function estimateRemainingTerms(targetYear, targetSemester, date = new Date()) {
  if (!Number.isInteger(Number(targetYear)) || !Number.isInteger(Number(targetSemester))) return null;
  const nowTerm = defaultTerm(date);
  const diff = (Number(targetYear) - nowTerm.year) * 2 + (Number(targetSemester) - nowTerm.semester) + 1;
  if (diff < 0 || diff > 20) return null;
  return Math.max(1, diff);
}

export function defaultGraduationGoal(cohort, remainingCredits = null, budget = 20, date = new Date()) {
  const window = graduationWindow(cohort, date);
  if (!window.years.length) return {targetYear: null, targetSemester: 2};
  const nominalYear = window.years.includes(window.admissionYear + 3) ? window.admissionYear + 3 : window.years[0];
  let targetYear = nominalYear;
  let targetSemester = 2;
  const remaining = Number(remainingCredits);
  const perTerm = Math.max(1, Number(budget) || 20);
  if (Number.isFinite(remaining) && remaining > 0) {
    const nowTerm = defaultTerm(date);
    const nominalTerms = (nominalYear - nowTerm.year) * 2 + (2 - nowTerm.semester) + 1;
    const neededTerms = Math.max(1, Math.ceil(remaining / perTerm));
    const goalTerms = Math.max(nominalTerms, neededTerms);
    if (goalTerms > nominalTerms) {
      const zeroBased = (nowTerm.year * 2 + (nowTerm.semester - 1)) + (goalTerms - 1);
      const computedYear = Math.floor(zeroBased / 2);
      const computedSemester = (zeroBased % 2) + 1;
      if (computedYear > window.lastYear) {
        targetYear = window.lastYear;
        targetSemester = 2;
      } else if (window.years.includes(computedYear)) {
        targetYear = computedYear;
        targetSemester = computedSemester;
      }
    }
  }
  return {targetYear, targetSemester};
}

function cleanStringList(value) {
  if (!Array.isArray(value)) return [];
  return [...new Set(value.map(item => (typeof item === 'string' ? item.trim() : '')).filter(Boolean))];
}

function optionalRecommendationFields(answers, options = {}) {
  const extra = {};
  for (const [snake, camel] of [
    ['in_progress_course_codes', 'inProgressCourseCodes'],
    ['improvement_course_codes', 'improvementCourseCodes'],
    ['pinned_course_codes', 'pinnedCourseCodes'],
    ['excluded_course_codes', 'excludedCourseCodes'],
    ['base_plan_ids', 'basePlanIds'],
  ]) {
    const list = cleanStringList(options?.[camel] ?? options?.[snake] ?? answers?.[camel] ?? answers?.[snake]);
    if (list.length) extra[snake] = list;
  }
  if (options?.includeImprovements ?? options?.include_improvements ?? answers?.includeImprovements ?? answers?.include_improvements) {
    extra.include_improvements = true;
  }
  if (options?.useSharedIntent ?? options?.use_shared_intent ?? answers?.useSharedIntent ?? answers?.use_shared_intent) {
    extra.use_shared_intent = true;
  }
  const rawThesis = options?.thesisMinGpa4 ?? options?.thesis_min_gpa4 ?? answers?.thesisMinGpa4 ?? answers?.thesis_min_gpa4;
  if (rawThesis !== null && rawThesis !== undefined && rawThesis !== '') {
    const thesisValue = Number(rawThesis);
    if (Number.isFinite(thesisValue) && thesisValue > 0 && thesisValue <= 4) {
      extra.thesis_min_gpa4 = thesisValue;
    }
  }
  const language = options?.language ?? answers?.language;
  if (typeof language === 'string' && language.trim()) {
    extra.language = language.trim();
  }
  return extra;
}

export function recommendationPayload(board, answers, variant, revision, options = {}) {
  const credits = Number(answers.credits);
  const limits = creditLimits(answers.workload);
  if (!board?.program_id || !revision || !Object.hasOwn(WEIGHTS, variant)
      || !Number.isInteger(credits) || credits < limits.min || credits > limits.max
      || (answers.confirmedDeadline && !validGraduationGoal(answers.cohort, answers.targetYear, answers.targetSemester))) {
    throw new Error('invalid_recommendation_preferences');
  }
  const remainingTerms = answers.confirmedDeadline
    ? estimateRemainingTerms(answers.targetYear, answers.targetSemester, options?.now)
    : null;
  // Translated labels and structured deadline milestones are presentation only; custom text remains free text.
  const goal = [answers.goal, answers.direction === 'custom' ? answers.customDirection : '']
    .map(item => (typeof item === 'string' ? item.trim() : ''))
    .filter(Boolean)
    .join('. ')
    .slice(0, 500);
  const topics = ({ai: ['artificial_intelligence'], software: ['software_engineering'],
    data: ['data_science'], applied: ['mathematics']})[answers.direction] || [];
  const explicit = [];
  if (answers.confirmedWorkload) explicit.push('workload');
  if (answers.creditsExplicit) explicit.push('target_credits');
  if (topics.length) explicit.push('interest_topics');
  const includeNarrative = Boolean(options?.includeNarrative ?? answers.includeNarrative);
  return {
    program_id: board.program_id, expected_revision: revision,
    selected_track_id: answers.track || null,
    selected_graduation_path_id: answers.path || null,
    max_credits: credits, credit_tolerance: 2, target_remaining_terms: remainingTerms, limit: 20, goal,
    include_narrative: includeNarrative,
    form_input: {values: {workload: answers.workload, target_credits: credits,
      interest_topics: topics, orientation: answers.direction === 'research' ? 'research' : null},
      explicit_fields: answers.direction === 'research' ? [...explicit, 'orientation'] : explicit},
    ranking_weights: {...WEIGHTS[variant]},
    ...optionalRecommendationFields(answers, options),
  };
}

export function variantsPayload(board, answers, revision, options = {}) {
  const primaryVariant = VARIANTS.includes(options?.primaryVariant) ? options.primaryVariant : 'balanced';
  const {ranking_weights: _ignored, ...baseWithoutRankingWeights} = recommendationPayload(
    board, answers, primaryVariant, revision, options,
  );
  const variants = Object.fromEntries(
    VARIANTS.map(id => [id, recommendationPayload(board, answers, id, revision, options).ranking_weights]),
  );
  return {
    ...baseWithoutRankingWeights,
    primary_variant: primaryVariant,
    variants,
  };
}

export function explainPayload(board, answers, variant, revision, courseCodes, options = {}) {
  const base = recommendationPayload(board, answers, variant, revision, {
    ...options,
    includeNarrative: options?.includeNarrative ?? true,
  });
  return {
    ...base,
    course_codes: cleanStringList(courseCodes),
  };
}

function normalizeStringList(items, limit = 5) {
  if (!Array.isArray(items)) return [];
  const result = [];
  for (const item of items) {
    if (typeof item !== 'string') continue;
    const text = item.trim();
    if (!text) continue;
    result.push(text);
    if (result.length >= limit) break;
  }
  return result;
}

function mentionsOmittedCode(text, omittedPatterns) {
  return omittedPatterns.some(pattern => pattern.test(text));
}

export function normalizePlanExplanation(raw, omittedCodes = []) {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
  const headline = typeof raw.headline === 'string' ? raw.headline.trim() : '';
  const bundleRationale = typeof raw.bundle_rationale === 'string' ? raw.bundle_rationale.trim() : '';
  if (!headline || !bundleRationale) return null;
  const omittedPatterns = [...new Set((omittedCodes || []).filter(code => typeof code === 'string' && code.trim()))]
    .map(code => new RegExp(`(?<![\\p{L}\\p{N}_])${code.trim().replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?![\\p{L}\\p{N}_])`, 'u'));
  if (omittedPatterns.length && (mentionsOmittedCode(headline, omittedPatterns) || mentionsOmittedCode(bundleRationale, omittedPatterns))) {
    return null;
  }
  const highlights = normalizeStringList(raw.highlights, 5)
    .filter(item => !omittedPatterns.length || !mentionsOmittedCode(item, omittedPatterns));
  const caveats = normalizeStringList(raw.caveats, 5);
  const explanationSource = raw.explanation_source === 'llm_grounded' ? 'llm_grounded' : 'deterministic_fallback';
  return {
    headline,
    bundle_rationale: bundleRationale,
    highlights,
    caveats,
    explanation_source: explanationSource,
  };
}

// Prerequisite clauses a board course still needs beyond completed courses.
function missingClauses(course) {
  if (course.eligibility_basis === 'study_ahead') return course.prerequisite_clauses || [];
  return (course.reasons || []).filter(reason => reason.kind === 'missing_prerequisites')
    .flatMap(reason => reason.missing_prerequisites || []);
}

export function constrainRecommendations(response, board, budget, inProgress = []) {
  const studying = new Set(inProgress);
  const available = new Map();
  // Courses only the student may put in a list: ahead of their prerequisites, never automatic.
  const ahead = new Set();
  const boardCourses = new Map();
  for (const course of [...(board?.courses?.eligible || []), ...(board?.courses?.blocked || [])]) {
    boardCourses.set(course.code, course);
    if (course.counted_in_total === false || studying.has(course.code)) continue;
    const clauses = missingClauses(course);
    if (clauses.length) {
      // An internship needs its prerequisites passed or in progress; other courses may be taken ahead.
      const follows = clauses.every(clause => clause.some(code => studying.has(code)));
      if (board.can_plan === false || course.result_pending === true
          || (!follows && course.strict_prerequisites)
          || (course.reasons || []).some(reason => reason.kind !== 'missing_prerequisites')) continue;
      if (!follows) ahead.add(course.code);
    } else if (course.planning_eligible === false || course.reasons?.length) continue;
    available.set(course.code, course);
  }
  const completed = new Map();
  for (const course of board?.courses?.completed || []) {
    if (course?.code && course.counted_in_total !== false) completed.set(course.code, course);
  }
  const tolerance = Number.isInteger(response?.credit_tolerance) ? response.credit_tolerance : 2;
  const maxBudget = Math.min(30, budget + tolerance);
  const recommendations = response?.recommendations || [];
  const seen = new Set(), used = new Map(), finalSelection = [];
  let finalCredits = 0;
  for (const recommendation of recommendations) {
    const isImprovement = recommendation?.is_improvement === true;
    const course = available.get(recommendation.code) || (isImprovement ? completed.get(recommendation.code) : undefined);
    if (!course || seen.has(course.code) || (ahead.has(course.code) && !recommendation.is_pinned)) continue;
    seen.add(course.code);
    const groups = isImprovement ? [] : (course.groups || []).filter(group => Number.isFinite(group.required_credits));
    if (finalCredits + course.credits > maxBudget || (groups.length && groups.every(group =>
      group.earned_credits + (used.get(group.id) || 0) >= group.required_credits))) {
      continue;
    }
    finalSelection.push({
      ...recommendation,
      name: course.name,
      name_en: course.name_en,
      credits: course.credits,
      requirement_type: course.requirement_type,
      ...(Object.hasOwn(recommendation, 'match_score_pct') ? {match_score_pct: recommendation.match_score_pct} : {}),
      ...(Object.hasOwn(recommendation, 'is_improvement') ? {is_improvement: Boolean(recommendation.is_improvement)} : {}),
      ...(Object.hasOwn(recommendation, 'is_pinned') ? {is_pinned: Boolean(recommendation.is_pinned)} : {}),
    });
    finalCredits += course.credits;
    groups.forEach(group => used.set(group.id, (used.get(group.id) || 0) + course.credits));
  }

  const keptByCode = new Map(finalSelection.map(row => [row.code, row]));
  const seenOutput = new Set();
  const rows = [];
  const omitted = [];
  for (const recommendation of recommendations) {
    const kept = keptByCode.get(recommendation.code);
    if (kept && !seenOutput.has(recommendation.code)) {
      seenOutput.add(recommendation.code);
      rows.push(kept);
    } else {
      omitted.push(recommendation.code);
    }
  }
  const rowCodes = new Set(rows.map(row => row.code));
  const droppedCodes = omitted.filter(code => !rowCodes.has(code));
  const planExplanation = rows.length === 0 && recommendations.length > 0
    ? null
    : normalizePlanExplanation(response?.plan_explanation, droppedCodes);
  // In-progress courses these rows rest on, including the chain behind them; saved with the plan.
  const assumed = new Set();
  const queue = rows.map(row => row.code);
  while (queue.length) {
    for (const code of missingClauses(boardCourses.get(queue.pop()) || {}).flat()) {
      if (studying.has(code) && !assumed.has(code)) { assumed.add(code); queue.push(code); }
    }
  }
  return {rows, credits: finalCredits, omitted, warnings: response?.warnings || [], planExplanation,
    studying: [...studying], assumedInProgress: [...assumed]};
}

// Said on every plan, so they stay in the collapsed list; anything else is about this request.
const STANDING_WARNINGS = [
  'Trạng thái mở lớp trong học kỳ chưa được xác minh', 'Catalog chưa được xác minh đầy đủ',
  'Course offering status', 'Catalog is not fully verified',
];
export function splitWarnings(warnings = []) {
  const standing = warnings.filter(text => STANDING_WARNINGS.some(start => text.startsWith(start)));
  return {standing, important: warnings.filter(text => !standing.includes(text))};
}

export function comparePlans(left, right) {
  const leftCodes = new Set((left?.rows || []).map(row => row.code));
  const rightCodes = new Set((right?.rows || []).map(row => row.code));
  return {shared: [...leftCodes].filter(code => rightCodes.has(code)),
    leftOnly: [...leftCodes].filter(code => !rightCodes.has(code)),
    rightOnly: [...rightCodes].filter(code => !leftCodes.has(code))};
}
