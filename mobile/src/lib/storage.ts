/**
 * Storage policy (security):
 * - Auth tokens ONLY in SecureStore (Keychain/Keystore). NEVER AsyncStorage.
 * - Sensitive offline records (drafts, outbox, voice queue, cached user,
 *   reference cache) are ENCRYPTED at rest in AsyncStorage: AES-256-CTR +
 *   HMAC-SHA256 encrypt-then-MAC envelope {v:3, aad, iv, ct, mac}
 *   (lib/crypto.ts); the MAC is bound to the storage key (AAD,
 *   SEC-FPA-031) so records cannot be swapped between slots.
 *   The random 32-byte master key lives ONLY in SecureStore
 *   (WHEN_UNLOCKED_THIS_DEVICE_ONLY) and is deleted on logout/wipe, which
 *   also renders any leftover ciphertext unrecoverable.
 * - Legacy v2 envelopes (no AAD) are migrated to v3 on first read.
 *   Plaintext sensitive records are REJECTED (SEC-FPA-013): accepting
 *   them would let anyone with storage write access downgrade an
 *   encrypted record to attacker-chosen plaintext the app then trusts.
 *   The plaintext value is removed and the caller's fallback returned.
 * - Plaintext by design (non-sensitive, justified): serverUrl + lang are
 *   device config needed before login; deviceId is a stable install
 *   identifier (not a credential) that must survive logout; cpTranslations
 *   are checkpoint label translations (shared reference data, no user or
 *   inspection content). None of these reveal inspection/user data.
 * - Logout wipes tokens + encryption key + drafts + outbox + caches
 *   (shared-device safety).
 * Web fallback: SecureStore unavailable → sessionStorage (tab-scoped) for
 * tokens AND the encryption key. LIMITATION: on web the key is readable by
 * any same-origin script, so an XSS payload could decrypt the AsyncStorage
 * (localStorage) ciphertext — encryption on web only protects against a
 * storage dump without the tab session. Native Keychain/Keystore storage
 * does not have this exposure. See docs/SECURITY.md.
 * Randomness: key/IV generation needs a CSPRNG. Web/Node use global
 * WebCrypto; native RN/Hermes uses expo-crypto registered at app entry
 * (lib/csprng.ts, FPA-QA-001). With no source at all, encryption fails
 * closed (see lib/crypto.ts header). Plaintext fallback is NEVER used
 * for new sensitive writes.
 */
import { Platform } from 'react-native';
import * as SecureStore from 'expo-secure-store';
import AsyncStorage from '@react-native-async-storage/async-storage';
import {
  base64Decode, base64Encode, decryptEnvelope, encryptToEnvelope,
  isEnvelope, randomBytes,
} from './crypto';

