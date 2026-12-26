/**
 * Native CSPRNG wiring (FPA-QA-001).
 *
 * React Native 0.76 / Hermes provides no globalThis.crypto.getRandomValues,
 * and importing expo-crypto does NOT polyfill it — so offline encryption
 * (lib/crypto.ts) failed closed on native and drafts/outbox were
 * memory-only, lost on app kill.
 *
 * Fix: app entry (app/_layout.tsx) imports this module FIRST, before the
 * store/storage modules load. It registers expo-crypto's getRandomBytes
 * (backed by the OS CSPRNG in the native module) as crypto.ts's random
 * source. On web/Node, global WebCrypto exists and takes precedence;
 * registering this source is harmless there.
 *
 * expo-crypto caps getRandomBytes at 1024 bytes per call — chunked here.
 * Its __DEV__ Math.random fallback only triggers under remote JS
 * debugging (no nativeCallSyncHook); production/dev builds use the
 * native implementation.
 *
 * REMAINING DEVICE STEP: on a physical Android device / dev build,
 * verify an offline draft persists encrypted across app kill + relaunch
 * and is wiped on logout. Jest cannot prove native module behaviour.
 */
import * as ExpoCrypto from 'expo-crypto';
import { registerRandomSource } from './crypto';

const EXPO_CRYPTO_MAX_BYTES = 1024;

export function expoCryptoRandomBytes(n: number): Uint8Array {
  const out = new Uint8Array(n);
  for (let off = 0; off < n; off += EXPO_CRYPTO_MAX_BYTES) {
    const chunk = ExpoCrypto.getRandomBytes(
      Math.min(EXPO_CRYPTO_MAX_BYTES, n - off));
    out.set(chunk, off);
  }
  return out;
}

registerRandomSource(expoCryptoRandomBytes);
