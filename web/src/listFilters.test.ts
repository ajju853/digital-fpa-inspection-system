import { describe, expect, it } from 'vitest';
import {
  areaOptions, auditActorLabel, filterReviewRows, inspectionsPath,
  inspectorOptionsFromReportOptions, inspectorOptionsFromUsers, machineOptions,
  queueMachineOptions, statusFromSearchParams,
} from './listFilters';
import { NAV, navGroupsFor } from './permissions';
import type { Area, Inspection, Machine, User } from './types';
import cssSrc from './styles.css?raw';
import reportsSrc from './pages/Reports.tsx?raw';
import machinesSrc from './pages/Machines.tsx?raw';
import detailSrc from './pages/InspectionDetail.tsx?raw';
import dashboardSrc from './pages/Dashboard.tsx?raw';
import appSrc from './App.tsx?raw';

const user = (id: string, full_name: string, roles: string[], is_active = true): User => ({
  id, username: id, full_name, email: null, employee_id: null,
  is_active, must_change_password: false, roles, permissions: [],
});
const machine = (id: string, code: string, name: string, is_active = true): Machine => ({
  id, code, name, description: null, is_active, version: 1, area: null, qr_payload: null,
});
const insp = (over: Partial<Inspection>): Inspection => ({
  id: 'i1', inspection_number: 'FPA-1', status: 'REJECTED', version: 1, revision_number: 1,
  machine_id: 'm1', area_id: 'a1', part_revision_id: 'pr1', template_version_id: 't1',
  inspector_id: 'u1', surface_grade_id: null, grade_note: null, batch_lot: null,
  status_reasons: [], submitted_at: null, created_at: '2026-12-26T00:00:00Z',
  updated_at: '2026-12-26T00:00:00Z',
  machine: { id: 'm1', code: 'MLD-01', name: 'Moulding 1' },
  part: { id: 'p1', part_number: 'PN-9', name: 'Cover', revision_code: 'A', part_revision_id: 'pr1' },
  inspector: { id: 'u1', full_name: 'Insp One', username: 'insp1' },
  checkpoints: [], barcodes: [], photos: [], reviews: [], ...over,
});

describe('report dropdown options (value = id, label = name)', () => {
  it('machines: code + name label, sorted by code, inactive marked', () => {
    const opts = machineOptions([machine('m2', 'MLD-02', 'Two'), machine('m1', 'MLD-01', 'One', false)]);
    expect(opts).toEqual([
      { value: 'm1', label: 'MLD-01 — One (inactive)' },
      { value: 'm2', label: 'MLD-02 — Two' },
    ]);
  });
  it('areas: name label in sort order', () => {
    const areas: Area[] = [
      { id: 'a2', code: 'ASM', name: 'Assembly', is_active: true, sort_order: 2, machine_count: 7 },
      { id: 'a1', code: 'MLD', name: 'Moulding', is_active: true, sort_order: 1, machine_count: 29 },
    ];
    expect(areaOptions(areas)).toEqual([
      { value: 'a1', label: 'Moulding' }, { value: 'a2', label: 'Assembly' },
    ]);
  });
  it('inspectors from users: active only, name + role label', () => {
    const opts = inspectorOptionsFromUsers([
      user('u2', 'Zed Inspector', ['INSPECTOR']),
      user('u1', 'Amy Engineer', ['QUALITY_ENGINEER']),
      user('u3', 'Gone User', ['INSPECTOR'], false),
    ]);
    expect(opts).toEqual([
      { value: 'u1', label: 'Amy Engineer (Quality Engineer)' },
      { value: 'u2', label: 'Zed Inspector (Inspector)' },
    ]);
  });
  it('inspectors fallback from inspector-options: all inspectors, name-sorted (QE without users:read)', () => {
    const opts = inspectorOptionsFromReportOptions([
      { id: 'u1', full_name: 'Insp One', username: 'insp1', inspection_count: 5 },
      { id: 'u9', full_name: 'Bee', username: 'bee', inspection_count: 1 },
    ]);
    expect(opts).toEqual([
      { value: 'u9', label: 'Bee' }, { value: 'u1', label: 'Insp One' },
    ]);
    // QE fallback must use the dedicated endpoint, not newest-100 rows
    expect(reportsSrc).toContain('/reports/inspector-options');
    expect(reportsSrc).not.toContain('/inspections?limit=100');
  });
  it('reports page renders selects for machine/area/inspector, not typed IDs', () => {
    expect(reportsSrc).toContain("DROPDOWN_PARAMS = new Set(['machine_id', 'area_id', 'inspector_id', 'status'])");
    expect(reportsSrc).toContain('<select id={`report-param-${p}`}');
    expect(reportsSrc).not.toContain("'Machine ID'");
    expect(reportsSrc).not.toContain("'Inspector ID'");
    // submitted parameter keys unchanged
    expect(reportsSrc).toContain('parameters: values');
  });
});

