/**
 * Finding 2: setJSON must surface storage failures to the caller instead
 * of silently pretending an offline draft/queue was saved.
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
  const state = { failWrites: false };
  return {
    __esModule: true,
    default: {
      getItem: async (k: string) => store.get(k) ?? null,
      setItem: async (k: string, v: string) => {
        if (state.failWrites) throw new Error('disk full');
        store.set(k, v);
      },
      multiRemove: async (ks: string[]) => { ks.forEach((k) => store.delete(k)); },
      __store: store, __state: state,
    },
  };
});

function freshStorage() {
  jest.resetModules();
  // eslint-disable-next-line @typescript-eslint/no-var-requires
  const storage = require('../src/lib/storage');
  // eslint-disable-next-line @typescript-eslint/no-var-requires
  const secure = require('expo-secure-store');
  // eslint-disable-next-line @typescript-eslint/no-var-requires
  const asyncStore = require('@react-native-async-storage/async-storage').default;
  secure.__store.clear(); asyncStore.__store.clear();
  asyncStore.__state.failWrites = false;
  return { storage, secure, asyncStore };
}

describe('setJSON storage-error surfacing', () => {
  it('resolves on success and round-trips', async () => {
    const { storage } = freshStorage();
    await expect(storage.setJSON(storage.KEYS.drafts, [{ localId: 'd1' }]))
      .resolves.toBeUndefined();
    await expect(storage.getJSON(storage.KEYS.drafts, []))
      .resolves.toEqual([{ localId: 'd1' }]);
  });

  it('rejects with StorageError when the underlying write fails', async () => {
    const { storage, asyncStore } = freshStorage();
    asyncStore.__state.failWrites = true;
    const err = await storage.setJSON(storage.KEYS.drafts, [{ localId: 'd1' }])
      .then(() => null, (e: unknown) => e);
    expect(err).toBeInstanceOf(storage.StorageError);
    expect((err as Error).message).toContain('disk full');
    expect((err as Error).message).toContain('lost if the app closes');
    expect((err as any).key).toBe(storage.KEYS.drafts);
    // Nothing was persisted — the caller now knows, instead of believing
    // the draft was saved offline.
    expect(asyncStore.__store.has(storage.KEYS.drafts)).toBe(false);
  });

  it('rejects for non-sensitive keys too (no silent swallow anywhere)', async () => {
    const { storage, asyncStore } = freshStorage();
    asyncStore.__state.failWrites = true;
    await expect(storage.setJSON(storage.KEYS.lang, 'hi'))
      .rejects.toBeInstanceOf(storage.StorageError);
  });

  it('rejects (and writes no plaintext) when encryption is unavailable', async () => {
    const { storage, asyncStore } = freshStorage();
    const desc = Object.getOwnPropertyDescriptor(globalThis, 'crypto');
    Object.defineProperty(globalThis, 'crypto', { value: undefined, configurable: true });
    const warn = jest.spyOn(console, 'warn').mockImplementation(() => {});
    try {
      await expect(storage.setJSON(storage.KEYS.outbox, [{ id: 'op1' }]))
        .rejects.toBeInstanceOf(storage.StorageError);
      expect(asyncStore.__store.has(storage.KEYS.outbox)).toBe(false);
    } finally {
      warn.mockRestore();
      if (desc) Object.defineProperty(globalThis, 'crypto', desc);
    }
  });

  it('corrupt (non-base64) stored master key is replaced, not a permanent write failure', async () => {
    const { storage, secure } = freshStorage();
    secure.__store.set('fpa_offline_key_v2', '!!!not-base64!!!');
    await expect(storage.setJSON(storage.KEYS.drafts, [{ localId: 'd1' }]))
      .resolves.toBeUndefined();
    await expect(storage.getJSON(storage.KEYS.drafts, []))
      .resolves.toEqual([{ localId: 'd1' }]);
    expect(Buffer.from(secure.__store.get('fpa_offline_key_v2'), 'base64'))
      .toHaveLength(32);
  });

  it('wipeLocalData attempts every step even when one delete fails', async () => {
    const { storage, secure, asyncStore } = freshStorage();
    await storage.tokens.save('access-1', 'refresh-1');
    await storage.setJSON(storage.KEYS.drafts, [{ localId: 'd1' }]);
    const original = secure.deleteItemAsync;
    secure.deleteItemAsync = async (k: string) => {
      if (k === 'fpa_access_token') throw new Error('secure delete failed');
      secure.__store.delete(k);
    };
    try {
      // Error still surfaces, but key + records are gone regardless —
      // a shared device must not keep the previous user's drafts just
      // because clearing one token failed.
      await expect(storage.wipeLocalData()).rejects.toThrow('secure delete failed');
    } finally { secure.deleteItemAsync = original; }
    expect(secure.__store.has('fpa_offline_key_v2')).toBe(false);
    expect(asyncStore.__store.has(storage.KEYS.drafts)).toBe(false);
  });

  it('a later successful write recovers (error state can clear)', async () => {
    const { storage, asyncStore } = freshStorage();
    asyncStore.__state.failWrites = true;
    await expect(storage.setJSON(storage.KEYS.drafts, [{ localId: 'd1' }]))
      .rejects.toBeInstanceOf(storage.StorageError);
    asyncStore.__state.failWrites = false;
    await expect(storage.setJSON(storage.KEYS.drafts, [{ localId: 'd1' }]))
      .resolves.toBeUndefined();
    await expect(storage.getJSON(storage.KEYS.drafts, []))
      .resolves.toEqual([{ localId: 'd1' }]);
  });
});
