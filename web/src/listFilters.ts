// Pure helpers for name-based dropdowns and client-side list filtering.
// Kept dependency-free (types only) so vitest covers them without a DOM.
// Values sent to the API are always the entity ids — only labels are human.

import type { Area, Inspection, Machine, ReportInspectorOption, User } from './types';
import { ROLE_LABELS } from './permissions';
import { cleanMachineDisplayName } from './displayLabels';

export interface SelectOption { value: string; label: string; }

/** Machine dropdown options: value = machine id, label = "CODE — Name". */
export function machineOptions(machines: Machine[]): SelectOption[] {
  return [...machines]
    .sort((a, b) => a.code.localeCompare(b.code))
    .map((m) => ({
      value: m.id,
      label: `${m.code} — ${cleanMachineDisplayName(m.name, m.code).name}${m.is_active ? '' : ' (inactive)'}`,
    }));
}

/** Area dropdown options: value = area id, label = area name. */
export function areaOptions(areas: Area[]): SelectOption[] {
  return [...areas]
    .sort((a, b) => a.sort_order - b.sort_order || a.name.localeCompare(b.name))
    .map((a) => ({ value: a.id, label: a.name }));
}

/**
 * Inspector dropdown options from the users list (value = user id,
 * label = full name + role). Only active users; anyone who can create an
 * inspection can be its inspector, so this is not limited to INSPECTOR role.
 */
export function inspectorOptionsFromUsers(users: User[]): SelectOption[] {
  return users
    .filter((u) => u.is_active)
    .sort((a, b) => a.full_name.localeCompare(b.full_name))
    .map((u) => {
      const role = u.roles.map((r) => ROLE_LABELS[r] ?? r).join(', ');
      return { value: u.id, label: role ? `${u.full_name} (${role})` : u.full_name };
    });
}

/**
 * Inspector options for roles that may generate reports but cannot read
 * the users list (Quality Engineer: reports:generate without users:read),
 * from GET /reports/inspector-options — every inspector who has
 * inspections, however old. (Deriving from the newest 100 inspection
 * rows silently dropped inspectors with only older inspections.)
 */
export function inspectorOptionsFromReportOptions(
  rows: ReportInspectorOption[],
): SelectOption[] {
  return [...rows]
    .sort((a, b) => a.full_name.localeCompare(b.full_name))
    .map((r) => ({ value: r.id, label: r.full_name }));
}

/* ---------- review queue filtering ---------- */

export interface ReviewFilters {
  status: 'ALL' | 'REJECTED' | 'UNDER_REVIEW';
  areaId: string;    // '' = all areas
  machineId: string; // '' = all machines
  search: string;
}

export function filterReviewRows(rows: Inspection[], f: ReviewFilters): Inspection[] {
  // Tokenised AND search across fields, so "MLD-01 cover" or
  // "under review" match even though no single field contains the
  // whole phrase. Inspector username and status are searchable too.
  const tokens = f.search.trim().toLowerCase().split(/\s+/).filter(Boolean);
  return rows.filter((r) => {
    if (f.status !== 'ALL' && r.status !== f.status) return false;
    if (f.areaId && r.area_id !== f.areaId) return false;
    if (f.machineId && r.machine_id !== f.machineId) return false;
    if (tokens.length) {
      const hay = [r.inspection_number, r.machine?.code, r.machine?.name,
        r.part?.part_number, r.part?.name, r.inspector?.full_name,
        r.inspector?.username, r.batch_lot, r.status]
        .filter(Boolean).join(' ').toLowerCase();
      if (!tokens.every((t) => hay.includes(t))) return false;
    }
    return true;
  });
}

