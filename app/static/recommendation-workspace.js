import {VARIANTS, comparePlans, constrainRecommendations, creditLimits, creditsForWorkload,
  defaultGraduationGoal, defaultTerm, estimateRemainingTerms, explainPayload, graduationWindow,
  normalizePlanExplanation, recommendationPayload, splitWarnings, validGraduationGoal, variantsPayload} from './recommendation-model.mjs';

const root = document.getElementById('recommendation-workspace');
const tools = document.getElementById('academic-plan-tools');
const copy = (vi, en) => window.workspaceI18n?.language === 'en' ? en : vi;
const reduced = matchMedia('(prefers-reduced-motion: reduce)');
const node = (tag, text, cls) => {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (cls) element.className = cls;
  return element;
};
const paths = {
  spark: 'm12 2 2.8 7.2L22 12l-7.2 2.8L12 22l-2.8-7.2L2 12l7.2-2.8L12 2Z',
  arrow: 'M5 12h14m-6-6 6 6-6 6',
  send: 'm5 12 7-7 7 7M12 5v15',
  check: 'm5 12 4 4L19 6',
  branch: 'M6 3v12a5 5 0 0 0 5 5h7M6 7h7a5 5 0 0 1 5 5v8',
  layers: 'm12 3 10 5-10 5L2 8l10-5ZM2 12l10 5 10-5M2 16l10 5 10-5',
  close: 'm6 6 12 12M18 6 6 18',
  clock: 'M12 7v5l3 2M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0Z',
  leaf: 'M20 3c-11 0-17 4-15 11s12 7 15-11ZM4 21 15 10',
  waves: 'M2 7c4-5 6 5 10 0s6 5 10 0M2 12c4-5 6 5 10 0s6 5 10 0M2 17c4-5 6 5 10 0s6 5 10 0',
};
function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 24 24'); svg.setAttribute('fill', 'none');
  svg.setAttribute('stroke', 'currentColor'); svg.setAttribute('stroke-width', '1.6');
  svg.setAttribute('stroke-linecap', 'round'); svg.setAttribute('stroke-linejoin', 'round');
  svg.setAttribute('aria-hidden', 'true');
  const path = document.createElementNS(svg.namespaceURI, 'path');
  path.setAttribute('d', paths[name] || paths.spark); svg.append(path);
  return svg;
}
function button(text, action, cls = 'rec-button') {
  const result = node('button', text, cls); result.type = 'button';
  result.addEventListener('click', action); return result;
}
const titleFor = id => ({balanced: copy('Cân bằng', 'Balanced'),
  graduation: copy('Ưu tiên tốt nghiệp', 'Graduation focus'),
  direction: copy('Sát định hướng', 'Interest focus')})[id];
const hintFor = id => ({
  balanced: copy('Dung hòa giữa định hướng bạn thích và các môn cần hoàn thành trên bảng điểm', 'Balances your personal interests with courses needed on your transcript'),
  graduation: copy('Ưu tiên môn bắt buộc, môn học lại (F), nhóm thiếu tín chỉ và môn mở khóa lộ trình', 'Prioritizes required courses, F-grade retakes, unmet credit groups, and prerequisite unlocks'),
  direction: copy('Tập trung tối đa vào chủ đề, định hướng và phong cách học bạn mong muốn', 'Focuses heavily on your chosen topics, career direction, and study preferences'),
})[id];
function translateText(text) {
  if (!text) return '';
  return window.workspaceI18n?.language === 'en' ? window.workspaceI18n.translate(text) : text;
}
let live = window.workspacePlanning?.snapshot() || {};
let identity = live.identity || '';
let answers, step = 0, results = {}, selected = 'balanced', busy = false, error = '';
let requestEpoch = 0, requestController, enhanceController, generationRevision = '', generationBoard = null, catalog = new Map();
let catalogProgram = '', catalogSequence = 0, saved = new Set(), draftText = '';
const uncertainSaves = new Set();
let generationPassed = new Set();
let pendingSave = false, introShown = false, reviewMode = false, customDirectionOpen = false, deadlineTouched = false;
let modalSubView = null, userDismissedWhileBusy = false, closingFromBackdrop = false;
let advancedOpen = false;
let planningStateKey = '';
let trackPathsCache = null;
let trackPathsLoadingKey = '';
const DEFAULT_THESIS_MIN_GPA4 = 2.7;
// Courses that replace the thesis ("thay thế khóa luận") are not the thesis.
const isThesisPath = path => {
  const words = `${path?.id || ''} ${path?.name || ''}`;
  return /thesis|kltn|kh(óa|oá) luận/i.test(words) && !/thay thế|replacement|alternative/i.test(words);
};
function parseGpa4(raw) {
  if (raw === null || raw === undefined || raw === '') return null;
  if (typeof raw === 'number') return Number.isFinite(raw) && raw >= 0 && raw <= 4 ? raw : null;
  const text = String(raw).trim().replace(',', '.');
  if (!text || !/^\d+(?:\.\d+)?$/.test(text)) return null;
  const value = Number(text);
  return Number.isFinite(value) && value >= 0 && value <= 4 ? value : null;
}
function formatGpa4(value) {
  if (!Number.isFinite(value)) return '';
  const fixed = value.toFixed(2);
  return window.workspaceI18n?.language === 'en' ? fixed : fixed.replace('.', ',');
}
let gpaState = (() => {
  const snap = window.workspaceGpa?.snapshot?.();
  return {
    thesisMinGpa4: parseGpa4(snap?.thesisMinGpa4) ?? DEFAULT_THESIS_MIN_GPA4,
    topImprovableCodes: Array.isArray(snap?.topImprovableCodes) ? [...snap.topImprovableCodes] : [],
    currentGpa4: parseGpa4(snap?.currentGpa4),
  };
})();
let gpaStateKey = JSON.stringify(gpaState);
const currentGpa4 = () => parseGpa4(gpaState?.currentGpa4) ?? parseGpa4(live.summary?.gpa4);
const thesisThreshold = () => {
  const parsed = parseGpa4(gpaState?.thesisMinGpa4);
  return parsed && parsed > 0 ? parsed : DEFAULT_THESIS_MIN_GPA4;
};
let inProgressCodes = [];
let includeImprovements = false;
let improvementCodes = [...gpaState.topImprovableCodes];
let improvementCodesTouched = false;
let pinnedCodes = [];
let excludedCodes = [];
let basePlanIds = [];
let useSharedIntent = false;
let resultsStale = false;
let sharedIntent = null;
let sharedIntentRevision = '';
let sharedIntentLoading = false;
function seedImprovementCodesFromGpa() {
  if (!improvementCodesTouched) improvementCodes = [...(gpaState.topImprovableCodes || [])];
}
function resetAdvancedOptions() {
  inProgressCodes = [];
  includeImprovements = false;
  improvementCodesTouched = false;
  improvementCodes = [...(gpaState.topImprovableCodes || [])];
  pinnedCodes = [];
  excludedCodes = [];
  basePlanIds = [];
  useSharedIntent = false;
  resultsStale = false;
  sharedIntent = null;
  sharedIntentRevision = '';
  sharedIntentLoading = false;
}
const animations = new Set();
const supportsClosedBy = typeof HTMLDialogElement !== 'undefined' && 'closedBy' in HTMLDialogElement.prototype;
function isOutsideDialogRect(targetDialog, event) {
  if (event.target !== targetDialog) return false;
  const rect = targetDialog.getBoundingClientRect();
  if (!rect.width && !rect.height) return false;
  return event.clientX < rect.left || event.clientX > rect.right
    || event.clientY < rect.top || event.clientY > rect.bottom;
}
function attachDialogLightDismiss(targetDialog, isResults = false) {
  targetDialog.setAttribute('closedby', 'any');
  let pointerDownOutside = false;
  targetDialog.addEventListener('pointerdown', event => {
    pointerDownOutside = isOutsideDialogRect(targetDialog, event);
    if (isResults && !pointerDownOutside) closingFromBackdrop = false;
  });
  targetDialog.addEventListener('pointercancel', () => {
    pointerDownOutside = false;
    if (isResults) closingFromBackdrop = false;
  });
  targetDialog.addEventListener('pointerup', event => {
    const outside = pointerDownOutside && isOutsideDialogRect(targetDialog, event);
    pointerDownOutside = false;
    if (!outside) {
      if (isResults) closingFromBackdrop = false;
      return;
    }
    if (isResults) closingFromBackdrop = true;
    if (isResults && !pendingSave && outside && (modalSubView || !supportsClosedBy)) {
      targetDialog.close();
      return;
    }
    if (!supportsClosedBy) {
      if (pendingSave) {
        if (isResults) closingFromBackdrop = false;
        return;
      }
      targetDialog.close();
    }
  });
}
const dialog = node('dialog', undefined, 'rec-dialog');
document.body.append(dialog);
attachDialogLightDismiss(dialog, false);
dialog.addEventListener('cancel', event => { if (pendingSave) event.preventDefault(); });
dialog.addEventListener('close', () => { if (!dialog.open) dialog.replaceChildren(); });

const resultsDialog = node('dialog', undefined, 'rec-results-dialog');
resultsDialog.id = 'rec-results-modal';
resultsDialog.setAttribute('aria-labelledby', 'rec-results-modal-title');
const resultsArea = node('section', undefined, 'rec-results');
resultsArea.id = 'rec-results';
resultsDialog.append(resultsArea);
document.body.append(resultsDialog);
attachDialogLightDismiss(resultsDialog, true);
function syncResultsModalPolicy() {
  resultsDialog.setAttribute('closedby', pendingSave || modalSubView ? 'none' : 'any');
}
document.addEventListener('keydown', event => {
  if (!resultsDialog.open || event.key !== 'Escape' || event.defaultPrevented) return;
  if (pendingSave) {
    event.preventDefault();
    event.stopPropagation();
    return;
  }
  if (modalSubView) {
    event.preventDefault();
    event.stopPropagation();
    closeSubView();
  }
}, true);
resultsDialog.addEventListener('cancel', event => {
  if (pendingSave) {
    event.preventDefault();
    closingFromBackdrop = false;
    return;
  }
  if (modalSubView && !closingFromBackdrop) {
    event.preventDefault();
    closeSubView();
    return;
  }
  closingFromBackdrop = false;
});
resultsDialog.addEventListener('close', () => {
  modalSubView = null;
  closingFromBackdrop = false;
  syncResultsModalPolicy();
  if (busy) userDismissedWhileBusy = true;
  syncReopenControls();
});

