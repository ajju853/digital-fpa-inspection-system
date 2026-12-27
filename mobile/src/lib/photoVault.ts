/**
 * Photo evidence vault (FPA-QA-018).
 *
 * Captured photos used to live only as plaintext cache URIs
 * (expo-camera / image-picker / image-manipulator cache), which the OS
 * may purge at any time and which are readable in a storage dump.
 * Now every captured photo is copied into app-private persistent
 * storage (expo-file-system documentDirectory — NOT the purgeable
 * cache) with its bytes encrypted at rest using the existing offline
 * crypto (lib/crypto.ts AES-256-CTR + HMAC-SHA256 encrypt-then-MAC,
 * master key in SecureStore via lib/storage.ts). File format v2 is
 * raw bytes: 'FPV2' || IV(16) || MAC(32) || ciphertext, under
 * documentDirectory/fpa-photo-vault/<clientPhotoId>.enc, with the MAC
 * bound to the photo id (AAD, SEC-FPA-031) so vault files cannot be
 * swapped/renamed between photos. Legacy v1 files (IV||MAC||ct, no
 * identity) still decrypt and are re-sealed as v2 in place on use.
 *
 * Upload decrypts to a short-lived cache temp file, uploads it, and
 * deletes the temp (see api.uploadPhoto). Preview does the same and
 * deletes on unmount (components/VaultImage). Plaintext therefore
 * exists only transiently in cache during upload/preview — never as
 * the stored copy.
 *
 * Legacy cache URIs (drafts created before this change) are migrated
 * on app load (migrateDraftPhotos) and also handled at upload time:
 * a non-vault URI is uploaded as-is if it still exists. If the OS
 * already purged a legacy cache file, migration reports it as missing
 * so the UI can ask for a retake instead of failing silently at sync.
 *
 * Native limitations, honestly: (1) expo-file-system must be in the
 * native build — a JS-only OTA update to an old binary without the
 * module cannot use the vault and persistCapturedPhoto throws, which
 * the camera screen surfaces (photo is NOT silently kept in cache).
 * (2) On web, documentDirectory is null; captured blob URIs are kept
 * as-is for the session (no at-rest encryption) — web is not the
 * offline field device. (3) Pure-JS AES is not constant-time; same
 * threat model as lib/crypto.ts (storage dump, not co-resident
 * timing attacker). (4) Deleting the offline key on logout
 * crypto-shreds vault files; wipeLocalData also deletes the vault
 * directory.
 */
import {
  IntegrityError, aes256CtrCrypt, base64Decode, base64Encode,
  hexEncode, hmacSha256, randomBytes, utf8Encode,
} from './crypto';
import { Draft } from './types';

export const VAULT_DIR = 'fpa-photo-vault/';
const DOMAIN = utf8Encode('fpa-photo-vault-v1');
const DOMAIN_V2 = utf8Encode('fpa-photo-vault-v2');
const MAGIC_V2 = utf8Encode('FPV2');
const derive = (master: Uint8Array, label: string) =>
  hmacSha256(master, utf8Encode(label));

export class PhotoMissingError extends Error {
  uri: string;
  constructor(uri: string) {
    super('A captured photo file is missing from this device '
      + '(it may have been purged before it could be secured). '
      + 'Please retake the photo.');
    this.name = 'PhotoMissingError';
    this.uri = uri;
  }
}

/** Minimal expo-file-system surface used here (injected in tests). */
export interface PhotoFileSystem {
  documentDirectory: string | null;
  cacheDirectory: string | null;
  makeDirectoryAsync: (uri: string, opts?: { intermediates?: boolean }) => Promise<void>;
  getInfoAsync: (uri: string) => Promise<{ exists: boolean }>;
  readAsStringAsync: (uri: string, opts: { encoding: string }) => Promise<string>;
  writeAsStringAsync: (uri: string, data: string, opts: { encoding: string }) => Promise<void>;
  deleteAsync: (uri: string, opts?: { idempotent?: boolean }) => Promise<void>;
}
export interface PhotoVaultDeps {
  fs: PhotoFileSystem;
  /** Key for ENCRYPTING a new capture (may create the master key). */
  getKey: () => Promise<Uint8Array>;
  /** Key for DECRYPTING: existing key only, null when wiped. Decrypt
   * must never create a key — after logout deletes it, a leftover
   * vault file stays crypto-shredded instead of resurrecting a fresh
   * key in SecureStore. Falls back to getKey when not injected. */
  getExistingKey?: () => Promise<Uint8Array | null>;
}

