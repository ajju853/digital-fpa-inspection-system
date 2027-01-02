/**
 * E2E offline-sync gap regressions (area 5/10):
 * 1. Create applied server-side but response lost, then the inspector
 *    edits batch/machine before retry. The create Idempotency-Key hash
 *    no longer matches, so the backend answers 422 IDEMPOTENCY_KEY_REUSE
 *    forever — sync must recover via the client UUID instead of being
 *    permanently stuck (batch edit) and must surface a 409 conflict
 *    (machine edit), never submit the old record.
 * 2. Photo-vault migration failing part-way must keep already-migrated
 *    photos (their plaintext cache sources are already deleted).
 * 3. Vault decrypt temps must be unique per resolve (preview cleanup
 *    must not delete an in-flight upload temp) and vault file names
 *    must not escape the vault directory.
 * 4. Deterministic 4xx outbox failures (422 incomplete etc.) become
 *    conflict immediately instead of 8 FIFO-blocking retries; transient
 *    failures (network/429/5xx) keep backoff retry.
 * 5. Sync serialization lock: submit/syncNow/logout can never overlap.
 */
import {
  createSyncLock, ensureClientIds, syncDraftInspection,
} from '../src/lib/offlineSync';
import { drain, enqueue, markFailed, OutboxOp } from '../src/lib/outbox';
import {
  PhotoFileSystem, migrateDraftPhotos, persistCapturedPhoto,
  resolvePhotoForUse,
} from '../src/lib/photoVault';
import { base64Decode, base64Encode, randomBytes } from '../src/lib/crypto';
import { Draft } from '../src/lib/types';

const CP1 = '11111111-1111-4111-8111-111111111111';
const MACHINE = '33333333-3333-4333-8333-333333333333';
const MACHINE2 = '77777777-7777-4777-8777-777777777777';
const REV = '44444444-4444-4444-8444-444444444444';

function draft(): Draft {
  return ensureClientIds({
    localId: 'draft_gap_1', batchLot: 'LOT-1',
    machine: { id: MACHINE, name: 'Moulding 1' },
    revision: { id: REV, revision_code: 'A', is_current: true },
    barcodes: [{ barcode_type: 'INTERNAL', value: 'INT-1', scan_source: 'SCAN' }],
    checkpoints: [{
      checkpoint_id: CP1, code: 'CP01', label: 'Surface',
      is_enabled: true, is_required: true, sort_order: 1,
    }],
    results: { [CP1]: { checkpoint_id: CP1, result_value: 'OK' } },
    photoUris: [],
    idempotencyKey: 'idem_gap1', updatedAt: 1000, queuedSubmit: true,
  });
}

/** Backend-faithful create idempotency: same key + different payload
 * hash = 422 IDEMPOTENCY_KEY_REUSE (routers_inspections.py). */
