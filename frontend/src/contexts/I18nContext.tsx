import React, { createContext, useContext, useEffect, useState } from 'react';

export type Language = 'vi' | 'en';

const DICTIONARY: Record<Language, Record<string, string>> = {
  vi: {
    brandEyebrow: 'ĐHKHTN · ĐHQG Hà Nội',
    brandTitle: 'Sổ học tập',
    language: 'Ngôn ngữ',
    appearance: 'Giao diện',
    light: 'Sáng',
    dark: 'Tối',
    logout: 'Đăng xuất',
    loadingSession: 'Đang khôi phục phiên đăng nhập…',
    loginTitle: 'Đăng nhập Sổ học tập',
    loginSubtitle: 'Kết nối tài khoản đào tạo ĐHQGHN hoặc đăng nhập quản trị viên',
    studentTab: 'Sinh viên ĐHQGHN (VNU)',
    adminTab: 'Quản trị viên',
    studentCodeLabel: 'Mã sinh viên / Tài khoản cổng đào tạo',
    adminUserLabel: 'Tên đăng nhập hoặc Email',
    passwordLabel: 'Mật khẩu',
    signInVnu: 'Đăng nhập bằng cổng ĐHQGHN',
    signInAdmin: 'Đăng nhập quản trị',
    signingIn: 'Đang xác thực…',
    mustChangePasswordTitle: 'Cần đổi mật khẩu trước khi tiếp tục',
    currentPassword: 'Mật khẩu hiện tại',
    newPassword: 'Mật khẩu mới',
    confirmPassword: 'Xác nhận mật khẩu mới',
    updatePassword: 'Cập nhật mật khẩu',
    tabDashboard: 'Dashboard',
    tabDashboardSub: 'Tổng quan học tập',
    tabProfile: 'Hồ sơ của tôi',
    tabProfileSub: 'Tài khoản & bảng điểm VNU',
    tabGpa: 'Lập kế hoạch GPA',
    tabGpaSub: 'Dự tính GPA mục tiêu',
    tabRules: 'Điều kiện học',
    tabRulesSub: 'Môn đủ điều kiện & kế hoạch kỳ',
    tabRecommend: 'Gợi ý kỳ tới',
    tabRecommendSub: 'Chọn môn theo mục tiêu',
    tabLookup: 'Tra cứu thông tin',
    tabLookupSub: 'Trợ lý CTĐT & HUS RAG',
    adminOverview: 'Tổng quan & Sức khỏe',
    adminCurriculum: 'Chương trình & Phiên bản',
    adminCrawler: 'Tài liệu & Duyệt nguồn',
    adminUsers: 'Tài khoản & Phân quyền',
    adminAudit: 'Nhật ký kiểm toán',
    adminAnnouncements: 'Thông báo học vụ',
    refresh: 'Làm mới',
    save: 'Lưu',
    cancel: 'Hủy',
    delete: 'Xóa',
    close: 'Đóng',
    footerMain: 'Sổ học tập · Gợi ý học phần có giải thích · ĐHKHTN - ĐHQG Hà Nội (React + FastAPI tách biệt)',
    backendTarget: 'Backend API',
  },
  en: {
    brandEyebrow: 'HUS · VNU Hanoi',
    brandTitle: 'Study Notebook',
    language: 'Language',
    appearance: 'Theme',
    light: 'Light',
    dark: 'Dark',
    logout: 'Sign out',
    loadingSession: 'Restoring your session…',
    loginTitle: 'Sign in to Study Notebook',
    loginSubtitle: 'Connect with your VNU training portal or sign in as administrator',
    studentTab: 'VNU Student',
    adminTab: 'Administrator',
    studentCodeLabel: 'Student ID / VNU Portal Username',
    adminUserLabel: 'Username or Email',
    passwordLabel: 'Password',
    signInVnu: 'Sign in via VNU Portal',
    signInAdmin: 'Sign in as Admin',
    signingIn: 'Authenticating…',
    mustChangePasswordTitle: 'Password update required',
    currentPassword: 'Current password',
    newPassword: 'New password',
    confirmPassword: 'Confirm new password',
    updatePassword: 'Update password',
    tabDashboard: 'Dashboard',
    tabDashboardSub: 'Academic overview',
    tabProfile: 'My Profile',
    tabProfileSub: 'VNU account & transcript',
    tabGpa: 'GPA Planner',
    tabGpaSub: 'Target GPA & retakes',
    tabRules: 'Eligibility',
    tabRulesSub: 'Eligible courses & semester plan',
    tabRecommend: 'Recommendations',
    tabRecommendSub: 'Personalized next term',
    tabLookup: 'HUS Lookup',
    tabLookupSub: 'Curriculum Q&A & citations',
    adminOverview: 'Overview & Health',
    adminCurriculum: 'Curriculum & Revisions',
    adminCrawler: 'Crawled Documents',
    adminUsers: 'Accounts & Roles',
    adminAudit: 'Audit Logs',
    adminAnnouncements: 'Announcements',
    refresh: 'Refresh',
    save: 'Save',
    cancel: 'Cancel',
    delete: 'Delete',
    close: 'Close',
    footerMain: 'Study Notebook · Explainable Course Recommender · HUS - VNU Hanoi (Separated React + FastAPI)',
    backendTarget: 'Backend API',
  },
};

interface I18nContextValue {
  lang: Language;
  setLang: (lang: Language) => void;
  t: (key: string) => string;
}

const STORAGE_KEY = 'sohoctap_lang';
const I18nContext = createContext<I18nContextValue | null>(null);

function resolveInitialLang(): Language {
  if (typeof window === 'undefined') return 'vi';
  const saved = window.localStorage.getItem(STORAGE_KEY);
  return saved === 'en' ? 'en' : 'vi';
}

export function I18nProvider({ children }: { children: React.ReactNode }) {
  const [lang, setLangState] = useState<Language>(resolveInitialLang);

  useEffect(() => {
    document.documentElement.lang = lang;
    try {
      window.localStorage.setItem(STORAGE_KEY, lang);
    } catch {
      // Ignore storage quota errors
    }
  }, [lang]);

  const setLang = (next: Language) => setLangState(next);
  const t = (key: string) => DICTIONARY[lang][key] ?? DICTIONARY.vi[key] ?? key;

  return <I18nContext.Provider value={{ lang, setLang, t }}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18nContextValue {
  const ctx = useContext(I18nContext);
  if (!ctx) throw new Error('useI18n must be used within I18nProvider');
  return ctx;
}
