import { api, apiBlob } from './api';
import { canManageBulkEntity } from './permissions';
import type { User } from './types';

// Bulk import (machines / parts / checkpoints) — backend contract:
//   GET  /imports/templates/{entity}            -> xlsx template download
//   POST /imports/{entity}/preview (multipart)  -> validation preview, no writes
//   POST /imports/{entity}/commit {job_id}      -> applies the previewed job
//   GET  /imports/history                       -> past import jobs
//   GET  /imports/{job_id}/errors.xlsx          -> row-level error report
// Nothing is written until commit; the preview job_id is the only handle.

export type ImportEntity = 'machines' | 'parts' | 'checkpoints';
export type ImportMode = 'create_only' | 'create_or_update';
export type PreviewRowStatus = 'valid' | 'invalid' | 'duplicate' | 'existing';

export interface ImportEntityMeta {
  id: ImportEntity;
  label: string;
  permission: string;
  icon: string;
  hint: string;
}

export const IMPORT_ENTITIES: ImportEntityMeta[] = [
  { id: 'machines', label: 'Machines', permission: 'machines:manage', icon: 'machine',
    hint: 'Machine code, name and production area per row.' },
  { id: 'parts', label: 'Parts', permission: 'parts:manage', icon: 'part',
    hint: 'Part number, name and revision per row.' },
  { id: 'checkpoints', label: 'Checkpoints', permission: 'templates:manage', icon: 'template',
    hint: 'Checkpoint definitions for the FPA template.' },
];

export const IMPORT_MODES: { id: ImportMode; label: string; hint: string }[] = [
  { id: 'create_only', label: 'Create only', hint: 'Existing records are skipped, never changed.' },
  { id: 'create_or_update', label: 'Create or update', hint: 'Existing records are updated from the file.' },
];

/** Entities this user may import (upload UI). Administrator only per the
 * matrix — QM gets the read-only history view, QE/inspector nothing.
 * bulk_import:manage covers all entities; legacy per-entity manage
 * grants bridge until the granular permission lands. */
export function allowedEntities(user: User | null): ImportEntityMeta[] {
  return IMPORT_ENTITIES.filter((e) => canManageBulkEntity(user, e.permission));
}

export interface PreviewRow {
  row_number: number;
  values: Record<string, unknown>;
  status: PreviewRowStatus;
  errors: string[];
}
export interface ImportPreview {
  job_id: string;
  entity_type: string;
  total: number;
  valid_count: number;
  invalid_count: number;
  duplicate_count: number;
  existing_count: number;
  rows: PreviewRow[];
}
export interface ImportCommitResult {
  job_id: string;
  created: number;
  updated: number;
  skipped: number;
  failed: number;
  errors: unknown[];
}
export interface ImportHistoryItem {
  id: string;
  entity_type: string;
  file_name: string;
  status: string;
  counts: Record<string, number> | null;
  uploaded_by: string | { full_name?: string; username?: string } | null;
  /** Backend sends uploaded_by as a user UUID plus this username. */
  uploaded_by_username?: string | null;
  created_at: string;
}

// Matches backend bulk_import.MAX_FILE_BYTES (5 MB) — a larger client cap
// only lets users upload files the server then rejects.
export const MAX_IMPORT_BYTES = 5 * 1024 * 1024;

/** Client-side guard before upload; the backend re-validates everything. */
export function validateImportFile(file: { name: string; size: number }): string | null {
  if (!/\.xlsx$/i.test(file.name)) return 'Only .xlsx files are accepted — download the template and fill it in.';
  if (file.size === 0) return 'That file is empty.';
  if (file.size > MAX_IMPORT_BYTES) return `File is too large (max ${MAX_IMPORT_BYTES / (1024 * 1024)} MB).`;
  return null;
}

export const ROW_STATUS_META: Record<PreviewRowStatus, { label: string; cls: string }> = {
  valid: { label: 'Valid', cls: 'ok' },
  invalid: { label: 'Invalid', cls: 'ng' },
  duplicate: { label: 'Duplicate in file', cls: 'warn' },
  existing: { label: 'Already exists', cls: 'info' },
};

/**
 * Commit is only meaningful when the preview has rows the chosen mode will
 * actually apply: new valid rows always count; existing rows count only in
 * create_or_update mode. Invalid/duplicate rows never block the rest.
 */
export function canCommit(preview: ImportPreview | null, mode: ImportMode): boolean {
  if (!preview) return false;
  return preview.valid_count > 0 || (mode === 'create_or_update' && preview.existing_count > 0);
}

export function commitBlockedReason(preview: ImportPreview | null, mode: ImportMode): string | null {
  if (!preview) return 'Validate a file first — nothing is imported until you confirm the preview.';
  if (canCommit(preview, mode)) return null;
  if (preview.existing_count > 0 && mode === 'create_only') {
    return 'Every usable row already exists and the mode is Create only — switch to Create or update to apply changes.';
  }
  return 'No importable rows in this preview — fix the errors and validate again.';
}

/** "code: MLD-30 · name: Press" rendering of a preview row's values. */
export function formatRowValues(values: Record<string, unknown>): string {
  const parts = Object.entries(values ?? {})
    // area_id is resolved server-side during validation; showing the raw
    // UUID next to production_area only confuses the preview.
    .filter(([k, v]) => k !== 'area_id' && v !== null && v !== undefined && String(v).trim() !== '')
    .map(([k, v]) => `${k}: ${typeof v === 'object' ? JSON.stringify(v) : String(v)}`);
  return parts.length ? parts.join(' · ') : '—';
}

