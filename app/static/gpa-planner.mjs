const SCALE = 10_000;
const MAX_GPA = 4 * SCALE;
const HALF_HUNDREDTH = 50;
export const DEFAULT_THESIS_MIN_GPA4 = 2.7;
const DEFAULT_THESIS_MIN_UNITS = 27_000;

// Keep grade points as integers until display so an exact 3.595 rounds to 3.60.
function units(value, decimals, max) {
  const text = String(value ?? '').trim();
  if (!text) return null;
  const parts = /^(\d+)(?:[.,](\d+))?$/.exec(text);
  if (!parts || (parts[2]?.length || 0) > decimals) return NaN;
  const number = Number(parts[1]) * 10 ** decimals + Number((parts[2] || '').padEnd(decimals, '0'));
  return Number.isSafeInteger(number) && number <= max ? number : NaN;
}

export function parseThesisThreshold(raw) {
  const text = String(raw ?? '').trim();
  if (!text) {
    return {units: DEFAULT_THESIS_MIN_UNITS, value: DEFAULT_THESIS_MIN_GPA4, valid: true, isDefault: true};
  }
  const hundredths = units(text, 2, 400);
  if (!Number.isInteger(hundredths) || hundredths < 1) {
    return {units: DEFAULT_THESIS_MIN_UNITS, value: DEFAULT_THESIS_MIN_GPA4, valid: false, isDefault: true};
  }
  const thresholdUnits = hundredths * 100;
  return {
    units: thresholdUnits,
    value: hundredths / 100,
    valid: true,
    isDefault: thresholdUnits === DEFAULT_THESIS_MIN_UNITS,
  };
}

function displayedGpa(points, credits) {
  return Math.floor((points + HALF_HUNDREDTH * credits) / (100 * credits)) / 100;
}

export function summarizeTranscript(attempts) {
  if (!Array.isArray(attempts) || !attempts.length) {
    return {failedCourses: 0, failedCredits: 0, nonGpaAttempts: 0};
  }
  const byCode = new Map();
  let nonGpaAttempts = 0;
  for (const row of attempts) {
    const code = String(row?.code ?? '').trim().toUpperCase();
    const letter = String(row?.letter ?? '').trim().toUpperCase();
    const grade4 = units(row?.grade4, 4, MAX_GPA);
    const credits = units(row?.credits, 0, 999);
    const validCredits = Number.isInteger(credits) ? credits : 0;
    if (!Number.isInteger(grade4)) {
      if (validCredits > 0 || letter) nonGpaAttempts++;
      continue;
    }
    if (!code) continue;
    const prev = byCode.get(code) || {passed: false, failed: false, credits: validCredits};
    if (letter === 'F' || grade4 === 0) prev.failed = true;
    else prev.passed = true;
    if (validCredits > 0) prev.credits = validCredits;
    byCode.set(code, prev);
  }
  let failedCourses = 0, failedCredits = 0;
  for (const entry of byCode.values()) {
    if (entry.failed && !entry.passed) {
      failedCourses++;
      failedCredits += entry.credits;
    }
  }
  return {failedCourses, failedCredits, nonGpaAttempts};
}

export function projectGpa(values) {
  const fields = {
    current: units(values.current, 4, MAX_GPA),
    target: units(values.target, 2, 400),
    earned: units(values.earned, 0, 9999),
    total: units(values.total, 0, 9999),
    counted: units(values.counted, 0, 9999),
    remaining: units(values.remaining, 0, 9999),
    points: units(values.points, 4, MAX_GPA * 9999),
  };
  const {current, target, earned, total, counted, remaining, points} = fields;
  const invalid = Object.keys(fields).filter(key => Number.isNaN(fields[key]));
  if (total === 0) invalid.push('total');
  const progress = Number.isInteger(earned) && total > 0
    ? {earned, total, remaining: Math.max(0, total - earned)}
    : null;
  const past = counted ?? earned;
  const future = remaining ?? progress?.remaining ?? null;
  if (Number.isInteger(counted) && points > MAX_GPA * counted) invalid.push('points');
  if (past === 0 && current > 0 && points === null) invalid.push('current');
  if (invalid.length) return {state: 'invalid', invalid, progress};
  if (points !== null && counted === null) return {state: 'points-need-credits', progress};
  if (past === null || future === null || target === null || (past > 0 && current === null && points === null)) {
    return {state: 'waiting', progress};
  }
  if (past + future === 0) return {state: 'no-credits', progress};

  const credits = past + future;
  const targetUnits = target * 100;
  const threshold = Math.max(0, targetUnits - HALF_HUNDREDTH);
  const currentPoints = points ?? (current ?? 0) * past;
  // The display GPA can already be rounded. Using its possible range keeps
  // borderline projections from turning into definitive eligibility claims.
  const uncertainty = points === null && past > 0 ? HALF_HUNDREDTH * past : 0;
  const minCurrentPoints = Math.max(0, currentPoints - uncertainty);
  const maxCurrentPoints = Math.min(MAX_GPA * past, currentPoints + uncertainty);
  const extra = MAX_GPA * future;
  const best = currentPoints + extra;
  const lower = minCurrentPoints + extra;
  const upper = maxCurrentPoints + extra;
  const state = upper < threshold * credits ? 'unreachable'
    : lower < targetUnits * credits ? 'borderline' : 'reachable';

  let required = null;
  let requiresFullScore = false;
  if (future > 0 && state !== 'unreachable') {
    if (state === 'reachable') {
      // Lower >= targetUnits * credits mathematically guarantees required <= 4.00
      // and ensures reaching the unrounded target even at worst-case rounding.
      required = Math.max(0, Math.ceil((targetUnits * credits - minCurrentPoints) / future)) / SCALE;
    } else {
      const midpoint = Math.max(0, Math.ceil((threshold * credits - currentPoints) / future));
      if (midpoint > MAX_GPA) {
        required = MAX_GPA / SCALE;
        requiresFullScore = true;
      } else {
        required = midpoint / SCALE;
      }
    }
  }

  return {
    state, progress, future, past,
    estimatedCounts: counted === null || remaining === null,
    estimatedPoints: uncertainty > 0,
    maximum: displayedGpa(best, credits),
    unroundedMaximum: best / credits / SCALE,
    required,
    requiresFullScore,
  };
}

export const LETTER_UNITS = {
  'A+': 40_000, A: 37_000, 'B+': 35_000, B: 30_000,
  'C+': 25_000, C: 20_000, 'D+': 15_000, D: 10_000, F: 0,
};
export const IMPROVABLE_LETTERS = new Set(['D', 'D+']);
export const LADDER = ['D+', 'C', 'C+', 'B', 'B+', 'A', 'A+'];

function letterAt(unitsValue) {
  for (const [letter, units_] of Object.entries(LETTER_UNITS)) {
    if (units_ === unitsValue) return letter;
  }
  return null;
}

