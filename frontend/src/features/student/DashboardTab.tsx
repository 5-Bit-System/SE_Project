import React, { useMemo, useState } from 'react';
import { RefreshCw, Target, UserCircle } from 'lucide-react';
import type {
  CourseStatusResponse,
  PortalProfileResponse,
  SemesterPlan,
  TranscriptAttempt,
} from '../../api/types';
import { Modal } from '../../components/common/Modal';
import { StatusBadge } from '../../components/common/StatusBadge';
import { useI18n } from '../../contexts/I18nContext';
import type { StudentTabId } from './StudentShell';

interface DashboardTabProps {
  profile: PortalProfileResponse | null;
  board: CourseStatusResponse | null;
  plans: SemesterPlan[];
  loading: boolean;
  onRefresh: () => void;
  onNavigate: (tab: StudentTabId) => void;
}

const GRADE_COLORS = [
  '#2d70d4',
  '#1a7f7f',
  '#6f54dc',
  '#9a691f',
  '#cf2a8d',
  '#1b8344',
  '#30831b',
  '#d53434',
  '#b533d5',
  '#6b7f1a',
];
const LETTER_RANK = ['A+', 'A', 'B+', 'B', 'C+', 'C', 'D+', 'D', 'F'];

function sourceNumber(value: unknown, max = Infinity): number | null {
  const raw = String(value ?? '').trim();
  if (!/^\d+(?:[.,]\d+)?$/.test(raw)) return null;
  const number = Number(raw.replace(',', '.'));
  return Number.isFinite(number) && number <= max ? number : null;
}

interface TermGroup {
  term: string;
  year: string;
  order: number;
  count: number;
  grades: number[];
  grades4: number[];
  credits: number;
  knownCredits: number;
  weightedPoints10: number;
  weightedCredits10: number;
  weightedPoints4: number;
  weightedCredits4: number;
  mean: number | null;
  mean4: number | null;
}

function sourceStatistics(attempts: TranscriptAttempt[], yearFilter = '') {
  const terms = new Map<string, TermGroup>();
  const letters = new Map<string, number>();
  const allYears = new Set<string>();

  let count = 0;
  let missingGrades = 0;
  let missingGrades4 = 0;
  let invalidCredits = 0;
  let zeroCreditAttempts = 0;
  let weightedPoints10 = 0;
  let weightedCredits10 = 0;
  let weightedPoints4 = 0;
  let weightedCredits4 = 0;

  for (const attempt of attempts) {
    const term = String(attempt.term || attempt.semester || '');
    const match = term.match(/(\d{4})\s*[-–]\s*(\d{4})/);
    const academicYear = match ? `${match[1]}–${match[2]}` : '';
    if (academicYear) allYears.add(academicYear);
    if (yearFilter && academicYear !== yearFilter) continue;

    count++;
    if (!terms.has(term)) {
      const semNum = Number(term.match(/K[ỲÌ]\s*(\d+)/i)?.[1] || 0);
      terms.set(term, {
        term,
        year: academicYear,
        order: match ? Number(match[1]) * 10 + semNum : Infinity,
        count: 0,
        grades: [],
        grades4: [],
        credits: 0,
        knownCredits: 0,
        weightedPoints10: 0,
        weightedCredits10: 0,
        weightedPoints4: 0,
        weightedCredits4: 0,
        mean: null,
        mean4: null,
      });
    }
    const group = terms.get(term)!;
    group.count++;

    const credits = sourceNumber(attempt.credits);
    if (credits === 0) zeroCreditAttempts++;

    const grade = sourceNumber(attempt.grade10, 10);
    if (grade === null) {
      missingGrades++;
    } else {
      group.grades.push(grade);
      if (credits && credits > 0) {
        group.weightedPoints10 += grade * credits;
        group.weightedCredits10 += credits;
        weightedPoints10 += grade * credits;
        weightedCredits10 += credits;
      }
    }

    const grade4 = sourceNumber(attempt.grade4, 4);
    if (grade4 === null) {
      missingGrades4++;
    } else {
      group.grades4.push(grade4);
      if (credits && credits > 0) {
        group.weightedPoints4 += grade4 * credits;
        group.weightedCredits4 += credits;
        weightedPoints4 += grade4 * credits;
        weightedCredits4 += credits;
      }
    }

    if (credits === null) {
      invalidCredits++;
    } else {
      group.credits += credits;
      group.knownCredits++;
    }

    const letter = String(attempt.letter ?? '').trim();
    letters.set(letter, (letters.get(letter) || 0) + 1);
  }

  const groups = [...terms.values()]
    .sort((a, b) => a.order - b.order || a.term.localeCompare(b.term))
    .map((group) => ({
      ...group,
      mean: group.weightedCredits10 ? group.weightedPoints10 / group.weightedCredits10 : null,
      mean4: group.weightedCredits4 ? group.weightedPoints4 / group.weightedCredits4 : null,
    }));

  const sortedLetters = [...letters.entries()].sort(([a], [b]) => {
    const x = LETTER_RANK.indexOf(a);
    const y = LETTER_RANK.indexOf(b);
    return (x < 0 ? 99 : x) - (y < 0 ? 99 : y) || a.localeCompare(b);
  });

  return {
    years: [...allYears].sort(),
    count,
    missingGrades,
    missingGrades4,
    invalidCredits,
    zeroCreditAttempts,
    groups,
    weightedMean10: weightedCredits10 ? weightedPoints10 / weightedCredits10 : null,
    weightedMean4: weightedCredits4 ? weightedPoints4 / weightedCredits4 : null,
    weightedCredits10,
    weightedCredits4,
    letters: sortedLetters,
  };
}

