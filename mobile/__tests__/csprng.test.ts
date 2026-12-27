/**
 * FPA-QA-001: native offline persistence must not fail closed.
 * RN/Hermes has no globalThis.crypto — these tests delete it (simulating
 * native) and prove expo-crypto (mocked native module) is wired as the
 * CSPRNG for key/IV generation and encrypted draft persistence.
 * Physical-device verification remains a manual step (see lib/csprng.ts).
 */
jest.mock('react-native', () => ({ Platform: { OS: 'android' } }));
jest.mock('expo-crypto', () => {
  let counter = 0;
  const calls: number[] = [];
  return {
    // Deterministic stand-in for the OS CSPRNG: distinct bytes per call,
    // and enforces expo-crypto's real 1024-byte cap.
    getRandomBytes: (n: number) => {
      if (n > 1024) throw new TypeError('byteCount must be <= 1024');
      calls.push(n);
      const out = new Uint8Array(n);
      for (let i = 0; i < n; i++) out[i] = (counter + i) & 0xff;
      counter += n + 1;
      return out;
    },
    __calls: calls,
  };
});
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
      multiRemove: async (ks: string[]) => { ks.forEach((k) => store.delete(k)); },
      __store: store,
    },
  };
});

const realCrypto = (globalThis as any).crypto;

function withoutGlobalCrypto<T>(fn: () => T): T {
  (globalThis as any).crypto = undefined;
  try { return fn(); } finally { (globalThis as any).crypto = realCrypto; }
}
async function withoutGlobalCryptoAsync<T>(fn: () => Promise<T>): Promise<T> {
  (globalThis as any).crypto = undefined;
  try { return await fn(); } finally { (globalThis as any).crypto = realCrypto; }
}

describe('FPA-QA-001 native CSPRNG wiring', () => {
  it('fails closed with no global crypto and no registered source', () => {
    jest.resetModules();
    const crypto = require('../src/lib/crypto');
    withoutGlobalCrypto(() => {
      expect(crypto.hasCSPRNG()).toBe(false);
      expect(() => crypto.randomBytes(32))
        .toThrow(crypto.CryptoUnavailableError);
    });
  });

  it('importing csprng registers expo-crypto as the random source', () => {
    jest.resetModules();
    const crypto = require('../src/lib/crypto');
    require('../src/lib/csprng'); // app-entry import, as in _layout.tsx
    withoutGlobalCrypto(() => {
      expect(crypto.hasCSPRNG()).toBe(true);
      const a = crypto.randomBytes(32);
      const b = crypto.randomBytes(32);
      expect(a).toHaveLength(32);
      expect(Buffer.from(a).equals(Buffer.from(b))).toBe(false);
    });
  });

  it('chunks requests over expo-crypto 1024-byte cap', () => {
    jest.resetModules();
    const { expoCryptoRandomBytes } = require('../src/lib/csprng');
    const expoCrypto = require('expo-crypto');
    expoCrypto.__calls.length = 0;
    const out = expoCryptoRandomBytes(2500);
    expect(out).toHaveLength(2500);
    expect(expoCrypto.__calls).toEqual([1024, 1024, 452]);
  });

  it('encrypted draft persists and roundtrips without global crypto (native sim)', async () => {
    jest.resetModules();
    require('../src/lib/csprng');
    const storage = require('../src/lib/storage');
    const asyncStore =
      require('@react-native-async-storage/async-storage').default;
    const secure = require('expo-secure-store');
    asyncStore.__store.clear(); secure.__store.clear();

    const draft = [{ localId: 'd1', remark: 'SECRET_MARKER_native_draft' }];
    await withoutGlobalCryptoAsync(async () => {
      await storage.setJSON(storage.KEYS.drafts, draft);
      const raw = asyncStore.__store.get(storage.KEYS.drafts);
      expect(raw).toBeTruthy();
      expect(raw).not.toContain('SECRET_MARKER_native_draft');
      expect(JSON.parse(raw).v).toBe(3); // encrypted AAD-bound envelope (SEC-FPA-031)
      // Master key generated via expo-crypto, stored only in SecureStore.
      expect(secure.__store.size).toBeGreaterThan(0);
      const back = await storage.getJSON(storage.KEYS.drafts, []);
      expect(back).toEqual(draft);
    });
  });
});
