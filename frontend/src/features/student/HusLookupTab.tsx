import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  ChevronDown,
  ChevronUp,
  ExternalLink,
  FileText,
  MessageSquarePlus,
  Send,
  SlidersHorizontal,
  Trash2,
} from 'lucide-react';
import { apiUrl, ApiError } from '../../api/client';
import { husApi } from '../../api/hus';
import type {
  HUSChatSessionMessage,
  HUSChatSessionSummary,
  HUSConfigResponse,
  HUSMajor,
  HUSQuestionCatalogGroup,
  HUSQuestionCatalogItem,
} from '../../api/types';
import { StatusBadge } from '../../components/common/StatusBadge';
import { useI18n } from '../../contexts/I18nContext';

/** Render inline bold (**text**) and `code` safely via React nodes without HTML injection. */
function renderInlineTokens(text: string): React.ReactNode[] {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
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
    return <React.Fragment key={idx}>{part}</React.Fragment>;
  });
}

function FormattedReply({ text }: { text: string }) {
  const lines = text.split(/\r?\n/);
  return (
    <div className="stack" style={{ gap: 6 }}>
      {lines.map((rawLine, idx) => {
        const line = rawLine.trim();
        if (!line) return <div key={idx} style={{ height: 4 }} />;
        const bulletMatch = line.match(/^[-*•]\s+(.*)$/);
        if (bulletMatch) {
          return (
            <div key={idx} style={{ paddingLeft: 14, position: 'relative' }}>
              <span style={{ position: 'absolute', left: 2 }}>•</span>
              {renderInlineTokens(bulletMatch[1])}
            </div>
          );
        }
        return (
          <div key={idx} style={{ lineHeight: 1.55 }}>
            {renderInlineTokens(rawLine)}
          </div>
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

  const [input, setInput] = useState('');
  const [allowRewrite, setAllowRewrite] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [mobilePanelOpen, setMobilePanelOpen] = useState(false);

  const feedRef = useRef<HTMLDivElement | null>(null);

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
    setError(null);
    try {
      const detail = await husApi.getSession(sessionId);
      setActiveSessionId(detail.session_id);
      setMessages(detail.messages ?? []);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to load chat session');
    }
  };

  const handleNewChat = () => {
    setActiveSessionId(null);
    setMessages([]);
    setError(null);
  };

  const handleDeleteSession = async (sessionId: string) => {
    try {
      await husApi.deleteSession(sessionId);
      setSessions((prev) => prev.filter((s) => s.session_id !== sessionId));
      if (activeSessionId === sessionId) handleNewChat();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Delete session failed');
    }
  };

  const sendQuestion = async (questionText: string, item?: HUSQuestionCatalogItem) => {
    const trimmed = questionText.trim();
    if (!trimmed || sending) return;
    setSending(true);
    setError(null);
    setInput('');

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
          major,
          title: trimmed.slice(0, 80),
        });
        sid = created.session.session_id;
        setActiveSessionId(sid);
        setSessions((prev) => [created.session, ...prev]);
      }

      await husApi.appendSessionMessage(sid, {
        major,
        role: 'user',
        text: trimmed,
      });

      const scopedReq = item?.request ?? {};
      const reply = await husApi.chat({
        question: trimmed,
        major,
        dataset: (scopedReq.dataset as 'auto' | 'f1' | 'f2' | 'f3' | undefined) ?? 'auto',
        version: (scopedReq.version as string | undefined) ?? activeMajorMeta?.version,
        course_code: scopedReq.course_code as string | undefined,
        field: scopedReq.field as string | undefined,
        group_key: scopedReq.group_key as string | undefined,
        program_variant: scopedReq.program_variant as string | undefined,
        allow_generated_reference: true,
        allow_llm_rewrite: allowRewrite && Boolean(config?.llm_rewrite_available),
      });

      const assistantMsg: HUSChatSessionMessage = {
        role: 'assistant',
        text: reply.reply,
        citations: reply.citations ?? [],
        generation_mode: reply.generation_mode ?? reply.status,
        timestamp: new Date().toISOString(),
      };
      setMessages((prev) => [...prev, assistantMsg]);

      await husApi
        .appendSessionMessage(sid, {
          major,
          role: 'assistant',
          text: reply.reply,
          citations: reply.citations ?? [],
          generation_mode: reply.generation_mode ?? undefined,
        })
        .catch(() => undefined);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Chat request failed');
    } finally {
      setSending(false);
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

        <div className="row lookup-header-controls">
          <select
            className="select lookup-major-select"
            value={major}
            onChange={(e) => {
              setMajor(e.target.value as HUSMajor);
              handleNewChat();
            }}
          >
            {(config?.majors ?? []).map((m) => (
              <option key={m.id} value={m.id}>
                {m.label} ({m.version})
              </option>
            ))}
          </select>
          <button type="button" className="btn btn-sm" onClick={handleNewChat}>
            <MessageSquarePlus size={14} />
            <span>{lang === 'vi' ? '+ Đoạn chat mới' : '+ New Chat'}</span>
          </button>
        </div>
      </div>

      {error && <div className="alert alert-danger">{error}</div>}

      <button
        type="button"
        className="btn lookup-mobile-drawer-toggle"
        aria-expanded={mobilePanelOpen}
        onClick={() => setMobilePanelOpen((v) => !v)}
      >
        <span className="row" style={{ gap: 8 }}>
          <SlidersHorizontal size={15} />
          <span>
            {lang === 'vi'
              ? `Lịch sử (${sessions.length}) & Câu hỏi gợi ý (${filteredGroups.reduce((n, g) => n + g.questions.length, 0)})`
              : `History (${sessions.length}) & Suggested (${filteredGroups.reduce((n, g) => n + g.questions.length, 0)})`}
          </span>
        </span>
        {mobilePanelOpen ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
      </button>

      <div className="lookup-grid">
        {/* Left sidebar: Sessions + Accordion Question Groups */}
        <aside className={`card stack lookup-sidebar ${mobilePanelOpen ? 'is-open' : ''}`} style={{ padding: 14 }}>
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
                      style={{
                        border: 0,
                        textAlign: 'left',
                        cursor: 'pointer',
                        flex: 1,
                        fontSize: 12,
                        fontWeight: activeSessionId === s.session_id ? 700 : 500,
                      }}
                      onClick={() => {
                        setMobilePanelOpen(false);
                        void openSession(s.session_id);
                      }}
                    >
                      {s.title}
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm btn-ghost"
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
                        onClick={() => {
                          setMobilePanelOpen(false);
                          void sendQuestion(item.question, item);
                        }}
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
              messages.map((msg, idx) => (
                <div key={idx} className={`chat-bubble ${msg.role} card-lift`}>
                  {msg.role === 'assistant' ? (
                    <FormattedReply text={msg.text} />
                  ) : (
                    <div>{msg.text}</div>
                  )}

                  {msg.role === 'assistant' && msg.citations && msg.citations.length > 0 && (
                    <div className="stack" style={{ marginTop: 10, gap: 6 }}>
                      {msg.citations.map((cit, ci) => (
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
                          <div className="row-between">
                            <span className="row" style={{ gap: 5 }}>
                              <FileText size={12} />
                              <strong>{cit.display_label || cit.label}</strong>
                              {cit.pdf_page && <span>(tr. {cit.pdf_page})</span>}
                            </span>
                            {cit.open_url && (
                              <a
                                href={apiUrl(cit.open_url)}
                                target="_blank"
                                rel="noreferrer"
                                className="row"
                                style={{ gap: 4 }}
                              >
                                <span>{lang === 'vi' ? 'Mở nguồn' : 'Open source'}</span>
                                <ExternalLink size={11} />
                              </a>
                            )}
                          </div>
                          {cit.quote && (
                            <div className="muted" style={{ marginTop: 4 }}>
                              “{cit.quote.slice(0, 220)}
                              {cit.quote.length > 220 ? '…' : ''}”
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              ))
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
