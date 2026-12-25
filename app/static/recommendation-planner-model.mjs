/* Next-term course rules shared by the suggestion chat. The server picks courses; nothing here ranks them. */
import {recommendationPayload, variantsPayload} from './recommendation-model.mjs';

export const PRIORITIES = ['balanced', 'graduation', 'direction'];
// What the student may choose. The usual frame of a main term is narrower and is only a reminder.
const MIN_CREDITS = 10, MAX_CREDITS = 30;
const SELECTION_BLOCKERS = new Set(['track_selection_required', 'graduation_selection_required']);

// The term being studied now is the one just before the term being planned.
export function previousTerm({year, semester}) {
  return Number(semester) === 1 ? {year: year - 1, semester: 2} : {year, semester: 1};
}

export function creditRange(requiredCredits) {
  const total = Number(requiredCredits);
  const known = Number.isFinite(total) && total > 0;
  return {min: MIN_CREDITS, max: MAX_CREDITS,
    usualMin: known ? Math.ceil(total / 12) : null, usualMax: known ? Math.floor(3 * total / 16) : null};
}
export const workloadFor = credits => credits <= 17 ? 'light' : credits <= 20 ? 'moderate' : 'heavy';

export function pathsFor(board, track) {
  return (board?.selections?.paths || [])
    .filter(path => !track || !path.allowed_track_ids?.length || path.allowed_track_ids.includes(track));
}
// Courses that replace the thesis ("thay thế khóa luận") are not the thesis.
export const isThesisPath = path => {
  const words = `${path?.id || ''} ${path?.name || ''}`;
  return /thesis|kltn|kh(óa|oá) luận/i.test(words) && !/thay thế|replacement|alternative/i.test(words);
};
// Same recommendation the previous page badges; without a GPA the first listed path is used.
export function recommendedPath(paths, gpa4, threshold = 2.7) {
  if (!paths?.length) return '';
  if (Number.isFinite(gpa4)) {
    const wanted = paths.find(path => isThesisPath(path) === (gpa4 >= threshold));
    if (wanted) return wanted.id;
  }
  return paths[0].id;
}

export function boardRows(board) {
  const rows = new Map();
  for (const course of [...(board?.courses?.eligible || []), ...(board?.courses?.blocked || [])]) rows.set(course.code, course);
  return rows;
}

export function missingClauses(course) {
  if (course?.eligibility_basis === 'study_ahead') return course.prerequisite_clauses || [];
  return (course?.reasons || []).filter(reason => reason.kind === 'missing_prerequisites')
    .flatMap(reason => reason.missing_prerequisites || []);
}

export function planningBlocked(board) {
  if (!board) return false;
  if (board.preview_only) return true;
  return board.can_plan === false
    && (board.blocking_reasons || []).some(reason => !SELECTION_BLOCKERS.has(reason));
}

// Courses the student could be attending now. The school lets students study ahead, so an unmet
// prerequisite never hides one; it only comes after the courses that have nothing left to finish.
export function studyingCandidates(board) {
  const ahead = course => Number(missingClauses(course).length > 0);
  return [...boardRows(board).values()].filter(course => course.counted_in_total !== false
    && (course.reasons || []).every(reason => reason.kind === 'academic_review_required'
      || reason.kind === 'missing_prerequisites'))
    .sort((a, b) => ahead(a) - ahead(b));
}
// Prerequisites of `code` neither passed nor being studied; only a reminder unless the course is strict.
export function unmetClauses(board, code, studying = []) {
  return missingClauses(boardRows(board).get(code)).filter(clause => !clause.some(item => studying.includes(item)));
}

export function plannedStudying(savedPlans, term) {
  const current = previousTerm(term);
  const codes = (savedPlans || [])
    .filter(plan => plan.academic_year_start === current.year && plan.semester === current.semester)
    .flatMap(plan => plan.course_codes || []);
  return [...new Set(codes)];
}

