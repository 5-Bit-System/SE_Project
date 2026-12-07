import React, { useEffect, useState } from 'react';
import { Check, Plus, RefreshCw, Trash2, X } from 'lucide-react';
import { adminApi } from '../../api/admin';
import { ApiError } from '../../api/client';
import type {
  AdminUserSummary,
  AnnouncementItem,
  AuditLogItem,
  CrawledDocumentItem,
} from '../../api/types';
import { StatusBadge } from '../../components/common/StatusBadge';
import { useI18n } from '../../contexts/I18nContext';

export function AdminCrawlerTab() {
  const { lang } = useI18n();
  const [docs, setDocs] = useState<CrawledDocumentItem[]>([]);
  const [statusFilter, setStatusFilter] = useState('');
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    setError(null);
    try {
      const res = await adminApi.listCrawlerDocuments(statusFilter || undefined);
      setDocs(Array.isArray(res) ? res : []);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to load documents');
    }
  };

  useEffect(() => {
    void load();
  }, [statusFilter]);

  const review = async (id: string, action: 'approve' | 'reject') => {
    const reason = window.prompt(
      lang === 'vi' ? `Lý do ${action}:` : `Reason to ${action}:`,
      `Admin ${action}`,
    );
    if (!reason || reason.trim().length < 3) return;
    try {
      if (action === 'approve') await adminApi.approveCrawlerDocument(id, reason.trim());
      else await adminApi.rejectCrawlerDocument(id, reason.trim());
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : `${action} failed`);
    }
  };

  return (
    <div className="card stack">
      <div className="row-between">
        <h3 className="card-title">
          {lang === 'vi' ? `Tài liệu thu thập (${docs.length})` : `Crawled Documents (${docs.length})`}
        </h3>
        <div className="row">
          <select
            className="select"
            style={{ width: 'auto' }}
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
          >
            <option value="">All statuses</option>
            <option value="pending_review">pending_review</option>
            <option value="approved">approved</option>
            <option value="rejected">rejected</option>
          </select>
          <button type="button" className="btn btn-sm" onClick={() => void load()}>
            <RefreshCw size={14} />
          </button>
        </div>
      </div>
      {error && <div className="alert alert-danger">{error}</div>}
      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>Title</th>
              <th>Major</th>
              <th>Status</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {docs.map((doc) => (
              <tr key={doc.id}>
                <td>
                  <strong>{doc.title}</strong>
                </td>
                <td>{doc.major ?? '—'}</td>
                <td>
                  <StatusBadge
                    tone={
                      doc.status === 'approved'
                        ? 'success'
                        : doc.status === 'rejected'
                          ? 'danger'
                          : 'warning'
                    }
                  >
                    {doc.status}
                  </StatusBadge>
                </td>
                <td>
                  <div className="row" style={{ gap: 6 }}>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => void review(doc.id, 'approve')}
                    >
                      <Check size={12} /> Approve
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm btn-danger"
                      onClick={() => void review(doc.id, 'reject')}
                    >
                      <X size={12} /> Reject
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function AdminUsersTab() {
  const { lang } = useI18n();
  const [users, setUsers] = useState<AdminUserSummary[]>([]);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    setError(null);
    try {
      const res = await adminApi.listUsers();
      setUsers(Array.isArray(res) ? res : res.users ?? []);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to load users');
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const toggleActive = async (user: AdminUserSummary) => {
    try {
      await adminApi.patchUser(user.account_id, { is_active: !user.is_active });
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Update user failed');
    }
  };

  return (
    <div className="card stack">
      <div className="row-between">
        <h3 className="card-title">
          {lang === 'vi' ? `Tài khoản hệ thống (${users.length})` : `System Accounts (${users.length})`}
        </h3>
        <button type="button" className="btn btn-sm" onClick={() => void load()}>
          <RefreshCw size={14} />
        </button>
      </div>
      {error && <div className="alert alert-danger">{error}</div>}
      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>Account</th>
              <th>Role</th>
              <th>Status</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            {users.map((u) => (
              <tr key={u.account_id}>
                <td>
                  <strong>{u.display_name || u.username || u.email || u.account_id}</strong>
                  <div className="muted mono" style={{ fontSize: 11 }}>
                    {u.email || u.username || u.account_id}
                  </div>
                </td>
                <td>
                  <StatusBadge tone={u.role === 'admin' ? 'primary' : 'neutral'}>{u.role}</StatusBadge>
                </td>
                <td>
                  <StatusBadge tone={u.is_active ? 'success' : 'danger'}>
                    {u.is_active ? 'Active' : 'Disabled'}
                  </StatusBadge>
                </td>
                <td>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => void toggleActive(u)}
                  >
                    {u.is_active ? 'Disable' : 'Enable'}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function AdminAuditTab() {
  const { lang } = useI18n();
  const [logs, setLogs] = useState<AuditLogItem[]>([]);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    setError(null);
    try {
      const res = await adminApi.listAuditLogs(50);
      setLogs(Array.isArray(res) ? res : res.logs ?? res.items ?? []);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to load audit logs');
    }
  };

  useEffect(() => {
    void load();
  }, []);

  return (
    <div className="card stack">
      <div className="row-between">
        <h3 className="card-title">
          {lang === 'vi' ? 'Nhật ký kiểm toán (Audit Logs)' : 'Audit Logs'}
        </h3>
        <button type="button" className="btn btn-sm" onClick={() => void load()}>
          <RefreshCw size={14} />
        </button>
      </div>
      {error && <div className="alert alert-danger">{error}</div>}
      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>Time</th>
              <th>Action</th>
              <th>Actor</th>
              <th>Target</th>
              <th>Reason</th>
            </tr>
          </thead>
          <tbody>
            {logs.map((log, idx) => (
              <tr key={log.id ?? idx}>
                <td className="mono" style={{ fontSize: 12 }}>
                  {log.created_at}
                </td>
                <td>
                  <StatusBadge tone="primary">{log.action}</StatusBadge>
                </td>
                <td>{log.actor_email || log.actor_id || '—'}</td>
                <td className="mono" style={{ fontSize: 12 }}>
                  {log.target_type ? `${log.target_type}:${log.target_id ?? ''}` : '—'}
                </td>
                <td>{log.reason ?? '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function AdminAnnouncementsTab() {
  const { lang } = useI18n();
  const [items, setItems] = useState<AnnouncementItem[]>([]);
  const [title, setTitle] = useState('');
  const [content, setContent] = useState('');
  const [audience, setAudience] = useState('students');
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    setError(null);
    try {
      const res = await adminApi.listAnnouncements();
      setItems(Array.isArray(res) ? res : []);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Failed to load announcements');
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      await adminApi.createAnnouncement({
        title: title.trim(),
        content: content.trim(),
        audience,
      });
      setTitle('');
      setContent('');
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Create failed');
    }
  };

  return (
    <div className="stack">
      <form className="card stack" onSubmit={create}>
        <h3 className="card-title">
          {lang === 'vi' ? 'Tạo thông báo học vụ mới' : 'Create Academic Announcement'}
        </h3>
        {error && <div className="alert alert-danger">{error}</div>}
        <div className="grid grid-2">
          <div className="field">
            <label htmlFor="ann-title">Title</label>
            <input
              id="ann-title"
              className="input"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              required
            />
          </div>
          <div className="field">
            <label htmlFor="ann-aud">Audience</label>
            <select
              id="ann-aud"
              className="select"
              value={audience}
              onChange={(e) => setAudience(e.target.value)}
            >
              <option value="all">all</option>
              <option value="students">students</option>
              <option value="faculty">faculty</option>
            </select>
          </div>
        </div>
        <div className="field">
          <label htmlFor="ann-content">Content</label>
          <textarea
            id="ann-content"
            className="textarea"
            rows={2}
            value={content}
            onChange={(e) => setContent(e.target.value)}
            required
          />
        </div>
        <div>
          <button type="submit" className="btn btn-primary">
            <Plus size={14} /> Create Draft
          </button>
        </div>
      </form>

      <div className="card table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>Title</th>
              <th>Audience</th>
              <th>Status</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {items.map((item) => (
              <tr key={item.id}>
                <td>
                  <strong>{item.title}</strong>
                  <div className="muted" style={{ fontSize: 12 }}>
                    {item.content}
                  </div>
                </td>
                <td>{item.audience}</td>
                <td>
                  <StatusBadge tone={item.status === 'published' ? 'success' : 'neutral'}>
                    {item.status}
                  </StatusBadge>
                </td>
                <td>
                  <div className="row" style={{ gap: 6 }}>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => void adminApi.publishAnnouncement(item.id).then(load)}
                    >
                      Publish
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => void adminApi.expireAnnouncement(item.id).then(load)}
                    >
                      Expire
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm btn-danger"
                      onClick={() => void adminApi.deleteAnnouncement(item.id).then(load)}
                    >
                      <Trash2 size={12} />
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
