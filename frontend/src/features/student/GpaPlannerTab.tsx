import React, { useEffect, useMemo, useState } from 'react';
import { Calculator, RefreshCw, RotateCcw, ShieldAlert, Target } from 'lucide-react';
import { academicApi } from '../../api/academic';
import { ApiError } from '../../api/client';
import type { GpaOutlookResponse } from '../../api/types';
import { StatusBadge } from '../../components/common/StatusBadge';
import { useI18n } from '../../contexts/I18nContext';

interface GpaPlannerTabProps {
  programId: string | null;
  selectedTrackId?: string;
  selectedPathId?: string;
  onOpenProfile: () => void;
}

const TARGET_PRESETS = [
  { label: 'Khá · 2,50', en: 'Good · 2.50', value: 2.5 },
  { label: 'Giỏi · 3,20', en: 'Very good · 3.20', value: 3.2 },
  { label: 'Xuất sắc · 3,60', en: 'Excellent · 3.60', value: 3.6 },
];

export function GpaPlannerTab({
  programId,
  selectedTrackId,
  selectedPathId,
  onOpenProfile,
}: GpaPlannerTabProps) {
  const { lang } = useI18n();
  const [target, setTarget] = useState(3.6);
  const [thesisMinGpa, setThesisMinGpa] = useState(2.7);
  const [improveFailed, setImproveFailed] = useState(true);

  // Interactive editable calculator inputs (auto-filled from VNU outlook)
  const [currentGpaInput, setCurrentGpaInput] = useState<string>('');
  const [earnedCreditsInput, setEarnedCreditsInput] = useState<string>('');
  const [totalCreditsInput, setTotalCreditsInput] = useState<string>('');
  const [dirtyLocal, setDirtyLocal] = useState(false);

  const [data, setData] = useState<GpaOutlookResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [assumptions, setAssumptions] = useState<Record<string, string>>({});
  const [whatIfResult, setWhatIfResult] = useState<Record<string, unknown> | null>(null);
  const [simBusy, setSimBusy] = useState(false);

  const loadOutlook = async (syncInputs = true) => {
    if (!programId) {
      setData(null);
      return;
    }
    setLoading(true);
    setError(null);
    setWhatIfResult(null);
    try {
      const res = await academicApi.getGpaOutlook({
        program_id: programId,
        target,
        improve_failed: improveFailed,
        thesis_min_gpa4: thesisMinGpa,
        selected_track_id: selectedTrackId,
        selected_graduation_path_id: selectedPathId,
      });
      setData(res);
      if (syncInputs && res.outlook) {
        setCurrentGpaInput(
          res.outlook.current_gpa4 !== null ? res.outlook.current_gpa4.toFixed(2) : '',
        );
        setEarnedCreditsInput(String(res.outlook.counted_credits));
        setTotalCreditsInput(
          String(res.outlook.counted_credits + res.outlook.future_credits),
        );
        setDirtyLocal(false);
      }
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.detail
          : lang === 'vi'
            ? 'Không tải được dữ liệu dự tính GPA.'
            : 'Failed to load GPA outlook.',
      );
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadOutlook(true);
  }, [programId, target, improveFailed, thesisMinGpa, selectedTrackId, selectedPathId]);

  const runWhatIf = async () => {
    if (!programId || !data?.context_revision) return;
    setSimBusy(true);
    setError(null);
    try {
      const cleanedAssumptions = Object.fromEntries(
        Object.entries(assumptions).filter(([, letter]) => Boolean(letter)),
      );
      const res = await academicApi.runGpaWhatIf({
        program_id: programId,
        expected_revision: data.context_revision,
        target,
        assumptions: cleanedAssumptions,
        improve_failed: improveFailed,
        thesis_min_gpa4: thesisMinGpa,
        future_pinned: [],
        selected_track_id: selectedTrackId,
        selected_graduation_path_id: selectedPathId,
      });
      setWhatIfResult(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'What-if calculation failed');
    } finally {
      setSimBusy(false);
    }
  };

  const outlook = data?.outlook;
  const simOutlook = whatIfResult?.outlook as GpaOutlookResponse['outlook'] | undefined;
  const displayOutlook = simOutlook ?? outlook;

  // Interactive local calculation when user edits the 4 fields (mirrors gpa-planner.mjs)
  const localProjection = useMemo(() => {
    if (!dirtyLocal) return null;
    const cur = Number(currentGpaInput.replace(',', '.'));
    const earned = Number(earnedCreditsInput);
    const total = Number(totalCreditsInput);
    if (!Number.isFinite(cur) || !Number.isFinite(earned) || !Number.isFinite(total) || total <= 0) {
      return null;
    }
    const remaining = Math.max(0, total - earned);
    const maxFinal = (cur * earned + 4.0 * remaining) / total;
    const needed = remaining > 0 ? (target * total - cur * earned) / remaining : null;
    const unreachable = needed !== null && needed > 4.0001;
    return {
      earned,
      total,
      remaining,
      maxFinal,
      needed,
      unreachable,
    };
  }, [dirtyLocal, currentGpaInput, earnedCreditsInput, totalCreditsInput, target]);

  if (!programId) {
    return (
      <div className="alert alert-warning">
        <span>
          {lang === 'vi'
            ? 'Chưa xác định được CTĐT từ hồ sơ VNU. Vào tab Hồ sơ của tôi để đồng bộ bảng điểm và xác nhận CTĐT.'
            : 'Academic program not resolved yet. Open My Profile to sync your transcript and confirm your program.'}
        </span>
        <button type="button" className="btn btn-sm btn-primary" onClick={onOpenProfile}>
          {lang === 'vi' ? 'Mở Hồ sơ' : 'Open Profile'}
        </button>
      </div>
    );
  }

  const totalCredits = localProjection
    ? localProjection.total
    : displayOutlook
      ? displayOutlook.counted_credits + displayOutlook.future_credits
      : 0;
  const earnedCredits = localProjection
    ? localProjection.earned
    : displayOutlook?.counted_credits ?? 0;
  const progressPct =
    totalCredits > 0 ? Math.min(100, Math.round((earnedCredits / totalCredits) * 100)) : 0;

  return (
    <div className="stack">
      <section className="card stack">
        <div className="row-between">
          <div className="row" style={{ gap: 12 }}>
            <span className="gpa-motion-mark" aria-hidden="true">
              <i />
              <i />
              <i />
            </span>
            <div>
              <h2 className="card-title" style={{ fontSize: 22 }}>
                {lang === 'vi' ? 'GPA mục tiêu' : 'GPA Target'}
              </h2>
              <p className="card-subtitle">
                {lang === 'vi'
                  ? 'Dự tính điểm cần đạt trên phần tín chỉ còn lại.'
                  : 'Estimate the grades you need on your remaining credits.'}
              </p>
            </div>
          </div>
          <div className="row">
            <button
              type="button"
              className="btn btn-sm"
              style={
                dirtyLocal
                  ? {
                      borderColor: 'var(--primary)',
                      background: 'var(--primary-soft)',
                      color: 'var(--primary)',
                    }
                  : undefined
              }
              onClick={() => void loadOutlook(true)}
              disabled={loading}
            >
              <RefreshCw size={14} />
              <span>{lang === 'vi' ? 'Dùng bảng điểm VNU' : 'Use VNU transcript'}</span>
            </button>
          </div>
        </div>

        {/* GPA Gates strip */}
        {data?.gates && Object.keys(data.gates).length > 0 && (
          <div className="card-soft stack" style={{ gap: 10 }}>
            <div className="row-between">
              <div className="row" style={{ gap: 8 }}>
                <ShieldAlert size={16} color="var(--primary)" />
                <strong style={{ fontSize: 13 }}>
                  {lang === 'vi'
                    ? 'Ngưỡng GPA (Tốt nghiệp 2,00 · Khóa luận tùy chỉnh)'
                    : 'GPA Thresholds (Graduation 2.00 · Custom thesis)'}
                </strong>
              </div>
              <div className="row" style={{ gap: 8 }}>
                <label htmlFor="gpa-thesis" style={{ fontSize: 12, fontWeight: 600 }}>
                  {lang === 'vi' ? 'Ngưỡng khóa luận:' : 'Thesis threshold:'}
                </label>
                <input
                  id="gpa-thesis"
                  type="number"
                  step="0.05"
                  min="2.0"
                  max="4.0"
                  className="input"
                  style={{ width: 90, padding: '5px 8px', fontSize: 13 }}
                  value={thesisMinGpa}
                  onChange={(e) => setThesisMinGpa(Number(e.target.value) || 2.7)}
                />
              </div>
            </div>
            <div className="grid grid-2">
              {Object.entries(data.gates).map(([key, gate]) => (
                <div key={key} className="gpa-gate-chip">
                  <span>
                    <strong>{gate.label || key}</strong>{' '}
                    <span className="muted">
                      (≥ {gate.min_gpa4 !== null ? gate.min_gpa4.toFixed(2) : '—'})
                    </span>
                  </span>
                  <StatusBadge
                    tone={
                      gate.status === 'met' || gate.status === 'passed'
                        ? 'success'
                        : gate.status === 'not_met' || gate.status === 'below'
                          ? 'warning'
                          : 'neutral'
                    }
                  >
                    {gate.status}
                  </StatusBadge>
                </div>
              ))}
            </div>
          </div>
        )}

        {error && <div className="alert alert-danger">{error}</div>}

        <div className="gpa-grid">
          <div className="card-soft stack">
            <div className="grid grid-2">
              <div className="field">
                <label htmlFor="gpa-current">
                  {lang === 'vi' ? 'GPA hiện tại / 4' : 'Current GPA / 4'}
                </label>
                <input
                  id="gpa-current"
                  className="input"
                  value={currentGpaInput}
                  onChange={(e) => {
                    setCurrentGpaInput(e.target.value);
                    setDirtyLocal(true);
                  }}
                  placeholder="3.20"
                />
              </div>
              <div className="field">
                <label htmlFor="gpa-earned">
                  {lang === 'vi' ? 'Tín chỉ đã tích lũy' : 'Earned credits'}
                </label>
                <input
                  id="gpa-earned"
                  type="number"
                  min={0}
                  max={250}
                  className="input"
                  value={earnedCreditsInput}
                  onChange={(e) => {
                    setEarnedCreditsInput(e.target.value);
                    setDirtyLocal(true);
                  }}
                />
              </div>
              <div className="field">
                <label htmlFor="gpa-target">
                  {lang === 'vi' ? 'GPA mục tiêu / 4' : 'Target GPA / 4'}
                </label>
                <input
                  id="gpa-target"
                  type="number"
                  step="0.05"
                  min="1.0"
                  max="4.0"
                  className="input"
                  value={target}
                  onChange={(e) => setTarget(Number(e.target.value) || 3.2)}
                />
              </div>
              <div className="field">
                <label htmlFor="gpa-total">
                  {lang === 'vi' ? 'Tổng tín chỉ chương trình' : 'Total program credits'}
                </label>
                <input
                  id="gpa-total"
                  type="number"
                  min={1}
                  max={300}
                  className="input"
                  value={totalCreditsInput}
                  onChange={(e) => {
                    setTotalCreditsInput(e.target.value);
                    setDirtyLocal(true);
                  }}
                />
              </div>
            </div>

            <div className="row" style={{ gap: 6 }}>
              {TARGET_PRESETS.map((preset) => (
                <button
                  key={preset.value}
                  type="button"
                  className={`subtab-btn ${Math.abs(target - preset.value) < 0.001 ? 'active' : ''}`}
                  onClick={() => setTarget(preset.value)}
                >
                  {lang === 'en' ? preset.en : preset.label}
                </button>
              ))}
            </div>

            <div className="stack" style={{ gap: 5 }}>
              <div className="row-between" style={{ fontSize: 12 }}>
                <span className="muted">
                  {earnedCredits} / {totalCredits} TC ({progressPct}%)
                </span>
                <label style={{ display: 'flex', alignItems: 'center', gap: 6, cursor: 'pointer' }}>
                  <input
                    type="checkbox"
                    checked={improveFailed}
                    onChange={(e) => setImproveFailed(e.target.checked)}
                  />
                  <span>{lang === 'vi' ? 'Tính học lại môn điểm F' : 'Include F retakes'}</span>
                </label>
              </div>
              <div className="progress-track">
                <div className="progress-fill" style={{ width: `${progressPct}%` }} />
              </div>
            </div>
          </div>

          <div className="card-soft stack" style={{ justifyContent: 'space-between' }}>
            <div className="stack">
              <div className="row-between">
                <h3 className="card-title">{lang === 'vi' ? 'Dự báo của bạn' : 'Projection'}</h3>
                <StatusBadge
                  tone={
                    localProjection
                      ? localProjection.unreachable
                        ? 'danger'
                        : 'info'
                      : displayOutlook?.state === 'achieved' || displayOutlook?.state === 'reachable'
                        ? 'success'
                        : displayOutlook?.state === 'unreachable'
                          ? 'danger'
                          : 'info'
                  }
                >
                  {localProjection
                    ? lang === 'vi'
                      ? 'Ước tính thủ công'
                      : 'Manual estimate'
                    : displayOutlook?.state ?? '—'}
                </StatusBadge>
              </div>

              {(localProjection?.unreachable || (!localProjection && displayOutlook?.state === 'unreachable')) && (
                <div className="alert alert-warning">
                  <span>
                    {lang === 'vi'
                      ? `Mục tiêu ${target.toFixed(2)} vượt quá GPA tối đa có thể đạt (${(localProjection ? localProjection.maxFinal : displayOutlook?.max_gpa4 ?? 0).toFixed(2)}).`
                      : `Target ${target.toFixed(2)} exceeds highest possible GPA (${(localProjection ? localProjection.maxFinal : displayOutlook?.max_gpa4 ?? 0).toFixed(2)}).`}
                  </span>
                </div>
              )}

              <div className="grid grid-2">
                <div className="card stack" style={{ gap: 4, padding: 14 }}>
                  <span className="kpi-label">
                    {lang === 'vi'
                      ? 'GPA cần đạt trên phần còn lại'
                      : 'Average needed on remaining'}
                  </span>
                  <div className="kpi-value" style={{ fontSize: 24 }}>
                    {localProjection
                      ? localProjection.needed !== null
                        ? Math.max(0, localProjection.needed).toFixed(2)
                        : '—'
                      : displayOutlook?.required_level ?? '—'}
                  </div>
                </div>
                <div className="card stack" style={{ gap: 4, padding: 14 }}>
                  <span className="kpi-label">
                    {lang === 'vi' ? 'GPA tối đa' : 'Maximum final GPA'}
                  </span>
                  <div className="kpi-value" style={{ fontSize: 24 }}>
                    {localProjection
                      ? localProjection.maxFinal.toFixed(2)
                      : displayOutlook?.max_gpa4 !== null && displayOutlook?.max_gpa4 !== undefined
                        ? displayOutlook.max_gpa4.toFixed(2)
                        : '—'}
                  </div>
                </div>
              </div>
            </div>

            <p className="muted" style={{ margin: 0, fontSize: 11 }}>
              {lang === 'vi'
                ? 'Đây là dự báo GPA. Hạng tốt nghiệp còn phụ thuộc các điều kiện học vụ khác theo QĐ 3626/QĐ-ĐHQGHN.'
                : 'GPA projection only. Graduation classification depends on additional academic requirements.'}
            </p>
          </div>
        </div>
      </section>

      {outlook && (
        <section className="card stack">
          <div className="row-between">
            <div className="row">
              <Target size={18} color="var(--primary)" />
              <div>
                <h3 className="card-title">
                  {lang === 'vi'
                    ? 'Phân tích cải thiện điểm & giả định'
                    : 'Grade improvement & what-if analysis'}
                </h3>
                <p className="card-subtitle">
                  {lang === 'vi'
                    ? 'Theo Quy chế VNU 3626/2022 Điều 21(4-5), chỉ học phần điểm D/D+ được học cải thiện; điểm F là học lại.'
                    : 'Per VNU Reg 3626/2022, D/D+ courses qualify for improvement; F requires retaking.'}
                </p>
              </div>
            </div>
            <div className="row">
              {Object.values(assumptions).some(Boolean) && (
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => {
                    setAssumptions({});
                    setWhatIfResult(null);
                  }}
                >
                  <RotateCcw size={13} />
                  <span>{lang === 'vi' ? 'Đặt lại giả định' : 'Reset what-if'}</span>
                </button>
              )}
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => void runWhatIf()}
                disabled={simBusy || Object.values(assumptions).every((v) => !v)}
              >
                <Calculator size={14} />
                <span>
                  {simBusy
                    ? lang === 'vi'
                      ? 'Đang mô phỏng…'
                      : 'Simulating…'
                    : lang === 'vi'
                      ? 'Chạy mô phỏng giả định'
                      : 'Run What-If'}
                </span>
              </button>
            </div>
          </div>

          <div className="grid grid-3">
            <div className="card-soft stack" style={{ gap: 4 }}>
              <span className="kpi-label">
                {lang === 'vi' ? 'GPA bảng điểm / giả định' : 'Transcript / what-if GPA'}
              </span>
              <div className="kpi-value" style={{ fontSize: 22 }}>
                {displayOutlook?.current_gpa4 !== null && displayOutlook?.current_gpa4 !== undefined
                  ? displayOutlook.current_gpa4.toFixed(2)
                  : '—'}
              </div>
            </div>
            <div className="card-soft stack" style={{ gap: 4 }}>
              <span className="kpi-label">
                {lang === 'vi' ? 'GPA tối đa (không cải thiện)' : 'Max GPA (no retakes)'}
              </span>
              <div className="kpi-value" style={{ fontSize: 22 }}>
                {outlook.max_gpa4 !== null ? outlook.max_gpa4.toFixed(2) : '—'}
              </div>
            </div>
            <div className="card-soft stack" style={{ gap: 4 }}>
              <span className="kpi-label">
                {lang === 'vi'
                  ? 'GPA tối đa (cải thiện lên A+)'
                  : 'Max GPA (improve all to A+)'}
              </span>
              <div className="kpi-value" style={{ fontSize: 22 }}>
                {outlook.max_gpa4_after_all_improvements !== null &&
                outlook.max_gpa4_after_all_improvements !== undefined
                  ? outlook.max_gpa4_after_all_improvements.toFixed(2)
                  : '—'}
              </div>
            </div>
          </div>

          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>{lang === 'vi' ? 'Học phần' : 'Course'}</th>
                  <th>TC</th>
                  <th>{lang === 'vi' ? 'Điểm hiện tại' : 'Current'}</th>
                  <th>{lang === 'vi' ? 'Mức tối thiểu' : 'Min required'}</th>
                  <th>{lang === 'vi' ? 'Ảnh hưởng GPA' : 'Max GPA impact'}</th>
                  <th>{lang === 'vi' ? 'Ghim giả định' : 'What-if grade'}</th>
                </tr>
              </thead>
              <tbody>
                {outlook.items.map((item) => (
                  <tr key={item.code}>
                    <td>
                      <div className="row" style={{ gap: 6 }}>
                        <span className="mono">{item.code}</span>
                        <strong>{item.name}</strong>
                        {item.needs_retake && (
                          <StatusBadge tone="danger">
                            {lang === 'vi' ? 'Học lại (F)' : 'Retake (F)'}
                          </StatusBadge>
                        )}
                      </div>
                    </td>
                    <td>{item.credits}</td>
                    <td>
                      {item.current_letter} ({item.current_grade4.toFixed(1)})
                    </td>
                    <td>{item.min_letter ?? '—'}</td>
                    <td>+{item.impact.toFixed(3)}</td>
                    <td>
                      <select
                        className="select"
                        style={{ width: 120, padding: '5px 8px' }}
                        value={assumptions[item.code] ?? ''}
                        onChange={(e) =>
                          setAssumptions((prev) => ({ ...prev, [item.code]: e.target.value }))
                        }
                      >
                        <option value="">{lang === 'vi' ? 'Giữ nguyên' : 'Keep'}</option>
                        <option value="C">C (2.0)</option>
                        <option value="C+">C+ (2.5)</option>
                        <option value="B">B (3.0)</option>
                        <option value="B+">B+ (3.5)</option>
                        <option value="A">A (3.7)</option>
                        <option value="A+">A+ (4.0)</option>
                      </select>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
