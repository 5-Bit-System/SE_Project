const svg = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="8" y="6" width="8" height="13" rx="4"/><path d="M10 6 8 3m6 3 2-3M12 10v9M4 8l4 3m-4 3h4m-4 5 4-2m12-9-4 3m4 3h-4m4 5-4-2"/></svg>';
const states = ['new', 'working', 'done'];
const views = ['dashboard', 'profile', 'gpa', 'rules', 'recommend', 'lookup', 'other'];
const limit = 5 * 1024 * 1024;
const css = new URL('./beta-feedback.css', import.meta.url);
const vi = {
  title:'Báo lỗi beta', subtitle:'Báo cáo từ toàn hệ thống', report:'Gửi báo cáo',
  introduction:'Gặp lỗi khi dùng Sổ học tập? Gửi mô tả và ảnh cho admin để nhóm kiểm tra.',
  page:'Trang gặp lỗi', description:'Mô tả lỗi', placeholder:'Bạn đã thao tác gì và lỗi xảy ra như thế nào?',
  required:'Hãy nhập mô tả lỗi.',
  files:'Ảnh đính kèm', choose:'Thêm ảnh', drop:'Chọn, kéo thả hoặc dán ảnh vào đây',
  limits:'Tối đa 3 ảnh PNG, JPG hoặc WebP, 5 MB mỗi ảnh.',
  privacy:'Vui lòng che mật khẩu, mã sinh viên và thông tin riêng tư trong ảnh.',
  cancel:'Hủy', close:'Đóng', sent:'Đã gửi báo cáo', sending:'Đang gửi…',
  error:'Chưa thực hiện được. Vui lòng thử lại.', invalid:'Chỉ chọn tối đa 3 ảnh hợp lệ, mỗi ảnh không quá 5 MB.',
  imageError:'Không đọc được ảnh này. Hãy chọn một ảnh PNG, JPG hoặc WebP khác.',
  busy:'Bạn gửi quá nhanh hoặc hệ thống đang bận. Vui lòng thử lại sau.',
  expired:'Phiên đã hết hạn. Hãy đăng nhập lại.',
  list:'Danh sách báo cáo', search:'Tìm theo mã hoặc nội dung', allStatus:'Tất cả trạng thái', allPages:'Tất cả trang',
  empty:'Không có báo cáo phù hợp.', select:'Chọn một báo cáo để xem chi tiết.', detail:'Chi tiết báo cáo',
  body:'Mô tả báo cáo', status:'Trạng thái', view:'Xem ảnh', none:'Không có ảnh đính kèm.',
  prev:'Trang trước', next:'Trang sau', loading:'Đang tải…', retry:'Thử lại',
  saved:'Đã lưu trạng thái.', remove:'Bỏ ảnh',
  new:'Mới', working:'Đang xử lý', done:'Đã xong',
  dashboard:'Dashboard', profile:'Hồ sơ học tập', gpa:'Lập kế hoạch GPA', rules:'Điều kiện học',
  recommend:'Gợi ý kỳ tới', lookup:'Tra cứu thông tin', other:'Trang khác',
};
const en = {
  title:'Beta feedback', subtitle:'Reports from across the system', report:'Send report',
  introduction:'Found a problem in Study Notebook? Send the details and screenshots to an administrator.',
  page:'Affected page', description:'Describe the problem', placeholder:'What did you do, and what went wrong?',
  required:'Please describe the problem.',
  files:'Attachments', choose:'Add images', drop:'Choose, drag and drop, or paste images here',
  limits:'Up to 3 PNG, JPEG, or WebP images, 5 MB each.',
  privacy:'Please hide passwords, student IDs, and other personal details in screenshots.',
  cancel:'Cancel', close:'Close', sent:'Report sent', sending:'Sending…', error:'Something went wrong. Please try again.',
  invalid:'Choose up to 3 supported images, 5 MB or less each.',
  imageError:'This image could not be read. Try another PNG, JPEG, or WebP.',
  busy:'Too many requests or the service is busy. Please try again later.',
  expired:'Your session has expired. Please sign in again.',
  list:'Reports', search:'Search by ID or description', allStatus:'All statuses', allPages:'All pages',
  empty:'No matching reports.', select:'Select a report to see details.', detail:'Report details',
  body:'Description', status:'Status', view:'View image', none:'No attached images.',
  prev:'Previous', next:'Next', loading:'Loading…', retry:'Retry', saved:'Status updated.', remove:'Remove image',
  new:'New', working:'In progress', done:'Resolved',
  dashboard:'Dashboard', profile:'Study profile', gpa:'GPA planner', rules:'Eligibility',
  recommend:'Next term', lookup:'Information lookup', other:'Other page',
};
const copy = options => options.lang === 'en' ? en : vi;
const ref = id => '#BL-' + String(id).padStart(3, '0');
const el = (tag, className, value) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (value !== undefined) node.textContent = value;
  return node;
};
const btn = (name, className = 'beta-secondary') => {
  const node = el('button', className, name);
  node.type = 'button';
  return node;
};
function ensureCss() {
  if (document.getElementById('beta-feedback-css')) return;
  const link = el('link');
  link.id = 'beta-feedback-css';
  link.rel = 'stylesheet';
  link.href = css.href;
  document.head.append(link);
}
function focusAfterClose(dialog, getOpener) {
  dialog.addEventListener('close', () => getOpener()?.focus());
}
function dismissButton(t, handler) {
  const b = btn('×', 'beta-close');
  b.setAttribute('aria-label', t.close);
  b.addEventListener('click', handler);
  return b;
}
async function api(options, path, {method = 'GET', body, signal, image = false} = {}) {
  const headers = {};
  if (method !== 'GET') headers['X-CSRF-Token'] = options.csrf?.() || '';
  if (body) headers['Content-Type'] = 'application/json';
  const response = await fetch((options.base || '') + path, {
    credentials:'include', cache:'no-store', method, headers, signal,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!response.ok) {
    const error = new Error((await response.json().catch(() => ({}))).detail || 'feedback_error');
    error.status = response.status;
    throw error;
  }
  return image ? response.blob() : response.json();
}
function message(t, error) {
  if (error.status === 401 || error.message === 'csrf_rejected') return t.expired;
  if (error.status === 429) return t.busy;
  if (error.message === 'feedback_invalid_image') return t.imageError;
  if (error.status === 413) return t.invalid;
  return t.error;
}
function encode(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(',')[1]);
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });
}
function pageFromView() {
  const raw = document.documentElement.dataset.view || location.hash.slice(1);
  if (raw === 'portal-dialog') return 'profile';
  const page = raw.replace(/^tab-/, '').split('/')[0];
  return views.includes(page) ? page : 'other';
}

