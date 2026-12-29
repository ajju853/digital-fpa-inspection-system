/**
 * Security regression tests — SEC-FPA-001/003/013/015/027/030/031
 * (mobile). Each describe pins the fixed behaviour so the finding
 * cannot silently regress.
 */
jest.mock('react-native', () => ({ Platform: { OS: 'android' } }));
jest.mock('expo-secure-store', () => {
  const store = new Map<string, string>();
  return {
    WHEN_UNLOCKED_THIS_DEVICE_ONLY: 'whenUnlockedThisDeviceOnly',
    getItemAsync: async (k: string) => store.get(k) ?? null,
    setItemAsync: async (k: string, v: string) => { store.set(k, v); },
    deleteItemAsync: async (k: string) => { store.delete(k); },
    __store: store,
  };
});
jest.mock('@react-native-async-storage/async-storage', () => {
  const store = new Map<string, string>();
  return {
    __esModule: true,
    default: {
      getItem: async (k: string) => store.get(k) ?? null,
      setItem: async (k: string, v: string) => { store.set(k, v); },
      removeItem: async (k: string) => { store.delete(k); },
      multiRemove: async (ks: string[]) => { ks.forEach((k) => store.delete(k)); },
      __store: store,
    },
  };
});

import * as fs from 'fs';
import * as path from 'path';
import { validateServerUrl } from '../src/lib/validate';
import { serverImageSource } from '../src/lib/authImage';
import {
  isAllowedPreviewUri, safeParamText, validBarcodeStep, validPhotoType,
  validResultStatus, validReturnTo, validUuidParam,
} from '../src/lib/deeplink';
import {
  aes256CtrCrypt, base64Decode, base64Encode, decryptEnvelope,
  encryptToEnvelope, hmacSha256, randomBytes, utf8Encode,
} from '../src/lib/crypto';
import {
  PhotoFileSystem, deleteRawPhotoCache, isVaultUri, migrateDraftPhotos,
  persistCapturedPhoto, resolvePhotoForUse,
} from '../src/lib/photoVault';
import { ensureClientIds, syncDraftInspection } from '../src/lib/offlineSync';
import { Draft } from '../src/lib/types';

function freshStorage() {
  jest.resetModules();
  // eslint-disable-next-line @typescript-eslint/no-var-requires
  const storage = require('../src/lib/storage');
  // eslint-disable-next-line @typescript-eslint/no-var-requires
  const secure = require('expo-secure-store');
  // eslint-disable-next-line @typescript-eslint/no-var-requires
  const asyncStore = require('@react-native-async-storage/async-storage').default;
  secure.__store.clear(); asyncStore.__store.clear();
  return { storage, secure, asyncStore };
}

