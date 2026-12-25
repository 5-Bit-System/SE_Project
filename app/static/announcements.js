/* Academic announcements bell: fetch published notices for the signed-in audience. */
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const readKey = 'study-workspace-announcements-read';
  const api = '/academic/announcements?audience=students';
  let announcements = [];
  let readIds = new Set();
  let loading = false;
  let loadedFor = '';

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
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {idOf, formatDate, badgeText,
      unreadCount: (items, read) => items.filter(item => {
        const id = idOf(item);
        return Boolean(id) && !new Set((read || []).map(String)).has(id);
      }).length};
  }
  if (typeof document === 'undefined') return;
  const status = product => {
    const bell = $('announcement-bell');
    if (!bell) return;
    const unread = announcements.filter(isUnread).length;
    bell.hidden = !product;
    const count = $('announcement-bell-count');
    count.hidden = unread === 0;
    count.textContent = badgeText(unread);
    $('announcement-bell-btn').setAttribute('aria-label',
      unread ? `Thông báo học vụ (${unread} chưa đọc)` : 'Thông báo học vụ');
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
      title.textContent = String(item.title || 'Thông báo');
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
      if (item.source_url) {
        const link = document.createElement('a');
        link.href = String(item.source_url);
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        link.textContent = 'Nguồn văn bản';
        row.append(link);
      }
      list.append(row);
    }
    $('announcement-empty').hidden = announcements.length > 0;
  };
  const load = async force => {
    const scope = window.systemAuth?.account?.account_id || '';
    if (!force && (loading || (scope && scope === loadedFor))) return;
    if (!window.systemAuth?.account) {
      announcements = [];
      loadedFor = '';
      status(false);
      renderList();
      return;
    }
    loading = true;
    try {
      const response = await fetch(api, {credentials: 'same-origin', cache: 'no-store'});
      if (response.ok) {
        const data = await response.json();
        announcements = Array.isArray(data) ? data : [];
        loadedFor = scope;
      }
    } catch { /* Keep the previous list on a transient failure. */ }
    finally {
      loading = false;
      status(true);
      renderList();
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
    if (!event.detail) {
      announcements = [];
      loadedFor = '';
      setOpen(false);
      status(false);
      renderList();
      return;
    }
    void load(false);
  });
  document.addEventListener('workspace:language-change', renderList);
})();
