/* Descriptive source statistics only. No GPA policy, pass inference or catalog matching. */
export function sourceNumber(value, max = Infinity) {
  const raw = String(value ?? '').trim();
  if (!/^\d+(?:[.,]\d+)?$/.test(raw)) return null;
  const number = Number(raw.replace(',', '.'));
  return Number.isFinite(number) && number <= max ? number : null;
}

export const gradeColors = ['#2d70d4', '#1a7f7f', '#6f54dc', '#9a691f', '#cf2a8d', '#1b8344', '#30831b', '#d53434', '#b533d5', '#6b7f1a'];

export function sourceStatistics(attempts, year = '') {
  const terms = new Map(), letters = new Map();
  let count = 0, missingGrades = 0, missingGrades4 = 0, invalidCredits = 0, zeroCreditAttempts = 0;
  let weightedPoints10 = 0, weightedCredits10 = 0, weightedPoints4 = 0, weightedCredits4 = 0;
  for (const attempt of attempts) {
    const term = String(attempt.term || '');
    const match = term.match(/(\d{4})\s*[-–]\s*(\d{4})/);
    const academicYear = match ? `${match[1]}–${match[2]}` : '';
    if (year && academicYear !== year) continue;
    count++;
    if (!terms.has(term)) terms.set(term, {term, year: academicYear, count: 0,
      grades: [], grades4: [], credits: 0, knownCredits: 0,
      weightedPoints10: 0, weightedCredits10: 0, weightedPoints4: 0, weightedCredits4: 0,
      order: match ? Number(match[1]) * 10 + Number(term.match(/K[ỲÌ]\s*(\d+)/i)?.[1] || 0) : Infinity});
    const group = terms.get(term); group.count++;
    const credits = sourceNumber(attempt.credits);
    if (credits === 0) zeroCreditAttempts++;
    const grade = sourceNumber(attempt.grade10, 10);
    if (grade === null) missingGrades++;
    else {
      group.grades.push(grade);
      if (credits > 0) {
        group.weightedPoints10 += grade * credits; group.weightedCredits10 += credits;
        weightedPoints10 += grade * credits; weightedCredits10 += credits;
      }
    }
    const grade4 = sourceNumber(attempt.grade4, 4);
    if (grade4 === null) missingGrades4++;
    else {
      group.grades4.push(grade4);
      if (credits > 0) {
        group.weightedPoints4 += grade4 * credits; group.weightedCredits4 += credits;
        weightedPoints4 += grade4 * credits; weightedCredits4 += credits;
      }
    }
    if (credits === null) invalidCredits++; else { group.credits += credits; group.knownCredits++; }
    const letter = String(attempt.letter ?? '').trim();
    letters.set(letter, (letters.get(letter) || 0) + 1);
  }
  const groups = [...terms.values()].sort((a, b) => a.order - b.order || a.term.localeCompare(b.term));
  groups.forEach(group => {
    group.mean = group.weightedCredits10 ? group.weightedPoints10 / group.weightedCredits10 : null;
    group.mean4 = group.weightedCredits4 ? group.weightedPoints4 / group.weightedCredits4 : null;
  });
  const rank = ['A+', 'A', 'B+', 'B', 'C+', 'C', 'D+', 'D', 'F'];
  return {count, missingGrades, missingGrades4, invalidCredits, zeroCreditAttempts, groups,
    weightedMean10: weightedCredits10 ? weightedPoints10 / weightedCredits10 : null,
    weightedMean4: weightedCredits4 ? weightedPoints4 / weightedCredits4 : null,
    weightedCredits10, weightedCredits4,
    letters: [...letters].sort(([a], [b]) => {
      const x = rank.indexOf(a), y = rank.indexOf(b);
      return (x < 0 ? 99 : x) - (y < 0 ? 99 : y) || a.localeCompare(b);
    })};
}

export function filterDrilldownAttempts(attempts, selection, year = '') {
  return attempts.filter(attempt => {
    const term = String(attempt.term || '');
    const match = term.match(/(\d{4})\s*[-–]\s*(\d{4})/);
    if (year && (!match || `${match[1]}–${match[2]}` !== year)) return false;
    if (selection.kind === 'term') return term === selection.term;
    if (selection.kind === 'grade') return String(attempt.letter ?? '').trim() === selection.letter;
    return false;
  });
}

