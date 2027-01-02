import { api, apiBlob, qs } from './api';

// Dispatch & Label Verification Gate (Module 1, backend /dispatch).
// Backend RBAC + fail-closed gate + four-eyes waiver are
// authoritative; helpers here are pure presentation/validation
// mirrors for unit tests. A BLOCK is never shown as OK locally.

export type DispatchStatus = 'OPEN' | 'VERIFIED' | 'BLOCKED' | 'CLOSED';
export type DispatchVerdict = 'OK' | 'BLOCK' | 'WAIVED';

export interface BlockingReason {
  code: string; message: string;
  hold_tag_nos?: string[]; [key: string]: unknown;
}

export interface DispatchWaiver {
  id: string; reason: string; approved_by: string;
  approved_by_name: string | null; expires_at: string;
  created_at: string; expired: boolean;
}

export interface DispatchScan {
  id: string; session_id: string; client_event_id: string;
  internal_lot_code: string; customer_label_raw: string;
  parsed_part_no: string | null; parsed_rev: string | null;
  parsed_qty: number | null; verdict: DispatchVerdict;
  blocking_reasons: BlockingReason[];
  material_batch_id: string | null;
  scanned_by: string; scanned_by_name: string | null;
  scanned_at: string; waiver: DispatchWaiver | null;
  duplicate?: boolean; session?: DispatchSession;
}

export interface DispatchPills {
  fpa: boolean | null; qty: boolean | null;
  label: boolean | null; hold: boolean | null;
}

export interface DispatchSession {
  id: string; dispatch_no: string; customer_name: string;
  dock_code: string; expected_part_id: string;
  expected_part_number: string | null;
  expected_part_name: string | null;
  expected_revision_id: string;
  expected_revision_code: string | null;
  expected_qty: number; status: DispatchStatus; is_demo: boolean;
  created_by: string; created_by_name: string | null;
  closed_by: string | null; closed_at: string | null;
  version: number; created_at: string; updated_at: string;
  scan_count: number; ok_count: number; blocked_count: number;
  waived_count: number; cleared_qty: number; remaining_qty: number;
  pills: DispatchPills; latest_verdict: DispatchVerdict | null;
  scans: DispatchScan[]; duplicate?: boolean;
}

export interface DispatchList {
  data: DispatchSession[]; next_cursor: string | null;
  summary: {
    open: number; verified: number; blocked: number; closed: number;
    scans_ok: number; scans_blocked: number; scans_waived: number;
  };
}

export const STATUS_FILTERS = ['ALL', 'OPEN', 'VERIFIED', 'BLOCKED',
  'CLOSED'] as const;

export function statusLabel(status?: string | null): string {
  switch ((status || '').toUpperCase()) {
    case 'OPEN': return 'Open';
    case 'VERIFIED': return 'Verified';
    case 'BLOCKED': return 'Blocked';
    case 'CLOSED': return 'Closed';
    default: return status || 'No Data';
  }
}

/** Safety semantics: BLOCKED red, VERIFIED green, OPEN amber,
 * CLOSED neutral — never lime for a block/warning. */
export function statusPillClass(status?: string | null): string {
  switch ((status || '').toUpperCase()) {
    case 'BLOCKED': return 'pill-ng';
    case 'VERIFIED': return 'pill-ok';
    case 'OPEN': return 'pill-warn';
    default: return 'pill-muted';
  }
}

export function verdictPillClass(verdict?: string | null): string {
  switch ((verdict || '').toUpperCase()) {
    case 'OK': return 'pill-ok';
    case 'BLOCK': return 'pill-ng';
    case 'WAIVED': return 'pill-warn';
    default: return 'pill-muted';
  }
}

/** Register pill: null = No Data (no scan yet), never a fake pass. */
export function gatePill(
  label: string, value: boolean | null,
): { text: string; cls: string } {
  if (value === null || value === undefined) {
    return { text: `${label} No Data`, cls: 'pill-muted' };
  }
  return value
    ? { text: `${label} OK`, cls: 'pill-ok' }
    : { text: `${label} BLOCK`, cls: 'pill-ng' };
}

/** en-IN grouping with tabular figures handled by .num CSS. */
export function fmtQty(value: number | null | undefined): string {
  if (value === null || value === undefined) return 'No Data';
  return value.toLocaleString('en-IN');
}

export interface ParsedLabel {
  part_no: string | null; rev: string | null; qty: number | null;
}

