const SCALE = 10_000;
const MAX_GPA = 4 * SCALE;
const HALF_HUNDREDTH = 50;

// Keep grade points as integers until display so an exact 3.595 rounds to 3.60.
function units(value, decimals, max) {
  const text = String(value ?? '').trim();
  if (!text) return null;
  const parts = /^(\d+)(?:[.,](\d+))?$/.exec(text);
  if (!parts || (parts[2]?.length || 0) > decimals) return NaN;
  const number = Number(parts[1]) * 10 ** decimals + Number((parts[2] || '').padEnd(decimals, '0'));
  return Number.isSafeInteger(number) && number <= max ? number : NaN;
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

if (typeof document !== 'undefined') {
  initPlanner();
}

function initPlanner() {
  const node = id => document.getElementById(id);
  const planner = node('gpa-planner');
  if (!planner) return;
  const form = node('gpa-form');
  const ids = ['current', 'earned', 'target', 'total'];
  const inputs = Object.fromEntries(ids.map(key => [key, node('gpa-' + key)]));
  const useVnu = node('gpa-import');
  const presets = [...form.querySelectorAll('[data-gpa-target]')];
  const translated = new Map([...document.querySelectorAll('[data-gpa-en]')].map(el => [el, el.textContent]));
  const placeholders = new Map([...document.querySelectorAll('[data-gpa-placeholder-en]')].map(el => [el, el.placeholder]));
  const en = () => window.workspaceI18n?.language === 'en';
  const copy = (vi, english) => en() ? english : vi;
  const format = (number, maximumFractionDigits = 2) => new Intl.NumberFormat(copy('vi-VN', 'en-GB'), {
    minimumFractionDigits: 2, maximumFractionDigits, useGrouping: false,
  }).format(number);

  let source = null, imported = false, hasVnuValues = false, loadedDigest = null;
  let importRequest = null, sessionKey = null, boundTotal = null, boundProgramName = null;
  let userTouched = false;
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

  function render() {
    const values = Object.fromEntries(ids.map(key => [key, inputs[key].value]));
    const result = projectGpa(values);
    const target = units(values.target, 2, 400);
    for (const key of ids) inputs[key].setAttribute('aria-invalid', String(result.invalid?.includes(key) || false));
    for (const preset of presets) {
      preset.setAttribute('aria-pressed', String(units(preset.dataset.gpaTarget, 2, 400) === target));
    }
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
      node('gpa-progress-label').textContent = copy(
        'Đã tích lũy ' + earned + '/' + total + ' tín chỉ · còn ' + remaining,
        earned + '/' + total + ' credits earned · ' + remaining + ' remaining',
      );
    }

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
      node('gpa-warning-maximum').textContent = format(result.maximum) + label;
    } else {
      node('gpa-warning-message').textContent = '';
      node('gpa-warning-maximum').textContent = '';
    }
    const notes = [];
    if (hasMetrics) {
      node('gpa-needed').textContent = result.required === null ? '—' : format(result.required, 4);
      node('gpa-maximum').textContent = format(result.maximum);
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
  }

  function cancelImport() {
    importRequest?.abort();
    importRequest = null;
  }

  function reset(markTouched = false) {
    cancelImport();
    imported = false; hasVnuValues = false; boundTotal = null; boundProgramName = null; loadedDigest = null;
    if (markTouched) userTouched = true;
    ids.forEach(key => { inputs[key].value = ''; });
    inputs.target.value = format(3.6);
    render();
  }

  async function importFromVnu() {
    const values = currentSource();
    if (!values) return;
    cancelImport();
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

  form.addEventListener('input', event => {
    if ([inputs.current, inputs.earned, inputs.total].includes(event.target)) {
      cancelImport();
      userTouched = true;
      imported = false; boundTotal = null; boundProgramName = null;
    }
    render();
  });
  form.addEventListener('submit', event => event.preventDefault());
  form.addEventListener('reset', event => { event.preventDefault(); reset(true); });
  presets.forEach(preset => preset.addEventListener('click', () => {
    inputs.target.value = format(Number(preset.dataset.gpaTarget)); render();
  }));
  document.addEventListener('workspace:gpa-open', () => {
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
    if (latest?.snapshot?.digest !== source?.snapshot?.digest) cancelImport();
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
    const presetsLabel = form.querySelector('[data-gpa-aria-en]');
    if (presetsLabel) {
      presetsLabel.setAttribute('aria-label', copy('Mốc GPA tham chiếu', presetsLabel.dataset.gpaAriaEn));
    }
    const targetVal = units(inputs.target.value, 2, 400);
    if (Number.isInteger(targetVal)) inputs.target.value = format(targetVal / 100);
    if (imported) {
      const currentVal = units(inputs.current.value, 4, MAX_GPA);
      if (Number.isInteger(currentVal)) inputs.current.value = format(currentVal / SCALE, 4);
    }
    render();
  }
  document.addEventListener('workspace:language-change', translate);
  translate();
}
