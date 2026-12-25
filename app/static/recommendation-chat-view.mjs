/* DOM for the course-suggestion chat. No network and no course rules: the controller passes a view
   model to render() and receives the student's actions through the handlers. */
import {createStepsView} from './recommendation-chat-steps-view.mjs';
import {createRoadmapView} from './recommendation-chat-roadmap-view.mjs';
import {createChoicesView} from './recommendation-chat-choices-view.mjs';
import {createSlider} from './recommendation-chat-slider.mjs';

const TEXT = {
  vi: {
    title: 'Gợi ý kỳ tới', panel: 'Trò chuyện gợi ý môn học', tools: 'Phương án đã lưu', back: 'Quay lại trò chuyện',
    reset: 'Làm mới', swap: 'Đổi', drop: 'Bỏ', undo: 'Hoàn tác', kept: 'Đang giữ',
    view: 'Xem danh sách', other: 'Khác: tự điền…', otherLabel: 'Câu trả lời khác', find: 'Tìm theo tên hoặc mã môn…',
    findLabel: 'Tìm môn', send: 'Gửi', skip: 'Bỏ qua câu này', skipShort: 'Bỏ qua', stop: 'Dừng hỏi, xem danh sách',
    previous: 'Quay lại', done: 'Xong', next: 'Tiếp tục',
    picked: (kind, count, max) => kind === 'studying' ? `Đã chọn ${count} môn` : max ? `Đã chọn ${count}/${max}` : '',
    sideNote: 'Lưu danh sách kỳ tới, không gồm các kỳ sau.', more: count => `Còn ${count} môn khác, gõ để tìm.`, noMatch: 'Không tìm thấy môn khớp. Bấm Gửi để tôi đọc câu này.',
    retry: 'Thử lại', intro: 'Vài câu hỏi trước khi gợi ý',
    introText: 'Câu trả lời giúp chọn môn sát với bạn hơn. Câu nào chưa chắc, bạn cứ bỏ qua. Xong rồi bạn có thể nhắn tôi để đổi môn hay hỏi lý do.',
    introShort: 'Chưa chắc cứ bỏ qua; xong bạn nhắn tôi để đổi môn được.',
    placeholder: 'Nhắn: đổi môn 3, vì sao…', composer: 'Nhắn tin cho trợ lý', emptyList: 'Danh sách đang trống.',
    footnote: 'Gợi ý dựa trên bảng điểm và chương trình đào tạo của bạn. Chưa biết kỳ tới môn nào mở lớp.',
    dialogTitle: 'Làm mới gợi ý?', dialogText: 'Cuộc trò chuyện này sẽ được xóa và tôi hỏi lại từ đầu. Phương án đã lưu vẫn còn.',
    keep: 'Giữ lại',
    link: {lookup: 'Mở Tra cứu thông tin', tools: 'Xem phương án đã lưu', profile: 'Mở Hồ sơ của tôi'},
  },
  en: {
    title: 'Next-term suggestions', panel: 'Course suggestion chat', tools: 'Saved plans', back: 'Back to chat',
    reset: 'Start over', swap: 'Swap', drop: 'Remove', undo: 'Undo', kept: 'Kept',
    view: 'View list', other: 'Other: type it…', otherLabel: 'Another answer', find: 'Search by course name or code…',
    findLabel: 'Search courses', send: 'Send', skip: 'Skip this question', skipShort: 'Skip', stop: 'Stop asking, show the list',
    previous: 'Back', done: 'Done', next: 'Continue',
    picked: (kind, count, max) => kind === 'studying' ? `${count} selected` : max ? `${count} of ${max} selected` : '',
    sideNote: 'Saves the list for next term, not the later terms.', more: count => `${count} more courses, type to search.`, noMatch: 'No matching course. Press Send and I will read it.',
    retry: 'Try again', intro: 'A few questions first',
    introText: 'Your answers help pick courses that suit you. Skip any you are not sure about. Afterwards you can type to me to change courses or ask why.',
    introShort: 'Skip what you are unsure of; later, message me to change courses.',
    placeholder: 'Type: swap course 3, why…', composer: 'Message the assistant', emptyList: 'The list is empty.',
    footnote: 'Suggestions use your transcript and curriculum. Which courses will open next term is not known yet.',
    dialogTitle: 'Start over?', dialogText: 'This conversation will be deleted and I will ask again from the start. Saved plans are kept.',
    keep: 'Keep it',
    link: {lookup: 'Open Lookup', tools: 'View saved plans', profile: 'Open My profile'},
  },
};
const FIND_SHOWN = 14, FIND_SHOWN_INTRO = 20;