class MockServer {
  inspection: any = null;
  idem = new Map<string, string>();
  loseCreateResponse = true;
  submits = 0;
  private err(status: number, code: string, message: string) {
    return Object.assign(new Error(message), { status, code });
  }
  private out() {
    return { ...this.inspection, photos: [] };
  }
  api = async (path: string, opts: any = {}): Promise<any> => {
    const method = opts.method ?? 'GET';
    const body = opts.body ?? {};
    if (method === 'POST' && path === '/inspections') {
      const hash = JSON.stringify(body);
      const seen = opts.idempotencyKey
        ? this.idem.get(opts.idempotencyKey) : undefined;
      if (seen !== undefined && seen !== hash) {
        throw this.err(422, 'IDEMPOTENCY_KEY_REUSE',
          'Idempotency-Key already used with a different payload');
      }
      if (seen === hash) return this.out();
      this.inspection = {
        id: body.id, status: 'DRAFT', version: 1,
        machine_id: body.machine_id, part_revision_id: body.part_revision_id,
        batch_lot: body.batch_lot, surface_grade_id: null, barcodes: [],
        checkpoints: [{
          checkpoint_id: CP1, code: 'CP01', label: 'Surface',
          is_enabled: true, is_required: true, sort_order: 1,
        }],
      };
      if (opts.idempotencyKey) this.idem.set(opts.idempotencyKey, hash);
      if (this.loseCreateResponse) {
        this.loseCreateResponse = false;
        throw this.err(0, 'NETWORK', 'Cannot reach server');
      }
      return this.out();
    }
    const m = path.match(/^\/inspections\/([^/]+)(\/.*)?$/);
    if (!m || !this.inspection || m[1] !== this.inspection.id) {
      throw this.err(404, 'NOT_FOUND', 'not found');
    }
    const sub = m[2] ?? '';
    if (method === 'GET' && sub === '') return this.out();
    if (this.inspection.status !== 'DRAFT') {
      throw this.err(409, 'CONFLICT', 'submitted records are immutable');
    }
    if (body.expected_version != null
      && body.expected_version !== this.inspection.version) {
      throw this.err(409, 'CONFLICT', 'Version conflict; reload latest');
    }
    this.inspection.version += 1;
    if (method === 'PATCH') {
      this.inspection.batch_lot = body.batch_lot;
      this.inspection.surface_grade_id = body.surface_grade_id;
    }
    if (method === 'POST' && sub === '/submit') {
      this.submits += 1;
      this.inspection.status = 'UNDER_REVIEW';
      return {
        id: this.inspection.id, status: 'UNDER_REVIEW',
        inspection_number: 'FPA-2026-000009',
        version: this.inspection.version,
      };
    }
    return this.out();
  };
  uploadPhoto = async (): Promise<any> => ({});
}

describe('create replay after lost response + local edit', () => {
  it('batch edit before retry recovers via client UUID and submits once', async () => {
    const server = new MockServer();
    let latest = draft();
    await expect(syncDraftInspection(latest, {
      api: server.api, uploadPhoto: server.uploadPhoto,
      onProgress: (d) => { latest = d; },
    }, { submit: true })).rejects.toMatchObject({ status: 0 });
    expect(server.inspection).not.toBeNull(); // create DID apply
    expect(latest.serverId).toBeUndefined(); // but response was lost

    const edited = { ...latest, batchLot: 'LOT-2' };
    const res = await syncDraftInspection(edited, {
      api: server.api, uploadPhoto: server.uploadPhoto,
    }, { submit: true });
    expect(res.submitted).toBe(true);
    expect(server.inspection.batch_lot).toBe('LOT-2'); // PATCH applied edit
    expect(server.submits).toBe(1);
  });

  it('409 different batch_lot on create recovers via client UUID, PATCH applies edit', async () => {
    // Backend rule (816d454): same client UUID + edited batch_lot is
    // a hard 409, never a silent 201 dropping traceability. Sync
    // must load the record and let the PATCH step apply the edit —
    // not stay stuck on the 409 forever.
    const server = new MockServer();
    server.loseCreateResponse = false;
    const d = draft();
    server.inspection = {
      id: d.clientInspectionId, status: 'DRAFT', version: 1,
      machine_id: MACHINE, part_revision_id: REV,
      batch_lot: 'LOT-1', surface_grade_id: null, barcodes: [],
      checkpoints: [{
        checkpoint_id: CP1, code: 'CP01', label: 'Surface',
        is_enabled: true, is_required: true, sort_order: 1,
      }],
    };
    const api = async (path: string, opts: any = {}): Promise<any> => {
      if ((opts.method ?? 'GET') === 'POST' && path === '/inspections') {
        throw Object.assign(
          new Error('Inspection id already exists with different batch_lot'),
          { status: 409, code: 'CONFLICT' });
      }
      return server.api(path, opts);
    };
    const res = await syncDraftInspection(
      { ...d, batchLot: 'LOT-2' },
      { api, uploadPhoto: server.uploadPhoto }, { submit: true });
    expect(res.submitted).toBe(true);
    expect(server.inspection.batch_lot).toBe('LOT-2');
    expect(server.submits).toBe(1);
  });

  it('machine edit before retry surfaces 409 conflict, never 422-stuck', async () => {
    const server = new MockServer();
    let latest = draft();
    await expect(syncDraftInspection(latest, {
      api: server.api, uploadPhoto: server.uploadPhoto,
      onProgress: (d) => { latest = d; },
    }, { submit: true })).rejects.toMatchObject({ status: 0 });

    const edited = {
      ...latest, machine: { id: MACHINE2, name: 'Other' },
    };
    await expect(syncDraftInspection(edited, {
      api: server.api, uploadPhoto: server.uploadPhoto,
    }, { submit: true })).rejects.toMatchObject({ status: 409 });
    expect(server.submits).toBe(0);
    expect(server.inspection.machine_id).toBe(MACHINE);
  });
});