function groupsOf(course) {
  return (course?.groups || []).filter(group => Number.isFinite(group.required_credits));
}
// Credits an elective group still lacks once the courses taken now are passed; null when unknown.
export function groupNeed(board, course, studying = []) {
  const rows = boardRows(board), groups = groupsOf(rows.get(course.code));
  const group = groups.find(item => item.name === course.group_name) || groups[0];
  if (!group) return null;
  const taking = studying.filter(code => groupsOf(rows.get(code)).some(item => item.id === group.id))
    .reduce((sum, code) => sum + rows.get(code).credits, 0);
  const credits = group.required_credits - group.earned_credits - taking;
  return credits > 0 ? {id: group.id, name: group.name, name_en: group.name_en || null, credits, taking} : null;
}
// Credits the listed courses put into an elective group.
export function listedInGroup(board, groupId, list) {
  const rows = boardRows(board);
  return list.filter(course => groupsOf(rows.get(course.code)).some(group => group.id === groupId))
    .reduce((sum, course) => sum + rows.get(course.code).credits, 0);
}
// What the elective group of `course` would still lack if `next`, from outside it, took its place.
export function shortAfterSwap(board, course, next, {studying = [], list = []} = {}) {
  const need = course.requirement_type === 'elective' ? groupNeed(board, course, studying) : null;
  if (!need) return null;
  const rows = boardRows(board);
  const inGroup = code => groupsOf(rows.get(code)).some(group => group.id === need.id);
  if (inGroup(next.code)) return null;
  const credits = need.credits - listedInGroup(board, need.id, list.filter(item => item.code !== course.code));
  return credits > 0 ? {name: need.name, name_en: need.name_en, credits} : null;
}
// Same order-dependent quota rule the server applies when a plan is saved.
export function fullGroupCode(board, codes) {
  const rows = boardRows(board), used = new Map();
  for (const code of codes) {
    const course = rows.get(code);
    if (!course) continue;
    const groups = groupsOf(course);
    if (groups.length && groups.every(group => group.earned_credits + (used.get(group.id) || 0) >= group.required_credits)) return code;
    for (const group of groups) used.set(group.id, (used.get(group.id) || 0) + course.credits);
  }
  return null;
}

// Why the server would reject `code` in a plan next to `others`; null when it would accept it.
export function addBlocker(board, code, {studying = [], others = []} = {}) {
  const course = boardRows(board).get(code);
  if (!course) return (board?.courses?.completed || []).some(item => item.code === code) ? 'done' : 'unavailable';
  if (studying.includes(code)) return 'studying';
  if (others.includes(code)) return 'listed';
  if (board.can_plan === false || course.counted_in_total === false) return 'unavailable';
  const clauses = missingClauses(course);
  if (clauses.length) {
    // Only an internship insists on its prerequisites, and only courses being studied now can stand in.
    if (course.strict_prerequisites && unmetClauses(board, code, studying).length) return 'prerequisite';
    const pending = (board.review_items || []).some(item => item.code === code && item.state === 'unresolved');
    if (course.result_pending || pending
        || (course.reasons || []).some(reason => reason.kind !== 'missing_prerequisites')) return 'unavailable';
  } else if (course.planning_eligible === false || course.reasons?.length) {
    return 'unavailable';
  }
  return fullGroupCode(board, [...others, code]) === code ? 'group_full' : null;
}

// In-progress courses a course rests on.
export function neededInProgress(board, code, studying) {
  return [...new Set(missingClauses(boardRows(board).get(code)).flat().filter(item => studying.includes(item)))];
}
export function assumedInProgress(board, codes, studying) {
  const rows = boardRows(board), assumed = new Set(), queue = [...codes];
  while (queue.length) {
    for (const code of missingClauses(rows.get(queue.pop())).flat()) {
      if (studying.includes(code) && !assumed.has(code)) { assumed.add(code); queue.push(code); }
    }
  }
  return [...assumed];
}
// Courses waiting for `later`'s prerequisite `code`, required ones first. `only` means nothing else can stand in for it.
export function waitingFor(board, code, later) {
  const rows = boardRows(board);
  const waiting = later.map(course => {
    const row = rows.get(course.code);
    const clauses = missingClauses(row).filter(clause => clause.includes(code));
    return {...course, required: Boolean(row) && row.requirement_type !== 'elective',
      only: clauses.some(clause => clause.length === 1)};
  });
  return waiting.sort((a, b) => Number(b.only) - Number(a.only) || Number(b.required) - Number(a.required));
}
// Other courses of the same elective group that could be taken next term instead.
export function groupPeers(board, code, groupId, {studying = [], list = []} = {}) {
  const listed = new Set(list.map(course => course.code));
  return [...boardRows(board).values()].filter(course => course.code !== code && !listed.has(course.code)
    && groupsOf(course).some(group => group.id === groupId) && !addBlocker(board, course.code, {studying}));
}
export function unlockedBy(board, code) {
  return [...boardRows(board).values()].filter(course => course.code !== code
    && missingClauses(course).some(clause => clause.includes(code)));
}

const text = (value, limit = 300) => typeof value === 'string' ? value.slice(0, limit) : '';
const reference = value => value && typeof value.code === 'string'
  ? {code: text(value.code, 40), name: text(value.name) || text(value.code, 40), name_en: text(value.name_en) || null} : null;
const references = value => Array.isArray(value) ? value.map(reference).filter(Boolean).slice(0, 100) : null;

