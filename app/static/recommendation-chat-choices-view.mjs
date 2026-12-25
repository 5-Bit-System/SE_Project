/* DOM for the "Bạn đã chọn" block: one line, opening into label | answer | button rows.
   render() takes what choicesView() returns; rows are kept by kind, so focus survives. */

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

// Puts the wanted nodes in order without moving the ones already in place, so focus survives.
function arrange(parent, wanted) {
  for (const child of [...parent.children]) if (!wanted.includes(child)) child.remove();
  let cursor = parent.firstElementChild;
  for (const node of wanted) {
    if (node === cursor) cursor = cursor.nextElementSibling;
    else parent.insertBefore(node, cursor);
  }
}

let blocks = 0;

export function createChoicesView({press, onEdit}) {
  let view = null;
  let open = false;
  const rowNodes = new Map(); // kind -> {node, label, value, edit}

  const node = el('div', 'rc-choices');
  node.dataset.t = 'choices';
  const box = el('div', 'rc-choices-box');
  const head = el('div', 'rc-choices-head');
  const title = el('h3', 'rc-choices-title');
  const brief = el('p', 'rc-choices-brief');
  const toggle = press('rc-choices-toggle', 'choices-toggle', () => setOpen(!open));
  const toggleText = el('span');
  const chevron = el('span', 'rc-choices-chevron');
  chevron.setAttribute('aria-hidden', 'true');
  toggle.append(toggleText, chevron);
  head.append(title, brief, toggle);
  const list = el('ul', 'rc-choices-rows');
  list.id = `rc-choices-rows-${++blocks}`;
  list.hidden = true;
  toggle.setAttribute('aria-controls', list.id);
  toggle.setAttribute('aria-expanded', 'false');
  box.append(head, list);
  node.append(box);

  function setOpen(next) {
    open = next;
    list.hidden = !open;
    toggle.setAttribute('aria-expanded', String(open));
    if (view) setText(toggleText, open ? view.toggle.open : view.toggle.closed);
  }
  // The focused row button is about to be hidden or disabled: the toggle keeps the focus in the block.
  const keepFocus = () => toggle.focus({preventScroll: true});

  node.addEventListener('keydown', event => {
    if (event.key !== 'Escape' || !open) return;
    event.preventDefault();
    event.stopPropagation();
    keepFocus();
    setOpen(false);
  });

  function makeRow(kind) {
    const row = el('li', 'rc-choices-row');
    const label = el('span', 'rc-choices-label');
    const value = el('span', 'rc-choices-value');
    const edit = press('rc-choices-edit', 'edit', () => {
      keepFocus();
      setOpen(false);
      onEdit(kind);
    });
    edit.dataset.v = kind;
    row.append(label, value, edit);
    return {node: row, label, value, edit};
  }

  function render(next, {off = false} = {}) {
    view = next;
    setText(title, view.title);
    setText(brief, view.brief);
    setAttr(brief, 'title', view.brief);
    setText(toggleText, open ? view.toggle.open : view.toggle.closed);
    const wanted = view.rows.map(item => {
      let row = rowNodes.get(item.kind);
      if (!row) rowNodes.set(item.kind, row = makeRow(item.kind));
      setText(row.label, item.label);
      setText(row.value, item.value);
      setAttr(row.value, 'title', item.value);
      setAttr(row.node, 'data-muted', item.muted ? 'true' : null);
      setText(row.edit, item.action);
      setAttr(row.edit, 'aria-label', item.actionLabel);
      if (off && document.activeElement === row.edit) keepFocus();
      row.edit.disabled = Boolean(off);
      return row.node;
    });
    for (const kind of rowNodes.keys()) if (!view.rows.some(item => item.kind === kind)) rowNodes.delete(kind);
    arrange(list, wanted);
  }

  return {node, head, render};
}