class FakeFs implements PhotoFileSystem {
  documentDirectory = 'file:///data/app/documents/';
  cacheDirectory = 'file:///data/app/cache/';
  files = new Map<string, Uint8Array>();
  failWritesFor = '';
  async makeDirectoryAsync() {}
  async getInfoAsync(uri: string) { return { exists: this.files.has(uri) }; }
  async readAsStringAsync(uri: string) {
    const d = this.files.get(uri);
    if (!d) throw new Error(`no such file ${uri}`);
    return base64Encode(d);
  }
  async writeAsStringAsync(uri: string, data: string) {
    if (this.failWritesFor && uri.includes(this.failWritesFor)) {
      throw new Error('disk full');
    }
    this.files.set(uri, base64Decode(data));
  }
  async deleteAsync(uri: string) { this.files.delete(uri); }
}
const JPEG = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 1, 2, 0xff, 0xd9]);

describe('photo vault gaps', () => {
  it('migration failure part-way keeps already-migrated photos', async () => {
    const fs = new FakeFs();
    const key = randomBytes(32);
    const deps = { fs, getKey: async () => key, getExistingKey: async () => key };
    const uri1 = `${fs.cacheDirectory}a.jpg`;
    const uri2 = `${fs.cacheDirectory}b.jpg`;
    fs.files.set(uri1, JPEG); fs.files.set(uri2, JPEG);
    fs.failWritesFor = 'photo-b'; // second vault write hits disk-full
    const d = {
      localId: 'd1', batchLot: '', barcodes: [], checkpoints: [], results: {},
      idempotencyKey: 'k', updatedAt: 1,
      photoUris: [
        { uri: uri1, photo_type: 'GENERAL', clientPhotoId: 'photo-a' },
        { uri: uri2, photo_type: 'GENERAL', clientPhotoId: 'photo-b' },
      ],
    } as Draft;
    const result = await migrateDraftPhotos([d], deps);
    // First photo migrated AND reported as such — its cache source is
    // already deleted, so discarding this progress would lose it.
    expect(result.migrated).toBe(1);
    expect(result.drafts[0].photoUris[0].uri).toContain('/fpa-photo-vault/photo-a.enc');
    expect(fs.files.has(uri1)).toBe(false);
    // Second stays legacy (source intact) and the failure is reported.
    expect(result.drafts[0].photoUris[1].uri).toBe(uri2);
    expect(fs.files.has(uri2)).toBe(true);
    expect(result.errors).toHaveLength(1);
    expect(result.errors[0]).toContain('disk full');
  });

  it('decrypt temps are unique per resolve; cleanup cannot kill a peer', async () => {
    const fs = new FakeFs();
    const key = randomBytes(32);
    const deps = { fs, getKey: async () => key, getExistingKey: async () => key };
    const src = `${fs.cacheDirectory}c.jpg`;
    fs.files.set(src, JPEG);
    const vaultUri = await persistCapturedPhoto(src, 'photo-c', deps);
    const preview = await resolvePhotoForUse(vaultUri, deps);
    const upload = await resolvePhotoForUse(vaultUri, deps);
    expect(preview.uri).not.toBe(upload.uri);
    await preview.cleanup();
    expect(fs.files.has(upload.uri)).toBe(true);
    expect(fs.files.get(upload.uri)).toEqual(JPEG);
    await upload.cleanup();
  });

  it('vault file name cannot escape the vault directory', async () => {
    const fs = new FakeFs();
    const key = randomBytes(32);
    const deps = { fs, getKey: async () => key };
    const src = `${fs.cacheDirectory}d.jpg`;
    fs.files.set(src, JPEG);
    const vaultUri = await persistCapturedPhoto(src, '../../evil', deps);
    expect(vaultUri.startsWith(
      'file:///data/app/documents/fpa-photo-vault/')).toBe(true);
    expect(vaultUri).not.toContain('..');
  });
});

