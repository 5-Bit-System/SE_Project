/* "Gợi ý kỳ tới" as a conversation. The scoring on the server picks the courses; this file runs the
   conversation: it asks, reads the answer, requests a list and keeps the chat in the student's account.
   Wording and pure rules are in recommendation-chat-model.mjs, the DOM in recommendation-chat-view.mjs.
   The previous wizard stays available with ?planner=old. */
import {defaultTerm} from './recommendation-model.mjs';
import * as plan from './recommendation-planner-model.mjs';
import * as chat from './recommendation-chat-model.mjs';
import {choicesView} from './recommendation-chat-choices.mjs';
import {creditFrameNote, inviteFill, LIGHT_TERM_CREDITS, pickInvite, proposalMax} from './recommendation-chat-credits.mjs';
import {answersView, knownFacts, stepsView} from './recommendation-chat-guide.mjs';
import * as ahead from './recommendation-chat-roadmap.mjs';
import {createView} from './recommendation-chat-view.mjs';

const host = document.getElementById('recommendation-planner');
const tools = document.getElementById('academic-plan-tools');
const CHAT = '/me/recommendation-chat';
const SAVE_DELAY = 600, SAVE_RETRY = 15000, SLOW = 60000, AHEAD_DELAY = 400, REPLY_TIME = 14000;

// ?planner=old keeps the previous wizard for this browser tab.
function optedIn() {
  const choice = new URLSearchParams(location.search).get('planner');
  try {
    if (choice === 'old') sessionStorage.setItem('rec-planner', 'old');
    if (choice === 'new') sessionStorage.removeItem('rec-planner');
    return choice === 'new' || (choice !== 'old' && sessionStorage.getItem('rec-planner') !== 'old');
  } catch { return choice !== 'old'; }
}

const english = () => window.workspaceI18n?.language === 'en';
const lang = () => english() ? 'en' : 'vi';
const copy = (vi, en) => english() ? en : vi;
const nameOf = course => (english() && course.name_en) || course.name || course.code;
const termName = ({year, semester}) => copy(`Học kỳ ${semester}, ${year}–${year + 1}`, `Semester ${semester}, ${year}–${year + 1}`);

const blank = account => ({
  account, term: defaultTerm(), data: chat.freshState(),
  // How far the page is: the stored chat ('' | loading | ready | failed), then the academic data, then the start.
  loaded: '', stored: false, program: '', told: '', version: null, board: null, options: null, optionsKey: '', started: false,
  preparing: false, again: false, boardKey: '', ensured: '', failedRevision: '', take: null,
  // What is on screen besides the messages.
  open: null, notice: '', chips: 'default', gap: 0, offer: '', busy: '', error: null, together: new Set(), studyingChanged: false,
  // The question to return to after an earlier answer was changed, the ones already put to the student,
  // and the terms after the next one.
  resume: '', seen: new Set(), calm: false, hidden: 0, telling: null, road: {key: '', state: 'none', data: null, done: null},
  // Writing the chat, and saving the plan.
  dirty: false, writing: false, writeFailed: false, uncertain: false, overwrite: false, savedSeen: false, savedGone: false,
});
let state = blank(''), live = {}, view, epoch = 0, keys = 0, writeTimer;

const data = () => state.data;
const ctx = (over = {}) => ({board: state.board, settings: data().settings, studying: data().studying,
  list: data().list, own: data().own, removed: data().removed, answered: data().answered, options: state.options, messages: data().messages, lang: lang(), ...over});
const range = () => plan.creditRange(state.board?.progress?.total?.required_credits);
const listed = code => data().list.find(course => course.code === code);
const courseByCode = code => listed(code) || plan.toCourse(plan.boardRows(state.board).get(code), state.board)
  || (state.board?.courses?.completed || []).find(course => course.code === code) || {code, name: code, credits: 0};

function gpaFacts() {
  const snapshot = window.workspaceGpa?.snapshot?.() || {};
  const read = value => {
    const number = value === null || value === undefined || value === '' ? NaN : Number(String(value).replace(',', '.'));
    return Number.isFinite(number) && number >= 0 && number <= 4 ? number : null;
  };
  return {threshold: read(snapshot.thesisMinGpa4) || 2.7,
    current: read(snapshot.currentGpa4) ?? read(live.summary?.gpa4)};
}
const student = () => ({removed: data().removed, cohort: live.profile?.cohort, thesisMinGpa4: gpaFacts().threshold});

/* ---------- requests ---------- */

async function request(url, {method = 'GET', body, timeout = SLOW, keepalive = false} = {}) {
  const response = await fetch(url, {method, keepalive, signal: AbortSignal.timeout(timeout), credentials: 'same-origin', cache: 'no-store',
    headers: {...(body ? {'Content-Type': 'application/json'} : {}),
      ...(method !== 'GET' ? {'X-CSRF-Token': window.systemAuth?.csrf || ''} : {})},
    body: body ? JSON.stringify(body) : undefined});
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 401) document.dispatchEvent(new Event('workspace:session-expired'));
    const code = typeof result.detail === 'string' ? result.detail : result.detail?.code || 'request_failed';
    throw Object.assign(new Error(code), {status: response.status});
  }
  return result;
}

// An administrator can turn this module off; checking the network would not help then.
const switchedOff = failure => failure?.message === 'recommendation_disabled';
const offText = () => copy('Gợi ý môn học đang tạm tắt để bảo trì. Các chức năng khác vẫn dùng bình thường.',
  'Course suggestions are paused for maintenance. Other features still work.');

function errorText(failure) {
  if (failure?.clarification) return failure.clarification;
  if (switchedOff(failure)) return offText();
  if (failure?.status === 401) return copy('Phiên đăng nhập đã hết. Đăng nhập lại để tiếp tục.', 'Your session expired. Sign in again.');
  if (failure?.message === 'academic_context_not_ready') return copy('Dữ liệu học vụ chưa đủ xác minh để gợi ý. Mở Phương án đã lưu để xem phần cần kiểm tra.', 'Your academic data needs review before suggestions can be made.');
  if (failure?.status === 409) return copy('Bảng điểm hoặc chương trình vừa thay đổi.', 'Your transcript or curriculum just changed.');
  if (failure?.status === 403) return copy('Chưa xác minh được phiên. Tải lại trang rồi thử lại.', 'The session could not be verified. Reload the page.');
  if (failure?.status === 429) return copy('Hệ thống đang bận. Thử lại sau ít phút.', 'The system is busy. Try again shortly.');
  if (failure?.status === 422) return copy('Lựa chọn này chưa tính được. Đổi số tín chỉ hoặc ưu tiên rồi thử lại.', 'These choices could not be used. Change them and try again.');
  if (!failure?.status) return copy('Không kết nối được máy chủ.', 'Could not reach the server.');
  return copy('Chưa tính được danh sách. Các lựa chọn của bạn vẫn được giữ.', 'The list could not be worked out. Your choices are kept.');
}

/* ---------- the shared academic data (course-status.js owns it) ---------- */

// Remember what this page asked for, so a change made elsewhere can be told apart.
function sendBoard({credits, track, path}) {
  state.boardKey = `${track}|${path}`;
  return window.workspacePlanning.configure({credits, trackId: track, pathId: path, ownList: true});
}
// configure() may resolve while a newer board load is still running; wait for that one.
async function configuredBoard(settings) {
  let snapshot = await sendBoard(settings);
  while (snapshot.loading) {
    await new Promise(resolve => document.addEventListener('workspace:planning-state', resolve, {once: true}));
    snapshot = window.workspacePlanning.snapshot();
  }
  if (snapshot.failed || !snapshot.board?.program_id) throw new Error('board_unavailable');
  return snapshot.board;
}
// The board only reloads when its inputs change, so change the budget and change it back.
async function reloadBoard() {
  const {settings} = data();
  try {
    await sendBoard({...settings, credits: settings.credits === 30 ? 29 : settings.credits + 1});
    await sendBoard(settings);
  } catch { /* The load state is shown by the next snapshot. */ }
}

const trackMissing = (settings = data().settings, board = state.board) => Boolean(board?.selections?.track_required && !settings.track);

// The same settings with a curriculum track and a graduation option that exist on this board.
function settle(settings, board) {
  const tracks = board.selections?.tracks || [];
  let {track, path} = settings;
  if (!board.selections?.track_required) track = live.track || '';
  else if (!tracks.some(item => item.id === track)) {
    track = tracks.some(item => item.id === live.track) ? live.track : tracks.length === 1 ? tracks[0].id : '';
  }
  const paths = plan.pathsFor(board, track);
  if (!paths.some(item => item.id === path)) {
    path = paths.some(item => item.id === live.path) ? live.path
      : plan.recommendedPath(paths, gpaFacts().current, gpaFacts().threshold);
  }
  const limits = plan.creditRange(board.progress?.total?.required_credits);
  const credits = Math.min(limits.max, Math.max(limits.min, settings.credits));
  return {...settings, track, path, credits};
}

// Which topics and ways of studying the program's courses belong to. Without it those questions are left out.
async function loadOptions(board) {
  const codes = [...plan.boardRows(board).keys()].slice(0, 200);
  const {track, path} = data().settings;
  const key = JSON.stringify([board.program_id, track, path, codes]);
  if (state.optionsKey === key) return;
  const run = epoch;
  let options = null;
  if (codes.length) {
    try {
      options = await request(`${CHAT}/options`, {method: 'POST', timeout: 20000, body: {program_id: board.program_id,
        selected_track_id: track || null, selected_graduation_path_id: path || null, course_codes: codes}});
    } catch { /* Asked again on the next visit. */ }
  }
  if (run === epoch) { state.options = options; state.optionsKey = options ? key : ''; }
}

/* ---------- the stored conversation ---------- */

const termQuery = () => new URLSearchParams({academic_year_start: state.term.year, semester: state.term.semester});

async function loadChat() {
  const run = epoch;
  state.loaded = 'loading';
  render();
  try {
    const {chat: found} = await request(`${CHAT}?${termQuery()}`);
    if (run !== epoch) return;
    state.version = found?.version ?? null;
    const stored = found && chat.readState(found.state);
    state.stored = Boolean(stored);
    state.program = found?.program_id || '';
    state.data = stored || chat.freshState();
    state.hidden = chat.leadingAnswers(state.data.messages);
    state.loaded = 'ready';
  } catch (failure) {
    if (run === epoch) Object.assign(state, {loaded: 'failed', off: switchedOff(failure)});
  }
}

