import { api, apiBlob } from './api';
import { can } from './permissions';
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
  { id: 'machines', label: 'Machines', permission: 'machines:manage', icon: 'factory',
    hint: 'Machine code, name and production area per row.' },
  { id: 'parts', label: 'Parts', permission: 'parts:manage', icon: 'box',
    hint: 'Part number, name and revision per row.' },
  { id: 'checkpoints', label: 'Checkpoints', permission: 'templates:manage', icon: 'list',
    hint: 'Checkpoint definitions for the FPA template.' },
];

export const IMPORT_MODES: { id: ImportMode; label: string; hint: string }[] = [
  { id: 'create_only', label: 'Create only', hint: 'Existing records are skipped, never changed.' },
  { id: 'create_or_update', label: 'Create or update', hint: 'Existing records are updated from the file.' },
];

/** Entities this user may import — mirrors the per-entity backend permission. */
export function allowedEntities(user: User | null): ImportEntityMeta[] {
  return IMPORT_ENTITIES.filter((e) => can(user, e.permission));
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
  created_at: string;
}

export const MAX_IMPORT_BYTES = 10 * 1024 * 1024;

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
    .filter(([, v]) => v !== null && v !== undefined && String(v).trim() !== '')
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
    if (typeof msg === 'string') return row !== undefined ? `Row ${String(row)}: ${msg}` : msg;
    return JSON.stringify(error);
  }
  return String(error);
}

export function countsText(counts: Record<string, number> | null | undefined): string {
  if (!counts) return '—';
  const parts = Object.entries(counts)
    .filter(([, v]) => typeof v === 'number')
    .map(([k, v]) => `${k.replace(/_/g, ' ')} ${v}`);
  return parts.length ? parts.join(' · ') : '—';
}

export function uploadedByLabel(by: ImportHistoryItem['uploaded_by']): string {
  if (!by) return '—';
  if (typeof by === 'string') return by;
  return by.full_name ?? by.username ?? '—';
}

export function entityLabel(entityType: string): string {
  return IMPORT_ENTITIES.find((e) => e.id === entityType)?.label ?? entityType;
}

/* ---------- API calls (thin wrappers over the contract) ---------- */

export function downloadTemplate(entity: ImportEntity) {
  return apiBlob(`/imports/templates/${entity}`);
}

export function previewImport(entity: ImportEntity, file: File, mode: ImportMode) {
  const fd = new FormData();
  fd.append('file', file);
  fd.append('mode', mode);
  return api<ImportPreview>(`/imports/${entity}/preview`, { method: 'POST', formData: fd });
}

export function commitImport(entity: ImportEntity, jobId: string) {
  return api<ImportCommitResult>(`/imports/${entity}/commit`, { method: 'POST', body: { job_id: jobId } });
}

export function fetchImportHistory() {
  return api<{ data: ImportHistoryItem[] }>('/imports/history');
}

export function downloadImportErrors(jobId: string) {
  return apiBlob(`/imports/${jobId}/errors.xlsx`);
}