function attemptGrade4Units(row) {
  if (Number.isInteger(row?.grade4Units)) return row.grade4Units;
  const parsed = units(row?.grade4, 4, MAX_GPA);
  return Number.isInteger(parsed) ? parsed : null;
}

function resolveAttemptName(row, displayNames) {
  const key = row?.row_key;
  if (key && displayNames && typeof displayNames[key] === 'string' && displayNames[key].trim()) {
    return displayNames[key];
  }
  return typeof row?.name === 'string' ? row.name : '';
}

// Sổ GPA thuần số nguyên, giữ lượt công bố cuối cùng của mỗi mã học phần.
export function buildGpaLedger(attempts, {futureCredits = 0, futurePinned = [], displayNames = null} = {}) {
  const latest = new Map();
  for (const row of Array.isArray(attempts) ? attempts : []) {
    const code = String(row?.code ?? '').trim().toUpperCase();
    if (!code) continue;
    latest.set(code, {
      code,
      name: resolveAttemptName(row, displayNames),
      credits: Number(row.credits) || 0,
      letter: String(row.letter ?? '').trim().toUpperCase(),
      units: attemptGrade4Units(row),
    });
  }
  let points = 0, counted = 0, failed = 0;
  const improvable = [], failedAttempts = [];
  for (const attempt of latest.values()) {
    if (attempt.letter === 'P' || attempt.units === null || attempt.credits <= 0) continue;
    if (attempt.letter === 'F' || attempt.units <= 0) {
      failed += attempt.credits;
      failedAttempts.push(attempt);
      continue;
    }
    points += attempt.units * attempt.credits;
    counted += attempt.credits;
    if (IMPROVABLE_LETTERS.has(attempt.letter)) improvable.push(attempt);
  }
  return {
    pointsUnits: points, countedCredits: counted, futureCredits,
    failedCredits: failed, improvable, failedAttempts,
    futurePinned: Array.isArray(futurePinned) ? futurePinned : [],
  };
}

function futurePoints(ledger, futureUnits) {
  const pinnedCredits = ledger.futurePinned.reduce((sum, a) => sum + (Number(a.credits) || 0), 0);
  const pinnedPoints = ledger.futurePinned.reduce((sum, a) => sum + (Number(a.grade4Units) || 0) * (Number(a.credits) || 0), 0);
  return {points: futureUnits * (ledger.futureCredits - pinnedCredits) + pinnedPoints, credits: ledger.futureCredits};
}

function maximum(ledger, futureUnits, {includeFailed = false, improve = true} = {}) {
  const delta = improve
    ? ledger.improvable.reduce((sum, a) => sum + (MAX_GPA - (a.units ?? 0)) * a.credits, 0)
    : 0;
  const extra = futurePoints(ledger, futureUnits);
  let points = ledger.pointsUnits + delta + extra.points;
  let credits = ledger.countedCredits + extra.credits;
  if (includeFailed && ledger.failedCredits > 0) {
    points += MAX_GPA * ledger.failedCredits;
    credits += ledger.failedCredits;
  }
  return {points, credits};
}

function impactValue(attempt, totalCredits) {
  if (totalCredits <= 0) return 0;
  return Math.round(((MAX_GPA - (attempt.units ?? 0)) * attempt.credits / (SCALE * totalCredits)) * 10_000) / 10_000;
}

function targetHundredths(target) {
  if (typeof target === 'boolean' || target === null || target === undefined) {
    throw new Error('target_invalid');
  }
  let hundredths;
  if (typeof target === 'number') {
    if (!Number.isFinite(target)) throw new Error('target_invalid');
    hundredths = (Number.isInteger(target) && target > 4)
      ? target
      : Math.round(target * 100);
  } else {
    const parsed = Number(String(target).trim().replace(',', '.'));
    if (!Number.isFinite(parsed)) throw new Error('target_invalid');
    hundredths = Math.round(parsed * 100);
  }
  if (!Number.isInteger(hundredths) || hundredths <= 0 || hundredths > 400) {
    throw new Error('target_invalid');
  }
  return hundredths;
}

// Bộ giải cân bằng: tìm mức trần L nhỏ nhất để mọi môn D/D+ đạt ít nhất L.
export function solveImprovement(ledger, target, {futureUnits = MAX_GPA, improveFailed = true} = {}) {
  const hundredths = targetHundredths(target);
  const threshold = hundredths * 100 - HALF_HUNDREDTH;
  const targetValue = hundredths / 100;
  const current = ledger.countedCredits > 0 ? displayedGpa(ledger.pointsUnits, ledger.countedCredits) : null;
  const totalKnown = ledger.countedCredits + ledger.futureCredits;
  const notes = ['policy_is_advisory', 'improve_only_d_or_d_plus'];
  if (ledger.failedCredits > 0) notes.push('failed_courses_pending_retake');
  if (totalKnown === 0 && ledger.failedCredits === 0) {
    return {state: 'unknown', target: targetValue, currentGpa4: current, countedCredits: 0,
      futureCredits: ledger.futureCredits, maxGpa4: null, requiredLevel: null, items: [],
      maxGpa4AfterAllImprovements: null, notes};
  }

  const maxGpa4 = displayedGpaOrNull(maximum(ledger, futureUnits, {improve: false}));
  const maxAll = displayedGpaOrNull(maximum(ledger, futureUnits, {includeFailed: true}));
  const evaluate = (level, includeFailed) => {
    const delta = ledger.improvable.reduce((sum, a) => sum + Math.max(0, level - (a.units ?? 0)) * a.credits, 0);
    const extra = futurePoints(ledger, futureUnits);
    let points = ledger.pointsUnits + delta + extra.points;
    let credits = ledger.countedCredits + extra.credits;
    if (includeFailed && ledger.failedCredits > 0) {
      points += level * ledger.failedCredits;
      credits += ledger.failedCredits;
    }
    return {points, credits, ok: points >= threshold * credits};
  };

  if (evaluate(0, false).ok) {
    return {state: 'reachable', target: targetValue, currentGpa4: current,
      countedCredits: ledger.countedCredits, futureCredits: ledger.futureCredits,
      maxGpa4, requiredLevel: null, items: sortedItems(ledger.improvable.map(a => ({
        code: a.code, name: a.name, credits: a.credits, currentLetter: a.letter,
        currentGrade4: (a.units ?? 0) / SCALE, minLetter: null, minGrade4: null,
        impact: impactValue(a, totalKnown),
      }))), maxGpa4AfterAllImprovements: maxAll, notes};
  }

  let chosen = null;
  for (const letter of LADDER) {
    const level = LETTER_UNITS[letter];
    const excl = evaluate(level, false);
    if (excl.ok) { chosen = {level, total: excl.credits, includeFailed: false}; break; }
    if (ledger.failedCredits > 0 && improveFailed) {
      const incl = evaluate(level, true);
      if (incl.ok) { chosen = {level, total: incl.credits, includeFailed: true}; break; }
    }
  }

  if (!chosen) {
    return {state: 'unreachable', target: targetValue, currentGpa4: current,
      countedCredits: ledger.countedCredits, futureCredits: ledger.futureCredits,
      maxGpa4, requiredLevel: null, items: sortedItems(ledger.improvable.map(a => ({
        code: a.code, name: a.name, credits: a.credits, currentLetter: a.letter,
        currentGrade4: (a.units ?? 0) / SCALE, minLetter: null, minGrade4: null,
        impact: impactValue(a, totalKnown),
      }))), maxGpa4AfterAllImprovements: maxAll, notes};
  }

  const requiredLetter = letterAt(chosen.level);
  if (chosen.includeFailed) notes.push('retake_variant_included');
  else if (ledger.failedCredits > 0) notes.push('retake_variant_excluded');
  const items = ledger.improvable
    .filter(a => (a.units ?? 0) < chosen.level)
    .map(a => ({
      code: a.code, name: a.name, credits: a.credits, currentLetter: a.letter,
      currentGrade4: (a.units ?? 0) / SCALE, minLetter: requiredLetter,
      minGrade4: chosen.level / SCALE, impact: impactValue(a, chosen.total),
    }));
  return {state: 'needs_improvement', target: targetValue, currentGpa4: current,
    countedCredits: ledger.countedCredits, futureCredits: ledger.futureCredits,
    maxGpa4, requiredLevel: requiredLetter, items: sortedItems(items),
    maxGpa4AfterAllImprovements: maxAll, notes};
}

