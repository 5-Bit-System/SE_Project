/* Pure logic and wording of the course-suggestion chat: no DOM, no network. The server picks courses.
   ctx = {board, settings, studying, list, own, removed, options, lang}; options is the /options answer or null.
   Message functions take the state as it is after the change they report. */
import {constrainRecommendations, splitWarnings} from './recommendation-model.mjs';
import * as planner from './recommendation-planner-model.mjs';
import {breakdownSaid, breakdownSentence, capCredits, creditNote as creditLine, LIGHT_TERM_CREDITS,
  shortReason} from './recommendation-chat-credits.mjs';
import {creditBreakdown, creditsLeft, optionHint, requiredLeft, stepName, thesisPlan} from './recommendation-chat-guide.mjs';
import {inviteSentence, reasonText, togetherNote} from './recommendation-chat-reasons.mjs';

export const KINDS = ['studying', 'track', 'path', 'priority', 'credits', 'topics', 'orientation'];

const STAGES = ['intro', 'chat'];
const ORIENTATIONS = ['theory', 'practice', 'research'];
const LINKS = ['lookup', 'tools', 'profile', 'path'];
const HIDDEN_TOPICS = new Set(['general_education', 'foreign_language']);
const DEFAULT_CREDITS = 16;
const LIGHT_MAX = 17;
// The shared builder (recommendation-model.mjs) refuses fewer credits; the chosen number is put back afterwards.
const BUILDER_MIN = 14;
const MAX_BYTES = 120000;
const MAX_MESSAGES = 200;

export const defaultSettings = () => ({priority: 'balanced', credits: DEFAULT_CREDITS, creditsTouched: false,
  light: false, topics: [], orientation: '', track: '', path: ''});

export const freshState = () => ({v: 1, stage: 'intro', step: '', answered: [], queue: [], settings: defaultSettings(),
  draft: null, studying: [], list: [], own: [], removed: [], revision: '', saved: null, history: [], messages: []});

/* ---------- stored state ---------- */

const isObject = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const array = value => Array.isArray(value) ? value : [];
// PostgreSQL refuses U+0000 and lone surrogates, also the half a cut can leave behind.
const clip = (value, limit) => typeof value === 'string'
  ? value.replace(/\u0000/g, '').slice(0, limit).replace(/\p{Surrogate}/gu, '') : '';
const isCode = value => typeof value === 'string' && value.length > 0 && clip(value, 40) === value;
const codes = value => [...new Set(array(value).filter(isCode))];
const kinds = value => array(value).filter(kind => KINDS.includes(kind)).slice(0, 10);

function cleanSettings(value) {
  const from = isObject(value) ? value : {};
  return {
    priority: planner.PRIORITIES.includes(from.priority) ? from.priority : 'balanced',
    credits: Number.isInteger(from.credits) ? Math.min(30, Math.max(1, from.credits)) : DEFAULT_CREDITS,
    creditsTouched: from.creditsTouched === true,
    light: from.light === true,
    topics: [...new Set(array(from.topics).map(topic => clip(topic, 60)).filter(Boolean))].slice(0, 2),
    orientation: ORIENTATIONS.includes(from.orientation) ? from.orientation : '',
    track: clip(from.track, 100),
    path: clip(from.path, 100),
  };
}

const cleanReferences = value => Array.isArray(value)
  ? value.filter(item => isObject(item) && isCode(item.code)).slice(0, 100)
    .map(item => ({code: item.code, name: clip(item.name, 300) || item.code, name_en: clip(item.name_en, 300) || null}))
  : null;

function cleanCourse(value) {
  if (!isObject(value) || !isCode(value.code) || !Number.isInteger(value.credits)
      || value.credits < 0 || value.credits > 30) return null;
  return {code: value.code, credits: value.credits, name: clip(value.name, 300) || value.code,
    name_en: clip(value.name_en, 300) || null, requirement_type: clip(value.requirement_type, 40),
    group_name: clip(value.group_name, 300) || null,
    needs_in_progress: cleanReferences(value.needs_in_progress), unlocks: cleanReferences(value.unlocks),
    is_retake: value.is_retake === true, is_improvement: value.is_improvement === true,
    fits_direction: typeof value.fits_direction === 'boolean' ? value.fits_direction : null,
    ...(codes(value.studied_with).length ? {studied_with: codes(value.studied_with).slice(0, 5)} : {})};
}

function cleanList(value) {
  const rows = new Map();
  for (const item of array(value)) {
    const course = cleanCourse(item);
    if (course && !rows.has(course.code)) rows.set(course.code, course);
  }
  return [...rows.values()].slice(0, 40);
}

const cleanChoices = value => ({studying: codes(value.studying).slice(0, 30), list: cleanList(value.list),
  own: codes(value.own).slice(-20), removed: codes(value.removed).slice(-50), revision: clip(value.revision, 100)});

function cleanEntry(value) {
  if (!isObject(value)) return null;
  const {studying, list, own, removed, revision} = cleanChoices(value);
  return {label: clip(value.label, 300), settings: cleanSettings(value.settings), studying, list, own, removed, revision};
}

// `local` messages belong to this visit only; `resumed` is a display mark the server does not take.
function cleanMessage(value) {
  if (!isObject(value) || value.local || !['bot', 'user'].includes(value.who)) return null;
  const message = {who: value.who};
  const text = clip(value.text, 2000);
  if (text) message.text = text;
  const items = array(value.items).filter(item => isObject(item) && clip(item.text, 2000)).slice(0, 40)
    .map(item => ({...(clip(item.head, 300) ? {head: clip(item.head, 300)} : {}), text: clip(item.text, 2000)}));
  if (items.length) message.items = items;
  const quiet = array(value.quiet).map(line => clip(line, 2000)).filter(Boolean).slice(0, 10);
  if (quiet.length) message.quiet = quiet;
  if (clip(value.line, 700)) message.line = clip(value.line, 700);
  if (value.card === true && value.who === 'bot') message.card = true;
  if (KINDS.includes(value.edit)) message.edit = value.edit;
  if (clip(value.q, 300)) message.q = clip(value.q, 300);
  if (LINKS.includes(value.link)) message.link = value.link;
  return message;
}

// The chat stage has exactly one live list, the intro none.
function cleanMessages(value, stage) {
  const messages = array(value).map(cleanMessage).filter(Boolean);
  let card = stage === 'chat' ? messages.findLastIndex(message => message.card) : -1;
  if (stage === 'chat' && card < 0) card = messages.findLastIndex(message => message.who === 'bot');
  if (stage === 'chat' && card < 0) card = messages.push({who: 'bot'}) - 1;
  messages.forEach((message, index) => {
    if (index === card) message.card = true; else delete message.card;
  });
  while (messages.length > MAX_MESSAGES) messages.splice(messages[0].card ? 1 : 0, 1);
  return messages;
}

function cleanSaved(value) {
  if (!isObject(value) || !clip(value.id, 100) || !Number.isInteger(value.version)
      || value.version < 1 || value.version > 2000000000) return null;
  return {id: clip(value.id, 100), version: value.version, signature: clip(value.signature, 5000)};
}

function cleanState(value) {
  const from = isObject(value) ? value : {};
  const stage = STAGES.includes(from.stage) ? from.stage : 'intro';
  const {studying, list, own, removed, revision} = cleanChoices(from);
  return {v: 1, stage, step: KINDS.includes(from.step) ? from.step : '', answered: kinds(from.answered),
    queue: kinds(from.queue), settings: cleanSettings(from.settings),
    draft: isObject(from.draft) ? cleanSettings(from.draft) : null, studying, list, own, removed, revision,
    saved: cleanSaved(from.saved), history: array(from.history).map(cleanEntry).filter(Boolean).slice(-10),
    messages: cleanMessages(from.messages, stage)};
}

// Size of the text the server keeps: it puts a space after every ":" and ",".
function storedBytes(value) {
  let spaces = 0;
  const count = item => {
    if (item === null || typeof item !== 'object') return;
    const entries = Array.isArray(item) ? item : Object.values(item);
    spaces += Math.max(0, entries.length - 1) + (Array.isArray(item) ? 0 : entries.length);
    entries.forEach(count);
  };
  count(value);
  return new TextEncoder().encode(JSON.stringify(value)).length + spaces;
}

export function packState(state) {
  const packed = cleanState(state);
  const {messages, history} = packed;
  const dropOldest = () => messages.splice(messages[0].card ? 1 : 0, 1);
  while (storedBytes(packed) >= MAX_BYTES) {
    if (messages.length > 60) dropOldest();
    else if (history.length) history.shift();
    else if (messages.length > 1) dropOldest();
    else if (packed.list.some(course => course.needs_in_progress || course.unlocks)) {
      packed.list = packed.list.map(course => ({...course, needs_in_progress: null, unlocks: null}));
    } else break;
  }
  return packed;
}

