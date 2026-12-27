/**
 * FPA-QA-018 regression tests: photo evidence encrypted at rest in
 * app-private persistent storage (documentDirectory), decrypt on
 * upload, legacy cache URI migration, OS cache-purge recovery.
 * Uses an in-memory fake expo-file-system; the real native module
 * cannot run in Jest (device verification still required).
 */
import {
  PhotoFileSystem, PhotoMissingError, deleteVaultPhoto, isVaultUri,
  migrateDraftPhotos, persistCapturedPhoto, resolvePhotoForUse,
} from '../src/lib/photoVault';
import { base64Decode, base64Encode, randomBytes } from '../src/lib/crypto';
import { Draft } from '../src/lib/types';

const JPEG = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 1, 2, 3, 4, 5, 0xff, 0xd9]);

class FakeFs implements PhotoFileSystem {
  documentDirectory = 'file:///data/app/documents/';
  cacheDirectory = 'file:///data/app/cache/';
  files = new Map<string, Uint8Array>();
  dirs = new Set<string>();
  async makeDirectoryAsync(uri: string) { this.dirs.add(uri); }
  async getInfoAsync(uri: string) { return { exists: this.files.has(uri) }; }
  async readAsStringAsync(uri: string) {
    const data = this.files.get(uri);
    if (!data) throw new Error(`no such file ${uri}`);
    return base64Encode(data);
  }
  async writeAsStringAsync(uri: string, data: string) {
    this.files.set(uri, base64Decode(data));
  }
  async deleteAsync(uri: string) { this.files.delete(uri); }
  /** Simulate the OS purging the whole cache directory. */
  purgeCache() {
    for (const uri of [...this.files.keys()]) {
      if (uri.startsWith(this.cacheDirectory)) this.files.delete(uri);
    }
  }
}

const makeDeps = (fs: FakeFs, key = randomBytes(32)) => ({
  fs, getKey: async () => key, key,
});