function displayedGpaOrNull({points, credits}) {
  return credits > 0 ? displayedGpa(points, credits) : null;
}

function sortedItems(items) {
  return [...items].sort((a, b) => (b.impact - a.impact) || a.code.localeCompare(b.code));
}

export function whatIf(attempts, {target, assumptions = {}, futureCredits = 0, futureUnits = MAX_GPA, futurePinned = [], improveFailed = true, displayNames = null} = {}) {
  const rows = Array.isArray(attempts) ? attempts : [];
  const known = new Set(rows.map(r => String(r?.code ?? '').trim().toUpperCase()));
  const replaced = new Map();
  for (const [code, letter] of Object.entries(assumptions)) {
    const key = String(code ?? '').trim().toUpperCase();
    const letterKey = String(letter ?? '').trim().toUpperCase();
    if (!(letterKey in LETTER_UNITS)) throw new Error('assumption_letter_invalid');
    if (!known.has(key)) throw new Error('unknown_assumption_course');
    replaced.set(key, {letterKey, units: LETTER_UNITS[letterKey]});
  }
  const updated = rows.map(row => {
    const key = String(row?.code ?? '').trim().toUpperCase();
    const hit = replaced.get(key);
    return hit ? {...row, letter: hit.letterKey, grade4Units: hit.units} : row;
  });
  const ledger = buildGpaLedger(updated, {futureCredits, futurePinned, displayNames});
  return solveImprovement(ledger, target, {futureUnits, improveFailed});
}

let gpaState = {
  thesisMinGpa4: DEFAULT_THESIS_MIN_GPA4,
  topImprovableCodes: [],
  currentGpa4: null,
};

function gpaSnapshot() {
  return {
    thesisMinGpa4: gpaState.thesisMinGpa4,
    topImprovableCodes: [...gpaState.topImprovableCodes],
    currentGpa4: gpaState.currentGpa4,
  };
}

if (typeof window !== 'undefined' && typeof document !== 'undefined') {
  window.workspaceGpa = {snapshot: gpaSnapshot};
  initPlanner();
}

