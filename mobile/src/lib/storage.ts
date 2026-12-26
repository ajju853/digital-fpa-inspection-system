/**
 * Storage policy (security):
 * - Auth tokens ONLY in SecureStore (Keychain/Keystore). NEVER AsyncStorage.
 * - AsyncStorage holds non-secret data only: server URL, language, offline
 *   drafts (minimum fields), outbox, cached reference data.
 * - Logout wipes tokens + drafts + outbox + caches (shared-device safety).
 * Web fallback: SecureStore unavailable → sessionStorage (tab-scoped).
 */
import { Platform } from 'react-native';
import * as SecureStore from 'expo-secure-store';
import AsyncStorage from '@react-native-async-storage/async-storage';

const ACCESS = 'fpa_access_token'; const REFRESH = 'fpa_refresh_token';
async function secureSet(k: string, v: string | null) {
  if (Platform.OS === 'web') { if (v) sessionStorage.setItem(k, v); else sessionStorage.removeItem(k); return; }
  if (v) await SecureStore.setItemAsync(k, v, { keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY });
  else await SecureStore.deleteItemAsync(k);
}
async function secureGet(k: string): Promise<string | null> {
  if (Platform.OS === 'web') return sessionStorage.getItem(k);
  return SecureStore.getItemAsync(k);
}
export const tokens = {
  getAccess: () => secureGet(ACCESS),
  getRefresh: () => secureGet(REFRESH),
  async save(access: string, refresh: string) { await secureSet(ACCESS, access); await secureSet(REFRESH, refresh); },
  async clear() { await secureSet(ACCESS, null); await secureSet(REFRESH, null); },
};
export const KEYS = {
  serverUrl: 'fpa_server_url', lang: 'fpa_lang', drafts: 'fpa_drafts_v1',
  outbox: 'fpa_outbox_v1', refCache: 'fpa_refcache_v1', userCache: 'fpa_user_v1',
  deviceId: 'fpa_device_id', voiceQueue: 'fpa_voice_queue_v1',
  cpTranslations: 'fpa_cp_translations_v1',
};
export async function getJSON<T>(key: string, fallback: T): Promise<T> {
  try { const raw = await AsyncStorage.getItem(key); return raw ? (JSON.parse(raw) as T) : fallback; }
  catch { return fallback; }
}
export async function setJSON(key: string, value: unknown) {
  try { await AsyncStorage.setItem(key, JSON.stringify(value)); } catch { /* storage full — draft kept in memory */ }
}
export async function wipeLocalData() {
  await tokens.clear();
  await AsyncStorage.multiRemove([KEYS.drafts, KEYS.outbox, KEYS.refCache, KEYS.userCache, KEYS.voiceQueue, KEYS.cpTranslations]);
}
