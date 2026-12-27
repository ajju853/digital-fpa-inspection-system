/**
 * E2E area 10/10: mobile journeys for every role + pagination walks.
 *
 * Permission sets mirror backend/app/permissions.py ROLES exactly
 * (Inspector / QE / QM / Administrator-all-but-review). Backend RBAC
 * is the source of truth; these tests pin that the mobile UI gates
 * each journey the same way, so no role is offered a flow the API
 * will 403, and no permitted flow is hidden.
 */
jest.mock('../src/lib/api', () => ({ api: jest.fn() }));

import * as fs from 'fs';
import * as path from 'path';
import { canInspect, canReview, isAdminOnly } from '../src/lib/roles';
import { BOTTOM_TABS, HIDDEN_TAB_ROUTES } from '../src/lib/tabs';
import { missingItems } from '../src/lib/completeness';
import { drain, enqueue, offlineDisplayStatus } from '../src/lib/outbox';
import { fetchAllPages } from '../src/lib/pagination';
import {
  canAcknowledgeAlert, handoverAckState,
} from '../src/lib/intelligence';
import { safeErrorMessage, validateServerUrl } from '../src/lib/validate';

const read = (rel: string) =>
  fs.readFileSync(path.join(__dirname, '..', rel), 'utf8');

const INSPECTOR_PERMS = [
  'machines:read', 'parts:read', 'inspections:create',
  'inspections:read', 'inspections:update', 'inspections:submit',
  'inspections:delete', 'photos:upload', 'reports:read',
  'quality_alerts:read', 'machine_health:read', 'shift_handover:read',
  'gauges:read',
];
const QE_PERMS = [
  'machines:read', 'parts:read', 'parts:manage', 'templates:read',
  'templates:manage', 'grades:manage', 'inspections:create',
  'inspections:read', 'inspections:update', 'inspections:submit',
  'inspections:delete', 'inspections:review', 'photos:upload',
  'reports:read', 'reports:generate', 'dashboard:read',
  'quality_alerts:read', 'quality_alerts:manage',
  'machine_health:read', 'machine_health:manage',
  'shift_handover:read', 'shift_handover:manage', 'gauges:read',
];
const QM_PERMS = [
  ...QE_PERMS, 'users:read', 'machines:manage', 'templates:publish',
  'audit:read', 'settings:read', 'intelligence:configure',
  'gauges:manage',
];
const ADMIN_PERMS = [
  ...QM_PERMS.filter((p) => p !== 'inspections:review'),
  'users:manage', 'settings:manage',
];
const user = (roles: string[], permissions: string[]): any =>
  ({ id: `u-${roles[0] ?? 'none'}`,
     username: (roles[0] ?? 'none').toLowerCase(), roles, permissions });
const INSPECTOR = user(['INSPECTOR'], INSPECTOR_PERMS);
const QE = user(['QUALITY_ENGINEER'], QE_PERMS);
const QM = user(['QUALITY_MANAGER'], QM_PERMS);
const ADMIN = user(['ADMINISTRATOR'], ADMIN_PERMS);
const ALL = [INSPECTOR, QE, QM, ADMIN];