function persist() {
  if (!state.started || state.loaded !== 'ready') return;
  state.dirty = true;
  clearTimeout(writeTimer);
  writeTimer = setTimeout(write, SAVE_DELAY);
}

async function write({leaving = false} = {}) {
  const mine = state, run = epoch;
  if (!mine.dirty || mine.writing || mine.loaded !== 'ready' || !mine.board) return;
  clearTimeout(writeTimer);
  const body = {academic_year_start: mine.term.year, semester: mine.term.semester, program_id: mine.board.program_id,
    state: chat.packState(mine.data), expected_version: mine.version};
  // Browsers refuse a larger body for a request that outlives the page.
  if (leaving && JSON.stringify(body).length > 60000) leaving = false;
  mine.writing = true; mine.dirty = false;
  try {
    const {version} = await request(CHAT, {method: 'PUT', body, timeout: 20000, keepalive: leaving});
    mine.version = version; mine.writeFailed = false;
  } catch (failure) {
    if (run !== epoch) return;
    if (failure.message === 'recommendation_chat_conflict') { mine.writing = false; await takeNewer(); return; }
    mine.dirty = true;
    if (!mine.writeFailed) {
      mine.writeFailed = true;
      say({who: 'bot', local: true, quiet: [copy('Chưa lưu được cuộc trò chuyện lên máy chủ. Bạn vẫn dùng tiếp được, tôi sẽ thử lại.',
        'The conversation could not be stored yet. You can go on; I will try again.')]});
      render();
    }
  } finally { mine.writing = false; }
  if (run !== epoch) return;
  if (mine.dirty) { clearTimeout(writeTimer); writeTimer = setTimeout(write, mine.writeFailed ? SAVE_RETRY : SAVE_DELAY); }
}

// Another tab or machine wrote after us: show its conversation instead of overwriting it.
async function takeNewer() {
  const {account} = state;
  reset(account);
  await loadChat();
  if (state.account !== account) return;
  if (state.loaded === 'ready') {
    state.told = state.stored ? copy('Cuộc trò chuyện vừa được cập nhật ở nơi khác, đây là bản mới nhất.', 'This conversation was just updated elsewhere; this is the latest version.')
      : copy('Cuộc trò chuyện này đã được làm mới ở nơi khác.', 'This conversation was started over elsewhere.');
  }
  sync();
}

function reset(account) {
  epoch++;
  clearTimeout(writeTimer);
  state = blank(account);
}

async function startOver() {
  if (state.busy) return;
  const run = epoch;
  state.busy = copy('Đang làm mới…', 'Starting over…'); state.error = null;
  render();
  try {
    await request(`${CHAT}?${termQuery()}`, {method: 'DELETE', timeout: 20000});
  } catch (failure) {
    if (run !== epoch) return;
    state.busy = '';
    say({who: 'bot', local: true, text: `${copy('Chưa làm mới được, cuộc trò chuyện vẫn còn.', 'Could not start over; the conversation is still here.')} ${failure?.status ? '' : errorText(failure)}`.trim()});
    settled();
    return;
  }
  if (run !== epoch) return;
  const {account, board, options, optionsKey, boardKey} = state;
  reset(account);
  Object.assign(state, {loaded: 'ready', board, options, optionsKey, boardKey});
  prepare();
}

/* ---------- getting ready ---------- */

async function prepare() {
  const mine = state;
  if (mine.preparing) { mine.again = true; return; }
  mine.preparing = true;
  try { await getReady(); } finally { mine.preparing = false; }
  if (mine === state && mine.again) { mine.again = false; prepare(); }
}

async function getReady() {
  const run = epoch, mine = state;
  if (!mine.account || document.documentElement.dataset.view !== 'tab-recommend') return;
  if (!mine.loaded) { await loadChat(); if (run !== epoch) return; }
  const ready = () => run === epoch && mine.loaded === 'ready' && !mine.busy
    && live.board?.courses && !live.loading && !live.failed && !plan.planningBlocked(live.board);
  if (!ready()) { if (run === epoch) render(); return; }
  if (!mine.started && mine.stored && mine.program !== live.board.program_id) {
    mine.data = chat.freshState(); mine.stored = false;
    mine.notice = copy('Chương trình học của bạn đã đổi, nên tôi hỏi lại từ đầu.', 'Your programme changed, so I am asking again from the start.');
  }
  // Take over the board once it was loaded with this conversation's track and graduation option.
  const board = live.board, settings = mine.data.settings = settle(mine.data.settings, board);
  if ((live.track || '') !== settings.track || (live.path || '') !== settings.path) {
    const key = `${settings.track}|${settings.path}|${board.context_revision}`;
    if (mine.ensured !== key) {
      mine.ensured = key;
      render();
      await sendBoard(settings).catch(() => {});
      return; // The board's own event brings us back here.
    }
  } else { mine.boardKey = `${settings.track}|${settings.path}`; mine.ensured = ''; }
  mine.board = board;
  await loadOptions(board);
  if (!ready() || live.board !== board) { if (run === epoch) { mine.again ||= run === epoch && live.board !== board; render(); } return; }
  if (!mine.started) {
    // The saved plan of the running term ticks its courses, so wait for the plans.
    if (!mine.stored && live.plansLoading) { render(); return; }
    begin();
  }
  if (mine.data.stage === 'chat' && mine.data.revision !== basisOf(board) && mine.failedRevision !== basisOf(board)) {
    recompute({}, {reason: copy('Dữ liệu học vụ của bạn vừa thay đổi.', 'Your academic data just changed.')});
    return;
  }
  render();
}

function begin() {
  const now = data();
  state.started = true;
  if (state.told) { state.notice = state.told; state.told = ''; }
  if (now.stage === 'chat') {
    if (state.notice) say({who: 'bot', local: true, quiet: [state.notice]});
    say(chat.resumed(ctx()));
    state.notice = '';
    settled({store: false});
    return;
  }
  const order = chat.questionOrder(ctx());
  state.seen = new Set(now.answered);
  if (!order.length) { finishIntro(); return; }
  ask(order.includes(now.step) ? now.step : order[0]);
  if (state.take) { const detail = state.take; state.take = null; takeOver(detail); }
}

/* ---------- messages and the live list ---------- */

function say(message) {
  const now = data();
  if (message.edit) now.messages = now.messages.map(item => item.edit === message.edit ? {...item, edit: undefined} : item);
  now.messages.push(message);
  return message;
}
// The list leaves a one-line trace behind and moves under the newest message.
function sayWithList(message, trace) {
  data().messages = data().messages.map(item => item.card ? {...item, card: undefined, line: trace} : item);
  tell({...message, card: true});
}
// The new list is on screen at once, with prepared words kept behind it. The model's version of them takes their
// place when it arrives and has passed the server's check: one request per change, none when a stored chat opens.
function tell({reply, ...message}) {
  if (!reply) { say(message); return; }
  const mine = state, {track, path} = data().settings, next = {token: ++keys, lead: reply.lead, done: null};
  say({...message, token: next.token});
  mine.telling = next;
  next.done = request(`${CHAT}/reply`, {method: 'POST', timeout: REPLY_TIME, body: {program_id: mine.board.program_id,
    selected_track_id: track || null, selected_graduation_path_id: path || null, language: lang(), ...reply.facts}})
    .then(({text}) => text, () => null).then(text => {
      if (state !== mine || mine.telling !== next) return;
      mine.telling = null;
      if (typeof text === 'string' && text) {
        data().messages = data().messages.map(item => item.token === next.token
          ? {...item, text: [reply.lead, text].filter(Boolean).join('\n\n')} : item);
        persist();
      }
      render();
    });
}
function messagesView() {
  const {telling, hidden} = state;
  return data().messages.slice(hidden).map(item => telling && item.token === telling.token
    ? {...item, writing: {lead: telling.lead, label: copy('Đang viết lý do…', 'Writing the reasons…')}} : item);
}
const taken = label => { const now = data(); return {label, settings: {...now.settings}, studying: [...now.studying],
  list: [...now.list], own: [...now.own], removed: [...now.removed], revision: now.revision}; };
function change(trace, apply) {
  const now = data();
  now.history = [...now.history, taken(trace)].slice(-10);
  apply(now);
}

// Every step ends here: go back to a question that is still open, show the page, store the chat.
function settled({store = true, chips = 'default'} = {}) {
  state.chips = chips;
  if (data().stage === 'chat' && data().step && !state.open && !state.busy && !state.error) ask(data().step);
  if (!state.busy) lookAhead();
  render();
  if (store) persist();
  if (state.busy) return;
  if (state.take) { const detail = state.take; state.take = null; takeOver(detail); }
  if (!state.error) prepare();
}

// What the list was made from. The context revision also changes with every sign-in, plan_basis only with the data.
function basisOf(board) { return board?.plan_basis || board?.context_revision || ''; }

// One piece of work at a time; a failure keeps everything as it was and can be tried again.
async function work(label, run, chips) {
  const started = epoch;
  state.busy = label; state.error = null;
  render();
  let next;
  try { next = await run(() => started === epoch); }
  catch (failure) {
    if (started !== epoch) return;
    state.error = {text: errorText(failure), conflict: failure?.status === 409, again: () => work(label, run, chips)};
    state.failedRevision = basisOf(live.board);
  }
  if (started !== epoch) return;
  state.busy = '';
  settled({chips: next?.chips || chips});
  next?.after?.();
}

async function retry() {
  if (state.busy) return;
  const {error} = state;
  state.error = null; state.failedRevision = ''; state.ensured = '';
  if (state.loaded === 'failed') { state.loaded = ''; prepare(); return; }
  if (error?.conflict || live.failed) {
    state.busy = copy('Đang tải lại dữ liệu…', 'Reloading your data…');
    render();
    const run = epoch;
    await reloadBoard();
    if (run !== epoch) return;
    state.busy = '';
  }
  if (error?.again) error.again(); else sync();
}

/* ---------- the list ---------- */

