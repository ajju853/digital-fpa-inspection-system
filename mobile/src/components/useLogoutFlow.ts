/**
 * Logout flow shared by Profile / Settings / Change-password.
 *
 * Logout wipes unsynced drafts, the outbox and the voice queue (and the
 * offline encryption key), so when pending sync exists the user is told
 * exactly how much unsynced work is on the device and must choose:
 * sync first, explicitly discard it, or cancel. A plain confirm is only
 * shown when nothing would be lost. The store's logout() independently
 * throws PendingSyncError without an explicit force, so no caller can
 * bypass this by accident.
 */
import { useRouter } from 'expo-router';
import { useApp } from '../lib/store';
import { PendingSyncError, pendingSyncMessage } from '../lib/pendingSync';
import { showAlert } from '../lib/alert';

export function useLogoutFlow(): () => void {
  const { logout, pendingSync, syncNow } = useApp();
  const router = useRouter();

  const doLogout = async (force: boolean) => {
    try {
      await logout({ force });
      router.replace('/login');
    } catch (e: any) {
      if (e instanceof PendingSyncError) {
        // Counts changed since the dialog opened (e.g. sync partially
        // completed) — show the fresh counts, never wipe silently.
        showAlert('Unsynced work on this device', pendingSyncMessage(e.summary), [
          { text: 'Cancel', style: 'cancel' },
          { text: 'Discard & log out', style: 'destructive', onPress: () => doLogout(true) },
        ]);
      } else {
        // The store clears the session/user before rethrowing a wipe
        // error, so still leave for /login — staying on Profile/Settings
        // (Settings is a public segment, so AuthGuard would not redirect)
        // looked exactly like "logout does nothing".
        router.replace('/login');
        showAlert('Log out', 'You are logged out. Local cleanup reported: '
          + String(e?.message ?? 'please try again.'));
      }
    }
  };

  return () => {
    if (!pendingSync.hasPending) {
      showAlert('Log out?', 'Local drafts, sync queue and tokens will be cleared from this device.', [
        { text: 'Cancel', style: 'cancel' },
        { text: 'Log out', style: 'destructive', onPress: () => doLogout(false) },
      ]);
      return;
    }
    showAlert('Unsynced work on this device', pendingSyncMessage(pendingSync), [
      { text: 'Cancel', style: 'cancel' },
      {
        text: 'Sync now',
        onPress: async () => {
          const r = await syncNow();
          showAlert('Sync', r.message, [
            { text: 'Stay logged in', style: 'cancel' },
            { text: 'Log out', style: 'destructive', onPress: () => doLogout(false) },
          ]);
        },
      },
      { text: 'Discard & log out', style: 'destructive', onPress: () => doLogout(true) },
    ]);
  };
}
