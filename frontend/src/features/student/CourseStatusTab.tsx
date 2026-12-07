import React, { useMemo, useState } from 'react';
import { BookmarkPlus, CheckCircle2, Lock, Plus, RefreshCw, Sparkles, Trash2 } from 'lucide-react';
import { academicApi } from '../../api/academic';
import { ApiError } from '../../api/client';
import type { CourseStatusItem, CourseStatusResponse, SemesterPlan } from '../../api/types';
import { StatusBadge } from '../../components/common/StatusBadge';
import { useI18n } from '../../contexts/I18nContext';

interface CourseStatusTabProps {
  board: CourseStatusResponse | null;
  plans: SemesterPlan[];
  selectedTrackId?: string;
  selectedPathId?: string;
  loading: boolean;
  onRefresh: () => void;
}

type ViewBucket = 'all' | 'eligible' | 'blocked' | 'completed';

function formatReasons(
  item: CourseStatusItem,
  prereqNames: Record<string, { name: string; name_en?: string | null }>,
): string {
  if (item.reasons && item.reasons.length > 0) {
    return item.reasons
      .map((r) => {
        if (r.missing_prerequisites && r.missing_prerequisites.length > 0) {
          const clauses = r.missing_prerequisites
            .map((clause) =>
              clause
                .map((code) => (prereqNames[code] ? `${code} (${prereqNames[code].name})` : code))
                .join(' / '),
            )
            .join(' & ');
          return `${r.message || 'Thiếu tiên quyết'}: ${clauses}`;
        }
        return r.message || r.kind || '';
      })
      .filter(Boolean)
      .join('; ');
  }
  return '';
}

