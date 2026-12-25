/* Academic announcements bell: fetch published notices for the signed-in audience. */
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const readKey = 'study-workspace-announcements-read';
  const api = '/academic/announcements?audience=students';
  let announcements = [];
  let readIds = new Set();
  let loadedFor = '';
  let loadedAt = 0;
  let request = null;
  let failed = false;

  try {
    const stored = JSON.parse(localStorage.getItem(readKey) || '[]');
    if (Array.isArray(stored)) readIds = new Set(stored.map(String));
  } catch { /* Optional preference. */ }

  const persistRead = () => {
    try { localStorage.setItem(readKey, JSON.stringify([...readIds].slice(-200))); } catch { /* Optional. */ }
  };
  const idOf = item => String(item?.id ?? '');
  const isUnread = item => Boolean(idOf(item)) && !readIds.has(idOf(item));
  const formatDate = (value, locale) => {
    if (!value) return '';
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return '';
    const tag = locale || (window.workspaceI18n?.language === 'en' ? 'en-GB' : 'vi-VN');
    return date.toLocaleDateString(tag, {day: '2-digit', month: '2-digit', year: 'numeric'});
  };
  const badgeText = count => (count > 9 ? '9+' : String(count));
  const sourceUrl = value => {
    try {
      const url = new URL(value);
      return ['https:', 'http:'].includes(url.protocol) ? url.href : '';
    } catch { return ''; }
  };
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {idOf, formatDate, badgeText, sourceUrl,
      unreadCount: (items, read) => items.filter(item => {
        const id = idOf(item);
        return Boolean(id) && !new Set((read || []).map(String)).has(id);
      }).length};
  }
  if (typeof document === 'undefined') return;
  const copy = (vi, en) => window.workspaceI18n?.language === 'en' ? en : vi;
  const status = product => {
    const bell = $('announcement-bell');
    if (!bell) return;
    const unread = announcements.filter(isUnread).length;
    bell.hidden = !product;
    const count = $('announcement-bell-count');
    count.hidden = unread === 0;
    count.textContent = badgeText(unread);
    $('announcement-bell-btn').setAttribute('aria-label',
      unread ? copy(`Thông báo học vụ (${unread} chưa đọc)`, `Academic announcements (${unread} unread)`)
        : copy('Thông báo học vụ', 'Academic announcements'));
    $('announcement-panel').setAttribute('aria-label', copy('Danh sách thông báo học vụ', 'List of academic announcements'));
    $('announcement-panel-title').textContent = copy('Thông báo học vụ', 'Academic announcements');
    $('announcement-mark-read').textContent = copy('Đánh dấu đã đọc', 'Mark as read');
    $('announcement-mark-read').hidden = unread === 0;
  };
  const renderList = () => {
    const list = $('announcement-list');
    list.replaceChildren();
    for (const item of announcements) {
      const row = document.createElement('li');
      row.className = 'announcement-item' + (isUnread(item) ? ' is-unread' : '');
      const head = document.createElement('div');
      head.className = 'announcement-item-head';
      const title = document.createElement('strong');
      title.textContent = String(item.title || copy('Thông báo', 'Announcement'));
      head.append(title);
      const date = formatDate(item.effective_date || item.created_at);
      if (date) {
        const stamp = document.createElement('span');
        stamp.className = 'announcement-item-date';
        stamp.textContent = date;
        head.append(stamp);
      }
      const body = document.createElement('p');
      body.textContent = String(item.content || '');
      row.append(head, body);
      const source = sourceUrl(item.source_url);
      if (source) {
        const link = document.createElement('a');
        link.href = source;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        link.textContent = copy('Nguồn văn bản', 'Source document');
        row.append(link);
      }
      list.append(row);
    }
    $('announcement-empty').textContent = failed
      ? copy('Không tải được thông báo. Bạn đóng rồi mở lại chuông để thử lại.', 'Could not load announcements. Close and reopen the bell to try again.')
      : copy('Chưa có thông báo mới.', 'No announcements yet.');
    $('announcement-empty').hidden = announcements.length > 0 && !failed;
  };
  const clear = () => {
    request?.abort();
    request = null;
    announcements = [];
    loadedFor = '';
    failed = false;
    setOpen(false);
    status(false);
    renderList();
  };
  const load = async force => {
    const account = window.systemAuth?.account;
    if (!account || account.must_change_password) { clear(); return; }
    const scope = account.account_id || '';
    if (loadedFor && scope !== loadedFor) announcements = [];
    if (!force && (request || (scope && scope === loadedFor))) return;
    request?.abort();
    const controller = new AbortController();
    request = controller;
    try {
      const response = await fetch(api, {credentials: 'same-origin', cache: 'no-store', signal: controller.signal});
      if (!response.ok) throw new Error('announcements_unavailable');
      const data = await response.json();
      if (request !== controller) return;
      announcements = Array.isArray(data) ? data : [];
      loadedFor = scope;
      loadedAt = Date.now();
      failed = false;
    } catch {
      // The previous list stays readable; the panel says that it could not be refreshed.
      if (request === controller) failed = true;
    } finally {
      if (request === controller) {
        request = null;
        status(true);
        renderList();
      }
    }
  };
  const setOpen = open => {
    $('announcement-panel').hidden = !open;
    $('announcement-bell-btn').setAttribute('aria-expanded', String(open));
  };

  $('announcement-bell-btn')?.addEventListener('click', () => {
    const open = $('announcement-panel').hidden;
    setOpen(open);
    if (open) void load(true);
  });
  $('announcement-mark-read')?.addEventListener('click', () => {
    for (const item of announcements) readIds.add(idOf(item));
    persistRead();
    status(true);
    renderList();
  });
  document.addEventListener('click', event => {
    if (!$('announcement-bell')?.contains(event.target)) setOpen(false);
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !$('announcement-panel')?.hidden) {
      setOpen(false);
      $('announcement-bell-btn')?.focus();
    }
  });
  document.addEventListener('workspace:account-change', event => {
    if (event.detail) void load(false); else clear();
  });
  // A notice published while the page is open reaches the badge on the next page change.
  document.addEventListener('workspace:navigate', () => {
    if (loadedFor && Date.now() - loadedAt > 60000) void load(true);
  });
  document.addEventListener('workspace:language-change', () => {
    status(!$('announcement-bell')?.hidden);
    renderList();
  });
  // The sign-in may have finished before this script was read.
  if (window.systemAuth?.account) void load(false);
})();
