/* Academic workspace integration for HUS RAG lookup ("Tra cứu thông tin"). */
(function () {
  'use strict';

  function searchable(text) {
    return String(text || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/gi, 'd').toLowerCase();
  }

  function isAI(citation) {
    return citation.evidence_kind === 'ai' || citation.content_origin === 'generated';
  }

  const OFFICIAL_PROGRAM_PAGE_HOST = 'mim.hus.vnu.edu.vn';
  const OFFICIAL_PROGRAM_PAGE_PATHS = new Set([
    '/vi/toanhoc',
    '/vi/toantin',
    '/vi/khmt-tt',
    '/vi/khoa-hoc-du-lieu',
  ]);
  const OFFICIAL_PROGRAM_PAGE_LABEL = 'Trang chương trình trên website Khoa';

  function citationURL(citation, origin) {
    if (!citation || isAI(citation) || typeof citation.open_url !== 'string') return null;
    const raw = citation.open_url;
    if (/\s|[\u0000-\u001f\u007f]/u.test(raw)) return null;
    try {
      const url = new URL(raw, origin);
      if (citation.evidence_kind === 'web') {
        if (citation.dataset === 'f2' && citation.source_id === 'canonical_f2'
            && url.hostname === 'github.com') return null;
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

  function citationSourcePageURL(citation, origin) {
    if (!citation || isAI(citation)) return null;
    const raw = citation.metadata?.source_page_url;
    if (typeof raw !== 'string' || !raw || /\s|[\u0000-\u001f\u007f]/u.test(raw)) return null;
    if (!/^https?:\/\//i.test(raw) || /[?#]/.test(raw) || raw.includes('@')
        || raw.includes('..') || raw.includes('\\')) return null;
    try {
      const url = new URL(raw);
      if (!['http:', 'https:'].includes(url.protocol)) return null;
      if (url.hostname !== OFFICIAL_PROGRAM_PAGE_HOST) return null;
      if (url.username || url.password || url.port) return null;
      if (!OFFICIAL_PROGRAM_PAGE_PATHS.has(url.pathname)) return null;
      if (url.search || url.hash) return null;
      const primary = citationURL(citation, origin);
      if (primary && url.href === primary) return null;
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
      attributes: {},
      children: [],
      setAttribute(name, value) {
        this.attributes[name] = String(value);
      },
      getAttribute(name) {
        return Object.prototype.hasOwnProperty.call(this.attributes, name)
          ? this.attributes[name]
          : null;
      },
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
    let activeGroupEl = null;
    let activeGroupDetailsEl = null;
    let activeOrderedList = null;
    let activeOrderedItem = null;
    let activeNestedList = null;
    let nestedBaseIndent = 0;
    let olHasChildBullets = false;
    let pendingBlankLine = false;

    function resetOrderedState() {
      activeOrderedList = null;
      activeOrderedItem = null;
      activeNestedList = null;
      nestedBaseIndent = 0;
      olHasChildBullets = false;
    }

    function hasFollowingOrderedItem(fromIndex) {
      for (let j = fromIndex + 1; j < lines.length; j++) {
        const nextTrimmed = lines[j].trim();
        if (!nextTrimmed || /^[-*]\s+/.test(nextTrimmed)) continue;
        return /^\d+\.\s+/.test(nextTrimmed);
      }
      return false;
    }

    function ensureGroupDetails() {
      if (!activeGroupDetailsEl && activeGroupEl) {
        activeGroupDetailsEl = createElement('div', 'rag-group-details');
        activeGroupEl.appendChild(activeGroupDetailsEl);
      }
      return activeGroupDetailsEl;
    }

    for (let i = 0; i < lines.length; i++) {
      const line = lines[i];
      const trimmed = line.trim();

      if (!trimmed) {
        currentList = null;
        currentPara = null;
        pendingBlankLine = true;
        if (inCourseCard && cardHasList) {
          inCourseCard = false;
          courseCardEl = null;
          resetOrderedState();
        }
        continue;
      }

      const headingMatch = /^(#{1,4})\s*(.*)$/.exec(trimmed);
      if (headingMatch) {
        currentList = null;
        currentPara = null;
        activeGroupEl = null;
        activeGroupDetailsEl = null;
        resetOrderedState();
        pendingBlankLine = false;
        const level = headingMatch[1].length;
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
          const h = createElement('h' + (level + 1), 'rag-heading rag-heading-' + level);
          h.innerHTML = formatInlineMarkdown(headingText);
          container.appendChild(h);
        }
        continue;
      }

      const groupMatch = /^Nhóm\s+([IVX]+(?:\.\d+)*)\s*[—–-]\s*(.+)$/i.exec(trimmed);
      if (groupMatch) {
        currentList = null;
        currentPara = null;
        inCourseCard = false;
        courseCardEl = null;
        cardHasList = false;
        resetOrderedState();
        pendingBlankLine = false;
        const key = groupMatch[1].trim();
        const title = groupMatch[2].trim();
        const dotCount = (key.match(/\./g) || []).length;
        const depth = dotCount === 0 ? 1 : dotCount === 1 ? 2 : 3;
        const groupEl = createElement('div', 'rag-group-item rag-group-level-' + depth);
        const titleEl = createElement('div', 'rag-group-title');
        titleEl.innerHTML =
          '<span class="rag-group-key">Nhóm ' + escapeHtml(key) + '</span> ' +
          '<span class="rag-group-sep">—</span> ' +
          '<span class="rag-group-name">' + formatInlineMarkdown(title) + '</span>';
        groupEl.appendChild(titleEl);
        container.appendChild(groupEl);
        activeGroupEl = groupEl;
        activeGroupDetailsEl = null;
        continue;
      }

      if (activeGroupEl) {
        if (/^(?:Tín chỉ tối thiểu nếu chọn|Tín chỉ được liệt kê|Số tín chỉ)\s*:/i.test(trimmed)) {
          currentList = null;
          currentPara = null;
          resetOrderedState();
          pendingBlankLine = false;
          const detailsEl = ensureGroupDetails();
          const metaEl = createElement('div', 'rag-group-meta');
          const rawSegments = trimmed.split(/\.\s+(?=[^.:]+:)/);
          const parsedChips = [];
          let allValid = rawSegments.length > 0;
          for (const seg of rawSegments) {
            const cleaned = seg.trim().replace(/\.$/, '').trim();
            const m = /^([^:]+):\s*(.+)$/.exec(cleaned);
            if (!m) {
              allValid = false;
              break;
            }
            parsedChips.push({ label: m[1].trim(), val: m[2].trim() });
          }
          if (allValid && parsedChips.length > 0) {
            for (const chipData of parsedChips) {
              const chipEl = createElement('span', 'rag-group-chip');
              chipEl.innerHTML =
                '<span class="rag-group-chip-label">' + escapeHtml(chipData.label) + ':</span> ' +
                '<strong class="rag-group-chip-value">' + formatInlineMarkdown(chipData.val) + '</strong>';
              metaEl.appendChild(chipEl);
            }
          } else {
            metaEl.innerHTML = formatInlineMarkdown(trimmed);
          }
          detailsEl.appendChild(metaEl);
          continue;
        }

        if (/^Ghi chú nguồn\s*:/i.test(trimmed)) {
          currentList = null;
          currentPara = null;
          resetOrderedState();
          pendingBlankLine = false;
          const detailsEl = ensureGroupDetails();
          const noteEl = createElement('div', 'rag-group-note');
          noteEl.innerHTML = formatInlineMarkdown(trimmed);
          detailsEl.appendChild(noteEl);
          continue;
        }

        // Any non-detail line closes activeGroupEl
        activeGroupEl = null;
        activeGroupDetailsEl = null;
      }

      const indent = line.replace(/\t/g, '  ').match(/^\s*/)[0].length;
      const listLevel = indent >= 4 ? 2 : indent >= 2 ? 1 : 0;

      const listMatch = /^[-*]\s+(.*)$/.exec(trimmed);
      if (listMatch) {
        const itemContent = listMatch[1].trim();
        const shouldNestInOrdered = Boolean(
          activeOrderedList &&
          activeOrderedItem &&
          (listLevel > 0 || !pendingBlankLine || olHasChildBullets || hasFollowingOrderedItem(i))
        );
        if (shouldNestInOrdered) {
          currentPara = null;
          if (!activeNestedList) {
            activeNestedList = createElement('ul', 'rag-content-list rag-nested-list');
            nestedBaseIndent = indent;
            activeOrderedItem.appendChild(activeNestedList);
          }
          const relIndent = Math.max(0, indent - nestedBaseIndent);
          const relLevel = relIndent >= 4 ? 2 : relIndent >= 2 ? 1 : 0;
          const li = createElement('li', relLevel > 0 ? 'rag-list-indent-' + relLevel : undefined);
          li.innerHTML = formatInlineMarkdown(itemContent);
          activeNestedList.appendChild(li);
          olHasChildBullets = true;
          pendingBlankLine = false;
          continue;
        }
        resetOrderedState();
        pendingBlankLine = false;
        currentPara = null;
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
        const li = createElement('li', listLevel > 0 ? 'rag-list-indent-' + listLevel : undefined);
        li.innerHTML = formatInlineMarkdown(itemContent);
        currentList.appendChild(li);
        continue;
      }

      const orderedMatch = /^(\d+)\.\s+(.*)$/.exec(trimmed);
      if (orderedMatch) {
        const orderedNum = parseInt(orderedMatch[1], 10);
        const itemContent = orderedMatch[2].trim();
        currentPara = null;
        pendingBlankLine = false;
        if (inCourseCard && courseCardEl) {
          cardHasList = true;
        }
        const listTarget = (inCourseCard && courseCardEl) ? courseCardEl : container;
        if (!activeOrderedList) {
          activeOrderedList = createElement('ol', 'rag-ordered-list');
          if (orderedNum !== 1) {
            activeOrderedList.setAttribute('start', String(orderedNum));
          }
          listTarget.appendChild(activeOrderedList);
          olHasChildBullets = false;
        }
        currentList = activeOrderedList;
        const li = createElement('li', listLevel > 0 ? 'rag-list-indent-' + listLevel : undefined);
        li.innerHTML = formatInlineMarkdown(itemContent);
        activeOrderedList.appendChild(li);
        activeOrderedItem = li;
        activeNestedList = null;
        nestedBaseIndent = 0;
        continue;
      }

      // If text line arrives after course card list is already built, exit course card
      if (inCourseCard && cardHasList) {
        inCourseCard = false;
        courseCardEl = null;
      }

      resetOrderedState();
      pendingBlankLine = false;
      currentList = null;
      const target = (inCourseCard && courseCardEl) ? courseCardEl : container;
      if (!currentPara) {
        currentPara = createElement('p', 'rag-para');
        currentPara.innerHTML = formatInlineMarkdown(trimmed);
        target.appendChild(currentPara);
      } else {
        currentPara.innerHTML += '<br>' + formatInlineMarkdown(trimmed);
      }
    }
  }

  function groupCitations(citations, origin) {
    if (!Array.isArray(citations) || !citations.length) return [];
    const groups = new Map();
    for (const citation of citations) {
      if (!citation || typeof citation !== 'object') continue;
      const url = citationURL(citation, origin);
      const sourcePageUrl = citationSourcePageURL(citation, origin);
      const scope = citation.metadata?.scope;
      const key = JSON.stringify([
        url, sourcePageUrl, citation.evidence_kind, citation.source_id, citationLabel(citation),
        citation.document_sha256, citation.pdf_page, citation.pdf_pages,
        citation.availability, citation.availability_note, citation.review_status,
        scope?.curriculum_version || citation.metadata?.program_version, scope?.program_variant,
        citation.metadata?.course_code,
      ]);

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

  const VERIFIED_AUDIT_BOILERPLATE = new Set([
    'Nguồn được duyệt trên Markdown; chưa đối chiếu PDF/DOCX gốc.',
    'Chỉ mô tả theo nguồn đã lưu; chưa xác minh hiệu lực hiện tại.',
    'Trạng thái: verified theo sign-off cấp dự án đã ghi trong nguồn; không phải chứng nhận của trường.',
    'Chỉ mô tả theo nguồn; không kết luận đủ điều kiện tốt nghiệp hoặc đăng ký học phần.',
    'Các nhóm cha/con và số liệu khác nhau được giữ riêng; không cộng hoặc tự sửa số liệu.',
    'Các nhóm cha/con và số liệu mâu thuẫn được giữ riêng; không cộng hoặc tự sửa số liệu.',
  ]);
  const VERIFIED_STATUS_LINE_PATTERN = /^Trạng thái (?:xác minh|review):\s*verified\b/i;

  function displayReply(reply, citations) {
    if (typeof reply !== 'string' || !reply) return reply;
    const lines = reply.trimEnd().split(/\r?\n/);
    if (Array.isArray(citations) && citations.length) {
      const ids = new Set(citations.map(citation => String(citation?.citation_id)));
      while (lines.length) {
        const line = lines.at(-1).trim();
        const footer = /^Nguồn \[(\d+)\]:/.exec(line);
        if (line && (!footer || !ids.has(footer[1]))) break;
        lines.pop();
      }
    }
    const filtered = lines.filter(line => {
      const trimmed = line.trim();
      if (!trimmed) return true;
      return !VERIFIED_AUDIT_BOILERPLATE.has(trimmed) && !VERIFIED_STATUS_LINE_PATTERN.test(trimmed);
    });
    const cleaned = filtered.join('\n').replace(/\n{3,}/g, '\n\n').trim();
    return cleaned || reply;
  }

  const FOLLOW_UP_PRONOUN_PATTERN = /(?:^|[^\p{L}\p{N}_])(?:môn|mon|học phần|hoc phan)\s+(?:đó|do|này|nay|đấy|day)(?:[^\p{L}\p{N}_]|$)/iu;
  const COURSE_CODE_PATTERN = /\b([A-Z]{3}\d{4}[A-Z]?)\b/;
  const NAMED_COURSE_PATTERN = /(?:^|[^\p{L}\p{N}_])(?:giải tích|giai tich|đại số|dai so|xác suất|xac suat|lập trình|lap trinh|cơ sở dữ liệu|co so du lieu|toán|toan|tin)\s+\d+/iu;

  function isFollowUpCourseQuery(text) {
    if (!text || typeof text !== 'string') return false;
    const trimmed = text.trim();
    if (/^(?:co )?kho(?: lam)? (?:khong|k|ko|kh|hong|hok|ha|a)[\s?!]*$/.test(searchable(trimmed))) return true;
    if (!FOLLOW_UP_PRONOUN_PATTERN.test(trimmed)) return false;
    // Exact F2 facts use the server's bounded checkpoint, not UI memory.
    if (/\b(?:tien quyet|tin chi|(?:may|bao nhieu) (?:tin|tc))\b/.test(searchable(trimmed))) return false;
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
    const codes = new Set(
      (citations || [])
        .filter(item => item?.metadata?.citation_role !== 'prerequisite_reference')
        .map(item => strictCourseCode(item?.metadata?.course_code))
        .filter(Boolean)
    );
    return codes.size === 1 ? codes.values().next().value : null;
  }

  const COURSE_CODE_EXACT_PATTERN = /^[A-Z]{3}\d{4}[A-Z]?$/;

  function strictCourseCode(value) {
    if (typeof value !== 'string') return null;
    const clean = value.trim().toUpperCase();
    return COURSE_CODE_EXACT_PATTERN.test(clean) ? clean : null;
  }

  function confirmedCourse(answer) {
    if (answer?.status !== 'answered' || answer.dataset === 'f1' || answer.facts?.program_id) return null;
    const facts = answer.facts || {};
    const codes = new Set([
      facts.course_code,
      ...(Array.isArray(facts.used_course_codes) ? facts.used_course_codes : []),
      ...Object.keys(facts.course_values || {}),
      ...(answer.citations || [])
        .filter(item => item?.metadata?.citation_role !== 'prerequisite_reference')
        .map(item => item?.metadata?.course_code),
    ].map(strictCourseCode).filter(Boolean));
    return codes.size === 1 ? codes.values().next().value : null;
  }

  const REVIEW_STATUS_LABELS = {
    verified: 'đã kiểm duyệt', include: 'đã kiểm duyệt nội dung', include_markdown: 'đã kiểm duyệt bản văn bản',
    draft_unverified: 'chưa xác minh', needs_review: 'chưa xác minh',
    official_document: 'tài liệu chính thức của Khoa',
  };

  function reviewStatusLabel(status) {
    return REVIEW_STATUS_LABELS[status] || status;
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {
      citationURL,
      citationSourcePageURL,
      citationLabel,
      escapeHtml,
      formatInlineMarkdown,
      renderSafeMarkdown,
      groupCitations,
      displayReply,
      reviewStatusLabel,
      isFollowUpCourseQuery,
      extractCourseCode,
      citedCourseCode,
      confirmedCourse,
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
  const historyPanel = document.getElementById('lookup-history');
  const historyToggle = document.getElementById('lookup-history-toggle');
  const historyCount = document.getElementById('lookup-history-count');
  const historyStatus = document.getElementById('lookup-history-status');
  const historyList = document.getElementById('lookup-history-list');
  const historyEmpty = document.getElementById('lookup-history-empty');
  const historyClose = document.getElementById('lookup-history-close');
  const drawerBackdrop = document.getElementById('lookup-drawer-backdrop');
  const narrowLayout = window.matchMedia?.('(max-width: 1099px)');
  const newChatBtn = document.getElementById('lookup-new-chat');

  const lookupIntro = [
    'Chào bạn! Mình là trợ lý Hỏi đáp HUS. Mình giúp bạn tra cứu thông tin về ngành học, chương trình đào tạo và học phần.',
    '',
    '- **Tìm hiểu ngành học.** Bạn có thể hỏi về mục tiêu đào tạo, chuẩn đầu ra và định hướng nghề nghiệp. Chẳng hạn, “Sinh viên ngành này có thể làm công việc gì sau khi tốt nghiệp?”',
    '- **Xem khung chương trình.** Mình có thể tra tổng số tín chỉ, các nhóm kiến thức và danh mục học phần. Bạn có thể hỏi “Chương trình gồm những nhóm kiến thức nào?”',
    '- **Tra thông tin học phần.** Hãy nhập mã hoặc tên đầy đủ của môn để hỏi về số tín chỉ và môn tiên quyết. Ví dụ, “MAT3507 có môn tiên quyết nào?”',
    '- **Tìm hiểu nội dung môn học.** Bạn có thể hỏi môn học gồm những chủ đề nào và sẽ học được gì. Nội dung AI tham khảo được đánh dấu riêng trong câu trả lời.',
    '',
    'Trước khi hỏi, hãy chọn ngành ở phía trên và xem phiên bản chương trình hiển thị bên cạnh. Khi câu trả lời có dẫn chứng, bạn có thể mở nguồn ở cuối tin nhắn để đối chiếu.',
  ].join('\n');

  let config = null;
  let busy = false;
  let openingBlankChat = false;
  let scopeGeneration = 0;
  let requestController = null;
  let conversationId = null;
  let sessions = [];
  let userChangedMajor = false;
  let latestPortalProgram = null;
  let initialized = false;
  let initializing = false;
  let activeAccountId = null;
  let activeSessionId = null; // one value per sign-in
  let activeCsrfToken = '';
  let currentConversation = [];
  let historyController = null;
  let lastResolvedCourseCode = null;
  let removal = null; // the history row asking to be deleted: {key, busy, error}
  const removedChats = new Set();

  // Which chat this tab had open, per programme, in this sign-in. Ids only, never message text.
  const OPEN_CHAT_KEY = 'hus-lookup-open-chat';

  function openChats() {
    try {
      const saved = JSON.parse(window.sessionStorage.getItem(OPEN_CHAT_KEY));
      if (activeSessionId && saved?.signIn === activeSessionId && saved.chats) return saved.chats;
    } catch { /* Blocked or damaged storage: start blank. */ }
    return {};
  }

  function rememberOpenChat(majorId) {
    if (!activeSessionId) return;
    try {
      window.sessionStorage.setItem(OPEN_CHAT_KEY, JSON.stringify(
        {signIn: activeSessionId, chats: {...openChats(), [majorId]: conversationId}}));
    } catch { /* Optional. */ }
  }

  function forgetOpenChats() {
    try { window.sessionStorage.removeItem(OPEN_CHAT_KEY); } catch { /* Optional. */ }
  }

  function chatKey(sessionId) {
    return activeAccountId + '/' + major.value + '/' + sessionId;
  }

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
    const deletingOpenChat = Boolean(removal?.busy) && removal.key === chatKey(conversationId);
    const locked = noMajor || !activeAccountId || busy || openingBlankChat || deletingOpenChat;
    if (major) major.disabled = noMajor;
    if (question) question.disabled = locked;
    if (generated) {
      generated.checked = true;
      generated.disabled = locked;
    }
    if (send) {
      send.disabled = locked || !question.value.trim();
      send.setAttribute('aria-label', busy ? 'Đang trả lời' : 'Gửi');
    }
    if (newChatBtn) newChatBtn.disabled = locked;
    if (form) form.setAttribute('aria-busy', String(busy));
    if (historyToggle) historyToggle.disabled = !activeAccountId || noMajor;
    if (historyList) historyList.inert = busy || openingBlankChat;
  }

  function setHistoryOpen(open) {
    if (!historyPanel || !historyToggle) return;
    historyPanel.hidden = !open;
    historyToggle.setAttribute('aria-expanded', String(open));
    drawerBackdrop.hidden = !open || !narrowLayout?.matches;
    if (!open && removal && !removal.busy) {
      removal = null;
      renderSessions();
    }
  }

  function historyButton(className, focusKey, text, onClick) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = className;
    button.dataset.focus = focusKey;
    button.textContent = text;
    button.addEventListener('click', onClick);
    return button;
  }

  function focusHistory(focusKey) {
    [...historyList.querySelectorAll('[data-focus]')].find(node => node.dataset.focus === focusKey)?.focus();
  }

  function askDelete(session) {
    if (removal?.busy) return;
    removal = {key: chatKey(session.id), busy: false, error: ''};
    renderSessions();
    focusHistory('keep:' + session.id);
  }

  function keepChat(session) {
    if (removal?.busy) return;
    removal = null;
    renderSessions();
    focusHistory('delete:' + session.id);
  }

  async function deleteChat(session) {
    const job = removal;
    const selected = currentMajor();
    if (!job || job.busy || !selected || busy || openingBlankChat) return;
    const accountId = activeAccountId;
    job.busy = true;
    job.error = '';
    renderSessions();
    updateControls();
    let failure = '';
    try {
      const params = new URLSearchParams({major: selected.id});
      // Without an id the server deletes the default thread: only the legacy row (id null) is that thread.
      if (session.id !== null) params.set('conversation_id', session.id);
      const response = await fetch('/hus/chat/history?' + params, {method: 'DELETE',
        headers: {'X-CSRF-Token': getCsrfToken()}, credentials: 'same-origin', cache: 'no-store'});
      if (response.status === 401) failure = 'Vui lòng đăng nhập lại để sử dụng trợ lý tra cứu HUS.';
      else if (!response.ok) throw new Error('http_' + response.status);
    } catch {
      failure = 'Không xóa được đoạn chat. Bạn thử lại sau.';
    }
    job.busy = false;
    if (failure) {
      job.error = failure;
      renderSessions();
      updateControls();
      return;
    }
    if (removal === job) removal = null;
    removedChats.add(job.key);
    const sameScope = activeAccountId === accountId && currentMajor()?.id === selected.id;
    const index = sessions.findIndex(item => chatKey(item.id) === job.key);
    sessions = sessions.filter(item => !removedChats.has(chatKey(item.id)));
    const neighbour = sessions[Math.min(Math.max(index, 0), sessions.length - 1)];
    renderSessions();
    updateControls();
    if (!sameScope) return;
    if (session.id === conversationId) await restoreScopeHistory(crypto.randomUUID(), false);
    // Only move focus if the person has not gone somewhere else meanwhile.
    if (historyPanel.hidden || !(historyPanel.contains(document.activeElement)
        || document.activeElement === document.body)) return;
    if (neighbour) focusHistory('open:' + neighbour.id);
    else document.getElementById('lookup-history-new')?.focus();
  }

  function deleteConfirmation(session) {
    const box = document.createElement('div');
    box.className = 'lookup-session-confirm';
    box.setAttribute('role', 'group');
    box.setAttribute('aria-label', 'Xóa đoạn chat: ' + session.title);
    const prompt = document.createElement('p');
    prompt.textContent = removal.busy ? 'Đang xóa…' : removal.error || 'Xóa đoạn chat này?';
    if (removal.error) prompt.setAttribute('role', 'alert');
    const remove = historyButton('lookup-session-remove', 'remove:' + session.id, 'Xóa', () => deleteChat(session));
    const keep = historyButton('lookup-session-keep', 'keep:' + session.id, 'Giữ lại', () => keepChat(session));
    // aria-disabled, not disabled: a disabled button would drop keyboard focus mid-request.
    remove.setAttribute('aria-disabled', String(removal.busy));
    keep.setAttribute('aria-disabled', String(removal.busy));
    box.append(prompt, remove, keep);
    return box;
  }

  function renderSessions() {
    if (!historyList) return;
    const focused = historyList.contains(document.activeElement) ? document.activeElement.dataset.focus : null;
    historyList.replaceChildren();
    historyCount.hidden = sessions.length === 0;
    historyCount.textContent = String(sessions.length);
    historyEmpty.hidden = sessions.length !== 0;
    historyStatus.textContent = sessions.length ? sessions.length + ' đoạn chat' : 'Chưa có đoạn chat';
    for (const session of sessions) {
      const row = document.createElement('li');
      row.className = 'lookup-session-item';
      row.classList.toggle('is-active', session.id === conversationId);
      const asking = removal?.key === chatKey(session.id);
      const button = historyButton('lookup-session-select', 'open:' + session.id, '', () => {
        if (removal?.busy && asking) return;
        if (!removal?.busy) removal = null;
        if (narrowLayout?.matches) setHistoryOpen(false);
        restoreScopeHistory(session.id).then(() => question?.focus());
      });
      const title = document.createElement('span');
      title.className = 'lookup-session-title';
      title.textContent = session.title;
      button.append(title);
      row.append(button);
      if (asking) {
        row.classList.add('is-confirming');
        row.append(deleteConfirmation(session));
        row.addEventListener('keydown', event => {
          if (event.key !== 'Escape') return;
          event.preventDefault();
          event.stopPropagation(); // Escape again closes the drawer
          keepChat(session);
        });
      } else {
        const remove = historyButton('lookup-session-delete', 'delete:' + session.id, '×', () => askDelete(session));
        remove.setAttribute('aria-label', 'Xóa đoạn chat: ' + session.title);
        remove.title = 'Xóa đoạn chat';
        row.append(remove);
      }
      historyList.append(row);
    }
    if (focused) focusHistory(focused);
  }

  async function loadSessions(majorId, epoch) {
    try {
      const params = new URLSearchParams({major: majorId});
      const response = await fetch('/hus/chat/sessions?' + params, {
        credentials: 'same-origin', cache: 'no-store',
      });
      if (!response.ok) return;
      const data = await response.json();
      if (epoch === scopeGeneration && Array.isArray(data)) {
        sessions = data.filter(item => !removedChats.has(chatKey(item.id)));
        renderSessions();
      }
    } catch {
      if (epoch === scopeGeneration && historyStatus) historyStatus.textContent = 'Không tải được lịch sử.';
    }
  }

  function appendCitation(container, citation) {
    if (!citation || typeof citation !== 'object') return;
    const ai = isAI(citation);
    const card = document.createElement('details');
    card.open = true;
    card.className = 'rag-citation' + (ai ? ' rag-citation-ai' : '');
    const heading = document.createElement('summary');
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
    const content = document.createElement('div');
    const details = [];
    if (citation.pdf_page) details.push('Trang ' + citation.pdf_page);
    if (ai) details.push('Nội dung tham khảo do AI sinh; không phải nguồn chính thức.');
    else if (!url) details.push(citation.availability_note || 'Chưa có liên kết nguồn khả dụng.');
    if (citation.review_status) details.push('Trạng thái nguồn: ' + reviewStatusLabel(citation.review_status));
    if (details.length) {
      const detail = document.createElement('p');
      detail.className = 'rag-citation-detail';
      detail.textContent = details.join(' · ');
      content.appendChild(detail);
    }
    const sourcePageUrl = citationSourcePageURL(citation, window.location.origin);
    if (sourcePageUrl) {
      const pageRow = document.createElement('p');
      pageRow.className = 'rag-citation-detail rag-citation-source-page';
      const pageLink = document.createElement('a');
      pageLink.href = sourcePageUrl;
      pageLink.target = '_blank';
      pageLink.rel = 'noopener noreferrer';
      pageLink.textContent = OFFICIAL_PROGRAM_PAGE_LABEL;
      pageRow.appendChild(pageLink);
      content.appendChild(pageRow);
    }
    card.appendChild(content);
    container.appendChild(card);
  }

  function appendMessage(role, reply, citations = [], generationMode = 'extractive', live = false) {
    if (!messages) return;
    const article = document.createElement('article');
    article.className = 'rag-message rag-message-' + role;
    const body = document.createElement('div');
    body.className = 'rag-message-content';
    const label = document.createElement('span');
    label.className = 'sr-only';
    label.textContent = role === 'user' ? 'Bạn' : 'Hỏi đáp HUS';
    body.append(label);
    const isAssistant = role === 'assistant';
    if (isAssistant && generationMode === 'grounded_llm') {
      const speaker = document.createElement('p');
      speaker.className = 'rag-message-speaker';
      const badge = document.createElement('span');
      badge.className = 'rag-badge-llm';
      badge.textContent = 'Trợ lý AI HUS';
      speaker.appendChild(badge);
      body.append(speaker);
    }
    const text = document.createElement(isAssistant ? 'div' : 'p');
    text.className = 'rag-message-text';
    if (isAssistant) {
      renderSafeMarkdown(displayReply(reply, citations), text);
    } else {
      text.textContent = reply;
    }
    if (reply === lookupIntro) text.setAttribute('data-ui-copy', ''); // the page's own words; replies keep theirs
    body.append(text);
    if (Array.isArray(citations) && citations.length) {
      const sources = document.createElement('div');
      sources.className = 'rag-citations';
      sources.setAttribute('aria-label', 'Dẫn chứng');
      const origin = typeof window !== 'undefined' ? window.location.origin : 'http://127.0.0.1:8000';
      const uniqueCitations = groupCitations(citations, origin);
      for (const citation of uniqueCitations) appendCitation(sources, citation);
      body.appendChild(sources);
    }
    article.append(body);
    messages.appendChild(article);
    messages.scrollTop = messages.scrollHeight;
    if (live && isAssistant) {
      showAnswerStart(article);
      window.workspaceMotion?.revealGroup(text.children, 'message', {withinViewport: false});
      window.workspaceMotion?.reveal(body.querySelector('.rag-citations'), 'lift', 160);
    } else if (live) window.workspaceMotion?.reveal(article, 'message');
  }

  // A long new answer must not start above the view: its first lines can carry a notice.
  function showAnswerStart(article) {
    const top = article.getBoundingClientRect().top;
    const hidden = messages.getBoundingClientRect().top - top;
    if (hidden <= 0) return;
    const above = article.previousElementSibling;
    const peek = above ? Math.min(top - above.getBoundingClientRect().top, 56) : 0;
    messages.scrollTop -= hidden + peek;
  }

  function renderConversation(msgList, selected) {
    if (!messages) return;
    messages.replaceChildren();
    if (!msgList || !msgList.length) {
      if (selected) {
        appendMessage('assistant', lookupIntro);
        messages.scrollTop = 0;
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
      if (window.systemAuth.account?.session_id) activeSessionId = String(window.systemAuth.account.session_id);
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
          activeSessionId = data.account.session_id ? String(data.account.session_id) : null;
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
      const params = new URLSearchParams({major: majorId});
      if (conversationId) params.set('conversation_id', conversationId);
      const res = await fetch('/hus/chat/history?' + params, {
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

  async function restoreScopeHistory(selectedId = null, readExisting = true, resetSessions = false) {
    const epoch = ++scopeGeneration;
    requestController?.abort();
    requestController = null;
    historyController?.abort();
    historyController = null;
    const selected = currentMajor();
    if (version) version.textContent = selected?.version || 'Chưa có dữ liệu';
    if (question) question.value = '';
    if (resetSessions) {
      sessions = [];
      removal = null;
      setHistoryOpen(false);
    }
    conversationId = selectedId;
    currentConversation = [];
    lastResolvedCourseCode = null;
    renderConversation([], selected);
    renderSessions();
    busy = Boolean(selected);
    updateControls();
    if (!selected) return;

    try {
      await resolveAccountId();
      if (epoch !== scopeGeneration) return;
      if (!activeAccountId) {
        setStatus('Vui lòng đăng nhập để sử dụng trợ lý tra cứu HUS.', true);
        return;
      }
      if (resetSessions) {
        await loadSessions(selected.id, epoch);
        if (epoch !== scopeGeneration) return;
        // Reload in the same sign-in: the chat that was open. Anything else: a blank one.
        // A blank chat has an id of its own and is not listed until its first question.
        const saved = openChats()[selected.id];
        const usable = typeof saved === 'string'
          || (saved === null && sessions.some(session => session.id === null));
        conversationId = usable ? saved : crypto.randomUUID();
        renderSessions();
      }
      rememberOpenChat(selected.id);
      setStatus('Đoạn chat mới · ngành ' + selected.label + '.');
      if (readExisting) await syncHistoryWithServer(selected.id);
    } finally {
      if (epoch === scopeGeneration) {
        busy = false;
        updateControls();
      }
    }
  }

  function resetScope() {
    restoreScopeHistory(null, true, true);
  }

  async function submit(event) {
    event?.preventDefault();
    if (!question) return;
    const text = question.value.trim();
    const selected = currentMajor();
    if (!selected || !activeAccountId || !text || busy || openingBlankChat) return;
    const epoch = scopeGeneration;
    const controller = new AbortController();
    requestController = controller;
    const payload = {question: text, major: selected.id,
      version: selected.version, allow_generated_reference: true};
    if (isFollowUpCourseQuery(text) && lastResolvedCourseCode) {
      payload.course_code = lastResolvedCourseCode;
    }
    appendMessage('user', text, [], 'extractive', true);
    recordTurn('user', text);
    question.value = '';
    question.style.height = '36px';
    busy = true;
    updateControls();
    const typing = document.createElement('div');
    typing.className = 'lookup-typing';
    typing.setAttribute('aria-hidden', 'true');
    for (let index = 0; index < 3; index++) typing.append(document.createElement('i'));
    messages.append(typing);
    messages.scrollTop = messages.scrollHeight;
    setStatus('Đang tìm thông tin trong dữ liệu của ngành đã chọn…');
    try {
      const params = new URLSearchParams();
      if (conversationId) params.set('conversation_id', conversationId);
      const path = params.size ? '/hus/chat?' + params : '/hus/chat';
      const response = await fetch(path, {method: 'POST',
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
      typing.remove();
      appendMessage('assistant', result.reply, citations, generationMode, true);
      recordTurn('assistant', result.reply, citations, generationMode);
      if (!sessions.some(session => session.id === conversationId)) loadSessions(selected.id, epoch);
      if (result.hus_answer?.status === 'answered') {
        const found = confirmedCourse(result.hus_answer);
        if (found) lastResolvedCourseCode = found;
        else if (result.hus_answer.dataset === 'f1' || result.hus_answer.facts?.program_id
            || (Array.isArray(result.hus_answer.facts?.used_course_codes)
                && result.hus_answer.facts.used_course_codes.length > 1)) {
          lastResolvedCourseCode = null;
        }
      }
      if (result.mode === 'basic_chat') {
        setStatus('Đã phản hồi hội thoại.');
      } else if (result.hus_answer?.status === 'needs_clarification') {
        setStatus('Cần làm rõ câu hỏi; xem hướng dẫn trong phản hồi.');
      } else if (['busy', 'provider_error'].includes(result.hus_answer?.diagnostic?.code)) {
        setStatus('Trợ lý đang bận. Bạn gửi lại câu hỏi sau ít phút.');
      } else if (result.hus_answer?.status === 'no_information') {
        setStatus('Chưa có thông tin đủ căn cứ trong phạm vi đã chọn.');
      } else if (result.hus_answer?.status === 'answered') {
        if (result.hus_answer.facts?.field === 'prerequisites'
            && result.hus_answer.facts?.prerequisite_status === 'unknown') {
          setStatus('Đã đối chiếu nguồn. Điều kiện tiên quyết vẫn chưa rõ.');
        } else if (Array.isArray(result.hus_answer.facts?.parts)) {
          setStatus('Đã trả lời từng ý; xem ghi chú nguồn trong mỗi phần.');
        } else if (result.generation_mode === 'ai_knowledge') {
          setStatus('AI trả lời bằng kiến thức chung, chưa có trong dữ liệu tra cứu.');
        } else if (result.hus_answer.dataset === 'f3' && result.hus_answer.facts?.course_source === 'official') {
          setStatus('Đã trả lời theo đề cương, tài liệu của Khoa.');
        } else if (result.hus_answer.dataset === 'f3') {
          setStatus('Kiến thức tham khảo từ AI.');
        } else if (result.hus_answer.dataset === 'f2') {
          setStatus('Đã trả lời theo bảng chương trình đào tạo của ngành đã chọn.');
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
        setStatus(unavailable ? 'Tra cứu HUS đang tạm dừng. Các chức năng khác vẫn dùng bình thường. Vui lòng thử lại sau.'
          : 'Không nhận được câu trả lời. Bạn có thể nhập và gửi lại câu hỏi.', true);
      }
    } finally {
      typing.remove();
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
  historyToggle?.addEventListener('click', () => {
    const open = historyPanel.hidden;
    setHistoryOpen(open);
    if (open && currentMajor()) loadSessions(currentMajor().id, scopeGeneration);
  });
  function closeHistory() {
    setHistoryOpen(false);
    historyToggle?.focus();
  }
  historyClose?.addEventListener('click', closeHistory);
  drawerBackdrop?.addEventListener('click', closeHistory);
  narrowLayout?.addEventListener('change', () => {
    if (historyPanel) setHistoryOpen(!historyPanel.hidden);
  });
  document.getElementById('tab-lookup')?.addEventListener('keydown', event => {
    if (event.key === 'Escape' && historyPanel && !historyPanel.hidden) closeHistory();
  });
  function openBlankChat() {
    if (openingBlankChat) return;
    openingBlankChat = true;
    requestController?.abort();
    requestController = null;
    busy = false;
    updateControls();
    const generation = scopeGeneration;
    const update = () => {
      openingBlankChat = false;
      if (generation !== scopeGeneration) { updateControls(); return; }
      setHistoryOpen(false);
      restoreScopeHistory(crypto.randomUUID(), false).then(() => {
        window.workspaceMotion?.reveal(messages?.firstElementChild, 'message');
        question?.focus();
      });
    };
    if (window.workspaceMotion) window.workspaceMotion.transitionOut(messages, update);
    else update();
  }
  newChatBtn?.addEventListener('click', openBlankChat);
  document.getElementById('lookup-history-new')?.addEventListener('click', openBlankChat);

  document.addEventListener('workspace:account-change', event => {
    const newAccountId = event.detail?.account_id
      ? String(event.detail.account_id)
      : (typeof window !== 'undefined' && window.systemAuth?.account?.account_id
        ? String(window.systemAuth.account.account_id)
        : null);
    const newSessionId = newAccountId
      ? String(event.detail?.session_id || window.systemAuth?.account?.session_id || '') || null
      : null;
    if (!newAccountId) forgetOpenChats();
    if (newAccountId !== activeAccountId || (newSessionId && newSessionId !== activeSessionId)) {
      activeAccountId = newAccountId;
      activeSessionId = newSessionId;
      activeCsrfToken = '';
      lastResolvedCourseCode = null;
      if (config) resetScope();
    }
  });

  document.addEventListener('workspace:portal-data', event => {
    const program = event.detail?.profile?.program || document.getElementById('workspace-program')?.textContent;
    if (program) latestPortalProgram = program;
    if (!initialized && !initializing && document.getElementById('tab-lookup')) {
      initializing = true;
      initialize().finally(() => {
        initializing = false;
        initialized = true;
      });
      return;
    }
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
      if (!response.ok) throw new Error(response.status === 503 ? 'http_503' : 'config_unavailable');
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
    } catch (error) {
      config = null;
      if (major) {
        major.replaceChildren();
        const option = document.createElement('option');
        option.textContent = 'Dữ liệu chưa sẵn sàng';
        major.appendChild(option);
      }
      if (version) version.textContent = 'Không tải được';
      setStatus(error.message === 'http_503'
        ? 'Tra cứu HUS đang tạm dừng. Các chức năng khác vẫn dùng bình thường. Vui lòng tải lại trang sau ít phút.'
        : 'Không tải được cấu hình dữ liệu HUS. Kiểm tra máy chủ rồi tải lại trang.', true);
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