export function mountBetaStudent(host, options) {
  ensureCss();
  const t = copy(options);
  const scope = new AbortController();
  let images = [], busy = false, page = 'other';
  const launch = btn('', 'beta-launch');
  launch.hidden = true;
  launch.innerHTML = svg;
  launch.title = t.title;
  launch.setAttribute('aria-label', t.title);
  const dialog = el('dialog', 'beta-dialog beta-surface');
  dialog.setAttribute('aria-labelledby', 'beta-report-title');
  const header = el('header', 'beta-modal-head');
  const icon = el('span', 'beta-mark');
  icon.innerHTML = svg;
  const title = el('h2', '', t.title);
  title.id = 'beta-report-title';
  const heading = el('div');
  heading.append(title, el('p', '', t.introduction));
  const close = dismissButton(t, () => dialog.close());
  header.append(icon, heading, close);
  const form = el('form', 'beta-form');
  const context = el('p', 'beta-context');
  const label = el('label', 'beta-field', t.description);
  const input = el('textarea');
  input.required = true;
  input.maxLength = 3000;
  input.rows = 4;
  input.placeholder = t.placeholder;
  label.append(input);
  const upload = el('div', 'beta-upload');
  const picker = el('input');
  picker.type = 'file';
  picker.accept = 'image/png,image/jpeg,image/webp';
  picker.multiple = true;
  picker.hidden = true;
  const attachments = el('div', 'beta-attachment-title', t.files);
  const choose = btn(t.choose);
  choose.addEventListener('click', () => picker.click());
  upload.append(choose, el('span', '', t.drop), picker);
  const thumbs = el('div', 'beta-picked');
  const note = el('p', 'beta-note', t.limits + ' ' + t.privacy);
  const status = el('p', 'beta-message');
  status.setAttribute('role', 'status');
  const footer = el('div', 'beta-actions');
  const cancel = btn(t.cancel);
  cancel.addEventListener('click', () => dialog.close());
  const send = btn(t.report, 'beta-primary');
  send.type = 'submit';
  footer.append(cancel, send);
  form.append(context, label, attachments, upload, thumbs, note, status, footer);
  dialog.append(header, form);
  host.append(dialog);
  // On phones the button joins the header row, so it can never cover its neighbours. React has no such row.
  const phone = matchMedia('(max-width: 800px), (max-width: 1000px) and (max-height: 540px)'), menu = document.getElementById('system-menu-toggle');
  const placeLaunch = () => phone.matches && menu ? menu.before(launch) : host.append(launch);
  phone.addEventListener('change', placeLaunch, {signal: scope.signal});
  placeLaunch();
  focusAfterClose(dialog, () => launch);
  function renderThumbs() {
    thumbs.replaceChildren();
    images.forEach((entry, i) => {
      const card = el('div', 'beta-picked-card');
      const img = el('img');
      img.alt = entry.file.name;
      img.src = entry.url;
      const del = btn('×', 'beta-remove');
      del.disabled = busy;
      del.setAttribute('aria-label', t.remove + ' ' + (i + 1));
      del.addEventListener('click', () => {
        images.splice(i, 1);
        URL.revokeObjectURL(entry.url);
        renderThumbs();
      });
      card.append(img, del);
      thumbs.append(card);
    });
  }
  function clear() {
    images.forEach(entry => URL.revokeObjectURL(entry.url));
    images = [];
    form.reset();
    renderThumbs();
  }
  function add(files) {
    if (busy || !files.length) return;
    if (files.length + images.length > 3 || files.some(file =>
      file.size <= 0 || file.size > limit || !['image/png','image/jpeg','image/webp'].includes(file.type))) {
      status.textContent = t.invalid;
      return;
    }
    images.push(...files.map(file => ({file, url:URL.createObjectURL(file)})));
    status.textContent = '';
    renderThumbs();
  }
  picker.addEventListener('change', () => { add([...picker.files]); picker.value = ''; });
  upload.addEventListener('dragover', e => e.preventDefault());
  upload.addEventListener('drop', e => { e.preventDefault(); add([...e.dataTransfer.files]); });
  dialog.addEventListener('paste', e => {
    const files = [...e.clipboardData.files];
    if (files.length) { e.preventDefault(); add(files); }
  });
  // The blank-description message is answered once there is text, or once the form is closed.
  const clearRequired = () => { if (status.textContent === t.required) status.textContent = ''; };
  input.addEventListener('input', () => { if (input.value.trim()) clearRequired(); });
  dialog.addEventListener('close', clearRequired);
  let confirmation = false;
  launch.addEventListener('click', () => {
    if (confirmation) {
      confirmation = false;
      status.textContent = '';
      form.classList.remove('beta-submitted');
    }
    page = options.page?.() || pageFromView();
    context.textContent = t.page + ': ' + t[page];
    dialog.showModal();
    input.focus();
  });
  dialog.addEventListener('cancel', event => { if (busy) event.preventDefault(); });
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (busy || confirmation) return;
    const description = input.value.trim();
    if (!description) { status.textContent = t.required; input.focus(); return; }
    busy = true;
    close.disabled = cancel.disabled = send.disabled = choose.disabled = input.disabled = true;
    renderThumbs();
    status.textContent = t.sending;
    try {
      const result = await api(options, '/me/beta-feedback', {signal:scope.signal, method:'POST',
        body:{description, page, images:await Promise.all(images.map(entry => encode(entry.file)))},
      });
      clear();
      confirmation = true;
      form.classList.add('beta-submitted');
      status.textContent = t.sent + ' ' + ref(result.id);
      close.focus();
    } catch (error) {
      if (!scope.signal.aborted) status.textContent = message(t, error);
    } finally {
      busy = false;
      close.disabled = cancel.disabled = send.disabled = choose.disabled = input.disabled = false;
      renderThumbs();
      if (confirmation) close.focus();
    }
  });
  void api(options, '/me/beta-feedback/config', {signal:scope.signal}).then(value => {
    if (!scope.signal.aborted) launch.hidden = !value.enabled;
  }).catch(() => {});
  return () => { scope.abort(); clear(); if (dialog.open) dialog.close(); launch.remove(); dialog.remove(); };
}