const ACCESS = 'fpa_access_token'; const REFRESH = 'fpa_refresh_token';
const OFFLINE_KEY = 'fpa_offline_key_v2';
// Logout wipe vs in-flight writes: a setJSON/key-creation that started
// before the wipe must finish BEFORE the deletes (wipe awaits it), and
// no new sensitive write/key/token may start during the wipe — either
// ordering otherwise resurrects the previous user's ciphertext, key or
// token after the wipe on a shared device.
let wipeInProgress = false;
// Monotonic wipe epoch: a queue flush that started before a logout
// wipe must not write its merged queue back AFTER the wipe finishes
// (wipeInProgress only blocks writes DURING the wipe). Flushes
// capture currentWipeEpoch() at start and abort their final write
// if it changed.
let wipeEpoch = 0;
export const currentWipeEpoch = (): number => wipeEpoch;
const inFlightWrites = new Set<Promise<unknown>>();
async function secureSet(k: string, v: string | null) {
  if (wipeInProgress && v) {
    throw new Error('Logout wipe in progress — write refused.');
  }
  if (Platform.OS === 'web') { if (v) sessionStorage.setItem(k, v); else sessionStorage.removeItem(k); return; }
  if (v) await SecureStore.setItemAsync(k, v, { keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY });
  else await SecureStore.deleteItemAsync(k);
}
async function secureGet(k: string): Promise<string | null> {
  if (Platform.OS === 'web') return sessionStorage.getItem(k);
  return SecureStore.getItemAsync(k);
}
// Access-token memory cache: getAccess() runs on EVERY api() call and
// image load, and each SecureStore read is a native keychain/keystore
// round-trip — a focus-refetch burst paid it dozens of times. The token
// is already held in JS memory while requests are built; caching it
// here only avoids re-reading it. It is never persisted anywhere new,
// is replaced on save() (login/refresh rotation), dropped on clear()
// and on logout wipe, and a generation counter stops a read that raced
// a clear/wipe from resurrecting the previous user's token into the
// cache. The refresh token is deliberately NOT cached (rarely read,
// longer-lived, more sensitive).
let accessCache: string | null | undefined; // undefined = not read yet
let accessGeneration = 0;
let accessRead: Promise<string | null> | null = null;
export const tokens = {
  // Defensive (IMP-09): SecureStore/sessionStorage can throw (locked
  // keychain, corrupted entry, unavailable storage). Treat as logged out
  // instead of crashing/hanging boot or every api() call.
  async getAccess(): Promise<string | null> {
    if (wipeInProgress) return null; // never serve/populate cache mid-wipe
    if (accessCache !== undefined) return accessCache;
    if (!accessRead) {
      const generation = accessGeneration;
      accessRead = (async () => {
        try {
          const value = await secureGet(ACCESS);
          if (generation === accessGeneration && !wipeInProgress) {
            accessCache = value;
          }
          return value;
        } catch { return null; } finally { accessRead = null; }
      })();
    }
    return accessRead;
  },
  getRefresh: () => secureGet(REFRESH),
  async save(access: string, refresh: string) {
    await secureSet(ACCESS, access); await secureSet(REFRESH, refresh);
    accessGeneration += 1; accessCache = access;
  },
  async clear() {
    // null (known logged-out), not undefined: a getAccess racing the
    // deletes below must not re-read and re-cache the old token.
    accessGeneration += 1; accessCache = null;
    await secureSet(ACCESS, null); await secureSet(REFRESH, null);
  },
};
export const KEYS = {
  serverUrl: 'fpa_server_url', lang: 'fpa_lang', theme: 'fpa_theme', drafts: 'fpa_drafts_v1',
  outbox: 'fpa_outbox_v1', refCache: 'fpa_refcache_v1', userCache: 'fpa_user_v1',
  deviceId: 'fpa_device_id', voiceQueue: 'fpa_voice_queue_v1',
  cpTranslations: 'fpa_cp_translations_v1',
  partsCache: 'fpa_parts_cache_v1', gradesCache: 'fpa_grades_cache_v1',
  quarantine: 'fpa_quarantine_v1', ncrQueue: 'fpa_ncr_queue_v1',
  iqcQueue: 'fpa_iqc_queue_v1', complaintQueue: 'fpa_complaint_queue_v1',
  moldQueue: 'fpa_mold_queue_v1',
};
/** Keys whose values contain user/inspection content → encrypted at rest. */
const SENSITIVE_KEYS: ReadonlySet<string> = new Set([
  KEYS.drafts, KEYS.outbox, KEYS.voiceQueue, KEYS.userCache, KEYS.refCache,
  KEYS.partsCache, KEYS.gradesCache, KEYS.quarantine, KEYS.ncrQueue,
  KEYS.iqcQueue, KEYS.complaintQueue, KEYS.moldQueue,
]);

/** A persistence failure the caller MUST surface. setJSON used to swallow
 * storage errors (full disk, no CSPRNG for the encryption key, …), so the
 * UI believed an offline draft/queue was saved when it existed only in
 * memory and vanished on app kill. Now every failure rejects with this. */
export class StorageError extends Error {
  key: string;
  cause: unknown;
  constructor(key: string, cause: unknown) {
    super(`Could not save ${key} on this device — `
      + `${cause instanceof Error ? cause.message : String(cause)}. `
      + 'Data is kept in memory only and would be lost if the app closes.');
    this.name = 'StorageError';
    this.key = key;
    this.cause = cause;
  }
}
export const isSensitiveKey = (key: string): boolean => SENSITIVE_KEYS.has(key);