function initialAnswers() {
  const term = defaultTerm();
  const goal = defaultGraduationGoal(live.profile?.cohort, live.board?.progress?.total?.remaining_credits, 20);
  return {direction: '', directionLabel: '', workload: 'moderate', credits: 20,
    track: live.track || '', path: live.path || '', goal: '',
    customDirection: '', cohort: live.profile?.cohort || '',
    targetYear: goal.targetYear, targetSemester: goal.targetSemester,
    year: term.year, semester: term.semester, creditsExplicit: false,
    confirmedDirection: false, confirmedWorkload: false, confirmedDeadline: false, confirmedGraduation: false, includeNarrative: false};
}
answers = initialAnswers();
function animate(element, frames, options = {}) {
  if (reduced.matches || document.hidden || document.documentElement.dataset.view !== 'tab-recommend' || !element?.animate) return;
  const animation = element.animate(frames, {duration: 350, easing: 'cubic-bezier(.2,.8,.2,1)', ...options});
  animations.add(animation);
  animation.finished.then(() => animations.delete(animation), () => animations.delete(animation));
  return animation;
}
function cancelMotion() {
  animations.forEach(animation => animation.cancel()); animations.clear();
  document.querySelectorAll('.rec-flying-chip').forEach(element => element.remove());
}
function clearResults() {
  requestEpoch++; requestController?.abort(); enhanceController?.abort(); enhanceController = null;
  busy = false; generationRevision = ''; generationBoard = null;
  results = {}; saved.clear(); uncertainSaves.clear(); error = '';
  resultsStale = false; modalSubView = null;
  generationPassed.clear();
  syncReopenControls();
}
function markCriteriaStale() {
  if (Object.keys(results).length > 0) resultsStale = true;
}
function steps() {
  const result = ['direction', 'workload', 'deadline'];
  if (live.board?.selections?.path_required || live.board?.selections?.paths?.length) result.push('graduation');
  return result;
}
function answered(key) {
  return {
    direction: Boolean(answers.confirmedDirection) && Boolean(answers.direction) && (!live.board?.selections?.track_required || Boolean(answers.track)),
    workload: answers.confirmedWorkload,
    deadline: answers.confirmedDeadline && validGraduationGoal(live.profile?.cohort, answers.targetYear, answers.targetSemester),
    graduation: Boolean(answers.confirmedGraduation) && Boolean(answers.path),
  }[key];
}
function readyToGenerate() { return steps().every(answered); }
function currentStep() { return steps()[Math.min(step, steps().length - 1)]; }
// Total programme credits for the input cap; the final term is exempt from the frame.
function frameTotalCredits() {
  if (answers.confirmedDeadline && estimateRemainingTerms(answers.targetYear, answers.targetSemester) === 1) return null;
  return live.board?.progress?.total?.required_credits ?? null;
}
function workloadLabel() {
  return ({light: copy('Nhẹ nhàng', 'Light'), moderate: copy('Cân bằng', 'Moderate'), heavy: copy('Tập trung', 'Intensive')})[answers.workload];
}
function courseName(course) {
  return window.workspaceI18n?.language === 'en' && course?.name_en ? course.name_en : course?.name || course?.code || '';
}
function normalizePrerequisiteAlerts(raw) {
  if (!Array.isArray(raw)) return [];
  const alerts = [];
  for (const item of raw) {
    if (!item || typeof item !== 'object' || typeof item.root_code !== 'string' || !item.root_code.trim()) continue;
    const rootCode = item.root_code.trim();
    const rootName = typeof item.root_name === 'string' && item.root_name.trim() ? item.root_name.trim() : rootCode;
    const rootNameEn = typeof item.root_name_en === 'string' && item.root_name_en.trim() ? item.root_name_en.trim() : null;
    const chain = Array.isArray(item.chain)
      ? item.chain.filter(code => typeof code === 'string' && code.trim()).map(code => code.trim())
      : [];
    const affected = Array.isArray(item.affected)
      ? item.affected
        .filter(course => course && typeof course === 'object' && typeof course.code === 'string' && course.code.trim())
        .map(course => ({
          code: course.code.trim(),
          name: typeof course.name === 'string' && course.name.trim() ? course.name.trim() : course.code.trim(),
          name_en: typeof course.name_en === 'string' && course.name_en.trim() ? course.name_en.trim() : null,
          requirement: course.requirement === 'graduation' ? 'graduation' : 'required',
        }))
      : [];
    const alternativePathIds = Array.isArray(item.alternative_path_ids)
      ? item.alternative_path_ids.filter(id => typeof id === 'string' && id.trim()).map(id => id.trim())
      : [];
    alerts.push({
      severity: item.severity === 'extra_course' ? 'extra_course' : 'blocked',
      root_code: rootCode,
      root_name: rootName,
      root_name_en: rootNameEn,
      reason: typeof item.reason === 'string' ? item.reason.trim() : '',
      chain,
      affected,
      alternative_path_ids: alternativePathIds,
    });
  }
  return alerts;
}
function formatAlertCourse(code, name, nameEn) {
  const label = window.workspaceI18n?.language === 'en' && nameEn ? nameEn : name;
  return label && label !== code ? `${label} (${code})` : code;
}
function prerequisiteAlertReasonText(reason) {
  return ({
    prerequisite_unknown: copy(
      'chưa có thông tin điều kiện tiên quyết rõ ràng trong dữ liệu chương trình',
      'does not have clear prerequisite details in the curriculum data',
    ),
    prerequisite_conflict: copy(
      'có thông tin điều kiện tiên quyết chưa thống nhất giữa các nguồn chương trình',
      'has conflicting prerequisite records across curriculum sources',
    ),
    prerequisite_unverified: copy(
      'có điều kiện tiên quyết chưa được xác minh đầy đủ',
      'has prerequisites that have not been fully verified',
    ),
    course_source_unverified: copy(
      'chưa được xác minh đầy đủ từ tài liệu khung chương trình',
      'has not been fully verified against the official curriculum document',
    ),
    prerequisite_not_in_catalog: copy(
      'không có trong danh mục học phần hiện tại của chương trình',
      'is not listed in the current curriculum catalog',
    ),
    choice_group_full: copy(
      'thuộc nhóm học phần tự chọn mà bạn đã tích lũy đủ tín chỉ',
      'belongs to an elective group whose credit requirement you have already completed',
    ),
    track_or_path_mismatch: copy(
      'chỉ thuộc một chuyên ngành hoặc nhánh tốt nghiệp khác với lựa chọn hiện tại',
      'belongs only to a different track or graduation path than your current selection',
    ),
    dependency_cycle: copy(
      'nằm trong vòng lặp điều kiện tiên quyết của dữ liệu chương trình',
      'is part of a circular prerequisite dependency in the curriculum data',
    ),
  })[reason] || copy(
    'chưa thể đăng ký theo dữ liệu điều kiện tiên quyết hiện tại',
    'cannot be taken under the current prerequisite records',
  );
}
function renderPrerequisiteAlertNotice(rawAlerts, availablePaths = null) {
  const alerts = normalizePrerequisiteAlerts(rawAlerts);
  if (!alerts.length) return null;
  const hasBlocked = alerts.some(alert => alert.severity === 'blocked');
  const box = node('div', undefined, `rec-prereq-notice ${hasBlocked ? 'is-blocked' : 'is-extra'}`);
  box.setAttribute('role', 'note');
  box.dataset.recPrereqNotice = 'true';
  const titleText = hasBlocked
    ? copy('Lưu ý về điều kiện tiên quyết', 'Prerequisite notice')
    : copy('Lưu ý về môn tiên quyết cần kiểm tra thêm', 'Note on possible extra prerequisite course');
  box.append(node('strong', titleText, 'rec-prereq-notice-title'));
  const pathList = availablePaths || generationBoard?.selections?.paths || live.board?.selections?.paths || [];
  const pathNameById = new Map(pathList.map(item => [item.id, item.name]));
  const list = node('ul', undefined, 'rec-prereq-alert-list');
  alerts.forEach(alert => {
    const item = node('li', undefined, `rec-prereq-alert-item is-${alert.severity === 'extra_course' ? 'extra' : 'blocked'}`);
    item.dataset.severity = alert.severity;
    item.dataset.rootCode = alert.root_code;
    const rootLabel = formatAlertCourse(alert.root_code, alert.root_name, alert.root_name_en);
    const affectedText = alert.affected.map(c => formatAlertCourse(c.code, c.name, c.name_en)).join(', ');
    let message;
    if (alert.severity === 'extra_course') {
      message = affectedText
        ? copy(
          `Để học ${affectedText}, bạn có thể cần học thêm học phần ${rootLabel} ngoài nhóm tự chọn đã tích lũy đủ tín chỉ. Hãy xác nhận trực tiếp với Khoa về quy định đăng ký trước khi lập kế hoạch.`,
          `To take ${affectedText}, you may need to take ${rootLabel} in addition to an elective group you have already completed. Please confirm registration rules directly with your Faculty before planning.`,
        )
        : copy(
          `Bạn có thể cần học thêm học phần ${rootLabel} ngoài nhóm tự chọn đã tích lũy đủ tín chỉ. Hãy xác nhận trực tiếp với Khoa về quy định đăng ký trước khi lập kế hoạch.`,
          `You may need to take ${rootLabel} in addition to an elective group you have already completed. Please confirm registration rules directly with your Faculty before planning.`,
        );
    } else {
      const reasonText = prerequisiteAlertReasonText(alert.reason);
      message = affectedText
        ? copy(
          `Học phần ${rootLabel} ${reasonText}, nên hiện chưa thể đăng ký các môn phụ thuộc: ${affectedText}. Hãy liên hệ và xác nhận trực tiếp với Khoa để được hướng dẫn phương án phù hợp.`,
          `${rootLabel} ${reasonText}, so the following dependent course(s) cannot currently be taken: ${affectedText}. Please confirm directly with your Faculty for guidance.`,
        )
        : copy(
          `Học phần ${rootLabel} ${reasonText}, nên hiện chưa thể đăng ký theo dữ liệu chương trình. Hãy liên hệ và xác nhận trực tiếp với Khoa để được hướng dẫn phương án phù hợp.`,
          `${rootLabel} ${reasonText}, so it cannot currently be taken under the curriculum data. Please confirm directly with your Faculty for guidance.`,
        );
    }
    item.append(node('p', message, 'rec-prereq-alert-main'));
    if (alert.chain.length > 1) {
      item.append(node('p', copy(
        `Chuỗi tiên quyết: ${alert.chain.join(' → ')}.`,
        `Prerequisite chain: ${alert.chain.join(' → ')}.`,
      ), 'rec-prereq-alert-meta'));
    }
    if (alert.alternative_path_ids.length) {
      const altNames = alert.alternative_path_ids.map(id => pathNameById.get(id) || id);
      item.append(node('p', copy(
        `Nhánh tốt nghiệp khác hiện khả dụng: ${altNames.join(', ')}.`,
        `Other available graduation path(s): ${altNames.join(', ')}.`,
      ), 'rec-prereq-alert-alt'));
    }
    list.append(item);
  });
  box.append(list);
  return box;
}
function trackPathsKey(trackId = answers.track) {
  return `${live.identity || ''}|${live.board?.program_id || ''}|${live.board?.context_revision || ''}|${trackId || ''}`;
}
function graduationPathsForTrack() {
  const key = trackPathsKey();
  const sourcePaths = trackPathsCache?.key === key ? trackPathsCache.paths : (live.board?.selections?.paths || []);
  return sourcePaths.filter(path => !answers.track || !path.allowed_track_ids?.length || path.allowed_track_ids.includes(answers.track));
}
async function maybeFetchTrackPaths() {
  const trackId = answers.track;
  const programId = live.board?.program_id;
  const revision = live.board?.context_revision || '';
  if (!live.sourceAvailable || !programId || !trackId || trackId === (live.track || '')) return;
  const key = trackPathsKey(trackId);
  if (trackPathsCache?.key === key || trackPathsLoadingKey === key) return;
  const owner = live.identity;
  trackPathsLoadingKey = key;
  try {
    const query = new URLSearchParams({max_credits: String(answers.credits || 20), selected_track_id: trackId});
    const response = await fetch(`/me/course-status?${query}`, {
      method: 'GET', credentials: 'same-origin', cache: 'no-store',
    });
    if (!response.ok) return;
    const data = await response.json();
    if (owner !== live.identity || live.board?.program_id !== programId || (live.board?.context_revision || '') !== revision) return;
    const nextPaths = Array.isArray(data?.selections?.paths) ? data.selections.paths : [];
    const prevPaths = live.board?.selections?.paths || [];
    trackPathsCache = {key, paths: nextPaths};
    if (answers.track === trackId && currentStep() === 'graduation'
      && JSON.stringify(nextPaths) !== JSON.stringify(prevPaths)) {
      render();
    }
  } catch { /* Board selections from initial load remain available. */ }
  finally {
    if (trackPathsLoadingKey === key) trackPathsLoadingKey = '';
  }
}
function openTools() {
  if (resultsDialog.open && !pendingSave) resultsDialog.close();
  tools.open = true;
  tools.scrollIntoView({behavior: reduced.matches ? 'instant' : 'smooth', block: 'start'});
  tools.querySelector('summary').focus({preventScroll: true});
}
function openResultsModal() {
  userDismissedWhileBusy = false;
  renderResults();
  if (!resultsDialog.open) resultsDialog.showModal();
  const body = resultsArea.querySelector('.rec-results-modal-body');
  if (body) body.scrollTop = 0;
  if (modalSubView?.type === 'course') {
    resultsArea.querySelector('#rec-subview-back')?.focus({preventScroll: true});
  } else if (modalSubView?.type === 'compare') {
    resultsArea.querySelector('#rec-compare-0')?.focus({preventScroll: true});
  } else if (modalSubView?.type === 'save') {
    resultsArea.querySelector('#rec-plan-name')?.focus({preventScroll: true});
  }
  syncMotionVisibility();
}
function closeResultsModal() {
  if (pendingSave) return;
  if (resultsDialog.open) resultsDialog.close();
}
function closeSubView() {
  if (pendingSave) return;
  modalSubView = null;
  renderResults();
  const body = resultsArea.querySelector('.rec-results-modal-body');
  if (body) body.scrollTop = 0;
  (resultsArea.querySelector(`#rec-tab-${selected}`) || resultsArea.querySelector('#rec-results-modal-title'))?.focus({preventScroll: true});
}
function syncReopenControls() {
  const primaryActions = root?.querySelector('.rec-primary-actions');
  if (!primaryActions) return;
  const existing = primaryActions.querySelector('#rec-reopen-results');
  const shouldShow = Object.keys(results).length > 0 || Boolean(error);
  if (shouldShow && !existing) {
    const reopen = button('', () => openResultsModal(), 'rec-button rec-secondary rec-reopen-results');
    reopen.id = 'rec-reopen-results';
    reopen.append(icon('layers'), node('span', copy('Xem lại 3 phương án vừa tạo', 'View 3 generated options')));
    primaryActions.append(reopen);
  } else if (!shouldShow && existing) {
    existing.remove();
  }
}
function flyChoice(rect, text, key) {
  const destination = root.querySelector(`[data-rec-answer="${key}"]`);
  if (!rect || !destination || reduced.matches || document.hidden || innerWidth < 900) return;
  const target = destination.getBoundingClientRect();
  const chip = node('div', text, 'rec-flying-chip'); chip.setAttribute('aria-hidden', 'true'); chip.inert = true;
  Object.assign(chip.style, {left: `${rect.left}px`, top: `${rect.top}px`, width: `${Math.min(rect.width, 280)}px`});
  document.body.append(chip);
  const movement = animate(chip, [{transform: 'translate(0,0) scale(1)', opacity: .9},
    {transform: `translate(${target.left - rect.left}px,${target.top - rect.top}px) scale(.72)`, opacity: 0}], {duration: 480});
  if (movement) movement.finished.then(() => chip.remove(), () => chip.remove()); else chip.remove();
}
function choose(key, value, element) {
  const rect = element?.getBoundingClientRect(); clearResults();
  if (key === 'direction') {
    answers.direction = value.id; answers.directionLabel = value.label;
    answers.confirmedDirection = true;
    customDirectionOpen = false;
    if (value.track) {
      if (answers.track !== value.track) { answers.path = ''; answers.confirmedGraduation = false; }
      answers.track = value.track;
    }
  }
  if (key === 'workload') {
    answers.workload = value; answers.confirmedWorkload = true;
    if (!answers.confirmedDeadline && !deadlineTouched) {
      const goal = defaultGraduationGoal(live.profile?.cohort, live.board?.progress?.total?.remaining_credits, answers.credits);
      answers.targetYear = goal.targetYear; answers.targetSemester = goal.targetSemester;
    }
  }
  if (key === 'deadline') answers.confirmedDeadline = true;
  if (key === 'graduation') { answers.path = value; answers.confirmedGraduation = true; }
  step = Math.min(step + 1, steps().length - 1);
  reviewMode = readyToGenerate();
  render(true); flyChoice(rect, key === 'direction' ? answers.directionLabel : key === 'workload' ? workloadLabel() : copy('Đã chọn', 'Selected'), key);
}

function directionOptions() {
  const tracks = live.board?.selections?.tracks || [];
  const custom = {id: 'custom', label: copy('Tự chọn', 'Your own direction'),
    hint: copy('Nhập định hướng bạn muốn theo đuổi', 'Describe the direction you want to pursue'), icon: 'waves'};
  if (live.board?.selections?.track_required && tracks.length) {
    return [...tracks.map(track => ({id: track.id, track: track.id, label: track.name,
      hint: copy('Hướng trong chương trình của bạn', 'A track in your curriculum'), icon: 'branch'})), custom];
  }
  const id = live.board?.program_id || '';
  const math = id.startsWith('toan_hoc');
  return math ? [
    {id: 'applied', label: copy('Toán ứng dụng', 'Applied mathematics'), hint: copy('Mô hình hóa và bài toán thực tế', 'Models and real-world problems'), icon: 'branch'},
    {id: 'research', label: copy('Nghiên cứu', 'Research'), hint: copy('Lý thuyết và nền tảng chuyên sâu', 'Theory and deeper foundations'), icon: 'spark'},
    {id: 'data', label: copy('Dữ liệu & thống kê', 'Data & statistics'), hint: copy('Xác suất và phân tích dữ liệu', 'Probability and data analysis'), icon: 'layers'},
    custom,
  ] : [
    {id: 'ai', label: copy('Trí tuệ nhân tạo', 'Artificial intelligence'), hint: copy('Học máy, dữ liệu và ứng dụng AI', 'Machine learning, data and AI'), icon: 'spark'},
    {id: 'software', label: copy('Phát triển phần mềm', 'Software development'), hint: copy('Xây dựng sản phẩm và hệ thống', 'Build products and systems'), icon: 'branch'},
    {id: 'data', label: copy('Khoa học dữ liệu', 'Data science'), hint: copy('Phân tích, thống kê và mô hình', 'Analysis, statistics and models'), icon: 'layers'},
    custom,
  ];
}

function readiness() {
  if (!live.sourceAvailable) return copy('Kết nối hồ sơ VNU để gợi ý dựa trên quá trình học của bạn.', 'Connect your VNU profile for suggestions based on your studies.');
  if (live.loading) return copy('Đang đối chiếu chương trình và bảng điểm…', 'Checking your curriculum and transcript…');
  if (live.failed) return copy('Chưa đọc được dữ liệu học vụ. Bạn vẫn có thể chuẩn bị mục tiêu rồi thử lại.', 'Academic data could not be loaded. Set your goals and try again.');
  if (!live.board?.courses) return copy('Cần xác nhận bảng điểm và chương trình trước khi tạo gợi ý.', 'Confirm your transcript and curriculum before generating suggestions.');
  if (live.board.preview_only) {
    const reasons = live.board.blocking_reasons || [];
    if (reasons.includes('course_outcomes_unresolved')) return copy('Một số kết quả học tập cần đối chiếu trước khi tạo và lưu gợi ý. Mở kiểm tra dữ liệu để xem từng môn.', 'Some academic results need review before generating and saving suggestions. Open data review for the affected courses.');
    if (reasons.includes('program_rules_review_required')) return copy('Quy tắc nhóm môn hoặc nhánh tốt nghiệp cần đối chiếu với khung chương trình. Các lựa chọn của bạn vẫn được giữ.', 'Course-group or graduation-path rules need review against the curriculum. Your preferences are retained.');
    return copy('Bản dữ liệu khung đang dùng chưa được đối chiếu đầy đủ với PDF nguồn. Kiểm tra phiên bản chương trình trước khi tạo và lưu gợi ý.', 'The active curriculum data has not been fully checked against its source PDF. Review the curriculum version before generating and saving suggestions.');
  }
  if (live.board.status === 'partial') {
    const blockers = live.board.blocking_reasons || [];
    if (blockers.length && blockers.every(reason => reason === 'track_selection_required' || reason === 'graduation_selection_required')) return '';
    return copy('Một phần dữ liệu hoặc hướng học cần đối chiếu. Các lựa chọn dưới đây được giữ để bạn hoàn tất sau.', 'Some data or selections need review. Your choices below remain available to complete later.');
  }
  return '';
}

function render(transition = false) {
  if (!root) return;
  const previousSteps = new Set([...root.querySelectorAll('.rec-step-dot:is(.is-current, .is-done)')].map(part => part.dataset.stepKey));
  const previousUpcoming = root.querySelector('.rec-milestone-next');
  const previousDirection = root.querySelector('[data-rec-answer="direction"] strong')?.textContent;
  cancelMotion();
  const heading = node('header', undefined, 'rec-heading workspace-page-header workspace-hero');
  const intro = node('div', undefined, 'workspace-page-intro');
  intro.append(node('h2', copy('Gợi ý kỳ tới', 'Next-term suggestions')),
    node('p', copy('Chọn định hướng, tải học và mốc tốt nghiệp để nhận 3 phương án phù hợp.', 'Set your direction, study load, and milestone to get three tailored options.')));
  const history = button(copy('Phương án đã lưu', 'Saved alternatives'), openTools, 'rec-button rec-secondary');
  history.dataset.recOpenTools = 'true';
  history.prepend(icon('layers')); heading.append(intro, history);
  const shell = node('div', undefined, 'rec-shell');
  const conversation = node('section', undefined, 'rec-conversation');
  conversation.setAttribute('aria-label', copy('Tư vấn môn học', 'Course consultation'));
  const notice = readiness();
  if (notice) {
    const status = node('div', undefined, 'rec-source-status'); status.setAttribute('role', 'status');
    status.append(node('p', notice), button(copy('Kiểm tra dữ liệu', 'Review data'), openTools, 'rec-text-button'));
    conversation.append(status);
  }
  const {section, footer} = renderQuestion();
  conversation.append(renderTranscript(), section, footer);
  shell.append(conversation, renderRoadmap());
  const mobile = button(copy('Xem lộ trình của bạn', 'View your study path'), openMobileRoadmap, 'rec-mobile-roadmap');
  mobile.prepend(icon('branch'));
  const fragment = document.createDocumentFragment();
  fragment.append(heading, shell, mobile);
  root.replaceChildren(fragment);
  renderResults();
  const toolsLabel = document.querySelector('[data-rec-tools-label]');
  if (toolsLabel) toolsLabel.textContent = copy('Dữ liệu học vụ & phương án đã lưu', 'Academic data & saved alternatives');
  if (transition && document.documentElement.dataset.view === 'tab-recommend') {
    const question = root.querySelector('.rec-question');
    window.workspaceMotion?.reveal(question, 'wipe');
    animateChoices(question);
    question.querySelectorAll('.rec-step-dot:is(.is-current, .is-done)').forEach(part => {
      if (!previousSteps.has(part.dataset.stepKey)) {
        animate(part.firstElementChild, [{transform: 'scaleX(0)'}, {transform: 'scaleX(1)'}], {duration: 350});
      }
    });
    if (previousDirection !== answers.directionLabel) {
      window.workspaceMotion?.reveal(root.querySelector('.rec-credit-bar, .rec-summary-choice strong'), 'pop');
    }
    question.querySelector('h3')?.focus({preventScroll: true});
  }
  animateUpcoming(previousUpcoming);
  reveal();
}
function animateChoices(question) {
  question?.querySelectorAll('.rec-choice, .rec-load-choice').forEach((choice, index) => {
    window.workspaceMotion?.reveal(choice, 'pop', index * 50);
  });
}
function reveal() {
  if (introShown || document.documentElement.dataset.view !== 'tab-recommend' || !root.getClientRects().length) return;
  introShown = true;
  animateChoices(root.querySelector('.rec-question'));
  animate(root.querySelector('.rec-conversation'), [{opacity: 0, transform: 'translateY(20px)'}, {opacity: 1, transform: 'translateY(0)'}], {duration: 650});
  animate(root.querySelector('.rec-roadmap'), [{opacity: 0, transform: 'translateY(24px) rotate(2deg)'}, {opacity: 1, transform: 'translateY(0) rotate(0)'}], {duration: 800, delay: 90});
}