describe('SEC-FPA-001: production HTTPS-only server URL', () => {
  it('rejects http LAN / public http in production, allows https + loopback', () => {
    const prod = { devBuild: false };
    expect(validateServerUrl('http://192.168.1.20:8000/api/v1', prod).ok).toBe(false);
    expect(validateServerUrl('http://10.0.0.5:8000/api/v1', prod).ok).toBe(false);
    expect(validateServerUrl('http://172.16.0.9:8000/api/v1', prod).ok).toBe(false);
    expect(validateServerUrl('http://fpa.example.com/api/v1', prod).ok).toBe(false);
    expect(validateServerUrl('https://fpa.example.com/api/v1', prod).ok).toBe(true);
    expect(validateServerUrl('http://localhost:8000/api/v1', prod).ok).toBe(true);
    expect(validateServerUrl('http://10.0.2.2:8000/api/v1', prod).ok).toBe(true);
    expect(validateServerUrl('ftp://fpa.example.com', prod).ok).toBe(false);
    expect(validateServerUrl('https://user:pass@fpa.example.com', prod).ok).toBe(false);
  });
  it('dev builds keep the documented LAN workflow', () => {
    const dev = { devBuild: true };
    expect(validateServerUrl('http://192.168.1.20:8000/api/v1', dev).ok).toBe(true);
    expect(validateServerUrl('http://fpa.example.com/api/v1', dev).ok).toBe(false);
  });
  it('setBase validates too; a saved http-LAN URL is not honoured in prod', async () => {
    const { asyncStore } = freshStorage();
    // eslint-disable-next-line @typescript-eslint/no-var-requires
    const api = require('../src/lib/api');
    await expect(api.setBase('http://192.168.1.20:8000/api/v1'))
      .rejects.toThrow(/HTTPS is required/);
    asyncStore.__store.set('fpa_server_url', 'http://192.168.1.20:8000/api/v1');
    await expect(api.getBase()).resolves.not.toContain('192.168');
  });
  it('settings host change (incl. pre-login) needs explicit confirmation; cleartext off', () => {
    const settings = fs.readFileSync(
      path.join(__dirname, '../app/settings.tsx'), 'utf8');
    expect(settings).toContain("t('settings.changeServerQ')");
    expect(settings).toContain("t('settings.changeServerBodyGuest'");
    expect(settings).toContain("t('settings.changeServerBodyUser'");
    const coreEn = fs.readFileSync(
      path.join(__dirname, '../src/i18n/fragments/core.ts'), 'utf8');
    expect(coreEn).toContain('"settings.changeServerQ": "Change server?"');
    expect(coreEn).toContain('Your next sign-in username and password will be sent to the new server');
    const appJson = JSON.parse(fs.readFileSync(
      path.join(__dirname, '../app.json'), 'utf8'));
    expect(appJson.expo.android.usesCleartextTraffic).toBe(false);
    expect(appJson.expo.ios.infoPlist.NSAppTransportSecurity
      .NSAllowsArbitraryLoads).toBe(false);
  });
});

describe('SEC-FPA-013/031: offline envelope downgrade + identity binding', () => {
  it('envelope MAC is bound to the record identity (AAD)', () => {
    const key = randomBytes(32);
    const env = encryptToEnvelope(key, '{"a":1}', 'fpa_drafts_v1');
    expect(env.v).toBe(3);
    expect(decryptEnvelope(key, env, 'fpa_drafts_v1')).toBe('{"a":1}');
    expect(() => decryptEnvelope(key, env, 'fpa_outbox_v1')).toThrow();
    expect(() => decryptEnvelope(key, { ...env, aad: 'fpa_outbox_v1' },
      'fpa_outbox_v1')).toThrow();
  });
  it('record swapped into another slot is rejected by storage', async () => {
    const { storage, asyncStore } = freshStorage();
    await storage.setJSON(storage.KEYS.drafts, [{ localId: 'd1' }]);
    const raw = asyncStore.__store.get(storage.KEYS.drafts);
    asyncStore.__store.set(storage.KEYS.outbox, raw); // swap attack
    await expect(storage.getJSON(storage.KEYS.outbox, [])).resolves.toEqual([]);
    await expect(storage.getJSON(storage.KEYS.drafts, []))
      .resolves.toEqual([{ localId: 'd1' }]);
  });
  it('plaintext sensitive record is rejected and removed', async () => {
    const { storage, asyncStore } = freshStorage();
    asyncStore.__store.set(storage.KEYS.userCache,
      JSON.stringify({ id: 'attacker', roles: ['ADMIN'] }));
    await expect(storage.getJSON(storage.KEYS.userCache, null))
      .resolves.toBeNull();
    expect(asyncStore.__store.has(storage.KEYS.userCache)).toBe(false);
  });
  it('legacy v2 envelope still reads and migrates to v3 (no vault breakage)', async () => {
    const { storage, secure, asyncStore } = freshStorage();
    // Seed a master key + hand-craft a v2 (pre-AAD) envelope.
    const master = randomBytes(32);
    secure.__store.set('fpa_offline_key_v2', base64Encode(master));
    const derive = (label: string) => hmacSha256(master, utf8Encode(label));
    const iv = randomBytes(16);
    const ct = aes256CtrCrypt(derive('fpa-offline-enc-v2'), iv,
      utf8Encode(JSON.stringify([{ localId: 'legacy' }])));
    const domain = utf8Encode('fpa-offline-v2');
    const macInput = new Uint8Array(domain.length + iv.length + ct.length);
    macInput.set(domain, 0); macInput.set(iv, domain.length);
    macInput.set(ct, domain.length + iv.length);
    const mac = hmacSha256(derive('fpa-offline-mac-v2'), macInput);
    asyncStore.__store.set(storage.KEYS.drafts, JSON.stringify({
      v: 2, iv: base64Encode(iv), ct: base64Encode(ct),
      mac: base64Encode(mac),
    }));
    await expect(storage.getJSON(storage.KEYS.drafts, []))
      .resolves.toEqual([{ localId: 'legacy' }]);
    const migrated = JSON.parse(asyncStore.__store.get(storage.KEYS.drafts));
    expect(migrated.v).toBe(3);
    expect(migrated.aad).toBe(storage.KEYS.drafts);
  });
});

