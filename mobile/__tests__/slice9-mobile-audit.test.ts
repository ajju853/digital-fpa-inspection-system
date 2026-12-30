/** Slice 9 mobile audit regressions:
 * - material-lot link must survive offline edit + sync (genealogy)
 * - photo-vault preview cache must not serve stale/cleared plaintext
 * - success/rejection must not delete an unrelated active draft
 * - gauge/checklist/camera strings localized hi/mr
 */
import * as fs from 'fs';
import * as path from 'path';
import {
  buildGradeBatchPatch, draftFingerprint, ensureClientIds,
  syncDraftInspection,
} from '../src/lib/offlineSync';
import { draftNeedsSync } from '../src/lib/pendingSync';
import { Draft } from '../src/lib/types';
import {
  PhotoFileSystem, clearPhotoPreviewCache, persistCapturedPhoto,
  photoPreviewCacheSize, resolvePhotoForUse,
} from '../src/lib/photoVault';
import { base64Decode, base64Encode, randomBytes } from '../src/lib/crypto';
import { translate } from '../src/i18n';
import { supersedeBarcodePhotos } from '../src/lib/barcodePhotos';

const read = (f: string) =>
  fs.readFileSync(path.join(__dirname, '..', f), 'utf8');
const MACHINE = '33333333-3333-4333-8333-333333333333';
const REV = '44444444-4444-4444-8444-444444444444';
const SERVER = '66666666-6666-4666-8666-666666666666';
const BATCH = '77777777-7777-4777-8777-777777777777';

function baseDraft(extra: Partial<Draft> = {}): Draft {
  return ensureClientIds({
    localId: 'slice9-1', batchLot: 'FREE-TEXT-LOT',
    machine: { id: MACHINE, name: 'Moulding 1' },
    revision: { id: REV, revision_code: 'A', is_current: true },
    barcodes: [], checkpoints: [], results: {}, photoUris: [],
    idempotencyKey: 'idem_slice9', updatedAt: 1000, ...extra,
  });
}

describe('material lot offline sync', () => {
  it('fingerprint + needsSync see a material-lot-only edit', () => {
    const before = baseDraft({ serverId: SERVER });
    const synced = { ...before, lastSyncedFingerprint: draftFingerprint(before) };
    const edited = { ...synced, materialBatchId: BATCH, internalLotCode: 'MAT-2026-0001' };
    expect(draftFingerprint(edited)).not.toBe(draftFingerprint(before));
    expect(draftNeedsSync(edited)).toBe(true);
  });

  it('grade/batch PATCH carries material_batch_id explicitly', () => {
    expect(buildGradeBatchPatch(baseDraft({ materialBatchId: BATCH })))
      .toMatchObject({ material_batch_id: BATCH });
    expect(buildGradeBatchPatch(baseDraft({ materialBatchId: null })))
      .toMatchObject({ material_batch_id: null });
  });

  it('sync resolves an offline-typed internal lot code and PATCHes the link', async () => {
    const calls: { method: string; path: string; body?: any }[] = [];
    let version = 3;
    const api = async (p: string, opts: any = {}): Promise<any> => {
      const method = opts.method ?? 'GET';
      calls.push({ method, path: p, body: opts.body });
      if (p.startsWith('/sqm/batches')) {
        return { data: [{ id: BATCH, internal_lot_code: 'MAT-2026-0001' }] };
      }
      if (method === 'GET') {
        return {
          id: SERVER, status: 'DRAFT', version, machine_id: MACHINE,
          part_revision_id: REV, batch_lot: 'FREE-TEXT-LOT',
          material_batch_id: null, checkpoints: [], barcodes: [], photos: [],
        };
      }
      version += 1;
      return { id: SERVER, status: 'DRAFT', version, barcodes: [] };
    };
    const draft = baseDraft({
      serverId: SERVER, version,
      materialBatchId: null, internalLotCode: 'MAT-2026-0001',
    });
    const res = await syncDraftInspection(
      draft, { api, uploadPhoto: async () => ({}) }, { submit: false });
    const patch = calls.find((c) => c.method === 'PATCH');
    expect(patch?.body.material_batch_id).toBe(BATCH);
    expect(res.draft.materialBatchId).toBe(BATCH);
  });

  it('sync refuses to silently drop an unresolvable offline lot code', async () => {
    const api = async (p: string, opts: any = {}): Promise<any> => {
      if (p.startsWith('/sqm/batches')) return { data: [] };
      return {
        id: SERVER, status: 'DRAFT', version: 1, machine_id: MACHINE,
        part_revision_id: REV, checkpoints: [], barcodes: [], photos: [],
      };
    };
    await expect(syncDraftInspection(
      baseDraft({ serverId: SERVER, internalLotCode: 'MAT-2026-9999' }),
      { api, uploadPhoto: async () => ({}) }, { submit: false },
    )).rejects.toThrow(/MAT-2026-9999/);
  });
});

