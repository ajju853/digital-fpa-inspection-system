/**
 * Offline encryption at rest (production hardening item 5).
 *
 * Construction: AES-256-CTR + HMAC-SHA256, encrypt-then-MAC, with separate
 * encryption/MAC subkeys derived from a random 32-byte master key via
 * HMAC(master, label). The master key lives ONLY in SecureStore
 * (Keychain/Keystore, WHEN_UNLOCKED_THIS_DEVICE_ONLY) — see storage.ts.
 * Each record gets a fresh random 128-bit IV/nonce; the MAC covers
 * domain-separator || IV || ciphertext and is verified (constant-time)
 * before any decryption, so tampered records are rejected, never decrypted.
 *
 * Why pure TypeScript: no AES/crypto library is in the dependency tree and
 * the npm registry cannot be relied on. This module has zero dependencies.
 * Correctness is pinned by published test vectors in
 * __tests__/offline-crypto.test.ts (FIPS-197 AES-256, SP 800-38A CTR,
 * SHA-256("abc"), RFC 4231 HMAC cases 1-2). Pure-JS crypto is NOT
 * constant-time w.r.t. cache timing; the threat model here is a stolen /
 * inspected device storage dump (AsyncStorage plaintext), not a co-resident
 * timing attacker. Migrating to a native module (expo-crypto for RNG +
 * a vetted AES-GCM native lib) remains the recommended hardening step.
 *
 * RANDOMNESS (FPA-QA-001, fixed):
 * Key and IV generation require a CSPRNG. Sources, in order:
 *   1. globalThis.crypto.getRandomValues — Expo WEB export (browser
 *      WebCrypto) and Node (tests).
 *   2. A registered native source — React Native 0.76 / Hermes has no
 *      global WebCrypto, so app entry (app/_layout.tsx) imports
 *      src/lib/csprng.ts FIRST, which registers expo-crypto's
 *      getRandomBytes (OS CSPRNG via the native module; expo-crypto is
 *      a pinned dependency, SDK 52 / ~14.0.2). Note: importing
 *      expo-crypto alone does NOT polyfill globalThis.crypto — the
 *      explicit registration in csprng.ts is what wires it.
 * If neither source exists, randomBytes() THROWS (fail closed) rather
 * than silently using Math.random for key material — a predictable key
 * would make the encryption theatre.
 * REMAINING DEVICE STEP: verify on a physical Android device / dev
 * build that an offline draft persists encrypted across app kill +
 * relaunch and is wiped on logout (cannot be proven in Jest/Node).
 */

export class CryptoUnavailableError extends Error {
  constructor() {
    super('No CSPRNG available (globalThis.crypto.getRandomValues missing). ' +
      'Install expo-crypto / react-native-get-random-values; refusing to ' +
      'generate key material with Math.random.');
    this.name = 'CryptoUnavailableError';
  }
}
export class IntegrityError extends Error {
  constructor() { super('Encrypted record failed MAC verification (tampered or wrong key).'); this.name = 'IntegrityError'; }
}

/** Native CSPRNG source registered at app entry (expo-crypto on RN/Hermes,
 * see src/lib/csprng.ts). Must return exactly n cryptographically secure
 * random bytes or throw. */
export type RandomSource = (n: number) => Uint8Array;
let registeredRandomSource: RandomSource | null = null;
export function registerRandomSource(source: RandomSource | null): void {
  registeredRandomSource = source;
}

function globalGetRandomValues(): ((a: Uint8Array) => Uint8Array) | null {
  const c = (globalThis as { crypto?: { getRandomValues?: unknown } }).crypto;
  return c && typeof c.getRandomValues === 'function'
    ? (c.getRandomValues as (a: Uint8Array) => Uint8Array).bind(c)
    : null;
}

/** Cryptographically secure random bytes, or throw — never Math.random. */
export function randomBytes(n: number): Uint8Array {
  const getRandomValues = globalGetRandomValues();
  if (getRandomValues) {
    const out = new Uint8Array(n);
    // getRandomValues caps at 65536 bytes per call; chunk defensively.
    for (let off = 0; off < n; off += 65536) {
      getRandomValues(out.subarray(off, Math.min(off + 65536, n)));
    }
    return out;
  }
  if (registeredRandomSource) {
    const out = registeredRandomSource(n);
    if (!(out instanceof Uint8Array) || out.length !== n) {
      throw new CryptoUnavailableError();
    }
    return out;
  }
  throw new CryptoUnavailableError();
}
export const hasCSPRNG = (): boolean =>
  globalGetRandomValues() !== null || registeredRandomSource !== null;

