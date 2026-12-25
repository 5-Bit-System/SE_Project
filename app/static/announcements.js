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
  let reading = null; // The notice open in the reading window.
  const refreshEvery = 5 * 60 * 1000;
  let timer = 0;
  let triedAt = 0;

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
  const titleOf = item => String(item.title || copy('Thông báo', 'Announcement'));
  const dateOf = item => formatDate(item.effective_date || item.created_at);
  const contentOf = item => String(item.content || '').trim();
  const sourceLabel = () => copy('Nguồn văn bản', 'Source document');
  // The panel is anchored under the bell by CSS. Clamp only its horizontal offset so
  // it never leaves the viewport on narrow screens or when the bell wraps left.
  const place = () => {
    const panel = $('announcement-panel');
    if (!panel || panel.hidden) return;
    panel.style.setProperty('--announcement-panel-shift', '0px');
    const rect = panel.getBoundingClientRect();
    if (!rect.width) return;
    const margin = 12;
    let shift = 0;
    if (rect.right > window.innerWidth - margin) shift = window.innerWidth - margin - rect.right;
    else if (rect.left < margin) shift = margin - rect.left;
    panel.style.setProperty('--announcement-panel-shift', `${Math.round(shift)}px`);
  };
  // Only a visible panel has sizes, so this runs again whenever it is opened or resized.
  const measure = () => {
    if ($('announcement-panel').hidden) return;
    place();
    const cut = element => element.scrollHeight - element.clientHeight > 1;
    for (const row of $('announcement-list').children) {
      row.querySelector('.announcement-more').hidden =
        !cut(row.querySelector('strong')) && !cut(row.querySelector('p'));
    }
  };
  const fillReader = () => {
    $('announcement-reader-title').textContent = titleOf(reading);
    $('announcement-reader-date').textContent = dateOf(reading);
    $('announcement-reader-text').textContent = contentOf(reading);
    const source = sourceUrl(reading.source_url);
    const link = $('announcement-reader-source');
    link.hidden = !source;
    if (source) link.href = source; else link.removeAttribute('href');
    link.textContent = source ? sourceLabel() : '';
    $('announcement-reader-close').setAttribute('aria-label', copy('Đóng thông báo', 'Close announcement'));
  };
  const openReader = (item, row) => {
    reading = item;
    if (isUnread(item)) {
      readIds.add(idOf(item));
      persistRead();
      status(true);
      // The row is not rebuilt, so the button that opened the window stays in place.
      row.classList.remove('is-unread');
    }
    fillReader();
    // The page scrollbar goes away with the scroll lock; keep its width so nothing shifts.
    const scrollbar = window.innerWidth - document.documentElement.clientWidth;
    document.documentElement.style.setProperty('--announcement-scrollbar-width', `${scrollbar}px`);
    $('announcement-reader').showModal();
    $('announcement-reader').querySelector('.announcement-reader-body').scrollTop = 0;
  };
  const dismissReader = () => {
    reading = null;
    $('announcement-reader').close();
    for (const id of ['title', 'date', 'text', 'source']) $(`announcement-reader-${id}`).textContent = '';
    $('announcement-reader-source').removeAttribute('href');
  };
  const renderList = () => {
    const list = $('announcement-list');
    list.replaceChildren();
    for (const item of announcements) {
      const row = document.createElement('li');
      row.className = 'announcement-item' + (isUnread(item) ? ' is-unread' : '');
      row.dataset.announcementId = idOf(item);
      const head = document.createElement('div');
      head.className = 'announcement-item-head';
      const title = document.createElement('strong');
      title.textContent = titleOf(item);
      head.append(title);
      const date = dateOf(item);
      if (date) {
        const stamp = document.createElement('span');
        stamp.className = 'announcement-item-date';
        stamp.textContent = date;
        head.append(stamp);
      }
      const body = document.createElement('p');
      body.textContent = contentOf(item);
      const more = document.createElement('button');
      more.type = 'button';
      more.className = 'announcement-more';
      more.hidden = true;
      more.textContent = copy('Xem thêm', 'Read more');
      more.setAttribute('aria-label', `${more.textContent}: ${titleOf(item)}`);
      more.setAttribute('aria-haspopup', 'dialog');
      more.addEventListener('click', () => openReader(item, row));
      row.append(head, body, more);
      const source = sourceUrl(item.source_url);
      if (source) {
        const link = document.createElement('a');
        link.href = source;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        link.textContent = sourceLabel();
        row.append(link);
      }
      list.append(row);
    }
    $('announcement-empty').textContent = failed
      ? copy('Không tải được thông báo. Bạn đóng rồi mở lại chuông để thử lại.', 'Could not load announcements. Close and reopen the bell to try again.')
      : copy('Chưa có thông báo mới.', 'No announcements yet.');
    $('announcement-empty').hidden = announcements.length > 0 && !failed;
    measure();
    if (reading) {
      // A notice that left the list stays readable until the window is closed.
      reading = announcements.find(item => idOf(item) === idOf(reading)) || reading;
      fillReader();
    }
  };
  // A new list under an open panel keeps the reader's place and focus.
  const renderInPlace = () => {
    const list = $('announcement-list');
    const idAt = row => row?.dataset.announcementId;
    const rowOf = id => [...list.children].find(row => idAt(row) === id);
    const top = list.getBoundingClientRect().top;
    const anchor = list.scrollTop > 0 && [...list.children].find(row => row.getBoundingClientRect().bottom > top);
    const offset = anchor && anchor.getBoundingClientRect().top - top;
    const active = document.activeElement;
    const focused = list.contains(active) && {id: idAt(active.closest('li')), tag: active.tagName};
    renderList();
    const kept = anchor && rowOf(idAt(anchor));
    if (kept) list.scrollTop += kept.getBoundingClientRect().top - top - offset;
    if (focused) {
      const again = rowOf(focused.id)?.querySelector(focused.tag === 'A' ? 'a' : '.announcement-more:not([hidden])');
      (again || $('announcement-bell-btn')).focus({preventScroll: true});
    }
  };
  // One timer at most, and none while the tab is hidden or nobody is signed in.
  const schedule = () => {
    clearTimeout(timer);
    const account = window.systemAuth?.account;
    if (!account || account.must_change_password || document.hidden) return;
    timer = setTimeout(() => void load(true, true), Math.max(0, triedAt + refreshEvery - Date.now()));
  };
  const clear = () => {
    clearTimeout(timer);
    request?.abort();
    request = null;
    announcements = [];
    loadedFor = '';
    failed = false;
    dismissReader();
    setOpen(false);
    status(false);
    renderList();
  };
  // `quiet` is the timer's reload: a failure is not shown and an unchanged list is not redrawn.
  const load = async (force, quiet = false) => {
    const account = window.systemAuth?.account;
    if (!account || account.must_change_password) { clear(); return; }
    const scope = account.account_id || '';
    if (loadedFor && scope !== loadedFor) {
      announcements = [];
      dismissReader();
    }
    if (!force && (request || (scope && scope === loadedFor))) return;
    request?.abort();
    const controller = new AbortController();
    request = controller;
    triedAt = Date.now();
    schedule();
    const before = JSON.stringify([announcements, failed]);
    try {
      const response = await fetch(api, {credentials: 'same-origin', cache: 'no-store', signal: controller.signal,
        headers: window.systemAuth.autoHeaders?.()});
      if (response.status === 401 && request === controller) window.systemAuth.expire?.('session_expired');
      if (!response.ok) throw new Error('announcements_unavailable');
      const data = await response.json();
      if (request !== controller) return;
      announcements = Array.isArray(data) ? data : [];
      loadedFor = scope;
      loadedAt = Date.now();
      failed = false;
    } catch {
      // The previous list stays readable; the panel says that it could not be refreshed.
      if (request === controller && !quiet) failed = true;
    } finally {
      if (request === controller) {
        request = null;
        status(true);
        if (!quiet) renderList();
        else if (JSON.stringify([announcements, failed]) !== before) renderInPlace();
      }
    }
  };
  const setOpen = open => {
    $('announcement-panel').hidden = !open;
    $('announcement-bell-btn').setAttribute('aria-expanded', String(open));
    if (!open) return;
    measure();
    void document.fonts?.ready.then(measure); // A late font can change where the lines wrap.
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
  const reader = $('announcement-reader');
  let pressedBackdrop = false;
  // The dialog has no padding, so only its backdrop reports the dialog itself as the target.
  reader?.addEventListener('pointerdown', event => { pressedBackdrop = event.target === reader; });
  reader?.addEventListener('click', event => {
    // A text selection dragged out of the window must not close it.
    if (pressedBackdrop && event.target === reader) reader.close();
    pressedBackdrop = false;
  });
  $('announcement-reader-close')?.addEventListener('click', () => reader.close());
  reader?.addEventListener('close', () => {
    if (!reading) return; // Sign-out emptied it.
    const id = idOf(reading);
    reading = null;
    const row = [...$('announcement-list').children].find(entry => entry.dataset.announcementId === id);
    const more = row?.querySelector('.announcement-more:not([hidden])');
    (more || $('announcement-bell-btn')).focus();
  });
  window.addEventListener('resize', () => { if ($('announcement-panel')) measure(); });
  document.addEventListener('click', event => {
    if (!$('announcement-bell')?.contains(event.target) && !reader?.contains(event.target)) setOpen(false);
  });
  document.addEventListener('keydown', event => {
    // While the reading window is open, Escape belongs to it alone.
    if (event.key === 'Escape' && !reader?.open && !$('announcement-panel')?.hidden) {
      setOpen(false);
      $('announcement-bell-btn')?.focus();
    }
  });
  document.addEventListener('workspace:account-change', event => {
    if (event.detail) void load(false); else clear();
  });
  // Returning to the tab reloads at once when the last try is more than five minutes old.
  document.addEventListener('visibilitychange', schedule);
  // A notice published while the page is open also reaches the badge on the next page change.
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
