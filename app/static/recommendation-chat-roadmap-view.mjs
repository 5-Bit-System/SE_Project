/* DOM for the later-terms roadmap. No network and no course rules: update() takes what roadmapView()
   returns. Nodes are kept by term key and course code, so an open term and the focus survive updates. */

const el = (tag, cls, text) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined && text !== null) node.textContent = text;
  return node;
};
// Writing only real changes keeps the live region quiet.
const setText = (node, text) => { if (node.textContent !== String(text ?? '')) node.textContent = text ?? ''; };
const setAttr = (node, name, value) => {
  if (value === null || value === undefined || value === false) node.removeAttribute(name);
  else if (node.getAttribute(name) !== String(value)) node.setAttribute(name, value);
};
const setHidden = (node, hidden) => { if (node.hidden !== Boolean(hidden)) node.hidden = Boolean(hidden); };
const setOpen = (node, open) => { if (node.open !== open) node.open = open; };

// Puts the wanted nodes in order without moving the ones already in place, so focus survives.
function arrange(parent, wanted) {
  for (const child of [...parent.children]) if (!wanted.includes(child)) child.remove();
  let cursor = parent.firstElementChild;
  for (const node of wanted) {
    if (node === cursor) cursor = cursor.nextElementSibling;
    else parent.insertBefore(node, cursor);
  }
}

export function createRoadmapView({onRetry, onCredits, press}) {
  const node = el('details', 'rc-road');
  node.dataset.t = 'roadmap';
  const head = el('summary', 'rc-road-head');
  const title = el('h3');
  const short = el('span', 'rc-road-short');
  head.append(title, short);
  const body = el('div', 'rc-road-body');
  const lead = el('p', 'rc-road-lead');
  const note = el('p', 'rc-road-note');
  const missing = el('div', 'rc-road-missing');
  const missingText = el('strong');
  const missingList = el('ul');
  missing.append(missingText, missingList);
  const list = el('ol', 'rc-road-terms');
  const retry = press('rc-quiet-btn', 'roadmap-retry', onRetry);
  const thesis = el('div', 'rc-road-thesis');
  const thesisText = el('p');
  let credits = null; // the number the button offers now
  const change = press('rc-quiet-btn', 'road-credits', () => onCredits?.(credits));
  thesis.append(thesisText, change);
  note.hidden = missing.hidden = list.hidden = retry.hidden = thesis.hidden = change.hidden = true;
  body.append(lead, note, missing, list, thesis, retry);
  node.append(head, body);

  let wide = null;
  let shown = []; // term keys in the order on screen
  const terms = new Map(); // key -> {item, details, label, size, ul, rows}
  const choices = new Map(); // key -> open, only for terms the student toggled

  // Enter and Space on a summary arrive as a click too.
  head.addEventListener('click', event => { if (wide) event.preventDefault(); });
  node.addEventListener('toggle', () => { if (wide && !node.open) node.open = true; });

  function createTerm(key) {
    const item = el('li');
    const details = el('details', 'rc-road-term');
    details.dataset.t = 'roadmap-term';
    details.dataset.v = key;
    const summary = el('summary');
    const label = el('span', 'rc-road-label');
    const size = el('span', 'rc-road-size');
    summary.append(label, size);
    // Fires before the details flips.
    summary.addEventListener('click', () => choices.set(key, !details.open));
    const ul = el('ul', 'rc-road-rows');
    details.append(summary, ul);
    item.append(details);
    return {item, details, label, size, ul, rows: new Map()};
  }

  function updateRows(term, rows) {
    const seen = new Set();
    arrange(term.ul, rows.map(row => {
      let id = row.code;
      while (seen.has(id)) id += '+';
      seen.add(id);
      let kept = term.rows.get(id);
      if (!kept) {
        const li = el('li'), name = document.createTextNode(''), meta = el('small');
        li.dataset.code = row.code;
        li.append(name, meta);
        term.rows.set(id, kept = {li, name, meta});
      }
      if (kept.name.data !== row.name) kept.name.data = row.name;
      setText(kept.meta, row.meta);
      return kept.li;
    }));
    for (const id of term.rows.keys()) if (!seen.has(id)) term.rows.delete(id);
  }

  function update(road, {side, lang}) {
    if (wide !== Boolean(side)) {
      wide = Boolean(side);
      setAttr(head, 'tabindex', wide ? '-1' : null);
      node.open = wide;
    }
    setAttr(node, 'data-state', road.state);
    setAttr(node, 'aria-busy', road.state === 'loading' ? 'true' : null);
    setText(title, road.title);
    setText(short, road.short || '');
    // Set before the text, so the change is announced.
    setAttr(lead, 'role', road.state === 'none' ? null : 'status');
    setText(lead, road.lead);
    setText(note, road.note);
    setHidden(note, !road.note);

    setHidden(missing, !road.missing);
    setText(missingText, road.missing?.text);
    const items = road.missing?.items || [];
    while (missingList.children.length > items.length) missingList.lastElementChild.remove();
    items.forEach((text, i) => setText(missingList.children[i] || missingList.appendChild(el('li')), text));

    shown = road.terms.map(data => data.key);
    arrange(list, road.terms.map(data => {
      let term = terms.get(data.key);
      if (!term) terms.set(data.key, term = createTerm(data.key));
      setText(term.label, data.label);
      setText(term.size, data.size);
      updateRows(term, data.rows);
      setOpen(term.details, choices.get(data.key) ?? false);
      return term.item;
    }));
    setHidden(list, !shown.length);
    // While loading or failed there are no terms: keep the nodes for the next answer.
    if (road.state === 'ready') for (const key of terms.keys()) if (!shown.includes(key)) terms.delete(key);

    setHidden(thesis, !road.thesis);
    setText(thesisText, road.thesis?.text);
    const suggest = road.thesis?.suggest;
    credits = suggest?.credits ?? null;
    setText(change, suggest?.label);
    setAttr(change, 'data-v', credits);
    setHidden(change, !suggest || !onCredits);

    setText(retry, lang === 'en' ? 'Try again' : 'Thử lại');
    setHidden(retry, !road.retry);
  }

  // Counts as the student's choice; scrolling is the caller's business.
  function reveal() {
    node.open = true;
    if (shown.length) {
      choices.set(shown[0], true);
      setOpen(terms.get(shown[0]).details, true);
    }
    return node;
  }

  return {node, update, reveal};
}