const same = (a, b) => {
  if (a === b) return true;
  if (a === null || b === null || typeof a !== 'object' || typeof b !== 'object') return false;
  if (Array.isArray(a) !== Array.isArray(b)) return false;
  const keys = Object.keys(a);
  return keys.length === Object.keys(b).length && keys.every(key => Object.hasOwn(b, key) && same(a[key], b[key]));
};

// Accepted only when cleaning would change nothing, so anything unexpected rejects the whole state.
export function readState(raw) {
  try {
    const value = typeof raw === 'string' ? (raw.length > 400000 ? null : JSON.parse(raw)) : raw;
    if (!isObject(value) || storedBytes(value) > 131072) return null;
    const state = cleanState(value);
    return same(state, value) ? state : null;
  } catch { return null; }
}

/* ---------- words and facts ---------- */

const english = ctx => ctx.lang === 'en';
const say = (ctx, vi, en) => english(ctx) ? en : vi;
const settingsOf = ctx => ctx.settings || defaultSettings();
const studyingOf = ctx => ctx.studying || [];
const listOf = ctx => ctx.list || [];
const rowsOf = ctx => planner.boardRows(ctx.board);
const rangeOf = ctx => planner.creditRange(ctx.board?.progress?.total?.required_credits);
const isRequired = course => ['required', 'required_excluded'].includes(course?.requirement_type);

function lookup(ctx, code) {
  return rowsOf(ctx).get(code) || listOf(ctx).find(course => course.code === code)
    || ctx.board?.courses?.completed?.find(course => course.code === code)
    || (ctx.board?.prerequisite_courses?.[code] && {code, ...ctx.board.prerequisite_courses[code]})
    || {code, name: code};
}
const asCourse = (ctx, value) => typeof value === 'string' ? lookup(ctx, value) : value;
const nameOf = (ctx, course) => (english(ctx) && course.name_en) || course.name || course.code;
const nameFor = (ctx, code) => nameOf(ctx, lookup(ctx, code));
const names = (ctx, courses) => courses.map(course => nameOf(ctx, course)).join(', ');
const andList = (ctx, words) => words.join(say(ctx, ' và ', ' and '));
function someNames(ctx, courses) {
  if (courses.length <= 2) return andList(ctx, courses.map(course => nameOf(ctx, course)));
  return `${names(ctx, courses.slice(0, 2))}${say(ctx, ` và ${courses.length - 2} môn khác`, ` and ${courses.length - 2} more`)}`;
}
const lower = text => text && text[1] !== text[1]?.toUpperCase() ? text[0].toLowerCase() + text.slice(1) : text;
const upperFirst = text => text.replace(/^./, first => first.toUpperCase());

const creditWord = (ctx, n) => say(ctx, `${n} tín chỉ`, `${n} ${n === 1 ? 'credit' : 'credits'}`);
const courseWord = (ctx, n) => say(ctx, `${n} môn`, `${n} ${n === 1 ? 'course' : 'courses'}`);
const sizeText = ctx => `${courseWord(ctx, listOf(ctx).length)}, ${creditWord(ctx, planner.totalCredits(listOf(ctx)))}`;
export const dockSummary = ctx => `${courseWord(ctx, listOf(ctx).length)} · ${creditWord(ctx, planner.totalCredits(listOf(ctx)))}`;

const PRIORITY_LABELS = {
  graduation: ['Ra trường đúng hạn hoặc sớm hơn', 'Graduate on time or sooner'],
  direction: ['Học sát hướng mình thích', 'Follow the direction I like'],
  light: ['Học nhẹ trong kỳ này', 'A light term'],
  balanced: ['Cân bằng các yếu tố', 'Balance everything'],
};
const ORIENTATION_LABELS = {theory: ['Lý thuyết', 'Theory'], practice: ['Thực hành', 'Practice'],
  research: ['Nghiên cứu', 'Research']};
// Only for a chosen topic that the current options no longer carry.
const TOPIC_LABELS = {artificial_intelligence: ['Trí tuệ nhân tạo', 'Artificial intelligence'],
  data_science: ['Khoa học dữ liệu', 'Data science'], software_engineering: ['Phát triển phần mềm', 'Software development'],
  databases: ['Cơ sở dữ liệu', 'Databases'], statistics: ['Thống kê', 'Statistics'], mathematics: ['Toán học', 'Mathematics']};

const pick = (ctx, pair) => pair ? say(ctx, ...pair) : '';
function topicLabel(ctx, id) {
  const topic = ctx.options?.topics?.find(item => item.id === id);
  return (topic && (english(ctx) ? topic.label_en : topic.label_vi)) || pick(ctx, TOPIC_LABELS[id]) || id.replace(/_/g, ' ');
}
const orientationLabel = (ctx, id) => pick(ctx, ORIENTATION_LABELS[id]);
// Groups, tracks and graduation options: English names come from the server beside the Vietnamese ones.
const labelOf = (ctx, item) => (english(ctx) && item?.name_en) || item?.name || '';
const trackName = (ctx, id) => labelOf(ctx, ctx.board?.selections?.tracks?.find(item => item.id === id));
const pathName = (ctx, id) => labelOf(ctx, ctx.board?.selections?.paths?.find(item => item.id === id));

/* ---------- prerequisites ---------- */

// Only an internship insists on its prerequisites; any other course may be taken ahead of them.
const isStrict = (ctx, code) => Boolean(rowsOf(ctx).get(code)?.strict_prerequisites);
const clauseNames = (ctx, clauses) => clauses.map(clause => clause.map(code => nameFor(ctx, code)).join(say(ctx, ' hoặc ', ' or ')));

// The prerequisites a course shares its term with, as long as they are still in the list.
const together = (ctx, course) => array(course?.studied_with).filter(code => listOf(ctx).some(item => item.code === code));

// One sentence for a course whose prerequisites are neither passed nor being studied; '' otherwise.
// One taken in the same term is said by the course's own line, not again here.
export function aheadNote(ctx, code) {
  const shared = together(ctx, listOf(ctx).find(course => course.code === code));
  const unmet = planner.unmetClauses(ctx.board, code, [...studyingOf(ctx), ...shared]);
  if (!unmet.length) return '';
  const name = nameFor(ctx, code), missing = andList(ctx, clauseNames(ctx, unmet)), many = unmet.length > 1;
  return isStrict(ctx, code)
    ? say(ctx, `${name} cần qua ${missing} trước, bạn chưa qua ${many ? 'các môn đó' : 'môn đó'}.`,
      `${name} needs a pass in ${missing} first, and you do not have ${many ? 'them' : 'it'} yet.`)
    : say(ctx, `${name} thường học sau ${missing}, bạn chưa qua ${many ? 'các môn đó' : 'môn đó'}.`,
      `${name} usually follows ${missing}, which you have not passed.`);
}

// The short line under a course of the studying question.
function studyingSub(ctx, course) {
  const parts = clauseNames(ctx, planner.missingClauses(course));
  if (!parts.length) return course.code;
  const missing = parts.length > 2
    ? `${parts.slice(0, 2).join(', ')}${say(ctx, ` và ${parts.length - 2} môn khác`, ` and ${parts.length - 2} more`)}`
    : andList(ctx, parts);
  const note = course.strict_prerequisites ? say(ctx, `cần qua ${missing} trước`, `needs ${missing} first`)
    : say(ctx, `thường học sau ${missing}`, `usually follows ${missing}`);
  return `${course.code} · ${note}`;
}

/* ---------- questions ---------- */

// What the system could propose by itself: it never places a course before its prerequisites.
export function nextTermCodes(board, studying = []) {
  return [...planner.boardRows(board).keys()].filter(code => !planner.addBlocker(board, code, {studying})
    && !planner.unmetClauses(board, code, studying).length);
}

export function offered(ctx) {
  const pool = new Set(nextTermCodes(ctx.board, studyingOf(ctx)));
  const count = item => new Set((item.codes || []).filter(code => pool.has(code))).size;
  const topics = (ctx.options?.topics || [])
    .filter(topic => !HIDDEN_TOPICS.has(topic.id))
    .map(topic => ({id: topic.id, count: count(topic)}))
    // A topic most courses share cannot change the list.
    .filter(topic => topic.count > 0 && topic.count <= 0.6 * pool.size)
    .sort((a, b) => b.count - a.count)
    .slice(0, 6)
    .map(({id}) => ({id, label: topicLabel(ctx, id)}));
  const orientations = ORIENTATIONS
    .filter(id => (ctx.options?.orientations || []).some(item => item.id === id && count(item) > 0))
    .map(id => ({id, label: orientationLabel(ctx, id)}));
  return {topics, orientations};
}

// The part of a typed wish that some course of next term really matches; null when none does.
export function possibleWish({topics = [], orientation = ''}, ctx) {
  let known = topics.slice(0, 2), way = ORIENTATIONS.includes(orientation) ? orientation : '';
  if (ctx.options) {
    const pool = new Set(nextTermCodes(ctx.board, studyingOf(ctx)));
    const real = (items, id) => (items || []).some(item => item.id === id && item.codes?.some(code => pool.has(code)));
    known = known.filter(id => real(ctx.options.topics, id));
    if (!real(ctx.options.orientations, way)) way = '';
  }
  return known.length || way ? {topics: known, orientation: way} : null;
}