function normalizeRev(value: unknown): string | null {
  const text = String(value ?? '').trim()
    .replace(/^rev(?:ision)?\.?\s*[:#-]?\s*/i, '').trim().toUpperCase();
  return text || null;
}

function qtyValue(value: unknown): number | null {
  if (typeof value === 'number') {
    return Number.isInteger(value) && value > 0 ? value : null;
  }
  const match = /^(\d{1,9})(?:\s*(?:PCS|NOS|EA|UNITS?))?$/i
    .exec(String(value ?? '').trim());
  if (!match) return null;
  const qty = Number(match[1]);
  return qty > 0 ? qty : null;
}

/** Mirror of backend parse_customer_label (preview only; the
 * server verdict is authoritative). */
export function parseCustomerLabel(raw: string): ParsedLabel {
  const out: ParsedLabel = { part_no: null, rev: null, qty: null };
  const text = (raw || '').trim();
  if (!text) return out;
  let data: Record<string, unknown> | null = null;
  if (text.startsWith('{')) {
    try {
      const parsed = JSON.parse(text) as unknown;
      if (parsed && typeof parsed === 'object') {
        data = {};
        for (const [k, v] of Object.entries(
          parsed as Record<string, unknown>)) {
          data[k.trim().toLowerCase()] = v;
        }
      }
    } catch { data = null; }
  }
  if (!data && text.includes('=')) {
    data = {};
    for (const chunk of text.split(/[;,\n]+/)) {
      const idx = chunk.indexOf('=');
      if (idx < 0) continue;
      data[chunk.slice(0, idx).trim().toLowerCase()
        .replace(/\s+/g, '_')] = chunk.slice(idx + 1).trim();
    }
    if (Object.keys(data).length === 0) data = null;
  }
  if (data) {
    for (const key of ['part_no', 'part_number', 'part', 'pn',
      'item', 'item_no']) {
      if (data[key] !== undefined && data[key] !== '') {
        out.part_no = String(data[key]).trim().toUpperCase() || null;
        break;
      }
    }
    for (const key of ['rev', 'revision', 'rev_code',
      'revision_code']) {
      if (data[key] !== undefined && data[key] !== '') {
        out.rev = normalizeRev(data[key]);
        break;
      }
    }
    for (const key of ['qty', 'quantity', 'q', 'pcs', 'count']) {
      if (data[key] !== undefined && data[key] !== '') {
        out.qty = qtyValue(data[key]);
        break;
      }
    }
    return out;
  }
  const parts = text.split('|').map((p) => p.trim());
  if (parts.length === 3 && parts.every(Boolean)) {
    out.part_no = parts[0].toUpperCase() || null;
    out.rev = normalizeRev(parts[1]);
    out.qty = qtyValue(parts[2]);
  }
  return out;
}

export function validateWaiver(
  reason: string, expiresAt: string, now = new Date(),
): Record<string, string> {
  const errors: Record<string, string> = {};
  if (reason.trim().length < 15) {
    errors.reason = 'Waiver reason must be at least 15 characters';
  }
  if (!expiresAt) {
    errors.expires_at = 'Expiry is required';
  } else if (Number.isNaN(Date.parse(expiresAt))) {
    errors.expires_at = 'Expiry is invalid';
  } else if (Date.parse(expiresAt) <= now.getTime()) {
    errors.expires_at = 'Expiry must be in the future';
  }
  return errors;
}

export function validateSession(input: {
  customer_name: string; dock_code: string;
  expected_part_id: string; expected_revision_id: string;
  expected_qty: string;
}): Record<string, string> {
  const errors: Record<string, string> = {};
  if (!input.customer_name.trim()) errors.customer_name = 'Required';
  if (!input.dock_code.trim()) errors.dock_code = 'Required';
  if (!input.expected_part_id) errors.expected_part_id = 'Select a part';
  if (!input.expected_revision_id) {
    errors.expected_revision_id = 'Select the current revision';
  }
  const qty = Number(input.expected_qty);
  if (!Number.isInteger(qty) || qty <= 0) {
    errors.expected_qty = 'Expected qty must be a positive integer';
  }
  return errors;
}

/** CSV register export (exact rows shown; quotes escaped). */
export function sessionsToCsv(rows: DispatchSession[]): string {
  const esc = (v: unknown) => {
    const text = v === null || v === undefined ? '' : String(v);
    return /[",\n]/.test(text)
      ? `"${text.replace(/"/g, '""')}"` : text;
  };
  const head = ['dispatch_no', 'customer', 'dock', 'part', 'rev',
    'expected_qty', 'cleared_qty', 'status', 'scans_ok',
    'scans_blocked', 'scans_waived', 'is_demo', 'created_at'];
  const lines = rows.map((s) => [
    s.dispatch_no, s.customer_name, s.dock_code,
    s.expected_part_number, s.expected_revision_code,
    s.expected_qty, s.cleared_qty, s.status, s.ok_count,
    s.blocked_count, s.waived_count, s.is_demo ? 'DEMO' : '',
    s.created_at,
  ].map(esc).join(','));
  return [head.join(','), ...lines].join('\n');
}

export const fetchDispatchSessions = (params: {
  status?: string; dock_code?: string; q?: string;
  cursor?: string; limit?: number;
} = {}) => api<DispatchList>(`/dispatch/sessions${qs({
  status: params.status, dock_code: params.dock_code, q: params.q,
  cursor: params.cursor, limit: params.limit ?? 50,
})}`);

export const fetchDispatchSession = (id: string) =>
  api<DispatchSession>(`/dispatch/sessions/${id}`);

export const createDispatchSession = (input: {
  customer_name: string; dock_code: string;
  expected_part_id: string; expected_revision_id: string;
  expected_qty: number; is_demo?: boolean;
}) => api<DispatchSession>('/dispatch/sessions',
  { method: 'POST', body: input });

export const scanDispatchBox = (sessionId: string, input: {
  client_event_id: string; internal_lot_code: string;
  customer_label_raw: string;
}) => api<DispatchScan>(`/dispatch/sessions/${sessionId}/scan`,
  { method: 'POST', body: input });

export const waiveDispatchScan = (scanId: string, input: {
  reason: string; expires_at: string;
}) => api<DispatchScan>(`/dispatch/scans/${scanId}/waive`,
  { method: 'POST', body: input });

export const closeDispatchSession = (sessionId: string) =>
  api<DispatchSession>(`/dispatch/sessions/${sessionId}/close`,
    { method: 'POST' });

export const downloadDispatchPdf = (sessionId: string) =>
  apiBlob(`/dispatch/sessions/${sessionId}/pdf`);
