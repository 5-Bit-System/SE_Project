import React, { useEffect } from 'react';
import { AmbientBackground } from './components/layout/AmbientBackground';
import { AppHeader } from './components/layout/AppHeader';
import { AuthProvider, useAuth } from './contexts/AuthContext';
import { I18nProvider, useI18n } from './contexts/I18nContext';
import { ThemeProvider } from './contexts/ThemeContext';
import { AdminShell } from './features/admin/AdminShell';
import { AuthPage } from './features/auth/AuthPage';
import { BetaFeedback } from './features/feedback/BetaFeedback';
import { StudentShell } from './features/student/StudentShell';

function AppContent() {
  const { loading, authenticated, account } = useAuth();
  const { lang, t } = useI18n();

  useEffect(() => {
    if (!authenticated || !account || account.must_change_password) {
      document.documentElement.dataset.view = 'auth';
    } else if (account.role === 'admin') {
      document.documentElement.dataset.view = 'admin';
    }
  }, [authenticated, account]);

  return (
    <div className="app-shell">
      <AmbientBackground />
      <AppHeader />
      {loading ? (
        <main className="container" style={{ paddingTop: 72, textAlign: 'center' }}>
          <div className="card" style={{ maxWidth: 420, margin: '0 auto' }}>
            <p style={{ margin: 0 }}>{t('loadingSession')}</p>
          </div>
        </main>
      ) : !authenticated || !account || account.must_change_password ? (
        <AuthPage />
      ) : account.role === 'admin' ? (
        <AdminShell />
      ) : (
        <>
          <StudentShell />
          <BetaFeedback />
        </>
      )}
      <footer className="app-footer">
        <div>
          {lang === 'vi'
            ? 'Sổ học tập · Gợi ý học phần có giải thích · Chương trình ĐHKHTN - ĐHQG Hà Nội, khóa 2022.'
            : 'Study Notebook · Explainable Course Recommender · HUS - VNU Hanoi, Cohort 2022.'}
        </div>
        <div style={{ marginTop: 4 }}>
          {lang === 'vi'
            ? 'Hồ sơ và bảng điểm VNU được lưu theo tài khoản. Bạn có thể cập nhật hoặc xóa trong Hồ sơ của tôi.'
            : 'Your VNU profile and transcript are saved per account. You can update or remove them in My Profile.'}
        </div>
      </footer>
    </div>
  );
}

export function App() {
  return (
    <ThemeProvider>
      <I18nProvider>
        <AuthProvider>
          <AppContent />
        </AuthProvider>
      </I18nProvider>
    </ThemeProvider>
  );
}

export default App;
