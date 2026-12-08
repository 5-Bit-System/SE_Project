import React, { useCallback, useEffect, useState } from 'react';
import {
  Bell,
  CheckSquare,
  LayoutDashboard,
  Search,
  Sparkles,
  Target,
  UserCircle,
} from 'lucide-react';
import { academicApi } from '../../api/academic';
import { portalApi } from '../../api/portal';
import type {
  AcademicProgramResponse,
  AnnouncementItem,
  CourseStatusResponse,
  PortalProfileResponse,
  SemesterPlan,
} from '../../api/types';
import { useAuth } from '../../contexts/AuthContext';
import { useI18n } from '../../contexts/I18nContext';
import { CourseStatusTab } from './CourseStatusTab';
import { DashboardTab } from './DashboardTab';
import { GpaPlannerTab } from './GpaPlannerTab';
import { HusLookupTab } from './HusLookupTab';
import { ProfilePortalTab } from './ProfilePortalTab';
import { RecommendationTab } from './RecommendationTab';

export type StudentTabId = 'dashboard' | 'profile' | 'gpa' | 'rules' | 'recommend' | 'lookup';

const TAB_TO_VIEW: Record<StudentTabId, string> = {
  dashboard: 'tab-dashboard',
  profile: 'portal-dialog',
  gpa: 'tab-gpa',
  rules: 'tab-rules',
  recommend: 'tab-recommend',
  lookup: 'tab-lookup',
};