function renderTranscript() {
  const transcript = node('div', undefined, 'rec-transcript');
  const labels = {direction: copy('Định hướng', 'Direction'), workload: copy('Tải học', 'Study load'),
    deadline: copy('Mốc tốt nghiệp', 'Graduation goal'), graduation: copy('Hướng tốt nghiệp', 'Graduation path')};
  steps().forEach((key, index) => {
    if (!answered(key)) return;
    const value = key === 'direction' ? answers.directionLabel : key === 'workload'
      ? `${workloadLabel()} · ${answers.credits} ${copy('tín chỉ', 'credits')}`
      : key === 'deadline' ? `${copy('HK', 'Sem ')}${answers.targetSemester} · ${answers.targetYear}–${answers.targetYear + 1}`
      : live.board?.selections?.paths?.find(path => path.id === answers.path)?.name || answers.path;
    const row = button('', () => { step = index; reviewMode = false; clearResults(); render(true); }, 'rec-answer');
    row.append(node('span', labels[key]), node('strong', value), node('span', copy('Sửa', 'Edit'), 'rec-answer-edit'));
    row.setAttribute('aria-label', `${copy('Sửa', 'Edit')} ${labels[key]}: ${value}`);
    transcript.append(row);
  });
  if (answers.goal) {
    const message = button('', () => {
      if (!readyToGenerate()) return;
      reviewMode = true; render();
      const input = root.querySelector('#rec-goal'); draftText = answers.goal; input.value = draftText; input.focus();
    }, 'rec-answer rec-free-goal');
    message.append(node('span', copy('Bạn nhắn', 'Your note')), node('strong', answers.goal)); transcript.append(message);
  }
  return transcript;
}

function renderStepFooter({showBack = false, nextLabel, nextDisabled = false, onBack, onNext, primaryActions = null}) {
  const footer = node('div', undefined, `rec-step-footer${primaryActions ? ' rec-review-footer' : ''}`);
  if (showBack) {
    const back = button(copy('Quay lại', 'Back'), onBack, 'rec-button rec-secondary rec-step-back');
    back.id = 'rec-step-back';
    back.prepend(icon('arrow'));
    footer.append(back);
  } else {
    footer.append(node('span', '', 'rec-step-footer-spacer'));
  }
  if (primaryActions) {
    footer.append(primaryActions);
  } else {
    const next = button(nextLabel || copy('Tiếp tục', 'Continue'), onNext, 'rec-button rec-primary rec-step-next');
    next.id = 'rec-step-next';
    next.disabled = Boolean(nextDisabled);
    next.append(icon('arrow'));
    footer.append(next);
  }
  return footer;
}

function renderQuestion() {
  const section = node('div', undefined, 'rec-question'); section.dataset.step = currentStep();
  const bar = node('div', undefined, 'rec-question-bar');
  const progress = node('div', undefined, 'rec-step-progress');
  const stepList = steps();
  stepList.forEach((key, index) => {
    const part = button('', () => { step = index; reviewMode = false; render(true); }, 'rec-step-dot');
    part.dataset.stepKey = key;
    const fill = node('span', undefined, 'rec-step-fill');
    fill.setAttribute('aria-hidden', 'true'); part.append(fill);
    part.classList.toggle('is-done', answered(key)); part.classList.toggle('is-current', index === step);
    part.setAttribute('aria-label', `${copy('Bước', 'Step')} ${index + 1}`);
    part.setAttribute('aria-current', index === step ? 'step' : 'false'); progress.append(part);
  });
  const stepMeta = node('span', copy(`Bước ${Math.min(step + 1, stepList.length)}/${stepList.length}`, `Step ${Math.min(step + 1, stepList.length)}/${stepList.length}`), 'rec-step-counter');
  const reset = button(copy('Làm lại', 'Start over'), () => {
    clearResults(); resetAdvancedOptions(); deadlineTouched = false; answers = initialAnswers(); step = 0; draftText = ''; reviewMode = false; customDirectionOpen = false; render();
  }, 'rec-text-button rec-reset-btn');
  bar.append(progress, stepMeta, reset);
  const key = currentStep();
  const titles = {direction: copy('Bạn muốn đi theo hướng nào?', 'Where would you like to go?'),
    workload: copy('Một học kỳ như thế nào là vừa?', 'What pace feels right for you?'),
    deadline: copy('Bạn muốn chạm mốc tốt nghiệp khi nào?', 'When would you like to graduate?'),
    graduation: copy('Bạn chọn hướng tốt nghiệp nào?', 'Which graduation path suits you?')};
  const reviewing = readyToGenerate() && reviewMode;
  const title = node('h3', reviewing ? copy('Mong muốn của bạn đã rõ hơn rồi.', 'Your goals are coming into focus.') : titles[key]); title.tabIndex = -1; title.id = 'rec-question-title';
  section.append(bar, title);
  let footer;
  if (reviewing) {
    maybeFetchSharedIntent();
    section.classList.add('rec-review');
    section.append(node('p', copy('Bổ sung ghi chú, tùy chọn nâng cao (nếu cần) rồi bấm tạo 3 phương án gợi ý.', 'Add any notes or advanced options below, then generate your three tailored plans.'), 'rec-question-hint'));
    const noteBox = node('div', undefined, 'rec-review-note');
    noteBox.append(node('span', copy('Ghi chú thêm cho hệ thống (tùy chọn)', 'Extra note for suggestions (optional)'), 'rec-review-label'), renderComposer());
    const quick = node('div', undefined, 'rec-quick-notes');
    [
      copy('Ưu tiên thực hành', 'Prioritize hands-on'),
      copy('Giữ thời gian thực tập', 'Leave time for internship'),
      copy('Tránh quá tải lý thuyết', 'Avoid heavy theory load'),
    ].forEach(preset => {
      const chip = button(preset, () => {
        answers.goal = preset; draftText = ''; markCriteriaStale(); render();
      }, 'rec-quick-chip');
      chip.setAttribute('aria-pressed', String(answers.goal === preset));
      quick.append(chip);
    });
    noteBox.append(quick);
    section.append(noteBox, renderAdvancedPanel());
    const toggle = node('label', undefined, 'rec-narrative-toggle');
    toggle.htmlFor = 'rec-include-narrative';
    const checkbox = node('input'); checkbox.id = 'rec-include-narrative'; checkbox.type = 'checkbox';
    checkbox.checked = Boolean(answers.includeNarrative); checkbox.disabled = busy;
    checkbox.addEventListener('change', () => {
      answers.includeNarrative = checkbox.checked; markCriteriaStale(); renderResults();
    });
    toggle.append(checkbox, node('span', copy(
      'Tự động viết nhận xét tổng thể bằng AI cho phương án chính (giữ nguyên môn đã chọn)',
      'Automatically write an AI overall summary for the primary option (selected courses unchanged)',
    )));
    section.append(toggle);
    const primaryActions = node('div', undefined, 'rec-primary-actions');
    const action = button('', generate, 'rec-button rec-primary rec-generate'); action.id = 'rec-generate';
    action.disabled = busy || live.loading || !live.sourceAvailable;
    action.append(icon('spark'), node('span', busy ? copy('Đang đối chiếu…', 'Checking your options…') : copy('Tìm phương án cho mình', 'Find my study options')));
    primaryActions.append(action);
    if (Object.keys(results).length > 0 || Boolean(error)) {
      const reopen = button('', () => openResultsModal(), 'rec-button rec-secondary rec-reopen-results');
      reopen.id = 'rec-reopen-results';
      reopen.append(icon('layers'), node('span', copy('Xem lại 3 phương án vừa tạo', 'View 3 generated options')));
      primaryActions.append(reopen);
    }
    footer = renderStepFooter({
      showBack: true,
      onBack: () => { reviewMode = false; step = Math.max(0, steps().length - 1); render(true); },
      primaryActions,
    });
  } else if (key === 'direction') {
    section.append(node('p', copy('Chọn một hướng phù hợp rồi bấm Tiếp tục, hoặc tự nhập định hướng riêng.', 'Pick a direction and click Continue, or describe your own.'), 'rec-question-hint'));
    const options = directionOptions();
    const grid = node('div', undefined, 'rec-choices');
    options.forEach(option => {
      const selectedChoice = answers.direction === option.id;
      const card = button('', () => {
        clearResults();
        const prevDirection = answers.direction;
        answers.direction = option.id;
        answers.directionLabel = option.id === 'custom' ? (answers.customDirection.trim() || option.label) : option.label;
        answers.confirmedDirection = false;
        if (option.track) {
          if (answers.track !== option.track) { answers.path = ''; answers.confirmedGraduation = false; }
          answers.track = option.track;
        } else if (option.id === 'custom' && prevDirection && prevDirection !== 'custom') {
          answers.track = live.track || '';
          answers.path = '';
          answers.confirmedGraduation = false;
        }
        customDirectionOpen = option.id === 'custom';
        render();
        if (option.id === 'custom') root.querySelector('#rec-custom-direction')?.focus();
      }, 'rec-choice');
      card.dataset.recDirection = option.id; card.setAttribute('aria-pressed', String(selectedChoice));
      const mark = node('span', undefined, 'rec-choice-icon'); mark.append(icon(option.icon));
      const stateIcon = icon(selectedChoice ? 'check' : 'arrow');
      card.append(mark, node('strong', option.label), node('span', option.hint), stateIcon); grid.append(card);
    }); section.append(grid);
    let customForm = null;
    const submitDirection = triggerEl => {
      if (answers.direction === 'custom' || customDirectionOpen) {
        if (customForm?._submitCustom) customForm._submitCustom(triggerEl);
        return;
      }
      const chosen = options.find(opt => opt.id === answers.direction);
      if (chosen) choose('direction', chosen, triggerEl);
    };
    if (customDirectionOpen || answers.direction === 'custom') {
      customForm = renderCustomDirection();
      section.append(customForm);
    }
    footer = renderStepFooter({
      showBack: false,
      nextDisabled: !answers.direction,
      onNext: event => submitDirection(event.currentTarget),
    });
  } else if (key === 'workload') {
    section.append(node('p', copy('Chọn nhịp học và điều chỉnh số tín chỉ kỳ tới rồi bấm Tiếp tục.', 'Choose a study pace and credit target, then click Continue.'), 'rec-question-hint'));
    const loads = node('div', undefined, 'rec-load-options');
    for (const [value, vi, en, image] of [['light', 'Nhẹ nhàng', 'Light', 'leaf'], ['moderate', 'Cân bằng', 'Moderate', 'waves'], ['heavy', 'Tập trung', 'Intensive', 'spark']]) {
      const {min: loadMin, max: loadMax} = creditLimits(value, frameTotalCredits());
      const option = button('', () => {
        answers.workload = value; answers.credits = creditsForWorkload(value, answers.credits, frameTotalCredits());
        answers.confirmedWorkload = false; clearResults(); render();
      }, 'rec-load-choice');
      option.setAttribute('aria-pressed', String(answers.workload === value)); option.dataset.recLoad = value;
      option.append(icon(image), node('span', copy(vi, en)), node('small', `${loadMin}–${loadMax} ${copy('TC', 'cr')}`, 'rec-load-range')); loads.append(option);
    }
    const budget = node('div', undefined, `rec-budget rec-load-${answers.workload}`);
    const {min, max} = creditLimits(answers.workload, frameTotalCredits());
    if (answers.credits > max) answers.credits = max;
    const label = node('label', copy('Tín chỉ kỳ tới', 'Next-term credits')); label.htmlFor = 'rec-credit-budget';
    const number = node('input'); number.id = 'rec-credit-budget'; number.type = 'number';
    number.min = String(min); number.max = String(max); number.step = '1'; number.value = answers.credits;
    const slider = node('input'); slider.type = 'range'; slider.min = String(min); slider.max = String(max); slider.step = '1'; slider.value = answers.credits;
    slider.setAttribute('aria-label', copy('Điều chỉnh tín chỉ kỳ tới', 'Adjust next-term credits'));
    function update(value) {
      const next = Number(value); if (!Number.isInteger(next) || next < min || next > max) return;
      answers.credits = next; answers.creditsExplicit = true; number.value = next; slider.value = next; markCriteriaStale(); updateRoadmap(); renderResults();
    }
    number.addEventListener('input', () => update(number.value)); slider.addEventListener('input', () => update(slider.value));
    const bounds = node('div', undefined, 'rec-budget-bounds'); bounds.append(node('span', `${min} ${copy('tín chỉ', 'credits')}`), node('span', `${max} ${copy('tín chỉ', 'credits')}`));
    budget.append(label, number, node('span', copy('tín chỉ', 'credits')), slider, bounds);
    section.append(loads, budget, node('p', copy(`Khoảng gợi ý: ${min}–${max} tín chỉ (mặc định Cân bằng 20 TC).`, `Suggested range: ${min}–${max} credits (default Moderate 20 cr).`), 'rec-question-hint'));
    footer = renderStepFooter({
      showBack: true,
      onBack: () => { step = Math.max(0, step - 1); reviewMode = false; render(true); },
      onNext: event => { if (number.reportValidity()) choose('workload', answers.workload, event.currentTarget); },
    });
  } else if (key === 'deadline') {
    const window = graduationWindow(live.profile?.cohort);
    if (!window.admissionYear) section.append(node('p', copy('Chưa đọc được khóa tuyển sinh. Kiểm tra hồ sơ VNU để hiển thị các năm tốt nghiệp phù hợp.', 'Your admission cohort is unavailable. Review your VNU profile to see suitable graduation years.'), 'rec-source-status'));
    else section.append(node('p', window.years.length
      ? copy(`K${window.cohort} vào học năm ${window.admissionYear} (mục tiêu tham khảo đến ${window.lastYear}–${window.lastYear + 1}) — giúp ưu tiên môn mở đường và xếp khóa luận vào kỳ cuối.`, `K${window.cohort} entered in ${window.admissionYear} (advisory target through ${window.lastYear}–${window.lastYear + 1}) — helps prioritize prerequisite unlockers and place the thesis in your final term.`)
      : copy(`Khóa K${window.cohort} vào học năm ${window.admissionYear} đã ngoài khung 6 năm của bộ chọn tham khảo; hãy xác nhận thời hạn thực tế với nhà trường.`, `K${window.cohort} (entered ${window.admissionYear}) is outside this advisory six-year selector; confirm your actual deadline with the university.`), 'rec-question-hint'));
    const form = node('form', undefined, 'rec-deadline-form');
    const termsHint = node('p', '', 'rec-question-hint'); termsHint.id = 'rec-deadline-terms-hint';
    const syncTermsHint = () => {
      const est = estimateRemainingTerms(answers.targetYear, answers.targetSemester);
      termsHint.textContent = !est ? '' : est === 1
        ? copy('Mốc này xem học kỳ sắp tới là học kỳ tốt nghiệp cuối cùng.', 'This treats the upcoming semester as your final graduation semester.')
        : copy(`Mốc này còn khoảng ${est} học kỳ nữa (tính cả học kỳ sắp tới).`, `This milestone is about ${est} semesters away (including the upcoming semester).`);
    };
    form.append(
      termSelect('rec-target-semester', copy('Học kỳ', 'Semester'), answers.targetSemester, value => { answers.targetSemester = value; deadlineTouched = true; syncTermsHint(); }, 2),
      yearSelect('rec-target-year', copy('Năm học dự kiến tốt nghiệp', 'Expected graduation academic year'), answers.targetYear, value => { answers.targetYear = value; deadlineTouched = true; syncTermsHint(); }, window.years)
    );
    const submitDeadline = triggerEl => {
      if (window.years.length && validGraduationGoal(live.profile?.cohort, answers.targetYear, answers.targetSemester)) {
        choose('deadline', null, triggerEl);
      }
    };
    form.onsubmit = event => { event.preventDefault(); submitDeadline(form); };
    syncTermsHint(); section.append(form, termsHint);
    footer = renderStepFooter({
      showBack: true,
      nextDisabled: !window.years.length,
      onBack: () => { step = Math.max(0, step - 1); reviewMode = false; render(true); },
      onNext: event => submitDeadline(event.currentTarget),
    });
  } else {
    maybeFetchTrackPaths();
    const paths = graduationPathsForTrack();
    section.append(node('p', copy('Chọn một nhánh tốt nghiệp phù hợp rồi bấm Tiếp tục.', 'Select your graduation path and click Continue.'), 'rec-question-hint'));
    const gpa4 = currentGpa4();
    const threshold = thesisThreshold();
    const gpaStr = gpa4 !== null ? formatGpa4(gpa4) : '';
    const threshStr = formatGpa4(threshold);
    const grid = node('div', undefined, 'rec-choices');
    let selectedPathAlerts = [];
    paths.forEach(path => {
      const thesis = isThesisPath(path);
      const selectedPath = answers.path === path.id;
      const pathAlerts = normalizePrerequisiteAlerts(path.prerequisite_alerts);
      if (selectedPath) selectedPathAlerts = pathAlerts;
      const option = button('', () => {
        clearResults(); answers.path = path.id; answers.confirmedGraduation = false; render();
      }, 'rec-choice');
      option.dataset.recPath = path.id; option.setAttribute('aria-pressed', String(selectedPath));
      const mark = node('span', undefined, 'rec-choice-icon'); mark.append(icon('branch'));
      let headerEl = node('strong', path.name);
      let hintText = copy('Xem môn phù hợp với nhánh này', 'Find courses for this path');
      const ensureHeaderRow = () => {
        if (!headerEl.classList.contains('rec-choice-title-row')) {
          const row = node('div', undefined, 'rec-choice-title-row');
          row.append(headerEl);
          headerEl = row;
        }
        return headerEl;
      };
      if (gpa4 !== null) {
        if (thesis && gpa4 >= threshold) {
          option.classList.add('is-recommended');
          ensureHeaderRow().append(
            node('span', copy(`Đề xuất · GPA ${gpaStr} ≥ ${threshStr}`, `Recommended · GPA ${gpaStr} ≥ ${threshStr}`), 'rec-choice-badge is-recommended'),
          );
          hintText = copy('Đủ ngưỡng GPA tham khảo — đề xuất chọn làm khóa luận tốt nghiệp.', 'Meets the reference GPA threshold — thesis track is recommended.');
        } else if (thesis && gpa4 < threshold) {
          ensureHeaderRow().append(
            node('span', copy(`GPA ${gpaStr} < ${threshStr} (tham khảo)`, `GPA ${gpaStr} < ${threshStr} (reference)`), 'rec-choice-badge is-muted'),
          );
          hintText = copy('Dưới ngưỡng GPA tham khảo — kiểm tra quy định Khoa hoặc cân nhắc học phần thay thế.', 'Below the reference GPA threshold — check Faculty rules or consider alternative courses.');
        } else if (!thesis && gpa4 < threshold) {
          option.classList.add('is-recommended');
          ensureHeaderRow().append(
            node('span', copy('Phù hợp GPA hiện tại', 'Matches current GPA'), 'rec-choice-badge is-recommended'),
          );
          hintText = copy('Lựa chọn an toàn phù hợp với mức GPA hiện tại của bạn.', 'A solid fit for your current cumulative GPA.');
        }
      }
      if (pathAlerts.length) {
        const hasBlocked = pathAlerts.some(alert => alert.severity === 'blocked');
        const badge = node(
          'span',
          hasBlocked
            ? copy('Đang vướng môn tiên quyết', 'Prerequisite blocked')
            : copy('Cần kiểm tra môn thêm', 'Extra course check'),
          `rec-choice-badge ${hasBlocked ? 'is-alert' : 'is-warning'}`,
        );
        badge.dataset.recPrereqBadge = hasBlocked ? 'blocked' : 'extra_course';
        ensureHeaderRow().append(badge);
      }
      option.append(mark, headerEl, node('span', hintText), icon(selectedPath ? 'check' : 'arrow')); grid.append(option);
    }); section.append(grid);
    if (selectedPathAlerts.length) {
      const notice = renderPrerequisiteAlertNotice(selectedPathAlerts, paths);
      if (notice) section.append(notice);
    }
    if (!paths.length) section.append(button(copy('Kiểm tra hướng chuyên ngành', 'Review study track'), openTools));
    footer = renderStepFooter({
      showBack: true,
      nextDisabled: !answers.path,
      onBack: () => { step = Math.max(0, step - 1); reviewMode = false; render(true); },
      onNext: event => { if (answers.path) choose('graduation', answers.path, event.currentTarget); },
    });
  }
  return {section, footer};
}

