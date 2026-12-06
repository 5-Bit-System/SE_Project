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

  const VALID_HUS_MAJORS = new Set(['mathematics', 'mathematics_informatics', 'computer_science', 'data_science']);
  const VALID_HUS_DATASETS = new Set(['f1', 'f2', 'f3']);
  const COURSE_CODE_EXACT_PATTERN = /^[A-Z]{3}\d{4}[A-Z]?$/;
  const PER_REQUEST_CHUNK_ID_PATTERN = /^f3_\d+$/i;
  const MAX_RECENT_TURNS = 2;
  const MAX_TURN_QUESTION_CHARS = 600;
  const MAX_TURN_REPLY_CHARS = 1200;
  const MAX_EVIDENCE_IDS = 6;
  const MAX_RELEASE_ID_CHARS = 100;
  const STABLE_CHUNK_ID_PATTERN = /^[A-Za-z0-9_.:-]{1,100}$/;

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

  function isStableChunkId(value) {
    if (typeof value !== 'string') return false;
    const clean = value.trim();
    if (!STABLE_CHUNK_ID_PATTERN.test(clean)) return false;
    if (PER_REQUEST_CHUNK_ID_PATTERN.test(clean)) return false;
    return true;
  }

  function normalizeEvidenceIds(rawIds) {
    if (!Array.isArray(rawIds)) return [];
    const seen = new Set();
    const out = [];
    for (const item of rawIds) {
      if (!isStableChunkId(item)) continue;
      const clean = item.trim();
      if (seen.has(clean)) continue;
      seen.add(clean);
      out.push(clean);
      if (out.length >= MAX_EVIDENCE_IDS) break;
    }
    return out;
  }

  function extractEvidenceIds(citations) {
    if (!Array.isArray(citations)) return [];
    return normalizeEvidenceIds(citations.map(item => item?.metadata?.chunk_id));
  }

  function normalizeTurnContext(raw) {
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
    const major = typeof raw.major === 'string' ? raw.major.trim() : '';
    const version = typeof raw.version === 'string' ? raw.version.trim() : '';
    const releaseId = typeof raw.release_id === 'string' ? raw.release_id.trim() : '';
    if (!VALID_HUS_MAJORS.has(major) || !version || version.length > 80
        || !releaseId || releaseId.length > MAX_RELEASE_ID_CHARS) {
      return null;
    }
    let dataset = null;
    if (raw.dataset != null) {
      if (typeof raw.dataset !== 'string' || !VALID_HUS_DATASETS.has(raw.dataset)) return null;
      dataset = raw.dataset;
    }
    const courseCode = strictCourseCode(raw.course_code);
    return {
      major,
      version,
      release_id: releaseId,
      dataset,
      course_code: dataset === 'f1' ? null : courseCode,
      evidence_ids: normalizeEvidenceIds(raw.evidence_ids),
    };
  }

  function buildTurnContextFromResponse(result, scope, {resetCourse = false} = {}) {
    if (!result || typeof result !== 'object' || result.mode !== 'hus_rag') return null;
    const ans = result.hus_answer;
    if (!ans || typeof ans !== 'object') return null;
    if (!['answered', 'needs_clarification', 'no_information'].includes(ans.status)) return null;
    if (!scope || typeof scope !== 'object') return null;
    const major = typeof scope.major === 'string' ? scope.major.trim() : '';
    const version = typeof scope.version === 'string' ? scope.version.trim() : '';
    if (!VALID_HUS_MAJORS.has(major) || !version || version.length > 80) return null;
    if (ans.major != null && ans.major !== major) return null;
    const releaseId = typeof ans.release_id === 'string' ? ans.release_id.trim() : '';
    if (!releaseId || releaseId.length > MAX_RELEASE_ID_CHARS) return null;
    const scopeReleaseId = typeof scope.release_id === 'string' ? scope.release_id.trim() : '';
    if (scopeReleaseId && releaseId !== scopeReleaseId) return null;
    let dataset = null;
    if (ans.dataset != null) {
      if (typeof ans.dataset !== 'string' || !VALID_HUS_DATASETS.has(ans.dataset)) return null;
      dataset = ans.dataset;
    }
    // Browser stores selected curriculum version even for F1 source editions;
    // reject mismatched curriculum versions for F2/F3 responses.
    if ((dataset === 'f2' || dataset === 'f3') && typeof ans.version === 'string'
        && ans.version.trim() && ans.version.trim() !== version) {
      return null;
    }
    const courseCode = resetCourse ? null : confirmedCourse(ans);
    return {
      major,
      version,
      release_id: releaseId,
      dataset,
      course_code: courseCode,
      evidence_ids: extractEvidenceIds(ans.citations),
    };
  }

  function truncateTurnText(text, maxLen) {
    if (typeof text !== 'string') return '';
    const clean = text.trim();
    if (!clean) return '';
    if (clean.length <= maxLen) return clean;
    return Array.from(clean).slice(0, maxLen).join('').trimEnd();
  }

  function buildRecentTurns(conversation, scope) {
    if (!Array.isArray(conversation) || conversation.length < 2) return [];
    if (!scope || typeof scope !== 'object') return [];
    const expectedMajor = typeof scope.major === 'string' ? scope.major.trim() : '';
    const expectedVersion = typeof scope.version === 'string' ? scope.version.trim() : '';
    const expectedReleaseId = typeof scope.release_id === 'string' ? scope.release_id.trim() : '';
    if (!VALID_HUS_MAJORS.has(expectedMajor) || !expectedVersion) return [];

    const turns = [];
    for (let i = 0; i < conversation.length - 1; i++) {
      const userMsg = conversation[i];
      const assistantMsg = conversation[i + 1];
      if (userMsg?.role !== 'user' || assistantMsg?.role !== 'assistant') continue;
      i += 1;
      const ctx = normalizeTurnContext(assistantMsg.context);
      if (!ctx) continue;
      if (ctx.major !== expectedMajor || ctx.version !== expectedVersion) continue;
      if (expectedReleaseId && ctx.release_id !== expectedReleaseId) continue;
      const q = truncateTurnText(messageText(userMsg), MAX_TURN_QUESTION_CHARS);
      const r = truncateTurnText(displayReply(messageText(assistantMsg), assistantMsg.citations), MAX_TURN_REPLY_CHARS);
      if (!q || !r) continue;
      turns.push({question: q, reply: r, context: ctx});
    }
    if (!turns.length) return [];
    let scoped = turns;
    if (!expectedReleaseId && turns.length > 1) {
      const latestRelease = turns[turns.length - 1].context.release_id;
      scoped = turns.filter(t => t.context.release_id === latestRelease);
    }
    return scoped.slice(-MAX_RECENT_TURNS);
  }

  function buildChatPayload({question: text, selected, config: cfg, conversation, lastResolvedCourseCode: activeCode}) {
    const allowRewrite = cfg?.llm_rewrite_available === true;
    const isGroundedRag = cfg?.answer_policy === 'grounded_rag';
    const payload = {
      question: text,
      major: selected.id,
      version: selected.version,
      allow_generated_reference: true,
      allow_llm_rewrite: allowRewrite,
    };
    if (activeCode && isGroundedRag) {
      payload.course_context = {
        major: selected.id,
        version: selected.version,
        course_code: activeCode,
      };
    } else if (isFollowUpCourseQuery(text) && activeCode) {
      payload.course_code = activeCode;
    }
    if (isGroundedRag && allowRewrite) {
      const recentTurns = buildRecentTurns(conversation, {
        major: selected.id,
        version: selected.version,
        release_id: cfg?.release_id || null,
      });
      if (recentTurns.length) {
        payload.recent_turns = recentTurns;
      }
    }
    return payload;
  }

  function normalizeStoredMessage(raw) {
    if (!raw || typeof raw !== 'object') return null;
    const role = raw.role === 'user' ? 'user' : 'assistant';
    const msg = {
      role,
      text: messageText(raw),
      citations: Array.isArray(raw.citations) ? raw.citations : [],
      generation_mode: raw.generation_mode || null,
      timestamp: raw.timestamp || null,
    };
    if (role === 'assistant' && raw.context != null) {
      const ctx = normalizeTurnContext(raw.context);
      if (ctx) msg.context = ctx;
    }
    return msg;
  }

  function deriveSessionTitle(text) {
    const clean = String(text || '').replace(/\s+/g, ' ').trim();
    if (!clean) return 'Đoạn chat mới';
    if (clean.length <= 60) return clean;
    return clean.slice(0, 57).trimEnd() + '…';
  }

  function generateSessionId() {
    if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
      return crypto.randomUUID();
    }
    return 'chat_' + Date.now().toString(36) + '_' + Math.random().toString(36).slice(2, 10);
  }

  function messageText(msg) {
    if (!msg || typeof msg !== 'object') return '';
    if (typeof msg.text === 'string') return msg.text;
    if (typeof msg.reply === 'string') return msg.reply;
    return '';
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
      isFollowUpCourseQuery,
      extractCourseCode,
      citedCourseCode,
      confirmedCourse,
      deriveSessionTitle,
      generateSessionId,
      extractEvidenceIds,
      normalizeTurnContext,
      buildTurnContextFromResponse,
      buildRecentTurns,
      buildChatPayload,
      normalizeStoredMessage,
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

  const HISTORY_PREF_KEY = 'hus_lookup_history_open';
  const ACTIVE_TAB_SESSION_PREFIX = 'hus_lookup_active_session:';
  const LOOKUP_INTRO_MESSAGE = [
    'Chào bạn! Mình là trợ lý Hỏi đáp HUS. Mình giúp bạn tra cứu thông tin về ngành học, chương trình đào tạo và học phần.',
    '',
    '- **Tìm hiểu ngành học.** Bạn có thể hỏi về mục tiêu đào tạo, chuẩn đầu ra và định hướng nghề nghiệp. Chẳng hạn, “Sinh viên ngành này có thể làm công việc gì sau khi tốt nghiệp?”',
    '- **Xem khung chương trình.** Mình có thể tra tổng số tín chỉ, các nhóm kiến thức và danh mục học phần. Bạn có thể hỏi “Chương trình gồm những nhóm kiến thức nào?”',
    '- **Tra thông tin học phần.** Hãy nhập mã hoặc tên đầy đủ của môn để hỏi về số tín chỉ và môn tiên quyết. Ví dụ, “MAT3507 có môn tiên quyết nào?”',
    '- **Tìm hiểu nội dung môn học.** Bạn có thể hỏi môn học gồm những chủ đề nào và sẽ học được gì. Nội dung AI tham khảo được đánh dấu riêng trong câu trả lời.',
    '',
    'Trước khi hỏi, hãy chọn ngành ở phía trên và xem phiên bản chương trình hiển thị bên cạnh. Khi câu trả lời có dẫn chứng, bạn có thể mở nguồn ở cuối tin nhắn để đối chiếu.',
  ].join('\n');

  const tabLookup = document.getElementById('tab-lookup');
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
  const historyClose = document.getElementById('lookup-history-close');
  const historyCount = document.getElementById('lookup-history-count');
  const historyStatus = document.getElementById('lookup-history-status');
  const historyList = document.getElementById('lookup-history-list');
  const historyEmpty = document.getElementById('lookup-history-empty');
  const historyNewBtn = document.getElementById('lookup-history-new');
  const historyClearAllBtn = document.getElementById('lookup-history-clear-all');
  const drawerBackdrop = document.getElementById('lookup-drawer-backdrop');
  const newChatBtn = document.getElementById('lookup-new-chat');

  let config = null;
  let busy = false;
  let openingBlankChat = false;
  let scopeGeneration = 0;
  let sessionLoadGeneration = 0;
  let requestController = null;
  let userChangedMajor = false;
  let latestPortalProgram = null;
  let initialized = false;
  let initializing = false;
  let activeAccountId = null;
  let activeAuthSessionId = null;
  let authHydrated = false;
  let cachedCsrfToken = '';
  let activeSessionId = null;
  let sessionsList = [];
  let currentConversation = [];
  let lastResolvedCourseCode = null;
  let historyOpen = false;
  let lastDrawerTrigger = null;
  let clearAllConfirmTimer = null;
  let accountWriteController = null;
  const sessionWriteQueues = new Map();

  function isDrawerViewport() {
    return typeof matchMedia === 'function' && matchMedia('(max-width: 1099px)').matches;
  }

  function getCsrfToken() {
    return (typeof window !== 'undefined' && window.systemAuth?.csrf) || cachedCsrfToken || '';
  }

  function readStoragePref(key) {
    try {
      return localStorage.getItem(key) === 'true';
    } catch {
      return false;
    }
  }

  function writeStoragePref(key, value) {
    try {
      localStorage.setItem(key, value ? 'true' : 'false');
    } catch {
      /* Storage unavailable */
    }
  }

  function updateDrawerBackdrop() {
    if (!drawerBackdrop) return;
    const showBackdrop = isDrawerViewport() && historyOpen;
    drawerBackdrop.hidden = !showBackdrop;
  }

  function setHistoryOpen(open, {persist = true, focus = false} = {}) {
    historyOpen = Boolean(open);
    if (historyPanel) historyPanel.hidden = !historyOpen;
    if (historyToggle) historyToggle.setAttribute('aria-expanded', String(historyOpen));
    if (persist && !isDrawerViewport()) writeStoragePref(HISTORY_PREF_KEY, historyOpen);
    if (historyOpen) lastDrawerTrigger = historyToggle;
    updateDrawerBackdrop();
    if (focus && historyOpen) {
      historyClose?.focus();
    }
  }

  function closeOpenDrawers({restoreFocus = false} = {}) {
    const trigger = lastDrawerTrigger;
    if (historyOpen) setHistoryOpen(false, {persist: !isDrawerViewport()});
    if (restoreFocus && trigger) trigger.focus();
  }

  function applyInitialPanelPreferences() {
    if (isDrawerViewport()) {
      setHistoryOpen(false, {persist: false});
      return;
    }
    setHistoryOpen(readStoragePref(HISTORY_PREF_KEY), {persist: false});
  }

  function updateLastResolvedCourseFromConversation(convo) {
    if (!convo || !convo.length) {
      lastResolvedCourseCode = null;
      return;
    }
    for (let i = convo.length - 1; i >= 0; i--) {
      if (convo[i].role === 'assistant') {
        const ctx = normalizeTurnContext(convo[i].context);
        if (ctx) {
          const selected = currentMajor();
          const sameScope = selected
            && ctx.major === selected.id
            && ctx.version === selected.version
            && (!config?.release_id || ctx.release_id === config.release_id);
          lastResolvedCourseCode = sameScope ? ctx.course_code : null;
          return;
        }
        // Older turns without structured context only establish a course via a single cited code.
        lastResolvedCourseCode = citedCourseCode(convo[i].citations);
        return;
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
    const unavailable = !currentMajor();
    const locked = busy || openingBlankChat;
    if (major) major.disabled = unavailable;
    if (question) question.disabled = unavailable || locked;
    if (generated) {
      generated.checked = true;
      generated.disabled = unavailable || locked;
    }
    if (send) {
      send.disabled = unavailable || locked || !question.value.trim();
      send.setAttribute('aria-label', busy ? 'Đang trả lời' : 'Gửi');
    }
    if (form) form.setAttribute('aria-busy', String(busy));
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
    const sourcePageUrl = citationSourcePageURL(citation, window.location.origin);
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
    else if (citation.availability_note && citation.availability !== 'available') {
      details.push(citation.availability_note);
    } else if (!url && !sourcePageUrl) details.push('Chưa có liên kết nguồn khả dụng.');
    if (citation.review_status) details.push('Trạng thái nguồn: ' + citation.review_status);
    if (details.length) {
      const detail = document.createElement('p');
      detail.className = 'rag-citation-detail';
      detail.textContent = details.join(' · ');
      content.appendChild(detail);
    }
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
    const safeReply = typeof reply === 'string' ? displayReply(reply, citations) : '';
    const article = document.createElement('article');
    article.className = 'rag-message rag-message-' + role;
    const isAssistant = role === 'assistant';
    const body = document.createElement('div');
    body.className = 'rag-message-content';
    const srSpeaker = document.createElement('span');
    srSpeaker.className = 'sr-only';
    srSpeaker.textContent = isAssistant ? 'Hỏi đáp HUS' : 'Bạn';
    body.appendChild(srSpeaker);
    const isLLM = isAssistant && generationMode === 'grounded_llm';
    if (isLLM) {
      const speaker = document.createElement('p');
      speaker.className = 'rag-message-speaker';
      const badge = document.createElement('span');
      badge.className = 'rag-badge-llm';
      badge.textContent = 'Trợ lý AI HUS';
      speaker.appendChild(badge);
      body.appendChild(speaker);
    }
    const text = document.createElement(isAssistant ? 'div' : 'p');
    text.className = 'rag-message-text';
    if (isAssistant) {
      renderSafeMarkdown(safeReply, text);
    } else {
      text.textContent = safeReply;
    }
    body.appendChild(text);
    if (Array.isArray(citations) && citations.length) {
      const sources = document.createElement('div');
      sources.className = 'rag-citations';
      sources.setAttribute('aria-label', 'Dẫn chứng');
      const origin = typeof window !== 'undefined' ? window.location.origin : 'http://127.0.0.1:8000';
      const uniqueCitations = groupCitations(citations, origin);
      for (const citation of uniqueCitations) appendCitation(sources, citation);
      body.appendChild(sources);
    }
    article.appendChild(body);
    messages.appendChild(article);
    messages.scrollTop = messages.scrollHeight;
    if (live && isAssistant) {
      window.workspaceMotion?.revealGroup(text.children, 'message', {withinViewport: false});
      window.workspaceMotion?.reveal(body.querySelector('.rag-citations'), 'lift', 160);
    } else if (live) window.workspaceMotion?.reveal(article, 'message');
  }

  /* ── Session Storage (Tab Login Session) & LocalStorage Cache ── */

  function getSessionsStorageKey(majorId) {
    const accountKey = activeAccountId || 'guest';
    return `hus_chat_sessions_v2_${accountKey}_${majorId}`;
  }

  function getLegacyHistoryStorageKey(majorId) {
    const accountKey = activeAccountId || 'guest';
    return `hus_chat_history_${accountKey}_${majorId}`;
  }

  function getActiveTabSessionKey(majorId) {
    const accountKey = activeAccountId || 'guest';
    const authKey = activeAuthSessionId || 'default';
    return `${ACTIVE_TAB_SESSION_PREFIX}${accountKey}:${authKey}:${majorId}`;
  }

  function readActiveTabSessionId(majorId) {
    try {
      return sessionStorage.getItem(getActiveTabSessionKey(majorId)) || null;
    } catch {
      return null;
    }
  }

  function writeActiveTabSessionId(majorId, sessionId) {
    try {
      const key = getActiveTabSessionKey(majorId);
      if (sessionId) sessionStorage.setItem(key, sessionId);
      else sessionStorage.removeItem(key);
    } catch {
      /* sessionStorage unavailable */
    }
  }

  function clearAllActiveTabSessions() {
    try {
      const keysToRemove = [];
      for (let i = 0; i < sessionStorage.length; i++) {
        const key = sessionStorage.key(i);
        if (key && key.startsWith(ACTIVE_TAB_SESSION_PREFIX)) {
          keysToRemove.push(key);
        }
      }
      for (const key of keysToRemove) sessionStorage.removeItem(key);
    } catch {
      /* sessionStorage unavailable */
    }
  }

  function loadLocalSessions(majorId) {
    try {
      const raw = localStorage.getItem(getSessionsStorageKey(majorId));
      if (raw) {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed)) return parsed;
      }
      // Graceful one-time client fallback migration from legacy flat localStorage
      const legacyRaw = localStorage.getItem(getLegacyHistoryStorageKey(majorId));
      if (legacyRaw) {
        const legacyMsgs = JSON.parse(legacyRaw);
        if (Array.isArray(legacyMsgs) && legacyMsgs.length) {
          const normalized = legacyMsgs.map(normalizeStoredMessage).filter(Boolean);
          const firstUser = normalized.find(m => m.role === 'user');
          const lastMsg = normalized[normalized.length - 1];
          const now = new Date().toISOString();
          const migrated = [{
            session_id: 'legacy-local',
            major: majorId,
            title: firstUser ? deriveSessionTitle(firstUser.text) : 'Lịch sử trước đây',
            created_at: normalized[0]?.timestamp || now,
            updated_at: lastMsg?.timestamp || now,
            message_count: normalized.length,
            preview: lastMsg ? deriveSessionTitle(lastMsg.text) : '',
            messages: normalized,
          }];
          saveLocalSessions(majorId, migrated);
          return migrated;
        }
      }
    } catch {
      /* Storage unavailable */
    }
    return [];
  }

  function saveLocalSessions(majorId, list) {
    try {
      localStorage.setItem(getSessionsStorageKey(majorId), JSON.stringify(list));
    } catch {
      /* Quota exceeded or private browsing */
    }
  }

  function upsertLocalSession(majorId, sessionSummary, msgs = null) {
    const stored = loadLocalSessions(majorId);
    const idx = stored.findIndex(item => item.session_id === sessionSummary.session_id);
    const existing = idx >= 0 ? stored[idx] : null;
    const updated = {
      session_id: sessionSummary.session_id,
      major: majorId,
      title: sessionSummary.title || existing?.title || 'Đoạn chat mới',
      created_at: sessionSummary.created_at || existing?.created_at || new Date().toISOString(),
      updated_at: sessionSummary.updated_at || new Date().toISOString(),
      message_count: typeof sessionSummary.message_count === 'number'
        ? sessionSummary.message_count
        : (Array.isArray(msgs) ? msgs.length : (existing?.message_count || 0)),
      preview: sessionSummary.preview != null ? sessionSummary.preview : (existing?.preview || ''),
      messages: Array.isArray(msgs) ? msgs : (existing?.messages || []),
    };
    if (idx >= 0) stored[idx] = updated;
    else stored.unshift(updated);
    stored.sort((a, b) => String(b.updated_at || '').localeCompare(String(a.updated_at || '')));
    saveLocalSessions(majorId, stored);
    return updated;
  }

  function removeLocalSession(majorId, sessionId) {
    const stored = loadLocalSessions(majorId).filter(item => item.session_id !== sessionId);
    saveLocalSessions(majorId, stored);
  }

  function clearLocalSessions(majorId) {
    try {
      localStorage.removeItem(getSessionsStorageKey(majorId));
      localStorage.removeItem(getLegacyHistoryStorageKey(majorId));
    } catch {
      /* Storage unavailable */
    }
  }

  function formatSessionTime(iso) {
    if (!iso) return '';
    try {
      const date = new Date(iso);
      if (Number.isNaN(date.getTime())) return '';
      const now = new Date();
      const sameDay = date.getFullYear() === now.getFullYear()
        && date.getMonth() === now.getMonth()
        && date.getDate() === now.getDate();
      const hh = String(date.getHours()).padStart(2, '0');
      const mm = String(date.getMinutes()).padStart(2, '0');
      if (sameDay) return `${hh}:${mm}`;
      const dd = String(date.getDate()).padStart(2, '0');
      const mo = String(date.getMonth() + 1).padStart(2, '0');
      return `${dd}/${mo} ${hh}:${mm}`;
    } catch {
      return '';
    }
  }

  function resetClearAllConfirm() {
    if (clearAllConfirmTimer) {
      clearTimeout(clearAllConfirmTimer);
      clearAllConfirmTimer = null;
    }
    if (historyClearAllBtn) {
      delete historyClearAllBtn.dataset.confirm;
      historyClearAllBtn.textContent = 'Xóa tất cả';
    }
  }

  function renderSessionList() {
    if (!historyList) return;
    resetClearAllConfirm();
    historyList.replaceChildren();
    const count = sessionsList.length;

    if (historyCount) {
      historyCount.textContent = String(count);
      historyCount.hidden = count === 0;
    }
    if (historyStatus) {
      historyStatus.textContent = count ? `${count} phiên đã lưu` : 'Chưa có phiên nào';
    }
    if (historyEmpty) {
      historyEmpty.hidden = count > 0;
    }
    if (historyClearAllBtn) {
      historyClearAllBtn.hidden = count === 0;
    }

    for (const session of sessionsList) {
      const li = document.createElement('li');
      const isActive = session.session_id === activeSessionId;
      li.className = 'lookup-session-item' + (isActive ? ' is-active' : '');
      li.dataset.sessionId = session.session_id;

      const selectBtn = document.createElement('button');
      selectBtn.type = 'button';
      selectBtn.className = 'lookup-session-select';
      if (isActive) selectBtn.setAttribute('aria-current', 'true');

      const titleSpan = document.createElement('span');
      titleSpan.className = 'lookup-session-title';
      titleSpan.textContent = session.title || 'Đoạn chat mới';

      const metaSpan = document.createElement('span');
      metaSpan.className = 'lookup-session-meta';
      const metaParts = [];
      const timeLabel = formatSessionTime(session.updated_at || session.created_at);
      if (timeLabel) metaParts.push(timeLabel);
      if (typeof session.message_count === 'number' && session.message_count > 0) {
        metaParts.push(`${session.message_count} tin nhắn`);
      }
      metaSpan.textContent = metaParts.join(' · ') || 'Phiên đã lưu';

      selectBtn.append(titleSpan, metaSpan);
      selectBtn.addEventListener('click', () => {
        openSession(session.session_id);
      });

      const deleteBtn = document.createElement('button');
      deleteBtn.type = 'button';
      deleteBtn.className = 'lookup-session-delete';
      deleteBtn.textContent = '×';
      deleteBtn.setAttribute('aria-label', `Xóa phiên ${session.title || 'Đoạn chat mới'}`);
      deleteBtn.title = 'Xóa phiên này';
      deleteBtn.addEventListener('click', event => {
        event.stopPropagation();
        deleteSession(session.session_id);
      });

      li.append(selectBtn, deleteBtn);
      historyList.appendChild(li);
    }
  }

  function renderConversation(msgList, selected) {
    if (!messages) return;
    messages.replaceChildren();
    if (!msgList || !msgList.length) {
      if (selected) {
        appendMessage('assistant', LOOKUP_INTRO_MESSAGE);
        messages.scrollTop = 0;
      }
      return;
    }
    for (const msg of msgList) {
      appendMessage(msg.role, messageText(msg), msg.citations || [], msg.generation_mode || 'extractive');
    }
    messages.scrollTop = messages.scrollHeight;
  }

  function applyAuthIdentity(nextAccountId, nextAuthSessionId) {
    if (!authHydrated) {
      authHydrated = true;
      activeAccountId = nextAccountId;
      activeAuthSessionId = nextAuthSessionId;
      return false;
    }
    const accountChanged = nextAccountId !== activeAccountId;
    const sessionChanged = Boolean(nextAuthSessionId !== activeAuthSessionId && (nextAuthSessionId || activeAuthSessionId));
    if (accountChanged || sessionChanged) {
      accountWriteController?.abort();
      accountWriteController = null;
      sessionWriteQueues.clear();
      clearAllActiveTabSessions();
      activeAccountId = nextAccountId;
      activeAuthSessionId = nextAuthSessionId;
      activeSessionId = null;
      sessionsList = [];
      currentConversation = [];
      lastResolvedCourseCode = null;
      return true;
    }
    return false;
  }

  async function resolveAccountContext() {
    if (typeof window !== 'undefined' && window.systemAuth?.ready) {
      try {
        await window.systemAuth.ready;
      } catch {
        /* Auth refresh failed or guest mode */
      }
    }
    const authAccount = typeof window !== 'undefined' ? window.systemAuth?.account : null;
    if (authAccount?.account_id) {
      const nextAccountId = String(authAccount.account_id);
      const nextAuthSessionId = authAccount.session_id ? String(authAccount.session_id) : null;
      if (window.systemAuth?.csrf) cachedCsrfToken = window.systemAuth.csrf;
      applyAuthIdentity(nextAccountId, nextAuthSessionId);
      return activeAccountId;
    }
    if (typeof window !== 'undefined' && window.systemAuth && window.systemAuth.account === null) {
      applyAuthIdentity(null, null);
      return null;
    }
    try {
      const res = await fetch('/auth/session', {credentials: 'same-origin', cache: 'no-store'});
      if (res.ok) {
        const data = await res.json();
        if (data.csrf_token) cachedCsrfToken = data.csrf_token;
        if (data.authenticated && data.account?.account_id) {
          const nextAccountId = String(data.account.account_id);
          const nextAuthSessionId = data.account.session_id ? String(data.account.session_id) : null;
          applyAuthIdentity(nextAccountId, nextAuthSessionId);
        } else {
          applyAuthIdentity(null, null);
        }
      }
    } catch {
      /* Offline or guest */
    }
    return activeAccountId;
  }

  async function fetchSessionsForMajor(majorId, epoch) {
    if (!activeAccountId) {
      const local = loadLocalSessions(majorId);
      if (epoch !== scopeGeneration) return;
      sessionsList = local.map(({messages: _msgs, ...summary}) => summary);
      renderSessionList();
      return;
    }
    try {
      const res = await fetch(`/hus/chat/sessions?major=${encodeURIComponent(majorId)}`, {
        credentials: 'same-origin',
        cache: 'no-store',
      });
      if (!res.ok) throw new Error('sessions_unavailable');
      const data = await res.json();
      if (epoch !== scopeGeneration) return;
      const serverSessions = Array.isArray(data.sessions) ? data.sessions : [];
      sessionsList = serverSessions;
      // Keep localStorage cache metadata aligned for offline fallback
      const localById = new Map(loadLocalSessions(majorId).map(s => [s.session_id, s]));
      const mergedLocal = serverSessions.map(s => ({
        ...s,
        messages: localById.get(s.session_id)?.messages || [],
      }));
      saveLocalSessions(majorId, mergedLocal);
      renderSessionList();
    } catch {
      if (epoch !== scopeGeneration) return;
      const local = loadLocalSessions(majorId);
      sessionsList = local.map(({messages: _msgs, ...summary}) => summary);
      renderSessionList();
    }
  }

  async function openSession(sessionId, {fromRestore = false} = {}) {
    const selected = currentMajor();
    if (!selected || !sessionId) return;
    requestController?.abort();
    requestController = null;
    busy = false;
    const epoch = scopeGeneration;
    const loadEpoch = ++sessionLoadGeneration;
    const majorId = selected.id;

    let loadedMessages = null;
    if (activeAccountId) {
      try {
        const res = await fetch(
          `/hus/chat/sessions/${encodeURIComponent(sessionId)}?major=${encodeURIComponent(majorId)}`,
          {credentials: 'same-origin', cache: 'no-store'},
        );
        if (res.ok) {
          const data = await res.json();
          if (epoch !== scopeGeneration || loadEpoch !== sessionLoadGeneration) return;
          loadedMessages = Array.isArray(data.messages)
            ? data.messages.map(normalizeStoredMessage).filter(Boolean)
            : [];
          upsertLocalSession(majorId, {
            session_id: data.session_id || sessionId,
            title: data.title,
            created_at: data.created_at,
            updated_at: data.updated_at,
            message_count: loadedMessages.length,
          }, loadedMessages);
        } else if (res.status === 404) {
          if (epoch !== scopeGeneration || loadEpoch !== sessionLoadGeneration) return;
          writeActiveTabSessionId(majorId, null);
          if (fromRestore) {
            activeSessionId = null;
            currentConversation = [];
            lastResolvedCourseCode = null;
            renderConversation([], selected);
            renderSessionList();
          }
          return;
        }
      } catch {
        /* Fallback to localStorage below */
      }
    }

    if (epoch !== scopeGeneration || loadEpoch !== sessionLoadGeneration) return;

    if (loadedMessages === null) {
      const localSession = loadLocalSessions(majorId).find(s => s.session_id === sessionId);
      if (!localSession) {
        writeActiveTabSessionId(majorId, null);
        if (fromRestore) {
          activeSessionId = null;
          currentConversation = [];
          lastResolvedCourseCode = null;
          renderConversation([], selected);
          renderSessionList();
        }
        return;
      }
      loadedMessages = (localSession.messages || []).map(normalizeStoredMessage).filter(Boolean);
    }

    activeSessionId = sessionId;
    writeActiveTabSessionId(majorId, sessionId);
    currentConversation = loadedMessages;
    renderConversation(currentConversation, selected);
    updateLastResolvedCourseFromConversation(currentConversation);
    renderSessionList();
    updateControls();
    if (isDrawerViewport() && historyOpen) {
      setHistoryOpen(false, {persist: false});
    }
    setStatus('Đã mở lại phiên trò chuyện đã lưu.');
  }

  function startNewBlankSession({announce = true} = {}) {
    const selected = currentMajor();
    requestController?.abort();
    requestController = null;
    busy = false;
    sessionLoadGeneration += 1;
    activeSessionId = null;
    currentConversation = [];
    lastResolvedCourseCode = null;
    if (generated) generated.checked = true;
    if (question) {
      question.value = '';
      question.style.height = '36px';
    }
    if (selected) {
      writeActiveTabSessionId(selected.id, null);
      renderConversation([], selected);
      if (announce) {
        setStatus('Đã mở đoạn chat mới cho ngành ' + selected.label + '.');
      }
    }
    renderSessionList();
    updateControls();
    if (isDrawerViewport() && historyOpen) {
      setHistoryOpen(false, {persist: false});
    }
  }

  async function deleteSession(sessionId) {
    const selected = currentMajor();
    if (!selected || !sessionId) return;
    const majorId = selected.id;
    const deletingActive = activeSessionId === sessionId;

    sessionsList = sessionsList.filter(item => item.session_id !== sessionId);
    removeLocalSession(majorId, sessionId);
    if (deletingActive) {
      startNewBlankSession({announce: false});
    } else {
      renderSessionList();
    }
    setStatus('Đã xóa phiên trò chuyện.');

    if (activeAccountId) {
      try {
        await fetch(
          `/hus/chat/sessions/${encodeURIComponent(sessionId)}?major=${encodeURIComponent(majorId)}`,
          {
            method: 'DELETE',
            headers: {'X-CSRF-Token': getCsrfToken()},
            credentials: 'same-origin',
          },
        );
      } catch {
        /* Best-effort sync */
      }
    }
  }

  async function clearAllSessions() {
    const selected = currentMajor();
    if (!selected) return;
    const majorId = selected.id;
    resetClearAllConfirm();
    sessionsList = [];
    clearLocalSessions(majorId);
    startNewBlankSession({announce: false});
    setStatus('Đã xóa toàn bộ lịch sử phiên chat của ngành ' + selected.label + '.');

    if (activeAccountId) {
      try {
        await fetch(`/hus/chat/sessions?major=${encodeURIComponent(majorId)}`, {
          method: 'DELETE',
          headers: {'X-CSRF-Token': getCsrfToken()},
          credentials: 'same-origin',
        });
      } catch {
        /* Best-effort sync */
      }
    }
  }

  function recordTurn(role, text, citations = [], generationMode = null, context = null) {
    const selected = currentMajor();
    if (!selected) return;
    const majorId = selected.id;
    const now = new Date().toISOString();

    if (!activeSessionId) {
      activeSessionId = generateSessionId();
      writeActiveTabSessionId(majorId, activeSessionId);
    }
    const targetSessionId = activeSessionId;
    const targetAccountId = activeAccountId;
    const normalizedContext = role === 'assistant' ? normalizeTurnContext(context) : null;

    const entry = {
      role,
      text,
      citations: citations || [],
      generation_mode: generationMode || null,
      timestamp: now,
    };
    if (normalizedContext) {
      entry.context = normalizedContext;
    }
    currentConversation.push(entry);

    // Optimistic session summary update in sidebar & localStorage
    const existingIdx = sessionsList.findIndex(item => item.session_id === targetSessionId);
    const existing = existingIdx >= 0 ? sessionsList[existingIdx] : null;
    const needsAutoTitle = !existing || !existing.title || existing.title === 'Đoạn chat mới';
    const nextTitle = (role === 'user' && needsAutoTitle)
      ? deriveSessionTitle(text)
      : (existing?.title || 'Đoạn chat mới');
    const summary = {
      session_id: targetSessionId,
      major: majorId,
      title: nextTitle,
      created_at: existing?.created_at || now,
      updated_at: now,
      message_count: currentConversation.length,
      preview: deriveSessionTitle(text),
    };
    if (existingIdx >= 0) sessionsList.splice(existingIdx, 1);
    sessionsList.unshift(summary);
    upsertLocalSession(majorId, summary, currentConversation);
    renderSessionList();

    if (targetAccountId) {
      if (!accountWriteController) accountWriteController = new AbortController();
      const writeSignal = accountWriteController.signal;
      const prevQueue = sessionWriteQueues.get(targetSessionId) || Promise.resolve();
      const nextPromise = prevQueue.then(async () => {
        if (activeAccountId !== targetAccountId || writeSignal.aborted) return;
        try {
          const res = await fetch(
            `/hus/chat/sessions/${encodeURIComponent(targetSessionId)}/messages`,
            {
              method: 'POST',
              headers: {
                'Content-Type': 'application/json',
                'X-CSRF-Token': getCsrfToken(),
              },
              credentials: 'same-origin',
              signal: writeSignal,
              body: JSON.stringify(normalizedContext
                ? {
                  major: majorId,
                  role,
                  text,
                  citations: citations || [],
                  generation_mode: generationMode || null,
                  timestamp: entry.timestamp,
                  context: normalizedContext,
                }
                : {
                  major: majorId,
                  role,
                  text,
                  citations: citations || [],
                  generation_mode: generationMode || null,
                  timestamp: entry.timestamp,
                }),
            },
          );
          if (!res.ok) return;
          const data = await res.json();
          if (activeAccountId !== targetAccountId || writeSignal.aborted) return;
          const curMajor = currentMajor();
          if (!curMajor || curMajor.id !== majorId) return;
          const idx = sessionsList.findIndex(item => item.session_id === targetSessionId);
          if (idx >= 0) {
            if (typeof data.title === 'string' && data.title.trim()) {
              sessionsList[idx].title = data.title.trim();
            }
            if (typeof data.count === 'number') {
              sessionsList[idx].message_count = data.count;
            }
            upsertLocalSession(majorId, sessionsList[idx]);
            renderSessionList();
          }
        } catch {
          /* Local cache preserves session while offline or aborted */
        }
      });
      sessionWriteQueues.set(targetSessionId, nextPromise);
    }
  }

  async function restoreScopeHistory(forceBlank = false) {
    scopeGeneration += 1;
    sessionLoadGeneration += 1;
    const epoch = scopeGeneration;
    requestController?.abort();
    requestController = null;
    busy = false;
    if (generated) generated.checked = true;
    if (question) {
      question.value = '';
      question.style.height = '36px';
    }
    const selected = currentMajor();
    if (version) version.textContent = selected?.version || 'Chưa có dữ liệu';
    if (!selected) {
      if (messages) messages.replaceChildren();
      sessionsList = [];
      renderSessionList();
      updateControls();
      return;
    }

    await resolveAccountContext();
    if (epoch !== scopeGeneration) return;

    const majorId = selected.id;
    const savedTabSessionId = forceBlank ? null : readActiveTabSessionId(majorId);

    if (forceBlank) {
      writeActiveTabSessionId(majorId, null);
    }

    // Start fresh blank chat immediately by default (and ALWAYS on fresh login / re-login)
    activeSessionId = null;
    currentConversation = [];
    lastResolvedCourseCode = null;
    renderConversation([], selected);

    // Load session list for Session History panel
    const sessionsPromise = fetchSessionsForMajor(majorId, epoch);

    if (savedTabSessionId) {
      // Same browser tab & same login session reloaded (F5) -> restore the active tab's session
      await openSession(savedTabSessionId, {fromRestore: true});
    } else {
      setStatus(forceBlank
        ? 'Đã mở đoạn chat mới cho ngành ' + selected.label + '.'
        : 'Đoạn chat mới · ngành ' + selected.label + '.');
    }

    await sessionsPromise;
    if (epoch !== scopeGeneration) return;
    renderSessionList();
    updateControls();
  }

  function resetScope() {
    restoreScopeHistory(false);
  }

  async function submit(event) {
    event.preventDefault();
    if (!question) return;
    const text = question.value.trim();
    const selected = currentMajor();
    if (!selected || !text || busy || openingBlankChat) return;
    const epoch = scopeGeneration;
    const loadEpoch = sessionLoadGeneration;
    const controller = new AbortController();
    requestController = controller;
    const payload = buildChatPayload({
      question: text,
      selected,
      config,
      conversation: currentConversation,
      lastResolvedCourseCode,
    });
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
      const response = await fetch('/hus/chat', {method: 'POST',
        headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
        signal: controller.signal, cache: 'no-store'});
      const resetCourse = response.headers.get('X-HUS-Reset-Course-Context') === '1';
      if (epoch === scopeGeneration && loadEpoch === sessionLoadGeneration && requestController === controller && resetCourse) {
        lastResolvedCourseCode = null;
      }
      if (!response.ok) throw new Error('http_' + response.status);
      const result = await response.json();
      if (epoch !== scopeGeneration || loadEpoch !== sessionLoadGeneration || requestController !== controller) return;
      if (!['basic_chat', 'hus_rag'].includes(result.mode) || typeof result.reply !== 'string'
          || !result.reply.trim()) throw new Error('invalid_response');
      const citations = result.mode === 'hus_rag' ? result.hus_answer?.citations : [];
      const generationUsed = result.generation?.used === true || result.interpretation?.used === true;
      const generationMode = (generationUsed || result.generation_mode === 'grounded_llm')
        ? 'grounded_llm'
        : 'extractive';
      const turnContext = buildTurnContextFromResponse(
        result,
        {
          major: selected.id,
          version: selected.version,
          release_id: config?.release_id || null,
        },
        {resetCourse},
      );
      typing.remove();
      appendMessage('assistant', result.reply, citations, generationMode, true);
      recordTurn('assistant', result.reply, citations, generationMode, turnContext);
      if (resetCourse) {
        lastResolvedCourseCode = null;
      } else if (result.hus_answer?.status === 'answered') {
        lastResolvedCourseCode = confirmedCourse(result.hus_answer);
      }
      if (result.mode === 'basic_chat') {
        setStatus('Đã phản hồi hội thoại.');
      } else if (result.hus_answer?.status === 'needs_clarification') {
        setStatus('Cần làm rõ câu hỏi; xem hướng dẫn trong phản hồi.');
      } else if (result.hus_answer?.status === 'no_information') {
        setStatus('Chưa có thông tin đủ căn cứ trong phạm vi đã chọn.');
      } else if (result.hus_answer?.status === 'answered') {
        if (['prerequisites', 'credits_and_prerequisites'].includes(result.hus_answer.facts?.field)
            && result.hus_answer.facts?.prerequisite_status === 'unknown') {
          setStatus('Đã đối chiếu nguồn. Điều kiện tiên quyết vẫn chưa rõ.');
        } else {
          setStatus('');
        }
      } else {
        throw new Error('invalid_response');
      }
    } catch (error) {
      if (epoch !== scopeGeneration || loadEpoch !== sessionLoadGeneration || requestController !== controller || error.name === 'AbortError') return;
      const unavailable = error.message === 'http_503';
      setStatus(unavailable ? 'Dữ liệu HUS chưa sẵn sàng. Hãy kiểm tra máy chủ trước khi hỏi lại.'
        : 'Không nhận được câu trả lời. Bạn có thể nhập và gửi lại câu hỏi.', true);
    } finally {
      typing.remove();
      if (epoch === scopeGeneration && loadEpoch === sessionLoadGeneration && requestController === controller) {
        requestController = null;
        busy = false;
        updateControls();
        question.focus();
      }
    }
  }

  /* ── Event Bindings ── */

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

  if (historyToggle) {
    historyToggle.addEventListener('click', () => {
      setHistoryOpen(!historyOpen, {persist: true, focus: !historyOpen});
    });
  }
  if (historyClose) {
    historyClose.addEventListener('click', () => {
      setHistoryOpen(false, {persist: true});
      historyToggle?.focus();
    });
  }
  if (drawerBackdrop) {
    drawerBackdrop.addEventListener('click', () => {
      closeOpenDrawers({restoreFocus: true});
    });
  }
  if (tabLookup) {
    tabLookup.addEventListener('keydown', event => {
      if (event.key === 'Escape' && historyOpen) {
        const insidePanel = historyPanel?.contains(document.activeElement);
        if (isDrawerViewport() || insidePanel) {
          event.preventDefault();
          closeOpenDrawers({restoreFocus: true});
        }
      }
    });
  }
  window.addEventListener('resize', () => {
    updateDrawerBackdrop();
  });

  function openBlankChat() {
    if (openingBlankChat) return;
    openingBlankChat = true;
    requestController?.abort();
    requestController = null;
    updateControls();
    const generation = scopeGeneration, loadGeneration = sessionLoadGeneration;
    const update = () => {
      openingBlankChat = false;
      if (generation !== scopeGeneration || loadGeneration !== sessionLoadGeneration) { updateControls(); return; }
      startNewBlankSession({announce: true});
      window.workspaceMotion?.reveal(messages.firstElementChild, 'message');
      question?.focus();
    };
    if (window.workspaceMotion) window.workspaceMotion.transitionOut(messages, update);
    else update();
  }
  newChatBtn?.addEventListener('click', openBlankChat);
  historyNewBtn?.addEventListener('click', openBlankChat);
  if (historyClearAllBtn) {
    historyClearAllBtn.addEventListener('click', () => {
      if (historyClearAllBtn.dataset.confirm === 'true') {
        clearAllSessions();
        return;
      }
      historyClearAllBtn.dataset.confirm = 'true';
      historyClearAllBtn.textContent = 'Xác nhận xóa?';
      clearAllConfirmTimer = setTimeout(resetClearAllConfirm, 4000);
    });
  }

  document.addEventListener('workspace:vnu-login', () => {
    clearAllActiveTabSessions();
    activeSessionId = null;
    currentConversation = [];
    lastResolvedCourseCode = null;
    if (config) restoreScopeHistory(true);
  });

  document.addEventListener('workspace:account-change', event => {
    const detail = event.detail;
    const authAccount = detail?.account_id ? detail : (typeof window !== 'undefined' ? window.systemAuth?.account : null);
    const newAccountId = authAccount?.account_id ? String(authAccount.account_id) : null;
    const newAuthSessionId = authAccount?.session_id ? String(authAccount.session_id) : null;
    if (typeof window !== 'undefined' && window.systemAuth?.csrf) {
      cachedCsrfToken = window.systemAuth.csrf;
    }
    const changed = applyAuthIdentity(newAccountId, newAuthSessionId);
    if (changed && config) {
      restoreScopeHistory(true);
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
    if (tabLookup) startInitialize();
  });

  async function initialize() {
    applyInitialPanelPreferences();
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

  function startInitialize() {
    if (initialized || initializing) return;
    initializing = true;
    initialize().finally(() => {
      initializing = false;
      initialized = true;
    });
  }

  function ensureInitialized() {
    if (initialized || initializing) return;
    if (!tabLookup) return;
    const isActive = tabLookup.classList.contains('active')
      || (typeof location !== 'undefined' && location.hash === '#lookup');
    if (isActive) {
      startInitialize();
    }
  }

  document.addEventListener('workspace:navigate', event => {
    if (event.detail === 'tab-lookup') {
      startInitialize();
    }
  });

  const tabBtn = document.getElementById('tab-btn-lookup');
  if (tabBtn) {
    tabBtn.addEventListener('click', () => {
      startInitialize();
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', ensureInitialized);
  } else {
    ensureInitialized();
  }
}());