async function compute({settings, studying, own}) {
  const board = await configuredBoard(settings);
  if (!board.courses || plan.planningBlocked(board)) throw new Error('academic_context_not_ready');
  settings = settle(settings, board);
  const query = new URLSearchParams({program_id: board.program_id});
  if (settings.track) query.set('selected_track_id', settings.track);
  if (settings.path) query.set('selected_graduation_path_id', settings.path);
  const academic = await request(`/me/academic-context?${query}`);
  if (academic.status !== 'ready') throw new Error('academic_context_not_ready');
  if (academic.revision !== board.context_revision) throw Object.assign(new Error('context_changed'), {status: 409});
  const at = ctx({board, settings, studying, own});
  const response = await request('/me/recommendations/variants', {method: 'POST', body: chat.listPayload(at, student())});
  if (response.context_revision && response.context_revision !== academic.revision) {
    throw Object.assign(new Error('context_changed'), {status: 409});
  }
  const result = response.variants?.[settings.priority];
  const questions = [response, result].find(item => item?.intent?.status === 'needs_clarification')?.intent.questions;
  if (questions) throw Object.assign(new Error('needs_clarification'), {clarification: questions.join(' ')});
  if (!result || result.error || result.status === 'error') {
    throw Object.assign(new Error(result?.error || 'request_failed'), {status: result?.status_code || 500});
  }
  return {...chat.acceptList(result, at, {removed: data().removed, studyingUsed: response.in_progress_course_codes || studying}),
    board, settings, revision: basisOf(board)};
}

function recompute(patch, {reason = ''} = {}) {
  return work(copy('Đang tính lại…', 'Working it out…'), async current => {
    const now = data();
    const settings = {...now.settings, ...patch.settings}, studying = patch.studying || now.studying;
    const own = now.own.filter(code => !studying.includes(code));
    const got = await compute({settings, studying, own});
    if (!current()) return;
    const settingsBefore = now.settings;
    const before = now.list, notKept = own.filter(code => !got.list.some(course => course.code === code)).map(courseByCode);
    const {added, removed} = plan.listDiff(before, got.list);
    const trace = copy('Đã tính lại danh sách', 'List worked out again');
    // The revision also follows the track and graduation option, so only a change under the same ones means new data.
    // Steps taken on other data cannot be undone; one across options is checked again once its board is back.
    const moved = now.settings.track !== got.settings.track || now.settings.path !== got.settings.path;
    if (!moved && now.revision !== got.revision) now.history = [];
    else if (moved || added.length || removed.length) now.history = [...now.history, taken(trace)].slice(-10);
    state.board = got.board;
    Object.assign(now, {settings: got.settings, studying, list: got.list, revision: got.revision,
      own: own.filter(code => got.list.some(course => course.code === code))});
    if (now.draft) now.draft = {...now.draft, ...patch.settings};
    const message = chat.recomputedMessage(ctx(), {before, reason: reason || (added.length || removed.length || !got.list.length
      ? chat.changeReason(ctx(), settingsBefore, Boolean(patch.studying)) : ''), warnings: got.warnings, alerts: got.alerts, empty: got.empty, notKept});
    if (added.length || removed.length) sayWithList(message, trace); else tell(message);
    if (patch.settings && 'credits' in patch.settings && now.settings.credits !== settingsBefore.credits) return {after: invite};
    return undefined;
  });
}

function finishIntro() {
  if (trackMissing()) { ask('track'); render(); return; }
  state.open = null;
  work(copy('Đang chọn môn cho bạn…', 'Choosing your courses…'), async current => {
    const now = data();
    const got = await compute({settings: now.settings, studying: now.studying, own: []});
    if (!current()) return;
    state.board = got.board; state.notice = '';
    Object.assign(now, {stage: 'chat', step: '', settings: got.settings, list: got.list, revision: got.revision, own: [], history: [], messages: []});
    state.hidden = 0;
    tell({...chat.firstMessage(ctx(), {warnings: got.warnings, alerts: got.alerts, empty: got.empty}), card: true});
    return {after: invite};
  });
}

// The chosen number is a maximum, so a required course may stay out. Say which one a few credits more would allow.
// The list is on screen already; if the student has gone on meanwhile, the invitation is dropped.
async function invite() {
  const run = epoch, mine = state, now = data(), said = now.messages.length;
  const current = () => run === epoch && mine === state && data() === now && now.messages.length === said && !mine.busy && !mine.open && !mine.error;
  const {list, settings} = now, total = plan.totalCredits(list), max = proposalMax(range(), settings.credits);
  const fill = inviteFill({total, max, light: settings.light});
  if (!fill || !current()) return;
  let found;
  try { found = await alternatives({fill}, Math.min(max, total + fill)); } catch { return; }
  await mine.telling?.done;   // it follows the reasons, so it waits until they are written
  if (!current()) return;
  const codes = list.map(course => course.code);
  const course = pickInvite(found.filter(item => allowed(item.code, codes)), {total, max, listed: codes});
  if (!course) return;
  state.offer = course.code;
  say(chat.invitation(ctx(), course, total + course.credits));
  state.calm = true;
  settled({chips: 'invited'});
}

/* ---------- the terms after the next one ---------- */

// An estimate for the list on screen. It never holds up the conversation and is not stored.
function lookAhead({again = false} = {}) {
  const mine = state, now = data();
  let body = null;
  if (now.stage === 'chat' && mine.board?.courses && now.list.length) {
    try { body = ahead.roadmapPayload(chat.listPayload(ctx(), student()), {list: now.list, term: mine.term, settings: now.settings, max: proposalMax(range(), now.settings.credits)}); } catch { /* No estimate for this state. */ }
  }
  // New academic data can change the later terms even when the list stays the same.
  const key = body ? `${basisOf(mine.board)}|${ahead.roadmapKey(body)}` : '';
  if (key === mine.road.key && !again) return mine.road.done;
  const next = mine.road = {key, state: body ? 'loading' : 'none', data: null, conflict: false, done: null};
  if (!body) return null;
  const latest = () => state === mine && mine.road === next;
  next.done = new Promise(resolve => setTimeout(resolve, AHEAD_DELAY)).then(async () => {
    if (!latest()) return;
    try {
      next.data = ahead.readRoadmap(await request(`${CHAT}/roadmap`, {method: 'POST', body}));
      next.state = next.data ? 'ready' : 'failed';
    } catch (failure) { next.state = 'failed'; next.conflict = failure?.status === 409; }
    if (latest()) render();
  });
  return next.done;
}

async function retryAhead() {
  if (state.busy) return;
  const run = epoch;
  if (state.road.conflict) await reloadBoard();
  if (run !== epoch) return;
  if (live.board?.program_id && !live.loading) state.board = live.board;
  lookAhead({again: true});
  render();
}

function tellAhead() {
  const answerNow = () => say(ahead.roadmapMessage({state: state.road.state, data: state.road.data, lang: lang()}));
  if (!data().list.length) { plain(copy('Danh sách kỳ tới đang trống, nên tôi chưa tính được các kỳ sau.', 'Next term’s list is empty, so I cannot work out the later terms.')); return; }
  lookAhead({again: state.road.state === 'failed'});
  if (state.road.state === 'ready') { answerNow(); view.revealRoad(); settled(); return; }
  work(copy('Đang tính các kỳ sau…', 'Working out the later terms…'), async current => {
    await state.road.done;
    if (current()) { answerNow(); view.revealRoad(); }
  });
}

/* ---------- questions ---------- */

const PREFERENCES = new Set(chat.KINDS);
const intro = () => data().stage === 'intro';
const settingsNow = () => data().draft || data().settings;
const valueOf = kind => {
  if (kind === 'studying') return data().studying;
  const settings = settingsNow();
  if (kind === 'priority') return settings.light ? 'light' : settings.priority;
  return settings[kind];
};
// The saved plan of the running term, until the student says otherwise.
function studyingNow() {
  if (!intro() || data().answered.includes('studying')) return data().studying;
  const possible = new Set(plan.studyingCandidates(state.board).map(course => course.code));
  return plan.plannedStudying(live.savedPlans, state.term).filter(code => possible.has(code)).slice(0, 30);
}

function ask(kind, notice = '') {
  data().step = kind;
  const spec = () => chat.questionSpec(kind, ctx({settings: settingsNow()}));
  const {multi} = spec();
  const given = intro() ? data().answered.includes(kind) : false;
  state.open = {kind, spec, notice, key: `${kind}:${++keys}`,
    checked: multi ? (kind === 'studying' ? studyingNow() : given || !intro() ? valueOf(kind) : []) : undefined,
    // The graduation option in use is marked even before the student picks one.
    pressed: !multi && (given || kind === 'path') ? String(valueOf(kind)) : undefined,
    value: kind === 'credits' ? valueOf(kind) : undefined,
    choose: id => answer(kind, kind === 'credits' ? Number(id) : id),
    done: value => answer(kind, value),
    typed: (action, text, checked) => readAnswer(kind, action, checked)};
}

// A question about one step (which course, swap for what, what next): options are {id, label, sub, run}.
function choose(kind, title, options, {typed} = {}) {
  const spec = () => ({kind, title: title(), options: options.map(({id, label, sub}) => ({id, label: label(), sub: sub?.()}))});
  state.open = {kind, spec, notice: '', key: `${kind}:${++keys}`,
    typed: (action, ...rest) => {
      if (typed?.(action, ...rest)) return true;
      const option = action.type === 'choose' && action.ids?.length === 1 && options.find(item => item.id === action.ids[0]);
      if (option) option.run();
      return Boolean(option);
    },
    choose: id => {
      const option = options.find(item => item.id === id);
      if (!option) return;
      close(); say({who: 'user', text: option.label()});
      option.run();
    }};
}

// The question turns into a quiet line; the answer follows it.
function close() {
  const {open} = state;
  state.open = null;
  return open && !intro() ? say({who: 'bot', q: open.spec().title}) : null;
}

function answer(kind, value, shown) {
  const now = data();
  if (!intro()) {
    close();
    say({who: 'user', text: shown || chat.answerLabel(kind, value, ctx({settings: settingsNow()})), edit: kind});
  }
  // "Em thích làm web" answers the priority and the topic in one go; the topic is not asked again.
  const both = typeof value === 'object' && !Array.isArray(value);
  const known = both ? ['priority', 'topics', 'orientation'].filter(item => item === 'priority' || value[item]?.length) : [kind];
  if (both) known.slice(1).forEach(item => state.together.add(item));
  now.answered = [...now.answered.filter(item => !known.includes(item)), ...known];
  known.forEach(item => state.seen.add(item));
  state.notice = '';
  if (kind === 'studying') {
    now.studying = [...value];
    now.own = now.own.filter(code => !value.includes(code));
    now.removed = now.removed.filter(code => !value.includes(code));
  } else {
    const settings = chat.applyAnswer(settingsNow(), kind, value, ctx({settings: settingsNow()}));
    if (intro()) now.settings = settings; else now.draft = settings;
  }
  if (intro()) { if (kind === 'track') trackChosen(); else onward(1); return; }
  now.queue = now.queue.filter(item => !known.includes(item) && !(item === 'credits' && now.draft?.light));
  if (kind === 'studying') state.studyingChanged = true;
  nextInFlow();
}

