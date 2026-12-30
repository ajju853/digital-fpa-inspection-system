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

/* --- Speed layer (no security change) ---------------------------------
 * Pure-JS AES+HMAC over a 1600px photo is the slow part of every
 * thumbnail mount. Three caches cut repeat work without weakening
 * SEC-FPA-015 / FPA-QA-018:
 *  1. Subkeys derived once per master key (byte-compared), cleared
 *     on wipe.
 *  2. Single-flight existing-key lookup per filesystem (native fs is
 *     a singleton, so 4 concurrent VaultImages share one SecureStore
 *     IPC instead of 4).
 *  3. Bounded in-memory preview LRU (16) of decrypted cache temps,
 *     ref-counted: grid thumbnails + the immediate upload reuse the
 *     temp seeded at capture / first decrypt instead of re-decrypting
 *     the full photo on every mount/navigation back. Plaintext temps
 *     live only in cacheDirectory, are deleted on eviction, and the
 *     whole cache is cleared (files deleted) by wipeLocalData on
 *     logout. Default resolvePhotoForUse (upload/sync paths) still
 *     decrypts fresh unless the caller opts into preview reuse. */
let subkeyCache: { master: Uint8Array; enc: Uint8Array; mac: Uint8Array } | null = null;
function subkeys(master: Uint8Array) {
  const hit = subkeyCache;
  if (hit && hit.master.length === master.length
    && hit.master.every((b, i) => b === master[i])) return hit;
  subkeyCache = {
    master: Uint8Array.from(master),
    enc: derive(master, 'fpa-photo-enc-v1'),
    mac: derive(master, 'fpa-photo-mac-v1'),
  };
  return subkeyCache;
}
const keyInFlight = new WeakMap<object, Promise<Uint8Array | null>>();
function existingKeySingleFlight(deps: PhotoVaultDeps): Promise<Uint8Array | null> {
  const pending = keyInFlight.get(deps.fs);
  if (pending) return pending;
  const run = (deps.getExistingKey ? deps.getExistingKey() : deps.getKey())
    .finally(() => { if (keyInFlight.get(deps.fs) === run) keyInFlight.delete(deps.fs); });
  keyInFlight.set(deps.fs, run);
  return run;
}
interface PreviewEntry {
  tmpUri: string; fs: PhotoFileSystem; refs: number; evictPending: boolean;
}
const PREVIEW_CACHE_MAX = 16;
const previewCache = new Map<string, PreviewEntry>();
const previewInFlight = new Map<string, Promise<PreviewEntry>>();
// Bumped by clearPhotoPreviewCache (logout wipe): a decrypt that was
// in flight across the wipe must not repopulate the cache with
// plaintext afterwards, and its temp must be deleted, not handed out.
let previewGeneration = 0;
async function deleteTemp(fs: PhotoFileSystem, tmpUri: string) {
  for (let attempt = 0; attempt < 2; attempt += 1) {
    await fs.deleteAsync(tmpUri, { idempotent: true }).catch(() => {});
    const info = await fs.getInfoAsync(tmpUri).catch(() => null);
    if (!info?.exists) return;
  }
}
function cachePreview(vaultUri: string, entry: PreviewEntry) {
  previewCache.delete(vaultUri);
  previewCache.set(vaultUri, entry);
  while (previewCache.size > PREVIEW_CACHE_MAX) {
    const oldest = previewCache.entries().next().value as [string, PreviewEntry];
    previewCache.delete(oldest[0]);
    if (oldest[1].refs > 0) oldest[1].evictPending = true;
    else void deleteTemp(oldest[1].fs, oldest[1].tmpUri);
  }
}
function releasePreview(entry: PreviewEntry) {
  entry.refs = Math.max(0, entry.refs - 1);
  if (entry.refs === 0 && entry.evictPending) void deleteTemp(entry.fs, entry.tmpUri);
}
/** Logout/wipe: drop subkeys + delete every cached plaintext temp. */
export async function clearPhotoPreviewCache(): Promise<void> {
  previewGeneration += 1;
  subkeyCache = null;
  const entries = [...previewCache.values()];
  previewCache.clear();
  previewInFlight.clear();
  await Promise.all(entries.map((e) => deleteTemp(e.fs, e.tmpUri)));
}
/** Test/observability hook: current preview-cache occupancy. */
export const photoPreviewCacheSize = (): number => previewCache.size;
/* Heavy pure-JS decrypts run at most 2 at a time so a 4-photo grid
 * cannot freeze the JS thread (InteractionManager equivalent that
 * also works in Jest/node). */
