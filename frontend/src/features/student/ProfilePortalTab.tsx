import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowLeft,
  CheckCircle2,
  Link2,
  RefreshCw,
  Trash2,
  Unlink,
} from 'lucide-react';
import { academicApi } from '../../api/academic';
import { ApiError } from '../../api/client';
import { portalApi } from '../../api/portal';
import type {
  AcademicProgramResponse,
  CourseStatusResponse,
  PortalConnectionStatus,
  PortalProfileResponse,
} from '../../api/types';
import { Modal } from '../../components/common/Modal';
import { StatusBadge } from '../../components/common/StatusBadge';
import { useI18n } from '../../contexts/I18nContext';

interface ProfilePortalTabProps {
  profile: PortalProfileResponse | null;
  programOptions: AcademicProgramResponse | null;
  board: CourseStatusResponse | null;
  onChanged: () => void;
  onBackDashboard: () => void;
}

function extractGpa4(rows: string[][] | undefined): string | null {
  if (!Array.isArray(rows)) return null;
  const label = 'Điểm trung bình tích lũy hệ 4';
  for (const row of rows) {
    if (!Array.isArray(row)) continue;
    for (let i = 0; i < row.length; i++) {
      const cell = String(row[i] ?? '').trim();
      if (cell.toLowerCase().startsWith(label.toLowerCase())) {
        const suffix = cell.slice(label.length).replace(/^[\s:：]+/, '').trim();
        if (suffix) return suffix;
        if (i + 1 < row.length && String(row[i + 1] ?? '').trim()) {
          return String(row[i + 1]).trim();
        }
      }
    }
  }
  return null;
}