// The courses, and so the remaining questions, depend on the track.
async function trackChosen() {
  const run = epoch;
  state.open = null; state.error = null;
  state.busy = copy('Đang tải các môn theo định hướng này…', 'Loading the courses of this track…');
  render();
  try {
    const board = await configuredBoard(data().settings);
    if (run !== epoch) return;
    state.board = board;
    const {path} = data().settings;
    data().settings = settle(data().settings, board);
    // The chosen graduation option does not exist under this track, so ask for it again.
    if (path && data().settings.path !== path) {
      data().answered = data().answered.filter(kind => kind !== 'path');
      state.seen.delete('path');
    }
    await loadOptions(board);
  } catch (failure) {
    if (run !== epoch) return;
    state.error = {text: errorText(failure), conflict: true, again: trackChosen};
  }
  if (run !== epoch) return;
  state.busy = '';
  if (state.error) render(); else onward(1);
}

function onward(step) {
  const now = data();
  // Answers given in the order they are asked read better in the transcript.
  const order = chat.questionOrder(ctx());
  now.answered = [...order.filter(kind => now.answered.includes(kind)), ...now.answered.filter(kind => !order.includes(kind) && kind !== 'credits')];
  const all = chat.KINDS.filter(kind => order.includes(kind) || kind === now.step);
  let next = all[all.indexOf(now.step) + step];
  while (step > 0 && next && state.together.has(next)) next = all[all.indexOf(next) + step];
  if (!order.includes('credits')) state.seen.delete('credits');
  // After changing an earlier answer: a question that only now applies, or else the one the student came from.
  if (step > 0 && state.resume) {
    const rest = all.slice(all.indexOf(now.step) + 1).filter(kind => !state.together.has(kind));
    next = rest.find(kind => kind === state.resume || !state.seen.has(kind));
    if (next === state.resume || !rest.includes(state.resume)) state.resume = '';
  }
  if (next) { ask(next); render(); persist(); prepare(); }
  else if (step > 0) { persist(); finishIntro(); }
}

// The step bar and "Sửa" beside an answer: back to a question that was answered before.
function goTo(kind) {
  const now = data();
  if (state.busy || !intro() || !state.started || kind === now.step || !now.answered.includes(kind)) return;
  state.resume ||= now.step;
  state.error = null;
  ask(kind); render(); persist();
}

function nextInFlow() {
  const now = data();
  const next = now.queue.shift();
  if (next) { ask(next); render(); persist(); return; }
  finishFlow();
}
function finishFlow() {
  const now = data(), settings = now.draft;
  now.step = ''; now.queue = []; now.draft = null;
  const studying = state.studyingChanged ? now.studying : undefined;
  state.studyingChanged = false;
  recompute({settings: settings || {}, studying});
}
function startFlow() {
  const now = data();
  now.draft = {...now.settings};
  const order = chat.questionOrder(ctx({settings: {...now.settings, light: false}})).filter(kind => kind !== 'studying' && kind !== 'track');
  now.queue = order.slice(1);
  ask(order[0]);
  settled();
}
function edit(kind) {
  if (state.busy || intro() || !PREFERENCES.has(kind)) return;
  close();
  const now = data();
  if (now.step && now.step !== kind) now.queue = [now.step, ...now.queue];
  now.queue = now.queue.filter(item => item !== kind);
  now.draft ||= {...now.settings};
  state.error = null;
  ask(kind);
  settled();
}

// `said`: the student typed it, so it is in the transcript already.
function skip({said = false} = {}) {
  if (state.busy || !(state.open || said)) return;
  const now = data(), kind = state.open?.kind || now.step;
  if (intro()) {
    now.answered = now.answered.filter(item => item !== now.step);
    state.seen.add(now.step);
    if (now.step === 'studying') now.studying = [];
    else if (now.step === 'priority') now.settings = {...now.settings, priority: 'balanced', light: false};
    else if (['topics', 'orientation', 'credits'].includes(now.step)) {
      const fresh = chat.defaultSettings();
      now.settings = {...now.settings, [now.step]: fresh[now.step], ...(now.step === 'credits' ? {creditsTouched: false} : {})};
    }
    onward(1);
    return;
  }
  const inFlow = Boolean(now.step) && (PREFERENCES.has(kind) || kind === 'confirm');
  close();
  if (!said) say({who: 'user', text: inFlow ? copy('Bỏ qua câu này', 'Skip this one') : copy('Bỏ qua', 'Skip')});
  if (inFlow) { nextInFlow(); return; }
  say({who: 'bot', text: copy('Được, tôi giữ nguyên danh sách.', 'Fine, I will leave the list as it is.')});
  settled();
}

function stop({said = false} = {}) {
  if (state.busy || !(state.open || said)) return;
  if (intro()) {
    // Stopping leaves the open question, and the ones after it, unanswered.
    if (trackMissing()) { ask('track', copy('Chương trình của bạn chia theo định hướng, nên tôi cần biết định hướng trước khi tính.', 'Your programme is split into tracks, so I need yours before working out a list.')); render(); return; }
    finishIntro();
    return;
  }
  const now = data(), {settings, draft} = now;
  close();
  if (!said) say({who: 'user', text: copy('Dừng hỏi, xem danh sách', 'Stop asking, show the list')});
  if (draft && JSON.stringify(draft) !== JSON.stringify(settings)) { finishFlow(); return; }
  now.step = ''; now.queue = []; now.draft = null;
  if (state.studyingChanged) { finishFlow(); return; }
  say({who: 'bot', text: `${copy('Tôi dừng hỏi. Danh sách giữ nguyên', 'I will stop asking. The list stays the same')}: ${chat.dockSummary(ctx())}.`});
  settled();
}

function back() {
  if (state.busy || !intro()) return;
  if (state.open?.kind === 'confirm') { ask(data().step); render(); return; }
  onward(-1);
}

/* ---------- typed text ---------- */

const NOT_LINKED = () => copy('Tôi chưa nối được ý này với lựa chọn nào của câu hỏi. Bạn chọn mục gần nhất, hoặc bỏ qua câu này nhé.',
  'I could not match this to any answer here. Pick the closest one, or skip this question.');
const NO_COURSE = () => copy('Trong các môn bạn học được kỳ tới, chưa có môn nào khớp với ý này.', 'None of the courses you can take next term matches this.');

// What the student may mean, as one action from the server's closed list; never an answer of its own.
async function interpret(text, open) {
  const now = data(), {track, path} = settingsNow();
  const spec = open?.spec();
  const {action} = await request(`${CHAT}/interpret`, {method: 'POST', timeout: 15000, body: {program_id: state.board.program_id,
    selected_track_id: track || null, selected_graduation_path_id: path || null, message: text.slice(0, 500), language: lang(),
    list_codes: now.list.map(course => course.code).slice(0, 20),
    question: spec ? {kind: spec.kind, options: spec.options.slice(0, 100).map(({id, label}) => ({id: String(id), label}))} : null}});
  return action || {type: 'unknown'};
}

async function typed(text, checked = []) {
  text = text.trim();
  if (!text || state.busy || !state.started) return;
  const {open} = state, started = epoch, chatting = !intro();
  // Answered here, and an open question stays as it is.
  if (chatting && chat.asksScope(text)) { showScope(text); return; }
  let shut = null;
  if (chatting) {
    state.error = null;
    shut = close();
    say({who: 'user', text});
  }
  state.busy = copy('Đang đọc câu của bạn…', 'Reading your message…');
  render();
  let action, failed = '';
  try { action = await interpret(text, open); }
  catch (failure) {
    failed = failure?.status === 429 ? copy('Bạn nhắn hơi nhanh. Chờ khoảng một phút rồi nhắn lại, hoặc dùng các nút bấm.', 'That was a bit fast. Wait about a minute, or use the buttons.')
      : `${errorText(failure)} ${copy('Tôi chưa đọc được câu vừa rồi, các nút bấm vẫn dùng được.', 'I could not read that message; the buttons still work.')}`;
    action = {type: 'unknown'};
  }
  if (started !== epoch) return;
  state.busy = '';
  // Put the same question back, with a word on why the text did not answer it.
  const refuse = why => {
    if (!open) { say({who: 'bot', text: why}); settled(); return; }
    if (chatting) {
      data().messages = data().messages.filter(message => message !== shut);
      say({who: 'bot', text: why});
      state.open = {...open, key: `${open.kind}:${++keys}`};
    } else state.open = {...open, notice: why};
    settled({store: chatting});
  };
  if (failed) { refuse(failed); return; }
  if (open?.typed?.({...action, text}, text, checked, refuse)) return;
  if (!chatting) { refuse(NOT_LINKED()); return; }
  // While a course is asked for, a topic does not change the priority before the student agrees.
  if (open?.course && action.type === 'prefer') { askWish({...action, text}, open, refuse); return; }
  if (open && (PREFERENCES.has(open.kind) || open.kind === 'confirm') && ['unknown', 'choose', 'yes', 'no'].includes(action.type)) { refuse(NOT_LINKED()); return; }
  if (open && ['skip', 'stop', 'no'].includes(action.type)) { say({who: 'bot', text: copy('Được, tôi giữ nguyên danh sách.', 'Fine, I will leave the list as it is.')}); settled(); return; }
  act({...action, text});
}

