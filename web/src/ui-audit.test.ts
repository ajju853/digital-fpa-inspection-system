import { describe, expect, it } from 'vitest';
import { NAV, canViewGrades, homePath } from './permissions';
import type { User } from './types';
import appSrc from './App.tsx?raw';
import uiSrc from './ui.tsx?raw';
import cssSrc from './styles.css?raw';
import auditSrc from './pages/Audit.tsx?raw';
import dashboardSrc from './pages/Dashboard.tsx?raw';
import gradesSrc from './pages/Grades.tsx?raw';
import detailSrc from './pages/InspectionDetail.tsx?raw';
import inspectionsSrc from './pages/Inspections.tsx?raw';
import loginSrc from './pages/Login.tsx?raw';
import machinesSrc from './pages/Machines.tsx?raw';
import notificationsSrc from './pages/Notifications.tsx?raw';
import partsSrc from './pages/Parts.tsx?raw';
import reportsSrc from './pages/Reports.tsx?raw';
import reviewQueueSrc from './pages/ReviewQueue.tsx?raw';
import settingsSrc from './pages/Settings.tsx?raw';
import templatesSrc from './pages/Templates.tsx?raw';
import usersSrc from './pages/Users.tsx?raw';
import authSrc from './auth.tsx?raw';
import qrLabelsSrc from './pages/QrLabels.tsx?raw';

// Static-source regression assertions for the web UI audit (no DOM available,
// no new deps). These pin the role guards and a11y properties that are
// otherwise only visible in a browser.
const PAGES: Record<string, string> = {
  'Audit.tsx': auditSrc, 'Dashboard.tsx': dashboardSrc, 'Grades.tsx': gradesSrc,
  'InspectionDetail.tsx': detailSrc, 'Inspections.tsx': inspectionsSrc,
  'Login.tsx': loginSrc, 'Machines.tsx': machinesSrc,
  'Notifications.tsx': notificationsSrc, 'Parts.tsx': partsSrc,
  'Reports.tsx': reportsSrc, 'ReviewQueue.tsx': reviewQueueSrc,
  'Settings.tsx': settingsSrc, 'Templates.tsx': templatesSrc, 'Users.tsx': usersSrc,
  'QrLabels.tsx': qrLabelsSrc,
};
const pageFiles = Object.keys(PAGES);
const read = (rel: string) => rel === 'App.tsx' ? appSrc
  : rel === 'ui.tsx' ? uiSrc
  : rel === 'styles.css' ? cssSrc
  : rel === 'auth.tsx' ? authSrc
  : PAGES[rel.replace('pages/', '')];
const allSources = [
  ...pageFiles.map((f) => [`pages/${f}`, PAGES[f]] as const),
  ['App.tsx', appSrc] as const,
  ['ui.tsx', uiSrc] as const,
];

const mk = (roles: string[], permissions: string[]): User => ({
  id: '1', username: 'u', full_name: 'U', email: null, employee_id: null,
  is_active: true, must_change_password: false, roles, permissions,
});

