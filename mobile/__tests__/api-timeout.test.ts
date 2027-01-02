/**
 * api.ts deadline vs dead network: when our own timeoutMs abort
 * fires, the error code is TIMEOUT (status stays 0 so
 * isNetworkError / offline-queue callers are unchanged); a plain
 * fetch failure stays NETWORK. This is what lets the AI layer
 * report a 60s chat timeout as a timeout, not "offline".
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
  return {
    __esModule: true,
    default: {
      getItem: async (k: string) => store.get(k) ?? null,
      setItem: async (k: string, v: string) => { store.set(k, v); },
      removeItem: async (k: string) => { store.delete(k); },
      multiRemove: async (ks: string[]) => { ks.forEach((k) => store.delete(k)); },
      __store: store,
    },
  };
});

function freshApi() {
  jest.resetModules();
  // eslint-disable-next-line @typescript-eslint/no-var-requires
  return require('../src/lib/api');
}
const abortError = () =>
  Object.assign(new Error('aborted'), { name: 'AbortError' });

describe('api.ts TIMEOUT vs NETWORK', () => {
  it('deadline abort while waiting for headers -> TIMEOUT, status 0', async () => {
    const api = freshApi();
    (global as any).fetch = jest.fn((_url: string, init: any) =>
      new Promise((_res, rej) => {
        init.signal.addEventListener('abort', () => rej(abortError()));
      }));
    const err = await api.api('/ai/chat', {
      method: 'POST', timeoutMs: 20, rawText: true, body: { message: 'q' },
    }).catch((e: any) => e);
    expect(err).toMatchObject({ status: 0, code: 'TIMEOUT' });
    // Offline-queue semantics preserved.
    expect(api.isNetworkError(err)).toBe(true);
  });

  it('deadline abort while reading the body -> TIMEOUT', async () => {
    const api = freshApi();
    (global as any).fetch = jest.fn(async (_url: string, init: any) => ({
      ok: true, status: 200,
      text: () => new Promise((_res, rej) => {
        init.signal.addEventListener('abort', () => rej(abortError()));
      }),
      json: async () => ({}),
    }));
    const err = await api.api('/ai/chat', {
      method: 'POST', timeoutMs: 20, rawText: true, body: { message: 'q' },
    }).catch((e: any) => e);
    expect(err).toMatchObject({ status: 0, code: 'TIMEOUT' });
  });

  it('plain fetch failure stays NETWORK (offline)', async () => {
    const api = freshApi();
    (global as any).fetch = jest.fn(async () => {
      throw new TypeError('Network request failed');
    });
    const err = await api.api('/ai/chat', {
      method: 'POST', timeoutMs: 60000, rawText: true, body: { message: 'q' },
    }).catch((e: any) => e);
    expect(err).toMatchObject({ status: 0, code: 'NETWORK' });
    expect(api.isNetworkError(err)).toBe(true);
  });
});