describe('FPA-QA-018: encrypted photo vault', () => {
  it('copies capture to documentDirectory vault, encrypted (no plaintext bytes)', async () => {
    const fs = new FakeFs();
    const deps = makeDeps(fs);
    const cacheUri = `${fs.cacheDirectory}ImagePicker/photo1.jpg`;
    fs.files.set(cacheUri, JPEG);
    const vaultUri = await persistCapturedPhoto(cacheUri, 'photo-uuid-1', deps);
    expect(vaultUri).toBe(
      'file:///data/app/documents/fpa-photo-vault/photo-uuid-1.enc');
    expect(isVaultUri(vaultUri)).toBe(true);
    const sealed = fs.files.get(vaultUri) as Uint8Array;
    // 'FPV2' magic + IV(16) + MAC(32) + ciphertext (SEC-FPA-031
    // identity-bound seal); JPEG magic must not appear.
    expect(sealed.length).toBe(52 + JPEG.length);
    // Contiguous JPEG magic must not appear (arrayContaining would
    // match those byte VALUES anywhere in random ciphertext — flaky).
    expect(Buffer.from(sealed).includes(Buffer.from([0xff, 0xd8, 0xff, 0xe0]))).toBe(false);
    expect(Buffer.from(sealed).includes(Buffer.from(JPEG))).toBe(false);
    // Plaintext cache source removed — vault is the only stored copy.
    expect(fs.files.has(cacheUri)).toBe(false);
  });

  it('decrypts on upload resolve and cleanup removes the plaintext temp', async () => {
    const fs = new FakeFs();
    const deps = makeDeps(fs);
    const cacheUri = `${fs.cacheDirectory}camera.jpg`;
    fs.files.set(cacheUri, JPEG);
    const vaultUri = await persistCapturedPhoto(cacheUri, 'photo-uuid-2', deps);
    const resolved = await resolvePhotoForUse(vaultUri, deps);
    expect(resolved.uri.startsWith(fs.cacheDirectory)).toBe(true);
    expect(fs.files.get(resolved.uri)).toEqual(JPEG);
    await resolved.cleanup();
    expect(fs.files.has(resolved.uri)).toBe(false);
    // Vault copy is untouched by cleanup.
    expect(fs.files.has(vaultUri)).toBe(true);
  });

  it('purge-recovery: vault photo survives OS cache purge', async () => {
    const fs = new FakeFs();
    const deps = makeDeps(fs);
    const cacheUri = `${fs.cacheDirectory}evidence.jpg`;
    fs.files.set(cacheUri, JPEG);
    const vaultUri = await persistCapturedPhoto(cacheUri, 'photo-uuid-3', deps);
    fs.purgeCache(); // OS reclaims cache — the old storage location
    expect(fs.files.has(cacheUri)).toBe(false);
    const resolved = await resolvePhotoForUse(vaultUri, deps);
    expect(fs.files.get(resolved.uri)).toEqual(JPEG);
    await resolved.cleanup();
  });

  it('tampered vault file is rejected (MAC), never decrypted', async () => {
    const fs = new FakeFs();
    const deps = makeDeps(fs);
    const cacheUri = `${fs.cacheDirectory}x.jpg`;
    fs.files.set(cacheUri, JPEG);
    const vaultUri = await persistCapturedPhoto(cacheUri, 'photo-uuid-4', deps);
    const sealed = Uint8Array.from(fs.files.get(vaultUri) as Uint8Array);
    sealed[sealed.length - 1] ^= 0xff;
    fs.files.set(vaultUri, sealed);
    await expect(resolvePhotoForUse(vaultUri, deps))
      .rejects.toThrow(/MAC verification/);
    // Wrong key likewise.
    const other = makeDeps(fs);
    await expect(resolvePhotoForUse(vaultUri, other))
      .rejects.toThrow(/MAC verification/);
  });

  it('legacy cache URIs: migrate to vault; purged legacy reported missing', async () => {
    const fs = new FakeFs();
    const deps = makeDeps(fs);
    const legacyUri = `${fs.cacheDirectory}old-photo.jpg`;
    fs.files.set(legacyUri, JPEG);
    const purgedUri = `${fs.cacheDirectory}purged.jpg`; // never written
    const draft = {
      localId: 'd1', batchLot: '', barcodes: [], checkpoints: [], results: {},
      idempotencyKey: 'k', updatedAt: 1,
      photoUris: [
        { uri: legacyUri, photo_type: 'GENERAL', clientPhotoId: 'legacy-1' },
        { uri: purgedUri, photo_type: 'CHECKPOINT', checkpoint_id: 'cp1', clientPhotoId: 'legacy-2' },
        { uri: `${fs.cacheDirectory}uploaded.jpg`, photo_type: 'GENERAL', serverPhotoId: 'srv1' },
      ],
    } as Draft;
    const result = await migrateDraftPhotos([draft], deps);
    expect(result.migrated).toBe(1);
    expect(result.missing).toEqual([purgedUri]);
    expect(isVaultUri(result.drafts[0].photoUris[0].uri)).toBe(true);
    // Missing entry kept on the draft (retake), uploaded one untouched.
    expect(result.drafts[0].photoUris[1].uri).toBe(purgedUri);
    expect(result.drafts[0].photoUris[2].uri).toContain('uploaded.jpg');
    // Migrated photo still decrypts to the original bytes.
    const resolved = await resolvePhotoForUse(result.drafts[0].photoUris[0].uri, deps);
    expect(fs.files.get(resolved.uri)).toEqual(JPEG);
  });

  it('missing source and missing vault file throw PhotoMissingError', async () => {
    const fs = new FakeFs();
    const deps = makeDeps(fs);
    await expect(persistCapturedPhoto(
      `${fs.cacheDirectory}gone.jpg`, 'p1', deps))
      .rejects.toBeInstanceOf(PhotoMissingError);
    await expect(resolvePhotoForUse(
      `${fs.documentDirectory}fpa-photo-vault/gone.enc`, deps))
      .rejects.toBeInstanceOf(PhotoMissingError);
    await expect(resolvePhotoForUse(
      `${fs.cacheDirectory}legacy-gone.jpg`, deps))
      .rejects.toBeInstanceOf(PhotoMissingError);
  });

  it('decrypt after key wipe (logout) fails without recreating a key', async () => {
    const fs = new FakeFs();
    const deps = makeDeps(fs);
    const cacheUri = `${fs.cacheDirectory}z.jpg`;
    fs.files.set(cacheUri, JPEG);
    const vaultUri = await persistCapturedPhoto(cacheUri, 'photo-uuid-6', deps);
    // Logout deleted the master key; a leftover vault file must stay
    // shredded and decrypt must not resurrect a fresh key via getKey.
    const getKey = jest.fn(async () => deps.key);
    const wipedDeps = { fs, getKey, getExistingKey: async () => null };
    await expect(resolvePhotoForUse(vaultUri, wipedDeps))
      .rejects.toThrow(/MAC verification/);
    expect(getKey).not.toHaveBeenCalled();
  });

  it('deleteVaultPhoto removes only vault files', async () => {
    const fs = new FakeFs();
    const deps = makeDeps(fs);
    const cacheUri = `${fs.cacheDirectory}y.jpg`;
    fs.files.set(cacheUri, JPEG);
    const vaultUri = await persistCapturedPhoto(cacheUri, 'photo-uuid-5', deps);
    fs.files.set(cacheUri, JPEG); // persist removed the source; recreate
    await deleteVaultPhoto(cacheUri, deps);
    expect(fs.files.has(cacheUri)).toBe(true);
    await deleteVaultPhoto(vaultUri, deps);
    expect(fs.files.has(vaultUri)).toBe(false);
  });
});
