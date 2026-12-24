/* One-page "next term" planner. The previous wizard stays available with ?planner=old. */
import {constrainRecommendations, defaultTerm, splitWarnings} from './recommendation-model.mjs';
import * as model from './recommendation-planner-model.mjs';

const host = document.getElementById('recommendation-planner');
const tools = document.getElementById('academic-plan-tools');

// The one-page planner is the default. ?planner=old keeps the previous wizard for this browser tab.
function optedIn() {
  const choice = new URLSearchParams(location.search).get('planner');
  try {
    if (choice === 'old') sessionStorage.setItem('rec-planner', 'old');
    if (choice === 'new') sessionStorage.removeItem('rec-planner');
    return choice === 'new' || (choice !== 'old' && sessionStorage.getItem('rec-planner') !== 'old');
  } catch { return choice !== 'old'; }
}

const english = () => window.workspaceI18n?.language === 'en';
const copy = (vi, en) => english() ? en : vi;
const serverText = value => english() ? window.workspaceI18n.translate(value) : value;
const node = (tag, text, cls) => {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (cls) element.className = cls;
  return element;
};
// aria-disabled keeps keyboard focus on a control that is only unavailable for a moment.
function button(key, label, action, cls = 'rp-btn', off = false) {
  const element = node('button', label, cls);
  element.type = 'button';
  element.dataset.key = key;
  if (off) element.setAttribute('aria-disabled', 'true');
  element.addEventListener('click', () => { if (!off) action(); });
  return element;
}

const fresh = account => ({
  account, board: null, answered: false, editing: false, studying: [], touched: false,
  settings: {direction: '', track: '', path: '', credits: model.DEFAULT_CREDITS, creditsTouched: false, priority: 'balanced'},
  list: [], own: [], removed: [], revision: '', restore: null, saved: null, savedSeen: false, savedGone: false, uncertain: false,
  history: [], base: null, message: '', warnings: [], alerts: [], emptyReason: [],
  open: null, alternatives: null, fill: null, askQuery: '', addQuery: '',
  busy: false, saving: false, settingsOpen: false, addOpen: false, error: null, failedRevision: '', ensured: '', focus: '',
  boardKey: '', note: '', ready: false,
});
let state = fresh('');
let live = {};
let view, announcer;
let epoch = 0, sequence = 0, timer, controller, extraController;

const term = () => defaultTerm();
const termName = ({year, semester}) => copy(`HK${semester} ${year}–${year + 1}`, `Semester ${semester}, ${year}–${year + 1}`);
const termLabel = () => termName(term());
const rows = () => model.boardRows(state.board);
function courseByCode(code) {
  return rows().get(code) || state.board?.courses?.completed?.find(course => course.code === code)
    || (state.board?.prerequisite_courses?.[code] && {code, ...state.board.prerequisite_courses[code]})
    || {code, name: code};
}
const nameOf = course => (english() && course.name_en) || course.name || course.code;
const nameFor = code => nameOf(courseByCode(code));
const names = courses => courses.map(nameOf).join(', ');
const directionName = id => ({ai: copy('Trí tuệ nhân tạo', 'Artificial intelligence'), software: copy('Phát triển phần mềm', 'Software development'),
  data: String(state.board?.program_id).startsWith('toan_hoc') ? copy('Dữ liệu & thống kê', 'Data & statistics') : copy('Khoa học dữ liệu', 'Data science'),
  applied: copy('Toán ứng dụng', 'Applied mathematics'), research: copy('Nghiên cứu', 'Research')})[id] || '';
const codes = () => state.list.map(course => course.code);

function announce(message) {
  announcer.textContent = '';
  if (message) requestAnimationFrame(() => { announcer.textContent = message; });
}
function say(message) { state.message = message; announce(message); }

function gpaFacts() {
  const snapshot = window.workspaceGpa?.snapshot?.() || {};
  const read = value => {
    const number = value === null || value === undefined || value === '' ? NaN : Number(String(value).replace(',', '.'));
    return Number.isFinite(number) && number >= 0 && number <= 4 ? number : null;
  };
  return {threshold: read(snapshot.thesisMinGpa4) || 2.7,
    current: read(snapshot.currentGpa4) ?? read(live.summary?.gpa4)};
}
const context = () => ({settings: state.settings, cohort: live.profile?.cohort, studying: state.studying,
  list: state.list, own: state.own, removed: state.removed, thesisMinGpa4: gpaFacts().threshold,
  language: english() ? 'en' : 'vi'});

function selectionMissing(board = state.board) {
  return Boolean((board?.selections?.track_required && !state.settings.track)
    || (board?.selections?.path_required && !state.settings.path));
}

function abortAll() {
  sequence++; clearTimeout(timer); controller?.abort(); extraController?.abort();
  state.busy = false; state.base = null; state.open = null; state.alternatives = null; state.fill = null;
}

function reset(account) {
  epoch++; abortAll();
  state = fresh(account);
  if (!account) return;
  let stored = null;
  try { stored = model.parseState(localStorage.getItem(model.storageKey(account, term())), account, term()); }
  catch { /* The page works without storage. */ }
  if (!stored) return;
  const {list, revision, ...rest} = stored;
  if (!rest.settings.direction && rest.settings.priority === 'direction') rest.settings.priority = 'balanced';
  Object.assign(state, rest, {touched: true, restore: revision ? {list, revision} : null});
}

function persist() {
  // A list that was not rebuilt yet must not be stored under the new settings.
  if (!state.account || !state.answered || state.busy || state.base || state.restore || state.error) return;
  try { localStorage.setItem(model.storageKey(state.account, term()), model.serializeState(state.account, term(), state)); }
  catch { /* Remembering is optional. */ }
}