let cachedFs: PhotoFileSystem | null = null;
export function nativePhotoFileSystem(): PhotoFileSystem {
  if (!cachedFs) {
    // Lazy require so Jest/node (and web bundles without the native
    // module) can import this file; only actual vault use needs it.
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    cachedFs = require('expo-file-system') as PhotoFileSystem;
  }
  return cachedFs;
}
export const defaultPhotoVaultDeps = (): PhotoVaultDeps => ({
  fs: nativePhotoFileSystem(),
  // Lazy require: storage.ts imports react-native, which pure-logic
  // Jest tests must not need to load.
  getKey: async () => {
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const storage = require('./storage') as typeof import('./storage');
    return storage.getOfflineMasterKey();
  },
  getExistingKey: async () => {
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const storage = require('./storage') as typeof import('./storage');
    return storage.getExistingOfflineMasterKey();
  },
});

export const isVaultUri = (uri: string | undefined | null): boolean =>
  !!uri && uri.includes(`/${VAULT_DIR}`) && uri.endsWith('.enc');
const isRemoteOrBlob = (uri: string) => /^(https?:|blob:|data:)/i.test(uri);

const vaultStem = (vaultUri: string): string =>
  (vaultUri.split('/').pop() ?? 'photo').replace(/\.enc$/, '');
const macInputFor = (
  domain: Uint8Array, aad: string | null, iv: Uint8Array, ct: Uint8Array,
): Uint8Array => {
  const aadB = aad === null ? new Uint8Array(0) : utf8Encode(aad);
  const len = new Uint8Array(4);
  new DataView(len.buffer).setUint32(0, aadB.length);
  const parts = aad === null
    ? [domain, iv, ct] : [domain, len, aadB, iv, ct];
  const out = new Uint8Array(parts.reduce((n, x) => n + x.length, 0));
  let off = 0;
  for (const part of parts) { out.set(part, off); off += part.length; }
  return out;
};
function encryptPhotoBytes(
  master: Uint8Array, plain: Uint8Array, photoId: string,
): Uint8Array {
  const iv = randomBytes(16); // fail-closed CSPRNG (lib/crypto.ts)
  const ct = aes256CtrCrypt(derive(master, 'fpa-photo-enc-v1'), iv, plain);
  const mac = hmacSha256(
    derive(master, 'fpa-photo-mac-v1'),
    macInputFor(DOMAIN_V2, photoId, iv, ct));
  const out = new Uint8Array(4 + 16 + 32 + ct.length);
  out.set(MAGIC_V2, 0); out.set(iv, 4); out.set(mac, 20); out.set(ct, 52);
  return out;
}
/** Returns plaintext + whether the file was a legacy (unbound) v1 seal
 * that should be re-sealed as v2. A v2 file whose name/id does not
 * match its MAC AAD (swapped/renamed vault file) is rejected. */
function decryptPhotoBytes(
  master: Uint8Array, sealed: Uint8Array, photoId: string,
): { plain: Uint8Array; legacy: boolean } {
  const isV2 = sealed.length >= 52
    && MAGIC_V2.every((b, i) => sealed[i] === b);
  const iv = isV2 ? sealed.subarray(4, 20) : sealed.subarray(0, 16);
  const mac = isV2 ? sealed.subarray(20, 52) : sealed.subarray(16, 48);
  const ct = isV2 ? sealed.subarray(52) : sealed.subarray(48);
  if (sealed.length < (isV2 ? 52 : 48)) throw new IntegrityError();
  const expected = hmacSha256(
    derive(master, 'fpa-photo-mac-v1'),
    isV2
      ? macInputFor(DOMAIN_V2, photoId, iv, ct)
      : macInputFor(DOMAIN, null, iv, ct));
  let diff = 0;
  for (let i = 0; i < 32; i += 1) diff |= expected[i] ^ mac[i];
  if (diff !== 0) throw new IntegrityError();
  return {
    plain: aes256CtrCrypt(derive(master, 'fpa-photo-enc-v1'), iv, ct),
    legacy: !isV2,
  };
}

/**
 * Copy a captured photo into the encrypted vault and return the vault
 * URI to store on the draft. Already-vault / remote / blob (web) URIs
 * pass through unchanged. Throws PhotoMissingError when the source
 * file is already gone, and propagates encryption/FS failures — the
 * caller must surface them, never fall back to keeping the cache URI.
 */