export function CourseStatusTab({
  board,
  plans,
  selectedTrackId,
  selectedPathId,
  loading,
  onRefresh,
}: CourseStatusTabProps) {
  const { lang } = useI18n();
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [bucket, setBucket] = useState<ViewBucket>('all');
  const [search, setSearch] = useState('');

  const [draftCodes, setDraftCodes] = useState<string[]>([]);
  const [planTitle, setPlanTitle] = useState('Kế hoạch học kỳ tới');
  const [academicYear, setAcademicYear] = useState(new Date().getFullYear());
  const [semester, setSemester] = useState(1);
  const [maxCredits, setMaxCredits] = useState(20);
  const [saving, setSaving] = useState(false);

  const eligible = board?.courses?.eligible ?? [];
  const blocked = board?.courses?.blocked ?? [];
  const completed = board?.courses?.completed ?? [];
  const prereqNames = board?.prerequisite_courses ?? {};

  const filterList = (list: CourseStatusItem[]) => {
    if (!search.trim()) return list;
    const q = search.trim().toLowerCase();
    return list.filter(
      (c) =>
        c.code.toLowerCase().includes(q) ||
        c.name.toLowerCase().includes(q) ||
        (c.groups ?? []).some((g) => g.name.toLowerCase().includes(q)),
    );
  };

  const filteredCompleted = useMemo(() => filterList(completed), [completed, search]);
  const filteredEligible = useMemo(() => filterList(eligible), [eligible, search]);
  const filteredBlocked = useMemo(() => filterList(blocked), [blocked, search]);

  const allByCode = useMemo(() => {
    const map = new Map<string, CourseStatusItem>();
    for (const item of [...eligible, ...blocked, ...completed]) {
      map.set(item.code, item);
    }
    return map;
  }, [eligible, blocked, completed]);

  const draftCredits = useMemo(
    () => draftCodes.reduce((sum, code) => sum + (allByCode.get(code)?.credits ?? 0), 0),
    [draftCodes, allByCode],
  );

  const toggleCourse = (code: string) => {
    setDraftCodes((prev) =>
      prev.includes(code) ? prev.filter((c) => c !== code) : [...prev, code],
    );
  };

  const handleSavePlan = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!board?.plan_basis || draftCodes.length === 0) return;
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      await academicApi.createSemesterPlan({
        title: planTitle.trim() || 'Kế hoạch học kỳ',
        academic_year_start: academicYear,
        semester,
        max_credits: Math.min(30, Math.max(maxCredits, draftCredits)),
        selected_track_id: selectedTrackId || null,
        selected_graduation_path_id: selectedPathId || null,
        course_codes: draftCodes,
        expected_basis: board.plan_basis,
      });
      setNotice(lang === 'vi' ? 'Đã lưu kế hoạch học kỳ mới!' : 'Semester plan saved!');
      setDraftCodes([]);
      onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to save plan');
    } finally {
      setSaving(false);
    }
  };

  const handleDeletePlan = async (plan: SemesterPlan) => {
    setError(null);
    try {
      await academicApi.deleteSemesterPlan(plan.id, plan.version);
      setNotice(lang === 'vi' ? `Đã xóa kế hoạch "${plan.title}".` : `Deleted "${plan.title}".`);
      onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Delete failed');
    }
  };

  const total = board?.progress?.total;
  const earned = total?.earned_credits ?? 0;
  const required = total?.required_credits ?? 0;
  const pct = required > 0 ? Math.min(100, Math.round((earned / required) * 100)) : 0;

  return (
    <div className="stack">
      <div className="row-between">
        <div>
          <h2 className="card-title" style={{ fontSize: 21 }}>
            {lang === 'vi' ? 'Điều kiện học & Tiến độ CTĐT' : 'Course Eligibility & Progress'}
          </h2>
          <p className="card-subtitle">
            {board?.program_name
              ? `${board.program_name} (${board.program_id})`
              : lang === 'vi'
                ? 'Theo dõi môn đã hoàn thành, môn đủ điều kiện học tiếp và môn còn thiếu tiên quyết.'
                : 'Review completed, eligible, and prerequisite-blocked courses.'}
          </p>
        </div>
        <button type="button" className="btn btn-sm" onClick={onRefresh} disabled={loading}>
          <RefreshCw size={14} />
          <span>{lang === 'vi' ? 'Làm mới' : 'Refresh'}</span>
        </button>
      </div>

      {error && <div className="alert alert-danger">{error}</div>}
      {notice && <div className="alert alert-success">{notice}</div>}

      {/* 2 Summary Cards matching .course-status-summary */}
      <div className="grid grid-2">
        <div className="card stack" style={{ gap: 8 }}>
          <span className="kpi-label">
            {lang === 'vi' ? 'Tiến độ tín chỉ chương trình' : 'Program credit progress'}
          </span>
          <div className="kpi-value">
            {earned} / {required || '—'} TC
          </div>
          <div className="progress-track">
            <div
              className="progress-fill"
              style={{ width: `${pct}%`, background: 'var(--success)' }}
            />
          </div>
          <span className="muted" style={{ fontSize: 12 }}>
            {pct}% {lang === 'vi' ? 'hoàn thành' : 'complete'} ·{' '}
            {total?.remaining_credits ?? 0} TC {lang === 'vi' ? 'còn lại' : 'remaining'}
          </span>
        </div>

        <div className="card stack" style={{ gap: 10 }}>
          <span className="kpi-label">
            {lang === 'vi' ? 'Tổng quan trạng thái học phần' : 'Course status breakdown'}
          </span>
          <div className="grid grid-3">
            <div className="card-soft">
              <div className="kpi-label">{lang === 'vi' ? 'Đã xong' : 'Completed'}</div>
              <strong style={{ fontSize: 22, color: 'var(--success)' }}>{completed.length}</strong>
            </div>
            <div className="card-soft">
              <div className="kpi-label">{lang === 'vi' ? 'Đủ ĐK học' : 'Eligible'}</div>
              <strong style={{ fontSize: 22, color: 'var(--warning)' }}>{eligible.length}</strong>
            </div>
            <div className="card-soft">
              <div className="kpi-label">{lang === 'vi' ? 'Chưa đủ ĐK' : 'Blocked'}</div>
              <strong style={{ fontSize: 22, color: 'var(--danger)' }}>{blocked.length}</strong>
            </div>
          </div>
        </div>
      </div>

      {/* Collapsible Knowledge Blocks Breakdown */}
      {board?.progress && board.progress.blocks.length > 0 && (
        <details className="card">
          <summary style={{ cursor: 'pointer', fontWeight: 700, fontSize: 14 }}>
            {lang === 'vi'
              ? 'Tiến độ theo khối kiến thức & nhóm tự chọn'
              : 'Breakdown by knowledge blocks & choice groups'}
          </summary>
          <div className="grid grid-2" style={{ marginTop: 12 }}>
            {board.progress.blocks.map((blk) => {
              const req = blk.required_credits ?? 0;
              const bpct = req > 0 ? Math.min(100, Math.round((blk.earned_credits / req) * 100)) : 0;
              return (
                <div key={blk.id} className="card-soft stack" style={{ gap: 6 }}>
                  <div className="row-between">
                    <strong>{blk.name}</strong>
                    <StatusBadge tone={req > 0 && blk.earned_credits >= req ? 'success' : 'primary'}>
                      {blk.earned_credits} / {req || '—'} TC
                    </StatusBadge>
                  </div>
                  <div className="progress-track" style={{ height: 6 }}>
                    <div className="progress-fill" style={{ width: `${bpct}%` }} />
                  </div>
                </div>
              );
            })}
          </div>
        </details>
      )}

      {/* Filter & View Bar */}
      <div className="card-soft row-between">
        <div className="subtabs">
          <button
            type="button"
            className={`subtab-btn ${bucket === 'all' ? 'active' : ''}`}
            onClick={() => setBucket('all')}
          >
            {lang === 'vi' ? 'Tất cả (3 cột)' : 'All (3 columns)'}
          </button>
          <button
            type="button"
            className={`subtab-btn ${bucket === 'eligible' ? 'active' : ''}`}
            onClick={() => setBucket('eligible')}
          >
            <CheckCircle2 size={13} style={{ marginRight: 5 }} />
            {lang === 'vi' ? 'Có thể học tiếp' : 'Eligible'} ({eligible.length})
          </button>
          <button
            type="button"
            className={`subtab-btn ${bucket === 'blocked' ? 'active' : ''}`}
            onClick={() => setBucket('blocked')}
          >
            <Lock size={13} style={{ marginRight: 5 }} />
            {lang === 'vi' ? 'Chưa đủ điều kiện' : 'Blocked'} ({blocked.length})
          </button>
          <button
            type="button"
            className={`subtab-btn ${bucket === 'completed' ? 'active' : ''}`}
            onClick={() => setBucket('completed')}
          >
            {lang === 'vi' ? 'Đã hoàn thành' : 'Completed'} ({completed.length})
          </button>
        </div>

        <input
          type="search"
          className="input"
          style={{ maxWidth: 260, padding: '7px 10px', fontSize: 13 }}
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder={lang === 'vi' ? 'Tìm mã môn, tên, nhóm…' : 'Search code, title, group…'}
        />
      </div>

      {/* 3-Column Semantic Board matching .course-status */}
      <div className={bucket === 'all' ? 'status-columns-3' : 'stack'}>
        {(bucket === 'all' || bucket === 'completed') && (
          <section className="status-column">
            <div className="row-between">
              <strong style={{ color: 'var(--success)' }}>
                {lang === 'vi' ? 'Đã hoàn thành' : 'Completed'}
              </strong>
              <StatusBadge tone="success">{filteredCompleted.length}</StatusBadge>
            </div>
            {filteredCompleted.map((c, idx) => (
              <div
                key={c.code}
                className="course-card course-state-completed card-lift"
                style={{ animationDelay: `${Math.min(10, idx) * 25}ms` }}
              >
                <div className="row-between">
                  <span className="mono" style={{ fontSize: 12, fontWeight: 700 }}>
                    {c.code}
                  </span>
                  <span className="muted" style={{ fontSize: 12 }}>
                    {c.credits} TC
                  </span>
                </div>
                <strong style={{ fontSize: 13 }}>{c.name}</strong>
                {c.is_improvable && (
                  <StatusBadge tone="warning">
                    {lang === 'vi' ? 'Có thể cải thiện' : 'Improvable'}
                  </StatusBadge>
                )}
              </div>
            ))}
          </section>
        )}

        {(bucket === 'all' || bucket === 'eligible') && (
          <section className="status-column">
            <div className="row-between">
              <strong style={{ color: 'var(--warning)' }}>
                {lang === 'vi' ? 'Có thể học tiếp' : 'Eligible'}
              </strong>
              <StatusBadge tone="warning">{filteredEligible.length}</StatusBadge>
            </div>
            {filteredEligible.map((c) => {
              const picked = draftCodes.includes(c.code);
              return (
                <div
                  key={c.code}
                  className="course-card course-state-eligible card-lift"
                  style={{ animationDelay: `${Math.min(10, filteredEligible.indexOf(c)) * 25}ms` }}
                >
                  <div className="row-between">
                    <label
                      className="row"
                      style={{ gap: 6, cursor: 'pointer', fontSize: 12, fontWeight: 700 }}
                    >
                      <input
                        type="checkbox"
                        checked={picked}
                        onChange={() => toggleCourse(c.code)}
                      />
                      <span className="mono">{c.code}</span>
                    </label>
                    <span className="muted" style={{ fontSize: 12 }}>
                      {c.credits} TC
                    </span>
                  </div>
                  <strong style={{ fontSize: 13 }}>{c.name}</strong>
                  <div className="row" style={{ gap: 6 }}>
                    {c.is_retake && (
                      <StatusBadge tone="danger">
                        {lang === 'vi' ? 'Học lại (điểm F)' : 'Retake (F)'}
                      </StatusBadge>
                    )}
                    {c.suggested && (
                      <StatusBadge tone="primary">
                        {lang === 'vi' ? 'Đề xuất' : 'Suggested'}
                      </StatusBadge>
                    )}
                  </div>
                </div>
              );
            })}
          </section>
        )}

        {(bucket === 'all' || bucket === 'blocked') && (
          <section className="status-column">
            <div className="row-between">
              <strong style={{ color: 'var(--danger)' }}>
                {lang === 'vi' ? 'Chưa đủ điều kiện' : 'Blocked'}
              </strong>
              <StatusBadge tone="danger">{filteredBlocked.length}</StatusBadge>
            </div>
            {filteredBlocked.map((c) => {
              const reasonText = formatReasons(c, prereqNames);
              return (
                <div
                  key={c.code}
                  className="course-card course-state-blocked card-lift"
                  style={{ animationDelay: `${Math.min(10, filteredBlocked.indexOf(c)) * 25}ms` }}
                >
                  <div className="row-between">
                    <span className="mono" style={{ fontSize: 12, fontWeight: 700 }}>
                      {c.code}
                    </span>
                    <span className="muted" style={{ fontSize: 12 }}>
                      {c.credits} TC
                    </span>
                  </div>
                  <strong style={{ fontSize: 13 }}>{c.name}</strong>
                  {reasonText && (
                    <span className="muted" style={{ fontSize: 11 }}>
                      {reasonText}
                    </span>
                  )}
                </div>
              );
            })}
          </section>
        )}
      </div>

      {/* Semester Plan Builder & Saved Plans */}
      <div className="card stack">
        <div className="row-between">
          <div className="row">
            <BookmarkPlus size={18} color="var(--primary)" />
            <h3 className="card-title">
              {lang === 'vi' ? 'Kế hoạch học kỳ' : 'Semester Plans'}
            </h3>
          </div>
          <div className="row">
            {board?.plan?.course_codes && board.plan.course_codes.length > 0 && (
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => setDraftCodes(board.plan!.course_codes)}
              >
                <Sparkles size={13} />
                <span>
                  {lang === 'vi'
                    ? `Chọn bộ gợi ý (${board.plan.suggested_credits} TC)`
                    : `Pick suggested (${board.plan.suggested_credits} cr)`}
                </span>
              </button>
            )}
            <StatusBadge tone={draftCredits > maxCredits ? 'warning' : 'primary'}>
              {draftCodes.length} {lang === 'vi' ? 'môn' : 'courses'} · {draftCredits} / {maxCredits} TC
            </StatusBadge>
          </div>
        </div>

        <form className="grid grid-4" onSubmit={handleSavePlan}>
          <div className="field">
            <label htmlFor="plan-title">{lang === 'vi' ? 'Tên kế hoạch' : 'Plan Title'}</label>
            <input
              id="plan-title"
              className="input"
              value={planTitle}
              onChange={(e) => setPlanTitle(e.target.value)}
              required
            />
          </div>
          <div className="field">
            <label htmlFor="plan-year">{lang === 'vi' ? 'Năm học' : 'Academic Year'}</label>
            <input
              id="plan-year"
              type="number"
              className="input"
              value={academicYear}
              onChange={(e) => setAcademicYear(Number(e.target.value) || 2026)}
            />
          </div>
          <div className="field">
            <label htmlFor="plan-sem">{lang === 'vi' ? 'Học kỳ' : 'Semester'}</label>
            <select
              id="plan-sem"
              className="select"
              value={semester}
              onChange={(e) => setSemester(Number(e.target.value))}
            >
              <option value={1}>HK 1</option>
              <option value={2}>HK 2</option>
              <option value={3}>HK Hè</option>
            </select>
          </div>
          <div className="field">
            <label htmlFor="plan-max">{lang === 'vi' ? 'Tín chỉ mục tiêu' : 'Max Credits'}</label>
            <div className="row">
              <input
                id="plan-max"
                type="number"
                min={1}
                max={30}
                className="input"
                value={maxCredits}
                onChange={(e) => setMaxCredits(Number(e.target.value) || 18)}
              />
              <button
                type="submit"
                className="btn btn-primary"
                disabled={saving || draftCodes.length === 0 || !board?.plan_basis}
              >
                <Plus size={14} />
                <span>{lang === 'vi' ? 'Lưu' : 'Save'}</span>
              </button>
            </div>
          </div>
        </form>

        {plans.length > 0 && (
          <div className="stack" style={{ marginTop: 6 }}>
            {plans.map((plan) => (
              <div key={plan.id} className="card-soft row-between">
                <div className="stack" style={{ gap: 4 }}>
                  <div className="row">
                    <strong>{plan.title}</strong>
                    <StatusBadge tone="primary">
                      {plan.academic_year_start} · HK{plan.semester}
                    </StatusBadge>
                  </div>
                  <div className="row" style={{ gap: 6 }}>
                    {plan.course_codes.map((code) => (
                      <span key={code} className="badge badge-neutral mono">
                        {code}
                      </span>
                    ))}
                  </div>
                </div>
                <button
                  type="button"
                  className="btn btn-sm btn-danger"
                  onClick={() => void handleDeletePlan(plan)}
                >
                  <Trash2 size={14} />
                  <span>{lang === 'vi' ? 'Xóa' : 'Delete'}</span>
                </button>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