function renderCustomDirection() {
  const form = node('form', undefined, 'rec-custom-direction-form');
  const label = node('label', copy('Định hướng bạn muốn theo đuổi', 'The direction you want to pursue'));
  const input = node('input'); input.id = 'rec-custom-direction'; input.type = 'text';
  input.required = true; input.maxLength = 120; input.value = answers.customDirection;
  input.placeholder = copy('Ví dụ: an toàn thông tin, phát triển game…', 'For example: cybersecurity, game development…');
  input.addEventListener('input', () => {
    answers.customDirection = input.value;
    if (answers.direction === 'custom') answers.directionLabel = input.value.trim() || copy('Tự chọn', 'Your own direction');
    input.setCustomValidity('');
  });
  label.htmlFor = input.id; label.append(input); form.append(label);
  let trackSelect;
  if (live.board?.selections?.track_required) {
    const trackLabel = node('label', copy('Hướng trong chương trình', 'Curriculum track'));
    trackSelect = node('select'); trackSelect.id = 'rec-custom-track'; trackSelect.required = true;
    trackSelect.append(new Option(copy('Chọn hướng trong khung', 'Choose a curriculum track'), ''));
    for (const track of live.board.selections.tracks || []) trackSelect.append(new Option(track.name, track.id));
    trackSelect.value = answers.track; trackSelect.onchange = () => { answers.track = trackSelect.value; };
    trackLabel.append(trackSelect); form.append(trackLabel);
  }
  const submitCustom = triggerEl => {
    const value = input.value.trim();
    input.setCustomValidity(value ? '' : copy('Nhập định hướng bạn muốn theo đuổi.', 'Enter the direction you want to pursue.'));
    if (!form.reportValidity()) return;
    if (trackSelect && !(live.board.selections.tracks || []).some(track => track.id === trackSelect.value)) return;
    answers.customDirection = value;
    choose('direction', {id: 'custom', label: value, track: trackSelect?.value || null}, triggerEl || form);
  };
  form._submitCustom = submitCustom;
  form.onsubmit = event => { event.preventDefault(); submitCustom(form); };
  return form;
}

function hasNonEmptySharedIntent(intent) {
  const state = intent?.shared_intent?.state ?? intent?.state;
  if (!state || typeof state !== 'object') return false;
  const values = state.values && typeof state.values === 'object' ? state.values : state;
  const hasValues = Object.values(values).some(val =>
    Array.isArray(val) ? val.length > 0 : (val !== null && val !== undefined && val !== '')
  );
  const hasExcluded = Array.isArray(state.excluded_topics) && state.excluded_topics.length > 0;
  return hasValues || hasExcluded;
}

async function maybeFetchSharedIntent() {
  const programId = live.board?.program_id;
  const revision = live.board?.context_revision;
  if (!live.sourceAvailable || !programId || !revision || sharedIntentLoading || sharedIntentRevision === revision) return;
  const owner = live.identity;
  sharedIntentLoading = true;
  try {
    const response = await fetch(`/me/study-intent?${new URLSearchParams({program_id: programId})}`, {
      method: 'GET', credentials: 'same-origin', cache: 'no-store',
    });
    if (owner !== live.identity || live.board?.context_revision !== revision) return;
    sharedIntentRevision = revision;
    if (!response.ok) { sharedIntent = null; return; }
    const data = await response.json();
    if (owner !== live.identity || live.board?.context_revision !== revision) return;
    sharedIntent = data?.shared_intent ?? data;
    if (hasNonEmptySharedIntent(sharedIntent)) render();
  } catch {
    if (owner === live.identity && live.board?.context_revision === revision) {
      sharedIntentRevision = revision;
      sharedIntent = null;
    }
  } finally {
    sharedIntentLoading = false;
  }
}

function renderAdvancedPanel() {
  const details = node('details', undefined, 'rec-advanced-panel');
  details.open = advancedOpen;
  details.addEventListener('toggle', () => { advancedOpen = details.open; });
  const activeCount = inProgressCodes.length + (includeImprovements ? 1 : 0) + basePlanIds.length + (useSharedIntent ? 1 : 0);
  const summary = node('summary');
  summary.append(
    node('strong', copy(
      'Tùy chọn nâng cao: môn đang học, cải thiện GPA & kế hoạch nối tiếp',
      'Advanced options: in-progress courses, GPA improvement & follow-up plans',
    )),
    node('span', activeCount
      ? copy(`${activeCount} tùy chọn đang bật ▾`, `${activeCount} active ▾`)
      : copy('Mở rộng ▾', 'Expand ▾')),
  );
  const body = node('div', undefined, 'rec-advanced-panel-body');

  const inProgressGroup = node('div', undefined, 'rec-advanced-group');
  inProgressGroup.append(node('span', copy(
    'Môn đang học kỳ hiện tại (giả định sẽ đạt)',
    'In-progress courses this semester (assumed passed)',
  ), 'rec-advanced-group-label'));
  const candidateCourses = [];
  const seenCodes = new Set();
  for (const groupName of ['eligible', 'blocked']) {
    for (const course of live.board?.courses?.[groupName] || []) {
      if (!course?.code || seenCodes.has(course.code) || course.counted_in_total === false) continue;
      seenCodes.add(course.code);
      candidateCourses.push(course);
    }
  }
  if (candidateCourses.length) {
    const list = node('div', undefined, 'rec-chip-toggle-group');
    candidateCourses.forEach(course => {
      const item = node('label');
      const box = node('input'); box.type = 'checkbox'; box.value = course.code;
      box.checked = inProgressCodes.includes(course.code);
      box.disabled = busy;
      box.addEventListener('change', () => {
        if (box.checked) {
          if (!inProgressCodes.includes(course.code)) inProgressCodes = [...inProgressCodes, course.code];
        } else {
          inProgressCodes = inProgressCodes.filter(code => code !== course.code);
        }
        markCriteriaStale(); renderResults();
      });
      item.append(box, node('span', `${course.code} · ${courseName(course)} (${course.credits} ${copy('TC', 'cr')})`));
      list.append(item);
    });
    inProgressGroup.append(list);
  } else {
    inProgressGroup.append(node('p', copy('Không có môn khả dụng để đánh dấu đang học.', 'No available courses to mark as in-progress.'), 'rec-question-hint'));
  }
  body.append(inProgressGroup);

  const improveGroup = node('div', undefined, 'rec-advanced-group');
  const thresholdStr = formatGpa4(thesisThreshold());
  const gpaImprovable = gpaState.topImprovableCodes || [];
  const boardImprovable = (live.board?.courses?.completed || []).filter(c => c.is_improvable === true).map(c => c.code);
  const ddCount = gpaImprovable.length || boardImprovable.length;
  const improveWrap = node('div', undefined, 'rec-chip-toggle-group');
  const improveLabel = node('label');
  const improveBox = node('input'); improveBox.type = 'checkbox'; improveBox.id = 'rec-include-improvements';
  improveBox.checked = includeImprovements; improveBox.disabled = busy;
  improveBox.addEventListener('change', () => {
    includeImprovements = improveBox.checked;
    markCriteriaStale(); render();
  });
  improveLabel.append(improveBox, node('span', copy(
    `Gợi ý học cải thiện D/D+ (ngưỡng KLTN ${thresholdStr} · ${ddCount} môn D/D+ từ tab GPA)`,
    `Include D/D+ grade improvements (thesis threshold ${thresholdStr} · ${ddCount} D/D+ courses from GPA tab)`,
  )));
  improveWrap.append(improveLabel);
  improveGroup.append(improveWrap);
  const selectableImprovementCodes = gpaImprovable.length ? gpaImprovable : boardImprovable;
  if (includeImprovements && selectableImprovementCodes.length) {
    const ddList = node('div', undefined, 'rec-chip-toggle-group');
    selectableImprovementCodes.forEach(code => {
      const item = node('label');
      const box = node('input'); box.type = 'checkbox'; box.value = code;
      box.checked = improvementCodes.includes(code); box.disabled = busy;
      box.addEventListener('change', () => {
        improvementCodesTouched = true;
        if (box.checked) {
          if (!improvementCodes.includes(code)) improvementCodes = [...improvementCodes, code];
        } else {
          improvementCodes = improvementCodes.filter(itemCode => itemCode !== code);
        }
        markCriteriaStale(); renderResults();
      });
      item.append(box, node('span', code));
      ddList.append(item);
    });
    improveGroup.append(ddList);
  }
  body.append(improveGroup);

  const plansGroup = node('div', undefined, 'rec-advanced-group');
  plansGroup.append(node('span', copy(
    'Nối tiếp kế hoạch học kỳ đã lưu (giả định đã học)',
    'Continue from saved semester plans (assumed completed)',
  ), 'rec-advanced-group-label'));
  const savedPlans = live.savedPlans || [];
  if (savedPlans.length) {
    const planList = node('div', undefined, 'rec-chip-toggle-group');
    savedPlans.forEach(plan => {
      const item = node('label');
      const box = node('input'); box.type = 'checkbox'; box.value = plan.id;
      box.checked = basePlanIds.includes(plan.id); box.disabled = busy;
      box.addEventListener('change', () => {
        if (box.checked) {
          if (!basePlanIds.includes(plan.id)) basePlanIds = [...basePlanIds, plan.id];
        } else {
          basePlanIds = basePlanIds.filter(id => id !== plan.id);
        }
        markCriteriaStale(); renderResults();
      });
      const labelText = `${plan.title} · ${copy('HK', 'Sem ')}${plan.semester} ${plan.academic_year_start}–${plan.academic_year_start + 1} (${(plan.course_codes || []).length} ${copy('môn', 'courses')} · ${plan.total_credits || 0} ${copy('TC', 'cr')})${plan.needs_review ? ' ⚠' : ''}`;
      item.append(box, node('span', labelText));
      planList.append(item);
    });
    plansGroup.append(planList);
  } else {
    plansGroup.append(node('p', copy('Chưa có kế hoạch học kỳ nào được lưu.', 'No saved semester plans yet.'), 'rec-question-hint'));
  }
  body.append(plansGroup);

  if (hasNonEmptySharedIntent(sharedIntent)) {
    const intentGroup = node('div', undefined, 'rec-advanced-group');
    const intentWrap = node('div', undefined, 'rec-chip-toggle-group');
    const intentLabel = node('label');
    const intentBox = node('input'); intentBox.type = 'checkbox'; intentBox.id = 'rec-use-shared-intent';
    intentBox.checked = useSharedIntent; intentBox.disabled = busy;
    intentBox.addEventListener('change', () => {
      useSharedIntent = intentBox.checked;
      markCriteriaStale(); renderResults();
    });
    intentLabel.append(intentBox, node('span', copy(
      'Áp dụng định hướng đã trao đổi với AI Advisor cho ngành này',
      'Apply shared study intent from your AI Advisor conversation',
    )));
    intentWrap.append(intentLabel);
    intentGroup.append(intentWrap);
    body.append(intentGroup);
  }

  details.append(summary, body);
  return details;
}

function renderComposer() {
  const form = node('form', undefined, 'rec-composer');
  const label = node('label', copy('Chia sẻ thêm mong muốn', 'Tell us more')); label.htmlFor = 'rec-goal'; label.className = 'sr-only';
  const input = node('textarea'); input.id = 'rec-goal'; input.rows = 1; input.maxLength = 400;
  input.value = draftText; input.placeholder = copy('Ví dụ: mình muốn có thời gian thực tập, ưu tiên học máy…', 'For example: leave time for an internship, focus on machine learning…');
  input.addEventListener('input', () => {
    draftText = input.value; input.style.height = 'auto'; input.style.height = `${Math.min(input.scrollHeight, 140)}px`;
    if (Object.keys(results).length > 0) { markCriteriaStale(); syncStaleBanner(); }
  });
  const send = node('button', undefined, 'rec-send'); send.type = 'submit'; send.append(icon('send')); send.setAttribute('aria-label', copy('Ghi nhận mong muốn', 'Add my preferences'));
  form.append(label, input, send); form.onsubmit = event => {
    event.preventDefault(); answers.goal = draftText.trim(); draftText = ''; markCriteriaStale();
    render(true);
  };
  input.addEventListener('keydown', event => { if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) { event.preventDefault(); form.requestSubmit(); } });
  return form;
}

