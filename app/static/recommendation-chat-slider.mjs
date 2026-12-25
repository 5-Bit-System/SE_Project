// The credits question as a slider: the chosen number, minus and plus, the track and its marks.

const MARK_WIDTH = 36;   // matches .rc-slider-mark, so neighbouring marks never overlap

const node = (tag, cls) => {
  const item = document.createElement(tag);
  if (cls) item.className = cls;
  return item;
};

export function createSlider({press, onInput}) {
  let view = {min: 0, max: 0, marks: [], unit: '', hints: {}};
  let given;            // the last value the caller passed
  let markKey = '';

  const root = node('div', 'rc-slider');
  const input = node('input', 'rc-slider-input');
  input.type = 'range';
  input.step = '1';
  input.dataset.t = 'credits-slider';

  const less = press('rc-slider-step', 'credits-minus', () => choose(Number(input.value) - 1, true));
  const more = press('rc-slider-step', 'credits-plus', () => choose(Number(input.value) + 1, true));
  less.textContent = '\u2212';
  more.textContent = '+';

  const shown = node('p', 'rc-slider-value');
  const number = node('b');
  const unit = node('span');
  shown.append(number, ' ', unit);
  const head = node('div', 'rc-slider-head');
  head.append(less, shown, more);
  const hint = node('p', 'rc-slider-hint');
  const marks = node('div', 'rc-slider-marks');
  // Speaks the choice after a button press; the slider itself is announced through aria-valuetext.
  const say = node('span', 'rc-slider-say');
  say.setAttribute('role', 'status');
  root.append(head, hint, input, marks, say);

  const words = value => {
    const one = value === 1 && view.unit === 'credits' ? 'credit' : view.unit;
    return [`${value} ${one}`, view.hints?.[value] || ''];
  };

  function paint() {
    const value = Number(input.value);
    const [amount, note] = words(value);
    number.textContent = String(value);
    unit.textContent = amount.slice(String(value).length + 1);
    hint.textContent = note;
    input.setAttribute('aria-valuetext', note ? `${amount}, ${note}` : amount);
    const span = view.max - view.min;
    root.style.setProperty('--f', span > 0 ? (value - view.min) / span : 0);
    for (const mark of marks.children) mark.setAttribute('aria-pressed', String(Number(mark.dataset.v) === value));
    const off = Boolean(view.off);
    input.disabled = off;
    less.disabled = off || value <= view.min;
    more.disabled = off || value >= view.max;
    for (const mark of marks.children) mark.disabled = off;
  }

  // A choice made by the student, as opposed to a value set by the caller.
  function choose(value, speak) {
    const before = input.value;
    if (value !== null) input.value = String(value);
    const focused = document.activeElement;
    paint();
    // A button that reaches its limit is disabled and would drop the focus.
    if ((focused === less && less.disabled) || (focused === more && more.disabled)) input.focus({preventScroll: true});
    if (speak) say.textContent = words(Number(input.value)).filter(Boolean).join(', ');
    if (value === null || input.value !== before) onInput(Number(input.value));
  }
  input.addEventListener('input', () => { say.textContent = ''; choose(null, false); });

  // Keeps both ends, then the caller's value, then every other mark that has room.
  function thin() {
    const width = marks.clientWidth;
    const thumb = parseFloat(getComputedStyle(root).getPropertyValue('--thumb')) || 0;
    const span = view.max - view.min;
    if (!width || span <= 0) return;
    const at = item => (Number(item.dataset.v) - view.min) / span * (width - thumb);
    const all = [...marks.children];
    const kept = all.length > 1 ? [all[0], all[all.length - 1]] : [...all];
    const preferred = [...all.filter(item => Number(item.dataset.v) === given), ...all];
    for (const item of preferred) {
      const fits = kept.includes(item) || kept.every(other => Math.abs(at(other) - at(item)) >= MARK_WIDTH);
      if (fits && !kept.includes(item)) kept.push(item);
      item.hidden = !fits;
    }
    for (const item of kept) item.hidden = false;
  }
  new ResizeObserver(thin).observe(marks);

  function buildMarks() {
    const values = [...new Set([view.min, ...(view.marks || []), view.max])]
      .filter(value => value >= view.min && value <= view.max)
      .sort((a, b) => a - b);
    const key = JSON.stringify([view.min, view.max, values]);
    if (key === markKey) return;
    markKey = key;
    marks.replaceChildren(...values.map(value => {
      const mark = press('rc-slider-mark', 'credits-mark', () => choose(value, true));
      mark.dataset.v = String(value);
      mark.textContent = String(value);
      const span = view.max - view.min;
      mark.style.setProperty('--at', span > 0 ? (value - view.min) / span : 0);
      return mark;
    }));
    thin();
  }

  function render(next) {
    view = next;
    for (const name of ['min', 'max']) {
      if (input.getAttribute(name) !== String(view[name])) input.setAttribute(name, String(view[name]));
    }
    const changed = view.value !== given;
    if (changed) {
      given = view.value;
      input.value = String(view.value);
    }
    const english = view.unit === 'credits' || view.unit === 'credit';
    less.setAttribute('aria-label', english ? 'One credit less' : 'Bớt 1 tín chỉ');
    more.setAttribute('aria-label', english ? 'One credit more' : 'Thêm 1 tín chỉ');
    input.setAttribute('aria-label', view.label || '');
    buildMarks();
    if (changed) thin();
    paint();
  }

  return {node: root, render, value: () => Number(input.value)};
}