export async function persistCapturedPhoto(
  uri: string, clientPhotoId: string,
  deps: PhotoVaultDeps = defaultPhotoVaultDeps(),
): Promise<string> {
  if (isVaultUri(uri) || isRemoteOrBlob(uri)) return uri;
  const { fs } = deps;
  if (!fs.documentDirectory) return uri; // web: documented limitation
  const info = await fs.getInfoAsync(uri);
  if (!info.exists) throw new PhotoMissingError(uri);
  const plainB64 = await fs.readAsStringAsync(uri, { encoding: 'base64' });
  const master = await deps.getKey();
  const sealed = encryptPhotoBytes(master, base64Decode(plainB64),
    clientPhotoId.replace(/[^A-Za-z0-9_-]/g, '_') || 'photo');
  const dir = `${fs.documentDirectory}${VAULT_DIR}`;
  await fs.makeDirectoryAsync(dir, { intermediates: true });
  // clientPhotoId normally is a UUID, but legacy migration derives it
  // from draft ids — never let it escape the vault directory.
  const safeId = clientPhotoId.replace(/[^A-Za-z0-9_-]/g, '_') || 'photo';
  const vaultUri = `${dir}${safeId}.enc`;
  await fs.writeAsStringAsync(vaultUri, base64Encode(sealed), { encoding: 'base64' });
  // Remove the plaintext cache copy (camera/picker/manipulator output
  // is an app-cache file, not the user's library original) so the
  // encrypted vault file is the only stored copy. Best-effort: some
  // picker URIs are not deletable, and the vault copy already exists.
  await fs.deleteAsync(uri, { idempotent: true }).catch(() => {});
  return vaultUri;
}

/** Decrypt a vault photo to a short-lived plaintext cache file for
 * upload/preview. Caller MUST delete it (see resolvePhotoForUse). */
export async function decryptVaultPhotoToCache(
  vaultUri: string, deps: PhotoVaultDeps = defaultPhotoVaultDeps(),
): Promise<string> {
  const { fs } = deps;
  const info = await fs.getInfoAsync(vaultUri);
  if (!info.exists) throw new PhotoMissingError(vaultUri);
  const sealedB64 = await fs.readAsStringAsync(vaultUri, { encoding: 'base64' });
  const master = deps.getExistingKey
    ? await deps.getExistingKey() : await deps.getKey();
  if (!master) throw new IntegrityError(); // key wiped (logout): file is shredded by design
  const { plain, legacy } = decryptPhotoBytes(
    master, base64Decode(sealedB64), vaultStem(vaultUri));
  if (legacy) {
    // Migrate the unbound v1 seal to identity-bound v2 in place
    // (best effort — the decrypted temp below is what the caller uses).
    try {
      await fs.writeAsStringAsync(vaultUri,
        base64Encode(encryptPhotoBytes(master, plain, vaultStem(vaultUri))),
        { encoding: 'base64' });
    } catch { /* next use retries the migration */ }
  }
  // Unique temp per resolve: preview and upload of the same photo can
  // overlap, and one caller's cleanup must not delete the other's
  // plaintext temp mid-use.
  const stem = (vaultUri.split('/').pop() ?? 'photo').replace(/\.enc$/, '');
  const name = `${stem}-${hexEncode(randomBytes(6))}.jpg`;
  const tmpUri = `${fs.cacheDirectory ?? fs.documentDirectory}${name}`;
  await fs.writeAsStringAsync(tmpUri, base64Encode(plain), { encoding: 'base64' });
  return tmpUri;
}

/**
 * Resolve any draft photo URI to a plaintext URI usable for upload or
 * display, with cleanup. Vault URIs decrypt to cache (cleanup deletes
 * the temp); legacy cache URIs are used as-is (cleanup is a no-op) —
 * if a legacy file was purged, PhotoMissingError tells the user to
 * retake instead of uploading nothing.
 */
