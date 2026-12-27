import { Inspection, Machine } from './types';
import { formatDateIST } from './dates';
import { cleanMachineName } from './draftLabel';

/**
 * Display name for the machine picker: strip the raw
 * "[PLANT TO CONFIRM NAME]" placeholder (shared strip logic from
 * draftLabel) and report whether plant confirmation is still pending,
 * so the screen can show ONE honest footer note instead of repeating
 * the bracket noise on every row. Display only — never mutates data.
 */
export function cleanMachineDisplayName(name?: string | null): { name: string; needsConfirm: boolean } {
  const needsConfirm = /\[PLANT TO CONFIRM NAME\]/i.test(name ?? '');
  const cleaned = cleanMachineName(name);
  return { name: cleaned || (name ?? '').trim(), needsConfirm };
}
/**
 * Area filter regression guard: backend machine_out has NO area_id field,
 * only area:{id,name}. Filtering on m.area_id alone showed every machine
 * in every area. Inactive machines are not selectable for a new FPA.
 */
export function filterMachinesForArea(list: Machine[], areaId?: string): Machine[] {
  return list.filter((m) => m.is_active !== false &&
    (!areaId || (m.area?.id ?? m.area_id) === areaId));
}

/**
 * Latest visible inspection per machine, from GET /inspections rows
 * (machine_id is present on list payloads; machine.id as fallback).
 * The list endpoint is cursor-paginated (max 100/page) and inspectors
 * only see their own inspections, so "none" means "no recent FPA
 * visible to this user" — labelled as such, never fabricated.
 */
export function latestInspectionByMachine(
  inspections: Inspection[],
): Record<string, Inspection> {
  const out: Record<string, Inspection> = {};
  for (const insp of inspections) {
    const mid = insp.machine_id ?? insp.machine?.id;
    if (!mid) continue;
    const prev = out[mid];
    const t = insp.created_at ? Date.parse(insp.created_at) : 0;
    const pt = prev?.created_at ? Date.parse(prev.created_at) : -1;
    if (!prev || t > pt) out[mid] = insp;
  }
  return out;
}

export interface MachineFpaStatus {
  kind: 'today' | 'latest' | 'none';
  status: string | null;
  /** e.g. "Today", "Latest · 24/12/2026" (IST), "No recent FPA" */
  caption: string;
}

export function machineFpaStatus(
  machineId: string,
  latestByMachine: Record<string, Inspection>,
  now: Date = new Date(),
): MachineFpaStatus {
  const insp = latestByMachine[machineId];
  if (!insp || !insp.created_at) return { kind: 'none', status: null, caption: 'No recent FPA' };
  // IST calendar day (never device timezone) + DD/MM/YYYY caption.
  if (formatDateIST(insp.created_at) === formatDateIST(now))
    return { kind: 'today', status: insp.status, caption: 'Today' };
  return { kind: 'latest', status: insp.status, caption: `Latest · ${formatDateIST(insp.created_at)}` };
}

/**
 * One-line live breakdown for the picker summary row, computed from the
 * filtered machines + their latest visible FPA. Only non-zero buckets
 * are shown (e.g. "1 draft · 6 no recent") — never invented zeros.
 * Caller must only render this when status data actually loaded.
 */
export function machineFpaSummary(
  machines: Machine[],
  latestByMachine: Record<string, Inspection>,
): string {
  const buckets: Record<string, number> = {
    approved: 0, rejected: 0, review: 0, draft: 0, 'no recent': 0,
  };
  for (const m of machines) {
    const { status } = machineFpaStatus(m.id, latestByMachine);
    if (!status) buckets['no recent'] += 1;
    else if (status === 'APPROVED') buckets.approved += 1;
    else if (status === 'REJECTED') buckets.rejected += 1;
    else if (status === 'DRAFT') buckets.draft += 1;
    else if (status === 'UNDER_REVIEW' || status === 'PENDING' || status === 'SUBMITTED') buckets.review += 1;
    else buckets[status.toLowerCase().replace(/_/g, ' ')] = (buckets[status.toLowerCase().replace(/_/g, ' ')] ?? 0) + 1;
  }
  return Object.entries(buckets)
    .filter(([, n]) => n > 0)
    .map(([label, n]) => `${n} ${label}`)
    .join(' · ');
}
