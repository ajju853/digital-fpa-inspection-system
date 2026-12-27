/**
 * E2E area 9/10 (web journeys): route/nav/guard consistency for every
 * portal page, using the REAL backend role permission sets
 * (backend/app/permissions.py ROLES) — not trimmed fixtures — so a nav
 * item that appears for a role whose route guard would block it (or a
 * route with no nav entry) fails here before it fails in the browser.
 * Live journey coverage: scripts/e2e-journeys.mjs.
 */
import { describe, expect, it } from 'vitest';
import { NAV, homePath, navGroupsFor } from './permissions';
import type { User } from './types';
import appSrc from './App.tsx?raw';
import uiSrc from './ui.tsx?raw';
import tvCss from './pages/shopFloorTv.css?raw';

const mk = (roles: string[], permissions: string[]): User => ({
  id: '1', username: 'u', full_name: 'U', email: null, employee_id: null,
  is_active: true, must_change_password: false, roles, permissions,
});

// Verbatim permission sets from backend/app/permissions.py ROLES.
const INSPECTOR = mk(['INSPECTOR'], [
  'machines:read', 'parts:read', 'inspections:create', 'inspections:read',
  'inspections:update', 'inspections:submit', 'inspections:delete',
  'photos:upload', 'reports:read', 'quality_alerts:read',
  'machine_health:read', 'shift_handover:read', 'gauges:read',
]);
const QE = mk(['QUALITY_ENGINEER'], [
  'machines:read', 'parts:read', 'parts:manage', 'templates:read',
  'templates:manage', 'grades:manage', 'inspections:create',
  'inspections:read', 'inspections:update', 'inspections:submit',
  'inspections:delete', 'inspections:review', 'photos:upload',
  'reports:read', 'reports:generate', 'dashboard:read',
  'quality_alerts:read', 'quality_alerts:manage', 'machine_health:read',
  'machine_health:manage', 'shift_handover:read', 'shift_handover:manage',
  'gauges:read',
]);
const QM = mk(['QUALITY_MANAGER'], [
  'users:read', 'machines:read', 'machines:manage', 'parts:read',
  'parts:manage', 'templates:read', 'templates:manage', 'templates:publish',
  'grades:manage', 'inspections:create', 'inspections:read',
  'inspections:update', 'inspections:submit', 'inspections:delete',
  'inspections:review', 'photos:upload', 'reports:read', 'reports:generate',
  'dashboard:read', 'audit:read', 'settings:read', 'quality_alerts:read',
  'quality_alerts:manage', 'machine_health:read', 'machine_health:manage',
  'shift_handover:read', 'shift_handover:manage', 'intelligence:configure',
  'gauges:read', 'gauges:manage',
]);
// Administrator: every permission except inspections:review (separation of duties).
const ADMIN = mk(['ADMINISTRATOR'], [...new Set([...QM.permissions, ...QE.permissions,
  'users:manage', 'settings:manage'])].filter((p) => p !== 'inspections:review'));

const visible = (u: User) => NAV.filter((n) => n.visible(u)).map((n) => n.to);
const routePaths = [...appSrc.matchAll(/<Route path="([^"]+)"/g)].map((m) => m[1]);

describe('every page is routed and guarded', () => {
  it('all journey pages have a route', () => {
    for (const p of ['/login', '/dashboard', '/reviews', '/inspections',
      '/inspections/:id', '/machines', '/parts', '/bulk-import', '/qr-labels',
      '/gauges', '/golden-samples', '/intelligence', '/reports', '/users',
      '/audit', '/settings', '/templates', '/grades', '/notifications', '/tv']) {
      expect(routePaths, p).toContain(p);
    }
  });

  it('every non-login route except notifications is Guard-wrapped', () => {
    for (const line of appSrc.split('\n').filter((l) => l.includes('<Route path="/'))) {
      if (line.includes('path="/login"') || line.includes('path="/"')
        || line.includes('path="*"') || line.includes('path="/notifications"')) continue;
      expect(line).toContain('<Guard');
    }
  });

  it('every nav target is a real route (no dead sidebar links)', () => {
    for (const n of NAV) expect(routePaths, n.to).toContain(n.to);
  });
});

describe('role journeys with real backend permission sets', () => {
  it('QM reaches every page (main E2E journey user)', () => {
    expect(visible(QM)).toHaveLength(NAV.length);
    expect(homePath(QM)).toBe('/dashboard');
  });

  it('QE: no users/audit/settings/QR (machines:manage), review allowed', () => {
    const v = visible(QE);
    for (const p of ['/dashboard', '/reviews', '/inspections', '/machines',
      '/parts', '/bulk-import', '/gauges', '/golden-samples', '/intelligence',
      '/reports', '/templates', '/grades', '/tv']) expect(v, p).toContain(p);
    for (const p of ['/users', '/audit', '/settings', '/qr-labels']) {
      expect(v, p).not.toContain(p);
    }
  });

  it('Admin: everything except review queue (separation of duties)', () => {
    const v = visible(ADMIN);
    expect(v).not.toContain('/reviews');
    expect(v).toHaveLength(NAV.length - 1);
  });

  it('Inspector: own inspections + notifications + QI read, nothing else', () => {
    // quality_alerts/machine_health/shift_handover :read are granted to
    // Inspector by the backend, so QI is intentionally visible; machines,
    // parts, gauges and TV are hidden by the inspector-only web rule even
    // though machines:read/parts:read/gauges:read are granted (mobile use).
    expect(visible(INSPECTOR)).toEqual(
      ['/inspections', '/intelligence', '/notifications']);
    expect(homePath(INSPECTOR)).toBe('/inspections');
    expect(navGroupsFor(INSPECTOR).map((g) => g.label)).toEqual(['Operations']);
  });
});

describe('visual regressions found in live journey screenshots', () => {
  it('TV status label wraps, never truncates "Under Inspection"', () => {
    const span = tvCss.match(/\.tv-machine-status\{[^}]*\}/)?.[0] ?? '';
    expect(span).toContain('white-space:normal');
    expect(span).not.toContain('nowrap');
  });

  it('password placeholder is text, not dots that look pre-filled', () => {
    expect(uiSrc).toContain("placeholder ?? 'Enter your password'");
    expect(uiSrc).not.toContain("placeholder ?? '•");
  });
});
