import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { api, hasStoredRefreshToken, logoutSession, restoreSession, setSessionExpiredHandler, tokenStore } from './api';
import type { TokenResponse, User } from './types';

interface AuthCtx {
  user: User | null;
  login: (username: string, password: string) => Promise<User>;
  logout: () => Promise<void>;
  refreshMe: () => Promise<void>;
  changePassword: (current: string, next: string) => Promise<void>;
  forgotPassword: (email: string) => Promise<void>;
  resetPassword: (token: string, next: string) => Promise<void>;
}
const Ctx = createContext<AuthCtx>({
  user: null, login: async () => { throw new Error('no provider'); }, logout: async () => {},
  refreshMe: async () => {}, changePassword: async () => {}, forgotPassword: async () => {},
  resetPassword: async () => {},
});
export const useAuth = () => useContext(Ctx);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(() => (tokenStore.access ? tokenStore.user : null));
  // DEF-008: after F5 the access token is gone but a tab-scoped refresh
  // token may restore the session. Hold routing (spinner) until that
  // settles, otherwise Guard would bounce a valid session to /login and
  // lose the current route. No stored token -> no spinner, straight in.
  const [restoring, setRestoring] = useState(
    () => !tokenStore.access && hasStoredRefreshToken());
  useEffect(() => {
    if (!restoring) return;
    let cancelled = false;
    void restoreSession().then((ok) => {
      if (cancelled) return;
      if (ok) setUser(tokenStore.user);
      setRestoring(false);
    });
    return () => { cancelled = true; };
    // Run once on mount; `restoring` only seeds the initial state.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => { setSessionExpiredHandler(() => setUser(null)); }, []);

  const refreshMe = useCallback(async () => {
    if (!tokenStore.access) return;
    try {
      const me = await api<User>('/auth/me');
      tokenStore.saveUser(me); setUser(me);
    } catch { /* session expiry handled by api layer */ }
  }, []);

  useEffect(() => { void refreshMe(); }, [refreshMe]);

  const login = useCallback(async (username: string, password: string) => {
    const tokens = await api<TokenResponse>('/auth/login', { method: 'POST', body: { username, password }, retry: false });
    tokenStore.save(tokens); setUser(tokens.user);
    return tokens.user;
  }, []);

  const logout = useCallback(async () => {
    await logoutSession(); // revokes refresh family server-side, always clears local tokens
    setUser(null);
  }, []);

  const changePassword = useCallback(async (current: string, next: string) => {
    await api('/auth/change-password', { method: 'POST', body: { current_password: current, new_password: next }, retry: false });
    // Server revokes every session on password change — sign in afresh.
    await logoutSession().catch(() => {});
    setUser(null);
  }, []);

  const forgotPassword = useCallback(async (email: string) => {
    await api('/auth/forgot-password', { method: 'POST', body: { email }, retry: false });
  }, []);

  const resetPassword = useCallback(async (token: string, next: string) => {
    await api('/auth/reset-password', { method: 'POST', body: { token, new_password: next }, retry: false });
  }, []);

  const value = useMemo(() => ({ user, login, logout, refreshMe, changePassword, forgotPassword, resetPassword }),
    [user, login, logout, refreshMe, changePassword, forgotPassword, resetPassword]);
  if (restoring) {
    return <div className="center-load"><span className="spinner" />Restoring session…</div>;
  }
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
