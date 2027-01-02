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
  'machines:read', 'parts:read', 'checkpoints:read', 'grades:read',
  'golden_samples:read', 'gauges:read', 'dashboard:read',
  'inspections:create', 'inspections:read', 'inspections:update',
  'inspections:submit', 'inspections:delete', 'photos:upload',
  'repeat_defect_warning:read', 'release_gate:read',
  'containment:read', 'containment:create', 'containment:move',
  'ncr:read', 'ncr:update_own',
  'patrol:read', 'patrol:run', 'changeover:read', 'changeover:create',
  'sqm:read', 'iqc:inspect',
]);
const QE = mk(['QUALITY_ENGINEER'], [
  'machines:read', 'parts:read', 'templates:read', 'checkpoints:read',
  'grades:read', 'golden_samples:read', 'inspections:create',
  'inspections:read', 'inspections:update', 'inspections:submit',
  'inspections:delete', 'inspections:review', 'review_queue:read',
  'photos:upload', 'reports:read', 'reports:generate', 'dashboard:read',
  'audit:read', 'quality_alerts:read', 'quality_alerts:manage',
  'machine_health:read', 'machine_health:manage', 'shift_handover:read',
  'shift_handover:manage', 'intelligence:configure',
  'repeat_defect_warning:read', 'gauges:read', 'gauges:manage',
  'release_gate:read', 'release_gate:release', 'fpa_validity:manage',
  'containment:read', 'containment:create', 'containment:move',
  'containment:release',
  'ncr:read', 'ncr:manage', 'ncr:update_own', 'ncr:verify',
  'patrol:read', 'patrol:run', 'patrol:skip',
  'changeover:read', 'changeover:create', 'changeover:clear',
  'sqm:read', 'sqm:manage', 'iqc:receive', 'iqc:inspect',
  'iqc:release', 'sqm:reports', 'sqm:scar_manage', 'copq:read',
]);
const QM = mk(['QUALITY_MANAGER'], [
  'users:read', 'machines:read', 'parts:read', 'templates:read',
  'templates:manage', 'templates:publish', 'checkpoints:read',
  'grades:read', 'grades:manage', 'golden_samples:read',
  'golden_samples:manage', 'qr_labels:read', 'bulk_import:read',
  'inspections:create', 'inspections:read', 'inspections:update',
  'inspections:submit', 'inspections:delete', 'inspections:review',
  'review_queue:read', 'photos:upload', 'reports:read', 'reports:generate',
  'dashboard:read', 'audit:read', 'settings:read', 'quality_alerts:read',
  'quality_alerts:manage', 'machine_health:read', 'machine_health:manage',
  'shift_handover:read', 'shift_handover:manage', 'intelligence:configure',
  'repeat_defect_warning:read', 'gauges:read', 'gauges:manage',
  'release_gate:read', 'release_gate:release', 'fpa_validity:manage',
  'containment:read', 'containment:create', 'containment:move',
  'containment:release',
  'ncr:read', 'ncr:manage', 'ncr:update_own', 'ncr:verify', 'ncr:close',
  'patrol:read', 'patrol:run', 'patrol:skip', 'patrol:config',
  'changeover:read', 'changeover:create', 'changeover:clear',
  'sqm:read', 'sqm:manage', 'sqm:approve_vendor', 'iqc:receive',
  'iqc:inspect', 'iqc:release', 'sqm:reports',
  'sqm:scorecard_config', 'sqm:scar_manage', 'sqm:scar_close',
  'copq:read', 'copq:configure',
]);
// Administrator: explicit list — system admin + view-only quality surfaces.
// No inspection create/review, no standards manage/publish, no QI manage.
const ADMIN = mk(['ADMINISTRATOR'], [
  'users:read', 'users:manage', 'machines:read', 'machines:manage',
  'parts:read', 'parts:manage', 'templates:read', 'checkpoints:read',
  'grades:read', 'golden_samples:read', 'qr_labels:read', 'qr_labels:manage',
  'bulk_import:read', 'bulk_import:manage', 'inspections:read',
  'review_queue:read', 'reports:read', 'reports:generate', 'dashboard:read',
  'audit:read', 'settings:read', 'settings:manage', 'notifications:read_all',
  'quality_alerts:read', 'machine_health:read', 'shift_handover:read',
  'repeat_defect_warning:read', 'gauges:read', 'gauges:manage',
  'release_gate:read', 'containment:read', 'ncr:read',
  'patrol:read', 'changeover:read', 'sqm:read', 'sqm:reports',
  'copq:read',
]);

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

  it('every non-login route except /tv is Guard-wrapped', () => {
    for (const line of appSrc.split('\n').filter((l) => l.includes('<Route path="/'))) {
      // /tv is intentionally unguarded: factory wallboard runs without
      // login (Ajju explicit) on the public sanitized feed.
      // /notifications IS Guard-wrapped (login + must_change_password)
      // with allow-all, so every role keeps its inbox.
      if (line.includes('path="/login"') || line.includes('path="/"')
        || line.includes('path="*"')
        || line.includes('path="/tv"')) continue;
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

  it('QE: view masters/standards + audit, no users/settings/QR/bulk, review allowed', () => {
    const v = visible(QE);
    for (const p of ['/dashboard', '/reviews', '/inspections', '/machines',
      '/parts', '/gauges', '/golden-samples', '/intelligence',
      '/reports', '/templates', '/grades', '/audit', '/tv']) expect(v, p).toContain(p);
    for (const p of ['/users', '/settings', '/qr-labels', '/bulk-import']) {
      expect(v, p).not.toContain(p);
    }
  });

  it('Admin: every page incl. read-only review queue (separation of duties)', () => {
    const v = visible(ADMIN);
    expect(v).toContain('/reviews'); // view-only; decision buttons gated separately
    expect(v).toHaveLength(NAV.length);
  });

  it('Inspector: dashboard (view) + own inspections + golden (view) + notifications', () => {
    // Operational reads (machines/parts/grades/gauges) never open the
    // management pages; QI/reports/review/masters stay hidden.
    expect(visible(INSPECTOR)).toEqual(
      ['/dashboard', '/inspections', '/containment', '/ncr', '/patrol', '/changeover', '/suppliers', '/iqc', '/golden-samples', '/sop-vault', '/notifications']);
    expect(homePath(INSPECTOR)).toBe('/dashboard');
    expect(navGroupsFor(INSPECTOR).map((g) => g.label)).toEqual(['Operations', 'Setup']);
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
