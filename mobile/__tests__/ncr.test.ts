jest.mock('../src/lib/api', () => ({
  api: jest.fn(), clearApiCache: jest.fn(), getBase: jest.fn(),
  ApiError: class ApiError extends Error {
    status: number;
    constructor(status: number, _code: string, message: string) {
      super(message); this.status = status;
    }
  },
}));
jest.mock('../src/lib/storage', () => ({
  KEYS: { ncrQueue: 'fpa_ncr_queue_v1' },
  getJSON: jest.fn(async () => []),
  setJSON: jest.fn(async () => {}),
  tokens: { getAccess: jest.fn(async () => 'token') },
}));
jest.mock('../src/lib/photoVault', () => ({
  deleteVaultPhoto: jest.fn(async () => {}),
  persistCapturedPhoto: jest.fn(async () => 'vault://proof.enc'),
  resolvePhotoForUse: jest.fn(async (uri: string) => ({
    uri, cleanup: async () => {},
  })),
}));

import * as fs from 'fs';
import * as path from 'path';
import {
  actionTypeLabel, completeActionOfflineSafe, completionProofError,
  enqueueCompletion, removeCompletion, severityLabel,
  type QueuedCompletion,
} from '../src/lib/ncr';
import { setJSON } from '../src/lib/storage';
import {
  canCloseNcr, canManageNcr, canUpdateOwnCapa, canVerifyNcr,
  canViewNcr,
} from '../src/lib/roles';
import { BOTTOM_TABS } from '../src/lib/tabs';

const user = (roles: string[], permissions: string[]) =>
  ({ id: 'u1', username: 'x', roles, permissions } as any);

const op = (id: string): QueuedCompletion => ({
  client_event_id: id, action_id: 'a1', ncr_number: 'NCR-2026-0001',
  completion_note: 'done', photo_uri: 'vault://proof.enc',
  queued_at: 1,
});

