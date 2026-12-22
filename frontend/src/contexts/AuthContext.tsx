import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { authApi } from '../api/auth';
import { ApiError, setCsrfToken } from '../api/client';
import type { AccountPrincipal } from '../api/types';

interface AuthContextValue {
  loading: boolean;
  authenticated: boolean;
  account: AccountPrincipal | null;
  portalName: string | null;
  setPortalName: (name: string | null) => void;
  refreshSession: () => Promise<void>;
  signIn: (username: string, password: string) => Promise<{ warning?: string | null }>;
  logout: () => Promise<void>;
  changePassword: (currentPassword: string, newPassword: string) => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [loading, setLoading] = useState(true);
  const [authenticated, setAuthenticated] = useState(false);
  const [account, setAccount] = useState<AccountPrincipal | null>(null);
  const [portalName, setPortalName] = useState<string | null>(null);

  const refreshSession = useCallback(async () => {
    try {
      const data = await authApi.getSession();
      if (data.authenticated && data.account) {
        setCsrfToken(data.csrf_token ?? null);
        setAuthenticated(true);
        setAccount(data.account);
      } else {
        setCsrfToken(null);
        setAuthenticated(false);
        setAccount(null);
        setPortalName(null);
      }
    } catch {
      setCsrfToken(null);
      setAuthenticated(false);
      setAccount(null);
      setPortalName(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshSession();
  }, [refreshSession]);

  const signIn = useCallback(
    async (username: string, password: string) => {
      const res = await authApi.signIn({ username: username.trim(), password });
      // This UI has no second-factor step; say so instead of silently staying signed out.
      if (res.requires_2fa) throw new ApiError(403, 'totp_required');
      await refreshSession();
      return { warning: res.warning };
    },
    [refreshSession],
  );

  const logout = useCallback(async () => {
    try {
      await authApi.logout();
    } finally {
      setCsrfToken(null);
      setAuthenticated(false);
      setAccount(null);
      setPortalName(null);
    }
  }, []);

  const changePassword = useCallback(
    async (currentPassword: string, newPassword: string) => {
      await authApi.changePassword({
        current_password: currentPassword,
        new_password: newPassword,
      });
      await refreshSession();
    },
    [refreshSession],
  );

  return (
    <AuthContext.Provider
      value={{
        loading,
        authenticated,
        account,
        portalName,
        setPortalName,
        refreshSession,
        signIn,
        logout,
        changePassword,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used within AuthProvider');
  return ctx;
}