if (typeof document !== 'undefined') {
  const $ = id => document.getElementById(`analytics-${id}`);
  const t = (vi, en) => window.workspaceI18n.language === 'en' ? en : vi;
  const number = value => value === null ? '—' : new Intl.NumberFormat(
    window.workspaceI18n.language === 'en' ? 'en' : 'vi', {maximumFractionDigits: 2}).format(value);
  let source = null, detailSelection = null, detailTrigger = null;
  function element(tag, text, cls = '') {
    const node = document.createElement(tag); node.textContent = text; node.className = cls; return node;
  }
  function svgElement(tag, attrs = {}) {
    const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
    Object.entries(attrs).forEach(([key, value]) => node.setAttribute(key, String(value)));
    return node;
  }
  const phone = matchMedia('(max-width: 520px)');
  phone.addEventListener('change', render);
  const termLabel = group => {
    if (!group.term) return t('Chưa xếp học kỳ', 'Unassigned semester');
    const semester = group.term.match(/K[ỲÌ]\s*(\d+)/i)?.[1];
    return semester && group.year ? `${t('HK', 'S')}${semester} · ${group.year}` : group.term;
  };
  // Chart axes have little room: "HK1 22–23". Full labels stay in tooltips and tables.
  const axisLabel = group => termLabel(group).replace(/ · \d{2}(\d{2})\s*[-–]\s*\d{2}(\d{2})$/, ' $1–$2');
  function svgRoot(label, width, height) {
    const root = svgElement('svg', {viewBox: `0 0 ${width} ${height}`, role: 'img', 'aria-label': label});
    return root;
  }
  // No grades may be claimed missing before the transcript has been read.
  const pending = () => !source && Boolean(window.workspaceProfilePending?.());
  function empty(target, message) {
    target.replaceChildren(element('p', pending() ? t('Đang tải…', 'Loading…') : message, 'analytics-empty'));
  }
  function syncDetailControls() {
    document.querySelectorAll('#dashboard-analytics [aria-controls="analytics-detail"]').forEach(control => {
      const active = detailSelection?.kind === 'term'
        ? control.dataset.detailTerm === detailSelection.term && Number(control.dataset.detailScale) === detailSelection.scale
        : detailSelection?.kind === 'grade' && control.dataset.detailLetter === detailSelection.letter;
      control.setAttribute('aria-expanded', String(Boolean(active)));
    });
  }
  function closeDetail(restoreFocus = false) {
    const trigger = detailTrigger;
    detailSelection = null; detailTrigger = null;
    if ($('detail').open) $('detail').close();
    document.documentElement.style.removeProperty('--analytics-scrollbar-width');
    $('detail-table').replaceChildren();
    $('detail-title').textContent = '';
    $('detail-meta').textContent = '';
    syncDetailControls();
    if (restoreFocus) (trigger?.isConnected ? trigger : $('year')).focus({preventScroll: true});
  }
  function renderDetail() {
    if (!detailSelection || !source?.snapshot?.attempts) { closeDetail(); return; }
    const selection = detailSelection, year = $('year').value;
    const rows = filterDrilldownAttempts(source.snapshot.attempts, selection, year);
    const match = selection.kind === 'term' ? selection.term.match(/(\d{4})\s*[-–]\s*(\d{4})/) : null;
    const label = selection.kind === 'term'
      ? termLabel({term: selection.term, year: match ? `${match[1]}–${match[2]}` : ''})
      : selection.letter || t('Chưa có điểm chữ', 'No letter grade');
    const title = `${t('Bảng điểm', 'Transcript')} · ${label}`;
    $('detail-title').textContent = title;
    $('detail-close').setAttribute('aria-label', t('Đóng bảng điểm', 'Close transcript'));
    $('detail-meta').textContent = selection.kind === 'term'
      ? `${t('Hệ', 'Scale')} ${selection.scale} · ${rows.length} ${t('lượt học', 'attempts')} · ${t('Gồm cả lượt chưa có điểm', 'Includes ungraded attempts')}`
      : `${year ? `${t('Năm học', 'Academic year')} ${year}` : t('Tất cả năm học', 'All academic years')} · ${rows.length} ${t('lượt học', 'attempts')}`;
    const table = $('detail-table'); table.replaceChildren();
    table.append(element('caption', title, 'sr-only'));
    const header = table.createTHead().insertRow();
    [t('Mã học phần', 'Course code'), t('Học phần', 'Course'), t('Tín chỉ', 'Credits'),
      t('Hệ 10', 'Scale 10'), t('Điểm chữ', 'Letter grade'), t('Hệ 4', 'Scale 4')].forEach(value => {
      const cell = document.createElement('th'); cell.scope = 'col'; cell.textContent = value; header.append(cell);
    });
    const groups = sourceStatistics(rows).groups;
    [...groups.filter(group => group.term).reverse(), ...groups.filter(group => !group.term)].forEach(group => {
      const body = table.createTBody(), heading = body.insertRow();
      heading.className = 'analytics-detail-term';
      const labelCell = document.createElement('th'); labelCell.scope = 'rowgroup'; labelCell.colSpan = 6;
      labelCell.textContent = termLabel(group); heading.append(labelCell);
      rows.filter(row => String(row.term || '') === group.term).forEach(attempt => {
        const row = body.insertRow(); row.dataset.sourceCode = String(attempt.code ?? '');
        ['code', 'name', 'credits', 'grade10', 'letter', 'grade4'].forEach(key => {
          row.insertCell().textContent = String(attempt[key] ?? '').trim() || '—';
        });
      });
    });
    if (!rows.length) {
      const cell = table.createTBody().insertRow().insertCell(); cell.colSpan = 6;
      cell.textContent = t('Không có lượt học phù hợp.', 'No matching attempts.');
    }
    syncDetailControls();
    if (!$('detail').open) {
      document.documentElement.style.setProperty('--analytics-scrollbar-width', `${window.innerWidth - document.documentElement.clientWidth}px`);
      $('detail').showModal();
    }
  }
  function openDetail(selection, trigger) {
    if (detailSelection?.kind === selection.kind && detailSelection?.term === selection.term
        && detailSelection?.scale === selection.scale && detailSelection?.letter === selection.letter) {
      closeDetail(true); return;
    }
    detailSelection = selection; detailTrigger = trigger;
    renderDetail(); $('detail-title').focus({preventScroll: true});
  }
  const pointTooltip = element('div', '', 'chart-point-tooltip');
  pointTooltip.hidden = true;
  pointTooltip.setAttribute('aria-hidden', 'true');
  document.body.append(pointTooltip);
  const hidePointTooltip = () => { pointTooltip.hidden = true; };
  function showPointTooltip(point) {
    pointTooltip.textContent = point.getAttribute('aria-label');
    pointTooltip.hidden = false;
    const box = point.getBoundingClientRect();
    const width = pointTooltip.offsetWidth, height = pointTooltip.offsetHeight;
    const left = Math.max(8, Math.min(innerWidth - width - 8, (box.left + box.right - width) / 2));
    const top = box.top - height - 12 > 0 ? box.top - height - 12 : box.bottom + 12;
    Object.assign(pointTooltip.style, {left: `${left}px`, top: `${top}px`});
  }
  window.addEventListener('resize', hidePointTooltip);
  document.addEventListener('scroll', hidePointTooltip, true);

  function trend(stats, scale) {
    hidePointTooltip();
    const four = scale === 4, meanKey = four ? 'mean4' : 'mean', gradesKey = four ? 'grades4' : 'grades';
    const container = $(four ? 'trend4' : 'trend'); container.replaceChildren();
    if (!stats.groups.some(group => group[meanKey] !== null)) {
      empty(container, four ? t('Chưa có điểm hệ 4 hợp lệ để vẽ biểu đồ.', 'No valid 4-point grades to plot.')
        : t('Chưa có điểm hệ 10 hợp lệ để vẽ biểu đồ.', 'No valid 10-point grades to plot.')); return;
    }
    const terms = stats.groups.length, manyTerms = terms > 5;
    const width = phone.matches ? Math.max(316, terms * 40 + 36) : manyTerms ? Math.max(540, stats.groups.length * 116 + 100) : 440, height = 248, left = 46, right = width - 34;
    const baseline = 192, plotHeight = 156;
    const svg = svgRoot(four ? t('Điểm trung bình gia quyền theo tín chỉ từng học kỳ, thang 0 đến 4', 'Credit-weighted mean by semester, from 0 to 4')
      : t('Điểm trung bình gia quyền theo tín chỉ từng học kỳ, thang 0 đến 10', 'Credit-weighted mean by semester, from 0 to 10'), width, height);
    svg.style.minWidth = `${phone.matches ? terms * 40 : width}px`;
    svg.setAttribute('role', 'group');
    for (const value of four ? [0, 1, 2, 3, 4] : [0, 2, 4, 6, 8, 10]) {
      const y = baseline - value * plotHeight / scale;
      svg.append(svgElement('line', {x1: left, x2: right, y1: y, y2: y, class: 'chart-grid-line'}));
      const label = svgElement('text', {x: left - 14, y: y + 4, 'text-anchor': 'end', class: 'chart-axis'});
      label.textContent = value; svg.append(label);
    }
    const xAt = i => stats.groups.length === 1 ? (left + right) / 2 : left + i * (right - left) / (stats.groups.length - 1);
    let segment = [];
    function flush() {
      if (segment.length > 1) svg.append(svgElement('polyline', {points: segment.join(' '), class: 'chart-trend-line'}));
      segment = [];
    }
    stats.groups.forEach((group, index) => {
      const x = xAt(index);
      const label = svgElement('text', {x, y: 226, 'text-anchor': 'middle', class: 'chart-axis chart-term'});
      // Phones stack "HK1" over "22–23", naming each year once, so every semester fits.
      const lines = phone.matches ? termLabel(group).replace(/\b20(?=\d\d)/g, '').split(' · ') : [axisLabel(group)];
      if (phone.matches && index && group.year === stats.groups[index - 1].year) lines.length = 1;
      lines.forEach((line, row) => {
        const part = svgElement('tspan', {x, dy: row * 15}); part.textContent = line; label.append(part);
      });
      svg.append(label);
      // No numeric zero or connecting line is invented for a semester without grades.
      if (group[meanKey] === null) { flush(); return; }
      segment.push(`${x},${baseline - group[meanKey] * plotHeight / scale}`);
    }); flush();
    stats.groups.forEach((group, index) => {
      if (group[meanKey] === null) return;
      const x = xAt(index), y = baseline - group[meanKey] * plotHeight / scale;
      const dot = svgElement('circle', {cx: x, cy: y, r: 5, tabindex: group.term ? 0 : -1,
        ...(group.term ? {role: 'button', 'aria-controls': 'analytics-detail', 'aria-haspopup': 'dialog', 'aria-expanded': false,
          'data-detail-term': group.term, 'data-detail-scale': scale} : {}), class: 'chart-point',
        'aria-label': `${termLabel(group)}: ${number(group[meanKey])} / ${scale}; ${group[gradesKey].length} ${t('lượt có điểm', 'graded attempts')}${group.term ? `; ${t('Xem bảng điểm tại Dashboard', 'Show transcript on dashboard')}` : ''}`});
      if (group.term) {
        const showDetail = () => openDetail({kind: 'term', term: group.term, scale}, dot);
        dot.addEventListener('click', showDetail);
        dot.addEventListener('keydown', event => {
          if (event.key !== 'Enter' && event.key !== ' ') return;
          event.preventDefault(); showDetail();
        });
      }
      dot.addEventListener('pointerenter', () => showPointTooltip(dot));
      dot.addEventListener('pointerleave', hidePointTooltip);
      dot.addEventListener('focus', () => showPointTooltip(dot));
      dot.addEventListener('blur', hidePointTooltip);
      const label = svgElement('text', {x, y: y - 14, 'text-anchor': 'middle', class: 'chart-point-label'});
      const halo = svgElement('circle', {cx: x, cy: y, r: 10, class: 'chart-point-halo', 'aria-hidden': 'true'});
      label.textContent = number(group[meanKey]); svg.append(dot, halo, label);
    }); container.append(svg);
  }
  function credits(stats) {
    const container = $('credits'); container.replaceChildren();
    const max = Math.max(1, ...stats.groups.map(group => group.credits));
    if (!stats.groups.some(group => group.knownCredits)) {
      empty(container, t('Chưa có tín chỉ hợp lệ để vẽ biểu đồ.', 'No valid credit values to plot.')); return;
    }
    stats.groups.forEach(group => {
      const row = element('div', '', 'credit-chart-row');
      const title = element('span', termLabel(group), 'credit-chart-term');
      const track = element('div', '', 'credit-chart-track');
      const value = group.knownCredits ? group.credits : null;
      const bar = element('div', '', 'credit-chart-bar'); bar.style.width = `${value === null ? 0 : value / max * 100}%`;
      track.append(bar);
      row.setAttribute('aria-label', `${termLabel(group)}: ${number(value)} ${t('tín chỉ', 'credits')}; ${group.knownCredits}/${group.count} ${t('lượt có tín chỉ', 'attempts with credits')}`);
      row.append(title, track, element('strong', number(value))); container.append(row);
    });
  }
  function distribution(stats) {
    const container = $('distribution'); container.replaceChildren();
    if (!stats.count) { empty(container, t('Chưa có lượt học để thống kê.', 'No attempts available.')); return; }
    const layout = element('div', '', 'distribution-layout');
    const svg = svgRoot(t('Phân bố ký hiệu điểm nguồn theo lượt học', 'Distribution of source grade labels by attempt'), 200, 200);
    svg.setAttribute('role', 'group');
    const radius = 69, circumference = 2 * Math.PI * radius;
    svg.append(svgElement('circle', {cx: 100, cy: 100, r: radius, fill: 'none', 'stroke-width': 22, class: 'chart-ring-bg'}));
    let offset = 0;
    const legend = element('ul', '', 'distribution-legend');
    stats.letters.forEach(([letter, count], index) => {
      const length = count / stats.count * circumference, color = gradeColors[index % gradeColors.length];
      const segment = svgElement('circle', {cx: 100, cy: 100, r: radius, fill: 'none', stroke: color,
        'stroke-width': 22, 'stroke-dasharray': `${length} ${circumference - length}`,
        'stroke-dashoffset': -offset, transform: 'rotate(-90 100 100)', class: 'chart-grade-segment',
        'data-grade-letter': letter, 'data-detail-letter': letter, role: 'button', tabindex: 0,
        'aria-controls': 'analytics-detail', 'aria-haspopup': 'dialog', 'aria-expanded': false});
      offset += length;
      const label = letter || t('Chưa có điểm chữ', 'No letter grade');
      const title = svgElement('title'); title.textContent = `${label}: ${count}`;
      segment.setAttribute('aria-label', `${t('Xem bảng điểm theo điểm chữ tại Dashboard', 'Show dashboard transcript for letter grade')}: ${label}, ${count}`);
      segment.append(title); svg.append(segment);
      const selectGrade = trigger => openDetail({kind: 'grade', letter}, trigger);
      segment.addEventListener('click', () => selectGrade(segment));
      segment.addEventListener('keydown', event => {
        if (event.key !== 'Enter' && event.key !== ' ') return;
        event.preventDefault(); selectGrade(segment);
      });
      const item = element('li', '');
      const button = element('button', '', 'distribution-grade-button');
      button.type = 'button'; button.dataset.gradeLetter = letter; button.dataset.detailLetter = letter;
      button.setAttribute('aria-controls', 'analytics-detail'); button.setAttribute('aria-expanded', 'false');
      button.setAttribute('aria-haspopup', 'dialog');
      button.setAttribute('aria-label', `${t('Xem bảng điểm theo điểm chữ tại Dashboard', 'Show dashboard transcript for letter grade')}: ${label}, ${count}`);
      const swatch = element('span', '', 'legend-swatch'); swatch.style.backgroundColor = color;
      button.append(swatch, element('span', label), element('strong', `${count} · ${number(count / stats.count * 100)}%`));
      button.addEventListener('click', () => selectGrade(button));
      item.append(button); legend.append(item);
    });
    const total = svgElement('text', {x: 100, y: 99, 'text-anchor': 'middle', class: 'chart-ring-total'}); total.textContent = stats.count;
    const caption = svgElement('text', {x: 100, y: 122, 'text-anchor': 'middle', class: 'chart-axis'}); caption.textContent = t('lượt học', 'attempts');
    svg.append(total, caption); layout.append(svg, legend); container.append(layout);
    legend.style.setProperty('--grade-count-width', `${Math.max(...[...legend.querySelectorAll('strong')].map(node => node.getBoundingClientRect().width))}px`);
  }
  function render() {
    const attempts = source?.snapshot?.attempts || [], year = $('year').value;
    const years = [...new Set(attempts.map(row => row.term?.match(/\d{4}\s*[-–]\s*\d{4}/)?.[0].replace(/\s/g, '').replace('-', '–')).filter(Boolean))].sort().reverse();
    $('year').replaceChildren(new Option(t('Tất cả năm học', 'All academic years'), ''));
    years.forEach(value => $('year').add(new Option(value, value))); $('year').value = years.includes(year) ? year : '';
    $('year').disabled = !attempts.length;
    const stats = sourceStatistics(attempts, $('year').value);
    const totalCredits = stats.groups.reduce((sum, group) => sum + (group.knownCredits ? group.credits : 0), 0);
    if ($('shared-note')) $('shared-note').textContent = t(
      'Điểm trung bình các biểu đồ bên dưới là trung bình gia quyền theo tín chỉ của các lượt có điểm hợp lệ; không phải GPA tích lũy chính thức.',
      'Credit-weighted mean of graded attempts per semester; not an official cumulative GPA.');
    if ($('year-label')) $('year-label').textContent = t('Năm học', 'Academic year');
    if ($('kpi-label-mean10')) $('kpi-label-mean10').textContent = t('Trung bình hệ 10', 'Scale-10 mean');
    if ($('kpi-label-mean4')) $('kpi-label-mean4').textContent = t('Trung bình hệ 4', 'Scale-4 mean');
    if ($('kpi-label-attempts')) $('kpi-label-attempts').textContent = t('Số lượt học', 'Attempts');
    if ($('kpi-label-terms')) $('kpi-label-terms').textContent = t('Học kỳ / Tín chỉ ghi nhận', 'Semesters / Recorded credits');
    if ($('kpi-mean10')) $('kpi-mean10').textContent = stats.weightedMean10 === null ? '—' : `${number(stats.weightedMean10)} / 10`;
    if ($('kpi-mean4')) $('kpi-mean4').textContent = stats.weightedMean4 === null ? '—' : `${number(stats.weightedMean4)} / 4`;
    if ($('kpi-attempts')) $('kpi-attempts').textContent = pending() ? '—' : String(stats.count || 0);
    if ($('kpi-terms')) $('kpi-terms').textContent = stats.groups.length ? `${stats.groups.length} ${t('kỳ', 'sem')} · ${number(totalCredits)} ${t('TC', 'cr')}` : '—';
    $('status').textContent = source ? t('Nguồn: bảng điểm VNU đã lưu', 'Source: saved VNU transcript')
      + (source.fetched_at ? ` · ${t('Cập nhật', 'Updated')}: ${new Date(source.fetched_at).toLocaleString(window.workspaceI18n.language === 'en' ? 'en-GB' : 'vi-VN')}` : '')
      + (source.snapshot?.completeness !== 'complete' ? t(' · Chưa xác minh độ đầy đủ', ' · Completeness unverified') : '')
      : pending() ? t('Đang tải bảng điểm…', 'Loading your transcript…')
      : t('Đăng nhập VNU để xem biểu đồ từ bảng điểm đã lưu trong hồ sơ của bạn.', 'Sign in with VNU to view charts from your saved transcript.');
    trend(stats, 10); trend(stats, 4); distribution(stats); credits(stats);
    if (detailSelection?.kind === 'term' && !stats.groups.some(group => group.term === detailSelection.term)) closeDetail();
    else if (detailSelection) renderDetail();
    $('method').textContent = t('Điểm theo học kỳ = tổng (điểm × tín chỉ) / tổng tín chỉ hợp lệ trong kỳ. Mỗi lượt học lại được giữ riêng.', 'Semester scores = sum (grade × credits) / valid credits in that semester. Each retake is kept as a separate attempt.')
      + ` ${t('Lượt học 0 tín chỉ được loại khỏi phép tính', 'Zero-credit attempts excluded from weighting')}: ${stats.zeroCreditAttempts};`
      + ` ${stats.missingGrades} ${t('lượt thiếu/không có điểm hệ 10 hợp lệ;', 'attempts lack valid 10-point grades;')}`
      + ` ${stats.missingGrades4} ${t('lượt thiếu/không có điểm hệ 4 hợp lệ;', 'attempts lack valid 4-point grades;')}`
      + ` ${stats.invalidCredits} ${t('lượt thiếu/không có tín chỉ hợp lệ. Giá trị chưa rõ không được thay bằng 0.', 'attempts lack valid credits. Unknown values are not replaced with zero.')}`;
    const table = $('table'); table.replaceChildren();
    const header = table.createTHead().insertRow();
    [t('Học kỳ', 'Semester'), t('Lượt học', 'Attempts'), t('Lượt có điểm hệ 10', 'Graded / 10'), t('TC tính hệ 10', 'Credits / 10'), t('TB hệ 10', 'Weighted mean / 10'), t('Lượt có điểm hệ 4', 'Graded / 4'), t('TC tính hệ 4', 'Credits / 4'), t('TB hệ 4', 'Weighted mean / 4'), t('TC ghi trên lượt học', 'Credits on attempts')].forEach(label => {
      const cell = document.createElement('th'); cell.scope = 'col'; cell.textContent = label; header.append(cell);
    });
    const body = table.createTBody();
    stats.groups.forEach(group => {
      const row = body.insertRow(); [termLabel(group), group.count, group.grades.length, number(group.weightedCredits10), number(group.mean), group.grades4.length, number(group.weightedCredits4), number(group.mean4), number(group.knownCredits ? group.credits : null)].forEach(value => {
        row.insertCell().textContent = value;
      });
    });
    document.dispatchEvent(new Event('workspace:charts-rendered'));
  }
  document.addEventListener('workspace:portal-data', event => {
    if (!event.detail || source?.snapshot?.digest !== event.detail.snapshot?.digest) closeDetail();
    source = event.detail; if (!source) $('year').value = ''; render();
  });
  // Without a source these decide between "loading" and "no transcript".
  const settle = () => { if (!source) render(); };
  document.addEventListener('workspace:portal-status', settle);
  document.addEventListener('workspace:account-change', settle);
  window.systemAuth?.ready?.finally(settle);
  document.addEventListener('workspace:language-change', render);
  $('year').addEventListener('change', render);
  $('detail-close').addEventListener('click', () => closeDetail(true));
  $('detail').addEventListener('cancel', event => { event.preventDefault(); closeDetail(true); });
  $('detail').addEventListener('keydown', event => {
    if (event.key !== 'Tab') return;
    const stops = [...$('detail').querySelectorAll('button, [tabindex="0"]')];
    const active = document.activeElement;
    if (event.shiftKey && (active === stops[0] || !stops.includes(active))) {
      event.preventDefault(); stops.at(-1).focus({preventScroll: true});
    } else if (!event.shiftKey && active === stops.at(-1)) {
      event.preventDefault(); stops[0].focus({preventScroll: true});
    }
  });
  document.addEventListener('workspace:navigate', event => {
    if (event.detail !== 'tab-dashboard') { hidePointTooltip(); closeDetail(); }
  });
  const outsideDetail = event => {
    const rect = $('detail').getBoundingClientRect();
    return event.target === $('detail')
      && (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom);
  };
  let backdropPointerDown = false;
  $('detail').addEventListener('pointerdown', event => { backdropPointerDown = outsideDetail(event); });
  $('detail').addEventListener('click', event => {
    if (backdropPointerDown && outsideDetail(event)) closeDetail(true);
    backdropPointerDown = false;
  });
  $('detail').addEventListener('pointercancel', () => { backdropPointerDown = false; });
  render();
  const refresh = () => document.dispatchEvent(new CustomEvent('workspace:portal-refresh'));
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', refresh, {once: true}); else refresh();
}
