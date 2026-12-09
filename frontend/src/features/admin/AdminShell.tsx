import React, { useState } from 'react';
import {
  Activity,
  BookOpenCheck,
  Bug,
  FileSearch,
  History,
  Megaphone,
  Users,
} from 'lucide-react';
import { useI18n } from '../../contexts/I18nContext';
import { BetaFeedback } from '../feedback/BetaFeedback';
import { AdminCurriculumTab } from './AdminCurriculumTab';
import {
  AdminAnnouncementsTab,
  AdminAuditTab,
  AdminCrawlerTab,
  AdminUsersTab,
} from './AdminOperationsTabs';
import { AdminOverviewTab } from './AdminOverviewTab';

type AdminTab = 'overview' | 'curriculum' | 'crawler' | 'users' | 'audit' | 'announcements' | 'beta-feedback';

export function AdminShell() {
  const { lang, t } = useI18n();
  const [activeTab, setActiveTab] = useState<AdminTab>('overview');

  const navItems: Array<{ id: AdminTab; label: string; icon: React.ReactNode }> = [
    { id: 'overview', label: t('adminOverview'), icon: <Activity size={16} /> },
    { id: 'curriculum', label: t('adminCurriculum'), icon: <BookOpenCheck size={16} /> },
    { id: 'crawler', label: t('adminCrawler'), icon: <FileSearch size={16} /> },
    { id: 'users', label: t('adminUsers'), icon: <Users size={16} /> },
    { id: 'audit', label: t('adminAudit'), icon: <History size={16} /> },
    { id: 'beta-feedback', label: lang === 'vi' ? 'Báo lỗi beta' : 'Beta feedback', icon: <Bug size={16} /> },
    { id: 'announcements', label: t('adminAnnouncements'), icon: <Megaphone size={16} /> },
  ];

  return (
    <main className="container stack" style={{ paddingTop: 20, paddingBottom: 44 }}>
      <div className="card-soft row-between">
        <div>
          <h2 className="card-title" style={{ fontSize: 19 }}>
            {lang === 'vi' ? 'Bảng điều khiển quản trị' : 'Admin Console'}
          </h2>
          <p className="card-subtitle">
            {lang === 'vi'
              ? 'Giám sát tổng quan, quản lý danh mục đào tạo và phân quyền tài khoản.'
              : 'Monitor operational health, curriculum catalogs, and user accounts.'}
          </p>
        </div>
        <span className="badge badge-success">
          <span className="admin-status-dot" aria-hidden="true" />
          <span>{lang === 'vi' ? 'Hệ thống sẵn sàng' : 'System ready'}</span>
        </span>
      </div>

      <div className="admin-layout">
        <aside className="admin-sidebar card" style={{ padding: 10 }}>
          {navItems.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`admin-nav-btn ${activeTab === item.id ? 'active' : ''}`}
              onClick={() => setActiveTab(item.id)}
            >
              {item.icon}
              <span>{item.label}</span>
            </button>
          ))}
        </aside>

        <section key={activeTab} className="stack panel-enter">
          {activeTab === 'overview' && <AdminOverviewTab />}
          {activeTab === 'curriculum' && <AdminCurriculumTab />}
          {activeTab === 'crawler' && <AdminCrawlerTab />}
          {activeTab === 'users' && <AdminUsersTab />}
          {activeTab === 'audit' && <AdminAuditTab />}
          {activeTab === 'beta-feedback' && <BetaFeedback admin />}
          {activeTab === 'announcements' && <AdminAnnouncementsTab />}
        </section>
      </div>
    </main>
  );
}
