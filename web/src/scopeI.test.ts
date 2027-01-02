import { describe, expect, it } from 'vitest';
import cssSrc from './styles.css?raw';
import dashCss from './pages/dashboard.css?raw';
import loginCss from './pages/login.css?raw';
import appSrc from './App.tsx?raw';
import cmdkSrc from './CommandSearch.tsx?raw';
import notifSrc from './pages/Notifications.tsx?raw';
import templatesSrc from './pages/Templates.tsx?raw';

// Scope I guards: sticky table actions/scroll hint <=1024, coarse
// tap targets >=40, drawer + cmdk focus trap/return, skip link /
// route focus / document title, QI KPI clip at 390, templates
// toolbar wrap, login CTA fold, dashboard range pills,
// notifications pager hidden when empty.
const lf = (s: string) => s.replace(/\r\n/g, '\n');
const i = lf(cssSrc).slice(lf(cssSrc).indexOf('Scope I — a11y/responsive sweep'));

describe('scope I web fixes', () => {
  it('table action column sticks and scroll shadows hint <=1024', () => {
    expect(i).toContain('@media(max-width:1024px)');
    expect(i).toContain('table:has(tbody td:last-child :is(button,a)) tbody td:last-child');
    expect(i).toContain('position:sticky;right:0');
    expect(i).toContain('background-attachment:local,local,scroll,scroll');
  });

  it('coarse-pointer tap targets are at least 40px', () => {
    expect(i).toContain('@media(pointer:coarse)');
    expect(i).toContain('.btn,.btn-sm,.chip,.tab,.menu-item,.cmdk-item,.nav-item,');
    expect(i).toContain('min-height:40px');
    expect(i).toContain('.icon-btn{min-width:40px;min-height:40px}');
    expect(i).toContain('.switch{width:48px;height:40px}');
  });

  it('drawer traps Tab, lands on close, returns focus to hamburger', () => {
    expect(lf(appSrc)).toContain("drawer?.querySelector<HTMLElement>('.nav-close')?.focus()");
    expect(lf(appSrc)).toContain("if (e.key !== 'Tab') return;");
    expect(lf(appSrc)).toContain('else if (!drawer?.contains(document.activeElement))');
    expect(lf(appSrc)).toContain('onClick={() => { setNavOpen(false); navToggleRef.current?.focus(); }}');
  });

  it('cmdk traps Tab and returns focus on close, not on navigate', () => {
    expect(lf(cmdkSrc)).toContain('onKeyDown={onDialogKey}');
    expect(lf(cmdkSrc)).toContain('returnFocusRef.current = prev && prev !== document.body ? prev : triggerRef.current');
    expect(lf(cmdkSrc)).toContain('close(false)');
    expect(lf(cmdkSrc)).toContain('aria-haspopup="dialog" aria-expanded={open}');
  });

  it('skip link, route focus and per-route document title', () => {
    expect(lf(appSrc)).toContain('className="skip-link" href="#main-content"');
    expect(lf(appSrc)).toContain('<main id="main-content" ref={mainRef} tabIndex={-1}');
    expect(lf(appSrc)).toContain("mainRef.current?.focus({ preventScroll: true })");
    expect(lf(appSrc)).toContain('document.title = page ? `${page} · Digital FPA`');
    expect(i).toContain('.skip-link:focus{top:12px');
  });

  it('QI KPI grid is one wrapping column at phone width (no clip)', () => {
    expect(i).toContain('@media(max-width:560px){\n  .kpi-grid{grid-template-columns:minmax(0,1fr)}');
    expect(i).toContain('.kpi-label,.kpi-value,.kpi-sub{white-space:normal');
  });

  it('templates toolbar wraps: chips/status own row on phones', () => {
    expect(lf(templatesSrc)).toContain('className="toolbar templates-toolbar"');
    expect(lf(templatesSrc)).toContain('className="templates-status"');
    expect(i).toContain('.templates-toolbar .chip-row{flex:1 1 100%}');
    expect(i).toContain('.templates-toolbar .templates-status{margin-left:0!important}');
  });

  it('login CTA fold: compact hero on phones, decorative copy hidden', () => {
    expect(lf(loginCss)).toContain('Scope I — login CTA above the fold');
    expect(lf(loginCss)).toContain('.login-shell .login-hero p,.login-shell .hero-points{display:none}');
    expect(lf(loginCss)).toContain('.login-shell .login-hero{padding:18px 20px 4px}');
  });

  it('login icons never overlap text: FIX-C field fallback excludes .input', () => {
    // Regression 2027-01-02: `.field input:not([type=...])...` in
    // styles.css out-specified login.css and reset padding-left
    // 40px -> 12px, so profile/lock icons sat on the text.
    expect(lf(cssSrc)).toContain('.field input:not(.input):not([type="checkbox"])');
    expect(lf(cssSrc)).not.toContain('.field input:not([type="checkbox"])');
    expect(lf(loginCss)).toContain(
      '.login-shell .input-icon-wrap .input,.login-shell .login-card .password-wrap .input{padding-left:40px}');
  });

  it('dashboard range pills full-width row, 40px tall', () => {
    expect(lf(dashCss)).toContain('.shell .dash-segmented{display:flex;width:100%}');
    expect(lf(dashCss)).toContain('.shell .dash-segmented button{flex:1 1 0;min-width:0;min-height:40px;');
  });

  it('notifications pager hidden when empty, kept on later pages', () => {
    expect(lf(notifSrc)).toContain('{(rows.length > 0 || cursors.length > 1) && (');
  });
});
