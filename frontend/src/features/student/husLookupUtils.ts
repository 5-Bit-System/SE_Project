import { apiUrl } from '../../api/client';
import type {
  HUSChatReply,
  HUSChatSessionMessage,
  HUSCitation,
  HUSConversationTurn,
  HUSConversationTurnContext,
  HUSDataset,
  HUSMajor,
  HUSSourceChoice,
} from '../../api/types';

export const OFFICIAL_PROGRAM_PAGE_HOST = 'mim.hus.vnu.edu.vn';
export const OFFICIAL_PROGRAM_PAGE_PATHS = new Set<string>([
  '/vi/toanhoc',
  '/vi/toantin',
  '/vi/khmt-tt',
  '/vi/khoa-hoc-du-lieu',
]);
export const OFFICIAL_PROGRAM_PAGE_LABEL_VI = 'Trang chương trình trên website Khoa';
export const OFFICIAL_PROGRAM_PAGE_LABEL_EN = 'Faculty program page';

export const VERIFIED_AUDIT_BOILERPLATE = new Set<string>([
  'Nguồn được duyệt trên Markdown; chưa đối chiếu PDF/DOCX gốc.',
  'Chỉ mô tả theo nguồn đã lưu; chưa xác minh hiệu lực hiện tại.',
  'Trạng thái: verified theo sign-off cấp dự án đã ghi trong nguồn; không phải chứng nhận của trường.',
  'Chỉ mô tả theo nguồn; không kết luận đủ điều kiện tốt nghiệp hoặc đăng ký học phần.',
  'Các nhóm cha/con và số liệu khác nhau được giữ riêng; không cộng hoặc tự sửa số liệu.',
  'Các nhóm cha/con và số liệu mâu thuẫn được giữ riêng; không cộng hoặc tự sửa số liệu.',
]);

export const VERIFIED_STATUS_LINE_PATTERN = /^Trạng thái (?:xác minh|review):\s*verified\b/i;

const VALID_HUS_MAJORS = new Set<HUSMajor>([
  'mathematics',
  'mathematics_informatics',
  'computer_science',
  'data_science',
]);
const VALID_HUS_DATASETS = new Set<HUSDataset>(['f1', 'f2', 'f3']);
const SHA256_HEX_PATTERN = /^[0-9a-f]{64}$/;
const COURSE_CODE_EXACT_PATTERN = /^[A-Z]{3}\d{4}[A-Z]?$/;
const COURSE_CODE_PATTERN = /\b([A-Z]{3}\d{4}[A-Z]?)\b/;
const PER_REQUEST_CHUNK_ID_PATTERN = /^f3_\d+$/i;
const STABLE_CHUNK_ID_PATTERN = /^[A-Za-z0-9_.:-]{1,100}$/;
const FOLLOW_UP_PRONOUN_PATTERN =
  /(?:^|[^\p{L}\p{N}_])(?:môn|mon|học phần|hoc phan)\s+(?:đó|do|này|nay|đấy|day)(?:[^\p{L}\p{N}_]|$)/iu;
const NAMED_COURSE_PATTERN =
  /(?:^|[^\p{L}\p{N}_])(?:giải tích|giai tich|đại số|dai so|xác suất|xac suat|lập trình|lap trinh|cơ sở dữ liệu|co so du lieu|toán|toan|tin)\s+\d+/iu;

const MAX_RECENT_TURNS = 2;
const MAX_TURN_QUESTION_CHARS = 600;
const MAX_TURN_REPLY_CHARS = 1200;
const MAX_EVIDENCE_IDS = 6;
const MAX_RELEASE_ID_CHARS = 100;

export interface NormalizedHUSChatResponse {
  mode: 'basic_chat' | 'hus_rag' | undefined;
  reply: string;
  citations: HUSCitation[];
  warnings: string[];
  source_choices: HUSSourceChoice[];
  status: 'answered' | 'no_information' | 'needs_clarification' | undefined;
  dataset: HUSDataset | null;
  major: HUSMajor | undefined;
  version: string | null;
  release_id: string | null;
  facts: Record<string, unknown>;
  generation_mode: string | null;
}