class FakeFs implements PhotoFileSystem {
  documentDirectory = 'file:///data/app/documents/';
  cacheDirectory = 'file:///data/app/cache/';
  files = new Map<string, Uint8Array>();
  async makeDirectoryAsync() { /* noop */ }
  async getInfoAsync(uri: string) { return { exists: this.files.has(uri) }; }
  async readAsStringAsync(uri: string) {
    const d = this.files.get(uri);
    if (!d) throw new Error('missing');
    return base64Encode(d);
  }
  async writeAsStringAsync(uri: string, data: string) {
    this.files.set(uri, base64Decode(data));
  }
  async deleteAsync(uri: string) { this.files.delete(uri); }
}
const JPEG = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 9, 8, 7, 0xff, 0xd9]);

describe('SEC-FPA-015/031: photo vault identity + raw cache deletion', () => {
  it('vault file swapped/renamed to another photo id is rejected', async () => {
    const f = new FakeFs();
    const deps = { fs: f, getKey: async () => randomBytes(32) };
    const key = await deps.getKey();
    const fixed = { fs: f, getKey: async () => key };
    f.files.set(`${f.cacheDirectory}a.jpg`, JPEG);
    const vaultUri = await persistCapturedPhoto(
      `${f.cacheDirectory}a.jpg`, 'photo-a', fixed);
    const sealed = f.files.get(vaultUri) as Uint8Array;
    const swapped = vaultUri.replace('photo-a', 'photo-b');
    f.files.set(swapped, sealed);
    await expect(resolvePhotoForUse(swapped, fixed)).rejects.toThrow();
    const ok = await resolvePhotoForUse(vaultUri, fixed);
    expect(f.files.get(ok.uri)).toEqual(JPEG);
    await ok.cleanup();
    expect(f.files.has(ok.uri)).toBe(false); // plaintext temp deleted
  });
  it('deleteRawPhotoCache removes raw captures, never vault files', async () => {
    const f = new FakeFs();
    const key = randomBytes(32);
    const deps = { fs: f, getKey: async () => key };
    f.files.set(`${f.cacheDirectory}raw.jpg`, JPEG);
    f.files.set(`${f.cacheDirectory}compressed.jpg`, JPEG);
    const vaultUri = await persistCapturedPhoto(
      `${f.cacheDirectory}compressed.jpg`, 'photo-c', deps);
    await deleteRawPhotoCache(`${f.cacheDirectory}raw.jpg`, deps);
    expect(f.files.has(`${f.cacheDirectory}raw.jpg`)).toBe(false);
    await deleteRawPhotoCache(vaultUri, deps);
    expect(f.files.has(vaultUri)).toBe(true);
  });
  it('uploaded legacy photo with surviving plaintext cache is vaulted', async () => {
    const f = new FakeFs();
    const deps = { fs: f, getKey: async () => randomBytes(32) };
    const legacy = `${f.cacheDirectory}uploaded.jpg`;
    f.files.set(legacy, JPEG);
    const draft = {
      localId: 'd1', batchLot: '', barcodes: [], checkpoints: [],
      results: {}, idempotencyKey: 'k', updatedAt: 1,
      photoUris: [{ uri: legacy, photo_type: 'GENERAL', serverPhotoId: 'srv1', clientPhotoId: 'p-up' }],
    } as Draft;
    const result = await migrateDraftPhotos([draft], deps);
    expect(isVaultUri(result.drafts[0].photoUris[0].uri)).toBe(true);
    expect(f.files.has(legacy)).toBe(false);
  });
});