function termSelect(id, labelText, value, update, max = 3) {
  const label = node('label', labelText), select = node('select'); select.id = id;
  for (let term = 1; term <= max; term++) select.append(new Option(`${copy('Học kỳ', 'Semester')} ${term}`, term));
  select.value = value; select.onchange = () => { update(Number(select.value)); updateRoadmap(); }; label.append(select); return label;
}
function yearSelect(id, labelText, value, update, years = null) {
  const label = node('label', labelText), select = node('select'); select.id = id;
  const year = new Date().getFullYear();
  const options = years ?? Array.from({length: 6}, (_, index) => year + index);
  for (const start of options) select.append(new Option(`${start}–${start + 1}`, start));
  if (!options.length) { select.append(new Option(copy('Chưa xác định', 'Unavailable'), '')); select.disabled = true; }
  select.value = value; select.onchange = () => { update(Number(select.value)); updateRoadmap(); }; label.append(select); return label;
}

function renderRoadmap(mobile = false) {
  const aside = node('aside', undefined, 'rec-roadmap');
  if (!mobile) aside.id = 'rec-roadmap';
  aside.setAttribute('aria-label', copy('Lộ trình của bạn', 'Your study path'));
  const header = node('div', undefined, 'rec-roadmap-heading');
  header.append(icon('branch'), node('h3', copy('Lộ trình của bạn', 'Your study path')));
  aside.append(header);
  const summary = node('div', undefined, 'rec-profile-summary');
  const definitions = [
    ['direction', copy('Định hướng', 'Direction'), answers.directionLabel || copy('Cùng khám phá', 'Let’s explore')],
    ['workload', copy('Tải học', 'Study load'), `${workloadLabel()} · ${answers.credits} ${copy('TC', 'credits')}`],
    ['deadline', copy('Mục tiêu', 'Goal'), answers.confirmedDeadline
      ? `${copy('HK', 'Sem ')}${answers.targetSemester} · ${answers.targetYear}–${answers.targetYear + 1}` : copy('Chọn mốc của bạn', 'Choose your milestone')],
  ];
  const roadmapPaths = live.board?.selections?.paths || [];
  if (roadmapPaths.length) {
    const gpa4 = currentGpa4();
    const threshold = thesisThreshold();
    const chosenPath = roadmapPaths.find(item => item.id === answers.path);
    const hasThesisPath = roadmapPaths.some(isThesisPath);
    const gradValue = chosenPath?.name || answers.path
      || (!answers.path && gpa4 !== null && gpa4 >= threshold && hasThesisPath
        ? copy('Đề xuất: Khóa luận', 'Suggested: Thesis')
        : copy('Chưa chọn', 'Not selected'));
    definitions.push(['graduation', copy('Hướng tốt nghiệp', 'Graduation path'), gradValue]);
  }
  definitions.forEach(([key, label, value]) => {
    const row = button('', () => {
      if (dialog.open) dialog.close(); step = Math.max(0, steps().indexOf(key)); reviewMode = false; clearResults(); render(true);
    }, 'rec-summary-choice');
    row.dataset.recAnswer = key; row.append(node('span', label), node('strong', value)); summary.append(row);
  }); aside.append(summary);
  const timeline = node('div', undefined, 'rec-timeline');
  const start = node('div', undefined, 'rec-milestone rec-milestone-start');
  start.append(node('span', '', 'rec-milestone-dot'), node('span', copy('Từ quá trình học của bạn', 'From your studies so far')));
  const total = live.board?.progress?.total;
  if (total) {
    const reqCredits = Number(total.required_credits) || 0;
    const pct = reqCredits > 0 ? Math.min(100, Math.round((Number(total.earned_credits || 0) / reqCredits) * 100)) : 0;
    const statRow = node('div', undefined, 'rec-credit-stat');
    statRow.append(node('strong', `${total.earned_credits}/${total.required_credits} ${copy('TC', 'credits')}`), node('span', `${pct}%`, 'rec-credit-pct'));
    const bar = node('div', undefined, 'rec-credit-bar'); bar.setAttribute('aria-hidden', 'true');
    const fill = node('span'); fill.style.width = `${pct}%`; bar.append(fill);
    start.append(statRow, bar,
      node('small', live.board.preview_only ? copy('Tạm tính, chờ xác minh', 'Estimate awaiting verification') : copy('Theo dữ liệu đã đối chiếu', 'From reviewed academic data')));
  }
  timeline.append(start);
  const upcoming = node('div', undefined, 'rec-milestone rec-milestone-next');
  upcoming.append(node('span', '', 'rec-milestone-dot'), node('span', copy('Học kỳ sắp tới', 'Your next semester')));
  const plan = results[selected];
  if (!busy && plan?.status === 'done' && plan.rows.length) {
    upcoming.classList.add('has-courses');
    upcoming.append(node('strong', `${plan.credits} ${copy('tín chỉ', 'credits')} · ${titleFor(selected)}`));
    plan.rows.slice(0, 3).forEach(course => {
      const row = button('', () => openCourse(course), 'rec-timeline-course');
      row.append(node('span', course.code), node('strong', courseName(course))); upcoming.append(row);
    });
    if (plan.rows.length > 3) upcoming.append(node('small', copy(`Và ${plan.rows.length - 3} môn khác`, `And ${plan.rows.length - 3} more courses`)));
  } else if (!busy && plan?.status === 'error') {
    const statusBtn = button(
      copy('Cần xác nhận lại trong cửa sổ kết quả để hoàn tất lựa chọn.', 'Review the notice in the results window to complete your choices.'),
      () => {
        if (mobile && dialog.open) dialog.close();
        openResultsModal();
      },
      'rec-roadmap-empty-status is-action',
    );
    upcoming.append(statusBtn);
  } else {
    upcoming.append(node('small', busy
      ? copy('Đang tìm các lựa chọn phù hợp…', 'Finding suitable choices…')
      : copy('Phương án sẽ hiển thị sau khi hoàn tất các bước.', 'Your plan will appear once you complete the steps.'), 'rec-roadmap-empty-status'));
  }
  timeline.append(upcoming);
  const end = node('div', undefined, 'rec-milestone rec-milestone-goal');
  end.append(node('span', '', 'rec-milestone-dot'),
    node('strong', copy('Mốc tốt nghiệp mong muốn', 'Your graduation goal')),
    node('small', answers.confirmedDeadline ? `${copy('HK', 'Sem ')}${answers.targetSemester} · ${answers.targetYear}–${answers.targetYear + 1}`
      : copy('Cùng đặt một mục tiêu', 'Set a milestone together')));
  timeline.append(end); aside.append(timeline);
  aside.append(node('p', copy('Mốc tương lai chỉ mang tính tham khảo; đối chiếu lịch mở lớp với nhà trường.', 'Future milestones are advisory; confirm offerings with the university.'), 'rec-roadmap-note'));
  return aside;
}
function updateRoadmap() {
  const previous = root.querySelector('#rec-roadmap');
  if (previous) {
    const upcoming = previous.querySelector('.rec-milestone-next');
    previous.replaceWith(renderRoadmap());
    animateUpcoming(upcoming);
  }
}
function animateUpcoming(previous) {
  const next = root.querySelector('.rec-milestone-next.has-courses');
  if (!next || !previous || previous.classList.contains('has-courses') || !next.getClientRects().length) return;
  animate(next, [{opacity: .4, transform: 'perspective(580px) rotateX(-26deg) scale(.96)'}, {opacity: 1, transform: 'none'}], {duration: 410});
}
function modal(title, cls = '') {
  if (dialog.open) dialog.close();
  dialog.className = `rec-dialog ${cls}`;
  const header = node('header', undefined, 'rec-dialog-heading');
  const heading = node('h2', title); heading.id = 'rec-dialog-title';
  const close = button('', () => { if (!pendingSave) dialog.close(); }, 'rec-icon-button');
  close.append(icon('close')); close.setAttribute('aria-label', copy('Đóng', 'Close'));
  header.append(heading, close); dialog.append(header); dialog.setAttribute('aria-labelledby', heading.id);
  const content = node('div', undefined, 'rec-dialog-content'); dialog.append(content);
  return content;
}
function openMobileRoadmap() {
  const content = modal(copy('Lộ trình của bạn', 'Your study path'), 'rec-roadmap-sheet');
  content.append(renderRoadmap(true)); dialog.showModal();
}
function openCourse(course) {
  if (!course) return;
  if (dialog.open) dialog.close();
  modalSubView = {type: 'course', course};
  openResultsModal();
}
function renderCourseSubView(content, course) {
  const hasMatch = Number.isFinite(course.match_score_pct);
  const prob = hasMatch
    ? ` · ${copy('Độ phù hợp', 'Fit')}: ${Math.round(course.match_score_pct)}%`
    : Number.isFinite(course.fit_probability)
      ? ` · ${copy('Độ ưu tiên tương đối', 'Relative priority')}: ~${Math.round(course.fit_probability * 100)}%`
      : '';
  content.append(node('p', `${course.credits} ${copy('tín chỉ', 'credits')} · ${copy('Phương án', 'Alternative')} ${titleFor(selected)}${prob}`, 'rec-dialog-meta'));
  const why = node('section'); why.append(node('h3', copy('Vì sao gợi ý môn này?', 'Why this course?')));
  const hasStructured = Boolean(course.fit_reason) && (
    (Array.isArray(course.transcript_signals) && course.transcript_signals.length > 0)
    || (Array.isArray(course.eligibility_reason) && course.eligibility_reason.length > 0)
  );
  if (hasStructured) {
    const fitLine = node('p');
    fitLine.append(node('strong', copy('Phù hợp mục tiêu: ', 'Goal alignment: ')), document.createTextNode(translateText(course.fit_reason)));
    why.append(fitLine);
    if (Array.isArray(course.transcript_signals) && course.transcript_signals.length) {
      const sigTitle = node('p');
      sigTitle.append(node('strong', copy('Vai trò với bảng điểm của bạn:', 'Impact on your study progress:')));
      const list = node('ul', undefined, 'rec-signal-list');
      course.transcript_signals.forEach(sig => list.append(node('li', translateText(sig))));
      why.append(sigTitle, list);
    }
    const eligText = Array.isArray(course.eligibility_reason) && course.eligibility_reason.length
      ? course.eligibility_reason.map(translateText).join('; ')
      : copy('Đã vượt qua kiểm tra điều kiện tiên quyết và quy tắc chương trình.', 'Satisfies recorded prerequisites and curriculum rules.');
    const eligLine = node('p');
    eligLine.append(node('strong', copy('Điều kiện học phần: ', 'Eligibility status: ')), document.createTextNode(eligText));
    why.append(eligLine);
  } else {
    const mainReason = translateText(course.reason || copy('Chưa có giải thích chi tiết từ hệ thống.', 'No detailed explanation was returned.'));
    why.append(node('p', mainReason));
    if (course.fit_reason && !String(course.reason || '').includes(course.fit_reason)) {
      why.append(node('p', translateText(course.fit_reason)));
    }
    if (Array.isArray(course.transcript_signals) && course.transcript_signals.length) {
      const list = node('ul', undefined, 'rec-signal-list');
      course.transcript_signals.forEach(sig => {
        if (!String(course.reason || '').includes(sig)) list.append(node('li', translateText(sig)));
      });
      if (list.childElementCount) why.append(list);
    }
  }
  content.append(why);
  const entry = catalog.get(course.code);
  const prerequisites = node('section'); prerequisites.append(node('h3', copy('Điều kiện tiên quyết', 'Prerequisites')));
  if (!entry) prerequisites.append(node('p', copy('Chưa đọc được chi tiết tiên quyết từ catalog. Kết quả gợi ý vẫn được xét điều kiện ở server.', 'Detailed catalog prerequisites are unavailable. Server eligibility checks still apply.')));
  else if (!entry.prerequisites?.length) prerequisites.append(node('p', copy('Không ghi nhận môn tiên quyết trong khung.', 'No prerequisites are recorded in the curriculum.')));
  else {
    const graph = node('div', undefined, 'rec-prerequisite-graph');
    entry.prerequisites.forEach(group => {
      const row = node('div', undefined, 'rec-prerequisite-clause');
      group.forEach((code, index) => {
        if (index) row.append(node('span', copy('hoặc', 'or'), 'rec-prerequisite-or'));
        const prerequisite = catalog.get(code) || live.board?.prerequisite_courses?.[code];
        const label = node('span', undefined, 'rec-prerequisite-node');
        const completed = generationPassed.has(code);
        const studying = !completed && Boolean(results[selected]?.studying?.includes(code));
        label.classList.toggle('is-completed', completed);
        label.append(icon(completed ? 'check' : 'clock'), node('span', `${code}${prerequisite ? ': ' + courseName(prerequisite) : ''}${studying ? copy(' (Đang học)', ' (In progress)') : ''}`));
        label.setAttribute('title', completed
          ? copy('Đã hoàn thành', 'Completed')
          : studying
            ? copy('Đang học', 'In progress')
            : copy('Không ghi nhận hoàn thành', 'Not recorded as completed')); row.append(label);
      }); graph.append(row);
    });
    const connector = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    connector.setAttribute('viewBox', '0 0 300 36'); connector.setAttribute('aria-hidden', 'true');
    const path = document.createElementNS(connector.namespaceURI, 'path');
    path.setAttribute('d', 'M150 0v32m-5-5 5 5 5-5');
    path.setAttribute('fill', 'none'); path.setAttribute('stroke', 'currentColor');
    path.setAttribute('stroke-width', '1.5'); path.setAttribute('pathLength', '1'); connector.append(path);
    const target = node('strong', `${course.code}: ${courseName(course)}`, 'rec-prerequisite-target');
    graph.append(connector, target); prerequisites.append(graph,
      node('p', copy('Các dòng là điều kiện “và”; các mã trong cùng một dòng là lựa chọn “hoặc”.', 'Rows are AND conditions; alternatives in the same row are OR conditions.'), 'rec-question-hint'));
    animate(path, [{strokeDasharray: 1, strokeDashoffset: 1}, {strokeDasharray: 1, strokeDashoffset: 0}], {duration: 700});
  }
  content.append(prerequisites, node('p', copy('Môn đủ điều kiện theo dữ liệu đang xét; tỷ lệ ~% chỉ thể hiện mức ưu tiên tương đối và chưa xác nhận lịch mở lớp kỳ tới.', 'Eligible under current academic data; the ~% figure reflects relative priority and does not confirm next-term course offerings.'), 'rec-dialog-meta'));
}

function renderPlanExplanation(plan) {
  const explanation = plan?.planExplanation;
  if (!explanation) return null;
  const isLlm = explanation.explanation_source === 'llm_grounded';
  const maybeTranslate = text => (isLlm ? text : translateText(text));
  const card = node('section', undefined, `rec-plan-explanation${isLlm ? ' is-llm' : ''}${!plan.rows.length ? ' is-empty' : ''}`);
  card.setAttribute('aria-labelledby', 'rec-plan-explanation-heading');
  card.dataset.explanationSource = explanation.explanation_source;

  const top = node('div', undefined, 'rec-plan-explanation-top');
  const badge = node('span', undefined, `rec-plan-source-badge${isLlm ? ' is-llm' : ''}`);
  badge.append(icon(isLlm ? 'spark' : 'layers'), node('span', isLlm
    ? copy('Tổng hợp AI · bám sát dữ liệu (VI)', 'AI summary · data-grounded (EN)')
    : copy('Tổng hợp từ dữ liệu chương trình', 'Curriculum & transcript summary')));
  top.append(badge);

  if (!isLlm && plan.rows.length) {
    const enhanceBtn = button('', () => enhancePlanExplanation(selected), 'rec-button rec-secondary rec-plan-enhance');
    enhanceBtn.id = 'rec-enhance-explanation';
    enhanceBtn.disabled = Boolean(plan.enhancing || busy || live.loading || pendingSave);
    enhanceBtn.append(icon('spark'), node('span', plan.enhancing
      ? copy('Đang viết diễn giải AI…', 'Generating AI summary…')
      : copy('Diễn giải tự nhiên bằng AI', 'Enhance with AI summary')));
    top.append(enhanceBtn);
  }

  const heading = node('h4', maybeTranslate(explanation.headline), 'rec-plan-headline');
  heading.id = 'rec-plan-explanation-heading';
  const rationale = node('p', maybeTranslate(explanation.bundle_rationale), 'rec-plan-rationale');
  if (isLlm) {
    heading.dataset.llmNarrative = 'true';
    rationale.dataset.llmNarrative = 'true';
  }
  card.append(top, heading, rationale);

  if (explanation.highlights?.length) {
    const list = node('ul', undefined, 'rec-plan-highlights');
    if (isLlm) list.dataset.llmNarrative = 'true';
    explanation.highlights.forEach(item => list.append(node('li', maybeTranslate(item))));
    card.append(list);
  }
  if (plan.enhanceNotice) {
    const notice = node('p', plan.enhanceNotice, 'rec-plan-enhance-notice');
    notice.setAttribute('role', 'status');
    card.append(notice);
  }
  // The request notice above already lists these in full.
  const {important} = splitWarnings(plan.warnings);
  const otherCaveats = (explanation.caveats || []).filter(item => !important.includes(item));
  if (otherCaveats.length) {
    const caveats = node('ul', undefined, 'rec-plan-caveats');
    otherCaveats.forEach(item => caveats.append(node('li', translateText(item))));
    card.append(caveats);
  }
  return card;
}

