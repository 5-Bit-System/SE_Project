import React, { useEffect, useRef } from 'react';
import { API_BASE_URL, getCsrfToken } from '../../api/client';
import { useAuth } from '../../contexts/AuthContext';
import { useI18n } from '../../contexts/I18nContext';

export function BetaFeedback({ admin = false }: { admin?: boolean }) {
  const host = useRef<HTMLDivElement>(null);
  const { lang } = useI18n();
  const { account } = useAuth();
  const session = account?.session_id;
  useEffect(() => {
    if (!session) return;
    let active = true;
    let unmount: (() => void) | undefined;
    const path = API_BASE_URL + '/static/beta-feedback.mjs';
    void import(/* @vite-ignore */ path).then((module) => {
      if (active && host.current) {
        const mount = admin ? module.mountBetaAdmin : module.mountBetaStudent;
        unmount = mount(host.current, { lang, base: API_BASE_URL, csrf: getCsrfToken });
      }
    }).catch(() => {
      if (admin && active && host.current) host.current.textContent =
        lang === 'vi' ? 'Không tải được mục Báo lỗi beta.' : 'Beta feedback could not be loaded.';
    });
    return () => { active = false; unmount?.(); };
  }, [admin, lang, session]);
  return <div ref={host} />;
}