// Master key: generated once (CSPRNG), cached in memory, single-flight so
// concurrent first writes cannot create two different keys.
let keyCache: Uint8Array | null = null;
let keyPromise: Promise<Uint8Array> | null = null;
async function getOrCreateKey(): Promise<Uint8Array> {
  if (wipeInProgress) {
    throw new Error('Logout wipe in progress — encryption key not recreated.');
  }
  if (keyCache) return keyCache;
  if (!keyPromise) {
    keyPromise = (async () => {
      const saved = await secureGet(OFFLINE_KEY);
      if (saved) {
        try {
          const key = base64Decode(saved);
          if (key.length === 32) { keyCache = key; return key; }
        } catch { /* invalid base64: fall through and replace it below */ }
        // Corrupt/short/undecodable stored key: replace it. Records
        // encrypted under it are already unrecoverable; getJSON falls
        // back for those. (Without this, one corrupt key value made
        // every sensitive write fail forever.)
      }
      const key = randomBytes(32); // throws CryptoUnavailableError — fail closed
      await secureSet(OFFLINE_KEY, base64Encode(key));
      keyCache = key;
      return key;
    })().finally(() => { keyPromise = null; });
  }
  return keyPromise;
}
/** Master key for the photo vault (lib/photoVault.ts) — same SecureStore
 * key that encrypts drafts, so logout key deletion shreds both. */
export const getOfflineMasterKey = (): Promise<Uint8Array> => getOrCreateKey();
/** Existing master key only — never creates one. Decryption paths must
 * use this: after logout deletes the key, a leftover ciphertext must
 * stay dead, not resurrect a fresh key in SecureStore. */
export const getExistingOfflineMasterKey =
  (): Promise<Uint8Array | null> => getExistingKey();
async function getExistingKey(): Promise<Uint8Array | null> {
  if (wipeInProgress) return null; // never repopulate keyCache mid-wipe
  if (keyCache) return keyCache;
  // SecureStore errors PROPAGATE (not "no key"): callers must tell a
  // transient keystore failure apart from a wiped key, or a fallback
  // empty state gets persisted over the real encrypted record.
  const saved = await secureGet(OFFLINE_KEY);
  if (!saved) return null;
  try {
    const key = base64Decode(saved);
    if (key.length !== 32) return null;
    keyCache = key;
    return key;
  } catch { return null; }
}
let warnedNoCrypto = false;
function warnPersistFailure(key: string, e: unknown) {
  if (warnedNoCrypto) return;
  warnedNoCrypto = true;
  console.warn(`[storage] could not persist ${key}; kept in memory only ` +
    '(storage full, or CSPRNG unavailable for the encryption key). ' +
    'The error is also thrown to the caller for UI surfacing.', e);
}

/** Records whose last read failed TRANSIENTLY (AsyncStorage/SecureStore
 * error, not corruption/tamper). The caller got the fallback (e.g. []
 * drafts); persisting that fallback would overwrite the real encrypted
 * record. setJSON refuses these keys until a read succeeds again (or
 * logout wipe clears the mark). */
const loadFailedKeys = new Set<string>();

export async function getJSON<T>(key: string, fallback: T): Promise<T> {
  let raw: string | null;
  try {
    raw = await AsyncStorage.getItem(key);
  } catch { loadFailedKeys.add(key); return fallback; }
  try {
    if (!raw) { loadFailedKeys.delete(key); return fallback; }
    const parsed: unknown = JSON.parse(raw);
    if (isEnvelope(parsed)) {
      let master: Uint8Array | null;
      try { master = await getExistingKey(); } catch {
        loadFailedKeys.add(key); return fallback; // transient keystore failure: preserve record
      }
      if (!master) return fallback; // key wiped (logout) → record unrecoverable by design
      try {
        // AAD = storage key: a v3 record swapped into another slot
        // fails MAC verification here (SEC-FPA-031).
        const value = JSON.parse(decryptEnvelope(master, parsed, key)) as T;
        loadFailedKeys.delete(key);
        if (parsed.v === 2) {
          // Legacy envelope without identity binding → migrate to v3
          // (best effort; the value is already authenticated by MAC).
          try { await setJSON(key, value); } catch { /* next write re-encrypts as v3 */ }
        }
        return value;
      } catch { return fallback; } // tampered/corrupt/swapped record: reject, never surface partial data
    }
    if (SENSITIVE_KEYS.has(key)) {
      // SEC-FPA-013 plaintext downgrade: a sensitive record that is not
      // an authenticated envelope is never trusted. Remove it so the
      // plaintext does not linger, and return the fallback.
      try { await AsyncStorage.removeItem(key); } catch { /* best effort */ }
      return fallback;
    }
    loadFailedKeys.delete(key);
    return parsed as T;
  } catch { return fallback; }
}
/** Persist a record. REJECTS with StorageError on any failure (storage
 * full, no CSPRNG for the encryption key, …) — callers must surface it in
 * UI state; silently pretending an offline draft was saved loses data.
 * NEVER falls back to plaintext for sensitive records. */