export interface GroupedHUSCitation extends HUSCitation {
  citation_ids: string[];
}

export interface TurnScope {
  major: HUSMajor;
  version: string;
  release_id?: string | null;
}

function searchable(text: string): string {
  return String(text || '')
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/đ/gi, 'd')
    .toLowerCase();
}

export function isAICitation(cit: HUSCitation | null | undefined): boolean {
  if (!cit) return false;
  return cit.evidence_kind === 'ai' || cit.content_origin === 'generated';
}

export function citationLabel(cit: HUSCitation): string {
  if (isAICitation(cit)) return 'kiến thức AI';
  return cit.display_label || cit.label || 'Nguồn dữ liệu';
}

export function normalizeChatResponse(res: HUSChatReply): NormalizedHUSChatResponse {
  const ans = res.hus_answer ?? null;
  const isBasic = res.mode === 'basic_chat';
  const reply =
    typeof res.reply === 'string' && res.reply.length > 0
      ? res.reply
      : typeof ans?.reply === 'string'
        ? ans.reply
        : '';

  const citations = isBasic
    ? []
    : Array.isArray(ans?.citations)
      ? ans.citations
      : Array.isArray(res.citations)
        ? res.citations
        : [];

  const warnings = isBasic
    ? []
    : Array.isArray(ans?.warnings)
      ? ans.warnings
      : Array.isArray(res.warnings)
        ? res.warnings
        : [];

  const source_choices = isBasic
    ? []
    : Array.isArray(ans?.source_choices)
      ? ans.source_choices
      : Array.isArray(res.source_choices)
        ? res.source_choices
        : [];

  const status = ans?.status ?? res.status;
  const rawDataset = ans?.dataset ?? res.dataset ?? null;
  const dataset: HUSDataset | null =
    typeof rawDataset === 'string' && VALID_HUS_DATASETS.has(rawDataset as HUSDataset)
      ? (rawDataset as HUSDataset)
      : null;

  const major = ans?.major ?? res.major;
  const version = ans?.version ?? res.version ?? null;
  const release_id = ans?.release_id ?? res.release_id ?? null;
  const facts =
    ans?.facts && typeof ans.facts === 'object'
      ? ans.facts
      : res.facts && typeof res.facts === 'object'
        ? res.facts
        : {};

  const genObj = res.generation as Record<string, unknown> | null | undefined;
  const interpObj = res.interpretation as Record<string, unknown> | null | undefined;
  const generationUsed = genObj?.used === true || interpObj?.used === true;
  const generation_mode =
    (typeof genObj?.mode === 'string' && genObj.mode) ||
    (generationUsed || res.generation_mode === 'grounded_llm'
      ? 'grounded_llm'
      : res.generation_mode ?? (res.mode === 'hus_rag' || ans ? 'extractive' : null));

  return {
    mode: res.mode ?? (ans ? 'hus_rag' : undefined),
    reply,
    citations,
    warnings,
    source_choices,
    status,
    dataset,
    major,
    version,
    release_id,
    facts,
    generation_mode,
  };
}

export function displayReply(text: string, citations?: HUSCitation[]): string {
  if (typeof text !== 'string' || !text) return text;
  const lines = text.trimEnd().split(/\r?\n/);
  if (Array.isArray(citations) && citations.length > 0) {
    const ids = new Set(citations.map((citation) => String(citation?.citation_id)));
    while (lines.length > 0) {
      const line = lines[lines.length - 1].trim();
      const footer = /^Nguồn \[(\d+)\]:/.exec(line);
      if (line && (!footer || !ids.has(footer[1]))) break;
      lines.pop();
    }
  }
  const filtered = lines.filter((line) => {
    const trimmed = line.trim();
    if (!trimmed) return true;
    return !VERIFIED_AUDIT_BOILERPLATE.has(trimmed) && !VERIFIED_STATUS_LINE_PATTERN.test(trimmed);
  });
  const cleaned = filtered.join('\n').replace(/\n{3,}/g, '\n\n').trim();
  return cleaned || text;
}