// A typed answer to a preference question. True when it was dealt with.
function readAnswer(kind, action, checked = []) {
  const spec = chat.questionSpec(kind, ctx({settings: settingsNow()}));
  const again = notice => {
    if (intro()) { ask(kind, notice); state.open.checked = checked.length ? checked : state.open.checked; render(); return true; }
    say({who: 'bot', text: notice}); ask(kind); settled(); return true;
  };
  if (action.type === 'skip' || action.type === 'stop') {
    data().step = kind;
    if (action.type === 'skip') skip({said: true}); else stop({said: true});
    return true;
  }
  if (kind === 'studying') {
    if (action.type === 'no') { answer(kind, []); return true; }
    if (action.type !== 'choose' || !action.ids?.length) return false;
    ask(kind);
    state.open.checked = [...new Set([...checked, ...action.ids])].slice(0, 30);
    settled();
    return true;
  }
  let value;
  if (kind === 'credits' && action.type === 'choose' && action.ids?.length) { answer(kind, Number(action.ids[0])); return true; }
  if (action.type === 'choose' && action.ids?.length) value = spec.multi ? action.ids.slice(0, spec.multi) : action.ids[0];
  else if (kind === 'credits') {
    const {min, max} = range();
    if (action.type === 'lighter') value = LIGHT_TERM_CREDITS;
    else if (action.type === 'heavier') value = Number(spec.options.at(-1)?.id) || max;
    else if (action.type === 'credits') {
      const low = !intro() && chat.belowMinimum(ctx(), action.value, action.text);
      if (low) return again(low);
      if (action.value < min || action.value > max) return again(copy(`Mỗi kỳ chọn được từ ${min} đến ${max} tín chỉ. Bạn chọn trong khoảng đó nhé.`, `You can choose ${min} to ${max} credits a term. Please pick within that.`));
      answer(kind, action.value);
      return true;
    }
  } else if (kind === 'priority' && action.type === 'priority') value = action.value;
  else if (kind === 'priority' && action.type === 'lighter') value = 'light';
  else if (action.type === 'prefer' && ['priority', 'topics', 'orientation'].includes(kind)) {
    const wish = chat.possibleWish(action, ctx());
    if (!wish) return again(`${NO_COURSE()} ${copy('Bạn chọn mục khác, hoặc bỏ qua câu này nhé.', 'Pick another answer, or skip this question.')}`);
    if (kind === 'priority') value = wish;
    else value = kind === 'topics' ? wish.topics : wish.orientation;
  }
  if (value === undefined || !value || value.length === 0) return false;
  confirmAnswer(kind, value);
  return true;
}

function confirmAnswer(kind, value) {
  data().step = kind;
  const label = () => chat.answerLabel(kind, value, ctx({settings: settingsNow()}));
  const yes = () => {
    state.open = null;
    data().step = kind;
    answer(kind, value, intro() ? undefined : label());
  };
  const no = () => { ask(kind); settled(); };
  const options = [{id: 'yes', label: () => copy('Đúng', 'Yes'), run: yes}, {id: 'no', label: () => copy('Chọn lại', 'Choose again'), run: no}];
  choose('confirm', () => copy(`Tôi hiểu là: ${label()}. Đúng không?`, `I understood: ${label()}. Is that right?`), options, {typed: action => {
    const said = action.type === 'choose' ? action.ids?.[0] : action.type;
    if (said === 'yes') { yes(); return true; }
    if (said === 'no') { no(); return true; }
    return readAnswer(kind, action);
  }});
  // The answer itself is what the transcript shows, not the word "yes".
  state.open.choose = id => {
    if (intro()) { if (id === 'yes') yes(); else no(); return; }
    close();
    if (id === 'yes') yes(); else { say({who: 'user', text: copy('Chọn lại', 'Choose again')}); no(); }
  };
  settled({store: false});
}

// Kept out of the stored chat: both lines belong to this visit only.
function showScope(asked) {
  state.error = null;
  say({who: 'user', text: asked, local: true});
  say(chat.scopeMessage(lang()));
  render();
}

function askWish(action, held, refuse) {
  const wish = chat.possibleWish(action, ctx());
  if (!wish) { refuse(`${NO_COURSE()} ${copy('Bạn gõ tên hoặc mã môn, hoặc chọn một mục.', 'Type a course name or code, or pick an answer.')}`); return; }
  const label = chat.answerLabel('priority', wish, ctx());
  const yes = () => act(action);
  const no = () => { state.open = {...held, key: `${held.kind}:${++keys}`}; settled(); };
  choose('confirm', () => copy(`Đó là một chủ đề, không phải tên môn. Bạn muốn đổi ưu tiên thành “${label}” và tính lại danh sách không?`,
    `That is a topic, not a course name. Change your priority to “${label}” and work the list out again?`), [
    {id: 'yes', label: () => copy('Đổi ưu tiên', 'Change priority'), run: yes},
    {id: 'no', label: () => copy('Chọn môn tiếp', 'Keep choosing a course'), run: no},
  ], {typed: said => {
    const answer = said.type === 'choose' ? said.ids?.[0] : said.type;
    if (answer === 'yes') yes(); else if (answer === 'no') no();
    return answer === 'yes' || answer === 'no';
  }});
  settled();
}

/* ---------- actions ---------- */

const plain = text => { say({who: 'bot', text}); settled(); };

function act({type, codes = [], with: into, value, topics, orientation, text = ''}) {
  const now = data(), {min, max} = range();
  switch (type) {
    case 'swap': onCourse(codes, copy('đổi', 'swap'), into ? course => swapTo(course, into) : swap); return;
    case 'drop': onCourse(codes, copy('bỏ', 'remove'), drop); return;
    case 'keep': onCourse(codes, copy('giữ', 'keep'), course => keep(course, true)); return;
    case 'unkeep': onCourse(codes, copy('thôi giữ', 'stop keeping'), course => keep(course, false)); return;
    case 'add':
      if (codes.length > 1) which(codes.map(courseByCode), copy('Bạn muốn thêm môn nào?', 'Which course do you want to add?'), course => add(course.code));
      else if (codes.length) add(codes[0]);
      else offerAdd();
      return;
    case 'why': {
      const here = codes.filter(listed);
      if (!codes.length) { say(chat.explainAll(ctx())); settled(); } else if (codes.length > 1 && here.length !== 1) {
        which(codes.map(courseByCode), copy('Bạn hỏi về môn nào?', 'Which course do you mean?'), course => explain(course.code));
      } else explain(here[0] || codes[0]);
      return;
    }
    case 'credits':
      if (chat.belowMinimum(ctx(), value, text)) plain(chat.belowMinimum(ctx(), value, text));
      else if (value < min || value > max) plain(copy(`Mỗi kỳ chọn được từ ${min} đến ${max} tín chỉ, nên tôi giữ nguyên danh sách.`, `You can choose ${min} to ${max} credits a term, so I left the list as it is.`));
      else recompute({settings: chat.applyAnswer(now.settings, 'credits', value, ctx())});
      return;
    case 'lighter':
      if (now.settings.light || (now.settings.credits <= min && plan.totalCredits(now.list) <= min)) plain(copy(`Đây đã là mức thấp nhất, ${min} tín chỉ. Muốn ít hơn nữa, bạn bỏ bớt một môn.`, `This is already the lowest target, ${min} credits. Remove a course if you want fewer.`));
      else recompute({settings: chat.applyAnswer(now.settings, 'priority', 'light', ctx())});
      return;
    case 'heavier':
      if (now.settings.credits >= max) plain(copy(`Đây đã là mức cao nhất, ${max} tín chỉ.`, `This is already the highest target, ${max} credits.`));
      // More than what is on screen, and no longer a light term.
      else recompute({settings: chat.applyAnswer({...now.settings, light: false}, 'credits',
        Math.min(max, Math.max(now.settings.credits, plan.totalCredits(now.list)) + 2), ctx())});
      return;
    case 'priority': recompute({settings: chat.applyAnswer(now.settings, 'priority', value, ctx())}); return;
    case 'prefer': {
      const wish = chat.possibleWish({topics, orientation}, ctx());
      if (!wish) plain(`${NO_COURSE()} ${copy('Tôi giữ nguyên danh sách.', 'I left the list as it is.')}`);
      else recompute({settings: chat.applyAnswer(now.settings, 'priority', {topics: wish.topics.length ? wish.topics : now.settings.topics,
        orientation: wish.orientation || now.settings.orientation}, ctx())});
      return;
    }
    case 'roadmap': tellAhead(); return;
    case 'undo': undo(); return;
    case 'save': save(); return;
    case 'ask': startFlow(); return;
    case 'restart': confirmRestart(); return;
    case 'track':
    case 'path':
      if (chat.questionSpec(type, ctx()).options.length >= 2) edit(type);
      else plain(type === 'track' ? copy('Chương trình của bạn không có định hướng nào để đổi.', 'Your programme has no other track to choose.')
        : copy('Chương trình của bạn không có hình thức tốt nghiệp nào khác để đổi.', 'Your programme has no other graduation option to choose.'));
      return;
    case 'lookup':
      say({who: 'bot', text: copy('Câu này thuộc phần Tra cứu thông tin.', 'That is a question for Program lookup.'), link: 'lookup'});
      settled();
      return;
    default: whatNext(type === 'unknown');
  }
}

function whatNext(unknown) {
  const run = (id, vi, en, action) => ({id, label: () => copy(vi, en), run: action});
  choose('intent', () => unknown ? copy('Tôi chưa hiểu câu này. Bạn muốn làm gì?', 'I did not understand that. What would you like to do?') : copy('Bạn muốn làm gì?', 'What would you like to do?'), [
    run('swap', 'Đổi một môn', 'Swap a course', () => act({type: 'swap'})), run('drop', 'Bỏ một môn', 'Remove a course', () => act({type: 'drop'})),
    run('add', 'Thêm môn', 'Add a course', () => offerAdd()), run('ask', 'Hỏi tôi vài câu', 'Ask me a few questions', startFlow)]);
  settled({store: true});
}

function confirmRestart() {
  choose('confirm', () => copy('Xóa cuộc trò chuyện này và hỏi lại từ đầu? Phương án đã lưu vẫn còn.', 'Delete this conversation and start over? Saved plans stay.'), [
    {id: 'yes', label: () => copy('Làm mới', 'Start over'), run: startOver},
    {id: 'no', label: () => copy('Giữ lại', 'Keep it'), run: () => plain(copy('Được, tôi giữ cuộc trò chuyện này.', 'Fine, I kept this conversation.'))}],
  {typed: action => {
    const said = action.type === 'choose' ? action.ids?.[0] : action.type;
    if (said === 'yes') startOver();
    else if (said === 'no') plain(copy('Được, tôi giữ cuộc trò chuyện này.', 'Fine, I kept this conversation.'));
    return said === 'yes' || said === 'no';
  }});
  settled();
}

