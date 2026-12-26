/**
 * Item 5 (offline encryption at rest) + item 1 mobile logout revocation.
 * Crypto correctness pinned to published vectors: FIPS-197 AES-256,
 * SP 800-38A AES-256-CTR, FIPS 180-4 SHA-256("abc"), RFC 4231 HMAC.
 */
jest.mock('react-native', () => ({ Platform: { OS: 'android' } }));
jest.mock('expo-secure-store', () => {
  const store = new Map<string, string>();
  const setOptions: unknown[] = [];
  return {
    WHEN_UNLOCKED_THIS_DEVICE_ONLY: 'whenUnlockedThisDeviceOnly',
    getItemAsync: async (k: string) => store.get(k) ?? null,
    setItemAsync: async (k: string, v: string, opts?: unknown) => { store.set(k, v); setOptions.push(opts); },
    deleteItemAsync: async (k: string) => { store.delete(k); },
    __store: store, __setOptions: setOptions,
  };
});
jest.mock('@react-native-async-storage/async-storage', () => {
  const store = new Map<string, string>();
  return {
    __esModule: true,
    default: {
      getItem: async (k: string) => store.get(k) ?? null,
      setItem: async (k: string, v: string) => { store.set(k, v); },
      multiRemove: async (ks: string[]) => { ks.forEach((k) => store.delete(k)); },
      __store: store,
    },
  };
});

import {
  CryptoUnavailableError, IntegrityError, aes256CtrCrypt, aes256EncryptBlock,
  base64Decode, decryptEnvelope, encryptToEnvelope, hexDecode, hexEncode,
  hmacSha256, randomBytes, sha256, utf8Encode,
} from '../src/lib/crypto';

const MARKER = 'SECRET_MARKER_draft_remark_9f3';

function freshStorage() {
  jest.resetModules();
  // eslint-disable-next-line @typescript-eslint/no-var-requires
  const storage = require('../src/lib/storage');
  // eslint-disable-next-line @typescript-eslint/no-var-requires
  const secure = require('expo-secure-store');
  // eslint-disable-next-line @typescript-eslint/no-var-requires
  const asyncStore = require('@react-native-async-storage/async-storage').default;
  secure.__store.clear(); secure.__setOptions.length = 0; asyncStore.__store.clear();
  return { storage, secure, asyncStore };
}

describe('crypto primitives — published test vectors', () => {
  it('AES-256 block matches FIPS-197 Appendix C.3', () => {
    const key = hexDecode('000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f');
    const pt = hexDecode('00112233445566778899aabbccddeeff');
    expect(hexEncode(aes256EncryptBlock(key, pt))).toBe('8ea2b7ca516745bfeafc49904b496089');
  });
  it('AES-256-CTR matches SP 800-38A F.5.5 (first two blocks)', () => {
    const key = hexDecode('603deb1015ca71be2b73aef0857d77811f352c073b6108d72d9810a30914dff4');
    const iv = hexDecode('f0f1f2f3f4f5f6f7f8f9fafbfcfdfeff');
    const pt = hexDecode('6bc1bee22e409f96e93d7e117393172a' + 'ae2d8a571e03ac9c9eb76fac45af8e51');
    expect(hexEncode(aes256CtrCrypt(key, iv, pt)))
      .toBe('601ec313775789a5b7a7f504bbf3d228' + 'f443e3ca4d62b59aca84e990cacaf5c5');
    // CTR is its own inverse
    expect(hexEncode(aes256CtrCrypt(key, iv, aes256CtrCrypt(key, iv, pt)))).toBe(hexEncode(pt));
  });
  it('SHA-256("abc") matches FIPS 180-4', () => {
    expect(hexEncode(sha256(utf8Encode('abc'))))
      .toBe('ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad');
    expect(hexEncode(sha256(new Uint8Array(0))))
      .toBe('e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855');
  });
  it('HMAC-SHA256 matches RFC 4231 cases 1 and 2', () => {
    expect(hexEncode(hmacSha256(new Uint8Array(20).fill(0x0b), utf8Encode('Hi There'))))
      .toBe('b0344c61d8db38535ca8afceaf0bf12b881dc200c9833da726e9376c2e32cff7');
    expect(hexEncode(hmacSha256(utf8Encode('Jefe'), utf8Encode('what do ya want for nothing?'))))
      .toBe('5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843');
  });
});

