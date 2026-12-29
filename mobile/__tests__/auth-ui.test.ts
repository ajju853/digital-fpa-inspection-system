/** Area 1/20 auth UI regression checks (source assertions, repo pattern). */
import * as fs from 'fs';
import * as path from 'path';

const read = (rel: string) => fs.readFileSync(path.join(__dirname, '..', rel), 'utf8');
const login = read('app/login.tsx');
const forgot = read('app/forgot-password.tsx');
const change = read('app/change-password.tsx');
const core = read('src/i18n/fragments/core.ts');

describe('mobile auth UI', () => {
  it('login trims the username and cannot double-submit while busy', () => {
    expect(login).toContain('login(username.trim(), password)');
    expect(login).toContain('if (busy) return;');
  });

  it('forgot/reset validate email format, password max length, busy guard, and clear secrets when done', () => {
    expect(forgot).toContain("t('forgot.emailRequired')");
    expect(core).toContain('Enter the email address on your account.');
    expect(forgot).toContain('next.length > 128');
    expect(forgot.match(/if \(busy\) return;/g)).toHaveLength(2);
    expect(forgot).toContain("setToken(''); setNext(''); setConfirm('');");
  });

  it('change-password re-signs-in instead of refreshing a revoked session', () => {
    expect(change).toContain('await login(user.username, next)');
    expect(change).not.toContain('refreshUser');
    // Backend answers wrong-current with 422, not 401/403.
    expect(change).toContain('e?.status === 422');
    expect(change).toContain('if (busy) return;');
  });

  it('no duplicate in-screen headings on forgot/change (header carries the title)', () => {
    expect(change).not.toMatch(/fontSize: 2[0-9][^}]*\}\}>\s*Change password/);
    expect(forgot).toContain("step === 'done'");
  });
});