function termShortLabel(group: { term: string; year: string }, lang: 'vi' | 'en'): string {
  if (!group.term) return lang === 'vi' ? 'Chưa xếp học kỳ' : 'Unassigned';
  const sem = group.term.match(/K[ỲÌ]\s*(\d+)/i)?.[1];
  return sem && group.year ? `${lang === 'vi' ? 'HK' : 'S'}${sem} · ${group.year}` : group.term;
}

interface TrendChartProps {
  groups: TermGroup[];
  scale: 10 | 4;
  lang: 'vi' | 'en';
  fmt: (v: number | null) => string;
  onSelectTerm: (term: string) => void;
}

function TrendLineSvg({ groups, scale, lang, fmt, onSelectTerm }: TrendChartProps) {
  const meanKey = scale === 4 ? 'mean4' : 'mean';
  if (!groups.some((g) => g[meanKey] !== null)) {
    return (
      <p className="muted" style={{ fontSize: 13 }}>
        {scale === 4
          ? lang === 'vi'
            ? 'Chưa có điểm hệ 4 hợp lệ để vẽ biểu đồ.'
            : 'No valid 4-point grades to plot.'
          : lang === 'vi'
            ? 'Chưa có điểm hệ 10 hợp lệ để vẽ biểu đồ.'
            : 'No valid 10-point grades to plot.'}
      </p>
    );
  }

  const manyTerms = groups.length > 5;
  const width = manyTerms ? Math.max(540, groups.length * 116 + 100) : 440;
  const height = 248;
  const left = 46;
  const right = width - 34;
  const baseline = 192;
  const plotHeight = 156;

  const xAt = (i: number) =>
    groups.length === 1 ? (left + right) / 2 : left + (i * (right - left)) / (groups.length - 1);

  const segments: string[][] = [];
  let currentSeg: string[] = [];
  groups.forEach((g, idx) => {
    const val = g[meanKey];
    if (val === null) {
      if (currentSeg.length > 1) segments.push(currentSeg);
      currentSeg = [];
      return;
    }
    const x = xAt(idx);
    const y = baseline - (val * plotHeight) / scale;
    currentSeg.push(`${x},${y}`);
  });
  if (currentSeg.length > 1) segments.push(currentSeg);

  const ticks = scale === 4 ? [0, 1, 2, 3, 4] : [0, 2, 4, 6, 8, 10];

  return (
    <div className="chart-region">
      <svg
        className="chart-svg"
        viewBox={`0 0 ${width} ${height}`}
        style={{ minWidth: manyTerms ? width : undefined }}
        role="img"
        aria-label={
          scale === 4
            ? lang === 'vi'
              ? 'Điểm trung bình gia quyền theo tín chỉ từng học kỳ, thang 0 đến 4'
              : 'Credit-weighted mean by semester, scale 0 to 4'
            : lang === 'vi'
              ? 'Điểm trung bình gia quyền theo tín chỉ từng học kỳ, thang 0 đến 10'
              : 'Credit-weighted mean by semester, scale 0 to 10'
        }
      >
        {ticks.map((val) => {
          const y = baseline - (val * plotHeight) / scale;
          return (
            <g key={val}>
              <line x1={left} x2={right} y1={y} y2={y} className="chart-grid-line" />
              <text x={left - 12} y={y + 4} textAnchor="end" className="chart-axis">
                {val}
              </text>
            </g>
          );
        })}

        {segments.map((pts, idx) => (
          <polyline key={idx} points={pts.join(' ')} className="chart-trend-line" />
        ))}

        {groups.map((g, idx) => {
          const x = xAt(idx);
          const val = g[meanKey];
          const label = termShortLabel(g, lang);
          return (
            <g key={`${g.term}-${idx}`}>
              <text x={x} y={226} textAnchor="middle" className="chart-axis">
                {label}
              </text>
              {val !== null && (
                <>
                  <circle
                    cx={x}
                    cy={baseline - (val * plotHeight) / scale}
                    r={10}
                    className="chart-point-halo"
                  />
                  <circle
                    cx={x}
                    cy={baseline - (val * plotHeight) / scale}
                    r={5}
                    className="chart-point"
                    role={g.term ? 'button' : undefined}
                    tabIndex={g.term ? 0 : -1}
                    onClick={() => g.term && onSelectTerm(g.term)}
                    onKeyDown={(e) => {
                      if (g.term && (e.key === 'Enter' || e.key === ' ')) {
                        e.preventDefault();
                        onSelectTerm(g.term);
                      }
                    }}
                  >
                    <title>{`${label}: ${fmt(val)} / ${scale}`}</title>
                  </circle>
                  <text
                    x={x}
                    y={baseline - (val * plotHeight) / scale - 14}
                    textAnchor="middle"
                    className="chart-point-label"
                  >
                    {fmt(val)}
                  </text>
                </>
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
}

type DrilldownSelection =
  | { kind: 'term'; term: string }
  | { kind: 'grade'; letter: string }
  | null;

export function DashboardTab({
  profile,
  board,
  loading,
  onRefresh,
  onNavigate,
}: DashboardTabProps) {
  const { lang } = useI18n();
  const [selectedYear, setSelectedYear] = useState('');
  const [drilldown, setDrilldown] = useState<DrilldownSelection>(null);

  const fmt = (value: number | null) =>
    value === null
      ? '—'
      : new Intl.NumberFormat(lang === 'en' ? 'en-US' : 'vi-VN', {
          maximumFractionDigits: 2,
        }).format(value);

  const attempts = profile?.snapshot?.attempts ?? [];
  const displayNames = profile?.display_names ?? {};
  const stats = useMemo(
    () => sourceStatistics(attempts, selectedYear),
    [attempts, selectedYear],
  );

  const maxTermCredits = Math.max(1, ...stats.groups.map((g) => g.credits));
  const totalCreditsRecorded = stats.groups.reduce(
    (sum, g) => sum + (g.knownCredits ? g.credits : 0),
    0,
  );

  const radius = 69;
  const circumference = 2 * Math.PI * radius;

  const drilldownRows = useMemo(() => {
    if (!drilldown) return [];
    return attempts.filter((attempt) => {
      const term = String(attempt.term || attempt.semester || '');
      const match = term.match(/(\d{4})\s*[-–]\s*(\d{4})/);
      if (selectedYear && (!match || `${match[1]}–${match[2]}` !== selectedYear)) return false;
      if (drilldown.kind === 'term') return term === drilldown.term;
      return String(attempt.letter ?? '').trim() === drilldown.letter;
    });
  }, [attempts, drilldown, selectedYear]);

  const earnedCredits = board?.progress?.total?.earned_credits ?? 0;
  const requiredCredits = board?.progress?.total?.required_credits ?? 0;

  return (
    <div className="stack">
      {/* Header matching #dashboard-content */}
      <div className="row-between">
        <div>
          <h2 className="card-title" style={{ fontSize: 22 }}>
            {lang === 'vi' ? 'Dashboard học tập' : 'Study Dashboard'}
          </h2>
          <p className="card-subtitle">
            {lang === 'vi'
              ? 'Kết quả đã ghi nhận, những lựa chọn phía trước.'
              : 'Recorded results and the options ahead.'}
          </p>
        </div>
        <div className="row dashboard-actions">
          <button type="button" className="btn btn-sm" onClick={onRefresh} disabled={loading}>
            <RefreshCw size={14} />
            <span>{lang === 'vi' ? 'Làm mới' : 'Refresh'}</span>
          </button>
          <button type="button" className="btn" onClick={() => onNavigate('gpa')}>
            <span className="gpa-motion-mark" aria-hidden="true">
              <i />
              <i />
              <i />
            </span>
            <span>{lang === 'vi' ? 'Lập kế hoạch GPA' : 'GPA Planner'}</span>
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => onNavigate('profile')}
          >
            <UserCircle size={15} />
            <span>{lang === 'vi' ? 'Xem bảng điểm VNU' : 'View VNU Transcript'}</span>
          </button>
        </div>
      </div>

      {/* Status + Year toolbar */}
      <div className="card-soft row-between">
        <div className="stack" style={{ gap: 4, maxWidth: 780 }}>
          <div style={{ fontSize: 13, fontWeight: 600 }}>
            {profile?.snapshot
              ? `${lang === 'vi' ? 'Đã đồng bộ bảng điểm VNU' : 'VNU transcript synced'}${
                  profile.fetched_at
                    ? ` · ${lang === 'vi' ? 'Cập nhật' : 'Updated'}: ${new Date(
                        profile.fetched_at,
                      ).toLocaleString(lang === 'en' ? 'en-GB' : 'vi-VN')}`
                    : ''
                }`
              : lang === 'vi'
                ? 'Chưa có bảng điểm VNU. Vào Hồ sơ của tôi để đồng bộ.'
                : 'No VNU transcript yet. Open My Profile to sync.'}
          </div>
          <div className="muted" style={{ fontSize: 12 }}>
            {lang === 'vi'
              ? 'Điểm trung bình các biểu đồ bên dưới là trung bình gia quyền theo tín chỉ của các lượt có điểm hợp lệ; nhấp vào điểm trên biểu đồ hoặc ký hiệu điểm chữ để xem bảng điểm.'
              : 'Chart averages are credit-weighted across valid graded attempts; click any chart point or letter grade to drill down.'}
          </div>
        </div>

        <div className="field dashboard-year-field">
          <label htmlFor="analytics-year">{lang === 'vi' ? 'Năm học' : 'Academic year'}</label>
          <select
            id="analytics-year"
            className="select"
            value={selectedYear}
            onChange={(e) => {
              setSelectedYear(e.target.value);
              setDrilldown(null);
            }}
          >
            <option value="">{lang === 'vi' ? 'Tất cả năm học' : 'All academic years'}</option>
            {stats.years.map((y) => (
              <option key={y} value={y}>
                {y}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* 4 KPI cards matching #analytics-kpis */}
      <div className="grid grid-4 kpi-grid-mobile">
        <div className="card stack" style={{ gap: 4 }}>
          <span className="kpi-label">
            {lang === 'vi' ? 'Trung bình hệ 10' : 'Weighted mean (Scale 10)'}
          </span>
          <div className="kpi-value">{fmt(stats.weightedMean10)}</div>
          <span className="muted" style={{ fontSize: 12 }}>
            {stats.weightedCredits10} TC {lang === 'vi' ? 'tính điểm' : 'weighted'}
          </span>
        </div>

        <div className="card stack" style={{ gap: 4 }}>
          <span className="kpi-label">
            {lang === 'vi' ? 'Trung bình hệ 4' : 'Weighted mean (Scale 4)'}
          </span>
          <div className="kpi-value">{fmt(stats.weightedMean4)}</div>
          <span className="muted" style={{ fontSize: 12 }}>
            {stats.weightedCredits4} TC {lang === 'vi' ? 'tính điểm' : 'weighted'}
          </span>
        </div>

        <div className="card stack" style={{ gap: 4 }}>
          <span className="kpi-label">{lang === 'vi' ? 'Số lượt học' : 'Course attempts'}</span>
          <div className="kpi-value">{stats.count}</div>
          <span className="muted" style={{ fontSize: 12 }}>
            {requiredCredits > 0
              ? `${earnedCredits}/${requiredCredits} TC CTĐT`
              : lang === 'vi'
                ? 'Giữ riêng từng lượt học lại'
                : 'Each retake kept separate'}
          </span>
        </div>

        <div className="card stack" style={{ gap: 4 }}>
          <span className="kpi-label">
            {lang === 'vi' ? 'Học kỳ / Tín chỉ ghi nhận' : 'Terms / Recorded credits'}
          </span>
          <div className="kpi-value">
            {stats.groups.length} / {fmt(totalCreditsRecorded)}
          </div>
          <span className="muted" style={{ fontSize: 12 }}>
            {board?.courses?.eligible?.length ?? 0}{' '}
            {lang === 'vi' ? 'môn đủ ĐK kỳ tới' : 'eligible next term'}
          </span>
        </div>
      </div>

      {/* 2x2 Real SVG Charts Grid matching .analytics-grid */}
      <div className="analytics-grid">
        <section className="card stack">
          <div className="row-between">
            <h3 className="card-title">
              {lang === 'vi' ? 'Điểm qua từng học kỳ' : 'Grades by semester'}
            </h3>
            <StatusBadge tone="neutral">{lang === 'vi' ? 'Hệ 10' : 'Scale 10'}</StatusBadge>
          </div>
          <TrendLineSvg
            groups={stats.groups}
            scale={10}
            lang={lang}
            fmt={fmt}
            onSelectTerm={(term) => setDrilldown({ kind: 'term', term })}
          />
        </section>

        <section className="card stack">
          <div className="row-between">
            <h3 className="card-title">
              {lang === 'vi' ? 'Điểm qua từng học kỳ' : 'Grades by semester'}
            </h3>
            <StatusBadge tone="primary">{lang === 'vi' ? 'Hệ 4' : 'Scale 4'}</StatusBadge>
          </div>
          <TrendLineSvg
            groups={stats.groups}
            scale={4}
            lang={lang}
            fmt={fmt}
            onSelectTerm={(term) => setDrilldown({ kind: 'term', term })}
          />
        </section>

        <section className="card stack">
          <div className="row-between">
            <div>
              <h3 className="card-title">
                {lang === 'vi' ? 'Phân bố điểm chữ' : 'Letter grade distribution'}
              </h3>
              <p className="card-subtitle">
                {lang === 'vi'
                  ? 'Giữ nguyên ký hiệu điểm từ nguồn, kể cả trạng thái chưa có điểm.'
                  : 'Preserves exact source letter grades across attempts.'}
              </p>
            </div>
            <StatusBadge tone="neutral">
              {lang === 'vi' ? 'Theo lượt học' : 'By attempt'}
            </StatusBadge>
          </div>

          {!stats.count ? (
            <p className="muted" style={{ fontSize: 13 }}>
              {lang === 'vi' ? 'Chưa có lượt học để thống kê.' : 'No attempts available.'}
            </p>
          ) : (
            <div className="donut-layout">
              <svg
                className="donut-svg"
                viewBox="0 0 200 200"
                width={200}
                height={200}
                role="img"
                aria-label={
                  lang === 'vi'
                    ? 'Phân bố ký hiệu điểm nguồn theo lượt học'
                    : 'Distribution of source grade labels'
                }
              >
                <circle
                  cx={100}
                  cy={100}
                  r={radius}
                  fill="none"
                  strokeWidth={22}
                  className="chart-ring-bg"
                />
                {(() => {
                  let offset = 0;
                  return stats.letters.map(([letter, cnt], idx) => {
                    const length = (cnt / stats.count) * circumference;
                    const color = GRADE_COLORS[idx % GRADE_COLORS.length];
                    const currentOffset = offset;
                    offset += length;
                    return (
                      <circle
                        key={letter || `empty-${idx}`}
                        cx={100}
                        cy={100}
                        r={radius}
                        fill="none"
                        stroke={color}
                        strokeWidth={22}
                        strokeDasharray={`${length} ${circumference - length}`}
                        strokeDashoffset={-currentOffset}
                        transform="rotate(-90 100 100)"
                        className="chart-grade-segment"
                        role="button"
                        tabIndex={0}
                        onClick={() => setDrilldown({ kind: 'grade', letter })}
                      >
                        <title>{`${letter || (lang === 'vi' ? 'Chưa có điểm' : 'Ungraded')}: ${cnt}`}</title>
                      </circle>
                    );
                  });
                })()}
                <text x={100} y={99} textAnchor="middle" className="chart-ring-total">
                  {stats.count}
                </text>
                <text x={100} y={120} textAnchor="middle" className="chart-ring-caption">
                  {lang === 'vi' ? 'lượt học' : 'attempts'}
                </text>
              </svg>

              <ul className="donut-legend">
                {stats.letters.map(([letter, cnt], idx) => {
                  const color = GRADE_COLORS[idx % GRADE_COLORS.length];
                  const label = letter || (lang === 'vi' ? 'Chưa có' : 'None');
                  return (
                    <li key={letter || `legend-${idx}`}>
                      <button
                        type="button"
                        className="donut-legend-btn"
                        onClick={() => setDrilldown({ kind: 'grade', letter })}
                      >
                        <span className="row" style={{ gap: 6 }}>
                          <span className="legend-swatch" style={{ backgroundColor: color }} />
                          <strong>{label}</strong>
                        </span>
                        <span className="muted">
                          {cnt} · {fmt((cnt / stats.count) * 100)}%
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            </div>
          )}
        </section>

        <section className="card stack">
          <div className="row-between">
            <div>
              <h3 className="card-title">
                {lang === 'vi' ? 'Tín chỉ theo học kỳ' : 'Credits by semester'}
              </h3>
              <p className="card-subtitle">
                {lang === 'vi'
                  ? 'Tổng tín chỉ ghi trên các lượt học, có thể gồm học lại; không phải tín chỉ tích lũy.'
                  : 'Total credits listed on attempts per term; may include retakes.'}
              </p>
            </div>
            <StatusBadge tone="neutral">
              {lang === 'vi' ? 'Theo lượt học' : 'By attempt'}
            </StatusBadge>
          </div>

          {!stats.groups.some((g) => g.knownCredits > 0) ? (
            <p className="muted" style={{ fontSize: 13 }}>
              {lang === 'vi'
                ? 'Chưa có tín chỉ hợp lệ để vẽ biểu đồ.'
                : 'No valid credit values to plot.'}
            </p>
          ) : (
            <div className="stack" style={{ gap: 10 }}>
              {stats.groups.map((g, idx) => {
                const val = g.knownCredits ? g.credits : null;
                const pct = val === null ? 0 : Math.min(100, (val / maxTermCredits) * 100);
                return (
                  <div key={`${g.term}-${idx}`} className="credit-bar-row">
                    <span className="muted" style={{ fontWeight: 600 }}>
                      {termShortLabel(g, lang)}
                    </span>
                    <div className="progress-track" style={{ height: 10 }}>
                      <div className="progress-fill" style={{ width: `${pct}%` }} />
                    </div>
                    <strong style={{ textAlign: 'right' }}>{fmt(val)}</strong>
                  </div>
                );
              })}
            </div>
          )}
        </section>
      </div>

      {/* Collapsible Term Breakdown Table matching #analytics-data */}
      <details className="card">
        <summary style={{ cursor: 'pointer', fontWeight: 700, fontSize: 14 }}>
          {lang === 'vi'
            ? 'Bảng thống kê theo học kỳ & phương pháp tính'
            : 'Semester statistics table & calculation method'}
        </summary>
        <div className="stack" style={{ marginTop: 14 }}>
          <p className="muted" style={{ margin: 0, fontSize: 12 }}>
            {lang === 'vi'
              ? `Điểm theo học kỳ = tổng (điểm × tín chỉ) / tổng tín chỉ hợp lệ trong kỳ. Lượt học 0 tín chỉ loại khỏi trọng số: ${stats.zeroCreditAttempts}; thiếu điểm hệ 10: ${stats.missingGrades}; thiếu điểm hệ 4: ${stats.missingGrades4}; thiếu tín chỉ: ${stats.invalidCredits}.`
              : `Semester mean = sum(grade × credits) / valid credits. Zero-credit attempts excluded: ${stats.zeroCreditAttempts}; missing 10-pt: ${stats.missingGrades}; missing 4-pt: ${stats.missingGrades4}; invalid credits: ${stats.invalidCredits}.`}
          </p>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>{lang === 'vi' ? 'Học kỳ' : 'Semester'}</th>
                  <th>{lang === 'vi' ? 'Lượt học' : 'Attempts'}</th>
                  <th>{lang === 'vi' ? 'Có điểm /10' : 'Graded /10'}</th>
                  <th>{lang === 'vi' ? 'TC tính /10' : 'Cr /10'}</th>
                  <th>{lang === 'vi' ? 'TB hệ 10' : 'Mean /10'}</th>
                  <th>{lang === 'vi' ? 'Có điểm /4' : 'Graded /4'}</th>
                  <th>{lang === 'vi' ? 'TC tính /4' : 'Cr /4'}</th>
                  <th>{lang === 'vi' ? 'TB hệ 4' : 'Mean /4'}</th>
                  <th>{lang === 'vi' ? 'TC ghi nhận' : 'Credits'}</th>
                </tr>
              </thead>
              <tbody>
                {stats.groups.map((g, idx) => (
                  <tr key={`${g.term}-${idx}`}>
                    <td>{termShortLabel(g, lang)}</td>
                    <td>{g.count}</td>
                    <td>{g.grades.length}</td>
                    <td>{fmt(g.weightedCredits10)}</td>
                    <td>
                      <strong>{fmt(g.mean)}</strong>
                    </td>
                    <td>{g.grades4.length}</td>
                    <td>{fmt(g.weightedCredits4)}</td>
                    <td>
                      <strong>{fmt(g.mean4)}</strong>
                    </td>
                    <td>{fmt(g.knownCredits ? g.credits : null)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </details>

      {/* Transcript Drilldown Modal matching #analytics-detail */}
      <Modal
        open={drilldown !== null}
        title={
          drilldown?.kind === 'term'
            ? `${lang === 'vi' ? 'Bảng điểm' : 'Transcript'} · ${drilldown.term}`
            : drilldown?.kind === 'grade'
              ? `${lang === 'vi' ? 'Bảng điểm · Điểm chữ' : 'Transcript · Letter'} ${drilldown.letter || '—'}`
              : ''
        }
        onClose={() => setDrilldown(null)}
      >
        <div className="stack">
          <p className="muted" style={{ margin: 0, fontSize: 12 }}>
            {drilldownRows.length} {lang === 'vi' ? 'lượt học phù hợp' : 'matching attempts'}
          </p>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>{lang === 'vi' ? 'Mã môn' : 'Code'}</th>
                  <th>{lang === 'vi' ? 'Học phần' : 'Course'}</th>
                  <th>TC</th>
                  <th>{lang === 'vi' ? 'Học kỳ' : 'Term'}</th>
                  <th>{lang === 'vi' ? 'Hệ 10' : 'Scale 10'}</th>
                  <th>{lang === 'vi' ? 'Điểm chữ' : 'Letter'}</th>
                  <th>{lang === 'vi' ? 'Hệ 4' : 'Scale 4'}</th>
                </tr>
              </thead>
              <tbody>
                {drilldownRows.map((row, idx) => (
                  <tr key={`${row.row_key ?? row.code}-${idx}`}>
                    <td className="mono">{row.code}</td>
                    <td>{(row.row_key && displayNames[row.row_key]) || row.name || '—'}</td>
                    <td>{row.credits ?? '—'}</td>
                    <td>{row.term || row.semester || '—'}</td>
                    <td>{row.grade10 ?? '—'}</td>
                    <td>
                      <StatusBadge tone={row.letter === 'F' ? 'danger' : 'neutral'}>
                        {row.letter ?? '—'}
                      </StatusBadge>
                    </td>
                    <td>{row.grade4 ?? '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </Modal>
    </div>
  );
}
