import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ExternalLink, FileText, MessageSquarePlus, Send, Trash2 } from 'lucide-react';
import { ApiError } from '../../api/client';
import { husApi } from '../../api/hus';
import type {
  HUSChatSessionMessage,
  HUSChatSessionSummary,
  HUSCitation,
  HUSConfigResponse,
  HUSCourseContext,
  HUSMajor,
  HUSQuestionCatalogGroup,
  HUSQuestionCatalogItem,
} from '../../api/types';
import { StatusBadge } from '../../components/common/StatusBadge';
import { useI18n } from '../../contexts/I18nContext';
import {
  OFFICIAL_PROGRAM_PAGE_LABEL_EN,
  OFFICIAL_PROGRAM_PAGE_LABEL_VI,
  buildRecentTurns,
  buildTurnContextFromResponse,
  citationLabel,
  citationSourcePageURL,
  citationURL,
  confirmedCourse,
  displayReply,
  groupCitations,
  normalizeChatResponse,
  normalizeTurnContext,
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
  | { kind: 'ul'; items: string[] }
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
      if (!sawBlank && prev && prev.kind === 'ul') {
        prev.items.push(bulletMatch[1].trim());
      } else {
        blocks.push({ kind: 'ul', items: [bulletMatch[1].trim()] });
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
                <li key={i}>{renderInlineTokens(item)}</li>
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

export function HusLookupTab() {
  const { lang } = useI18n();
  const [config, setConfig] = useState<HUSConfigResponse | null>(null);
  const [major, setMajor] = useState<HUSMajor>('computer_science');
  const [catalogSearch, setCatalogSearch] = useState('');
  const [questionGroups, setQuestionGroups] = useState<HUSQuestionCatalogGroup[]>([]);

  const [sessions, setSessions] = useState<HUSChatSessionSummary[]>([]);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<HUSChatSessionMessage[]>([]);
  const [lastResolvedCourseCode, setLastResolvedCourseCode] = useState<string | null>(null);

  const [input, setInput] = useState('');
  const [allowRewrite, setAllowRewrite] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const feedRef = useRef<HTMLDivElement | null>(null);
  const sessionOpSeqRef = useRef(0);
  const majorRef = useRef<HUSMajor>(major);
  majorRef.current = major;

  useEffect(() => {
    void (async () => {
      try {
        const cfg = await husApi.getConfig();
        setConfig(cfg);
        if (cfg.majors.length > 0) {
          setMajor(cfg.majors[0].id);
        }
      } catch (err) {
        setError(err instanceof ApiError ? err.detail : 'Failed to load HUS RAG config');
      }
    })();
  }, []);

  const activeMajorMeta = config?.majors.find((m) => m.id === major);

  useEffect(() => {
    const version = activeMajorMeta?.version;
    if (!version) return;
    let active = true;
    void (async () => {
      try {
        const [qRes, sRes] = await Promise.all([
          husApi.getQuestions(major, version).catch(() => ({ groups: [] })),
          husApi.listSessions(major).catch(() => ({ sessions: [] })),
        ]);
        if (!active) return;
        setQuestionGroups(Array.isArray(qRes.groups) ? qRes.groups : []);
        setSessions(sRes.sessions ?? []);
      } catch {
        // ignore secondary errors
      }
    })();
    return () => {
      active = false;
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

  const openSession = async (sessionId: string) => {
    if (sending) return;
    const opSeq = ++sessionOpSeqRef.current;
    const reqMajor = major;
    setError(null);
    try {
      const detail = await husApi.getSession(sessionId, reqMajor);
      if (sessionOpSeqRef.current !== opSeq || majorRef.current !== reqMajor) return;
      const loadedMessages = detail.messages ?? [];
      setActiveSessionId(detail.session_id);
      setMessages(loadedMessages);
      let restoredCourse: string | null = null;
      for (let i = loadedMessages.length - 1; i >= 0; i--) {
        const m = loadedMessages[i];
        if (m.role === 'assistant' && m.context) {
          const normalizedCtx = normalizeTurnContext(m.context);
          if (normalizedCtx?.course_code) {
            restoredCourse = normalizedCtx.course_code;
            break;
          }
        }
      }
      setLastResolvedCourseCode(restoredCourse);
    } catch (err) {
      if (sessionOpSeqRef.current !== opSeq || majorRef.current !== reqMajor) return;
      setError(err instanceof ApiError ? err.detail : 'Failed to load chat session');
    }
  };

  const handleNewChat = () => {
    sessionOpSeqRef.current += 1;
    setActiveSessionId(null);
    setMessages([]);
    setLastResolvedCourseCode(null);
    setSending(false);
    setError(null);
  };

  const handleDeleteSession = async (sessionId: string) => {
    if (sending) return;
    const opSeq = ++sessionOpSeqRef.current;
    const reqMajor = major;
    try {
      await husApi.deleteSession(sessionId, reqMajor);
      if (majorRef.current !== reqMajor) return;
      setSessions((prev) => prev.filter((s) => s.session_id !== sessionId));
      if (sessionOpSeqRef.current === opSeq && activeSessionId === sessionId) {
        handleNewChat();
      }
    } catch (err) {
      if (sessionOpSeqRef.current !== opSeq || majorRef.current !== reqMajor) return;
      setError(err instanceof ApiError ? err.detail : 'Delete session failed');
    }
  };

  const sendQuestion = async (questionText: string, item?: HUSQuestionCatalogItem) => {
    const trimmed = questionText.trim();
    if (!trimmed || sending) return;
    const opSeq = sessionOpSeqRef.current;
    const reqMajor = major;
    setSending(true);
    setError(null);
    setInput('');

    const priorMessages = messages;
    const version = (item?.request?.version as string | undefined) ?? activeMajorMeta?.version;
    const recentTurns = version
      ? buildRecentTurns(priorMessages, reqMajor, version, config?.release_id ?? null)
      : [];

    const userMsg: HUSChatSessionMessage = {
      role: 'user',
      text: trimmed,
      citations: [],
      timestamp: new Date().toISOString(),
    };
    setMessages((prev) => [...prev, userMsg]);

    try {
      let sid = activeSessionId;
      if (!sid) {
        const created = await husApi.createSession({
          major: reqMajor,
          title: trimmed.slice(0, 80),
        });
        if (sessionOpSeqRef.current !== opSeq || majorRef.current !== reqMajor) return;
        sid = created.session.session_id;
        setActiveSessionId(sid);
        setSessions((prev) => [created.session, ...prev]);
      }

      await husApi.appendSessionMessage(sid, {
        major: reqMajor,
        role: 'user',
        text: trimmed,
      });
      if (sessionOpSeqRef.current !== opSeq || majorRef.current !== reqMajor) return;

      const scopedReq = item?.request ?? {};
      const explicitCourseCode = scopedReq.course_code as string | undefined;
      const courseContext: HUSCourseContext | undefined =
        !explicitCourseCode && lastResolvedCourseCode && version
          ? {
              major: reqMajor,
              version,
              course_code: lastResolvedCourseCode,
            }
          : undefined;

      const rawReply = await husApi.chat({
        question: trimmed,
        major: reqMajor,
        dataset: (scopedReq.dataset as 'auto' | 'f1' | 'f2' | 'f3' | undefined) ?? 'auto',
        version,
        course_code: explicitCourseCode,
        field: scopedReq.field as string | undefined,
        group_key: scopedReq.group_key as string | undefined,
        program_variant: scopedReq.program_variant as string | undefined,
        allow_generated_reference: true,
        allow_llm_rewrite: allowRewrite && Boolean(config?.llm_rewrite_available),
        ...(recentTurns.length > 0 ? { recent_turns: recentTurns } : {}),
        ...(courseContext ? { course_context: courseContext } : {}),
      });
      if (sessionOpSeqRef.current !== opSeq || majorRef.current !== reqMajor) return;

      const normalized = normalizeChatResponse(rawReply);
      const turnContext = version
        ? buildTurnContextFromResponse(rawReply, {
            major: reqMajor,
            version,
            release_id: config?.release_id ?? null,
          })
        : null;

      if (normalized.status === 'answered') {
        setLastResolvedCourseCode(confirmedCourse(normalized));
      }

      const assistantMsg: HUSChatSessionMessage = {
        role: 'assistant',
        text: normalized.reply,
        citations: normalized.citations,
        generation_mode: normalized.generation_mode ?? normalized.status ?? null,
        timestamp: new Date().toISOString(),
        context: turnContext,
      };
      setMessages((prev) => [...prev, assistantMsg]);

      await husApi
        .appendSessionMessage(sid, {
          major: reqMajor,
          role: 'assistant',
          text: normalized.reply,
          citations: normalized.citations,
          generation_mode: normalized.generation_mode ?? undefined,
          context: turnContext,
        })
        .catch(() => undefined);
    } catch (err) {
      if (sessionOpSeqRef.current !== opSeq || majorRef.current !== reqMajor) return;
      setError(err instanceof ApiError ? err.detail : 'Chat request failed');
    } finally {
      if (sessionOpSeqRef.current === opSeq) {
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
            className="select"
            style={{ width: 'auto', minWidth: 220 }}
            value={major}
            disabled={sending}
            onChange={(e) => {
              const nextMajor = e.target.value as HUSMajor;
              majorRef.current = nextMajor;
              setMajor(nextMajor);
              handleNewChat();
            }}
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
            disabled={sending}
            onClick={handleNewChat}
          >
            <MessageSquarePlus size={14} />
            <span>{lang === 'vi' ? '+ Đoạn chat mới' : '+ New Chat'}</span>
          </button>
        </div>
      </div>

      {error && <div className="alert alert-danger">{error}</div>}

      <div className="lookup-grid">
        {/* Left sidebar: Sessions + Accordion Question Groups */}
        <aside className="card stack" style={{ padding: 14 }}>
          {sessions.length > 0 && (
            <div className="stack" style={{ gap: 6 }}>
              <strong style={{ fontSize: 13 }}>
                {lang === 'vi' ? 'Lịch sử hội thoại' : 'Recent Sessions'}
              </strong>
              <div className="stack" style={{ gap: 4, maxHeight: 165, overflowY: 'auto' }}>
                {sessions.map((s) => (
                  <div
                    key={s.session_id}
                    className="row-between card-soft"
                    style={{
                      padding: '7px 10px',
                      borderColor: activeSessionId === s.session_id ? 'var(--primary)' : undefined,
                    }}
                  >
                    <button
                      type="button"
                      className="btn-ghost"
                      disabled={sending}
                      style={{
                        border: 0,
                        textAlign: 'left',
                        cursor: sending ? 'not-allowed' : 'pointer',
                        flex: 1,
                        fontSize: 12,
                        fontWeight: activeSessionId === s.session_id ? 700 : 500,
                      }}
                      onClick={() => void openSession(s.session_id)}
                    >
                      {s.title}
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm btn-ghost"
                      disabled={sending}
                      onClick={() => void handleDeleteSession(s.session_id)}
                      aria-label="Delete session"
                    >
                      <Trash2 size={12} />
                    </button>
                  </div>
                ))}
              </div>
            </div>
          )}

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
                        style={{
                          textAlign: 'left',
                          cursor: 'pointer',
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
                      <FormattedReply text={msg.text} citations={msg.citations} />
                    ) : (
                      <div>{msg.text}</div>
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
                disabled={sending}
              />
              <button
                type="submit"
                className="btn btn-primary btn-sm"
                disabled={sending || !input.trim()}
                aria-label="Send"
              >
                <Send size={14} />
                <span>{lang === 'vi' ? 'Gửi' : 'Send'}</span>
              </button>
            </div>
            <div className="row-between" style={{ fontSize: 12 }}>
              <label style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                <input
                  type="checkbox"
                  checked={allowRewrite}
                  onChange={(e) => setAllowRewrite(e.target.checked)}
                  disabled={!config?.llm_rewrite_available}
                />
                <span className="muted">
                  {config?.llm_rewrite_available
                    ? lang === 'vi'
                      ? `Bật diễn đạt lại bằng AI (${config.llm_rewrite_provider ?? 'LLM'})`
                      : `Enable AI rewrite (${config.llm_rewrite_provider ?? 'LLM'})`
                    : lang === 'vi'
                      ? 'Gemini chưa được bật trên server'
                      : 'AI rewrite disabled on server'}
                </span>
              </label>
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