describe('SEC-FPA-027: authenticated server images', () => {
  const base = 'https://fpa.example.com/api/v1';
  it('attaches Bearer only on the API origin', () => {
    expect(serverImageSource('/photos/1/content', base, 'tok'))
      .toEqual({
        uri: 'https://fpa.example.com/api/v1/photos/1/content',
        headers: { Authorization: 'Bearer tok' },
      });
    expect(serverImageSource('https://fpa.example.com/x.jpg', base, 'tok')
      ?.headers).toEqual({ Authorization: 'Bearer tok' });
  });
  it('refuses other-origin images outright (no token leak, no load)', () => {
    expect(serverImageSource('https://evil.example/x.jpg', base, 'tok'))
      .toBeNull();
    expect(serverImageSource('http://fpa.example.com/x.jpg', base, 'tok'))
      .toBeNull();
    expect(serverImageSource('', base, 'tok')).toBeNull();
  });
  it('detail/grades/preview render through AuthImage/VaultImage auth path', () => {
    const detail = fs.readFileSync(
      path.join(__dirname, '../app/detail/[id].tsx'), 'utf8');
    const grades = fs.readFileSync(
      path.join(__dirname, '../app/grades.tsx'), 'utf8');
    expect(detail).toContain('<AuthImage');
    expect(grades).toContain('<AuthImage');
    expect(detail).not.toContain('<Image source');
    expect(grades).not.toContain('<Image source');
  });
});

describe('SEC-FPA-030: deep-link param allowlists', () => {
  it('ids are UUID-only (no path injection into API URLs)', () => {
    expect(validUuidParam('../../auth/users')).toBeNull();
    expect(validUuidParam('11111111-1111-4111-8111-111111111111'))
      .toBe('11111111-1111-4111-8111-111111111111');
    expect(validUuidParam(undefined)).toBeNull();
  });
  it('enums are allowlisted', () => {
    expect(validPhotoType('CHECKPOINT')).toBe('CHECKPOINT');
    expect(validPhotoType('GOLDEN_COMPARISON')).toBe('GENERAL');
    expect(validPhotoType('../../x')).toBe('GENERAL');
    expect(validReturnTo('/barcode-photos')).toBe('/barcode-photos');
    expect(validReturnTo('/settings')).toBeNull();
    expect(validBarcodeStep('2')).toBe(2);
    expect(validBarcodeStep('99')).toBe(1);
    expect(validResultStatus('APPROVED')).toBe('APPROVED');
    expect(validResultStatus('approved ')).toBe('UNKNOWN');
    expect(validResultStatus('HACKED')).toBe('UNKNOWN');
  });
  it('preview URI allowlist: vault/cache/API only, no arbitrary files', () => {
    expect(isAllowedPreviewUri(
      'file:///data/app/documents/fpa-photo-vault/p1.enc')).toBe(true);
    expect(isAllowedPreviewUri('file:///data/app/cache/cam.jpg')).toBe(true);
    expect(isAllowedPreviewUri('https://fpa.example.com/api/v1/photos/1/content'))
      .toBe(true); // origin enforced by AuthImage
    expect(isAllowedPreviewUri('file:///data/app/documents/secret.db'))
      .toBe(false);
    expect(isAllowedPreviewUri('file:///etc/passwd')).toBe(false);
    expect(isAllowedPreviewUri('file:///data/app/cache/../documents/x.jpg'))
      .toBe(false);
    expect(isAllowedPreviewUri('javascript:alert(1)')).toBe(false);
    expect(safeParamText('a'.repeat(500), 64)).toHaveLength(64);
  });
});