const creditsOf = course => `${course.credits} ${copy('tín chỉ', 'credits')}`;
// Which of these courses? A typed name or a new command works as well as a click.
function which(courses, title, run) {
  choose('which', () => title, courses.slice(0, 20).map(course => ({id: course.code, label: () => nameOf(course),
    sub: () => `${course.code} · ${creditsOf(course)}`, run: () => run(course)})), {typed: action => {
    if (action.with) return false;
    const found = [...(action.type === 'choose' ? action.ids || [] : action.codes || [])].filter(code => courses.some(course => course.code === code));
    if (found.length !== 1) return false;
    run(courses.find(course => course.code === found[0]));
    return true;
  }});
  settled();
}
function onCourse(codes, verb, run) {
  const here = codes.map(listed).filter(Boolean);
  if (here.length === 1) { run(here[0]); return; }
  if (!data().list.length) { plain(copy('Danh sách đang trống.', 'The list is empty.')); return; }
  const absent = codes.length && !here.length ? copy(`${nameOf(courseByCode(codes[0]))} không có trong danh sách. `, `${nameOf(courseByCode(codes[0]))} is not in the list. `) : '';
  which(here.length ? here : data().list, absent + copy(`Bạn muốn ${verb} môn nào?`, `Which course do you want to ${verb}?`), run);
}

function alternatives(target, credits) {
  const at = credits ? ctx({settings: {...data().settings, credits}}) : ctx();
  return request('/me/recommendations/alternatives', {method: 'POST', body: chat.alternativesPayload(at, student(), target)})
    .then(response => (response.alternatives || []).map(course => plan.toCourse(course, state.board)).filter(Boolean));
}
const allowed = (code, others) => !plan.addBlocker(state.board, code, {studying: data().studying, others});
function totalAfter(total) {
  const now = plan.totalCredits(data().list);
  return total === now ? copy(`danh sách vẫn ${total}`, `the list stays at ${total}`)
    : total > now ? copy(`danh sách lên ${total}`, `the list goes up to ${total}`) : copy(`danh sách xuống ${total}`, `the list goes down to ${total}`);
}
const optionText = (course, total, note) => () => [`${creditsOf(course)}, ${totalAfter(total)}`, chat.whyLine(course, ctx()), note].filter(Boolean).join('. ');

function swap(course) {
  work(copy('Đang tìm môn thay thế…', 'Finding alternatives…'), async current => {
    const found = await alternatives({replace: course.code});
    if (!current()) return;
    const codes = data().list.map(item => item.code), others = codes.filter(code => code !== course.code);
    const rows = found.filter(next => next.code !== course.code && allowed(next.code, others)
      && !plan.fullGroupCode(state.board, codes.map(code => code === course.code ? next.code : code))).slice(0, 3);
    if (!rows.length) {
      say({who: 'bot', text: copy(`Chưa có môn nào thay được ${nameOf(course)}: các môn khác chưa đủ điều kiện, hoặc nhóm tự chọn của chúng đã đủ tín chỉ. Bạn vẫn có thể bỏ môn này.`,
        `Nothing can replace ${nameOf(course)}: other courses are not possible yet, or their elective group is already full. You can still remove it.`)});
      return;
    }
    const total = plan.totalCredits(data().list) - course.credits;
    choose('swap', () => copy(`Đổi ${nameOf(course)} bằng môn nào?`, `Swap ${nameOf(course)} for which course?`), [
      ...rows.map(next => {
        const short = plan.shortAfterSwap(state.board, course, next, {studying: data().studying, list: data().list});
        const note = short && copy(`Khác nhóm: nhóm “${short.name}” vẫn thiếu ${short.credits} tín chỉ`, `Another group: “${short.name_en || short.name}” stays ${short.credits} credits short`);
        return {id: next.code, label: () => nameOf(next), sub: optionText(next, total + next.credits, note), run: () => doSwap(course, next)};
      }),
      {id: 'keep', label: () => copy('Giữ môn cũ', 'Keep the current one'), run: () => plain(copy(`Được, tôi giữ ${nameOf(course)}.`, `Fine, ${nameOf(course)} stays.`))},
    ], {typed: (action, text, checked, refuse) => {
      // "đổi A bằng B" says both courses, and any other command is not an answer to this question.
      if (action.with) return false;
      const ids = action.type === 'choose' ? action.ids || [] : action.type === 'swap' ? action.codes || [] : [];
      if (ids[0] === 'keep' || action.type === 'no') { plain(copy(`Được, tôi giữ ${nameOf(course)}.`, `Fine, ${nameOf(course)} stays.`)); return true; }
      if (ids.length !== 1 || ids[0] === course.code) return false;
      const next = rows.find(item => item.code === ids[0]);
      if (next) doSwap(course, next); else swapTo(course, ids[0], refuse);
      return true;
    }});
    state.open.course = true;
    render();
  });
}

function edited(trace, apply, message, chips) {
  change(trace, now => Object.assign(now, apply(now)));
  sayWithList(message(), trace);
  settled({chips});
}
// Taken ahead of its prerequisite: allowed, and said once, with the message that brings it in.
function withAhead(message, code) {
  const ahead = chat.aheadNote(ctx(), code);
  return ahead ? {...message, quiet: [ahead, ...(message.quiet || [])].slice(0, 10)} : message;
}
function doSwap(old, next) {
  edited(copy(`Đã đổi ${nameOf(old)} → ${nameOf(next)}`, `Swapped ${nameOf(old)} → ${nameOf(next)}`),
    now => plan.swapCourse(now, old.code, next), () => withAhead(chat.swapped(ctx(), old, next), next.code));
}
// A course the student named: the same checks as adding it by hand, in the place of `old`.
function swapTo(old, code, fail = plain) {
  const next = courseByCode(code), list = data().list, codes = list.map(item => item.code);
  const rest = list.filter(item => item.code !== old.code);
  const no = why => fail(`${copy(`Chưa đổi được ${nameOf(old)} sang ${nameOf(next)}.`, `${nameOf(old)} cannot be swapped for ${nameOf(next)}.`)} ${why}`);
  if (listed(code)) { no(chat.notListedWhy(code, ctx())); return; }
  if (!allowed(code, rest.map(item => item.code))) { no(chat.notListedWhy(code, ctx({list: rest}))); return; }
  const full = plan.fullGroupCode(state.board, codes.map(item => item === old.code ? code : item));
  if (full) { no(copy(`Nhóm tự chọn của ${nameOf(courseByCode(full))} đã đủ tín chỉ.`, `The elective group of ${nameOf(courseByCode(full))} is already full.`)); return; }
  if (plan.totalCredits(rest) + next.credits > range().max) { no(copy(`Danh sách sẽ vượt ${range().max} tín chỉ.`, `The list would go over ${range().max} credits.`)); return; }
  doSwap(old, next);
}
function drop(course) {
  state.gap = course.credits;
  edited(copy(`Đã bỏ ${nameOf(course)}`, `Removed ${nameOf(course)}`),
    now => plan.dropCourse(now, course.code), () => chat.dropped(ctx(), course), 'dropped');
}
function doAdd(course) {
  edited(copy(`Đã thêm ${nameOf(course)}`, `Added ${nameOf(course)}`),
    now => plan.addCourse(now, course), () => withAhead(chat.added(ctx(), course), course.code));
}
function keep(course, on) {
  const now = data();
  now.own = [...now.own.filter(code => code !== course.code), ...(on ? [course.code] : [])].slice(-20);
  say(chat.kept(ctx(), course, on));
  settled();
}
function explain(code) {
  say(chat.explainOne(code, ctx()));
  const fits = !listed(code) && allowed(code, data().list.map(item => item.code))
    && plan.totalCredits(data().list) + courseByCode(code).credits <= range().max;
  state.offer = fits ? code : '';
  settled({chips: fits ? 'possible' : 'default'});
}

function add(code) {
  const course = courseByCode(code), others = data().list.map(item => item.code);
  if (listed(code)) { plain(copy(`${nameOf(course)} đã có trong danh sách.`, `${nameOf(course)} is already in the list.`)); return; }
  if (!allowed(code, others)) { plain(copy(`Chưa thêm được ${nameOf(course)}. ${chat.notListedWhy(code, ctx())}`, `${nameOf(course)} cannot be added. ${chat.notListedWhy(code, ctx())}`)); return; }
  if (plan.totalCredits(data().list) + course.credits > range().max) { plain(tooMany(course)); return; }
  doAdd(course);
}
const tooMany = course => copy(`Thêm ${nameOf(course)} sẽ vượt ${range().max} tín chỉ. Bạn bỏ bớt một môn trước nhé.`, `Adding ${nameOf(course)} would go over ${range().max} credits. Remove a course first.`);

// `size`: the credits a removed course left open.
function offerAdd(size = 0) {
  const total = plan.totalCredits(data().list), {max} = range(), room = max - total;
  if (room < 1) { plain(copy(`Danh sách đang ${total} tín chỉ, đã chạm mức tối đa ${max}. Bạn bỏ bớt một môn trước nhé.`, `The list has ${total} credits, the maximum is ${max}. Remove a course first.`)); return; }
  const gap = data().settings.credits - total, fill = Math.min(room, size || (gap > 0 ? gap : 4));
  work(copy('Đang tìm môn phù hợp…', 'Finding courses…'), async current => {
    const found = await alternatives({fill}, Math.min(max, Math.max(data().settings.credits, total + fill)));
    if (!current()) return;
    const others = data().list.map(item => item.code);
    const rows = found.filter(course => allowed(course.code, others) && total + course.credits <= max).slice(0, 3);
    if (!rows.length) { say({who: 'bot', text: chat.noAddReason(ctx()) || copy('Tôi chưa tìm được môn nào để thêm.', 'I found no course to add.')}); return; }
    choose('which', () => copy('Bạn muốn thêm môn nào?', 'Which course do you want to add?'), [
      ...rows.map(course => ({id: course.code, label: () => nameOf(course), sub: optionText(course, total + course.credits), run: () => doAdd(course)})),
      {id: 'none', label: () => copy('Không thêm', 'Do not add any'), run: () => plain(copy('Được, tôi giữ nguyên danh sách.', 'Fine, I will leave the list as it is.'))},
    ], {typed: action => {
      const ids = action.type === 'choose' ? action.ids || [] : ['add', 'why', 'unknown'].includes(action.type) ? action.codes || [] : [];
      if (action.type === 'no' || ids[0] === 'none') { plain(copy('Được, tôi giữ nguyên danh sách.', 'Fine, I will leave the list as it is.')); return true; }
      if (action.type === 'why' || ids.length !== 1) return false;
      add(ids[0]);
      return true;
    }});
    state.open.course = true;
    render();
  });
}

