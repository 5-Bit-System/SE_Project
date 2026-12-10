import { apiUrl } from '../../api/client';
import type {
  HUSChatMessage,
  HUSChatReply,
  HUSCitation,
  HUSDataset,
  HUSMajor,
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

const VALID_HUS_DATASETS = new Set<HUSDataset>(['f1', 'f2', 'f3']);
const SHA256_HEX_PATTERN = /^[0-9a-f]{64}$/;
const COURSE_CODE_EXACT_PATTERN = /^[A-Z]{3}\d{4}[A-Z]?$/;
const COURSE_CODE_PATTERN = /\b([A-Z]{3}\d{4}[A-Z]?)\b/g;
const FOLLOW_UP_PRONOUN_PATTERN =
  /(?:^|[^\p{L}\p{N}_])(?:môn|mon|học phần|hoc phan)\s+(?:đó|do|này|nay|đấy|day)(?:[^\p{L}\p{N}_]|$)/iu;
const NAMED_COURSE_PATTERN =
  /(?:^|[^\p{L}\p{N}_])(?:giải tích|giai tich|đại số|dai so|xác suất|xac suat|lập trình|lap trinh|cơ sở dữ liệu|co so du lieu|toán|toan|tin)\s+\d+/iu;

export interface NormalizedHUSChatResponse {
  mode: 'basic_chat' | 'hus_rag' | undefined;
  reply: string;
  citations: HUSCitation[];
  warnings: string[];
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

  const citations = isBasic ? [] : Array.isArray(ans?.citations) ? ans.citations : [];
  const warnings = isBasic ? [] : Array.isArray(ans?.warnings) ? ans.warnings : [];
  const rawDataset = ans?.dataset ?? null;
  const dataset: HUSDataset | null =
    typeof rawDataset === 'string' && VALID_HUS_DATASETS.has(rawDataset as HUSDataset)
      ? (rawDataset as HUSDataset)
      : null;

  return {
    mode: res.mode ?? (ans ? 'hus_rag' : undefined),
    reply,
    citations,
    warnings,
    status: ans?.status,
    dataset,
    major: ans?.major,
    version: ans?.version ?? null,
    release_id: ans?.release_id ?? null,
    facts: ans?.facts && typeof ans.facts === 'object' ? ans.facts : {},
    generation_mode:
      res.generation_mode === 'grounded_llm' || res.generation_mode === 'extractive'
        ? res.generation_mode
        : res.mode === 'hus_rag' || ans
          ? 'extractive'
          : null,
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

export function citationURL(cit: HUSCitation | null | undefined, baseUrl?: string): string | null {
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

    const resolved = apiUrl(raw, baseUrl);
    const origin =
      typeof window !== 'undefined' && window.location?.origin
        ? window.location.origin
        : 'http://127.0.0.1';
    const parsed = new URL(resolved, origin);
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
    !/^https?:\/\//i.test(raw) ||
    /[?#]/.test(raw) ||
    raw.includes('@') ||
    raw.includes('..') ||
    raw.includes('\\')
  ) {
    return null;
  }

  try {
    const url = new URL(raw);
    if (url.protocol !== 'http:' && url.protocol !== 'https:') return null;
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

export function extractUniqueCourseCode(text: string): string | null {
  if (!text || typeof text !== 'string') return null;
  const matches = new Set(Array.from(text.toUpperCase().matchAll(COURSE_CODE_PATTERN), (m) => m[1]));
  return matches.size === 1 ? matches.values().next().value ?? null : null;
}

export function isFollowUpCourseQuery(text: string): boolean {
  if (!text || typeof text !== 'string') return false;
  const trimmed = text.trim();
  if (/^(?:co )?kho(?: lam)? (?:khong|k|ko|kh|hong|hok|ha|a)[\s?!]*$/.test(searchable(trimmed))) {
    return true;
  }
  if (!FOLLOW_UP_PRONOUN_PATTERN.test(trimmed)) return false;
  // Exact F2 facts use the server's bounded checkpoint, not UI memory.
  if (/\b(?:tien quyet|tin chi|(?:may|bao nhieu) (?:tin|tc))\b/.test(searchable(trimmed))) return false;
  if (/\b[A-Z]{3}\d{4}[A-Z]?\b/i.test(trimmed)) return false;
  if (NAMED_COURSE_PATTERN.test(trimmed)) return false;
  return true;
}

function citationCourseCode(cit: HUSCitation | null | undefined): string | null {
  if (!cit || cit.metadata?.citation_role === 'prerequisite_reference') return null;
  const meta = cit.metadata as Record<string, unknown> | undefined;
  const courseMeta = meta?.course_metadata as Record<string, unknown> | undefined;
  const portable = (meta?.provenance as Record<string, unknown> | undefined)?.portable_record as
    | Record<string, unknown>
    | undefined;
  return (
    strictCourseCode(meta?.course_code) ??
    strictCourseCode(courseMeta?.code) ??
    strictCourseCode(portable?.course_code)
  );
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
  const citedCodes = (answer.citations ?? []).map(citationCourseCode);

  const codes = new Set(
    [facts.course_code, ...usedCodes, ...courseValues, ...citedCodes]
      .map(strictCourseCode)
      .filter((code): code is string => Boolean(code)),
  );
  return codes.size === 1 ? codes.values().next().value ?? null : null;
}

export function lastResolvedCourseFromMessages(
  messages: HUSChatMessage[] | null | undefined,
): string | null {
  if (!Array.isArray(messages) || messages.length === 0) return null;
  for (let i = messages.length - 1; i >= 0; i--) {
    const msg = messages[i];
    if (msg?.role !== 'assistant') continue;
    const citations = Array.isArray(msg.citations) ? msg.citations : [];
    if (citations.some((c) => c?.dataset === 'f1' || Boolean(c?.metadata?.program_id))) {
      return null;
    }
    const citedCodes = new Set(
      citations.map(citationCourseCode).filter((code): code is string => Boolean(code)),
    );
    if (citedCodes.size === 1) return citedCodes.values().next().value ?? null;
    if (citedCodes.size > 1) return null;
    return extractUniqueCourseCode(msg.reply);
  }
  return null;
}