export function ProfilePortalTab({
  profile,
  programOptions,
  board,
  onChanged,
  onBackDashboard,
}: ProfilePortalTabProps) {
  const { lang } = useI18n();
  const [conn, setConn] = useState<PortalConnectionStatus | null>(null);
  const [selectedProgramId, setSelectedProgramId] = useState('');
  const [selectedCohort, setSelectedCohort] = useState<number | ''>('');

  const [portalUser, setPortalUser] = useState('');
  const [portalPass, setPortalPass] = useState('');
  const [showReauthModal, setShowReauthModal] = useState(false);
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);

  const [busy, setBusy] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [search, setSearch] = useState('');
  const [termFilter, setTermFilter] = useState('ALL');

  const pollTimer = useRef<number | null>(null);

  const loadConn = async () => {
    const c = await portalApi.getConnection().catch(() => null);
    setConn(c);
  };

  useEffect(() => {
    void loadConn();
    return () => {
      if (pollTimer.current) window.clearInterval(pollTimer.current);
    };
  }, []);

  useEffect(() => {
    if (!programOptions) return;
    const defaultProg =
      programOptions.binding?.program_id ||
      programOptions.resolved_binding?.program_id ||
      programOptions.suggested_program_id ||
      programOptions.program_candidates?.[0] ||
      '';
    const defaultCohort =
      programOptions.binding?.cohort ??
      programOptions.resolved_binding?.cohort ??
      programOptions.suggested_cohort ??
      '';
    setSelectedProgramId((prev) => prev || defaultProg);
    setSelectedCohort((prev) => (prev !== '' ? prev : defaultCohort));
  }, [programOptions]);

  const pollSyncJob = (jobId: string) => {
    if (pollTimer.current) window.clearInterval(pollTimer.current);
    pollTimer.current = window.setInterval(async () => {
      try {
        const job = await portalApi.getSyncJob(jobId);
        setStatusMsg(
          lang === 'vi'
            ? `Đang đồng bộ: ${job.state}${job.stage ? ` (${job.stage})` : ''}`
            : `Sync status: ${job.state}${job.stage ? ` (${job.stage})` : ''}`,
        );
        if (['completed', 'done', 'succeeded', 'failed', 'cancelled'].includes(job.state)) {
          if (pollTimer.current) window.clearInterval(pollTimer.current);
          setBusy(false);
          if (job.state === 'failed') {
            setError(job.error || job.detail || 'Sync failed');
          } else {
            onChanged();
            void loadConn();
          }
        }
      } catch (err) {
        if (pollTimer.current) window.clearInterval(pollTimer.current);
        setBusy(false);
        setError(err instanceof ApiError ? err.detail : 'Sync polling failed');
      }
    }, 1500);
  };

  const handleConnect = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setStatusMsg(null);
    try {
      const res = await portalApi.connect({ username: portalUser.trim(), password: portalPass });
      setPortalPass('');
      setShowReauthModal(false);
      setStatusMsg(
        res.warning
          ? `${lang === 'vi' ? 'Đã đồng bộ' : 'Synced'} (${res.warning})`
          : lang === 'vi'
            ? 'Đã cập nhật bảng điểm từ cổng đào tạo VNU.'
            : 'VNU transcript updated successfully.',
      );
      onChanged();
      await loadConn();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Connection failed');
    } finally {
      setBusy(false);
    }
  };

  const handleSync = async () => {
    setBusy(true);
    setError(null);
    setStatusMsg(lang === 'vi' ? 'Đang cập nhật bảng điểm mới nhất…' : 'Refreshing transcript…');
    try {
      const job = await portalApi.startSync();
      if (job.job_id) {
        pollSyncJob(job.job_id);
      } else {
        setBusy(false);
        onChanged();
      }
    } catch (err) {
      setBusy(false);
      if (err instanceof ApiError && (err.status === 401 || err.status === 409)) {
        setShowReauthModal(true);
      } else {
        setError(err instanceof ApiError ? err.detail : 'Sync failed');
      }
    }
  };

  const handleDisconnect = async () => {
    setBusy(true);
    setError(null);
    try {
      await portalApi.disconnect();
      setStatusMsg(lang === 'vi' ? 'Đã ngắt phiên kết nối cổng đào tạo.' : 'Portal session closed.');
      await loadConn();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Disconnect failed');
    } finally {
      setBusy(false);
    }
  };

  const handleClearData = async () => {
    setBusy(true);
    setError(null);
    try {
      await portalApi.clearData();
      setConfirmDeleteOpen(false);
      setStatusMsg(lang === 'vi' ? 'Đã xóa bảng điểm khỏi tài khoản.' : 'Stored transcript deleted.');
      onChanged();
      await loadConn();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Clear failed');
    } finally {
      setBusy(false);
    }
  };

  const handleConfirmProgram = async () => {
    if (!selectedProgramId || !selectedCohort || !programOptions) return;
    const targetProg = programOptions.programs.find((p) => p.program_id === selectedProgramId);
    if (!targetProg?.catalog_revision || !programOptions.snapshot_digest) {
      setError(
        lang === 'vi'
          ? 'Cần có bảng điểm VNU đã đồng bộ để xác nhận CTĐT.'
          : 'A synced VNU transcript is required.',
      );
      return;
    }

    setBusy(true);
    setError(null);
    try {
      await academicApi.confirmAcademicProgram({
        program_id: selectedProgramId,
        cohort: Number(selectedCohort),
        expected_catalog_revision: targetProg.catalog_revision,
        expected_snapshot_digest: programOptions.snapshot_digest,
        expected_source_scope: programOptions.source_scope,
        confirm: true,
      });
      setStatusMsg(
        lang === 'vi'
          ? `Đã xác nhận CTĐT: ${targetProg.name} (K${selectedCohort})`
          : `Confirmed program: ${targetProg.name} (K${selectedCohort})`,
      );
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Confirm program failed');
    } finally {
      setBusy(false);
    }
  };

  const attempts = profile?.snapshot?.attempts ?? [];
  const displayNames = profile?.display_names ?? {};

  const termList = useMemo(() => {
    const set = new Set<string>();
    for (const a of attempts) {
      const t = a.term || a.semester;
      if (t) set.add(t);
    }
    return [...set];
  }, [attempts]);

  const visibleAttempts = useMemo(() => {
    return attempts.filter((a) => {
      if (termFilter !== 'ALL' && (a.term || a.semester) !== termFilter) return false;
      if (!search.trim()) return true;
      const q = search.trim().toLowerCase();
      const title = (a.row_key && displayNames[a.row_key]) || a.name || '';
      return a.code.toLowerCase().includes(q) || title.toLowerCase().includes(q);
    });
  }, [attempts, displayNames, search, termFilter]);

  const activeBinding = programOptions?.binding || programOptions?.resolved_binding;
  const sourceSummaryRows = profile?.snapshot?.source_summary ?? [];
  const earnedCredits = board?.progress?.total?.earned_credits;
  const requiredCredits = board?.progress?.total?.required_credits;
  const gpa4Text = extractGpa4(sourceSummaryRows) ?? '—';

  const hasSyncedProfile = Boolean(profile?.snapshot);

  return (
    <div className="stack">
      {/* Page Header matching #portal-dialog .portal-top */}
      <div className="row-between">
        <div>
          <h2 className="card-title" style={{ fontSize: 22 }}>
            {lang === 'vi' ? 'Hồ sơ học tập' : 'Academic Profile'}
          </h2>
          <p className="card-subtitle">
            {profile?.fetched_at
              ? `${lang === 'vi' ? 'Bảng điểm VNU đã đồng bộ lúc' : 'VNU transcript synced at'} ${new Date(
                  profile.fetched_at,
                ).toLocaleString(lang === 'en' ? 'en-GB' : 'vi-VN')}`
              : lang === 'vi'
                ? 'Kết nối cổng đào tạo VNU để đồng bộ hồ sơ và bảng điểm.'
                : 'Connect to the VNU training portal to sync your profile and transcript.'}
          </p>
        </div>
        <button type="button" className="btn" onClick={onBackDashboard}>
          <ArrowLeft size={15} />
          <span>{lang === 'vi' ? 'Về Dashboard' : 'Back to Dashboard'}</span>
        </button>
      </div>

      {error && <div className="alert alert-danger">{error}</div>}
      {statusMsg && <div className="alert alert-success">{statusMsg}</div>}

      {/* Case 1: Not yet synced -> Show 2-column Welcome + Connect VNU form */}
      {!hasSyncedProfile ? (
        <div className="grid grid-2">
          <aside className="card stack">
            <span className="badge badge-primary" style={{ alignSelf: 'flex-start' }}>
              VNU Portal
            </span>
            <h3 className="card-title" style={{ fontSize: 19 }}>
              {lang === 'vi'
                ? 'Liên kết tài khoản Cổng đào tạo ĐHQGHN'
                : 'Link VNU Training Portal Account'}
            </h3>
            <p className="muted" style={{ margin: 0, fontSize: 13 }}>
              {lang === 'vi'
                ? 'Hệ thống chỉ đọc hồ sơ và bảng điểm để tính điều kiện học tiếp, tiến độ tín chỉ và gợi ý học phần.'
                : 'Your profile and transcript are fetched directly to evaluate eligibility, credit progress, and course recommendations.'}
            </p>
            <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13 }} className="muted">
              <li>
                {lang === 'vi'
                  ? 'Dữ liệu gắn theo tài khoản cá nhân và có thể xóa bất kỳ lúc nào.'
                  : 'Stored per account and removable at any time.'}
              </li>
              <li>
                {lang === 'vi'
                  ? 'Không lưu mật khẩu cổng đào tạo.'
                  : 'Portal passwords are never stored.'}
              </li>
            </ul>
          </aside>

          <form className="card stack" onSubmit={handleConnect}>
            <div className="field">
              <label htmlFor="portal-username">
                {lang === 'vi' ? 'Tên đăng nhập cổng VNU' : 'VNU Portal Username'}
              </label>
              <input
                id="portal-username"
                className="input"
                value={portalUser}
                onChange={(e) => setPortalUser(e.target.value)}
                placeholder="2300xxxx"
                required
              />
            </div>
            <div className="field">
              <label htmlFor="portal-password">{lang === 'vi' ? 'Mật khẩu' : 'Password'}</label>
              <input
                id="portal-password"
                type="password"
                className="input"
                value={portalPass}
                onChange={(e) => setPortalPass(e.target.value)}
                required
              />
            </div>
            <button type="submit" className="btn btn-primary" disabled={busy}>
              <Link2 size={15} />
              <span>{lang === 'vi' ? 'Đăng nhập & Đồng bộ VNU' : 'Sign in & Sync VNU'}</span>
            </button>
          </form>
        </div>
      ) : (
        /* Case 2: Already logged in & synced -> Clean #portal-profile view (NO login form!) */
        <div className="stack">
          <section className="profile-overview">
            <div className="row-between">
              <div className="row" style={{ gap: 12 }}>
                <div>
                  <span className="kpi-label">
                    {lang === 'vi' ? 'Tài khoản cổng đào tạo' : 'Portal Account'}
                  </span>
                  <h3 className="card-title" style={{ fontSize: 18 }}>
                    {profile?.subject || '—'}
                  </h3>
                </div>
                <span className="badge badge-neutral source-shine-badge">
                  {lang === 'vi' ? 'Nguồn: Cổng đào tạo VNU' : 'Source: VNU Portal'}
                </span>
              </div>

              <div className="row">
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={() => void handleSync()}
                  disabled={busy}
                >
                  <RefreshCw size={14} />
                  <span>{lang === 'vi' ? 'Cập nhật bảng điểm' : 'Refresh Transcript'}</span>
                </button>
              </div>
            </div>

            {/* 5-Fact Strip matching .profile-facts */}
            <div className="profile-facts">
              <div className="profile-fact-box">
                <span>{lang === 'vi' ? 'Họ và tên' : 'Full name'}</span>
                <strong>
                  {profile?.display_profile?.name || String(profile?.profile?.name ?? '—')}
                </strong>
              </div>
              <div className="profile-fact-box">
                <span>{lang === 'vi' ? 'Ngành học' : 'Program'}</span>
                <strong>
                  {board?.program_name ||
                    String(programOptions?.source_program ?? profile?.profile?.program ?? '—')}
                </strong>
              </div>
              <div className="profile-fact-box">
                <span>{lang === 'vi' ? 'Khóa học' : 'Cohort'}</span>
                <strong>
                  {String(programOptions?.source_cohort ?? profile?.profile?.cohort ?? '—')}
                </strong>
              </div>
              <div className="profile-fact-box">
                <span>{lang === 'vi' ? 'Tín chỉ tích lũy' : 'Earned credits'}</span>
                <strong>
                  {earnedCredits !== undefined
                    ? `${earnedCredits} / ${requiredCredits ?? '—'}`
                    : '—'}
                </strong>
              </div>
              <div className="profile-fact-box">
                <span>{lang === 'vi' ? 'GPA tích lũy (Hệ 4)' : 'Cumulative GPA (4.0)'}</span>
                <strong>{gpa4Text}</strong>
              </div>
            </div>
          </section>

          {/* Transcript Table Card matching .profile-transcript-card */}
          <section className="card stack">
            <div className="row-between">
              <div className="row">
                <h3 className="card-title">
                  {lang === 'vi' ? 'Bảng điểm nguồn' : 'Official Transcript'}
                </h3>
                <StatusBadge tone="neutral">
                  {visibleAttempts.length} / {attempts.length}{' '}
                  {lang === 'vi' ? 'lượt học' : 'rows'}
                </StatusBadge>
              </div>
              <div className="row">
                <input
                  type="search"
                  className="input"
                  style={{ width: 230, padding: '6px 10px', fontSize: 13 }}
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder={lang === 'vi' ? 'Tìm mã môn hoặc tên…' : 'Search code or course…'}
                />
                <select
                  className="select"
                  style={{ width: 'auto', padding: '6px 10px', fontSize: 13 }}
                  value={termFilter}
                  onChange={(e) => setTermFilter(e.target.value)}
                >
                  <option value="ALL">
                    {lang === 'vi' ? 'Tất cả học kỳ' : 'All semesters'}
                  </option>
                  {termList.map((t) => (
                    <option key={t} value={t}>
                      {t}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="table-wrap" style={{ maxHeight: 460, overflowY: 'auto' }}>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>{lang === 'vi' ? 'Mã môn' : 'Code'}</th>
                    <th>{lang === 'vi' ? 'Tên học phần' : 'Course'}</th>
                    <th>TC</th>
                    <th>{lang === 'vi' ? 'Học kỳ' : 'Term'}</th>
                    <th>{lang === 'vi' ? 'Hệ 10' : 'Scale 10'}</th>
                    <th>{lang === 'vi' ? 'Điểm chữ' : 'Letter'}</th>
                    <th>{lang === 'vi' ? 'Hệ 4' : 'Scale 4'}</th>
                  </tr>
                </thead>
                <tbody>
                  {visibleAttempts.map((a, idx) => (
                    <tr key={`${a.row_key ?? a.code}-${idx}`}>
                      <td className="mono">{a.code}</td>
                      <td>{(a.row_key && displayNames[a.row_key]) || a.name || '—'}</td>
                      <td>{a.credits ?? '—'}</td>
                      <td>{a.term || a.semester || '—'}</td>
                      <td>{a.grade10 ?? '—'}</td>
                      <td>
                        <StatusBadge tone={a.letter === 'F' ? 'danger' : 'neutral'}>
                          {a.letter ?? '—'}
                        </StatusBadge>
                      </td>
                      <td>{a.grade4 ?? '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          {/* Collapsible Program Binding + VNU Source Summary */}
          <details className="card" open={!activeBinding}>
            <summary style={{ cursor: 'pointer', fontWeight: 700, fontSize: 14 }}>
              {lang === 'vi'
                ? 'Chương trình đào tạo áp dụng & Tổng kết từ cổng VNU'
                : 'Academic Program Binding & VNU Summary'}
            </summary>
            <div className="stack" style={{ marginTop: 14 }}>
              <div className="grid grid-3">
                <div className="field">
                  <label htmlFor="program-select">
                    {lang === 'vi' ? 'Chương trình đào tạo' : 'Curriculum Catalog'}
                  </label>
                  <select
                    id="program-select"
                    className="select"
                    value={selectedProgramId}
                    onChange={(e) => setSelectedProgramId(e.target.value)}
                  >
                    <option value="">-- CTĐT --</option>
                    {(programOptions?.programs ?? []).map((p) => (
                      <option key={p.program_id} value={p.program_id}>
                        {p.name} ({p.total_credits} TC)
                      </option>
                    ))}
                  </select>
                </div>
                <div className="field">
                  <label htmlFor="cohort-select">{lang === 'vi' ? 'Khóa học' : 'Cohort'}</label>
                  <select
                    id="cohort-select"
                    className="select"
                    value={selectedCohort}
                    onChange={(e) =>
                      setSelectedCohort(e.target.value ? Number(e.target.value) : '')
                    }
                  >
                    <option value="">-- K --</option>
                    {(programOptions?.cohorts ?? []).map((c) => (
                      <option key={c} value={c}>
                        K{c}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="field" style={{ justifyContent: 'flex-end' }}>
                  <button
                    type="button"
                    className="btn btn-primary"
                    onClick={() => void handleConfirmProgram()}
                    disabled={busy || !selectedProgramId || !selectedCohort}
                  >
                    <CheckCircle2 size={15} />
                    <span>{lang === 'vi' ? 'Xác nhận CTĐT' : 'Confirm Program'}</span>
                  </button>
                </div>
              </div>

              {sourceSummaryRows.length > 0 && (
                <div className="card-soft stack" style={{ gap: 4, fontSize: 12 }}>
                  <strong>{lang === 'vi' ? 'Dòng tổng kết gốc VNU' : 'VNU Source Summary'}</strong>
                  {sourceSummaryRows.map((row, idx) => (
                    <div key={idx} className="muted">
                      {row.filter(Boolean).join(': ')}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </details>

          {/* Bottom actions matching .portal-actions */}
          <div className="row-between">
            <div className="row">
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => setShowReauthModal(true)}
              >
                <Link2 size={14} />
                <span>
                  {lang === 'vi' ? 'Kết nối lại cổng VNU' : 'Reconnect VNU Portal'}
                </span>
              </button>
              {conn?.connected && (
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => void handleDisconnect()}
                  disabled={busy}
                >
                  <Unlink size={14} />
                  <span>{lang === 'vi' ? 'Đóng phiên cổng' : 'Close portal session'}</span>
                </button>
              )}
            </div>

            {!confirmDeleteOpen ? (
              <button
                type="button"
                className="btn btn-sm btn-danger"
                onClick={() => setConfirmDeleteOpen(true)}
              >
                <Trash2 size={14} />
                <span>{lang === 'vi' ? 'Xóa dữ liệu bảng điểm' : 'Delete transcript'}</span>
              </button>
            ) : (
              <div className="row">
                <span style={{ fontSize: 12 }}>
                  {lang === 'vi' ? 'Xác nhận xóa bảng điểm đã lưu?' : 'Confirm deletion?'}
                </span>
                <button
                  type="button"
                  className="btn btn-sm btn-danger"
                  onClick={() => void handleClearData()}
                  disabled={busy}
                >
                  {lang === 'vi' ? 'Xóa ngay' : 'Delete'}
                </button>
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => setConfirmDeleteOpen(false)}
                >
                  {lang === 'vi' ? 'Giữ lại' : 'Keep'}
                </button>
              </div>
            )}
          </div>
        </div>
      )}

      {/* On-demand Re-auth Modal */}
      <Modal
        open={showReauthModal}
        title={lang === 'vi' ? 'Kết nối lại cổng đào tạo VNU' : 'Reconnect VNU Portal'}
        onClose={() => setShowReauthModal(false)}
      >
        <form className="stack" onSubmit={handleConnect}>
          <div className="field">
            <label htmlFor="reauth-user">
              {lang === 'vi' ? 'Mã sinh viên VNU' : 'VNU Student ID'}
            </label>
            <input
              id="reauth-user"
              className="input"
              value={portalUser || profile?.subject || ''}
              onChange={(e) => setPortalUser(e.target.value)}
              required
            />
          </div>
          <div className="field">
            <label htmlFor="reauth-pass">{lang === 'vi' ? 'Mật khẩu' : 'Password'}</label>
            <input
              id="reauth-pass"
              type="password"
              className="input"
              value={portalPass}
              onChange={(e) => setPortalPass(e.target.value)}
              required
            />
          </div>
          <div className="row">
            <button type="submit" className="btn btn-primary" disabled={busy}>
              <RefreshCw size={14} />
              <span>{lang === 'vi' ? 'Xác thực & Đồng bộ' : 'Authenticate & Sync'}</span>
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