function undo() {
  const now = data(), last = now.history.at(-1);
  if (!last) { plain(copy('Không còn thay đổi nào để hoàn tác.', 'There is nothing left to undo.')); return; }
  now.history = now.history.slice(0, -1);
  const {label, ...before} = last;
  const own = [...new Set([...before.own, ...now.own])].filter(code => before.list.some(course => course.code === code));
  Object.assign(now, before, {own});
  if (now.draft) now.draft = {...now.settings};
  sayWithList(chat.undone(ctx(), label), `${copy('Đã hoàn tác', 'Undone')}: ${label.replace(/^Đã /, '')}`);
  const {credits, track, path} = now.settings;
  if (live.budget !== credits || (live.track || '') !== track || (live.path || '') !== path) sendBoard(now.settings).catch(() => {});
  settled();
}

/* ---------- saving the plan ---------- */

const planNow = () => plan.savePayload(state.board, {settings: data().settings, list: data().list, studying: data().studying,
  term: state.term, title: plan.planTitle(state.term, lang())});
const isSaved = () => { const {saved, list} = data(); return Boolean(saved && !state.savedGone && list.length && state.board
  && saved.signature === plan.planSignature(planNow())); };
function rowBlocker(course) {
  // Right after Undo the board in hand can still be another option's; save() checks the right one.
  if (!state.board || live.loading || basisOf(state.board) !== data().revision
    || (live.track || '') !== data().settings.track || (live.path || '') !== data().settings.path) return null;
  const codes = data().list.map(item => item.code);
  const reason = plan.addBlocker(state.board, course.code, {studying: data().studying, others: codes.filter(code => code !== course.code)});
  return reason === 'group_full' && plan.fullGroupCode(state.board, codes) !== course.code ? null : reason;
}

function save() {
  if (state.busy) return;
  if (!data().list.length) { plain(copy('Danh sách đang trống, chưa có gì để lưu.', 'The list is empty, so there is nothing to save.')); return; }
  if (isSaved()) { say({who: 'bot', text: copy('Phương án này đã được lưu rồi.', 'This plan is already saved.'), link: 'tools'}); settled(); return; }
  const chips = state.chips;
  work(copy('Đang lưu…', 'Saving…'), async current => {
    const now = data();
    let writing = false, found = null;
    const done = (saved, payload) => {
      now.saved = {id: saved.id, version: saved.version, signature: plan.planSignature(payload)};
      state.savedSeen = false; state.savedGone = false; state.uncertain = false; state.overwrite = false;
      say({who: 'bot', text: copy(`Đã lưu phương án cho ${termName(state.term)}. Đến đợt đăng ký, bạn mở lại ở Phương án đã lưu, xem môn nào mở lớp rồi đăng ký trên cổng của trường.`,
        `Plan for ${termName(state.term)} saved. When registration opens, find it under Saved plans, check which courses are offered and register on the university portal.`), link: 'tools'});
      document.dispatchEvent(new Event('workspace:plans-changed'));
    };
    try {
      const board = await configuredBoard(now.settings);
      if (!current()) return;
      state.board = board;
      // The list was made from other data: getReady() works it out again and says so.
      if (basisOf(board) !== now.revision) {
        say({who: 'bot', text: copy('Dữ liệu vừa đổi nên tôi chưa lưu. Bạn xem danh sách mới rồi lưu lại nhé.', 'Your data just changed, so nothing was saved. Check the new list, then save again.')});
        state.again = true;
        return;
      }
      let payload = planNow();
      if (now.saved || state.uncertain) {
        const {plans} = await request('/me/semester-plans');
        if (!current()) return;
        found = plans.find(item => now.saved ? item.id === now.saved.id : plan.samePlan(item, payload));
        // An unconfirmed write that did arrive must not be written twice.
        if (state.uncertain && found && plan.samePlan(found, {...payload, title: found.title})) { done(found, payload); return; }
        if (!found) now.saved = null;
        else payload = {...payload, title: found.title, expected_version: now.saved && !state.overwrite ? now.saved.version : found.version};
      }
      writing = true;
      const saved = await request(found ? `/me/semester-plans/${encodeURIComponent(found.id)}` : '/me/semester-plans', {method: found ? 'PUT' : 'POST', body: payload});
      if (!current()) return;
      done(saved, payload);
    } catch (failure) {
      if (!current()) return;
      say({who: 'bot', text: saveError(failure, {writing, found})});
    }
  }, chips);
}

function saveError(failure, {writing, found}) {
  const now = data();
  if (writing && !failure.status) {
    state.uncertain = true;
    return copy('Chưa biết phương án đã lưu hay chưa. Bấm Lưu lần nữa: hệ thống kiểm tra trước để không tạo trùng.', 'The save is unconfirmed. Press Save again: we check first, so no duplicate is made.');
  }
  if (failure.message === 'semester_plan_conflict' && found) {
    // The student now knows about the other version, so the next press replaces whatever is there.
    state.overwrite = true;
    return copy('Phương án này đã được sửa ở nơi khác. Bấm Lưu lần nữa để ghi đè bằng danh sách đang thấy.', 'This plan was changed elsewhere. Press Save again to overwrite it with this list.');
  }
  if (failure.message === 'semester_plan_not_found') {
    now.saved = null;
    return copy('Bản lưu cũ không còn. Bấm Lưu lần nữa để tạo bản mới.', 'The saved plan is gone. Press Save again to create a new one.');
  }
  if (failure.message === 'context_changed') { state.again = true; reloadBoard(); }
  return ({
    semester_plan_course_unavailable: copy('Có môn không còn đủ điều kiện. Bỏ môn đó rồi lưu lại.', 'A course is no longer eligible. Remove it and save again.'),
    semester_plan_group_full: copy('Vượt số tín chỉ của một nhóm tự chọn. Bỏ bớt một môn trong nhóm.', 'An elective group is over its requirement. Remove one of its courses.'),
    semester_plan_budget_exceeded: copy('Tổng tín chỉ quá cao để lưu. Bỏ bớt một môn.', 'Too many credits to save. Remove a course.'),
    semester_plan_limit: copy('Đã đủ 100 phương án. Xóa bớt phương án cũ rồi lưu.', 'You have 100 saved plans. Delete some first.'),
    semester_plan_selection_required: copy('Cần chọn định hướng và hình thức tốt nghiệp trước khi lưu.', 'Choose a track and graduation option before saving.'),
  })[failure.message] || (failure.status === 409
    ? copy('Dữ liệu học vụ vừa đổi nên chưa lưu. Tôi đang tải lại dữ liệu.', 'Academic data changed, so nothing was saved. Reloading your data.')
    : `${copy('Chưa lưu được.', 'Not saved.')} ${errorText(failure)}`);
}

function watchSavedPlan() {
  // The list is briefly empty while it reloads, so keep the id; save() checks existence itself.
  const {saved} = data();
  const present = Boolean(saved) && (live.savedPlans || []).some(item => item.id === saved.id);
  if (present) state.savedSeen = true;
  state.savedGone = !present && state.savedSeen;
}

/* ---------- choices made in "Dữ liệu học vụ" ---------- */

// A track or graduation option the board was given by someone else, such as opening a saved plan.
function changedElsewhere() {
  const {board} = live;
  const track = live.track || '', path = live.path || '', key = `${track}|${path}`;
  if (!state.boardKey || key === state.boardKey || live.loading || live.failed || !board?.courses) return false;
  if (board.selections?.track_required ? !(board.selections.tracks || []).some(item => item.id === track) : track) return false;
  const paths = plan.pathsFor(board, track);
  if (!paths.length) return !path;
  // Changing the track there clears the path. Both empty is the reset after a rejected request.
  return paths.some(item => item.id === path) || (!path && Boolean(track) && track !== data().settings.track);
}

// A saved plan's budget is not a target, so credits are only passed by the Apply button.
function takeOver({credits, trackId = '', pathId = ''}) {
  if (state.busy || !state.started) { state.take = {credits, trackId, pathId}; return; }
  const now = data(), {settings} = now, board = live.board?.courses ? live.board : state.board;
  if (!board) return;
  const tracks = board.selections?.track_required ? board.selections.tracks || [] : null;
  const next = {track: !tracks ? '' : tracks.some(item => item.id === trackId) ? trackId : settings.track, path: pathId};
  const paths = plan.pathsFor(board, next.track);
  if (!paths.length) next.path = '';
  else if (!paths.some(item => item.id === pathId)) next.path = plan.recommendedPath(paths, gpaFacts().current, gpaFacts().threshold);
  let note = '';
  if (Number.isInteger(credits)) {
    const limits = plan.creditRange(board.progress?.total?.required_credits);
    const used = Math.min(limits.max, Math.max(limits.min, credits));
    if (used !== credits) note = copy(` Gợi ý chỉ nhận từ ${limits.min} đến ${limits.max} tín chỉ, nên tôi dùng ${used}.`, ` Suggestions take ${limits.min} to ${limits.max} credits, so I used ${used}.`);
    if (used !== settings.credits) Object.assign(next, chat.applyAnswer(settings, 'credits', used, ctx({board})), {track: next.track, path: next.path});
  }
  const changed = next.track !== settings.track || next.path !== settings.path || (next.credits !== undefined && next.credits !== settings.credits);
  if (!changed && !note) return;
  if (pathId && next.path === pathId && pathId !== settings.path) now.answered = [...new Set([...now.answered, 'path'])];
  const reason = copy('Tôi lấy lựa chọn từ Dữ liệu học vụ.', 'I took the choices from your academic data panel.') + note;
  if (now.stage === 'chat') {
    if (changed) { state.open = null; recompute({settings: next}, {reason}); } else plain(reason);
    return;
  }
  now.settings = {...settings, ...next};
  if (state.open) { ask(now.step, reason); render(); } else state.notice = reason;
}

function applied(event) {
  const detail = event.detail || {};
  if (!state.account) return;
  state.boardKey = `${detail.trackId || ''}|${detail.pathId || ''}`;
  takeOver(detail);
  // Show the accepted number in the panel too, not the one that was out of range.
  const {settings} = data();
  if (!state.busy && Number.isInteger(detail.credits) && detail.credits !== settings.credits) sendBoard(settings).catch(() => {});
}

/* ---------- the page ---------- */

function blockedReason(reasons) {
  if (reasons.includes('source_missing')) return copy('Chưa có bảng điểm VNU đã lưu.', 'No saved VNU transcript.');
  if (reasons.includes('source_incomplete')) return copy('Bảng điểm chưa được lấy đầy đủ.', 'The transcript is incomplete.');
  if (reasons.includes('source_enrollment_unresolved')) return copy('Chưa xác định được ngành và khóa từ hồ sơ VNU.', 'Your programme and cohort could not be read.');
  if (reasons.includes('course_outcomes_unresolved')) return copy('Một số kết quả học tập cần đối chiếu trước khi gợi ý.', 'Some results need review before suggestions.');
  if (reasons.some(reason => /unverified|review/.test(reason))) return copy('Khung chương trình hoặc quy tắc môn học chưa được đối chiếu đầy đủ.', 'The curriculum has not been fully verified.');
  return copy('Dữ liệu học vụ cần được kiểm tra thêm.', 'Your academic data needs review.');
}