export function mountBetaAdmin(host, options) {
  ensureCss();
  const t = copy(options);
  const wrapper = el('section', 'beta-surface beta-admin');
  const heading = el('header', 'beta-admin-heading');
  heading.append(el('h2', '', t.title), el('p', '', t.subtitle));
  const grid = el('div', 'beta-grid');
  const inbox = el('section', 'beta-card beta-inbox');
  const inboxTitle = el('h3', '', t.list);
  const filters = el('div', 'beta-filters');
  const search = el('input');
  search.type = 'search';
  search.maxLength = 100;
  search.placeholder = t.search;
  search.setAttribute('aria-label', t.search);
  function select(values, empty) {
    const input = el('select');
    input.setAttribute('aria-label', empty);
    for (const key of ['', ...values]) {
      if (!key && !empty) continue;
      const option = el('option', '', key ? t[key] : empty);
      option.value = key;
      input.append(option);
    }
    return input;
  }
  const stateFilter = select(states, t.allStatus);
  const pageFilter = select(views, t.allPages);
  filters.append(search, stateFilter, pageFilter);
  const cards = el('div', 'beta-report-items');
  const navigation = el('div', 'beta-paging');
  const previous = btn(t.prev);
  const next = btn(t.next);
  navigation.append(previous, next);
  const details = el('section', 'beta-card beta-detail', t.loading);
  inbox.append(inboxTitle, filters, cards, navigation);
  grid.append(inbox, details);
  wrapper.append(heading, grid);
  host.append(wrapper);
  const scope = new AbortController();
  let listRequest, detailRequest, debounce, selected, rows = [], hasMore = false, offset = 0;
  let urls = [], viewer, viewerOpener;
  function releaseDetail() {
    detailRequest?.abort();
    if (viewer?.open) viewer.close();
    viewer?.remove();
    viewer = undefined;
    urls.forEach(url => URL.revokeObjectURL(url));
    urls = [];
  }
  function format(value) {
    return new Intl.DateTimeFormat(options.lang === 'en' ? 'en-GB' : 'vi-VN',
      {dateStyle:'short', timeStyle:'short'}).format(new Date(value));
  }
  function errorPanel(node, error, retry) {
    const refresh = btn(t.retry);
    refresh.addEventListener('click', retry);
    node.replaceChildren(el('p', 'beta-note', message(t, error)), refresh);
  }
  function renderRows() {
    inboxTitle.textContent = t.list + ' (' + rows.length + (hasMore ? '+' : '') + ')';
    cards.replaceChildren();
    if (!rows.length) cards.append(el('p', 'beta-note', t.empty));
    for (const row of rows) {
      const card = btn('', 'beta-report');
      card.setAttribute('aria-pressed', String(row.id === selected));
      const top = el('div', 'beta-report-top');
      const badge = el('span', 'beta-badge', t[row.status]);
      badge.dataset.status = row.status;
      top.append(el('strong', '', ref(row.id)), badge);
      card.append(top, el('p', 'beta-preview', row.preview),
        el('small', '', t[row.page] + ' · ' + row.image_count + (options.lang === 'en' ? ' image(s)' : ' ảnh')
          + ' · ' + format(row.created_at)));
      card.addEventListener('click', () => {
        openDetail(row.id);
        cards.querySelector('[aria-pressed="true"]')?.focus();
      });
      cards.append(card);
    }
    previous.disabled = offset === 0;
    next.disabled = !hasMore;
  }
  async function load(preserve = false) {
    listRequest?.abort();
    const request = listRequest = new AbortController();
    if (!preserve) cards.replaceChildren(el('p', 'beta-note', t.loading));
    const query = new URLSearchParams({q:search.value.trim(), status:stateFilter.value,
      page:pageFilter.value, offset:String(offset)});
    try {
      const result = await api(options, '/admin/beta-feedback?' + query, {signal:request.signal});
      if (request.signal.aborted || scope.signal.aborted) return;
      rows = result.reports;
      hasMore = result.has_more;
      const retain = rows.some(row => row.id === selected);
      if (!retain && rows.length && !preserve) void openDetail(rows[0].id);
      else if (!retain && !preserve) { selected = undefined; releaseDetail(); details.textContent = t.select; }
      renderRows();
    } catch (error) {
      if (!request.signal.aborted && !scope.signal.aborted) errorPanel(cards, error, () => load(preserve));
    }
  }
  function openViewer(url, description, opener) {
    viewer?.remove();
    viewerOpener = opener;
    viewer = el('dialog', 'beta-viewer beta-surface');
    viewer.setAttribute('aria-label', description);
    const img = el('img');
    img.src = url;
    img.alt = description;
    viewer.append(dismissButton(t, () => viewer.close()), img);
    focusAfterClose(viewer, () => viewerOpener);
    wrapper.append(viewer);
    viewer.showModal();
  }
  async function openDetail(id) {
    releaseDetail();
    selected = id;
    renderRows();
    details.textContent = t.loading;
    const request = detailRequest = new AbortController();
    const path = '/admin/beta-feedback/' + id;
    try {
      const report = await api(options, path, {signal:request.signal});
      if (request.signal.aborted) return;
      const bar = el('h3', 'beta-detail-bar', t.detail + ' ' + ref(report.id));
      const body = el('div', 'beta-detail-body');
      const title = el('div', 'beta-report-top beta-detail-top');
      const input = select(states, '');
      input.setAttribute('aria-label', t.status);
      input.value = report.status;
      input.dataset.status = report.status;
      const label = el('label', 'beta-state-field', t.status);
      label.append(input);
      title.append(el('h4', '', report.description.split('\n')[0].slice(0, 140)), label);
      const saved = el('p', 'beta-message');
      saved.setAttribute('role', 'status');
      input.addEventListener('change', async () => {
        input.disabled = true;
        try {
          const result = await api(options, path, {signal:request.signal, method:'PATCH', body:{status:input.value}});
          report.status = result.status;
          input.dataset.status = result.status;
          saved.textContent = t.saved;
          void load(true);
        } catch (error) {
          input.value = report.status;
          saved.textContent = message(t, error);
        } finally { input.disabled = false; }
      });
      const gallery = el('div', 'beta-gallery');
      body.append(title, el('p', 'beta-context', t.page + ': ' + t[report.page] + ' · ' + format(report.created_at)),
        saved, el('h4', 'beta-section-title', t.body), el('p', 'beta-description', report.description),
        el('h4', 'beta-section-title', t.files + ' (' + report.images.length + ')'), gallery);
      if (!report.images.length) gallery.append(el('p', 'beta-note', t.none));
      for (const file of report.images) {
        const card = el('figure', 'beta-image-card');
        const caption = el('figcaption', '', t.files + ' ' + file.position + ' · ' + Math.ceil(file.size / 1024) + ' KB');
        const link = btn(t.view);
        link.disabled = true;
        const preview = el('img');
        preview.alt = t.files + ' ' + file.position;
        preview.hidden = true;
        caption.append(link);
        card.append(preview, caption);
        gallery.append(card);
        api(options, path + '/images/' + file.id, {signal:request.signal, image:true}).then(blob => {
          if (request.signal.aborted) return;
          const url = URL.createObjectURL(blob);
          urls.push(url);
          preview.src = url;
          preview.hidden = false;
          link.disabled = false;
          link.addEventListener('click', () => openViewer(url, preview.alt, link));
        }).catch(error => {
          if (!request.signal.aborted) card.prepend(el('p', 'beta-note', message(t, error)));
        });
      }
      details.replaceChildren(bar, body);
    } catch (error) {
      if (!request.signal.aborted) errorPanel(details, error, () => openDetail(id));
    }
  }
  function filtered() { offset = 0; void load(); }
  stateFilter.addEventListener('change', filtered);
  pageFilter.addEventListener('change', filtered);
  search.addEventListener('input', () => { clearTimeout(debounce); debounce = setTimeout(filtered, 220); });
  previous.addEventListener('click', () => { offset = Math.max(0, offset - 25); void load(); });
  next.addEventListener('click', () => { offset += 25; void load(); });
  void load();
  return () => {
    scope.abort(); listRequest?.abort(); releaseDetail(); clearTimeout(debounce); wrapper.remove();
  };
}
