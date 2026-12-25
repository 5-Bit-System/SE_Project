/* Source-owned curriculum board; semester selections never become passed facts. */
import {defaultTerm} from './recommendation-model.mjs';

(() => {
  'use strict';
  const root = document.getElementById('course-status-board');
  const planningRoot = document.getElementById('course-planning-panel');
  const copy = (vi, en) => window.workspaceI18n.language === 'en' ? en : vi;
  const LOAD_TIMEOUT_MS = 20000;
  let source = null, board = null, loading = false, failed = false, budget = 20;
  let sequence = 0, controller, search = '', track = '', path = '', planError = '';
  let chosen = new Set();
  // In-progress courses the chosen follow-ups rest on; the server checks them again on save.
  let studying = [];
  let savedPlans = [], activePlan = null, planBusy = false, plansLoading = false;
  let planOwnerEpoch = 0, plansSequence = 0, planMessage = '', planTitle = '', planYear, planSemester;
  // A new plan is for the same term the recommendation page is titled with.
  const resetPlanTerm = () => { ({year: planYear, semester: planSemester} = defaultTerm()); };
  resetPlanTerm();
  let planDirty = false;
  // A page set the inputs through configure(): keep the board's automatic list out, without counting as an edit.
  let pageConfigured = false;
  let focusAfterLoad = null;
  // Outcome of the last Refresh click. The announcer sits outside the board so render() never rebuilds it.
  let refreshed = null;
  const announcer = document.createElement('p');
  announcer.className = 'sr-only';
  announcer.setAttribute('role', 'status');
  root.after(announcer);
  let sourceKey = '', sourceOwner = null, restoringDraft = false;
  let recovery = null;
  // State of portal.js's profile read: a null source is only "no transcript" once it is 'done'.
  let portalRead = 'loading';
  const draftKey = 'study-workspace-semester-draft-v1';
  const sessionIdentity = () => {
    const account = window.systemAuth?.account;
    return account?.account_id && account?.session_id ? `${account.account_id}:${account.session_id}` : null;
  };
  function clearDraft() { try { sessionStorage.removeItem(draftKey); } catch { /* Optional storage. */ } }
  function saveDraft() {
    const owner = sessionIdentity();
    if (!source || !owner || sourceOwner !== owner) return;
    try {
      sessionStorage.setItem(draftKey, JSON.stringify({schema: 1, owner,
        title: planTitle, year: Number(planYear), semester: Number(planSemester), budget,
        track, path, search, codes: [...chosen], inProgress: studying, dirty: planDirty, configured: pageConfigured,
        planId: activePlan?.id || null, version: activePlan?.version || null,
        basis: board?.plan_basis || null}));
    } catch { /* In-memory editing remains available when storage is blocked. */ }
  }
  function restoreDraft() {
    try {
      const raw = sessionStorage.getItem(draftKey);
      if (!raw) return;
      if (raw.length > 20000) { clearDraft(); return; }
      const value = JSON.parse(raw);
      if (value.schema !== 1 || value.owner !== sessionIdentity()) { clearDraft(); return; }
      if (!Array.isArray(value.codes) || value.codes.length > 100
          || !value.codes.every(code => typeof code === 'string' && code.length <= 100)
          || !Number.isInteger(value.budget) || value.budget < 1 || value.budget > 30
          || !Number.isInteger(value.year) || value.year < 2000 || value.year > 2100
          || ![1, 2, 3].includes(value.semester)
          || !['title', 'track', 'path', 'search'].every(key => typeof value[key] === 'string' && value[key].length <= 500)) {
        clearDraft(); return;
      }
      planTitle = value.title; planYear = value.year; planSemester = value.semester;
      budget = value.budget; track = value.track; path = value.path; search = value.search;
      studying = Array.isArray(value.inProgress)
        ? value.inProgress.filter(code => typeof code === 'string' && code.length <= 100).slice(0, 30) : [];
      chosen = new Set(value.codes); planDirty = Boolean(value.dirty); restoringDraft = true;
      pageConfigured = Boolean(value.configured);
      if (typeof value.planId === 'string' && Number.isInteger(value.version) && value.version > 0) {
        activePlan = {id: value.planId, version: value.version, courses: [], program_id: '',
          title: planTitle, academic_year_start: planYear, semester: planSemester,
          max_credits: budget, total_credits: 0, course_codes: value.codes};
      }
      planMessage = copy('Đã khôi phục bản nháp của phiên này. Dữ liệu học vụ vẫn được kiểm tra lại khi lưu.', 'Draft restored for this session. Academic data is rechecked when you save.');
    } catch { clearDraft(); }
  }
  window.addEventListener('pagehide', saveDraft);
  document.addEventListener('workspace:account-change', () => {
    try {
      const draft = JSON.parse(sessionStorage.getItem(draftKey) || 'null');
      if (draft && draft.owner !== sessionIdentity()) clearDraft();
    } catch { clearDraft(); }
  });
  document.addEventListener('workspace:session-expired', clearDraft);
  function planningSnapshot() {
    return {board: board ? structuredClone(board) : null, loading, failed,
      sourceAvailable: Boolean(source), sourceLoading: !source && portalRead === 'loading',
      sourceFailed: !source && portalRead === 'failed', plansLoading, identity: sessionIdentity(), budget, track, path,
      profile: {program: source?.profile?.program || null, cohort: source?.profile?.cohort || null},
      summary: {gpa4: source?.summary?.gpa4 ?? null, earnedCredits: source?.summary?.earnedCredits ?? null},
      savedPlans: savedPlans.map(plan => ({id: plan.id, title: plan.title, semester: plan.semester,
        academic_year_start: plan.academic_year_start, course_codes: [...(plan.course_codes || [])],
        total_credits: plan.total_credits || 0, needs_review: Boolean(plan.needs_review)}))};
  }
  const planErrors = code => ({
    context_changed: copy('Bảng điểm hoặc CTĐT đã đổi. Hãy tải lại trước khi lưu.', 'Source data changed. Refresh before saving.'),
    semester_plan_conflict: copy('Phương án đã được sửa ở tab khác. Hãy mở lại phương án.', 'This plan changed in another tab. Reopen it before editing.'),
    semester_plan_course_unavailable: copy('Có môn không còn đủ điều kiện. Bỏ môn đó trước khi lưu.', 'Some courses are no longer eligible. Remove them before saving.'),
    semester_plan_group_full: copy('Lựa chọn vượt yêu cầu nhóm tự chọn.', 'Selected courses exceed the elective group requirement.'),
    semester_plan_budget_exceeded: copy('Tổng tín chỉ vượt ngân sách.', 'Selected credits exceed the budget.'),
    semester_plan_limit: copy('Đã đạt giới hạn 100 phương án. Xóa phương án không cần thiết.', 'You have reached 100 plans. Delete unused alternatives.')
  })[code] || copy('Chưa lưu được kế hoạch. Kiểm tra dữ liệu và thử lại.', 'Could not save the plan. Check the data and try again.');

  async function plansRequest(url, method = 'GET', body, signal) {
    const response = await fetch(url, {method, credentials: 'same-origin', cache: 'no-store', signal,
      headers: {'Content-Type': 'application/json', 'X-CSRF-Token': window.systemAuth?.csrf || ''},
      body: body ? JSON.stringify(body) : undefined});
    if (response.status === 401) document.dispatchEvent(new Event('workspace:session-expired'));
    const result = await response.json();
    if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'invalid_semester_plan');
    return result;
  }

  async function fetchPlans() {
    if (!source) return;
    const current = ++plansSequence;
    plansLoading = true; render();
    try {
      const result = await plansRequest('/me/semester-plans', 'GET', undefined, AbortSignal.timeout(LOAD_TIMEOUT_MS));
      if (current !== plansSequence) return;
      savedPlans = result.plans;
      if (activePlan) {
        const saved = savedPlans.find(plan => plan.id === activePlan.id);
        if (saved) activePlan = {...saved, version: activePlan.version};
        else {
          activePlan = null; planDirty = true;
          planMessage = copy('Bản lưu không còn tồn tại; bản nháp được giữ để lưu thành phương án mới.', 'The saved plan no longer exists; your draft is retained as a new alternative.');
        }
      }
    } catch (error) { if (current === plansSequence) planMessage = planErrors(error.message); }
    finally { if (current === plansSequence) { plansLoading = false; render(); } }
  }

  async function persistPlan(remove = false) {
    if (planBusy || !source) return;
    const current = planOwnerEpoch;
    planBusy = true; planMessage = ''; render();
    try {
      const url = '/me/semester-plans' + (activePlan ? `/${encodeURIComponent(activePlan.id)}` : '');
      if (remove) {
        if (!activePlan) return;
        await plansRequest(`${url}?expected_version=${activePlan.version}`, 'DELETE');
        if (current !== planOwnerEpoch) return;
        activePlan = null; planDirty = false; pageConfigured = false; planTitle = '';
        resetPlanTerm();
      } else {
        const result = await plansRequest(url, activePlan ? 'PUT' : 'POST', {
          title: planTitle.trim(), academic_year_start: Number(planYear), semester: Number(planSemester),
          max_credits: budget, selected_track_id: track || null,
          selected_graduation_path_id: path || null, course_codes: [...chosen],
          ...(studying.length ? {in_progress_course_codes: studying} : {}),
          expected_basis: board.plan_basis, ...(activePlan ? {expected_version: activePlan.version} : {})
        });
        if (current !== planOwnerEpoch) return;
        activePlan = result; planDirty = false;
      }
      planMessage = remove ? copy('Đã xóa phương án.', 'Plan deleted.') : copy('Đã lưu kế hoạch.', 'Plan saved.');
      await fetchPlans();
    } catch (error) { if (current === planOwnerEpoch) planMessage = planErrors(error.message); }
    finally { if (current === planOwnerEpoch) { planBusy = false; render(); } }
  }

  const selectionName = (kind, id) => board?.selections?.[kind]?.find(item => item.id === id)?.name || id;

  // Typing something and putting it back is not a change worth asking about.
  function hasUnsavedEdits() {
    if (!planDirty) return false;
    if (!activePlan) return Boolean(chosen.size || planTitle.trim());
    const saved = savedPlans.find(plan => plan.id === activePlan.id);
    if (!saved || saved.version !== activePlan.version) return true;
    const key = (title, year, semester, credits, trackId, pathId, codes) =>
      JSON.stringify([title.trim(), Number(year), Number(semester), credits, trackId || '', pathId || '', [...codes].sort()]);
    return key(planTitle, planYear, planSemester, budget, track, path, chosen)
      !== key(saved.title, saved.academic_year_start, saved.semester, saved.max_credits,
        saved.selected_track_id, saved.selected_graduation_path_id, saved.course_codes);
  }

  function planOptionLabel(plan) {
    const year = plan.academic_year_start;
    const named = new RegExp(`\\b(?:HK|Sem(?:ester)?)\\s*${plan.semester}[\\s,·]+${year}\\s*[–-]\\s*${year + 1}(?!\\d)`, 'i').test(plan.title);
    const term = named ? '' : ` · HK${plan.semester} ${year}–${year + 1}`;
    const parts = [`${plan.title}${term}${plan.needs_review ? ' ⚠' : ''}`];
    if (Number.isFinite(plan.total_credits)) parts.push(credits(plan.total_credits));
    for (const [kind, id] of [['tracks', plan.selected_track_id], ['paths', plan.selected_graduation_path_id]]) {
      if (id) parts.push(selectionName(kind, id));
    }
    const saved = new Date(plan.updated_at || NaN);
    if (!Number.isNaN(saved.getTime())) {
      const two = value => String(value).padStart(2, '0');
      parts.push(`${copy('lưu', 'saved')} ${two(saved.getHours())}:${two(saved.getMinutes())} ${two(saved.getDate())}/${two(saved.getMonth() + 1)}/${saved.getFullYear()}`);
    }
    return parts.join(' · ');
  }

  function renderSavedPlans(ready) {
    const section = el('section', undefined, 'semester-plans workspace-surface');
    section.id = 'semester-plans';
    section.append(el('h3', copy('Kế hoạch học kỳ đã lưu', 'Saved semester plans')),
      el('p', copy('Lưu nhiều phương án; đây là kế hoạch cá nhân, không phải đăng ký học VNU.', 'Save alternatives; these are personal plans, not VNU course registrations.')));
    const pickerLabel = el('label', copy('Phương án', 'Alternative'));
    const picker = el('select'); picker.id = 'semester-plan-picker';
    picker.append(new Option(copy('Phương án mới', 'New alternative'), ''));
    savedPlans.forEach(plan => picker.append(new Option(planOptionLabel(plan), plan.id)));
    picker.value = activePlan?.id || ''; picker.disabled = planBusy || plansLoading;
    picker.onchange = () => {
      if (hasUnsavedEdits() && !window.confirm(copy('Bỏ thay đổi chưa lưu?', 'Discard unsaved changes?'))) { picker.value = activePlan?.id || ''; return; }
      activePlan = savedPlans.find(plan => plan.id === picker.value) || null;
      planMessage = ''; planDirty = false; pageConfigured = false;
      if (activePlan) {
        planTitle = activePlan.title; planYear = activePlan.academic_year_start; planSemester = activePlan.semester;
        budget = activePlan.max_credits; track = activePlan.selected_track_id || ''; path = activePlan.selected_graduation_path_id || '';
        chosen = new Set(activePlan.course_codes);
        // Changed academic data voids the assumption; the follow-up stays listed for review.
        studying = activePlan.needs_review ? [] : activePlan.in_progress_course_codes || [];
      } else { planTitle = ''; resetPlanTerm(); studying = []; chosen = new Set(board?.plan?.course_codes || []); }
      load();
    };
    pickerLabel.append(picker); section.append(pickerLabel);
    if (plansLoading) section.append(el('p', copy('Đang tải phương án…', 'Loading plans…')));
    if (activePlan) {
      const current = savedPlans.find(plan => plan.id === activePlan.id) || activePlan;
      const changed = current.needs_review;
      if (changed) {
        const warning = el('p', copy('Bảng điểm, chương trình hoặc quy chế đã thay đổi. Kiểm tra lại môn trước khi lưu; bản cũ được giữ nguyên.', 'Source data, curriculum or policy changed. Review courses before saving; your saved version is retained.'), 'course-status-notice');
        warning.setAttribute('role', 'status'); section.append(warning);
      }
      section.append(el('p', `${activePlan.program_id} · ${copy('Đã lưu', 'Saved')}: ${activePlan.total_credits}/${activePlan.max_credits} ${copy('TC', 'credits')}`, 'source-profile-value'));
      const selected = [[copy('Định hướng chuyên ngành', 'Track'), 'tracks', activePlan.selected_track_id],
        [copy('Hình thức tốt nghiệp', 'Graduation option'), 'paths', activePlan.selected_graduation_path_id]]
        .filter(([, , id]) => id).map(([label, kind, id]) => `${label}: ${selectionName(kind, id)}`);
      if (selected.length) section.append(el('p', selected.join(' · '), 'source-profile-value'));
    }
    const form = el('form'); form.id = 'semester-plan-form';
    const fields = el('div', undefined, 'semester-plan-fields');
    for (const [id, labelText, type, value, update] of [
      ['title', copy('Tên phương án', 'Plan name'), 'text', planTitle, value => { planTitle = value; }],
      ['year', copy('Năm bắt đầu (2026 → 2026–2027)', 'Starting year (2026 → 2026–2027)'), 'number', planYear, value => { planYear = value; }]
    ]) {
      const label = el('label', labelText), input = el('input'); input.id = `semester-plan-${id}`;
      input.type = type; input.value = value; input.required = true; input.disabled = planBusy;
      if (type === 'number') { input.min = '2000'; input.max = '2100'; input.step = '1'; } else input.maxLength = 100;
      input.oninput = () => { update(input.value); planDirty = true; saveDraft(); }; label.append(input); fields.append(label);
    }
    const termLabel = el('label', copy('Học kỳ', 'Semester')), term = el('select'); term.id = 'semester-plan-term';
    [1, 2, 3].forEach(number => term.append(new Option(`${copy('Học kỳ', 'Semester')} ${number}`, String(number))));
    term.value = String(planSemester); term.disabled = planBusy;
    term.onchange = () => { planSemester = Number(term.value); planDirty = true; saveDraft(); }; termLabel.append(term); fields.append(termLabel); form.append(fields);
    const selected = el('ul', undefined, 'semester-plan-courses');
    const known = new Map([...(activePlan?.courses || []), ...(board?.courses?.blocked || []),
      ...(board?.courses?.eligible || [])].map(course => [course.code, course]));
    const validCodes = reachablePlanCodes(board, chosen);
    const lookup = courseLookupFor(board), taking = new Set(studying);
    chosen.forEach(code => {
      const course = known.get(code), row = el('li');
      row.dataset.planCourse = code;
      const valid = validCodes.has(code);
      const assumed = valid && missingClauses(course || {}).flat().filter(item => studying.includes(item));
      const unmet = unmetClauses(course || {}, taking);
      const internship = !valid && course?.strict_prerequisites && unmet.length;
      const label = el('span', `${code} · ${courseTitle(course, '')} · ${credits(course?.credits || 0)}${valid || internship ? '' : copy(' — Cần kiểm tra', ' — Needs review')}${assumed?.length ? copy(` — giả định đạt môn đang học ${assumed.join(', ')}`, ` — assumes you pass in-progress ${assumed.join(', ')}`) : ''}`);
      if (internship) label.append(copy(' — Cần qua trước: ', ' — Pass these first: '), prerequisiteNames(unmet, lookup));
      else if (valid && unmet.length) label.append(copy(' — Học vượt, thường học sau ', ' — Study ahead, usually after '), prerequisiteNames(unmet, lookup));
      row.append(label);
      const remove = el('button', copy('Bỏ môn', 'Remove'), 'text-action'); remove.type = 'button'; remove.disabled = planBusy;
      remove.setAttribute('aria-label', `${copy('Bỏ', 'Remove')} ${code}`);
      remove.onclick = () => {
        const finishMotion = window.workspaceMotion?.capturePlan(planningRoot);
        chosen.delete(code); planDirty = true; render(); finishMotion?.();
      }; row.append(remove); selected.append(row);
    });
    if (!chosen.size) selected.append(el('li', copy('Chưa có môn trong phương án. Các môn được gợi ý theo mức tín chỉ và điều kiện đã hoàn thành.', 'No courses in this alternative. Suggestions use the credit budget and completed prerequisites.')));
    form.append(selected);
    const actions = el('div', undefined, 'portal-actions');
    const restore = el('button', copy('Lấy lại gợi ý', 'Restore suggestions'), 'portal-button');
    restore.type = 'button';
    restore.disabled = planBusy || loading || !ready || !board?.plan;
    restore.onclick = () => {
      studying = [];
      chosen = reachablePlanCodes(board, board?.plan?.course_codes);
      planDirty = true; planError = ''; render();
    };
    actions.append(restore);
    const save = el('button', planBusy ? copy('Đang lưu…', 'Saving…') : copy('Kiểm tra và lưu phương án', 'Validate and save'), 'portal-button');
    save.type = 'submit'; save.disabled = planBusy || loading || !ready || !board?.plan_basis || planCredits() > budget;
    actions.append(save);
    if (activePlan) {
      const remove = el('button', copy('Xóa phương án', 'Delete alternative'), 'portal-button'); remove.type = 'button'; remove.disabled = planBusy;
      remove.onclick = () => { if (window.confirm(copy('Xóa phương án này?', 'Delete this alternative?'))) persistPlan(true); }; actions.append(remove);
    }
    form.append(actions); form.onsubmit = event => { event.preventDefault(); if (form.reportValidity() && !save.disabled) persistPlan(); };
    section.append(form);
    const message = el('p', planMessage); message.setAttribute('role', 'status'); section.append(message);
    return section;
  }
  const states = ['completed', 'eligible', 'blocked'];
  const titles = () => [copy('Đã hoàn thành', 'Completed'), copy('Có thể học', 'Available to study'), copy('Chưa thể học', 'Blocked')];
  const subtitles = () => [copy('Đã đạt / được công nhận tín chỉ', 'Passed / credits recognized'), copy('Môn đủ điều kiện ở trên, môn học vượt ở dưới', 'Ready courses first, courses taken ahead below'), copy('Xem điều kiện cần hoàn thành', 'See the requirements still unmet')];
  const el = (tag, text, cls) => {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (cls) node.className = cls;
    return node;
  };
  const credits = value => `${value} ${copy('TC', 'credits')}`;
  const reasonText = reason => ({
    source_missing: copy('Chưa có bảng điểm VNU đã lưu.', 'No saved VNU transcript is available.'),
    source_incomplete: copy('Chưa xác minh bảng điểm đã được lấy đầy đủ.', 'Transcript completeness has not been verified.'),
    program_binding_unverified: copy('Chưa xác định được chương trình từ thông tin ngành và khóa trên cổng đào tạo.', 'The curriculum could not be resolved from portal enrollment.'),
    policy_not_applicable: copy('Chưa xác minh quy chế học vụ áp dụng.', 'The applicable academic policy has not been verified.'),
    course_outcomes_unresolved: copy('Có môn học lại, điểm hoặc mã môn cần đối chiếu trước khi xác định môn đã đạt.', 'Retakes, grades or course codes need review before completed courses can be determined.'),
    track_selection_required: copy('Chọn hướng chuyên ngành để xét đúng yêu cầu.', 'Select a study track to apply its requirements.'),
    graduation_selection_required: copy('Chọn nhánh tốt nghiệp để xét đúng yêu cầu.', 'Select a graduation path to apply its requirements.')
    ,source_enrollment_unresolved: copy('Chưa xác định được chương trình từ ngành và khóa đọc trên cổng đào tạo. Hãy cập nhật hồ sơ học tập.', 'The curriculum could not be resolved from portal program and cohort. Update your academic profile.'),
    academic_program_source_mismatch: copy('Lựa chọn không khớp ngành/khóa đọc từ VNU.', 'Your selection does not match source enrollment.'),
    context_changed: copy('Dữ liệu đã thay đổi. Hãy tải lại rồi xác nhận.', 'The data changed. Reload it before confirming.')
    ,program_rules_review_required: copy('Quy tắc chọn hướng trong khung này cần đối chiếu thêm. Vẫn hiển thị các môn đã đối chiếu điểm đạt; kế hoạch tạm dừng.', 'This curriculum’s study-track rules need review. Resolved passed courses remain visible; planning is paused.')
    ,catalog_unverified: copy('Khung chương trình chưa được xác minh. Bản đồ đang ở chế độ xem trước; kế hoạch tạm dừng.', 'The curriculum is unverified. The course map is a preview; planning is paused.'),
    course_source_unverified: copy('Một số thông tin môn học chưa được xác minh. Kết quả chỉ là xem trước.', 'Some course details are unverified. Results are shown as a preview.'),
    prerequisite_unverified: copy('Một số điều kiện tiên quyết chưa được xác minh. Kế hoạch tạm dừng.', 'Some prerequisites are unverified. Planning is paused.')
  })[reason] || copy('Dữ liệu bảng điểm cần được kiểm tra thêm.', 'Transcript data needs further review.');

  function blockedReason(reason) {
    return ({
      choice_group_full: copy('Nhóm tự chọn đã đủ tín chỉ yêu cầu.', 'The elective group credit requirement is already fulfilled.'),
      prerequisite_unknown: copy('Chưa xác minh được điều kiện tiên quyết.', 'Prerequisites have not been verified.'),
      course_source_unverified: copy('Thông tin mã môn, tên, tín chỉ hoặc khối chưa được xác minh.', 'Course code, name, credits or block have not been verified.'),
      source_conflict: copy('Tài liệu nguồn có điều kiện tiên quyết mâu thuẫn.', 'Source documents contain conflicting prerequisites.'),
      track_mismatch: copy('Môn thuộc hướng chuyên ngành khác.', 'This course belongs to another study track.'),
      graduation_path_mismatch: copy('Môn thuộc nhánh tốt nghiệp khác.', 'This course belongs to another graduation path.'),
      credits_exceeded: copy('Tín chỉ môn vượt giới hạn xét điều kiện.', 'Course credits exceed the eligibility limit.')
      ,academic_review_required: copy('Kết quả hoặc lựa chọn chương trình cần đối chiếu trước khi lập kế hoạch.', 'Results or curriculum selections need review before planning this course.')
    })[reason.kind] || copy('Cần kiểm tra điều kiện môn học.', 'Course requirements need review.');
  }

  function prerequisiteLabels(clauses, courseLookup) {
    const fragment = document.createDocumentFragment();
    clauses.forEach((group, clauseIndex) => {
      if (clauseIndex) fragment.append(copy(' và ', ' and '));
      fragment.append('(');
      group.forEach((code, index) => {
        if (index) fragment.append(copy(' hoặc ', ' or '));
        const course = courseLookup.get(code);
        const name = window.workspaceI18n.language === 'en' && course?.name_en
          ? course.name_en : course?.name;
        if (name) fragment.append(`${code}: `, el('strong', name));
        else fragment.append(code);
      });
      fragment.append(')');
    });
    return fragment;
  }

  // Prerequisite clauses a board course still needs beyond completed courses.
  function missingClauses(course) {
    if (course.eligibility_basis === 'study_ahead') return course.prerequisite_clauses || [];
    return (course.reasons || []).filter(reason => reason.kind === 'missing_prerequisites')
      .flatMap(reason => reason.missing_prerequisites || []);
  }

  // Prerequisites neither passed nor being studied.
  function unmetClauses(course, taking) {
    return missingClauses(course).filter(clause => !clause.some(code => taking.has(code)));
  }

  function courseLookupFor(targetBoard) {
    const lookup = new Map(Object.entries(targetBoard?.prerequisite_courses || {}));
    states.forEach(state => (targetBoard?.courses?.[state] || []).forEach(course => {
      if (!lookup.has(course.code)) lookup.set(course.code, course);
    }));
    return lookup;
  }

  const courseTitle = (course, code) =>
    (window.workspaceI18n.language === 'en' && course?.name_en ? course.name_en : course?.name) || code;

  // "A và B", "A hoặc B": names only, for the short study-ahead and internship lines.
  function prerequisiteNames(clauses, courseLookup) {
    const fragment = document.createDocumentFragment();
    clauses.forEach((group, clauseIndex) => {
      if (clauseIndex) fragment.append(copy(' và ', ' and '));
      const wrap = clauses.length > 1 && group.length > 1;
      if (wrap) fragment.append('(');
      group.forEach((code, index) => {
        if (index) fragment.append(copy(' hoặc ', ' or '));
        fragment.append(el('strong', courseTitle(courseLookup.get(code), code)));
      });
      if (wrap) fragment.append(')');
    });
    return fragment;
  }

  function reachablePlanCodes(targetBoard, codes, inProgress = studying) {
    // Studying ahead is allowed; only an internship needs its prerequisites passed or in progress.
    const taking = new Set(inProgress);
    const rows = [...(targetBoard?.courses?.eligible || []), ...(targetBoard?.courses?.blocked || [])];
    const allowed = new Set(rows.filter(course => {
      if (course.counted_in_total === false || taking.has(course.code)) return false;
      const clauses = missingClauses(course);
      if (!clauses.length) return course.planning_eligible !== false && !course.reasons?.length;
      if (course.strict_prerequisites && unmetClauses(course, taking).length) return false;
      return targetBoard.can_plan !== false && !course.result_pending
        && !(targetBoard.review_items || []).some(item => item.code === course.code && item.state === 'unresolved')
        && !(course.reasons || []).some(reason => reason.kind !== 'missing_prerequisites');
    }).map(course => course.code));
    return new Set([...(codes || [])].filter(code => allowed.has(code)));
  }

  function planCredits() {
    return [...(board?.courses?.eligible || []), ...(board?.courses?.blocked || [])]
      .filter(course => chosen.has(course.code)).reduce((sum, course) => sum + course.credits, 0);
  }

  function card(course, state, courseLookup) {
    const node = el('article', undefined, 'course-status-card');
    node.dataset.courseCode = course.code;
    node.dataset.motionKey = course.code;
    const prerequisiteCodes = [...new Set((course.prerequisite_clauses || []).flat())];
    if (state === 'eligible' && prerequisiteCodes.length) {
      node.dataset.prerequisiteCodes = prerequisiteCodes.join(' ');
      node.tabIndex = 0;
      node.setAttribute('role', 'button');
      node.setAttribute('aria-pressed', 'false');
      node.title = copy('Bấm để làm nổi môn tiên quyết', 'Click to highlight prerequisite courses');
    }
    const courseName = window.workspaceI18n.language === 'en' && course.name_en ? course.name_en : course.name;
    node.append(el('span', course.code, 'course-code-name'), el('h4', courseName, 'course-code-name source-course-name'));
    const meta = el('div', undefined, 'course-status-meta');
    const labels = {required: copy('Bắt buộc', 'Required'), elective: copy('Tự chọn', 'Elective'), required_excluded: copy('Bắt buộc', 'Required'), graduation: copy('Tốt nghiệp', 'Graduation')};
    meta.append(el('span', credits(course.credits), 'course-status-badge'), el('span', labels[course.requirement_type] || '', 'course-status-badge'));
    const ahead = state === 'eligible' && course.eligibility_basis === 'study_ahead';
    if (ahead) meta.append(el('span', copy('Học vượt', 'Study ahead'), 'course-status-badge course-status-ahead'));
    if (course.is_retake) meta.append(el('span', copy('Học lại (điểm F)', 'Retake (grade F)'), 'course-status-badge course-status-retake'));
    if (course.is_improvable === true) meta.append(el('span', copy('Có thể cải thiện (D/D+)', 'Improvable (D/D+)'), 'course-status-badge course-status-improvable'));
    node.append(meta);
    const reasons = el('ul', undefined, 'course-status-reasons');
    if (state === 'completed' && course.is_improvable === true) {
      reasons.append(el('li', copy('Học phần đạt điểm D/D+; theo quy chế VNU, có thể đăng ký học cải thiện để nâng GPA.', 'Completed with grade D/D+; under VNU policy, you may retake to improve your GPA.')));
    }
    if (state === 'blocked') course.reasons.forEach(reason => {
      const item = el('li');
      if (reason.kind === 'missing_prerequisites' && course.strict_prerequisites) {
        item.append(copy('Môn thực tập, cần qua trước: ', 'Internship, pass these first: '),
          prerequisiteNames(reason.missing_prerequisites, courseLookup), '.');
      } else if (reason.kind === 'missing_prerequisites') {
        item.append(copy('Chưa đạt môn tiên quyết: ', 'Missing prerequisite: '),
          prerequisiteLabels(reason.missing_prerequisites, courseLookup));
      } else item.textContent = blockedReason(reason);
      reasons.append(item);
    });
    if (state === 'eligible') {
      const basis = course.eligibility_basis;
      const availability = el('li');
      if (ahead) {
        availability.append(copy('Môn này thường học sau ', 'This course usually comes after '),
          prerequisiteNames(course.prerequisite_clauses || [], courseLookup), '.');
      } else availability.textContent = basis === 'no_prerequisites'
          ? copy('Có thể học theo mặc định: môn không có điều kiện tiên quyết.', 'Available by default: this course has no prerequisites.')
          : basis === 'requested_default'
            ? copy('Có thể học theo mặc định đã chọn; điều kiện tiên quyết đã thỏa.', 'Available under the selected default; prerequisites are satisfied.')
          : copy('Đã thỏa điều kiện tiên quyết trong chương trình.', 'Catalog prerequisites are satisfied.');
      reasons.append(availability);
      if (course.is_retake) reasons.append(el('li', copy('Lần học trước chưa đạt (điểm F); đủ điều kiện để học lại ở kỳ tới.', 'Previous attempt did not pass (grade F); eligible to retake next term.')));
      if (course.result_pending) reasons.append(el('li', copy('Kết quả môn này còn chờ đối chiếu; chưa tính là đã hoàn thành.', 'This result still needs review; the course is not counted as completed.')));
      course.groups.filter(group => group.remaining_credits > 0).forEach(group => {
        const item = el('li');
        item.append(el('span', window.workspaceI18n.translate(group.name), 'source-profile-value'), document.createTextNode(`: ${copy('còn thiếu', 'remaining')} ${credits(group.remaining_credits)}`));
        reasons.append(item);
      });
      node.append(reasons);
    } else if (reasons.childElementCount) node.append(reasons);
    return node;
  }

  function matchesSearch(course) {
    return window.workspaceI18n.courseMatches(search, course.code, `${course.name} ${course.name_en || ''}`);
  }

  function visibleCourses(state) {
    return board?.courses?.[state]?.filter(course => course.counted_in_total !== false);
  }

  function searchResultCount() {
    return states.reduce((total, state) => total + (visibleCourses(state) || []).filter(matchesSearch).length, 0);
  }

  // Says what a click highlighted; hover and focus alone stay silent.
  function describePin(line, button, course, cards, courseLookup) {
    line.replaceChildren(); button.hidden = !course;
    line.parentElement.classList.toggle('is-pinned', Boolean(course));
    if (!course) return;
    const clauses = course.prerequisite_clauses || [];
    line.append(copy('Đang làm nổi môn tiên quyết của ', 'Highlighting the prerequisites of '),
      el('strong', courseTitle(course, course.code)), ': ', prerequisiteNames(clauses, courseLookup), '.');
    const absent = [...new Set(clauses.flat())].filter(code => !cards.has(code));
    if (absent.length) {
      line.append(` ${copy('Không hiện trên trang này', 'Not shown on this page')}: ${absent.map(code => courseTitle(courseLookup.get(code), code)).join(', ')}.`);
    }
  }

  const openGroups = new Set();
  function renderColumns(pinBar) {
    const folded = matchMedia('(max-width: 650px)').matches;
    const columns = el('div', undefined, 'course-status-columns');
    const courseLookup = courseLookupFor(board);
    states.forEach((state, index) => {
      const section = el('section', undefined, `course-status-column course-state-${state}`);
      const header = el('header');
      const heading = el('h3', titles()[index]);
      const courses = visibleCourses(state);
      heading.append(el('span', courses ? String(courses.length) : '—'));
      header.append(heading, el('p', subtitles()[index]));
      const list = el('div', undefined, 'course-status-list');
      const matching = (courses || []).filter(matchesSearch);
      matching.forEach(course => list.append(card(course, state, courseLookup)));
      if (!matching.length) {
        const pending = board?.blocking_reasons?.includes('source_incomplete')
          ? copy('Chưa phân loại: lần lấy bảng điểm chưa được xác minh đầy đủ.', 'Not classified: transcript collection is not verified complete.')
          : board?.blocking_reasons?.includes('catalog_unverified')
            ? copy('Chưa phân loại: khung chương trình chưa được xác minh.', 'Not classified: curriculum is not verified.')
          : board?.blocking_reasons?.includes('program_binding_unverified')
            ? reasonText('source_enrollment_unresolved')
          : board?.blocking_reasons?.includes('source_enrollment_unresolved')
            ? reasonText('source_enrollment_unresolved')
            : copy('Chờ dữ liệu học tập được xác minh', 'Awaiting verified academic data');
        list.append(el('p', !courses ? pending : copy('Không có môn phù hợp', 'No matching courses'), 'course-status-empty'));
      }
      if (folded) {
        // Phones start with the three counts; a search opens every group.
        const group = el('details'), summary = el('summary');
        group.open = Boolean(search) || openGroups.has(state);
        summary.addEventListener('click', () => openGroups[group.open ? 'delete' : 'add'](state));
        summary.append(header); group.append(summary, list); section.append(group);
      } else section.append(header, list);
      columns.append(section);
    });
    const cards = [...columns.querySelectorAll('.course-status-card')];
    const allCards = new Map(cards.map(item => [item.dataset.courseCode, item]));
    let pinned, highlighted = [];
    const pinLine = el('p'), unpin = el('button', copy('Bỏ chọn', 'Clear'), 'portal-button');
    pinLine.setAttribute('role', 'status'); unpin.type = 'button';
    pinBar.replaceChildren(pinLine, unpin);
    const highlight = active => {
      highlighted.forEach(item => item.classList.remove('is-prerequisite-highlight'));
      highlighted = (active?.dataset.prerequisiteCodes.split(' ') || [])
        .map(code => allCards.get(code)).filter(Boolean);
      highlighted.forEach(item => item.classList.add('is-prerequisite-highlight'));
    };
    const rows = new Map(states.flatMap(state => (visibleCourses(state) || []).map(course => [course.code, course])));
    const pin = item => {
      pinned?.setAttribute('aria-pressed', 'false');
      pinned = item;
      pinned?.setAttribute('aria-pressed', 'true');
      highlight(pinned);
      describePin(pinLine, unpin, rows.get(pinned?.dataset.courseCode), allCards, courseLookup);
    };
    pin(null);
    const clear = () => {
      const last = pinned;
      pin(null);
      last?.focus({preventScroll: true});
      highlight(null);
    };
    unpin.onclick = clear;
    pinBar.onkeydown = event => { if (event.key === 'Escape') clear(); };
    for (const item of cards) {
      if (!item.dataset.prerequisiteCodes) continue;
      item.addEventListener('pointerenter', () => highlight(item));
      item.addEventListener('pointerleave', () => highlight(pinned));
      item.addEventListener('focus', () => highlight(item));
      item.addEventListener('blur', () => highlight(pinned));
      item.addEventListener('click', () => {
        pin(pinned === item ? null : item);
        if (!highlighted.some(node => {
          const box = node.getBoundingClientRect();
          // A card in a folded group has a box too, but nobody can see it.
          return !node.closest('details:not([open])') && box.bottom > 0 && box.top < innerHeight;
        })) {
          highlighted[0]?.closest('details')?.setAttribute('open', '');
          highlighted[0]?.scrollIntoView({block: 'nearest', inline: 'nearest'});
        }
      });
      item.addEventListener('keydown', event => {
        if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); item.click(); }
        if (event.key === 'Escape') pin(null);
      });
    }
    return columns;
  }

  function animateColumns() {
    root.querySelectorAll('.course-status-column').forEach((column, index) => {
      const delay = index * 80;
      window.workspaceMotion?.reveal(column, 'lift', delay);
      window.workspaceMotion?.rollNumber(column.querySelector('header h3 span'), {delay});
    });
  }

  function renderProgressBreakdown(progress) {
    const sections = [
      {title: copy('Theo khối', 'By block'), items: progress?.blocks || []},
      {title: copy('Nhóm tín chỉ tự chọn', 'Elective credit groups'), items: progress?.choice_groups || []},
    ].filter(section => section.items.length);
    if (!sections.length) return null;

    const section = el('section', undefined, 'course-status-progress-breakdown');
    const heading = el('h3', copy('Tiến độ theo khối và nhóm tín chỉ', 'Progress by blocks and credit groups'));
    heading.id = 'course-status-progress-heading';
    section.setAttribute('aria-labelledby', heading.id);
    section.append(heading, el('p',
      copy('Các khối/nhóm có thể chồng lấp; không cộng các dòng này.',
        'Blocks and groups can overlap; do not add these rows together.'),
      'course-status-progress-note'), el('p',
      copy('Số tín chỉ ở đây chỉ tính môn đã hoàn thành, chưa tính môn đang học.',
        'These credits count completed courses only, not courses in progress.'),
      'course-status-progress-note'));
    const content = el('div', undefined, 'course-status-progress-sections');
    sections.forEach(group => {
      const groupSection = el('div');
      groupSection.append(el('h4', group.title));
      const list = el('ul');
      group.items.forEach(item => {
        const row = el('li');
        const earned = item.earned_credits || 0;
        const value = item.required_credits == null
          ? copy(`Đã đạt ${credits(earned)} · chưa xác định yêu cầu`, `${credits(earned)} earned · requirement unknown`)
          : copy(`${earned} / ${item.required_credits} TC · còn thiếu ${item.remaining_credits ?? Math.max(0, item.required_credits - earned)} TC`,
            `${earned} / ${item.required_credits} credits · ${item.remaining_credits ?? Math.max(0, item.required_credits - earned)} remaining`);
        row.append(el('span', item.name), el('span', value));
        list.append(row);
      });
      groupSection.append(list); content.append(groupSection);
    });
    section.append(content);
    return section;
  }

  function select(labelText, items, value, update, focusKey) {
    const label = el('label', labelText), input = el('select'); input.disabled = planBusy || loading || failed;
    input.dataset.courseStatusFocus = focusKey;
    input.setAttribute('aria-label', labelText);
    input.append(new Option(copy('Chưa chọn', 'Not selected'), ''));
    items.forEach(item => input.append(new Option(item.name, item.id)));
    input.value = value;
    input.addEventListener('change', () => { update(input.value); load(focusKey); });
    label.append(input); return label;
  }

  function placeRecovery() {
    if (!recovery) return;
    const focused = recovery.contains(document.activeElement) ? document.activeElement : null;
    const host = document.documentElement.dataset.view === 'tab-rules' ? root : planningRoot;
    if (recovery.parentElement === host) return;
    if (host === root) host.insertBefore(recovery, root.querySelector('.course-status-toolbar, .course-status-columns'));
    else host.prepend(recovery);
    focused?.focus({preventScroll: true});
  }

  function render() {
    saveDraft();
    root.replaceChildren(); root.setAttribute('aria-busy', String(loading));
    planningRoot.replaceChildren(); planningRoot.setAttribute('aria-busy', String(loading));
    root.append(el('h2', copy('Điều kiện học', 'Eligibility'), 'sr-only'));
    const refresh = el('button', copy('Cập nhật', 'Refresh'), 'portal-button'); refresh.type = 'button'; refresh.disabled = !source || loading || planBusy;
    refresh.dataset.courseStatusFocus = 'refresh';
    refresh.addEventListener('click', () => load('refresh'));
    const displayable = Boolean(board?.courses);
    recovery = source && board && !loading && !failed && !displayable
      ? el('section', undefined, 'course-status-recovery') : null;
    const ready = !failed && (board?.status === 'ready' || (board?.status === 'partial' && board.can_plan));
    if (!displayable || loading || failed || board?.preview_only) {
      const status = el('p', !source ? copy('Đăng nhập VNU trong Hồ sơ của tôi để xem các môn học.', 'Sign in with VNU in My profile to view your courses.')
        : loading ? copy('Đang đối chiếu điều kiện học…', 'Checking your course requirements…')
        : failed ? copy('Chưa tải được kết quả. Vui lòng thử cập nhật lại.', 'Results could not be loaded. Please try refreshing.')
        : !displayable ? copy('Chưa đủ dữ liệu để phân loại môn học. Hãy cập nhật thông tin từ cổng đào tạo.', 'More source data is needed to classify courses. Update your portal profile.')
        : copy('Bản xem trước từ dữ liệu chương trình chưa xác minh.', 'Preview based on unverified curriculum data.'), 'course-status-note');
      status.setAttribute('role', 'status'); root.append(status);
    }
    if (!ready || loading || failed || board?.status === 'partial') {
      const notice = el('div', undefined, 'course-status-notice'); notice.setAttribute('role', 'status');
      notice.append(el('p', !source ? copy('Đăng nhập VNU để kiểm tra dữ liệu học tập của bạn.', 'Sign in with VNU to check your academic data.') : loading ? copy('Đang đối chiếu điều kiện học…', 'Checking your course requirements…') : failed ? copy('Chưa tải được kết quả. Vui lòng thử cập nhật lại.', 'Results could not be loaded. Please try refreshing.') : board?.preview_only ? copy('Đây là bản xem trước theo bảng điểm và khung hiện có. Thông tin khung hoặc môn học chưa xác minh nên chưa thể lập kế hoạch.', 'This preview uses the current transcript and curriculum data. Unverified curriculum or course details prevent planning.') : board?.status === 'partial' ? copy('Đã phân loại phần dữ liệu đối chiếu được. Chỉ hiển thị môn tính tín chỉ tích lũy; kết quả chưa rõ không được tính là đã hoàn thành.', 'Reviewed results are shown. Only courses counting toward earned credits are shown; unresolved results do not count as completed.') : copy('Chưa đủ dữ liệu để phân loại chính xác các môn của bạn.', 'More verified data is needed to classify your courses.')));
      if (source && !loading) {
        const reasons = board?.blocking_reasons || [...(source.snapshot?.completeness !== 'complete' ? ['source_incomplete'] : [])];
        const list = el('ul'); [...new Set(reasons.map(reasonText))].forEach(text => list.append(el('li', text))); notice.append(list);
        if (board?.collection_status?.completeness !== 'complete' && reasons.includes('source_incomplete')) {
          const collection = board?.latest_collection || source.latest_collection || board?.collection_status, proof = collection?.evidence;
          if (!proof) notice.append(el('p', copy('Vào Hồ sơ của tôi → Cập nhật hồ sơ và bảng điểm để bộ đọc mới kiểm tra toàn bộ bảng điểm.', 'Open My profile → Update profile and transcript so the updated connector can check the full transcript.')));
          else {
            window.workspaceI18n.collectionReviewMessages(collection).forEach(message => notice.append(el('p', message)));
          }
        }
      }
      if (source && (board?.blocking_reasons || []).includes('source_incomplete')) {
        const sync = el('button', copy('Cập nhật bảng điểm VNU', 'Update VNU transcript'), 'portal-button'); sync.type = 'button';
        sync.addEventListener('click', () => {
          window.workspaceNavigate('portal-dialog');
          document.dispatchEvent(new Event('workspace:portal-begin-sync'));
        });
        notice.append(sync);
      }
      (recovery || planningRoot).append(notice);
    }
    if (board?.review_items?.length) {
      const review = el('details', undefined, 'course-review-items');
      review.append(el('summary', `${board.review_items.length} ${copy('mã môn cần đối chiếu thêm', 'course codes need further review')}`));
      const list = el('ul');
      const descriptions = {
        source_catalog_credit_conflict: copy('Tín chỉ nguồn khác khung chương trình.', 'Source credits differ from the curriculum.'),
        unsupported_or_missing_grade: copy('Điểm đang thiếu/chờ hoặc ký hiệu chưa được hỗ trợ.', 'A grade is missing/pending or its label is unsupported.'),
        source_grade_conflict: copy('Các cột điểm chưa nhất quán với quy chế.', 'The source grade columns do not agree with the policy.'),
        retake_policy_unresolved: copy('Lần học lại cần được đối chiếu thêm theo quy chế.', 'The repeated attempt needs further policy review.'),
        retake_term_unresolved: copy('Chưa xác định được thứ tự học kỳ của các lần học.', 'The terms of repeated attempts cannot be ordered unambiguously.'),
        exact_mapping_unresolved: copy('Mã nguồn chưa có trong khung; không tự gộp mã hoặc bỏ hậu tố.', 'The code is outside this curriculum; codes are not automatically merged or stripped.')
      };
      board.review_items.forEach(item => list.append(el('li', `${item.code}: ${descriptions[item.reason] || copy('Kết quả cần đối chiếu thêm.', 'This result needs further review.')}`)));
      review.append(list); planningRoot.append(review);
    }
    const selections = board?.selections;
    const toolbar = el('div', undefined, 'course-status-toolbar');
    const planningToolbar = el('form', undefined, 'course-status-toolbar');
    if (selections?.track_required) planningToolbar.append(select(copy('Hướng chuyên ngành', 'Study track'), selections.tracks, track, value => { track = value; path = ''; planDirty = true; }, 'track'));
    if (selections?.path_required) planningToolbar.append(select(copy('Nhánh tốt nghiệp', 'Graduation path'), selections.paths.filter(item => !track || !item.allowed_track_ids.length || item.allowed_track_ids.includes(track)), path, value => { path = value; planDirty = true; }, 'path'));
    const budgetLabel = el('label', copy('Tín chỉ kỳ tới', 'Next-term credit budget'));
    const budgetInput = el('input'); budgetInput.type = 'number'; budgetInput.disabled = planBusy; budgetInput.min = '1'; budgetInput.max = '30'; budgetInput.step = '1'; budgetInput.value = budget; budgetInput.id = 'course-credit-budget'; budgetInput.disabled = !ready || loading || planBusy;
    budgetLabel.append(budgetInput);
    const apply = el('button', copy('Áp dụng', 'Apply'), 'portal-button'); apply.type = 'submit'; apply.disabled = !ready || loading || planBusy;
    apply.dataset.courseStatusFocus = 'budget';
    planningToolbar.addEventListener('submit', event => { event.preventDefault(); if (!planningToolbar.reportValidity()) return; const asked = Number(budgetInput.value), edited = asked !== budget; budget = asked; planDirty = true;
      // An untouched budget is this panel's default, not a choice.
      document.dispatchEvent(new CustomEvent('workspace:planning-applied', {detail: {credits: edited ? budget : null, trackId: track, pathId: path}}));
      load('budget'); });
    const searchLabel = el('label', copy('Tìm môn học', 'Find a course'), 'course-status-search');
    const searchInput = el('input'); searchInput.type = 'search'; searchInput.value = search; searchInput.placeholder = copy('Mã hoặc tên môn học', 'Course code or name'); searchInput.disabled = !displayable;
    const searchResults = el('p', '', 'course-status-search-results');
    searchResults.setAttribute('role', 'status'); searchResults.setAttribute('aria-live', 'polite');
    searchResults.setAttribute('aria-atomic', 'true');
    const pinBar = el('div', undefined, 'course-pin-bar');
    searchInput.addEventListener('input', () => {
      search = searchInput.value; saveDraft();
      const count = searchResultCount();
      searchResults.textContent = search
        ? count ? copy(`Có ${count} môn phù hợp.`, `${count} matching courses.`)
          : copy('Không có môn phù hợp.', 'No courses match this search.')
        : copy(`Đã xóa tìm kiếm. Hiện ${count} môn.`, `Search cleared. Showing ${count} courses.`);
      const animateSearch = window.workspaceMotion?.captureList(root, '.course-status-card', {exit: true, enter: true});
      root.querySelector('.course-status-columns').replaceWith(renderColumns(root.querySelector('.course-pin-bar')));
      animateSearch?.();
    });
    searchLabel.append(searchInput); toolbar.append(searchLabel, refresh); root.append(toolbar, searchResults);
    const outcome = refreshText();
    if (outcome) root.append(el('p', outcome, 'course-status-updated'));
    if (announcer.textContent !== outcome) announcer.textContent = outcome;
    planningToolbar.append(budgetLabel, apply); planningRoot.append(planningToolbar);
    if (displayable && !loading) {
      const summary = el('div', undefined, 'course-status-summary');
      const progress = board.progress.total;
      const done = el('div'); done.append(el('p', board.preview_only ? copy('Tín chỉ tạm tính theo dữ liệu chưa xác minh', 'Estimated credits from unverified data') : board.progress_is_lower_bound ? copy('Tín chỉ đạt đã đối chiếu (tối thiểu)', 'Reviewed earned credits (minimum)') : copy('Tín chỉ tích lũy trong chương trình', 'Earned program credits')), el('strong', `${progress.earned_credits} / ${progress.required_credits} ${copy('TC', 'credits')}`));
      const bar = el('progress'); bar.max = progress.required_credits; bar.value = Math.min(progress.earned_credits, bar.max); bar.setAttribute('aria-label', copy('Tiến độ tín chỉ', 'Credit progress')); done.append(bar, el('p', `${copy('Còn thiếu', 'Remaining')}: ${credits(progress.remaining_credits)}`));
      const unopened = !board.preview_only && !activePlan && !chosen.size;
      const plan = el('div'); plan.append(el('p', board.preview_only ? copy('Kế hoạch kỳ tới đang tạm dừng', 'Next-term planning is paused') : copy('Kế hoạch kỳ tới của bạn', 'Your next-term plan')), el('strong', unopened ? copy('Chưa mở phương án nào', 'No plan open') : `${planCredits()} / ${credits(budget)}`), el('p', board.preview_only ? copy('Mở lại kế hoạch sau khi khung và thông tin môn học được xác minh.', 'Planning will resume after the curriculum and course details are verified.') : unopened ? (savedPlans.length ? copy('Chọn một phương án đã lưu bên dưới để xem hoặc sửa.', 'Pick a saved plan below to view or edit it.') : copy('Bạn chưa lưu phương án nào.', 'You have no saved plans yet.')) : copy('Tự động chọn từ các môn đã đủ tiên quyết: ưu tiên môn học lại (điểm F), môn bắt buộc/nhóm tín chỉ còn thiếu và mức phù hợp mục tiêu quanh ngưỡng tín chỉ đã chọn. Có thể bỏ bớt môn bên dưới.', 'Built from prerequisite-eligible courses: prioritizes F-grade retakes, remaining required or elective-group credits, and goal fit within your credit budget. Remove courses below if needed.')));
      summary.append(done, plan); planningRoot.append(summary);
      const breakdown = renderProgressBreakdown(board.progress);
      if (breakdown) planningRoot.append(breakdown);
    }
    if (source) planningRoot.append(renderSavedPlans(ready));
    const error = el('p', planError, 'course-plan-error'); error.setAttribute('role', 'status'); planningRoot.append(error);
    root.append(pinBar);
    pinBar.before(renderColumns(pinBar));
    root.append(el('p', board?.preview_only ? copy('Màu trong bản xem trước phản ánh dữ liệu hiện có, chưa xác nhận điều kiện học chính thức. Không dùng kết quả này để đăng ký môn; hãy xác nhận khung và quy định với nhà trường.', 'Preview colors reflect the available data and do not confirm official eligibility. Do not use this result to register; confirm the curriculum and rules with the university.') : copy('Màu vàng gồm môn đủ điều kiện và môn học vượt. Riêng môn thực tập phải qua môn tiên quyết trước. Chưa xác nhận lịch mở lớp.', 'Yellow includes ready courses and courses you can take ahead. Only internships require passing prerequisites first. Course offerings are not confirmed.'), 'course-status-note'));
    placeRecovery();
    document.dispatchEvent(new CustomEvent('workspace:planning-state', {detail: planningSnapshot()}));
  }

  // What the page shows; revision marks and collection times differ without the data differing.
  const shownData = value => JSON.stringify(value && [value.status, value.can_plan, value.preview_only,
    value.progress_is_lower_bound, value.blocking_reasons, value.selections, value.courses, value.progress,
    value.plan, value.review_items, value.prerequisite_courses, value.collection_status?.completeness]);

  function refreshText() {
    if (!refreshed) return '';
    const time = [refreshed.at.getHours(), refreshed.at.getMinutes()].map(part => String(part).padStart(2, '0')).join(':');
    return refreshed.changed
      ? copy(`Đã cập nhật lúc ${time}, dữ liệu đã thay đổi.`, `Updated at ${time}, the data has changed.`)
      : copy(`Đã cập nhật lúc ${time}, không có thay đổi.`, `Updated at ${time}, no changes.`);
  }

  async function load(focusKey = null, before = focusKey === 'refresh' ? shownData(board) : null) {
    if (!source) return;
    refreshed = null;
    // A later load may replace this one; the control the student used still gets the focus back.
    if (focusKey) focusAfterLoad = focusKey;
    const current = ++sequence; controller?.abort(); controller = new AbortController();
    const loadController = controller;
    const timeout = setTimeout(() => loadController.abort(), LOAD_TIMEOUT_MS);
    loading = true; failed = false; planError = ''; render();
    const params = new URLSearchParams({max_credits: String(budget)});
    if (track) params.set('selected_track_id', track);
    if (path) params.set('selected_graduation_path_id', path);
    try {
      const response = await fetch(`/me/course-status?${params}`, {credentials: 'same-origin', cache: 'no-store', signal: loadController.signal});
      if (current !== sequence) return;
      if (response.status === 401) { failed = true; board = null; document.dispatchEvent(new Event('workspace:session-expired')); return; }
      if (response.status === 422 && (track || path)) {
        track = ''; path = ''; planDirty = true;
        planMessage = copy('Hướng/nhánh cũ không còn phù hợp. Chọn lại theo chương trình hiện tại.', 'The old track/path is unavailable. Select from your current curriculum.');
        return load(focusKey, before);
      }
      if (!response.ok) throw new Error('course_status_unavailable');
      const result = await response.json();
      if (current !== sequence) return;
      board = result;
      if (before !== null) refreshed = {at: new Date(), changed: shownData(result) !== before};
      if (!activePlan && !planDirty && !pageConfigured && !restoringDraft) {
        studying = []; chosen = new Set(result.plan?.course_codes || []);
      }
      restoringDraft = false;
      if (planCredits() > budget) planError = copy('Các môn đang chọn vượt ngân sách mới. Bỏ bớt môn hoặc tăng tín chỉ trước khi lưu.', 'Your selected courses exceed the new budget. Remove courses or increase the budget before saving.');
    } catch { if (current === sequence) failed = true; }
    finally {
      clearTimeout(timeout);
      if (current === sequence) {
        loading = false; render();
        if (board && !failed) animateColumns();
        // render() may have started the next load; that one gives the focus back.
        const wanted = current === sequence ? focusAfterLoad : null;
        if (wanted) {
          focusAfterLoad = null;
          const focusTarget = [...root.querySelectorAll('[data-course-status-focus]'), ...planningRoot.querySelectorAll('[data-course-status-focus]')]
            .find(element => element.dataset.courseStatusFocus === wanted);
          focusTarget?.focus();
        }
      }
    }
  }
  document.addEventListener('workspace:portal-data', event => {
    const next = event.detail;
    // A profile read/visibility event is not a new academic source.
    const nextKey = next ? JSON.stringify([sessionIdentity(), next.snapshot, next.profile]) : '';
    if (next && source && nextKey === sourceKey) { source = next; return; }
    const sameSession = Boolean(next && source && sourceOwner === sessionIdentity());
    if (source) saveDraft();
    if (!next && (source || !sessionIdentity())) clearDraft();
    ++sequence; ++planOwnerEpoch; ++plansSequence; focusAfterLoad = null;
    controller?.abort(); source = next; sourceKey = nextKey; sourceOwner = next ? sessionIdentity() : null; board = null;
    // True from here so no snapshot reads "plans loaded" before fetchPlans() below starts.
    savedPlans = []; planBusy = false; plansLoading = Boolean(source); planError = '';
    loading = false; failed = false; refreshed = null;
    if (!sameSession) {
      activePlan = null; chosen.clear(); studying = []; track = ''; path = ''; search = ''; budget = 20;
      planTitle = ''; planMessage = ''; planDirty = false; pageConfigured = false; restoringDraft = false;
      resetPlanTerm();
      if (source) restoreDraft();
    } else {
      planMessage = copy('Dữ liệu VNU đã đổi. Bản nháp được giữ; kiểm tra lại các môn trước khi lưu.', 'VNU data changed. Your draft is retained; review the courses before saving.');
      restoringDraft = true;
    }
    render();
    if (source) fetchPlans();
    // In English the transcript also needs the board, for the course names.
    if (source && (window.workspaceI18n.language === 'en' || ['tab-rules', 'tab-recommend'].includes(document.documentElement.dataset.view))) load();
  });
  document.addEventListener('workspace:portal-status', event => {
    const changed = !source && portalRead !== event.detail;
    portalRead = event.detail;
    if (changed) render();
  });
  document.addEventListener('workspace:navigate', event => {
    placeRecovery();
    if (event.detail === 'tab-rules' && board && !loading) animateColumns();
    if (['tab-rules', 'tab-recommend'].includes(event.detail) && source && !board && !loading) load();
  });
  document.addEventListener('workspace:course-mode', event => { if (event.detail === 'personal' && source && !board && !loading) load(); });
  document.addEventListener('workspace:language-change', () => {
    render();
    if (window.workspaceI18n.language === 'en' && source && !board && !loading) load();
  });
  document.addEventListener('workspace:plans-changed', () => { if (source) fetchPlans(); });
  window.workspacePlanning = {
    snapshot: planningSnapshot,
    async configure({credits = budget, trackId = track, pathId = path, ownList = false} = {}) {
      if (!source || !Number.isInteger(credits) || credits < 1 || credits > 30) throw new Error('planning_source_required');
      // A page with a list of its own does not want this panel's automatic one beside it.
      const cleared = ownList && !activePlan && !planDirty && !restoringDraft && chosen.size > 0;
      if (cleared) { chosen = new Set(); studying = []; }
      if (ownList) pageConfigured = true;
      if (budget !== credits || track !== trackId || path !== pathId || !board || failed) {
        budget = credits; track = trackId || ''; path = pathId || ''; pageConfigured = true;
        await load();
      } else if (cleared) render();
      return planningSnapshot();
    },
    useDraft({codes, title, year, semester, inProgress = []}) {
      if (!source || !board || loading || !Array.isArray(codes)) return false;
      const valid = reachablePlanCodes(board, codes, inProgress);
      if (codes.some(code => !valid.has(code))) return false;
      activePlan = null; studying = [...inProgress]; chosen = new Set(codes); planTitle = title.slice(0, 100);
      planYear = year; planSemester = semester; planDirty = true; render();
      return true;
    },
  };
  render();
})();