export function citationURL(cit: HUSCitation | null | undefined): string | null {
  if (!cit || isAICitation(cit) || typeof cit.open_url !== 'string') return null;
  const raw = cit.open_url;
  if (!raw || /\s|[\u0000-\u001f\u007f]/u.test(raw)) return null;

  try {
    if (cit.evidence_kind === 'web') {
      if (!/^https?:\/\//i.test(raw) || raw !== cit.source_url) return null;
      const url = new URL(raw);
      if (cit.dataset === 'f2' && cit.source_id === 'canonical_f2' && url.hostname === 'github.com') {
        return null;
      }
      if ((url.protocol !== 'http:' && url.protocol !== 'https:') || url.username || url.password) {
        return null;
      }
      return url.href;
    }

    if (cit.evidence_kind !== 'pdf' && cit.evidence_kind !== 'file') return null;
    if (cit.availability !== 'available') return null;
    if (typeof cit.document_sha256 !== 'string' || !SHA256_HEX_PATTERN.test(cit.document_sha256)) {
      return null;
    }

    const match = /^\/hus\/sources\/([0-9a-f]{64})(?:\?page=([1-9]\d*))?(?:#page=([1-9]\d*))?$/.exec(raw);
    if (!match) return null;
    if (match[1] !== cit.document_sha256) return null;
    if (match[2] && match[3] && match[2] !== match[3]) return null;
    if (cit.pdf_page != null && String(cit.pdf_page) !== (match[2] || match[3])) return null;

    const resolved = apiUrl(raw);
    const parsed = new URL(resolved);
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return null;
    return resolved;
  } catch {
    return null;
  }
}

export function citationSourcePageURL(cit: HUSCitation | null | undefined): string | null {
  if (!cit || isAICitation(cit)) return null;
  const raw = cit.metadata?.source_page_url;
  if (typeof raw !== 'string' || !raw || /\s|[\u0000-\u001f\u007f]/u.test(raw)) return null;
  if (
    !/^https:\/\//i.test(raw) ||
    /[?#]/.test(raw) ||
    raw.includes('@') ||
    raw.includes('..') ||
    raw.includes('\\')
  ) {
    return null;
  }

  try {
    const url = new URL(raw);
    if (url.protocol !== 'https:') return null;
    if (url.hostname !== OFFICIAL_PROGRAM_PAGE_HOST) return null;
    if (url.username || url.password || url.port) return null;
    if (!OFFICIAL_PROGRAM_PAGE_PATHS.has(url.pathname)) return null;
    if (url.search || url.hash) return null;
    const primary = citationURL(cit);
    if (primary && url.href === primary) return null;
    return url.href;
  } catch {
    return null;
  }
}

export function groupCitations(citations: HUSCitation[] | null | undefined): GroupedHUSCitation[] {
  if (!Array.isArray(citations) || citations.length === 0) return [];
  const groups = new Map<string, { citation: HUSCitation; ids: string[] }>();

  for (const citation of citations) {
    if (!citation || typeof citation !== 'object') continue;
    const url = citationURL(citation);
    const sourcePageUrl = citationSourcePageURL(citation);
    const meta = (citation.metadata ?? {}) as Record<string, unknown>;
    const scope = (meta.scope ?? {}) as Record<string, unknown>;

    const key = JSON.stringify([
      url,
      sourcePageUrl,
      citation.evidence_kind,
      citation.source_id,
      citationLabel(citation),
      citation.document_sha256,
      citation.pdf_page,
      citation.pdf_pages,
      citation.availability,
      citation.availability_note,
      citation.review_status,
      scope.curriculum_version || meta.program_version,
      scope.program_variant,
      meta.course_code,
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

  return Array.from(groups.values()).map((g) => ({
    ...g.citation,
    citation_ids: g.ids,
    citation_id: g.ids.join(', '),
  }));
}

export function strictCourseCode(value: unknown): string | null {
  if (typeof value !== 'string') return null;
  const clean = value.trim().toUpperCase();
  return COURSE_CODE_EXACT_PATTERN.test(clean) ? clean : null;
}

export function extractCourseCode(text: string): string | null {
  if (!text || typeof text !== 'string') return null;
  const match = COURSE_CODE_PATTERN.exec(text);
  return match ? match[1] : null;
}

export function isFollowUpCourseQuery(text: string): boolean {
  if (!text || typeof text !== 'string') return false;
  const trimmed = text.trim();
  if (/^(?:co )?kho(?: lam)? (?:khong|k|ko|kh|hong|hok|ha|a)[\s?!]*$/.test(searchable(trimmed))) {
    return true;
  }
  if (!FOLLOW_UP_PRONOUN_PATTERN.test(trimmed)) return false;
  if (COURSE_CODE_PATTERN.test(trimmed.toUpperCase())) return false;
  if (NAMED_COURSE_PATTERN.test(trimmed)) return false;
  return true;
}

export function confirmedCourse(answer: {
  status?: string;
  dataset?: string | null;
  facts?: Record<string, unknown>;
  citations?: HUSCitation[];
} | null | undefined): string | null {
  if (!answer || answer.status !== 'answered' || answer.dataset === 'f1' || answer.facts?.program_id) {
    return null;
  }
  const facts = answer.facts ?? {};
  const usedCodes = Array.isArray(facts.used_course_codes) ? facts.used_course_codes : [];
  const courseValues =
    facts.course_values && typeof facts.course_values === 'object'
      ? Object.keys(facts.course_values as Record<string, unknown>)
      : [];
  const citedCodes = (answer.citations ?? [])
    .filter((item) => item?.metadata?.citation_role !== 'prerequisite_reference')
    .map((item) => item?.metadata?.course_code);

  const codes = new Set(
    [facts.course_code, ...usedCodes, ...courseValues, ...citedCodes]
      .map(strictCourseCode)
      .filter((code): code is string => Boolean(code)),
  );
  return codes.size === 1 ? codes.values().next().value ?? null : null;
}

export function isStableChunkId(value: unknown): value is string {
  if (typeof value !== 'string') return false;
  const clean = value.trim();
  if (!STABLE_CHUNK_ID_PATTERN.test(clean)) return false;
  if (PER_REQUEST_CHUNK_ID_PATTERN.test(clean)) return false;
  return true;
}

export function normalizeEvidenceIds(rawIds: unknown): string[] {
  if (!Array.isArray(rawIds)) return [];
  const seen = new Set<string>();
  const out: string[] = [];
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

export function extractEvidenceIds(citations: HUSCitation[] | null | undefined): string[] {
  if (!Array.isArray(citations)) return [];
  return normalizeEvidenceIds(citations.map((item) => item?.metadata?.chunk_id));
}

export function normalizeTurnContext(raw: unknown): HUSConversationTurnContext | null {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
  const obj = raw as Record<string, unknown>;
  const major = typeof obj.major === 'string' ? obj.major.trim() : '';
  const version = typeof obj.version === 'string' ? obj.version.trim() : '';
  const releaseId = typeof obj.release_id === 'string' ? obj.release_id.trim() : '';
  if (
    !VALID_HUS_MAJORS.has(major as HUSMajor) ||
    !version ||
    version.length > 80 ||
    !releaseId ||
    releaseId.length > MAX_RELEASE_ID_CHARS
  ) {
    return null;
  }

  let dataset: HUSDataset | null = null;
  if (obj.dataset != null) {
    if (typeof obj.dataset !== 'string' || !VALID_HUS_DATASETS.has(obj.dataset as HUSDataset)) {
      return null;
    }
    dataset = obj.dataset as HUSDataset;
  }

  const courseCode = strictCourseCode(obj.course_code);
  return {
    major: major as HUSMajor,
    version,
    release_id: releaseId,
    dataset,
    course_code: dataset === 'f1' ? null : courseCode,
    evidence_ids: normalizeEvidenceIds(obj.evidence_ids),
  };
}

export function buildTurnContextFromResponse(
  res: HUSChatReply | null | undefined,
  scope: TurnScope | null | undefined,
  options: { resetCourse?: boolean } = {},
): HUSConversationTurnContext | null {
  if (!res || typeof res !== 'object' || res.mode === 'basic_chat') return null;
  if (!scope || typeof scope !== 'object') return null;

  const normalized = normalizeChatResponse(res);
  if (
    !normalized.status ||
    !['answered', 'needs_clarification', 'no_information'].includes(normalized.status)
  ) {
    return null;
  }

  const major = typeof scope.major === 'string' ? scope.major.trim() : '';
  const version = typeof scope.version === 'string' ? scope.version.trim() : '';
  if (!VALID_HUS_MAJORS.has(major as HUSMajor) || !version || version.length > 80) return null;
  if (normalized.major != null && normalized.major !== major) return null;

  const answerReleaseId = typeof normalized.release_id === 'string' ? normalized.release_id.trim() : '';
  const scopeReleaseId = typeof scope.release_id === 'string' ? scope.release_id.trim() : '';
  if (scopeReleaseId && answerReleaseId && answerReleaseId !== scopeReleaseId) return null;
  const releaseId = answerReleaseId || scopeReleaseId;
  if (!releaseId || releaseId.length > MAX_RELEASE_ID_CHARS) return null;

  const dataset = normalized.dataset;
  if (
    (dataset === 'f2' || dataset === 'f3') &&
    typeof normalized.version === 'string' &&
    normalized.version.trim() &&
    normalized.version.trim() !== version
  ) {
    return null;
  }

  const courseCode = options.resetCourse ? null : confirmedCourse(normalized);
  return {
    major: major as HUSMajor,
    version,
    release_id: releaseId,
    dataset,
    course_code: courseCode,
    evidence_ids: extractEvidenceIds(normalized.citations),
  };
}

function truncateTurnText(text: string, maxLen: number): string {
  if (typeof text !== 'string') return '';
  const clean = text.trim();
  if (!clean) return '';
  if (clean.length <= maxLen) return clean;
  return Array.from(clean).slice(0, maxLen).join('').trimEnd();
}

export function buildRecentTurns(
  messages: HUSChatSessionMessage[] | null | undefined,
  major: HUSMajor,
  version: string,
  releaseId?: string | null,
): HUSConversationTurn[] {
  if (!Array.isArray(messages) || messages.length < 2) return [];
  const expectedMajor = typeof major === 'string' ? major.trim() : '';
  const expectedVersion = typeof version === 'string' ? version.trim() : '';
  const expectedReleaseId = typeof releaseId === 'string' ? releaseId.trim() : '';
  if (!VALID_HUS_MAJORS.has(expectedMajor as HUSMajor) || !expectedVersion) return [];

  const turns: HUSConversationTurn[] = [];
  for (let i = 0; i < messages.length - 1; i++) {
    const userMsg = messages[i];
    const assistantMsg = messages[i + 1];
    if (userMsg?.role !== 'user' || assistantMsg?.role !== 'assistant') continue;
    i += 1;

    const ctx = normalizeTurnContext(assistantMsg.context);
    if (!ctx) continue;
    if (ctx.major !== expectedMajor || ctx.version !== expectedVersion) continue;
    if (expectedReleaseId && ctx.release_id !== expectedReleaseId) continue;

    const q = truncateTurnText(userMsg.text, MAX_TURN_QUESTION_CHARS);
    const r = truncateTurnText(
      displayReply(assistantMsg.text, assistantMsg.citations),
      MAX_TURN_REPLY_CHARS,
    );
    if (!q || !r) continue;
    turns.push({ question: q, reply: r, context: ctx });
  }

  if (turns.length === 0) return [];
  let scoped = turns;
  if (!expectedReleaseId && turns.length > 1) {
    const latestRelease = turns[turns.length - 1].context.release_id;
    scoped = turns.filter((t) => t.context.release_id === latestRelease);
  }
  return scoped.slice(-MAX_RECENT_TURNS);
}