describe('all-role journey matrix (mobile gates == backend RBAC)', () => {
  it('start-inspection journey: Inspector/QE/QM yes, pure Admin no', () => {
    expect(ALL.map(canInspect)).toEqual([true, true, true, false]);
    expect(ALL.map(isAdminOnly)).toEqual([false, false, false, true]);
  });

  it('review journey: QE/QM yes, Inspector no, Admin never (SoD)', () => {
    expect(ALL.map(canReview)).toEqual([false, true, true, false]);
    // Even a leaked review permission must not unlock Admin review.
    expect(canReview(user(['ADMINISTRATOR'],
      [...ADMIN_PERMS, 'inspections:review']))).toBe(false);
  });

  it('alert-acknowledge journey follows quality_alerts:manage', () => {
    const open = { status: 'OPEN' } as any;
    expect(ALL.map((u) => canAcknowledgeAlert(open, u.permissions)))
      .toEqual([false, true, true, true]);
    // Closed/resolved alerts are not acknowledgeable by anyone.
    for (const status of ['ACKNOWLEDGED', 'RESOLVED', 'CLOSED']) {
      for (const u of ALL) {
        expect(canAcknowledgeAlert({ status } as any, u.permissions))
          .toBe(false);
      }
    }
  });

  it('logged-out / role-less user gets no journey', () => {
    for (const u of [null, undefined, user([], []),
                     user(['INSPECTOR'], [])]) {
      expect(canInspect(u as any)).toBe(false);
      expect(canReview(u as any)).toBe(false);
    }
  });

  it('every role sees the same 5 bottom tabs; pending stays hidden', () => {
    expect(BOTTOM_TABS.map((t) => t.name))
      .toEqual(['index', 'history', 'scan', 'notifications', 'profile']);
    expect(BOTTOM_TABS.filter((t) => t.centre)).toHaveLength(1);
    expect(HIDDEN_TAB_ROUTES).toContain('pending');
    // Entry screens enforce the gate in-code, not just by hiding tabs.
    for (const f of ['app/(tabs)/scan.tsx', 'app/areas.tsx', 'app/machines.tsx']) {
      expect(read(f)).toContain('if (!canInspect)');
    }
    expect(read('app/(tabs)/pending.tsx')).toContain('isReviewer &&');
  });
});

describe('inspector journey: draft -> complete -> offline queue', () => {
  const draft: any = {
    machine: { id: 'm1' }, part: { id: 'p1' }, revision: { id: 'r1' },
    batchLot: 'LOT-1', serverId: 's1', gradeId: 'g1',
    barcodes: [
      { barcode_type: 'INTERNAL', value: 'INT-1', scan_source: 'SCAN' },
      { barcode_type: 'EXTERNAL', value: 'EXT-1', scan_source: 'SCAN' },
      { barcode_type: 'BIN_CARD', value: 'BIN-1', scan_source: 'SCAN' },
    ],
    checkpoints: Array.from({ length: 20 }, (_, i) => ({
      checkpoint_id: `c${i + 1}`, code: `CP-${String(i + 1).padStart(2, '0')}`,
      is_enabled: true, is_required: true,
    })),
    results: Object.fromEntries(
      Array.from({ length: 20 }, (_, i) => [`c${i + 1}`, { result_value: 'OK' }])),
    photoUris: ['BARCODE_INTERNAL', 'BARCODE_EXTERNAL', 'BARCODE_BIN_CARD']
      .map((t, i) => ({ uri: `bc${i}`, photo_type: t, serverPhotoId: `bp${i}` })),
  };

  it('complete 20-checkpoint draft passes; one unset blocks submit', () => {
    expect(missingItems(draft)).toEqual([]);
    const incomplete = {
      ...draft,
      results: { ...draft.results, c20: { result_value: '' } },
    };
    expect(missingItems(incomplete).length).toBeGreaterThan(0);
  });

  it('offline submit queues as NOT APPROVED and drains once online', async () => {
    expect(offlineDisplayStatus(true)).toContain('NOT APPROVED');
    let queue = enqueue([], {
      id: 'op1', kind: 'submit_inspection', inspectionLocalId: 'd1',
      idempotencyKey: 'idem-a10', payload: { serverId: 's1' },
    } as any, 0);
    const offline = await drain(queue, async () => {
      throw Object.assign(new Error('offline'), { status: 0 });
    }, 100);
    expect(offline.sent).toBe(0);
    queue = offline.queue.map((q) => ({ ...q, nextAttemptAt: 0 }));
    const online = await drain(queue, async () => undefined, 200);
    expect(online.sent).toBe(1);
    expect(online.queue).toHaveLength(0);
  });

  it('409 on sync surfaces as conflict, never as approved/sent', async () => {
    const queue = enqueue([], {
      id: 'op2', kind: 'submit_inspection', inspectionLocalId: 'd2',
      idempotencyKey: 'idem-a10-409', payload: {},
    } as any, 0);
    const r = await drain(queue, async () => {
      throw Object.assign(new Error('version conflict'), { status: 409 });
    }, 100);
    expect(r.sent).toBe(0);
    expect(r.queue[0].state).toBe('conflict');
  });
});