export async function resolvePhotoForUse(
  uri: string, deps: PhotoVaultDeps = defaultPhotoVaultDeps(),
): Promise<{ uri: string; cleanup: () => Promise<void> }> {
  if (isVaultUri(uri)) {
    const tmp = await decryptVaultPhotoToCache(uri, deps);
    return {
      uri: tmp,
      // SEC-FPA-015: plaintext temp deletion is verified, not assumed —
      // retry once if the file is still there after the first delete.
      cleanup: async () => {
        for (let attempt = 0; attempt < 2; attempt += 1) {
          await deps.fs.deleteAsync(tmp, { idempotent: true }).catch(() => {});
          const info = await deps.fs.getInfoAsync(tmp).catch(() => null);
          if (!info?.exists) return;
        }
      },
    };
  }
  if (!isRemoteOrBlob(uri) && deps.fs.documentDirectory) {
    const info = await deps.fs.getInfoAsync(uri);
    if (!info.exists) throw new PhotoMissingError(uri);
  }
  return { uri, cleanup: async () => {} };
}

export async function deleteVaultPhoto(
  uri: string, deps: PhotoVaultDeps = defaultPhotoVaultDeps(),
): Promise<void> {
  if (!isVaultUri(uri)) return;
  await deps.fs.deleteAsync(uri, { idempotent: true });
}

/**
 * Migrate legacy plaintext cache photos on loaded drafts into the
 * vault (app-load path). Already-uploaded photos are left alone (the
 * server holds them; the local copy is only a thumbnail). Missing
 * legacy files are reported, not silently dropped from the draft.
 */
export async function migrateDraftPhotos(
  drafts: Draft[], deps: PhotoVaultDeps = defaultPhotoVaultDeps(),
): Promise<{
  drafts: Draft[]; migrated: number; missing: string[]; errors: string[];
}> {
  let migrated = 0;
  const missing: string[] = [];
  const errors: string[] = [];
  const out: Draft[] = [];
  for (const draft of drafts) {
    let changed = false;
    const photoUris = [];
    for (const photo of draft.photoUris) {
      if (isVaultUri(photo.uri) || isRemoteOrBlob(photo.uri)) {
        photoUris.push(photo);
        continue;
      }
      if (photo.serverPhotoId) {
        // Already on the server, but a surviving local plaintext cache
        // copy is still evidence at rest (SEC-FPA-015): vault it if it
        // exists; if the OS already purged it, keep the entry as-is
        // (server holds the photo — not a retake situation).
        const info = deps.fs.documentDirectory
          ? await deps.fs.getInfoAsync(photo.uri).catch(() => null) : null;
        if (!info?.exists) { photoUris.push(photo); continue; }
      }
      try {
        const vaultUri = await persistCapturedPhoto(
          photo.uri, photo.clientPhotoId ?? `legacy-${draft.localId}-${photoUris.length}`,
          deps);
        if (vaultUri !== photo.uri) { migrated += 1; changed = true; }
        photoUris.push({ ...photo, uri: vaultUri });
      } catch (e: any) {
        // Never throw mid-migration: photos already migrated had their
        // plaintext cache sources deleted, so discarding the partial
        // result (the old behaviour) left drafts pointing at deleted
        // files and lost the evidence. Keep progress, keep the failed
        // entry on its legacy URI, and report the failure.
        if (e instanceof PhotoMissingError) missing.push(photo.uri);
        else errors.push(String(e?.message ?? e));
        photoUris.push(photo); // keep entry; UI surfaces retake need
      }
    }
    out.push(changed ? { ...draft, photoUris } : draft);
  }
  return { drafts: out, migrated, missing, errors };
}

/**
 * Delete a raw plaintext capture file (camera / picker / manipulator
 * cache output) once the encrypted vault copy exists — or when the
 * capture is abandoned/replaced (SEC-FPA-015). The compressed copy
 * alone being deleted left the original camera cache file as a
 * plaintext evidence copy. Vault/remote/blob URIs are never touched;
 * deletion is verified with one retry. Best-effort overall: some
 * picker URIs are not deletable, and the vault copy already exists.
 */
export async function deleteRawPhotoCache(
  uri: string | null | undefined,
  deps: PhotoVaultDeps = defaultPhotoVaultDeps(),
): Promise<void> {
  if (!uri || isVaultUri(uri) || isRemoteOrBlob(uri)) return;
  if (!deps.fs.documentDirectory) return; // web: blob/session only
  for (let attempt = 0; attempt < 2; attempt += 1) {
    await deps.fs.deleteAsync(uri, { idempotent: true }).catch(() => {});
    const info = await deps.fs.getInfoAsync(uri).catch(() => null);
    if (!info?.exists) return;
  }
}
