/* The terms after the next one: request body, checked answer and wording. No DOM, no network.
   The server arranges the courses; every sentence here calls the result an estimate. */

const LIGHT_CREDITS = 16;
const MAX_ROWS = 20;
const MAX_MISSING = 100;
const SHOWN = 5;
const REASONS = ['', 'no_course_fits', 'term_limit', 'time_limit', 'unknown_total'];
const THESIS_REASONS = ['', 'keep_terms', 'small_term'];

// AcademicOperation (app/api/academic.py, extra="forbid") without the fields a roadmap does not take.
const FIELDS = ['program_id', 'selected_track_id', 'selected_graduation_path_id', 'expected_revision', 'goal',
  'max_credits', 'credit_tolerance', 'target_remaining_terms', 'limit', 'preference', 'ranking_weights', 'message',
  'history', 'form_input', 'intent_version', 'reset_intent', 'include_narrative', 'thesis_min_gpa4',
  'allow_co_enrollment', 'in_progress_course_codes', 'base_plan_ids', 'language', 'use_shared_intent',
  'required_first', 'solo_thesis', 'wide_credit_range'];

export const laterCredits = settings => settings.light ? LIGHT_CREDITS : settings.credits;

export function roadmapPayload(listPayload, {list, term, settings, max}) {
  const body = Object.fromEntries(FIELDS.filter(key => listPayload[key] !== undefined)
    .map(key => [key, listPayload[key]]));
  const weights = listPayload.variants?.[listPayload.primary_variant];
  if (weights) body.ranking_weights = {...weights};
  return {...body, course_codes: [...new Set(list.map(course => course.code))],
    academic_year_start: term.year, semester: term.semester, later_credits: laterCredits(settings),
    ...(Number.isInteger(max) ? {max_term_credits: max} : {})};
}

const sorted = value => [...(value || [])].sort();
const entries = value => Object.entries(value || {}).sort(([a], [b]) => a < b ? -1 : 1);

// Only what changes the answer: not the revision or the language, so a new sign-in keeps the key.
export function roadmapKey(payload) {
  const values = payload.form_input?.values || {};
  return JSON.stringify([payload.program_id, payload.selected_track_id || '',
    payload.selected_graduation_path_id || '', sorted(payload.course_codes), payload.academic_year_start,
    payload.semester, payload.later_credits, payload.max_credits, entries(payload.ranking_weights),
    sorted(values.interest_topics), values.orientation || '', values.workload || '', payload.goal || '',
    sorted(payload.in_progress_course_codes), payload.thesis_min_gpa4 ?? null,
    Boolean(payload.allow_co_enrollment), Boolean(payload.required_first), payload.solo_thesis || '',
    payload.max_term_credits ?? null, Boolean(payload.wide_credit_range)]);
}

/* ---------- the server's answer ---------- */

const isObject = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const within = (value, min, max) => Number.isInteger(value) && value >= min && value <= max;
const clip = (value, limit) => typeof value === 'string'
  ? value.replace(/\u0000/g, '').slice(0, limit).replace(/\p{Surrogate}/gu, '') : '';

function need(ok) { if (!ok) throw new Error('invalid_roadmap'); }
function rows(value, max, read) {
  need(Array.isArray(value) && value.length <= max);
  return value.map(item => { need(isObject(item)); return read(item); });
}

function readCourse(raw) {
  const code = clip(raw.code, 40);
  need(code && within(raw.credits, 0, 30));
  return {code, name: clip(raw.name, 300) || code, name_en: clip(raw.name_en, 300) || null,
    credits: raw.credits, requirement_type: clip(raw.requirement_type, 40)};
}

// The first term is the student's own list, which may hold more than 30 credits after manual additions.
function readTerm(raw) {
  const given = raw.given === true;
  need(within(raw.year, 2000, 2100) && within(raw.semester, 1, 3) && within(raw.credits, 1, given ? 600 : 30));
  return {year: raw.year, semester: raw.semester, credits: raw.credits, given,
    courses: rows(raw.courses, MAX_ROWS, readCourse)};
}

function readGroup(raw) {
  const name = clip(raw.name, 300);
  need(name && within(raw.credits, 0, 400));
  return {name, credits: raw.credits};
}

