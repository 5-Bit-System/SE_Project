/* Academic workspace integration for HUS RAG lookup ("Tra cứu thông tin"). */
(function () {
  'use strict';

  function isAI(citation) {
    return citation.evidence_kind === 'ai' || citation.content_origin === 'generated';
  }

  function citationURL(citation, origin) {
    if (!citation || isAI(citation) || typeof citation.open_url !== 'string') return null;
    const raw = citation.open_url;
    if (/\s|[\u0000-\u001f\u007f]/u.test(raw)) return null;
    try {
      const url = new URL(raw, origin);
      if (citation.evidence_kind === 'web') {
        return raw === citation.source_url && /^https?:\/\//i.test(raw)
          && ['http:', 'https:'].includes(url.protocol) && !url.username && !url.password
          ? url.href : null;
      }
      if (!['pdf', 'file'].includes(citation.evidence_kind)
          || citation.availability !== 'available' || url.origin !== origin) return null;
      const match = /^\/hus\/sources\/([0-9a-f]{64})(?:\?page=([1-9]\d*))?(?:#page=([1-9]\d*))?$/.exec(raw);
      if (!match || (citation.document_sha256 && match[1] !== citation.document_sha256)
          || (match[2] && match[3] && match[2] !== match[3])) return null;
      if (citation.pdf_page != null && String(citation.pdf_page) !== (match[2] || match[3])) return null;
      return url.href;
    } catch {
      return null;
    }
  }

  function citationLabel(citation) {
    if (isAI(citation)) return 'kiến thức AI';
    return citation.display_label || citation.label || 'Nguồn dữ liệu';
  }

  function escapeHtml(str) {
    if (str == null) return '';
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function formatInlineMarkdown(raw) {
    if (!raw) return '';
    const safe = escapeHtml(raw);
    return safe
      .replace(/`([^`]+)`/g, '<code class="rag-inline-code">$1</code>')
      .replace(/\*\*([^*]+?)\*\*/g, '<strong>$1</strong>')
      .replace(/\[(\d+)\]/g, '<span class="rag-inline-cite" title="Trích dẫn nguồn [$1]">[$1]</span>');
  }

  function createElement(tag, className) {
    if (typeof document !== 'undefined') {
      const el = document.createElement(tag);
      if (className) el.className = className;
      return el;
    }
    return {
      tagName: tag.toUpperCase(),
      className: className || '',
      innerHTML: '',
      children: [],
      appendChild(child) {
        this.children.push(child);
        return child;
      },
      get textContent() {
        return this.innerHTML.replace(/<[^>]+>/g, '');
      },
    };
  }

  function renderSafeMarkdown(text, container) {
    if (!container || typeof text !== 'string') return;
    const lines = text.split(/\r?\n/);
    let inCourseCard = false;
    let courseCardEl = null;
    let cardHasList = false;
    let currentList = null;
    let currentPara = null;

    for (let i = 0; i < lines.length; i++) {
      const line = lines[i];
      const trimmed = line.trim();

      if (!trimmed) {
        currentList = null;
        currentPara = null;
        if (inCourseCard && cardHasList) {
          inCourseCard = false;
          courseCardEl = null;
        }
        continue;
      }

      const headingMatch = /^(#{1,4})\s*(.*)$/.exec(trimmed);
      if (headingMatch) {
        currentList = null;
        currentPara = null;
        const headingText = headingMatch[2].trim();
        const isCourseCardHeading = /(?:Phần\s*\d+\s*[:.-]?\s*)?Thông tin (?:học phần|môn học)/i.test(headingText);

        if (isCourseCardHeading) {
          inCourseCard = true;
          courseCardEl = createElement('div', 'rag-course-card');
          cardHasList = false;
          const header = createElement('div', 'rag-course-card-header');
          header.innerHTML = formatInlineMarkdown(headingText);
          courseCardEl.appendChild(header);
          container.appendChild(courseCardEl);
        } else {
          inCourseCard = false;
          courseCardEl = null;
          const h = createElement('h4', 'rag-heading');
          h.innerHTML = formatInlineMarkdown(headingText);
          container.appendChild(h);
        }
        continue;
      }

      const listMatch = /^[-*]\s+(.*)$/.exec(trimmed);
      if (listMatch) {
        currentPara = null;
        const itemContent = listMatch[1].trim();
        if (inCourseCard && courseCardEl) {
          cardHasList = true;
          if (!currentList || currentList.className !== 'rag-course-card-list') {
            currentList = createElement('ul', 'rag-course-card-list');
            courseCardEl.appendChild(currentList);
          }
        } else {
          if (!currentList || currentList.className !== 'rag-content-list') {
            currentList = createElement('ul', 'rag-content-list');
            container.appendChild(currentList);
          }
        }
        const li = createElement('li');
        li.innerHTML = formatInlineMarkdown(itemContent);
        currentList.appendChild(li);
        continue;
      }

      // If text line arrives after course card list is already built, exit course card
      if (inCourseCard && cardHasList) {
        inCourseCard = false;
        courseCardEl = null;
      }

      currentList = null;
      const target = (inCourseCard && courseCardEl) ? courseCardEl : container;
      if (!currentPara) {
        currentPara = createElement('p', 'rag-para');
        currentPara.innerHTML = formatInlineMarkdown(trimmed);
        target.appendChild(currentPara);
      } else {
        currentPara.innerHTML += ' ' + formatInlineMarkdown(trimmed);
      }
    }
  }

  function groupCitations(citations, origin) {
    if (!Array.isArray(citations) || !citations.length) return [];
    const groups = new Map();
    for (const citation of citations) {
      if (!citation || typeof citation !== 'object') continue;
      const url = citationURL(citation, origin);
      const scope = citation.metadata?.scope || {};
      const editionKey = `${citation.review_status || ''}:${scope.curriculum_version || ''}:${scope.program_variant || ''}`;
      const key = url
        ? `url:${url}:${editionKey}`
        : `meta:${citation.evidence_kind || ''}:${citation.source_id || ''}:${citationLabel(citation)}:${citation.pdf_page || ''}:${editionKey}`;

      const existing = groups.get(key);
      if (existing) {
        if (citation.citation_id && !existing.ids.includes(String(citation.citation_id))) {
          existing.ids.push(String(citation.citation_id));
        }
      } else {
        const ids = citation.citation_id ? [String(citation.citation_id)] : [];
        groups.set(key, { citation, ids });
      }
    }
    return Array.from(groups.values()).map(g => ({
      ...g.citation,
      citation_ids: g.ids,
      citation_id: g.ids.join(', '),
    }));
  }

  const FOLLOW_UP_PRONOUN_PATTERN = /(?:^|[^\p{L}\p{N}_])(?:môn|mon|học phần|hoc phan)\s+(?:đó|do|này|nay|đấy|day)(?:[^\p{L}\p{N}_]|$)/iu;
  const COURSE_CODE_PATTERN = /\b([A-Z]{3}\d{4}[A-Z]?)\b/;
  const NAMED_COURSE_PATTERN = /(?:^|[^\p{L}\p{N}_])(?:giải tích|giai tich|đại số|dai so|xác suất|xac suat|lập trình|lap trinh|cơ sở dữ liệu|co so du lieu|toán|toan|tin)\s+\d+/iu;

  function isFollowUpCourseQuery(text) {
    if (!text || typeof text !== 'string') return false;
    const trimmed = text.trim();
    if (/^(?:co )?kho(?: lam)? (?:khong|k|ko|kh|hong|hok|ha|a)[\s?!]*$/.test(searchable(trimmed))) return true;
    if (!FOLLOW_UP_PRONOUN_PATTERN.test(trimmed)) return false;
    if (COURSE_CODE_PATTERN.test(trimmed.toUpperCase())) return false;
    if (NAMED_COURSE_PATTERN.test(trimmed)) return false;
    return true;
  }

  function extractCourseCode(text) {
    if (!text || typeof text !== 'string') return null;
    const match = COURSE_CODE_PATTERN.exec(text);
    return match ? match[1] : null;
  }

  function citedCourseCode(citations) {
    const codes = new Set((citations || []).map(item => extractCourseCode(item?.metadata?.course_code)).filter(Boolean));
    return codes.size === 1 ? codes.values().next().value : null;
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {
      citationURL,
      citationLabel,
      escapeHtml,
      formatInlineMarkdown,
      renderSafeMarkdown,
      groupCitations,
      isFollowUpCourseQuery,
      extractCourseCode,
    };
  }
  if (typeof document === 'undefined') return;

  const PROGRAM_TO_MAJOR = {
    'Khoa học máy tính và thông tin': 'computer_science',
    'Khoa học dữ liệu': 'data_science',
    'Toán tin': 'mathematics_informatics',
    'Toán học': 'mathematics',
  };

  function resolveProgramMajor(text) {
    if (!text || typeof text !== 'string') return null;
    const clean = text.trim();
    if (PROGRAM_TO_MAJOR[clean]) return PROGRAM_TO_MAJOR[clean];
    for (const [key, id] of Object.entries(PROGRAM_TO_MAJOR)) {
      if (clean.includes(key)) return id;
    }
    return null;
  }

  const major = document.getElementById('lookup-major');
  const version = document.getElementById('lookup-version');
  const question = document.getElementById('lookup-question');
  const send = document.getElementById('lookup-send');
  const generated = document.getElementById('lookup-generated');
  if (generated) generated.checked = true;
  const messages = document.getElementById('lookup-messages');
  const status = document.getElementById('lookup-status');
  const form = document.getElementById('lookup-form');
  const catalog = document.getElementById('lookup-catalog');
  const catalogSearch = document.getElementById('lookup-catalog-search');
  const catalogStatus = document.getElementById('lookup-catalog-status');
  const catalogGroups = document.getElementById('lookup-catalog-groups');
  const catalogRetry = document.getElementById('lookup-catalog-retry');
  const newChatBtn = document.getElementById('lookup-new-chat');

  let config = null;
  let busy = false;
  let scopeGeneration = 0;
  let requestController = null;
  let catalogController = null;
  let catalogEntries = [];
  let userChangedMajor = false;
  let latestPortalProgram = null;
  let initialized = false;
  let initializing = false;
  let activeAccountId = null;
  let activeCsrfToken = '';
  let currentConversation = [];
  let historyController = null;
  let lastResolvedCourseCode = null;

  function getCsrfToken() {
    return (typeof window !== 'undefined' && window.systemAuth?.csrf) || activeCsrfToken || '';
  }

  function updateLastResolvedCourseFromConversation(convo) {
    if (!convo || !convo.length) {
      lastResolvedCourseCode = null;
      return;
    }
    for (let i = convo.length - 1; i >= 0; i--) {
      if (convo[i].role === 'assistant') {
        const code = citedCourseCode(convo[i].citations) || extractCourseCode(convo[i].reply);
        if (code) {
          lastResolvedCourseCode = code;
          return;
        }
      }
    }
    lastResolvedCourseCode = null;
  }

  function currentMajor() {
    return config?.majors.find(item => item.id === major.value) || null;
  }

  function setStatus(message, error = false) {
    if (!status) return;
    status.textContent = message;
    status.dataset.state = error ? 'error' : 'ready';
  }

  function updateControls() {
    const noMajor = !currentMajor();
    const locked = noMajor || !activeAccountId;
    if (major) major.disabled = noMajor;
    if (question) question.disabled = locked || busy;
    if (generated) {
      generated.checked = true;
      generated.disabled = locked || busy;
    }
    if (send) {
      send.disabled = locked || busy || !question.value.trim();
      if (send.firstChild) send.firstChild.textContent = busy ? 'Đang trả lời ' : 'Gửi ';
    }
    if (newChatBtn) newChatBtn.disabled = locked || busy;
    if (form) form.setAttribute('aria-busy', String(busy));
    for (const {button} of catalogEntries) {
      button.disabled = locked || busy;
    }
  }

  function searchable(text) {
    return text.normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/gi, 'd').toLowerCase();
  }

  function filterCatalog() {
    if (!catalogSearch || !catalogStatus || !catalogGroups) return;
    const terms = searchable(catalogSearch.value).trim().split(/\s+/).filter(Boolean);
    let visible = 0;
    for (const {button, item} of catalogEntries) {
      const text = searchable([item.question, item.course_label, item.scope_label].join(' '));
      button.hidden = !terms.every(term => text.includes(term));
      if (!button.hidden) visible += 1;
    }
    for (const section of catalogGroups.querySelectorAll('.rag-catalog-section')) {
      section.hidden = !section.querySelector('.rag-catalog-question:not([hidden])');
      if (terms.length && !section.hidden) section.open = true;
    }
    for (const group of catalogGroups.children) {
      group.hidden = !group.querySelector('.rag-catalog-question:not([hidden])');
      if (terms.length && !group.hidden) group.open = true;
    }
    catalogStatus.textContent = visible
      ? (visible === catalogEntries.length ? `${visible} câu hỏi` : `${visible}/${catalogEntries.length} câu hỏi`)
      : 'Không có kết quả phù hợp';
  }

  function renderCatalog(value) {
    if (!catalogGroups) return;
    catalogGroups.replaceChildren();
    catalogEntries = [];
    for (const group of value.groups) {
      const details = document.createElement('details');
      details.className = 'rag-catalog-group';
      details.dataset.family = group.id;
      details.open = group.id === 'f1';
      const summary = document.createElement('summary');
      summary.textContent = group.title + ' (' + group.questions.length + ')';
      const note = document.createElement('p');
      note.className = 'rag-catalog-note';
      note.textContent = group.note;
      details.append(summary, note);
      const sections = new Map();
      for (const item of group.questions) {
        const label = item.course_label || item.scope_label;
        let section = sections.get(label);
        if (!section) {
          section = document.createElement('details');
          section.className = 'rag-catalog-section';
          section.open = group.id === 'help';
          const title = document.createElement('summary');
          title.textContent = label;
          section.appendChild(title);
          sections.set(label, section);
          details.appendChild(section);
        }
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'rag-catalog-question';
        button.textContent = item.question;
        if (item.requires_ai) button.title = 'Tham khảo kiến thức AI';
        const epoch = scopeGeneration;
        button.addEventListener('click', () => {
          if (epoch !== scopeGeneration || button.disabled) return;
          question.value = item.question;
          submit(null, item.request);
        });
        section.appendChild(button);
        catalogEntries.push({button, item});
      }
      catalogGroups.appendChild(details);
    }
    filterCatalog();
    updateControls();
  }

  async function loadCatalog() {
    catalogController?.abort();
    const selected = currentMajor();
    if (!selected) return;
    const epoch = scopeGeneration;
    const controller = new AbortController();
    catalogController = controller;
    catalogEntries = [];
    if (catalogGroups) catalogGroups.replaceChildren();
    if (catalogSearch) catalogSearch.disabled = true;
    if (catalogRetry) catalogRetry.hidden = true;
    if (catalog) catalog.removeAttribute('data-major');
    if (catalogStatus) catalogStatus.textContent = 'Đang tải danh mục theo ngành đã chọn…';
    try {
      const params = new URLSearchParams({major: selected.id, version: selected.version});
      const response = await fetch('/hus/questions?' + params, {cache: 'no-store', signal: controller.signal});
      if (!response.ok) throw new Error('catalog_unavailable');
      const value = await response.json();
      if (epoch !== scopeGeneration || catalogController !== controller) return;
      if (value.major !== selected.id || value.version !== selected.version
          || value.release_sha256 !== config.release_sha256 || !Array.isArray(value.groups)) {
        throw new Error('invalid_catalog');
      }
      renderCatalog(value);
      if (catalog) catalog.dataset.major = selected.id;
      if (catalogSearch) catalogSearch.disabled = false;
    } catch (error) {
      if (epoch !== scopeGeneration || catalogController !== controller || error.name === 'AbortError') return;
      catalogEntries = [];
      if (catalogGroups) catalogGroups.replaceChildren();
      if (catalogStatus) catalogStatus.textContent = 'Không tải được danh mục. Bạn vẫn có thể nhập câu hỏi bên cạnh.';
      if (catalogRetry) catalogRetry.hidden = false;
    }
  }

  function appendCitation(container, citation) {
    if (!citation || typeof citation !== 'object') return;
    const ai = isAI(citation);
    const card = document.createElement('div');
    card.className = 'rag-citation' + (ai ? ' rag-citation-ai' : '');
    const heading = document.createElement('p');
    heading.className = 'rag-citation-title';
    const numText = citation.citation_id || (Array.isArray(citation.citation_ids) ? citation.citation_ids.join(', ') : '');
    if (numText) {
      const num = document.createElement('span');
      num.className = 'rag-citation-num';
      num.textContent = `[${numText}]`;
      heading.appendChild(num);
    }
    const kind = document.createElement('span');
    kind.className = 'rag-citation-kind';
    kind.textContent = ai ? 'AI' : ({pdf: 'PDF', web: 'WEB', file: 'TỆP'}[citation.evidence_kind] || 'NGUỒN');
    heading.appendChild(kind);
    const url = citationURL(citation, window.location.origin);
    const label = document.createElement(url ? 'a' : 'span');
    label.textContent = citationLabel(citation);
    if (url) {
      label.href = url;
      label.target = '_blank';
      label.rel = 'noopener noreferrer';
    }
    heading.appendChild(label);
    card.appendChild(heading);
    const details = [];
    if (citation.pdf_page) details.push('Trang ' + citation.pdf_page);
    if (ai) details.push('Nội dung tham khảo do AI sinh; không phải nguồn chính thức.');
    else if (!url) details.push(citation.availability_note || 'Chưa có liên kết nguồn khả dụng.');
    if (citation.review_status) details.push('Trạng thái nguồn: ' + citation.review_status);
    if (details.length) {
      const detail = document.createElement('p');
      detail.className = 'rag-citation-detail';
      detail.textContent = details.join(' · ');
      card.appendChild(detail);
    }
    container.appendChild(card);
  }

  function appendMessage(role, reply, citations = [], generationMode = 'extractive') {
    if (!messages) return;
    const article = document.createElement('article');
    article.className = 'rag-message rag-message-' + role;
    const avatar = document.createElement('span');
    avatar.className = 'rag-avatar';
    avatar.setAttribute('aria-hidden', 'true');
    avatar.textContent = role === 'user' ? 'BẠN' : 'H';
    const body = document.createElement('div');
    body.className = 'rag-message-content';
    const speaker = document.createElement('p');
    speaker.className = 'rag-message-speaker';
    speaker.textContent = role === 'user' ? 'Bạn' : 'Hỏi đáp HUS';
    const isAssistant = role === 'assistant';
    const isLLM = isAssistant && (generationMode === 'grounded_llm' || reply.includes('###') || (!generationMode && (reply.includes('**') || reply.includes('[1]'))));
    if (isLLM) {
      const badge = document.createElement('span');
      badge.className = 'rag-badge-llm';
      badge.textContent = '✨ Trợ lý AI HUS';
      speaker.appendChild(badge);
    }
    const text = document.createElement(isAssistant ? 'div' : 'p');
    text.className = 'rag-message-text';
    if (isAssistant) {
      renderSafeMarkdown(reply, text);
    } else {
      text.textContent = reply;
    }
    body.append(speaker, text);
    if (Array.isArray(citations) && citations.length) {
      const sources = document.createElement('div');
      sources.className = 'rag-citations';
      sources.setAttribute('aria-label', 'Dẫn chứng');
      const origin = typeof window !== 'undefined' ? window.location.origin : 'http://127.0.0.1:8000';
      const uniqueCitations = groupCitations(citations, origin);
      for (const citation of uniqueCitations) appendCitation(sources, citation);
      body.appendChild(sources);
    }
    article.append(avatar, body);
    messages.appendChild(article);
    messages.scrollTop = messages.scrollHeight;
  }

  function renderConversation(msgList, selected) {
    if (!messages) return;
    messages.replaceChildren();
    if (!msgList || !msgList.length) {
      if (selected) {
        appendMessage('assistant', 'Xin chào! Bạn đang tra cứu ngành ' + selected.label
          + '. Bạn có thể hỏi giới thiệu ngành, tín chỉ, môn tiên quyết hoặc nội dung học phần.');
      }
      return;
    }
    for (const msg of msgList) {
      appendMessage(msg.role, msg.reply, msg.citations || [], msg.generation_mode || 'extractive');
    }
    messages.scrollTop = messages.scrollHeight;
  }

  async function resolveAccountId() {
    if (typeof window !== 'undefined' && window.systemAuth) {
      if (window.systemAuth.csrf) activeCsrfToken = String(window.systemAuth.csrf);
      if (window.systemAuth.authenticated === false) {
        activeAccountId = null;
        activeCsrfToken = '';
        lastResolvedCourseCode = null;
        return null;
      }
      const currentAuthId = window.systemAuth.account?.account_id
        ? String(window.systemAuth.account.account_id)
        : null;
      if (currentAuthId) {
        if (activeAccountId && activeAccountId !== currentAuthId) {
          lastResolvedCourseCode = null;
        }
        activeAccountId = currentAuthId;
        return activeAccountId;
      }
    }
    try {
      const res = await fetch('/auth/session', {credentials: 'same-origin', cache: 'no-store'});
      if (res.ok) {
        const data = await res.json();
        if (data.csrf_token) activeCsrfToken = String(data.csrf_token);
        if (data.authenticated && data.account?.account_id) {
          const nextId = String(data.account.account_id);
          if (activeAccountId && activeAccountId !== nextId) lastResolvedCourseCode = null;
          activeAccountId = nextId;
          return activeAccountId;
        }
      }
    } catch {
      /* Session probe failed */
    }
    activeAccountId = null;
    activeCsrfToken = '';
    lastResolvedCourseCode = null;
    return null;
  }

  async function syncHistoryWithServer(majorId) {
    if (!activeAccountId) return;
    historyController?.abort();
    const controller = new AbortController();
    historyController = controller;
    const epoch = scopeGeneration;
    try {
      const res = await fetch(`/hus/chat/history?major=${encodeURIComponent(majorId)}`, {
        credentials: 'same-origin',
        cache: 'no-store',
        signal: controller.signal,
      });
      if (!res.ok) return;
      const data = await res.json();
      if (epoch !== scopeGeneration || historyController !== controller) return;
      const selected = currentMajor();
      if (selected && selected.id === majorId) {
        currentConversation = Array.isArray(data.messages) ? data.messages : [];
        renderConversation(currentConversation, selected);
        updateLastResolvedCourseFromConversation(currentConversation);
        if (currentConversation.length) {
          setStatus('Đã tải lịch sử hội thoại ' + selected.label + '.');
        }
      }
    } catch {
      /* Ignore aborted or transient network failure */
    } finally {
      if (historyController === controller) historyController = null;
    }
  }

  function recordTurn(role, reply, citations = [], generationMode = null) {
    const selected = currentMajor();
    if (!selected) return;
    currentConversation.push({
      role,
      reply,
      citations: citations || [],
      generation_mode: generationMode,
      timestamp: new Date().toISOString(),
    });
  }

  async function restoreScopeHistory(clearActive = false) {
    scopeGeneration += 1;
    const epoch = scopeGeneration;
    requestController?.abort();
    requestController = null;
    historyController?.abort();
    historyController = null;
    busy = false;
    if (generated) generated.checked = true;
    if (catalogSearch) catalogSearch.value = '';
    if (question) question.value = '';
    const selected = currentMajor();
    if (version) version.textContent = selected?.version || 'Chưa có dữ liệu';
    if (!selected) {
      if (messages) messages.replaceChildren();
      updateControls();
      return;
    }

    await resolveAccountId();
    if (epoch !== scopeGeneration) return;

    if (!activeAccountId) {
      currentConversation = [];
      lastResolvedCourseCode = null;
      renderConversation([], selected);
      setStatus('Vui lòng đăng nhập để sử dụng trợ lý tra cứu HUS.', true);
      updateControls();
      loadCatalog();
      return;
    }

    if (clearActive) {
      currentConversation = [];
      lastResolvedCourseCode = null;
      renderConversation([], selected);
      busy = true;
      updateControls();
      setStatus('Đang xóa lịch sử hội thoại ' + selected.label + '…');
      try {
        const res = await fetch(`/hus/chat/history?major=${encodeURIComponent(selected.id)}`, {
          method: 'DELETE',
          headers: {'X-CSRF-Token': getCsrfToken()},
          credentials: 'same-origin',
        });
        if (epoch !== scopeGeneration) return;
        if (!res.ok) {
          setStatus('Không thể xóa lịch sử đoạn chat trên máy chủ. Vui lòng thử lại.', true);
        } else {
          setStatus('Đã bắt đầu đoạn chat mới cho ngành ' + selected.label + '.');
        }
      } catch {
        if (epoch !== scopeGeneration) return;
        setStatus('Không thể xóa lịch sử đoạn chat trên máy chủ. Vui lòng thử lại.', true);
      } finally {
        if (epoch === scopeGeneration) {
          busy = false;
          updateControls();
        }
      }
    } else {
      currentConversation = [];
      lastResolvedCourseCode = null;
      renderConversation([], selected);
      setStatus('Đã chọn ' + selected.label + '. Đổi ngành sẽ tách riêng lịch sử hội thoại.');
      await syncHistoryWithServer(selected.id);
      if (epoch !== scopeGeneration) return;
    }

    updateControls();
    loadCatalog();
  }

  function resetScope() {
    restoreScopeHistory(false);
  }

  async function submit(event, catalogRequest = null) {
    event?.preventDefault();
    if (!question) return;
    const text = question.value.trim();
    const selected = currentMajor();
    if (!selected || !activeAccountId || !text || busy) return;
    const epoch = scopeGeneration;
    const controller = new AbortController();
    requestController = controller;
    const payload = {...(catalogRequest || {}), question: text, major: selected.id,
      version: catalogRequest?.version || selected.version,
      allow_generated_reference: true};
    if (isFollowUpCourseQuery(text) && lastResolvedCourseCode) {
      payload.course_code = lastResolvedCourseCode;
    }
    appendMessage('user', text);
    recordTurn('user', text);
    question.value = '';
    question.style.height = '36px';
    busy = true;
    updateControls();
    setStatus('Đang tìm thông tin trong dữ liệu của ngành đã chọn…');
    try {
      const response = await fetch('/hus/chat', {method: 'POST',
        headers: {'Content-Type': 'application/json', 'X-CSRF-Token': getCsrfToken()},
        credentials: 'same-origin',
        body: JSON.stringify(payload),
        signal: controller.signal, cache: 'no-store'});
      if (response.status === 401) throw new Error('http_401');
      if (!response.ok) throw new Error('http_' + response.status);
      const result = await response.json();
      if (epoch !== scopeGeneration || requestController !== controller) return;
      if (!['basic_chat', 'hus_rag'].includes(result.mode) || typeof result.reply !== 'string'
          || !result.reply.trim()) throw new Error('invalid_response');
      const citations = result.mode === 'hus_rag' ? result.hus_answer?.citations : [];
      const generationMode = result.generation_mode || 'extractive';
      appendMessage('assistant', result.reply, citations, generationMode);
      recordTurn('assistant', result.reply, citations, generationMode);
      if (result.hus_answer?.status === 'answered') {
        const found = result.hus_answer.facts?.course_code || citedCourseCode(citations) || extractCourseCode(result.reply);
        if (found) lastResolvedCourseCode = found;
      }
      if (result.mode === 'basic_chat') {
        setStatus('Đã phản hồi hội thoại.');
      } else if (result.hus_answer?.status === 'needs_clarification') {
        setStatus('Cần làm rõ câu hỏi; xem hướng dẫn trong phản hồi.');
      } else if (result.hus_answer?.status === 'no_information') {
        setStatus('Chưa có thông tin đủ căn cứ trong phạm vi đã chọn.');
      } else if (result.hus_answer?.status === 'answered') {
        if (result.hus_answer.facts?.field === 'prerequisites'
            && result.hus_answer.facts?.prerequisite_status === 'unknown') {
          setStatus('Đã đối chiếu nguồn. Điều kiện tiên quyết vẫn chưa rõ.');
        } else if (result.generation_mode === 'grounded_llm') {
          setStatus('Trợ lý AI HUS đã trả lời dựa trên nguồn đã kiểm chứng.');
        } else {
          setStatus('Đã trả lời theo phạm vi dữ liệu đã chọn.');
        }
      } else {
        throw new Error('invalid_response');
      }
    } catch (error) {
      if (epoch !== scopeGeneration || requestController !== controller || error.name === 'AbortError') return;
      if (error.message === 'http_401') {
        activeAccountId = null;
        activeCsrfToken = '';
        setStatus('Vui lòng đăng nhập lại để sử dụng trợ lý tra cứu HUS.', true);
      } else {
        const unavailable = error.message === 'http_503';
        setStatus(unavailable ? 'Trợ lý AI HUS chưa sẵn sàng. Hãy kiểm tra cấu hình máy chủ trước khi hỏi lại.'
          : 'Không nhận được câu trả lời. Bạn có thể nhập và gửi lại câu hỏi.', true);
      }
    } finally {
      if (epoch === scopeGeneration && requestController === controller) {
        requestController = null;
        busy = false;
        updateControls();
        question.focus();
      }
    }
  }

  if (form) form.addEventListener('submit', submit);
  if (question) {
    question.addEventListener('input', () => {
      question.style.height = 'auto';
      question.style.height = Math.min(Math.max(question.scrollHeight, 36), 120) + 'px';
      updateControls();
    });
    question.addEventListener('keydown', event => {
      if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        form?.requestSubmit();
      }
    });
  }
  if (major) {
    major.addEventListener('change', () => {
      userChangedMajor = true;
      resetScope();
    });
  }
  if (generated) generated.addEventListener('change', updateControls);
  if (catalogSearch) catalogSearch.addEventListener('input', filterCatalog);
  if (catalogRetry) catalogRetry.addEventListener('click', loadCatalog);
  if (newChatBtn) {
    newChatBtn.addEventListener('click', () => {
      restoreScopeHistory(true);
      question?.focus();
    });
  }

  document.addEventListener('workspace:account-change', event => {
    const newAccountId = event.detail?.account_id
      ? String(event.detail.account_id)
      : (typeof window !== 'undefined' && window.systemAuth?.account?.account_id
        ? String(window.systemAuth.account.account_id)
        : null);
    if (newAccountId !== activeAccountId) {
      activeAccountId = newAccountId;
      activeCsrfToken = '';
      lastResolvedCourseCode = null;
      if (config) resetScope();
    }
  });

  document.addEventListener('workspace:portal-data', event => {
    const program = event.detail?.profile?.program || document.getElementById('workspace-program')?.textContent;
    if (program) latestPortalProgram = program;
    if (config && !userChangedMajor && program && major) {
      const target = resolveProgramMajor(program);
      if (target && config.majors.some(item => item.id === target) && major.value !== target) {
        major.value = target;
        resetScope();
      }
    }
  });

  async function initialize() {
    try {
      const response = await fetch('/hus/config', {cache: 'no-store'});
      if (!response.ok) throw new Error('config_unavailable');
      const value = await response.json();
      const ids = new Set();
      if (!Array.isArray(value.majors) || value.majors.length !== 4
          || !value.majors.every(item => {
            if (!item || typeof item.id !== 'string' || !item.id || ids.has(item.id)
                || typeof item.label !== 'string' || !item.label
                || typeof item.version !== 'string' || !item.version) return false;
            ids.add(item.id);
            return true;
          })) throw new Error('invalid_config');
      config = value;
      if (major) {
        major.replaceChildren();
        for (const item of config.majors) {
          const option = document.createElement('option');
          option.value = item.id;
          option.textContent = item.label;
          major.appendChild(option);
        }
        let selectedMajorId = null;
        if (!userChangedMajor) {
          const currentProgram = latestPortalProgram || document.getElementById('workspace-program')?.textContent;
          const resolved = resolveProgramMajor(currentProgram);
          if (resolved && config.majors.some(item => item.id === resolved)) {
            selectedMajorId = resolved;
          }
        }
        if (!selectedMajorId) {
          const dataScience = config.majors.find(item => item.id === 'data_science');
          selectedMajorId = dataScience ? dataScience.id : config.majors[0]?.id;
        }
        if (selectedMajorId) major.value = selectedMajorId;
      }
      resetScope();
    } catch {
      config = null;
      if (major) {
        major.replaceChildren();
        const option = document.createElement('option');
        option.textContent = 'Dữ liệu chưa sẵn sàng';
        major.appendChild(option);
      }
      if (version) version.textContent = 'Không tải được';
      setStatus('Không tải được cấu hình dữ liệu HUS. Kiểm tra máy chủ rồi tải lại trang.', true);
      updateControls();
    }
  }

  function ensureInitialized() {
    if (initialized || initializing) return;
    const tabLookup = document.getElementById('tab-lookup');
    if (!tabLookup) return;
    const isActive = tabLookup.classList.contains('active')
      || (typeof location !== 'undefined' && location.hash === '#lookup');
    if (isActive) {
      initializing = true;
      initialize().finally(() => {
        initializing = false;
        initialized = true;
      });
    }
  }

  document.addEventListener('workspace:navigate', event => {
    if (event.detail === 'tab-lookup' && !initialized && !initializing) {
      initializing = true;
      initialize().finally(() => {
        initializing = false;
        initialized = true;
      });
    }
  });

  const tabBtn = document.getElementById('tab-btn-lookup');
  if (tabBtn) {
    tabBtn.addEventListener('click', () => {
      if (!initialized && !initializing) {
        initializing = true;
        initialize().finally(() => {
          initializing = false;
          initialized = true;
        });
      }
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', ensureInitialized);
  } else {
    ensureInitialized();
  }
}());