const el = (tag, cls, text) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined && text !== null) node.textContent = text;
  return node;
};
// Writing only real changes keeps the live region quiet and keeps carets where they are.
const setText = (node, text) => { if (node.textContent !== String(text ?? '')) node.textContent = text ?? ''; };
const setAttr = (node, name, value) => {
  if (value === null || value === undefined || value === false) node.removeAttribute(name);
  else if (node.getAttribute(name) !== String(value)) node.setAttribute(name, value);
};
const setHidden = (node, hidden) => { if (node.hidden !== Boolean(hidden)) node.hidden = Boolean(hidden); };
const fold = value => String(value ?? '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/g, 'd')
  .replace(/\s+/g, ' ').trim();

// Puts the wanted nodes in order without moving the ones already in place, so focus survives.
function arrange(parent, wanted) {
  for (const child of [...parent.children]) if (!wanted.includes(child)) child.remove();
  let cursor = parent.firstElementChild;
  for (const node of wanted) {
    if (node === cursor) cursor = cursor.nextElementSibling;
    else parent.insertBefore(node, cursor);
  }
}

export function createView(host, handlers) {
  let vm = null;
  let T = TEXT.vi;
  let keyboard = false;
  let acted = false;
  let records = [];          // one per message on screen: {key, node, parts}
  let question = null;       // the open question's elements
  let pendingScroll = null;
  let lastScroll = 0;
  let wasHidden = true;
  const coarse = window.matchMedia('(pointer: coarse)');
  const wide = window.matchMedia('(min-width: 1200px)');   // two columns, as in recommendation-chat-side.css

  host.dataset.llmNarrative = 'true';   // the view writes both languages itself; i18n.js must not rewrite it

  function button(cls, t, action) {
    const node = el('button', cls);
    node.type = 'button';
    if (t) node.dataset.t = t;
    if (action) node.addEventListener('click', event => {
      keyboard = event.detail === 0;
      acted = true;
      action();
    });
    return node;
  }

  /* ---------- frame ---------- */
  const toolbar = el('div', 'rc-toolbar');
  const title = el('div', 'rc-title');
  const heading = el('h2');
  const term = el('small');
  title.append(heading, term);
  const toolsButton = button('rc-bar-btn', 'tools', () => handlers.tools());
  toolsButton.dataset.key = 'tools';
  const newButton = button('rc-bar-btn', 'new', () => { dialog.showModal(); keep.focus(); });
  const bar = el('div', 'rc-bar');
  bar.append(toolsButton, newButton);
  toolbar.append(title, bar);

  const panel = el('section', 'rc-panel');
  const log = el('div', 'rc-log');
  log.setAttribute('role', 'log');
  log.setAttribute('aria-live', 'polite');
  log.tabIndex = 0;
  const thread = el('div', 'rc-thread');
  log.append(thread);

  const notice = el('div', 'rc-notice');
  const noticeTitle = el('h3');
  const noticeText = el('p');
  const noticeButton = button('rc-primary', 'notice', () => handlers.notice(noticeButton.dataset.v));
  notice.append(noticeTitle, noticeText, noticeButton);

  const foot = el('div', 'rc-foot');
  const dock = el('div', 'rc-dock');
  const summary = el('strong');
  const viewButton = button('rc-link', 'view', () => { acted = false; scrollToCard(); });
  const saveButton = button('rc-quiet-btn', 'save', () => handlers.save());
  dock.append(summary, viewButton, saveButton);
  const composer = el('form', 'rc-composer');
  composer.autocomplete = 'off';
  const input = el('input');
  input.id = 'composer';
  input.type = 'text';
  input.maxLength = 500;
  const send = el('button', 'rc-send');
  send.type = 'submit';
  send.dataset.t = 'send';
  const icon = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  icon.setAttribute('viewBox', '0 0 24 24');
  icon.setAttribute('fill', 'currentColor');
  icon.setAttribute('aria-hidden', 'true');
  const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
  path.setAttribute('d', 'M3 20.5 21 12 3 3.5v6.6L15 12 3 13.9z');
  icon.append(path);
  send.append(icon);
  send.addEventListener('click', event => { keyboard = event.detail === 0; });
  const syncSend = () => { send.disabled = !input.value.trim(); };
  input.addEventListener('input', syncSend);
  composer.addEventListener('submit', event => {
    event.preventDefault();
    const text = input.value.trim();
    if (!text || vm?.busy) return;
    acted = true;
    input.value = '';
    scope.open = false;   // the answer is read below it
    syncSend();
    handlers.send(text);
  });
  composer.append(input, send);
  syncSend();
  foot.append(dock, composer);
  // Wide screens: the list and the later terms stand beside the conversation instead of inside it.
  const side = el('aside', 'rc-side');
  side.dataset.t = 'side';
  const sideScroll = el('div', 'rc-side-scroll');
  sideScroll.tabIndex = 0;
  const sideFoot = el('div', 'rc-side-foot');
  const sideNote = el('small');
  sideFoot.append(sideNote);
  side.append(sideScroll, sideFoot);
  // What the chat is for: one folded line above the conversation, so it is seen wherever that is scrolled to.
  const scope = el('details', 'rc-scope');
  scope.dataset.t = 'scope';
  const scopeHead = el('summary');
  const scopeLead = el('span', 'rc-scope-lead');
  const scopeAsk = el('span');
  scopeHead.append(scopeLead, scopeAsk);
  const scopeBody = el('div', 'rc-bot');
  scope.append(scopeHead, scopeBody);
  panel.append(scope, log, notice, foot, side);

  const footnote = el('p', 'rc-footnote');

  const dialog = el('dialog', 'rc-dialog');
  dialog.dataset.t = 'reset-dialog';
  dialog.setAttribute('aria-labelledby', 'rc-reset-title');
  dialog.setAttribute('aria-describedby', 'rc-reset-text');
  const dialogTitle = el('h3');
  dialogTitle.id = 'rc-reset-title';
  const dialogText = el('p');
  dialogText.id = 'rc-reset-text';
  const keep = button('', 'reset-no', () => { acted = false; dialog.close(); });
  const confirmReset = button('rc-primary', 'reset-yes', () => { dialog.close(); handlers.reset(); });
  const dialogActions = el('div', 'rc-dialog-actions');
  dialogActions.append(keep, confirmReset);
  dialog.append(dialogTitle, dialogText, dialogActions);

  host.replaceChildren(toolbar, panel, footnote, dialog);

  const steps = createStepsView({onStep: kind => handlers.step(kind), press: button});
  const road = createRoadmapView({onRetry: () => handlers.road(), onCredits: credits => handlers.credits(credits), press: button});
  // Opening the block is no step of the conversation: the focus stays on its button.
  const choices = createChoicesView({onEdit: kind => handlers.edit(kind),
    press: (cls, t, action) => button(cls, t, () => { action(); if (t === 'choices-toggle') acted = false; })});
  choices.node.setAttribute('aria-live', 'off');
  const inSide = () => wide.matches && vm.stage === 'chat' && !vm.notice && Boolean(vm.card);

  /* ---------- the live list ---------- */
  const card = el('div', 'rc-card');
  card.dataset.t = 'list';
  const cardHead = el('div', 'rc-card-head');
  const cardTitle = el('h3');
  const cardTotal = el('span');
  cardHead.append(cardTitle, cardTotal);
  const rows = el('ul', 'rc-rows');
  const emptyRow = el('p', 'rc-empty');
  card.append(cardHead, rows, emptyRow);
  const rowNodes = new Map();

  function makeRow(code) {
    const node = el('li', 'rc-row');
    node.dataset.t = 'row';
    node.dataset.code = code;
    const main = el('div', 'rc-row-main');
    const head = el('span', 'rc-row-head');
    const name = el('span', 'rc-name');
    const tag = el('span', 'rc-tag');
    head.append(name, ' ', tag);
    const meta = el('span', 'rc-meta');
    const why = el('span', 'rc-why');
    const warn = el('span', 'rc-warn');
    main.append(head, meta, why, warn);
    const actions = el('div', 'rc-row-actions');
    const swap = button('rc-row-btn', 'swap', () => handlers.swap(code));
    const drop = button('rc-row-btn', 'drop', () => handlers.drop(code));
    actions.append(swap, drop);
    node.append(main, actions);
    return {node, name, tag, meta, why, warn, swap, drop};
  }

  function renderCard(data) {
    setText(cardTitle, data.title);
    setText(cardTotal, data.total);
    const wanted = data.rows.map(course => {
      let row = rowNodes.get(course.code);
      if (!row) rowNodes.set(course.code, row = makeRow(course.code));
      setText(row.name, course.name);
      setText(row.tag, course.kept ? T.kept : '');
      setHidden(row.tag, !course.kept);
      setText(row.meta, course.meta);
      setText(row.why, course.why);
      setHidden(row.why, !course.why);
      setText(row.warn, course.warn || '');
      setHidden(row.warn, !course.warn);
      setText(row.swap, T.swap);
      setText(row.drop, T.drop);
      setAttr(row.swap, 'aria-label', `${T.swap} ${course.name}`);
      setAttr(row.drop, 'aria-label', `${T.drop} ${course.name}`);
      return row.node;
    });
    for (const code of rowNodes.keys()) if (!data.rows.some(course => course.code === code)) rowNodes.delete(code);
    arrange(rows, wanted);
    setText(emptyRow, typeof data.empty === 'string' && data.empty ? data.empty : T.emptyList);
    setHidden(emptyRow, data.rows.length > 0);
  }

  /* ---------- messages ---------- */
  // Parts that can change on an old message (the card leaving, the undo button) are not part of its identity.
  // Nor are the words of a message that is still being written.
  const identity = message => message.token ? `written:${message.token}`
    : JSON.stringify([message.who, message.q || '', message.text || '', message.items || []]);

  function part(record, key, sig, make) {
    let found = record.parts.get(key);
    if (!found || found.sig !== sig) record.parts.set(key, found = {sig, node: make()});
    return found.node;
  }

  function renderStudent(record, message) {
    arrange(record.node, [part(record, 'text', message.text || '', () => el('p', 'rc-bubble', message.text))]);
  }

  // The lines to come are drawn in the size of the prepared words, so the list below hardly moves when they arrive.
  function writingNode(label, text) {
    const node = el('div', 'rc-writing');
    node.dataset.t = 'writing';
    const lines = el('p', 'rc-writing-lines');
    lines.setAttribute('aria-hidden', 'true');
    lines.append(el('span', '', text));
    node.append(el('span', 'rc-writing-label', label), lines);
    return node;
  }

  function renderBot(record, message, undo) {
    const wanted = [];
    if (message.q) wanted.push(part(record, 'q', message.q, () => el('p', 'rc-asked', message.q)));
    const {writing} = message, text = writing ? writing.lead : message.text;
    if (text) wanted.push(part(record, 'text', text, () => {
      const said = el('div', 'rc-said');
      said.append(...text.split(/\n{2,}/).map(lines => el('p', '', lines)));
      return said;
    }));
    if (writing) wanted.push(part(record, 'writing', writing.label, () => writingNode(writing.label, message.text)));
    if (message.items?.length) wanted.push(part(record, 'items', JSON.stringify(message.items), () => {
      const list = el('ul', 'rc-items');
      for (const item of message.items) {
        const row = el('li');
        if (item.head) row.append(el('strong', '', item.head), ' ');
        row.append(item.text ?? '');
        list.append(row);
      }
      return list;
    }));
    if (message.card && vm.card && !inSide()) wanted.push(card, ...(vm.road ? [road.node] : []));
    if (message.line) {
      const old = part(record, 'line', message.line, () => {
        const node = el('div', 'rc-old');
        node.dataset.t = 'old';
        node.append(el('span', '', message.line));
        return node;
      });
      let back = old.querySelector('button');
      if (undo && !back) old.append(back = button('rc-link', 'undo', () => handlers.undo()));
      if (undo) setText(back, T.undo);
      else back?.remove();
      wanted.push(old);
    }
    (message.quiet || []).forEach((text, index) => {
      if (text) wanted.push(part(record, `quiet${index}`, text, () => el('p', 'rc-hush', text)));
    });
    if (message.link && T.link[message.link]) {
      const wrap = part(record, 'link', message.link, () => {
        const id = message.link;
        const outer = el('span', 'rc-linkwrap');
        outer.dataset.t = 'link';
        outer.dataset.v = id;
        outer.append(button('rc-quiet-btn', null, () => handlers.link(id)));
        return outer;
      });
      setText(wrap.firstElementChild, T.link[message.link]);
      wanted.push(wrap);
    }
    setAttr(record.node, 'data-t', message.resumed ? 'resumed' : null);
    arrange(record.node, wanted);
  }

  function renderMessages(messages) {
    const lastLine = messages.findLastIndex(message => message.line);
    const fresh = [];
    let from = 0;
    records = messages.map((message, index) => {
      const key = identity(message);
      let found = -1;
      for (let i = from; i < records.length; i++) if (records[i].key === key) { found = i; break; }
      let record;
      if (found >= 0) { record = records[found]; from = found + 1; }
      else {
        record = {key, parts: new Map(), node: el('div', `rc-msg ${message.who === 'user' ? 'rc-student' : 'rc-bot'}`)};
        fresh.push(record.node);
      }
      if (message.who === 'user') renderStudent(record, message);
      else renderBot(record, message, Boolean(vm.undoable) && index === lastLine);
      return record;
    });
    return fresh;
  }

  /* ---------- the open question ---------- */
  const tickedIds = q => q.rows.filter(row => row.box?.checked).map(row => row.id);

  function buildQuestion(spec) {
    const root = el('div', 'rc-question');
    root.dataset.t = 'question';
    root.dataset.q = spec.kind;
    root.setAttribute('role', 'group');
    const intro = vm.stage === 'intro';
    const q = {root, intro, key: spec.key, kind: spec.kind, find: Boolean(spec.find), sig: {}, rows: [], notice: ''};
    q.alert = el('p', 'rc-intro-notice');
    q.title = el('p', 'rc-q-title');
    q.hint = el('p', 'rc-hint');
    q.more = el('p', 'rc-hint rc-intro-more');
    q.options = el('div', 'rc-options');
    q.form = el('form', 'rc-other');
    q.input = el('input');
    q.input.type = 'text';
    q.input.dataset.t = 'other';
    q.input.maxLength = 500;
    q.input.autocomplete = 'off';
    q.go = el('button');
    q.go.type = 'submit';
    q.go.dataset.t = 'other-send';
    q.go.addEventListener('click', event => { keyboard = event.detail === 0; });
    q.form.append(q.input, q.go);
    q.form.addEventListener('submit', event => {
      event.preventDefault();
      const text = q.input.value.trim();
      if (!text || vm.busy) return;
      acted = true;
      handlers.other(text, tickedIds(q));
    });
    q.input.addEventListener('input', () => { if (q.find) filterOptions(q); });
    q.slider = spec.slider ? createSlider({press: button, onInput: value => { acted = false; handlers.slide(value); }}) : null;
    if (q.slider) {
      q.options = q.slider.node;
      q.frame = el('p', 'rc-slider-frame');
      q.frame.dataset.t = 'credits-frame';
      q.slider.node.append(q.frame);
    }
    q.done = button('rc-primary rc-done', 'done', () => handlers.done(q.slider ? q.slider.value() : tickedIds(q)));
    q.none = button('rc-quiet-btn', 'none', () => handlers.none());
    q.buttons = el('div', 'rc-q-buttons');
    q.buttons.append(q.done, q.none);
    q.links = el('div', 'rc-q-links');
    root.append(q.title, q.hint);
    q.count = el('span', 'rc-intro-count');
    // Before the chat the buttons stay in a row of their own at the bottom of the screen.
    if (intro) {
      const actions = el('div', 'rc-intro-actions');
      actions.dataset.t = 'question-actions';
      q.buttons.replaceChildren(q.count, q.none, q.done);
      actions.append(q.links, q.buttons);
      root.append(...(q.find ? [q.form, q.options] : [q.options, q.form]), q.more, actions);
    } else if (q.find) root.append(q.form, q.options, q.more, q.buttons, q.links);
    else root.append(q.options, q.form, q.buttons, q.links);
    // The notice stays above the question it is about.
    q.block = el('div', 'rc-ask');
    q.block.append(q.alert, root);
    return q;
  }

  // While an answer is being worked on the question stays readable but takes no clicks.
  function limitOptions(q) {
    const max = vm.question?.multi;
    const off = Boolean(vm.busy);
    const count = tickedIds(q).length;
    for (const row of q.rows) {
      if (!row.box) { row.node.disabled = off; continue; }
      const full = !row.box.checked && Boolean(max) && count >= max;
      row.box.disabled = off || full;
      row.node.classList.toggle('rc-disabled', row.box.disabled);
    }
    setText(q.count, count ? T.picked(q.kind, count, typeof max === 'number' ? max : 0) : '');
    q.done.disabled = off || (q.find && count === 0);
    q.none.disabled = off;
    q.go.disabled = off;
    for (const node of q.links.children) node.disabled = off;
  }

  // Runs on typing and when the caller changes the ticks, so ticking a box never moves or hides a row.
  function filterOptions(q) {
    const limit = q.intro ? FIND_SHOWN_INTRO : FIND_SHOWN;
    const needle = fold(q.input.value);
    let shown = 0;
    let rest = 0;
    let matches = 0;
    for (const row of q.rows) {
      let visible;
      if (needle) {
        const match = row.search.includes(needle);
        if (match) matches++;
        visible = match || Boolean(row.box?.checked);
      } else {
        visible = shown < limit || Boolean(row.box?.checked);
        if (shown < limit) shown++;
        else if (!visible) rest++;
      }
      setHidden(row.node, !visible);
    }
    setText(q.more, needle ? (matches ? '' : T.noMatch) : (rest ? T.more(rest) : ''));
    setHidden(q.more, !q.more.textContent);
  }

  function buildOptions(q, spec, ticked) {
    q.rows = spec.options.map(option => {
      const id = String(option.id);
      let node;
      let box = null;
      const words = el('span', '', option.label);
      if (option.sub) words.append(el('small', '', option.sub));
      if (spec.multi) {
        node = el('label', 'rc-option');
        box = el('input');
        box.type = 'checkbox';
        box.value = id;
        box.checked = ticked.includes(id);
        box.addEventListener('change', () => limitOptions(q));
        node.append(box, words);
      } else {
        node = button('rc-option', null, () => handlers.option(option.id));
        node.append(words);
      }
      node.dataset.t = 'option';
      node.dataset.v = id;
      return {id, node, box, search: fold(`${option.label} ${option.sub || ''} ${id}`)};
    });
    q.options.replaceChildren(...q.rows.map(row => row.node));
  }

  function renderQuestion(spec) {
    const isNew = !question || question.key !== spec.key || question.kind !== spec.kind;
    if (isNew) question = buildQuestion(spec);
    const q = question;
    setAttr(q.root, 'aria-label', spec.title);
    for (const [node, text] of [[q.alert, spec.notice], [q.title, spec.title], [q.hint, spec.hint]]) {
      setText(node, text || '');
      setHidden(node, !text);
    }
    const options = JSON.stringify([spec.options, Boolean(spec.multi)]);
    const wantedTicks = (spec.checked || []).map(String);
    const checked = JSON.stringify(wantedTicks);
    const ticksChanged = q.sig.checked !== checked;
    if (q.slider) {
      q.slider.render({...spec.slider, value: spec.value, label: spec.title, off: Boolean(vm.busy)});
      setText(q.frame, spec.note || '');   // the line keeps its room, so nothing moves under the thumb
    }
    else if (q.sig.options !== options) {
      buildOptions(q, spec, ticksChanged ? wantedTicks : tickedIds(q));
    } else if (ticksChanged) {
      for (const row of q.rows) if (row.box) row.box.checked = wantedTicks.includes(row.id);
    }
    if (q.find && (ticksChanged || q.sig.options !== options || q.sig.lang !== vm.lang)) filterOptions(q);
    Object.assign(q.sig, {options, checked, lang: vm.lang});
    for (const row of q.rows) {
      if (row.box) continue;
      const pressed = spec.pressed !== undefined && spec.pressed !== null && String(spec.pressed) === row.id;
      setAttr(row.node, 'aria-pressed', pressed ? 'true' : null);
    }
    setHidden(q.more, !q.find || !q.more.textContent);
    setAttr(q.input, 'placeholder', q.find ? T.find : T.other);
    setAttr(q.input, 'aria-label', q.find ? T.findLabel : T.otherLabel);
    setText(q.go, T.send);
    setText(q.done, q.intro ? T.next : T.done);
    setHidden(q.form, Boolean(q.slider));   // the slider reaches every number there is to type
    setHidden(q.done, !spec.multi && !q.slider);
    setText(q.none, spec.none || '');
    setHidden(q.none, !spec.none);
    setHidden(q.buttons, !spec.multi && !spec.none && !q.slider);
    const links = JSON.stringify([vm.lang, spec.skip, spec.stop, spec.back]);
    if (q.sig.links !== links) {
      q.sig.links = links;
      const wanted = [];
      const link = (t, text, action) => {
        const node = button('rc-link', t, action);
        node.textContent = text;
        wanted.push(node);
      };
      if (spec.back && q.intro) link('back', T.previous, () => handlers.back());
      if (spec.skip) link('skip', spec.stop ? T.skip : T.skipShort, () => handlers.skip());
      if (spec.stop) link('stop', T.stop, () => handlers.stop());
      if (spec.back && !q.intro) link('back', T.previous, () => handlers.back());
      q.links.replaceChildren(...wanted);
    }
    limitOptions(q);
    setAttr(q.root, 'aria-busy', vm.busy ? 'true' : null);
    return isNew;
  }

  /* ---------- what the chat is for ---------- */
  let scopeKey = '';
  function renderScope(data) {
    const key = JSON.stringify(data);
    if (key === scopeKey) return;
    scopeKey = key;
    const cut = data.summary.lastIndexOf('. ') + 1;   // phones show only the question
    setText(scopeLead, data.summary.slice(0, cut));
    setText(scopeAsk, data.summary.slice(cut));
    const list = el('ul', 'rc-items');
    for (const item of data.items) {
      const row = el('li');
      row.append(el('strong', '', item.head), ' ', item.text);
      list.append(row);
    }
    const link = button('rc-quiet-btn', null, () => handlers.link(data.link));
    link.textContent = T.link[data.link];
    const wrap = el('span', 'rc-linkwrap');
    wrap.append(link);
    scopeBody.replaceChildren(el('p', '', data.text), list, ...data.quiet.map(line => el('p', 'rc-hush', line)), wrap);
  }

  /* ---------- the rest of the thread ---------- */
  const introBox = el('div', 'rc-intro');
  const introHead = el('div', 'rc-intro-head');
  const introTitle = el('h3');
  const introText = el('p', 'rc-intro-long');
  const introShort = el('p', 'rc-intro-short');   // where the long sentence has no room
  introHead.append(introTitle, introText, introShort);
  const chips = el('div', 'rc-chips');
  const chipNodes = new Map();
  const busy = el('p', 'rc-wait');
  const errorBox = el('div', 'rc-error');
  errorBox.setAttribute('role', 'alert');
  const errorText = el('p');
  const retry = button('rc-quiet-btn', 'retry', () => handlers.retry());
  errorBox.append(errorText, retry);

  function renderChips(list) {
    const wanted = list.map(chip => {
      let node = chipNodes.get(chip.id);
      if (!node) {
        node = button('rc-chip', chip.id === 'ask' ? 'ask' : 'chip', () => handlers.chip(chip.id));
        node.dataset.v = chip.id;
        chipNodes.set(chip.id, node);
      }
      setText(node, chip.label);
      return node;
    });
    for (const id of chipNodes.keys()) if (!list.some(chip => chip.id === id)) chipNodes.delete(id);
    arrange(chips, wanted);
  }

  /* ---------- scrolling and focus: only the log ever scrolls ---------- */
  // On a large screen the choices stay in view above the messages, so what is scrolled to starts below them.
  const pinned = () => choices.node.isConnected && getComputedStyle(choices.node).position === 'sticky' ? choices.head.offsetHeight + 8 : 0;
  const offsetIn = node => node.getBoundingClientRect().top - log.getBoundingClientRect().top + log.scrollTop - pinned();

  function applyScroll() {
    if (!pendingScroll || !log.clientHeight) return;
    const {type, node} = pendingScroll;
    pendingScroll = null;
    if (type === 'top') log.scrollTop = 0;
    else if (type === 'end') log.scrollTop = log.scrollHeight;
    else if (type === 'after' && node?.isConnected) {
      // A remark that came later: show it if there is room, but never push away the message it belongs to.
      const before = node.previousElementSibling || node;
      log.scrollTop = Math.max(log.scrollTop, Math.min(log.scrollHeight - log.clientHeight, offsetIn(before) - 10));
    } else if (node?.isConnected) {
      let top = offsetIn(node);
      if (type === 'nearest') {
        if (top >= log.scrollTop && top + node.offsetHeight <= log.scrollTop + log.clientHeight) return;
      } else {
        const before = node.previousElementSibling;
        if (before?.classList.contains('rc-student') && top + node.offsetHeight - offsetIn(before) <= log.clientHeight - 16) top = offsetIn(before);
      }
      log.scrollTop = Math.max(0, top - 10);
    }
    lastScroll = log.scrollTop;
  }
  function scroll(type, node) {
    pendingScroll = {type, node};
    applyScroll();
  }
  log.addEventListener('scroll', () => { if (log.clientHeight) lastScroll = log.scrollTop; }, {passive: true});
  // A conversation restored while the tab is hidden is positioned when it is first shown.
  new ResizeObserver(() => {
    const hidden = !log.clientHeight;
    if (!hidden && pendingScroll) applyScroll();
    else if (!hidden && wasHidden) log.scrollTop = lastScroll;
    wasHidden = hidden;
  }).observe(log);

  function scrollToCard() {
    if (sideScroll.contains(card)) sideScroll.scrollTop = 0;
    else if (card.isConnected) log.scrollTop = Math.max(0, offsetIn(card) - 10);
  }
  // The student asked about the later terms: open them, and bring them into view beside the chat.
  function revealRoad() {
    road.reveal();
    if (sideScroll.contains(road.node)) sideScroll.scrollTop += road.node.getBoundingClientRect().top - sideScroll.getBoundingClientRect().top;
  }
  function focusComposer() {
    input.focus({preventScroll: true});
  }
  function moveFocus(newQuestion) {
    const active = document.activeElement;
    // Never take focus away from something the student has moved on to.
    if (active && active !== document.body && !host.contains(active)) return;
    if (dialog.open || vm.toolsOpen) return;
    const first = newQuestion && question?.options.querySelector('.rc-option:not([hidden]), input[type=range]');
    if (keyboard && first) (first.querySelector('input') || first).focus({preventScroll: true});
    else if (vm.stage === 'chat' && !coarse.matches) focusComposer();
  }

  /* ---------- render ---------- */
  function render(next) {
    const previous = vm;
    vm = next;
    T = TEXT[vm.lang] || TEXT.vi;
    const intro = vm.stage === 'intro';
    setAttr(host, 'data-stage', vm.stage);
    setAttr(host, 'data-tools', vm.toolsOpen ? 'open' : null);
    setAttr(host, 'lang', vm.lang);

    setText(heading, T.title);
    setText(term, vm.term || '');
    setText(toolsButton, vm.toolsOpen ? T.back : T.tools);
    setText(newButton, T.reset);
    setHidden(newButton, intro || Boolean(vm.notice));
    setAttr(panel, 'aria-label', T.panel);
    setHidden(panel, vm.toolsOpen);
    setText(footnote, T.footnote);
    setHidden(footnote, vm.toolsOpen);

    if (vm.scope) renderScope(vm.scope);
    else scope.open = false;
    setHidden(scope, !vm.scope || Boolean(vm.notice));
    setHidden(log, Boolean(vm.notice));
    setHidden(notice, !vm.notice);
    if (vm.notice) {
      setText(noticeTitle, vm.notice.title);
      setText(noticeText, vm.notice.text);
      setHidden(noticeButton, !vm.notice.action);
      noticeButton.dataset.v = vm.notice.action?.id || '';
      setText(noticeButton, vm.notice.action?.label || '');
    }

    setHidden(foot, intro || Boolean(vm.notice));
    const beside = inSide();
    setHidden(side, !beside);
    setHidden(dock, !vm.card || beside);
    if (saveButton.parentElement !== (beside ? sideFoot : dock)) (beside ? sideFoot : dock)[beside ? 'prepend' : 'append'](saveButton);
    saveButton.className = beside ? 'rc-primary' : 'rc-quiet-btn';
    setText(sideNote, T.sideNote);
    setAttr(side, 'aria-label', vm.card?.title || '');
    setText(summary, vm.dock?.summary || '');
    setText(viewButton, T.view);
    setText(saveButton, vm.dock?.saveLabel || '');
    saveButton.disabled = Boolean(vm.dock?.saveOff);
    setAttr(input, 'placeholder', T.placeholder);
    setAttr(input, 'aria-label', T.composer);
    setAttr(send, 'aria-label', T.send);

    setText(dialogTitle, T.dialogTitle);
    setText(dialogText, T.dialogText);
    setText(keep, T.keep);
    setText(confirmReset, T.reset);
    if (dialog.open && (intro || vm.notice)) dialog.close();

    // A notice means there is no conversation to show (loading, another account): drop it all.
    if (vm.notice) {
      records = [];
      question = null;
      rowNodes.clear();
      rows.replaceChildren();
      thread.replaceChildren();
      input.value = '';
      syncSend();
      pendingScroll = null;
      acted = false;
      return;
    }

    const restoring = !previous || Boolean(previous.notice);
    const fromIntro = previous?.stage === 'intro' && !intro;
    if (vm.card) renderCard(vm.card);
    else card.remove();
    if (vm.road) road.update(vm.road, {side: beside, lang: vm.lang});
    else road.node.remove();
    if (beside) arrange(sideScroll, [card, ...(vm.road ? [road.node] : [])]);
    const fresh = renderMessages(vm.messages || []);

    let newQuestion = false;
    let returned = false;
    let alerted = null;
    if (vm.question) {
      returned = Boolean(question) && !question.block.isConnected;
      newQuestion = renderQuestion(vm.question);
      const text = vm.question.notice || '';
      if (text && (text !== question.notice || returned)) alerted = question.alert;
      question.notice = text;
    } else if (!vm.busy) question = null;   // kept while busy, so typed text and ticks come back with it
    const asked = vm.question ? question.block : null;

    setText(busy, vm.busy || '');
    setText(errorText, vm.error?.text || '');
    setText(retry, T.retry);
    renderChips(vm.chips || []);

    const tail = [];
    if (vm.busy) tail.push(busy);
    if (vm.error) tail.push(errorBox);
    if (intro) {
      setText(introTitle, T.intro);
      setText(introText, T.introText);
      setText(introShort, T.introShort);
      if (vm.guide) steps.update(vm.guide, vm.lang);
      const first = !vm.guide?.steps.length || vm.guide.steps[0].state === 'now';
      arrange(introBox, [...(vm.guide ? [steps.steps] : []), ...(first ? [introHead] : []), ...(asked ? [asked] : []), ...tail,
        ...(vm.guide ? [steps.side] : [])]);
      arrange(thread, [...records.map(record => record.node), introBox]);
    } else {
      choices.render(vm.choices, {off: Boolean(vm.busy)});
      arrange(thread, [choices.node, ...records.map(record => record.node), ...(asked ? [asked] : []),
        ...(vm.chips?.length ? [chips] : []), ...tail]);
    }

    const bot = fresh.find(node => node.classList.contains('rc-bot'));
    if (intro) {
      if (newQuestion) scroll('top');
      else if (alerted) scroll('nearest', alerted);
    } else if (restoring && records.length) {
      scroll('end');
      document.fonts?.ready.then(() => { if (vm === next) scroll('end'); });
    } else if (fromIntro) {
      const listed = records.find(record => record.node.contains(card));
      if (listed && listed === records[0]) scroll('top');   // with the choices above it
      else if (listed) scroll('message', listed.node);
      else scroll('end');
    } else if (alerted) scroll('message', asked);
    else if (bot && vm.calm) scroll('after', bot);
    else if (bot) scroll('message', bot);
    else if (newQuestion || returned) scroll('message', asked);
    else if (vm.error && vm.error.text !== previous?.error?.text) scroll('end');
    else if (fresh.length || (vm.busy && !previous?.busy)) scroll('end');

    if (acted && !vm.busy) {
      moveFocus(newQuestion);
      acted = false;
      keyboard = false;
    }
  }

  wide.addEventListener('change', () => { if (vm) render(vm); });

  return {render, scrollToCard, focusComposer, revealRoad, closeDialog: () => { if (dialog.open) dialog.close(); }};
}
