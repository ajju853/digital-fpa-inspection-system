/**
 * Deep-link / route-param allowlists (SEC-FPA-030).
 *
 * The app registers the `fpa-inspection://` scheme, so ANY other app or
 * web page can open screens with attacker-chosen params. Route params
 * are therefore untrusted input, exactly like scanned codes:
 * - ids must be UUIDs before they are interpolated into API paths
 *   (a crafted id containing `/../` segments must never reach fetch);
 * - enum-like params (photo type, barcode step, return target, result
 *   status) are allowlisted, never echoed into behaviour verbatim;
 * - image-preview only displays vault files, app-cache captures, or
 *   images on the configured API origin — never an arbitrary file://
 *   path or third-party URL supplied by a deep link;
 * - free-text display params are length/control-char bounded.
 * Internal navigation passes values that already satisfy these rules.
 */
import { isUuid } from './offlineSync';
import { isVaultUri } from './photoVault';

export const validUuidParam = (v: unknown): string | null =>
  (isUuid(v) ? v : null);

/** Photo types the camera screen may attach (backend PHOTO_TYPE set
 * used by mobile flows; GOLDEN_COMPARISON goes through its own flow). */
export const ALLOWED_PHOTO_TYPES = [
  'GENERAL', 'CHECKPOINT',
  'BARCODE_INTERNAL', 'BARCODE_EXTERNAL', 'BARCODE_BIN_CARD',
] as const;
export const validPhotoType = (v: unknown): string =>
  (typeof v === 'string'
    && (ALLOWED_PHOTO_TYPES as readonly string[]).includes(v)
    ? v : 'GENERAL');

/** Screens the camera may return to. Anything else -> summary flow. */
export const validReturnTo = (v: unknown): string | null =>
  (v === '/barcode-photos' ? v : null);

/** Barcode wizard step: strictly 1..3. */
export const validBarcodeStep = (v: unknown): number => {
  const n = typeof v === 'string' && /^[123]$/.test(v) ? Number(v) : 1;
  return n;
};

const RESULT_STATUSES = [
  'APPROVED', 'REJECTED', 'UNDER_REVIEW', 'DRAFT', 'SUBMITTED',
] as const;
/** Result status for success/rejection screens: allowlisted, and an
 * unknown/missing status is NEVER rendered as approved. */
export const validResultStatus = (v: unknown): string => {
  const s = typeof v === 'string' ? v.toUpperCase() : '';
  return (RESULT_STATUSES as readonly string[]).includes(s) ? s : 'UNKNOWN';
};

/** Bounded display text from a route param (reference number, reasons,
 * area/machine/checkpoint labels): strip control chars, cap length. */
export const safeParamText = (v: unknown, max = 200): string => {
  if (typeof v !== 'string') return '';
  // eslint-disable-next-line no-control-regex
  return v.replace(/[\x00-\x1F\x7F]/g, ' ').trim().slice(0, max);
};

/** Bounded multi-line display text (rejection reasons / NG list):
 * newlines survive as line separators, every other control char is
 * stripped, each line and the line count are capped. */
export const safeParamLines = (v: unknown, maxLines = 25, maxLine = 240): string[] => {
  if (typeof v !== 'string') return [];
  return v.split('\n')
    // eslint-disable-next-line no-control-regex
    .map((l) => l.replace(/[\x00-\x09\x0B-\x1F\x7F]/g, ' ').trim().slice(0, maxLine))
    .filter(Boolean)
    .slice(0, maxLines);
};

/** Checkpoint/machine codes from params: short printable token only. */
export const validCodeParam = (v: unknown): string => {
  const s = safeParamText(v, 64);
  return /^[A-Za-z0-9][A-Za-z0-9\-_./ ]*$/.test(s) ? s : '';
};

/**
 * May image-preview display this URI? Allowed: encrypted vault files,
 * legacy app-cache captures (file://…/cache/… image), blob/data from
 * the web picker session, and http(s) images — the latter still pass
 * through AuthImage, which refuses any origin other than the API base
 * and only attaches the token there. Arbitrary file:// paths (other
 * app data, documents) and non-image schemes are refused.
 */
export function isAllowedPreviewUri(uri: unknown): uri is string {
  if (typeof uri !== 'string' || !uri || uri.length > 2048) return false;
  if (/[\x00-\x1F\x7F]/.test(uri) || uri.includes('..')) return false;
  if (isVaultUri(uri)) return true;
  if (/^https?:\/\//i.test(uri)) return true; // origin checked by AuthImage
  if (/^(blob:|data:image\/)/i.test(uri)) return true;
  if (/^file:\/\//i.test(uri)) {
    return /\/cache\//i.test(uri)
      && /\.(jpe?g|png|webp|heic)$/i.test(uri.split('?')[0]);
  }
  return false;
}
