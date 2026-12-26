/** Input validation for scanned/typed codes — never trust camera payloads. */
export function cleanCode(raw: string): string { return (raw ?? '').trim().slice(0, 256); }
/** Barcode: printable ASCII, 4–64 chars, no whitespace/control chars. */
export function validateBarcode(raw: string): { ok: boolean; value: string; error?: string } {
  const value = cleanCode(raw);
  if (value.length < 4) return { ok: false, value, error: 'Barcode too short (min 4 characters).' };
  if (value.length > 64) return { ok: false, value, error: 'Barcode too long (max 64 characters).' };
  if (!/^[\x21-\x7E]+$/.test(value)) return { ok: false, value, error: 'Barcode contains invalid characters.' };
  return { ok: true, value };
}
/** Machine QR payload: bounded length, no control chars; server validates signature/content. */
export function validateQrPayload(raw: string): { ok: boolean; value: string; error?: string } {
  if ((raw ?? '').trim().length > 512) return { ok: false, value: '', error: 'QR payload too large.' };
  const value = cleanCode(raw);
  if (!value) return { ok: false, value, error: 'Empty QR code.' };
  if (/[\x00-\x1F\x7F]/.test(value)) return { ok: false, value, error: 'QR payload contains invalid characters.' };
  return { ok: true, value };
}
export function validateBatchLot(raw: string): { ok: boolean; value: string; error?: string } {
  const value = cleanCode(raw);
  if (!value) return { ok: false, value, error: 'Batch / lot is required.' };
  if (!/^[A-Za-z0-9][A-Za-z0-9\-_/. ]{0,63}$/.test(value)) return { ok: false, value, error: 'Batch / lot has invalid characters.' };
  return { ok: true, value };
}
/** Server URL: https required except localhost / LAN dev addresses. */
export function validateServerUrl(raw: string): { ok: boolean; value: string; error?: string } {
  const value = (raw ?? '').trim().replace(/\/+$/, '');
  let u: URL;
  try { u = new URL(value); } catch { return { ok: false, value, error: 'Enter a valid URL, e.g. https://fpa.example.com/api/v1' }; }
  const host = u.hostname;
  const isLocal = host === 'localhost' || host === '127.0.0.1' || host === '10.0.2.2' || /^192\.168\./.test(host) || /^10\./.test(host) || /^172\.(1[6-9]|2\d|3[01])\./.test(host);
  if (u.protocol !== 'https:' && !isLocal) return { ok: false, value, error: 'HTTPS is required for non-local servers.' };
  if (u.username || u.password) return { ok: false, value, error: 'URL must not contain credentials.' };
  return { ok: true, value };
}
/** Safe user-facing error: server message if present, never stack/internal detail. */
export function safeErrorMessage(e: any, fallback = 'Something went wrong. Please try again.'): string {
  const m = e?.apiMessage || e?.message;
  if (typeof m === 'string' && m.length > 0 && m.length < 240 && !/traceback|stack|sql|exception/i.test(m)) return m;
  return fallback;
}
