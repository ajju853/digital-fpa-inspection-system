import { describe, expect, it } from 'vitest';
import { QueryClient } from '@tanstack/react-query';
import authSrc from './auth.tsx?raw';
import mainSrc from './main.tsx?raw';

/**
 * P1 regression: cross-user React Query cache leak on shared PCs.
 * Query keys are not user-scoped and the cache outlives a session
 * (staleTime/gcTime in main.tsx), so logout, change-password,
 * session-expired and login must all drop the cache — otherwise the
 * next user is served the previous user's data. No DOM harness in
 * this repo, so wiring is asserted on source (repo pattern) and the
 * clear mechanism itself is exercised on a real QueryClient.
 */
const slice = (from: string, to: string) =>
  authSrc.slice(authSrc.indexOf(from), authSrc.indexOf(to));

describe('web auth query-cache clearing', () => {
  it('AuthProvider can reach the client: it renders inside QueryClientProvider', () => {
    expect(authSrc).toContain("import { useQueryClient } from '@tanstack/react-query';");
    expect(authSrc).toContain('const queryClient = useQueryClient();');
    expect(mainSrc.indexOf('<QueryClientProvider')).toBeLessThan(mainSrc.indexOf('<AuthProvider>'));
  });

  it('logout clears the cache', () => {
    expect(slice('const logout', 'const changePassword')).toContain('queryClient.clear();');
  });

  it('change-password success clears the cache', () => {
    expect(slice('const changePassword', 'const forgotPassword')).toContain('queryClient.clear();');
  });

  it('session-expired clears the cache', () => {
    expect(slice('setSessionExpiredHandler', 'const refreshMe')).toContain('queryClient.clear();');
  });

  it('login clears any previous user cache before the new session renders', () => {
    const login = slice('const login', 'const logout');
    expect(login).toContain('queryClient.clear();');
    expect(login.indexOf('queryClient.clear();')).toBeLessThan(login.indexOf('setUser(tokens.user)'));
  });

  it('clear() empties seeded user data under the unscoped keys', () => {
    const qc = new QueryClient({
      defaultOptions: { queries: { staleTime: 20_000, gcTime: 5 * 60_000 } },
    });
    for (const key of [['inspections'], ['dashboard'], ['users'], ['notifications']]) {
      qc.setQueryData(key, [{ secret: 'previous-user' }]);
    }
    expect(qc.getQueryCache().getAll()).toHaveLength(4);
    qc.clear();
    expect(qc.getQueryCache().getAll()).toHaveLength(0);
    expect(qc.getQueryData(['inspections'])).toBeUndefined();
    expect(qc.getQueryData(['users'])).toBeUndefined();
  });
});
