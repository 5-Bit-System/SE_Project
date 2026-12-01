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
  const extra = MAX_GPA * future;
  const best = currentPoints + extra;
  const lower = Math.max(0, currentPoints - uncertainty) + extra;
  const upper = Math.min(MAX_GPA * past, currentPoints + uncertainty) + extra;
  const state = upper < threshold * credits ? 'unreachable'
    : lower < targetUnits * credits ? 'borderline' : 'reachable';

  return {
    state, progress, future, past,
    estimatedCounts: counted === null || remaining === null,
    estimatedPoints: uncertainty > 0,
    maximum: displayedGpa(best, credits),
    unroundedMaximum: best / credits / SCALE,
    required: future ? Math.max(0, Math.ceil((threshold * credits - currentPoints) / future)) / SCALE : null,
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
  const ids = ['current', 'earned', 'target', 'total', 'counted', 'remaining', 'points'];
  const inputs = Object.fromEntries(ids.map(key => [key, node('gpa-' + key)]));
  const useVnu = node('gpa-import');
  const presets = [...form.querySelectorAll('[data-gpa-target]')];
  const translated = new Map([...document.querySelectorAll('[data-gpa-en]')].map(el => [el, el.textContent]));
  const en = () => window.workspaceI18n.language === 'en';
  const copy = (vi, english) => en() ? english : vi;
  const format = (number, maximumFractionDigits = 2) => new Intl.NumberFormat(copy('vi-VN', 'en-GB'), {
    minimumFractionDigits: 2, maximumFractionDigits, useGrouping: false,
  }).format(number);

  let source = null, imported = false, hasVnuValues = false, loadedDigest = null;
  let importRequest = null, sessionKey = null, boundTotal = null;

  function currentSource() {
    const current = units(source?.summary?.gpa4, 4, MAX_GPA);
    const earned = units(source?.summary?.earnedCredits, 0, 9999);
    return Number.isInteger(current) && Number.isInteger(earned) ? {current, earned} : null;
  }

  function sourceMessage() {
    if (importRequest) return copy('Đang đối chiếu khung chương trình…', 'Checking the program curriculum…');
    if (!imported) return currentSource()
      ? copy('Nhập tay hoặc lấy số từ bảng điểm VNU đã lưu.', 'Enter values or use your saved VNU transcript.')
      : copy('Bạn có thể nhập tay khi chưa có bảng điểm VNU.', 'You can enter values without a VNU transcript.');
    if (loadedDigest !== source?.snapshot?.digest) {
      return copy('Bảng điểm đã thay đổi. Bấm Dùng bảng điểm VNU để lấy số mới.',
        'The transcript has changed. Use the VNU transcript again to get the latest values.');
    }
    if (boundTotal === 'draft_unverified') return copy(
      'GPA và tín chỉ tích lũy từ VNU. Tổng tín chỉ theo khung đang rà soát.',
      'GPA and earned credits from VNU. The curriculum credit total is under review.',
    );
    return boundTotal
      ? copy('GPA và tín chỉ tích lũy từ VNU. Tổng tín chỉ theo khung đã chọn.',
        'GPA and earned credits from VNU. Total credits from the selected curriculum.')
      : copy('Dùng GPA và tín chỉ tích lũy từ VNU. Bạn có thể nhập tổng tín chỉ chương trình.',
        'Using GPA and earned credits from VNU. You can enter the program credit total.');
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
    useVnu.disabled = !currentSource() || Boolean(importRequest);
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
    inputs.counted.placeholder = Number.isInteger(units(values.earned, 0, 9999)) ? values.earned.trim() : '—';
    inputs.remaining.placeholder = progress ? String(progress.remaining) : '—';

    node('gpa-message').closest('.gpa-results').dataset.state = result.state;
    const messages = {
      waiting: copy('Nhập GPA hiện tại, mục tiêu và các tín chỉ để tính dự báo.',
        'Enter a current GPA, target and credits to see your projection.'),
      invalid: copy('Kiểm tra các ô được đánh dấu. GPA từ 0 đến 4, tín chỉ là số nguyên.',
        'Check the marked fields. GPA ranges from 0 to 4 and credits are whole numbers.'),
      'points-need-credits': copy('Nhập tín chỉ đã tính GPA cùng tổng điểm nhân tín chỉ.',
        'Enter credits already counted in GPA along with the weighted grade total.'),
      'no-credits': copy('Chưa có tín chỉ tính GPA trong kịch bản này.', 'There are no GPA credits in this scenario.'),
      reachable: copy('Có thể đạt mục tiêu theo kịch bản này.', 'This target is reachable in this scenario.'),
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
          `Theo kịch bản này, bạn không thể đạt GPA ${goal} kể cả khi tất cả học phần còn tính GPA đều đạt A+.`,
          `In this scenario, a GPA of ${goal} is out of reach even with an A+ in every remaining course that counts toward GPA.`,
        )
        : copy(
          `Bạn không thể đạt GPA ${goal} trong kịch bản này vì không còn tín chỉ tính GPA.`,
          `A GPA of ${goal} is out of reach in this scenario because there are no GPA credits remaining.`,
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
        notes.push(result.future === 0
          ? copy('Không còn tín chỉ tính GPA trong kịch bản này.', 'There are no future GPA credits in this scenario.')
          : copy(
            'Tính trên ' + result.past + ' tín chỉ đã có và ' + result.future + ' tín chỉ tương lai. Điểm cần đạt tính theo mốc GPA làm tròn hai chữ số.',
            'Based on ' + result.past + ' past and ' + result.future + ' future GPA credits. The required average uses the GPA rounded to two decimals.',
          ));
      }
      if (result.estimatedCounts) notes.push(copy('Đang dùng tiến độ chương trình cho số tín chỉ tính GPA còn thiếu.',
        'Program progress fills in the missing GPA credit counts.'));
      if (result.estimatedPoints) notes.push(copy('GPA hiện tại có thể đã được làm tròn.', 'The current GPA may already be rounded.'));
      if (result.state === 'borderline') notes.push(copy('GPA tối đa trước khi làm tròn: ', 'Maximum GPA before rounding: ')
        + format(result.unroundedMaximum, 4) + '.');
    }
    node('gpa-assumptions').textContent = notes.join(' ');
  }

  function cancelImport() {
    importRequest?.abort();
    importRequest = null;
  }

  function reset() {
    cancelImport();
    imported = false; hasVnuValues = false; boundTotal = null; loadedDigest = null;
    ids.forEach(key => { inputs[key].value = ''; });
    inputs.target.value = format(3.6);
    render();
  }

  useVnu.addEventListener('click', async () => {
    const values = currentSource();
    if (!values) return;
    cancelImport();
    if (boundTotal) inputs.total.value = '';
    imported = true; hasVnuValues = true; boundTotal = null;
    inputs.current.value = format(values.current / SCALE, 4);
    inputs.earned.value = String(values.earned);
    for (const key of ['counted', 'remaining', 'points']) inputs[key].value = '';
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
      const {binding, programs, snapshot_digest: responseDigest} = await response.json();
      if (importRequest !== controller || digest !== responseDigest || binding?.verified !== true) return;
      const match = programs?.find(item => item.program_id === binding.program_id
        && item.catalog_revision === binding.catalog_revision);
      if (Number.isSafeInteger(match?.total_credits) && match.total_credits > 0 && match.total_credits <= 9999) {
        inputs.total.value = String(match.total_credits);
        boundTotal = match.catalog_status || 'bound';
      }
    } catch {
      // The manual form remains available when program binding can't be loaded.
    } finally {
      if (importRequest === controller) { importRequest = null; render(); }
    }
  });

  form.addEventListener('input', event => {
    if ([inputs.current, inputs.earned, inputs.total].includes(event.target)) {
      cancelImport();
      imported = false; boundTotal = null;
    }
    render();
  });
  form.addEventListener('submit', event => event.preventDefault());
  form.addEventListener('reset', event => { event.preventDefault(); reset(); });
  presets.forEach(preset => preset.addEventListener('click', () => {
    inputs.target.value = format(Number(preset.dataset.gpaTarget)); render();
  }));
  document.addEventListener('workspace:portal-data', event => {
    const latest = event.detail;
    if (!latest && hasVnuValues) {
      source = null; reset(); return;
    }
    if (latest?.snapshot?.digest !== source?.snapshot?.digest) cancelImport();
    source = latest;
    render();
  });
  document.addEventListener('workspace:account-change', event => {
    const account = event.detail;
    const next = account?.role === 'student' ? account.account_id + ':' + account.session_id : null;
    if (next !== sessionKey) {
      sessionKey = next; source = null; reset();
    }
  });
  function translate() {
    for (const [el, vi] of translated) el.textContent = copy(vi, el.dataset.gpaEn);
    const presetsLabel = form.querySelector('[data-gpa-aria-en]');
    presetsLabel.setAttribute('aria-label', copy('Mốc GPA tham chiếu', presetsLabel.dataset.gpaAriaEn));
    render();
  }
  document.addEventListener('workspace:language-change', translate);
  translate();
}
