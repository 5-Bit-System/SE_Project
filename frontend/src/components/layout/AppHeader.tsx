import React from 'react';
import { BookOpen, LogOut, Moon, Shield, Sun, User } from 'lucide-react';
import { useAuth } from '../../contexts/AuthContext';
import { useI18n } from '../../contexts/I18nContext';
import { useTheme } from '../../contexts/ThemeContext';

export function AppHeader() {
  const { authenticated, account, portalName, logout } = useAuth();
  const { theme, setTheme } = useTheme();
  const { lang, setLang, t } = useI18n();

  const displayName =
    portalName ||
    account?.display_name ||
    account?.vnu_subject ||
    account?.username ||
    account?.email ||
    (account?.role === 'admin'
      ? lang === 'vi'
        ? 'Quản trị viên'
        : 'Admin'
      : lang === 'vi'
        ? 'Sinh viên'
        : 'Student');

  return (
    <header className="app-header">
      <div className="header-inner">
        <div className="brand-group">
          <div className="brand-mark" aria-hidden="true">
            <BookOpen size={20} />
          </div>
          <div>
            <span className="brand-eyebrow">{t('brandEyebrow')}</span>
            <h1 className="brand-title">{t('brandTitle')}</h1>
          </div>
        </div>

        <div className="header-controls">
          {authenticated && account && (
            <div className="row" style={{ gap: 8 }}>
              <span className="badge badge-neutral">
                {account.role === 'admin' ? <Shield size={13} /> : <User size={13} />}
                <span>{displayName}</span>
              </span>
              <button type="button" className="btn btn-sm" onClick={() => void logout()}>
                <LogOut size={14} />
                <span>{t('logout')}</span>
              </button>
            </div>
          )}

          <div className="segmented" role="group" aria-label={t('language')}>
            <button
              type="button"
              className={lang === 'vi' ? 'active' : ''}
              onClick={() => setLang('vi')}
              aria-pressed={lang === 'vi'}
            >
              VI
            </button>
            <button
              type="button"
              className={lang === 'en' ? 'active' : ''}
              onClick={() => setLang('en')}
              aria-pressed={lang === 'en'}
            >
              EN
            </button>
          </div>

          <div className="segmented" role="group" aria-label={t('appearance')}>
            <button
              type="button"
              className={theme === 'light' ? 'active' : ''}
              onClick={() => setTheme('light')}
              aria-pressed={theme === 'light'}
            >
              <Sun size={13} />
              <span>{t('light')}</span>
            </button>
            <button
              type="button"
              className={theme === 'dark' ? 'active' : ''}
              onClick={() => setTheme('dark')}
              aria-pressed={theme === 'dark'}
            >
              <Moon size={13} />
              <span>{t('dark')}</span>
            </button>
          </div>
        </div>
      </div>
    </header>
  );
}