// ---------------------------------------------------------------- byte utils
export function utf8Encode(s: string): Uint8Array {
  const out: number[] = [];
  for (let i = 0; i < s.length; i++) {
    let cp = s.charCodeAt(i);
    if (cp >= 0xd800 && cp <= 0xdbff && i + 1 < s.length) {
      const lo = s.charCodeAt(i + 1);
      if (lo >= 0xdc00 && lo <= 0xdfff) { cp = 0x10000 + ((cp - 0xd800) << 10) + (lo - 0xdc00); i++; }
    }
    if (cp < 0x80) out.push(cp);
    else if (cp < 0x800) out.push(0xc0 | (cp >> 6), 0x80 | (cp & 0x3f));
    else if (cp < 0x10000) out.push(0xe0 | (cp >> 12), 0x80 | ((cp >> 6) & 0x3f), 0x80 | (cp & 0x3f));
    else out.push(0xf0 | (cp >> 18), 0x80 | ((cp >> 12) & 0x3f), 0x80 | ((cp >> 6) & 0x3f), 0x80 | (cp & 0x3f));
  }
  return Uint8Array.from(out);
}
export function utf8Decode(b: Uint8Array): string {
  let s = '';
  for (let i = 0; i < b.length;) {
    const c = b[i];
    let cp: number; let len: number;
    if (c < 0x80) { cp = c; len = 1; }
    else if ((c & 0xe0) === 0xc0) { cp = c & 0x1f; len = 2; }
    else if ((c & 0xf0) === 0xe0) { cp = c & 0x0f; len = 3; }
    else if ((c & 0xf8) === 0xf0) { cp = c & 0x07; len = 4; }
    else throw new Error('invalid UTF-8 lead byte');
    if (i + len > b.length) throw new Error('truncated UTF-8');
    for (let j = 1; j < len; j++) {
      const cc = b[i + j];
      if ((cc & 0xc0) !== 0x80) throw new Error('invalid UTF-8 continuation byte');
      cp = (cp << 6) | (cc & 0x3f);
    }
    i += len;
    if (cp > 0xffff) { cp -= 0x10000; s += String.fromCharCode(0xd800 + (cp >> 10), 0xdc00 + (cp & 0x3ff)); }
    else s += String.fromCharCode(cp);
  }
  return s;
}
const B64 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/';
export function base64Encode(b: Uint8Array): string {
  let s = '';
  for (let i = 0; i < b.length; i += 3) {
    const a = b[i]; const hasB = i + 1 < b.length; const hasC = i + 2 < b.length;
    const bb = hasB ? b[i + 1] : 0; const cc = hasC ? b[i + 2] : 0;
    s += B64[a >> 2] + B64[((a & 3) << 4) | (bb >> 4)] +
      (hasB ? B64[((bb & 15) << 2) | (cc >> 6)] : '=') + (hasC ? B64[cc & 63] : '=');
  }
  return s;
}
export function base64Decode(s: string): Uint8Array {
  const clean = s.replace(/=+$/, '');
  const out: number[] = [];
  let acc = 0; let bits = 0;
  for (const ch of clean) {
    const v = B64.indexOf(ch);
    if (v < 0) throw new Error('invalid base64');
    acc = (acc << 6) | v; bits += 6;
    if (bits >= 8) { bits -= 8; out.push((acc >> bits) & 0xff); }
  }
  return Uint8Array.from(out);
}
export const hexEncode = (b: Uint8Array): string =>
  Array.from(b, (x) => x.toString(16).padStart(2, '0')).join('');