describe('SEC-FPA-003: no blind 409 retry over concurrent edits', () => {
  const CP1 = '11111111-1111-4111-8111-111111111111';
  const SERVER_ID = '99999999-9999-4999-8999-999999999999';
  const draft = (): Draft => ensureClientIds({
    localId: 'd1', serverId: SERVER_ID, version: 5, batchLot: 'LOT-1',
    machine: { id: '33333333-3333-4333-8333-333333333333', name: 'M1' },
    revision: { id: '44444444-4444-4444-8444-444444444444', revision_code: 'A', is_current: true },
    barcodes: [{ barcode_type: 'INTERNAL', value: 'INT-1', scan_source: 'SCAN' }],
    checkpoints: [{ checkpoint_id: CP1, code: 'CP01', label: 'Surface', is_enabled: true, is_required: true, sort_order: 1 }],
    results: { [CP1]: { checkpoint_id: CP1, result_value: 'OK' } },
    photoUris: [], idempotencyKey: 'idem-sec003', updatedAt: 1,
    queuedSubmit: true,
  } as Draft);
  const serverRecord = (over: Record<string, unknown> = {}) => ({
    id: SERVER_ID, status: 'DRAFT', version: 5,
    machine_id: '33333333-3333-4333-8333-333333333333',
    part_revision_id: '44444444-4444-4444-8444-444444444444',
    batch_lot: 'LOT-1', surface_grade_id: null,
    checkpoints: [{ checkpoint_id: CP1, code: 'CP01', label: 'Surface', is_enabled: true, is_required: true, sort_order: 1 }],
    results: [], barcodes: [], photos: [], ...over,
  });

  it('concurrent server edit -> conflict surfaced, mutation NOT re-sent', async () => {
    const calls: string[] = [];
    let gets = 0;
    const api = async (p: string, opts: any = {}) => {
      calls.push(`${opts.method ?? 'GET'} ${p}`);
      if ((opts.method ?? 'GET') === 'GET') {
        gets += 1;
        // Second read (after the 409): someone else changed the barcode.
        return gets === 1 ? serverRecord()
          : serverRecord({
            version: 6,
            barcodes: [{ barcode_type: 'INTERNAL', value: 'OTHER-USER', scan_source: 'SCAN' }],
          });
      }
      if (p.endsWith('/checkpoints')) {
        throw Object.assign(new Error('Version conflict'), { status: 409 });
      }
      throw new Error(`unexpected ${p}`);
    };
    await expect(syncDraftInspection(draft(),
      { api: api as any, uploadPhoto: async () => ({}) }, { submit: true }))
      .rejects.toMatchObject({ status: 409 });
    // Exactly one checkpoints PUT (the rejected one) — no blind overwrite,
    // and submit was never attempted.
    expect(calls.filter((c) => c.includes('/checkpoints'))).toHaveLength(1);
    expect(calls.some((c) => c.includes('/submit'))).toBe(false);
  });

  it('pure version drift (content unchanged) still retries and submits', async () => {
    let version = 5;
    let checkpointPuts = 0;
    const api = async (p: string, opts: any = {}) => {
      const method = opts.method ?? 'GET';
      if (method === 'GET') return serverRecord({ version });
      if (p.endsWith('/checkpoints')) {
        checkpointPuts += 1;
        if (checkpointPuts === 1) {
          version = 6; // drift only — content identical
          throw Object.assign(new Error('Version conflict'), { status: 409 });
        }
        version += 1; return { version };
      }
      if (p.endsWith('/submit')) {
        return { version: version + 1, status: 'UNDER_REVIEW', inspection_number: 'FPA-1', status_reasons: [] };
      }
      version += 1;
      return { version, barcodes: [] };
    };
    const res = await syncDraftInspection(draft(),
      { api: api as any, uploadPhoto: async () => ({}) }, { submit: true });
    expect(res.submitted).toBe(true);
    expect(checkpointPuts).toBe(2);
  });
});