describe('role guards (static)', () => {
  it('every protected route is wrapped in Guard with a permission check', () => {
    const app = read('App.tsx');
    for (const route of ['/dashboard', '/reviews', '/inspections', '/machines', '/parts',
      '/templates', '/grades', '/reports', '/users', '/audit', '/settings']) {
      const line = app.split('\n').find((l) => l.includes(`path="${route}"`)) ?? '';
      expect(line, route).toContain('<Guard');
    }
    expect(app).toContain("can(u, 'dashboard:read')");
    expect(app).toContain("canViewReviewQueue(u)");
    expect(app).toContain("can(u, 'templates:read')");
    expect(app).toContain("can(u, 'users:read')");
    expect(app).toContain("can(u, 'audit:read')");
  });

  it('inspector-only nav is restricted; admin review nav is view-only', () => {
    const inspector = mk(['INSPECTOR'],
      ['machines:read', 'parts:read', 'inspections:read', 'reports:read']);
    expect(NAV.filter((n) => n.visible(inspector)).map((n) => n.to))
      .toEqual(['/inspections', '/sop-vault', '/notifications']); // SOP read for every role (slice C)
    // Administrator: every permission except inspections:review (separation of duties)
    const admin = mk(['ADMINISTRATOR'],
      ['dashboard:read', 'inspections:read', 'machines:read', 'parts:read', 'templates:read',
       'templates:publish', 'grades:manage', 'reports:generate', 'users:read', 'users:manage',
       'audit:read', 'settings:read', 'settings:manage']);
    const adminNav = NAV.filter((n) => n.visible(admin)).map((n) => n.to);
    expect(adminNav).toContain('/reviews'); // read-only queue; no decision buttons
    expect(adminNav).toContain('/users');
    // QE: no publish, no users/audit/settings
    const qe = mk(['QUALITY_ENGINEER'],
      ['dashboard:read', 'inspections:review', 'inspections:read', 'machines:read', 'parts:read',
       'templates:read', 'templates:manage', 'grades:manage', 'reports:generate']);
    const qeNav = NAV.filter((n) => n.visible(qe)).map((n) => n.to);
    expect(qeNav).not.toContain('/users');
    expect(qeNav).not.toContain('/audit');
    expect(qeNav).not.toContain('/settings');
    // QM: users read-only — page gates create/roles/deactivate on users:manage
    const users = read('pages/Users.tsx');
    expect(users).toContain('canManageUsers(me)');
    expect(users).toContain('Read-only view for Quality Manager');
    // Templates publish gated on templates:publish (QE cannot publish)
    expect(read('pages/Templates.tsx')).toContain('canPublishTemplates(user)');
    // No inspection overwrite/edit UI anywhere in web
    for (const [name, s] of allSources) {
      expect(s, name).not.toMatch(/method: '(PUT|PATCH|DELETE)'[^)]*\/inspections\//);
    }
  });

  it('grades guard matches nav; empty-role user gets neither, home falls back safely', () => {
    expect(canViewGrades(mk([], []))).toBe(false);
    expect(canViewGrades(mk(['INSPECTOR'], []))).toBe(false);
    expect(canViewGrades(mk(['QUALITY_ENGINEER'], []))).toBe(true);
    expect(homePath(mk([], []))).toBe('/notifications');
    expect(homePath(mk(['INSPECTOR'], ['inspections:read']))).toBe('/inspections');
  });
});

describe('no fake data / demo credentials', () => {
  it('no mock/fake/dummy data in web sources', () => {
    for (const [name, s] of allSources) {
      expect(s, name).not.toMatch(/\b(mock|fake|dummy|lorem)\b/i);
    }
  });
  it('demo quick-fill is dev-build only', () => {
    const login = read('pages/Login.tsx');
    expect(login).toContain('import.meta.env.DEV');
    expect(login).toContain('{SHOW_DEMO && effectiveMode === \'login\' && (');
  });
  it('grades page does not expose storage object keys', () => {
    expect(read('pages/Grades.tsx')).not.toContain('p.object_key');
  });
});

describe('accessibility / responsive (static)', () => {
  it('every button declares a type', () => {
    for (const [name, s] of allSources) {
      for (const line of s.split('\n')) {
        if (line.includes('<button')) expect(line, `${name}: ${line.trim()}`).toContain('type=');
      }
    }
  });
  it('field labels are associated (htmlFor) or wrap their control', () => {
    for (const [name, s] of allSources) {
      for (const line of s.split('\n')) {
        const m = line.match(/<label(?![^>]*htmlFor)[^>]*>([^<]*)/);
        if (m && !line.includes('<input') && !line.includes('className="small"')) {
          // group labels (Roles / Format / Make current) label a chip/switch group
          expect(['Roles', 'Format', 'Make current', 'Max / Unit'], `${name}: ${line.trim()}`)
            .toContain(m[1].trim());
        }
      }
    }
  });
  it('no clickable div/tr without a real button alternative in the row', () => {
    for (const name of ['pages/Dashboard.tsx', 'pages/Notifications.tsx']) {
      expect(read(name), name).not.toMatch(/<div[^>]*onClick/);
    }
    expect(read('pages/Inspections.tsx')).toContain('aria-label={`View inspection');
    expect(read('pages/ReviewQueue.tsx')).toContain("aria-label={`${canDecide ? 'Review' : 'View'} inspection");
  });
  it('mobile CSS keeps navigation reachable instead of hiding the sidebar', () => {
    const css = read('styles.css');
    expect(css).not.toContain('.sidebar{display:none}');
    expect(css).toContain('@media(max-width:860px)');
    expect(css).toContain('.table-wrap{overflow-x:auto');
    expect(css).toContain('@media(max-width:560px)');
    expect(css).toContain('prefers-reduced-motion');
  });
  it('modal supports Escape and focus trapping', () => {
    const ui = read('ui.tsx');
    expect(ui).toContain("e.key === 'Escape'");
    expect(ui).toContain("e.key !== 'Tab'");
    expect(ui).toContain('aria-modal="true"');
  });
});

