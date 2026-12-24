/* Pure logic of the one-page next-term planner. The server picks courses; nothing here ranks them. */
import {recommendationPayload, variantsPayload} from './recommendation-model.mjs';

export const PRIORITIES = ['balanced', 'graduation', 'direction'];
export const DEFAULT_CREDITS = 18;
const MIN_CREDITS = 14;
const SELECTION_BLOCKERS = new Set(['track_selection_required', 'graduation_selection_required']);

export function foldText(value) {
  return String(value ?? '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/gi, 'd').toLowerCase();
}
export const matches = (course, query) => {
  const needle = foldText(query).trim();
  return !needle || foldText(`${course.name} ${course.name_en || ''} ${course.code}`).includes(needle);
};

// The term being studied now is the one just before the term being planned.
export function previousTerm({year, semester}) {
  return Number(semester) === 1 ? {year: year - 1, semester: 2} : {year, semester: 1};
}

export function creditRange(requiredCredits) {
  const total = Number(requiredCredits);
  const max = Number.isFinite(total) && total > 0 ? Math.floor(3 * total / 16) : 22;
  return {min: MIN_CREDITS, max: Math.max(MIN_CREDITS, Math.min(30, max))};
}
export const workloadFor = credits => credits <= 17 ? 'light' : credits <= 20 ? 'moderate' : 'heavy';
export const directionIds = programId => String(programId || '').startsWith('toan_hoc')
  ? ['applied', 'research', 'data'] : ['ai', 'software', 'data'];

export function pathsFor(board, track) {
  return (board?.selections?.paths || [])
    .filter(path => !track || !path.allowed_track_ids?.length || path.allowed_track_ids.includes(track));
}
export const isThesisPath = path => /thesis|kltn|khóa luận/i.test(`${path?.id || ''} ${path?.name || ''}`);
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
  if (course?.eligibility_basis === 'available_prerequisites') return course.prerequisite_clauses || [];
  return (course?.reasons || []).filter(reason => reason.kind === 'missing_prerequisites')
    .flatMap(reason => reason.missing_prerequisites || []);
}

export function planningBlocked(board) {
  if (!board) return false;
  if (board.preview_only) return true;
  return board.can_plan === false
    && (board.blocking_reasons || []).some(reason => !SELECTION_BLOCKERS.has(reason));
}

// Courses the student could be attending now: nothing left to finish before them.
export function studyingCandidates(board) {
  return [...boardRows(board).values()].filter(course => course.counted_in_total !== false
    && !missingClauses(course).length
    && (course.reasons || []).every(reason => reason.kind === 'academic_review_required'
      || reason.kind === 'missing_prerequisites'));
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
  return credits > 0 ? {id: group.id, name: group.name, credits, taking} : null;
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
  return credits > 0 ? {name: need.name, credits} : null;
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
    // Only courses being studied now can stand in; another course of the same plan never does.
    if (!clauses.every(clause => clause.some(item => studying.includes(item)))) return 'prerequisite';
    const pending = (board.review_items || []).some(item => item.code === code && item.state === 'unresolved');
    if (course.result_pending || pending
        || (course.reasons || []).some(reason => reason.kind !== 'missing_prerequisites')) return 'unavailable';
  } else if (course.planning_eligible === false || course.eligibility_basis === 'available_prerequisites'
      || course.reasons?.length) {
    return 'unavailable';
  }
  return fullGroupCode(board, [...others, code]) === code ? 'group_full' : null;
}

export function addPanel(board, {studying = [], list = [], query = ''} = {}) {
  const ready = [], locked = [];
  const others = list.map(course => course.code);
  for (const course of boardRows(board).values()) {
    if (course.counted_in_total === false || !matches(course, query)) continue;
    const blocker = addBlocker(board, course.code, {studying, others});
    if (!blocker) ready.push(course);
    else if (blocker === 'prerequisite') {
      locked.push({course, missing: missingClauses(course)
        .filter(clause => !clause.some(code => studying.includes(code)))});
    }
  }
  return {ready, locked};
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

export const storageKey = (accountId, term) => `rec-planner:v1:${accountId}:${term.year}-${term.semester}`;

export function serializeState(accountId, term, state) {
  const {answered, studying, settings, list, own, removed, revision, saved} = state;
  return JSON.stringify({version: 1, account: accountId, term: `${term.year}-${term.semester}`,
    answered, studying, settings, list, own, removed, revision, saved});
}

const codeList = (value, limit) => Array.isArray(value) && value.length <= limit
  && value.every(code => typeof code === 'string' && code.length > 0 && code.length <= 40);

// Anything unexpected, or another account's record, is ignored as a whole.
export function parseState(raw, accountId, term) {
  try {
    if (!raw || raw.length > 200000) return null;
    const value = JSON.parse(raw);
    const settings = value?.settings;
    if (value.version !== 1 || value.account !== accountId || value.term !== `${term.year}-${term.semester}`) return null;
    if (typeof value.answered !== 'boolean' || !codeList(value.studying, 30) || !codeList(value.own, 20)
        || !codeList(value.removed, 50) || typeof value.revision !== 'string') return null;
    if (!settings || !['direction', 'track', 'path'].every(key => typeof settings[key] === 'string' && settings[key].length <= 100)
        || !Number.isInteger(settings.credits) || settings.credits < MIN_CREDITS || settings.credits > 30
        || !PRIORITIES.includes(settings.priority)) return null;
    if (!Array.isArray(value.list) || value.list.length > 40) return null;
    const list = value.list.map(row => toCourse(row));
    if (list.some(row => !row)) return null;
    const saved = value.saved && typeof value.saved.id === 'string' && value.saved.id.length <= 100
      && Number.isInteger(value.saved.version) && value.saved.version > 0
      ? {id: value.saved.id, version: value.saved.version, signature: text(value.saved.signature, 5000)} : null;
    return {answered: value.answered, studying: value.studying, list, own: value.own, removed: value.removed,
      revision: value.revision, saved,
      settings: {direction: settings.direction, track: settings.track, path: settings.path,
        credits: settings.credits, creditsTouched: Boolean(settings.creditsTouched), priority: settings.priority}};
  } catch { return null; }
}
