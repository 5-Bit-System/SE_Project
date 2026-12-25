/* DOM for the step bar and the side column of the question screen. No network and no rules: the caller
   passes stepsView(), knownFacts() and answersView() from recommendation-chat-guide.mjs to update().
   Nodes are kept by kind or id, so focus and hover survive a re-render. */

const TEXT = {
  vi: {
    steps: 'Các bước', question: 'Câu', editStep: 'Sửa: ', facts: 'Hệ thống đã biết về bạn', answers: 'Bạn đã trả lời',
    none: 'Câu trả lời của bạn sẽ hiện ở đây, sửa lại được bất cứ lúc nào.', edit: 'Sửa', editAnswer: 'Sửa câu ',
  },
  en: {
    steps: 'Steps', question: 'Question', editStep: 'Edit: ', facts: 'What the system already knows about you',
    answers: 'Your answers', none: 'Your answers will appear here, and you can change them at any time.',
    edit: 'Edit', editAnswer: 'Edit ',
  },
};

const el = (tag, cls, text) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined && text !== null) node.textContent = text;
  return node;
};
const setText = (node, text) => { if (node.textContent !== String(text ?? '')) node.textContent = text ?? ''; };
const setAttr = (node, name, value) => {
  if (value === null || value === undefined || value === false) node.removeAttribute(name);
  else if (node.getAttribute(name) !== String(value)) node.setAttribute(name, value);
};
const array = value => Array.isArray(value) ? value : [];

// Puts the wanted nodes in order without moving the ones already in place, so focus survives.
function arrange(parent, wanted) {
  for (const child of [...parent.children]) if (!wanted.includes(child)) child.remove();
  let cursor = parent.firstElementChild;
  for (const node of wanted) {
    if (node === cursor) cursor = cursor.nextElementSibling;
    else parent.insertBefore(node, cursor);
  }
}

// One row per key, built once; rows whose key is gone are forgotten.
function keyed(map, items, keyOf, build, write) {
  const rows = items.map((item, index) => {
    const key = keyOf(item);
    let row = map.get(key);
    if (!row) map.set(key, row = build(key));
    write(row, item, index);
    return row.node;
  });
  const keys = new Set(items.map(keyOf));
  for (const key of map.keys()) if (!keys.has(key)) map.delete(key);
  return rows;
}

function bar() {
  const node = el('span', 'rc-intro-bar');
  const fill = el('i');
  node.append(fill);
  return {node, fill};
}
const setWidth = (fill, part) => {
  const width = `${Math.round(Math.min(1, Math.max(0, part)) * 100)}%`;
  if (fill.style.width !== width) fill.style.width = width;
};

export function createStepsView({onStep, press}) {
  const steps = el('nav', 'rc-intro-steps');
  steps.dataset.t = 'steps';
  const list = el('ol');
  steps.append(list);
  const progress = el('div', 'rc-intro-progress');
  const progressText = document.createTextNode('');
  const progressBar = bar();
  progress.append(progressText, progressBar.node);

  const side = el('aside', 'rc-intro-side');
  const facts = el('section');
  facts.dataset.t = 'facts';
  const factsTitle = el('h3');
  const factList = el('ul');
  facts.append(factsTitle, factList);
  const answers = el('section', 'rc-intro-answers');
  const answersTitle = el('h3');
  const answerList = el('ul');
  const none = el('p', 'rc-intro-none');
  side.append(facts, answers);

  const stepRows = new Map();
  const factRows = new Map();
  const answerRows = new Map();

  function buildStep(kind) {
    const node = el('li');
    const button = press('rc-intro-step', 'step', () => onStep(kind));
    button.dataset.v = kind;
    const mark = el('span', 'rc-intro-mark');
    mark.setAttribute('aria-hidden', 'true');
    const label = el('span');
    button.append(mark, label);
    node.append(button);
    return {node, button, mark, label};
  }

  function buildFact(id) {
    const node = el('li', 'rc-intro-fact');
    node.dataset.t = 'fact';
    node.dataset.v = id;
    const label = el('span');
    const value = el('strong');
    node.append(label, value);
    return {node, label, value, bar: null};
  }

  function buildAnswer(kind) {
    const node = el('li', 'rc-intro-answer');
    node.dataset.t = 'answer';
    node.dataset.v = kind;
    const body = el('div');
    const label = el('span');
    const value = el('p');
    body.append(label, value);
    node.append(body);
    const edit = press('rc-link', 'edit', () => onStep(kind));
    edit.removeAttribute('data-t');
    return {node, label, value, edit};
  }

  function update(model, lang) {
    const T = lang === 'en' ? TEXT.en : TEXT.vi;
    const stepItems = array(model?.steps).filter(Boolean);
    const current = stepItems.findIndex(item => item.state === 'now');

    setAttr(steps, 'aria-label', T.steps);
    arrange(list, keyed(stepRows, stepItems, item => item.kind, buildStep, (row, item, index) => {
      setAttr(row.button, 'data-state', item.state);
      setAttr(row.button, 'aria-current', item.state === 'now' ? 'step' : null);
      setAttr(row.button, 'aria-label', item.state === 'done' ? T.editStep + item.label : null);
      if (row.button.disabled === Boolean(item.open)) row.button.disabled = !item.open;
      setText(row.mark, item.state === 'done' ? '✓' : index + 1);
      setText(row.label, item.label);
    }));
    // Removed, not hidden: the phone style sets `display` on it.
    if (current < 0) progress.remove();
    else {
      // Which questions follow may depend on this answer; then there is no total to state.
      const total = model.more ? '' : `/${stepItems.length}`;
      const text = `${T.question} ${current + 1}${total} · ${stepItems[current].label}`;
      if (progressText.data !== text) progressText.data = text;
      setWidth(progressBar.fill, (current + 1) / (stepItems.length + (model.more ? 3 : 0)));
      if (progress.parentNode !== steps) steps.append(progress);
    }

    const factItems = array(model?.facts).filter(Boolean);
    if (facts.hidden === factItems.length > 0) facts.hidden = !factItems.length;
    setText(factsTitle, T.facts);
    arrange(factList, keyed(factRows, factItems, item => item.id, buildFact, (row, item) => {
      setText(row.label, item.label);
      setText(row.value, item.value);
      if (Number.isFinite(item.part)) {
        if (!row.bar) {
          row.bar = bar();
          row.bar.node.setAttribute('aria-hidden', 'true');
          row.node.append(row.bar.node);
        }
        setWidth(row.bar.fill, item.part);
      } else if (row.bar) {
        row.bar.node.remove();
        row.bar = null;
      }
    }));

    const answerItems = array(model?.answers).filter(Boolean);
    const open = stepItems[current]?.kind;
    setText(answersTitle, T.answers);
    setText(none, T.none);
    setAttr(answers, 'data-t', answerItems.length ? 'answers' : null);
    arrange(answers, answerItems.length ? [answersTitle, answerList] : [none]);
    arrange(answerList, keyed(answerRows, answerItems, item => item.kind, buildAnswer, (row, item) => {
      setText(row.label, item.label);
      setText(row.value, item.value);
      setAttr(row.value, 'title', item.value);
      setText(row.edit, T.edit);
      setAttr(row.edit, 'aria-label', T.editAnswer + item.label);
      if (item.kind === open) row.edit.remove();
      else if (row.edit.parentNode !== row.node) row.node.append(row.edit);
    }));
  }

  return {steps, side, update};
}