/** Normalise commit/history error entries (string or object) to display text. */
export function importErrorText(error: unknown): string {
  if (typeof error === 'string') return error;
  if (error && typeof error === 'object') {
    const e = error as Record<string, unknown>;
    const msg = e.message ?? e.error ?? e.detail;
    const row = e.row_number ?? e.row;
    const rowLabel = row !== undefined
      ? `Row ${String(row)}${typeof e.key === 'string' && e.key ? ` (${e.key})` : ''}: ` : '';
    if (Array.isArray(e.errors) && e.errors.length) {
      return `${rowLabel}${e.errors.map((x) => importErrorText(x)).join('; ')}`;
    }
    if (typeof msg === 'string') return `${rowLabel}${msg}`;
    return JSON.stringify(error);
  }
  return String(error);
}

const COUNT_KEYS = ['total', 'valid', 'invalid', 'duplicate', 'existing',
  'created', 'updated', 'skipped'] as const;

export function countsText(counts: Record<string, number> | null | undefined): string {
  if (!counts) return '—';
  // Whitelist + stable order: backend counts also carry will_create /
  // will_update / will_skip projections that duplicate the real numbers.
  const parts = COUNT_KEYS
    .filter((k) => typeof counts[k] === 'number')
    .map((k) => `${k} ${counts[k]}`);
  return parts.length ? parts.join(' · ') : '—';
}

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function uploadedByLabel(
  by: ImportHistoryItem['uploaded_by'], username?: string | null,
): string {
  if (username) return username;
  if (!by) return '—';
  // A bare user UUID is not a display name.
  if (typeof by === 'string') return UUID_RE.test(by) ? '—' : by;
  return by.full_name ?? by.username ?? '—';
}

export function entityLabel(entityType: string): string {
  return IMPORT_ENTITIES.find((e) => e.id === entityType)?.label ?? entityType;
}

/* ---------- API calls (thin wrappers over the contract) ---------- */

export function downloadTemplate(entity: ImportEntity) {
  return apiBlob(`/imports/templates/${entity}`);
}

type Raw = Record<string, unknown>;
const num = (...vals: unknown[]): number => {
  for (const v of vals) if (typeof v === 'number' && Number.isFinite(v)) return v;
  return 0;
};

/**
 * Backend preview shape is {job_id, counts:{total,valid,invalid,duplicate,
 * existing,...}, rows:[{row_number,data,status,errors}]} — NOT flat
 * *_count fields / row.values. Normalise here so the page (and its
 * canCommit gate) works against the real contract; flat fields are still
 * accepted if the backend ever adds them.
 */
export function normalizePreview(raw: Raw): ImportPreview {
  const counts = (raw.counts ?? {}) as Raw;
  const rows: PreviewRow[] = (Array.isArray(raw.rows) ? raw.rows : []).map((r) => {
    const row = r as Raw;
    return {
      row_number: num(row.row_number),
      values: (row.values ?? row.data ?? {}) as Record<string, unknown>,
      status: (typeof row.status === 'string' ? row.status : 'invalid') as PreviewRowStatus,
      errors: Array.isArray(row.errors) ? row.errors.map((e) => importErrorText(e)) : [],
    };
  });
  const byStatus = (st: PreviewRowStatus) => rows.filter((r) => r.status === st).length;
  const pick = (flat: unknown, nested: unknown, st?: PreviewRowStatus) =>
    num(flat, nested, st ? byStatus(st) : undefined);
  return {
    job_id: String(raw.job_id ?? raw.id ?? ''),
    entity_type: String(raw.entity_type ?? ''),
    total: pick(raw.total, counts.total) || rows.length,
    valid_count: pick(raw.valid_count, counts.valid, 'valid'),
    invalid_count: pick(raw.invalid_count, counts.invalid, 'invalid'),
    duplicate_count: pick(raw.duplicate_count, counts.duplicate, 'duplicate'),
    existing_count: pick(raw.existing_count, counts.existing, 'existing'),
    rows,
  };
}

/**
 * Backend commit shape is {job_id, counts:{...}, summary:{created,updated,
 * skipped,invalid,duplicate,...}, errors:[{row_number,key,errors}]}.
 * Commit is atomic, so `failed` = invalid+duplicate rows that were skipped
 * (already included in `skipped`), not partially-written rows.
 */
export function normalizeCommitResult(raw: Raw): ImportCommitResult {
  const summary = (raw.summary ?? {}) as Raw;
  const counts = (raw.counts ?? {}) as Raw;
  const warnings = Array.isArray(summary.warnings) ? summary.warnings : [];
  return {
    job_id: String(raw.job_id ?? raw.id ?? ''),
    created: num(summary.created, counts.created, raw.created),
    updated: num(summary.updated, counts.updated, raw.updated),
    skipped: num(summary.skipped, counts.skipped, raw.skipped),
    failed: num(raw.failed, summary.failed,
      num(summary.invalid, counts.invalid) + num(summary.duplicate, counts.duplicate)),
    errors: [...(Array.isArray(raw.errors) ? raw.errors : []), ...warnings],
  };
}

export async function previewImport(entity: ImportEntity, file: File, mode: ImportMode) {
  const fd = new FormData();
  fd.append('file', file);
  fd.append('mode', mode);
  return normalizePreview(await api<Raw>(`/imports/${entity}/preview`, { method: 'POST', formData: fd }));
}

export async function commitImport(entity: ImportEntity, jobId: string) {
  return normalizeCommitResult(
    await api<Raw>(`/imports/${entity}/commit`, { method: 'POST', body: { job_id: jobId } }));
}

export function fetchImportHistory() {
  return api<{ data: ImportHistoryItem[] }>('/imports/history');
}

export function downloadImportErrors(jobId: string) {
  return apiBlob(`/imports/${jobId}/errors.xlsx`);
}