describe('ncr mobile helpers', () => {
  it('severity discipline labels', () => {
    expect(severityLabel('MINOR')).toContain('correction only');
    expect(severityLabel('MAJOR')).toContain('full 8D');
    expect(severityLabel('CRITICAL')).toContain('full 8D');
    expect(actionTypeLabel('CORRECTIVE')).toBe('Corrective');
    expect(actionTypeLabel('CORRECTION')).toBe('Correction');
  });

  it('CORRECTIVE completion requires note + photo proof', async () => {
    const corrective = {
      id: 'a1', ncr_number: 'NCR-2026-0001',
      action_type: 'CORRECTIVE', completion_note: null,
      evidence_photo_key: null,
    };
    expect(completionProofError(corrective, '', null))
      .toContain('completion note');
    expect(completionProofError(corrective, 'fixed', null))
      .toContain('photo proof');
    expect(completionProofError(corrective, 'fixed',
      'file:///proof.jpg')).toBeNull();
    // Existing evidence on the action satisfies the backend.
    expect(completionProofError({
      ...corrective, completion_note: 'done',
      evidence_photo_key: 'ncr-evidence/x.jpg',
    }, '', null)).toBeNull();
    // Non-CORRECTIVE: photo stays optional.
    expect(completionProofError({
      ...corrective, action_type: 'CORRECTION',
    }, '', null)).toBeNull();
    // Offline-safe path rejects BEFORE queueing a doomed sync.
    (setJSON as jest.Mock).mockClear();
    await expect(completeActionOfflineSafe(
      corrective, 'fixed', null))
      .rejects.toThrow('photo proof');
    expect(setJSON).not.toHaveBeenCalled();
    const root = path.join(__dirname, '..');
    const screen = fs.readFileSync(
      path.join(root, 'app/ncr.tsx'), 'utf8');
    expect(screen).toContain("t('ncr.attachPhotoStar')");
    expect(screen).toContain("t('ncr.completionNoteRequired')");
    expect(screen).toContain('completionProofError(');
  });

  it('offline queue dedupes by client_event_id', () => {
    let queue = enqueueCompletion([], op('e1'));
    queue = enqueueCompletion(queue, op('e1'));
    expect(queue).toHaveLength(1);
    queue = enqueueCompletion(queue, op('e2'));
    expect(queue).toHaveLength(2);
    expect(removeCompletion(queue, 'e1')).toHaveLength(1);
    expect(removeCompletion(queue, 'missing')).toHaveLength(2);
  });

  it('RBAC mirror: admin view-only, inspector cannot verify/close', () => {
    const inspector = user(['INSPECTOR'],
      ['ncr:read', 'ncr:update_own']);
    const qe = user(['QUALITY_ENGINEER'],
      ['ncr:read', 'ncr:manage', 'ncr:update_own', 'ncr:verify']);
    const qm = user(['QUALITY_MANAGER'],
      ['ncr:read', 'ncr:manage', 'ncr:update_own', 'ncr:verify',
       'ncr:close']);
    const admin = user(['ADMINISTRATOR'], ['ncr:read']);
    expect(canViewNcr(admin)).toBe(true);
    expect(canManageNcr(admin)).toBe(false);
    expect(canVerifyNcr(admin)).toBe(false);
    expect(canCloseNcr(admin)).toBe(false);
    expect(canUpdateOwnCapa(inspector)).toBe(true);
    expect(canVerifyNcr(inspector)).toBe(false);
    expect(canCloseNcr(inspector)).toBe(false);
    expect(canVerifyNcr(qe)).toBe(true);
    expect(canCloseNcr(qe)).toBe(false);
    expect(canCloseNcr(qm)).toBe(true);
    expect(canVerifyNcr(user(['ADMINISTRATOR'],
      ['ncr:read', 'ncr:verify']))).toBe(false);
  });

  it('stack route + home entry, 5 tabs unchanged, theme guards', () => {
    expect(BOTTOM_TABS).toHaveLength(5);
    const root = path.join(__dirname, '..');
    const layout = fs.readFileSync(
      path.join(root, 'app/_layout.tsx'), 'utf8');
    expect(layout).toContain('name="ncr"');
    const home = fs.readFileSync(
      path.join(root, 'app/(tabs)/index.tsx'), 'utf8');
    expect(home).toContain("router.push('/ncr')");
    expect(home).toContain("t('home.ncr')"); // NCR / CAPA actions entry
    const screen = fs.readFileSync(
      path.join(root, 'app/ncr.tsx'), 'utf8');
    expect(screen).toContain('includeFontPadding: false');
    expect(screen).toContain('insets.bottom');
    expect(screen).toContain('lineHeight');
    expect(screen).toContain("t('ncr.subtitle')"); // …photo proof… subtitle
    // Shared industrial polish: 38px back + title/subtitle + right
    // Clear/count pill, KPI strip (QUEUED amber), 4-eyes badge,
    // segmented lists (only selected renders), framed green-check
    // empties, desktop-first 8D footer.
    expect(screen).toContain('width: 38, height: 38');
    expect(screen).toContain("clear ? t('ncr.clear')");
    expect(screen).toContain("t('ncr.openCount', { count: attention })");
    for (const kpi of ['ncr.kpiMyActions', 'ncr.kpiOpenNcrs', 'ncr.kpiQueued']) {
      expect(screen).toContain(`t('${kpi}')`);
    }
    expect(screen).toContain('amber: queued.length > 0');
    expect(screen).toContain('4-EYES');
    expect(screen).toContain("label: t('ncr.tabMyActions')");
    expect(screen).toContain("label: t('ncr.tabOpenNcrs')");
    expect(screen).toContain("tab === 'actions'");
    expect(screen).toContain('framedEmpty(');
    expect(screen).toContain('backgroundColor: C.okBg');
    expect(screen).toContain("t('ncr.footer')"); // desktop-first on the web portal
    // Offline queue / photo / complete logic stays wired as before.
    expect(screen).toContain('compressEvidencePhoto(');
    expect(screen).toContain('completeActionOfflineSafe(');
    expect(screen).toContain('flushQueue({ ownerId: user?.id, includeLegacy: true })');
    const lib = fs.readFileSync(
      path.join(root, 'src/lib/ncr.ts'), 'utf8');
    expect(lib).toContain('persistCapturedPhoto');
    expect(lib).toContain('flushQueue');
    const storage = fs.readFileSync(
      path.join(root, 'src/lib/storage.ts'), 'utf8');
    expect(storage).toContain('ncrQueue');
  });
});