function togglePinCourse(code) {
  if (!code) return;
  if (pinnedCodes.includes(code)) {
    pinnedCodes = pinnedCodes.filter(item => item !== code);
  } else {
    pinnedCodes = [...pinnedCodes, code];
    excludedCodes = excludedCodes.filter(item => item !== code);
  }
  markCriteriaStale();
  renderResults();
}

function toggleExcludeCourse(code) {
  if (!code) return;
  if (excludedCodes.includes(code)) {
    excludedCodes = excludedCodes.filter(item => item !== code);
  } else {
    excludedCodes = [...excludedCodes, code];
    pinnedCodes = pinnedCodes.filter(item => item !== code);
  }
  markCriteriaStale();
  renderResults();
}

function renderConstraintBar() {
  const bar = node('div', undefined, 'rec-constraint-bar');
  bar.append(node('span', copy('Ràng buộc:', 'Constraints:')));
  pinnedCodes.forEach(code => {
    const chip = button(`${copy('Ghim', 'Pinned')}: ${code} ×`, () => {
      pinnedCodes = pinnedCodes.filter(item => item !== code);
      markCriteriaStale(); renderResults();
    }, 'rec-constraint-chip is-pin');
    chip.dataset.kind = 'pin';
    chip.setAttribute('aria-label', `${copy('Bỏ ghim', 'Unpin')} ${code}`);
    bar.append(chip);
  });
  excludedCodes.forEach(code => {
    const chip = button(`${copy('Bỏ', 'Excluded')}: ${code} ×`, () => {
      excludedCodes = excludedCodes.filter(item => item !== code);
      markCriteriaStale(); renderResults();
    }, 'rec-constraint-chip is-exclude');
    chip.dataset.kind = 'exclude';
    chip.setAttribute('aria-label', `${copy('Bỏ loại trừ', 'Remove exclusion')} ${code}`);
    bar.append(chip);
  });
  const rerunBtn = button(copy('Xếp lại ngay', 'Re-run now'), generate, 'rec-button rec-secondary rec-constraint-rerun');
  rerunBtn.disabled = busy || live.loading || !live.sourceAvailable;
  bar.append(rerunBtn);
  return bar;
}

function buildStaleBanner() {
  const banner = node('div', undefined, 'rec-stale-banner');
  banner.setAttribute('role', 'status');
  banner.append(node('p', copy(
    'Tùy chọn vừa thay đổi — kết quả bên dưới đang giữ bản trước đó để đối chiếu.',
    'Preferences changed — the results below are kept from your previous run for comparison.',
  )));
  const updateBtn = button(copy('Cập nhật gợi ý', 'Update suggestions'), generate, 'rec-button rec-primary rec-stale-update');
  updateBtn.disabled = busy || live.loading || !live.sourceAvailable || !readyToGenerate();
  banner.append(updateBtn);
  return banner;
}

function syncStaleBanner() {
  const body = resultsArea.querySelector('.rec-results-modal-body');
  if (!body || modalSubView) return;
  body.querySelectorAll('.rec-stale-banner').forEach(element => element.remove());
  if (!resultsStale || !Object.keys(results).length) return;
  const tabs = body.querySelector('.rec-variant-tabs');
  const banner = buildStaleBanner();
  if (tabs) body.insertBefore(banner, tabs);
  else body.prepend(banner);
}

function renderResults() {
  syncResultsModalPolicy();
  resultsArea.replaceChildren();
  if (modalSubView) {
    const header = node('header', undefined, 'rec-results-modal-header is-subview');
    const back = button(copy('← Quay lại 3 phương án', '← Back to 3 options'), () => closeSubView(), 'rec-button rec-secondary rec-subview-back');
    back.id = 'rec-subview-back';
    back.disabled = pendingSave;
    const subViewTitle = modalSubView.type === 'course'
      ? `${modalSubView.course.code} · ${courseName(modalSubView.course)}`
      : modalSubView.type === 'compare'
        ? copy('Đặt hai phương án cạnh nhau', 'Compare two alternatives')
        : copy('Giữ lại phương án của bạn', 'Save your study alternative');
    const title = node('h2', subViewTitle);
    title.id = 'rec-results-modal-title';
    title.tabIndex = -1;
    const closeBtn = button('', () => closeResultsModal(), 'rec-icon-button');
    closeBtn.id = 'rec-results-close';
    closeBtn.disabled = pendingSave;
    closeBtn.append(icon('close'));
    closeBtn.setAttribute('aria-label', copy('Đóng', 'Close'));
    header.append(back, title, closeBtn);

    const body = node('div', undefined, 'rec-results-modal-body');
    const subviewClass = modalSubView.type === 'course'
      ? 'rec-subview rec-course-dialog'
      : modalSubView.type === 'compare'
        ? 'rec-subview rec-compare-dialog'
        : 'rec-subview rec-save-dialog';
    const subview = node('div', undefined, subviewClass);
    subview.dataset.recSubview = modalSubView.type;
    if (modalSubView.type === 'course') renderCourseSubView(subview, modalSubView.course);
    else if (modalSubView.type === 'compare') {
      if (!renderCompareSubView(subview, modalSubView)) {
        modalSubView = null;
        renderResults();
        return;
      }
    } else if (modalSubView.type === 'save') {
      if (!renderSaveSubView(subview, modalSubView)) {
        modalSubView = null;
        renderResults();
        return;
      }
    }
    body.append(subview);
    resultsArea.append(header, body);
    return;
  }

  const hasResults = Object.keys(results).length > 0;
  if (!hasResults && !error) return;

  const header = node('header', undefined, 'rec-results-modal-header');
  const heading = node('div', undefined, 'rec-results-heading');
  const title = node('h2', copy('Ba phương án gợi ý cho học kỳ tới', 'Three study plans for next semester'));
  title.id = 'rec-results-modal-title';
  title.tabIndex = -1;
  heading.append(
    title,
    node('p', copy(
      'Cùng lọc từ các môn bạn đủ điều kiện học, khác nhau ở mức ưu tiên giữa định hướng cá nhân và tiến độ tốt nghiệp.',
      'All filtered by your prerequisite eligibility, differing in how they balance personal interests and graduation progress.',
    )),
  );
  const modalActions = node('div', undefined, 'rec-results-modal-actions');
  const compare = button(copy('So sánh phương án', 'Compare alternatives'), () => openComparison(), 'rec-button rec-secondary');
  compare.id = 'rec-compare';
  compare.disabled = Object.values(results).filter(plan => plan.status === 'done').length < 2;
  const currentPlan = results[selected];
  const canSave = currentPlan?.status === 'done' && currentPlan.rows.length > 0;
  const save = button('', () => openSave(), 'rec-button rec-primary');
  save.id = 'rec-save';
  save.append(
    icon(saved.has(selected) ? 'check' : 'layers'),
    node('span', saved.has(selected)
      ? copy('Đã lưu phương án', 'Alternative saved')
      : uncertainSaves.has(selected)
        ? copy('Kiểm tra kết quả lưu', 'Check save outcome')
        : copy('Lưu phương án này', 'Save this alternative')),
  );
  save.disabled = !canSave || saved.has(selected) || pendingSave || live.loading || busy;
  const closeBtn = button('', () => closeResultsModal(), 'rec-icon-button');
  closeBtn.id = 'rec-results-close';
  closeBtn.disabled = pendingSave;
  closeBtn.append(icon('close'));
  closeBtn.setAttribute('aria-label', copy('Đóng', 'Close'));
  modalActions.append(compare, save, closeBtn);
  header.append(heading, modalActions);

  const body = node('div', undefined, 'rec-results-modal-body');
  if (error) {
    const notice = node('div', undefined, 'rec-error'); notice.setAttribute('role', 'alert');
    notice.append(node('p', error), button(copy('Kiểm tra dữ liệu học vụ', 'Review academic data'), openTools)); body.append(notice);
  }
  if (!hasResults) {
    resultsArea.append(header, body);
    return;
  }
  if (resultsStale) body.append(buildStaleBanner());
  const tabs = node('div', undefined, 'rec-variant-tabs'); tabs.setAttribute('role', 'tablist');
  tabs.setAttribute('aria-label', copy('Các phương án gợi ý', 'Study alternatives'));
  VARIANTS.forEach((id, index) => {
    const plan = results[id];
    const tab = button('', () => selectVariant(id), 'rec-variant-tab');
    tab.id = `rec-tab-${id}`; tab.dataset.recVariant = id; tab.setAttribute('role', 'tab');
    tab.setAttribute('aria-selected', String(selected === id)); tab.tabIndex = selected === id ? 0 : -1;
    tab.setAttribute('aria-controls', 'rec-plan-content');
    tab.append(node('span', `0${index + 1}`, 'rec-variant-number'), node('strong', titleFor(id)),
      node('small', plan?.status === 'done' ? `${plan.rows.length} ${copy('môn', 'courses')} · ${plan.credits} ${copy('TC', 'credits')}`
        : plan?.status === 'error' ? copy('Chưa tạo được', 'Unavailable') : copy('Đang đối chiếu…', 'Checking…')));
    tab.addEventListener('keydown', event => {
      const offset = {ArrowRight: 1, ArrowLeft: -1}[event.key];
      if (!offset) return; event.preventDefault();
      const next = VARIANTS[(index + offset + VARIANTS.length) % VARIANTS.length]; selectVariant(next);
      resultsArea.querySelector(`#rec-tab-${next}`)?.focus();
    }); tabs.append(tab);
  }); body.append(tabs);
  const panel = node('div', undefined, 'rec-plan-content'); panel.id = 'rec-plan-content';
  panel.setAttribute('role', 'tabpanel'); panel.setAttribute('aria-labelledby', `rec-tab-${selected}`);
  const plan = results[selected];
  if (!plan || plan.status === 'loading') {
    panel.setAttribute('aria-busy', 'true');
    const loading = node('div', undefined, 'rec-loading'); loading.setAttribute('role', 'status');
    const papers = node('div', undefined, 'rec-loading-papers'); papers.setAttribute('aria-hidden', 'true');
    for (let index = 0; index < 3; index++) papers.append(node('i'));
    loading.append(papers, node('strong', copy('Đang tìm và tối ưu tổ hợp môn…', 'Evaluating and optimizing your course bundle…')),
      node('p', copy('Kiểm tra tiên quyết, chấm điểm độ phù hợp, nhu cầu bảng điểm và chọn tổ hợp sát ngân sách tín chỉ.', 'Checking prerequisites, scoring goal fit and transcript needs, and selecting an optimal credit bundle.')));
    panel.append(loading);
  } else if (plan.status === 'error') {
    const box = node('div', undefined, 'rec-error');
    box.setAttribute('role', 'alert');
    box.append(node('p', plan.error));
    if (plan.clarificationConflict) {
      const actions = node('div', undefined, 'rec-error-actions');
      const disabled = busy || live.loading || !live.sourceAvailable;
      const combineBtn = button(
        copy('Giữ cả 2 định hướng & tạo lại', 'Keep both & generate again'),
        resolveConflictKeepBoth,
        'rec-button rec-primary',
      );
      combineBtn.id = 'rec-resolve-combine';
      combineBtn.disabled = disabled;
      const noteBtn = button(
        copy('Ưu tiên theo câu ghi chú mới', 'Prioritize my note'),
        resolveConflictUseNote,
        'rec-button rec-secondary',
      );
      noteBtn.id = 'rec-resolve-note';
      noteBtn.disabled = disabled;
      actions.append(combineBtn, noteBtn);
      box.append(actions);
    }
    panel.append(box);
    const prereqNotice = renderPrerequisiteAlertNotice(plan.prerequisite_alerts);
    if (prereqNotice) panel.append(prereqNotice);
  } else if (!plan.rows.length) {
    if (pinnedCodes.length || excludedCodes.length) panel.append(renderConstraintBar());
    const requestNotice = renderRequestNotice(plan.warnings);
    if (requestNotice) panel.append(requestNotice);
    const prereqNotice = renderPrerequisiteAlertNotice(plan.prerequisite_alerts);
    if (prereqNotice) panel.append(prereqNotice);
    const explanationCard = renderPlanExplanation(plan);
    if (explanationCard) panel.append(explanationCard);
    else panel.append(node('div', copy('Chưa tìm được môn phù hợp với điều kiện hiện tại. Kiểm tra dữ liệu hoặc điều chỉnh lựa chọn rồi tạo lại.', 'No suitable courses were found under the current requirements. Review your data or preferences and try again.'), 'rec-empty'));
  } else {
    const caption = node('div', undefined, 'rec-plan-caption');
    const delta = plan.credits - Number(answers.credits);
    const deltaText = delta === 0 ? ''
      : Math.abs(delta) <= 2 ? ` (${delta > 0 ? '+' : ''}${delta} ${copy('TC · biên ±2 TC', 'cr · ±2 cr band')})`
      : ` (${delta > 0 ? '+' : ''}${delta} ${copy('TC so với mục tiêu', 'cr vs target')})`;
    caption.append(node('p', hintFor(selected)), node('strong', `${plan.credits} / ${answers.credits} ${copy('tín chỉ', 'credits')}${deltaText}`)); panel.append(caption);
    const requestNotice = renderRequestNotice(plan.warnings);
    if (requestNotice) panel.append(requestNotice);
    const prereqNotice = renderPrerequisiteAlertNotice(plan.prerequisite_alerts);
    if (prereqNotice) panel.append(prereqNotice);
    const explanationCard = renderPlanExplanation(plan);
    if (explanationCard) panel.append(explanationCard);
    if (pinnedCodes.length || excludedCodes.length) panel.append(renderConstraintBar());
    const grid = node('div', undefined, 'rec-course-grid');
    plan.rows.forEach(course => {
      const card = node('article', undefined, 'rec-course'); card.dataset.recCourse = course.code;
      const meta = node('div', undefined, 'rec-course-meta');
      const badges = node('div', undefined, 'rec-course-badges');
      badges.append(node('span', course.code));
      if (course.is_retake) badges.append(node('span', copy('Học lại (F)', 'Retake (F)'), 'rec-badge-retake'));
      if (course.is_improvement) badges.append(node('span', copy('Cải thiện D/D+', 'Improve D/D+'), 'rec-badge-improvement'));
      const isPinned = Boolean(course.is_pinned) || pinnedCodes.includes(course.code);
      if (isPinned) {
        card.classList.add('is-pinned');
        badges.append(node('span', copy('Đã ghim', 'Pinned'), 'rec-badge-pinned'));
      }
      const hasMatchScore = Number.isFinite(course.match_score_pct);
      const pct = hasMatchScore
        ? Math.round(course.match_score_pct)
        : (Number.isFinite(course.fit_probability) && course.fit_probability > 0 ? Math.round(course.fit_probability * 100) : null);
      const rightTag = hasMatchScore
        ? `${course.credits} ${copy('TC', 'cr')} · ${copy(`Phù hợp ${pct}%`, `Fit ${pct}%`)}`
        : pct !== null
          ? `${course.credits} ${copy('TC', 'cr')} · ${copy('Ưu tiên', 'Match')} ~${pct}%`
          : `${course.credits} ${copy('TC', 'credits')}`;
      const rightSpan = node('span', rightTag);
      if (pct !== null) {
        rightSpan.title = hasMatchScore
          ? copy('Mức độ phù hợp của môn với mục tiêu và bảng điểm trong lần chạy này', 'Course fit score for your goals and transcript in this run')
          : copy('Mức ưu tiên tương đối so với các môn đủ điều kiện khác trong lần chạy này', 'Relative priority among currently eligible courses');
      }
      meta.append(badges, rightSpan);
      const titleBtn = button(courseName(course), () => openCourse(course), 'rec-course-title');
      const cardSummary = translateText(course.fit_reason || course.reason || '');
      const reason = node('p', cardSummary, 'rec-course-reason');
      const footer = node('div', undefined, 'rec-course-footer');
      const footerActions = node('div', undefined, 'rec-course-actions');
      const pinBtn = button(
        isPinned ? copy('Bỏ ghim', 'Unpin') : copy('Ghim', 'Pin'),
        () => togglePinCourse(course.code),
        'rec-course-action',
      );
      pinBtn.dataset.recPin = course.code;
      pinBtn.setAttribute('aria-pressed', String(isPinned));
      const excludeBtn = button(
        copy('Bỏ môn', 'Exclude'),
        () => toggleExcludeCourse(course.code),
        'rec-course-action is-exclude',
      );
      excludeBtn.dataset.recExclude = course.code;
      excludeBtn.dataset.action = 'exclude';
      const whyBtn = button(copy('Vì sao môn này?', 'Why this course?'), () => openCourse(course), 'rec-text-button');
      footerActions.append(pinBtn, excludeBtn, whyBtn);
      footer.append(node('span', course.requirement_type === 'elective' ? copy('Tự chọn', 'Elective') : copy('Bắt buộc', 'Required')),
        footerActions);
      card.append(meta, titleBtn, reason, footer); grid.append(card);
    }); panel.append(grid);
    const actions = node('div', undefined, 'rec-plan-actions');
    const edit = button(copy('Chỉnh sửa phương án', 'Edit alternative'), () => {
      const adopted = window.workspacePlanning?.useDraft({codes: plan.rows.map(row => row.code),
        title: titleFor(selected), year: answers.year, semester: answers.semester,
        inProgress: plan.assumedInProgress});
      if (adopted) openTools(); else { error = copy('Dữ liệu đã đổi. Hãy tạo lại gợi ý trước khi chỉnh sửa.', 'Academic data changed. Generate new suggestions before editing.'); renderResults(); }
    }, 'rec-button rec-secondary');
    actions.append(edit); panel.append(actions);
    if (plan.omitted.length) panel.append(node('p', copy('Các môn đủ điều kiện còn lại được lược bỏ khỏi tổ hợp này để giữ tổng tín chỉ quanh mục tiêu và tuân thủ hạn mức nhóm tự chọn.', 'Other eligible courses were left out of this bundle to stay near your credit target and respect elective group quotas.'), 'rec-question-hint'));
    const {standing} = splitWarnings(plan.warnings);
    if (standing.length) {
      const warnings = node('details', undefined, 'rec-result-warnings');
      warnings.append(node('summary', copy('Thông tin cần đối chiếu', 'Information to confirm')));
      const list = node('ul'); standing.forEach(warning => list.append(node('li', warning))); warnings.append(list); panel.append(warnings);
    }
    const successful = Object.values(results).filter(value => value.status === 'done');
    if (successful.length > 1 && successful.every(value => {
      const difference = comparePlans(successful[0], value);
      return !difference.leftOnly.length && !difference.rightOnly.length;
    })) panel.append(node('p', copy('Các cách ưu tiên hiện cho cùng một tập môn. Hệ thống giữ nguyên kết quả, không tạo khác biệt giả.', 'These priorities currently produce the same course set. The results are kept as returned.'), 'rec-identical-note'));
  }
  body.append(panel);
  resultsArea.append(header, body);
}
function renderRequestNotice(warnings) {
  const {important} = splitWarnings(warnings);
  if (!important.length) return null;
  const notice = node('div', undefined, 'rec-prereq-notice rec-request-notice');
  notice.setAttribute('role', 'note');
  notice.append(node('div', copy('Bạn cần biết về phương án này', 'What to know about this plan'), 'rec-prereq-notice-title'));
  const list = node('ul', undefined, 'rec-prereq-alert-list');
  important.forEach(text => {
    const item = node('li', undefined, 'rec-prereq-alert-item');
    item.append(node('p', translateText(text)));
    list.append(item);
  });
  notice.append(list);
  return notice;
}
function selectVariant(id) {
  const previous = new Map([...resultsArea.querySelectorAll('[data-rec-course]')].map(element => [element.dataset.recCourse, element.getBoundingClientRect()]));
  selected = id; renderResults(); updateRoadmap();
  resultsArea.querySelectorAll('[data-rec-course]').forEach((element, index) => {
    const old = previous.get(element.dataset.recCourse), next = element.getBoundingClientRect();
    animate(element, old ? [{transform: `translate(${old.left - next.left}px,${old.top - next.top}px)`}, {transform: 'translate(0,0)'}]
      : [{opacity: 0, transform: 'translateY(14px) rotateX(-5deg)'}, {opacity: 1, transform: 'translateY(0) rotateX(0)'}], {duration: 420, delay: Math.min(index * 55, 220)});
  });
}

