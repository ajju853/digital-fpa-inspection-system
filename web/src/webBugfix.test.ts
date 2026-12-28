import { describe, expect, it } from 'vitest';
import { auditActionLabel, auditActionTone } from './auditUi';
import { statusTone } from './shopFloor';
import appSrc from './App.tsx?raw';
import cssSrc from './styles.css?raw';
import dashboardSrc from './pages/Dashboard.tsx?raw';
import machinesSrc from './pages/Machines.tsx?raw';
import gradesSrc from './pages/Grades.tsx?raw';
import reportsSrc from './pages/Reports.tsx?raw';
import cmdSrc from './CommandSearch.tsx?raw';
import uiSrc from './ui.tsx?raw';

describe('web bug-fix pass', () => {
  it('dashboard charts render immediately, full window (no animation)', () => {
    // 9 original + 3 stacked daily-bar series (IMP-06) + 3 "Other" stack
    // segments (QA audit 2026-12-28: stacked height must equal Total)
    expect(dashboardSrc.match(/isAnimationActive=\{false\}/g)).toHaveLength(15);
  });
  it('drawer nav below 1024 with hamburger + backdrop + Escape', () => {
    expect(appSrc).toContain('nav-toggle');
    expect(appSrc).toContain('nav-backdrop');
    expect(cssSrc).toContain('@media(max-width:1024px)');
    expect(cssSrc).toContain('transform:translateX(-105%)');
    expect(cssSrc).toContain('.sidebar.open{transform:none}');
  });
  it('topbar: short search placeholder, user chip never truncates', () => {
    expect(cmdSrc).toContain('placeholder="Search…"');
    expect(cmdSrc).not.toContain('Search inspections, machines, pages…</span>');
    expect(cssSrc).toContain('.user-chip b,.user-chip span span{max-width:none}');
  });
  it('machines order Moulding, Assembly, Firewall', () => {
    expect(machinesSrc).toContain("if (s.includes('MOULD')) return 0;");
    expect(machinesSrc).toContain("if (s.includes('ASSEMBL')) return 1;");
    expect(machinesSrc).toContain("if (s.includes('FIREWALL')) return 2;");
    expect(machinesSrc).toContain('areaRank(a.area) - areaRank(b.area)');
  });
  it('audit login-failed is a red pill; placeholder is short', () => {
    expect(auditActionTone('AUTH_LOGIN_FAILED')).toBe('ng');
    expect(auditActionLabel('AUTH_LOGIN_FAILED')).toBe('Auth login failed');
    expect(auditActionTone('INSPECTION_APPROVED')).toBe('tag');
  });
  it('Grade C hero is red, Draft pill is grey/muted', () => {
    expect(gradesSrc).toContain("C: { grad: '#7F1D1D'");
    expect(uiSrc).toContain("DRAFT: { label: 'Draft', cls: 'muted'");
    expect(cssSrc).toContain('.pill-info,.pill-muted,.pill-grad{background:rgba(255,255,255,.07);color:#D8DAD8');
  });
  it('reports grid balanced; TV under-inspection distinct from under-review', () => {
    expect(reportsSrc).toContain('className="reports-grid"');
    expect(statusTone('UNDER_REVIEW')).toBe('warn');
    expect(statusTone('UNDER_INSPECTION')).toBe('info');
  });
});
