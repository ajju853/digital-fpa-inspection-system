import { describe, expect, it } from 'vitest';
import cssSrc from './styles.css?raw';
import loginCss from './pages/login.css?raw';
import appSrc from './App.tsx?raw';

// Scope G shell guards: sidebar footer fit, drawer focusability,
// topbar/nav truncation, daylight sidebar contrast, Ctrl-K on touch,
// dashboard nowrap on phones, login demo-pill truncation.
const g = cssSrc.slice(cssSrc.indexOf('Scope G — shell fit'));

describe('shell layout (scope G)', () => {
  it('sidebar footer is pinned and the nav scrolls internally', () => {
    expect(g).toContain('.sidebar{overflow:hidden}');
    expect(g).toContain('.sidebar .nav{flex:1 1 auto;min-height:0;overflow-y:auto');
    expect(g).toContain('.sidebar-foot{flex:0 0 auto;margin-top:0}');
    expect(g).toContain('@media(max-height:780px)');
  });

  it('closed drawer leaves the tab order; drawer has a close button', () => {
    expect(g).toContain('.sidebar{visibility:hidden');
    expect(g).toContain('.sidebar.open{visibility:visible');
    expect(appSrc).toContain('nav-close');
    expect(appSrc).toContain('aria-controls="primary-nav"');
    expect(appSrc).toContain("document.body.style.overflow = 'hidden'");
  });

  it('nav labels and user chip truncate with ellipsis, not overflow', () => {
    expect(appSrc).toContain('nav-item-label');
    expect(g).toContain('.nav-item-label{flex:1 1 auto;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}');
    expect(g).toContain('.user-chip{min-width:0;max-width:264px}');
  });

  it('daylight sidebar secondary text/icons stay light on obsidian', () => {
    expect(g).toContain(':root[data-theme="daylight"] .shell .sidebar .brand-sub');
    expect(g).toContain(':root[data-theme="daylight"] .shell .sidebar .nav-item svg{color:#A6ABA6}');
    expect(g).toContain(':root[data-theme="daylight"] .shell .sidebar .quality-card p{color:#B0B5B0}');
  });

  it('Ctrl-K hint hides on tablet/mobile; dashboard nowrap wraps on phones', () => {
    expect(g).toContain('.cmdk-trigger .cmdk-kbd{display:none}');
    expect(g).toContain('.page-head .nowrap{white-space:normal}');
    expect(g).toContain('.shell .dash-segmented{display:flex;width:100%}');
  });

  it('login demo pills wrap instead of truncating; inputs avoid iOS zoom', () => {
    expect(loginCss).toContain('grid-template-columns:repeat(2,minmax(0,1fr))');
    expect(loginCss).not.toContain('.demo-user{border:1px solid rgba(18,20,18,.22);background:#fff;border-radius:999px;\n  padding:8px 9px');
    expect(loginCss).toContain('.login-shell .login-card .input{font-size:16px}');
  });
});
