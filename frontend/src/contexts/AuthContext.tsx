import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { authApi } from '../api/auth';
import { setCsrfToken } from '../api/client';
import type { AccountPrincipal } from '../api/types';

interface AuthContextValue {
  loading: boolean;
  authenticated: boolean;
  account: AccountPrincipal | null;
  portalName: string | null;
  setPortalName: (name: string | null) => void;
  refreshSession: () => Promise<void>;
  loginVnu: (username: string, password: string) => Promise<{ warning?: string | null }>;
  loginAdmin: (identifier: string, password: string) => Promise<void>;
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

  const loginVnu = useCallback(
    async (username: string, password: string) => {
      const res = await authApi.loginVnu({ username: username.trim(), password });
      await refreshSession();
      return { warning: res.warning };
    },
    [refreshSession],
  );

  const loginAdmin = useCallback(
    async (identifier: string, password: string) => {
      const trimmed = identifier.trim();
      const payload = trimmed.includes('@')
        ? { email: trimmed, password }
        : { username: trimmed, password };
      await authApi.loginAdmin(payload);
      await refreshSession();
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
        loginVnu,
        loginAdmin,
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
