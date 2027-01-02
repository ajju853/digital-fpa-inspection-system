/**
 * Dispatch & Label Verification Gate (Module 1) — stack-route dock
 * scanner. Backend RBAC + fail-closed gate + four-eyes waiver are
 * authoritative; pure helpers here are unit-tested without RN.
 * Offline rule: a network failure is NEVER an optimistic
 * DISPATCH OK — the screen shows VERIFICATION REQUIRED ONLINE.
 */
import { api, ApiError } from './api';

export type DispatchStatus = 'OPEN' | 'VERIFIED' | 'BLOCKED' | 'CLOSED';
export type DispatchVerdict = 'OK' | 'BLOCK' | 'WAIVED';

export interface BlockingReason {
  code: string; message: string;
  hold_tag_nos?: string[]; [key: string]: unknown;
}

export interface DispatchScan {
  id: string; session_id: string; client_event_id: string;
  internal_lot_code: string; customer_label_raw: string;
  parsed_part_no: string | null; parsed_rev: string | null;
  parsed_qty: number | null; verdict: DispatchVerdict;
  blocking_reasons: BlockingReason[];
  material_batch_id: string | null;
  scanned_by: string; scanned_by_name: string | null;
  scanned_at: string;
  waiver: { id: string; reason: string; expires_at: string;
    expired: boolean } | null;
  duplicate?: boolean; session?: DispatchSession;
}

export interface DispatchSession {
  id: string; dispatch_no: string; customer_name: string;
  dock_code: string; expected_part_id: string;
  expected_part_number: string | null;
  expected_revision_id: string;
  expected_revision_code: string | null;
  expected_qty: number; status: DispatchStatus; is_demo: boolean;
  scan_count: number; ok_count: number; blocked_count: number;
  waived_count: number; cleared_qty: number; remaining_qty: number;
  latest_verdict: DispatchVerdict | null;
  scans: DispatchScan[];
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

/** True when the server could not be reached — dispatch must fail
 * closed (VERIFICATION REQUIRED ONLINE), never optimistic OK. */
export function isOfflineError(e: unknown): boolean {
  return e instanceof ApiError
    && (e.code === 'NETWORK' || e.code === 'TIMEOUT' || e.status === 0);
}

/** en-IN grouping; null is No Data, never a fake 0. */
export function fmtQty(value: number | null | undefined): string {
  if (value === null || value === undefined) return 'No Data';
  return value.toLocaleString('en-IN');
}

export function lastOkScan(
  session: DispatchSession | null | undefined,
): DispatchScan | null {
  if (!session) return null;
  const ok = (session.scans ?? []).filter((s) => s.verdict === 'OK');
  return ok.length ? ok[ok.length - 1] : null;
}

export async function fetchDispatchSessions(): Promise<{
  data: DispatchSession[];
}> {
  return api('/dispatch/sessions?limit=50');
}

export async function fetchDispatchSession(
  id: string,
): Promise<DispatchSession> {
  return api(`/dispatch/sessions/${id}`);
}

export async function scanDispatchBox(
  sessionId: string,
  input: { client_event_id: string; internal_lot_code: string;
    customer_label_raw: string },
): Promise<DispatchScan> {
  return api(`/dispatch/sessions/${sessionId}/scan`,
    { method: 'POST', body: input });
}