function openComparison() {
  const available = VARIANTS.filter(id => results[id]?.status === 'done'); if (available.length < 2) return;
  modalSubView = {type: 'compare', left: available[0], right: available[1]};
  openResultsModal();
}
function renderCompareSubView(content, view) {
  const available = VARIANTS.filter(id => results[id]?.status === 'done');
  if (available.length < 2) return false;
  let left = available.includes(view.left) ? view.left : available[0];
  let right = available.includes(view.right) ? view.right : available[1];
  view.left = left; view.right = right;
  const controls = node('div', undefined, 'rec-compare-controls');
  [0, 1].forEach(index => {
    const label = node('label', index ? copy('Phương án bên phải', 'Right alternative') : copy('Phương án bên trái', 'Left alternative'));
    const select = node('select'); select.id = `rec-compare-${index}`;
    available.forEach(id => select.append(new Option(titleFor(id), id))); select.value = index ? right : left;
    select.onchange = () => { if (index) { right = select.value; view.right = right; } else { left = select.value; view.left = left; } draw(); }; label.append(select); controls.append(label);
  });
  const output = node('div', undefined, 'rec-comparison-output'); content.append(controls, output);
  function draw() {
    output.replaceChildren(); const diff = comparePlans(results[left], results[right]);
    const summary = node('p', copy(`${diff.shared.length} môn chung · ${diff.leftOnly.length + diff.rightOnly.length} môn khác biệt`, `${diff.shared.length} shared courses · ${diff.leftOnly.length + diff.rightOnly.length} different courses`));
    summary.setAttribute('role', 'status'); output.append(summary);
    const scroll = node('div', undefined, 'rec-compare-scroll'); scroll.tabIndex = 0;
    scroll.setAttribute('role', 'region'); scroll.setAttribute('aria-label', copy('Bảng so sánh học phần', 'Course comparison table'));
    const table = node('table'); const header = table.createTHead().insertRow();
    [copy('Học phần', 'Course'), titleFor(left), titleFor(right)].forEach(text => { const th = node('th', text); th.scope = 'col'; header.append(th); });
    const body = table.createTBody();
    const rows = new Map([...results[left].rows, ...results[right].rows].map(row => [row.code, row]));
    rows.forEach(course => {
      const tr = body.insertRow(); tr.insertCell().textContent = `${course.code} · ${courseName(course)}`;
      [left, right].forEach(id => {
        const cell = tr.insertCell(); const has = results[id].rows.some(row => row.code === course.code);
        cell.textContent = has ? `${course.credits} ${copy('TC', 'credits')}` : '—';
        cell.classList.toggle('rec-compare-included', has);
      });
    });
    const footer = table.createTFoot().insertRow(); footer.insertCell().textContent = copy('Tổng tín chỉ', 'Total credits');
    footer.insertCell().textContent = results[left].credits; footer.insertCell().textContent = results[right].credits;
    scroll.append(table); output.append(scroll); animate(output, [{opacity: .4}, {opacity: 1}], {duration: 250});
  }
  draw();
  return true;
}

function isFormConflictClarification(questions) {
  return (questions || []).some(raw => {
    const text = String(raw || '');
    return /^(?:interest_topics|career_paths|orientation):/.test(text)
      && (text.includes('bổ sung lựa chọn khác biểu mẫu')
        || text.includes('lựa chọn biểu mẫu khác nhau')
        || text.includes('lựa chọn biểu mẫu mâu thuẫn câu nhập'));
  });
}

function formatClarification(questions) {
  const fieldLabels = {
    interest_topics: copy('Chủ đề quan tâm', 'Focus topics'),
    career_paths: copy('Định hướng nghề nghiệp', 'Career paths'),
    workload: copy('Tải học', 'Study load'),
    orientation: copy('Phong cách học', 'Study orientation'),
    difficulty: copy('Độ khó', 'Content depth'),
    target_credits: copy('Số tín chỉ mục tiêu', 'Target credits'),
    course_type: copy('Loại môn', 'Course type'),
  };
  const lines = (questions || []).filter(Boolean).map(raw => {
    const text = String(raw).trim();
    const match = /^([a-z_]+):\s*(.+)$/.exec(text);
    if (!match) return translateText(text);
    const label = fieldLabels[match[1]];
    return label ? `${label}: ${translateText(match[2])}` : translateText(text);
  });
  const joined = lines.join(' ');
  if (!joined) return '';
  const needsTopicTip = (questions || []).some(q => String(q).includes('bổ sung lựa chọn khác biểu mẫu')
    || String(q).includes('lựa chọn biểu mẫu khác nhau')
    || String(q).includes('lựa chọn biểu mẫu mâu thuẫn câu nhập'));
  if (needsTopicTip) {
    return `${joined} ${copy('Gợi ý: Nếu muốn giữ cả hai, hãy dùng từ “thêm” hoặc “và” trong câu nhắn (ví dụ: “học thêm trí tuệ nhân tạo”); hoặc bấm Sửa ở Bước 1 và chọn “Tự chọn” để mô tả tự do bằng câu chat.', 'Tip: To combine both, add “and” or “also” to your note, or edit Step 1 to “Your own direction” to describe your goals freely.')}`;
  }
  return joined;
}

function resolveConflictKeepBoth() {
  const note = (answers.goal || draftText || '').trim();
  if (!note) {
    answers.goal = copy('Thêm theo ghi chú đã nhập', 'Also keep my note');
  } else if (!/\b(?:thêm|cũng|và|them|cung|va|also|and)\b/i.test(note)) {
    answers.goal = copy(`Thêm: ${note}`, `Also: ${note}`);
  } else {
    answers.goal = note;
  }
  draftText = '';
  generate();
}

function resolveConflictUseNote() {
  const note = (answers.goal || draftText || '').trim();
  answers.goal = note;
  draftText = '';
  answers.direction = 'custom';
  answers.directionLabel = copy('Tự chọn (theo ghi chú)', 'Custom (from note)');
  answers.customDirection = '';
  answers.confirmedDirection = true;
  customDirectionOpen = false;
  generate();
}

function errorMessage(failure) {
  if (failure?.clarification) return failure.clarification;
  const planErrors = {
    semester_plan_budget_exceeded: copy('Phương án vượt ngân sách tín chỉ. Điều chỉnh tín chỉ hoặc bỏ bớt môn trước khi lưu.', 'This alternative exceeds the credit budget. Adjust the budget or remove courses before saving.'),
    semester_plan_group_full: copy('Lựa chọn đã vượt yêu cầu nhóm tự chọn. Kiểm tra lại các môn trong phương án.', 'The elective group requirement is already filled. Review the selected courses.'),
    semester_plan_course_unavailable: copy('Có môn không còn đủ điều kiện lập kế hoạch. Hãy tạo lại gợi ý.', 'A course is no longer eligible for planning. Generate new suggestions.'),
    semester_plan_limit: copy('Đã đạt giới hạn phương án. Xóa phương án không cần dùng trước khi lưu thêm.', 'The saved-plan limit was reached. Remove an unused alternative before saving another.'),
  };
  if (failure?.message === 'recommendation_disabled') return copy('Gợi ý môn học đang tạm tắt để bảo trì. Các chức năng khác vẫn dùng bình thường.', 'Course suggestions are paused for maintenance. Other features still work.');
  if (planErrors[failure?.message]) return planErrors[failure.message];
  if (failure?.status === 401) return copy('Phiên đăng nhập đã hết. Đăng nhập lại để tiếp tục.', 'Your session expired. Sign in again to continue.');
  if (failure?.message === 'academic_context_not_ready') return copy('Dữ liệu học vụ chưa đủ xác minh để tạo gợi ý. Mở phần kiểm tra dữ liệu để xem điều kiện cần hoàn tất.', 'Academic data needs review before suggestions can be generated. Open the data review for details.');
  if (failure?.status === 409) return copy('Bảng điểm hoặc lựa chọn chương trình đã thay đổi. Kiểm tra dữ liệu rồi tạo lại phương án.', 'Your transcript or curriculum selections changed. Review the data and generate again.');
  if (failure?.status === 403) return copy('Chưa xác minh được phiên thao tác. Tải lại trang và thử lại.', 'This request could not be verified. Reload the page and try again.');
  if (failure?.status === 429) return copy('Hệ thống đang bận. Giữ lại lựa chọn và thử lại sau.', 'The system is busy. Your preferences are retained; try again shortly.');
  if (failure?.name === 'AbortError') return copy('Yêu cầu chưa hoàn tất trong thời gian chờ. Bạn có thể thử tạo lại.', 'The request timed out. Try generating again.');
  return copy('Chưa tạo được phương án. Lựa chọn của bạn vẫn được giữ; hãy thử lại.', 'The alternative could not be generated. Your preferences are retained; please try again.');
}
async function request(url, {method = 'GET', body, signal} = {}) {
  const response = await fetch(url, {method, signal, credentials: 'same-origin', cache: 'no-store',
    headers: {...(body ? {'Content-Type': 'application/json'} : {}),
      ...(method !== 'GET' ? {'X-CSRF-Token': window.systemAuth?.csrf || ''} : {})},
    body: body ? JSON.stringify(body) : undefined});
  const result = await response.json();
  if (!response.ok) {
    if (response.status === 401 && url.startsWith('/me/')) document.dispatchEvent(new Event('workspace:session-expired'));
    const code = typeof result.detail === 'string' ? result.detail : result.detail?.code || 'recommendation_failed';
    throw Object.assign(new Error(code), {status: response.status});
  }
  return result;
}
function requestOptions(extra = {}) {
  return {
    language: window.workspaceI18n?.language === 'en' ? 'en' : 'vi',
    thesisMinGpa4: thesisThreshold(),
    inProgressCourseCodes: inProgressCodes,
    includeImprovements,
    improvementCourseCodes: includeImprovements ? improvementCodes : [],
    pinnedCourseCodes: pinnedCodes,
    excludedCourseCodes: excludedCodes,
    basePlanIds,
    useSharedIntent,
    ...extra,
  };
}

async function generate() {
  if (busy || !readyToGenerate() || !live.sourceAvailable) return;
  clearResults(); const current = requestEpoch, owner = live.identity;
  busy = true; userDismissedWhileBusy = false;
  results = Object.fromEntries(VARIANTS.map(id => [id, {status: 'loading'}]));
  requestController = new AbortController(); const signal = requestController.signal;
  const timeout = setTimeout(() => { if (current === requestEpoch) requestController.abort(); }, 60000);
  render();
  openResultsModal();
  let variantsStarted = false;
  try {
    const configured = await window.workspacePlanning.configure({credits: Number(answers.credits), trackId: answers.track, pathId: answers.path});
    if (current !== requestEpoch || owner !== live.identity) return;
    if (!configured.board?.program_id || configured.failed) throw new Error('academic_context_not_ready');
    const board = configured.board;
    if ((board.selections?.track_required && !answers.track) || (board.selections?.path_required && !answers.path)) {
      throw new Error('academic_context_not_ready');
    }
    const query = new URLSearchParams({program_id: board.program_id});
    if (answers.track) query.set('selected_track_id', answers.track);
    if (answers.path) query.set('selected_graduation_path_id', answers.path);
    const context = await request(`/me/academic-context?${query}`, {signal});
    if (current !== requestEpoch || owner !== live.identity) return;
    if (context.status !== 'ready') throw new Error('academic_context_not_ready');
    if (context.revision !== board.context_revision) throw Object.assign(new Error('context_changed'), {status: 409});
    generationRevision = context.revision;
    generationBoard = board;
    generationPassed = new Set(context.completed_course_codes || []);
    results = Object.fromEntries(VARIANTS.map(id => [id, {status: 'loading'}])); renderResults();
    variantsStarted = true;
    const response = await request('/me/recommendations/variants', {
      method: 'POST',
      signal,
      body: variantsPayload(board, answers, context.revision, requestOptions({
        primaryVariant: selected,
        includeNarrative: Boolean(answers.includeNarrative),
      })),
    });
    if (current !== requestEpoch || owner !== live.identity) return;
    if (response.context_revision && response.context_revision !== context.revision) {
      throw Object.assign(new Error('context_changed'), {status: 409});
    }
    if (response.intent?.status === 'needs_clarification') {
      throw Object.assign(new Error('study_intent_needs_clarification'), {
        clarification: formatClarification(response.intent.questions),
        clarificationConflict: isFormConflictClarification(response.intent.questions),
        prerequisite_alerts: normalizePrerequisiteAlerts(response.prerequisite_alerts),
      });
    }
    const variantMap = response.variants || response.results || {};
    for (const id of VARIANTS) {
      const variantRes = variantMap[id];
      if (!variantRes) {
        results[id] = {status: 'error', error: errorMessage(new Error('recommendation_failed'))};
        continue;
      }
      if (variantRes.context_revision && variantRes.context_revision !== context.revision) {
        throw Object.assign(new Error('context_changed'), {status: 409});
      }
      if (variantRes.status === 'error' || variantRes.error) {
        results[id] = {
          status: 'error',
          error: errorMessage({message: variantRes.error || 'recommendation_failed', status: variantRes.status_code}),
        };
        continue;
      }
      if (variantRes.intent?.status === 'needs_clarification') {
        results[id] = {
          status: 'error',
          error: errorMessage({clarification: formatClarification(variantRes.intent.questions)}),
          clarificationConflict: isFormConflictClarification(variantRes.intent.questions),
          prerequisite_alerts: normalizePrerequisiteAlerts(variantRes.prerequisite_alerts),
        };
        continue;
      }
      results[id] = {
        ...constrainRecommendations(variantRes, board, Number(answers.credits),
          response.in_progress_course_codes || inProgressCodes),
        prerequisite_alerts: normalizePrerequisiteAlerts(variantRes.prerequisite_alerts),
        status: 'done',
        enhancing: false,
        enhanceNotice: '',
      };
    }
    if (current === requestEpoch) { renderResults(); updateRoadmap(); selectVariant(selected); }
  } catch (failure) {
    if (current === requestEpoch && owner === live.identity) {
      if (variantsStarted && failure?.status !== 401 && failure?.status !== 409) {
        const msg = errorMessage(failure);
        const clarificationConflict = Boolean(failure?.clarificationConflict);
        const alerts = normalizePrerequisiteAlerts(failure?.prerequisite_alerts);
        VARIANTS.forEach(id => { results[id] = {status: 'error', error: msg, clarificationConflict, prerequisite_alerts: alerts}; });
      } else {
        results = {};
        error = errorMessage(failure);
      }
    }
  } finally {
    clearTimeout(timeout);
    if (current === requestEpoch) {
      busy = false; render();
      if ((Object.keys(results).length || error) && document.documentElement.dataset.view === 'tab-recommend') {
        if (!userDismissedWhileBusy && !resultsDialog.open) openResultsModal();
        if (resultsDialog.open && !modalSubView) {
          window.workspaceMotion?.reveal(resultsArea.querySelector('.rec-results-heading'), 'lift');
          resultsArea.querySelectorAll('[data-rec-course]').forEach((course, index) => {
            animate(course, [{opacity: 0, transform: 'translateY(12px) scale(.98)'}, {opacity: 1, transform: 'none'}],
              {duration: 500, delay: Math.min(index * 55, 220), fill: 'backwards'});
          });
        }
      }
    }
  }
}