// Absent from an older server.
function readThesis(raw) {
  if (raw === null || raw === undefined) return null;
  need(isObject(raw) && within(raw.companions, 0, 20) && THESIS_REASONS.includes(raw.reason)
    && (raw.suggested_credits === null || within(raw.suggested_credits, 1, 30)));
  return {companions: raw.companions, suggested_credits: raw.suggested_credits, reason: raw.reason};
}

export function readRoadmap(raw) {
  try {
    need(isObject(raw) && ['complete', 'partial'].includes(raw.status));
    const reason = raw.status === 'complete' ? '' : raw.reason ?? '';
    need(REASONS.includes(reason));
    const terms = rows(raw.terms, MAX_ROWS, readTerm);
    need(terms.length);
    const missing = raw.missing ?? {};
    need(isObject(missing));
    const credits = missing.credits ?? null;
    need(credits === null || within(credits, 0, 400));
    return {context_revision: clip(raw.context_revision, 100), status: raw.status, reason, terms,
      thesis: readThesis(raw.thesis),
      missing: {credits, courses: rows(missing.courses ?? [], MAX_MISSING, readCourse),
        groups: rows(missing.groups ?? [], MAX_MISSING, readGroup)}};
  } catch {
    return null;
  }
}

/* ---------- wording ---------- */

const say = (lang, vi, en) => lang === 'en' ? en : vi;
const plural = (count, word) => `${count} ${word}${count === 1 ? '' : 's'}`;
const nameOf = (course, lang) => (lang === 'en' && course.name_en) || course.name;

function termView(term, lang) {
  const year = `${term.year}–${term.year + 1}`;
  const semester = term.semester === 3 ? say(lang, 'Học kỳ hè', 'Summer semester')
    : say(lang, `Học kỳ ${term.semester}`, `Semester ${term.semester}`);
  const kind = {required: say(lang, 'bắt buộc', 'required'), elective: say(lang, 'tự chọn', 'elective')};
  return {key: `${term.year}-${term.semester}`, label: `${semester}, ${year}`,
    size: say(lang, `${term.courses.length} môn · ${term.credits} tín chỉ`,
      `${plural(term.courses.length, 'course')} · ${plural(term.credits, 'credit')}`),
    rows: term.courses.map(course => ({code: course.code, name: nameOf(course, lang),
      meta: [course.code, say(lang, `${course.credits} tín chỉ`, plural(course.credits, 'credit')),
        kind[course.requirement_type]].filter(Boolean).join(' · ')}))};
}

function shortened(all, lang, vi, en) {
  const rest = all.length - SHOWN;
  return rest > 0 ? [...all.slice(0, SHOWN), say(lang, `và ${rest} ${vi} khác`, `and ${rest} more ${en}${rest === 1 ? '' : 's'}`)] : all;
}

function missingView({reason, terms, missing}, lang) {
  const why = {
    no_course_fits: say(lang, 'Theo dữ liệu chương trình, tôi không xếp thêm được môn nào. Bạn nên hỏi Khoa.',
      'Under the curriculum data, no further course can be taken. Ask your faculty.'),
    term_limit: say(lang, `Tôi chỉ tính đến ${terms.length} kỳ, nên phần còn lại chưa được xếp.`,
      `I only look ${plural(terms.length, 'term')} ahead, so the rest is not arranged.`),
    time_limit: say(lang, 'Tính quá lâu nên tôi dừng giữa chừng. Bạn thử lại nhé.',
      'This took too long, so I stopped part way. Please try again.'),
    unknown_total: say(lang, 'Dữ liệu chương trình không ghi tổng số tín chỉ, nên tôi không biết đã đủ chưa. Bạn nên hỏi Khoa.',
      'The curriculum data gives no total number of credits, so I cannot tell whether this is enough. Ask your faculty.'),
  };
  const items = [
    ...shortened(missing.courses.map(course => nameOf(course, lang)), lang, 'môn', 'course'),
    ...shortened(missing.groups.map(group => say(lang, `${group.name}: thiếu ${group.credits} tín chỉ`,
      `${group.name}: ${plural(group.credits, 'credit')} short`)), lang, 'nhóm', 'group'),
    ...(missing.credits > 0 ? [say(lang, `Tổng cộng còn thiếu ${missing.credits} tín chỉ`,
      `${plural(missing.credits, 'credit')} short in total`)] : []),
  ];
  return {text: why[reason] || say(lang, 'Vẫn còn phần chưa xếp được.', 'Part of the curriculum is not arranged.'), items};
}