const tracksOf = ctx => ctx.board?.selections?.track_required ? ctx.board.selections.tracks || [] : [];

export function questionOrder(ctx) {
  const {topics, orientations} = offered(ctx);
  const order = [];
  if (planner.studyingCandidates(ctx.board).length) order.push('studying');
  if (tracksOf(ctx).length >= 2) order.push('track');
  if (planner.pathsFor(ctx.board, settingsOf(ctx).track).length >= 2) order.push('path');
  order.push('priority');
  if (!settingsOf(ctx).light) order.push('credits');
  if (topics.length) order.push('topics');
  if (orientations.length) order.push('orientation');
  return order;
}

const inRange = (ctx, numbers) => numbers.filter(n => n >= rangeOf(ctx).min && n <= rangeOf(ctx).max);
const creditChoices = ctx => inRange(ctx, [14, 16, 18]);

// Every number the programme allows, each with what it means for the rest of the studies.
function creditSlider(ctx, hint) {
  const {min, max} = rangeOf(ctx);
  const numbers = Array.from({length: max - min + 1}, (_, index) => min + index);
  return {min, max, marks: inRange(ctx, [10, 15, 20, 25, 30]), unit: say(ctx, 'tín chỉ', 'credits'),
    hints: Object.fromEntries(numbers.map(n => [n, optionHint('credits', String(n), hint)]))};
}

export function questionSpec(kind, ctx) {
  // Under each choice, what it changes; nothing where there is nothing true to say.
  const pool = new Set(nextTermCodes(ctx.board, studyingOf(ctx)));
  const counts = list => Object.fromEntries(array(list).map(item => [item.id, new Set(array(item.codes).filter(code => pool.has(code))).size]));
  const lang = english(ctx) ? 'en' : 'vi';
  const hint = {lang, topicCounts: counts(ctx.options?.topics), orientationCounts: counts(ctx.options?.orientations),
    remaining: creditsLeft(ctx.board, studyingOf(ctx)),
    thesis: thesisPlan(ctx.board, studyingOf(ctx), settingsOf(ctx).path)};
  const spec = (title, options, extra = {}) => ({kind, title, ...extra,
    options: options.map(option => { const sub = option.sub || optionHint(kind, option.id, hint); return sub ? {...option, sub} : option; })});
  if (kind === 'studying') {
    return spec(say(ctx, 'Kỳ này bạn đang học những môn nào?', 'Which courses are you taking this term?'),
      planner.studyingCandidates(ctx.board).map(course => ({id: course.code, label: nameOf(ctx, course), sub: studyingSub(ctx, course)})), {
        hint: say(ctx, 'Chọn các môn đã đăng ký nhưng chưa có điểm. Môn bạn học xong đã được bỏ khỏi danh sách này.',
          'Choose the courses you registered for that have no grade yet. Courses you finished are already left out.'),
        multi: 30, find: true, none: say(ctx, 'Tôi không học môn nào', 'I am not taking any course'),
      });
  }
  if (kind === 'track') {
    return spec(say(ctx, 'Bạn học theo định hướng nào?', 'Which curriculum track do you follow?'),
      tracksOf(ctx).map(track => ({id: track.id, label: labelOf(ctx, track)})));
  }
  if (kind === 'path') {
    return spec(say(ctx, 'Bạn muốn tốt nghiệp bằng hình thức nào?', 'Which graduation option do you want?'),
      planner.pathsFor(ctx.board, settingsOf(ctx).track).map(path => ({id: path.id, label: labelOf(ctx, path)})));
  }
  if (kind === 'priority') {
    return spec(say(ctx, 'Kỳ tới bạn ưu tiên điều gì nhất?', 'What matters most to you next term?'),
      ['graduation', 'direction', 'light', 'balanced'].map(id => ({id, label: pick(ctx, PRIORITY_LABELS[id])})));
  }
  if (kind === 'credits') {
    const {plan: left, taking} = creditBreakdown(ctx.board, studyingOf(ctx));
    const why = breakdownSentence({left, taking}, lang);
    return spec(say(ctx, 'Bạn muốn học khoảng bao nhiêu tín chỉ?', 'About how many credits do you want to take?'),
      creditChoices(ctx).map(n => ({id: String(n), label: creditWord(ctx, n)})),
      {slider: creditSlider(ctx, hint), ...(why ? {hint: why} : {})});
  }
  if (kind === 'topics') {
    return spec(say(ctx, 'Bạn thích chủ đề nào? Chọn tối đa 2.', 'Which topics do you like? Choose up to 2.'),
      offered(ctx).topics, {multi: 2});
  }
  if (kind === 'orientation') {
    return spec(say(ctx, 'Bạn thích học kiểu nào hơn?', 'Which way of studying do you prefer?'), offered(ctx).orientations);
  }
  return null;
}

export function answerLabel(kind, value, ctx) {
  const values = [value].flat().filter(item => item !== undefined && item !== null && item !== '');
  if (kind === 'studying') {
    return values.length ? values.map(code => nameFor(ctx, code)).join(', ')
      : say(ctx, 'Không học môn nào', 'Not taking any course');
  }
  if (kind === 'topics') {
    return values.length ? values.map(id => topicLabel(ctx, id)).join(', ')
      : say(ctx, 'Không chọn chủ đề nào', 'No topic');
  }
  if (!values.length) return '';
  if (kind === 'credits') return creditWord(ctx, Number(values[0]));
  if (kind === 'priority') {
    if (!isObject(values[0])) return pick(ctx, PRIORITY_LABELS[values[0]]);
    const wanted = [...(values[0].topics || []).map(id => topicLabel(ctx, id)),
      orientationLabel(ctx, values[0].orientation)].filter(Boolean).map(lower);
    return `${say(ctx, 'Học sát hướng', 'Follow my direction')}${wanted.length ? `: ${wanted.join(', ')}` : ''}`;
  }
  if (kind === 'orientation') return orientationLabel(ctx, values[0]);
  if (kind === 'track') return trackName(ctx, values[0]);
  if (kind === 'path') return pathName(ctx, values[0]);
  return '';
}

const SHORT_PRIORITY = {graduation: ['Ra trường đúng hạn', 'Graduate on time'], direction: ['Học sát hướng', 'Follow my direction'],
  light: ['Học nhẹ', 'A light term'], balanced: ['Cân bằng', 'Balanced']};

// The student's present choices, one row for each question that applies to them; `chosen` is false for a default.
export function choiceRows(ctx) {
  const settings = settingsOf(ctx), studying = studyingOf(ctx), asked = questionOrder(ctx);
  const priority = settings.light ? 'light' : settings.priority;
  const value = {studying, priority, track: settings.track, path: settings.path, credits: settings.credits,
    topics: settings.topics, orientation: settings.orientation};
  const chosen = {studying: studying.length > 0, priority: priority !== 'balanced', credits: settings.creditsTouched,
    topics: settings.topics.length > 0, orientation: Boolean(settings.orientation)};
  const short = {priority: pick(ctx, SHORT_PRIORITY[priority]), studying: studying.length
    ? say(ctx, `đang học ${studying.length} môn`, `taking ${courseWord(ctx, studying.length)}`)
    : say(ctx, 'không học môn nào', 'not taking any course')};
  // A light term is never asked how many credits, but the number it uses is still a choice that can be changed.
  const shown = kind => kind === 'path' ? questionSpec('path', ctx).options.length >= 2
    : asked.includes(kind) || (kind === 'credits' && settings.light);
  return KINDS.filter(shown).map(kind => {
    const answered = array(ctx.answered).includes(kind), empty = !settings.topics.length && kind === 'topics';
    return {kind, label: stepName(kind, langOf(ctx)), chosen: Boolean(answered && !empty || chosen[kind]),
      value: kind === 'studying' && !answered && !studying.length || empty ? '' : answerLabel(kind, value[kind], ctx),
      short: short[kind] || ''};
  });
}

// Chats stored before the "Bạn đã chọn" block open with one question and answer per choice; the block shows them now.
export function leadingAnswers(messages) {
  if (messages.length >= MAX_MESSAGES) return 0;   // the start was cut off, so these belong to the conversation
  let count = 0;
  while (messages[count]?.q && !messages[count].card && !messages[count].text && messages[count + 1]?.who === 'user') count += 2;
  return messages[count] ? count : 0;
}