// What stands in place of the chat while there is nothing to talk about.
function pageNotice() {
  const loading = {title: copy('Đang đọc chương trình và bảng điểm…', 'Loading your curriculum and transcript…')};
  const profile = {id: 'profile', label: copy('Mở Hồ sơ của tôi', 'Open my profile')};
  const unreadable = (title, id) => ({title, text: copy('Kiểm tra mạng rồi thử lại.', 'Check your connection and try again.'), action: {id, label: copy('Thử lại', 'Retry')}});
  if (!live.sourceAvailable) {
    if (live.sourceLoading) return loading;
    if (live.sourceFailed) return unreadable(copy('Chưa đọc được dữ liệu học vụ', 'Academic data could not be loaded'), 'source');
    return {title: copy('Chưa có bảng điểm', 'No transcript yet'), action: profile,
      text: copy('Cập nhật bảng điểm VNU trong Hồ sơ của tôi để được gợi ý môn.', 'Update your VNU transcript in your profile to get suggestions.')};
  }
  if (live.failed && !state.busy) return unreadable(copy('Chưa đọc được dữ liệu học vụ', 'Academic data could not be loaded'), 'retry');
  if (live.board && (!live.board.courses || plan.planningBlocked(live.board))) {
    return {title: copy('Chưa lập kế hoạch được', 'Planning is paused'), text: blockedReason(live.board.blocking_reasons || []), action: profile};
  }
  if (state.loaded === 'failed' && state.off) {
    return {title: copy('Gợi ý môn học đang tạm tắt', 'Course suggestions are paused'), text: offText(), action: {id: 'retry', label: copy('Thử lại', 'Retry')}};
  }
  if (state.loaded === 'failed') return unreadable(copy('Chưa mở được cuộc trò chuyện trước', 'Your previous conversation could not be opened'), 'retry');
  return state.started && state.board ? null : loading;
}

function questionView() {
  const {open} = state;
  if (!open || (state.busy && !intro()) || state.error) return null;
  const spec = open.spec(), now = data(), shown = {...spec, options: spec.options.map(option => ({...option, id: String(option.id)})), key: open.key, notice: open.notice || (intro() ? state.notice : ''),
    checked: open.checked, pressed: open.pressed, value: open.value, skip: true, stop: false, back: false,
    note: spec.slider ? creditFrameNote(open.value, range(), lang()) : ''};
  if (!intro()) return {...shown, stop: Boolean(now.step) && (PREFERENCES.has(open.kind) || open.kind === 'confirm')};
  const at = chat.questionOrder(ctx()).indexOf(now.step), needed = now.step === 'track';
  return {...shown, skip: !needed, stop: !needed, back: at > 0 || open.kind === 'confirm'};
}

// What stands around the question before the chat: the steps, what the transcript says, the answers so far.
function guideView() {
  const now = data(), order = chat.questionOrder(ctx());
  const labelOf = kind => now.answered.includes(kind) ? chat.answerLabel(kind, valueOf(kind), ctx()) : '';
  return {more: trackMissing(), steps: stepsView({order: trackMissing() ? order.slice(0, order.indexOf('track') + 1) : order, step: now.step, answered: now.answered, lang: lang()}),
    facts: knownFacts({board: state.board, credits: state.open?.value || now.settings.credits, studying: now.answered.includes('studying') ? now.studying : [], lang: lang()}),
    answers: answersView({answered: order.filter(kind => now.answered.includes(kind)), labelOf, lang: lang()})};
}

const CHIPS = {
  ask: ['Hỏi tôi vài câu để gợi ý sát hơn', 'Ask me a few questions', () => startFlow()], lighter: ['Học nhẹ hơn', 'Lighter term', () => act({type: 'lighter'})],
  add: ['Thêm môn', 'Add a course', () => offerAdd()], why: ['Vì sao chọn các môn này?', 'Why these courses?', () => act({type: 'why'})],
  fill: ['Tìm môn khác bù vào', 'Find another course instead', () => offerAdd(state.gap)],
  this: ['Thêm môn này', 'Add this course', () => add(state.offer)],
  help: ['Trợ lý làm được gì?', 'What can this do?', null],
};
const CHIP_SETS = {default: ['ask', 'lighter', 'add', 'why', 'help'], dropped: ['fill', 'why'], possible: ['this', 'ask', 'why'],
  invited: ['this', 'ask', 'lighter', 'add', 'why', 'help']};

function render() {
  if (!view) return;
  const now = data();
  const notice = state.account ? pageNotice() : {title: ''};
  const chatting = !notice && now.stage === 'chat';
  const blocked = new Set(chatting && !state.busy ? now.list.filter(rowBlocker).map(course => course.code) : []);
  view.render({
    lang: lang(), stage: now.stage, term: termName(state.term), notice, messages: chatting ? messagesView() : [],
    choices: chatting ? choicesView({rows: chat.choiceRows(ctx()), lang: lang()}) : null,
    scope: chatting ? {summary: chat.scopeSummary(lang()), ...chat.scopeMessage(lang())} : null,
    undoable: chatting && !state.busy && now.history.length > 0,
    card: chatting ? chat.cardView(ctx(), course => blocked.has(course.code)) : null,
    question: notice ? null : questionView(),
    guide: !notice && state.board && now.stage === 'intro' ? guideView() : null,
    road: chatting && now.list.length ? ahead.roadmapView({state: state.road.state, data: state.road.data, lang: lang()}) : null,
    chips: chatting && !state.open && !state.busy && !state.error ? (CHIP_SETS[state.chips] || CHIP_SETS.default)
      // A full list does not invite the student past the number they chose, nor a light term to become lighter;
      // typing it still works.
      .filter(id => id === 'add' ? plan.totalCredits(now.list) < now.settings.credits : id !== 'lighter' || !now.settings.light).map(id => ({id, label: copy(...CHIPS[id])})) : [],
    busy: notice ? null : state.busy || null, error: notice ? null : state.error && {text: state.error.text},
    dock: {summary: chatting ? chat.dockSummary(ctx()) : '', saveLabel: chatting && isSaved() ? copy('Đã lưu', 'Saved') : copy('Lưu phương án', 'Save plan'),
      saveOff: !chatting || Boolean(state.busy) || !now.list.length || blocked.size > 0 || isSaved()},
    toolsOpen: tools.open, calm: state.calm,
  });
  state.calm = false;
}

// A button on the list or a chip: a new request, so an open step question gives way to it.
function command(label, run) {
  if (state.busy || intro() || !state.started) return;
  state.error = null;
  close();
  say({who: 'user', text: label});
  run();
}
const openTools = open => { tools.open = open; render(); };

const handlers = {
  option: id => { if (!state.busy) state.open?.choose(id); },
  done: ids => { if (!state.busy) state.open?.done?.(ids); },
  none: () => { if (!state.busy) state.open?.done?.([]); },
  slide: value => { if (state.open?.kind === 'credits') { state.open.value = value; render(); } },
  other: (text, checked) => typed(text, checked),
  send: text => typed(text),
  skip: () => skip(), stop: () => stop(), back, step: goTo, road: () => { retryAhead(); }, undo: () => command(copy('Hoàn tác', 'Undo'), undo), edit,
  chip: id => {
    if (id === 'help') { if (!state.busy && !intro()) showScope(copy(...CHIPS.help)); }
    else if (CHIPS[id]) command(copy(...CHIPS[id]), CHIPS[id][2]);
  },
  swap: code => { const course = listed(code); if (course) command(`${copy('Đổi', 'Swap')} ${nameOf(course)}`, () => swap(course)); },
  drop: code => { const course = listed(code); if (course) command(`${copy('Bỏ', 'Remove')} ${nameOf(course)}`, () => drop(course)); },
  credits: value => command(copy(`Đổi sang ${value} tín chỉ mỗi kỳ`, `Switch to ${value} credits a term`),
    () => recompute({settings: chat.applyAnswer({...data().settings, light: false}, 'credits', value, ctx())})),
  save: () => command(copy('Lưu phương án', 'Save plan'), save),
  reset: () => { startOver(); },
  retry,
  link: id => {
    if (id === 'lookup') window.workspaceNavigate?.('tab-lookup');
    else if (id === 'profile') window.workspaceNavigate?.('portal-dialog');
    else if (id === 'tools') openTools(true);
  },
  notice: id => {
    if (id === 'profile') window.workspaceNavigate?.('portal-dialog');
    else if (id === 'source') document.dispatchEvent(new Event('workspace:portal-refresh'));
    else retry();
  },
  tools: () => openTools(!tools.open),
};

function sync() {
  live = window.workspacePlanning?.snapshot() || {};
  const account = window.systemAuth?.account?.account_id || '';
  if (account !== state.account) reset(account);
  if (!live.sourceAvailable) {
    // Without a transcript the conversation stays as it is, but nothing can be worked out.
    state.board = null; state.boardKey = '';
    render();
    return;
  }
  if (state.started && changedElsewhere()) {
    state.boardKey = `${live.track || ''}|${live.path || ''}`;
    takeOver({trackId: live.track || '', pathId: live.path || ''});
  }
  watchSavedPlan();
  render();
  if (!live.board && !live.loading && !live.failed && document.documentElement.dataset.view === 'tab-recommend') {
    window.workspacePlanning.configure({credits: data().settings.credits, ownList: true}).catch(() => {});
    return;
  }
  prepare();
}

function start() {
  document.getElementById('recommendation-workspace').hidden = true;
  host.hidden = false;
  // The page writes both languages itself; keep the DOM translator away from course names.
  host.dataset.llmNarrative = 'true';
  view = createView(host, handlers);
  for (const name of ['workspace:planning-state', 'workspace:navigate', 'workspace:gpa-state', 'workspace:account-change']) {
    document.addEventListener(name, sync);
  }
  document.addEventListener('workspace:session-expired', () => { reset(''); render(); });
  document.addEventListener('workspace:language-change', render);
  document.addEventListener('workspace:planning-applied', applied);
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden') write({leaving: true}); });
  tools.addEventListener('toggle', render);
  sync();
}

if (host && optedIn()) start();
