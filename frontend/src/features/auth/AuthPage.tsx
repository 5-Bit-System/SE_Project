import React, { useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Eye,
  EyeOff,
  GraduationCap,
  KeyRound,
  Lock,
  ShieldCheck,
} from 'lucide-react';
import { ApiError } from '../../api/client';
import { useAuth } from '../../contexts/AuthContext';
import { useI18n } from '../../contexts/I18nContext';

function formatAuthError(err: unknown, lang: 'vi' | 'en'): string {
  if (err instanceof ApiError) {
    const map: Record<string, { vi: string; en: string }> = {
      identity_unverified: {
        vi: 'Sai tài khoản hoặc mật khẩu cổng đào tạo VNU.',
        en: 'Invalid VNU portal credentials.',
      },
      invalid_credentials: {
        vi: 'Sai tên đăng nhập hoặc mật khẩu.',
        en: 'Invalid username or password.',
      },
      origin_rejected: {
        vi: 'Yêu cầu chưa được cấp phép từ tên miền hiện tại.',
        en: 'Request origin is not permitted.',
      },
      timeout: {
        vi: 'Kết nối tới cổng đào tạo VNU quá thời gian chờ. Vui lòng thử lại.',
        en: 'VNU portal timed out. Please try again.',
      },
      rate_limited: {
        vi: 'Thử đăng nhập quá nhiều lần. Vui lòng đợi ít phút.',
        en: 'Too many login attempts. Please wait a few minutes.',
      },
    };
    const known = map[err.detail];
    if (known) return known[lang];
    return `${err.detail} (HTTP ${err.status})`;
  }
  return lang === 'vi'
    ? 'Không thể kết nối tới máy chủ xác thực. Vui lòng thử lại sau.'
    : 'Unable to reach authentication server. Please try again.';
}

function LoginStudyScene() {
  return (
    <div className="login-study-scene" aria-hidden="true">
      <svg
        className="login-scene-network"
        viewBox="0 0 1600 1000"
        preserveAspectRatio="xMidYMid slice"
        fill="none"
      >
        <g className="login-course-map">
          <path d="M-40 440H180Q210 440 210 410V250Q210 220 240 220H680Q710 220 710 190V-20M210 440H500Q530 440 530 470V720Q530 750 560 750H900Q930 750 930 720V570Q930 540 960 540H1660M710 220H1160Q1190 220 1190 250V350Q1190 380 1220 380H1660M530 750V1060" />
          <path
            d="M-40 440H180Q210 440 210 410V250Q210 220 240 220H680Q710 220 710 190V-20"
            className="login-map-pulse"
            pathLength={1}
          />
          <path
            d="M210 440H500Q530 440 530 470V720Q530 750 560 750H900Q930 750 930 720V570Q930 540 960 540H1660"
            className="login-map-pulse login-map-pulse-two"
            pathLength={1}
          />
          <rect x="185" y="415" width="50" height="50" rx="12" className="login-map-node" />
          <path d="m199 440 8 8 15-18" />
          <rect x="685" y="195" width="50" height="50" rx="12" className="login-map-node" />
          <path d="M698 220h24m-12-12v24" />
          <rect x="505" y="725" width="50" height="50" rx="12" className="login-map-node" />
          <path d="m518 755 8-12 8 6 9-11" />
          <circle cx="1190" cy="290" r="5" className="login-map-dot" />
          <circle cx="930" cy="630" r="5" className="login-map-dot" />
        </g>
      </svg>

      <svg className="login-bg-note login-note-one" viewBox="0 0 150 165" fill="none">
        <rect x="5" y="8" width="136" height="148" rx="9" className="login-paper" />
        <path d="M5 36h136M34 36v120" className="login-paper-rule" />
        <rect x="22" y="3" width="38" height="13" rx="3" className="login-paper-tape" />
        <g className="login-paper-ink">
          <path d="M48 57h65M48 76h53M48 95h62M48 114h44M48 133h57" />
          <path d="m17 57 4 4 6-8m-10 23 4 4 6-8m-10 23 4 4 6-8" />
        </g>
      </svg>

      <svg className="login-bg-note login-note-two" viewBox="0 0 126 140" fill="none">
        <path
          d="M13 5h82l26 26v95a8 8 0 0 1-8 8H13a8 8 0 0 1-8-8V13a8 8 0 0 1 8-8Z"
          className="login-paper"
        />
        <path d="M95 5v20a6 6 0 0 0 6 6h20" className="login-paper-fold" />
        <g className="login-paper-ink">
          <path d="M25 102V49m0 53h76M34 87l16-12 16 5 26-28" />
          <circle cx="50" cy="75" r="3" />
          <circle cx="66" cy="80" r="3" />
          <path d="M27 118h40" />
        </g>
      </svg>

      <svg className="login-bg-books" viewBox="0 0 360 180" fill="none">
        <g strokeLinejoin="round">
          <path d="M26 134h140v22H26a11 11 0 0 1 0-22Z" className="login-book-cover" />
          <path d="M32 139h134v12H32a6 6 0 0 1 0-12Z" className="login-book-pages" />
          <path d="M40 113h141v21H40a10.5 10.5 0 0 1 0-21Z" className="login-book-cover-light" />
          <path d="M45 118h136v11H45a5.5 5.5 0 0 1 0-11Z" className="login-book-pages" />
          <path d="M136 117v25l7-5 7 5v-25" className="login-bookmark" />
          <path
            d="M140 34h88q10 0 10 9v77q-9-6-21-6h-77ZM336 34h-88q-10 0-10 9v77q9-6 21-6h77Z"
            className="login-book-cover"
          />
          <path
            d="M144 29h84q10 0 10 9v77q-9-6-21-6h-73ZM332 29h-84q-10 0-10 9v77q9-6 21-6h73Z"
            className="login-paper"
          />
          <path
            d="M238 39v68M155 46h58M155 62h50M155 78h58M260 46h55M260 62h47M260 78h55"
            className="login-paper-rule"
          />
          <path d="m300 143 34-14 3 7-34 14-14 1Z" className="login-pencil" />
        </g>
      </svg>
    </div>
  );
}