export function applyAnswer(settings, kind, value, ctx) {
  const next = {...settings, topics: [...settings.topics]};
  if (value === undefined || value === null) return next;
  const range = rangeOf(ctx);
  const topics = items => [...new Set([items].flat().filter(id => typeof id === 'string' && id))].slice(0, 2);
  const orientation = id => ORIENTATIONS.includes(id) ? id : '';
  if (kind === 'priority') {
    const wanted = isObject(value) ? 'direction' : value;
    if (wanted === 'light') Object.assign(next, {priority: 'balanced', light: true, credits: LIGHT_TERM_CREDITS, creditsTouched: true});
    else if (planner.PRIORITIES.includes(wanted)) {
      // The low budget belonged to the light term the student just gave up.
      if (next.light && next.credits === LIGHT_TERM_CREDITS) Object.assign(next, {creditsTouched: false,
        credits: Math.min(range.max, DEFAULT_CREDITS)});
      next.light = false;
      next.priority = wanted;
      if (isObject(value)) Object.assign(next, {topics: topics(value.topics), orientation: orientation(value.orientation)});
    }
  } else if (kind === 'credits') {
    const number = Math.round(Number(value));
    if (value !== '' && Number.isFinite(number)) {
      next.credits = Math.min(range.max, Math.max(range.min, number));
      next.creditsTouched = true;
      if (next.credits > LIGHT_MAX) next.light = false;
    }
  } else if (kind === 'topics') next.topics = topics(value);
  else if (kind === 'orientation') next.orientation = orientation(value);
  else if (kind === 'path') next.path = String(value);
  else if (kind === 'track') {
    next.track = String(value);
    const paths = planner.pathsFor(ctx.board, next.track);
    if (!paths.some(path => path.id === next.path)) {
      // Without a GPA here, leave a real choice empty: the controller recommends one from the GPA it has.
      next.path = paths.length === 1 || Number.isFinite(ctx.gpa4)
        ? planner.recommendedPath(paths, ctx.gpa4, ctx.thesisMinGpa4) : '';
    }
  }
  return next;
}

/* ---------- requests ---------- */

function requestContext(ctx, {removed = [], cohort, thesisMinGpa4} = {}) {
  const range = rangeOf(ctx), chosen = settingsOf(ctx);
  const credits = Math.min(range.max, Math.max(range.min, chosen.credits));
  const studying = studyingOf(ctx);
  const own = (ctx.own || []).filter(code => !removed.includes(code)
    && !planner.addBlocker(ctx.board, code, {studying}));
  return {settings: {...chosen, credits, direction: ''}, cohort, studying, own: own.slice(-20), removed,
    thesisMinGpa4, language: english(ctx) ? 'en' : 'vi', list: listOf(ctx)};
}

// The planner's builders know one "direction"; the chat sends what the student really chose.
function withChoices(payload, settings) {
  const light = settings.light && settings.credits <= LIGHT_MAX;
  const explicit = [settings.creditsTouched && 'target_credits', settings.topics.length && 'interest_topics',
    settings.orientation && 'orientation', light && 'workload'].filter(Boolean);
  return {...payload, form_input: {...payload.form_input,
    values: {...payload.form_input.values, interest_topics: [...settings.topics],
      orientation: settings.orientation || null, workload: light ? 'light' : null},
    explicit_fields: explicit}};
}

// The chat lets the student choose the whole 10–30 range, so the server is told not to cut at the usual frame.
function built(context, build) {
  const {credits} = context.settings;
  const payload = build({...context, settings: {...context.settings, credits: Math.max(BUILDER_MIN, credits)}});
  return {...payload, max_credits: credits, wide_credit_range: true,
    form_input: {...payload.form_input, values: {...payload.form_input.values, target_credits: credits}}};
}

export function listPayload(ctx, extra) {
  const context = requestContext(ctx, extra);
  const first = context.settings.priority === 'graduation';
  const payload = built(context, at => planner.generatePayload(ctx.board, at));
  return {...capCredits(withChoices(payload, context.settings)),
    required_first: first, solo_thesis: first ? 'keep_terms' : 'add_term'};
}

export function alternativesPayload(ctx, extra, change) {
  const context = requestContext(ctx, extra);
  const payload = built(context, at => planner.alternativesPayload(ctx.board, at, change));
  return {...withChoices(payload, context.settings), count: 3};
}

export function acceptList(result, ctx, {removed = [], studyingUsed} = {}) {
  const studying = studyingUsed || studyingOf(ctx);
  const plan = constrainRecommendations(result, ctx.board, settingsOf(ctx).credits, studying);
  const raw = new Map((result?.recommendations || []).map(course => [course.code, course]));
  const list = plan.rows.filter(row => !removed.includes(row.code))
    .map(row => planner.toCourse({...row, group_name: raw.get(row.code)?.group_name}, ctx.board)).filter(Boolean);
  return {
    list,
    // The page words the assumption itself, from the courses the student named.
    warnings: splitWarnings(result?.warnings || []).important
      .filter(text => !/^(Đang giả định hoàn thành|Assuming completion|Đã tạm hoãn .*Khóa luận|Deferred .*Graduation Thesis)/.test(text)),
    alerts: (result?.prerequisite_alerts || []).filter(alert => alert?.severity === 'blocked'),
    empty: list.length ? [] : [result?.plan_explanation?.bundle_rationale].filter(Boolean),
  };
}

/* ---------- reasons ---------- */

const needed = (ctx, course) => course.needs_in_progress
  ?? planner.neededInProgress(ctx.board, course.code, studyingOf(ctx)).map(code => lookup(ctx, code));
const unlocked = (ctx, course) => course.unlocks ?? planner.unlockedBy(ctx.board, course.code);
const needOf = (ctx, course) => course.requirement_type === 'elective'
  ? planner.groupNeed(ctx.board, course, studyingOf(ctx)) : null;