async function request(url, {method = 'GET', body, signal} = {}) {
  const response = await fetch(url, {method, signal, credentials: 'same-origin', cache: 'no-store',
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

function errorText(failure) {
  if (failure?.clarification) return failure.clarification;
  if (failure?.status === 401) return copy('Phiên đăng nhập đã hết. Đăng nhập lại để tiếp tục.', 'Your session expired. Sign in again.');
  if (failure?.message === 'academic_context_not_ready') return copy('Dữ liệu học vụ chưa đủ xác minh để gợi ý. Mở mục phương án đã lưu để xem phần cần kiểm tra.', 'Your academic data needs review before suggestions can be made.');
  if (failure?.status === 409) return copy('Bảng điểm hoặc chương trình vừa thay đổi.', 'Your transcript or curriculum just changed.');
  if (failure?.status === 403) return copy('Chưa xác minh được phiên. Tải lại trang rồi thử lại.', 'The session could not be verified. Reload the page.');
  if (failure?.status === 429) return copy('Hệ thống đang bận. Thử lại sau ít phút.', 'The system is busy. Try again shortly.');
  if (failure?.status === 422) return copy('Lựa chọn này chưa tính được. Đổi số tín chỉ hoặc ưu tiên rồi thử lại.', 'These choices could not be used. Change the settings and try again.');
  if (!failure?.status) return copy('Không kết nối được máy chủ.', 'Could not reach the server.');
  return copy('Chưa tạo được danh sách. Các lựa chọn của bạn vẫn được giữ.', 'The list could not be generated. Your choices are kept.');
}

// Remember what this page asked for, so a change made elsewhere can be told apart.
function sendBoard(credits, track, path) {
  state.boardKey = `${track}|${path}`;
  return window.workspacePlanning.configure({credits, trackId: track, pathId: path, ownList: true});
}

// configure() may resolve while a newer board load is still running; wait for that one.
async function configuredBoard() {
  const {credits, track, path} = state.settings;
  let snapshot = await sendBoard(credits, track, path);
  while (snapshot.loading) {
    await new Promise(resolve => document.addEventListener('workspace:planning-state', resolve, {once: true}));
    snapshot = window.workspacePlanning.snapshot();
  }
  if (snapshot.failed || !snapshot.board?.program_id) throw new Error('board_unavailable');
  return snapshot.board;
}

// The board only reloads when its inputs change, so change the budget and change it back.
async function reloadBoard() {
  const {credits, track, path} = state.settings;
  try {
    await sendBoard(credits === 30 ? 29 : credits + 1, track, path);
    await sendBoard(credits, track, path);
  } catch { /* The load state is shown by the next snapshot. */ }
}

const snapshot = () => ({settings: {...state.settings}, studying: [...state.studying], list: [...state.list],
  own: [...state.own], removed: [...state.removed], revision: state.revision, warnings: state.warnings,
  alerts: state.alerts, emptyReason: state.emptyReason});
function remember(value = snapshot()) {
  state.history.push(value);
  if (state.history.length > 20) state.history.shift();
}

function closeExtras() {
  extraController?.abort();
  state.open = null; state.alternatives = null; state.fill = null;
}

async function generate() {
  clearTimeout(timer);
  const run = ++sequence;
  controller?.abort();
  const current = controller = new AbortController();
  const timeout = setTimeout(() => current.abort(), 60000);
  closeExtras();
  state.busy = true; state.error = null;
  render();
  try {
    const board = await configuredBoard();
    if (run !== sequence) return;
    state.board = board;
    if (!board.courses || model.planningBlocked(board)) throw new Error('academic_context_not_ready');
    if (selectionMissing(board)) return;
    const query = new URLSearchParams({program_id: board.program_id});
    if (state.settings.track) query.set('selected_track_id', state.settings.track);
    if (state.settings.path) query.set('selected_graduation_path_id', state.settings.path);
    const academic = await request(`/me/academic-context?${query}`, {signal: current.signal});
    if (run !== sequence) return;
    if (academic.status !== 'ready') throw new Error('academic_context_not_ready');
    if (academic.revision !== board.context_revision) throw Object.assign(new Error('context_changed'), {status: 409});
    const variant = state.settings.priority;
    const pinned = state.own.filter(code => !model.addBlocker(board, code, {studying: state.studying}));
    const response = await request('/me/recommendations/variants', {method: 'POST', signal: current.signal,
      body: model.generatePayload(board, {...context(), own: pinned})});
    if (run !== sequence) return;
    if (response.context_revision && response.context_revision !== academic.revision) {
      throw Object.assign(new Error('context_changed'), {status: 409});
    }
    const result = response.variants?.[variant];
    const questions = [response, result].find(item => item?.intent?.status === 'needs_clarification')?.intent.questions;
    if (questions) throw Object.assign(new Error('needs_clarification'), {clarification: questions.join(' ')});
    if (!result || result.error || result.status === 'error') {
      throw Object.assign(new Error(result?.error || 'request_failed'), {status: result?.status_code || 500});
    }
    apply(board, result, response.in_progress_course_codes || state.studying);
  } catch (failure) {
    if (run !== sequence) return;
    state.error = {text: errorText(failure), conflict: failure?.status === 409};
    state.failedRevision = state.board?.context_revision || '';
    announce(state.error.text);
  } finally {
    clearTimeout(timeout);
    if (run === sequence) { state.busy = false; render(); }
  }
}

function apply(board, result, studying) {
  const plan = constrainRecommendations(result, board, state.settings.credits, studying);
  const raw = new Map((result.recommendations || []).map(course => [course.code, course]));
  const list = plan.rows.filter(row => !state.removed.includes(row.code))
    .map(row => model.toCourse({...row, group_name: raw.get(row.code)?.group_name}, board)).filter(Boolean);
  const previous = state.base || (state.revision ? snapshot() : null);
  const dataChanged = previous && previous.revision !== board.context_revision && !state.base;
  state.warnings = splitWarnings(result.warnings || []).important
    .filter(text => !/^(Đang giả định hoàn thành|Assuming completion)/.test(text));
  state.alerts = (result.prerequisite_alerts || []).filter(alert => alert?.severity === 'blocked');
  state.emptyReason = list.length ? [] : [result.plan_explanation?.bundle_rationale].filter(Boolean);
  const dropped = state.own.filter(code => !list.some(course => course.code === code));
  state.list = list; state.revision = board.context_revision; state.base = null;
  state.failedRevision = '';

  const parts = state.note ? [state.note] : [];
  state.note = '';
  if (previous) {
    const {added, removed} = model.listDiff(previous.list, list);
    if (dataChanged) parts.push(copy('Dữ liệu học vụ đã đổi, danh sách được tạo lại.', 'Academic data changed, so the list was rebuilt.'));
    if (added.length) parts.push(`${copy('Thêm', 'Added')}: ${names(added)}.`);
    if (removed.length) parts.push(`${copy('Bớt', 'Removed')}: ${names(removed)}.`);
    if (!added.length && !removed.length) parts.push(copy('Danh sách vẫn giữ nguyên, không phải đổi môn nào.', 'The list stays the same; no course changed.'));
    remember(previous);
  }
  if (dropped.length) {
    const why = state.warnings.filter(text => dropped.some(code => text.includes(code))).map(serverText);
    parts.push(`${copy('Không giữ được môn bạn chọn', 'Could not keep your course')}: ${dropped.map(nameFor).join(', ')}.`, ...why);
    state.warnings = state.warnings.filter(text => !dropped.some(code => text.includes(code)));
  }
  say(parts.join(' '));
}

function changeSettings(patch) {
  if (!state.base && state.revision) state.base = snapshot();
  Object.assign(state.settings, patch);
  if (!state.settings.direction && state.settings.priority === 'direction') state.settings.priority = 'balanced';
  const paths = model.pathsFor(state.board, state.settings.track);
  if (paths.length && !paths.some(path => path.id === state.settings.path)) {
    state.settings.path = model.recommendedPath(paths, gpaFacts().current, gpaFacts().threshold);
  }
  sequence++; controller?.abort(); closeExtras(); clearTimeout(timer);
  state.message = ''; state.note = ''; state.error = null; state.failedRevision = '';
  state.busy = !selectionMissing();
  if (state.busy) timer = setTimeout(generate, 250);
  render();
}

// Choices made in "Dữ liệu học vụ" become this page's settings. A saved plan's budget is not a target,
// so credits are only passed by the Apply button.
function takeOver({credits, trackId = '', pathId = ''}) {
  const board = live.board?.courses ? live.board : state.board;
  const {settings} = state;
  const next = {track: trackId, path: pathId};
  if (board) {
    state.board ||= board;
    const tracks = board.selections?.track_required ? board.selections.tracks || [] : null;
    next.track = !tracks ? '' : tracks.some(track => track.id === trackId) ? trackId : settings.track;
    const paths = model.pathsFor(board, next.track);
    if (!paths.length) next.path = '';
    else if (!paths.some(path => path.id === pathId)) {
      next.path = model.recommendedPath(paths, gpaFacts().current, gpaFacts().threshold);
    }
  }
  let range = null;
  if (Number.isInteger(credits)) {
    const limits = model.creditRange(board?.progress?.total?.required_credits);
    const used = Math.min(limits.max, Math.max(limits.min, credits));
    if (used !== credits) range = {...limits, used};
    if (used !== settings.credits) Object.assign(next, {credits: used, creditsTouched: true});
  }
  const changed = next.track !== settings.track || next.path !== settings.path || next.credits !== undefined;
  if (!changed && !range) return;
  const note = [copy('Đã lấy lựa chọn từ Dữ liệu học vụ.', 'Choices taken from your academic data panel.'),
    range ? copy(`Gợi ý chỉ nhận từ ${range.min} đến ${range.max} tín chỉ, nên dùng ${range.used}.`,
      `Suggestions take ${range.min} to ${range.max} credits, so ${range.used} is used.`) : ''].filter(Boolean).join(' ');
  const shown = state.answered && !state.editing;
  if (changed && shown) {
    // A stored list not put back yet is still the list to compare with and keep.
    if (state.restore) { Object.assign(state, state.restore); state.restore = null; }
    changeSettings(next);
    state.note = note;
    if (selectionMissing()) { say(note); render(); }
    return;
  }
  if (changed) {
    if (!state.base && state.revision) state.base = snapshot();
    Object.assign(settings, next);
    state.note = note;
  }
  if (shown) say(note); else announce(note);
  render();
}

function applied(event) {
  const detail = event.detail || {};
  if (!state.account) return;
  state.boardKey = `${detail.trackId || ''}|${detail.pathId || ''}`;
  takeOver(detail);
  // Show the accepted number in the panel too, not the one that was out of range.
  const {credits, track, path} = state.settings;
  if (Number.isInteger(detail.credits) && detail.credits !== credits) sendBoard(credits, track, path).catch(() => {});
}

// A track or graduation option the board was given by someone else, such as opening a saved plan.
function changedElsewhere() {
  const {board} = live;
  const track = live.track || '', path = live.path || '', key = `${track}|${path}`;
  if (!state.boardKey || key === state.boardKey || live.loading || live.failed || !board?.courses) return false;
  if (board.selections?.track_required ? !(board.selections.tracks || []).some(item => item.id === track) : track) return false;
  const paths = model.pathsFor(board, track);
  if (!paths.length) return !path;
  // Changing the track there clears the path. Both empty is the reset after a rejected request.
  return paths.some(item => item.id === path) || (!path && Boolean(track) && track !== state.settings.track);
}

function undo() {
  const previous = state.history.pop();
  if (!previous) return;
  abortAll();
  Object.assign(state, previous, {error: null, ensured: '', note: ''});
  say(copy('Đã hoàn tác.', 'Undone.'));
  state.focus = state.history.length ? 'undo' : 'message';
  render();
  const {credits, track, path} = state.settings;
  if (live.board && (live.budget !== credits || (live.track || '') !== track || (live.path || '') !== path)) {
    sendBoard(credits, track, path).catch(() => {});
  }
  adopt(); advance();
}

function edit(next, message) {
  remember();
  closeExtras();
  Object.assign(state, next, {warnings: [], alerts: [], emptyReason: [], error: null});
  say(message);
  render();
}

function showWhy(code) {
  const open = state.open?.code === code && state.open.type === 'why';
  closeExtras();
  state.open = open ? null : {code, type: 'why'};
  render();
}

function usable(board, course, others) {
  return course && !model.addBlocker(board, course.code, {studying: state.studying, others});
}

async function showSwap(code) {
  const open = state.open?.code === code && state.open.type === 'swap';
  closeExtras();
  if (open) { render(); return; }
  const current = extraController = new AbortController();
  const board = state.board;
  state.open = {code, type: 'swap'};
  state.alternatives = {code, status: 'loading', rows: []};
  render();
  try {
    const response = await request('/me/recommendations/alternatives', {method: 'POST', signal: current.signal,
      body: model.alternativesPayload(board, context(), {replace: code})});
    if (current !== extraController || current.signal.aborted) return;
    const others = codes().filter(item => item !== code);
    const found = (response.alternatives || []).map(course => model.toCourse(course, board))
      .filter(course => course?.code !== code && usable(board, course, others)
        && !model.fullGroupCode(board, codes().map(item => item === code ? course.code : item)));
    state.alternatives = {code, status: 'done', rows: found.slice(0, 3)};
    announce(found.length ? copy(`Có ${Math.min(found.length, 3)} môn thay thế.`, `${Math.min(found.length, 3)} alternatives found.`)
      : copy('Không có môn thay thế phù hợp.', 'No suitable alternative.'));
  } catch (failure) {
    if (current !== extraController || current.signal.aborted) return;
    state.alternatives = {code, status: 'error', rows: [], text: errorText(failure)};
    if (failure.status === 409) state.error = {text: errorText(failure), conflict: true};
  }
  render();
}

const gapCredits = () => state.settings.credits - model.totalCredits(state.list);

// Suggestions for a short list; asked once per distinct list.
function maybeFill() {
  if (!state.board || !state.answered || state.editing || state.busy || !state.revision || state.restore
      || state.error || state.open || selectionMissing() || state.revision !== state.board.context_revision || gapCredits() < 2) return;
  const key = JSON.stringify([state.revision, state.settings, codes(), state.removed, state.studying]);
  if (state.fill?.key === key) return;
  extraController?.abort();
  const current = extraController = new AbortController();
  const board = state.board, gap = gapCredits();
  state.fill = {key, status: 'loading', rows: []};
  request('/me/recommendations/alternatives', {method: 'POST', signal: current.signal,
    body: model.alternativesPayload(board, context(), {fill: gap})})
    .then(response => (response.alternatives || []).map(course => model.toCourse(course, board))
      .filter(course => usable(board, course, codes())).slice(0, 2))
    .then(found => ({key, status: 'done', rows: found}), () => ({key, status: 'error', rows: []}))
    .then(result => { if (state.fill?.key === key && !current.signal.aborted) { state.fill = result; render(); } });
}

function payloadNow(board = state.board) {
  return model.savePayload(board, {settings: state.settings, list: state.list, studying: state.studying,
    term: term(), title: model.planTitle(term(), english() ? 'en' : 'vi')});
}

function blockerFor(course) {
  // Right after Undo the board in hand can still be another option's; save() checks the right one.
  if (!state.board || live.loading || (live.track || '') !== state.settings.track
      || (live.path || '') !== state.settings.path) return null;
  const others = codes().filter(code => code !== course.code);
  const reason = model.addBlocker(state.board, course.code, {studying: state.studying, others});
  if (reason !== 'group_full') return reason;
  return model.fullGroupCode(state.board, codes()) === course.code ? reason : null;
}

async function save() {
  if (state.saving || state.busy || !state.list.length) return;
  const owner = epoch;
  let writing = false, found = null;
  state.saving = true; state.error = null; state.focus = 'save';
  render();
  const done = (saved, payload) => {
    state.saved = {id: saved.id, version: saved.version, signature: model.planSignature(payload)};
    state.savedSeen = false; state.savedGone = false; state.uncertain = false; state.history = [];
    say(copy(`Đã lưu danh sách cho ${termLabel()}. Đến đợt đăng ký, xem lại ở mục Phương án đã lưu rồi đăng ký các môn đó trên cổng của trường.`, `List for ${termLabel()} saved. When registration opens, find it under Saved plans and register for these courses on the university portal.`));
    state.focus = 'message';
    document.dispatchEvent(new Event('workspace:plans-changed'));
  };
  try {
    const board = await configuredBoard();
    if (owner !== epoch) return;
    state.board = board;
    if (board.context_revision !== state.revision) {
      say(copy('Dữ liệu vừa đổi. Xem lại danh sách mới rồi lưu.', 'Data just changed. Check the new list, then save.'));
      generate();
      return;
    }
    let payload = payloadNow(board);
    if (state.saved || state.uncertain) {
      const {plans} = await request('/me/semester-plans', {signal: AbortSignal.timeout(60000)});
      if (owner !== epoch) return;
      found = plans.find(plan => state.saved ? plan.id === state.saved.id
        : model.samePlan(plan, payload));
      // An unconfirmed write that did arrive must not be written twice.
      if (state.uncertain && found && model.samePlan(found, {...payload, title: found.title})) { done(found, payload); return; }
      if (!found) state.saved = null;
      else payload = {...payload, title: found.title, expected_version: state.saved.version};
    }
    writing = true;
    const saved = await request(found ? `/me/semester-plans/${encodeURIComponent(found.id)}` : '/me/semester-plans',
      {method: found ? 'PUT' : 'POST', body: payload, signal: AbortSignal.timeout(60000)});
    if (owner !== epoch) return;
    done(saved, payload);
  } catch (failure) {
    if (owner !== epoch) return;
    let text;
    if (writing && !failure.status) {
      state.uncertain = true;
      text = copy('Chưa biết kế hoạch đã lưu hay chưa. Bấm Lưu lần nữa: hệ thống kiểm tra trước để không tạo trùng.', 'The save is unconfirmed. Press Save again: we check first, so no duplicate is made.');
    } else if (failure.message === 'semester_plan_conflict' && found) {
      state.saved.version = found.version;
      text = copy('Kế hoạch này đã được sửa ở nơi khác. Bấm Lưu lần nữa để ghi đè bằng danh sách đang thấy.', 'This plan was changed elsewhere. Press Save again to overwrite it with this list.');
    } else if (failure.message === 'semester_plan_not_found') {
      state.saved = null;
      text = copy('Bản lưu cũ không còn. Bấm Lưu lần nữa để tạo bản mới.', 'The saved plan is gone. Press Save again to create a new one.');
    } else {
      text = ({
        semester_plan_course_unavailable: copy('Có môn không còn đủ điều kiện. Bỏ môn đó rồi lưu lại.', 'A course is no longer eligible. Remove it and save again.'),
        semester_plan_group_full: copy('Vượt số tín chỉ của một nhóm tự chọn. Bỏ bớt một môn trong nhóm.', 'An elective group is over its requirement. Remove one of its courses.'),
        semester_plan_budget_exceeded: copy('Tổng tín chỉ quá cao để lưu. Bỏ bớt một môn.', 'Too many credits to save. Remove a course.'),
        semester_plan_limit: copy('Đã đủ 100 phương án. Xóa bớt phương án cũ rồi lưu.', 'You have 100 saved plans. Delete some first.'),
        semester_plan_selection_required: copy('Cần chọn định hướng và hình thức tốt nghiệp trước khi lưu.', 'Choose a track and graduation option before saving.'),
      })[failure.message] || (failure.status === 409
        ? copy('Dữ liệu học vụ vừa đổi nên chưa lưu. Bấm Thử lại để tạo lại danh sách.', 'Academic data changed, so nothing was saved. Retry to rebuild the list.')
        : `${copy('Chưa lưu được.', 'Not saved.')} ${errorText(failure)}`);
      if (failure.message === 'context_changed') state.error = {text, conflict: true};
    }
    say(state.error ? '' : text);
    if (state.error) announce(text);
    state.focus = state.error ? 'retry' : 'message';
  } finally {
    if (owner === epoch) { state.saving = false; render(); }
  }
}

async function retry() {
  const conflict = state.error?.conflict;
  state.error = null; state.failedRevision = ''; state.ensured = '';
  if (conflict || live.failed) {
    state.busy = true; render();
    await reloadBoard();
    state.busy = false;
  }
  if (state.answered && !state.editing) generate(); else sync();
}

/* ---------- views ---------- */

function card(cls = '') { return node('section', undefined, `rp-card ${cls}`.trim()); }
function toolsButton(key, cls) {
  return button(key, copy('Phương án đã lưu', 'Saved plans'), () => {
    tools.open = true;
    tools.scrollIntoView({block: 'start'});
    tools.querySelector('summary').focus({preventScroll: true});
  }, `rp-btn ${cls}`);
}
function heading(sub, toggle) {
  const header = node('header', undefined, 'rp-heading');
  const intro = node('div');
  const title = node('h2', copy(`Nên học gì ở ${termLabel()}?`, `What to take in ${termLabel()}`));
  title.tabIndex = -1; title.dataset.key = 'title';
  intro.append(title);
  if (sub) intro.append(sub);
  header.append(intro);
  if (toggle) header.append(toggle);
  header.append(toolsButton('tools', toggle ? 'rp-tools rp-tools-top' : 'rp-tools'));
  return header;
}
function progressText() {
  const total = state.board?.progress?.total;
  return total ? copy(`Đã xong ${total.earned_credits}/${total.required_credits} tín chỉ`,
    `${total.earned_credits}/${total.required_credits} credits done`) : '';
}
function notice(title, text, ...actions) {
  const box = card('rp-notice');
  box.append(node('h3', title));
  if (text) box.append(node('p', text, 'rp-muted'));
  if (actions.length) { const row = node('div', undefined, 'rp-row'); row.append(...actions); box.append(row); }
  return [heading(), box];
}
const openProfile = () => window.workspaceNavigate?.('portal-dialog');
const profileButton = () => button('profile', copy('Mở Hồ sơ của tôi', 'Open my profile'), openProfile, 'rp-btn rp-primary');

function blockedReason(reasons) {
  if (reasons.includes('source_missing')) return copy('Chưa có bảng điểm VNU đã lưu.', 'No saved VNU transcript.');
  if (reasons.includes('source_incomplete')) return copy('Bảng điểm chưa được lấy đầy đủ.', 'The transcript is incomplete.');
  if (reasons.includes('source_enrollment_unresolved')) return copy('Chưa xác định được ngành và khóa từ hồ sơ VNU.', 'Your programme and cohort could not be read.');
  if (reasons.includes('course_outcomes_unresolved')) return copy('Một số kết quả học tập cần đối chiếu trước khi gợi ý.', 'Some results need review before suggestions.');
  if (reasons.some(reason => /unverified|review/.test(reason))) return copy('Khung chương trình hoặc quy tắc môn học chưa được đối chiếu đầy đủ.', 'The curriculum has not been fully verified.');
  return copy('Dữ liệu học vụ cần được kiểm tra thêm.', 'Your academic data needs review.');
}

function stateView() {
  const loading = () => notice(copy('Đang đọc chương trình và bảng điểm…', 'Loading your curriculum and transcript…'), '');
  const unreadable = action => notice(copy('Chưa đọc được dữ liệu học vụ', 'Academic data could not be loaded'),
    copy('Kiểm tra mạng rồi thử lại.', 'Check your connection and try again.'),
    button('retry', copy('Thử lại', 'Retry'), action, 'rp-btn rp-primary'));
  if (!live.sourceAvailable) {
    if (live.sourceLoading) return loading();
    if (live.sourceFailed) return unreadable(() => document.dispatchEvent(new Event('workspace:portal-refresh')));
    return notice(copy('Chưa có bảng điểm', 'No transcript yet'),
      copy('Cập nhật bảng điểm VNU trong Hồ sơ của tôi để được gợi ý môn.', 'Update your VNU transcript in your profile to get suggestions.'), profileButton());
  }
  if (live.failed && !state.busy) return unreadable(retry);
  if (live.board && !live.board.courses) {
    return notice(copy('Chưa gợi ý được', 'Suggestions unavailable'), blockedReason(live.board.blocking_reasons || []), profileButton());
  }
  if (!state.board) return loading();
  if (model.planningBlocked(state.board)) {
    return notice(copy('Chưa lập kế hoạch được', 'Planning is paused'), blockedReason(state.board.blocking_reasons || []), profileButton());
  }
  // Asking before the current courses are preselected would let an early click lose them.
  if (!state.ready && !state.answered && !state.touched) return loading();
  return null;
}

function askView() {
  const sub = node('p', progressText() ? `${progressText()}, ${copy('theo bảng điểm đã nhập.', 'from your transcript.')}` : '', 'rp-muted');
  const box = card('rp-ask');
  box.append(node('h3', copy(`Học kỳ này (${termName(model.previousTerm(term()))}) bạn đang học dở môn nào?`, `Which courses are you taking now (${termName(model.previousTerm(term()))})?`)),
    node('p', copy('Chọn các môn đã đăng ký nhưng chưa có điểm, để kỳ sau không gợi ý lại. Môn bạn học xong đã được bỏ khỏi danh sách này.', 'Select courses you registered for that have no grade yet, so they are not suggested again. Courses you finished are already left out.'), 'rp-muted'));
  const find = searchInput('ask-search', copy('Tìm môn đang học', 'Search current courses'), state.askQuery);
  const chips = node('div', undefined, 'rp-chips');
  const fill = () => {
    const candidates = model.studyingCandidates(state.board);
    const found = candidates.filter(course => model.matches(course, state.askQuery));
    const base = state.askQuery ? found : found.slice(0, 14);
    // Selecting must never move a chip: the next click would land on the wrong course.
    const shown = [...base, ...state.studying.filter(code => !base.some(item => item.code === code)).map(courseByCode)];
    chips.replaceChildren(...shown.map(course => {
      const on = state.studying.includes(course.code);
      const chip = button(`study:${course.code}`, nameOf(course), () => {
        state.studying = on ? state.studying.filter(code => code !== course.code) : [...state.studying, course.code].slice(0, 30);
        state.touched = true;
        render();
      }, 'rp-chip');
      chip.setAttribute('aria-pressed', String(on));
      chip.title = course.code;
      return chip;
    }));
    if (!shown.length) chips.append(node('p', copy('Không có môn nào khớp.', 'No matching course.'), 'rp-muted'));
    else if (!state.askQuery && found.length > shown.length) chips.append(node('p', copy(`Còn ${found.length - shown.length} môn khác, gõ để tìm.`, `${found.length - shown.length} more, type to search.`), 'rp-muted rp-more'));
  };
  find.addEventListener('input', () => { state.askQuery = find.value; fill(); });
  fill();
  const count = state.studying.length;
  const row = node('div', undefined, 'rp-row');
  row.append(button('go', count ? copy(`Xem gợi ý (đang học ${count} môn)`, `See suggestions (taking ${count})`) : copy('Xem gợi ý', 'See suggestions'),
    () => confirmStudying(state.studying), 'rp-btn rp-primary', !count),
  button('none', copy('Kỳ này tôi không học môn nào', 'I am not taking any course this term'), () => confirmStudying([]), 'rp-link'));
  box.append(find, chips, row);
  if (state.note) box.append(node('p', state.note, 'rp-muted'));
  return [heading(sub), box];
}

function confirmStudying(studying) {
  const taking = new Set(studying);
  if (state.base) state.base.studying = [...studying];
  else if (state.revision) state.base = snapshot();
  state.studying = [...studying];
  state.list = state.list.filter(course => !taking.has(course.code));
  state.own = state.own.filter(code => !taking.has(code));
  state.removed = state.removed.filter(code => !taking.has(code));
  state.answered = true; state.editing = false; state.restore = null; state.message = '';
  state.focus = 'title';
  if (selectionMissing()) render(); else generate();
  // The button sits below the fold on phones; show the new list from its title.
  if (host.getBoundingClientRect().top < 0) host.scrollIntoView({block: 'start'});
}

function searchInput(key, label, value) {
  const input = node('input', undefined, 'rp-find');
  input.type = 'search'; input.dataset.key = key; input.value = value;
  input.setAttribute('aria-label', label);
  input.placeholder = copy('Gõ tên hoặc mã môn', 'Type a course name or code');
  input.autocomplete = 'off';
  return input;
}

function select(key, label, value, options, update) {
  const box = node('div', undefined, `rp-field rp-field-${key}`);
  const caption = node('label', label);
  const input = node('select');
  input.id = `rp-${key}`; input.dataset.key = key; caption.htmlFor = input.id;
  for (const [id, text] of options) input.append(new Option(text, id));
  input.value = value;
  input.addEventListener('change', () => update(input.value));
  box.append(caption, input);
  return box;
}

function settingsBar() {
  const bar = card('rp-settings');
  const {settings, board} = state;
  bar.append(select('direction', copy('Hướng học', 'Study direction'), settings.direction,
    [['', copy('Chưa chọn', 'Not chosen')], ...model.directionIds(board.program_id).map(id => [id, directionName(id)])],
    value => changeSettings({direction: value})));
  if (board.selections?.track_required) {
    const tracks = select('track', copy('Định hướng chuyên ngành', 'Curriculum track'), settings.track,
      [['', copy('Hãy chọn…', 'Choose one…')], ...(board.selections.tracks || []).map(track => [track.id, track.name])],
      value => changeSettings({track: value}));
    if (!settings.track) tracks.classList.add('rp-required');
    bar.append(tracks);
  }
  const paths = model.pathsFor(board, settings.track);
  if (paths.length) {
    bar.append(select('path', copy('Tốt nghiệp bằng', 'Graduation option'), settings.path,
      paths.map(path => [path.id, path.name]), value => changeSettings({path: value})));
  }

  const range = model.creditRange(board.progress?.total?.required_credits);
  const credits = node('div', undefined, 'rp-field rp-credits');
  const creditsLabel = node('span', copy('Số tín chỉ', 'Credits'), 'rp-label');
  const stepper = node('div', undefined, 'rp-step');
  stepper.setAttribute('role', 'group'); stepper.setAttribute('aria-label', copy('Số tín chỉ', 'Credits'));
  const step = delta => () => changeSettings({credits: settings.credits + delta, creditsTouched: true});
  const less = button('less', '−', step(-1), '', settings.credits <= range.min);
  less.setAttribute('aria-label', copy('Giảm tín chỉ', 'Fewer credits'));
  const more = button('more', '+', step(1), '', settings.credits >= range.max);
  more.setAttribute('aria-label', copy('Tăng tín chỉ', 'More credits'));
  const value = node('output', String(settings.credits));
  stepper.append(less, value, more);
  credits.append(creditsLabel, stepper);

  const priority = node('div', undefined, 'rp-field rp-priority');
  const segment = node('div', undefined, 'rp-seg');
  segment.setAttribute('role', 'group'); segment.setAttribute('aria-label', copy('Ưu tiên', 'Priority'));
  const labels = {balanced: copy('Cân bằng', 'Balanced'), graduation: copy('Ra trường sớm', 'Graduate sooner'),
    direction: copy('Sát hướng học', 'My direction')};
  for (const id of model.PRIORITIES) {
    const item = button(`priority:${id}`, labels[id], () => { if (settings.priority !== id) changeSettings({priority: id}); }, '', id === 'direction' && !settings.direction);
    item.setAttribute('aria-pressed', String(settings.priority === id));
    segment.append(item);
  }
  priority.append(node('span', copy('Ưu tiên', 'Priority'), 'rp-label'), segment);
  if (!settings.direction) {
    priority.append(node('span', copy('Chọn Hướng học trước thì mới dùng được “Sát hướng học”.', 'Choose a study direction to use “My direction”.'), 'rp-label rp-direction-hint'));
  }
  bar.append(credits, priority);
  bar.id = 'rp-settings';
  // Folded by default: the list is what the student came for.
  const open = state.settingsOpen || selectionMissing();
  bar.classList.toggle('rp-open', open);
  const priorityName = labels[settings.priority];
  const toggle = button('settings', `${copy('Tùy chỉnh', 'Adjust')} ${open ? '▴' : '▾'}`,
    () => { state.settingsOpen = !open; render(); }, 'rp-btn rp-toggle', selectionMissing());
  toggle.setAttribute('aria-label', `${copy('Tùy chỉnh', 'Adjust')}: ${settings.credits} ${copy('tín chỉ', 'credits')}, ${priorityName}`);
  toggle.setAttribute('aria-expanded', String(open));
  toggle.setAttribute('aria-controls', bar.id);
  return [toggle, bar];
}

const requirement = course => ({
  required: copy('Môn bắt buộc', 'Required course'), required_excluded: copy('Môn bắt buộc', 'Required course'),
  graduation: copy('Môn tốt nghiệp', 'Graduation course'),
  elective: course.group_name ? (/^(tự chọn|elective)/i.test(course.group_name) ? course.group_name : `${copy('Tự chọn', 'Elective')} · ${course.group_name}`) : copy('Môn tự chọn', 'Elective course'),
})[course.requirement_type] || copy('Môn trong chương trình', 'Curriculum course');
const unlocks = course => course.unlocks ?? model.unlockedBy(state.board, course.code);
const needs = course => course.needs_in_progress
  ?? model.neededInProgress(state.board, course.code, state.studying).map(courseByCode);

// "A, B và 3 môn khác": at most two names, so a row stays short.
function someNames(courses) {
  const rest = courses.length - 2;
  return courses.slice(0, 2).map(nameOf).join(rest > 0 ? ', ' : copy(' và ', ' and '))
    + (rest > 0 ? copy(` và ${rest} môn khác`, ` and ${rest} more`) : '');
}

// Why this course is in the list, from facts only: requirement, who waits for it, group credits, study direction.
function reason(course) {
  const {direction} = state.settings;
  const waiting = model.waitingFor(state.board, course.code, unlocks(course));
  const firm = waiting.filter(item => item.only);
  const elective = course.requirement_type === 'elective';
  const parts = [];
  if (course.is_retake) {
    parts.push(elective ? copy('Bạn đã trượt môn này.', 'You failed this course.')
      : copy('Bạn đã trượt môn này nên cần học lại.', 'You failed this course and need to retake it.'));
  } else if (course.is_improvement) parts.push(copy('Học lại để cải thiện điểm.', 'Retake it to improve your grade.'));
  else if (course.requirement_type === 'graduation') parts.push(copy('Thuộc hình thức tốt nghiệp đang chọn.', 'Part of the selected graduation option.'));
  else if (!elective) parts.push(copy('Bắt buộc với ngành của bạn, bạn chưa học.', 'Required in your programme and not taken yet.'));

  if (firm.length) {
    parts.push(copy(`Phải qua môn này mới học được ${someNames(firm)}.`, `You must pass it before ${someNames(firm)}.`));
  } else if (waiting.length) {
    parts.push(copy(`Là một trong các môn mở đường cho ${someNames(waiting)}.`, `One of the courses that lead to ${someNames(waiting)}.`));
  } else if (!elective && course.requirement_type !== 'graduation' && !course.is_improvement) {
    parts.push(copy('Chưa môn nào phải chờ môn này.', 'No other course is waiting for it.'));
  }

  const need = elective ? model.groupNeed(state.board, course, state.studying) : null;
  if (need) {
    // Two counts are possible, before and after this list; say both, or the swap note seems to disagree.
    const listed = codes().includes(course.code) ? Math.min(need.credits, model.listedInGroup(state.board, need.id, state.list)) : 0;
    parts.push(!listed ? copy(`Nhóm “${need.name}” còn thiếu ${need.credits} tín chỉ.`, `“${need.name}” still needs ${need.credits} credits.`)
      : listed < need.credits ? copy(`Nhóm “${need.name}” còn thiếu ${need.credits} tín chỉ, danh sách này bù được ${listed}.`, `“${need.name}” still needs ${need.credits} credits; this list covers ${listed}.`)
      : copy(`Nhóm “${need.name}” còn thiếu ${need.credits} tín chỉ, danh sách này bù đủ.`, `“${need.name}” still needs ${need.credits} credits; this list covers them all.`));
  } else if (elective) parts.push(copy('Môn tự chọn trong chương trình của bạn.', 'An elective in your curriculum.'));
  if (direction && course.fits_direction) {
    parts.push(copy(`Đúng hướng ${directionName(direction)}.`, `Matches ${directionName(direction)}.`));
  } else if (need && !waiting.length && !course.is_retake && !state.own.includes(course.code)) {
    const peers = model.groupPeers(state.board, course.code, need.id, {studying: state.studying, list: state.list}).length;
    if (peers && !direction) {
      parts.push(copy(`Bạn chưa chọn hướng học, nên ${peers} môn khác cùng nhóm cũng thay được.`,
        `You have not chosen a direction, so ${peers} other ${peers > 1 ? 'courses' : 'course'} in the group can replace it.`));
    } else if (!peers) {
      parts.push(copy('Ngoài danh sách này, không còn môn cùng nhóm nào học được kỳ tới; nếu đổi sẽ sang môn thuộc nhóm khác.',
        'Beyond this list, no other course of the group is possible next term; swapping leads to another group.'));
    } else if (peers && course.fits_direction === false) {
      parts.push(copy(`Không thuộc hướng ${directionName(direction)}; cùng nhóm còn ${peers} môn khác để đổi.`,
        `Outside ${directionName(direction)}; ${peers} other ${peers > 1 ? 'courses' : 'course'} in the group can replace it.`));
    }
  }
  return parts.join(' ');
}

// Groups replace the "required / elective" words that every row used to repeat.
const SECTIONS = ['early', 'required', 'graduation', 'elective'];
const sectionOf = course => unlocks(course).length || course.is_retake ? 'early'
  : ['graduation', 'elective'].includes(course.requirement_type) ? course.requirement_type : 'required';
const sectionTitle = id => ({early: copy('Nên học sớm', 'Take these early'), required: copy('Môn bắt buộc', 'Required courses'),
  graduation: copy('Tốt nghiệp', 'Graduation'), elective: copy('Tự chọn', 'Electives')})[id];
const inOrder = list => SECTIONS.flatMap(id => list.filter(course => sectionOf(course) === id));

function courseInfo(course, title = nameOf(course)) {
  const info = node('div', undefined, 'rp-info');
  const name = node('h4', undefined, 'rp-name');
  name.append(title);
  info.append(name);
  const meta = node('div', [course.code, `${course.credits} ${copy('tín chỉ', 'credits')}`].join(' · '), 'rp-meta');
  if (state.own.includes(course.code) && codes().includes(course.code)) {
    meta.append(' · ', node('span', copy('Bạn chọn', 'Your choice'), 'rp-mine'));
  }
  info.append(meta, node('p', reason(course), 'rp-why'));
  return info;
}
function needsNote(course) {
  const list = needs(course);
  return list.length ? node('p', copy(`Giả định bạn qua ${names(list)} đang học; nếu trượt thì chưa đăng ký được.`, `Assumes you pass ${names(list)}, taken now; if not, you cannot register for it yet.`), 'rp-warn') : null;
}
function suggestionRow(course, key, label, action) {
  const row = node('div', undefined, 'rp-alt');
  row.dataset.alternative = course.code;
  const info = courseInfo(course);
  const warn = needsNote(course);
  if (warn) info.append(warn);
  const act = button(key, label, action, 'rp-btn', state.busy || state.saving);
  act.setAttribute('aria-label', `${label} ${nameOf(course)}`);
  row.append(info, act);
  return row;
}

function courseRow(course) {
  const code = course.code;
  const row = node('article', undefined, 'rp-course');
  row.dataset.course = code;
  const top = node('div', undefined, 'rp-top');
  const open = state.open?.code === code ? state.open.type : '';
  const whyButton = button(`why:${code}`, nameOf(course), () => showWhy(code), 'rp-open-name');
  whyButton.setAttribute('aria-expanded', String(open === 'why'));
  whyButton.title = copy('Xem chi tiết môn này', 'See details of this course');
  const info = courseInfo(course, whyButton);
  const actions = node('div', undefined, 'rp-actions');
  const off = state.busy || state.saving;
  const swap = button(`swap:${code}`, copy('Đổi', 'Swap'), () => showSwap(code), 'rp-btn', off);
  swap.setAttribute('aria-label', `${copy('Đổi', 'Swap')} ${nameOf(course)}`);
  swap.setAttribute('aria-expanded', String(open === 'swap'));
  const drop = button(`drop:${code}`, copy('Bỏ', 'Remove'), () => {
    const index = inOrder(state.list).findIndex(item => item.code === code);
    const next = model.dropCourse(state, code);
    const neighbour = inOrder(next.list)[Math.min(index, next.list.length - 1)];
    state.focus = neighbour ? `drop:${neighbour.code}` : 'undo';
    const later = unlocks(course).length;
    edit(next, copy(`Đã bỏ ${nameOf(course)}.${later ? ` ${later} môn khác sẽ phải chờ môn này.` : ''}`,
      `Removed ${nameOf(course)}.${later ? ` ${later} other courses will have to wait for it.` : ''}`));
  }, 'rp-btn rp-x', off);
  drop.title = copy('Bỏ môn này', 'Remove this course');
  drop.setAttribute('aria-label', `${copy('Bỏ', 'Remove')} ${nameOf(course)}`);
  actions.append(swap, drop);
  top.append(info, actions);
  row.append(top);
  const warn = needsNote(course);
  if (warn) row.append(warn);
  if (!state.busy && blockerFor(course)) {
    row.append(node('p', copy('Hiện chưa lưu được môn này. Hãy bỏ hoặc đổi môn khác.', 'This course cannot be saved now. Remove or swap it.'), 'rp-warn rp-invalid'));
  }
  if (open === 'why') row.append(whyDetail(course));
  if (open === 'swap') row.append(swapDetail(course));
  return row;
}

function whyDetail(course) {
  const box = node('div', undefined, 'rp-detail');
  const list = node('ul');
  const needed = needs(course), later = unlocks(course);
  const {direction} = state.settings;
  const need = course.requirement_type === 'elective' ? model.groupNeed(state.board, course, state.studying) : null;
  const peers = need ? model.groupPeers(state.board, course.code, need.id, {studying: state.studying, list: state.list}) : [];
  const lines = [
    `${requirement(course)} ${copy('trong chương trình của bạn.', 'in your curriculum.')}`,
    needed.length ? copy(`Chưa đủ điều kiện chính thức: còn chờ điểm ${names(needed)}.`, `Not eligible yet: waiting for your result in ${names(needed)}.`)
      : copy('Đủ điều kiện tiên quyết theo bảng điểm hiện có, không phụ thuộc môn đang học.', 'Prerequisites are met by your transcript, without relying on current courses.'),
    later.length ? `${copy('Các môn có môn này trong điều kiện tiên quyết', 'Courses that list it as a prerequisite')}: ${names(later)}.` : '',
    need?.taking ? copy(`Số tín chỉ nhóm còn thiếu đã trừ ${need.taking} tín chỉ bạn đang học, coi như sẽ qua.`, `The group shortfall already counts ${need.taking} credits you are taking now as passed.`) : '',
    peers.length ? copy(`Môn cùng nhóm cũng học được kỳ tới: ${names(peers)}.`, `Also possible next term in this group: ${names(peers)}.`) : '',
    !direction ? copy('Bạn chưa chọn hướng học, nên hướng học không ảnh hưởng tới môn này.', 'You have not chosen a study direction, so it played no part here.')
      : course.fits_direction === true ? copy(`Thuộc hướng ${directionName(direction)} bạn chọn.`, `Belongs to your direction, ${directionName(direction)}.`)
      : course.fits_direction === false ? copy(`Không thuộc hướng ${directionName(direction)} bạn chọn.`, `Not part of your direction, ${directionName(direction)}.`)
      : copy(`Chưa có dữ liệu để biết môn này có thuộc hướng ${directionName(direction)} không.`, `There is no data on whether it belongs to ${directionName(direction)}.`),
  ];
  list.append(...lines.filter(Boolean).map(line => node('li', line)));
  box.append(list);
  return box;
}

function swapDetail(course) {
  const box = node('div', undefined, 'rp-detail');
  box.append(node('strong', copy(`Đổi ${nameOf(course)} thành:`, `Swap ${nameOf(course)} for:`)));
  const found = state.alternatives;
  if (!found || found.status === 'loading') box.append(node('p', copy('Đang tìm môn thay thế…', 'Finding alternatives…'), 'rp-muted'));
  else if (found.status === 'error') box.append(node('p', found.text, 'rp-muted'));
  else if (!found.rows.length) box.append(node('p', copy('Không còn môn nào thay được: các môn khác chưa đủ điều kiện, hoặc nhóm tự chọn của chúng đã đủ tín chỉ. Bạn vẫn có thể bỏ môn này.', 'Nothing can replace it: other courses are not available yet, or their elective group is already full. You can still remove it.'), 'rp-muted'));
  else {
    box.append(...found.rows.map(next => {
      const row = suggestionRow(next, `choose:${next.code}`, copy('Chọn', 'Choose'), () => {
        state.focus = `swap:${next.code}`;
        edit(model.swapCourse(state, course.code, next),
          copy(`Đã đổi ${nameOf(course)} thành ${nameOf(next)}.`, `Swapped ${nameOf(course)} for ${nameOf(next)}.`));
      });
      const short = model.shortAfterSwap(state.board, course, next, {studying: state.studying, list: state.list});
      if (short) {
        row.querySelector('.rp-info').append(node('p', copy(`Khác nhóm: sau khi đổi, nhóm “${short.name}” vẫn còn thiếu ${short.credits} tín chỉ.`,
          `Another group: after the swap, “${short.name}” would still be ${short.credits} credits short.`), 'rp-muted'));
      }
      return row;
    }));
  }
  return box;
}

function addSuggested(course, focus) {
  state.focus = focus;
  edit(model.addCourse(state, course), copy(`Đã thêm ${nameOf(course)}.`, `Added ${nameOf(course)}.`));
}

// Credits left to graduate once this term's courses are passed.
function remainingCredits() {
  const remaining = state.board?.progress?.total?.remaining_credits;
  if (!Number.isFinite(remaining)) return null;
  return Math.max(0, remaining - state.studying.reduce((sum, code) => sum + (rows().get(code)?.credits || 0), 0));
}
function gapBox() {
  const gap = gapCredits();
  if (state.busy || !state.revision) return null;
  if (gap <= -3) {
    const box = node('div', undefined, 'rp-gap rp-over');
    box.append(node('strong', copy(`Vượt ${-gap} tín chỉ`, `${-gap} credits over`)),
      node('span', ` ${copy('so với mức bạn chọn. Bỏ bớt một môn, hoặc tăng số tín chỉ ở trên.', 'your target. Remove a course or raise the target above.')}`));
    return box;
  }
  if (gap < 2) return null;
  if (state.list.length && remainingCredits() !== null && remainingCredits() <= model.totalCredits(state.list)) {
    const done = node('div', undefined, 'rp-gap');
    done.append(node('span', state.studying.length
      ? copy('Nếu qua hết các môn đang học và các môn này thì đủ tín chỉ tốt nghiệp, không cần thêm môn.', 'If you pass your current courses and these, you have the credits to graduate; nothing more to add.')
      : copy('Học xong các môn này là đủ tín chỉ tốt nghiệp, không cần thêm môn.', 'These courses complete the credits you need to graduate; nothing more to add.')));
    return done;
  }
  const box = node('div', undefined, 'rp-gap');
  const none = state.fill?.status === 'done' && !state.fill.rows.length;
  box.append(node('span', none ? copy(`Còn thiếu ${gap} tín chỉ, nhưng không còn môn phù hợp. Bạn cứ lưu được.`, `${gap} credits short, but no suitable course is left. You can still save.`)
    : copy(`Còn thiếu ${gap} tín chỉ`, `${gap} credits short`)));
  if (!none && !state.addOpen) {
    box.append(button('gap-add', copy('Thêm môn', 'Add a course'), openAdd));
  }
  return box;
}

// Which part of the list stands on courses that have no grade yet.
function assumptionText() {
  const resting = state.list.filter(course => needs(course).length);
  if (!resting.length) return '';
  const waiting = [...new Map(resting.flatMap(needs).map(course => [course.code, course])).values()];
  return copy(`${resting.length}/${state.list.length} môn trong danh sách chỉ học được nếu bạn qua ${names(waiting)} kỳ này. Khi có điểm, hãy cập nhật bảng điểm rồi xem lại danh sách.`,
    `${resting.length} of ${state.list.length} courses here depend on you passing ${names(waiting)} this term. Update your transcript when grades arrive, then check the list again.`);
}

function warningsBox() {
  const assumption = assumptionText();
  if (!assumption && !state.warnings.length && !state.alerts.length) return null;
  const box = node('div', undefined, 'rp-note');
  box.setAttribute('role', 'note');
  const list = node('ul');
  if (assumption) list.append(node('li', assumption));
  state.warnings.forEach(text => list.append(node('li', serverText(text))));
  state.alerts.forEach(alert => {
    const affected = (alert.affected || []).map(nameOf).join(', ');
    const root = (english() && alert.root_name_en) || alert.root_name || alert.root_code;
    list.append(node('li', copy(`${root} chưa đăng ký được theo dữ liệu chương trình${affected ? `, ảnh hưởng tới ${affected}` : ''}. Hãy hỏi Khoa.`,
      `${root} cannot be taken under the curriculum data${affected ? `, which affects ${affected}` : ''}. Ask your faculty.`)));
  });
  box.append(node('strong', copy('Lưu ý cho danh sách này', 'About this list')), list);
  return box;
}

function listCard() {
  const box = card('rp-list');
  box.setAttribute('aria-busy', String(state.busy));
  const header = node('div', undefined, 'rp-list-head');
  const total = model.totalCredits(state.list);
  const sum = `${total} ${copy('tín chỉ', 'credits')}`;
  const target = total === state.settings.credits ? '' : copy(` (bạn chọn khoảng ${state.settings.credits})`, ` (you chose about ${state.settings.credits})`);
  const purpose = node('p', copy('Đổi hoặc bỏ môn không thích, rồi lưu lại', 'Swap or remove any course, then save'), 'rp-muted rp-purpose');
  // Phones show the short sentence, so the first course stays on the first screen.
  purpose.append(node('span', copy(' để dùng khi đăng ký', ' the list for registration'), 'rp-wide'), '.');
  header.append(node('h3', state.list.length ? copy(`${state.list.length} môn nên đăng ký`, `${state.list.length} courses to register for`) : copy('Các môn nên đăng ký', 'Courses to register for')),
    purpose);
  box.append(header);
  if (selectionMissing()) {
    box.append(node('p', state.board.selections.track_required && !state.settings.track
      ? copy('Chọn định hướng chuyên ngành ở trên để xem gợi ý.', 'Choose your curriculum track above to see suggestions.')
      : copy('Chọn hình thức tốt nghiệp ở trên để xem gợi ý.', 'Choose your graduation option above to see suggestions.'), 'rp-gap rp-prompt'));
    return box;
  }
  if (state.busy) box.append(node('p', state.list.length ? copy('Đang cập nhật danh sách…', 'Updating the list…') : copy('Đang chọn môn cho bạn…', 'Choosing your courses…'), 'rp-busy'));
  for (const id of SECTIONS) {
    const group = state.list.filter(course => sectionOf(course) === id);
    if (group.length) box.append(node('h4', sectionTitle(id), 'rp-section'), ...group.map(courseRow));
  }
  if (!state.list.length && !state.busy && state.revision) {
    const empty = node('div', undefined, 'rp-empty');
    empty.append(node('strong', copy('Chưa có môn nào trong danh sách.', 'No course in the list.')));
    [...state.emptyReason, ...state.warnings].forEach(text => empty.append(node('p', serverText(text), 'rp-muted')));
    box.append(empty);
  }
  const gap = gapBox();
  if (gap) box.append(gap);
  const add = addSection(Boolean(gap?.querySelector('[data-key="gap-add"]')));
  if (add) box.append(add);
  const warnings = state.list.length && !state.busy ? warningsBox() : null;
  if (warnings) box.append(warnings);
  const terms = Math.ceil((remainingCredits() || 0) / state.settings.credits);
  box.append(node('p', `${terms ? copy(`Ước tính theo tín chỉ: ${state.studying.length ? 'nếu qua hết môn đang học và ' : 'nếu '}học đều ${state.settings.credits} tín chỉ mỗi kỳ, bạn còn khoảng ${terms} kỳ, tính cả ${termLabel()}. `,
    `Estimate by credits only: ${state.studying.length ? 'if you pass your current courses and take' : 'taking'} ${state.settings.credits} credits a term, about ${terms} ${terms > 1 ? 'terms remain' : 'term remains'}, including ${termLabel()}. `) : ''}${copy('Chưa biết môn nào sẽ mở lớp, hãy xem lịch của trường khi đăng ký.', 'Course offerings are not known yet; check the timetable when registering.')}`, 'rp-footnote'));

  const footer = node('div', undefined, 'rp-footer');
  const isSaved = Boolean(state.saved && !state.savedGone && state.list.length && !selectionMissing()
    && state.saved.signature === model.planSignature(payloadNow()));
  const blocked = !state.list.length || state.busy || state.saving || !state.revision || total > 30
    || state.list.some(blockerFor);
  footer.append(node('span', total > 30 ? copy(`${sum} · quá 30 tín chỉ, chưa lưu được`, `${sum} · over 30, cannot save`) : sum + target, 'rp-total'),
    button('save', state.saving ? copy('Đang lưu…', 'Saving…') : isSaved ? copy('Đã lưu', 'Saved') : copy('Lưu danh sách', 'Save list'),
      save, 'rp-btn rp-primary', blocked || isSaved));
  box.append(footer);
  return box;
}

// It opens at the end of the list, behind the sticky save bar, so bring it into view.
function openAdd() {
  state.addOpen = true;
  state.focus = 'add-search';
  render();
  view.querySelector('.rp-add')?.scrollIntoView({block: 'center'});
}
function addSection(offered) {
  // The "credits short" line already carries the button.
  if (offered && !state.addOpen) return null;
  const box = node('div', undefined, 'rp-add');
  const toggle = button('add-open', `${state.addOpen ? '−' : '+'} ${copy('Thêm môn khác', 'Add another course')}`, () => {
    if (!state.addOpen) { openAdd(); return; }
    state.addOpen = false;
    state.focus = 'add-open';
    render();
  }, 'rp-link');
  toggle.setAttribute('aria-expanded', String(state.addOpen));
  box.append(toggle);
  if (!state.addOpen) return box;
  const find = searchInput('add-search', copy('Tìm môn để thêm', 'Search a course to add'), state.addQuery);
  const results = node('div');
  const option = (course, key) => {
    const row = node('div', undefined, 'rp-option');
    row.dataset.option = course.code;
    const info = node('div');
    info.append(node('strong', nameOf(course)), node('div', `${course.code} · ${course.credits} ${copy('tín chỉ', 'credits')} · ${course.requirement_type === 'elective' ? copy('tự chọn', 'elective') : copy('bắt buộc', 'required')}`, 'rp-meta'));
    const add = button(key, copy('Thêm', 'Add'), () => addSuggested(model.toCourse(course, state.board), 'add-search'), 'rp-btn', state.busy || state.saving || !state.revision);
    add.setAttribute('aria-label', `${copy('Thêm', 'Add')} ${nameOf(course)}`);
    row.append(info, add);
    return row;
  };
  const fill = () => {
    const {ready, locked} = model.addPanel(state.board, {studying: state.studying, list: state.list, query: state.addQuery});
    const wanted = state.addQuery.trim();
    const best = wanted || gapCredits() < 2 ? [] : state.fill?.rows || [];
    const others = ready.filter(course => !best.some(item => item.code === course.code));
    results.replaceChildren();
    if (best.length) results.append(node('h4', copy(`Hợp để bù ${gapCredits()} tín chỉ`, `Good for the missing ${gapCredits()} credits`)), ...best.map(course => option(course, `fill:${course.code}`)));
    if (others.length) results.append(node('h4', best.length ? copy('Môn khác', 'Other courses') : copy('Kỳ sau học được', 'Possible next term')), ...others.slice(0, wanted ? 8 : 4).map(course => option(course, `add:${course.code}`)));
    if (!ready.length) results.append(node('p', wanted ? copy('Không có môn nào khớp để thêm.', 'No matching course to add.') : copy('Không còn môn nào thêm được.', 'No other course can be added.'), 'rp-muted'));
    // Courses that must wait only matter to someone looking for one of them.
    if (!wanted || !locked.length) return;
    results.append(node('h4', copy('Kỳ sau chưa học được', 'Not possible next term')));
    locked.slice(0, 6).forEach(({course, missing}) => {
      const row = node('div', undefined, 'rp-option rp-locked');
      row.dataset.locked = course.code;
      const before = missing.map(clause => clause.map(nameFor).join(copy(' hoặc ', ' or '))).join(copy(' và ', ' and '));
      const info = node('div');
      info.append(node('span', nameOf(course)), node('div', copy(`Cần học xong ${before} trước`, `Finish ${before} first`), 'rp-meta'));
      row.append(info);
      results.append(row);
    });
  };
  find.addEventListener('input', () => { state.addQuery = find.value; fill(); });
  fill();
  box.append(find, results);
  return box;
}

function mainView() {
  const sub = node('p', undefined, 'rp-muted');
  if (progressText()) sub.append(node('span', `${progressText()}. `, 'rp-wide'));
  sub.append(`${state.studying.length ? copy(`Đang học: ${names(state.studying.map(courseByCode))}.`, `Taking now: ${names(state.studying.map(courseByCode))}.`) : copy('Kỳ này không học môn nào.', 'Taking no course now.')} `,
    button('edit-study', copy('Sửa môn đang học', 'Edit current courses'), () => {
      abortAll(); state.editing = true; state.focus = 'ask-search'; render();
    }, 'rp-link'));
  const [toggle, bar] = settingsBar();
  const parts = [heading(sub, toggle), bar];
  if (state.message) {
    const box = node('div', undefined, 'rp-message');
    box.tabIndex = -1; box.dataset.key = 'message';
    box.append(node('span', state.message));
    if (state.history.length) box.append(button('undo', copy('Hoàn tác', 'Undo'), undo, 'rp-link', state.saving));
    parts.push(box);
  }
  if (state.error) {
    const box = node('div', undefined, 'rp-error');
    box.setAttribute('role', 'alert');
    box.append(node('span', state.error.text), button('retry', copy('Thử lại', 'Retry'), retry));
    parts.push(box);
  }
  parts.push(listCard(), toolsButton('tools-end', 'rp-tools-end'));
  return parts;
}

function render() {
  const active = document.activeElement;
  const inside = view.contains(active);
  const key = state.focus || (inside ? active.dataset.key : '');
  const caret = inside && active.matches('input') ? [active.selectionStart, active.selectionEnd] : null;
  const mayFocus = inside || Boolean(state.focus);
  let parts = [];
  if (state.account) parts = stateView() || (!state.answered || state.editing ? askView() : mainView());
  view.replaceChildren(...parts);
  if (mayFocus && key) {
    const find = name => view.querySelector(`[data-key="${CSS.escape(name)}"]`);
    const target = find(key);
    // A requested target may not exist yet (still loading); keep asking until it does.
    if (target) { state.focus = ''; target.focus({preventScroll: true}); }
    else find('title')?.focus({preventScroll: true});
    if (target && caret && target.matches('input')) target.setSelectionRange(...caret);
  }
  persist();
  maybeFill();
}

/* ---------- state from the rest of the app ---------- */

// Saved plans for the term being studied preselect its courses until the student touches them.
function preselect(board) {
  const known = model.boardRows(board);
  state.studying = state.studying.filter(code => known.has(code));
  if (live.plansLoading) return;
  if (!state.answered && !state.touched) {
    const candidates = new Set(model.studyingCandidates(board).map(course => course.code));
    state.studying = model.plannedStudying(live.savedPlans, term()).filter(code => candidates.has(code)).slice(0, 30);
  }
  state.ready = true;
}

// Take over the board once it was loaded with this page's track and graduation option.
function adopt() {
  const board = live.board;
  if (!board?.courses || live.loading || live.failed) return;
  const {settings} = state;
  if (board.selections?.track_required && !(board.selections.tracks || []).some(track => track.id === settings.track)) {
    settings.track = (board.selections.tracks || []).some(track => track.id === live.track) ? live.track : '';
  }
  if (!board.selections?.track_required) settings.track = live.track || '';
  const paths = model.pathsFor(board, settings.track);
  if (!paths.some(path => path.id === settings.path)) {
    settings.path = paths.some(path => path.id === live.path) ? live.path
      : model.recommendedPath(paths, gpaFacts().current, gpaFacts().threshold);
  }
  const range = model.creditRange(board.progress?.total?.required_credits);
  settings.credits = Math.min(range.max, Math.max(range.min, settings.credits));
  if ((live.track || '') !== settings.track || (live.path || '') !== settings.path) {
    const key = `${settings.track}|${settings.path}|${board.context_revision}`;
    if (state.ensured !== key) {
      state.ensured = key;
      sendBoard(settings.credits, settings.track, settings.path).catch(() => {});
    } else if (!state.ready) preselect(board); // Asked once and nothing is loading: no matching board is coming.
    // Availability still works from the first board until the matching one arrives.
    state.board ||= board;
    return;
  }
  state.board = board;
  // In step again, so a later difference may be corrected again.
  state.boardKey = `${settings.track}|${settings.path}`;
  state.ensured = '';
  preselect(board);
}

// Restore or (re)build the list when the current board asks for it.
function advance() {
  const board = state.board;
  if (!board || !state.answered || state.editing || state.busy || state.saving || live.loading
      || document.documentElement.dataset.view !== 'tab-recommend' || model.planningBlocked(board)
      || selectionMissing() || (live.track || '') !== state.settings.track || (live.path || '') !== state.settings.path) return;
  if (state.restore) {
    const {list, revision} = state.restore;
    state.restore = null;
    if (revision === board.context_revision) { state.list = list; state.revision = revision; render(); return; }
    generate();
  } else if (state.revision !== board.context_revision && state.failedRevision !== board.context_revision) {
    generate();
  }
}

function watchSavedPlan() {
  // The list is briefly empty while it reloads, so keep the id; save() checks existence itself.
  const present = Boolean(state.saved) && (live.savedPlans || []).some(plan => plan.id === state.saved.id);
  if (present) state.savedSeen = true;
  state.savedGone = !present && state.savedSeen;
}

function sync() {
  live = window.workspacePlanning?.snapshot() || {};
  const account = window.systemAuth?.account?.account_id || '';
  if (account !== state.account) reset(account);
  if (!live.sourceAvailable) { abortAll(); state.board = null; state.boardKey = ''; render(); return; }
  if (changedElsewhere()) {
    state.boardKey = `${live.track || ''}|${live.path || ''}`;
    takeOver({trackId: live.track || '', pathId: live.path || ''});
  }
  adopt();
  watchSavedPlan();
  render();
  if (!live.board && !live.loading && !live.failed && document.documentElement.dataset.view === 'tab-recommend') {
    window.workspacePlanning.configure({credits: state.settings.credits, ownList: true}).catch(() => {});
    return;
  }
  advance();
}

function start() {
  document.getElementById('recommendation-workspace').hidden = true;
  host.hidden = false;
  // The page writes both languages itself; keep the DOM translator away from course names.
  host.dataset.llmNarrative = 'true';
  announcer = node('div', '', 'sr-only');
  announcer.setAttribute('role', 'status');
  announcer.setAttribute('aria-live', 'polite');
  view = node('div', undefined, 'rp-view');
  host.append(announcer, view);
  for (const name of ['workspace:planning-state', 'workspace:navigate', 'workspace:gpa-state', 'workspace:account-change']) {
    document.addEventListener(name, sync);
  }
  document.addEventListener('workspace:session-expired', () => { reset(''); render(); });
  document.addEventListener('workspace:language-change', render);
  document.addEventListener('workspace:planning-applied', applied);
  sync();
}

if (host && optedIn()) start();
