import React, { useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { adminApi } from '../../api/admin';
import { ApiError } from '../../api/client';
import { StatusBadge } from '../../components/common/StatusBadge';
import { useI18n } from '../../contexts/I18nContext';

export function AdminOverviewTab() {
  const { lang } = useI18n();
  const [windowKey, setWindowKey] = useState('24h');
  const [overview, setOverview] = useState<Record<string, unknown> | null>(null);
  const [health, setHealth] = useState<Record<string, unknown> | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = async (w = windowKey) => {
    setLoading(true);
    setError(null);
    try {
      const [ov, hl] = await Promise.all([
        adminApi.getOverview(),
        adminApi.getHealthMetrics(w).catch(() => null),
      ]);
      setOverview(ov);
      setHealth(hl);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to load admin overview');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load(windowKey);
  }, [windowKey]);

  const scalarMetrics = overview
    ? Object.entries(overview).filter(
        ([, v]) => typeof v === 'number' || typeof v === 'string' || typeof v === 'boolean',
      )
    : [];

  const routeGroups =
    (health?.route_groups as Array<Record<string, unknown>> | undefined) ??
    (health?.routes as Array<Record<string, unknown>> | undefined) ??
    [];

  return (
    <div className="stack">
      <div className="row-between">
        <div>
          <h2 className="card-title" style={{ fontSize: 20 }}>
            {lang === 'vi' ? 'Tổng quan hệ thống & Giám sát vận hành' : 'Admin Overview & Operational Health'}
          </h2>
          <p className="card-subtitle">
            {lang === 'vi'
              ? 'Số liệu trực tiếp từ /admin/overview và /admin/metrics/health.'
              : 'Live operational telemetry from /admin/overview and /admin/metrics/health.'}
          </p>
        </div>
        <div className="row">
          <select
            className="select"
            style={{ width: 'auto' }}
            value={windowKey}
            onChange={(e) => setWindowKey(e.target.value)}
          >
            <option value="1h">1h</option>
            <option value="24h">24h</option>
            <option value="7d">7d</option>
            <option value="all">All</option>
          </select>
          <button type="button" className="btn btn-sm" onClick={() => void load()} disabled={loading}>
            <RefreshCw size={14} />
            <span>{lang === 'vi' ? 'Làm mới' : 'Refresh'}</span>
          </button>
        </div>
      </div>

      {error && <div className="alert alert-danger">{error}</div>}

      <div className="grid grid-4">
        {scalarMetrics.slice(0, 8).map(([key, val]) => (
          <div key={key} className="card stack" style={{ gap: 4 }}>
            <span className="kpi-label">{key.replace(/_/g, ' ')}</span>
            <div className="kpi-value" style={{ fontSize: 22 }}>
              {String(val)}
            </div>
          </div>
        ))}
      </div>

      {health && (
        <div className="card stack">
          <div className="row-between">
            <h3 className="card-title">
              {lang === 'vi' ? 'Hiệu năng theo nhóm API' : 'Route Group Telemetry'}
            </h3>
            <StatusBadge tone="primary">window: {windowKey}</StatusBadge>
          </div>
          {routeGroups.length > 0 ? (
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Route Group</th>
                    <th>Requests</th>
                    <th>Error Rate</th>
                    <th>Avg (ms)</th>
                    <th>P95 (ms)</th>
                  </tr>
                </thead>
                <tbody>
                  {routeGroups.map((row, idx) => (
                    <tr key={idx}>
                      <td className="mono">{String(row.route_group ?? row.group ?? row.name ?? idx)}</td>
                      <td>{String(row.requests ?? row.count ?? 0)}</td>
                      <td>{String(row.error_rate ?? row.errors ?? 0)}</td>
                      <td>{String(row.avg_ms ?? row.avg_latency_ms ?? '—')}</td>
                      <td>{String(row.p95_ms ?? row.p95_latency_ms ?? '—')}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <pre
              className="card-soft mono"
              style={{ margin: 0, fontSize: 12, overflowX: 'auto', maxHeight: 300 }}
            >
              {JSON.stringify(health, null, 2)}
            </pre>
          )}
        </div>
      )}
    </div>
  );
}