export function StudentShell() {
  const { lang, t } = useI18n();
  const { setPortalName } = useAuth();
  const [activeTab, setActiveTab] = useState<StudentTabId>('dashboard');

  const [profile, setProfile] = useState<PortalProfileResponse | null>(null);
  const [programOptions, setProgramOptions] = useState<AcademicProgramResponse | null>(null);
  const [board, setBoard] = useState<CourseStatusResponse | null>(null);
  const [plans, setPlans] = useState<SemesterPlan[]>([]);
  const [announcements, setAnnouncements] = useState<AnnouncementItem[]>([]);
  const [selectedTrackId, setSelectedTrackId] = useState('');
  const [selectedPathId, setSelectedPathId] = useState('');
  const [loadingShared, setLoadingShared] = useState(true);

  useEffect(() => {
    document.documentElement.dataset.view = TAB_TO_VIEW[activeTab];
  }, [activeTab]);

  const loadAll = useCallback(
    async (trackId = selectedTrackId, pathId = selectedPathId) => {
      setLoadingShared(true);
      try {
        const [prof, progOpts, boardRes, plansRes, ann] = await Promise.all([
          portalApi.getProfile().catch(() => null),
          academicApi.getAcademicProgram().catch(() => null),
          academicApi
            .getCourseStatus({
              selected_track_id: trackId || undefined,
              selected_graduation_path_id: pathId || undefined,
            })
            .catch(() => null),
          academicApi.listSemesterPlans().catch(() => ({ plans: [] })),
          academicApi.listAnnouncements().catch(() => []),
        ]);
        setProfile(prof);
        const resolvedName =
          prof?.display_profile?.name ||
          String(prof?.profile?.name ?? prof?.profile?.full_name ?? '').trim();
        setPortalName(resolvedName || null);
        setProgramOptions(progOpts);
        setBoard(boardRes);
        setPlans(plansRes.plans ?? []);
        setAnnouncements(Array.isArray(ann) ? ann : []);
      } finally {
        setLoadingShared(false);
      }
    },
    [selectedTrackId, selectedPathId],
  );

  useEffect(() => {
    void loadAll(selectedTrackId, selectedPathId);
  }, [selectedTrackId, selectedPathId]);

  const resolvedProgramId =
    board?.program_id ||
    programOptions?.resolved_binding?.program_id ||
    programOptions?.binding?.program_id ||
    programOptions?.suggested_program_id ||
    null;

  const studentName =
    profile?.display_profile?.name ||
    String(profile?.profile?.name ?? profile?.profile?.full_name ?? '') ||
    (lang === 'vi' ? 'Chưa đồng bộ hồ sơ VNU' : 'VNU profile not synced');

  const studentProgram =
    board?.program_name ||
    String(profile?.profile?.program ?? programOptions?.source_program ?? '—');

  const studentCohort = String(
    profile?.profile?.cohort ??
      (programOptions?.suggested_cohort ? `K${programOptions.suggested_cohort}` : '—'),
  );

  const tracks = board?.selections?.tracks ?? [];
  const paths = board?.selections?.paths ?? [];

  const tabs: Array<{
    id: StudentTabId;
    label: string;
    sub: string;
    icon: React.ReactNode;
  }> = [
    {
      id: 'dashboard',
      label: t('tabDashboard'),
      sub: t('tabDashboardSub'),
      icon: <LayoutDashboard size={18} />,
    },
    {
      id: 'profile',
      label: t('tabProfile'),
      sub: t('tabProfileSub'),
      icon: <UserCircle size={18} />,
    },
    {
      id: 'gpa',
      label: t('tabGpa'),
      sub: t('tabGpaSub'),
      icon: <Target size={18} />,
    },
    {
      id: 'rules',
      label: t('tabRules'),
      sub: t('tabRulesSub'),
      icon: <CheckSquare size={18} />,
    },
    {
      id: 'recommend',
      label: t('tabRecommend'),
      sub: t('tabRecommendSub'),
      icon: <Sparkles size={18} />,
    },
    {
      id: 'lookup',
      label: t('tabLookup'),
      sub: t('tabLookupSub'),
      icon: <Search size={18} />,
    },
  ];

  return (
    <main className="container workspace-shell">
      {/* Left Glassmorphic Workspace Sidebar (matches app/static/index.html + workspace.css) */}
      <aside className="workspace-sidebar">
        <div className="workspace-profile-mini">
          <div>
            <span className="kpi-label">{lang === 'vi' ? 'Sinh viên' : 'Student'}</span>
            <div style={{ fontWeight: 700, fontSize: 13.5 }}>{studentName}</div>
          </div>
          <div>
            <span className="kpi-label">{lang === 'vi' ? 'Ngành học' : 'Program'}</span>
            <div style={{ fontWeight: 600, fontSize: 12.5 }}>{studentProgram}</div>
          </div>
          <div>
            <span className="kpi-label">{lang === 'vi' ? 'Khóa học' : 'Cohort'}</span>
            <div style={{ fontWeight: 600, fontSize: 12.5 }}>{studentCohort}</div>
          </div>

          {tracks.length > 0 && (
            <div className="field" style={{ marginTop: 4 }}>
              <label htmlFor="ws-track">{lang === 'vi' ? 'Định hướng' : 'Track'}</label>
              <select
                id="ws-track"
                className="select"
                style={{ padding: '6px 8px', fontSize: 12 }}
                value={selectedTrackId}
                onChange={(e) => setSelectedTrackId(e.target.value)}
              >
                <option value="">{lang === 'vi' ? '— Chọn —' : '— Select —'}</option>
                {tracks.map((tr) => (
                  <option key={tr.id} value={tr.id}>
                    {tr.name}
                  </option>
                ))}
              </select>
            </div>
          )}

          {paths.length > 0 && (
            <div className="field" style={{ marginTop: 2 }}>
              <label htmlFor="ws-path">{lang === 'vi' ? 'Hướng tốt nghiệp' : 'Graduation path'}</label>
              <select
                id="ws-path"
                className="select"
                style={{ padding: '6px 8px', fontSize: 12 }}
                value={selectedPathId}
                onChange={(e) => setSelectedPathId(e.target.value)}
              >
                <option value="">{lang === 'vi' ? '— Chọn —' : '— Select —'}</option>
                {paths.map((pt) => (
                  <option key={pt.id} value={pt.id}>
                    {pt.name}
                  </option>
                ))}
              </select>
            </div>
          )}
        </div>

        <nav className="workspace-tabs" role="tablist" aria-label="Student Workspace">
          {tabs.map((tab) => (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={activeTab === tab.id}
              className={`workspace-tab-btn ${activeTab === tab.id ? 'active' : ''}`}
              onClick={() => setActiveTab(tab.id)}
            >
              {tab.icon}
              <span>
                <strong>{tab.label}</strong>
                <small>{tab.sub}</small>
              </span>
            </button>
          ))}
        </nav>
      </aside>

      {/* Right Workspace Body */}
      <div className="workspace-body stack">
        {announcements.length > 0 && (
          <div className="alert alert-info">
            <div className="row" style={{ gap: 10 }}>
              <Bell size={16} style={{ flexShrink: 0 }} />
              <div className="stack" style={{ gap: 2 }}>
                <strong>{announcements[0].title}</strong>
                <span>{announcements[0].content}</span>
              </div>
            </div>
          </div>
        )}

        <div key={activeTab} className="panel-enter">
          {activeTab === 'dashboard' && (
            <DashboardTab
              profile={profile}
              board={board}
              plans={plans}
              loading={loadingShared}
              onRefresh={() => void loadAll()}
              onNavigate={setActiveTab}
            />
          )}
          {activeTab === 'profile' && (
            <ProfilePortalTab
              profile={profile}
              programOptions={programOptions}
              board={board}
              onChanged={() => void loadAll()}
              onBackDashboard={() => setActiveTab('dashboard')}
            />
          )}
          {activeTab === 'gpa' && (
            <GpaPlannerTab
              programId={resolvedProgramId}
              selectedTrackId={selectedTrackId || undefined}
              selectedPathId={selectedPathId || undefined}
              onOpenProfile={() => setActiveTab('profile')}
            />
          )}
          {activeTab === 'rules' && (
            <CourseStatusTab
              board={board}
              plans={plans}
              selectedTrackId={selectedTrackId || undefined}
              selectedPathId={selectedPathId || undefined}
              loading={loadingShared}
              onRefresh={() => void loadAll()}
            />
          )}
          {activeTab === 'recommend' && (
            <RecommendationTab
              programId={resolvedProgramId}
              profile={profile}
              board={board}
              plans={plans}
              selectedTrackId={selectedTrackId || undefined}
              selectedPathId={selectedPathId || undefined}
              onSelectTrack={setSelectedTrackId}
              onSelectPath={setSelectedPathId}
              onSavedPlan={() => void loadAll()}
              onOpenProfile={() => setActiveTab('profile')}
            />
          )}
          {activeTab === 'lookup' && <HusLookupTab />}
        </div>
      </div>
    </main>
  );
}
