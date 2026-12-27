/**
 * Expo Web Alert.alert is a no-op in react-native-web — showAlert must
 * give web real dialogs while native keeps Alert.alert, and the logout
 * flow must never silently discard unsynced work on web.
 */
const mockPlatform = { OS: 'web' as string };
const mockNativeAlert = jest.fn();
const mockLogout = jest.fn();
const mockSyncNow = jest.fn();
const mockReplace = jest.fn();
let mockPending: any = { drafts: 0, outbox: 0, voice: 0, total: 0, hasPending: false };

jest.mock('react-native', () => ({
  Platform: mockPlatform,
  Alert: { alert: (...args: any[]) => mockNativeAlert(...args) },
}));
jest.mock('expo-router', () => ({ useRouter: () => ({ replace: mockReplace }) }));
jest.mock('../src/lib/store', () => ({
  useApp: () => ({ logout: mockLogout, pendingSync: mockPending, syncNow: mockSyncNow }),
}));

import { showAlert } from '../src/lib/alert';
import { useLogoutFlow } from '../src/components/useLogoutFlow';
import { PendingSyncError } from '../src/lib/pendingSync';

/* Minimal fake DOM for the 3-option web modal. */
class FakeEl {
  children: FakeEl[] = [];
  style: Record<string, string> = {};
  textContent = '';
  type = '';
  removed = false;
  listeners: Record<string, ((e: any) => void)[]> = {};
  constructor(public tag: string) {}
  setAttribute() {}
  appendChild(c: FakeEl) { this.children.push(c); return c; }
  addEventListener(t: string, fn: (e: any) => void) { (this.listeners[t] ??= []).push(fn); }
  remove() { this.removed = true; }
  click(target: any = this) { (this.listeners.click ?? []).forEach((fn) => fn({ target })); }
  findButtons(): FakeEl[] {
    return this.children.flatMap((c) => [...(c.tag === 'button' ? [c] : []), ...c.findButtons()]);
  }
}

let body: FakeEl;
const flush = () => new Promise((r) => setImmediate(r));

beforeEach(() => {
  jest.clearAllMocks();
  mockPlatform.OS = 'web';
  mockPending = { drafts: 0, outbox: 0, voice: 0, total: 0, hasPending: false };
  mockLogout.mockResolvedValue(undefined);
  mockSyncNow.mockResolvedValue({ message: 'All synced.' });
  body = new FakeEl('body');
  (globalThis as any).window = { alert: jest.fn(), confirm: jest.fn(() => true) };
  (globalThis as any).document = {
    body,
    createElement: (tag: string) => new FakeEl(tag),
    addEventListener: jest.fn(),
    removeEventListener: jest.fn(),
  };
});

const modalButtons = () => body.children[0].findButtons();
const clickModal = (text: string) => {
  const btn = modalButtons().find((b) => b.textContent === text);
  if (!btn) throw new Error(`modal button not found: ${text}; have ${modalButtons().map((b) => b.textContent)}`);
  btn.click();
};