describe('outbox deterministic failures', () => {
  const base = (key: string, localId = 'loc1') => ({
    id: `id_${key}`, kind: 'submit_inspection' as const,
    inspectionLocalId: localId, idempotencyKey: key, payload: {},
  });
  it('422/403/404 become conflict immediately; transient keep retrying', () => {
    for (const status of [400, 401, 403, 404, 422]) {
      const q = markFailed(enqueue([], base(`k${status}`), 0),
        `id_k${status}`, 'rejected', status, 0);
      expect(q[0].state).toBe('conflict');
    }
    for (const status of [0, 408, 429, 500, 503]) {
      const q = markFailed(enqueue([], base(`t${status}`), 0),
        `id_t${status}`, 'transient', status, 0);
      expect(q[0].state).toBe('queued');
      expect(q[0].nextAttemptAt).toBeGreaterThan(0);
    }
    const noStatus = markFailed(enqueue([], base('ns'), 0),
      'id_ns', 'network', undefined, 0);
    expect(noStatus[0].state).toBe('queued');
  });

  it('a 422-poisoned op does not block later drafts in the same drain', async () => {
    let q: OutboxOp[] = enqueue(
      enqueue([], base('poison', 'locA'), 0), base('good', 'locB'), 1);
    const exec = async (op: OutboxOp) => {
      if (op.idempotencyKey === 'poison') {
        throw Object.assign(new Error('incomplete'), { status: 422 });
      }
    };
    const first = await drain(q, exec, 100);
    expect(first.queue.find((o) => o.idempotencyKey === 'poison')?.state)
      .toBe('conflict');
    // Scope-3 audit: the good draft syncs in the SAME drain instead of
    // waiting for the user to tap Sync again.
    expect(first.sent).toBe(1);
    const second = await drain(first.queue, exec, 200);
    expect(second.sent).toBe(0);
    expect(second.queue).toHaveLength(1); // conflict retained for review
    q = second.queue;
    expect(q[0].state).toBe('conflict');
  });
});

describe('sync serialization lock', () => {
  it('serializes overlapping runs and releases after errors', async () => {
    const lock = createSyncLock();
    const order: string[] = [];
    const slow = lock.run(async () => {
      order.push('a-start');
      await new Promise((r) => { setTimeout(r, 20); });
      order.push('a-end');
      return 'a';
    });
    const failing = lock.run(async () => {
      order.push('b');
      throw new Error('boom');
    });
    const after = lock.run(async () => { order.push('c'); return 'c'; });
    await expect(slow).resolves.toBe('a');
    await expect(failing).rejects.toThrow('boom');
    await expect(after).resolves.toBe('c');
    expect(order).toEqual(['a-start', 'a-end', 'b', 'c']);
  });

  it('store routes submit/syncNow/logout through the lock', () => {
    // eslint-disable-next-line @typescript-eslint/no-var-requires
    const fs = require('fs'); const path = require('path');
    const store = fs.readFileSync(
      path.join(__dirname, '../src/lib/store.tsx'), 'utf8');
    expect(store).toContain('createSyncLock');
    expect(store).toContain('syncLockRef.current.run');
    expect(store).toContain('logoutInProgressRef');
  });
});