function initPlanner() {
  const node = id => document.getElementById(id);
  const planner = node('gpa-planner');
  if (!planner) return;
  const form = node('gpa-form');
  const ids = ['current', 'earned', 'target', 'total'];
  const inputs = Object.fromEntries(ids.map(key => [key, node('gpa-' + key)]));
  const thesisInput = node('gpa-thesis-threshold');
  const useVnu = node('gpa-import');
  const presets = [...form.querySelectorAll('[data-gpa-target]')];
  const translated = new Map([...document.querySelectorAll('[data-gpa-en]')].map(el => [el, el.textContent]));
  const placeholders = new Map([...document.querySelectorAll('[data-gpa-placeholder-en]')].map(el => [el, el.placeholder]));
  const ariaLabels = new Map([...planner.querySelectorAll('[data-gpa-aria-en]')].map(el => [el, el.getAttribute('aria-label') || '']));
  const en = () => window.workspaceI18n?.language === 'en';
  const copy = (vi, english) => en() ? english : vi;
  const improvementTable = node('gpa-improvement-table');
  const mobileHeaders = [...improvementTable.querySelectorAll('thead th')];
  // Keep the accessibility tree a table when the mobile stylesheet visually lays it out as cards.
  improvementTable.setAttribute('role', 'table');
  for (const group of improvementTable.querySelectorAll('thead, tbody')) group.setAttribute('role', 'rowgroup');
  improvementTable.querySelector('thead tr').setAttribute('role', 'row');
  for (const header of mobileHeaders) header.setAttribute('role', 'columnheader');
  const format = (number, maximumFractionDigits = 2) => new Intl.NumberFormat(copy('vi-VN', 'en-GB'), {
    minimumFractionDigits: 2, maximumFractionDigits, useGrouping: false,
  }).format(number);

  let source = null, imported = false, hasVnuValues = false, loadedDigest = null;
  let previousProjection = '', previousProgress = '';
  let enteredGpa = false, previousMilestone = 0;
  const presetGroup = form.querySelector('.gpa-presets');
  const presetRing = presetGroup.querySelector('.gpa-preset-ring');
  let progressAnimation;

  function positionPresetRing() {
    const active = presets.find(preset => preset.getAttribute('aria-pressed') === 'true');
    presetGroup.classList.toggle('has-active-preset', Boolean(active?.offsetWidth));
    if (!active?.offsetWidth) return;
    Object.assign(presetRing.style, {
      width: `${active.offsetWidth}px`, height: `${active.offsetHeight}px`,
      transform: `translate(${active.offsetLeft}px, ${active.offsetTop}px)`,
    });
  }
  const presetResize = new ResizeObserver(positionPresetRing);
  presetResize.observe(presetGroup);
  presets.forEach(preset => presetResize.observe(preset));

  function animateProgress() {
    const fill = node('gpa-progress-fill');
    if (!fill.getClientRects().length) return;
    progressAnimation?.cancel();
    progressAnimation = window.workspaceMotion?.animate(fill, [{transform: 'scaleX(0)'}, {transform: 'scaleX(1)'}], {duration: 680});
  }
  let importRequest = null, sessionKey = null, boundTotal = null, boundProgramName = null;
  let userTouched = false;
  let whatIfAssumptions = {};
  let gpaActive = location.hash === '#gpa'
    || Boolean(document.getElementById('tab-gpa')?.classList.contains('active'));

  function currentSource() {
    const current = units(source?.summary?.gpa4, 4, MAX_GPA);
    const earned = units(source?.summary?.earnedCredits, 0, 9999);
    return Number.isInteger(current) && Number.isInteger(earned) ? {current, earned} : null;
  }

  function sourceMessage() {
    if (importRequest) return copy('Đang đối chiếu khung chương trình…', 'Checking the program curriculum…');
    if (!imported) return currentSource()
      ? copy('Nhập tay hoặc bấm Dùng bảng điểm VNU để lấy số liệu đã lưu.', 'Enter values or click Use VNU transcript to load saved figures.')
      : copy('Bạn có thể nhập tay khi chưa có bảng điểm VNU.', 'You can enter values without a VNU transcript.');
    if (loadedDigest !== source?.snapshot?.digest) {
      return copy('Bảng điểm đã thay đổi. Bấm Dùng bảng điểm VNU để lấy số mới.',
        'The transcript has changed. Use the VNU transcript again to get the latest values.');
    }
    const programNote = boundProgramName ? ` (${boundProgramName})` : '';
    if (boundTotal === 'draft_unverified') return copy(
      `Đang dùng GPA và tín chỉ tích lũy từ VNU${programNote}. Tổng tín chỉ theo khung đang rà soát.`,
      `Using GPA and earned credits from VNU${programNote}. The curriculum credit total is under review.`,
    );
    return boundTotal
      ? copy(`Đang dùng GPA và tín chỉ tích lũy từ VNU${programNote}. Tổng tín chỉ theo khung chương trình.`,
        `Using GPA and earned credits from VNU${programNote}. Total credits from the resolved curriculum.`)
      : copy('Đã điền GPA và tín chỉ tích lũy từ VNU. Hãy nhập thêm Tổng tín chỉ chương trình để xem dự báo.',
        'Loaded GPA and earned credits from VNU. Enter the total program credits to see your projection.');
  }

  function referenceBand(gpa) {
    if (gpa >= 3.60) return copy('Xuất sắc', 'Excellent');
    if (gpa >= 3.20) return copy('Giỏi', 'Very good');
    if (gpa >= 2.50) return copy('Khá', 'Good');
    if (gpa >= 2.00) return copy('Trung bình', 'Average');
    return '';
  }

  function render(celebrate = false) {
    const values = Object.fromEntries(ids.map(key => [key, inputs[key].value]));
    const result = projectGpa(values);
    const target = units(values.target, 2, 400);
    for (const key of ids) inputs[key].setAttribute('aria-invalid', String(result.invalid?.includes(key) || false));
    for (const preset of presets) {
      preset.setAttribute('aria-pressed', String(units(preset.dataset.gpaTarget, 2, 400) === target));
    }
    positionPresetRing();
    const hasSource = Boolean(currentSource());
    useVnu.disabled = !hasSource || Boolean(importRequest);
    useVnu.classList.toggle('is-ready', hasSource && !importRequest && (!imported || loadedDigest !== source?.snapshot?.digest));
    node('gpa-source').textContent = sourceMessage();

    const progress = result.progress;
    node('gpa-progress').hidden = !progress;
    if (progress) {
      const {earned, total, remaining} = progress;
      const bar = node('gpa-progress-bar');
      bar.max = total; bar.value = Math.min(earned, total);
      node('gpa-progress-fill').style.width = `${bar.position * 100}%`;
      // Extra courses can really push earned credits past the total, so ask instead of rejecting the numbers.
      node('gpa-progress').classList.toggle('is-over', earned > total);
      node('gpa-progress-label').textContent = earned > total ? copy(
        `Đã tích lũy ${earned} tín chỉ, nhiều hơn tổng ${total} của chương trình. Hãy kiểm tra lại hai ô tín chỉ.`,
        `${earned} credits earned is more than the ${total} program credits. Please check both credit fields.`,
      ) : copy(
        'Đã tích lũy ' + earned + '/' + total + ' tín chỉ · còn ' + remaining
          + (remaining > 0 ? ' (chưa tính môn đang học)' : ''),
        earned + '/' + total + ' credits earned · ' + remaining + ' remaining'
          + (remaining > 0 ? ' (courses in progress not counted)' : ''),
      );
    }
    const progressKey = progress ? `${progress.earned}/${progress.total}` : '';
    if (progressKey && progressKey !== previousProgress) animateProgress();
    previousProgress = progressKey;

    node('gpa-message').closest('.gpa-results').dataset.state = result.state;
    const messages = {
      waiting: copy('Nhập GPA hiện tại, mục tiêu và các tín chỉ để tính dự báo.',
        'Enter a current GPA, target and credits to see your projection.'),
      invalid: copy('Kiểm tra các ô được đánh dấu. GPA từ 0 đến 4, tín chỉ là số nguyên.',
        'Check the marked fields. GPA ranges from 0 to 4 and credits are whole numbers.'),
      'points-need-credits': copy('Nhập tín chỉ đã tính GPA cùng tổng điểm nhân tín chỉ.',
        'Enter credits already counted in GPA along with the weighted grade total.'),
      'no-credits': copy('Chưa có tín chỉ tính GPA trong kế hoạch này.', 'There are no GPA credits in this plan.'),
      reachable: copy('Có thể đạt mục tiêu theo kế hoạch này.', 'This target is reachable with this plan.'),
      borderline: copy('Sát ngưỡng. Kết quả phụ thuộc số liệu chính xác và làm tròn.',
        'Close to the target. The outcome depends on exact grades and rounding.'),
    };
    const hasMetrics = 'maximum' in result;
    const unreachable = result.state === 'unreachable';
    node('gpa-message').hidden = unreachable;
    node('gpa-message').textContent = messages[result.state] ?? '';
    node('gpa-warning').hidden = !unreachable;
    node('gpa-metrics').hidden = !hasMetrics || unreachable;
    node('gpa-estimate').hidden = !hasMetrics || !(result.estimatedCounts || result.estimatedPoints);
    if (unreachable) {
      const goal = format(target / 100);
      const band = referenceBand(result.maximum);
      node('gpa-warning-message').textContent = result.future
        ? copy(
          `Theo kế hoạch này, bạn không thể đạt GPA ${goal} kể cả khi tất cả học phần còn tính GPA đều đạt A+.`,
          `With this plan, a GPA of ${goal} is out of reach even with an A+ in every remaining course that counts toward GPA.`,
        )
        : copy(
          `Bạn không thể đạt GPA ${goal} trong kế hoạch này vì không còn tín chỉ tính GPA.`,
          `A GPA of ${goal} is out of reach in this plan because there are no GPA credits remaining.`,
        );
      const label = band ? copy(` · ${band} theo GPA`, ` · ${band} by GPA`) : '';
      const maximum = node('gpa-warning-maximum'), previous = maximum.textContent;
      maximum.textContent = format(result.maximum) + label;
      if (maximum.textContent !== previous) window.workspaceMotion?.rollNumber(maximum, {from: previous, duration: 350});
    } else {
      node('gpa-warning-message').textContent = '';
      node('gpa-warning-maximum').textContent = '';
    }
    const notes = [];
    if (hasMetrics) {
      for (const [key, display] of [['gpa-needed', result.required === null ? '—' : format(result.required, 4)], ['gpa-maximum', format(result.maximum)]]) {
        const metric = node(key), previous = metric.textContent;
        metric.textContent = display;
        if (display !== previous) window.workspaceMotion?.rollNumber(metric, {from: previous, duration: 350});
      }
      if (!unreachable) {
        if (result.future === 0) {
          notes.push(copy('Không còn tín chỉ tính GPA trong kế hoạch này.', 'There are no future GPA credits in this plan.'));
        } else if (result.requiresFullScore) {
          notes.push(copy(
            'Cần đạt tối đa 4,00 (toàn bộ A+) trên ' + result.future + ' tín chỉ còn lại và GPA thực tế trước làm tròn phải cao hơn mức hiển thị mới chạm được ngưỡng mục tiêu.',
            'Requires 4.00 (all A+) across the remaining ' + result.future + ' credits, and your exact unrounded GPA must be above the displayed value to reach the target.',
          ));
        } else if (result.state === 'reachable' && result.estimatedPoints) {
          notes.push(copy(
            'Tính trên ' + result.past + ' tín chỉ đã có và ' + result.future + ' tín chỉ tương lai (mức an toàn để chắc chắn đạt mục tiêu, đã tính biên làm tròn GPA hiện tại).',
            'Based on ' + result.past + ' past and ' + result.future + ' future GPA credits (safe level to guarantee the target even with current GPA rounding).',
          ));
        } else if (result.state === 'reachable') {
          notes.push(copy(
            'Tính trên ' + result.past + ' tín chỉ đã có và ' + result.future + ' tín chỉ tương lai theo đúng mốc mục tiêu.',
            'Based on ' + result.past + ' past and ' + result.future + ' future GPA credits for the exact target GPA.',
          ));
        } else {
          notes.push(copy(
            'Tính trên ' + result.past + ' tín chỉ đã có và ' + result.future + ' tín chỉ tương lai. Điểm cần đạt tính theo mốc GPA làm tròn hai chữ số.',
            'Based on ' + result.past + ' past and ' + result.future + ' future GPA credits. The required average uses the GPA rounded to two decimals.',
          ));
        }
      }
      if (result.estimatedPoints) notes.push(copy('GPA hiện tại có thể đã được làm tròn.', 'The current GPA may already be rounded.'));
      if (result.state === 'borderline') notes.push(copy('GPA tối đa trước khi làm tròn: ', 'Maximum GPA before rounding: ')
        + format(result.unroundedMaximum, 4) + '.');
    }
    node('gpa-assumptions').textContent = notes.join(' ');

    const transcriptNote = node('gpa-transcript-note');
    if (transcriptNote) {
      const insights = [];
      if (imported && hasMetrics) {
        const stats = summarizeTranscript(source?.snapshot?.attempts);
        if (stats.failedCourses > 0) {
          const creditPart = stats.failedCredits > 0
            ? copy(` (${stats.failedCredits} tín chỉ)`, ` (${stats.failedCredits} credits)`)
            : '';
          insights.push(copy(
            `Bảng điểm VNU đang có ${stats.failedCourses} học phần điểm F${creditPart} chưa qua. Nếu học lại hoặc học cải thiện điểm, GPA thực tế có thể cao hơn dự báo chỉ tính trên tín chỉ mới.`,
            `Your VNU transcript has ${stats.failedCourses} failed (F) course(s)${creditPart} not yet passed. Retaking or improving grades can raise your actual GPA above a projection based only on new credits.`,
          ));
        }
      }
      transcriptNote.hidden = !insights.length;
      transcriptNote.textContent = insights.join(' ');
    }

    const projection = hasMetrics ? `${result.state}:${target}` : '';
    if (projection && projection !== previousProjection) {
      window.workspaceMotion?.reveal(node(unreachable ? 'gpa-warning' : 'gpa-metrics'), 'wipe');
    }
    previousProjection = projection;
    const gateState = renderGates(values);
    const impState = renderImprovement(result, target);
    const currentGpa4 = gateState.currentGpa4 ?? impState.currentGpa4 ?? null;
    gpaState = {
      thesisMinGpa4: gateState.thesisMinGpa4,
      topImprovableCodes: impState.topImprovableCodes,
      currentGpa4,
    };
    if (typeof window !== 'undefined' && typeof document !== 'undefined') {
      window.workspaceGpa = {snapshot: gpaSnapshot};
      document.dispatchEvent(new CustomEvent('workspace:gpa-state', {detail: gpaSnapshot()}));
    }
    const pinnedProjection = impState.pinnedProjection;
    const enteredProjection = enteredGpa ? units(values.current, 4, MAX_GPA) / SCALE : 0;
    const projectionForMilestone = pinnedProjection ?? enteredProjection;
    const milestone = projectionForMilestone >= 3.60 ? 2 : projectionForMilestone >= 3.20 ? 1 : 0;
    if (celebrate && milestone > previousMilestone) {
      document.dispatchEvent(new CustomEvent('workspace:gpa-milestone', {detail: {
        band: milestone === 2 ? 'excellent' : 'good',
        source: pinnedProjection == null ? 'manual' : 'pinned',
      }}));
    } else if (milestone < previousMilestone) {
      document.dispatchEvent(new CustomEvent('workspace:gpa-milestone'));
    }
    previousMilestone = milestone;
  }

  function renderGates(values) {
    const parsedThesis = parseThesisThreshold(thesisInput?.value);
    if (thesisInput) {
      if (parsedThesis.valid) thesisInput.removeAttribute('aria-invalid');
      else thesisInput.setAttribute('aria-invalid', 'true');
    }
    const currentVal = units(values.current, 4, MAX_GPA);
    const sourceVal = imported ? currentSource()?.current : null;
    const gpaUnits = Number.isInteger(currentVal) ? currentVal : (Number.isInteger(sourceVal) ? sourceVal : null);
    const currentGpa4 = gpaUnits !== null ? gpaUnits / SCALE : null;
    const gatesSection = node('gpa-gates');
    if (!gatesSection) return {thesisMinGpa4: parsedThesis.value, currentGpa4};
    if (gpaUnits === null) {
      gatesSection.hidden = true;
      return {thesisMinGpa4: parsedThesis.value, currentGpa4: null};
    }
    gatesSection.hidden = false;
    const gradOk = gpaUnits >= 20_000;
    const thesisOk = gpaUnits >= parsedThesis.units;
    const thesisLabel = format(parsedThesis.value);
    const gradChip = node('gpa-gate-graduation');
    const thesisChip = node('gpa-gate-thesis');
    if (gradChip) {
      gradChip.dataset.status = gradOk ? 'ok' : 'below';
      gradChip.textContent = gradOk
        ? copy(`Tốt nghiệp ≥ ${format(2)} · Đạt ngưỡng`, `Graduation ≥ ${format(2)} · Meets threshold`)
        : copy(`Tốt nghiệp ≥ ${format(2)} · Dưới ngưỡng`, `Graduation ≥ ${format(2)} · Below threshold`);
    }
    if (thesisChip) {
      const status = !parsedThesis.valid ? 'invalid' : thesisOk ? 'ok' : 'below';
      if (thesisChip.dataset.status && thesisChip.dataset.status !== status) {
        window.workspaceMotion?.animate(thesisChip, [{scale: '1.04'}, {scale: '1'}], {duration: 250});
      }
      thesisChip.dataset.status = status;
      thesisChip.textContent = !parsedThesis.valid
        ? copy(`Khóa luận: nhập ngưỡng từ ${format(0.01)} đến ${format(4)}, tối đa 2 chữ số lẻ`,
          `Thesis: enter a threshold from ${format(0.01)} to ${format(4)}, up to 2 decimals`)
        : thesisOk
        ? copy(`Khóa luận ≥ ${thesisLabel} · Đạt ngưỡng`, `Thesis ≥ ${thesisLabel} · Meets threshold`)
        : copy(`Khóa luận ≥ ${thesisLabel} · Dưới ngưỡng`, `Thesis ≥ ${thesisLabel} · Below threshold`);
    }
    return {thesisMinGpa4: parsedThesis.value, currentGpa4};
  }

  function renderImprovement(result, target) {
    const panel = node('gpa-improvement');
    if (!panel) return {topImprovableCodes: [], currentGpa4: null};
    const attempts = source?.snapshot?.attempts;
    if (!imported || !Array.isArray(attempts) || !attempts.length || !result.progress
        || !Number.isInteger(target) || target <= 0 || target > 400 || result.state === 'invalid') {
      panel.hidden = true;
      return {topImprovableCodes: [], currentGpa4: null};
    }
    const futureCredits = result.progress.remaining;
    const displayNames = source?.display_names ?? null;
    const baseLedger = buildGpaLedger(attempts, {futureCredits, displayNames});
    if (baseLedger.countedCredits === 0 && baseLedger.failedCredits === 0) {
      panel.hidden = true;
      return {topImprovableCodes: [], currentGpa4: null};
    }

    const knownCodes = new Set(attempts.map(r => String(r?.code ?? '').trim().toUpperCase()).filter(Boolean));
    const activeAssumptions = {};
    for (const [code, letter] of Object.entries(whatIfAssumptions)) {
      if (knownCodes.has(code) && letter in LETTER_UNITS) activeAssumptions[code] = letter;
    }
    const hasAssumptions = Object.keys(activeAssumptions).length > 0;
    const targetGpa = target / 100;
    const targetStr = targetGpa.toFixed(2);
    const baseOutlook = solveImprovement(baseLedger, targetStr);
    const outlook = hasAssumptions
      ? whatIf(attempts, {target: targetStr, assumptions: activeAssumptions, futureCredits, displayNames})
      : baseOutlook;

    if (outlook.state === 'unknown') {
      panel.hidden = true;
      return {topImprovableCodes: [], currentGpa4: null};
    }

    panel.hidden = false;
    panel.dataset.state = outlook.state;

    const goal = format(targetGpa);
    const badge = node('gpa-improvement-badge');
    const summary = node('gpa-improvement-summary');
    const resetBtn = node('gpa-whatif-reset');
    if (resetBtn) resetBtn.hidden = !hasAssumptions;

    if (outlook.state === 'reachable') {
      badge.textContent = hasAssumptions
        ? copy('Đạt mục tiêu theo giả định', 'Reachable with what-if')
        : copy('Đạt mục tiêu không cần cải thiện', 'Reachable without retakes');
      summary.textContent = hasAssumptions
        ? copy(
          `Với giả định điểm đã ghim và ${futureCredits} tín chỉ còn lại đạt A+, bạn có thể đạt GPA mục tiêu ${goal}.`,
          `With your pinned assumptions and A+ on the remaining ${futureCredits} credits, you can reach the ${goal} target GPA.`,
        )
        : copy(
          `Bạn có thể đạt GPA mục tiêu ${goal} chỉ với ${futureCredits} tín chỉ còn lại (ở mức A+), không cần học cải thiện học phần D/D+.`,
          `You can reach the ${goal} target GPA using the remaining ${futureCredits} credits alone (at A+), without improving D/D+ courses.`,
        );
    } else if (outlook.state === 'needs_improvement') {
      badge.textContent = copy('Cần cải thiện điểm', 'Improvement needed');
      const retakePart = outlook.notes.includes('retake_variant_included')
        ? copy(
          ` Bao gồm học lại học phần điểm F đạt tối thiểu ${outlook.requiredLevel}.`,
          ` Includes retaking failed (F) course(s) to at least ${outlook.requiredLevel}.`,
        )
        : '';
      summary.textContent = copy(
        `Học toàn A+ các tín chỉ còn lại chưa đủ đạt GPA ${goal}. Cần nâng các học phần D/D+ bên dưới lên tối thiểu ${outlook.requiredLevel}.${retakePart}`,
        `All A+ on remaining credits is not enough for ${goal}. Raise the D/D+ courses below to at least ${outlook.requiredLevel}.${retakePart}`,
      );
    } else {
      badge.textContent = copy('Chưa thể đạt mục tiêu', 'Target unreachable');
      const maxAllForSummary = baseOutlook.maxGpa4AfterAllImprovements ?? outlook.maxGpa4AfterAllImprovements;
      const maxAllStr = maxAllForSummary !== null ? format(maxAllForSummary) : '—';
      summary.textContent = copy(
        `Ngay cả khi mọi học phần còn lại và toàn bộ môn D/D+ & F cải thiện/học lại lên A+, GPA tối đa đạt ${maxAllStr} (dưới mục tiêu ${goal}). Dưới đây là các môn có tác động GPA lớn nhất.`,
        `Even with A+ on all remaining credits and all D/D+ & F improvements/retakes, the maximum GPA is ${maxAllStr} (below ${goal}). Courses below are ranked by GPA impact.`,
      );
    }

    const maxLabelEl = node('gpa-imp-max')?.previousElementSibling;
    if (maxLabelEl) {
      maxLabelEl.textContent = hasAssumptions
        ? copy('GPA tối đa (theo giả định)', 'Max GPA (with what-if)')
        : copy('GPA tối đa (không cải thiện)', 'Max GPA (no retakes)');
    }
    const maxAllCeiling = baseOutlook.maxGpa4AfterAllImprovements ?? outlook.maxGpa4AfterAllImprovements;
    node('gpa-imp-current').textContent = outlook.currentGpa4 !== null ? format(outlook.currentGpa4) : '—';
    node('gpa-imp-max').textContent = outlook.maxGpa4 !== null ? format(outlook.maxGpa4) : '—';
    node('gpa-imp-max-all').textContent = maxAllCeiling !== null
      ? format(maxAllCeiling)
      : '—';

    const candidates = [
      ...baseLedger.improvable.map(a => ({...a, isFailed: false})),
      ...baseLedger.failedAttempts.map(a => ({...a, isFailed: true})),
    ];
    const tableWrap = node('gpa-improvement-table-wrap');
    const emptyNote = node('gpa-improvement-empty');
    const tbody = node('gpa-improvement-tbody');

    const topImprovableCodes = (outlook.items || []).slice(0, 8).map(item => item.code).filter(Boolean);

    if (!candidates.length) {
      tableWrap.hidden = true;
      emptyNote.hidden = false;
      emptyNote.textContent = copy(
        'Bảng điểm không có học phần D/D+ hoặc F nào có thể học cải thiện hoặc học lại.',
        'No D/D+ or F courses found in your transcript for grade improvement or retake.',
      );
      tbody.replaceChildren();
      return {topImprovableCodes, currentGpa4: outlook.currentGpa4 ?? null};
    }

    tableWrap.hidden = false;
    emptyNote.hidden = true;

    const itemByCode = new Map(outlook.items.map(item => [item.code, item]));
    const baseMaxPoints = baseLedger.pointsUnits + futureCredits * MAX_GPA;
    const baseMaxCredits = baseLedger.countedCredits + futureCredits;
    const rows = candidates.map(attempt => {
      const solved = itemByCode.get(attempt.code) || null;
      const pinned = activeAssumptions[attempt.code] || '';
      const denom = baseMaxCredits + (attempt.isFailed ? baseLedger.failedCredits : 0);
      let impact;
      if (pinned && pinned in LETTER_UNITS) {
        const pinnedUnits = LETTER_UNITS[pinned];
        if (attempt.isFailed) {
          const nextCredits = baseMaxCredits + attempt.credits;
          if (baseMaxCredits > 0 && nextCredits > 0) {
            const before = baseMaxPoints / (SCALE * baseMaxCredits);
            const after = (baseMaxPoints + pinnedUnits * attempt.credits) / (SCALE * nextCredits);
            impact = Math.round((after - before) * 10_000) / 10_000;
          } else {
            impact = 0;
          }
        } else {
          impact = denom > 0
            ? Math.round(((pinnedUnits - (attempt.units ?? 0)) * attempt.credits / (SCALE * denom)) * 10_000) / 10_000
            : 0;
        }
      } else {
        impact = solved ? solved.impact
          : (denom > 0 ? Math.round(((MAX_GPA - (attempt.units ?? 0)) * attempt.credits / (SCALE * denom)) * 10_000) / 10_000 : 0);
      }
      return {attempt, solved, impact, pinned};
    }).sort((a, b) => (b.impact - a.impact) || a.attempt.code.localeCompare(b.attempt.code));

    const fragment = document.createDocumentFragment();
    for (const {attempt, solved, impact, pinned} of rows) {
      const tr = document.createElement('tr');
      tr.dataset.courseCode = attempt.code;
      tr.setAttribute('role', 'row');

      const tdCourse = document.createElement('td');
      const codeEl = document.createElement('span');
      codeEl.className = 'gpa-course-code';
      codeEl.textContent = attempt.code;
      tdCourse.appendChild(codeEl);
      if (attempt.name) {
        const nameEl = document.createElement('span');
        nameEl.className = 'gpa-course-name';
        nameEl.textContent = attempt.name;
        tdCourse.appendChild(nameEl);
      }
      tr.appendChild(tdCourse);

      const tdCredits = document.createElement('td');
      tdCredits.textContent = String(attempt.credits);
      tr.appendChild(tdCredits);

      const tdCurrent = document.createElement('td');
      const curPill = document.createElement('span');
      curPill.className = 'gpa-letter-pill' + (attempt.isFailed ? ' is-failed' : '');
      curPill.textContent = attempt.letter;
      tdCurrent.appendChild(curPill);
      tr.appendChild(tdCurrent);

      const tdMin = document.createElement('td');
      if (pinned) {
        const pinPill = document.createElement('span');
        pinPill.className = 'gpa-letter-pill is-pinned';
        pinPill.textContent = copy(`Đã ghim: ${pinned}`, `Pinned: ${pinned}`);
        tdMin.appendChild(pinPill);
      } else if (attempt.isFailed) {
        if (outlook.state === 'needs_improvement' && outlook.notes.includes('retake_variant_included') && outlook.requiredLevel) {
          tdMin.textContent = copy(`Học lại ≥ ${outlook.requiredLevel}`, `Retake ≥ ${outlook.requiredLevel}`);
        } else if (outlook.state === 'unreachable') {
          tdMin.textContent = copy('A+ (tối đa)', 'A+ (max)');
        } else {
          tdMin.textContent = '—';
        }
      } else if (outlook.state === 'needs_improvement') {
        tdMin.textContent = solved?.minLetter
          ? `≥ ${solved.minLetter}`
          : copy('Giữ nguyên', 'Keep current');
      } else if (outlook.state === 'unreachable') {
        tdMin.textContent = copy('A+ (tối đa)', 'A+ (max)');
      } else {
        tdMin.textContent = '—';
      }
      tr.appendChild(tdMin);

      const tdImpact = document.createElement('td');
      tdImpact.className = 'gpa-impact-cell';
      tdImpact.textContent = impact > 0
        ? '+' + format(impact, 2)
        : impact < 0
          ? '-' + format(Math.abs(impact), 2)
          : format(0, 2);
      tr.appendChild(tdImpact);

      const tdWhatIf = document.createElement('td');
      const select = document.createElement('select');
      select.className = 'gpa-whatif-select' + (pinned ? ' is-active' : '');
      select.dataset.courseCode = attempt.code;
      select.setAttribute('aria-label', copy(
        `Ghim điểm giả định cho ${attempt.code}`,
        `Pin assumed grade for ${attempt.code}`,
      ));
      const autoOpt = document.createElement('option');
      autoOpt.value = '';
      autoOpt.textContent = copy('Mặc định (tự động)', 'Default (auto)');
      select.appendChild(autoOpt);
      for (const letter of LADDER) {
        const opt = document.createElement('option');
        opt.value = letter;
        opt.textContent = letter;
        select.appendChild(opt);
      }
      select.value = pinned;
      select.addEventListener('change', () => {
        if (select.value) whatIfAssumptions[attempt.code] = select.value;
        else delete whatIfAssumptions[attempt.code];
        const hadFocus = document.activeElement === select;
        render(Boolean(select.value));
        if (hadFocus) {
          [...tbody.querySelectorAll('.gpa-whatif-select')]
            .find(control => control.dataset.courseCode === attempt.code)
            ?.focus({preventScroll: true});
        }
      });
      tdWhatIf.appendChild(select);
      tr.appendChild(tdWhatIf);

      Array.from(tr.cells).forEach((cell, index) => {
        cell.setAttribute('role', 'cell');
        const header = mobileHeaders[index];
        if (!header || index === 0) return;
        const label = document.createElement('span');
        label.className = 'gpa-course-field-label';
        label.setAttribute('aria-hidden', 'true');
        label.textContent = copy(translated.get(header), header.dataset.gpaEn);
        cell.prepend(label);
      });
      fragment.appendChild(tr);
    }
    tbody.replaceChildren(fragment);
    return {
      topImprovableCodes,
      currentGpa4: outlook.currentGpa4 ?? null,
      pinnedProjection: hasAssumptions ? outlook.maxGpa4 : null,
    };
  }

  function cancelImport() {
    importRequest?.abort();
    importRequest = null;
  }

  function reset(markTouched = false) {
    cancelImport();
    imported = false; hasVnuValues = false; boundTotal = null; boundProgramName = null; loadedDigest = null;
    whatIfAssumptions = {};
    enteredGpa = false;
    if (markTouched) userTouched = true;
    ids.forEach(key => { inputs[key].value = ''; });
    inputs.target.value = format(3.6);
    if (thesisInput) thesisInput.value = format(DEFAULT_THESIS_MIN_GPA4);
    render();
  }

  async function importFromVnu() {
    const values = currentSource();
    if (!values) return;
    cancelImport();
    enteredGpa = false;
    if (boundTotal) inputs.total.value = '';
    imported = true; hasVnuValues = true; boundTotal = null; boundProgramName = null;
    inputs.current.value = format(values.current / SCALE, 4);
    inputs.earned.value = String(values.earned);
    const digest = source?.snapshot?.digest;
    loadedDigest = digest;
    if (!digest) { render(); return; }

    const controller = new AbortController();
    importRequest = controller;
    render();
    try {
      const response = await fetch('/me/academic-program', {
        credentials: 'same-origin', cache: 'no-store', signal: controller.signal,
      });
      if (!response.ok) return;
      const {binding, resolved_binding: resolvedBinding, programs, snapshot_digest: responseDigest} = await response.json();
      const activeBinding = resolvedBinding?.verified === true ? resolvedBinding
        : binding?.verified === true ? binding : null;
      if (importRequest !== controller || digest !== responseDigest || !activeBinding) return;
      const match = programs?.find(item => item.program_id === activeBinding.program_id
        && item.catalog_revision === activeBinding.catalog_revision);
      if (Number.isSafeInteger(match?.total_credits) && match.total_credits > 0 && match.total_credits <= 9999) {
        inputs.total.value = String(match.total_credits);
        boundTotal = match.catalog_status || 'bound';
        boundProgramName = typeof match.name === 'string' && match.name.trim() ? match.name.trim() : null;
      }
    } catch {
      // The manual form remains available when program binding can't be loaded.
    } finally {
      if (importRequest === controller) { importRequest = null; render(); }
    }
  }

  function maybeAutoImport() {
    if (gpaActive && !userTouched && !imported && !importRequest && currentSource()) {
      importFromVnu();
    }
  }

  useVnu.addEventListener('click', () => {
    userTouched = false;
    importFromVnu();
  });

  const whatIfResetBtn = node('gpa-whatif-reset');
  whatIfResetBtn?.addEventListener('click', () => {
    whatIfAssumptions = {};
    render();
  });

  thesisInput?.addEventListener('input', () => {
    render();
  });

  form.addEventListener('input', event => {
    if (event.target === inputs.current) enteredGpa = true;
    if (event.target === inputs.current || event.target === inputs.earned) {
      cancelImport();
      userTouched = true;
      imported = false; boundTotal = null; boundProgramName = null;
    } else if (event.target === inputs.total) {
      cancelImport();
      userTouched = true;
      boundTotal = null; boundProgramName = null;
    }
    render(event.target === inputs.current || event.target === inputs.earned || event.target === inputs.total);
  });
  form.addEventListener('submit', event => event.preventDefault());
  form.addEventListener('reset', event => { event.preventDefault(); reset(true); });
  presets.forEach(preset => preset.addEventListener('click', () => {
    inputs.target.value = format(Number(preset.dataset.gpaTarget)); render();
  }));
  document.addEventListener('workspace:gpa-open', () => {
    positionPresetRing();
    animateProgress();
    gpaActive = true;
    maybeAutoImport();
  });
  document.addEventListener('workspace:navigate', event => {
    gpaActive = event.detail === 'tab-gpa' || Boolean(document.getElementById('tab-gpa')?.classList.contains('active'));
    maybeAutoImport();
  });
  document.addEventListener('workspace:portal-data', event => {
    const latest = event.detail;
    if (!latest && hasVnuValues) {
      source = null; reset(false); return;
    }
    if (latest?.snapshot?.digest !== source?.snapshot?.digest) {
      cancelImport();
      whatIfAssumptions = {};
    }
    source = latest;
    maybeAutoImport();
    render();
  });
  document.addEventListener('workspace:account-change', event => {
    const account = event.detail;
    const next = account?.role === 'student' ? account.account_id + ':' + account.session_id : null;
    if (next !== sessionKey) {
      sessionKey = next; source = null; userTouched = false; reset(false);
    }
  });
  function translate() {
    for (const [el, vi] of translated) el.textContent = copy(vi, el.dataset.gpaEn);
    for (const [el, vi] of placeholders) el.placeholder = copy(vi, el.dataset.gpaPlaceholderEn);
    for (const [el, vi] of ariaLabels) el.setAttribute('aria-label', copy(vi, el.dataset.gpaAriaEn));
    const targetVal = units(inputs.target.value, 2, 400);
    if (Number.isInteger(targetVal)) inputs.target.value = format(targetVal / 100);
    if (thesisInput && thesisInput.value.trim()) {
      const parsedThesis = parseThesisThreshold(thesisInput.value);
      if (parsedThesis.valid) thesisInput.value = format(parsedThesis.value);
    }
    if (imported) {
      const currentVal = units(inputs.current.value, 4, MAX_GPA);
      if (Number.isInteger(currentVal)) inputs.current.value = format(currentVal / SCALE, 4);
    }
    render();
  }
  document.addEventListener('workspace:language-change', translate);
  translate();
}