let decryptActive = 0;
const decryptWaiters: Array<() => void> = [];
async function withDecryptSlot<T>(fn: () => Promise<T>): Promise<T> {
  if (decryptActive >= 2) await new Promise<void>((r) => decryptWaiters.push(r));
  decryptActive += 1;
  try { return await fn(); } finally {
    decryptActive -= 1;
    decryptWaiters.shift()?.();
  }
}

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
  const ct = aes256CtrCrypt(subkeys(master).enc, iv, plain);
  const mac = hmacSha256(
    subkeys(master).mac,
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
    subkeys(master).mac,
    isV2
      ? macInputFor(DOMAIN_V2, photoId, iv, ct)
      : macInputFor(DOMAIN, null, iv, ct));
  let diff = 0;
  for (let i = 0; i < 32; i += 1) diff |= expected[i] ^ mac[i];
  if (diff !== 0) throw new IntegrityError();
  return {
    plain: aes256CtrCrypt(subkeys(master).enc, iv, ct),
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
  opts?: { seedPreview?: boolean },
): Promise<string> {
  if (isVaultUri(uri) || isRemoteOrBlob(uri)) return uri;
  const generationAtStart = previewGeneration;
  const { fs } = deps;
  if (!fs.documentDirectory) return uri; // web: documented limitation
  const info = await fs.getInfoAsync(uri);
  if (!info.exists) throw new PhotoMissingError(uri);
  const plainB64 = await fs.readAsStringAsync(uri, { encoding: 'base64' });
  const master = await deps.getKey();
  const plain = base64Decode(plainB64);
  const sealed = encryptPhotoBytes(master, plain,
    clientPhotoId.replace(/[^A-Za-z0-9_-]/g, '_') || 'photo');
  const dir = `${fs.documentDirectory}${VAULT_DIR}`;
  await fs.makeDirectoryAsync(dir, { intermediates: true });
  // clientPhotoId normally is a UUID, but legacy migration derives it
  // from draft ids — never let it escape the vault directory.
  const safeId = clientPhotoId.replace(/[^A-Za-z0-9_-]/g, '_') || 'photo';
  const vaultUri = `${dir}${safeId}.enc`;
  await fs.writeAsStringAsync(vaultUri, base64Encode(sealed), { encoding: 'base64' });
  // Same clientPhotoId re-persisted (retake / duplicate id) replaces
  // the vault bytes — a cached preview of the OLD photo must never be
  // served for the new evidence. Evict it (ref-counted: a mounted
  // thumbnail keeps its temp until cleanup, then it is deleted).
  const stale = previewCache.get(vaultUri);
  if (stale) {
    previewCache.delete(vaultUri);
    if (stale.refs > 0) stale.evictPending = true;
    else await deleteTemp(stale.fs, stale.tmpUri);
  }
  // Remove the plaintext cache copy (camera/picker/manipulator output
  // is an app-cache file, not the user's library original) so the
  // encrypted vault file is the only stored copy. Best-effort: some
  // picker URIs are not deletable, and the vault copy already exists.
  await fs.deleteAsync(uri, { idempotent: true }).catch(() => {});
  if (opts?.seedPreview && fs.cacheDirectory
    && generationAtStart === previewGeneration) {
    // Seed the preview LRU from the bytes already in hand so the
    // grid thumbnail + immediate upload reuse this temp instead of
    // decrypting the photo we just encrypted. Best-effort only.
    try {
      const tmpUri = `${fs.cacheDirectory}${safeId}-${hexEncode(randomBytes(6))}.jpg`;
      await fs.writeAsStringAsync(tmpUri, base64Encode(plain), { encoding: 'base64' });
      cachePreview(vaultUri, { tmpUri, fs, refs: 0, evictPending: false });
    } catch { /* thumbnail will decrypt on demand */ }
  }
  return vaultUri;
}

/** Decrypt a vault photo to a short-lived plaintext cache file for
 * upload/preview. Caller MUST delete it (see resolvePhotoForUse). */
export async function decryptVaultPhotoToCache(
  vaultUri: string, deps: PhotoVaultDeps = defaultPhotoVaultDeps(),
): Promise<string> {
  // Key lookup before the decrypt slot so queued decrypts also share
  // the single in-flight SecureStore read.
  const master = await existingKeySingleFlight(deps);
  return withDecryptSlot(() => decryptVaultPhotoInner(vaultUri, deps, master));
}
async function decryptVaultPhotoInner(
  vaultUri: string, deps: PhotoVaultDeps, master: Uint8Array | null,
): Promise<string> {
  const { fs } = deps;
  const info = await fs.getInfoAsync(vaultUri);
  if (!info.exists) throw new PhotoMissingError(vaultUri);
  const sealedB64 = await fs.readAsStringAsync(vaultUri, { encoding: 'base64' });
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
  opts?: { preview?: boolean },
): Promise<{ uri: string; cleanup: () => Promise<void> }> {
  if (isVaultUri(uri) && opts?.preview) {
    const generation = previewGeneration;
    let entry = previewCache.get(uri);
    if (entry) { cachePreview(uri, entry); } // LRU touch
    else {
      let pending = previewInFlight.get(uri);
      if (!pending) {
        pending = decryptVaultPhotoToCache(uri, deps).then(async (tmpUri) => {
          const created: PreviewEntry = { tmpUri, fs: deps.fs, refs: 0, evictPending: false };
          if (generation !== previewGeneration) {
            // Logout wipe ran mid-decrypt: do not cache or hand out
            // plaintext from the previous session.
            await deleteTemp(deps.fs, tmpUri);
            throw new IntegrityError();
          }
          cachePreview(uri, created);
          return created;
        }).finally(() => { previewInFlight.delete(uri); });
        previewInFlight.set(uri, pending);
      }
      entry = await pending;
    }
    if (generation !== previewGeneration) throw new IntegrityError();
    entry.refs += 1;
    const held = entry;
    // Eviction race: >MAX concurrent previews can evict this entry
    // (refs still 0) between creation and the refs increment above,
    // deleting its temp. Verify the temp still exists; if not,
    // release and re-resolve once instead of handing out a dead URI.
    const info = await deps.fs.getInfoAsync(held.tmpUri).catch(() => null);
    if (!info?.exists) {
      const evicted = previewCache.get(uri) !== held || held.evictPending;
      releasePreview(held);
      if (previewCache.get(uri) === held) previewCache.delete(uri);
      if (evicted) return resolvePhotoForUse(uri, deps, opts);
      throw new PhotoMissingError(uri);
    }
    return { uri: held.tmpUri, cleanup: async () => releasePreview(held) };
  }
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
  const cached = previewCache.get(uri);
  if (cached) {
    previewCache.delete(uri);
    if (cached.refs > 0) cached.evictPending = true;
    else await deleteTemp(cached.fs, cached.tmpUri);
  }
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
