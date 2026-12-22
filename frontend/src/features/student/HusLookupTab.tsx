import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ExternalLink, FileText, MessageSquarePlus, Send } from 'lucide-react';
import { ApiError } from '../../api/client';
import { husApi } from '../../api/hus';
import type {
  HUSChatMessage,
  HUSCitation,
  HUSConfigResponse,
  HUSMajor,
  HUSQuestionCatalogGroup,
  HUSQuestionCatalogItem,
} from '../../api/types';
import { StatusBadge } from '../../components/common/StatusBadge';
import { useI18n } from '../../contexts/I18nContext';
import {
  OFFICIAL_PROGRAM_PAGE_LABEL_EN,
  OFFICIAL_PROGRAM_PAGE_LABEL_VI,
  citationLabel,
  citationSourcePageURL,
  citationURL,
  confirmedCourse,
  displayReply,
  groupCitations,
  isFollowUpCourseQuery,
  lastResolvedCourseFromMessages,
  normalizeChatResponse,
} from './husLookupUtils';

/** Render inline bold (**text**), `code`, and [n] citations safely via React nodes. */
function renderInlineTokens(text: string): React.ReactNode[] {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`|\[\d+\])/g);
  return parts.map((part, idx) => {
    if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
      return <strong key={idx}>{part.slice(2, -2)}</strong>;
    }
    if (part.startsWith('`') && part.endsWith('`') && part.length > 2) {
      return (
        <code key={idx} className="mono" style={{ fontSize: '0.9em' }}>
          {part.slice(1, -1)}
        </code>
      );
    }
    if (/^\[\d+\]$/.test(part)) {
      return (
        <span key={idx} className="rag-inline-cite" title={`Trích dẫn nguồn ${part}`}>
          {part}
        </span>
      );
    }
    return <React.Fragment key={idx}>{part}</React.Fragment>;
  });
}

type ReplyBlock =
  | { kind: 'heading'; level: number; text: string }
  | { kind: 'ul'; items: { text: string; nested: boolean }[] }
  | { kind: 'ol'; start: number; items: string[] }
  | { kind: 'paragraph'; lines: string[] };

function parseReplyBlocks(text: string): ReplyBlock[] {
  const lines = text.split(/\r?\n/);
  const blocks: ReplyBlock[] = [];
  let sawBlank = false;

  for (const rawLine of lines) {
    const trimmed = rawLine.trim();
    if (!trimmed) {
      sawBlank = true;
      continue;
    }

    const headingMatch = /^(#{1,4})\s+(.*)$/.exec(trimmed);
    if (headingMatch) {
      blocks.push({
        kind: 'heading',
        level: headingMatch[1].length,
        text: headingMatch[2].trim(),
      });
      sawBlank = false;
      continue;
    }

    const bulletMatch = /^[-*•]\s+(.*)$/.exec(trimmed);
    if (bulletMatch) {
      const prev = blocks[blocks.length - 1];
      const item = { text: bulletMatch[1].trim(), nested: /^(?: {2}|\t)/.test(rawLine) };
      if (!sawBlank && prev && prev.kind === 'ul') {
        prev.items.push(item);
      } else {
        blocks.push({ kind: 'ul', items: [item] });
      }
      sawBlank = false;
      continue;
    }

    const orderedMatch = /^(\d+)\.\s+(.*)$/.exec(trimmed);
    if (orderedMatch) {
      const prev = blocks[blocks.length - 1];
      if (!sawBlank && prev && prev.kind === 'ol') {
        prev.items.push(orderedMatch[2].trim());
      } else {
        blocks.push({
          kind: 'ol',
          start: Number.parseInt(orderedMatch[1], 10) || 1,
          items: [orderedMatch[2].trim()],
        });
      }
      sawBlank = false;
      continue;
    }

    const prev = blocks[blocks.length - 1];
    if (!sawBlank && prev && prev.kind === 'paragraph') {
      prev.lines.push(trimmed);
    } else {
      blocks.push({ kind: 'paragraph', lines: [trimmed] });
    }
    sawBlank = false;
  }

  return blocks;
}

function FormattedReply({ text, citations }: { text: string; citations?: HUSCitation[] }) {
  const cleaned = displayReply(text, citations);
  const blocks = parseReplyBlocks(cleaned);

  return (
    <div className="stack" style={{ gap: 8 }}>
      {blocks.map((block, idx) => {
        if (block.kind === 'heading') {
          const fontSize = block.level <= 2 ? 15 : 14;
          return (
            <div key={idx} style={{ fontWeight: 700, fontSize, lineHeight: 1.4 }}>
              {renderInlineTokens(block.text)}
            </div>
          );
        }
        if (block.kind === 'ul') {
          return (
            <ul key={idx} style={{ margin: 0, paddingLeft: 18, lineHeight: 1.55 }}>
              {block.items.map((item, i) => (
                <li key={i} style={item.nested ? { marginLeft: 18, listStyleType: 'circle' } : undefined}>
                  {renderInlineTokens(item.text)}
                </li>
              ))}
            </ul>
          );
        }
        if (block.kind === 'ol') {
          return (
            <ol key={idx} start={block.start} style={{ margin: 0, paddingLeft: 20, lineHeight: 1.55 }}>
              {block.items.map((item, i) => (
                <li key={i}>{renderInlineTokens(item)}</li>
              ))}
            </ol>
          );
        }
        return (
          <p key={idx} style={{ margin: 0, lineHeight: 1.55 }}>
            {block.lines.map((line, lineIdx) => (
              <React.Fragment key={lineIdx}>
                {lineIdx > 0 && <br />}
                {renderInlineTokens(line)}
              </React.Fragment>
            ))}
          </p>
        );
      })}
    </div>
  );
}

function isAbortError(err: unknown): boolean {
  return err instanceof DOMException
    ? err.name === 'AbortError'
    : Boolean(err && typeof err === 'object' && (err as { name?: string }).name === 'AbortError');
}

export function HusLookupTab() {
  const { lang } = useI18n();
  const [config, setConfig] = useState<HUSConfigResponse | null>(null);
  const [major, setMajor] = useState<HUSMajor>('computer_science');
  const [catalogSearch, setCatalogSearch] = useState('');
  const [questionGroups, setQuestionGroups] = useState<HUSQuestionCatalogGroup[]>([]);
  const [messages, setMessages] = useState<HUSChatMessage[]>([]);
  const [lastResolvedCourseCode, setLastResolvedCourseCode] = useState<string | null>(null);

  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const [clearing, setClearing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const feedRef = useRef<HTMLDivElement | null>(null);
  const opSeqRef = useRef(0);
  const majorRef = useRef<HUSMajor>(major);
  const chatControllerRef = useRef<AbortController | null>(null);
  majorRef.current = major;
  const busy = sending || clearing;

  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        const cfg = await husApi.getConfig();
        if (!active) return;
        setConfig(cfg);
        if (cfg.majors.length > 0) {
          const nextMajor = cfg.majors[0].id;
          majorRef.current = nextMajor;
          setMajor(nextMajor);
        }
      } catch (err) {
        if (!active) return;
        setError(err instanceof ApiError ? err.detail : 'Failed to load HUS RAG config');
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  const activeMajorMeta = config?.majors.find((m) => m.id === major);

  useEffect(() => {
    const version = activeMajorMeta?.version;
    if (!version) return;
    const seq = ++opSeqRef.current;
    const reqMajor = major;
    const controller = new AbortController();
    setMessages([]);
    setLastResolvedCourseCode(null);

    void (async () => {
      try {
        const [qRes, hRes] = await Promise.all([
          husApi.getQuestions(reqMajor, version, { signal: controller.signal }).catch(() => ({
            groups: [],
          })),
          husApi
            .getHistory(reqMajor, { signal: controller.signal })
            .catch(() => ({ major: reqMajor, messages: [] })),
        ]);
        if (controller.signal.aborted || opSeqRef.current !== seq || majorRef.current !== reqMajor) {
          return;
        }
        setQuestionGroups(Array.isArray(qRes.groups) ? qRes.groups : []);
        const restored = Array.isArray(hRes.messages) ? hRes.messages : [];
        setMessages(restored);
        setLastResolvedCourseCode(lastResolvedCourseFromMessages(restored));
      } catch (err) {
        if (!isAbortError(err) && opSeqRef.current === seq) {
          setError(err instanceof ApiError ? err.detail : 'Failed to load HUS Lookup');
        }
      }
    })();

    return () => {
      controller.abort();
    };
  }, [major, activeMajorMeta?.version]);

  useEffect(() => {
    feedRef.current?.scrollTo({ top: feedRef.current.scrollHeight, behavior: 'smooth' });
  }, [messages, sending]);

  const filteredGroups = useMemo(() => {
    const q = catalogSearch.trim().toLowerCase();
    return questionGroups
      .map((g) => ({
        ...g,
        questions: q
          ? g.questions.filter(
              (item) =>
                item.question.toLowerCase().includes(q) ||
                (item.course_label ?? '').toLowerCase().includes(q) ||
                (item.scope_label ?? '').toLowerCase().includes(q),
            )
          : g.questions,
      }))
      .filter((g) => g.questions.length > 0);
  }, [questionGroups, catalogSearch]);

  const handleMajorChange = (nextMajor: HUSMajor) => {
    if (busy || nextMajor === major) return;
    chatControllerRef.current?.abort();
    chatControllerRef.current = null;
    opSeqRef.current += 1;
    majorRef.current = nextMajor;
    setMajor(nextMajor);
    setMessages([]);
    setLastResolvedCourseCode(null);
    setError(null);
  };

  const handleNewChat = async () => {
    if (busy) return;
    chatControllerRef.current?.abort();
    chatControllerRef.current = null;
    const seq = ++opSeqRef.current;
    const reqMajor = major;
    setClearing(true);
    setMessages([]);
    setLastResolvedCourseCode(null);
    setError(null);
    try {
      await husApi.clearHistory(reqMajor);
    } catch (err) {
      if (opSeqRef.current === seq && majorRef.current === reqMajor) {
        setError(err instanceof ApiError ? err.detail : 'Failed to clear chat history');
      }
    } finally {
      if (opSeqRef.current === seq) {
        setClearing(false);
      }
    }
  };

  const sendQuestion = async (questionText: string, item?: HUSQuestionCatalogItem) => {
    const trimmed = questionText.trim();
    if (!trimmed || busy) return;
    const seq = ++opSeqRef.current;
    const reqMajor = major;
    const controller = new AbortController();
    chatControllerRef.current = controller;
    setSending(true);
    setError(null);
    setInput('');

    const version = (item?.request?.version as string | undefined) ?? activeMajorMeta?.version;
    const userMsg: HUSChatMessage = {
      role: 'user',
      reply: trimmed,
      citations: [],
      timestamp: new Date().toISOString(),
    };
    setMessages((prev) => [...prev, userMsg]);

    try {
      const scopedReq = item?.request ?? {};
      const explicitCourseCode =
        typeof scopedReq.course_code === 'string' ? scopedReq.course_code : undefined;
      const followUpCourseCode =
        !explicitCourseCode && lastResolvedCourseCode && isFollowUpCourseQuery(trimmed)
          ? lastResolvedCourseCode
          : undefined;

      const rawReply = await husApi.chat(
        {
          question: trimmed,
          major: reqMajor,
          dataset: (scopedReq.dataset as 'auto' | 'f1' | 'f2' | 'f3' | undefined) ?? 'auto',
          ...(version ? { version } : {}),
          ...(explicitCourseCode || followUpCourseCode
            ? { course_code: explicitCourseCode ?? followUpCourseCode }
            : {}),
          ...(typeof scopedReq.field === 'string' ? { field: scopedReq.field } : {}),
          ...(typeof scopedReq.group_key === 'string' ? { group_key: scopedReq.group_key } : {}),
          ...(typeof scopedReq.program_variant === 'string'
            ? { program_variant: scopedReq.program_variant }
            : {}),
          allow_generated_reference: true,
        },
        { signal: controller.signal },
      );
      if (controller.signal.aborted || opSeqRef.current !== seq || majorRef.current !== reqMajor) {
        return;
      }

      const normalized = normalizeChatResponse(rawReply);
      if (normalized.status === 'answered') {
        setLastResolvedCourseCode(confirmedCourse(normalized));
      }

      const assistantMsg: HUSChatMessage = {
        role: 'assistant',
        reply: normalized.reply,
        citations: normalized.citations,
        generation_mode: normalized.generation_mode ?? normalized.status ?? null,
        timestamp: new Date().toISOString(),
      };
      setMessages((prev) => [...prev, assistantMsg]);
    } catch (err) {
      if (isAbortError(err) || opSeqRef.current !== seq || majorRef.current !== reqMajor) return;
      setError(err instanceof ApiError ? err.detail : 'Chat request failed');
    } finally {
      if (chatControllerRef.current === controller) {
        chatControllerRef.current = null;
      }
      if (opSeqRef.current === seq) {
        setSending(false);
      }
    }
  };

  return (
    <div className="stack">
      <div className="card row-between">
        <div>
          <div className="row" style={{ gap: 8 }}>
            <h2 className="card-title" style={{ fontSize: 21 }}>
              {lang === 'vi' ? 'Tra cứu thông tin' : 'HUS Curriculum Lookup'}
            </h2>
            {activeMajorMeta && <StatusBadge tone="primary">{activeMajorMeta.version}</StatusBadge>}
          </div>
          <p className="card-subtitle">
            {lang === 'vi'
              ? 'Hỏi đáp học phần, điều kiện tiên quyết, khối kiến thức kèm dẫn chứng trực tiếp từ QĐ PDF ĐHKHTN.'
              : 'Ask about courses, prerequisites, and curriculum rules with direct citations to official HUS PDFs.'}
          </p>
        </div>

        <div className="row">
          <select
            aria-label={lang === 'vi' ? 'Chọn ngành học' : 'Select major'}
            className="select"
            style={{ width: 'auto', minWidth: 220 }}
            value={major}
            disabled={busy}
            onChange={(e) => handleMajorChange(e.target.value as HUSMajor)}
          >
            {(config?.majors ?? []).map((m) => (
              <option key={m.id} value={m.id}>
                {m.label} ({m.version})
              </option>
            ))}
          </select>
          <button
            type="button"
            className="btn btn-sm"
            disabled={busy}
            onClick={() => void handleNewChat()}
          >
            <MessageSquarePlus size={14} />
            <span>{lang === 'vi' ? '+ Đoạn chat mới' : '+ New Chat'}</span>
          </button>
        </div>
      </div>

      {error && <div className="alert alert-danger">{error}</div>}

      <div className="lookup-grid">
        {/* Left sidebar: Accordion Question Groups */}
        <aside className="card stack" style={{ padding: 14 }}>
          <div className="stack" style={{ gap: 8 }}>
            <strong style={{ fontSize: 13 }}>
              {lang === 'vi' ? 'Câu hỏi gợi ý' : 'Suggested Questions'}
            </strong>
            <input
              type="search"
              className="input"
              style={{ padding: '7px 10px', fontSize: 13 }}
              value={catalogSearch}
              onChange={(e) => setCatalogSearch(e.target.value)}
              placeholder={lang === 'vi' ? 'Tìm câu hỏi, mã môn…' : 'Search code or question…'}
            />
            <div className="stack" style={{ gap: 8, maxHeight: 380, overflowY: 'auto' }}>
              {filteredGroups.map((group, gIdx) => (
                <details key={group.id} open={gIdx === 1 || Boolean(catalogSearch.trim())}>
                  <summary
                    style={{
                      cursor: 'pointer',
                      fontSize: 12,
                      fontWeight: 700,
                      padding: '4px 2px',
                    }}
                  >
                    {group.title} ({group.questions.length})
                  </summary>
                  <div className="stack" style={{ gap: 5, marginTop: 6 }}>
                    {group.questions.slice(0, 12).map((item) => (
                      <button
                        key={item.id}
                        type="button"
                        className="card-soft"
                        disabled={busy}
                        style={{
                          textAlign: 'left',
                          cursor: busy ? 'not-allowed' : 'pointer',
                          padding: '7px 9px',
                          fontSize: 12,
                        }}
                        onClick={() => void sendQuestion(item.question, item)}
                      >
                        {item.question}
                      </button>
                    ))}
                  </div>
                </details>
              ))}
            </div>
          </div>
        </aside>

        {/* Right chat panel */}
        <section className="card stack" style={{ justifyContent: 'space-between' }}>
          <div ref={feedRef} className="chat-feed">
            {messages.length === 0 ? (
              <div className="card-soft" style={{ textAlign: 'center', padding: 36 }}>
                <p style={{ margin: 0, fontWeight: 700 }}>
                  {lang === 'vi'
                    ? 'Hỏi Trợ lý HUS về bất kỳ môn học, điều kiện tiên quyết hoặc khung CTĐT nào'
                    : 'Ask the HUS Assistant about any course, prerequisite, or curriculum rule'}
                </p>
                <p className="muted" style={{ fontSize: 13, marginTop: 6 }}>
                  {lang === 'vi'
                    ? 'Hỗ trợ tra cứu mã môn, tên viết tắt (GT1, ĐSTT, CSDL, TTNT…), tín chỉ, tiên quyết và tài liệu PDF gốc.'
                    : 'Supports course codes, abbreviations, credits, prerequisites, and original decision PDFs.'}
                </p>
              </div>
            ) : (
              messages.map((msg, idx) => {
                const groupedCitations =
                  msg.role === 'assistant' ? groupCitations(msg.citations) : [];
                return (
                  <div key={idx} className={`chat-bubble ${msg.role} card-lift`}>
                    {msg.role === 'assistant' ? (
                      <FormattedReply text={msg.reply} citations={msg.citations} />
                    ) : (
                      <div>{msg.reply}</div>
                    )}

                    {groupedCitations.length > 0 && (
                      <div className="stack" style={{ marginTop: 10, gap: 6 }}>
                        {groupedCitations.map((cit, ci) => {
                          const primaryUrl = citationURL(cit);
                          const sourcePageUrl = citationSourcePageURL(cit);
                          const label = citationLabel(cit);
                          return (
                            <div
                              key={`${cit.citation_id}-${ci}`}
                              style={{
                                fontSize: 12,
                                padding: '7px 10px',
                                borderRadius: 8,
                                background: 'var(--bg-surface)',
                                border: '1px solid var(--border-subtle)',
                              }}
                            >
                              <div className="row-between" style={{ flexWrap: 'wrap', gap: 6 }}>
                                <span className="row" style={{ gap: 5 }}>
                                  <FileText size={12} />
                                  <strong>{label}</strong>
                                  {cit.pdf_page && <span>(tr. {cit.pdf_page})</span>}
                                </span>
                                <span className="row" style={{ gap: 10, flexWrap: 'wrap' }}>
                                  {primaryUrl && (
                                    <a
                                      href={primaryUrl}
                                      target="_blank"
                                      rel="noreferrer"
                                      className="row"
                                      style={{ gap: 4 }}
                                    >
                                      <span>{lang === 'vi' ? 'Mở nguồn' : 'Open source'}</span>
                                      <ExternalLink size={11} />
                                    </a>
                                  )}
                                  {sourcePageUrl && (
                                    <a
                                      href={sourcePageUrl}
                                      target="_blank"
                                      rel="noreferrer"
                                      className="row"
                                      style={{ gap: 4 }}
                                    >
                                      <span>
                                        {lang === 'vi'
                                          ? OFFICIAL_PROGRAM_PAGE_LABEL_VI
                                          : OFFICIAL_PROGRAM_PAGE_LABEL_EN}
                                      </span>
                                      <ExternalLink size={11} />
                                    </a>
                                  )}
                                </span>
                              </div>
                              {!primaryUrl && cit.availability_note && (
                                <div className="muted" style={{ marginTop: 4 }}>
                                  {cit.availability_note}
                                </div>
                              )}
                              {cit.quote && (
                                <div className="muted" style={{ marginTop: 4 }}>
                                  “{cit.quote.slice(0, 220)}
                                  {cit.quote.length > 220 ? '…' : ''}”
                                </div>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                );
              })
            )}

            {sending && (
              <div className="chat-bubble assistant">
                <div className="typing-dots" aria-label="Đang trả lời">
                  <span />
                  <span />
                  <span />
                </div>
              </div>
            )}
          </div>

          <form
            className="stack"
            style={{ gap: 8 }}
            onSubmit={(e) => {
              e.preventDefault();
              void sendQuestion(input);
            }}
          >
            <div className="lookup-composer-box">
              <textarea
                rows={1}
                maxLength={1000}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault();
                    void sendQuestion(input);
                  }
                }}
                placeholder={
                  lang === 'vi'
                    ? 'Nhắn tin cho Trợ lý HUS (Ví dụ: MAT3507 cần học môn gì trước?)…'
                    : 'Message HUS Assistant (e.g. What are the prerequisites for MAT3507?)…'
                }
                disabled={busy}
              />
              <button
                type="submit"
                className="btn btn-primary btn-sm"
                disabled={busy || !input.trim()}
                aria-label="Send"
              >
                <Send size={14} />
                <span>{lang === 'vi' ? 'Gửi' : 'Send'}</span>
              </button>
            </div>
            <div className="row-between" style={{ fontSize: 12 }}>
              <span className="muted">
                {lang === 'vi'
                  ? 'Hội thoại được lưu riêng theo từng ngành học.'
                  : 'Conversation history is stored separately per major.'}
              </span>
              <span className="muted">
                {config?.release_id ? `Release: ${config.release_id}` : ''}
              </span>
            </div>
          </form>
        </section>
      </div>

      <div className="muted" style={{ fontSize: 12, textAlign: 'center' }}>
        ⓘ{' '}
        {lang === 'vi'
          ? 'Dữ liệu trích xuất từ QĐ ban hành CTĐT ĐHKHTN (QĐ 3565, 3567, 3568, 3569). Đối chiếu PDF gốc trong phần dẫn chứng.'
          : 'Extracted from official HUS curriculum decisions (3565, 3567, 3568, 3569). Verify original PDFs in citations.'}
      </div>
    </div>
  );
}