// The structured fields this page shows; long server prose is deliberately dropped.
export function toCourse(raw, board) {
  if (!raw || typeof raw.code !== 'string' || !raw.code) return null;
  const known = boardRows(board).get(raw.code) || {};
  const credits = Number(known.credits ?? raw.credits);
  if (!Number.isInteger(credits) || credits < 0 || credits > 30) return null;
  const together = (Array.isArray(raw.studied_with) ? raw.studied_with : [])
    .filter(code => typeof code === 'string' && code).map(code => text(code, 40)).slice(0, 5);
  return {
    code: text(raw.code, 40), credits,
    name: text(known.name || raw.name) || text(raw.code, 40),
    name_en: text(known.name_en || raw.name_en) || null,
    requirement_type: text(raw.requirement_type || known.requirement_type, 40),
    group_name: text(raw.group_name || known.groups?.[0]?.name) || null,
    needs_in_progress: references(raw.needs_in_progress),
    unlocks: references(raw.unlocks),
    is_retake: Boolean(raw.is_retake || known.is_retake),
    is_improvement: Boolean(raw.is_improvement),
    fits_direction: typeof raw.fits_direction === 'boolean' ? raw.fits_direction : null,
    ...(together.length ? {studied_with: together} : {}),
  };
}

export const totalCredits = list => list.reduce((sum, course) => sum + course.credits, 0);

export function listDiff(before, after) {
  const old = new Set(before.map(course => course.code)), next = new Set(after.map(course => course.code));
  return {added: after.filter(course => !old.has(course.code)), removed: before.filter(course => !next.has(course.code))};
}

// Each edit returns a new {list, own, removed}; callers keep the old value for undo.
export function swapCourse({list, own, removed}, code, course) {
  return {list: list.map(item => item.code === code ? course : item),
    own: [...own.filter(item => item !== code && item !== course.code), course.code].slice(-20),
    removed: [...removed.filter(item => item !== code && item !== course.code), code].slice(-50)};
}
export function dropCourse({list, own, removed}, code) {
  return {list: list.filter(item => item.code !== code), own: own.filter(item => item !== code),
    removed: [...removed.filter(item => item !== code), code].slice(-50)};
}
export function addCourse({list, own, removed}, course) {
  return {list: [...list, course],
    own: [...own.filter(item => item !== course.code), course.code].slice(-20),
    removed: removed.filter(item => item !== course.code)};
}

export function plannerAnswers(settings, cohort) {
  return {direction: settings.direction, workload: workloadFor(settings.credits), credits: settings.credits,
    track: settings.track, path: settings.path, goal: '', cohort: cohort || '',
    confirmedWorkload: false, creditsExplicit: Boolean(settings.creditsTouched), confirmedDeadline: false};
}

function requestOptions({studying, own, removed, thesisMinGpa4, language}) {
  return {language, thesisMinGpa4, inProgressCourseCodes: studying,
    pinnedCourseCodes: own, excludedCourseCodes: removed};
}

// The old wizard's builder needs a workload band to check the credit limits. The student never
// picks one here, so it is not sent: crossing a band would otherwise rescore the courses.
function withoutWorkload(payload) {
  const {values} = payload.form_input;
  return {...payload, form_input: {...payload.form_input, values: {...values, workload: null}}};
}

// Only the chosen priority is computed.
export function generatePayload(board, {settings, cohort, ...context}) {
  const variant = settings.priority;
  const payload = variantsPayload(board, plannerAnswers(settings, cohort), board.context_revision,
    {...requestOptions(context), primaryVariant: variant});
  return withoutWorkload({...payload, variants: {[variant]: payload.variants[variant]}});
}

export function alternativesPayload(board, {settings, cohort, list, ...context}, {replace, fill}) {
  const codes = list.map(course => course.code);
  return {
    ...withoutWorkload(recommendationPayload(board, plannerAnswers(settings, cohort), settings.priority,
      board.context_revision,
      requestOptions({...context, own: context.own.filter(code => code !== replace && codes.includes(code))}))),
    course_codes: codes,
    ...(replace ? {replace_code: replace, count: 3} : {fill_credits: fill, count: 2}),
  };
}

export const planTitle = (term, language = 'vi') =>
  `${language === 'en' ? 'Plan Sem ' : 'Kế hoạch HK'}${term.semester} ${term.year}–${term.year + 1}`;

export function savePayload(board, {settings, list, studying, term, title}) {
  const codes = list.map(course => course.code);
  const assumed = assumedInProgress(board, codes, studying);
  return {title, academic_year_start: term.year, semester: term.semester,
    max_credits: Math.min(30, Math.max(settings.credits, totalCredits(list))),
    selected_track_id: settings.track || null, selected_graduation_path_id: settings.path || null,
    course_codes: codes, ...(assumed.length ? {in_progress_course_codes: assumed} : {}),
    expected_basis: board.plan_basis};
}
// What makes a saved plan differ from the one on screen.
export const planSignature = payload => JSON.stringify([payload.max_credits, payload.selected_track_id,
  payload.selected_graduation_path_id, [...payload.course_codes].sort(), [...(payload.in_progress_course_codes || [])].sort()]);
export const samePlan = (plan, payload) => plan.title === payload.title && plan.semester === payload.semester
  && plan.academic_year_start === payload.academic_year_start
  && [...(plan.course_codes || [])].sort().join() === [...payload.course_codes].sort().join();
