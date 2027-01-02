/** Input validation for scanned/typed codes — never trust camera payloads. */
export function cleanCode(raw: string): string { return (raw ?? '').trim().slice(0, 256); }
/** Barcode: printable ASCII, 4–64 chars, no whitespace/control chars. */
export type ValidationResult = {
  ok: boolean; value: string; error?: string;
  /** i18n key for `error` so screens localize instead of showing
   * raw English. */
  errorKey?: string;
};
export function validateBarcode(raw: string): ValidationResult {
  const value = cleanCode(raw);
  if (value.length < 4) return { ok: false, value, error: 'Barcode too short (min 4 characters).', errorKey: 'flow.validation.barcodeTooShort' };
  if (value.length > 64) return { ok: false, value, error: 'Barcode too long (max 64 characters).', errorKey: 'flow.validation.barcodeTooLong' };
  if (!/^[\x21-\x7E]+$/.test(value)) return { ok: false, value, error: 'Barcode contains invalid characters.', errorKey: 'flow.validation.barcodeInvalidChars' };
  return { ok: true, value };
}
/** Machine QR payload: bounded length, no control chars; server validates signature/content. */
export function validateQrPayload(raw: string): ValidationResult {
  if ((raw ?? '').trim().length > 512) return { ok: false, value: '', error: 'QR payload too large.', errorKey: 'flow.validation.qrTooLarge' };
  const value = cleanCode(raw);
  if (!value) return { ok: false, value, error: 'Empty QR code.', errorKey: 'flow.validation.qrEmpty' };
  if (/[\x00-\x1F\x7F]/.test(value)) return { ok: false, value, error: 'QR payload contains invalid characters.', errorKey: 'flow.validation.qrInvalidChars' };
  return { ok: true, value };
}
export function validateBatchLot(raw: string): ValidationResult {
  const value = cleanCode(raw);
  if (!value) return { ok: false, value, error: 'Batch / lot is required.', errorKey: 'flow.validation.batchLotRequired' };
  if (!/^[A-Za-z0-9][A-Za-z0-9\-_/. ]{0,63}$/.test(value)) return { ok: false, value, error: 'Batch / lot has invalid characters.', errorKey: 'flow.validation.batchLotInvalidChars' };
  return { ok: true, value };
}
/** True in Expo dev builds / Expo Go development mode (__DEV__).
 * Production builds must never accept cleartext LAN servers: anyone on
 * the plant Wi-Fi could MITM credentials/tokens (SEC-FPA-001). */
export const isDevBuild = (): boolean =>
  (globalThis as { __DEV__?: boolean }).__DEV__ === true;

const LOOPBACK_HOSTS = new Set(['localhost', '127.0.0.1', '::1', '[::1]',
  // Android emulator alias for the host machine's loopback — traffic
  // never leaves the dev machine, so it stays allowed in every build.
  '10.0.2.2']);
const isLanHost = (host: string): boolean =>
  /^192\.168\./.test(host) || /^10\./.test(host) ||
  /^172\.(1[6-9]|2\d|3[01])\./.test(host) || /\.local$/.test(host);

/**
 * Server URL (SEC-FPA-001):
 * - Production: HTTPS only, except loopback/emulator-alias http for
 *   on-device development against a local backend.
 * - Dev builds (__DEV__) additionally allow http to LAN addresses so
 *   the documented phone-on-plant-Wi-Fi dev workflow keeps working;
 *   that allowance is compiled out of production behaviour.
 * Credential-bearing URLs and non-http(s) schemes are always rejected.
 */
export function validateServerUrl(
  raw: string, opts: { devBuild?: boolean } = {},
): { ok: boolean; value: string; error?: string } {
  const value = (raw ?? '').trim().replace(/\/+$/, '');
  let u: URL;
  try { u = new URL(value); } catch { return { ok: false, value, error: 'Enter a valid URL, e.g. http://localhost:8000/api/v1 (dev) or https://fpa.example.com/api/v1 (production)' }; }
  if (u.protocol !== 'https:' && u.protocol !== 'http:') {
    return { ok: false, value, error: 'Server URL must start with https://' };
  }
  if (u.username || u.password) return { ok: false, value, error: 'URL must not contain credentials.' };
  if (u.protocol === 'http:') {
    const host = u.hostname.toLowerCase();
    const dev = opts.devBuild ?? isDevBuild();
    if (!LOOPBACK_HOSTS.has(host) && !(dev && isLanHost(host))) {
      return {
        ok: false, value,
        error: dev
          ? 'HTTPS is required except for localhost / LAN dev servers.'
          : 'HTTPS is required. Plain HTTP servers are only allowed in development builds.',
      };
    }
  }
  return { ok: true, value };
}
/** Safe user-facing error: server message if present, never stack/internal detail. */
export function safeErrorMessage(e: any, fallback = 'Something went wrong. Please try again.'): string {
  const m = e?.apiMessage || e?.message;
  if (typeof m === 'string' && m.length > 0 && m.length < 240 && !/traceback|stack|sql|exception/i.test(m)) return m;
  return fallback;
}

/** Clean display label for the configured server base: host[:port] only,
 * never the raw scheme + /api/v1 path on the login screen. */
export function serverDisplayLabel(base: string | null | undefined): string {
  if (!base) return '';
  try { return new URL(base).host; } catch { return base.replace(/^https?:\/\//, '').replace(/\/.*$/, ''); }
}