describe('avatar initials are white on the blue gradient', () => {
  it('user-chip avatar colour overrides the muted span rule', () => {
    expect(cssSrc).toContain('.user-chip .avatar{color:#fff');
    const mutedAt = cssSrc.indexOf('.user-chip span{font-size:11.5px;color:var(--muted)}');
    const avatarAt = cssSrc.indexOf('.user-chip .avatar{color:#fff');
    expect(mutedAt).toBeGreaterThan(-1);
    expect(avatarAt).toBeGreaterThan(mutedAt);
  });
});

describe('machines table overflow menu', () => {
  it('no QR payload column; Edit/Deactivate live in the ⋯ menu', () => {
    expect(machinesSrc).not.toContain('<th>QR Payload</th>');
    expect(machinesSrc).toContain('aria-label={`More actions for ${m.code}`}');
    expect(machinesSrc).toContain('role="menu"');
    expect(machinesSrc).toContain('Edit {menu.machine.code}');
    expect(machinesSrc).toContain("menu.machine.is_active ? 'Deactivate' : 'Activate'");
    // same permission gate as before
    expect(machinesSrc).toContain('{menu && manage && (');
  });
});

describe('review queue filters', () => {
  const rows = [
    insp({}),
    insp({
      id: 'i2', inspection_number: 'FPA-2', status: 'UNDER_REVIEW', area_id: 'a2', machine_id: 'm2',
      machine: { id: 'm2', code: 'ASM-01', name: 'Assembly 1' },
      inspector: { id: 'u2', full_name: 'Two', username: 'two' },
    }),
  ];
  const base = { status: 'ALL' as const, areaId: '', machineId: '', search: '' };
  it('filters by status, area, machine and search independently', () => {
    expect(filterReviewRows(rows, base)).toHaveLength(2);
    expect(filterReviewRows(rows, { ...base, status: 'REJECTED' }).map((r) => r.id)).toEqual(['i1']);
    expect(filterReviewRows(rows, { ...base, areaId: 'a2' }).map((r) => r.id)).toEqual(['i2']);
    expect(filterReviewRows(rows, { ...base, machineId: 'm1' }).map((r) => r.id)).toEqual(['i1']);
    expect(filterReviewRows(rows, { ...base, search: 'asm-01' }).map((r) => r.id)).toEqual(['i2']);
    expect(filterReviewRows(rows, { ...base, search: 'insp one' }).map((r) => r.id)).toEqual(['i1']);
    expect(filterReviewRows(rows, { ...base, areaId: 'a1', status: 'UNDER_REVIEW' })).toHaveLength(0);
  });
  it('machine filter options come from queued rows', () => {
    expect(queueMachineOptions(rows)).toEqual([
      { value: 'm2', label: 'ASM-01 — Assembly 1' },
      { value: 'm1', label: 'MLD-01 — Moulding 1' },
    ]);
  });
});

describe('sticky review decision panel', () => {
  it('decision stack is sticky below the topbar, static on narrow screens', () => {
    expect(detailSrc).toContain('className="stack sticky-panel"');
    expect(cssSrc).toContain('.sticky-panel{position:sticky;top:84px');
    expect(cssSrc).toContain('@media(max-width:1400px){.sticky-panel{position:static;max-height:none;overflow:visible}}');
  });
});