/** Machines actually present in the loaded queue page, for the filter select. */
export function queueMachineOptions(rows: Inspection[]): SelectOption[] {
  const byId = new Map<string, string>();
  for (const r of rows) {
    if (r.machine?.id) byId.set(r.machine.id, `${r.machine.code} — ${cleanMachineDisplayName(r.machine.name, r.machine.code).name}`);
    else if (r.machine_id && !byId.has(r.machine_id)) byId.set(r.machine_id, r.machine_id);
  }
  return [...byId.entries()]
    .map(([value, label]) => ({ value, label }))
    .sort((a, b) => a.label.localeCompare(b.label));
}

/* ---------- dashboard KPI -> inspections list ---------- */

export const INSPECTION_STATUSES = [
  'ALL', 'APPROVED', 'REJECTED', 'UNDER_REVIEW', 'PENDING', 'SUBMITTED', 'DRAFT', 'CLOSED',
] as const;

/**
 * Path the dashboard KPI cards navigate to; Inspections honours ?status=.
 * Accepts a comma list (the API filters status IN (...)), which is how the
 * "Pending / In Review" KPI — UNDER_REVIEW + PENDING + SUBMITTED — maps to
 * one filtered list.
 */
export function inspectionsPath(status?: string, createdFrom?: string): string {
  const params: string[] = [];
  if (status && status !== 'ALL') {
    const parts = [...new Set(status.split(',').map((x) => x.trim()).filter(Boolean))]
      .map((x) => encodeURIComponent(x));
    if (parts.length) params.push(`status=${parts.join(',')}`);
  }
  // Dashboard KPIs count by created_at in the selected IST window; carry
  // that window into the list so it reconciles with the KPI figure
  // instead of silently widening to all time.
  if (createdFrom) params.push(`created_from=${encodeURIComponent(createdFrom)}`);
  // Dashboard KPIs are FPA-only; backend /inspections has no kind
  // param yet, so the register client-filters on inspection_kind.
  params.push('kind=FPA');
  const qs = params.join('&');
  return qs ? `/inspections?${qs}` : '/inspections';
}

/** Read a valid status filter (single or comma list) from the URL. */
export function statusFromSearchParams(params: URLSearchParams): string {
  const raw = params.get('status')?.toUpperCase() ?? 'ALL';
  if (raw === 'ALL') return 'ALL';
  const parts = raw.split(',').map((s) => s.trim()).filter(Boolean);
  const valid = parts.filter((s) => (INSPECTION_STATUSES as readonly string[]).includes(s) && s !== 'ALL');
  // Dedupe so a repeated ?status=APPROVED,APPROVED renders one chip label
  // ("APPROVED"), not "APPROVED + APPROVED".
  return valid.length === parts.length && valid.length > 0 ? [...new Set(valid)].join(',') : 'ALL';
}

/* ---------- audit actor label ---------- */

/**
 * "Name (Role)" for an audit row. The audit API returns actor_id +
 * actor_role only; names are resolved from the users list (every role that
 * can read audit logs can also read users). Unknown/deleted actors fall
 * back to the role plus a short id — never an invented name.
 */
export function auditActorLabel(
  log: { actor_id: string | null; actor_role: string | null },
  usersById: Map<string, User>,
): { name: string; role: string | null } {
  const role = log.actor_role ? (ROLE_LABELS[log.actor_role] ?? log.actor_role.replace(/_/g, ' ')) : null;
  if (!log.actor_id) return { name: 'System', role };
  const user = usersById.get(log.actor_id);
  if (user) return { name: user.full_name, role: role ?? user.roles.map((r) => ROLE_LABELS[r] ?? r).join(', ') ?? null };
  return { name: `Unknown user (${log.actor_id.slice(0, 8)}…)`, role };
}

/** Read a valid created_from window start from the URL. Dashboard KPI
 * deep-links carry an ISO timestamp; anything unparseable is dropped
 * instead of 422-ing the whole register into an error state. */
export function createdFromFromSearchParams(params: URLSearchParams): string {
  const raw = params.get('created_from') ?? '';
  if (!raw) return '';
  const t = Date.parse(raw);
  return Number.isFinite(t) ? raw : '';
}
