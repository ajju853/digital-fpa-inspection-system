import { Inspection, Machine } from './types';
import { formatDateIST } from './dates';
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