class FakeFs implements PhotoFileSystem {
  documentDirectory = 'file:///docs/';
  cacheDirectory = 'file:///cache/';
  files = new Map<string, Uint8Array>();
  async makeDirectoryAsync() {}
  async getInfoAsync(uri: string) { return { exists: this.files.has(uri) }; }
  async readAsStringAsync(uri: string) {
    const d = this.files.get(uri);
    if (!d) throw new Error(`no such file ${uri}`);
    return base64Encode(d);
  }
  async writeAsStringAsync(uri: string, data: string) {
    this.files.set(uri, base64Decode(data));
  }
  async deleteAsync(uri: string) { this.files.delete(uri); }
}
const JPEG_A = new Uint8Array([0xff, 0xd8, 1, 1, 1, 0xff, 0xd9]);
const JPEG_B = new Uint8Array([0xff, 0xd8, 2, 2, 2, 2, 0xff, 0xd9]);

describe('photo vault preview cache', () => {
  afterEach(async () => { await clearPhotoPreviewCache(); });

  it('re-persisting same photo id never serves the stale preview', async () => {
    const fake = new FakeFs(); const key = randomBytes(32);
    const deps = { fs: fake, getKey: async () => key, getExistingKey: async () => key };
    fake.files.set('file:///cache/a.jpg', JPEG_A);
    const vaultUri = await persistCapturedPhoto(
      'file:///cache/a.jpg', 'slice9-photo', deps, { seedPreview: true });
    const first = await resolvePhotoForUse(vaultUri, deps, { preview: true });
    expect(fake.files.get(first.uri)).toEqual(JPEG_A);
    await first.cleanup();
    // Same clientPhotoId re-captured (retake / duplicate id): vault bytes
    // are replaced, preview must follow, not show the old evidence.
    fake.files.set('file:///cache/b.jpg', JPEG_B);
    await persistCapturedPhoto('file:///cache/b.jpg', 'slice9-photo', deps);
    const second = await resolvePhotoForUse(vaultUri, deps, { preview: true });
    expect(fake.files.get(second.uri)).toEqual(JPEG_B);
    await second.cleanup();
  });

  it('clear during in-flight preview decrypt does not repopulate cache', async () => {
    const fake = new FakeFs(); const key = randomBytes(32);
    fake.files.set('file:///cache/c.jpg', JPEG_A);
    const vaultUri = await persistCapturedPhoto('file:///cache/c.jpg', 'slice9-clear',
      { fs: fake, getKey: async () => key });
    let release!: () => void;
    const gate = new Promise<void>((r) => { release = r; });
    const deps = {
      fs: fake, getKey: async () => key,
      getExistingKey: async () => { await gate; return key; },
    };
    const pending = resolvePhotoForUse(vaultUri, deps, { preview: true });
    await clearPhotoPreviewCache(); // logout wipe mid-decrypt
    release();
    const resolved = await pending.catch(() => null);
    if (resolved) await resolved.cleanup();
    expect(photoPreviewCacheSize()).toBe(0);
    const temps = [...fake.files.keys()]
      .filter((u) => u.startsWith('file:///cache/slice9-clear-'));
    expect(temps).toEqual([]);
  });
});

describe('result screens + i18n', () => {
  it('success/rejection do not clear an unrelated active draft', () => {
    expect(read('app/success.tsx')).not.toContain('setDraft(null)');
    expect(read('app/rejection.tsx')).not.toContain('setDraft(null)');
  });

  it('gauge/checklist/camera strings exist in hi/mr and differ from en', () => {
    const keys = [
      'flow.gauge.required', 'flow.gauge.selected', 'flow.gauge.clearSelection',
      'flow.gauge.scan', 'flow.gauge.hideScanner', 'flow.gauge.retryLoad',
      'flow.checklist.title', 'flow.camera.openAttachedA11y',
    ] as const;
    for (const k of keys) {
      expect(translate('en', k as any)).not.toBe(k);
      expect(translate('hi', k as any)).not.toBe(translate('en', k as any));
      expect(translate('mr', k as any)).not.toBe(translate('en', k as any));
    }
    expect(read('app/checklist.tsx')).not.toContain('title="Inspection checklist"');
    expect(read('app/checkpoint/[id].tsx')).not.toContain('title="Clear gauge selection"');
  });
});

describe('barcode label retake', () => {
  it('supersedes earlier same-type photos and tombstones server ones', () => {
    const draft = baseDraft({
      photoUris: [
        { uri: 'file:///vault/old.enc', photo_type: 'BARCODE_INTERNAL',
          clientPhotoId: 'old-1', serverPhotoId: 'srv-old' },
        { uri: 'file:///vault/ext.enc', photo_type: 'BARCODE_EXTERNAL',
          clientPhotoId: 'ext-1', serverPhotoId: 'srv-ext' },
        { uri: 'file:///vault/cp.enc', photo_type: 'CHECKPOINT',
          clientPhotoId: 'cp-1' },
      ],
    });
    const { draft: next, supersededUris } =
      supersedeBarcodePhotos(draft, 'BARCODE_INTERNAL');
    expect(supersededUris).toEqual(['file:///vault/old.enc']);
    expect(next.photoUris.map((p) => p.photo_type))
      .toEqual(['BARCODE_EXTERNAL', 'CHECKPOINT']);
    expect(next.deletedServerPhotoIds).toEqual(['srv-old']);
    // Non-barcode evidence is never superseded.
    expect(supersedeBarcodePhotos(draft, 'CHECKPOINT').draft).toBe(draft);
  });
});