describe('showAlert', () => {
  it('native delegates to Alert.alert unchanged', () => {
    mockPlatform.OS = 'android';
    const buttons = [{ text: 'Cancel', style: 'cancel' as const }, { text: 'Log out', onPress: jest.fn() }];
    showAlert('Log out?', 'Sure?', buttons);
    expect(mockNativeAlert).toHaveBeenCalledWith('Log out?', 'Sure?', buttons);
    expect((globalThis as any).window.alert).not.toHaveBeenCalled();
  });

  it('web with no buttons uses window.alert', () => {
    showAlert('Done', 'Password changed.');
    expect((globalThis as any).window.alert).toHaveBeenCalledWith('Done\n\nPassword changed.');
  });

  it('web with one button alerts then runs its onPress', () => {
    const onPress = jest.fn();
    showAlert('Server changed', 'Sign in again.', [{ text: 'OK', onPress }]);
    expect((globalThis as any).window.alert).toHaveBeenCalled();
    expect(onPress).toHaveBeenCalledTimes(1);
  });

  it('web cancel+action uses window.confirm; OK runs action only', () => {
    const action = jest.fn(); const cancel = jest.fn();
    showAlert('Log out?', 'Clear local data?', [
      { text: 'Cancel', style: 'cancel', onPress: cancel },
      { text: 'Log out', style: 'destructive', onPress: action },
    ]);
    expect((globalThis as any).window.confirm).toHaveBeenCalled();
    expect(action).toHaveBeenCalledTimes(1);
    expect(cancel).not.toHaveBeenCalled();
  });

  it('web cancel+action: dismissing confirm runs cancel, never the action', () => {
    (globalThis as any).window.confirm = jest.fn(() => false);
    const action = jest.fn(); const cancel = jest.fn();
    showAlert('Discard?', 'Unsaved work.', [
      { text: 'Cancel', style: 'cancel', onPress: cancel },
      { text: 'Discard & log out', style: 'destructive', onPress: action },
    ]);
    expect(action).not.toHaveBeenCalled();
    expect(cancel).toHaveBeenCalledTimes(1);
  });

  it('web 3-option flow renders a modal; each choice runs only its onPress', () => {
    const sync = jest.fn(); const discard = jest.fn(); const cancel = jest.fn();
    showAlert('Unsynced work', '2 drafts pending.', [
      { text: 'Cancel', style: 'cancel', onPress: cancel },
      { text: 'Sync now', onPress: sync },
      { text: 'Discard & log out', style: 'destructive', onPress: discard },
    ]);
    expect(modalButtons().map((b) => b.textContent)).toEqual(['Cancel', 'Sync now', 'Discard & log out']);
    clickModal('Sync now');
    expect(sync).toHaveBeenCalledTimes(1);
    expect(discard).not.toHaveBeenCalled();
    expect(cancel).not.toHaveBeenCalled();
  });

  it('web modal backdrop dismiss is Cancel — never discard', () => {
    const discard = jest.fn(); const cancel = jest.fn();
    showAlert('Unsynced work', '2 drafts pending.', [
      { text: 'Cancel', style: 'cancel', onPress: cancel },
      { text: 'Sync now', onPress: jest.fn() },
      { text: 'Discard & log out', style: 'destructive', onPress: discard },
    ]);
    body.children[0].click(body.children[0]); // backdrop
    expect(discard).not.toHaveBeenCalled();
    expect(cancel).toHaveBeenCalledTimes(1);
  });
});

describe('useLogoutFlow on web', () => {
  it('no pending: confirm logs out (force false) and navigates to /login', async () => {
    useLogoutFlow()();
    await flush();
    expect((globalThis as any).window.confirm).toHaveBeenCalled();
    expect(mockLogout).toHaveBeenCalledWith({ force: false });
    expect(mockReplace).toHaveBeenCalledWith('/login');
  });

  it('no pending: cancelling confirm does not log out', async () => {
    (globalThis as any).window.confirm = jest.fn(() => false);
    useLogoutFlow()();
    await flush();
    expect(mockLogout).not.toHaveBeenCalled();
    expect(mockReplace).not.toHaveBeenCalled();
  });

  it('pending: modal offers Sync / Discard / Cancel; Cancel keeps everything', async () => {
    mockPending = { drafts: 1, outbox: 1, voice: 0, total: 2, hasPending: true };
    useLogoutFlow()();
    expect(modalButtons().map((b) => b.textContent)).toEqual(['Cancel', 'Sync now', 'Discard & log out']);
    clickModal('Cancel');
    await flush();
    expect(mockLogout).not.toHaveBeenCalled();
    expect(mockSyncNow).not.toHaveBeenCalled();
  });

  it('pending: Discard & log out is explicit force:true', async () => {
    mockPending = { drafts: 1, outbox: 0, voice: 0, total: 1, hasPending: true };
    useLogoutFlow()();
    clickModal('Discard & log out');
    await flush();
    expect(mockLogout).toHaveBeenCalledWith({ force: true });
    expect(mockReplace).toHaveBeenCalledWith('/login');
  });

  it('pending: Sync now syncs, then confirm logs out without force', async () => {
    mockPending = { drafts: 1, outbox: 0, voice: 0, total: 1, hasPending: true };
    useLogoutFlow()();
    clickModal('Sync now');
    await flush(); await flush();
    expect(mockSyncNow).toHaveBeenCalledTimes(1);
    expect((globalThis as any).window.confirm).toHaveBeenCalled(); // Stay logged in / Log out
    expect(mockLogout).toHaveBeenCalledWith({ force: false });
    expect(mockReplace).toHaveBeenCalledWith('/login');
  });

  it('PendingSyncError mid-logout re-asks; never bypassed silently', async () => {
    const summary = { drafts: 1, outbox: 0, voice: 0, total: 1, hasPending: true };
    mockLogout
      .mockRejectedValueOnce(new PendingSyncError(summary as any))
      .mockResolvedValueOnce(undefined);
    (globalThis as any).window.confirm = jest.fn(() => true);
    useLogoutFlow()();
    await flush(); await flush();
    // First confirm = Log out?, second = Discard & log out after the error.
    expect((globalThis as any).window.confirm).toHaveBeenCalledTimes(2);
    expect(mockLogout).toHaveBeenNthCalledWith(1, { force: false });
    expect(mockLogout).toHaveBeenNthCalledWith(2, { force: true });
  });
});