describe('dashboard KPI navigation', () => {
  it('builds filtered inspections paths incl. the pending combo', () => {
    expect(inspectionsPath()).toBe('/inspections?kind=FPA');
    expect(inspectionsPath('APPROVED')).toBe('/inspections?status=APPROVED&kind=FPA');
    expect(inspectionsPath('UNDER_REVIEW,PENDING,SUBMITTED'))
      .toBe('/inspections?status=UNDER_REVIEW,PENDING,SUBMITTED&kind=FPA');
    expect(dashboardSrc).toContain("navigate(inspectionsPath('REJECTED', kpiCreatedFrom))");
    expect(dashboardSrc).toContain('View filtered inspections');
  });
  it('inspections list honours valid ?status= and rejects junk', () => {
    expect(statusFromSearchParams(new URLSearchParams('status=APPROVED'))).toBe('APPROVED');
    expect(statusFromSearchParams(new URLSearchParams('status=UNDER_REVIEW,PENDING,SUBMITTED')))
      .toBe('UNDER_REVIEW,PENDING,SUBMITTED');
    expect(statusFromSearchParams(new URLSearchParams('status=BOGUS'))).toBe('ALL');
    expect(statusFromSearchParams(new URLSearchParams(''))).toBe('ALL');
    expect(statusFromSearchParams(new URLSearchParams('status=APPROVED,APPROVED'))).toBe('APPROVED');
    expect(inspectionsPath('PENDING,PENDING')).toBe('/inspections?status=PENDING&kind=FPA');
  });
});

describe('sidebar groups', () => {
  const qm = {
    ...user('qm', 'Quality Manager', ['QUALITY_MANAGER']),
    permissions: ['dashboard:read', 'inspections:review', 'inspections:read', 'machines:read',
      'machines:manage', 'parts:read', 'templates:read', 'grades:manage', 'reports:generate',
      'users:read', 'audit:read', 'settings:read', 'quality_alerts:read'],
  };
  it('groups into Operations / Setup / Admin with every visible item kept', () => {
    const groups = navGroupsFor(qm);
    expect(groups.map((g) => g.label)).toEqual(['Operations', 'Setup', 'Admin']);
    const grouped = groups.flatMap((g) => g.items.map((i) => i.to)).sort();
    const visible = NAV.filter((n) => n.visible(qm)).map((n) => n.to).sort();
    expect(grouped).toEqual(visible);
    expect(groups.find((g) => g.label === 'Admin')!.items.map((i) => i.to))
      .toEqual(['/users', '/audit', '/settings']);
  });
  it('inspector sees Operations + SOP Vault Setup group, no empty sections', () => {
    const inspector = { ...user('i', 'Insp', ['INSPECTOR']), permissions: ['inspections:read'] };
    const groups = navGroupsFor(inspector);
    expect(groups.map((g) => g.label)).toEqual(['Operations', 'Setup']);
    expect(groups[0].items.map((i) => i.to)).toEqual(['/inspections', '/notifications']);
    expect(groups[1].items.map((i) => i.to)).toEqual(['/sop-vault']);
    expect(appSrc).toContain('navGroupsFor(user)');
  });
});

describe('audit actor name + role', () => {
  const byId = new Map([['u1', user('u1', 'Quality Manager', ['QUALITY_MANAGER'])]]);
  it('resolves name from users, role from the log', () => {
    expect(auditActorLabel({ actor_id: 'u1', actor_role: 'QUALITY_MANAGER' }, byId))
      .toEqual({ name: 'Quality Manager', role: 'Quality Manager' });
  });
  it('system and unknown actors are labelled honestly, never invented', () => {
    expect(auditActorLabel({ actor_id: null, actor_role: null }, byId).name).toBe('System');
    expect(auditActorLabel({ actor_id: 'deadbeef-1234', actor_role: 'INSPECTOR' }, byId))
      .toEqual({ name: 'Unknown user (deadbeef…)', role: 'Inspector' });
  });
});