describe('envelope encrypt/decrypt', () => {
  const key = randomBytes(32);
  it('roundtrips incl. Hindi/unicode and empty payloads', () => {
    for (const s of ['', 'hello', `{"remark":"${MARKER} निरीक्षण ✓"}`, 'x'.repeat(5000)]) {
      expect(decryptEnvelope(key, encryptToEnvelope(key, s))).toBe(s);
    }
  });
  it('fresh IV per record: same plaintext encrypts differently', () => {
    const a = encryptToEnvelope(key, MARKER); const b = encryptToEnvelope(key, MARKER);
    expect(a.iv).not.toBe(b.iv); expect(a.ct).not.toBe(b.ct);
    expect(JSON.stringify(a)).not.toContain(MARKER);
  });
  it('tampered ciphertext, IV or MAC is rejected; wrong key is rejected', () => {
    const env = encryptToEnvelope(key, MARKER);
    const flip = (b64: string) => {
      const bytes = base64Decode(b64); bytes[0] ^= 1;
      return Buffer.from(bytes).toString('base64');
    };
    expect(() => decryptEnvelope(key, { ...env, ct: flip(env.ct) })).toThrow(IntegrityError);
    expect(() => decryptEnvelope(key, { ...env, iv: flip(env.iv) })).toThrow(IntegrityError);
    expect(() => decryptEnvelope(key, { ...env, mac: flip(env.mac) })).toThrow(IntegrityError);
    expect(() => decryptEnvelope(randomBytes(32), env)).toThrow(IntegrityError);
  });
  it('fails closed without a CSPRNG instead of using Math.random', () => {
    const desc = Object.getOwnPropertyDescriptor(globalThis, 'crypto');
    Object.defineProperty(globalThis, 'crypto', { value: undefined, configurable: true });
    try {
      expect(() => randomBytes(32)).toThrow(CryptoUnavailableError);
      expect(() => encryptToEnvelope(key, MARKER)).toThrow(CryptoUnavailableError);
    } finally {
      if (desc) Object.defineProperty(globalThis, 'crypto', desc);
    }
  });
});

describe('storage.ts encrypted sensitive keys', () => {
  it('drafts/outbox/voiceQueue/userCache stored as v2 envelope, no plaintext marker', async () => {
    const { storage, secure, asyncStore } = freshStorage();
    for (const k of [storage.KEYS.drafts, storage.KEYS.outbox, storage.KEYS.voiceQueue, storage.KEYS.userCache]) {
      await storage.setJSON(k, [{ remark: MARKER }]);
      const raw: string = asyncStore.__store.get(k);
      expect(raw).not.toContain(MARKER);
      const env = JSON.parse(raw);
      expect(env.v).toBe(2); expect(typeof env.iv).toBe('string');
      expect(typeof env.ct).toBe('string'); expect(typeof env.mac).toBe('string');
      await expect(storage.getJSON(k, null)).resolves.toEqual([{ remark: MARKER }]);
    }
    // Master key: 32 bytes, ONLY in SecureStore, WHEN_UNLOCKED_THIS_DEVICE_ONLY
    const savedKey = secure.__store.get('fpa_offline_key_v2');
    expect(base64Decode(savedKey)).toHaveLength(32);
    expect(secure.__setOptions).toContainEqual({ keychainAccessible: 'whenUnlockedThisDeviceOnly' });
    for (const v of asyncStore.__store.values()) expect(v).not.toContain(savedKey);
  });
  it('non-sensitive keys stay plaintext (lang/serverUrl/cpTranslations/deviceId)', async () => {
    const { storage, asyncStore } = freshStorage();
    await storage.setJSON(storage.KEYS.lang, 'hi');
    await storage.setJSON(storage.KEYS.cpTranslations, { hi: {} });
    expect(asyncStore.__store.get(storage.KEYS.lang)).toBe('"hi"');
    await expect(storage.getJSON(storage.KEYS.lang, 'en')).resolves.toBe('hi');
  });
  it('legacy plaintext v1 sensitive record migrates to encrypted on read', async () => {
    const { storage, asyncStore } = freshStorage();
    asyncStore.__store.set(storage.KEYS.drafts, JSON.stringify([{ remark: MARKER }]));
    await expect(storage.getJSON(storage.KEYS.drafts, [])).resolves.toEqual([{ remark: MARKER }]);
    const raw: string = asyncStore.__store.get(storage.KEYS.drafts);
    expect(raw).not.toContain(MARKER);
    expect(JSON.parse(raw).v).toBe(2);
    await expect(storage.getJSON(storage.KEYS.drafts, [])).resolves.toEqual([{ remark: MARKER }]);
  });
  it('tampered stored record yields fallback, not partial data', async () => {
    const { storage, asyncStore } = freshStorage();
    await storage.setJSON(storage.KEYS.drafts, [{ remark: MARKER }]);
    const env = JSON.parse(asyncStore.__store.get(storage.KEYS.drafts));
    const ct = base64Decode(env.ct); ct[0] ^= 1;
    env.ct = Buffer.from(ct).toString('base64');
    asyncStore.__store.set(storage.KEYS.drafts, JSON.stringify(env));
    await expect(storage.getJSON(storage.KEYS.drafts, [])).resolves.toEqual([]);
  });
  it('wipeLocalData deletes key + records; leftover ciphertext is unrecoverable', async () => {
    const { storage, secure, asyncStore } = freshStorage();
    await storage.tokens.save('access-1', 'refresh-1');
    await storage.setJSON(storage.KEYS.drafts, [{ remark: MARKER }]);
    const leftover: string = asyncStore.__store.get(storage.KEYS.drafts);
    await storage.wipeLocalData();
    expect(secure.__store.size).toBe(0); // tokens + offline key gone
    expect(asyncStore.__store.has(storage.KEYS.drafts)).toBe(false);
    await expect(storage.tokens.getRefresh()).resolves.toBeNull();
    // Even if ciphertext were recovered from a backup, without the key it is dead.
    asyncStore.__store.set(storage.KEYS.drafts, leftover);
    await expect(storage.getJSON(storage.KEYS.drafts, [])).resolves.toEqual([]);
  });
  it('sensitive write without CSPRNG never falls back to plaintext and surfaces the error', async () => {
    const { storage, asyncStore } = freshStorage();
    const desc = Object.getOwnPropertyDescriptor(globalThis, 'crypto');
    Object.defineProperty(globalThis, 'crypto', { value: undefined, configurable: true });
    const warn = jest.spyOn(console, 'warn').mockImplementation(() => {});
    try {
      // Finding 2: the failure rejects (StorageError) instead of being
      // silently swallowed, and still no plaintext is written.
      await expect(storage.setJSON(storage.KEYS.drafts, [{ remark: MARKER }]))
        .rejects.toBeInstanceOf(storage.StorageError);
      expect(asyncStore.__store.has(storage.KEYS.drafts)).toBe(false);
    } finally {
      warn.mockRestore();
      if (desc) Object.defineProperty(globalThis, 'crypto', desc);
    }
  });
});