async function enhancePlanExplanation(variant) {
  const plan = results[variant];
  if (!plan || plan.status !== 'done' || !plan.rows.length || plan.enhancing || busy || !live.sourceAvailable || !generationBoard || !generationRevision) return;
  if (live.board?.context_revision !== generationRevision) {
    error = errorMessage({status: 409}); renderResults(); return;
  }
  const epoch = requestEpoch, owner = live.identity, revision = generationRevision, board = generationBoard;
  enhanceController?.abort();
  const controller = new AbortController();
  enhanceController = controller;
  const timeout = setTimeout(() => { if (epoch === requestEpoch && enhanceController === controller) controller.abort(); }, 60000);
  plan.enhancing = true; plan.enhanceNotice = ''; renderResults();
  try {
    const response = await request('/me/recommendations/explain', {
      method: 'POST',
      signal: controller.signal,
      body: explainPayload(board, answers, variant, revision, plan.rows.map(row => row.code), requestOptions({includeNarrative: true})),
    });
    if (epoch !== requestEpoch || owner !== live.identity) return;
    if (response.context_revision && response.context_revision !== revision) {
      error = errorMessage({status: 409});
      return;
    }
    if (response.intent?.status === 'needs_clarification') {
      plan.enhanceNotice = (response.intent.questions || []).join(' ') || copy('Chưa thể diễn giải AI lúc này.', 'AI summary could not be generated right now.');
      return;
    }
    const rawExplanation = response.plan_explanation ?? response.explanation ?? (response.headline ? response : null);
    const nextExplanation = Array.isArray(response.recommendations)
      ? constrainRecommendations(response, board, Number(answers.credits), plan.studying).planExplanation
      : normalizePlanExplanation(rawExplanation, plan.omitted || []);
    if (nextExplanation?.explanation_source === 'llm_grounded') {
      plan.planExplanation = nextExplanation;
      plan.enhanceNotice = '';
    } else {
      if (nextExplanation) plan.planExplanation = nextExplanation;
      plan.enhanceNotice = copy(
        'Chưa bật hoặc chưa kết nối được AI lúc này; đang giữ tóm tắt từ dữ liệu đã kiểm tra.',
        'AI summary is unavailable right now; keeping the data-grounded summary.',
      );
    }
  } catch (failure) {
    if (epoch !== requestEpoch || owner !== live.identity) return;
    if (failure?.status === 401 || failure?.status === 409) {
      error = errorMessage(failure);
    } else {
      plan.enhanceNotice = copy(
        'Không kết nối được dịch vụ AI lúc này; vẫn giữ tóm tắt từ dữ liệu đã kiểm tra.',
        'Could not reach the AI summary service; keeping the data-grounded summary.',
      );
    }
  } finally {
    clearTimeout(timeout);
    if (enhanceController === controller) enhanceController = null;
    if (epoch === requestEpoch && owner === live.identity) {
      plan.enhancing = false;
      renderResults();
    }
  }
}

function openSave() {
  const plan = results[selected]; if (plan?.status !== 'done' || !plan.rows.length || pendingSave) return;
  if (uncertainSaves.has(selected)) { document.dispatchEvent(new Event('workspace:plans-changed')); openTools(); return; }
  modalSubView = {
    type: 'save',
    variant: selected,
    epoch: requestEpoch,
    owner: live.identity,
    title: titleFor(selected),
    statusKind: 'idle',
    statusText: '',
  };
  openResultsModal();
  resultsArea.querySelector('#rec-plan-name')?.focus();
}
function renderSaveSubView(content, view) {
  const variant = view.variant;
  const plan = results[variant];
  if (plan?.status !== 'done' || !plan.rows.length) return false;
  const epoch = view.epoch, owner = view.owner;
  const form = node('form', undefined, 'rec-save-form');
  const label = node('label', copy('Tên phương án', 'Alternative name')); label.htmlFor = 'rec-plan-name';
  const title = node('input'); title.id = 'rec-plan-name'; title.required = true; title.maxLength = 100;
  title.value = view.title ?? titleFor(variant);
  title.addEventListener('input', () => { view.title = title.value; });
  label.append(title); form.append(label);
  form.append(termSelect('rec-save-semester', copy('Lưu cho học kỳ', 'Save for semester'), answers.semester, value => { answers.semester = value; }),
    yearSelect('rec-save-year', copy('Năm học bắt đầu', 'Academic year starts'), answers.year, value => { answers.year = value; }));
  form.append(node('p', copy('Đây là phương án cá nhân, không phải đăng ký môn VNU.', 'This saves a personal alternative, not a VNU course registration.'), 'rec-question-hint'));
  const status = node('p'); status.id = 'rec-save-status'; status.setAttribute('role', 'status');
  const submit = node('button', copy('Xác nhận lưu', 'Confirm save'), 'rec-button rec-primary'); submit.type = 'submit';
  if (view.statusKind === 'saved') {
    status.replaceChildren(icon('check'), node('span', copy('Đã lưu phương án.', 'Alternative saved.')));
    status.className = 'rec-save-success';
    form.append(status);
    content.append(form, button(copy('Xem phương án đã lưu', 'View saved alternatives'), () => { openTools(); }, 'rec-button rec-secondary'));
  } else {
    status.textContent = view.statusText || '';
    submit.disabled = pendingSave || view.statusKind === 'saving' || view.statusKind === 'uncertain';
    form.append(status, submit);
    content.append(form);
    if (view.statusKind === 'uncertain') {
      content.append(button(copy('Kiểm tra phương án đã lưu', 'Check saved alternatives'), () => { openTools(); }));
    }
  }
  form.onsubmit = async event => {
    event.preventDefault(); if (pendingSave || !form.reportValidity()) return;
    if (epoch !== requestEpoch || owner !== live.identity || live.board?.context_revision !== generationRevision) {
      view.statusKind = 'error';
      view.statusText = copy('Dữ liệu đã đổi. Đóng cửa sổ và tạo lại phương án.', 'Academic data changed. Close this window and generate again.');
      status.textContent = view.statusText;
      return;
    }
    pendingSave = true; submit.disabled = true; syncResultsModalPolicy();
    view.statusKind = 'saving';
    view.statusText = copy('Đang lưu phương án…', 'Saving your alternative…');
    status.textContent = view.statusText;
    const closeBtn = resultsArea.querySelector('#rec-results-close');
    const backBtn = resultsArea.querySelector('#rec-subview-back');
    if (closeBtn) closeBtn.disabled = true;
    if (backBtn) backBtn.disabled = true;
    try {
      await request('/me/semester-plans', {method: 'POST', signal: AbortSignal.timeout(60000), body: {
        title: title.value.trim(), academic_year_start: Number(answers.year), semester: Number(answers.semester),
        max_credits: Math.min(30, Math.max(Number(answers.credits), plan.credits)), selected_track_id: answers.track || null,
        selected_graduation_path_id: answers.path || null, course_codes: plan.rows.map(row => row.code),
        ...(plan.assumedInProgress.length ? {in_progress_course_codes: plan.assumedInProgress} : {}),
        expected_basis: live.board.plan_basis,
      }});
      if (epoch !== requestEpoch || owner !== live.identity) return;
      saved.add(variant);
      view.statusKind = 'saved';
      view.statusText = '';
      status.replaceChildren(icon('check'), node('span', copy('Đã lưu phương án.', 'Alternative saved.')));
      status.className = 'rec-save-success'; submit.remove();
      content.append(button(copy('Xem phương án đã lưu', 'View saved alternatives'), () => { openTools(); }, 'rec-button rec-secondary'));
      animate(status, [{opacity: 0, transform: 'scale(.94)'}, {opacity: 1, transform: 'scale(1)'}], {duration: 420});
      document.dispatchEvent(new Event('workspace:plans-changed'));
    } catch (failure) {
      if (epoch === requestEpoch && owner === live.identity) {
        view.statusKind = failure.status ? 'error' : 'uncertain';
        view.statusText = failure.status ? errorMessage(failure) : copy('Chưa xác nhận được kết quả lưu. Kiểm tra danh sách phương án trước khi thử lại.', 'The save outcome could not be confirmed. Check saved alternatives before retrying.');
        status.textContent = view.statusText;
        if (!failure.status) {
          uncertainSaves.add(variant); document.dispatchEvent(new Event('workspace:plans-changed'));
          content.append(button(copy('Kiểm tra phương án đã lưu', 'Check saved alternatives'), () => { openTools(); }));
        }
        submit.disabled = !failure.status;
      }
    } finally {
      if (epoch === requestEpoch && owner === live.identity) {
        pendingSave = false;
        syncResultsModalPolicy();
        const closeEl = resultsArea.querySelector('#rec-results-close');
        const backEl = resultsArea.querySelector('#rec-subview-back');
        if (closeEl) closeEl.disabled = false;
        if (backEl) backEl.disabled = false;
      }
    }
  };
  return true;
}

async function loadCatalog(program) {
  if (!program || catalogProgram === program) return;
  const current = ++catalogSequence; catalogProgram = program; catalog.clear();
  try {
    const rows = await request(`/courses?${new URLSearchParams({program_id: program})}`);
    if (current === catalogSequence && Array.isArray(rows)) catalog = new Map(rows.map(course => [course.code, course]));
  } catch { /* Detailed catalog labels are optional; server checks are mandatory. */ }
}
function resetSession() {
  clearResults(); resetAdvancedOptions(); cancelMotion(); catalogSequence++; catalogProgram = ''; catalog.clear();
  trackPathsCache = null; trackPathsLoadingKey = '';
  if (dialog.open) dialog.close(); if (resultsDialog.open) resultsDialog.close();
  pendingSave = false; modalSubView = null; userDismissedWhileBusy = false; closingFromBackdrop = false;
  step = 0; draftText = ''; reviewMode = false; customDirectionOpen = false; deadlineTouched = false; answers = initialAnswers();
}
document.addEventListener('workspace:gpa-state', event => {
  const next = event.detail || {};
  const normalized = {
    thesisMinGpa4: parseGpa4(next.thesisMinGpa4) ?? DEFAULT_THESIS_MIN_GPA4,
    topImprovableCodes: Array.isArray(next.topImprovableCodes) ? [...next.topImprovableCodes] : [],
    currentGpa4: parseGpa4(next.currentGpa4),
  };
  const nextKey = JSON.stringify(normalized);
  if (nextKey === gpaStateKey) return;
  gpaStateKey = nextKey;
  gpaState = normalized;
  seedImprovementCodesFromGpa();
  render();
});
document.addEventListener('workspace:planning-state', event => {
  const next = event.detail;
  if (!next || typeof next !== 'object') return;
  const stateKey = JSON.stringify([next.identity, next.sourceAvailable, next.loading, next.failed,
    next.budget, next.track, next.path, next.profile, next.summary, next.savedPlans,
    next.board?.context_revision, next.board?.plan_basis, next.board?.status, next.board?.blocking_reasons,
    next.board?.prerequisite_alerts, next.board?.selections?.paths?.map(item => [item.id, item.prerequisite_alerts])]);
  if (stateKey === planningStateKey) { live = next; return; }
  planningStateKey = stateKey;
  trackPathsCache = null;
  trackPathsLoadingKey = '';
  const changedOwner = identity !== (next.identity || '');
  const changedProgram = next.board?.program_id && catalogProgram && next.board.program_id !== catalogProgram;
  const changedSelection = !busy && (live.track !== next.track || live.path !== next.path);
  const changedCohort = String(live.profile?.cohort || '') !== String(next.profile?.cohort || '');
  live = next;
  if (changedOwner) { identity = next.identity || ''; resetSession(); }
  else if (!next.sourceAvailable || (generationRevision && (!next.board || next.board.context_revision !== generationRevision))) {
    clearResults(); if (dialog.open) dialog.close(); if (resultsDialog.open && !pendingSave) resultsDialog.close();
  }
  if (!changedOwner && changedProgram) {
    answers.direction = ''; answers.directionLabel = ''; answers.track = next.track || ''; answers.path = next.path || '';
    answers.confirmedDirection = false; answers.confirmedGraduation = false;
    step = 0; reviewMode = false; customDirectionOpen = false; clearResults(); resetAdvancedOptions();
  } else if (!changedOwner && changedSelection) {
    answers.track = next.track || ''; answers.path = next.path || '';
    if (next.track) {
      const track = next.board?.selections?.tracks?.find(track => track.id === next.track);
      if (track && answers.direction !== 'custom') { answers.direction = track.id; answers.directionLabel = track.name; }
    }
    clearResults();
  }
  if (!changedOwner && changedCohort) {
    deadlineTouched = false;
    const defaults = initialAnswers(); answers.cohort = defaults.cohort;
    answers.targetYear = defaults.targetYear; answers.targetSemester = defaults.targetSemester;
    answers.confirmedDeadline = false; reviewMode = false; clearResults();
    if (step >= steps().indexOf('deadline')) step = steps().indexOf('deadline');
  } else if (!changedOwner && !answers.confirmedDeadline && !deadlineTouched && next.board?.progress?.total) {
    const goal = defaultGraduationGoal(live.profile?.cohort, next.board.progress.total.remaining_credits, answers.credits);
    answers.targetYear = goal.targetYear; answers.targetSemester = goal.targetSemester;
  }
  if (next.board?.program_id) loadCatalog(next.board.program_id);
  render();
});
document.addEventListener('workspace:session-expired', () => { live = {}; identity = ''; planningStateKey = ''; resetSession(); render(); });
document.addEventListener('workspace:language-change', () => { if (dialog.open && !pendingSave) dialog.close(); render(); });
function syncMotionVisibility() {
  const paused = document.hidden || document.documentElement.dataset.view !== 'tab-recommend';
  if (root) root.dataset.paused = String(paused);
  resultsDialog.dataset.paused = String(paused);
  for (const animation of animations) { if (paused) animation.pause(); else animation.play(); }
}
document.addEventListener('workspace:navigate', event => {
  syncMotionVisibility();
  if (event.detail === 'tab-recommend') reveal();
  else { cancelMotion(); if (dialog.open && !pendingSave) dialog.close(); if (resultsDialog.open && !pendingSave) resultsDialog.close(); }
});
document.addEventListener('visibilitychange', () => {
  syncMotionVisibility();
});
reduced.addEventListener('change', () => { if (reduced.matches) cancelMotion(); });
window.addEventListener('pagehide', () => { requestController?.abort(); enhanceController?.abort(); cancelMotion(); });
render(); syncMotionVisibility(); if (live.board?.program_id) loadCatalog(live.board.program_id);