export function hexDecode(s: string): Uint8Array {
  if (s.length % 2) throw new Error('odd-length hex');
  const out = new Uint8Array(s.length / 2);
  for (let i = 0; i < out.length; i++) out[i] = parseInt(s.slice(i * 2, i * 2 + 2), 16);
  return out;
}
const concat = (...parts: Uint8Array[]): Uint8Array => {
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let off = 0; for (const p of parts) { out.set(p, off); off += p.length; }
  return out;
};
function timingSafeEqual(a: Uint8Array, b: Uint8Array): boolean {
  if (a.length !== b.length) return false;
  let diff = 0; for (let i = 0; i < a.length; i++) diff |= a[i] ^ b[i];
  return diff === 0;
}

// ------------------------------------------------------------------- SHA-256
const SHA_K = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
  0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
  0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
  0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
  0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
  0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
]);
const rotr = (x: number, n: number) => ((x >>> n) | (x << (32 - n))) >>> 0;

export function sha256(msg: Uint8Array): Uint8Array {
  const H = new Uint32Array([0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
    0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19]);
  const bitLen = msg.length * 8;
  const paddedLen = (((msg.length + 9 + 63) >> 6) << 6);
  const m = new Uint8Array(paddedLen);
  m.set(msg); m[msg.length] = 0x80;
  const dv = new DataView(m.buffer);
  dv.setUint32(paddedLen - 4, bitLen >>> 0);
  dv.setUint32(paddedLen - 8, Math.floor(bitLen / 0x100000000));
  const w = new Uint32Array(64);
  for (let block = 0; block < paddedLen; block += 64) {
    for (let t = 0; t < 16; t++) w[t] = dv.getUint32(block + t * 4);
    for (let t = 16; t < 64; t++) {
      const s0 = (rotr(w[t - 15], 7) ^ rotr(w[t - 15], 18) ^ (w[t - 15] >>> 3)) >>> 0;
      const s1 = (rotr(w[t - 2], 17) ^ rotr(w[t - 2], 19) ^ (w[t - 2] >>> 10)) >>> 0;
      w[t] = (w[t - 16] + s0 + w[t - 7] + s1) >>> 0;
    }
    let [a, b, c, d, e, f, g, h] = H;
    for (let t = 0; t < 64; t++) {
      const S1 = (rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25)) >>> 0;
      const ch = ((e & f) ^ (~e & g)) >>> 0;
      const t1 = (h + S1 + ch + SHA_K[t] + w[t]) >>> 0;
      const S0 = (rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22)) >>> 0;
      const maj = ((a & b) ^ (a & c) ^ (b & c)) >>> 0;
      const t2 = (S0 + maj) >>> 0;
      h = g; g = f; f = e; e = (d + t1) >>> 0; d = c; c = b; b = a; a = (t1 + t2) >>> 0;
    }
    H[0] = (H[0] + a) >>> 0; H[1] = (H[1] + b) >>> 0; H[2] = (H[2] + c) >>> 0; H[3] = (H[3] + d) >>> 0;
    H[4] = (H[4] + e) >>> 0; H[5] = (H[5] + f) >>> 0; H[6] = (H[6] + g) >>> 0; H[7] = (H[7] + h) >>> 0;
  }
  const out = new Uint8Array(32);
  const odv = new DataView(out.buffer);
  H.forEach((v, i) => odv.setUint32(i * 4, v));
  return out;
}

export function hmacSha256(key: Uint8Array, msg: Uint8Array): Uint8Array {
  const k = key.length > 64 ? sha256(key) : key;
  const ipad = new Uint8Array(64); const opad = new Uint8Array(64);
  for (let i = 0; i < 64; i++) { const kb = i < k.length ? k[i] : 0; ipad[i] = kb ^ 0x36; opad[i] = kb ^ 0x5c; }
  return sha256(concat(opad, sha256(concat(ipad, msg))));
}

// ------------------------------------------------------------------- AES-256
// S-box generated from GF(2^8) inverse + affine transform (FIPS-197 §5.1.1)
// instead of a hand-typed 256-entry table; pinned by the FIPS-197 vector.
const SBOX = ((): Uint8Array => {
  const exp = new Uint8Array(512); const log = new Uint8Array(256);
  let x = 1;
  for (let i = 0; i < 255; i++) {
    exp[i] = x; log[x] = i;
    x ^= (x << 1) & 0xff ^ ((x & 0x80) ? 0x1b : 0); // multiply by generator 3 = x*2 ^ x
    x &= 0xff;
  }
  for (let i = 255; i < 512; i++) exp[i] = exp[i - 255];
  const s = new Uint8Array(256);
  for (let i = 0; i < 256; i++) {
    const inv = i === 0 ? 0 : exp[255 - log[i]];
    let y = inv;
    for (let r = 1; r <= 4; r++) y ^= ((inv << r) | (inv >> (8 - r))) & 0xff;
    s[i] = (y ^ 0x63) & 0xff;
  }
  return s;
})();
const RCON = [0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40];