describe('mobile logoutSession (item 1)', () => {
  function freshApi() {
    const ctx = freshStorage();
    // eslint-disable-next-line @typescript-eslint/no-var-requires
    const apiMod = require('../src/lib/api');
    return { ...ctx, apiMod };
  }
  afterEach(() => { delete (globalThis as { fetch?: unknown }).fetch; });

  it('POSTs {refresh_token} to /auth/logout BEFORE wiping, then clears everything', async () => {
    const { storage, secure, asyncStore, apiMod } = freshApi();
    await storage.tokens.save('access-1', 'refresh-1');
    await storage.setJSON(storage.KEYS.drafts, [{ remark: MARKER }]);
    const calls: { url: string; body: unknown; draftsPresentAtCall: boolean }[] = [];
    (globalThis as { fetch?: unknown }).fetch = jest.fn(async (url: string, init: { body?: string }) => {
      calls.push({
        url, body: JSON.parse(init.body ?? '{}'),
        draftsPresentAtCall: asyncStore.__store.has(storage.KEYS.drafts),
      });
      return { ok: true, status: 200, text: async () => '{"message":"logged out"}' };
    });
    await apiMod.logoutSession();
    expect(calls).toHaveLength(1);
    expect(calls[0].url).toContain('/auth/logout');
    expect(calls[0].body).toEqual({ refresh_token: 'refresh-1' });
    expect(calls[0].draftsPresentAtCall).toBe(true); // server revoke happens before wipe
    expect(secure.__store.size).toBe(0);
    expect(asyncStore.__store.has(storage.KEYS.drafts)).toBe(false);
  });
  it('still wipes local data (incl. encryption key) when server call fails', async () => {
    const { storage, secure, asyncStore, apiMod } = freshApi();
    await storage.tokens.save('access-1', 'refresh-1');
    await storage.setJSON(storage.KEYS.drafts, [{ remark: MARKER }]);
    (globalThis as { fetch?: unknown }).fetch = jest.fn(async () => { throw new TypeError('offline'); });
    await expect(apiMod.logoutSession()).resolves.toBeUndefined();
    expect(secure.__store.size).toBe(0);
    expect(asyncStore.__store.has(storage.KEYS.drafts)).toBe(false);
  });
  it('skips server call when there is no refresh token, still wipes', async () => {
    const { storage, asyncStore, apiMod } = freshApi();
    await storage.setJSON(storage.KEYS.drafts, [{ remark: MARKER }]);
    const fetchMock = jest.fn(async () => ({ ok: true, status: 200, text: async () => '{}' }));
    (globalThis as { fetch?: unknown }).fetch = fetchMock;
    await apiMod.logoutSession();
    expect(fetchMock).not.toHaveBeenCalled();
    expect(asyncStore.__store.has(storage.KEYS.drafts)).toBe(false);
  });
});