export async function setJSON(key: string, value: unknown): Promise<void> {
  const run = (async (): Promise<void> => {
  try {
    if (wipeInProgress) {
      throw new Error('Logout wipe in progress — write refused.');
    }
    if (loadFailedKeys.has(key)) {
      throw new Error('the existing on-device record could not be read '
        + '(temporary storage/keystore error), so it was preserved '
        + 'instead of overwritten. Restart the app to retry loading it.');
    }
    if (SENSITIVE_KEYS.has(key)) {
      const master = await getOrCreateKey();
      const envelope = encryptToEnvelope(master, JSON.stringify(value), key);
      await AsyncStorage.setItem(key, JSON.stringify(envelope));
    } else {
      await AsyncStorage.setItem(key, JSON.stringify(value));
    }
  } catch (e) {
    if (SENSITIVE_KEYS.has(key)) warnPersistFailure(key, e);
    throw new StorageError(key, e);
  }
  })();
  inFlightWrites.add(run);
  try { await run; } finally { inFlightWrites.delete(run); }
}
export async function wipeLocalData() {
  // Refuse new writes/key creation from here on, and let writes that
  // already started land BEFORE the deletes below — otherwise a late
  // setJSON/secureSet resurrects ciphertext/key/token after the wipe.
  wipeInProgress = true;
  wipeEpoch += 1;
  try {
    await Promise.allSettled([...inFlightWrites]);
    if (keyPromise) await keyPromise.catch(() => {});
    await wipeLocalDataInner();
  } finally { wipeInProgress = false; }
}
async function wipeLocalDataInner() {
  loadFailedKeys.clear(); // wipe intent supersedes read-preservation
  // Encrypted photo vault (FPA-QA-018): delete the files too, not just
  // the key. Best-effort — key deletion below crypto-shreds leftovers.
  try {
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const fs = require('expo-file-system');
    if (fs.documentDirectory) {
      await fs.deleteAsync(`${fs.documentDirectory}fpa-photo-vault/`,
        { idempotent: true });
    }
  } catch { /* native module absent (web/old binary): key shred still applies */ }
  // Plaintext preview temps + derived subkeys must not survive logout.
  try {
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    await require('./photoVault').clearPhotoPreviewCache();
  } catch { /* vault module absent: key shred below still applies */ }
  keyCache = null; keyPromise = null;
  // Best-effort EVERY step: one failing delete (e.g. SecureStore error
  // clearing a token) must not abort the wipe and leave the encryption
  // key + drafts on a shared device for the next user. The first error
  // is rethrown after all steps were attempted, so callers still know
  // the wipe was imperfect.
  let firstError: unknown = null;
  const attempt = async (fn: () => Promise<void>) => {
    try { await fn(); } catch (e) { if (!firstError) firstError = e; }
  };
  await attempt(() => tokens.clear());
  // Deleting the key crypto-shreds any leftover ciphertext.
  await attempt(() => secureSet(OFFLINE_KEY, null));
  await attempt(() => AsyncStorage.multiRemove([KEYS.drafts, KEYS.outbox, KEYS.refCache, KEYS.userCache, KEYS.voiceQueue, KEYS.cpTranslations, KEYS.partsCache, KEYS.gradesCache, KEYS.quarantine, KEYS.ncrQueue, KEYS.iqcQueue, KEYS.complaintQueue, KEYS.moldQueue]));
  if (firstError) throw firstError;
}