export function AuthPage() {
  const { account, authenticated, loginVnu, loginAdmin, changePassword } = useAuth();
  const { lang, t } = useI18n();

  const [mode, setMode] = useState<'student' | 'admin'>('student');
  const [identifier, setIdentifier] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [warning, setWarning] = useState<string | null>(null);

  const [currentPwd, setCurrentPwd] = useState('');
  const [newPwd, setNewPwd] = useState('');
  const [confirmPwd, setConfirmPwd] = useState('');

  if (authenticated && account?.must_change_password) {
    const onChangePassword = async (e: React.FormEvent) => {
      e.preventDefault();
      setError(null);
      if (newPwd !== confirmPwd) {
        setError(lang === 'vi' ? 'Mật khẩu xác nhận không khớp.' : 'Passwords do not match.');
        return;
      }
      setBusy(true);
      try {
        await changePassword(currentPwd, newPwd);
      } catch (err) {
        setError(formatAuthError(err, lang));
      } finally {
        setBusy(false);
      }
    };

    return (
      <>
        <LoginStudyScene />
        <main className="container panel-enter" style={{ maxWidth: 460, paddingTop: 56, paddingBottom: 56 }}>
          <div className="card stack">
            <div className="row">
              <KeyRound size={20} color="var(--primary)" />
              <h2 className="card-title">{t('mustChangePasswordTitle')}</h2>
            </div>
            {error && (
              <div className="alert alert-danger" role="alert">
                <AlertCircle size={16} />
                <span>{error}</span>
              </div>
            )}
            <form className="stack" onSubmit={onChangePassword}>
              <div className="field">
                <label htmlFor="pwd-current">{t('currentPassword')}</label>
                <input
                  id="pwd-current"
                  type="password"
                  className="input"
                  value={currentPwd}
                  onChange={(e) => setCurrentPwd(e.target.value)}
                  required
                />
              </div>
              <div className="field">
                <label htmlFor="pwd-new">{t('newPassword')}</label>
                <input
                  id="pwd-new"
                  type="password"
                  className="input"
                  value={newPwd}
                  onChange={(e) => setNewPwd(e.target.value)}
                  required
                  minLength={8}
                />
              </div>
              <div className="field">
                <label htmlFor="pwd-confirm">{t('confirmPassword')}</label>
                <input
                  id="pwd-confirm"
                  type="password"
                  className="input"
                  value={confirmPwd}
                  onChange={(e) => setConfirmPwd(e.target.value)}
                  required
                  minLength={8}
                />
              </div>
              <button type="submit" className="btn btn-primary" disabled={busy}>
                <Lock size={15} />
                <span>{busy ? t('signingIn') : t('updatePassword')}</span>
              </button>
            </form>
          </div>
        </main>
      </>
    );
  }

  const onSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setWarning(null);
    setBusy(true);
    try {
      if (mode === 'student') {
        const res = await loginVnu(identifier, password);
        if (res.warning) setWarning(res.warning);
      } else {
        await loginAdmin(identifier, password);
      }
    } catch (err) {
      setError(formatAuthError(err, lang));
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <LoginStudyScene />
      <main className="container auth-layout panel-enter">
        <section className="stack auth-hero-section">
          <div>
            <span className="badge badge-primary">
              {lang === 'vi' ? 'ĐHKHTN · ĐHQG Hà Nội' : 'HUS · VNU Hanoi'}
            </span>
            <h2 className="auth-hero-title">
              {lang === 'vi'
                ? 'Kế hoạch học tập cá nhân hóa theo chuẩn CTĐT'
                : 'Personalized Academic Planning & Course Advisor'}
            </h2>
            <p className="muted" style={{ margin: 0, maxWidth: 540 }}>
              {lang === 'vi'
                ? 'Đăng nhập bằng tài khoản Cổng đào tạo ĐHQGHN để đồng bộ bảng điểm chính thức, theo dõi tiến độ tín chỉ, kiểm tra điều kiện tiên quyết và nhận gợi ý học phần có giải thích.'
                : 'Sign in with your VNU training portal account to sync your official transcript, track credit progress, check prerequisites, and receive explainable course recommendations.'}
            </p>
          </div>

          <div className="auth-preview-card">
            <div className="auth-preview-row">
              <div>
                <strong>{lang === 'vi' ? 'Bảng điểm & GPA' : 'Transcript & GPA'}</strong>
                <div className="muted" style={{ fontSize: 12 }}>
                  {lang === 'vi'
                    ? 'Thống kê điểm hệ 10 / hệ 4 qua từng học kỳ'
                    : 'Scale 10 & Scale 4 trends across semesters'}
                </div>
              </div>
              <span className="badge badge-neutral">VNU</span>
            </div>
            <div className="auth-preview-row">
              <div>
                <strong>{lang === 'vi' ? 'Điều kiện tiên quyết' : 'Prerequisite Rules'}</strong>
                <div className="muted" style={{ fontSize: 12 }}>
                  {lang === 'vi'
                    ? 'Lọc môn đủ điều kiện học tiếp theo đúng CTĐT'
                    : 'Filter eligible courses against official catalog'}
                </div>
              </div>
              <span className="badge badge-success">
                <CheckCircle2 size={12} /> CTĐT
              </span>
            </div>
            <div className="auth-preview-row">
              <div>
                <strong>{lang === 'vi' ? 'Gợi ý & Trợ lý HUS' : 'Advisor & HUS RAG'}</strong>
                <div className="muted" style={{ fontSize: 12 }}>
                  {lang === 'vi'
                    ? 'Xếp hạng tổ hợp môn tối ưu và tra cứu QĐ PDF gốc'
                    : 'Optimal semester bundles & cited HUS curriculum Q&A'}
                </div>
              </div>
              <span className="badge badge-primary">AI</span>
            </div>
          </div>
        </section>

        <section className="card stack auth-form-card">
          <div>
            <h2 className="card-title" style={{ fontSize: 21 }}>
              {t('loginTitle')}
            </h2>
            <p className="card-subtitle">{t('loginSubtitle')}</p>
          </div>

          <div className="subtabs">
            <button
              type="button"
              className={`subtab-btn ${mode === 'student' ? 'active' : ''}`}
              onClick={() => {
                setMode('student');
                setError(null);
              }}
            >
              <GraduationCap size={14} style={{ marginRight: 6, verticalAlign: 'text-bottom' }} />
              {t('studentTab')}
            </button>
            <button
              type="button"
              className={`subtab-btn ${mode === 'admin' ? 'active' : ''}`}
              onClick={() => {
                setMode('admin');
                setError(null);
              }}
            >
              <ShieldCheck size={14} style={{ marginRight: 6, verticalAlign: 'text-bottom' }} />
              {t('adminTab')}
            </button>
          </div>

          {error && (
            <div className="alert alert-danger" role="alert">
              <span className="row" style={{ gap: 8 }}>
                <AlertCircle size={16} />
                <span>{error}</span>
              </span>
            </div>
          )}
          {warning && (
            <div className="alert alert-warning" role="status">
              <span>{warning}</span>
            </div>
          )}

          <form className="stack" onSubmit={onSubmit}>
            <div className="field">
              <label htmlFor="auth-identifier">
                {mode === 'student' ? t('studentCodeLabel') : t('adminUserLabel')}
              </label>
              <input
                id="auth-identifier"
                type="text"
                className="input"
                autoComplete="username"
                value={identifier}
                onChange={(e) => setIdentifier(e.target.value)}
                placeholder={mode === 'student' ? '2300xxxx' : 'admin'}
                required
              />
            </div>

            <div className="field">
              <label htmlFor="auth-password">{t('passwordLabel')}</label>
              <div style={{ position: 'relative' }}>
                <input
                  id="auth-password"
                  type={showPassword ? 'text' : 'password'}
                  className="input"
                  style={{ paddingRight: 40 }}
                  autoComplete="current-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                />
                <button
                  type="button"
                  className="btn-ghost"
                  onClick={() => setShowPassword((v) => !v)}
                  aria-label={showPassword ? 'Hide password' : 'Show password'}
                  style={{
                    position: 'absolute',
                    right: 6,
                    top: '50%',
                    transform: 'translateY(-50%)',
                    minWidth: 38,
                    minHeight: 38,
                    border: 0,
                    padding: 6,
                    cursor: 'pointer',
                    color: 'var(--text-muted)',
                  }}
                >
                  {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
                </button>
              </div>
            </div>

            <button type="submit" className="btn btn-primary" disabled={busy}>
              <Lock size={15} />
              <span>
                {busy
                  ? t('signingIn')
                  : mode === 'student'
                    ? t('signInVnu')
                    : t('signInAdmin')}
              </span>
            </button>
          </form>
        </section>
      </main>
    </>
  );
}
