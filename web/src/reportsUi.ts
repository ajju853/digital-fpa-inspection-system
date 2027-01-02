// Pure helpers for the Reports Centre UI (kept DOM-free for vitest).
// Mirrors backend/app/reports.py REPORT_CATALOG + routers_platform
// _report_query semantics — labels/required-ness must not promise
// behaviour the backend does not have.

export const PARAM_LABELS: Record<string, string> = {
  inspection_id: 'Inspection ID', machine_id: 'Machine', area_id: 'Area',
  part_number: 'Part number', barcode: 'Barcode value', inspector_id: 'Inspector',
  date_from: 'Date from', date_to: 'Date to', month: 'Month',
  status: 'Status',
};

/** Inspection statuses the backend report `status` filter accepts. */
export const REPORT_STATUS_OPTIONS: { value: string; label: string }[] = [
  'DRAFT', 'PENDING', 'SUBMITTED', 'APPROVED', 'REJECTED',
  'UNDER_REVIEW', 'CLOSED',
].map((s) => ({ value: s, label: s.replace(/_/g, ' ') }));

/** Params the backend rejects the export without (422), per report code. */
export const REQUIRED_PARAMS: Record<string, string[]> = {
  R1: ['inspection_id'],
  R5: ['barcode'],
};

export function isParamRequired(reportCode: string, param: string): boolean {
  return (REQUIRED_PARAMS[reportCode] ?? []).includes(param);
}

/** True while a backend-required filter is still blank. */
export function requiredParamsMissing(
  reportCode: string, params: Record<string, string>,
): boolean {
  return (REQUIRED_PARAMS[reportCode] ?? [])
    .some((p) => !(params[p] ?? '').trim());
}

/**
 * Label for a dropdown's blank (no-selection) option. Blank inspector on
 * R6 is NOT "all inspectors": the backend defaults inspector_id to the
 * signed-in user, so the label must say so.
 */
export function blankOptionLabel(param: string): string {
  if (param === 'inspector_id') return 'Me (default) — my inspections only';
  if (param === 'status') return 'All statuses — no filter';
  return `All ${(PARAM_LABELS[param] ?? param).toLowerCase()}s — no filter`;
}

/** Native input type for a free-text/date/month report filter. */
export function paramInputType(param: string): 'date' | 'month' | 'text' {
  if (param.startsWith('date')) return 'date';
  if (param === 'month') return 'month'; // backend expects YYYY-MM
  return 'text';
}

/** Human export size: KB below 1 MB, MB above (never "2048 KB"). */
export function formatExportSize(sizeBytes: number | null): string {
  if (!sizeBytes) return '—';
  if (sizeBytes < 1024 * 1024) return `${Math.max(1, Math.round(sizeBytes / 1024))} KB`;
  return `${(sizeBytes / (1024 * 1024)).toFixed(1)} MB`;
}

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/**
 * One-line summary of the filters an export was generated with, so two
 * exports of the same report are distinguishable in Recent Exports.
 * UUID values are shortened; the full value stays in the title tooltip.
 */
export function reportParamSummary(parameters: Record<string, unknown>): string {
  const parts = Object.entries(parameters ?? {})
    .filter(([, v]) => v !== null && v !== undefined && String(v).trim() !== '')
    .map(([k, v]) => {
      const text = String(v);
      return `${PARAM_LABELS[k] ?? k}: ${UUID_RE.test(text) ? `${text.slice(0, 8)}…` : text}`;
    });
  return parts.length ? parts.join(' · ') : 'No filters';
}