function aes256RoundKeys(key: Uint8Array): Uint8Array {
  if (key.length !== 32) throw new Error('AES-256 key must be 32 bytes');
  const w = new Uint8Array(240); // 15 round keys * 16
  w.set(key);
  for (let i = 8; i < 60; i++) {
    let t0 = w[(i - 1) * 4]; let t1 = w[(i - 1) * 4 + 1];
    let t2 = w[(i - 1) * 4 + 2]; let t3 = w[(i - 1) * 4 + 3];
    if (i % 8 === 0) { // RotWord + SubWord + Rcon
      [t0, t1, t2, t3] = [SBOX[t1] ^ RCON[i / 8 - 1], SBOX[t2], SBOX[t3], SBOX[t0]];
    } else if (i % 8 === 4) { // SubWord (AES-256 extra step)
      [t0, t1, t2, t3] = [SBOX[t0], SBOX[t1], SBOX[t2], SBOX[t3]];
    }
    w[i * 4] = w[(i - 8) * 4] ^ t0; w[i * 4 + 1] = w[(i - 8) * 4 + 1] ^ t1;
    w[i * 4 + 2] = w[(i - 8) * 4 + 2] ^ t2; w[i * 4 + 3] = w[(i - 8) * 4 + 3] ^ t3;
  }
  return w;
}
const xtime = (a: number) => (((a << 1) ^ ((a & 0x80) ? 0x1b : 0)) & 0xff);

/** Encrypt one 16-byte block under a 32-byte key (CTR needs encrypt only). */
export function aes256EncryptBlock(key: Uint8Array, block: Uint8Array): Uint8Array {
  return encryptBlockWithRoundKeys(aes256RoundKeys(key), block);
}
function encryptBlockWithRoundKeys(rk: Uint8Array, block: Uint8Array): Uint8Array {
  if (block.length !== 16) throw new Error('AES block must be 16 bytes');
  const s = new Uint8Array(16); // column-major state: s[col*4+row]
  for (let i = 0; i < 16; i++) s[i] = block[i] ^ rk[i];
  for (let round = 1; round <= 14; round++) {
    for (let i = 0; i < 16; i++) s[i] = SBOX[s[i]]; // SubBytes
    const t = new Uint8Array(16); // ShiftRows: row r rotates left by r
    for (let r = 0; r < 4; r++) for (let c = 0; c < 4; c++) t[c * 4 + r] = s[((c + r) % 4) * 4 + r];
    s.set(t);
    if (round < 14) { // MixColumns
      for (let c = 0; c < 4; c++) {
        const a0 = s[c * 4]; const a1 = s[c * 4 + 1]; const a2 = s[c * 4 + 2]; const a3 = s[c * 4 + 3];
        s[c * 4] = xtime(a0) ^ (xtime(a1) ^ a1) ^ a2 ^ a3;
        s[c * 4 + 1] = a0 ^ xtime(a1) ^ (xtime(a2) ^ a2) ^ a3;
        s[c * 4 + 2] = a0 ^ a1 ^ xtime(a2) ^ (xtime(a3) ^ a3);
        s[c * 4 + 3] = (xtime(a0) ^ a0) ^ a1 ^ a2 ^ xtime(a3);
      }
    }
    for (let i = 0; i < 16; i++) s[i] ^= rk[round * 16 + i]; // AddRoundKey
  }
  return s;
}

