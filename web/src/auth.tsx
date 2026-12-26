import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { api, setSessionExpiredHandler, tokenStore } from './api';
import type { TokenResponse, User } from './types';

interface AuthCtx {
  user: User | null;
  login: (username: string, password: string) => Promise<User>;
  logout: () => Promise<void>;
  refreshMe: () => Promise<void>;
}
const Ctx = createContext<AuthCtx>({ user: null, login: async () => { throw new Error('no provider'); }, logout: async () => {}, refreshMe: async () => {} });
export const useAuth = () => useContext(Ctx);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(() => (tokenStore.access ? tokenStore.user : null));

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
    try { await api('/auth/logout', { method: 'POST', body: {}, retry: false }); } catch { /* local logout regardless */ }
    tokenStore.clear(); setUser(null);
  }, []);

  const value = useMemo(() => ({ user, login, logout, refreshMe }), [user, login, logout, refreshMe]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
