import { describe, expect, it } from 'vitest';
import loginSrc from './pages/Login.tsx?raw';
import uiSrc from './ui.tsx?raw';
import cssSrc from './styles.css?raw';

/** Area 1/20 auth UI regression checks (source assertions, repo pattern). */
describe('web auth UI', () => {
  it('mode switches preserve the success notice instead of wiping it', () => {
    expect(loginSrc).toContain('const switchMode = (m: Mode, notice?: string)');
    expect(loginSrc).toContain("switchMode('login', 'Password changed.");
    expect(loginSrc).toContain("switchMode('reset', 'If an account exists");
    // Only switchMode + the login submit's clear may set the notice.
    expect(loginSrc.match(/setNotice\(/g)).toHaveLength(2);
  });

  it('reset mode does not show a "different from current" rule it cannot check', () => {
    expect(loginSrc).toContain('current === undefined ? []');
    expect(loginSrc).toContain('PASSWORD_MIN_LENGTH = 12');
  });

  it('forgot-password validates email format and reset drops the spent token from the URL', () => {
    expect(loginSrc).toContain('Enter a valid account email.');
    expect(loginSrc).toContain('setParams({}, { replace: true })');
  });

  it('busy submit buttons keep a text label and aria-busy', () => {
    for (const label of ['Signing in…', 'Changing password…', 'Sending reset token…', 'Resetting password…']) {
      expect(loginSrc).toContain(label);
    }
    expect(loginSrc.match(/aria-busy=\{busy\}/g)).toHaveLength(4);
  });

  it('password eye is keyboard reachable with a 40px target; text links are 44px', () => {
    const field = uiSrc.slice(uiSrc.indexOf('export function PasswordField'));
    expect(field.slice(0, 900)).not.toContain('tabIndex={-1}');
    expect(cssSrc).toContain('.password-eye{position:absolute;right:3px');
    expect(cssSrc).toContain('width:40px;height:40px');
    expect(loginSrc).toContain('style={{ minHeight: 44 }}');
  });
});
