(() => {
  const panel = document.getElementById('student-announcements');
  if (!panel) return;
  const title = document.getElementById('student-announcements-title');
  const status = document.getElementById('student-announcements-status');
  const list = document.getElementById('student-announcements-list');
  const retry = document.getElementById('student-announcements-retry');
  const copy = (vi, en) => window.workspaceI18n?.language === 'en' ? en : vi;
  let sessionId = null;
  let request = null;
  let items = [];
  let failed = false;

  function render() {
    title.textContent = copy('Thông báo học vụ', 'Academic announcements');
    status.textContent = failed ? copy('Không tải được thông báo.', 'Could not load announcements.') : '';
    status.hidden = !failed;
    retry.textContent = copy('Thử lại', 'Retry');
    retry.hidden = !failed;
    list.replaceChildren();
    for (const item of items) {
      const entry = document.createElement('li');
      const heading = document.createElement('h4');
      const body = document.createElement('p');
      heading.textContent = item.title;
      body.textContent = item.content;
      entry.append(heading, body);
      let url;
      try { url = new URL(item.source_url); } catch { /* No usable source URL. */ }
      if (url && ['https:', 'http:'].includes(url.protocol)) {
        const source = document.createElement('a');
        source.href = url.href;
        source.target = '_blank';
        source.rel = 'noopener noreferrer';
        source.textContent = copy('Xem nguồn', 'View source');
        entry.append(source);
      }
      list.append(entry);
    }
    panel.hidden = !sessionId || (!failed && !items.length);
  }

  async function load() {
    if (!sessionId || request || !panel.closest('.tab-panel.active')) return;
    const controller = new AbortController();
    request = controller;
    retry.disabled = true;
    try {
      const response = await fetch('/academic/announcements?audience=students', {
        credentials: 'same-origin',
        cache: 'no-store',
        signal: controller.signal,
      });
      if (!response.ok) throw new Error('announcements_unavailable');
      const payload = await response.json();
      if (!Array.isArray(payload)) throw new Error('invalid_announcements');
      if (request !== controller) return;
      items = payload;
      failed = false;
    } catch {
      if (request !== controller) return;
      failed = true;
    } finally {
      if (request === controller) {
        request = null;
        retry.disabled = false;
        render();
      }
    }
  }

  document.addEventListener('workspace:account-change', event => {
    const account = event.detail;
    const next = account?.role === 'student' && !account.must_change_password ? account.session_id : null;
    if (next === sessionId) return;
    request?.abort();
    request = null;
    sessionId = next;
    items = [];
    failed = false;
    render();
    load();
  });
  document.addEventListener('workspace:navigate', event => {
    if (event.detail === 'tab-dashboard') load();
  });
  document.addEventListener('workspace:language-change', render);
  retry.addEventListener('click', load);
})();
