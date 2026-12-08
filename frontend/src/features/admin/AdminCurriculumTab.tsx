import React, { useEffect, useState } from 'react';
import { CheckCircle2, Play, RefreshCw, RotateCcw, UploadCloud } from 'lucide-react';
import { adminApi } from '../../api/admin';
import { ApiError } from '../../api/client';
import type { CatalogRevisionSummary, ProgramCatalogMetadata } from '../../api/types';
import { StatusBadge } from '../../components/common/StatusBadge';
import { useI18n } from '../../contexts/I18nContext';

type SubTab = 'programs' | 'revisions' | 'preview';

export function AdminCurriculumTab() {
  const { lang } = useI18n();
  const [subTab, setSubTab] = useState<SubTab>('programs');
  const [programs, setPrograms] = useState<ProgramCatalogMetadata[]>([]);
  const [revisions, setRevisions] = useState<CatalogRevisionSummary[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Synthetic preview state
  const [previewProg, setPreviewProg] = useState('');
  const [previewCredits, setPreviewCredits] = useState(18);
  const [previewGoal, setPreviewGoal] = useState('');
  const [previewPassed, setPreviewPassed] = useState('');
  const [previewResult, setPreviewResult] = useState<Record<string, unknown> | null>(null);
  const [busy, setBusy] = useState(false);

  const load = async () => {
    setError(null);
    try {
      const [progs, revs] = await Promise.all([
        adminApi.listPrograms(),
        adminApi.listRevisions().catch(() => []),
      ]);
      setPrograms(progs);
      setRevisions(revs);
      if (!previewProg && progs.length > 0) setPreviewProg(progs[0].program_id);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to load curriculum data');
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const revisionAction = async (
    action: 'validate' | 'approve' | 'publish' | 'rollback',
    revId: string,
  ) => {
    setError(null);
    setNotice(null);
    try {
      if (action === 'validate') {
        await adminApi.validateRevision(revId);
      } else {
        const reason = window.prompt(
          lang === 'vi' ? `Nhập lý do thực hiện "${action}":` : `Reason for "${action}":`,
          `Admin ${action} via React console`,
        );
        if (!reason || reason.trim().length < 3) return;
        if (action === 'approve') await adminApi.approveRevision(revId, reason.trim());
        if (action === 'publish') await adminApi.publishRevision(revId, reason.trim());
        if (action === 'rollback') await adminApi.rollbackRevision(revId, reason.trim());
      }
      setNotice(`${action} succeeded for ${revId}`);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : `${action} failed`);
    }
  };

  const runPreview = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!previewProg) return;
    setBusy(true);
    setError(null);
    try {
      const passedCodes = previewPassed
        .split(/[\s,;]+/)
        .map((c) => c.trim().toUpperCase())
        .filter(Boolean);
      const res = await adminApi.previewRecommendations({
        program_id: previewProg,
        passed_course_codes: passedCodes,
        max_credits: previewCredits,
        goal: previewGoal.trim(),
      });
      setPreviewResult(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Synthetic preview failed');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="stack">
      <div className="row-between">
        <div className="subtabs" style={{ marginBottom: 0, borderBottom: 0, paddingBottom: 0 }}>
          <button
            type="button"
            className={`subtab-btn ${subTab === 'programs' ? 'active' : ''}`}
            onClick={() => setSubTab('programs')}
          >
            {lang === 'vi' ? `CTĐT hiện hành (${programs.length})` : `Programs (${programs.length})`}
          </button>
          <button
            type="button"
            className={`subtab-btn ${subTab === 'revisions' ? 'active' : ''}`}
            onClick={() => setSubTab('revisions')}
          >
            {lang === 'vi' ? `Phiên bản & Bản thảo (${revisions.length})` : `Revisions (${revisions.length})`}
          </button>
          <button
            type="button"
            className={`subtab-btn ${subTab === 'preview' ? 'active' : ''}`}
            onClick={() => setSubTab('preview')}
          >
            {lang === 'vi' ? 'Thử nghiệm Cố vấn Giả lập' : 'Synthetic Preview'}
          </button>
        </div>
        <button type="button" className="btn btn-sm" onClick={() => void load()}>
          <RefreshCw size={14} />
          <span>{lang === 'vi' ? 'Làm mới' : 'Refresh'}</span>
        </button>
      </div>

      {error && <div className="alert alert-danger">{error}</div>}
      {notice && <div className="alert alert-success">{notice}</div>}

      {subTab === 'programs' && (
        <div className="card table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Program ID</th>
                <th>{lang === 'vi' ? 'Tên chương trình' : 'Name'}</th>
                <th>TC</th>
                <th>{lang === 'vi' ? 'Số môn' : 'Courses'}</th>
                <th>Status</th>
                <th>Revision</th>
              </tr>
            </thead>
            <tbody>
              {programs.map((p) => (
                <tr key={p.program_id}>
                  <td className="mono">{p.program_id}</td>
                  <td>
                    <strong>{p.name}</strong>
                  </td>
                  <td>{p.total_credits}</td>
                  <td>{p.course_count ?? '—'}</td>
                  <td>
                    <StatusBadge tone={p.catalog_status === 'verified' ? 'success' : 'warning'}>
                      {p.catalog_status}
                    </StatusBadge>
                  </td>
                  <td className="mono" style={{ fontSize: 12 }}>
                    {p.catalog_revision ?? '—'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {subTab === 'revisions' && (
        <div className="card table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Revision</th>
                <th>Program</th>
                <th>Title</th>
                <th>Status</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {revisions.map((r) => (
                <tr key={r.revision_id}>
                  <td className="mono" style={{ fontSize: 12 }}>
                    {r.revision_id.slice(0, 12)}
                  </td>
                  <td className="mono">{r.program_id}</td>
                  <td>{r.version_title}</td>
                  <td>
                    <StatusBadge tone={r.is_active ? 'success' : 'neutral'}>
                      {r.status}
                      {r.is_active ? ' (Active)' : ''}
                    </StatusBadge>
                  </td>
                  <td>
                    <div className="row" style={{ gap: 6 }}>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => void revisionAction('validate', r.revision_id)}
                      >
                        Validate
                      </button>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => void revisionAction('approve', r.revision_id)}
                      >
                        <CheckCircle2 size={12} /> Approve
                      </button>
                      <button
                        type="button"
                        className="btn btn-sm btn-primary"
                        onClick={() => void revisionAction('publish', r.revision_id)}
                      >
                        <UploadCloud size={12} /> Publish
                      </button>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => void revisionAction('rollback', r.revision_id)}
                      >
                        <RotateCcw size={12} /> Rollback
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {subTab === 'preview' && (
        <div className="card stack">
          <form className="grid grid-3" onSubmit={runPreview}>
            <div className="field">
              <label htmlFor="prev-prog">Program</label>
              <select
                id="prev-prog"
                className="select"
                value={previewProg}
                onChange={(e) => setPreviewProg(e.target.value)}
              >
                {programs.map((p) => (
                  <option key={p.program_id} value={p.program_id}>
                    {p.name} ({p.program_id})
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="prev-credits">Max Credits</label>
              <input
                id="prev-credits"
                type="number"
                min={1}
                max={30}
                className="input"
                value={previewCredits}
                onChange={(e) => setPreviewCredits(Number(e.target.value) || 18)}
              />
            </div>
            <div className="field">
              <label htmlFor="prev-goal">Goal</label>
              <input
                id="prev-goal"
                className="input"
                value={previewGoal}
                onChange={(e) => setPreviewGoal(e.target.value)}
                placeholder="Machine Learning, Data Science…"
              />
            </div>
            <div className="field" style={{ gridColumn: '1 / -1' }}>
              <label htmlFor="prev-passed">
                {lang === 'vi'
                  ? 'Mã các môn đã qua (cách nhau bởi dấu phẩy hoặc khoảng trắng)'
                  : 'Passed course codes (comma or space separated)'}
              </label>
              <input
                id="prev-passed"
                className="input mono"
                value={previewPassed}
                onChange={(e) => setPreviewPassed(e.target.value)}
                placeholder="MAT1093, MAT1094, INT1008"
              />
            </div>
            <div>
              <button type="submit" className="btn btn-primary" disabled={busy}>
                <Play size={14} />
                <span>{busy ? 'Running…' : 'Run Synthetic Preview'}</span>
              </button>
            </div>
          </form>

          {previewResult && (
            <pre
              className="card-soft mono"
              style={{ margin: 0, fontSize: 12, overflowX: 'auto', maxHeight: 360 }}
            >
              {JSON.stringify(previewResult, null, 2)}
            </pre>
          )}
        </div>
      )}
    </div>
  );
}
