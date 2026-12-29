/** Capture-photo speed layer: single-flight key lookup, ref-counted
 * preview LRU (seeded at capture, cleared on wipe), camera i18n keys
 * in en/hi/mr, and no duplicate arrow on the continue CTA. */
import * as fs from 'fs';
import * as path from 'path';
import {
  PhotoFileSystem, clearPhotoPreviewCache, persistCapturedPhoto,
  photoPreviewCacheSize, resolvePhotoForUse,
} from '../src/lib/photoVault';
import { base64Decode, base64Encode, randomBytes } from '../src/lib/crypto';
import { en } from '../src/i18n/locales/en';
import { hi } from '../src/i18n/locales/hi';
import { mr } from '../src/i18n/locales/mr';

const JPEG = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 1, 2, 3, 4, 0xff, 0xd9]);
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
const read = (f: string) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');

describe('vault speed layer', () => {
  afterEach(async () => { await clearPhotoPreviewCache(); });

  it('concurrent decrypts share one existing-key lookup', async () => {
    const fake = new FakeFs();
    const key = randomBytes(32);
    fake.files.set('file:///cache/a.jpg', JPEG);
    const vaultUri = await persistCapturedPhoto(
      'file:///cache/a.jpg', 'speed-1', { fs: fake, getKey: async () => key });
    let lookups = 0;
    const deps = {
      fs: fake, getKey: async () => key,
      getExistingKey: async () => {
        lookups += 1;
        await new Promise((r) => setTimeout(r, 10));
        return key;
      },
    };
    const [r1, r2, r3, r4] = await Promise.all([
      resolvePhotoForUse(vaultUri, deps), resolvePhotoForUse(vaultUri, deps),
      resolvePhotoForUse(vaultUri, deps), resolvePhotoForUse(vaultUri, deps),
    ]);
    expect(lookups).toBe(1);
    await Promise.all([r1.cleanup(), r2.cleanup(), r3.cleanup(), r4.cleanup()]);
  });

  it('capture seeds preview; thumbnail+upload reuse it ref-counted; wipe deletes temp', async () => {
    const fake = new FakeFs();
    const key = randomBytes(32);
    fake.files.set('file:///cache/b.jpg', JPEG);
    const deps = { fs: fake, getKey: async () => key, getExistingKey: async () => key };
    const vaultUri = await persistCapturedPhoto(
      'file:///cache/b.jpg', 'speed-2', deps, { seedPreview: true });
    expect(fake.files.has('file:///cache/b.jpg')).toBe(false); // raw gone
    expect(photoPreviewCacheSize()).toBe(1);
    const thumb = await resolvePhotoForUse(vaultUri, deps, { preview: true });
    const upload = await resolvePhotoForUse(vaultUri, deps, { preview: true });
    expect(upload.uri).toBe(thumb.uri); // same temp, no re-decrypt
    expect(fake.files.get(thumb.uri)).toEqual(JPEG);
    await thumb.cleanup();
    expect(fake.files.has(thumb.uri)).toBe(true); // upload still holds ref
    await upload.cleanup();
    expect(fake.files.has(thumb.uri)).toBe(true); // cache owns it (LRU)
    await clearPhotoPreviewCache(); // logout wipe
    expect(fake.files.has(thumb.uri)).toBe(false);
    expect(photoPreviewCacheSize()).toBe(0);
    // Vault copy itself untouched by cache clear.
    expect(fake.files.has(vaultUri)).toBe(true);
  });

  it('camera i18n keys exist in en/hi/mr with Marathi strings', () => {
    const keys = [
      'camera.vaultBadge', 'camera.vaultNote', 'camera.goldenOverlay',
      'camera.loadingPhoto', 'camera.photoUnavailable', 'camera.addMore',
      'camera.livePreview', 'camera.livePreviewMeta',
    ] as const;
    for (const k of keys) {
      expect((en as any)[k]).toBeTruthy();
      expect((hi as any)[k]).toBeTruthy();
      expect((mr as any)[k]).toBeTruthy();
    }
    expect((mr as any)['camera.goldenOverlay']).toBe('गोल्डन ओव्हरले');
    expect((mr as any)['camera.addMore']).toBe('आणखी जोडा');
  });

  it('camera screen: no duplicate CTA arrow, stable tile keys, thumbnail tiles', () => {
    const src = read('app/camera.tsx');
    expect(src).not.toContain('icon="arrowRight"');
    expect(src).toContain('key={item.clientPhotoId ?? item.uri}');
    expect(src).toContain('thumbnail');
    expect(src).toContain("t('camera.vaultNote')");
    expect(src).toContain("t('camera.goldenOverlay')");
    expect(src).not.toContain('Golden sample overlay');
    expect(src).not.toContain('Saved AES-256 encrypted');
  });
});