function thesisView(thesis, lang) {
  if (!thesis || thesis.companions <= 1) return null;
  if (thesis.reason === 'small_term') return {suggest: null, text: say(lang,
    'Vài môn còn lại quá ít để mở riêng một kỳ, nên tôi xếp cùng khóa luận.',
    'The few courses left are too few to fill a term of their own, so I put them with the thesis.')};
  if (thesis.reason !== 'keep_terms') return null;
  const why = say(lang, 'Kỳ làm khóa luận còn phải học thêm vài môn, vì tách ra thì bạn ra trường muộn hơn một kỳ.',
    'Your thesis term has a few other courses too, because moving them out would make you graduate one term later.');
  const credits = thesis.suggested_credits;
  if (credits === null) return {text: why, suggest: null};
  const amount = say(lang, `${credits} tín chỉ mỗi kỳ`, `${plural(credits, 'credit')} a term`);
  return {text: `${why} ${say(lang, `Nếu học được ${amount}, kỳ đó chỉ còn nhiều nhất một môn đi cùng.`,
    `If you can take ${amount}, at most one other course stays with the thesis.`)}`,
    suggest: {credits, label: say(lang, `Đổi sang ${amount}`, `Switch to ${amount}`)}};
}

export function roadmapView({state, data, lang}) {
  const shown = state === 'ready' && !data ? 'failed' : state;
  const view = {state: shown, title: say(lang, 'Các kỳ sau (dự kiến)', 'Later terms (estimate)'),
    short: '', lead: '', note: '', retry: shown === 'failed', terms: [], missing: null,
    thesis: null};
  if (shown === 'loading') return {...view, short: say(lang, 'đang tính', 'working it out'), lead: say(lang, 'Tôi đang tính các kỳ sau, bạn chờ một chút.',
    'I am working out the later terms, one moment.')};
  if (shown === 'failed') return {...view, short: say(lang, 'chưa tính được', 'not worked out'), lead: say(lang, 'Tôi chưa tính được các kỳ sau. Bạn thử lại nhé.',
    'I could not work out the later terms. Please try again.')};
  if (shown !== 'ready') return {...view, lead: say(lang, 'Chưa có dự kiến cho các kỳ sau.',
    'There is no estimate for the later terms yet.')};
  const count = data.terms.length, complete = data.status === 'complete';
  let lead;
  if (!complete) lead = say(lang, 'Tôi mới xếp được một phần, nên chưa nói được còn mấy kỳ.',
    'I could only arrange part of it, so I cannot say how many terms are left.');
  else if (count === 1) lead = say(lang, 'Học xong danh sách này là đủ chương trình, nếu qua hết các môn.',
    'This list completes the curriculum, if you pass every course.');
  else lead = say(lang, `Dự kiến còn khoảng ${count} kỳ, tính cả kỳ tới.`,
    `About ${count} terms left, counting the next one (an estimate).`);
  const short = !complete ? say(lang, 'còn phần chưa xếp được', 'partly arranged')
    : count > 1 ? say(lang, `còn khoảng ${count} kỳ`, `about ${count} terms left`) : '';
  return {...view, short, lead,
    note: say(lang, 'Đây là dự kiến: coi như bạn qua hết các môn, và tôi chưa biết kỳ nào trường mở môn nào.',
      'This is an estimate: it assumes you pass every course, and which term offers which course is not known.'),
    retry: data.reason === 'time_limit',
    terms: data.terms.filter(term => !term.given).map(term => termView(term, lang)),
    missing: complete ? null : missingView(data, lang), thesis: thesisView(data.thesis, lang)};
}

export function roadmapMessage({state, data, lang}) {
  const view = roadmapView({state, data, lang});
  const items = view.terms.map(term => ({head: `${term.label}:`,
    text: `${term.size}. ${term.rows.map(row => row.name).join(', ')}`}));
  if (view.missing) items.push({head: say(lang, 'Còn thiếu', 'Still missing'),
    text: [view.missing.text, view.missing.items.join('; ')].filter(Boolean).join(' ')});
  const quiet = [view.note, view.thesis?.text].filter(Boolean);
  return {who: 'bot', text: view.lead, ...(items.length ? {items} : {}), ...(quiet.length ? {quiet} : {})};
}
