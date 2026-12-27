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

  it('transient read failure preserves the record (fallback never overwrites it)', async () => {
    const { storage, secure, asyncStore } = freshStorage();
    await storage.setJSON(storage.KEYS.drafts, [{ localId: 'real-draft' }]);
    const sealedBefore = asyncStore.__store.get(storage.KEYS.drafts);
    // Simulate an app restart (key cache empty) + one transient
    // SecureStore failure during the load, then recovery.
    jest.resetModules();
    // Fresh module registry = fresh mock stores; carry the persisted
    // bytes over so this is a restart, not a new device.
    // eslint-disable-next-line @typescript-eslint/no-var-requires
    const secure2 = require('expo-secure-store');
    // eslint-disable-next-line @typescript-eslint/no-var-requires
    const async2 = require('@react-native-async-storage/async-storage').default;
    for (const [k, v] of secure.__store) secure2.__store.set(k, v);
    for (const [k, v] of asyncStore.__store) async2.__store.set(k, v);
    // eslint-disable-next-line @typescript-eslint/no-var-requires
    const storage2 = require('../src/lib/storage');
    const originalGet = secure2.getItemAsync;
    let failOnce = true;
    secure2.getItemAsync = async (k: string) => {
      if (failOnce && k === 'fpa_offline_key_v2') {
        failOnce = false; throw new Error('keystore temporarily unavailable');
      }
      return originalGet(k);
    };
    try {
      // Load falls back to [] ...
      await expect(storage2.getJSON(storage2.KEYS.drafts, [])).resolves.toEqual([]);
      // ... and persisting that fallback must REFUSE, not destroy the
      // real encrypted drafts (the store re-persists loaded state).
      await expect(storage2.setJSON(storage2.KEYS.drafts, []))
        .rejects.toBeInstanceOf(storage2.StorageError);
      expect(async2.__store.get(storage2.KEYS.drafts)).toBe(sealedBefore);
      // A successful re-read clears the preservation mark.
      await expect(storage2.getJSON(storage2.KEYS.drafts, []))
        .resolves.toEqual([{ localId: 'real-draft' }]);
      await expect(storage2.setJSON(storage2.KEYS.drafts, [{ localId: 'd2' }]))
        .resolves.toBeUndefined();
    } finally { secure2.getItemAsync = originalGet; }
  });

  it('wipe cannot be undone by a write that started before it', async () => {
    const { storage, secure, asyncStore } = freshStorage();
    await storage.setJSON(storage.KEYS.drafts, [{ localId: 'd1' }]);
    // Slow the AsyncStorage write so the wipe starts mid-write.
    const originalSet = asyncStore.setItem;
    let release: () => void = () => {};
    const gate = new Promise<void>((r) => { release = r; });
    let gated = true;
    asyncStore.setItem = async (k: string, v: string) => {
      if (gated) { gated = false; await gate; }
      return originalSet(k, v);
    };
    try {
      const write = storage.setJSON(storage.KEYS.drafts, [{ localId: 'late' }]);
      const wipe = storage.wipeLocalData();
      release();
      await write; // started before wipe: lands, then wipe deletes it
      await wipe;
    } finally { asyncStore.setItem = originalSet; }
    expect(asyncStore.__store.has(storage.KEYS.drafts)).toBe(false);
    expect(secure.__store.has('fpa_offline_key_v2')).toBe(false);
    // And a write attempted DURING a wipe is refused outright.
    const originalRemove = asyncStore.multiRemove;
    let releaseWipe: () => void = () => {};
    const wipeGate = new Promise<void>((r) => { releaseWipe = r; });
    asyncStore.multiRemove = async (ks: string[]) => {
      await wipeGate; return originalRemove(ks);
    };
    try {
      const wipe2 = storage.wipeLocalData();
      await expect(storage.setJSON(storage.KEYS.drafts, [{ localId: 'x' }]))
        .rejects.toBeInstanceOf(storage.StorageError);
      await expect(storage.tokens.save('a', 'r')).rejects.toThrow(/wipe in progress/);
      releaseWipe();
      await wipe2;
    } finally { asyncStore.multiRemove = originalRemove; }
    expect(asyncStore.__store.has(storage.KEYS.drafts)).toBe(false);
    expect(secure.__store.has('fpa_access_token')).toBe(false);
  });
});