describe('states and pagination honesty (static)', () => {
  it('every data page has loading, error and empty states', () => {
    for (const f of pageFiles.filter((x) => x !== 'Login.tsx')) {
      const s = read(`pages/${f}`);
      expect(s, f).toContain('isLoading');
      expect(s, f).toContain('ErrorState');
      expect(s, f).toContain('EmptyState');
    }
  });
  it('cursor pages expose has_more pagination instead of silent caps', () => {
    for (const f of ['ReviewQueue.tsx', 'Notifications.tsx', 'Inspections.tsx', 'Audit.tsx']) {
      const s = read(`pages/${f}`);
      expect(s, f).toContain('has_more');
      expect(s, f).toContain('next_cursor');
    }
    expect(read('pages/Notifications.tsx')).toContain('/notifications/unread-count');
  });
  it('placeholder checkpoints cannot be enabled and publish blocks on unsaved edits', () => {
    const t = read('pages/Templates.tsx');
    expect(t).toContain('isPlaceholder(c) && !c.is_enabled');
    expect(t).toContain('checkpointSaveErrors(draftCps)');
    expect(t).toContain('disabled={publishVersion.isPending || dirty || rulesDirty}');
  });
  it('placeholder banner copy is dynamic: enabled placeholders warn, never claim disabled', () => {
    const t = read('pages/Templates.tsx');
    expect(t).toContain('placeholderBannerText(placeholders, enabledPlaceholders)');
    expect(t).toContain('placeholder checkpoint(s) are currently enabled — replace labels, criteria and rules before publishing');
    expect(t).toContain('if (enabledPlaceholders > 0)');
  });
});

describe('web UI audit fixes 2026-12-27', () => {
  it('forced password change has a real web flow (no dead-end portal)', () => {
    const login = read('pages/Login.tsx');
    expect(login).toContain('must_change_password');
    expect(login).toContain('changePassword(currentPw, newPw)');
    expect(login).toContain('Forgot password?');
    expect(login).toContain('PasswordField');
    const app = read('App.tsx');
    expect(app).toContain('user.must_change_password');
    const auth = read('auth.tsx');
    expect(auth).toContain("'/auth/change-password'");
    expect(auth).toContain("'/auth/forgot-password'");
    expect(auth).toContain("'/auth/reset-password'");
  });
  it('error text never leaks internal API paths', () => {
    const ui = read('ui.tsx');
    expect(ui).toContain('password change required');
    expect(ui).not.toContain('call POST');
  });
  it('table codes do not wrap and actions stay on one row', () => {
    const css = read('styles.css');
    expect(css).toContain('td .mono,.td-main.mono{white-space:nowrap}');
    expect(css).toContain('.row-actions{flex-wrap:nowrap');
    expect(css).toContain('overflow-wrap:break-word');
  });
  it('QR payload cell shows a shortened value, full in title', () => {
    const qr = read('pages/QrLabels.tsx');
    expect(qr).toContain('qr_payload.slice(0, 14)');
    expect(qr).toContain('title={m.qr_payload');
  });
});