/** AES-256-CTR (SP 800-38A): full 128-bit big-endian counter from IV. */
export function aes256CtrCrypt(key: Uint8Array, iv: Uint8Array, data: Uint8Array): Uint8Array {
  if (iv.length !== 16) throw new Error('CTR IV must be 16 bytes');
  const out = new Uint8Array(data.length);
  const counter = Uint8Array.from(iv);
  const rk = aes256RoundKeys(key); // expand once, not per block
  for (let off = 0; off < data.length; off += 16) {
    const ks = encryptBlockWithRoundKeys(rk, counter);
    const n = Math.min(16, data.length - off);
    for (let i = 0; i < n; i++) out[off + i] = data[off + i] ^ ks[i];
    for (let i = 15; i >= 0; i--) { counter[i] = (counter[i] + 1) & 0xff; if (counter[i] !== 0) break; }
  }
  return out;
}

// ------------------------------------------------------- record envelope
// v3 (SEC-FPA-031): the MAC is bound to the record identity (AAD — the
// storage key, e.g. 'fpa_drafts_v1'), so a ciphertext copied/swapped
// into a different record slot fails verification instead of being
// trusted as that record. v2 envelopes (no AAD) are still readable for
// migration: storage.ts re-writes them as v3 on first read. New writes
// are always v3.
export interface EncryptedEnvelope {
  v: 2 | 3; iv: string; ct: string; mac: string; aad?: string;
}
export const isEnvelope = (x: unknown): x is EncryptedEnvelope => {
  const e = x as Partial<EncryptedEnvelope> | null;
  return !!e && typeof e === 'object' && (e.v === 2 || e.v === 3) &&
    typeof e.iv === 'string' && typeof e.ct === 'string' &&
    typeof e.mac === 'string' &&
    (e.v === 2 || typeof e.aad === 'string');
};
const DOMAIN = utf8Encode('fpa-offline-v2');
const DOMAIN_V3 = utf8Encode('fpa-offline-v3');
const derive = (master: Uint8Array, label: string) => hmacSha256(master, utf8Encode(label));
/** Length-prefixed AAD so field boundaries can never be smuggled. */
const aadBytes = (aad: string): Uint8Array => {
  const b = utf8Encode(aad);
  const len = new Uint8Array(4);
  new DataView(len.buffer).setUint32(0, b.length);
  return concat(len, b);
};

export function encryptToEnvelope(
  masterKey: Uint8Array, plaintext: string, aad = '',
): EncryptedEnvelope {
  if (masterKey.length !== 32) throw new Error('master key must be 32 bytes');
  const iv = randomBytes(16); // throws (fail closed) without a CSPRNG
  const ct = aes256CtrCrypt(derive(masterKey, 'fpa-offline-enc-v2'), iv, utf8Encode(plaintext));
  const mac = hmacSha256(
    derive(masterKey, 'fpa-offline-mac-v2'),
    concat(DOMAIN_V3, aadBytes(aad), iv, ct));
  return {
    v: 3, aad, iv: base64Encode(iv), ct: base64Encode(ct),
    mac: base64Encode(mac),
  };
}
/** Decrypt an envelope. When `expectedAad` is given, a v3 envelope
 * bound to any other identity is rejected (SEC-FPA-031 record swap).
 * Legacy v2 envelopes carry no identity and verify the old way; the
 * caller (storage.ts) migrates them to v3 immediately after reading. */
export function decryptEnvelope(
  masterKey: Uint8Array, env: EncryptedEnvelope, expectedAad?: string,
): string {
  if (masterKey.length !== 32) throw new Error('master key must be 32 bytes');
  const iv = base64Decode(env.iv); const ct = base64Decode(env.ct); const mac = base64Decode(env.mac);
  if (iv.length !== 16) throw new IntegrityError();
  let expected: Uint8Array;
  if (env.v === 3) {
    if (expectedAad !== undefined && env.aad !== expectedAad) {
      throw new IntegrityError();
    }
    expected = hmacSha256(
      derive(masterKey, 'fpa-offline-mac-v2'),
      concat(DOMAIN_V3, aadBytes(env.aad ?? ''), iv, ct));
  } else {
    expected = hmacSha256(derive(masterKey, 'fpa-offline-mac-v2'), concat(DOMAIN, iv, ct));
  }
  if (!timingSafeEqual(expected, mac)) throw new IntegrityError();
  return utf8Decode(aes256CtrCrypt(derive(masterKey, 'fpa-offline-enc-v2'), iv, ct));
}