const shortGroup = name => name.replace(/^(tự chọn (về )?|electives? (in )?)(?=.)/i, '').split(/\s*[:;(]/)[0] || name;

// Which chosen topics and way of studying this course matches.
function matched(course, ctx) {
  const {topics, orientation} = settingsOf(ctx);
  const has = (items, id) => (items || []).some(item => item.id === id && item.codes?.includes(course.code));
  return {topics: topics.filter(id => has(ctx.options?.topics, id)),
    orientation: orientation && has(ctx.options?.orientations, orientation) ? orientation : ''};
}
const hasChoice = ctx => settingsOf(ctx).topics.length > 0 || Boolean(settingsOf(ctx).orientation);

function fitParts(course, ctx) {
  if (!ctx.options) {
    return course.fits_direction === true && hasChoice(ctx)
      ? [say(ctx, 'hợp với lựa chọn của bạn', 'matches your choices')] : [];
  }
  const {topics, orientation} = matched(course, ctx);
  const parts = [];
  if (topics.length) {
    parts.push(`${say(ctx, 'đúng chủ đề', 'on')} ${andList(ctx, topics.map(id => lower(topicLabel(ctx, id))))}`);
  }
  if (orientation) {
    const label = lower(orientationLabel(ctx, orientation));
    parts.push(say(ctx, `thiên về ${label}`, `leans to ${label}`));
  }
  return parts;
}

const kindOf = course => course.is_retake ? 'retake' : course.is_improvement ? 'improvement'
  : course.requirement_type === 'graduation' ? 'graduation' : isRequired(course) ? 'required'
  : course.requirement_type === 'elective' ? 'elective' : 'other';
const isThesis = course => course?.requirement_type === 'graduation' && /kh(óa|oá) luận|thesis/i.test(course.name);

function thesisCode(ctx) {
  const path = ctx.board?.selections?.paths?.find(item => item.id === settingsOf(ctx).path);
  return array(path?.course_codes).find(code => isThesis(rowsOf(ctx).get(code)) && !studyingOf(ctx).includes(code)) || '';
}

// Why the list is what it is, as codes and closed words: the server's writer and the prepared text read the same facts.
function replyFacts(ctx, event, {added = [], removed = [], later = []} = {}) {
  const {topics, orientation, light, priority} = settingsOf(ctx);
  const told = light ? 'light' : priority !== 'balanced' || array(ctx.answered).includes('priority') ? priority : '';
  const list = listOf(ctx).slice(0, 20), code = course => course.code;
  const thesis = thesisCode(ctx), moved = [...added, ...removed].some(course => course.code === thesis);
  return {event, priority: told, topics: [...topics], orientation,
    courses: list.map(course => {
      const fit = matched(course, ctx);
      return {code: course.code, kind: kindOf(course), group: needOf(ctx, course)?.id || '', topics: fit.topics,
        orientation: Boolean(fit.orientation), needs: needed(ctx, course).map(code).slice(0, 5), opens: unlocked(ctx, course).map(code).slice(0, 5),
        ...(together(ctx, course).length ? {studied_with: together(ctx, course)} : {})};
    }),
    added: added.map(code).slice(0, 20), removed: removed.map(code).slice(0, 20), later: later.map(code).slice(0, 20),
    thesis: thesis && (event === 'first' || moved) ? (list.some(course => course.code === thesis) ? 'now' : 'later') : ''};
}
const factWords = ctx => ({course: code => nameFor(ctx, code), strict: code => isStrict(ctx, code), topic: id => topicLabel(ctx, id), orientation: id => orientationLabel(ctx, id),
  group: id => {
    for (const row of rowsOf(ctx).values()) {
      const group = array(row.groups).find(item => item.id === id);
      if (group) return shortGroup(labelOf(ctx, group));
    }
    return '';
  }});
const langOf = ctx => english(ctx) ? 'en' : 'vi';

// The prepared words stand in the message from the start; `reply` lets the controller ask for the model's version of them.
function reasoned(ctx, event, change, {lead = '', ...extra} = {}) {
  const facts = replyFacts(ctx, event, change);
  const text = [lead, reasonText(facts, factWords(ctx), langOf(ctx))].filter(Boolean).join('\n\n');
  return {...bot(text, extra), reply: {facts, lead}};
}

export function invitation(ctx, course, total) {
  const {priority} = replyFacts(ctx, 'first');
  return bot(inviteSentence({course: course.code, priority, ...matched(course, ctx), opens: unlocked(ctx, course).map(item => item.code),
    credits: course.credits, total}, factWords(ctx), langOf(ctx)));
}

export function whyLine(course, ctx) {
  const elective = course.requirement_type === 'elective';
  const need = needOf(ctx, course);
  let base;
  if (course.is_retake) {
    base = elective ? say(ctx, 'Tự chọn, bạn đã trượt môn này', 'Elective you failed')
      : say(ctx, 'Bạn đã trượt môn này nên cần học lại', 'You failed it and need to retake it');
  } else if (course.is_improvement) base = say(ctx, 'Học lại để cải thiện điểm', 'Retake to improve your grade');
  else if (course.requirement_type === 'graduation') {
    base = say(ctx, 'Thuộc hình thức tốt nghiệp đang chọn', 'Part of the selected graduation option');
  } else if (isRequired(course)) base = say(ctx, 'Bắt buộc, bạn chưa học', 'Required, not taken yet');
  else if (need) {
    const group = shortGroup(labelOf(ctx, need));
    base = say(ctx, `Tự chọn, bù nhóm ${group} còn thiếu ${need.credits} tín chỉ`,
      `Elective for ${group}, which is ${creditWord(ctx, need.credits)} short`);
  } else if (elective) base = say(ctx, 'Tự chọn trong chương trình của bạn', 'An elective in your curriculum');
  else base = say(ctx, 'Môn trong chương trình của bạn', 'A course in your curriculum');
  const before = needed(ctx, course);
  if (before.length) {
    base += isStrict(ctx, course.code)
      ? say(ctx, `; cần qua ${someNames(ctx, before)} đang học`, `; needs a pass in ${someNames(ctx, before)}, taken now`)
      : say(ctx, `; thường học sau ${someNames(ctx, before)} đang học`, `; usually follows ${someNames(ctx, before)}, taken now`);
  }
  return [[base, ...fitParts(course, ctx)].join('; '), togetherNote(together(ctx, course), factWords(ctx), langOf(ctx))]
    .filter(Boolean).join('. ');
}

export function whyDetails(course, ctx) {
  const lines = [];
  const need = needOf(ctx, course);
  if (course.is_retake) lines.push(say(ctx, 'Bạn đã trượt môn này.', 'You failed this course.'));
  else if (course.is_improvement) lines.push(say(ctx, 'Học lại để cải thiện điểm.', 'Retake it to improve your grade.'));
  if (isRequired(course)) {
    lines.push(say(ctx, 'Học phần bắt buộc trong chương trình đào tạo, bạn chưa hoàn thành.',
      'Required in your curriculum and not completed yet.'));
  } else if (course.requirement_type === 'graduation') {
    lines.push(say(ctx, 'Thuộc hình thức tốt nghiệp đang chọn.', 'Part of the selected graduation option.'));
  } else if (need) {
    lines.push(say(ctx, `Thuộc nhóm “${labelOf(ctx, need)}”, nhóm này bạn còn thiếu ${need.credits} tín chỉ.`,
      `It belongs to “${labelOf(ctx, need)}”, where you are still ${creditWord(ctx, need.credits)} short.`));
    if (need.taking) {
      lines.push(say(ctx, `Số còn thiếu đã trừ ${need.taking} tín chỉ bạn đang học, coi như sẽ qua.`,
        `That already counts ${creditWord(ctx, need.taking)} you are taking now as passed.`));
    }
  } else if (course.requirement_type === 'elective') {
    lines.push(say(ctx, 'Môn tự chọn trong chương trình của bạn.', 'An elective in your curriculum.'));
  }

  const row = rowsOf(ctx).get(course.code);
  const before = needed(ctx, course);
  if (before.length) {
    lines.push(isStrict(ctx, course.code)
      ? say(ctx, `Bạn cần học qua ${names(ctx, before)} (đang học kỳ này) thì mới học được môn này.`,
        `You can take it only after passing ${names(ctx, before)}, which you are taking now.`)
      : say(ctx, `Môn này thường học sau ${names(ctx, before)} (đang học kỳ này).`,
        `It usually follows ${names(ctx, before)}, which you are taking now.`));
  } else if (row && !planner.missingClauses(row).length) {
    lines.push(say(ctx, 'Bạn đã đủ điều kiện tiên quyết để đăng ký.', 'You meet its prerequisites.'));
  }

  const ahead = aheadNote(ctx, course.code);
  if (ahead) lines.push(ahead);

  const waiting = planner.waitingFor(ctx.board, course.code, unlocked(ctx, course));
  const only = waiting.filter(item => item.only);
  const firm = only.filter(item => isStrict(ctx, item.code));
  if (firm.length) {
    lines.push(say(ctx, `Phải qua môn này mới học được ${someNames(ctx, firm)}.`,
      `You must pass it before ${someNames(ctx, firm)}.`));
  } else if (only.length) {
    lines.push(say(ctx, `${upperFirst(someNames(ctx, only))} thường học sau môn này.`,
      `${upperFirst(someNames(ctx, only))} usually ${only.length > 1 ? 'follow' : 'follows'} it.`));
  } else if (waiting.length) {
    lines.push(say(ctx, `Là một trong các môn mở đường cho ${someNames(ctx, waiting)}.`,
      `One of the courses that lead to ${someNames(ctx, waiting)}.`));
  }

  const fit = fitParts(course, ctx);
  if (fit.length) lines.push(`${upperFirst(fit.join('; '))}.`);
  else if (hasChoice(ctx) && course.fits_direction === false) {
    lines.push(say(ctx, 'Môn này không khớp chủ đề hoặc kiểu học bạn chọn.',
      'It does not match the topics or way of studying you chose.'));
  }

  if (need) {
    const peers = planner.groupPeers(ctx.board, course.code, need.id, {studying: studyingOf(ctx), list: listOf(ctx)})
      .filter(peer => !planner.unmetClauses(ctx.board, peer.code, studyingOf(ctx)).length);
    if (peers.length) {
      lines.push(say(ctx, `Môn cùng nhóm cũng học được kỳ tới: ${someNames(ctx, peers)}.`,
        `Also possible next term in this group: ${someNames(ctx, peers)}.`));
    }
  }
  lines.push(say(ctx, 'Chưa xác minh được môn này có mở lớp trong kỳ tới hay không.',
    'It is not confirmed that this course is offered next term.'));
  return lines;
}

const blockerNow = (ctx, code) => planner.addBlocker(ctx.board, code,
  {studying: studyingOf(ctx), others: listOf(ctx).map(course => course.code)});

export function notListedWhy(code, ctx) {
  const name = nameFor(ctx, code);
  const studying = studyingOf(ctx);
  if (listOf(ctx).some(course => course.code === code)) {
    return say(ctx, `${name} đang có trong danh sách.`, `${name} is already in the list.`);
  }
  if (studying.includes(code)) return say(ctx, `Bạn đang học ${name} kỳ này.`, `You are taking ${name} this term.`);
  const blocker = blockerNow(ctx, code);
  const row = rowsOf(ctx).get(code);
  if (blocker === 'done') return say(ctx, `Bạn đã học môn ${name} rồi.`, `You have already completed ${name}.`);
  if (!row) {
    return say(ctx, `Tôi không thấy ${name} trong các môn thuộc chương trình của bạn.`,
      `I do not find ${name} among the courses of your curriculum.`);
  }
  if (row.counted_in_total === false) {
    return say(ctx, `${name} không tính vào tổng tín chỉ nên tôi không đưa vào danh sách.`,
      `${name} does not count toward your credit total, so I do not list it.`);
  }
  if (blocker === 'prerequisite') {
    const missing = andList(ctx, clauseNames(ctx, planner.unmetClauses(ctx.board, code, studying)));
    return say(ctx, `${name} là môn thực tập nên bạn cần qua ${missing} trước. Môn đang học kỳ này được tính, môn xếp cùng kỳ tới thì không.`,
      `${name} is an internship, so you need a pass in ${missing} first. A course you are taking now counts; one planned for the same term does not.`);
  }
  if (blocker === 'group_full') {
    return say(ctx, `Nhóm tự chọn của ${name} đã đủ tín chỉ với các môn đang có trong danh sách.`,
      `The elective group of ${name} is already full with the courses in the list.`);
  }
  if (blocker) {
    return say(ctx, `Theo dữ liệu hiện có, bạn chưa đăng ký được ${name} ở kỳ tới.`,
      `According to the current data, you cannot register for ${name} next term.`);
  }
  if (ctx.removed?.includes(code)) {
    return say(ctx, `${name} học được kỳ tới, nhưng bạn đã bỏ môn này khỏi danh sách.`,
      `${name} is possible next term, but you removed it from the list.`);
  }
  const ahead = aheadNote(ctx, code);
  if (ahead) {
    return say(ctx, `${ahead} Tôi không tự đề xuất vì thứ tự đó, nhưng bạn vẫn thêm được.`,
      `${ahead} I do not propose it by myself because of that order, but you can add it.`);
  }
  return say(ctx, `${name} học được kỳ tới. Tôi chưa đưa vào vì khi chấm điểm theo ưu tiên và số tín chỉ của bạn, các môn khác được chọn trước.`,
    `${name} is possible next term. It is not in the list because other courses came first when scored by your priority and credits.`);
}

/* ---------- replies ---------- */

// Never sets `line`: the controller leaves that trace on the message the list moves away from.
function bot(text, {items = [], quiet = [], link} = {}) {
  const lines = quiet.filter(Boolean);
  return {who: 'bot', text, ...(items.length ? {items} : {}), ...(lines.length ? {quiet: lines.slice(0, 10)} : {}),
    ...(link ? {link} : {})};
}

// The unfinished thesis, when the list does not hold it.
function thesisLeft(ctx) {
  const thesis = thesisPlan(ctx.board, studyingOf(ctx), settingsOf(ctx).path);
  return thesis && !listOf(ctx).some(course => course.code === thesis.code) ? thesis : null;
}

// Whether one more course could still be proposed next to the list.
function hasOpenCourse(ctx, thesis) {
  const studying = studyingOf(ctx), others = listOf(ctx).map(course => course.code);
  return nextTermCodes(ctx.board, studying).some(code => !(ctx.removed || []).includes(code)
    && thesis?.code !== code && !planner.addBlocker(ctx.board, code, {studying, others}));
}

// Required courses still missing that wait for another one; the thesis has its own sentence.
function waitingCourses(ctx) {
  const studying = studyingOf(ctx), listed = new Set(listOf(ctx).map(course => course.code));
  return [...rowsOf(ctx).values()].filter(row => row.requirement_type === 'required' && row.counted_in_total !== false
    && !isThesis(row) && !studying.includes(row.code) && !listed.has(row.code)
    && !array(row.reasons).some(reason => ['track_mismatch', 'graduation_path_mismatch'].includes(reason.kind)))
    .map(row => ({code: row.code, unmet: planner.unmetClauses(ctx.board, row.code, studying)}))
    .filter(item => item.unmet.length)
    .map(({code, unmet}) => ({name: nameFor(ctx, code), after: andList(ctx, clauseNames(ctx, unmet)), strict: isStrict(ctx, code)}));
}

// The number the student chose is a maximum. `edited`: they changed the list themselves.
function creditFacts(ctx) {
  const {credits} = settingsOf(ctx), thesis = thesisLeft(ctx), studying = studyingOf(ctx);
  const {plan: left, taking} = creditBreakdown(ctx.board, studying);
  return {total: planner.totalCredits(listOf(ctx)), credits, left, taking, thesis,
    told: breakdownSaid(ctx.messages, {left, taking}, langOf(ctx)),
    open: hasOpenCourse(ctx, thesis),
    waiting: waitingCourses(ctx),
    required: requiredLeft(ctx.board, [...studying, ...listOf(ctx).map(course => course.code)]) || 0};
}
function creditNote(ctx, edited = false) {
  return creditLine({...creditFacts(ctx), touched: settingsOf(ctx).creditsTouched, edited, lang: langOf(ctx)});
}

// The server's own lines about the credits still needed, the short list and the thesis kept back;
// the credit note or an earlier turn says them better.
const SAID_BETTER = /^(Bạn cần thêm ít nhất \d+ tín chỉ để đủ yêu cầu CTĐT|At least \d+ more credits are needed|Phương án có \d+ tín chỉ, ít hơn mức|This plan has \d+ credits, below the \d+–\d+ credits you chose|\S+: (Khóa luận nên học một mình|The graduation thesis is best taken alone))/;
const withoutSaid = warnings => warnings.filter(text => !SAID_BETTER.test(text));
// The waiting thesis alone never explains a short list that still has room for other courses.
const ONLY_THESIS = /^(Phương án có .* Lý do: khóa luận [\w, ]+ chưa được xếp trong kỳ này|This plan has .* because the graduation thesis [\w, ]+ is not scheduled this term)\.$/;
function creditLines(ctx, warnings) {
  const explained = ['finished', 'thesis', 'only_thesis'].includes(shortReason(creditFacts(ctx)));
  return {note: creditNote(ctx), warnings: explained ? withoutSaid(warnings) : warnings.filter(text => !ONLY_THESIS.test(text))};
}

function noMatchNote(ctx) {
  const list = listOf(ctx);
  if (!list.length || !hasChoice(ctx)) return '';
  const none = ctx.options
    ? list.every(course => { const fit = matched(course, ctx); return !fit.topics.length && !fit.orientation; })
    : list.every(course => course.fits_direction === false);
  return none ? say(ctx, 'Chưa có môn nào trong danh sách khớp với chủ đề hoặc kiểu học bạn chọn.',
    'No course in the list matches the topics or way of studying you chose.') : '';
}

function alertLines(ctx, alerts) {
  return (alerts || []).map(alert => {
    const affected = names(ctx, alert.affected || []);
    const root = (english(ctx) && alert.root_name_en) || alert.root_name || alert.root_code;
    return say(ctx, `${root} chưa đăng ký được theo dữ liệu chương trình${affected ? `, ảnh hưởng tới ${affected}` : ''}. Hãy hỏi Khoa.`,
      `${root} cannot be taken under the curriculum data${affected ? `, which affects ${affected}` : ''}. Ask your faculty.`);
  });
}
const emptyLines = (ctx, empty) => listOf(ctx).length ? [] : [empty].flat().filter(item => typeof item === 'string');

// An unanswered studying question is not the same as "I take no course".
function studyingNote(ctx) {
  return Array.isArray(ctx.answered) && !ctx.answered.includes('studying') && !studyingOf(ctx).length
    && planner.studyingCandidates(ctx.board).length > 0
    ? say(ctx, 'Bạn chưa cho biết các môn đang học, nên danh sách có thể có môn trùng.',
      'You have not told me which courses you are taking, so the list may repeat some of them.') : '';
}

export function firstMessage(ctx, {warnings = [], alerts = [], empty = []} = {}) {
  const credit = creditLines(ctx, warnings);
  const quiet = [...emptyLines(ctx, empty).slice(0, 2), credit.note, noMatchNote(ctx),
    ...[...credit.warnings, ...alertLines(ctx, alerts)].slice(0, 5), studyingNote(ctx)];
  if (listOf(ctx).length) return reasoned(ctx, 'first', {}, {quiet});
  return bot(say(ctx, 'Tôi chưa chọn được môn nào cho kỳ tới.', 'I could not pick any course for next term.'), {quiet});
}

// Required courses that left the list and are still ahead of the student.
function pushedOut(ctx, before) {
  const rows = rowsOf(ctx);
  return planner.listDiff(before, listOf(ctx)).removed
    .filter(course => isRequired(course) && rows.has(course.code) && !studyingOf(ctx).includes(course.code));
}

// Why the list was worked out again, when the student changed one of the choices.
export function changeReason(ctx, before, studyingChanged) {
  const now = settingsOf(ctx), differs = name => JSON.stringify(now[name]) !== JSON.stringify(before[name]);
  if (now.light && !before.light) return say(ctx, 'Bạn muốn một kỳ nhẹ nhàng nên tôi giữ danh sách ngắn thôi.', 'You want a lighter term, so I kept the list short.');
  if (differs('path') || differs('track')) return say(ctx, 'Bạn đổi hướng ra trường nên những môn cần học cũng khác đi.', 'You changed how you will graduate, so the courses you need are different.');
  // A light term also ends when the student simply asks for more credits.
  if (differs('priority') || (differs('light') && !(differs('credits') && now.creditsTouched))) {
    return {graduation: say(ctx, 'Bạn muốn ra trường đúng hạn nên tôi đưa môn bắt buộc lên trước.', 'You want to graduate on time, so required courses now come first.'),
      direction: say(ctx, 'Bạn muốn học sát hướng mình thích nên tôi ưu tiên những môn hợp với bạn.', 'You want to follow your own direction, so courses that suit you now come first.'),
    }[now.priority] || say(ctx, 'Giờ tôi cân nhắc đều các yếu tố, không nghiêng về bên nào.', 'I now weigh everything evenly.');
  }
  if (differs('credits')) {
    return now.credits < before.credits ? say(ctx, 'Bạn muốn học ít tín chỉ hơn nên danh sách phải gọn lại.', 'You want fewer credits, so the list has to be shorter.')
      : say(ctx, 'Bạn muốn học nhiều hơn nên kỳ tới có chỗ cho thêm môn.', 'You want more credits, so there is room for more courses.');
  }
  if (differs('topics') || differs('orientation')) return say(ctx, 'Tôi xem lại danh sách theo sở thích bạn vừa chọn.', 'I went through the list again with the interests you just chose.');
  if (studyingChanged) return say(ctx, 'Các môn bạn đang học thay đổi nên tôi xem lại điều kiện của từng môn.', 'The courses you are taking changed, so I checked the conditions of each course again.');
  return '';
}

/* reason: a ready sentence said first (may be ''). */
export function recomputedMessage(ctx, {before = [], reason = '', warnings = [], alerts = [], empty = [], notKept = []} = {}) {
  const {added, removed} = planner.listDiff(before, listOf(ctx));
  const explains = text => notKept.some(course => text.includes(course.code));
  const lost = notKept.length ? [`${say(ctx, 'Không giữ được môn bạn chọn', 'Could not keep your course')}: ${names(ctx, notKept)}.`,
    ...warnings.filter(explains).slice(0, 2)] : [];
  // An unchanged list was explained already: its credit sentences are not said again.
  const unchanged = listOf(ctx).length > 0 && !added.length && !removed.length;
  const others = warnings.filter(text => !explains(text));
  const credit = unchanged ? {note: '', warnings: withoutSaid(others)} : creditLines(ctx, others);
  const message = reasoned(ctx, 'recomputed', {added, removed, later: pushedOut(ctx, before)}, {lead: reason,
    quiet: [...emptyLines(ctx, empty).slice(0, 2), ...lost,
      credit.note, noMatchNote(ctx),
      ...[...credit.warnings, ...alertLines(ctx, alerts)].slice(0, 4)],
  });
  // Nothing moved, or nothing is left: there is no reason to write about.
  if (!listOf(ctx).length || !(added.length || removed.length)) delete message.reply;
  return message;
}

function assumeNote(ctx, course) {
  const before = needed(ctx, course);
  if (!before.length) return '';
  return isStrict(ctx, course.code)
    ? say(ctx, `Giả định bạn qua ${names(ctx, before)} đang học; nếu trượt thì chưa đăng ký được.`,
      `Assumes you pass ${names(ctx, before)}, taken now; if not, you cannot register for it yet.`)
    : say(ctx, `Thường học sau ${names(ctx, before)}, môn bạn đang học.`,
      `Usually follows ${names(ctx, before)}, which you are taking now.`);
}

// The student changed the list by hand: the prepared sentence already says what changed.
export function swapped(ctx, a, b) {
  const old = asCourse(ctx, a), next = asCourse(ctx, b);
  const short = planner.shortAfterSwap(ctx.board, old, next, {studying: studyingOf(ctx), list: listOf(ctx)});
  return reasoned(ctx, 'swapped', {added: [next], removed: [old], later: isRequired(old) ? [old] : []}, {
    quiet: [short ? say(ctx, `Khác nhóm: sau khi đổi, nhóm “${labelOf(ctx, short)}” vẫn còn thiếu ${short.credits} tín chỉ.`,
      `Another group: after the swap, “${labelOf(ctx, short)}” is still ${creditWord(ctx, short.credits)} short.`) : '', creditNote(ctx, true)],
  });
}

export function dropped(ctx, a) {
  const course = asCourse(ctx, a), later = unlocked(ctx, course), opens = later.length;
  const firm = later.filter(item => isStrict(ctx, item.code));
  const usual = !opens ? ''
    : firm.length === opens ? say(ctx, `Có ${opens} môn khác cần môn này làm tiên quyết.`,
      `${courseWord(ctx, opens)} ${opens > 1 ? 'list' : 'lists'} it as a prerequisite.`)
    : [say(ctx, `Có ${opens} môn khác thường học sau môn này.`,
      `${courseWord(ctx, opens)} usually ${opens > 1 ? 'follow' : 'follows'} it.`),
    firm.length ? say(ctx, `Riêng ${names(ctx, firm)} bắt buộc phải qua môn tiên quyết trước.`,
      `${names(ctx, firm)} can only be taken once the prerequisites are passed.`) : ''].filter(Boolean).join(' ');
  return reasoned(ctx, 'dropped', {removed: [course], later: isRequired(course) ? [course] : []}, {
    quiet: [usual],
  });
}

export function added(ctx, a) {
  return reasoned(ctx, 'added', {added: [asCourse(ctx, a)]}, {quiet: [creditNote(ctx, true)]});
}

export function kept(ctx, a, on) {
  const name = nameOf(ctx, asCourse(ctx, a));
  return bot(on ? say(ctx, `Đã giữ ${name}. Khi tính lại, tôi vẫn để môn này trong danh sách nếu còn đăng ký được.`,
    `Keeping ${name}. When I recalculate, it stays in the list as long as you can still register for it.`)
    : say(ctx, `Đã thôi giữ ${name}.`, `${name} is no longer kept.`));
}

export function undone(ctx) {
  return bot(say(ctx, `Đã hoàn tác. Danh sách trở lại ${sizeText(ctx)}.`, `Undone. The list is back to ${sizeText(ctx)}.`));
}

export function explainAll(ctx) {
  if (!listOf(ctx).length) return bot(say(ctx, 'Danh sách đang trống.', 'The list is empty.'));
  return bot(say(ctx, 'Lý do chọn từng môn:', 'Why each course is here:'),
    {items: listOf(ctx).map(course => ({head: nameOf(ctx, course), text: whyLine(course, ctx)}))});
}

export function explainOne(code, ctx) {
  const listed = listOf(ctx).find(course => course.code === code);
  const course = listed || (!blockerNow(ctx, code) && planner.toCourse(rowsOf(ctx).get(code), ctx.board));
  if (!course) return bot(notListedWhy(code, ctx));
  const text = listed ? `${nameOf(ctx, course)}: ${whyLine(course, ctx)}.` : notListedWhy(code, ctx);
  const ahead = aheadNote(ctx, code);
  // The answer above may already carry the prerequisite sentence.
  return bot(text, {items: whyDetails(course, ctx).filter(line => !(ahead && line === ahead && text.includes(ahead)))
    .map(line => ({text: line}))});
}

export function resumed(ctx) {
  return {who: 'bot', quiet: [say(ctx, `Tiếp tục cuộc trò chuyện trước. Danh sách đang có ${sizeText(ctx)}.`,
    `Picking up our last conversation. The list has ${sizeText(ctx)}.`)], resumed: true, local: true};
}

/* ---------- what the chat is for ---------- */

// Every phrase in quotes is one the server's rules read by themselves (tests/api/test_chat_scope_phrases.py).
const SCOPE = {
  vi: {summary: 'Tôi giúp bạn chọn và chỉnh môn cho kỳ tới. Bạn hỏi tôi được gì?',
    text: 'Tôi gợi ý danh sách môn cho kỳ tới. Bạn có thể nhắn:',
    items: [['Đổi danh sách', '“đổi môn”, “thêm môn” hoặc “bỏ môn”.'],
      ['Chỉnh khối lượng', '“học nhẹ hơn” hoặc “tối đa 16 tín chỉ”.'],
      ['Hỏi lý do', '“vì sao chọn các môn này”, hoặc “vì sao không có” kèm tên môn.'],
      ['Xem về sau', '“các kỳ sau”.']],
    quiet: ['Tôi không đăng ký môn thay bạn, cũng không thay được cố vấn học tập. Hỏi về quy chế hay nội dung môn học, bạn sang Tra cứu thông tin nhé.',
      'Gợi ý dựa trên bảng điểm VNU đã lưu và chương trình đào tạo; tôi chưa biết kỳ tới trường mở môn nào.']},
  en: {summary: 'I help you choose and adjust next term’s courses. What can you ask me?',
    text: 'I suggest a course list for next term. You can type:',
    items: [['Change the list', '“swap a course”, “add a course” or “remove a course”.'],
      ['Set the load', '“a lighter term” or “at most 16 credits”.'],
      ['Ask why', '“explain the list”, or “why is … not there” with the course name.'],
      ['Look ahead', '“later terms”.']],
    quiet: ['I do not register courses for you or replace your academic adviser. For regulations or what a course teaches, go to Lookup.',
      'Suggestions come from your saved VNU transcript and your curriculum; I do not know which courses will be offered next term.']},
};

// Shown by the page only: never stored, so it cannot appear twice or reach the server.
export function scopeMessage(lang) {
  const words = SCOPE[lang] || SCOPE.vi;
  return {who: 'bot', local: true, text: words.text, items: words.items.map(([head, text]) => ({head: `${head}:`, text})),
    quiet: [...words.quiet], link: 'lookup'};
}
export const scopeSummary = lang => (SCOPE[lang] || SCOPE.vi).summary;

const ASKS_SCOPE = [
  /^(ban |bot |tro ly )?(co the )?(lam (duoc )?(nhung )?gi( duoc)?|giup (duoc )?(nhung )?gi( duoc)?)( (cho (toi|minh|em)|vay|the|a|nhi))*$/,
  /^(toi |minh |em )?(hoi|nhan) (duoc )?(nhung )?gi( duoc)?$/,
  /^(help|help me|what can (you|this) do( for me)?|what do you do|how can you help( me)?|what can i ask( you)?)$/,
];
// "What can you do?" is answered by the page itself.
export function asksScope(text) {
  const words = plainText(text).replace(/[^a-z0-9 ]+/g, ' ').replace(/\s+/g, ' ').trim();
  return ASKS_SCOPE.some(pattern => pattern.test(words));
}

/* ---------- what cannot be done ---------- */

// Keep in step with _CEILINGS in app/recommendation/chat_interpreter.py.
const CEILING = /toi da|(?:khong|ko) (?:qua|vuot)|nhieu nhat|duoi|\bmax|at most|(?:no|not) more than|up to|within|under/;
const plainText = text => String(text || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/g, 'd');

// A typed number below the lowest target; nothing is changed. '' when there is no list to speak about.
export function belowMinimum(ctx, value, text) {
  const {min} = rangeOf(ctx), total = planner.totalCredits(listOf(ctx));
  if (!ctx.board || !listOf(ctx).length || !(value >= 1) || !(value < min)) return '';
  const lowest = say(ctx, `Mức thấp nhất tôi chọn được cho một kỳ là ${min} tín chỉ.`,
    `The lowest target I can set for a term is ${min} credits.`);
  const now = say(ctx, `Danh sách đang ${total} tín chỉ`, `The list has ${creditWord(ctx, total)}`);
  if (total > value) {
    return `${lowest} ${total > min
      ? say(ctx, `${now}. Bạn gõ “${min} tín chỉ” để tôi xếp lại, hoặc bỏ bớt môn nhé.`,
        `${now}. Type “${min} credits” and I will plan it again, or remove a course.`)
      : say(ctx, `${now}. Muốn ít hơn, bạn bỏ bớt một môn nhé.`, `${now}. Remove a course if you want fewer.`)}`;
  }
  return CEILING.test(plainText(text))
    ? say(ctx, `${now}, không vượt mức ${value} bạn đưa ra, nên tôi giữ nguyên.`,
      `${now}, within the limit of ${value} you gave, so I left it as it is.`)
    : `${lowest} ${say(ctx, `${now}, tôi giữ nguyên.`, `${now}, so I left it as it is.`)}`;
}

// Why "Add a course" has nothing to offer, said only when the board proves it; '' when it cannot.
export function noAddReason(ctx) {
  const {board} = ctx, studying = studyingOf(ctx), list = listOf(ctx);
  if (!Array.isArray(board?.courses?.eligible) || !Array.isArray(board.courses.blocked) || board.can_plan === false) return '';
  const left = creditsLeft(board, studying);
  if (!Number.isFinite(left) || requiredLeft(board, studying) === null) return '';
  const rows = rowsOf(ctx), listed = new Set(list.map(course => course.code));
  const counted = row => row.counted_in_total !== false
    && !array(row.reasons).some(reason => ['track_mismatch', 'graduation_path_mismatch'].includes(reason?.kind));
  const chosen = settingsOf(ctx).path || board.progress?.selected_graduation_path_id;
  const paths = array(board.selections?.paths);
  if (!chosen && paths.length && [...rows.values()].some(row => row.requirement_type === 'graduation')) return '';
  const pathCodes = new Set(array(paths.find(path => path?.id === chosen)?.course_codes));
  const taken = [...studying, ...listed];
  const shortGroup = group => Number.isFinite(group?.required_credits) && group.required_credits - group.earned_credits
    - planner.listedInGroup(board, group.id, taken.filter(code => rows.has(code)).map(code => ({code}))) > 0;
  const open = [...rows.values()].filter(row => counted(row) && !studying.includes(row.code) && !listed.has(row.code));
  const needed = open.filter(row => row.requirement_type === 'required' || pathCodes.has(row.code)
    || (row.requirement_type === 'elective' && array(row.groups).some(shortGroup)));
  // What is still to plan beyond the list.
  const beyond = left - list.reduce((sum, course) => sum + (rows.get(course.code)?.counted_in_total === false ? 0 : course.credits), 0);
  const thesis = thesisPlan(board, studying, chosen);
  const waiting = thesis?.held && !listed.has(thesis.code) && left - beyond >= thesis.rest ? thesis : null;
  const others = needed.filter(row => row.code !== waiting?.code);

  if (!others.length) {
    if (waiting && beyond <= waiting.credits) {
      return say(ctx, `Ngoài những môn đã có, bạn chỉ còn khóa luận ${waiting.credits} tín chỉ, để riêng một kỳ cuối, nên tôi không còn môn nào để thêm.`,
        `Apart from what you already have, only the thesis of ${creditWord(ctx, waiting.credits)} is left, and it takes a last term of its own, so I have no course to add.`);
    }
    if (beyond > 0) return '';
    const onlyThesis = list.length === 1 && list[0].code === thesis?.code && left <= list[0].credits;
    if (onlyThesis) {
      return say(ctx, 'Bạn chỉ còn khóa luận, môn này đã có trong danh sách và chiếm riêng kỳ tới, nên không còn gì để thêm.',
        'Only the thesis is left; it is already in the list and takes next term by itself, so there is nothing to add.');
    }
    return studying.length
      ? say(ctx, 'Tính cả môn đã học, môn đang học và danh sách này, bạn đã đủ môn bắt buộc, nhóm tự chọn và tín chỉ, nên không cần thêm môn nào.',
        'Counting what you have completed, what you are taking now and this list, your required courses, elective groups and credits are covered, so there is nothing to add.')
      : say(ctx, 'Tính cả môn đã học và danh sách này, bạn đã đủ môn bắt buộc, nhóm tự chọn và tín chỉ, nên không cần thêm môn nào.',
        'Counting what you have completed and this list, your required courses, elective groups and credits are covered, so there is nothing to add.');
  }

  const {max} = rangeOf(ctx), total = planner.totalCredits(list);
  const state = row => ({row, blocker: planner.addBlocker(board, row.code, {studying, others: [...listed]}),
    unmet: planner.unmetClauses(board, row.code, studying).length > 0});
  const states = others.map(state);
  // A course outside the needed ones that could still be proposed leaves the reason unproven.
  const spare = open.some(row => !others.includes(row) && row.code !== waiting?.code && !array(row.groups).length
    && !state(row).unmet && !state(row).blocker);
  if (spare || states.some(item => item.blocker === 'group_full' || item.blocker === 'done')) return '';
  const free = states.filter(item => !item.blocker && !item.unmet);
  if (free.length) {
    if (free.some(item => total + item.row.credits <= max)) return '';
    return say(ctx, `Các môn còn học được đều làm danh sách vượt ${max} tín chỉ. Bạn bỏ bớt một môn rồi thêm lại nhé.`,
      `Every course still open to you would take the list over ${max} credits. Remove a course first, then add again.`);
  }
  const needsFirst = states.some(item => item.unmet || item.blocker === 'prerequisite');
  const closed = states.some(item => !item.unmet && item.blocker === 'unavailable');
  const which = someNames(ctx, states.map(item => item.row));
  const why = needsFirst && closed
    ? say(ctx, 'cần học môn tiên quyết trước hoặc hiện chưa đăng ký được', 'need prerequisites first or cannot be registered now')
    : needsFirst ? say(ctx, 'cần học môn tiên quyết trước', 'need prerequisites first')
      : say(ctx, 'hiện chưa đăng ký được theo dữ liệu chương trình', 'cannot be registered now according to the curriculum data');
  // Only an internship insists on its prerequisites, so a course that merely comes early can be added by name.
  const early = states.some(item => !item.blocker && item.unmet && total + item.row.credits <= max)
    ? say(ctx, ' Nếu vẫn muốn học trước, bạn gõ “thêm” cùng tên môn nhé.', ' If you still want one early, type “add” and its name.') : '';
  return say(ctx, `Các môn bạn còn thiếu (${which}) ${why}, nên tôi chưa thêm được.`,
    `The courses you still need (${which}) ${why}, so I cannot add them.`) + early;
}

/* ---------- live list ---------- */

// blockerOf(course): why the list could not be saved with this course, or null.
export function cardView(ctx, blockerOf) {
  const own = ctx.own || [];
  return {
    title: say(ctx, 'Danh sách kỳ tới', 'Next term’s list'),
    total: dockSummary(ctx),
    empty: listOf(ctx).length ? '' : say(ctx, 'Danh sách đang trống.', 'The list is empty.'),
    rows: listOf(ctx).map(course => ({
      code: course.code,
      name: nameOf(ctx, course),
      meta: `${course.code} · ${creditWord(ctx, course.credits)}`,
      why: whyLine(course, ctx),
      kept: own.includes(course.code),
      warn: [assumeNote(ctx, course), aheadNote(ctx, course.code), blockerOf?.(course)
        ? say(ctx, 'Hiện chưa lưu được môn này. Hãy bỏ hoặc đổi môn khác.', 'This course cannot be saved now. Remove or swap it.')
        : ''].filter(Boolean).join(' '),
    })),
  };
}