describe('QE/QM journey: handover acknowledgement order', () => {
  const ack = (role: string, uid: string): any => ({
    ack_role: role, user_id: uid, user_name: uid,
    acknowledged_at: '2026-12-27T01:00:00Z',
  });

  it('incoming is blocked until outgoing, and never same user', () => {
    let state = handoverAckState({ acknowledgements: [] } as any, 'qe1');
    expect(state.outgoing.canAck).toBe(true);
    expect(state.incoming.canAck).toBe(false);
    expect(state.complete).toBe(false);

    state = handoverAckState(
      { acknowledgements: [ack('OUTGOING', 'qe1')] } as any, 'qe1');
    expect(state.incoming.canAck).toBe(false);
    expect(state.incoming.blockedReason).toContain('different user');

    state = handoverAckState(
      { acknowledgements: [ack('OUTGOING', 'qe1')] } as any, 'qm1');
    expect(state.incoming.canAck).toBe(true);

    state = handoverAckState(
      { acknowledgements: [ack('OUTGOING', 'qe1'), ack('INCOMING', 'qm1')] } as any,
      'qm1');
    expect(state.complete).toBe(true);
  });
});

describe('pagination walks (picker truncation regression)', () => {
  const server = (total: number) => async (page: number, size: number) => {
    const start = (page - 1) * size;
    const data = Array.from(
      { length: Math.max(0, Math.min(size, total - start)) },
      (_, i) => ({ id: `row-${start + i}` }));
    return { data, total, page, page_size: size };
  };

  it('walks past the old 200-row cap until total is collected', async () => {
    const rows = await fetchAllPages(server(450), 200);
    expect(rows).toHaveLength(450);
    expect(new Set(rows.map((r) => r.id)).size).toBe(450);
  });

  it('exact multiple of page size stops on total, no extra fetch loop', async () => {
    let calls = 0;
    const rows = await fetchAllPages(async (p, s) => {
      calls++;
      return server(400)(p, s);
    }, 200);
    expect(rows).toHaveLength(400);
    expect(calls).toBe(2);
  });

  it('short page ends the walk; bare-array responses work', async () => {
    expect(await fetchAllPages(server(41), 200)).toHaveLength(41);
    expect(await fetchAllPages(async () => [{ id: 'a' }], 200))
      .toEqual([{ id: 'a' }]);
    expect(await fetchAllPages(server(0), 200)).toEqual([]);
  });

  it('rows shifting between pages are de-duplicated by id', async () => {
    const pages = [
      { data: [{ id: '1' }, { id: '2' }], total: 3 },
      { data: [{ id: '2' }, { id: '3' }], total: 3 },
    ];
    const rows = await fetchAllPages(
      async (p) => pages[p - 1] ?? { data: [], total: 3 }, 2);
    expect(rows.map((r) => r.id)).toEqual(['1', '2', '3']);
  });

  it('a server that never ends fails loudly instead of truncating', async () => {
    await expect(fetchAllPages(
      async (p, s) => ({
        data: Array.from({ length: s }, (_, i) => ({ id: `${p}-${i}` })),
        total: Number.MAX_SAFE_INTEGER,
      }), 200, 3)).rejects.toThrow(/silently truncated/);
  });

  it('machine/part pickers and history use the guarded walks', () => {
    expect(read('app/machines.tsx')).toContain('fetchAllPages');
    expect(read('app/part-info.tsx')).toContain('fetchAllPages');
    const history = read('app/(tabs)/history.tsx');
    expect(history).toContain('loadingRef'); // duplicate-append guard
    expect(history).toContain('generationRef'); // stale-filter guard
  });
});

describe('error + server-url contract shown to every role', () => {
  it('API error envelope message is shown; raw internals are not', () => {
    expect(safeErrorMessage(
      { status: 403, apiMessage: 'Missing permission: inspections:review' }))
      .toContain('inspections:review');
    expect(safeErrorMessage(new Error('SQLAlchemy stack trace')))
      .not.toContain('SQLAlchemy');
  });

  it('production server URL must be HTTPS', () => {
    expect(validateServerUrl('https://fpa.example.com/api/v1').ok).toBe(true);
    expect(validateServerUrl('http://fpa.example.com/api/v1').ok).toBe(false);
    expect(validateServerUrl('not a url').ok).toBe(false);
  });
});
